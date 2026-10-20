"""Roda um agente especialista (técnico ou fundamentalista). Edite as variáveis e execute.

Os agentes só veem dados ANTERIORES a AS_OF_DATE; o fundamentalista também
recebe o preço de decisão do próprio dia (abertura, em backtest).
O perfil do investidor vem de user_profile.json (ou de PROFILE_OVERRIDE abaixo).
"""

import json
from datetime import date

# ============================ EDITE AQUI ============================
AGENT = "fundamental"             # "technical" ou "fundamental"
TICKERS = ["WEGE3", "PETR4"]      # um ou mais tickers (uma execução do agente por ticker)
AS_OF_DATE = date(2026, 10, 20)   # dia da decisão

PROMPT = """
Analise a ação e diga se devo comprar, vender ou manter.
Explique de forma resumida o raciocínio para a decisão.
"""

# None = usa user_profile.json. Para testar outro perfil sem editar o arquivo:
# {"risk_profile": "arrojado", "objective": "crescimento"}
#   risk_profile: conservador | moderado | arrojado
#   objective:    renda | crescimento | equilibrado
PROFILE_OVERRIDE = None

SNAPSHOT_ONLY = False  # True: só mostra os dados das ferramentas, sem chamar o LLM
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
    if SHOW_JSON:
        print(json.dumps(output.to_dict(), indent=2, ensure_ascii=False))


def print_snapshots(profile):
    for ticker in TICKERS:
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

    from portfolio_agents.agents import fundamental, technical
    from portfolio_agents.llm import LLMClient

    llm = LLMClient(AGENT)
    if AGENT == "technical":
        results = {t: technical.analyze(t, AS_OF_DATE, llm, request=PROMPT) for t in TICKERS}
        skipped = {}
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
