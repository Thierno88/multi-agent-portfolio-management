"""Preço de decisão: o preço observável no momento em que o agente decide.

A decisão acontece DURANTE o pregão do dia `as_of_date`, não após o fechamento:

- backtest: abertura de `as_of_date` (primeiro preço do pregão; com dados
  diários é o único preço intradiário observável no passado). Se não houve
  pregão nesse dia, usa o último fechamento anterior.
- live: cotação do momento pelo Yahoo (~15 min de atraso na B3).

É a ÚNICA informação do próprio dia `as_of_date` que os agentes recebem; todo
o resto (indicadores, balanços) usa só dados anteriores. Preços reais, sem
ajuste por dividendos (ver data/prices.py).
"""

from datetime import date

import pandas as pd
import yfinance as yf

from portfolio_agents import config
from portfolio_agents.data.prices import load_history, to_yahoo_symbol


def price_from_history(history: pd.DataFrame, as_of_date: date) -> dict | None:
    """Abertura de as_of_date; sem pregão nesse dia, último fechamento anterior."""
    day = pd.Timestamp(as_of_date)
    if day in history.index and history.loc[day, "open"] > 0:
        return {"price": float(history.loc[day, "open"]), "date": as_of_date.isoformat(),
                "source": "open"}
    before = history[history.index < day]
    if before.empty:
        return None
    return {"price": float(before["close"].iloc[-1]), "date": before.index[-1].date().isoformat(),
            "source": "previous_close"}


def live_price(ticker: str) -> dict | None:
    info = yf.Ticker(to_yahoo_symbol(ticker)).fast_info
    price = info.get("last_price") or info.get("lastPrice")
    if not price:
        return None
    return {"price": float(price), "date": date.today().isoformat(), "source": "live"}


def decision_price(ticker: str, as_of_date: date, mode: str | None = None) -> dict | None:
    """{'price', 'date', 'source'} ou None se não houver preço (ticker é descartado)."""
    mode = mode or config.PRICE_MODE
    try:
        if mode == "live":
            return live_price(ticker)
        return price_from_history(load_history(ticker, as_of_date), as_of_date)
    except Exception:  # ticker sem dados no Yahoo: tratado como sem preço
        return None
