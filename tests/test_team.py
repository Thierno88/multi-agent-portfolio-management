"""Testes do orquestrador (team.py) com especialistas e master falsos: estado, falhas e registro."""

import json
import threading
import time
from datetime import date

import pytest

from portfolio_agents import config, team
from portfolio_agents.contract import AgentOutput, MasterDecision
from portfolio_agents.user_profile import UserProfile

AS_OF = date(2024, 6, 3)


def output(ticker, signal, confidence=0.6):
    return AgentOutput(ticker=ticker, as_of_date=AS_OF.isoformat(), signal=signal,
                       confidence=confidence, rationale="r")


def runner(signal, fail=None, delay=0.0, seen=None):
    def run(ticker, as_of_date, llm, profile, mode, repetition=None):
        if seen is not None:
            seen.append(threading.current_thread().name)
        time.sleep(delay)
        if fail:
            raise LookupError(fail)
        return output(ticker, signal)
    return run


@pytest.fixture
def fake_master(monkeypatch):
    calls = []

    def decide(state, cons, llm, request=""):
        calls.append((state, cons))
        d = MasterDecision(ticker=state.ticker, as_of_date=AS_OF.isoformat(),
                           signal=cons["rubric_signal"], confidence=0.5, rationale="m")
        d.details = {"consensus": cons}
        return d

    monkeypatch.setattr(team.master, "decide", decide)
    return calls


def set_runners(monkeypatch, **runners):
    monkeypatch.setattr(team, "SPECIALIST_RUNNERS", runners)


def clients():
    return {a: object() for a in (*config.SPECIALISTS, "master")}


def test_state_keeps_outputs_and_missing(monkeypatch, fake_master):
    set_runners(monkeypatch, technical=runner("buy"), sentiment=runner("buy"),
                fundamental=runner("hold", fail="PETR4: sem balanço"))
    d = team.analyze_ticker("PETR4", AS_OF, clients(), UserProfile(), "backtest")
    state, cons = fake_master[0]
    assert set(state.views()) == {"technical", "sentiment"}
    assert state.missing() == {"fundamental": "LookupError: PETR4: sem balanço"}
    assert cons["missing"] == ["fundamental"]
    assert set(d.details["cost"]) == {"technical", "fundamental", "sentiment", "master", "total"}
    assert d.details["latency_s"]["parallel"] is True


def test_parallel_runs_specialists_in_threads(monkeypatch, fake_master):
    seen = []
    set_runners(monkeypatch, **{a: runner("hold", delay=0.2, seen=seen) for a in config.SPECIALISTS})
    start = time.perf_counter()
    team.analyze_ticker("PETR4", AS_OF, clients(), UserProfile(), "backtest", parallel=True)
    assert time.perf_counter() - start < 0.5          # 3 x 0,2 s em paralelo
    assert len(set(seen)) == 3


def test_sequential_gives_same_decision(monkeypatch, fake_master):
    set_runners(monkeypatch, technical=runner("buy"), fundamental=runner("buy"),
                sentiment=runner("hold"))
    p = team.analyze_ticker("X", AS_OF, clients(), UserProfile(), "backtest", parallel=True)
    s = team.analyze_ticker("X", AS_OF, clients(), UserProfile(), "backtest", parallel=False)
    assert p.signal == s.signal and p.details["consensus"] == s.details["consensus"]


def test_run_team_skips_when_all_fail_and_records(monkeypatch, fake_master, tmp_path):
    monkeypatch.setattr(config, "RECOMMENDATIONS_DIR", tmp_path)
    ok = {a: runner("buy", fail=None) for a in config.SPECIALISTS}
    bad = {a: runner("buy", fail="sem dados") for a in config.SPECIALISTS}

    def by_ticker(agent):
        return lambda t, *a: (ok if t == "PETR4" else bad)[agent](t, *a)

    set_runners(monkeypatch, **{a: by_ticker(a) for a in config.SPECIALISTS})
    run = team.run_team(["PETR4", "OGXP3"], AS_OF, UserProfile(), clients=clients())
    assert list(run.decisions) == ["PETR4"] and "OGXP3" in run.skipped
    assert len(fake_master) == 1                        # sem especialistas, sem master
    lines = run.record_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["ticker"] == "PETR4"
    assert run.decisions["PETR4"].details["run_id"] == run.run_id


def test_run_team_survives_master_error(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "RECOMMENDATIONS_DIR", tmp_path)
    set_runners(monkeypatch, **{a: runner("hold") for a in config.SPECIALISTS})

    def broken(state, cons, llm, request=""):
        raise RuntimeError("LLM parou")

    monkeypatch.setattr(team.master, "decide", broken)
    run = team.run_team(["PETR4"], AS_OF, UserProfile(), clients=clients())
    assert run.decisions == {} and "erro no master" in run.skipped["PETR4"]


def test_on_progress_reports_stages_in_main_thread(monkeypatch, fake_master):
    set_runners(monkeypatch, **{a: runner("buy") for a in config.SPECIALISTS})
    events = []

    def on_progress(ticker, stage, state):
        events.append((ticker, stage, threading.current_thread() is threading.main_thread(),
                       None if state is None else set(state.views())))

    team.run_team(["PETR4"], AS_OF, UserProfile(), clients=clients(), record=False,
                  on_progress=on_progress)
    assert events == [("PETR4", "specialists", True, None),
                      ("PETR4", "master", True, set(config.SPECIALISTS))]
