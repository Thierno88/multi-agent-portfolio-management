"""Preços diários (OHLCV) reais, com filtro point-in-time.

Convenção: para uma decisão em `as_of_date`, só usamos pregões com data
estritamente anterior (o fechamento de D só é conhecido no fim de D).

O Yahoo devolve preços já corrigidos por desdobramentos/grupamentos, inclusive
os que aconteceram DEPOIS da data — isso é look-ahead. Aqui revertemos essa
correção para obter o preço realmente negociado em cada dia. A coluna `split`
guarda a razão do evento na data ex (0 quando não houve evento), para que a
camada de indicadores ajuste apenas pelos eventos já conhecidos.
"""

from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from portfolio_agents import config

COLUMNS = ["open", "high", "low", "close", "volume", "split"]
PRICE_COLUMNS = ["open", "high", "low", "close"]


def to_yahoo_symbol(ticker: str) -> str:
    """PETR4 -> PETR4.SA; índices (^BVSP) e símbolos já completos ficam iguais."""
    if ticker.startswith("^") or "." in ticker:
        return ticker
    return ticker + config.B3_SUFFIX


def split_factor(split: pd.Series) -> pd.Series:
    """Produto das razões de split com data posterior a cada linha.

    preço_corrigido = preço_real / fator  (convenção do Yahoo)
    """
    ratio = split.replace(0, 1.0)
    return ratio[::-1].cumprod()[::-1].shift(-1, fill_value=1.0)


def unadjust_splits(df: pd.DataFrame) -> pd.DataFrame:
    """Converte OHLCV corrigido por splits (Yahoo) em preços realmente negociados."""
    factor = split_factor(df["split"])
    out = df.copy()
    out[PRICE_COLUMNS] = df[PRICE_COLUMNS].mul(factor, axis=0)
    out["volume"] = df["volume"] / factor
    return out


def filter_before(df: pd.DataFrame, as_of_date: date) -> pd.DataFrame:
    """Mantém apenas linhas com índice estritamente anterior a `as_of_date`."""
    return df[df.index < pd.Timestamp(as_of_date)]


def download_history(ticker: str) -> pd.DataFrame:
    """Baixa todo o histórico diário do Yahoo com preços reais (sem ajuste)."""
    raw = yf.Ticker(to_yahoo_symbol(ticker)).history(period="max", auto_adjust=False)
    if raw.empty:
        raise ValueError(f"Sem dados no Yahoo para {ticker}")
    df = raw.rename(columns={"Stock Splits": "split"}).rename(columns=str.lower)
    df.index = df.index.tz_localize(None).normalize()
    df.index.name = "date"
    return unadjust_splits(df[COLUMNS])


def _cache_path(ticker: str):
    return config.CACHE_DIR / "prices" / f"{ticker.replace('^', '_')}.csv"


def load_history(ticker: str, as_of_date: date) -> pd.DataFrame:
    """Histórico completo via cache local; rebaixa se o cache não cobre `as_of_date`."""
    path = _cache_path(ticker)
    if path.exists():
        df = pd.read_csv(path, index_col="date", parse_dates=True)
        # Folga de 4 dias cobre fins de semana e feriados.
        if df.index.max() >= pd.Timestamp(as_of_date - timedelta(days=4)):
            return df
    df = download_history(ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path)
    return df


def get_ohlcv(
    ticker: str,
    as_of_date: date,
    lookback_days: int = config.DEFAULT_LOOKBACK_DAYS,
) -> pd.DataFrame:
    """OHLCV real de `ticker` na janela [as_of_date - lookback_days, as_of_date)."""
    df = filter_before(load_history(ticker, as_of_date), as_of_date)
    start = pd.Timestamp(as_of_date - timedelta(days=lookback_days))
    return df[df.index >= start]
