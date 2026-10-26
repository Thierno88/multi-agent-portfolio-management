"""Loop genérico de agente com ferramentas, comum a todos os especialistas.

Cada agente (técnico, fundamentalista...) só define o prompt e as ferramentas;
a conversa com a API fica aqui:

  1. envia system prompt + mensagem do usuário + ferramentas;
  2. se o LLM pede ferramentas (stop_reason = tool_use), executa em Python
     injetando as_of_date e devolve os resultados;
  3. repete até o LLM responder o JSON do contrato (forçado pelo schema);
  4. valida com AgentOutput, sobrescrevendo ticker e data com os do orquestrador.

O master usa o mesmo loop com outro contrato (output_schema / output_cls).
"""

import json
from datetime import date
from typing import Callable

from portfolio_agents.contract import AGENT_OUTPUT_SCHEMA, AgentOutput

MAX_TURNS = 6

RunTool = Callable[..., dict]


def build_user_message(ticker: str, as_of_date: date, request: str = "",
                       context: dict[str, str] | None = None) -> str:
    """Primeira mensagem: ticker, data, contexto do usuário (perfil) e pedido livre."""
    message = f"Ticker: {ticker}\nAnalysis date: {as_of_date.isoformat()}"
    for key, value in (context or {}).items():
        message += f"\n{key}: {value}"
    if request.strip():
        message += f"\n\nRequest:\n{request.strip()}"
    return message


def _final_json(response) -> dict:
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


def _run_tools(response, run_tool: RunTool, as_of_date: date, tool_kwargs: dict) -> list[dict]:
    """Executa todos os pedidos de ferramenta da resposta (um tool_result para cada)."""
    results = []
    for block in response.content:
        if block.type != "tool_use":
            continue
        try:
            output = run_tool(block.name, block.input, as_of_date, **tool_kwargs)
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": json.dumps(output, ensure_ascii=False)})
        except Exception as e:  # erro vira resultado para o LLM, não derruba o loop
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": f"Error: {e}", "is_error": True})
    return results


def run_agent(
    llm,
    system_prompt: str,
    tools: list[dict],
    run_tool: RunTool,
    ticker: str,
    as_of_date: date,
    request: str = "",
    effort: str = "low",
    max_turns: int = MAX_TURNS,
    user_context: dict[str, str] | None = None,
    tool_kwargs: dict | None = None,
    output_schema: dict = AGENT_OUTPUT_SCHEMA,
    output_cls: type = AgentOutput,
):
    """Conduz a conversa até o LLM devolver o contrato de saída.

    user_context: linhas extras na 1ª mensagem (ex.: perfil do investidor).
    tool_kwargs:  argumentos injetados em toda chamada de ferramenta, além de
                  as_of_date (ex.: perfil de risco) — o LLM não os escolhe.
    output_schema / output_cls: contrato da resposta final (padrão: o dos especialistas).
    """
    tool_kwargs = tool_kwargs or {}
    messages = [{"role": "user",
                 "content": build_user_message(ticker, as_of_date, request, user_context)}]
    for _ in range(max_turns):
        response = llm.create(
            system_prompt,
            messages,
            tools=tools,
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": output_schema},
            },
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"LLM parou com stop_reason={response.stop_reason}")
        if response.stop_reason != "tool_use":
            data = _final_json(response)
            # Ticker e data vêm do orquestrador, não do LLM.
            data.update(ticker=ticker, as_of_date=as_of_date.isoformat())
            return output_cls(**data)
        messages.append({"role": "assistant", "content": [b.to_dict() for b in response.content]})
        messages.append({"role": "user",
                         "content": _run_tools(response, run_tool, as_of_date, tool_kwargs)})
    raise RuntimeError(f"Agente não concluiu em {max_turns} chamadas")
