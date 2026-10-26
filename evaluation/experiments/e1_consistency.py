"""E1 — Consistência: o sistema responde o mesmo quando repetido sobre a mesma entrada?

Métricas (evaluation/stats.py), sobre o score = s x confiança de cada repetição:
  - concordância modal por cenário (fração das repetições com o sinal mais frequente);
  - K1: KS por permutação entre duas metades sorteadas das repetições de cada cenário
        (modelo estável -> ~5% dos cenários com p < 0,05, o esperado por acaso);
  - K2: curva de convergência (D de subamostras de tamanho n vs. todas as repetições)
        e o nº mínimo de repetições para D (percentil 95) <= --threshold.

Uso (da raiz do projeto):
  python -m evaluation.experiments.e1_consistency                 # só mostra plano e custo
  python -m evaluation.experiments.e1_consistency --run           # executa (gasta API)
  python -m evaluation.experiments.e1_consistency --analyze       # analisa o que já rodou

Modelos: evaluation/config.py (EVAL_LLM), independente do config do main.py.
Retomável: --run de novo continua de onde parou. Cada combinação de modelos tem a sua
pasta: evaluation/results/<modelos>/<nome>/ (brutos) e evaluation/reports/<modelos>/<nome>/.
"""

import argparse
import csv
from datetime import date
import json
import statistics
from collections import Counter, defaultdict

from evaluation import config as eval_config, runner, scenarios as scen, stats
from portfolio_agents import config
from portfolio_agents.llm import new_run_id
from portfolio_agents.user_profile import UserProfile

EXPERIMENT = "e1_consistency"
# Custos observados com tudo em Haiku 5.5 (26/10/2026): especialistas ~US$ 0,005 por
# ticker (pagos 1 vez por cenário no master_only), master ~US$ 0,0012 (estimativa
# conservadora: com o relatório na mensagem ficou ~US$ 0,0009), time inteiro ~US$ 0,0062.
COST_SPECIALISTS, COST_MASTER, COST_FULL = 0.005, 0.0012, 0.0062
HAIKU = "claude-haiku-5-5"


def price_factor(model: str) -> float:
    """Quantas vezes o modelo custa o Haiku (soma dos preços de entrada e saída)."""
    return sum(config.MODEL_PRICES[model]) / sum(config.MODEL_PRICES[HAIKU])


def estimate_cost(n_scenarios: int, n_reps: int, variant: str,
                  llm: dict | None = None) -> float:
    """Estimativa a partir do custo observado com Haiku, escalada pelo preço dos modelos."""
    llm = llm or eval_config.EVAL_LLM
    spec = statistics.mean(price_factor(llm[a]["model"]) for a in config.SPECIALISTS)
    mast = price_factor(llm["master"]["model"])
    if variant == "master_only":
        return n_scenarios * (COST_SPECIALISTS * spec + n_reps * COST_MASTER * mast)
    return n_scenarios * n_reps * ((COST_FULL - COST_MASTER) * spec + COST_MASTER * mast)


def analyze(rows: list[dict], threshold: float, seed: int = 0) -> dict:
    """Métricas do E1 a partir das linhas do JSONL (só execuções sem erro)."""
    by_scenario = defaultdict(list)
    for r in rows:
        if r["error"] is None:
            by_scenario[(r["scenario_id"], r["risk_profile"], r["variant"])].append(r)
    per_scenario, curves = [], []
    for (sid, profile, variant), runs in sorted(by_scenario.items()):
        scores = [r["score"] for r in runs]
        k1 = stats.split_half_test(scores, seed) if len(scores) >= 4 else None
        signals = [r["signal"] for r in runs]
        per_scenario.append({
            "scenario_id": sid, "risk_profile": profile, "variant": variant, "n": len(runs),
            "label": runs[0]["label"], "modal_signal": Counter(signals).most_common(1)[0][0],
            "modal_agreement": round(stats.modal_agreement(signals), 4),
            "score_mean": round(statistics.mean(scores), 4),
            "score_sd": round(statistics.pstdev(scores), 4),
            "k1_d": None if k1 is None else round(k1.statistic, 4),
            "k1_p": None if k1 is None else round(k1.p_value, 4),
        })
        if len(scores) >= 10:
            sizes = [n for n in (2, 3, 5, 10, 15, 20, 25, 30) if n <= len(scores)]
            curves.append(stats.convergence(scores, sizes, seed=seed))
    agreements = [s["modal_agreement"] for s in per_scenario]
    k1_ps = [s["k1_p"] for s in per_scenario if s["k1_p"] is not None]
    mean_curve = _mean_curve(curves)
    return {
        "per_scenario": per_scenario,
        "convergence": mean_curve,
        "summary": {
            "scenarios": len(per_scenario),
            "executions": sum(s["n"] for s in per_scenario),
            "modal_agreement_mean": _round(statistics.mean(agreements)) if agreements else None,
            "modal_agreement_sd": _round(statistics.pstdev(agreements)) if agreements else None,
            "k1_share_p_below_005": _round(sum(p < 0.05 for p in k1_ps) / len(k1_ps)) if k1_ps else None,
            "k2_threshold": threshold,
            "k2_minimum_n": stats.minimum_n(mean_curve, threshold) if mean_curve else None,
        },
    }


def _mean_curve(curves: list[list[dict]]) -> list[dict]:
    """Curva média entre cenários (só os tamanhos presentes em todos)."""
    if not curves:
        return []
    common = set.intersection(*({p["n"] for p in c} for c in curves))
    out = []
    for n in sorted(common):
        points = [p for c in curves for p in c if p["n"] == n]
        out.append({"n": n, "mean_d": _round(statistics.mean(p["mean_d"] for p in points)),
                    "p95_d": _round(statistics.mean(p["p95_d"] for p in points))})
    return out


def _round(x: float) -> float:
    return round(x, 4)


def write_report(result: dict, reports_dir) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    for name in ("per_scenario", "convergence"):
        rows = result[name]
        if rows:
            with open(reports_dir / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
    (reports_dir / "summary.json").write_text(
        json.dumps(result["summary"], indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=int, default=40, help="nº de cenários sorteados")
    parser.add_argument("--tickers", nargs="+", help="só estes tickers (ex.: PETR4)")
    parser.add_argument("--months", nargs="+", help="só estes meses AAAA-MM (ex.: 2026-09)")
    parser.add_argument("--dates", nargs="+", type=date.fromisoformat,
                        help="cenários nestas datas (AAAA-MM-DD; gabarito = consenso do mês); "
                             "com --scenarios N sorteia N tickers")
    parser.add_argument("--name", default=EXPERIMENT,
                        help="pasta dos resultados/relatório (separa rodadas de teste)")
    parser.add_argument("--reps", type=int, default=30, help="repetições por cenário")
    parser.add_argument("--variant", choices=runner.VARIANTS, default="master_only")
    parser.add_argument("--profile", default="moderado", choices=config.RISK_PROFILES)
    parser.add_argument("--objective", default="equilibrado", choices=config.INVESTMENT_OBJECTIVES)
    parser.add_argument("--seed", type=int, default=0, help="seed do sorteio e das estatísticas")
    parser.add_argument("--threshold", type=float, default=0.2, help="D máximo aceito no K2")
    parser.add_argument("--workers", type=int, default=4,
                        help="repetições do master em paralelo (master_only)")
    parser.add_argument("--max-usd", type=float, default=None,
                        help="teto de gasto (US$): para antes de abrir um novo cenário")
    parser.add_argument("--run", action="store_true", help="executa (gasta API)")
    parser.add_argument("--analyze", action="store_true", help="analisa os resultados gravados")
    args = parser.parse_args()

    out_path = eval_config.results_dir() / args.name / "runs.jsonl"
    reports_dir = eval_config.reports_dir() / args.name
    if args.analyze:
        result = analyze(runner.load_rows(out_path), args.threshold, args.seed)
        write_report(result, reports_dir)
        print(json.dumps(result["summary"], indent=2, ensure_ascii=False))
        print(f"relatório: {reports_dir}")
        return

    if args.dates:
        candidates = scen.for_dates(args.dates, tickers=args.tickers)
        tickers = args.tickers or scen.sample_tickers(candidates, args.scenarios, args.seed)
        picked = [s for s in candidates if s.ticker in tickers]
    else:
        picked = scen.sample(scen.build(tickers=args.tickers, months=args.months),
                             args.scenarios, args.seed)
    labels = {lab: sum(s.label == lab for s in picked) for lab in ("buy", "hold", "sell")}
    cost = estimate_cost(len(picked), args.reps, args.variant)
    print(f"E1 — {len(picked)} cenários × {args.reps} repetições ({args.variant}), "
          f"perfil {args.profile}/{args.objective}")
    print("modelos (evaluation/config.py): " +
          ", ".join(f"{a} {s['model']}/{s['effort']}" for a, s in eval_config.EVAL_LLM.items()))
    print(f"gabaritos: {labels} | datas: {sorted({s.as_of_date.isoformat() for s in picked})}")
    print(f"tickers: {', '.join(sorted({s.ticker for s in picked}))}")
    print(f"custo estimado: ~US$ {cost:.2f} | resultados: {out_path.parent}")
    if not args.run:
        print("nada executado (use --run para executar)")
        return

    profile = UserProfile(args.profile, args.objective)
    run_id = new_run_id()
    clients = runner.make_clients(run_id)
    pool = runner.make_master_pool(run_id, args.workers)
    runner.run(args.name, picked, args.reps, clients, profile, args.variant, out_path,
               master_pool=pool, max_usd=args.max_usd)
    spent = sum(c.total_cost for c in [*clients.values(), *pool])
    print(f"custo real: US$ {spent:.4f} | resultados: {out_path}")


if __name__ == "__main__":
    main()
