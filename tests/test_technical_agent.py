"""Testa o loop do agente técnico com um LLM falso (sem rede, sem custo)."""

import json
from datetime import date
from types import SimpleNamespace as NS

import pytest

from portfolio_agents.agents import technical

AS_OF = date(2024, 6, 3)
FINAL = {
    "ticker": "XXXX", "as_of_date": "1999-01-01", "signal": "hold", "confidence": 0.4,
    "rationale": "Sinais mistos.",
    "evidence": [{"source": "get_technical_snapshot.rsi_14", "date": "2024-05-31", "content": "RSI 50"}],
}


class Block(NS):
    def to_dict(self):
        return dict(vars(self))


class FakeLLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def create(self, system, messages, **kwargs):
        self.calls.append([dict(m) for m in messages])
        return next(self.responses)


def tool_call(name, tool_input):
    block = Block(type="tool_use", id="tu_1", name=name, input=tool_input)
    return NS(stop_reason="tool_use", content=[block])


def final_answer(data):
    return NS(stop_reason="end_turn", content=[Block(type="text", text=json.dumps(data))])


@pytest.fixture(autouse=True)
def fake_tool(monkeypatch):
    seen = {}

    def run_tool(name, tool_input, as_of_date):
        seen.update(name=name, as_of_date=as_of_date)
        return {"rsi_14": 50}

    monkeypatch.setattr(technical.tools, "run_tool", run_tool)
    return seen


def test_loop_runs_tool_and_returns_contract(fake_tool):
    llm = FakeLLM([tool_call("get_technical_snapshot", {"ticker": "PETR4"}), final_answer(FINAL)])
    out = technical.analyze("PETR4", AS_OF, llm)
    assert fake_tool == {"name": "get_technical_snapshot", "as_of_date": AS_OF}
    # Ticker e data são sobrescritos pelo orquestrador.
    assert out.ticker == "PETR4" and out.as_of_date == "2024-06-03"
    assert out.signal == "hold"
    tool_result = llm.calls[1][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "tu_1"


def test_tool_error_is_sent_back_to_llm(monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError("sem dados")

    monkeypatch.setattr(technical.tools, "run_tool", boom)
    llm = FakeLLM([tool_call("get_technical_snapshot", {"ticker": "ZZZZ3"}), final_answer(FINAL)])
    technical.analyze("ZZZZ3", AS_OF, llm)
    result = llm.calls[1][-1]["content"][0]
    assert result["is_error"] is True and "sem dados" in result["content"]


def test_stops_after_max_turns():
    llm = FakeLLM([tool_call("get_technical_snapshot", {"ticker": "PETR4"})] * technical.MAX_TURNS)
    with pytest.raises(RuntimeError):
        technical.analyze("PETR4", AS_OF, llm)


def test_user_request_goes_into_first_message():
    llm = FakeLLM([final_answer(FINAL)])
    technical.analyze("PETR4", AS_OF, llm, request="  Foque no RSI.  ")
    first = llm.calls[0][0]["content"]
    assert "Ticker: PETR4" in first and first.endswith("Request:\nFoque no RSI.")


def test_empty_request_is_omitted():
    assert "Request" not in technical.build_user_message("PETR4", AS_OF, "  \n ")


def test_refusal_raises():
    llm = FakeLLM([NS(stop_reason="refusal", content=[])])
    with pytest.raises(RuntimeError):
        technical.analyze("PETR4", AS_OF, llm)
