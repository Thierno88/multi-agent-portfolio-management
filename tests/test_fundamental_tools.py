"""Testes das ferramentas do agente fundamentalista com um banco sintético (sem internet)."""

import json
from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data import db
from portfolio_agents.tools import fundamental as tools

AS_OF = date(2024, 6, 3)
YEARS = range(2012, 2024)  # 12 exercícios; o de 2023 é entregue em 2024-03-01


def _accounts(cnpj, year, eps=1.0):
    period = f"{year}-12-31"
    rows = [("DRE", "3.01", "Receita", 1000e6), ("DRE", "3.03", "Bruto", 400e6),
            ("DRE", "3.05", "EBIT", 200e6), ("DRE", "3.11", "Lucro", 100e6),
            ("DRE", "3.99.01.01", "ON", eps), ("BPA", "1.01", "AC", 500e6),
            ("BPA", "1.01.01", "Caixa", 50e6), ("BPP", "2.01", "PC", 200e6),
            ("BPP", "2.02.01", "Emprestimos", 100e6), ("BPP", "2.03", "PL", 800e6),
            ("DFC_MI", "6.01", "FCO", 150e6), ("DFC_MI", "6.02.01", "Imobilizado", -40e6),
            ("DVA", "7.04.01", "Depreciação", -30e6)]
    return [{"cnpj": cnpj, "doc_type": "DFP", "dt_refer": period, "versao": 1, "ordem": "ULTIMO",
             "period_end": period, "statement": s, "code": c, "description": d, "value": v}
            for s, c, d, v in rows]


@pytest.fixture(autouse=True)
def fake_base(tmp_path, monkeypatch):
    con = db.connect(tmp_path / "f.db")
    db.upsert(con, "companies", pd.DataFrame({
        "cnpj": ["A", "B"], "name": ["Alfa S.A.", "Banco Beta"], "sector": ["Máquinas", "Bancos"],
        "is_financial": [0, 1]}))
    db.upsert(con, "tickers", pd.DataFrame({"ticker": ["ALFA3", "BETA4"], "cnpj": ["A", "B"],
                                             "last_ref_year": 2026}))
    db.upsert(con, "universe", pd.DataFrame({"year": 2024, "ticker": ["ALFA3", "BETA4"], "rank": [1, 2]}))
    filings, accounts = [], []
    for y in YEARS:
        for cnpj in ("A", "B"):
            filings.append({"cnpj": cnpj, "doc_type": "DFP", "dt_refer": f"{y}-12-31", "versao": 1,
                            "dt_receb": f"{y + 1}-03-01"})
            accounts += _accounts(cnpj, y)
    # exercício 2024 entregue DEPOIS da data: não pode aparecer
    filings.append({"cnpj": "A", "doc_type": "DFP", "dt_refer": "2024-12-31", "versao": 1,
                    "dt_receb": "2025-03-01"})
    accounts += _accounts("A", 2024, eps=99.0)
    db.upsert(con, "filings", pd.DataFrame(filings))
    db.upsert(con, "accounts", pd.DataFrame(accounts))
    db.upsert(con, "selic", pd.DataFrame({"date": ["2014-01-01", "2024-05-09"], "rate": [0.10, 0.105]}))
    db.upsert(con, "dividends", pd.DataFrame({
        "ticker": "ALFA3", "ex_date": [f"{y}-05-01" for y in range(2010, 2025)], "value": 0.5}))
    monkeypatch.setattr(tools, "_connection", lambda: con)
    monkeypatch.setattr(tools.quotes, "decision_price",
                        lambda t, d: {"price": 10.0, "date": d.isoformat(), "source": "open"})
    tools.load_context.cache_clear()
    yield
    tools.load_context.cache_clear()


def test_checklist_is_complete_and_json_serializable():
    out = tools.get_graham_checklist("ALFA3", AS_OF)
    json.dumps(out)
    assert len(out["criteria"]) == 7
    assert out["latest_filing"]["fiscal_year_end"] == "2023-12-31"  # 2024 ainda não publicado
    assert out["selic"]["rate"] == 0.105
    assert out["decision_price"] == {"value": 10.0, "date": "2024-06-03", "type": "open"}


def test_checklist_values():
    crit = {c["name"]: c for c in tools.get_graham_checklist("ALFA3", AS_OF)["criteria"]}
    assert crit["earnings_stability"]["status"] == "pass"   # 10 anos de lucro
    assert crit["current_ratio"]["value"] == 2.5             # 500 / 200
    assert crit["pe_ratio"]["value"] == 10.0                 # 10 / LPA médio 1.0
    assert crit["pe_ratio"]["status"] == "pass"              # limite max(1/0,105 = 9,5; piso 10) = 10
    assert crit["pe_ratio"]["threshold"] == 10.0
    assert crit["eps_growth"]["status"] == "fail"            # LPA estável


def test_snapshot_point_in_time_and_shares_from_eps():
    snap = tools.get_fundamental_snapshot("ALFA3", AS_OF)
    json.dumps(snap)
    assert snap["valuation"]["eps_last_3y"] == {"2021": 1.0, "2022": 1.0, "2023": 1.0}
    # sem tabela shares: ações = lucro / LPA = 100 mi -> patrimônio/ação = 800 mi / 100 mi
    assert snap["valuation"]["book_value_per_share"] == 8.0
    assert snap["balance_sheet"]["net_debt"] == 50.0       # (0 + 100) - 50, em R$ milhões


def test_financial_company():
    crit = tools.get_graham_checklist("BETA4", AS_OF)["criteria"]
    assert {c["status"] for c in crit} == {"not_applicable"}
    snap = tools.get_fundamental_snapshot("BETA4", AS_OF)
    assert "balance_sheet" not in snap and "note" in snap


def test_history_capped():
    out = tools.get_financial_history("ALFA3", AS_OF, years=50)
    assert len(out["years"]) == tools.MAX_HISTORY_YEARS
    assert out["years"][-1]["fiscal_year_end"] == "2023-12-31"


def test_unknown_ticker_raises():
    with pytest.raises(ValueError):
        tools.get_graham_checklist("NADA3", AS_OF)


def test_profile_changes_checklist_thresholds():
    cons = tools.run_tool("get_graham_checklist", {"ticker": "ALFA3"}, AS_OF, profile="conservador")
    aggr = tools.run_tool("get_graham_checklist", {"ticker": "ALFA3"}, AS_OF, profile="arrojado")
    assert (cons["risk_profile"], aggr["risk_profile"]) == ("conservador", "arrojado")
    pe = {d["risk_profile"]: {c["name"]: c for c in d["criteria"]}["pe_ratio"] for d in (cons, aggr)}
    assert pe["conservador"]["threshold"] == 10.0   # max(1/0,105 = 9,5; piso 10)
    assert pe["arrojado"]["threshold"] == 15.0      # max(1,5/0,105 = 14,3; piso 15)
    assert "groups" in cons["summary"]
    # perfil só vale para o checklist; as outras ferramentas o ignoram
    tools.run_tool("get_fundamental_snapshot", {"ticker": "ALFA3"}, AS_OF, profile="arrojado")


def test_run_tool_and_schemas():
    out = tools.run_tool("get_financial_history", {"ticker": "ALFA3", "years": 2}, AS_OF)
    assert out["as_of_date"] == "2024-06-03" and len(out["years"]) == 2
    assert {t["name"] for t in tools.TOOLS} == set(tools._HANDLERS)
    with pytest.raises(ValueError):
        tools.run_tool("inexistente", {}, AS_OF)
