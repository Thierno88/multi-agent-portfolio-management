"""Séries históricas da B3 (COTAHIST): volume e presença por papel e mês.

Arquivo texto de largura fixa (245 bytes por linha), layout oficial em
docs/dataset.md. Lemos direto de dentro do ZIP, linha a linha, sem extrair:
o arquivo anual descompactado passa de centenas de MB.
"""

import re
import zipfile
from collections import defaultdict

import pandas as pd

from portfolio_agents import config
from portfolio_agents.data.sources.http import download

# Ações à vista em lote padrão: ON, PN, PNA..PNH e units. Exclui FIIs, ETFs,
# BDRs, direitos e recibos (outras especificações ou outros códigos BDI).
STOCK_SPEC = re.compile(r"^(ON|PN[A-H]?|UNT)\b")


def parse_line(line: str) -> dict | None:
    """Uma linha do COTAHIST -> dict, ou None se não for ação à vista em lote padrão."""
    if line[0:2] != "01":            # TIPREG: 00 header, 01 cotação, 99 trailer
        return None
    if line[10:12] != "02":          # CODBDI 02 = lote padrão
        return None
    if line[24:27] != "010":         # TPMERC 010 = mercado à vista
        return None
    if not STOCK_SPEC.match(line[39:49].strip()):  # ESPECI
        return None
    return {
        "date": f"{line[2:6]}-{line[6:8]}-{line[8:10]}",
        "ticker": line[12:24].strip(),
        "name": line[27:39].strip(),         # NOMRES (nome resumido da empresa)
        "close":int(line[108:121]) / 100,   # PREULT (2 casas decimais)
        "trades": int(line[147:152]),        # TOTNEG
        "volume": int(line[170:188]) / 100,  # VOLTOT (R$, 2 casas decimais)
    }


def monthly_liquidity(lines) -> pd.DataFrame:
    """Agrega linhas do COTAHIST em (ticker, mês): volume, pregões com negócio, pregões do mês."""
    volume = defaultdict(float)
    traded = defaultdict(set)
    sessions = defaultdict(set)
    names = {}
    for line in lines:
        row = parse_line(line)
        if row is None:
            continue
        month = row["date"][:7]
        key = (row["ticker"], month)
        volume[key] += row["volume"]
        traded[key].add(row["date"])
        sessions[month].add(row["date"])
        names[row["ticker"]] = row["name"]
    return pd.DataFrame(
        [
            {"ticker": t, "month": m, "name": names[t], "volume": v,
             "sessions_traded": len(traded[(t, m)]), "sessions_total": len(sessions[m])}
            for (t, m), v in volume.items()
        ],
        columns=["ticker", "month", "name", "volume", "sessions_traded", "sessions_total"],
    )


def iter_zip_lines(path):
    with zipfile.ZipFile(path) as zf:
        for name in zf.namelist():
            with zf.open(name) as f:
                for raw in f:
                    yield raw.decode("latin1")


def fetch_year_liquidity(year: int) -> pd.DataFrame:
    """Baixa o COTAHIST do ano, agrega por mês e apaga o ZIP."""
    path = download(config.COTAHIST_URL.format(year=year))
    try:
        return monthly_liquidity(iter_zip_lines(path))
    finally:
        path.unlink(missing_ok=True)
