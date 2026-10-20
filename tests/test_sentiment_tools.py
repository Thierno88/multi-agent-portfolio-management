"""Testes das ferramentas do agente de sentimento: snapshot, títulos e injeção de dados."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from portfolio_agents.tools import sentiment as tools

AS_OF = date(2024, 6, 3)
CUTOFF = datetime(2024, 6, 3, 13, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def item(i, hours_ago, s="positive", rel="company"):
    published = CUTOFF - timedelta(hours=hours_ago)
    return {"id": i, "published": published.isoformat(timespec="minutes"),
            "date": published.date().isoformat(), "source": "Valor", "title": f"Notícia {i}",
            "sentiment": s, "relevance": rel, "note": "n", "n_sources": 1,
            "multi_ticker": False, "link": "x"}


def ctx():
    items = [item(1, 2, "negative", "market"),       # hoje, mercado
             item(2, 3),                             # hoje, empresa
             item(3, 4, "neutral", "irrelevant"),    # hoje, irrelevante
             item(4, 20),                            # ontem, empresa
             item(5, 1, "neutral", "company")]       # hoje, empresa, mais recente
    return tools.NewsContext(ticker="PETR4", cutoff=CUTOFF, mode="live", n_fetched=6,
                             items=items)


def test_snapshot_summary_and_headlines():
    out = tools.get_sentiment_snapshot("PETR4", AS_OF, ctx())
    assert out["news_cutoff"] == "2024-06-03T13:00-03:00" and out["mode"] == "live"
    assert out["day_weights"]["0"] == 1.0
    s = out["summary"]
    assert s["n_news"] == 6 and s["n_classified"] == 5 and not s["truncated"]
    assert s["relevant_today"] == 3 and s["relevant_previous"] == 1
    # hoje primeiro; no dia, empresa antes de mercado; depois os mais recentes; sem irrelevant
    assert [h["id"] for h in out["headlines"]] == [5, 2, 1, 4]
    first, yesterday = out["headlines"][0], out["headlines"][-1]
    assert first["days_ago"] == 0 and first["weight"] == 1.0 and "link" not in first
    assert yesterday["days_ago"] == 1 and yesterday["weight"] == 0.5


def test_headlines_include_irrelevant():
    out = tools.get_headlines("PETR4", AS_OF, ctx())
    assert [h["id"] for h in out["headlines"]] == [5, 2, 1, 3, 4]


def test_other_ticker_is_an_error():
    with pytest.raises(ValueError):
        tools.get_sentiment_snapshot("VALE3", AS_OF, ctx())


def test_run_tool_injects_date_and_news():
    out = tools.run_tool("get_headlines", {"ticker": "PETR4"}, AS_OF, news=ctx())
    assert out["as_of_date"] == "2024-06-03"
    with pytest.raises(ValueError):
        tools.run_tool("get_prices", {}, AS_OF, news=ctx())
