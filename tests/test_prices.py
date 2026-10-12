from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data import prices


def make_df(start="2024-01-01", periods=10):
    idx = pd.bdate_range(start, periods=periods, name="date")
    return pd.DataFrame({c: range(periods) for c in prices.COLUMNS}, index=idx, dtype=float)


def test_to_yahoo_symbol():
    assert prices.to_yahoo_symbol("PETR4") == "PETR4.SA"
    assert prices.to_yahoo_symbol("^BVSP") == "^BVSP"
    assert prices.to_yahoo_symbol("AAPL.US") == "AAPL.US"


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
def test_download_history_petr4():
    df = prices.download_history("PETR4")
    assert list(df.columns) == prices.COLUMNS
    assert df.index.tz is None
