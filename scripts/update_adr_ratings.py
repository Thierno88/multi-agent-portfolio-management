"""Atualiza a base de ratings datados das corretoras para os ADRs (dataset/adr_ratings.db).

O Yahoo (`upgrades_downgrades`) traz cada evento de rating dos ADRs de empresas brasileiras
com data e hora, corretora, nota nova e anterior, desde 2012 (para os tickers `.SA` vem
vazio). Esta base é o gabarito alternativo da avaliação (docs/avaliacao.md, "gabarito pelos
ADRs"). Cada execução baixa os eventos e grava só os que ainda não estão na base
(INSERT OR IGNORE): eventos já gravados nunca mudam, mesmo que o Yahoo altere o histórico.

Uso:
  python scripts/update_adr_ratings.py                       # todos os ADRs de ADRS
  python scripts/update_adr_ratings.py --seed <events.json>  # importa eventos congelados antes

Custo zero (não usa LLM).
"""

import argparse
import json
import logging
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "dataset" / "adr_ratings.db"

# Ticker da B3 -> ADRs na NYSE (a PETR4 junta os eventos dos ADRs das duas classes).
ADRS = {"VALE3": ["VALE"], "PETR4": ["PBR-A", "PBR"], "ITUB4": ["ITUB"], "BBDC4": ["BBD"],
        "ABEV3": ["ABEV"], "GGBR4": ["GGB"], "CSAN3": ["CSAN"], "VIVT3": ["VIV"],
        "TIMS3": ["TIMB"], "UGPA3": ["UGP"], "SANB11": ["BSBR"]}

SCHEMA = """
CREATE TABLE IF NOT EXISTS ratings (
    ticker TEXT NOT NULL, adr TEXT NOT NULL, date TEXT NOT NULL, firm TEXT NOT NULL,
    to_grade TEXT, from_grade TEXT, action TEXT, collected_on TEXT NOT NULL,
    PRIMARY KEY (adr, date, firm)
)"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute(SCHEMA)
    return con


def rows_from_frame(ticker: str, adr: str, frame) -> list[dict]:
    """DataFrame do yfinance (índice = data do evento) -> eventos no formato da base."""
    if frame is None or frame.empty:
        return []
    return [{"ticker": ticker, "adr": adr, "date": d.isoformat(), "firm": r["Firm"],
             "to": r["ToGrade"], "from": r["FromGrade"], "action": r["Action"]}
            for d, r in frame.iterrows()]


def insert(con: sqlite3.Connection, events: list[dict], collected_on: str) -> int:
    """Grava só os eventos novos; devolve quantos entraram."""
    before = con.total_changes
    con.executemany(
        "INSERT OR IGNORE INTO ratings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [(e["ticker"], e["adr"], e["date"], e["firm"], e["to"], e["from"], e["action"],
          collected_on) for e in events])
    con.commit()
    return con.total_changes - before


def seed(con: sqlite3.Connection, path: Path) -> int:
    """Importa um events.json congelado ({ticker: [eventos]}) de um experimento."""
    data = json.loads(path.read_text(encoding="utf-8"))
    events = [{**e, "ticker": t} for t, evs in data.items() for e in evs]
    return insert(con, events, f"seed:{path.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=Path, help="events.json congelado para importar antes")
    args = parser.parse_args()
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    import yfinance as yf

    con = connect()
    if args.seed:
        print(f"seed: {seed(con, args.seed)} eventos importados de {args.seed}")
    today = datetime.now().date().isoformat()
    for ticker, adrs in ADRS.items():
        for adr in adrs:
            try:
                rows = rows_from_frame(ticker, adr, yf.Ticker(adr).upgrades_downgrades)
            except Exception as e:  # rede ou mudança na API: segue com os outros
                print(f"{ticker} ({adr}): erro {type(e).__name__}: {e}", file=sys.stderr)
                continue
            print(f"{ticker:7s} {adr:6s} {len(rows):4d} no Yahoo, {insert(con, rows, today):3d} novos")
    total, first, last = con.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM ratings").fetchone()
    print(f"base: {total} eventos, {first[:10]} a {last[:10]} -> {DB_PATH}")


if __name__ == "__main__":
    main()
