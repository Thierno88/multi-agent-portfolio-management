"""Atualiza a base do consenso de analistas (dataset/analyst_consensus.db) com o Yahoo.

Rodar sempre que quiser (ex.: toda semana): busca o consenso atual de cada ticker,
compara com o que já está na base e grava só o que é novo ou mudou — ver as regras
em portfolio_agents/data/analyst_consensus.py. Rodar duas vezes no mesmo dia não duplica nada.

Uso:
  python scripts/update_consensus.py                      # universo do ano (top 50 da base)
  python scripts/update_consensus.py --tickers PETR4 VALE3

Custo zero (não usa LLM). O Yahoo guarda só os últimos 4 meses de contagens: o
histórico mais longo é o que esta base acumula a cada execução.
"""

import argparse
import logging
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portfolio_agents import config  # noqa: E402
from portfolio_agents.data import analyst_consensus as consensus, store  # noqa: E402
from portfolio_agents.data.sources import yahoo_consensus  # noqa: E402

PAUSE_S = 0.5  # entre tickers, para não sobrecarregar o Yahoo
# O yfinance registra "HTTP Error 404 ... No fundamentals data" em consultas que não
# afetam o consenso; silenciado para não poluir a saída.
logging.getLogger("yfinance").setLevel(logging.CRITICAL)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def default_tickers(today: date) -> list[str]:
    """Universo investível do ano (top 50 por liquidez), da base fundamentalista."""
    con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    try:
        return store.universe_at(con, today)
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tickers", nargs="+", help="tickers (padrão: universo do ano)")
    args = parser.parse_args()

    today = date.today()
    tickers = args.tickers or default_tickers(today)
    log(f"coletando consenso de {len(tickers)} tickers em {today}")

    trends, snapshots, empty, failed = [], [], [], {}
    for i, ticker in enumerate(tickers):
        if i:
            time.sleep(PAUSE_S)
        try:
            trend, snapshot = yahoo_consensus.fetch(ticker, today)
        except Exception as e:  # um ticker com erro não interrompe a coleta
            failed[ticker] = f"{type(e).__name__}: {e}"
            continue
        if trend.empty and snapshot is None:
            empty.append(ticker)
        trends.append(trend)
        if snapshot:
            snapshots.append(snapshot)

    con = consensus.connect()
    rows = pd.concat(trends, ignore_index=True) if trends else pd.DataFrame()
    monthly = consensus.merge_monthly(con, rows, today) if not rows.empty else {}
    snaps = consensus.add_snapshots(con, snapshots)

    log(f"mensal: {monthly}")
    log(f"fotografias do dia: {snaps}")
    if monthly.get("conflict"):
        log("conflitos: meses já fechados que o Yahoo agora informa diferente (mantido o gravado)")
    if empty:
        log(f"sem cobertura de analistas no Yahoo ({len(empty)}): {', '.join(empty)}")
    for ticker, reason in failed.items():
        log(f"erro em {ticker}: {reason}")
    s = consensus.summary(con)
    log(f"base: {s['monthly']['tickers']} tickers, {s['monthly']['rows']} meses "
        f"({s['monthly']['first']} a {s['monthly']['last']}, {s['monthly']['final']} fechados); "
        f"{s['snapshots']['rows']} fotografias em {s['snapshots']['days']} dia(s)")
    log(f"arquivo: {config.CONSENSUS_DB_PATH}")


if __name__ == "__main__":
    main()
