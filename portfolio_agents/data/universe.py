"""Universo investível anual: IBrX-50 aproximado.

O universo do ano Y são os papéis mais negociados (volume financeiro) durante
o ano Y-1, com negócio em pelo menos 95% dos pregões. Usa só o passado.
"""

import pandas as pd

from portfolio_agents import config


def build_universe(
    liquidity: pd.DataFrame,
    year: int,
    size: int = config.UNIVERSE_SIZE,
    min_presence: float = config.UNIVERSE_MIN_PRESENCE,
) -> pd.DataFrame:
    """Top `size` de `year` a partir da liquidez mensal de `year - 1`."""
    prev = liquidity[liquidity["month"].str.startswith(str(year - 1))]
    if prev.empty:
        return pd.DataFrame(columns=["year", "ticker", "rank", "avg_daily_volume", "presence"])
    # Pregões do ano = soma, por mês, do total de pregões da bolsa (não do papel):
    # um papel sem negócio num mês inteiro precisa contar como ausente.
    year_sessions = prev.groupby("month")["sessions_total"].max().sum()
    agg = prev.groupby("ticker").agg(volume=("volume", "sum"), traded=("sessions_traded", "sum"))
    agg["avg_daily_volume"] = agg["volume"] / year_sessions
    agg["presence"] = agg["traded"] / year_sessions
    eligible = agg[agg["presence"] >= min_presence]
    top = eligible.sort_values("avg_daily_volume", ascending=False).head(size).reset_index()
    top["rank"] = range(1, len(top) + 1)
    top["year"] = year
    return top[["year", "ticker", "rank", "avg_daily_volume", "presence"]]
