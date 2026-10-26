"""Ferramentas do agente master: o dossiê do time, pronto para o LLM interpretar.

O estado do time (saídas dos especialistas, consenso calculado em Python, perfil)
é injetado por run_tool() como `team` — o LLM informa só o ticker (e o especialista,
em get_specialist_detail); não escolhe data, perfil nem pesos.

  get_team_report       -> sinal, confiança, horizonte e justificativa de cada
                           especialista + resumo do sentimento + consenso. Chamada primeiro.
  get_specialist_detail -> evidências e details completos de um especialista.
"""

from dataclasses import dataclass
from datetime import date

from portfolio_agents import config

MAX_TODAY_HEADLINES = 3
SENTIMENT_SUMMARY_FIELDS = ("net_weighted", "net_today", "net_previous",
                            "shift_today_vs_previous", "relevant_news", "relevant_today",
                            "company_negative_today", "company_negative_previous")
NEWS_FIELDS = ("published", "days_ago", "source", "title", "sentiment", "relevance", "note")


@dataclass
class TeamContext:
    """O que o master enxerga de um ticker (montado pelo agente master)."""
    state: object          # team.TeamState (sem import: evita ciclo team -> master -> tools)
    consensus: dict


def _sentiment_summary(details: dict) -> dict:
    """Números do sentimento + até 3 notícias da empresa de hoje (não a lista inteira)."""
    s = details.get("summary", {})
    today = [n for n in details.get("news", [])
             if n.get("days_ago") == 0 and n.get("relevance") == "company"]
    return {**{k: s.get(k) for k in SENTIMENT_SUMMARY_FIELDS},
            "company_headlines_today": [{"title": n["title"], "sentiment": n["sentiment"]}
                                        for n in today[:MAX_TODAY_HEADLINES]]}


def _specialist(agent: str, result) -> dict:
    if result.output is None:
        return {"status": "missing", "reason": result.error}
    out = result.output
    view = {"status": "ok", "signal": out.signal, "confidence": out.confidence,
            "horizon": config.SPECIALIST_HORIZON[agent], "rationale": out.rationale}
    if agent == "sentiment" and out.details:
        view["summary"] = _sentiment_summary(out.details)
    return view


def _check(ticker: str, team: TeamContext) -> None:
    if ticker != team.state.ticker:
        raise ValueError(f"Este dossiê é de {team.state.ticker} (pedido: {ticker})")


def get_team_report(ticker: str, as_of_date: date, team: TeamContext) -> dict:
    """Pareceres dos três especialistas + consenso calculado em Python."""
    _check(ticker, team)
    state = team.state
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        "mode": state.mode,
        "investor": {"risk_profile": state.profile.risk_profile,
                     "objective": state.profile.objective},
        "specialists": {a: _specialist(a, state.results[a]) for a in config.SPECIALISTS
                        if a in state.results},
        "consensus": team.consensus,
    }


def get_specialist_detail(ticker: str, as_of_date: date, team: TeamContext, agent: str) -> dict:
    """Evidências e details completos de um especialista (sem links, cache e custo)."""
    _check(ticker, team)
    result = team.state.results.get(agent)
    if result is None or result.output is None:
        return {"agent": agent, "status": "missing",
                "reason": result.error if result else "não executado"}
    out = result.output
    details = {k: v for k, v in out.details.items() if k not in ("cache", "cost", "news")}
    if "news" in out.details:
        details["news"] = [{k: n.get(k) for k in NEWS_FIELDS} for n in out.details["news"]]
    return {"agent": agent, "signal": out.signal, "confidence": out.confidence,
            "rationale": out.rationale,
            "evidence": [vars(e) for e in out.evidence], "details": details}


# ---------------------------------------------------------------- schemas para a API

_TICKER = {"type": "string", "description": "B3 ticker without suffix, e.g. PETR4."}

TOOLS = [
    {
        "name": "get_team_report",
        "description": (
            "Returns the team report for a B3 stock: for each specialist (technical, "
            "fundamental, sentiment) its signal, confidence, time horizon and rationale, or "
            "status missing with the reason; for sentiment also its net sentiment numbers and "
            "today's company headlines. Plus the consensus computed in Python: weights of each "
            "specialist for this investor's profile and objective, votes, weighted_score (-1 to "
            "+1), majority_signal, agreement, divergences (buy vs sell pairs), missing "
            "specialists and rubric_signal (the rubric applied to the numbers only). Call this first."
        ),
        "input_schema": {"type": "object", "properties": {"ticker": _TICKER},
                         "required": ["ticker"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_specialist_detail",
        "description": (
            "Returns one specialist's full evidence list and details (e.g. every labeled news "
            "headline for sentiment). Use it only to investigate a divergence or a weak rationale."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"ticker": _TICKER,
                           "agent": {"type": "string", "enum": list(config.SPECIALISTS)}},
            "required": ["ticker", "agent"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

_HANDLERS = {
    "get_team_report": get_team_report,
    "get_specialist_detail": get_specialist_detail,
}


def run_tool(name: str, tool_input: dict, as_of_date: date, team: TeamContext) -> dict:
    """Executa a ferramenta pedida pelo LLM, injetando `as_of_date` e o estado do time."""
    if name not in _HANDLERS:
        raise ValueError(f"Ferramenta desconhecida: {name}")
    return _HANDLERS[name](as_of_date=as_of_date, team=team, **tool_input)
