"""Estatística da avaliação (matemática pura, sem I/O e sem LLM).

Saída do sistema -> número contínuo:  score = s x confiança,  s = +1 (buy) / 0 (hold) / -1 (sell).
Cada cenário rodado N vezes dá uma amostra de scores; o KS compara amostras.

Kolmogorov-Smirnov de duas amostras: D = maior distância entre as duas funções de
distribuição acumulada empíricas. O p-valor é calculado por **permutação** (exato com
empates, que são muitos aqui: todo hold vale 0 e as confianças se repetem) e não pela
fórmula assintótica, que supõe distribuições contínuas. Seeds do numpy tornam tudo
reproduzível.

Usos (docs/avaliacao.md):
  K1 repetibilidade  -> split_half_test: duas metades sorteadas das repetições de um cenário;
  K2 nº mínimo       -> convergence + minimum_n: D de subamostras de tamanho n vs. a amostra toda;
  K3 ablação         -> ks_permutation_test entre variantes;
  K4 separação       -> ks_permutation_test entre cenários com gabarito buy e sell.

Também (E2 — validade contra o gabarito):
  wasserstein          -> QUANTO duas distribuições diferem, na unidade dos dados;
  js_divergence        -> divergência entre distribuições de categorias (buy/hold/sell), 0 a 1;
  accuracy, balanced_accuracy, cohen_kappa -> concordância com o gabarito (o kappa desconta
                          a concordância esperada por acaso; a balanceada não premia
                          "sempre buy" quando quase todo gabarito é buy);
  bootstrap_ci, cluster_bootstrap_ci (por ação), permutation_p_value, spearman.
"""

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np

SIGNAL_VALUE = {"buy": 1, "hold": 0, "sell": -1}
CLASSES = tuple(SIGNAL_VALUE)


def signal_score(signal: str, confidence: float) -> float:
    """buy 70% -> +0,70; sell 60% -> -0,60; hold -> 0."""
    return SIGNAL_VALUE[signal] * float(confidence)


def ks_statistic(a, b) -> float:
    """D = max |F_a(x) - F_b(x)| sobre todos os valores observados."""
    a, b = np.sort(np.asarray(a, float)), np.sort(np.asarray(b, float))
    if not len(a) or not len(b):
        raise ValueError("amostras vazias")
    x = np.concatenate([a, b])
    fa = np.searchsorted(a, x, side="right") / len(a)
    fb = np.searchsorted(b, x, side="right") / len(b)
    return float(np.max(np.abs(fa - fb)))


def ks_critical_value(n: int, m: int, alpha: float = 0.05) -> float:
    """D crítico assintótico: c(alfa) x sqrt((n+m)/(n m)), c(0,05) = 1,358.

    Dá o tamanho de diferença que o teste consegue detectar (poder): com n = m = 30,
    só D > ~0,35 é detectável a 5%.
    """
    c = math.sqrt(-math.log(alpha / 2) / 2)
    return c * math.sqrt((n + m) / (n * m))


@dataclass(frozen=True)
class KSResult:
    statistic: float
    p_value: float
    n_a: int
    n_b: int


def ks_permutation_test(a, b, n_permutations: int = 10_000, seed: int = 0) -> KSResult:
    """KS com p-valor por permutação: fração de rearranjos com D >= D observado.

    p = (nº de D_perm >= D + 1) / (n_permutations + 1)  — nunca exatamente 0.
    """
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = ks_statistic(a, b)
    pooled = np.concatenate([a, b])
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(n_permutations):
        perm = rng.permutation(pooled)
        if ks_statistic(perm[:len(a)], perm[len(a):]) >= d - 1e-12:
            hits += 1
    return KSResult(d, (hits + 1) / (n_permutations + 1), len(a), len(b))


def split_halves(values, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Duas metades sorteadas (sem reposição) das repetições de um cenário."""
    v = np.random.default_rng(seed).permutation(np.asarray(values, float))
    half = len(v) // 2
    return v[:half], v[half:2 * half]


def split_half_test(values, seed: int = 0, n_permutations: int = 2_000) -> KSResult:
    """K1: KS entre duas metades das repetições. Modelo estável -> p raramente < 0,05."""
    a, b = split_halves(values, seed)
    return ks_permutation_test(a, b, n_permutations, seed)


def convergence(values, sizes, n_draws: int = 200, seed: int = 0) -> list[dict]:
    """K2: para cada n, D entre subamostras de tamanho n e a amostra inteira (referência).

    Devolve [{n, mean_d, p95_d}]; D cai mais ou menos com 1/sqrt(n).
    """
    v = np.asarray(values, float)
    rng = np.random.default_rng(seed)
    curve = []
    for n in sizes:
        if not 0 < n <= len(v):
            raise ValueError(f"tamanho {n} fora de 1..{len(v)}")
        ds = [ks_statistic(rng.choice(v, size=n, replace=False), v) for _ in range(n_draws)]
        curve.append({"n": n, "mean_d": float(np.mean(ds)), "p95_d": float(np.percentile(ds, 95))})
    return curve


def minimum_n(curve: list[dict], threshold: float) -> int | None:
    """Menor n cuja distância no percentil 95 fica <= threshold (None se nenhum)."""
    for point in curve:
        if point["p95_d"] <= threshold:
            return point["n"]
    return None


def modal_agreement(signals) -> float:
    """Fração das repetições com o sinal mais frequente (1,0 = sempre a mesma resposta)."""
    signals = list(signals)
    if not signals:
        raise ValueError("sem repetições")
    return Counter(signals).most_common(1)[0][1] / len(signals)


# ---------------------------------------------------------------- distâncias entre distribuições

def wasserstein(a, b) -> float:
    """Distância de Wasserstein-1 entre duas amostras: integral de |F_a(x) - F_b(x)| dx.

    Na unidade dos dados: entre acurácias, "quantos pontos de acurácia" as amostras diferem;
    entre scores (-1 a +1), quanto "massa" de recomendação precisa se deslocar.
    """
    a, b = np.sort(np.asarray(a, float)), np.sort(np.asarray(b, float))
    if not len(a) or not len(b):
        raise ValueError("amostras vazias")
    x = np.sort(np.concatenate([a, b]))
    fa = np.searchsorted(a, x[:-1], side="right") / len(a)
    fb = np.searchsorted(b, x[:-1], side="right") / len(b)
    return float(np.sum(np.abs(fa - fb) * np.diff(x)))


def distribution(labels, classes=CLASSES) -> np.ndarray:
    """Proporção de cada classe (ordem de `classes`)."""
    counts = Counter(labels)
    total = sum(counts[c] for c in classes)
    if total == 0:
        raise ValueError("sem rótulos")
    return np.array([counts[c] / total for c in classes])


def js_divergence(p, q) -> float:
    """Divergência de Jensen-Shannon em bits (0 = iguais, 1 = disjuntas).

    p, q: proporções (ex.: distribution(...)). JS = (KL(p||m) + KL(q||m)) / 2, m = (p+q)/2.
    (scipy.spatial.distance.jensenshannon devolve a raiz disto, a "distância".)
    """
    p, q = np.asarray(p, float), np.asarray(q, float)
    m = (p + q) / 2

    def kl(x, y):
        mask = x > 0
        return float(np.sum(x[mask] * np.log2(x[mask] / y[mask])))

    return (kl(p, m) + kl(q, m)) / 2


# ---------------------------------------------------------------- concordância com o gabarito

def accuracy(y_true, y_pred) -> float:
    y_true, y_pred = list(y_true), list(y_pred)
    if not y_true or len(y_true) != len(y_pred):
        raise ValueError("listas vazias ou de tamanhos diferentes")
    return sum(t == p for t, p in zip(y_true, y_pred)) / len(y_true)


def balanced_accuracy(y_true, y_pred) -> float:
    """Média do acerto (recall) de cada classe presente no gabarito."""
    y_true, y_pred = list(y_true), list(y_pred)
    recalls = []
    for c in sorted(set(y_true)):
        idx = [i for i, t in enumerate(y_true) if t == c]
        recalls.append(sum(y_pred[i] == c for i in idx) / len(idx))
    return float(np.mean(recalls))


def cohen_kappa(y_true, y_pred, classes=CLASSES) -> float | None:
    """(acerto observado - acerto esperado por acaso) / (1 - acerto esperado).

    1 = concordância perfeita; 0 = o que se esperaria por acaso; < 0 = pior que o acaso.
    None quando o acaso já daria 100% (as duas listas com uma única classe).
    """
    y_true, y_pred = list(y_true), list(y_pred)
    po = accuracy(y_true, y_pred)
    pe = float(np.dot(distribution(y_true, classes), distribution(y_pred, classes)))
    if pe >= 1:
        return None
    return (po - pe) / (1 - pe)


def spearman(x, y) -> float | None:
    """Correlação de postos de Spearman (empates com posto médio); None se uma série é constante."""
    def ranks(v):
        v = np.asarray(v, float)
        order = np.argsort(v, kind="mergesort")
        r = np.empty(len(v))
        r[order] = np.arange(len(v), dtype=float)
        for value in np.unique(v):  # empates: posto médio
            tie = v == value
            r[tie] = r[tie].mean()
        return r

    rx, ry = ranks(x), ranks(y)
    if rx.std() == 0 or ry.std() == 0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


# ---------------------------------------------------------------- reamostragem

def bootstrap_ci(n_items: int, statistic, n_boot: int = 2_000, seed: int = 0,
                 level: float = 0.95) -> tuple[float, float]:
    """IC por bootstrap percentil: reamostra os ÍNDICES 0..n_items-1 com reposição.

    statistic(indices) -> float calcula a métrica sobre os itens sorteados (ex.: cenários).
    """
    rng = np.random.default_rng(seed)
    values = [statistic(rng.integers(0, n_items, n_items)) for _ in range(n_boot)]
    lo, hi = np.percentile(values, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(lo), float(hi)


def cluster_bootstrap_ci(groups: list[list[int]], statistic, n_boot: int = 2_000, seed: int = 0,
                         level: float = 0.95) -> tuple[float, float]:
    """IC por bootstrap de grupos: sorteia GRUPOS com reposição e leva todos os seus itens.

    Usado com grupo = ação: a mesma ação em datas próximas tem entradas e respostas muito
    parecidas, então seus cenários não são independentes. Sortear cenários soltos trataria
    10 ações × 5 dias como 50 observações e daria um IC estreito demais.
    """
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        picked = rng.integers(0, len(groups), len(groups))
        values.append(statistic(np.concatenate([groups[g] for g in picked])))
    lo, hi = np.percentile(values, [(1 - level) / 2 * 100, (1 + level) / 2 * 100])
    return float(lo), float(hi)


def permutation_p_value(observed: float, statistic_on_shuffled, n_permutations: int = 2_000,
                        seed: int = 0) -> float:
    """P(métrica >= observada só por acaso): statistic_on_shuffled(rng) recalcula a métrica
    com o gabarito embaralhado. p = (nº >= observada + 1) / (n_permutations + 1)."""
    rng = np.random.default_rng(seed)
    hits = sum(statistic_on_shuffled(rng) >= observed - 1e-12 for _ in range(n_permutations))
    return (hits + 1) / (n_permutations + 1)
