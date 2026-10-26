"""Testes da análise do E2 (validade contra o gabarito) com execuções sintéticas."""

import numpy as np
import pytest

from evaluation.experiments import e2_validity as e2

LABELS = ["buy"] * 6 + ["hold"] * 3 + ["sell"] * 3


def make_rows(n_reps=20, p_correct=0.8, seed=0, profile="moderado"):
    """Execuções sintéticas: o 'master' acerta com probabilidade p_correct."""
    rng = np.random.default_rng(seed)
    rows = []
    for i, label in enumerate(LABELS):
        for rep in range(n_reps):
            other = [c for c in ("buy", "hold", "sell") if c != label]
            signal = label if rng.random() < p_correct else str(rng.choice(other))
            rows.append({"scenario_id": f"S{i:02d}", "ticker": f"T{i // 2}", "label": label,
                         "analyst_score": {"buy": 0.6, "hold": 0.0, "sell": -0.6}[label],
                         "rubric_signal": label if i % 2 else "hold",
                         "specialists": {"technical": "buy", "fundamental": label, "sentiment": "hold"},
                         "risk_profile": profile, "repetition": rep, "signal": signal,
                         "score": {"buy": 0.6, "hold": 0.0, "sell": -0.6}[signal], "error": None})
    return rows


def test_rounds_mean_sd_and_ci():
    s = e2.analyze(make_rows(), n_boot=300, n_perm=300)["summary"]
    assert s["scenarios"] == 12 and s["rounds"] == 20 and s["executions_used"] == 240
    acc = s["accuracy"]
    assert 0.65 < acc["mean"] < 0.95 and 0 < acc["sd"] < 0.2
    lo, hi = acc["ci95_scenarios"]
    assert lo <= acc["mean"] <= hi
    assert acc["permutation_p"] < 0.05                 # bem acima do acaso
    assert s["kappa"]["mean"] > 0.4


def test_random_master_is_not_better_than_chance():
    rows = make_rows(p_correct=1 / 3, seed=3)
    s = e2.analyze(rows, n_boot=200, n_perm=500)["summary"]
    assert s["balanced_accuracy"]["permutation_p"] > 0.05


def test_baselines_and_chance():
    s = e2.analyze(make_rows(), n_boot=100, n_perm=100)["summary"]
    b = s["baselines"]
    assert b["majority"]["class"] == "buy" and b["majority"]["accuracy"] == pytest.approx(0.5)
    assert b["majority"]["balanced_accuracy"] == pytest.approx(1 / 3, abs=1e-4)  # 4 casas
    assert b["fundamental"]["accuracy"] == 1.0           # sintético: o fundamentalista acerta tudo
    assert s["chance"]["stratified"] == pytest.approx(0.5 ** 2 + 0.25 ** 2 + 0.25 ** 2, abs=1e-4)


def test_stability_convergence_and_distributions():
    result = e2.analyze(make_rows(n_reps=30), n_boot=100, n_perm=300, tolerance=0.02)
    s = result["summary"]
    st = s["stability_between_seeds"]
    assert st["rounds_per_half"] == 15 and st["ks_p"] > 0.05      # mesmas condições nas metades
    assert st["wasserstein_accuracy"] < 0.1 and st["js_signals"] < 0.05
    curve = result["convergence"]
    assert curve[0]["p95_abs_dev"] > curve[-1]["p95_abs_dev"] and curve[-1]["n"] == 30
    assert s["minimum_rounds"] is not None and s["minimum_rounds"] <= 30
    assert s["vs_analysts"]["spearman_score"] > 0.5
    assert set(s["vs_analysts"]["system_distribution"]) == {"buy", "hold", "sell"}


def test_only_complete_rounds_and_profile_filter():
    rows = make_rows(n_reps=5)
    rows = [r for r in rows if not (r["scenario_id"] == "S00" and r["repetition"] == 4)]
    rows += make_rows(n_reps=5, profile="arrojado")              # outro perfil: ignorado
    rows.append({**rows[0], "repetition": 9, "error": "falhou", "signal": None})
    s = e2.analyze(rows, n_boot=50, n_perm=50)["summary"]
    assert s["rounds"] == 4 and s["errors"] == 1 and s["scenarios"] == 12
    assert "acurácia" in e2.headline(s)


def test_ci_is_by_ticker():
    s = e2.analyze(make_rows(), n_boot=200, n_perm=100)["summary"]
    assert s["tickers"] == 6 and "por ação" in s["ci_method"]


def test_single_round_has_no_sd():
    s = e2.analyze(make_rows(n_reps=1), n_boot=100, n_perm=100)["summary"]
    assert s["rounds"] == 1 and s["accuracy"]["sd"] is None
    assert s["accuracy"]["ci95_scenarios"][0] <= s["accuracy"]["mean"]
    assert s["stability_between_seeds"] is None and s["minimum_rounds"] is None
    assert "desvio indisponível" in e2.headline(s)


def test_no_complete_round_raises():
    with pytest.raises(ValueError):
        e2.analyze([])
