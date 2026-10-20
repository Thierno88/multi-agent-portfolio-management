"""Testes da agregação de sentimento (sentiment.py): pesos por dia e relevância, saldos e rubrica."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from portfolio_agents import sentiment

CUTOFF = datetime(2024, 6, 3, 13, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def item(days_ago=0, s="positive", rel="company"):
    published = (CUTOFF - timedelta(days=days_ago, hours=1)).isoformat()
    return {"published": published, "sentiment": s, "relevance": rel}


def test_days_ago_counts_calendar_days_in_b3_time():
    assert sentiment.days_ago({"published": "2024-06-03T00:05-03:00"}, CUTOFF) == 0
    assert sentiment.days_ago({"published": "2024-06-02T23:55-03:00"}, CUTOFF) == 1
    assert sentiment.days_ago({"published": "2024-06-03T02:55+00:00"}, CUTOFF) == 1  # 23:55 BRT


def test_weight_is_relevance_times_day():
    assert sentiment.weight(item(0), CUTOFF) == 1.0
    assert sentiment.weight(item(1), CUTOFF) == 0.5
    assert sentiment.weight(item(3, rel="market"), CUTOFF) == pytest.approx(0.1)
    assert sentiment.weight(item(4), CUTOFF) == 0           # fora da janela
    assert sentiment.weight(item(0, rel="irrelevant"), CUTOFF) == 0


def test_today_weighs_more_than_previous_days():
    # +1 hoje (peso 1) e -1 ontem (peso 0,5) -> (1 - 0,5) / 1,5
    s = sentiment.summary([item(0), item(1, "negative")], CUTOFF)
    assert s["net_weighted"] == pytest.approx(1 / 3, abs=1e-3)
    assert s["net_today"] == 1.0 and s["net_previous"] == -1.0
    assert s["shift_today_vs_previous"] == 2.0


def test_net_previous_weights_days():
    # ontem -1 (peso 0,5) e 3 dias atrás +1 (peso 0,2) -> (-0,5 + 0,2) / 0,7
    s = sentiment.summary([item(1, "negative"), item(3)], CUTOFF)
    assert s["net_previous"] == pytest.approx(-0.3 / 0.7, abs=1e-3)
    assert s["net_today"] is None and s["shift_today_vs_previous"] is None


def test_summary_counts_and_company_negative():
    s = sentiment.summary([item(0, "negative"), item(0, "neutral", "market"),
                           item(0, "positive", "irrelevant"), item(2, "negative")], CUTOFF)
    assert s["relevant_news"] == 3 and s["relevant_today"] == 2 and s["relevant_previous"] == 1
    assert s["company_negative_today"] == 1 and s["company_negative_previous"] == 1
    assert s["counts_today"] == {"positive": 0, "neutral": 1, "negative": 1, "irrelevant": 1}


def test_summary_empty():
    s = sentiment.summary([], CUTOFF)
    assert s["net_weighted"] is None and s["relevant_news"] == 0


@pytest.mark.parametrize("net, n, expected", [
    (0.5, 3, "buy"), (-0.5, 3, "sell"), (0.1, 3, "hold"), (0.9, 1, "hold"), (None, 0, "hold"),
])
def test_rubric_signal(net, n, expected):
    assert sentiment.rubric_signal({"net_weighted": net, "relevant_news": n}) == expected
