"""Testes das métricas de validade: Wasserstein, Jensen-Shannon, acurácias, kappa, Spearman, bootstrap."""

import numpy as np
import pytest

from evaluation import stats


def test_wasserstein_known_values():
    assert stats.wasserstein([0, 0], [0, 0]) == 0
    assert stats.wasserstein([0], [1]) == pytest.approx(1)
    # deslocar toda a amostra em 0,1 custa 0,1
    assert stats.wasserstein([0.7, 0.8], [0.8, 0.9]) == pytest.approx(0.1)
    # simétrica
    assert stats.wasserstein([0, 1, 3], [2]) == pytest.approx(stats.wasserstein([2], [0, 1, 3]))


def test_wasserstein_matches_mean_shift_for_shifted_samples():
    rng = np.random.default_rng(0)
    a = rng.normal(size=200)
    assert stats.wasserstein(a, a + 0.5) == pytest.approx(0.5)


def test_js_divergence():
    p = stats.distribution(["buy", "buy", "hold", "sell"])
    assert list(p) == [0.5, 0.25, 0.25]
    assert stats.js_divergence(p, p) == pytest.approx(0)
    assert stats.js_divergence([1, 0, 0], [0, 0, 1]) == pytest.approx(1)   # disjuntas: 1 bit
    q = stats.distribution(["hold"] * 3 + ["buy"])
    assert 0 < stats.js_divergence(p, q) < 1


def test_accuracies_and_always_buy():
    truth = ["buy"] * 8 + ["hold", "sell"]
    always_buy = ["buy"] * 10
    assert stats.accuracy(truth, always_buy) == 0.8
    # balanceada: buy 100%, hold 0%, sell 0% -> 1/3 (não premia "sempre buy")
    assert stats.balanced_accuracy(truth, always_buy) == pytest.approx(1 / 3)
    with pytest.raises(ValueError):
        stats.accuracy(["buy"], [])


def test_cohen_kappa():
    truth = ["buy", "buy", "hold", "sell"]
    assert stats.cohen_kappa(truth, truth) == pytest.approx(1)
    assert stats.cohen_kappa(["buy"] * 4, ["buy"] * 4) is None          # acaso já dá 100%
    # previsão constante "buy" num gabarito misto: concordância igual ao acaso -> 0
    assert stats.cohen_kappa(truth, ["buy"] * 4) == pytest.approx(0)


def test_spearman():
    assert stats.spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1)
    assert stats.spearman([1, 2, 3], [3, 2, 1]) == pytest.approx(-1)
    assert stats.spearman([1, 2, 2, 3], [1, 2, 2, 3]) == pytest.approx(1)  # empates
    assert stats.spearman([1, 1], [1, 2]) is None


def test_bootstrap_ci_contains_mean_and_is_reproducible():
    values = np.array([1, 0, 1, 1, 0, 1, 1, 1, 0, 1], float)
    lo, hi = stats.bootstrap_ci(len(values), lambda idx: values[idx].mean(), 1000, seed=1)
    assert lo <= values.mean() <= hi and 0 <= lo < hi <= 1
    assert (lo, hi) == stats.bootstrap_ci(len(values), lambda idx: values[idx].mean(), 1000, seed=1)


def test_cluster_bootstrap_is_wider_for_correlated_items():
    # 10 ações x 5 dias com a mesma resposta: na prática 10 observações, não 50
    per_ticker = [1, 0, 1, 1, 0, 1, 0, 1, 1, 0]
    values = np.repeat(per_ticker, 5).astype(float)
    groups = [np.arange(i * 5, i * 5 + 5) for i in range(10)]
    stat = lambda idx: values[idx].mean()  # noqa: E731
    naive = stats.bootstrap_ci(len(values), stat, 2000, seed=0)
    cluster = stats.cluster_bootstrap_ci(groups, stat, 2000, seed=0)
    assert (cluster[1] - cluster[0]) > 1.5 * (naive[1] - naive[0])
    assert cluster[0] <= values.mean() <= cluster[1]


def test_permutation_p_value():
    truth = np.array(["buy", "hold", "sell"] * 10)
    perfect = list(truth)
    p = stats.permutation_p_value(1.0, lambda rng: stats.accuracy(rng.permutation(truth), perfect), 500)
    assert p < 0.01
    p_null = stats.permutation_p_value(0.0, lambda rng: 0.5, 100)
    assert p_null == 1
