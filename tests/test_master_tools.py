"""Testes das ferramentas do master: dossiê do time, resumo do sentimento e injeção do estado."""

from datetime import date

import pytest

from portfolio_agents import consensus
from portfolio_agents.contract import AgentOutput
from portfolio_agents.team import SpecialistResult, TeamState
from portfolio_agents.tools import master as tools
from portfolio_agents.user_profile import UserProfile

AS_OF = date(2024, 6, 3)


def result(agent, signal=None, details=None, error=None):
    out = None if error else AgentOutput(
        ticker="PETR4", as_of_date=AS_OF.isoformat(), signal=signal, confidence=0.6,
        rationale=f"{agent} r", evidence=[{"source": "s", "date": "d", "content": "c"}],
        details=details or {})
    return SpecialistResult(agent, out, error, {}, 1.0)


SENTIMENT_DETAILS = {
    "summary": {"net_weighted": 0.4, "net_today": 0.5, "relevant_today": 2},
    "news": [{"published": "2024-06-03T09:00-03:00", "days_ago": 0, "source": "Valor",
              "title": "Petrobras sobe", "sentiment": "positive", "relevance": "company",
              "note": "n", "link": "x", "n_sources": 1},
             {"published": "2024-06-02T09:00-03:00", "days_ago": 1, "source": "Valor",
              "title": "Ontem", "sentiment": "neutral", "relevance": "company",
              "note": "n", "link": "x", "n_sources": 1}],
    "cache": "c", "cost": {},
}


def ctx():
    state = TeamState("PETR4", AS_OF, "backtest", UserProfile("arrojado", "renda"))
    state.results = {"technical": result("technical", "buy"),
                     "fundamental": result("fundamental", error="LookupError: sem balanço"),
                     "sentiment": result("sentiment", "buy", SENTIMENT_DETAILS)}
    cons = consensus.compute(state.views(), "arrojado", "renda")
    return tools.TeamContext(state, cons)


def test_team_report():
    out = tools.get_team_report("PETR4", AS_OF, ctx())
    assert out["investor"] == {"risk_profile": "arrojado", "objective": "renda"}
    s = out["specialists"]
    assert s["technical"]["signal"] == "buy" and s["technical"]["horizon"] == "~4 weeks"
    assert s["fundamental"] == {"status": "missing", "reason": "LookupError: sem balanço"}
    summary = s["sentiment"]["summary"]
    assert summary["net_today"] == 0.5
    assert summary["company_headlines_today"] == [{"title": "Petrobras sobe", "sentiment": "positive"}]
    assert out["consensus"]["missing"] == ["fundamental"]


def test_specialist_detail_drops_links_and_cache():
    out = tools.get_specialist_detail("PETR4", AS_OF, ctx(), "sentiment")
    assert "cache" not in out["details"] and "cost" not in out["details"]
    assert "link" not in out["details"]["news"][0] and len(out["details"]["news"]) == 2
    assert out["evidence"] == [{"source": "s", "date": "d", "content": "c"}]
    missing = tools.get_specialist_detail("PETR4", AS_OF, ctx(), "fundamental")
    assert missing["status"] == "missing"


def test_run_tool_injects_state_and_checks_ticker():
    out = tools.run_tool("get_specialist_detail", {"ticker": "PETR4", "agent": "technical"},
                         AS_OF, team=ctx())
    assert out["signal"] == "buy"
    with pytest.raises(ValueError):
        tools.run_tool("get_specialist_detail", {"ticker": "VALE3", "agent": "technical"},
                       AS_OF, team=ctx())
    with pytest.raises(ValueError):   # o relatório vai na mensagem; não é ferramenta
        tools.run_tool("get_team_report", {"ticker": "PETR4"}, AS_OF, team=ctx())
    assert [t["name"] for t in tools.TOOLS] == ["get_specialist_detail"]
