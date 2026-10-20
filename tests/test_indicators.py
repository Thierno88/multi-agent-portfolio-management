"""Testes dos indicadores técnicos (retornos, volatilidade, SMA, RSI, MACD, força relativa)."""

import numpy as np
import pandas as pd
import pytest

from portfolio_agents import indicators as ind


def series(values):
    return pd.Series(values, index=pd.bdate_range("2024-01-01", periods=len(values)), dtype=float)


def test_split_adjust_keeps_last_price_real():
    idx = pd.bdate_range("2024-01-01", periods=4)
    df = pd.DataFrame(
        {"open": [20, 20, 10, 10], "high": [20, 20, 10, 10], "low": [20, 20, 10, 10],
         "close": [20.0, 20, 10, 10], "volume": [100.0, 100, 200, 200], "split": [0, 0, 2.0, 0]},
        index=idx,
    )
    adj = ind.split_adjust(df)
    assert adj["close"].tolist() == [10.0, 10.0, 10.0, 10.0]
    assert adj["volume"].tolist() == [200.0, 200.0, 200.0, 200.0]


def test_period_return():
    close = series([100, 105, 110, 121])
    assert ind.period_return(close, 1) == pytest.approx(0.1)
    assert ind.period_return(close, 3) == pytest.approx(0.21)
    assert np.isnan(ind.period_return(close, 4))


def test_volatility_zero_for_constant_growth():
    close = series(100 * 1.01 ** np.arange(30))
    assert ind.volatility(close, 21) == pytest.approx(0, abs=1e-12)


def test_volatility_known_value():
    # Log-retornos alternando +a e -a: desvio-padrão amostral conhecido.
    a = 0.01
    log_prices = np.cumsum([0] + [a, -a] * 11)
    close = series(np.exp(log_prices))
    expected = np.std([a, -a] * 11, ddof=1) * np.sqrt(252)
    assert ind.volatility(close, 22) == pytest.approx(expected)


def test_sma():
    assert ind.sma(series([1, 2, 3, 4]), 2).tolist()[1:] == [1.5, 2.5, 3.5]


def test_rsi_bounds():
    assert ind.rsi(series(range(1, 40))).iloc[-1] == 100
    assert ind.rsi(series(range(40, 1, -1))).iloc[-1] == pytest.approx(0)
    assert ind.rsi(series([10] * 30)).iloc[-1] == 50


def test_rsi_insufficient_data_is_nan():
    assert ind.rsi(series(range(10))).isna().all()


def test_macd_zero_for_constant_price():
    m = ind.macd(series([50] * 60))
    assert (m.abs() < 1e-12).all().all()


def test_last_cross():
    assert ind.last_cross(series([-1, -1, -1, 1, 1]), 5) == "bullish"
    assert ind.last_cross(series([1, 1, -1, -1]), 5) == "bearish"
    assert ind.last_cross(series([1, 1, 1, 1]), 5) is None
    assert ind.last_cross(series([-1, 1, 1, 1, 1, 1, 1, 1]), 3) is None


def test_relative_strength():
    stock = series([100, 110, 121])
    bench = series([100, 100, 105])
    assert ind.relative_strength(stock, bench, 2) == pytest.approx(0.21 - 0.05)
