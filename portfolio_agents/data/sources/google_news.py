"""Google News RSS: busca de notícias por termos e período, sem chave de API.

URL: news.google.com/rss/search?q=<busca>&hl=pt-BR&gl=BR&ceid=BR:pt-419
Cada item do XML tem título, link, pubDate (GMT) e <source url="...">veículo</source>.

Comportamentos do serviço (verificados em 20/10/2026):
- devolve no máximo 100 itens por busca -> buscamos uma janela por vez;
- `after:`/`before:` são IGNORADOS quando a busca combina `site:` com OR; por isso
  o filtro de veículos é feito em Python (data/news.py), não na busca;
- as datas da busca são aproximadas: o corte exato é refeito em data/news.py.
"""

import time
import xml.etree.ElementTree as ET
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from portfolio_agents import config
from portfolio_agents.data.sources import http

PAUSE_S = 1.0  # entre buscas seguidas, para não sobrecarregar o serviço


def build_query(terms: list[str], start: date, end: date) -> str:
    """Busca por termos no título, de `start` até `end` (exclusivo, aproximado)."""
    title_terms = " OR ".join(f'intitle:"{t}"' if " " in t else f"intitle:{t}" for t in terms)
    return f"{title_terms} after:{start.isoformat()} before:{end.isoformat()}"


def domain(url: str | None) -> str:
    """https://www.infomoney.com.br -> infomoney.com.br"""
    host = urlparse(url or "").netloc.lower()
    return host.removeprefix("www.")


def _clean_title(title: str, source: str) -> str:
    """Remove o sufixo " - <veículo>" que o Google acrescenta ao título."""
    suffix = f" - {source}"
    return title[: -len(suffix)].strip() if source and title.endswith(suffix) else title.strip()


def parse_rss(content: bytes) -> list[dict]:
    """XML do feed -> [{title, source, domain, link, published (UTC)}]."""
    items = []
    for item in ET.fromstring(content).findall("./channel/item"):
        source_el = item.find("source")
        source = source_el.text if source_el is not None and source_el.text else ""
        pub = item.findtext("pubDate")
        if not pub:
            continue
        items.append({
            "title": _clean_title(item.findtext("title") or "", source),
            "source": source,
            "domain": domain(source_el.get("url") if source_el is not None else None),
            "link": item.findtext("link") or "",
            "published": parsedate_to_datetime(pub).astimezone(timezone.utc),
        })
    return items


def windows(start: date, end: date, days: int) -> list[tuple[date, date]]:
    """Divide [start, end) em janelas de `days` dias (a última pode ser menor)."""
    out, cur = [], start
    while cur < end:
        nxt = min(cur + timedelta(days=days), end)
        out.append((cur, nxt))
        cur = nxt
    return out


def search(terms: list[str], start: date, end: date) -> list[dict]:
    """Notícias com algum dos `terms` no título, de `start` a `end`, uma busca por janela."""
    items = []
    for i, (w_start, w_end) in enumerate(windows(start, end, config.NEWS_QUERY_WINDOW_DAYS)):
        if i:
            time.sleep(PAUSE_S)
        params = {"q": build_query(terms, w_start, w_end),
                  "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"}
        items += parse_rss(http.get_bytes(config.NEWS_RSS_URL, params))
    return items
