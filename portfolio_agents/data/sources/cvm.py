"""CVM Dados Abertos:   (ticker -> empresa) e DFP (demonstrações anuais).

Arquivos ZIP com CSVs (separador ';', codificação latin1), um ZIP por ano.
Lemos os CSVs direto do ZIP e guardamos só o recorte necessário.

Observações verificadas nos arquivos (ver docs/dataset.md):
- FCA só preenche Codigo_Negociacao a partir de 2018.
- O índice do DFP lista TODAS as versões entregues (com DT_RECEB), mas os
  demonstrativos trazem só a versão mais recente.
- Valores com ESCALA_MOEDA = MIL estão em milhares, exceto o LPA (3.99), que
  já está em R$ por ação.
"""

import re
import unicodedata
import zipfile

import pandas as pd

from portfolio_agents import config
from portfolio_agents.data.sources.http import download

STOCK_TYPES = {"Ações Ordinárias", "Ações Preferenciais", "Units"}


def _read_csv(zf: zipfile.ZipFile, name: str) -> pd.DataFrame | None:
    if name not in zf.namelist():
        return None
    with zf.open(name) as f:
        return pd.read_csv(f, sep=";", encoding="latin1", dtype=str)


def _strip_accents(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


# ----------------------------------------------------------------- FCA


def parse_fca(vm: pd.DataFrame, geral: pd.DataFrame, year: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """valor_mobiliario + geral de um ano -> (tickers, companies) desse ano."""
    vm = vm[vm["Valor_Mobiliario"].isin(STOCK_TYPES) & vm["Codigo_Negociacao"].notna()]
    tickers = pd.DataFrame({
        "ticker": vm["Codigo_Negociacao"].str.strip().str.upper(),
        "cnpj": vm["CNPJ_Companhia"],
        "security_type": vm["Valor_Mobiliario"],
        "ref_year": year,
        "trading_start": vm["Data_Inicio_Negociacao"],
        "trading_end": vm["Data_Fim_Negociacao"],
        "unit_composition": vm.get("Composicao_BDR_Unit"),
    })
    latest = geral.sort_values(["Data_Referencia", "Versao"]).drop_duplicates("CNPJ_Companhia", keep="last")
    companies = pd.DataFrame({
        "cnpj": latest["CNPJ_Companhia"],
        "cd_cvm": latest["Codigo_CVM"],
        "name": latest["Nome_Empresarial"],
        "sector": latest["Setor_Atividade"],
        "ref_year": year,
    })
    return tickers, companies


def fetch_fca_year(year: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    path = download(f"{config.CVM_BASE_URL}/FCA/DADOS/fca_cia_aberta_{year}.zip")
    try:
        with zipfile.ZipFile(path) as zf:
            vm = _read_csv(zf, f"fca_cia_aberta_valor_mobiliario_{year}.csv")
            geral = _read_csv(zf, f"fca_cia_aberta_geral_{year}.csv")
        return parse_fca(vm, geral, year)
    finally:
        path.unlink(missing_ok=True)


def consolidate_tickers(yearly: pd.DataFrame) -> pd.DataFrame:
    """Une os anos do FCA em uma linha por (ticker, cnpj)."""
    g = yearly.sort_values("ref_year").groupby(["ticker", "cnpj"])
    return pd.DataFrame({
        "security_type": g["security_type"].last(),
        "first_ref_year": g["ref_year"].min(),
        "last_ref_year": g["ref_year"].max(),
        "trading_start": g["trading_start"].min(),
        "trading_end": g["trading_end"].last(),
        "unit_composition": g["unit_composition"].last(),
    }).reset_index()


def consolidate_companies(yearly: pd.DataFrame) -> pd.DataFrame:
    """Dados mais recentes de cada empresa + marcação de financeira pelo setor."""
    latest = yearly.sort_values("ref_year").drop_duplicates("cnpj", keep="last").copy()
    latest["is_financial"] = latest["sector"].isin(config.FINANCIAL_SECTORS).astype(int)
    return latest.drop(columns="ref_year").reset_index(drop=True)


# ----------------------------------------------------------------- DFP


def _code_matcher(patterns: list[str]):
    exact = {p for p in patterns if not p.startswith("^")}
    regexes = [re.compile(p) for p in patterns if p.startswith("^")]
    return lambda code: code in exact or any(r.match(code) for r in regexes)


def parse_statement(df: pd.DataFrame, statement: str, cnpjs: set[str]) -> pd.DataFrame:
    """Um CSV de demonstrativo -> linhas da tabela `accounts` (só contas e empresas pedidas)."""
    wanted = _code_matcher(config.CVM_ACCOUNTS[statement])
    df = df[df["CNPJ_CIA"].isin(cnpjs) & df["CD_CONTA"].map(wanted)]
    if df.empty:
        return pd.DataFrame()
    value = df["VL_CONTA"].astype(float)
    per_share = df["CD_CONTA"].str.startswith(config.CVM_PER_SHARE_PREFIX)
    scale = (df["ESCALA_MOEDA"].str.upper() == "MIL") & ~per_share
    return pd.DataFrame({
        "cnpj": df["CNPJ_CIA"],
        "doc_type": "DFP",
        "dt_refer": df["DT_REFER"],
        "versao": df["VERSAO"].astype(int),
        "ordem": df["ORDEM_EXERC"].map(lambda s: _strip_accents(s).upper()),
        "period_end": df["DT_FIM_EXERC"],
        "statement": statement,
        "code": df["CD_CONTA"],
        "description": df["DS_CONTA"],
        "value": value.where(~scale, value * 1000),
    })


def parse_filings(index: pd.DataFrame, cnpjs: set[str]) -> pd.DataFrame:
    df = index[index["CNPJ_CIA"].isin(cnpjs)]
    return pd.DataFrame({
        "cnpj": df["CNPJ_CIA"],
        "doc_type": df["CATEG_DOC"],
        "dt_refer": df["DT_REFER"],
        "versao": df["VERSAO"].astype(int),
        "dt_receb": df["DT_RECEB"],
    })


def parse_shares(df: pd.DataFrame, cnpjs: set[str]) -> pd.DataFrame:
    df = df[df["CNPJ_CIA"].isin(cnpjs)]
    num = lambda col: df[col].astype(float)
    return pd.DataFrame({
        "cnpj": df["CNPJ_CIA"], "doc_type": "DFP", "dt_refer": df["DT_REFER"],
        "versao": df["VERSAO"].astype(int),
        "on_shares": num("QT_ACAO_ORDIN_CAP_INTEGR"), "pn_shares": num("QT_ACAO_PREF_CAP_INTEGR"),
        "total_shares": num("QT_ACAO_TOTAL_CAP_INTEGR"),
        "on_treasury": num("QT_ACAO_ORDIN_TESOURO"), "pn_treasury": num("QT_ACAO_PREF_TESOURO"),
        "total_treasury": num("QT_ACAO_TOTAL_TESOURO"),
    })


def parse_dfp_zip(zf: zipfile.ZipFile, year: int, cnpjs: set[str]) -> dict[str, pd.DataFrame]:
    """Extrai filings, accounts e shares de um ZIP do DFP."""
    prefix = f"dfp_cia_aberta"
    accounts = []
    for statement in config.CVM_ACCOUNTS:
        con = _read_csv(zf, f"{prefix}_{statement}_con_{year}.csv")
        ind = _read_csv(zf, f"{prefix}_{statement}_ind_{year}.csv")
        parsed_con = parse_statement(con, statement, cnpjs) if con is not None else pd.DataFrame()
        # Empresa sem consolidado: usa o individual.
        have = set(parsed_con["cnpj"]) if not parsed_con.empty else set()
        parsed_ind = parse_statement(ind, statement, cnpjs - have) if ind is not None else pd.DataFrame()
        accounts += [parsed_con, parsed_ind]
    shares_csv = _read_csv(zf, f"{prefix}_composicao_capital_{year}.csv")
    return {
        "filings": parse_filings(_read_csv(zf, f"{prefix}_{year}.csv"), cnpjs),
        "accounts": pd.concat(accounts, ignore_index=True),
        "shares": parse_shares(shares_csv, cnpjs) if shares_csv is not None else pd.DataFrame(),
    }


def fetch_dfp_year(year: int, cnpjs: set[str]) -> dict[str, pd.DataFrame]:
    path = download(f"{config.CVM_BASE_URL}/DFP/DADOS/dfp_cia_aberta_{year}.zip")
    try:
        with zipfile.ZipFile(path) as zf:
            return parse_dfp_zip(zf, year, cnpjs)
    finally:
        path.unlink(missing_ok=True)
