"""Análise conjunta do gabarito ADR, jan/2018-out/2026 (706 cenários; sem chamar a API).

Junta as execuções de adr_2anos (nov/2024-out/2026, em evaluation/results/) e de adr_2018
(jan/2018-out/2024, nesta pasta) e calcula, contra o consenso das corretoras nos ADRs:
  1. sistema atual (master, LLM) e baselines: sempre hold, rubric_signal (consenso em Python)
     e cada especialista sozinho — acurácia, acurácia balanceada, kappa, IC 95% por ação;
  2. distribuições: KS (K4) entre os scores do sistema por classe do gabarito, Wasserstein
     entre o score do sistema e o dos analistas, Jensen-Shannon entre as proporções de sinais;
  3. variante "fundamentalista sem o grupo de balanço" (simulada em Python sobre os pareceres
     congelados de técnico e sentimento; decisão final = consenso em Python);
  4. teto humano: cada corretora contra o consenso das outras (mesma regra do gabarito);
  5. tudo por período (memória do LLM e estabilidade no tempo).
Spearman e teste de permutação da acurácia ficam de fora (decisão de 02/12/2026,
docs/avaliacao.md). Saída: summary.json e per_scenario.csv nesta pasta.

Uso (da raiz do projeto):
  .venv\\Scripts\\python.exe -X utf8 evaluation\\reports\\haiku-5-5-low\\adr_2018\\analyze.py
"""
import csv, json, logging, statistics, sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
logging.disable(logging.CRITICAL)

from evaluation import labels, runner, stats
from evaluation import scenarios as scen
from portfolio_agents import config, consensus
config.set_run_mode("backtest")  # preço de abertura da data de decisão, nunca a cotação de hoje
from portfolio_agents.tools.fundamental import get_graham_checklist  # noqa: E402

HERE = Path(__file__).resolve().parent
OLD = ROOT / "evaluation" / "results" / "haiku-5-5-low" / "adr_2anos"
SOURCES = [(OLD / "runs.jsonl", OLD / "frozen"), (HERE / "runs.jsonl", HERE / "frozen")]
PERIODS = [("2018-2019", "2018", "2019"), ("2020-2021", "2020", "2021"),
           ("2022-2023", "2022", "2023"), ("2024", "2024", "2024"), ("2025-2026", "2025", "2026")]
GRADE = {"Strong Buy": 1, **dict.fromkeys(["Buy", "Overweight", "Outperform", "Sector Outperform"], 2),
         **dict.fromkeys(["Neutral", "Hold", "Equal-Weight", "Sector Perform", "Market Perform",
                          "Peer Perform"], 3),
         **dict.fromkeys(["Underperform", "Underweight", "Reduce"], 4), "Sell": 5}
TO_LABEL = {1: "buy", 2: "buy", 3: "hold", 4: "sell", 5: "sell"}


# ---------------------------------------------------------------- dados

def load() -> list[dict]:
    rows = []
    for runs, frozen in SOURCES:
        for r in runner.load_rows(runs):
            if r["error"] is not None:
                continue
            path = frozen / f"{r['scenario_id']}_moderado_equilibrado.json"
            state = json.loads(path.read_text(encoding="utf-8"))
            r["views"] = {a: {"signal": x["output"]["signal"], "confidence": x["output"]["confidence"]}
                          for a, x in state["results"].items() if x["output"]}
            rows.append(r)
    return sorted(rows, key=lambda r: (r["ticker"], r["month"]))


# ---------------------------------------------------------------- variante sem balanço

def rubric_without_balance(st: dict) -> str:
    """Rubrica do fundamentalista sem o grupo de balanço (liquidez corrente e dívida)."""
    qp = sum(st[c] == "pass" for c in ("earnings_stability", "dividend_record", "eps_growth"))
    pp = sum(st[c] == "pass" for c in ("pe_ratio", "pb_ratio"))
    if st["pe_ratio"] == "pass" and pp >= 1 and qp >= 2:
        return "buy"
    if pp == 0 and qp <= 1:
        return "sell"
    return "hold"


def add_variant(rows: list[dict]) -> None:
    conf = defaultdict(list)
    for r in rows:
        f = r["views"].get("fundamental")
        if f:
            conf[f["signal"]].append(f["confidence"])
    med = {s: statistics.median(v) for s, v in conf.items()}
    for r in rows:
        views = {a: dict(v) for a, v in r["views"].items()}
        new = None
        try:
            ck = get_graham_checklist(r["ticker"], date.fromisoformat(r["as_of_date"]), "moderado")
            st = {c["name"]: c["status"] for c in ck["criteria"]}
            if "not_applicable" not in st.values():     # financeiras: mantém o parecer do LLM
                new = rubric_without_balance(st)
        except Exception:
            pass
        if new and "fundamental" in views and views["fundamental"]["signal"] != new:
            views["fundamental"] = {"signal": new, "confidence": med.get(new, 0.6)}
        c = consensus.compute(views, "moderado", "equilibrado")
        r["nobal_fundamental"] = views.get("fundamental", {}).get("signal")
        r["nobal_system"] = c["rubric_signal"]
        r["nobal_score"] = c["weighted_score"] or 0.0


# ---------------------------------------------------------------- métricas

def metrics(rows: list[dict], key) -> dict:
    y = [r["label"] for r in rows]
    p = [key(r) for r in rows]
    by_ticker = defaultdict(list)
    for i, r in enumerate(rows):
        by_ticker[r["ticker"]].append(i)
    groups = [v for _, v in sorted(by_ticker.items())]

    def acc(idx):
        return stats.accuracy([y[i] for i in idx], [p[i] for i in idx])

    def kap(idx):
        return stats.cohen_kappa([y[i] for i in idx], [p[i] for i in idx]) or 0.0

    d = Counter(p)
    return {"n": len(rows), "accuracy": stats.accuracy(y, p),
            "accuracy_ci95": stats.cluster_bootstrap_ci(groups, acc, 2000, 0),
            "balanced_accuracy": stats.balanced_accuracy(y, p),
            "kappa": stats.cohen_kappa(y, p), "kappa_ci95": stats.cluster_bootstrap_ci(groups, kap, 2000, 0),
            "buy_hold_sell": [d["buy"], d["hold"], d["sell"]]}


PREDICTORS = {
    "Sempre hold": lambda r: "hold",
    "Sistema atual (master LLM)": lambda r: r["signal"],
    "Sistema atual (consenso Python)": lambda r: r["rubric_signal"],
    "Só técnico": lambda r: r["specialists"]["technical"],
    "Só fundamentalista (Graham completo, LLM)": lambda r: r["specialists"]["fundamental"],
    "Só sentimento": lambda r: r["specialists"]["sentiment"],
    "Só fundamentalista SEM balanço (sim.)": lambda r: r["nobal_fundamental"],
    "Sistema SEM balanço (sim.)": lambda r: r["nobal_system"],
}


def distributions(rows: list[dict], score_key: str, signal_key) -> dict:
    by = defaultdict(list)
    for r in rows:
        by[r["label"]].append(r[score_key])
    ks = stats.ks_permutation_test(by["buy"], by["sell"], 10_000, 0)
    return {"mean_score_by_label": {k: round(statistics.mean(v), 3) for k, v in sorted(by.items())},
            "ks_buy_vs_sell": {"D": round(ks.statistic, 3), "p": round(ks.p_value, 4)},
            "wasserstein_vs_analysts": round(stats.wasserstein(
                [r[score_key] for r in rows], [r["analyst_score"] for r in rows]), 3),
            "js_signals_vs_labels": round(stats.js_divergence(
                stats.distribution([signal_key(r) for r in rows]),
                stats.distribution([r["label"] for r in rows])), 3)}


# ---------------------------------------------------------------- teto humano

def human_ceiling(rows: list[dict]) -> dict:
    events = json.loads((HERE / "events.json").read_text(encoding="utf-8"))
    ev = {t: [(datetime.fromisoformat(e["date"]).date(), e["firm"], GRADE[e["to"]])
              for e in es if e["to"] in GRADE] for t, es in events.items()}
    y, p, pairs_same, pairs = [], [], 0, 0
    for r in rows:
        d = date.fromisoformat(r["as_of_date"])
        last = {}
        for t, f, g in ev[r["ticker"]]:
            if d - timedelta(days=365) <= t < d:
                last[f] = g
        labs = [TO_LABEL[g] for g in last.values()]
        pairs_same += sum(labs[i] == labs[j] for i in range(len(labs)) for j in range(i + 1, len(labs)))
        pairs += len(labs) * (len(labs) - 1) // 2
        if len(last) >= 3:
            for f in last:
                others = [g for k, g in last.items() if k != f]
                y.append(labels.label_from_mean(sum(others) / len(others)))
                p.append(TO_LABEL[last[f]])
    return {"pairwise_agreement": pairs_same / pairs, "loo_comparisons": len(y),
            "loo_accuracy": stats.accuracy(y, p), "loo_balanced_accuracy": stats.balanced_accuracy(y, p),
            "loo_kappa": stats.cohen_kappa(y, p)}


# ---------------------------------------------------------------- relatório

def fmt(m: dict) -> str:
    lo, hi = m["accuracy_ci95"]
    klo, khi = m["kappa_ci95"]
    return (f"acc {m['accuracy']:6.1%} [{lo:.0%}-{hi:.0%}]  bal {m['balanced_accuracy']:6.1%}  "
            f"kappa {m['kappa']:+.2f} [{klo:+.2f} {khi:+.2f}]  b/h/s {m['buy_hold_sell']}")


def main():
    rows = load()
    add_variant(rows)
    print(f"{len(rows)} cenários | gabarito {dict(Counter(r['label'] for r in rows))} | "
          f"custo total US$ {sum(r['cost_total_usd'] for r in rows):.2f}")
    summary = {"scenarios": len(rows), "labels": dict(Counter(r["label"] for r in rows)),
               "overall": {}, "by_period": {}}
    print("\nTODOS")
    for name, key in PREDICTORS.items():
        summary["overall"][name] = metrics(rows, key)
        print(f"  {name:44s} {fmt(summary['overall'][name])}")
    summary["distributions"] = {
        "Sistema atual": distributions(rows, "score", lambda r: r["signal"]),
        "Sistema SEM balanço (sim.)": distributions(rows, "nobal_score", lambda r: r["nobal_system"])}
    print("\nDISTRIBUIÇÕES", json.dumps(summary["distributions"], ensure_ascii=False, indent=1))
    for name, a, b in PERIODS:
        sub = [r for r in rows if a <= r["month"][:4] <= b]
        summary["by_period"][name] = {k: metrics(sub, PREDICTORS[k]) for k in (
            "Sempre hold", "Sistema atual (master LLM)", "Só fundamentalista SEM balanço (sim.)",
            "Sistema SEM balanço (sim.)")}
        print(f"\n{name} ({len(sub)})")
        for k, m in summary["by_period"][name].items():
            print(f"  {k:44s} {fmt(m)}")
    summary["human_ceiling"] = human_ceiling(rows)
    print("\nTETO HUMANO", json.dumps(summary["human_ceiling"], indent=1))
    (HERE / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(HERE / "per_scenario.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["scenario_id", "ticker", "month", "label", "analyst_mean", "system", "confidence",
                    "score", "rubric_signal", "technical", "fundamental", "sentiment",
                    "nobal_fundamental", "nobal_system", "cost_usd"])
        for r in rows:
            s = r["specialists"]
            w.writerow([r["scenario_id"], r["ticker"], r["month"], r["label"], r["analyst_mean"],
                        r["signal"], r["confidence"], r["score"], r["rubric_signal"], s["technical"],
                        s["fundamental"], s["sentiment"], r["nobal_fundamental"], r["nobal_system"],
                        r["cost_total_usd"]])


if __name__ == "__main__":
    main()
