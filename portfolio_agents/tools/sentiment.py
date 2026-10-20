"""Ferramentas do agente de sentimento (chamada 2): números prontos para o LLM.

As notícias (hoje + 3 dias anteriores) já vêm buscadas (data/news.py) e rotuladas
(agents/sentiment_classifier.py); aqui só agregamos (sentiment.py) e formatamos o JSON.
Tanto `as_of_date` quanto as notícias (`news`) são injetados por run_tool() — o LLM
informa apenas o ticker.

  get_sentiment_snapshot -> saldos (hoje, antes, ponderado), virada, contagens +
                            todas as notícias relevantes com dia e peso
  get_headlines          -> todas as notícias rotuladas, inclusive as irrelevant
"""

from dataclasses import dataclass
from datetime import date, datetime

from portfolio_agents import config, sentiment

HEADLINE_FIELDS = ("id", "published", "source", "title", "sentiment", "relevance", "note",
                   "n_sources", "multi_ticker")
RELEVANCE_ORDER = {"company": 0, "market": 1, "irrelevant": 2}


@dataclass
class NewsContext:
    """Notícias rotuladas de um ticker num corte (montado pelo agente)."""
    ticker: str
    cutoff: datetime
    mode: str
    n_fetched: int        # notícias após os filtros de data/veículo/relevância mínima
    items: list[dict]     # notícias com rótulo do classificador

    def summary(self) -> dict:
        # truncated: atingiu config.NEWS_MAX_HEADLINES; só as mais recentes foram lidas
        return {"n_news": self.n_fetched, "n_classified": len(self.items),
                "truncated": self.n_fetched >= config.NEWS_MAX_HEADLINES,
                **sentiment.summary(self.items, self.cutoff)}


def headlines(items: list[dict], cutoff: datetime) -> list[dict]:
    """Hoje primeiro; em cada dia, empresa antes de mercado; depois as mais recentes."""
    ordered = sorted(items, key=lambda i: i["published"], reverse=True)
    ordered.sort(key=lambda i: (sentiment.days_ago(i, cutoff), RELEVANCE_ORDER[i["relevance"]]))
    return [{**{k: i[k] for k in HEADLINE_FIELDS},
             "days_ago": sentiment.days_ago(i, cutoff),
             "weight": round(sentiment.weight(i, cutoff), 2)} for i in ordered]


def _check(ticker: str, news: NewsContext) -> None:
    if ticker != news.ticker:
        raise ValueError(f"Só há notícias de {news.ticker} nesta análise (pedido: {ticker})")


def _window(news: NewsContext) -> dict:
    return {"news_cutoff": news.cutoff.isoformat(timespec="minutes"), "mode": news.mode,
            "day_weights": {str(k): v for k, v in config.NEWS_DAY_WEIGHTS.items()}}


def get_sentiment_snapshot(ticker: str, as_of_date: date, news: NewsContext) -> dict:
    """Saldos, virada e contagens + todas as notícias relevantes, com rótulo, dia e peso."""
    _check(ticker, news)
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        **_window(news),
        "summary": news.summary(),
        "headlines": headlines(sentiment.relevant(news.items), news.cutoff),
    }


def get_headlines(ticker: str, as_of_date: date, news: NewsContext) -> dict:
    """Todas as notícias rotuladas da janela, inclusive as irrelevant."""
    _check(ticker, news)
    return {"ticker": ticker, "as_of_date": as_of_date.isoformat(), **_window(news),
            "headlines": headlines(news.items, news.cutoff)}


# ---------------------------------------------------------------- schemas para a API

_TICKER = {"type": "string", "description": "B3 ticker without suffix, e.g. PETR4."}
_INPUT = {"type": "object", "properties": {"ticker": _TICKER},
          "required": ["ticker"], "additionalProperties": False}

TOOLS = [
    {
        "name": "get_sentiment_snapshot",
        "description": (
            "Returns the news sentiment of a B3 stock: headlines from today (since 00:00 until "
            f"the analysis cutoff) and the {config.NEWS_PREVIOUS_DAYS} previous calendar days, "
            "already labeled one by one (sentiment positive/neutral/negative; relevance "
            "company/market/irrelevant). Each news weighs relevance (company 1.0, market 0.5) "
            "x day (day_weights: today counts most). Summary: net_weighted (all news, -1 to "
            "+1), net_today, net_previous, shift_today_vs_previous (today minus previous), "
            "relevant news and negative company news today and before, counts. Also every "
            "relevant headline with label, days_ago and weight, today first. Call this first."
        ),
        "input_schema": _INPUT,
        "strict": True,
    },
    {
        "name": "get_headlines",
        "description": (
            "Returns every labeled headline of the window, including the irrelevant ones. Use "
            "it only to check whether a relevant event was labeled irrelevant."
        ),
        "input_schema": _INPUT,
        "strict": True,
    },
]

_HANDLERS = {
    "get_sentiment_snapshot": get_sentiment_snapshot,
    "get_headlines": get_headlines,
}


def run_tool(name: str, tool_input: dict, as_of_date: date, news: NewsContext) -> dict:
    """Executa a ferramenta pedida pelo LLM, injetando `as_of_date` e as notícias."""
    if name not in _HANDLERS:
        raise ValueError(f"Ferramenta desconhecida: {name}")
    return _HANDLERS[name](as_of_date=as_of_date, news=news, **tool_input)
