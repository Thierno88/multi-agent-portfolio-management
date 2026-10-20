"""Testes do pipeline de notícias: corte point-in-time, janela, filtros, duplicadas e cache."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from portfolio_agents import config
from portfolio_agents.data import news

TZ = ZoneInfo("America/Sao_Paulo")
AS_OF = date(2024, 6, 3)
CUTOFF = datetime(2024, 6, 3, 10, 0, tzinfo=TZ)  # backtest: abertura do pregão
TERMS = ["PETR4", "Petrobras"]


def raw(title, when_utc, source="Money Times", domain="moneytimes.com.br"):
    return {"title": title, "source": source, "domain": domain, "link": "x",
            "published": when_utc.replace(tzinfo=timezone.utc)}


def test_cutoff_backtest_is_market_open():
    assert news.cutoff_for(AS_OF, "backtest") == CUTOFF


def test_cutoff_live_is_now_and_requires_today():
    now = datetime(2024, 6, 3, 16, 30, tzinfo=timezone.utc)
    assert news.cutoff_for(AS_OF, "live", now) == datetime(2024, 6, 3, 13, 30, tzinfo=TZ)
    with pytest.raises(ValueError):
        news.cutoff_for(date(2024, 5, 31), "live", now)


def test_window_is_today_plus_three_previous_days():
    assert news.window_start(CUTOFF) == datetime(2024, 5, 31, 0, 0, tzinfo=TZ)


def test_cutoff_and_window_use_b3_time():
    items = news.prepare([
        raw("Petrobras manhã", datetime(2024, 6, 3, 12, 59)),   # 09:59 de 03/06: entra
        raw("Petrobras pregão", datetime(2024, 6, 3, 13, 1)),   # 10:01, depois do corte: fora
        raw("Petrobras sexta", datetime(2024, 5, 31, 3, 1)),    # 00:01 de 31/05: entra
        raw("Petrobras quinta", datetime(2024, 5, 31, 2, 59)),  # 23:59 de 30/05: fora da janela
    ], "PETR4", TERMS, CUTOFF)
    assert [i["title"] for i in items] == ["Petrobras manhã", "Petrobras sexta"]
    assert items[1]["date"] == "2024-05-31"


def test_window_is_configurable():
    old = raw("Petrobras antiga", datetime(2024, 5, 20, 12))
    assert news.prepare([old], "PETR4", TERMS, CUTOFF, previous_days=28) != []
    assert news.prepare([old], "PETR4", TERMS, CUTOFF, previous_days=3) == []


def test_filters_sources_and_mentions():
    when = datetime(2024, 6, 2, 12)
    items = news.prepare([
        raw("Petrobras paga dividendos", when, "Investing", "br.investing.com"),  # veículo fora
        raw("Ibovespa fecha em alta", when),                                     # não cita
        raw("PETR3 lidera volume", when),                                        # outra classe
        raw("Petrobrás eleva produção", when, "Valor", "valor.globo.com"),       # acento
    ], "PETR4", TERMS, CUTOFF)
    assert sorted(i["title"] for i in items) == ["PETR3 lidera volume", "Petrobrás eleva produção"]


def test_ticker_root_needs_digit():
    assert news.mentions("Vale (VALE3) sobe", "VALE3", [])
    assert not news.mentions("Trânsito no Vale do Paraíba", "VALE3", [])
    assert news.mentions("Vale anuncia dividendos", "VALE3", ["Vale"])  # só pelo nome


def test_duplicates_count_once_with_first_publication():
    items = news.prepare([
        raw("Petrobras anuncia recompra!", datetime(2024, 6, 2, 15), "Valor", "valor.globo.com"),
        raw("Petrobras anuncia recompra", datetime(2024, 6, 2, 12)),
    ], "PETR4", TERMS, CUTOFF)
    assert len(items) == 1
    assert items[0]["source"] == "Money Times" and items[0]["n_sources"] == 2


def test_multi_ticker_flag_order_and_ids():
    items = news.prepare([
        raw("Petrobras (PETR4) sobe", datetime(2024, 6, 2, 12)),
        raw("Balanços: VALE3, PETR4, ITUB4 e WEGE3", datetime(2024, 6, 2, 15)),
    ], "PETR4", TERMS, CUTOFF)
    assert [i["id"] for i in items] == [1, 2]
    assert items[0]["multi_ticker"] and not items[1]["multi_ticker"]  # mais recente primeiro


def test_max_items_keeps_most_recent():
    many = [raw(f"Petrobras notícia {d}", datetime(2024, 6, 2, 5 + d)) for d in range(10)]
    items = news.prepare(many, "PETR4", TERMS, CUTOFF, max_items=3)
    assert [i["title"] for i in items] == [f"Petrobras notícia {d}" for d in (9, 8, 7)]


def test_load_aliases(tmp_path):
    path = tmp_path / "aliases.csv"
    path.write_text("# comentário\nticker,aliases,note\nMGLU3,Magazine Luiza|Magalu,\n",
                    encoding="utf-8")
    aliases = news.load_aliases(path)
    assert news.search_terms("MGLU3", aliases) == ["MGLU3", "Magazine Luiza", "Magalu"]
    assert news.search_terms("XPTO3", aliases) == ["XPTO3"]


def test_get_news_searches_once_then_reads_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    calls = []

    def fake_search(terms, start, end):
        calls.append((terms, start, end))
        return [raw("Petrobras (PETR4) sobe", datetime(2024, 6, 2, 12))]

    monkeypatch.setattr(news.google_news, "search", fake_search)
    first = news.get_news("PETR4", AS_OF, mode="backtest")
    second = news.get_news("PETR4", AS_OF, mode="backtest")
    assert len(calls) == 1 and len(first.items) == 1
    assert calls[0][1] == date(2024, 5, 31) and calls[0][2] == date(2024, 6, 4)
    assert second.items == first.items and second.cutoff == "2024-06-03T10:00-03:00"
    assert (tmp_path / "news" / "PETR4" / "2024-06-03_1000_backtest.json").exists()


def test_live_cache_file_has_time(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(news.google_news, "search", lambda *a: [])
    now = datetime(2024, 6, 3, 16, 30, tzinfo=timezone.utc)
    batch = news.get_news("PETR4", AS_OF, mode="live", now=now)
    assert batch.path.endswith("2024-06-03_1330_live.json")
