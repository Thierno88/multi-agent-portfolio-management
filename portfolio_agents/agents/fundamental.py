"""Agente fundamentalista: interpreta o checklist de Graham e os fundamentos e emite um sinal.

Só define o prompt e as ferramentas (tools/fundamental.py); o loop de conversa
está em agents/base.py. O LLM decide buy/hold/sell seguindo uma rubrica, mas
todos os números vêm das ferramentas.

O perfil do usuário (user_profile.json) entra de duas formas:
- risk_profile -> injetado no checklist (limites de Graham do perfil);
- risk_profile + objective -> escritos na 1ª mensagem, para o LLM interpretar.

analyze()      -> um ticker
analyze_many() -> vários tickers, uma execução cada; tickers sem dados
                  (sem balanço, sem preço) são descartados e listados.
"""

import logging
from datetime import date

from portfolio_agents import user_profile
from portfolio_agents.agents import base
from portfolio_agents.contract import AgentOutput
from portfolio_agents.llm import LLMClient, effort_of
from portfolio_agents.tools import fundamental as tools
from portfolio_agents.user_profile import UserProfile

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the fundamental analyst in a multi-agent portfolio management team \
covering Brazilian stocks (B3). A portfolio manager combines your view with technical and \
sentiment analysts' views.

Your philosophy is Benjamin Graham's (The Intelligent Investor), adapted to the Brazilian \
market: buy solid companies with a record of earnings, a sound balance sheet, and only at a \
reasonable price. Your horizon is 6 to 12 months.

The investor's risk profile and objective are given in the first message. The checklist \
thresholds already reflect the risk profile (conservative = strict defensive-investor rules; \
aggressive = looser enterprising-investor rules), so judge the stock by the checklist as \
returned - do not re-tighten or relax it yourself.

How to work:
- Call get_graham_checklist and get_fundamental_snapshot (you may call both at once). Use \
get_financial_history only if you need to check a trend.
- The checklist is the core of your analysis; the snapshot gives context (margins, ROE, \
leverage, cash generation, how old the latest filing is).
- Never compute new numbers. Quote only values returned by the tools.
- Ratios are fractions (0.05 = 5%); money is in BRL millions.
- insufficient_data means the history is too short or missing - it is NOT a failure. Say \
which criteria could not be evaluated.
- The P/E limit moves with the Selic but never goes below a floor (selic.pe_limit already \
applies it). When the Selic is at an extreme of its 10-year range (see \
selic.percentile_10y), the limit becomes unusually loose (low rates) or rests on the floor \
(high rates); take that into account when judging valuation.
- Financial companies (banks, insurers): the checklist is not_applicable. Judge them only by \
the EPS-based valuation, dividends and earnings trend; confidence at most 0.5.

Decision rubric - apply it using summary.groups (quality = earnings_stability, eps_growth; \
balance = current_ratio, debt; price = pe_ratio, pb_ratio):
- buy: pe_ratio passes AND at least 1 price criterion passes AND quality has at least 1 \
pass AND balance has at least 1 pass.
- sell: (no price criterion passes AND no quality criterion passes) OR (no balance \
criterion passes AND earnings_stability fails).
- hold: everything else.
Follow the rubric; deviate only for a strong, explicit reason found in the data (for example \
a collapse in the latest earnings), and say so in the rationale.

Objective: for "income", weigh dividend_yield (snapshot) more; for "growth", weigh \
eps_growth and revenue growth more. The objective can tip a borderline case, never override \
the rubric.

Confidence (0 to 1) - use the full scale:
- 0.80-0.95: the rubric is clearly met with margin and the snapshot agrees.
- 0.60-0.80: the rubric is met but some criterion is borderline or the snapshot is mixed.
- 0.40-0.60: hold with mixed signals, or several criteria are insufficient_data.
- 0.20-0.40: little data (many insufficient_data) or financial company.

The user may add a request (focus, level of detail). Follow it as long as it does not conflict \
with the rules above.

Output:
- rationale: in Brazilian Portuguese; 3 to 6 sentences unless the request asks otherwise. \
Mention the risk profile, the group scores (quality, balance, price) and the decisive criteria.
- evidence: 3 to 6 items. source = tool name and field (e.g. \
"get_graham_checklist.criteria.pe_ratio"), date = the filing's published_on date (or the \
decision price date for price-based items), content = the value and what it indicates."""


def analyze(
    ticker: str,
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
    profile: UserProfile | None = None,
) -> AgentOutput:
    """Roda o agente fundamentalista para `ticker` com dados publicados antes de `as_of_date`.

    `profile`: perfil do usuário; se None, lido de user_profile.json.
    """
    profile = profile or user_profile.load()
    llm = llm or LLMClient("fundamental")
    return base.run_agent(
        llm,
        SYSTEM_PROMPT,
        tools.TOOLS,
        tools.run_tool,  # lido na hora da chamada: os testes podem substituí-lo
        ticker,
        as_of_date,
        request=request,
        effort=effort_of(llm, "fundamental"),
        user_context=profile.as_prompt_lines(),
        tool_kwargs={"profile": profile.risk_profile},
    )


def check_ticker(ticker: str, as_of_date: date) -> str | None:
    """Motivo para descartar o ticker (sem empresa, sem balanço, sem preço) ou None se ok."""
    try:
        ctx = tools.load_context(ticker, as_of_date)
    except Exception as e:
        return str(e)
    if ctx.price is None:
        return f"{ticker}: sem preço de decisão"
    return None


def analyze_many(
    tickers: list[str],
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
    profile: UserProfile | None = None,
) -> tuple[dict[str, AgentOutput], dict[str, str]]:
    """Uma execução por ticker. Devolve (resultados, descartados {ticker: motivo})."""
    llm = llm or LLMClient("fundamental")
    profile = profile or user_profile.load()
    results, skipped = {}, {}
    for ticker in tickers:
        reason = check_ticker(ticker, as_of_date)
        if reason:
            skipped[ticker] = reason
            log.info("descartado %s", reason)
            continue
        try:
            results[ticker] = analyze(ticker, as_of_date, llm, request, profile)
        except Exception as e:  # falha do LLM num ticker não interrompe os demais
            skipped[ticker] = f"{ticker}: erro na análise ({e})"
    return results, skipped
