"""Roda o time completo (master) ou um agente especialista. Edite as variáveis e execute.

AGENT = "master": os três especialistas + consenso + agente master (team.py), com
recomendação final comprar / manter / vender para o perfil do investidor.
Os agentes só veem dados ANTERIORES a AS_OF_DATE, exceto o instante da decisão
(preço e notícias), conforme config.RUN_MODE (live: agora; backtest: abertura).
O perfil do investidor vem de user_profile.json (ou de PROFILE_OVERRIDE abaixo).
"""

import json
from datetime import date

# ============================ EDITE AQUI ============================
AGENT = "master"                  # "master" (time completo), "technical", "fundamental" ou "sentiment"
TICKERS = ["PETR4"]               # um ou mais tickers (uma execução por ticker)
AS_OF_DATE = date.today()         # dia da decisão; ex.: date(2024, 6, 3) para o passado
# (config.RUN_MODE = "live" exige hoje; para o passado use "backtest")

PROMPT = """
Analise a ação e diga se devo comprar, vender ou manter.
Explique de forma resumida o raciocínio para a decisão.
"""

# None = usa user_profile.json. Para testar outro perfil sem editar o arquivo:
# {"risk_profile": "arrojado", "objective": "crescimento"}
#   risk_profile: conservador | moderado | arrojado
#   objective:    renda | crescimento | equilibrado
PROFILE_OVERRIDE = None

SNAPSHOT_ONLY = False  # True: só mostra os dados das ferramentas (sentimento: as notícias), sem LLM
SHOW_JSON = False      # True: imprime também o JSON completo do contrato
# ====================================================================

SIGNAL_LABEL = {"buy": "BUY", "sell": "SELL", "hold": "HOLD"}


def get_profile():
    from portfolio_agents import user_profile
    return user_profile.UserProfile(**PROFILE_OVERRIDE) if PROFILE_OVERRIDE else user_profile.load()


def print_output(output):
    print(f"\n{'=' * 70}\n{output.ticker} em {output.as_of_date}")
    print(f"Sinal: {SIGNAL_LABEL[output.signal]}   Confiança: {output.confidence:.0%}")
    print("\nExplicação:")
    print(output.rationale)
    print("\nEvidências:")
    for e in output.evidence:
        print(f"  - [{e.source}] {e.content}")
    if output.details.get("news") is not None:
        print_news_details(output.details)
    if SHOW_JSON:
        print(json.dumps(output.to_dict(), indent=2, ensure_ascii=False))


SENTIMENT_LABEL = {"positive": "+", "neutral": "=", "negative": "-"}


def print_cost(cost):
    c, d, t = cost["classification"], cost["decision"], cost["total"]
    classification = "do cache" if c["calls"] == 0 else f"{c['calls']} chamadas US$ {c['usd']:.5f}"
    print(f"\nCusto deste ticker: US$ {t['usd']:.5f} | classificação: {classification} | "
          f"decisão: {d['calls']} chamadas US$ {d['usd']:.5f} | "
          f"{t['input_tokens']} tokens entrada, {t['output_tokens']} saída")


def print_news_details(details):
    print_cost(details["cost"])
    s = details["summary"]
    print(f"\nNotícias até {details['news_cutoff']} ({details['mode']}): {s['n_news']} encontradas, "
          f"{s['n_classified']} rotuladas | rubrica só com números: {details['rubric_signal']}")
    print(f"Saldo ponderado {s['net_weighted']} | hoje {s['net_today']} "
          f"({s['relevant_today']} relevantes) | dias anteriores {s['net_previous']} "
          f"({s['relevant_previous']} relevantes)")
    for n in sorted(details["news"], key=lambda n: n["published"], reverse=True):
        if n["relevance"] != "irrelevant":
            day = "hoje" if n["days_ago"] == 0 else f"-{n['days_ago']}d "
            when = n["published"][11:16]  # HH:MM
            print(f"  [{SENTIMENT_LABEL[n['sentiment']]}] {day} {when} {n['relevance']:7} "
                  f"{n['title'][:85]}  ({n['source']})")


def print_decision(d):
    """Resumo de uma decisão do master: recomendação, especialistas, consenso, custo."""
    det, c = d.details, d.details["consensus"]
    p = det["profile"]
    print(f"\n{'=' * 70}\n{d.ticker} em {d.as_of_date} ({det['mode']}) — "
          f"perfil {p['risk_profile']} / {p['objective']}")
    print(f"Recomendação: {d.action.upper()} ({d.signal})   Confiança: {d.confidence:.0%}"
          f"{' (limitada: especialista ausente)' if det['confidence_capped'] else ''}"
          f"   Horizonte: {d.horizon}")
    print(f"\n  {'especialista':13} {'sinal':6} {'conf':>5} {'peso':>5}  concorda")
    for v in d.agent_views:
        if v["status"] != "ok":
            print(f"  {v['agent']:13} ausente: {v['reason']}")
            continue
        print(f"  {v['agent']:13} {SIGNAL_LABEL[v['signal']]:6} {v['confidence']:>5.0%} "
              f"{v['weight']:>5.2f}  {'sim' if v['agrees'] else 'não'}")
    div = "; ".join(c["divergences"]) or "nenhuma"
    print(f"Consenso (Python): score {c['weighted_score']} | acordo {c['agreement']} | "
          f"rubrica: {c['rubric_signal']} | divergências: {div}")
    print(f"\nExplicação:\n{d.rationale}")
    print(f"Encaixe no perfil: {d.profile_fit}")
    if d.key_risks:
        print("Riscos:\n" + "\n".join(f"  - {r}" for r in d.key_risks))
    cost, lat = det["cost"], det["latency_s"]
    parts = ", ".join(f"{a} {cost[a]['usd']:.4f}" for a in (*SPECIALIST_ORDER, "master"))
    print(f"\nCusto: US$ {cost['total']['usd']:.4f} ({parts})")
    print(f"Latência: {lat['total']} s (especialistas {'em paralelo' if lat['parallel'] else 'em sequência'} "
          f"{lat['specialists_wall']} s, master {lat['master']} s)")
    if SHOW_JSON:
        print(json.dumps(d.to_dict(), indent=2, ensure_ascii=False, default=str))


SPECIALIST_ORDER = ("technical", "fundamental", "sentiment")


def run_master(profile):
    from portfolio_agents import team

    run = team.run_team(TICKERS, AS_OF_DATE, profile, request=PROMPT)
    total = sum(c.total_cost for c in run.clients.values())
    calls = sum(c.n_calls for c in run.clients.values())
    print(f"Execução {run.run_id} ({run.mode}) — custo total US$ {total:.4f} em {calls} chamadas")
    for d in run.decisions.values():
        print_decision(d)
    for reason in run.skipped.values():
        print(f"\nDescartado: {reason}")
    if run.record_path:
        print(f"\nRegistro: {run.record_path}")


def print_snapshots(profile):
    for ticker in TICKERS:
        if AGENT == "sentiment":
            from portfolio_agents.data.news import get_news
            batch = get_news(ticker, AS_OF_DATE)
            print(f"\n{ticker}: {len(batch.items)} notícias até {batch.cutoff} (cache: {batch.path})")
            for n in batch.items:
                print(f"  {n['published'][5:16]} | {n['source']:20.20} | {n['title'][:100]}")
            continue
        if AGENT == "technical":
            from portfolio_agents.tools.technical import get_technical_snapshot
            outputs = [get_technical_snapshot(ticker, AS_OF_DATE)]
        else:
            from portfolio_agents.tools import fundamental as f
            outputs = [f.get_graham_checklist(ticker, AS_OF_DATE, profile.risk_profile),
                       f.get_fundamental_snapshot(ticker, AS_OF_DATE)]
        for out in outputs:
            print(json.dumps(out, indent=2, ensure_ascii=False))


def main():
    profile = get_profile()
    print(f"Perfil: risco {profile.risk_profile}, objetivo {profile.objective}")
    if AGENT == "master":
        run_master(profile)
        return
    if SNAPSHOT_ONLY:
        print_snapshots(profile)
        return

    from portfolio_agents.agents import fundamental, sentiment, technical
    from portfolio_agents.llm import LLMClient

    llm = LLMClient(AGENT)
    if AGENT == "technical":
        results = {t: technical.analyze(t, AS_OF_DATE, llm, request=PROMPT) for t in TICKERS}
        skipped = {}
    elif AGENT == "sentiment":
        results, skipped = sentiment.analyze_many(TICKERS, AS_OF_DATE, llm, request=PROMPT)
    else:
        results, skipped = fundamental.analyze_many(TICKERS, AS_OF_DATE, llm, request=PROMPT,
                                                    profile=profile)

    print(f"Custo: US$ {llm.total_cost:.5f}  ({llm.n_calls} chamadas | "
          f"{llm.total_input_tokens} tokens entrada | {llm.total_output_tokens} tokens saída)")
    for output in results.values():
        print_output(output)
    for reason in skipped.values():
        print(f"\nDescartado: {reason}")
    print(f"\nLog: {llm.log_path}")


if __name__ == "__main__":
    main()
