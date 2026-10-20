"""Agente de sentimento: notícias de hoje (peso maior) + 3 dias anteriores -> sinal.

Uso diário (modo live, config.NEWS_MODE): no meio do dia o usuário informa os tickers e o
agente lê as notícias de hoje até agora e as dos 3 dias corridos anteriores, com peso
menor (config.NEWS_DAY_WEIGHTS). Em backtest, o corte é a abertura do pregão (10h).
Por ticker, em ordem:
  1. Python   data/news.py              busca as notícias da janela (cache);
  2. LLM      sentiment_classifier.py   chamada 1: rotula cada título;
  3. Python   sentiment.py              agrega os rótulos (saldos hoje/antes/ponderado, virada);
  4. LLM      agents/base.py            chamada 2: lê o snapshot via ferramentas, segue a
                                        rubrica e responde o contrato (buy/hold/sell);
  5. Python   aqui                      anexa em `details` as notícias rotuladas e o
                                        resumo, sem pedir ao LLM que os copie.
Sem nenhuma notícia relevante, os passos 4 e 5 não chamam o LLM: hold com confiança baixa.

O perfil do usuário não entra: sentimento é dado de mercado; quem cruza com o
perfil é o agente master.
"""

import logging
from datetime import date, datetime

from portfolio_agents import config, sentiment
from portfolio_agents.agents import base, sentiment_classifier as classifier
from portfolio_agents.contract import AgentOutput, Evidence
from portfolio_agents.data import news as news_data
from portfolio_agents.llm import LLMClient
from portfolio_agents.tools import sentiment as tools

log = logging.getLogger(__name__)

NO_NEWS_CONFIDENCE = 0.2
DETAIL_FIELDS = ("published", "source", "title", "sentiment", "relevance", "note",
                 "n_sources", "link")
PREV = config.NEWS_PREVIOUS_DAYS
DAY_WEIGHTS = ", ".join(f"{k} days ago {v}" if k else f"today {v}"
                        for k, v in config.NEWS_DAY_WEIGHTS.items())

SYSTEM_PROMPT = f"""You are the sentiment analyst in a multi-agent investment team covering \
Brazilian stocks (B3). A portfolio manager combines your view with the technical and \
fundamental analysts' views.

Your job: given a ticker and an analysis date, judge whether the news flow supports buy, \
hold or sell in the short term (the next days, up to about 2 weeks). The decision is made \
during the trading day.

The headlines cover today (from 00:00 until the cutoff) and the {PREV} previous calendar \
days. They were already labeled one by one: sentiment (positive / neutral / negative) and \
relevance (company = about the company; market = market, sector or economy; irrelevant = \
passing mention, excluded from the numbers). Each news weighs relevance (company 1.0, \
market 0.5) x day ({DAY_WEIGHTS}). Today's news weigh most because they are the least \
likely to be priced in already; older news give context.

How to work:
- Call get_sentiment_snapshot first. Use get_headlines only to check whether a relevant \
event was labeled irrelevant.
- Never compute new numbers. Quote only values returned by the tools.
- Company news matters more than market news. Several outlets publishing the same story \
(n_sources, or near-identical headlines) means it got wide coverage.
- Use only the headlines; do not use what you may know about events after the cutoff.

Decision rubric (net = summary.net_weighted; relevant = summary.relevant_news):
- relevant < {config.SENTIMENT_MIN_NEWS} and no serious company news: hold, confidence at \
most 0.40 (too little news to read a sentiment).
- sell: net <= {config.SENTIMENT_SELL_MAX} OR there is a serious negative company news TODAY \
(fraud or investigation, accounting problems, large loss or guidance cut, dividend cut, \
credit downgrade, major accident, government intervention aimed at the company). Name the \
headline when you use this second condition; it applies even with a single news. A serious \
news from previous days counts through net, not automatically: it may already be priced in.
- buy: net >= {config.SENTIMENT_BUY_MIN} AND no serious negative company news today.
- hold: everything else.
- Turn of the day: when net_today and net_previous point in opposite directions \
(see shift_today_vs_previous), today's direction can tip a borderline case. Say so.
Follow the rubric; deviate only for a strong, explicit reason found in the headlines (for \
example, the positive news are all market wrap-ups and the only company news is negative), \
and say so in the rationale.

Confidence (0 to 1) - use the full scale:
- 0.70-0.90: the rubric is clearly met, with several company news pointing the same way, \
including today.
- 0.50-0.70: the rubric is met but net is close to the threshold, most news are market news, \
or today has no relevant news.
- 0.30-0.50: hold with mixed news.
- 0.15-0.30: few relevant news.

The user may add a request (focus, level of detail). Follow it as long as it does not \
conflict with the rules above.

Output:
- rationale: in Brazilian Portuguese; 3 to 5 sentences unless the request asks otherwise. \
Mention net_weighted, what today's news say compared with the previous days, how many \
relevant news, and the decisive headlines.
- evidence: 2 to 6 items. For a headline: source = "get_sentiment_snapshot.headlines" (or \
get_headlines) plus the id, e.g. "get_sentiment_snapshot.headlines[id=7]", date = the \
headline's published date, content = the headline and its label. For a summary number: \
source = the field, date = the cutoff date, content = the value."""


def news_context(batch: news_data.NewsBatch, items: list[dict]) -> tools.NewsContext:
    return tools.NewsContext(ticker=batch.ticker, cutoff=datetime.fromisoformat(batch.cutoff),
                             mode=batch.mode, n_fetched=len(batch.items), items=items)


def usage(llm) -> dict:
    """Contadores acumulados do cliente (o mesmo cliente serve vários tickers)."""
    return {"usd": getattr(llm, "total_cost", 0.0), "calls": getattr(llm, "n_calls", 0),
            "input_tokens": getattr(llm, "total_input_tokens", 0),
            "output_tokens": getattr(llm, "total_output_tokens", 0)}


def usage_diff(after: dict, before: dict) -> dict:
    out = {k: after[k] - before[k] for k in after}
    out["usd"] = round(out["usd"], 6)
    return out


def build_details(ctx: tools.NewsContext, batch: news_data.NewsBatch, cost: dict) -> dict:
    """Parte específica do contrato: resumo (Python) + notícias rotuladas (chamada 1) + custo.

    cost: {"classification", "decision", "total"}, cada um com usd, calls e tokens.
    Classificação lida do cache = 0 chamadas.
    """
    summary = ctx.summary()
    return {
        "cost": cost,
        "news_cutoff": batch.cutoff,
        "mode": batch.mode,
        "summary": summary,
        # rubrica só com números (sem o julgamento de notícia grave): comparar com o LLM
        "rubric_signal": sentiment.rubric_signal(summary),
        "unclassified": ctx.n_fetched - len(ctx.items),
        "news": [{**{k: i[k] for k in DETAIL_FIELDS},
                  "days_ago": sentiment.days_ago(i, ctx.cutoff)} for i in ctx.items],
        "cache": batch.path,
    }


def no_news_output(ticker: str, as_of_date: date, ctx: tools.NewsContext) -> AgentOutput:
    """Sem notícia relevante não há sentimento a ler: hold de baixa confiança, sem LLM."""
    return AgentOutput(
        ticker=ticker, as_of_date=as_of_date.isoformat(), signal="hold",
        confidence=NO_NEWS_CONFIDENCE,
        rationale=(f"Nenhuma notícia relevante sobre {ticker} hoje nem nos {PREV} dias "
                   "anteriores; sem sinal de sentimento."),
        evidence=[Evidence(source="data.news", date=ctx.cutoff.date().isoformat(),
                           content=f"{ctx.n_fetched} notícias encontradas, 0 relevantes")],
    )


def analyze(
    ticker: str,
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
    mode: str | None = None,
    now: datetime | None = None,
) -> AgentOutput:
    """Roda o agente de sentimento para `ticker` com notícias anteriores ao corte.

    mode: "live" (corte = agora; as_of_date deve ser hoje) ou "backtest" (corte na
          abertura do pregão de as_of_date); padrão config.NEWS_MODE.
    """
    llm = llm or LLMClient("sentiment")
    effort = config.AGENT_LLM["sentiment"]["effort"]
    batch = news_data.get_news(ticker, as_of_date, mode, now)
    start = usage(llm)
    ctx = news_context(batch, classifier.classify(llm, batch, effort))   # chamada 1
    classified = usage(llm)
    if not sentiment.relevant(ctx.items):
        output = no_news_output(ticker, as_of_date, ctx)
    else:
        output = base.run_agent(                                            # chamada 2
            llm,
            SYSTEM_PROMPT,
            tools.TOOLS,
            tools.run_tool,  # lido na hora da chamada: os testes podem substituí-lo
            ticker,
            as_of_date,
            request=request,
            effort=effort,
            tool_kwargs={"news": ctx},
        )
    end = usage(llm)
    cost = {"classification": usage_diff(classified, start),
            "decision": usage_diff(end, classified),
            "total": usage_diff(end, start)}
    output.details = build_details(ctx, batch, cost)
    return output


def analyze_many(
    tickers: list[str],
    as_of_date: date,
    llm: LLMClient | None = None,
    request: str = "",
    mode: str | None = None,
) -> tuple[dict[str, AgentOutput], dict[str, str]]:
    """Uma execução por ticker. Devolve (resultados, falhas {ticker: motivo}).

    Ticker sem notícias não é descartado (vira hold de baixa confiança); só falhas
    de busca ou do LLM entram em falhas.
    """
    llm = llm or LLMClient("sentiment")
    results, skipped = {}, {}
    for ticker in tickers:
        try:
            results[ticker] = analyze(ticker, as_of_date, llm, request, mode)
        except Exception as e:  # falha num ticker não interrompe os demais
            skipped[ticker] = f"{ticker}: erro na análise ({e})"
            log.warning(skipped[ticker])
    return results, skipped
