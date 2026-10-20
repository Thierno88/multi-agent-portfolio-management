"""Mapeamento ticker -> CNPJ.

O FCA da CVM só traz códigos de negociação a partir de 2018. Para tickers
anteriores usamos, em ordem:
  1. fca    — o ticker aparece no FCA;
  2. root   — outro ticker com a mesma raiz de 4 letras aparece no FCA com
              um único CNPJ (ex.: PETR3 herda de PETR4);
  3. manual — dataset/manual_ticker_map.csv (versionado, preenchido à mão).
O que sobrar vai para o relatório de não mapeados.
"""

from pathlib import Path

import pandas as pd

MANUAL_COLUMNS = ["ticker", "cnpj", "note"]


def load_manual(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=MANUAL_COLUMNS)
    return pd.read_csv(path, dtype=str, comment="#")


def map_tickers(tickers: list[str], fca: pd.DataFrame, manual: pd.DataFrame) -> pd.DataFrame:
    """tickers + tabela do FCA consolidada -> linhas (ticker, cnpj, map_source).

    Tickers sem mapeamento aparecem com cnpj = None e map_source = None.
    """
    direct = fca.sort_values("last_ref_year").drop_duplicates("ticker", keep="last")
    direct = dict(zip(direct["ticker"], direct["cnpj"]))
    roots = fca.assign(root=fca["ticker"].str[:4]).groupby("root")["cnpj"].unique()
    root_map = {r: c[0] for r, c in roots.items() if len(c) == 1}
    manual_map = dict(zip(manual["ticker"], manual["cnpj"]))

    rows = []
    for t in tickers:
        if t in manual_map:  # manual tem precedência: serve para corrigir erros
            rows.append((t, manual_map[t], "manual"))
        elif t in direct:
            rows.append((t, direct[t], "fca"))
        elif t[:4] in root_map:
            rows.append((t, root_map[t[:4]], "root"))
        else:
            rows.append((t, None, None))
    return pd.DataFrame(rows, columns=["ticker", "cnpj", "map_source"])
