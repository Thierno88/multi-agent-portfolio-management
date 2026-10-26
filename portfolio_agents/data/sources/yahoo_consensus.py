"""Consenso de analistas do Yahoo Finance (yfinance), para ações da B3.

Duas leituras por ticker:
  - recommendations: contagem mensal strongBuy / buy / hold / sell / strongSell dos
    últimos 4 meses, com `period` relativo ao mês da coleta ("0m" = mês atual,
    "-1m" = mês anterior...). parse_trend converte em mês absoluto (AAAA-MM).
  - info: o consenso de HOJE — recommendationKey, recommendationMean (1 = compra forte
    ... 5 = venda forte), nº de analistas e preços-alvo.

Fonte não oficial: o Yahoo pode mudar ou cortar os dados; por isso cada coleta é
gravada na base (data/consensus.py) e o histórico é construído por nós.
"""

from datetime import date

import pandas as pd
import yfinance as yf

from portfolio_agents.data.prices import to_yahoo_symbol

TREND_COLUMNS = {"strongBuy": "strong_buy", "buy": "buy", "hold": "hold",
                 "sell": "sell", "strongSell": "strong_sell"}
INFO_FIELDS = {"recommendationKey": "recommendation_key",
               "recommendationMean": "recommendation_mean",
               "numberOfAnalystOpinions": "n_analysts",
               "targetMeanPrice": "target_mean", "targetMedianPrice": "target_median",
               "targetHighPrice": "target_high", "targetLowPrice": "target_low",
               "currentPrice": "current_price"}


def month_offset(collected_on: date, months_back: int) -> str:
    """Mês (AAAA-MM) `months_back` meses antes do mês de `collected_on`."""
    index = collected_on.year * 12 + collected_on.month - 1 - months_back
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def parse_trend(df: pd.DataFrame | None, ticker: str, collected_on: date) -> pd.DataFrame:
    """recommendations do yfinance -> linhas (ticker, month, contagens, n_analysts)."""
    cols = ["ticker", "month", *TREND_COLUMNS.values(), "n_analysts"]
    if df is None or df.empty or "period" not in df:
        return pd.DataFrame(columns=cols)
    out = df.rename(columns=TREND_COLUMNS)
    out["months_back"] = -out["period"].str.rstrip("m").astype(int)
    out["month"] = out["months_back"].map(lambda k: month_offset(collected_on, k))
    out["ticker"] = ticker
    for c in TREND_COLUMNS.values():
        out[c] = out[c].fillna(0).astype(int)
    out["n_analysts"] = out[list(TREND_COLUMNS.values())].sum(axis=1)
    out = out[out["n_analysts"] > 0]  # mês sem nenhum analista não é informação
    return out[cols].reset_index(drop=True)


def parse_info(info: dict | None, ticker: str, collected_on: date) -> dict | None:
    """info do yfinance -> fotografia do consenso de hoje (None se não há analistas)."""
    info = info or {}
    row = {"ticker": ticker, "collected_on": collected_on.isoformat(),
           **{dst: info.get(src) for src, dst in INFO_FIELDS.items()}}
    if not row["n_analysts"] or row["recommendation_mean"] is None:
        return None
    return row


def fetch(ticker: str, collected_on: date | None = None) -> tuple[pd.DataFrame, dict | None]:
    """(contagens mensais, fotografia de hoje) de `ticker`; vazios se o Yahoo não tiver."""
    collected_on = collected_on or date.today()
    t = yf.Ticker(to_yahoo_symbol(ticker))
    trend = parse_trend(t.recommendations, ticker, collected_on)
    snapshot = parse_info(t.info, ticker, collected_on)
    return trend, snapshot
