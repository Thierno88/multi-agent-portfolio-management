"""Testes dos preços (data/prices.py): reversão de splits do Yahoo e filtro point-in-time."""

from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data import prices


def make_df(start="2024-01-01", periods=10):
    idx = pd.bdate_range(start, periods=periods, name="date")
    df = pd.DataFrame({c: range(periods) for c in prices.COLUMNS}, index=idx, dtype=float)
    df["split"] = 0.0
    return df


def test_to_yahoo_symbol():
    assert prices.to_yahoo_symbol("PETR4") == "PETR4.SA"
    assert prices.to_yahoo_symbol("^BVSP") == "^BVSP"
    assert prices.to_yahoo_symbol("AAPL.US") == "AAPL.US"


def test_split_factor_uses_only_later_events():
    split = pd.Series([0, 0, 2.0, 0, 0.5, 0])
    assert prices.split_factor(split).tolist() == [1.0, 1.0, 0.5, 0.5, 1.0, 1.0]


def test_unadjust_splits_restores_traded_prices():
    # Desdobramento 2:1 no 3º pregão: preço real 20 -> 10. Yahoo mostra 10 em tudo.
    idx = pd.bdate_range("2024-01-01", periods=4, name="date")
    yahoo = pd.DataFrame(
        {"open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 200.0,
         "split": [0, 0, 2.0, 0]},
        index=idx,
    )
    real = prices.unadjust_splits(yahoo)
    assert real["close"].tolist() == [20.0, 20.0, 10.0, 10.0]
    assert real["volume"].tolist() == [100.0, 100.0, 200.0, 200.0]


def test_filter_before_excludes_as_of_date():
    df = make_df()
    out = prices.filter_before(df, date(2024, 1, 5))
    assert out.index.max() == pd.Timestamp("2024-01-04")
    assert (out.index < pd.Timestamp("2024-01-05")).all()


def test_get_ohlcv_applies_lookback_and_point_in_time(monkeypatch):
    df = make_df(periods=30)
    monkeypatch.setattr(prices, "load_history", lambda ticker, as_of_date: df)
    out = prices.get_ohlcv("PETR4", date(2024, 1, 31), lookback_days=10)
    assert out.index.min() >= pd.Timestamp("2024-01-21")
    assert out.index.max() < pd.Timestamp("2024-01-31")


@pytest.mark.network
def test_download_history_returns_real_prices():
    # MGLU3 teve grupamento 10:1 em 27/05/2024: antes disso o preço real era ~R$ 1-2.
    df = prices.download_history("MGLU3")
    assert list(df.columns) == prices.COLUMNS
    assert df.index.tz is None
    assert df.loc["2024-05-24", "close"] < 3
    assert df.loc["2024-05-27", "close"] > 10
