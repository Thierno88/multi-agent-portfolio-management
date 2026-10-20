"""Testes do agente fundamentalista com LLM falso: loop, contrato e descarte de tickers."""

import json
from datetime import date
from types import SimpleNamespace as NS

from portfolio_agents.agents import fundamental
from portfolio_agents.user_profile import UserProfile

AS_OF = date(2024, 6, 3)
FINAL = {"ticker": "X", "as_of_date": "1999-01-01", "signal": "hold", "confidence": 0.5,
         "rationale": "Empresa sólida, mas cara.",
         "evidence": [{"source": "get_graham_checklist.criteria.pe_ratio", "date": "2024-02-21",
                       "content": "P/L 35 acima do limite 9,5"}]}


class Block(NS):
    def to_dict(self):
        return dict(vars(self))


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, system, messages, **kwargs):
        self.calls.append({"system": system, "messages": [dict(m) for m in messages], **kwargs})
        return self.responses.pop(0)


def two_tool_calls():
    return NS(stop_reason="tool_use", content=[
        Block(type="tool_use", id="t1", name="get_graham_checklist", input={"ticker": "WEGE3"}),
        Block(type="tool_use", id="t2", name="get_fundamental_snapshot", input={"ticker": "WEGE3"}),
    ])


def final():
    return NS(stop_reason="end_turn", content=[Block(type="text", text=json.dumps(FINAL))])


def test_parallel_tools_then_contract(monkeypatch):
    seen = []
    monkeypatch.setattr(fundamental.tools, "run_tool",
                        lambda name, inp, d, profile: seen.append((name, d, profile)) or {"ok": True})
    llm = FakeLLM([two_tool_calls(), final()])
    profile = UserProfile(risk_profile="arrojado", objective="renda")
    out = fundamental.analyze("WEGE3", AS_OF, llm, profile=profile)
    # data e perfil injetados pelo código, não escolhidos pelo LLM
    assert seen == [("get_graham_checklist", AS_OF, "arrojado"),
                    ("get_fundamental_snapshot", AS_OF, "arrojado")]
    first_message = llm.calls[0]["messages"][0]["content"]
    assert "aggressive" in first_message and "income" in first_message
    results = llm.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]  # ambos na mesma mensagem
    assert out.ticker == "WEGE3" and out.signal == "hold"
    assert llm.calls[0]["tools"] is fundamental.tools.TOOLS
    assert "Graham" in llm.calls[0]["system"]


def test_analyze_many_skips_tickers_without_data(monkeypatch):
    monkeypatch.setattr(fundamental, "check_ticker",
                        lambda t, d: None if t == "WEGE3" else f"{t}: sem preço de decisão")
    monkeypatch.setattr(fundamental.tools, "run_tool", lambda name, inp, d, profile: {"ok": True})
    llm = FakeLLM([final()])
    results, skipped = fundamental.analyze_many(["WEGE3", "OGXP3"], AS_OF, llm,
                                                profile=UserProfile())
    assert list(results) == ["WEGE3"]
    assert skipped == {"OGXP3": "OGXP3: sem preço de decisão"}


def test_analyze_many_survives_llm_error(monkeypatch):
    monkeypatch.setattr(fundamental, "check_ticker", lambda t, d: None)
    llm = FakeLLM([NS(stop_reason="refusal", content=[]), final()])
    results, skipped = fundamental.analyze_many(["AAAA3", "BBBB3"], AS_OF, llm, profile=UserProfile())
    assert list(results) == ["BBBB3"]
    assert "AAAA3" in skipped
