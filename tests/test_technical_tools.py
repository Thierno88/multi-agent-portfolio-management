"""Testes das ferramentas do agente técnico (snapshot, preços recentes, run_tool) com dados falsos."""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from portfolio_agents.tools import technical

AS_OF = date(2024, 6, 3)


def fake_ohlcv(ticker, as_of_date, lookback_days):
    idx = pd.bdate_range("2022-01-03", "2024-12-31", name="date")
    rng = np.random.default_rng(0 if ticker == "PETR4" else 1)
    close = 30 * np.exp(np.cumsum(rng.normal(0, 0.02, len(idx))))
    df = pd.DataFrame(
        {"open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
         "volume": 1e6, "split": 0.0},
        index=idx,
    )
    df = df[df.index < pd.Timestamp(as_of_date)]
    return df[df.index >= pd.Timestamp(as_of_date) - pd.Timedelta(days=lookback_days)]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(technical, "get_ohlcv", fake_ohlcv)


def test_snapshot_is_complete_and_json_serializable():
    snap = technical.get_technical_snapshot("PETR4", AS_OF)
    json.dumps(snap)
    assert snap["last_trading_date"] < AS_OF.isoformat()
    for section in ("returns", "volatility_annualized", "sma", "macd_12_26_9",
                    "relative_strength_vs_ibov"):
        values = {k: v for k, v in snap[section].items() if k != "cross_last_5d"}
        assert None not in values.values(), section
    assert 0 <= snap["rsi_14"] <= 100


def test_recent_prices_point_in_time_and_capped():
    out = technical.get_recent_prices("PETR4", AS_OF, days=500)
    assert len(out["bars"]) == technical.MAX_RECENT_DAYS
    assert all(b["date"] < AS_OF.isoformat() for b in out["bars"])


def test_run_tool_injects_as_of_date():
    out = technical.run_tool("get_recent_prices", {"ticker": "PETR4", "days": 3}, AS_OF)
    assert out["as_of_date"] == AS_OF.isoformat()
    assert len(out["bars"]) == 3
    with pytest.raises(ValueError):
        technical.run_tool("unknown", {}, AS_OF)


def test_tool_schemas_match_handlers():
    assert {t["name"] for t in technical.TOOLS} == set(technical._HANDLERS)
