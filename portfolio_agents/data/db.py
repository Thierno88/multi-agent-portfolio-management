"""Banco SQLite da base fundamentalista: schema e helpers de leitura/escrita.

O SQLite vem com o Python (módulo sqlite3): não há servidor nem instalação.
Datas são guardadas como texto ISO (AAAA-MM-DD), que ordena corretamente.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

from portfolio_agents import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS selic (
    date TEXT PRIMARY KEY,          -- data de vigência
    rate REAL NOT NULL              -- fração ao ano (0.1375 = 13,75%)
);
CREATE TABLE IF NOT EXISTS liquidity (
    ticker TEXT, month TEXT,        -- month = AAAA-MM
    name TEXT,                      -- nome resumido no COTAHIST
    volume REAL,                   -- volume financeiro no mês (R$)
    sessions_traded INTEGER,        -- pregões com negócio no papel
    sessions_total INTEGER,         -- pregões do mês na bolsa
    PRIMARY KEY (ticker, month)
);
CREATE TABLE IF NOT EXISTS universe (
    year INTEGER, ticker TEXT, rank INTEGER,
    avg_daily_volume REAL, presence REAL,
    PRIMARY KEY (year, ticker)
);
CREATE TABLE IF NOT EXISTS tickers (
    ticker TEXT, cnpj TEXT, security_type TEXT,
    first_ref_year INTEGER, last_ref_year INTEGER,  -- anos do FCA em que aparece
    trading_start TEXT, trading_end TEXT,
    map_source TEXT,                -- fca | root (raiz do ticker) | manual
    unit_composition TEXT,          -- units: ex. "1 ON / 4 PN" (FCA)
    PRIMARY KEY (ticker, cnpj)
);
CREATE TABLE IF NOT EXISTS companies (
    cnpj TEXT PRIMARY KEY, cd_cvm TEXT, name TEXT, sector TEXT,
    is_financial INTEGER
);
CREATE TABLE IF NOT EXISTS filings (
    cnpj TEXT, doc_type TEXT, dt_refer TEXT, versao INTEGER,
    dt_receb TEXT,                  -- data de entrega à CVM (point-in-time)
    PRIMARY KEY (cnpj, doc_type, dt_refer, versao)
);
CREATE TABLE IF NOT EXISTS accounts (
    cnpj TEXT, doc_type TEXT, dt_refer TEXT, versao INTEGER,
    ordem TEXT,                     -- ULTIMO (exercício do documento) | PENULTIMO (comparativo)
    period_end TEXT, statement TEXT, code TEXT, description TEXT,
    value REAL,                     -- em R$ (ou R$/ação nas contas 3.99)
    PRIMARY KEY (cnpj, doc_type, dt_refer, ordem, statement, code)
);
CREATE TABLE IF NOT EXISTS shares (
    cnpj TEXT, doc_type TEXT, dt_refer TEXT, versao INTEGER,
    on_shares REAL, pn_shares REAL, total_shares REAL,
    on_treasury REAL, pn_treasury REAL, total_treasury REAL,
    scale_check TEXT,               -- ok | x1000 [_inferred | _bvps] | mismatch | unverified (ver data/eps.py)
    PRIMARY KEY (cnpj, doc_type, dt_refer)
);
CREATE TABLE IF NOT EXISTS dividends (
    ticker TEXT, ex_date TEXT, value REAL,  -- R$ por ação, preço não ajustado
    PRIMARY KEY (ticker, ex_date)
);
CREATE TABLE IF NOT EXISTS splits (
    ticker TEXT, date TEXT, ratio REAL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS build_log (
    step TEXT PRIMARY KEY, finished_at TEXT, details TEXT
);
"""


# Colunas adicionadas depois da 1ª versão do schema: (tabela, coluna, tipo).
# CREATE TABLE IF NOT EXISTS não altera tabelas existentes; isto as atualiza.
MIGRATIONS = [
    ("tickers", "unit_composition", "TEXT"),
    ("shares", "scale_check", "TEXT"),
]


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Abre (e cria, se preciso) o banco com o schema."""
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    for table, column, kind in MIGRATIONS:
        existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    con.commit()
    return con


def upsert(con: sqlite3.Connection, table: str, df: pd.DataFrame) -> int:
    """Insere linhas substituindo as de mesma chave primária. Retorna nº de linhas."""
    if df.empty:
        return 0
    cols = list(df.columns)
    sql = f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
    rows = df.astype(object).where(df.notna(), None).itertuples(index=False, name=None)
    con.executemany(sql, rows)
    con.commit()
    return len(df)


def read(con: sqlite3.Connection, sql: str, params: tuple | list = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


def log_step(con: sqlite3.Connection, step: str, details: str = "") -> None:
    """Registra quando cada etapa da construção terminou (rastreabilidade)."""
    con.execute(
        "INSERT OR REPLACE INTO build_log VALUES (?, ?, ?)",
        (step, datetime.now().isoformat(timespec="seconds"), details),
    )
    con.commit()
