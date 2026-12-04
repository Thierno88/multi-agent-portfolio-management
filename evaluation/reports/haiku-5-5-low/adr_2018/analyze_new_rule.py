"""Avaliação da régua de Graham adaptada ao Brasil nos 706 cenários ADR 2018-2026.

Régua final (03/12/2026): sem critérios de balanço (liquidez, dívida LP / capital de giro) e de
dividendos, com piso no limite de P/L; 5 critérios (size, earnings_stability, eps_growth,
pe_ratio, pb_ratio).

Simulação sem API: o checklist é recalculado com a régua ATUAL do código (config.GRAHAM_PROFILES,
perfil moderado) e a rubrica do prompt do fundamentalista é aplicada em Python; técnico e
sentimento ficam congelados (não dependem da régua); a decisão final é o consenso em Python
(rubric_signal), que nas execuções reais ficou igual ao master (52,8% x 52,5%).
Confiança do fundamentalista quando o sinal muda = mediana do LLM para aquele sinal.
Compara com a régua original (execuções reais com o LLM, em analyze.py / summary.json).
Saída: summary_new_rule.json nesta pasta.

Uso (da raiz do projeto):
  .venv\\Scripts\\python.exe -X utf8 evaluation\\reports\\haiku-5-5-low\\adr_2018\\analyze_new_rule.py
"""
import importlib.util, json, statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("analyze", HERE / "analyze.py")
an = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(an)          # põe o sistema em backtest e carrega os helpers

from portfolio_agents import consensus  # noqa: E402
from portfolio_agents.tools.fundamental import get_graham_checklist  # noqa: E402


def rubric(st: dict) -> str:
    """Rubrica atual do prompt (agents/fundamental.py): quality e price, sem balanço."""
    qp = sum(st[c] == "pass" for c in ("earnings_stability", "eps_growth"))
    pp = sum(st[c] == "pass" for c in ("pe_ratio", "pb_ratio"))
    if st["pe_ratio"] == "pass" and pp >= 1 and qp >= 1:
        return "buy"
    if pp == 0 and qp == 0:
        return "sell"
    return "hold"


def main():
    rows = an.load()
    conf = defaultdict(list)
    for r in rows:
        f = r["views"].get("fundamental")
        if f:
            conf[f["signal"]].append(f["confidence"])
    med = {s: statistics.median(v) for s, v in conf.items()}
    fail = defaultdict(Counter)
    for r in rows:
        views = {a: dict(v) for a, v in r["views"].items()}
        ck = get_graham_checklist(r["ticker"], date.fromisoformat(r["as_of_date"]), "moderado")
        st = {c["name"]: c["status"] for c in ck["criteria"]}
        if "not_applicable" not in st.values() and "fundamental" in views:
            for k, v in st.items():
                fail[k][v] += 1
            new = rubric(st)
            if views["fundamental"]["signal"] != new:
                views["fundamental"] = {"signal": new, "confidence": med.get(new, 0.6)}
        c = consensus.compute(views, "moderado", "equilibrado")
        r["new_fundamental"] = views.get("fundamental", {}).get("signal", "hold")
        r["new_system"] = c["rubric_signal"]
        r["new_score"] = c["weighted_score"] or 0.0

    preds = {
        "Sempre hold": lambda r: "hold",
        "Régua original - sistema (master LLM, real)": lambda r: r["signal"],
        "Régua original - só fundamentalista (LLM, real)": lambda r: r["specialists"]["fundamental"],
        "Régua NOVA - só fundamentalista (sim.)": lambda r: r["new_fundamental"],
        "Régua NOVA - sistema (sim.)": lambda r: r["new_system"],
    }
    out = {"scenarios": len(rows), "labels": dict(Counter(r["label"] for r in rows)),
           "criteria_status_non_financial": {k: dict(v) for k, v in fail.items()},
           "overall": {k: an.metrics(rows, f) for k, f in preds.items()},
           "distributions": {
               "Régua original - sistema": an.distributions(rows, "score", lambda r: r["signal"]),
               "Régua NOVA - sistema": an.distributions(rows, "new_score", lambda r: r["new_system"])},
           "by_period": {}}
    for name, a, b in an.PERIODS:
        sub = [r for r in rows if a <= r["month"][:4] <= b]
        out["by_period"][name] = {k: an.metrics(sub, preds[k]) for k in preds}
    (HERE / "summary_new_rule.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
    print(f"{len(rows)} cenários | gabarito {out['labels']}")
    print("\nstatus dos critérios (não financeiras):")
    for k, v in out["criteria_status_non_financial"].items():
        print(f"  {k:20s} {v}")
    print("\nTODOS")
    for k, m in out["overall"].items():
        print(f"  {k:50s} {an.fmt(m)}")
    print("\nDISTRIBUIÇÕES", json.dumps(out["distributions"], ensure_ascii=False))
    for p, d in out["by_period"].items():
        print(f"\n{p}")
        for k, m in d.items():
            print(f"  {k:50s} acc {m['accuracy']:.1%}  kappa {m['kappa']:+.2f}  b/h/s {m['buy_hold_sell']}")


if __name__ == "__main__":
    main()
