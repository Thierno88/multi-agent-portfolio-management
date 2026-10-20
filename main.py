"""Roda o agente técnico (Haiku). Edite as variáveis abaixo e execute o arquivo."""

import json
from datetime import date

# ============================ EDITE AQUI ============================
TICKER = "PETR4"
AS_OF_DATE = date(2026, 10, 14)  # o agente só vê pregões ANTERIORES a esta data

PROMPT = """
Analise o momento técnico da ação e diga se devo comprar, vender ou manter
nas próximas 4 semanas. Explique de forma resumida o raciocinio para a decisão.
"""

SNAPSHOT_ONLY = False  # True: só mostra os dados das ferramentas, sem chamar o LLM
SHOW_JSON = False      # True: imprime também o JSON completo do contrato
# ====================================================================

SIGNAL_LABEL = {"buy": "BUY", "sell": "SELL", "hold": "HOLD"}


def print_output(output, llm):
    print(
        f"Custo: US$ {llm.total_cost:.5f}  ({llm.n_calls} chamadas | "
        f"{llm.total_input_tokens} tokens entrada | {llm.total_output_tokens} tokens saída)"
    )
    print(f"\n{output.ticker} em {output.as_of_date}")
    print(f"Sinal: {SIGNAL_LABEL[output.signal]}   Confiança: {output.confidence:.0%}")
    print("\nExplicação:")
    print(output.rationale)
    print("\nEvidências:")
    for e in output.evidence:
        print(f"  - [{e.source}] {e.content}")
    print(f"\nLog: {llm.log_path}")


def main():
    if SNAPSHOT_ONLY:
        from portfolio_agents.tools.technical import get_technical_snapshot

        print(json.dumps(get_technical_snapshot(TICKER, AS_OF_DATE), indent=2, ensure_ascii=False))
        return

    from portfolio_agents.agents import technical
    from portfolio_agents.llm import LLMClient

    llm = LLMClient("technical")
    output = technical.analyze(TICKER, AS_OF_DATE, llm, request=PROMPT)
    print_output(output, llm)
    if SHOW_JSON:
        print(json.dumps(output.to_dict(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
