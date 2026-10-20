"""Testes do agente de sentimento com LLM falso: duas chamadas, details e caso sem notícias."""

import json
from datetime import date
from types import SimpleNamespace as NS

from portfolio_agents.agents import sentiment as agent
from portfolio_agents.data.news import NewsBatch

AS_OF = date(2024, 6, 3)
FINAL = {"ticker": "X", "as_of_date": "1999-01-01", "signal": "buy", "confidence": 0.7,
         "rationale": "Notícias positivas sobre a empresa.",
         "evidence": [{"source": "get_sentiment_snapshot.top_headlines[id=1]",
                       "date": "2024-06-02", "content": "Petrobras anuncia recompra (positiva)"}]}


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


def text(data):
    return NS(stop_reason="end_turn", content=[Block(type="text", text=json.dumps(data))])


def tool_call():
    return NS(stop_reason="tool_use", content=[
        Block(type="tool_use", id="t1", name="get_sentiment_snapshot", input={"ticker": "PETR4"})])


def batch(n=2):
    items = [{"id": i, "published": f"2024-06-0{i}T12:00-03:00", "date": f"2024-06-0{i}",
              "source": "Valor", "domain": "valor.globo.com", "title": f"Petrobras notícia {i}",
              "link": "x", "n_sources": 1, "multi_ticker": False} for i in range(1, n + 1)]
    return NewsBatch(ticker="PETR4", as_of_date="2024-06-03", mode="backtest",
                     cutoff="2024-06-03T00:00-03:00", terms=["PETR4", "Petrobras"],
                     fetched_at="x", items=items)


def labels(*relevances):
    return {"labels": [{"id": i, "sentiment": "positive", "relevance": r, "note": "ok"}
                       for i, r in enumerate(relevances, start=1)]}


def test_classify_then_decide_and_attach_details(monkeypatch):
    monkeypatch.setattr(agent.news_data, "get_news", lambda t, d, mode, now: batch())
    seen = []
    real_run_tool = agent.tools.run_tool
    monkeypatch.setattr(agent.tools, "run_tool",
                        lambda name, inp, d, news: seen.append((name, d, news.ticker))
                        or real_run_tool(name, inp, d, news=news))
    llm = FakeLLM([text(labels("company", "market")), tool_call(), text(FINAL)])
    out = agent.analyze("PETR4", AS_OF, llm)

    assert len(llm.calls) == 3                     # 1 classificação + 2 do loop de decisão
    assert "tools" not in llm.calls[0]             # chamada 1 não usa ferramentas
    assert llm.calls[1]["tools"] is agent.tools.TOOLS
    assert seen == [("get_sentiment_snapshot", AS_OF, "PETR4")]   # data e notícias injetadas
    assert out.ticker == "PETR4" and out.as_of_date == "2024-06-03" and out.signal == "buy"
    d = out.details
    assert d["news_cutoff"] == "2024-06-03T00:00-03:00" and d["unclassified"] == 0
    assert [(n["title"], n["relevance"]) for n in d["news"]] == [
        ("Petrobras notícia 1", "company"), ("Petrobras notícia 2", "market")]
    assert d["summary"]["n_classified"] == 2 and d["rubric_signal"] == "buy"  # 2 positivas


class CountingLLM(FakeLLM):
    """FakeLLM com os contadores do LLMClient: cada chamada custa US$ 0,001 e 100/10 tokens."""
    total_cost, n_calls, total_input_tokens, total_output_tokens = 0.0, 0, 0, 0

    def create(self, system, messages, **kwargs):
        self.total_cost += 0.001
        self.n_calls += 1
        self.total_input_tokens += 100
        self.total_output_tokens += 10
        return super().create(system, messages, **kwargs)


def test_cost_split_by_step_and_cache_costs_nothing(monkeypatch):
    cached = batch()
    monkeypatch.setattr(agent.news_data, "get_news", lambda t, d, mode, now: cached)
    llm = CountingLLM([text(labels("company", "market")), tool_call(), text(FINAL),
                       tool_call(), text(FINAL)])
    llm.total_cost = 0.5  # o cliente já foi usado em outro ticker: conta só a diferença
    cost = agent.analyze("PETR4", AS_OF, llm).details["cost"]
    assert cost["classification"] == {"usd": 0.001, "calls": 1, "input_tokens": 100,
                                      "output_tokens": 10}
    assert cost["decision"]["calls"] == 2 and cost["decision"]["usd"] == 0.002
    assert cost["total"]["usd"] == 0.003 and cost["total"]["input_tokens"] == 300
    # segunda análise: rótulos já no lote (cache), só a decisão custa
    again = agent.analyze("PETR4", AS_OF, llm).details["cost"]
    assert again["classification"]["calls"] == 0 and again["total"]["calls"] == 2


def test_no_relevant_news_skips_decision_call(monkeypatch):
    monkeypatch.setattr(agent.news_data, "get_news", lambda t, d, mode, now: batch(1))
    llm = FakeLLM([text(labels("irrelevant"))])
    out = agent.analyze("PETR4", AS_OF, llm)
    assert len(llm.calls) == 1
    assert out.signal == "hold" and out.confidence == agent.NO_NEWS_CONFIDENCE
    assert out.details["summary"]["counts_previous"]["irrelevant"] == 1
    assert out.details["news"][0]["days_ago"] == 2   # 01/06 com corte em 03/06


def test_analyze_many_keeps_going_after_error(monkeypatch):
    def fake_get_news(t, d, mode, now):
        if t == "XPTO3":
            raise ConnectionError("sem rede")
        return batch(0)

    monkeypatch.setattr(agent.news_data, "get_news", fake_get_news)
    results, skipped = agent.analyze_many(["XPTO3", "PETR4"], AS_OF, FakeLLM([]))
    assert list(results) == ["PETR4"] and results["PETR4"].signal == "hold"
    assert "sem rede" in skipped["XPTO3"]
