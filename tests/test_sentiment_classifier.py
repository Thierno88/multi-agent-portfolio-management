"""Testes do classificador de notícias (chamada 1) com LLM falso: mensagem, validação e cache."""

import json
from types import SimpleNamespace as NS

from portfolio_agents.agents import sentiment_classifier as clf
from portfolio_agents.data.news import NewsBatch


def news_item(i, title="Petrobras sobe", multi=False):
    return {"id": i, "published": "2024-06-01T12:00-03:00", "date": "2024-06-01",
            "source": "Money Times", "domain": "moneytimes.com.br", "title": title,
            "link": "x", "n_sources": 1, "multi_ticker": multi}


def make_batch(n=2, path=""):
    return NewsBatch(ticker="PETR4", as_of_date="2024-06-03", mode="backtest",
                     cutoff="2024-06-03T00:00-03:00", terms=["PETR4", "Petrobras"],
                     fetched_at="x", items=[news_item(i) for i in range(1, n + 1)], path=path)


class FakeLLM:
    model = "fake-model"

    def __init__(self, labels_per_call):
        self.responses = [NS(stop_reason="end_turn",
                             content=[NS(type="text", text=json.dumps({"labels": labels}))])
                          for labels in labels_per_call]
        self.calls = []

    def create(self, system, messages, **kwargs):
        self.calls.append({"system": system, "messages": messages, **kwargs})
        return self.responses.pop(0)


def label(i, s="positive", r="company"):
    return {"id": i, "sentiment": s, "relevance": r, "note": "ok"}


def test_build_message_lists_ids_and_flags():
    batch = make_batch(0)
    batch.items = [news_item(1), news_item(2, "Balanços: VALE3, PETR4, ITUB4", multi=True)]
    msg = clf.build_message(batch, batch.items)
    assert "Company names: Petrobras" in msg
    assert "[1] 2024-06-01 | Money Times | Petrobras sobe" in msg
    assert msg.endswith("ITUB4 (multi-ticker)")


def test_merge_ignores_unknown_duplicate_and_invalid_labels():
    items = [news_item(1), news_item(2), news_item(3)]
    merged = clf.merge(items, [label(1), label(1, "negative"), label(9),
                               {"id": 2, "sentiment": "great", "relevance": "company", "note": ""}])
    assert [m["id"] for m in merged] == [1]          # 2 inválido, 3 sem rótulo
    assert merged[0]["sentiment"] == "positive"      # o 1º rótulo do id vale


def test_classify_calls_llm_once_per_model_and_saves(tmp_path):
    path = tmp_path / "PETR4.json"
    batch = make_batch(2, str(path))
    llm = FakeLLM([[label(1), label(2, "negative", "market")]])
    out = clf.classify(llm, batch)
    assert [(o["id"], o["sentiment"], o["relevance"]) for o in out] == [
        (1, "positive", "company"), (2, "negative", "market")]
    assert llm.calls[0]["output_config"]["format"]["schema"] is clf.LABELS_SCHEMA
    assert "tools" not in llm.calls[0]
    # segunda vez: lê os rótulos gravados, sem chamar o LLM
    reloaded = NewsBatch.load(path)
    assert clf.classify(llm, reloaded) == out and len(llm.calls) == 1


def test_classify_splits_in_batches(monkeypatch):
    monkeypatch.setattr(clf, "BATCH_SIZE", 2)
    batch = make_batch(3)
    llm = FakeLLM([[label(1), label(2)], [label(3)]])
    assert len(clf.classify(llm, batch)) == 3 and len(llm.calls) == 2


def test_classify_without_news_does_not_call_llm():
    llm = FakeLLM([])
    assert clf.classify(llm, make_batch(0)) == [] and llm.calls == []
