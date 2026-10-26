"""Testes do gabarito (labels.py) e dos cenários (scenarios.py) a partir de uma base de consenso falsa."""

from datetime import date

import pandas as pd
import pytest

from evaluation import labels, scenarios
from portfolio_agents.data import analyst_consensus


def counts(sb=0, b=0, h=0, s=0, ss=0):
    return {"strong_buy": sb, "buy": b, "hold": h, "sell": s, "strong_sell": ss}


def test_mean_matches_yahoo_keys_from_first_collection():
    assert labels.recommendation_mean(counts(4, 8, 1)) == pytest.approx(23 / 13)
    assert labels.recommendation_mean(counts()) is None
    assert labels.label_from_mean(1.46) == "buy"      # PETR4 strong_buy
    assert labels.label_from_mean(2.33) == "buy"      # VALE3 (Yahoo: buy < 2,5)
    assert labels.label_from_mean(2.5) == "hold"
    assert labels.label_from_mean(3.77) == "sell"     # TAEE11 underperform


def test_analyst_score_scale():
    assert labels.analyst_score(1) == 1 and labels.analyst_score(3) == 0
    assert labels.analyst_score(5) == -1


def test_decision_date_is_last_weekday():
    assert scenarios.decision_date("2026-07") == date(2026, 7, 31)    # sexta
    assert scenarios.decision_date("2026-05") == date(2026, 5, 29)    # 31 é domingo


@pytest.fixture
def con(tmp_path):
    c = analyst_consensus.connect(tmp_path / "c.db")
    rows = pd.DataFrame([
        {"ticker": "PETR4", "month": "2026-08", **counts(4, 8, 1), "n_analysts": 13},
        {"ticker": "PETR4", "month": "2026-10", **counts(4, 8, 1), "n_analysts": 13},  # aberto
        {"ticker": "TAEE11", "month": "2026-08", **counts(0, 1, 3, 8, 1), "n_analysts": 13},
        {"ticker": "VALE3", "month": "2026-08", **counts(1, 2, 9), "n_analysts": 12},
    ])
    analyst_consensus.merge_monthly(c, rows, date(2026, 10, 26))
    return c


def test_build_uses_only_closed_months(con):
    built = scenarios.build(con)
    assert [s.id for s in built] == ["PETR4_2026-08", "TAEE11_2026-08", "VALE3_2026-08"]
    petr = built[0]
    assert petr.as_of_date == date(2026, 8, 31) and petr.label == "buy" and petr.n_analysts == 13
    assert [s.label for s in built] == ["buy", "sell", "hold"]
    assert scenarios.build(con, tickers=["VALE3"])[0].ticker == "VALE3"


def test_for_dates_uses_month_consensus_and_skips_weekends(con):
    days = [date(2026, 8, 24), date(2026, 8, 29), date(2026, 10, 5)]   # seg, sáb, mês aberto
    out = scenarios.for_dates(days, con)
    assert {s.id for s in out} == {"PETR4_2026-08-24", "TAEE11_2026-08-24", "VALE3_2026-08-24"}
    assert all(s.as_of_date == date(2026, 8, 24) and s.month == "2026-08" for s in out)
    assert scenarios.sample_tickers(out, 2, seed=0) == scenarios.sample_tickers(out, 2, seed=0)
    assert len(scenarios.sample_tickers(out, 2, seed=0)) == 2


def test_sample_is_stratified_and_reproducible(con):
    built = scenarios.build(con)
    two = scenarios.sample(built, 2, seed=0)
    assert len({s.label for s in two}) == 2                 # não pega 2 da mesma classe
    assert two == scenarios.sample(built, 2, seed=0)
    assert len(scenarios.sample(built, 10, seed=0)) == 3    # não passa do disponível
