"""Agente técnico: o LLM consulta as ferramentas de indicadores e emite um sinal."""

import json
from datetime import date

from portfolio_agents import config
from portfolio_agents.contract import AGENT_OUTPUT_SCHEMA, AgentOutput
from portfolio_agents.llm import LLMClient
from portfolio_agents.tools import technical as tools

MAX_TURNS = 6

SYSTEM_PROMPT = """You are the technical analyst in a multi-agent portfolio management team \
covering Brazilian stocks (B3). A portfolio manager combines your view with fundamental and \
sentiment analysts' views.

Your job: given a ticker and an analysis date, decide whether the stock's technical picture \
supports buy, hold or sell over the next ~4 weeks.

How to work:
- Get the data with the tools. Start with get_technical_snapshot; use get_recent_prices only \
if you need to look at specific recent sessions.
- Weigh trend (price vs. SMA 20/50/200), momentum (RSI, MACD and its histogram), volatility, \
volume and relative strength vs. the Ibovespa. Say when signals conflict.
- Never compute new numbers. Quote only values returned by the tools.
- Returns, distances and volatility in tool outputs are fractions (0.05 = 5%).
- confidence (0 to 1) reflects how clear and consistent the signals are; mixed signals mean \
hold with low or moderate confidence.

The user may add a request (focus, horizon, level of detail). Follow it as long as it does \
not conflict with the rules above.

Output:
- rationale: in Brazilian Portuguese; 3 to 6 sentences unless the request asks otherwise.
- evidence: 3 to 6 items. source = tool name and field (e.g. "get_technical_snapshot.rsi_14"), \
date = the last_trading_date of the data, content = the value and what it indicates."""


def _final_json(response) -> dict:
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


def _run_tools(response, as_of_date: date) -> list[dict]:
    results = []
    for block in response.content:
        if block.type != "tool_use":
            continue
        try:
            output = tools.run_tool(block.name, block.input, as_of_date)
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": json.dumps(output, ensure_ascii=False)})
        except Exception as e:  # erro vira resultado para o LLM, não derruba o loop
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": f"Error: {e}", "is_error": True})
    return results


def build_user_message(ticker: str, as_of_date: date, request: str = "") -> str:
    message = f"Ticker: {ticker}\nAnalysis date: {as_of_date.isoformat()}"
    if request.strip():
        message += f"\n\nRequest:\n{request.strip()}"
    return message


def analyze(
    ticker: str,
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
) -> AgentOutput:
    """Roda o agente técnico para `ticker` usando apenas dados anteriores a `as_of_date`.

    `request` é um pedido livre do usuário (foco, horizonte, nível de detalhe).
    """
    llm = llm or LLMClient("technical")
    messages = [{"role": "user", "content": build_user_message(ticker, as_of_date, request)}]
    for _ in range(MAX_TURNS):
        response = llm.create(
            SYSTEM_PROMPT,
            messages,
            tools=tools.TOOLS,
            output_config={
                "effort": config.LLM_EFFORT,
                "format": {"type": "json_schema", "schema": AGENT_OUTPUT_SCHEMA},
            },
        )
        if response.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"LLM parou com stop_reason={response.stop_reason}")
        if response.stop_reason != "tool_use":
            data = _final_json(response)
            # Ticker e data vêm do orquestrador, não do LLM.
            data.update(ticker=ticker, as_of_date=as_of_date.isoformat())
            return AgentOutput(**data)
        messages.append({"role": "assistant", "content": [b.to_dict() for b in response.content]})
        messages.append({"role": "user", "content": _run_tools(response, as_of_date)})
    raise RuntimeError(f"Agente não concluiu em {MAX_TURNS} chamadas")
