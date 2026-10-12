"""Ferramentas do agente técnico: montam dados prontos para o LLM interpretar.

O LLM nunca calcula números — tudo aqui é determinístico. `as_of_date` é
injetado pelo orquestrador, nunca escolhido pelo LLM (evita look-ahead).
"""

import math
from datetime import date

import pandas as pd

from portfolio_agents import config, indicators as ind
from portfolio_agents.data.prices import get_ohlcv

# ~400 dias corridos cobrem 252 pregões (retorno 1 ano) e a SMA de 200.
SNAPSHOT_LOOKBACK_DAYS = 400
RETURN_WINDOWS = {"1d": 1, "5d": 5, "21d": 21, "63d": 63, "126d": 126, "252d": 252}
RS_WINDOWS = {"21d": 21, "63d": 63, "126d": 126}
VOL_WINDOWS = {"21d": 21, "63d": 63}
SMA_WINDOWS = (20, 50, 200)
MAX_RECENT_DAYS = 60


def _num(x, digits: int = 4):
    """Arredonda e troca NaN por None (JSON válido, menos tokens)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(float(x), digits)


def _load(ticker: str, as_of_date: date, lookback_days: int) -> pd.DataFrame:
    df = get_ohlcv(ticker, as_of_date, lookback_days)
    if df.empty:
        raise ValueError(f"Sem pregões de {ticker} antes de {as_of_date}")
    return ind.split_adjust(df)


def _price_section(df: pd.DataFrame) -> dict:
    last = df.iloc[-1]
    year = df.iloc[-ind.TRADING_DAYS_PER_YEAR:]
    avg_vol_20 = df["volume"].iloc[-20:].mean()
    return {
        "close": _num(last["close"], 2),
        "open": _num(last["open"], 2),
        "high": _num(last["high"], 2),
        "low": _num(last["low"], 2),
        "volume": int(last["volume"]),
        "high_52w": _num(year["high"].max(), 2),
        "low_52w": _num(year["low"].min(), 2),
        "pct_from_52w_high": _num(last["close"] / year["high"].max() - 1),
        "pct_from_52w_low": _num(last["close"] / year["low"].min() - 1),
        "avg_volume_20d": int(avg_vol_20),
        "volume_vs_avg_20d": _num(last["volume"] / avg_vol_20 - 1),
    }


def _sma_section(close: pd.Series) -> dict:
    out = {}
    for w in SMA_WINDOWS:
        value = ind.sma(close, w).iloc[-1]
        out[f"sma_{w}"] = _num(value, 2)
        out[f"close_vs_sma_{w}"] = _num(close.iloc[-1] / value - 1)
    return out


def _macd_section(close: pd.Series) -> dict:
    m = ind.macd(close)
    last = m.iloc[-1]
    return {
        "macd": _num(last["macd"]),
        "signal": _num(last["signal"]),
        "histogram": _num(last["histogram"]),
        "histogram_5d_ago": _num(m["histogram"].iloc[-6]) if len(m) > 5 else None,
        "cross_last_5d": ind.last_cross(m["histogram"], 5),
    }


def get_technical_snapshot(ticker: str, as_of_date: date) -> dict:
    """Resumo técnico de `ticker` com dados estritamente anteriores a `as_of_date`.

    Retornos, distâncias e volatilidades são frações (0.05 = 5%).
    """
    df = _load(ticker, as_of_date, SNAPSHOT_LOOKBACK_DAYS)
    bench = _load(config.BENCHMARK_TICKER, as_of_date, SNAPSHOT_LOOKBACK_DAYS)
    close = df["close"]
    splits = df.loc[df["split"] != 0, "split"]
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        "last_trading_date": df.index[-1].date().isoformat(),
        "n_trading_days": len(df),
        "price": _price_section(df),
        "returns": {k: _num(ind.period_return(close, n)) for k, n in RETURN_WINDOWS.items()},
        "volatility_annualized": {k: _num(ind.volatility(close, n)) for k, n in VOL_WINDOWS.items()},
        "sma": _sma_section(close),
        "rsi_14": _num(ind.rsi(close).iloc[-1], 2),
        "macd_12_26_9": _macd_section(close),
        "relative_strength_vs_ibov": {
            k: _num(ind.relative_strength(close, bench["close"], n)) for k, n in RS_WINDOWS.items()
        },
        "splits_in_window": {d.date().isoformat(): float(r) for d, r in splits.items()},
    }


def get_recent_prices(ticker: str, as_of_date: date, days: int = 20) -> dict:
    """Últimos `days` pregões (OHLCV) antes de `as_of_date`."""
    days = max(1, min(int(days), MAX_RECENT_DAYS))
    df = _load(ticker, as_of_date, lookback_days=days * 2 + 15).iloc[-days:]
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        "bars": [
            {
                "date": d.date().isoformat(),
                "open": _num(r["open"], 2),
                "high": _num(r["high"], 2),
                "low": _num(r["low"], 2),
                "close": _num(r["close"], 2),
                "volume": int(r["volume"]),
            }
            for d, r in df.iterrows()
        ],
    }


# Definições no formato da API da Anthropic (tool use).
TOOLS = [
    {
        "name": "get_technical_snapshot",
        "description": (
            "Returns a technical-analysis summary for a B3 stock using only data before the "
            "analysis date: last bar (OHLCV), 52-week range, returns (1d to 252d), annualized "
            "volatility, SMA 20/50/200 and distance from price, RSI(14), MACD(12,26,9) with "
            "recent crossover, and relative strength vs. the Ibovespa (stock return minus index "
            "return). Returns, distances and volatility are fractions (0.05 = 5%). Prices are "
            "actual traded prices in BRL, adjusted only for splits that happened before the "
            "analysis date. Call this first for any ticker you analyze."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "B3 ticker without suffix, e.g. PETR4."}
            },
            "required": ["ticker"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_recent_prices",
        "description": (
            "Returns the daily OHLCV bars for the last N trading sessions before the analysis "
            f"date (max {MAX_RECENT_DAYS}). Use it to inspect recent price action, gaps or "
            "volume spikes in more detail than the snapshot gives."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "B3 ticker without suffix, e.g. PETR4."},
                "days": {"type": "integer", "description": f"Number of sessions, 1 to {MAX_RECENT_DAYS}."},
            },
            "required": ["ticker", "days"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

_HANDLERS = {
    "get_technical_snapshot": get_technical_snapshot,
    "get_recent_prices": get_recent_prices,
}


def run_tool(name: str, tool_input: dict, as_of_date: date) -> dict:
    """Executa a ferramenta pedida pelo LLM, injetando `as_of_date`."""
    if name not in _HANDLERS:
        raise ValueError(f"Ferramenta desconhecida: {name}")
    return _HANDLERS[name](as_of_date=as_of_date, **tool_input)
