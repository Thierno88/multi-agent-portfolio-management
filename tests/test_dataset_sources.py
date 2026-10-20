"""Testes dos leitores de fontes (sem internet): B3, Banco Central, CVM, Yahoo."""

import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data.sources import b3, bcb, cvm, yahoo


# ------------------------------------------------------------------ B3


def cotahist_line(date="20240531", bdi="02", ticker="PETR4", mercado="010",
                  name="PETROBRAS", especi="PN      N2", close=3879, trades=80199,
                  volume=207642995800):
    """Monta uma linha de 245 posições no layout oficial do COTAHIST."""
    line = [" "] * 245

    def put(start, end, text):  # posições 1-based, inclusivas
        text = str(text)
        assert len(text) <= end - start + 1
        line[start - 1:start - 1 + len(text)] = text

    put(1, 2, "01")
    put(3, 10, date)
    put(11, 12, bdi)
    put(13, 24, ticker.ljust(12))
    put(25, 27, mercado)
    put(28, 39, name.ljust(12))
    put(40, 49, especi.ljust(10))
    put(109, 121, str(close).zfill(13))
    put(148, 152, str(trades).zfill(5))
    put(171, 188, str(volume).zfill(18))
    return "".join(line)


def test_parse_line_stock():
    row = b3.parse_line(cotahist_line())
    assert row == {"date": "2024-05-31", "ticker": "PETR4", "name": "PETROBRAS",
                   "close": 38.79, "trades": 80199, "volume": 2076429958.0}


@pytest.mark.parametrize("kwargs", [
    {"bdi": "96"},                 # fracionário
    {"mercado": "070"},            # opções
    {"especi": "CI"},              # fundo/ETF
    {"especi": "DRN"},             # BDR
    {"especi": "DIR PN"},          # direito de subscrição
])
def test_parse_line_rejects_non_stocks(kwargs):
    assert b3.parse_line(cotahist_line(**kwargs)) is None


def test_parse_line_accepts_units_and_classes():
    for especi in ("UNT     N2", "PNA", "ON  ED  NM", "ON"):
        assert b3.parse_line(cotahist_line(especi=especi)) is not None


def test_parse_line_ignores_header():
    assert b3.parse_line("00COTAHIST.2024" + " " * 230) is None


def test_monthly_liquidity_counts_sessions():
    lines = [
        cotahist_line(date="20240102", ticker="AAAA3", especi="ON", volume=100),
        cotahist_line(date="20240103", ticker="AAAA3", especi="ON", volume=300),
        cotahist_line(date="20240103", ticker="BBBB4", volume=50),
    ]
    liq = b3.monthly_liquidity(lines).set_index("ticker")
    assert liq.loc["AAAA3", "volume"] == 4.0
    assert liq.loc["AAAA3", "sessions_traded"] == 2
    assert liq.loc["BBBB4", "sessions_traded"] == 1
    assert (liq["sessions_total"] == 2).all()


# ------------------------------------------------------------------ Banco Central


def test_year_windows_respect_10_year_limit():
    w = bcb.year_windows(2000, date(2026, 10, 17))
    assert w == [(date(2000, 1, 1), date(2009, 12, 31)),
                 (date(2010, 1, 1), date(2019, 12, 31)),
                 (date(2020, 1, 1), date(2026, 10, 17))]


def test_parse_sgs():
    df = bcb.parse_sgs([{"data": "04/01/2021", "valor": "2.00"}, {"data": "02/01/2024", "valor": "11.75"}])
    assert df["date"].tolist() == ["2021-01-04", "2024-01-02"]
    assert df["rate"].tolist() == pytest.approx([0.02, 0.1175])


# ------------------------------------------------------------------ CVM


def cvm_csv(rows: list[dict]) -> bytes:
    return pd.DataFrame(rows).to_csv(sep=";", index=False).encode("latin1")


def stmt_row(cnpj, code, value, escala="MIL", ordem="ÚLTIMO", desc="x", fim="2023-12-31"):
    return {"CNPJ_CIA": cnpj, "DT_REFER": "2023-12-31", "VERSAO": "2", "DENOM_CIA": "X",
            "CD_CVM": "1", "GRUPO_DFP": "g", "MOEDA": "REAL", "ESCALA_MOEDA": escala,
            "ORDEM_EXERC": ordem, "DT_INI_EXERC": "2023-01-01", "DT_FIM_EXERC": fim,
            "CD_CONTA": code, "DS_CONTA": desc, "VL_CONTA": str(value), "ST_CONTA_FIXA": "S"}


def test_parse_statement_scales_values_but_not_eps():
    df = pd.DataFrame([
        stmt_row("A", "3.11", 125166000),          # lucro em milhares
        stmt_row("A", "3.99.01.01", 9.57),         # LPA: já em R$/ação
        stmt_row("A", "3.04", 1),                  # conta não pedida
        stmt_row("B", "3.11", 1),                  # empresa fora do universo
        stmt_row("A", "3.01", 5, escala="UNIDADE"),
    ])
    out = cvm.parse_statement(df, "DRE", {"A"}).set_index("code")
    assert out.loc["3.11", "value"] == 125_166_000_000
    assert out.loc["3.99.01.01", "value"] == 9.57
    assert out.loc["3.01", "value"] == 5
    assert "3.04" not in out.index
    assert set(out["ordem"]) == {"ULTIMO"}


def test_parse_dfp_zip_falls_back_to_individual():
    buf = io.BytesIO()
    index = [{"CNPJ_CIA": c, "DT_REFER": "2023-12-31", "VERSAO": v, "DENOM_CIA": "X", "CD_CVM": "1",
              "CATEG_DOC": "DFP", "ID_DOC": "1", "DT_RECEB": d, "LINK_DOC": ""}
             for c, v, d in [("A", "1", "2024-03-08"), ("A", "2", "2024-03-25"), ("B", "1", "2024-03-01")]]
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("dfp_cia_aberta_2023.csv", cvm_csv(index))
        zf.writestr("dfp_cia_aberta_DRE_con_2023.csv", cvm_csv([stmt_row("A", "3.11", 10)]))
        zf.writestr("dfp_cia_aberta_DRE_ind_2023.csv",
                    cvm_csv([stmt_row("A", "3.11", 999), stmt_row("B", "3.11", 20)]))
    with zipfile.ZipFile(buf) as zf:
        parts = cvm.parse_dfp_zip(zf, 2023, {"A", "B"})
    acc = parts["accounts"].set_index("cnpj")["value"]
    assert acc["A"] == 10_000      # consolidado, não o individual
    assert acc["B"] == 20_000      # sem consolidado: individual
    assert len(parts["filings"]) == 3
    assert parts["shares"].empty   # anos antigos não têm composição do capital


def test_parse_fca_keeps_only_listed_stocks():
    vm = pd.DataFrame([
        {"CNPJ_Companhia": "A", "Valor_Mobiliario": "Ações Preferenciais", "Codigo_Negociacao": "petr4",
         "Data_Inicio_Negociacao": "2018-05-14", "Data_Fim_Negociacao": None},
        {"CNPJ_Companhia": "A", "Valor_Mobiliario": "Debêntures", "Codigo_Negociacao": "PETR16",
         "Data_Inicio_Negociacao": None, "Data_Fim_Negociacao": None},
        {"CNPJ_Companhia": "B", "Valor_Mobiliario": "Ações Ordinárias", "Codigo_Negociacao": None,
         "Data_Inicio_Negociacao": None, "Data_Fim_Negociacao": None},
    ])
    geral = pd.DataFrame([
        {"CNPJ_Companhia": "A", "Data_Referencia": "2024-01-01", "Versao": "1", "Codigo_CVM": "9512",
         "Nome_Empresarial": "PETROBRAS", "Setor_Atividade": "Petróleo e Gás"},
        {"CNPJ_Companhia": "C", "Data_Referencia": "2024-01-01", "Versao": "1", "Codigo_CVM": "1",
         "Nome_Empresarial": "BANCO", "Setor_Atividade": "Bancos"},
    ])
    tickers, companies = cvm.parse_fca(vm, geral, 2024)
    assert tickers["ticker"].tolist() == ["PETR4"]
    comp = cvm.consolidate_companies(companies).set_index("cnpj")
    assert comp.loc["C", "is_financial"] == 1 and comp.loc["A", "is_financial"] == 0


# ------------------------------------------------------------------ Yahoo


def test_unadjust_dividends_reverts_later_splits():
    idx = pd.to_datetime(["2023-01-10", "2024-06-01"])
    div = pd.Series([1.0, 1.0], index=idx)          # Yahoo: já corrigido pelo grupamento
    splits = pd.Series([0.1], index=pd.to_datetime(["2024-05-27"]))  # grupamento 10:1
    real = yahoo.unadjust_dividends(div, splits)
    assert real.tolist() == pytest.approx([0.1, 1.0])
