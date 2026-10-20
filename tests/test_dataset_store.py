"""Testes do universo, do mapeamento e das consultas point-in-time (sem internet)."""

from datetime import date

import pandas as pd
import pytest

from portfolio_agents.data import db, mapping, store, universe


# ------------------------------------------------------------------ universo


def liq(rows):
    return pd.DataFrame(rows, columns=["ticker", "month", "volume", "sessions_traded", "sessions_total"])


def test_universe_ranks_by_volume_and_filters_presence():
    data = liq([
        ("BIG3", "2023-01", 900, 10, 10), ("BIG3", "2023-02", 900, 10, 10),
        ("MID4", "2023-01", 500, 10, 10), ("MID4", "2023-02", 500, 10, 10),
        ("GAP3", "2023-01", 5000, 10, 10),  # sem negócio em fevereiro: presença 50%
        ("NEW3", "2024-01", 9999, 10, 10),  # ano seguinte: não pode influenciar 2024
    ])
    u = universe.build_universe(data, 2024, size=5, min_presence=0.95)
    assert u["ticker"].tolist() == ["BIG3", "MID4"]
    assert u["rank"].tolist() == [1, 2]
    assert u.set_index("ticker").loc["BIG3", "avg_daily_volume"] == 90


def test_universe_respects_size():
    data = liq([(f"T{i:03d}", "2023-01", i, 10, 10) for i in range(60)])
    assert len(universe.build_universe(data, 2024, size=50)) == 50


# ------------------------------------------------------------------ mapeamento


def test_map_tickers_sources():
    fca = pd.DataFrame({
        "ticker": ["PETR4", "PETR3", "ABCD3", "ABCD4"],
        "cnpj": ["P", "P", "X", "Y"],          # raiz ABCD ambígua (2 CNPJs)
        "last_ref_year": [2026, 2026, 2026, 2026],
    })
    manual = pd.DataFrame({"ticker": ["OLDX3"], "cnpj": ["O"], "note": ["fechou capital"]})
    out = mapping.map_tickers(["PETR4", "PETR11", "ABCD11", "OLDX3", "ZZZZ3"], fca, manual)
    out = out.set_index("ticker")
    assert out.loc["PETR4", "map_source"] == "fca"
    assert out.loc["PETR11", "map_source"] == "root" and out.loc["PETR11", "cnpj"] == "P"
    assert pd.isna(out.loc["ABCD11", "cnpj"])   # raiz ambígua não é mapeada
    assert out.loc["OLDX3", "map_source"] == "manual"
    assert pd.isna(out.loc["ZZZZ3", "cnpj"])


# ------------------------------------------------------------------ store (point-in-time)


@pytest.fixture
def con(tmp_path):
    con = db.connect(tmp_path / "test.db")
    db.upsert(con, "selic", pd.DataFrame({"date": ["2020-12-01", "2021-01-04"], "rate": [0.02, 0.02]}))
    db.upsert(con, "filings", pd.DataFrame({
        "cnpj": "P", "doc_type": "DFP",
        "dt_refer": ["2022-12-31", "2023-12-31", "2023-12-31"],
        "versao": [1, 1, 2],
        "dt_receb": ["2023-03-01", "2024-03-08", "2024-03-25"],
    }))
    db.upsert(con, "accounts", pd.DataFrame({
        "cnpj": "P", "doc_type": "DFP",
        "dt_refer": ["2022-12-31", "2023-12-31", "2023-12-31"],
        "versao": [1, 2, 2],
        "ordem": ["ULTIMO", "ULTIMO", "PENULTIMO"],
        "period_end": ["2022-12-31", "2023-12-31", "2022-12-31"],
        "statement": "DRE", "code": "3.11", "description": "Lucro",
        "value": [189e9, 125e9, 188e9],  # comparativo reapresentado no DFP seguinte
    }))
    db.upsert(con, "dividends", pd.DataFrame({
        "ticker": "PETR4", "ex_date": ["2024-03-01", "2024-06-03"], "value": [1.0, 2.0]}))
    return con


def test_selic_at_uses_strictly_previous_day(con):
    assert store.selic_at(con, date(2021, 1, 4)) == 0.02   # vem de 2020-12-01
    assert store.selic_at(con, date(2020, 12, 1)) is None


def test_filing_visible_from_first_delivery(con):
    before = store.annual_accounts(con, "P", date(2024, 3, 8))
    after = store.annual_accounts(con, "P", date(2024, 3, 9))
    assert before["period_end"].tolist() == ["2022-12-31"]
    assert after["period_end"].tolist() == ["2022-12-31", "2023-12-31"]
    assert after.set_index("period_end").loc["2023-12-31", "available_since"] == "2024-03-08"


def test_own_filing_preferred_over_comparative(con):
    acc = store.annual_accounts(con, "P", date(2025, 1, 1)).set_index("period_end")
    assert acc.loc["2022-12-31", "value"] == 189e9


def test_comparative_fills_year_without_own_filing(con):
    con.execute("DELETE FROM accounts WHERE ordem = 'ULTIMO' AND period_end = '2022-12-31'")
    acc = store.annual_accounts(con, "P", date(2025, 1, 1)).set_index("period_end")
    assert acc.loc["2022-12-31", "value"] == 188e9
    assert acc.loc["2022-12-31", "available_since"] == "2024-03-08"  # só com o DFP seguinte


def test_dividends_before_as_of(con):
    assert store.dividends(con, "PETR4", date(2024, 6, 3))["value"].tolist() == [1.0]


def test_empty_company_returns_empty(con):
    assert store.annual_accounts(con, "NOPE", date(2025, 1, 1)).empty
