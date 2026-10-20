"""Roda um agente especialista (técnico, fundamentalista ou sentimento). Edite e execute.

Os agentes só veem dados ANTERIORES a AS_OF_DATE; o fundamentalista também
recebe o preço de decisão do próprio dia (abertura, em backtest), e o de
sentimento, em modo live (config.PRICE_MODE), as notícias até o momento.
O perfil do investidor vem de user_profile.json (ou de PROFILE_OVERRIDE abaixo).
"""

import json
from datetime import date

# ============================ EDITE AQUI ============================
AGENT = "sentiment"             # "technical", "fundamental" ou "sentiment"
TICKERS = ["WEGE3", "PETR4"]      # um ou mais tickers (uma execução do agente por ticker)
AS_OF_DATE = date.today()         # dia da decisão; ex.: date(2024, 6, 3) para o passado
# (o sentimento em modo live, config.NEWS_MODE, exige hoje; para o passado use "backtest")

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
