"""Selic (meta do Copom) via API SGS do Banco Central.

A API aceita no máximo 10 anos por consulta em séries diárias, então
buscamos em janelas.
"""

from datetime import date

import pandas as pd

from portfolio_agents import config
from portfolio_agents.data.sources.http import get_json

MAX_WINDOW_YEARS = 10


def year_windows(start_year: int, end: date) -> list[tuple[date, date]]:
    """Janelas [início, fim] de até 10 anos cobrindo start_year..end."""
    windows = []
    year = start_year
    while year <= end.year:
        last = min(date(year + MAX_WINDOW_YEARS - 1, 12, 31), end)
        windows.append((date(year, 1, 1), last))
        year += MAX_WINDOW_YEARS
    return windows


def parse_sgs(records: list[dict]) -> pd.DataFrame:
    """[{'data': 'dd/mm/aaaa', 'valor': '13.75'}] -> DataFrame(date ISO, rate fração)."""
    df = pd.DataFrame(records)
    if df.empty:
        return pd.DataFrame(columns=["date", "rate"])
    return pd.DataFrame({
        "date": pd.to_datetime(df["data"], format="%d/%m/%Y").dt.strftime("%Y-%m-%d"),
        "rate": df["valor"].astype(float) / 100,
    })


def fetch_selic(start_year: int = config.SELIC_START_YEAR, end: date | None = None) -> pd.DataFrame:
    end = end or date.today()
    url = config.BCB_SGS_URL.format(series=config.SELIC_SERIES)
    parts = [
        parse_sgs(get_json(url, {
            "formato": "json",
            "dataInicial": a.strftime("%d/%m/%Y"),
            "dataFinal": b.strftime("%d/%m/%Y"),
        }))
        for a, b in year_windows(start_year, end)
    ]
    return pd.concat(parts).drop_duplicates("date").sort_values("date", ignore_index=True)
