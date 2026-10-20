"""Dividendos e splits por ticker (yfinance).

O Yahoo corrige os valores de dividendos por splits posteriores, como faz
com os preços. Revertemos isso para guardar o valor realmente pago por ação
na época (mesma lógica de data/prices.py).
"""

import pandas as pd
import yfinance as yf

from portfolio_agents.data.prices import split_factor, to_yahoo_symbol


def _to_dates(index: pd.DatetimeIndex) -> pd.Index:
    if index.tz is not None:
        index = index.tz_localize(None)
    return index.normalize()


def unadjust_dividends(dividends: pd.Series, splits: pd.Series) -> pd.Series:
    """Desfaz a correção por splits posteriores a cada data ex."""
    if dividends.empty or splits.empty:
        return dividends
    events = pd.concat([dividends.rename("div"), splits.rename("split")], axis=1, sort=True)
    events["split"] = events["split"].fillna(0.0)
    factor = split_factor(events["split"])
    real = events["div"] * factor
    return real[events["div"].notna()]


def fetch_actions(ticker: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(dividends, splits) do ticker em formato de tabela. Vazios se o Yahoo não tiver."""
    t = yf.Ticker(to_yahoo_symbol(ticker))
    div = t.dividends
    spl = t.splits
    div.index = _to_dates(div.index)
    spl.index = _to_dates(spl.index)
    div = div.groupby(level=0).sum()
    spl = spl.groupby(level=0).prod()
    real = unadjust_dividends(div, spl)
    dividends = pd.DataFrame({
        "ticker": ticker, "ex_date": real.index.strftime("%Y-%m-%d"), "value": real.values,
    })
    splits = pd.DataFrame({
        "ticker": ticker, "date": spl.index.strftime("%Y-%m-%d"), "ratio": spl.values,
    })
    return dividends, splits
