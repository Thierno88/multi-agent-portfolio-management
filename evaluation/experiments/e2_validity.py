"""E2 — Validade: a decisão final do master concorda com o gabarito (consenso dos analistas)?

Só ANALISA execuções já gravadas (as do E1, por padrão): não chama a API.

Unidade de análise:
  - cenário  = (ticker, mês) com o gabarito dos analistas;
  - rodada r = a repetição r de TODOS os cenários (uma decisão por cenário). Com R repetições
    há R rodadas -> R acurácias -> média ± desvio ("80% ± 5%").

Duas fontes de variação, medidas separadamente:
  - entre rodadas (ruído do modelo): média ± desvio da acurácia;
  - entre cenários (generalização): IC 95% por bootstrap sobre os cenários.

Métricas (evaluation/stats.py):
  1. concordância: acurácia, acurácia balanceada (não premia "sempre buy") e kappa de Cohen
     (desconta o acaso), por rodada; e da decisão modal de cada cenário;
  2. contra o acaso: teste de permutação (gabarito embaralhado entre cenários) e baselines
     (classe majoritária, consenso em Python = rubric_signal, cada especialista sozinho);
  3. estabilidade entre seeds: rodadas divididas em duas metades por seed -> KS por permutação
     e Wasserstein entre as acurácias das metades; Jensen-Shannon entre os sinais das metades;
  4. quantos testes: curva de convergência da acurácia média em função do nº de rodadas
     (subamostras sorteadas com seed) e o mínimo para o desvio (p95) ficar <= --tolerance;
     e o nº de cenários para uma margem de ±5% (fórmula de tamanho de amostra);
  5. sistema vs. analistas como distribuições: Wasserstein e Spearman entre o score médio do
     sistema e o score contínuo dos analistas; Jensen-Shannon entre as proporções de sinais.

Uso (da raiz do projeto):
  python -m evaluation.experiments.e2_validity                     # execuções do E1
  python -m evaluation.experiments.e2_validity --name e1_teste_petr4
Relatório em evaluation/reports/<modelos>/e2_validity/<nome das execuções>/.
"""

import argparse
import csv
import json
import math
import statistics
from collections import Counter, defaultdict

import numpy as np

from evaluation import config as eval_config, runner, stats

EXPERIMENT = "e2_validity"
BASELINES = ("majority", "rubric_signal", "technical", "fundamental", "sentiment")
ROUND_SIZES = (2, 3, 5, 10, 15, 20, 25, 30)


# ---------------------------------------------------------------- organização dos dados

def collect(rows: list[dict], profile: str) -> tuple[list[dict], dict]:
    """Cenários (gabarito + decisões por repetição) só das execuções sem erro do perfil."""
    scenarios, errors = {}, Counter()
    for r in rows:
        if r["risk_profile"] != profile:
            continue
        if r["error"] is not None or r["signal"] is None:
            errors[r["scenario_id"]] += 1
            continue
        s = scenarios.setdefault(r["scenario_id"], {
            "scenario_id": r["scenario_id"], "ticker": r["ticker"], "label": r["label"],
            "analyst_score": r["analyst_score"], "rubric_signal": r.get("rubric_signal"),
            "specialists": r.get("specialists") or {}, "preds": {}, "scores": {}})
        s["preds"][r["repetition"]] = r["signal"]
        s["scores"][r["repetition"]] = r["score"]
    return sorted(scenarios.values(), key=lambda s: s["scenario_id"]), dict(errors)


def common_rounds(scenarios: list[dict]) -> list[int]:
    """Repetições presentes em TODOS os cenários (rodadas completas)."""
    if not scenarios:
        return []
    return sorted(set.intersection(*(set(s["preds"]) for s in scenarios)))


def round_metrics(labels: list[str], preds: list[str]) -> dict:
    return {"accuracy": stats.accuracy(labels, preds),
            "balanced_accuracy": stats.balanced_accuracy(labels, preds),
            "kappa": stats.cohen_kappa(labels, preds)}


def _mean_sd(values) -> dict:
    values = [v for v in values if v is not None]
    if not values:
        return {"mean": None, "sd": None}
    # com 1 rodada não existe desvio entre rodadas (None, não 0)
    return {"mean": _r(statistics.mean(values)),
            "sd": _r(statistics.pstdev(values)) if len(values) > 1 else None}


def _r(x, digits: int = 4):
    return None if x is None else round(float(x), digits)


# ---------------------------------------------------------------- análise

def analyze(rows: list[dict], profile: str = "moderado", seed: int = 0, tolerance: float = 0.02,
            n_boot: int = 2_000, n_perm: int = 2_000) -> dict:
    scenarios, errors = collect(rows, profile)
    rounds = common_rounds(scenarios)
    if not rounds:
        raise ValueError("nenhuma rodada completa (repetição presente em todos os cenários)")
    labels = [s["label"] for s in scenarios]
    preds = np.array([[s["preds"][r] for r in rounds] for s in scenarios], dtype=object)  # S x R

    # 1. concordância por rodada e da decisão modal
    per_round = [{"round": r, **{k: _r(v) for k, v in round_metrics(labels, list(preds[:, j])).items()}}
                 for j, r in enumerate(rounds)]
    modal = [Counter(s["preds"][r] for r in rounds).most_common(1)[0][0] for s in scenarios]
    modal_metrics = {k: _r(v) for k, v in round_metrics(labels, modal).items()}

    # IC por bootstrap sobre os cenários (média das rodadas)
    def mean_over_rounds(metric, idx, lab=labels):
        lab = [lab[i] for i in idx]
        return statistics.mean(metric(lab, list(preds[idx, j])) for j in range(len(rounds)))

    # IC por bootstrap **por ação**: cenários da mesma ação são sorteados juntos
    by_ticker = defaultdict(list)
    for i, s in enumerate(scenarios):
        by_ticker[s["ticker"]].append(i)
    groups = [np.array(v) for _, v in sorted(by_ticker.items())]
    ci = {name: [_r(x) for x in stats.cluster_bootstrap_ci(
              groups, lambda idx, m=metric: mean_over_rounds(m, idx), n_boot, seed)]
          for name, metric in (("accuracy", stats.accuracy),
                               ("balanced_accuracy", stats.balanced_accuracy))}

    # 2. contra o acaso: gabarito embaralhado entre cenários
    all_idx = np.arange(len(scenarios))
    observed = {"accuracy": mean_over_rounds(stats.accuracy, all_idx),
                "balanced_accuracy": mean_over_rounds(stats.balanced_accuracy, all_idx)}

    def shuffled(metric):
        return lambda rng: mean_over_rounds(metric, all_idx, list(rng.permutation(labels)))

    permutation = {name: _r(stats.permutation_p_value(observed[name], shuffled(metric), n_perm, seed))
                   for name, metric in (("accuracy", stats.accuracy),
                                        ("balanced_accuracy", stats.balanced_accuracy))}
    baselines = baseline_metrics(scenarios, labels)
    p = stats.distribution(labels)
    chance = {"uniform": _r(1 / 3), "stratified": _r(float(np.dot(p, p)))}

    # 3. estabilidade entre seeds: duas metades das rodadas
    stability = split_rounds(preds, labels, seed, n_perm) if len(rounds) >= 4 else None

    # 4. quantos testes: convergência da acurácia em função do nº de rodadas
    round_acc = [pr["accuracy"] for pr in per_round]
    curve = accuracy_convergence(round_acc, seed) if len(rounds) >= 3 else []
    acc_mean = statistics.mean(round_acc)

    # 5. sistema vs. analistas como distribuições
    system_score = [statistics.mean(s["scores"][r] for r in rounds) for s in scenarios]
    analyst_score = [s["analyst_score"] for s in scenarios]
    vs_analysts = {
        "wasserstein_score": _r(stats.wasserstein(system_score, analyst_score)),
        "spearman_score": _r(stats.spearman(system_score, analyst_score)),
        "js_signal_distribution": _r(stats.js_divergence(stats.distribution(modal), p)),
        "system_distribution": dict(zip(stats.CLASSES, map(_r, stats.distribution(modal)))),
        "analyst_distribution": dict(zip(stats.CLASSES, map(_r, p))),
    }

    summary = {
        "profile": profile, "scenarios": len(scenarios), "tickers": len(groups),
        "ci_method": "bootstrap por ação (cenários da mesma ação sorteados juntos)",
        "rounds": len(rounds),
        "executions_used": len(scenarios) * len(rounds), "errors": sum(errors.values()),
        "accuracy": {**_mean_sd(round_acc), "ci95_scenarios": ci["accuracy"],
                     "permutation_p": permutation["accuracy"]},
        "balanced_accuracy": {**_mean_sd(pr["balanced_accuracy"] for pr in per_round),
                              "ci95_scenarios": ci["balanced_accuracy"],
                              "permutation_p": permutation["balanced_accuracy"]},
        "kappa": _mean_sd(pr["kappa"] for pr in per_round),
        "modal_decision": modal_metrics,
        "chance": chance,
        "baselines": baselines,
        "stability_between_seeds": stability,
        "minimum_rounds": stats.minimum_n(
            [{"n": c["n"], "p95_d": c["p95_abs_dev"]} for c in curve], tolerance) if curve else None,
        "tolerance": tolerance,
        "scenarios_for_margin_5pct": math.ceil(1.96 ** 2 * acc_mean * (1 - acc_mean) / 0.05 ** 2),
        "vs_analysts": vs_analysts,
    }
    per_scenario = [{"scenario_id": s["scenario_id"], "label": s["label"], "modal": m,
                     "correct_share": _r(statistics.mean(s["preds"][r] == s["label"] for r in rounds)),
                     "system_score": _r(sc), "analyst_score": s["analyst_score"]}
                    for s, m, sc in zip(scenarios, modal, system_score)]
    return {"summary": summary, "per_round": per_round, "per_scenario": per_scenario,
            "convergence": curve}


def baseline_metrics(scenarios: list[dict], labels: list[str]) -> dict:
    """Mesmas métricas para previsões sem o master (uma por cenário, fixas nas repetições)."""
    majority = Counter(labels).most_common(1)[0][0]
    out = {}
    for name in BASELINES:
        if name == "majority":
            preds = [majority] * len(labels)
        elif name == "rubric_signal":
            preds = [s["rubric_signal"] for s in scenarios]
        else:
            preds = [s["specialists"].get(name) for s in scenarios]
        ok = [(t, p) for t, p in zip(labels, preds) if p in stats.CLASSES]
        if not ok:
            continue
        t, p = zip(*ok)
        out[name] = {**{k: _r(v) for k, v in round_metrics(list(t), list(p)).items()}, "n": len(ok)}
    out["majority"]["class"] = majority
    return out


def split_rounds(preds: np.ndarray, labels: list[str], seed: int, n_perm: int) -> dict:
    """Rodadas em duas metades sorteadas: as metades são indistinguíveis?"""
    order = np.random.default_rng(seed).permutation(preds.shape[1])
    half = len(order) // 2
    a_idx, b_idx = order[:half], order[half:2 * half]
    acc = [stats.accuracy(labels, list(preds[:, j])) for j in range(preds.shape[1])]
    a, b = [acc[j] for j in a_idx], [acc[j] for j in b_idx]
    ks = stats.ks_permutation_test(a, b, n_perm, seed)
    sig_a = list(preds[:, a_idx].ravel())
    sig_b = list(preds[:, b_idx].ravel())
    return {"rounds_per_half": half, "accuracy_half_a": _r(statistics.mean(a)),
            "accuracy_half_b": _r(statistics.mean(b)), "ks_d": _r(ks.statistic),
            "ks_p": _r(ks.p_value), "wasserstein_accuracy": _r(stats.wasserstein(a, b)),
            "js_signals": _r(stats.js_divergence(stats.distribution(sig_a),
                                                 stats.distribution(sig_b)))}


def accuracy_convergence(round_acc: list[float], seed: int, n_draws: int = 500) -> list[dict]:
    """Para n rodadas sorteadas: quanto a acurácia média se afasta da de todas as rodadas.

    p95_abs_dev = percentil 95 de |média de n rodadas - média de todas|; o nº mínimo de
    testes é o menor n com p95_abs_dev <= tolerância.
    """
    v = np.asarray(round_acc, float)
    full = v.mean()
    rng = np.random.default_rng(seed)
    curve = []
    for n in [n for n in ROUND_SIZES if n <= len(v)] or [len(v)]:
        means = [rng.choice(v, size=n, replace=False).mean() for _ in range(n_draws)]
        dev = np.abs(np.array(means) - full)
        curve.append({"n": n, "mean_abs_dev": _r(dev.mean()), "p95_abs_dev": _r(np.percentile(dev, 95)),
                      "sd_of_mean": _r(np.std(means))})
    return curve


# ---------------------------------------------------------------- relatório

def write_report(result: dict, out_dir) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("per_round", "per_scenario", "convergence"):
        rows = result[name]
        if rows:
            with open(out_dir / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    (out_dir / "summary.json").write_text(
        json.dumps(result["summary"], indent=2, ensure_ascii=False), encoding="utf-8")


def headline(s: dict) -> str:
    """A frase-resumo do resultado (formato da reunião com o orientador)."""
    acc, bal = s["accuracy"], s["balanced_accuracy"]

    def sd(m):
        return f" ± {m['sd']:.1%}" if m["sd"] is not None else " (desvio indisponível: 1 rodada)"

    lines = [
        f"Em {s['scenarios']} cenários ({s['tickers']} ações) × {s['rounds']} rodada(s) "
        f"(perfil {s['profile']}): acurácia {acc['mean']:.1%}{sd(acc)}, "
        f"IC 95% (bootstrap por ação) {acc['ci95_scenarios'][0]:.1%}–{acc['ci95_scenarios'][1]:.1%}, "
        f"permutação p = {acc['permutation_p']}.",
        f"Acurácia balanceada {bal['mean']:.1%}{sd(bal)} (p = {bal['permutation_p']}); "
        f"kappa {s['kappa']['mean']}; melhor baseline: " + _best_baseline(s["baselines"]) + ".",
    ]
    st = s["stability_between_seeds"]
    if st:
        lines.append(f"Metades de seeds: KS p = {st['ks_p']}, Wasserstein = {st['wasserstein_accuracy']:.1%}, "
                     f"JS dos sinais = {st['js_signals']}.")
    lines.append(f"Nº mínimo de rodadas (desvio p95 ≤ {s['tolerance']:.0%}): {s['minimum_rounds']}; "
                 f"cenários para margem ±5%: {s['scenarios_for_margin_5pct']}.")
    return "\n".join(lines)


def _best_baseline(baselines: dict) -> str:
    name, m = max(baselines.items(), key=lambda kv: kv[1]["balanced_accuracy"])
    return f"{name} (balanceada {m['balanced_accuracy']:.1%}, acurácia {m['accuracy']:.1%})"


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", default="e1_consistency",
                        help="pasta das execuções a analisar (em results/<modelos>/)")
    parser.add_argument("--profile", default="moderado", help="perfil comparado com o gabarito")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--tolerance", type=float, default=0.02,
                        help="desvio máximo (p95) da acurácia média para o nº mínimo de rodadas")
    parser.add_argument("--n-boot", type=int, default=2_000)
    parser.add_argument("--n-perm", type=int, default=2_000)
    args = parser.parse_args()

    rows = runner.load_rows(eval_config.results_dir() / args.name / "runs.jsonl")
    result = analyze(rows, args.profile, args.seed, args.tolerance, args.n_boot, args.n_perm)
    out_dir = eval_config.reports_dir() / EXPERIMENT / args.name
    write_report(result, out_dir)
    print(headline(result["summary"]))
    print(f"\nrelatório: {out_dir}")


if __name__ == "__main__":
    main()
