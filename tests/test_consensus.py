"""Testes do consenso entre especialistas (consensus.py): pesos, score, acordo e rubrica."""

import pytest

from portfolio_agents import consensus


def v(signal, confidence=0.6):
    return {"signal": signal, "confidence": confidence}


ALL = ["technical", "fundamental", "sentiment"]


def test_weights_by_profile_sum_to_one():
    w = consensus.weights("conservador", "equilibrado", ALL)
    assert w == pytest.approx({"technical": 0.25, "fundamental": 0.55, "sentiment": 0.20})
    assert sum(consensus.weights("arrojado", "equilibrado", ALL).values()) == pytest.approx(1)


def test_objective_adjusts_then_renormalizes():
    w = consensus.weights("moderado", "renda", ALL)
    assert w["fundamental"] == pytest.approx(0.52 / 1.12)   # 0,40 x 1,3 / (0,33 + 0,52 + 0,27)
    assert sum(w.values()) == pytest.approx(1)


def test_missing_agent_weight_is_redistributed():
    w = consensus.weights("conservador", "equilibrado", ["technical", "sentiment"])
    assert w == pytest.approx({"technical": 0.25 / 0.45, "sentiment": 0.20 / 0.45})


def test_weighted_score():
    views = {"technical": v("buy", 0.5), "fundamental": v("sell", 1.0)}
    w = {"technical": 0.5, "fundamental": 0.5}
    # (0,5 x 0,5 x 1 + 0,5 x 1,0 x -1) / 1
    assert consensus.weighted_score(views, w) == pytest.approx(-0.25)
    assert consensus.weighted_score({}, {}) is None


def test_low_confidence_hold_still_counts():
    # 1 buy (60%) + 1 hold (40%) com pesos iguais: não vira buy forte
    views = {"technical": v("buy", 0.6), "sentiment": v("hold", 0.4)}
    w = {"technical": 0.5, "sentiment": 0.5}
    assert consensus.weighted_score(views, w) == pytest.approx(0.3)


def test_majority_and_tie():
    assert consensus.majority({"a": v("buy"), "b": v("buy"), "c": v("hold")}) == ("buy", 2 / 3)
    assert consensus.majority({"a": v("buy"), "b": v("sell"), "c": v("hold")})[0] is None


def test_compute_reports_votes_divergence_missing():
    c = consensus.compute({"technical": v("buy"), "fundamental": v("sell")},
                          "conservador", "equilibrado")
    assert c["votes"] == {"buy": 1, "hold": 0, "sell": 1}
    assert c["divergences"] == ["technical(buy) vs fundamental(sell)"]
    assert c["missing"] == ["sentiment"]
    assert c["rubric_signal"] == "hold"   # buy e sell ao mesmo tempo


def test_rubric_buy_and_sell():
    buy = {a: v("buy", 0.8) for a in ALL}
    assert consensus.compute(buy, "moderado", "equilibrado")["rubric_signal"] == "buy"
    sell = {"technical": v("sell"), "fundamental": v("sell"), "sentiment": v("hold")}
    assert consensus.compute(sell, "moderado", "equilibrado")["rubric_signal"] == "sell"


def test_conservative_buy_needs_fundamental_and_agreement():
    views = {"technical": v("buy", 0.9), "fundamental": v("hold", 0.3), "sentiment": v("buy", 0.9)}
    # arrojado: técnico + sentimento bastam
    assert consensus.compute(views, "arrojado", "equilibrado")["rubric_signal"] == "buy"
    # conservador sem fundamentalista: não compra
    no_fund = {"technical": v("buy", 0.9), "sentiment": v("buy", 0.9)}
    assert consensus.compute(no_fund, "conservador", "equilibrado")["rubric_signal"] == "hold"
    # conservador com os três de acordo: compra
    all_buy = {a: v("buy", 0.8) for a in ALL}
    assert consensus.compute(all_buy, "conservador", "equilibrado")["rubric_signal"] == "buy"


def test_empty_views():
    c = consensus.compute({}, "moderado", "equilibrado")
    assert c["weighted_score"] is None and c["rubric_signal"] == "hold"
    assert c["missing"] == ALL
