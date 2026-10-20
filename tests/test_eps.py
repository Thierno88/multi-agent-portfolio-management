"""LPA por classe e escala do número de ações (sem internet)."""

from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data import db, eps, store


def acc(rows):
    return pd.DataFrame(rows, columns=["period_end", "code", "description", "value"])


# Formato real da Vale: .01 é PNA (zerado), .02 é ON.
VALE = acc([
    ("2023-12-31", "3.99", "Lucro por Ação", 0.0),
    ("2023-12-31", "3.99.01", "Lucro Básico por Ação", 0.0),
    ("2023-12-31", "3.99.01.01", "PNA", 0.0),
    ("2023-12-31", "3.99.01.02", "ON", 9.15),
    ("2023-12-31", "3.99.02.02", "ON", 9.10),  # diluído: ignorado
])


def test_ticker_class():
    assert eps.ticker_class("VALE3") == "ON"
    assert eps.ticker_class("PETR4") == "PN"
    assert eps.ticker_class("USIM5") == "PNA"
    assert eps.ticker_class("TAEE11") == "UNIT"
    assert eps.ticker_class("XPTO") is None


@pytest.mark.parametrize("text,expected", [  # formatos reais encontrados no FCA
    ("1 ON / 2 PN", {"ON": 1, "PN": 2}),
    ("1 ON + 2 PNs", {"ON": 1, "PN": 2}),
    ("1 KLBN3 + 4 KLBN4", {"ON": 1, "PN": 4}),
    ("1 ação ordinária e 4 ações preferenciais", {"ON": 1, "PN": 4}),
    (None, None),
    ("sem composição", None),
    ("1 ON + 2 XYZ", None),  # termo desconhecido: não adivinha
])
def test_parse_unit_composition(text, expected):
    assert eps.parse_unit_composition(text) == expected


def test_eps_class_comes_from_description_not_code():
    table = eps.eps_by_class(VALE)
    assert table.to_dict("records") == [{"period_end": "2023-12-31", "share_class": "ON", "eps": 9.15}]
    assert eps.eps_for_class(table, "ON").tolist() == [9.15]


def test_total_eps_used_when_no_class_breakdown():
    table = eps.eps_by_class(acc([
        ("2022-12-31", "3.99", "Lucro por Ação", 0.0),
        ("2022-12-31", "3.99.01", "Lucro Básico por Ação", 2.5),
    ]))
    assert table["share_class"].tolist() == ["ALL"]
    assert eps.eps_for_class(table, "PN").tolist() == [2.5]  # fallback para ALL


def test_pna_falls_back_to_generic_pn():
    # Usiminas: ticker USIM5 é PNA, mas a empresa informa o LPA como "PN".
    table = eps.eps_by_class(acc([
        ("2023-12-31", "3.99.01.01", "ON", 1.08),
        ("2023-12-31", "3.99.01.02", "PN", 1.19),
    ]))
    assert eps.eps_for_class(table, "PNA").tolist() == [1.19]
    assert eps.eps_for_class(table, "PNB").tolist() == [1.19]


def test_exact_class_preferred_over_generic():
    table = eps.eps_by_class(acc([
        ("2023-12-31", "3.99.01.01", "PNA", 2.0),
        ("2023-12-31", "3.99.01.02", "PN", 9.0),
    ]))
    assert eps.eps_for_class(table, "PNA").tolist() == [2.0]


def test_unit_eps_sums_components():
    table = eps.eps_by_class(acc([
        ("2023-12-31", "3.99.01.01", "ON", 1.0),
        ("2023-12-31", "3.99.01.02", "PN", 1.1),
    ]))
    unit = eps.eps_for_class(table, "UNIT", {"ON": 1, "PN": 2})
    assert unit.tolist() == pytest.approx([3.2])
    assert eps.eps_for_class(table, "UNIT", None).empty


def test_net_income_prefers_controlling_shareholders():
    income = eps.net_income(acc([
        ("2023-12-31", "3.11", "Consolidado", 120.0),
        ("2023-12-31", "3.11.01", "Controladores", 100.0),
        ("2022-12-31", "3.11", "Consolidado", 80.0),
    ]))
    assert income.to_dict() == {"2023-12-31": 100.0, "2022-12-31": 80.0}


@pytest.mark.parametrize("implied,reported,expected", [
    (731e6, 731e6, "ok"),
    (731e6, 731_481, "x1000"),       # caso real (Arteris): ações em milhares
    (12_449e6, 3_137e6, "mismatch"), # LPA diferente por classe
    (None, 1e6, "unverified"),
    (1e6, 0, "unverified"),
])
def test_scale_check(implied, reported, expected):
    assert eps.scale_check(implied, reported) == expected


@pytest.mark.parametrize("equity,shares,expected", [
    (70e9, 1.65e9, "ok_bvps"),        # Telefônica: ~R$ 42 por ação
    (70e9, 1.65e6, "x1000_bvps"),     # mesmas ações em milhares: R$ 42 mil por ação
    (-5e9, 1e9, "unverified"),        # patrimônio negativo: não dá para julgar
    (70e9, 0, "unverified"),
])
def test_scale_check_bvps(equity, shares, expected):
    assert eps.scale_check_bvps(equity, shares) == expected


def test_infer_unverified():
    s = pd.Series({"2020": "x1000", "2021": "unverified", "2022": "x1000"})
    assert eps.infer_unverified(s).tolist() == ["x1000", "x1000_inferred", "x1000"]
    mixed = pd.Series({"2020": "ok", "2021": "unverified", "2022": "x1000"})
    assert eps.infer_unverified(mixed).tolist() == ["ok", "unverified", "x1000"]


# ------------------------------------------------------------------ store.annual_eps


@pytest.fixture
def con(tmp_path):
    con = db.connect(tmp_path / "t.db")
    db.upsert(con, "companies", pd.DataFrame({"cnpj": ["V", "T"], "name": ["Vale", "Tele"],
                                               "sector": "x", "is_financial": 0}))
    db.upsert(con, "tickers", pd.DataFrame({"ticker": ["VALE3", "VIVT3"], "cnpj": ["V", "T"],
                                             "last_ref_year": 2026}))
    db.upsert(con, "filings", pd.DataFrame({
        "cnpj": ["V", "T", "T"], "doc_type": "DFP", "dt_refer": ["2023-12-31", "2019-12-31", "2023-12-31"],
        "versao": 1, "dt_receb": ["2024-02-20", "2020-02-20", "2024-02-20"]}))
    rows = [("V", "2023-12-31", r.code, r.description, r.value) for r in VALE.itertuples()]
    rows += [("T", "2019-12-31", "3.11", "Lucro", 5e9), ("T", "2023-12-31", "3.11", "Lucro", 6e9)]
    db.upsert(con, "accounts", pd.DataFrame([
        {"cnpj": c, "doc_type": "DFP", "dt_refer": d, "versao": 1, "ordem": "ULTIMO", "period_end": d,
         "statement": "DRE", "code": code, "description": desc, "value": v}
        for c, d, code, desc, v in rows]))
    # Telefônica: não informa LPA; ações só em 2023 (escala já verificada).
    db.upsert(con, "shares", pd.DataFrame({
        "cnpj": ["T"], "doc_type": "DFP", "dt_refer": ["2023-12-31"], "versao": 1,
        "total_shares": [1.65e9], "total_treasury": [0.0], "scale_check": ["ok"]}))
    return con


def test_annual_eps_reported_by_class(con):
    out = store.annual_eps(con, "VALE3", date(2024, 3, 1))
    assert out[["eps", "source"]].values.tolist() == [[9.15, "reported"]]
    assert out["available_since"].tolist() == ["2024-02-20"]


def test_annual_eps_computed_when_not_reported(con):
    out = store.annual_eps(con, "VIVT3", date(2024, 3, 1)).set_index("period_end")
    assert out.loc["2023-12-31", "source"] == "computed"
    assert out.loc["2023-12-31", "eps"] == pytest.approx(6e9 / 1.65e9)
    assert "2019-12-31" not in out.index  # sem ações em 2019: fica de fora


def test_annual_eps_respects_as_of_date(con):
    assert store.annual_eps(con, "VALE3", date(2024, 2, 20)).empty
