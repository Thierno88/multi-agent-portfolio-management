"""Testes da fonte Google News RSS: leitura do XML, busca e janelas (sem rede, exceto -m network)."""

from datetime import date, datetime, timezone

import pytest

from portfolio_agents.data.sources import google_news as gn

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>busca</title>
<item>
  <title>Petrobras (PETR4) anuncia recompra - Money Times</title>
  <link>https://news.google.com/rss/articles/abc</link>
  <pubDate>Mon, 19 Oct 2026 20:32:15 GMT</pubDate>
  <source url="https://www.moneytimes.com.br">Money Times</source>
</item>
<item>
  <title>Sem data - InfoMoney</title>
  <link>https://news.google.com/rss/articles/def</link>
  <source url="https://www.infomoney.com.br">InfoMoney</source>
</item>
</channel></rss>""".encode()


def test_parse_rss_cleans_title_and_converts_date():
    items = gn.parse_rss(RSS)
    assert len(items) == 1  # item sem pubDate é ignorado
    it = items[0]
    assert it["title"] == "Petrobras (PETR4) anuncia recompra"
    assert it["source"] == "Money Times" and it["domain"] == "moneytimes.com.br"
    assert it["published"] == datetime(2026, 10, 19, 20, 32, 15, tzinfo=timezone.utc)


def test_build_query_quotes_multiword_terms():
    q = gn.build_query(["MGLU3", "Magazine Luiza"], date(2024, 5, 1), date(2024, 5, 8))
    assert q == 'intitle:MGLU3 OR intitle:"Magazine Luiza" after:2024-05-01 before:2024-05-08'


def test_windows_cover_period_without_gaps():
    w = gn.windows(date(2024, 5, 1), date(2024, 5, 20), 7)
    assert w == [(date(2024, 5, 1), date(2024, 5, 8)), (date(2024, 5, 8), date(2024, 5, 15)),
                 (date(2024, 5, 15), date(2024, 5, 20))]


@pytest.mark.network
def test_search_real_respects_dates():
    items = gn.search(["PETR4", "Petrobras"], date(2024, 5, 20), date(2024, 5, 27))
    assert items
    days = {i["published"].date() for i in items}
    assert min(days) >= date(2024, 5, 18) and max(days) <= date(2024, 5, 28)
