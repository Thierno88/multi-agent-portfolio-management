"""Indicadores técnicos determinísticos. Funções puras sobre pd.Series.

Janelas em pregões (dias úteis), não em dias corridos.
"""

import numpy as np
import pandas as pd

from portfolio_agents.data.prices import PRICE_COLUMNS, split_factor

TRADING_DAYS_PER_YEAR = 252


def split_adjust(df: pd.DataFrame) -> pd.DataFrame:
    """Ajusta OHLCV pelos splits presentes em `df`.

    Como `df` já foi filtrado por `as_of_date`, só entram eventos conhecidos na
    data — sem look-ahead. O último pregão fica igual ao preço real.
    """
    factor = split_factor(df["split"])
    out = df.copy()
    out[PRICE_COLUMNS] = df[PRICE_COLUMNS].div(factor, axis=0)
    out["volume"] = df["volume"] * factor
    return out


def period_return(close: pd.Series, periods: int) -> float:
    """Retorno simples dos últimos `periods` pregões."""
    if len(close) <= periods:
        return np.nan
    return close.iloc[-1] / close.iloc[-1 - periods] - 1


def volatility(close: pd.Series, window: int) -> float:
    """Volatilidade anualizada (desvio-padrão dos log-retornos diários)."""
    log_ret = np.log(close).diff().dropna()
    if len(log_ret) < window:
        return np.nan
    return log_ret.iloc[-window:].std() * np.sqrt(TRADING_DAYS_PER_YEAR)


def sma(close: pd.Series, window: int) -> pd.Series:
    return close.rolling(window).mean()


def rsi(close: pd.Series, window: int = 14) -> pd.Series:
    """RSI de Wilder (média exponencial com alpha = 1/window)."""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    # Sem perdas na janela: RSI = 100 (rs infinito); sem variação alguma: 50.
    out[(loss == 0) & (gain > 0)] = 100.0
    out[(loss == 0) & (gain == 0)] = 50.0
    return out


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """Linha MACD, linha de sinal e histograma."""
    line = close.ewm(span=fast, adjust=False).mean() - close.ewm(span=slow, adjust=False).mean()
    sig = line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "histogram": line - sig})


def last_cross(hist: pd.Series, lookback: int) -> str | None:
    """Cruzamento MACD x sinal nos últimos `lookback` pregões: 'bullish', 'bearish' ou None."""
    sign = np.sign(hist.dropna().iloc[-(lookback + 1):])
    changes = sign.diff().dropna()
    changes = changes[changes != 0]
    if changes.empty:
        return None
    return "bullish" if changes.iloc[-1] > 0 else "bearish"


def relative_strength(close: pd.Series, benchmark: pd.Series, periods: int) -> float:
    """Retorno do ativo menos retorno do benchmark nos mesmos `periods` pregões."""
    aligned = pd.concat([close, benchmark], axis=1, join="inner").dropna()
    if len(aligned) <= periods:
        return np.nan
    return period_return(aligned.iloc[:, 0], periods) - period_return(aligned.iloc[:, 1], periods)
