"""Testes do agente master com LLM falso: contrato próprio, campos do código e limite de confiança."""

import json
from datetime import date
from types import SimpleNamespace as NS

from portfolio_agents import consensus
from portfolio_agents.agents import master
from portfolio_agents.contract import MASTER_OUTPUT_SCHEMA, AgentOutput
from portfolio_agents.team import SpecialistResult, TeamState
from portfolio_agents.user_profile import UserProfile

AS_OF = date(2024, 6, 3)
FINAL = {"ticker": "X", "as_of_date": "1999-01-01", "signal": "buy", "confidence": 0.8,
         "rationale": "Técnico e sentimento fortes.", "horizon": "curto",
         "key_risks": ["volatilidade"], "divergences": [], "profile_fit": "Arrojado aceita.",
         "evidence": [{"source": "get_team_report.consensus.weighted_score",
                       "date": "2024-06-03", "content": "0,9"}]}


class Block(NS):
    def to_dict(self):
        return dict(vars(self))


class FakeLLM:
    model = "fake-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, system, messages, **kwargs):
        self.calls.append({"system": system, "messages": [dict(m) for m in messages], **kwargs})
        return self.responses.pop(0)


def tool_call():
    return NS(stop_reason="tool_use", content=[
        Block(type="tool_use", id="t1", name="get_specialist_detail",
              input={"ticker": "PETR4", "agent": "technical"})])


def final(data=FINAL):
    return NS(stop_reason="end_turn", content=[Block(type="text", text=json.dumps(data))])


def state(missing_fundamental=False):
    s = TeamState("PETR4", AS_OF, "backtest", UserProfile("arrojado", "equilibrado"))

    def ok(agent, signal):
        return SpecialistResult(agent, AgentOutput(ticker="PETR4", as_of_date="2024-06-03",
                                                   signal=signal, confidence=0.9,
                                                   rationale="r"), None, {}, 1.0)

    s.results = {"technical": ok("technical", "buy"), "sentiment": ok("sentiment", "buy"),
                 "fundamental": (SpecialistResult("fundamental", None, "sem balanço", {}, 0.1)
                                 if missing_fundamental else ok("fundamental", "hold"))}
    return s


def test_team_report_goes_in_first_message_and_one_call_suffices():
    st = state()
    cons = consensus.compute(st.views(), "arrojado", "equilibrado")
    llm = FakeLLM([final()])                       # sem nenhuma ferramenta
    master.decide(st, cons, llm)
    first = llm.calls[0]["messages"][0]["content"]
    report = json.loads(first.split("Team report: ", 1)[1].split("\n")[0])
    assert report["investor"]["risk_profile"] == "arrojado"
    assert report["specialists"]["technical"]["signal"] == "buy"
    assert report["consensus"]["weighted_score"] == cons["weighted_score"]
    assert [t["name"] for t in llm.calls[0]["tools"]] == ["get_specialist_detail"]


def test_decide_uses_master_contract_and_fills_code_fields():
    st = state()
    cons = consensus.compute(st.views(), "arrojado", "equilibrado")
    llm = FakeLLM([tool_call(), final()])
    d = master.decide(st, cons, llm)
    assert llm.calls[0]["output_config"]["format"]["schema"] is MASTER_OUTPUT_SCHEMA
    assert "aggressive" in llm.calls[0]["messages"][0]["content"]
    assert d.ticker == "PETR4" and d.as_of_date == "2024-06-03"
    assert d.action == "comprar" and d.horizon == "curto"
    views = {v["agent"]: v for v in d.agent_views}
    assert views["technical"]["agrees"] and not views["fundamental"]["agrees"]
    assert views["fundamental"]["weight"] == cons["weights"]["fundamental"]
    assert d.details["rubric_signal"] == cons["rubric_signal"]
    assert d.details["agrees_with_rubric"] == (d.signal == cons["rubric_signal"])
    assert set(d.details["specialists"]) == {"technical", "fundamental", "sentiment"}
    # o detalhe pedido pelo LLM foi montado com o estado injetado
    detail = json.loads(llm.calls[1]["messages"][-1]["content"][0]["content"])
    assert detail["agent"] == "technical" and detail["signal"] == "buy"


def test_missing_specialist_caps_confidence():
    st = state(missing_fundamental=True)
    cons = consensus.compute(st.views(), "arrojado", "equilibrado")
    d = master.decide(st, cons, FakeLLM([final()]))
    assert d.confidence == 0.6 and d.details["confidence_capped"]
    assert {v["agent"]: v["status"] for v in d.agent_views}["fundamental"] == "missing"
