"""Testes da estatística da avaliação: score, KS (estatística, permutação, crítico) e convergência."""

import numpy as np
import pytest

from evaluation import stats


def test_signal_score():
    assert stats.signal_score("buy", 0.7) == pytest.approx(0.7)
    assert stats.signal_score("sell", 0.6) == pytest.approx(-0.6)
    assert stats.signal_score("hold", 0.9) == 0


def test_ks_statistic_known_values():
    assert stats.ks_statistic([0, 0, 0], [0, 0, 0]) == 0
    assert stats.ks_statistic([0, 0], [1, 1]) == 1
    # F_a e F_b diferem no máximo em 0,5 (em x = 1)
    assert stats.ks_statistic([0, 1], [1, 2]) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        stats.ks_statistic([], [1])


def test_ks_handles_ties():
    a = [0, 0, 0, 0.6, 0.6, 0.7]
    b = [0, 0, 0.6, 0.6, 0.7, 0.7]
    assert stats.ks_statistic(a, b) == pytest.approx(1 / 6)


def test_permutation_identical_distributions_not_rejected():
    rng = np.random.default_rng(1)
    a, b = rng.normal(size=30), rng.normal(size=30)
    assert stats.ks_permutation_test(a, b, 2000, seed=0).p_value > 0.05


def test_permutation_different_distributions_rejected():
    a = [0.0] * 15 + [0.6] * 15          # metade hold, metade buy 60%
    b = [-0.6] * 25 + [0.0] * 5          # quase tudo sell
    r = stats.ks_permutation_test(a, b, 2000, seed=0)
    assert r.statistic > 0.5 and r.p_value < 0.01


def test_permutation_is_reproducible_and_never_zero():
    a, b = [0.0] * 10, [1.0] * 10
    r1 = stats.ks_permutation_test(a, b, 500, seed=3)
    assert r1 == stats.ks_permutation_test(a, b, 500, seed=3)
    assert r1.p_value == pytest.approx(1 / 501, rel=0.5) and r1.p_value > 0


def test_critical_value():
    assert stats.ks_critical_value(30, 30) == pytest.approx(0.3507, abs=1e-3)
    assert stats.ks_critical_value(100, 100) < stats.ks_critical_value(30, 30)


def test_split_halves_and_constant_sample():
    a, b = stats.split_halves(range(31), seed=0)
    assert len(a) == len(b) == 15
    r = stats.split_half_test([0.7] * 30, seed=0, n_permutations=200)
    assert r.statistic == 0 and r.p_value == 1


def test_convergence_shrinks_with_n_and_minimum_n():
    rng = np.random.default_rng(0)
    values = rng.choice([-0.6, 0.0, 0.6, 0.7], size=30)
    curve = stats.convergence(values, [2, 5, 10, 20, 30], n_draws=200, seed=0)
    assert curve[0]["mean_d"] > curve[-2]["mean_d"] and curve[-1]["mean_d"] == 0
    assert stats.minimum_n(curve, 0.0) == 30
    assert stats.minimum_n(curve, -1) is None
    with pytest.raises(ValueError):
        stats.convergence(values, [31])


def test_modal_agreement():
    assert stats.modal_agreement(["buy"] * 9 + ["hold"]) == 0.9
    with pytest.raises(ValueError):
        stats.modal_agreement([])
