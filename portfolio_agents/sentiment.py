"""Agregação dos rótulos de sentimento (matemática pura, sem I/O e sem LLM).

Entrada: notícias classificadas, cada uma com `published` (ISO, horário da B3),
`sentiment` (positive | neutral | negative) e `relevance` (company | market | irrelevant).

Peso de uma notícia = peso da relevância x peso do dia
  relevância (config.SENTIMENT_RELEVANCE_WEIGHTS): company 1,0; market 0,5; irrelevant 0
  dia (config.NEWS_DAY_WEIGHTS), pela distância ao dia do corte: hoje 1,0; ontem 0,5;
  anteontem 0,3; 3 dias atrás 0,2.

Saldo de um grupo de notícias, entre -1 e +1:  sum(peso * s) / sum(peso),  s = +1 / 0 / -1
  net_today    -> só as de hoje (peso da relevância);
  net_previous -> só as dos dias anteriores (relevância x dia);
  net_weighted -> todas (relevância x dia): é o número da rubrica.
"""

from datetime import datetime

from portfolio_agents import config

SCORES = {"positive": 1, "neutral": 0, "negative": -1}
SENTIMENTS = tuple(SCORES)
RELEVANCES = tuple(config.SENTIMENT_RELEVANCE_WEIGHTS)


def days_ago(item: dict, cutoff: datetime) -> int:
    """0 = publicada no dia do corte (hoje), 1 = ontem... (dias corridos, horário da B3)."""
    published = datetime.fromisoformat(item["published"]).astimezone(cutoff.tzinfo)
    return (cutoff.date() - published.date()).days


def relevance_weight(item: dict) -> float:
    return config.SENTIMENT_RELEVANCE_WEIGHTS.get(item["relevance"], 0.0)


def day_weight(item: dict, cutoff: datetime) -> float:
    return config.NEWS_DAY_WEIGHTS.get(days_ago(item, cutoff), 0.0)


def weight(item: dict, cutoff: datetime) -> float:
    return relevance_weight(item) * day_weight(item, cutoff)


def relevant(items: list[dict]) -> list[dict]:
    return [i for i in items if relevance_weight(i) > 0]


def split_today(items: list[dict], cutoff: datetime) -> tuple[list[dict], list[dict]]:
    """(notícias de hoje, notícias dos dias anteriores)."""
    today = [i for i in items if days_ago(i, cutoff) == 0]
    return today, [i for i in items if days_ago(i, cutoff) > 0]


def net_sentiment(items: list[dict], weights: list[float]) -> float | None:
    """Média de s ponderada por `weights`; None se a soma dos pesos é 0."""
    total = sum(weights)
    if total == 0:
        return None
    return sum(w * SCORES[i["sentiment"]] for i, w in zip(items, weights)) / total


def counts(items: list[dict]) -> dict:
    out = {s: 0 for s in SENTIMENTS}
    for i in relevant(items):
        out[i["sentiment"]] += 1
    out["irrelevant"] = len(items) - len(relevant(items))
    return out


def summary(items: list[dict], cutoff: datetime) -> dict:
    """Métricas do snapshot: saldos (hoje, antes, ponderado), virada, contagens."""
    today, previous = split_today(items, cutoff)
    net_today = net_sentiment(today, [relevance_weight(i) for i in today])
    net_previous = net_sentiment(previous, [weight(i, cutoff) for i in previous])
    net_weighted = net_sentiment(items, [weight(i, cutoff) for i in items])
    shift = None if net_today is None or net_previous is None else net_today - net_previous
    return {
        "net_weighted": _round(net_weighted),
        "net_today": _round(net_today),
        "net_previous": _round(net_previous),
        "shift_today_vs_previous": _round(shift),
        "relevant_news": len(relevant(items)),
        "relevant_today": len(relevant(today)),
        "relevant_previous": len(relevant(previous)),
        "company_negative_today": _company_negative(today),
        "company_negative_previous": _company_negative(previous),
        "counts_today": counts(today),
        "counts_previous": counts(previous),
    }


def rubric_signal(s: dict) -> str:
    """Rubrica do prompt aplicada só com números (calibração e comparação com o LLM).

    Não inclui o julgamento de "notícia negativa grave", que só o LLM faz.
    """
    net = s["net_weighted"]
    if s["relevant_news"] < config.SENTIMENT_MIN_NEWS or net is None:
        return "hold"
    if net >= config.SENTIMENT_BUY_MIN:
        return "buy"
    if net <= config.SENTIMENT_SELL_MAX:
        return "sell"
    return "hold"


def _company_negative(items: list[dict]) -> int:
    return sum(1 for i in items if i["relevance"] == "company" and i["sentiment"] == "negative")


def _round(x: float | None, digits: int = 3) -> float | None:
    return None if x is None else round(x, digits)
