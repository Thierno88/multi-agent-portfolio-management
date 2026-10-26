"""Chamada 1 do agente de sentimento: o LLM rotula cada notícia (sem ferramentas).

Para cada título: sentiment (positive | neutral | negative) e relevance
(company = sobre a empresa; market = mercado/setor/macro que afeta a ação;
irrelevant = só cita o nome, ou fala de outra coisa) + uma nota curta.

O LLM só rotula; contagens e saldo são calculados depois em sentiment.py.
Os rótulos ficam gravados no cache do lote, por modelo: rodar de novo a mesma
análise não chama a API, e trocar o modelo gera rótulos novos sem apagar os antigos.
"""

import json

from portfolio_agents.data.news import NewsBatch
from portfolio_agents.sentiment import RELEVANCES, SENTIMENTS

BATCH_SIZE = 40  # títulos por chamada

SYSTEM_PROMPT = """You label Brazilian financial news headlines (in Portuguese) about one \
stock listed on B3, for the sentiment analyst of a multi-agent investment team.

For each headline return:
- sentiment: the likely effect of the news on THIS company's stock price, as an investor \
reading it on that day would see it - positive, neutral or negative. Judge the news itself, \
not whether the stock went up or down later. Price-move reports ("ação cai 5%") are \
negative/positive only if they bring a reason that matters for the company; otherwise neutral.
- relevance:
  - company: the news is mainly about this company (results, guidance, deals, management, \
dividends, analyst ratings, lawsuits, regulation aimed at it);
  - market: the news is about the market, sector or economy and affects this stock, or the \
company is one of a few stocks in an index/market wrap-up;
  - irrelevant: the company is only mentioned in passing (a list of many stocks, an earnings \
calendar), or the name matches something else (e.g. "vale a pena", a foundation, a sports team).
- note: one short sentence in Brazilian Portuguese explaining the label.

Headlines flagged (multi-ticker) mention 3 or more tickers; they are usually market or \
irrelevant. Use only the headline text; do not use what you may know about later events. \
Return exactly one label per id."""

LABELS_SCHEMA = {
    "type": "object",
    "properties": {
        "labels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "sentiment": {"type": "string", "enum": list(SENTIMENTS)},
                    "relevance": {"type": "string", "enum": list(RELEVANCES)},
                    "note": {"type": "string"},
                },
                "required": ["id", "sentiment", "relevance", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["labels"],
    "additionalProperties": False,
}


def build_message(batch: NewsBatch, items: list[dict]) -> str:
    """Ticker, nomes da empresa e uma linha por título: [id] data | veículo | título."""
    lines = [f"Ticker: {batch.ticker}",
             f"Company names: {', '.join(batch.terms[1:]) or batch.ticker}",
             "", "Headlines:"]
    for it in items:
        flag = " (multi-ticker)" if it["multi_ticker"] else ""
        lines.append(f"[{it['id']}] {it['date']} | {it['source']} | {it['title']}{flag}")
    return "\n".join(lines)


def _call(llm, batch: NewsBatch, items: list[dict], effort: str) -> list[dict]:
    response = llm.create(
        SYSTEM_PROMPT,
        [{"role": "user", "content": build_message(batch, items)}],
        output_config={"effort": effort,
                       "format": {"type": "json_schema", "schema": LABELS_SCHEMA}},
    )
    if response.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"Classificador parou com stop_reason={response.stop_reason}")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)["labels"]


def merge(items: list[dict], labels: list[dict]) -> list[dict]:
    """Junta rótulos às notícias pelo id. Ids desconhecidos ou repetidos são ignorados;
    notícias sem rótulo ficam de fora (contadas em details.unclassified)."""
    by_id = {}
    for lab in labels:
        if (lab.get("id") not in by_id and lab.get("sentiment") in SENTIMENTS
                and lab.get("relevance") in RELEVANCES):
            by_id[lab["id"]] = lab
    return [{**it, **{k: by_id[it["id"]][k] for k in ("sentiment", "relevance", "note")}}
            for it in items if it["id"] in by_id]


def label_key(model: str, repetition: int | None = None) -> str:
    """Chave dos rótulos no cache: o modelo, ou modelo#r<n> numa repetição de experimento."""
    return model if repetition is None else f"{model}#r{repetition}"


def classify(llm, batch: NewsBatch, effort: str = "low",
             repetition: int | None = None) -> list[dict]:
    """Notícias do lote com sentiment, relevance e note (usa o cache, se houver).

    repetition: índice da repetição nos experimentos de avaliação. Cada índice tem
    rótulos próprios no cache, para que repetir a análise chame o LLM de novo (sem ele,
    a 2ª execução reaproveitaria os rótulos e a variação medida seria só a da decisão).
    """
    key = label_key(getattr(llm, "model", "unknown"), repetition)
    if key not in batch.labels:
        labels = []
        for start in range(0, len(batch.items), BATCH_SIZE):
            labels += _call(llm, batch, batch.items[start:start + BATCH_SIZE], effort)
        batch.labels[key] = labels
        batch.save()
    return merge(batch.items, batch.labels[key])
