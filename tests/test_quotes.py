"""Testes do preço de decisão (data/quotes.py): abertura do dia, fallback e modo live."""

from datetime import date

import pandas as pd

from portfolio_agents.data import quotes

HISTORY = pd.DataFrame(
    {"open": [10.0, 11.0], "close": [10.5, 11.5]},
    index=pd.to_datetime(["2024-05-31", "2024-06-03"]),
)


def test_uses_open_of_decision_day():
    assert quotes.price_from_history(HISTORY, date(2024, 6, 3)) == {
        "price": 11.0, "date": "2024-06-03", "source": "open"}


def test_non_trading_day_uses_previous_close():
    # 01/06/2024 foi sábado: último fechamento conhecido é o de 31/05
    assert quotes.price_from_history(HISTORY, date(2024, 6, 1)) == {
        "price": 10.5, "date": "2024-05-31", "source": "previous_close"}


def test_no_history_returns_none():
    assert quotes.price_from_history(HISTORY, date(2020, 1, 1)) is None


def test_decision_price_modes(monkeypatch):
    monkeypatch.setattr(quotes, "load_history", lambda t, d: HISTORY)
    monkeypatch.setattr(quotes, "live_price", lambda t: {"price": 12.0, "date": "x", "source": "live"})
    assert quotes.decision_price("WEGE3", date(2024, 6, 3), mode="backtest")["price"] == 11.0
    assert quotes.decision_price("WEGE3", date(2024, 6, 3), mode="live")["source"] == "live"


def test_decision_price_without_data_is_none(monkeypatch):
    def boom(t, d):
        raise ValueError("Sem dados no Yahoo")
    monkeypatch.setattr(quotes, "load_history", boom)
    assert quotes.decision_price("XXXX3", date(2024, 6, 3), mode="backtest") is None
