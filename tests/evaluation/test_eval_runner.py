"""Testes do executor (runner.py) e da análise do E1 com especialistas e master falsos."""

from datetime import date

import pytest

from evaluation import runner
from evaluation.experiments import e1_consistency as e1
from evaluation.scenarios import Scenario
from portfolio_agents import config, team
from portfolio_agents.contract import AgentOutput, MasterDecision
from portfolio_agents.user_profile import UserProfile

SCENARIO = Scenario(id="PETR4_2026-08", ticker="PETR4", month="2026-08",
                    as_of_date=date(2026, 8, 31), label="buy", analyst_mean=1.77,
                    analyst_score=0.62, n_analysts=13)
PROFILE = UserProfile("moderado", "equilibrado")


@pytest.fixture
def fakes(monkeypatch):
    calls = {"specialists": [], "master": 0}

    def spec(ticker, as_of_date, llm, profile, mode, repetition=None):
        calls["specialists"].append((ticker, mode, repetition))
        return AgentOutput(ticker=ticker, as_of_date=as_of_date.isoformat(), signal="buy",
                           confidence=0.7, rationale="r")

    signals = iter(["buy", "buy", "hold"] * 10)

    def decide(state, cons, llm, request=""):
        calls["master"] += 1
        d = MasterDecision(ticker=state.ticker, as_of_date=state.as_of_date.isoformat(),
                           signal=next(signals), confidence=0.6, rationale="m")
        d.agent_views = team.master.agent_views(state, cons, d.signal)  # como o master real
        return d

    monkeypatch.setattr(team, "SPECIALIST_RUNNERS", {a: spec for a in config.SPECIALISTS})
    monkeypatch.setattr(team.master, "decide", decide)
    for name in ("RUN_MODE", "PRICE_MODE", "NEWS_MODE"):   # set_run_mode muda os três
        monkeypatch.setattr(config, name, "live")
    return calls


def clients():
    return {a: object() for a in (*config.SPECIALISTS, "master")}


def test_master_only_freezes_once_and_resumes(fakes, tmp_path):
    out = tmp_path / "runs.jsonl"
    runner.run("e1", [SCENARIO], 3, clients(), PROFILE, "master_only", out, tmp_path / "frozen",
               log=lambda m: None)
    assert config.RUN_MODE == "backtest"                         # avaliação força backtest
    assert len(fakes["specialists"]) == 3 and fakes["master"] == 3   # 3 especialistas, 1 vez
    assert {m for _, m, _ in fakes["specialists"]} == {"backtest"}
    rows = runner.load_rows(out)
    assert [r["repetition"] for r in rows] == [0, 1, 2]
    assert rows[0]["score"] == pytest.approx(0.6) and rows[2]["score"] == 0
    assert rows[0]["label"] == "buy" and rows[0]["specialists"]["technical"] == "buy"
    # rodar de novo com mais repetições: só as novas são executadas, sem recongelar
    runner.run("e1", [SCENARIO], 5, clients(), PROFILE, "master_only", out, tmp_path / "frozen",
               log=lambda m: None)
    assert fakes["master"] == 5 and len(fakes["specialists"]) == 3
    assert len(runner.load_rows(out)) == 5


def test_parallel_pool_runs_every_repetition_once(fakes, tmp_path):
    out = tmp_path / "runs.jsonl"
    pool = [object(), object(), object()]
    runner.run("e1", [SCENARIO], 12, clients(), PROFILE, "master_only", out, tmp_path / "frozen",
               log=lambda m: None, master_pool=pool)
    reps = sorted(r["repetition"] for r in runner.load_rows(out))
    assert reps == list(range(12)) and fakes["master"] == 12
    assert len(fakes["specialists"]) == 3                # congelado uma vez


def test_max_usd_stops_before_next_scenario(fakes, tmp_path):
    class Paid:
        total_cost = 0.6     # cada cliente "já gastou" 0,6

    second = Scenario(**{**SCENARIO.__dict__, "id": "VALE3_2026-08", "ticker": "VALE3"})
    cl = {**clients(), "master": Paid()}
    logs = []
    runner.run("e1", [SCENARIO, second], 1, cl, PROFILE, "master_only", tmp_path / "r.jsonl",
               tmp_path / "frozen", log=logs.append, max_usd=0.5)
    assert runner.load_rows(tmp_path / "r.jsonl") == [] and "teto" in logs[0]


def test_frozen_state_round_trip(fakes, tmp_path):
    state = runner.freeze(SCENARIO, clients(), PROFILE, tmp_path)
    again = runner.freeze(SCENARIO, clients(), PROFILE, tmp_path)
    assert again.views() == state.views() and again.profile == PROFILE
    assert len(fakes["specialists"]) == 3


def test_full_variant_passes_repetition(fakes, tmp_path):
    runner.run("e1", [SCENARIO], 2, clients(), PROFILE, "full", tmp_path / "r.jsonl",
               log=lambda m: None)
    assert sorted({r for _, _, r in fakes["specialists"]}) == [0, 1]


def test_error_is_recorded_not_raised(monkeypatch, fakes, tmp_path):
    def broken(state, cons, llm, request=""):
        raise RuntimeError("LLM parou")

    monkeypatch.setattr(team.master, "decide", broken)
    out = runner.run("e1", [SCENARIO], 1, clients(), PROFILE, "master_only", tmp_path / "r.jsonl",
                     tmp_path / "frozen", log=lambda m: None)
    row = runner.load_rows(out)[0]
    assert row["signal"] is None and "LLM parou" in row["error"]


def test_e1_analysis_on_recorded_rows(fakes, tmp_path):
    out = runner.run("e1", [SCENARIO], 30, clients(), PROFILE, "master_only", tmp_path / "r.jsonl",
                     tmp_path / "frozen", log=lambda m: None)
    result = e1.analyze(runner.load_rows(out), threshold=0.2)
    s = result["per_scenario"][0]
    assert s["n"] == 30 and s["modal_signal"] == "buy"
    assert s["modal_agreement"] == pytest.approx(20 / 30, abs=1e-3)
    assert result["summary"]["executions"] == 30 and result["convergence"]
    assert result["summary"]["k2_minimum_n"] is not None


def test_cost_estimate():
    assert e1.estimate_cost(40, 30, "master_only") == pytest.approx(40 * (0.005 + 30 * 0.0012))
    assert e1.estimate_cost(10, 30, "full") == pytest.approx(10 * 30 * 0.0062)
