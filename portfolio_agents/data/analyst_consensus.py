"""Base do consenso de analistas (SQLite): schema e a comparação "novo vs. já gravado".

Arquivo próprio (config.CONSENSUS_DB_PATH), separado da base fundamentalista: esta
cresce a cada coleta (scripts/update_consensus.py), a outra fica congelada.

Tabelas:
  consensus_monthly    (ticker, month)        contagens strong_buy..strong_sell do mês
  consensus_snapshots  (ticker, collected_on) consenso do dia: recommendation_key/mean,
                                              nº de analistas, preços-alvo, preço

Regras da comparação (merge_monthly), com o mês da coleta = mês atual:
  - (ticker, month) que não está na base         -> insere ("new");
    final = 1 se o mês já acabou, 0 se é o mês atual (ainda pode mudar);
  - mês aberto (final = 0) e a coleta é do mesmo mês -> atualiza se mudou ("updated");
  - mês aberto e ele já acabou                   -> grava o valor final ("finalized");
  - mês fechado (final = 1)                      -> nunca é alterado; se o Yahoo agora
    diz outra coisa, conta como conflito ("conflict") e mantém o gravado
    (point-in-time: vale o que se sabia quando o mês fechou).
Fotografias (add_snapshots): uma por ticker por dia; a que já existe não é regravada.
"""

import sqlite3
from datetime import date
from pathlib import Path

import pandas as pd

from portfolio_agents import config

COUNTS = ("strong_buy", "buy", "hold", "sell", "strong_sell")

SCHEMA = """
CREATE TABLE IF NOT EXISTS consensus_monthly (
    ticker TEXT, month TEXT,                       -- month = AAAA-MM
    strong_buy INTEGER, buy INTEGER, hold INTEGER, sell INTEGER, strong_sell INTEGER,
    n_analysts INTEGER,
    final INTEGER,                                  -- 1 = mês encerrado, não muda mais
    first_seen TEXT, last_seen TEXT,                -- datas de coleta (AAAA-MM-DD)
    PRIMARY KEY (ticker, month)
);
CREATE TABLE IF NOT EXISTS consensus_snapshots (
    ticker TEXT, collected_on TEXT,
    recommendation_key TEXT,                        -- strong_buy | buy | hold | underperform | sell
    recommendation_mean REAL,                       -- 1 = compra forte ... 5 = venda forte
    n_analysts INTEGER,
    target_mean REAL, target_median REAL, target_high REAL, target_low REAL,
    current_price REAL,
    PRIMARY KEY (ticker, collected_on)
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Abre (e cria, se preciso) a base do consenso."""
    path = Path(path or config.CONSENSUS_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def _month(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def merge_monthly(con: sqlite3.Connection, rows: pd.DataFrame, collected_on: date) -> dict:
    """Compara as contagens mensais coletadas com a base e grava só o que é novo/mudou."""
    stats = {"new": 0, "updated": 0, "finalized": 0, "unchanged": 0, "conflict": 0}
    current, today = _month(collected_on), collected_on.isoformat()
    for r in rows.itertuples(index=False):
        counts = tuple(int(getattr(r, c)) for c in COUNTS)
        closed = int(r.month < current)
        stored = con.execute(
            f"SELECT {', '.join(COUNTS)}, final FROM consensus_monthly WHERE ticker=? AND month=?",
            (r.ticker, r.month)).fetchone()
        if stored is None:
            con.execute("INSERT INTO consensus_monthly VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (r.ticker, r.month, *counts, int(r.n_analysts), closed, today, today))
            stats["new"] += 1
            continue
        same = tuple(stored[:5]) == counts
        if stored[5]:  # mês fechado: nunca muda
            stats["unchanged" if same else "conflict"] += 1
            continue
        if not closed and same:
            stats["unchanged"] += 1
            continue
        con.execute(
            f"UPDATE consensus_monthly SET {', '.join(f'{c}=?' for c in COUNTS)}, "
            "n_analysts=?, final=?, last_seen=? WHERE ticker=? AND month=?",
            (*counts, int(r.n_analysts), closed, today, r.ticker, r.month))
        stats["finalized" if closed else "updated"] += 1
    con.commit()
    return stats


def add_snapshots(con: sqlite3.Connection, snapshots: list[dict]) -> dict:
    """Grava as fotografias do dia que ainda não estão na base."""
    stats = {"new": 0, "existing": 0}
    for s in snapshots:
        cols = list(s)
        cur = con.execute(
            f"INSERT OR IGNORE INTO consensus_snapshots ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})", [s[c] for c in cols])
        stats["new" if cur.rowcount else "existing"] += 1
    con.commit()
    return stats


def summary(con: sqlite3.Connection) -> dict:
    """Tamanho da base: tickers, meses, fotografias e período coberto."""
    m = con.execute("SELECT COUNT(DISTINCT ticker), COUNT(*), MIN(month), MAX(month), "
                    "SUM(final) FROM consensus_monthly").fetchone()
    s = con.execute("SELECT COUNT(*), COUNT(DISTINCT collected_on), MIN(collected_on), "
                    "MAX(collected_on) FROM consensus_snapshots").fetchone()
    return {"monthly": {"tickers": m[0], "rows": m[1], "first": m[2], "last": m[3],
                        "final": m[4] or 0},
            "snapshots": {"rows": s[0], "days": s[1], "first": s[2], "last": s[3]}}
