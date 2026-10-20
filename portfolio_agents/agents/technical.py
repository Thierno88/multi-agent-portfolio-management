"""Agente técnico: o LLM consulta as ferramentas de indicadores e emite um sinal.

Só define o prompt e as ferramentas; o loop de conversa está em agents/base.py.
"""

from datetime import date

from portfolio_agents import config
from portfolio_agents.agents import base
from portfolio_agents.agents.base import build_user_message  # noqa: F401 (reexportado)
from portfolio_agents.contract import AgentOutput
from portfolio_agents.llm import LLMClient
from portfolio_agents.tools import technical as tools

MAX_TURNS = base.MAX_TURNS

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


def analyze(
    ticker: str,
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
) -> AgentOutput:
    """Roda o agente técnico para `ticker` usando apenas dados anteriores a `as_of_date`.

    `request` é um pedido livre do usuário (foco, horizonte, nível de detalhe).
    """
    return base.run_agent(
        llm or LLMClient("technical"),
        SYSTEM_PROMPT,
        tools.TOOLS,
        tools.run_tool,  # lido na hora da chamada: os testes podem substituí-lo
        ticker,
        as_of_date,
        request=request,
        effort=config.AGENT_LLM["technical"]["effort"],
    )
