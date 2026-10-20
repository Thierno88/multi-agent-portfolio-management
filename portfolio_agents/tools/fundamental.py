"""Ferramentas do agente fundamentalista: montam os dados prontos para o LLM.

Três ferramentas, todas determinísticas e point-in-time:
  get_graham_checklist     -> os 8 critérios de Graham + placar + contexto da Selic
  get_fundamental_snapshot -> valuation, rentabilidade, crescimento, dívida, caixa
  get_financial_history    -> até 10 exercícios das linhas principais

Fluxo de uma ferramenta: load_context() reúne tudo de um (ticker, as_of_date)
a partir da base (data/store.py) e do preço de decisão (data/quotes.py);
fundamentals.py e graham.py calculam; aqui só formatamos o JSON.
O LLM informa apenas o ticker; `as_of_date` e o perfil de risco do usuário são
injetados por run_tool() — o LLM não escolhe nenhum dos dois.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

import pandas as pd

from portfolio_agents import config, fundamentals as fund, graham
from portfolio_agents.data import eps as eps_module, quotes, store
from portfolio_agents.tools.common import millions, num

MAX_HISTORY_YEARS = 10
SNAPSHOT_EPS_YEARS = 3  # média do LPA usada no P/L do snapshot


@lru_cache(maxsize=1)
def _connection() -> sqlite3.Connection:
    if not config.DB_PATH.exists():
        raise RuntimeError(f"Base não encontrada em {config.DB_PATH}: rode scripts/build_dataset.py")
    return sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, check_same_thread=False)


@dataclass
class Context:
    """Tudo sobre um ticker numa data, já filtrado (point-in-time)."""
    ticker: str
    as_of_date: date
    company: dict
    annual: pd.DataFrame
    eps: pd.Series              # LPA ajustado por splits (base de ações atual)
    dividends: pd.DataFrame     # por ação, ajustados por splits
    price: dict | None
    selic: float | None
    selic_history: pd.DataFrame
    book_value_per_share: float | None
    in_universe: bool


def _book_value_per_share(con, ticker, company, annual, eps_raw, splits, as_of_date) -> float | None:
    """Patrimônio por ação (ou por unit) do último exercício, na base de ações atual.

    Nº de ações: composição do capital (2020+, escala verificada); antes disso,
    lucro ÷ LPA do próprio exercício.
    """
    period = annual.index[-1]
    equity = annual["equity"].iloc[-1]
    shares = None
    sh = store.annual_shares(con, company["cnpj"], as_of_date)
    sh = sh[sh["dt_refer"] == period] if not sh.empty else sh
    if not sh.empty and sh["scale_check"].iloc[0] in eps_module.VERIFIED_SCALES:
        row = sh.iloc[0]
        shares = row["total_shares"] - (row["total_treasury"] or 0)
    unit = store.unit_composition(con, ticker)
    if shares is None:
        reported = eps_raw[(eps_raw["period_end"] == period) & (eps_raw["source"] == "reported")]
        income = annual["net_income"].iloc[-1]
        if reported.empty or not reported["eps"].iloc[0] or pd.isna(income):
            return None
        shares = income / reported["eps"].iloc[0]  # se unit, já é nº de units
        unit = None
    per_share = fund.book_value_per_share(equity, shares, fund.split_factor_after(splits, period))
    return per_share * sum(unit.values()) if unit else per_share


@lru_cache(maxsize=128)
def load_context(ticker: str, as_of_date: date) -> Context:
    con = _connection()
    company = store.company_of(con, ticker)
    if company is None:
        raise ValueError(f"{ticker}: ticker sem empresa mapeada na base")
    accounts = store.annual_accounts(con, company["cnpj"], as_of_date)
    if accounts.empty:
        raise ValueError(f"{ticker}: nenhum balanço publicado antes de {as_of_date}")
    annual = fund.annual_table(accounts)
    splits = store.splits(con, ticker, as_of_date)
    eps_raw = store.annual_eps(con, ticker, as_of_date)
    eps_adj = fund.adjust_eps(eps_raw, splits) if not eps_raw.empty else pd.Series(dtype=float)
    dividends = store.dividends(con, ticker, as_of_date)
    if not dividends.empty:
        dividends = fund.adjust_dividends(dividends, splits)
    return Context(
        ticker=ticker,
        as_of_date=as_of_date,
        company=company,
        annual=annual,
        eps=eps_adj,
        dividends=dividends,
        price=quotes.decision_price(ticker, as_of_date),
        selic=store.selic_at(con, as_of_date),
        selic_history=store.selic_history(con, as_of_date, years=10),
        book_value_per_share=_book_value_per_share(con, ticker, company, annual, eps_raw, splits,
                                                   as_of_date),
        in_universe=ticker in store.universe_at(con, as_of_date),
    )


def graham_inputs(ctx: Context) -> graham.GrahamInputs:
    if not ctx.dividends.empty:
        by_year = ctx.dividends.groupby(ctx.dividends["ex_date"].str[:4].astype(int))["value"].sum()
        source = "yahoo"
    else:  # ticker sem dividendos no Yahoo: usa dividendos pagos da DFC (R$ totais)
        dfc = ctx.annual["dividends_paid"].dropna()
        by_year = pd.Series(dfc.values, index=[int(p[:4]) for p in dfc.index])
        source = "cvm_dfc" if not by_year.empty else "none"
    return graham.GrahamInputs(
        as_of_year=ctx.as_of_date.year,
        is_financial=bool(ctx.company["is_financial"]),
        in_universe=ctx.in_universe,
        annual=ctx.annual,
        eps=ctx.eps,
        dividends_by_year=by_year,
        dividends_source=source,
        price=ctx.price["price"] if ctx.price else None,
        selic=ctx.selic,
        book_value_per_share=ctx.book_value_per_share,
    )


# ---------------------------------------------------------------- formatação


def _company(ctx: Context) -> dict:
    return {"name": ctx.company["name"], "sector": ctx.company["sector"],
            "is_financial": bool(ctx.company["is_financial"])}


def _price(ctx: Context) -> dict | None:
    if ctx.price is None:
        return None
    return {"value": num(ctx.price["price"], 2), "date": ctx.price["date"], "type": ctx.price["source"]}


def _latest_filing(ctx: Context) -> dict:
    period = ctx.annual.index[-1]
    available = ctx.annual["available_since"].iloc[-1]
    return {"fiscal_year_end": period, "published_on": available,
            "days_since_published": (ctx.as_of_date - date.fromisoformat(available)).days}


def _selic_context(ctx: Context, profile: graham.Profile) -> dict | None:
    if not ctx.selic:
        return None
    hist = ctx.selic_history["rate"]
    return {
        "rate": num(ctx.selic),
        "percentile_10y": num((hist <= ctx.selic).mean(), 2) if len(hist) else None,
        "min_10y": num(hist.min()) if len(hist) else None,
        "max_10y": num(hist.max()) if len(hist) else None,
        "pe_limit": num(profile.pe_multiplier / ctx.selic, 1),
        "pe_times_pb_limit": num(profile.pb_combined / ctx.selic, 1),
    }


def _criterion(c: graham.Criterion) -> dict:
    d = graham.to_dict(c)
    d["value"] = num(d["value"]) if isinstance(d["value"], float) else d["value"]
    d["threshold"] = num(d["threshold"]) if isinstance(d["threshold"], float) else d["threshold"]
    if c.name == "debt" and isinstance(c.value, float):  # valores em R$: mostra em milhões
        d["value"], d["threshold"] = millions(c.value), millions(c.threshold)
        d["detail"] += " (R$ milhões)"
    return d


# ---------------------------------------------------------------- ferramentas


def get_graham_checklist(ticker: str, as_of_date: date,
                         profile: str = config.DEFAULT_RISK_PROFILE) -> dict:
    """Os 8 critérios de Graham com os limites do perfil, placar por grupo e contexto da Selic."""
    ctx = load_context(ticker, as_of_date)
    p = graham.get_profile(profile)
    criteria = graham.evaluate(graham_inputs(ctx), p)
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        "risk_profile": p.name,
        "company": _company(ctx),
        "decision_price": _price(ctx),
        "latest_filing": _latest_filing(ctx),
        "selic": _selic_context(ctx, p),
        "criteria": [_criterion(c) for c in criteria],
        "summary": graham.summary(criteria),
    }


def get_fundamental_snapshot(ticker: str, as_of_date: date) -> dict:
    """Indicadores do último exercício publicado + valuation no preço de decisão."""
    ctx = load_context(ticker, as_of_date)
    ind = fund.indicators(ctx.annual)
    price = ctx.price["price"] if ctx.price else None
    eps_3y = ctx.eps.dropna().sort_index().iloc[-SNAPSHOT_EPS_YEARS:]
    pe = fund.price_to_earnings(price, eps_3y) if price else None
    pb = price / ctx.book_value_per_share if price and ctx.book_value_per_share else None
    dy = fund.dividend_yield_12m(ctx.dividends, price, as_of_date.isoformat()) \
        if price and not ctx.dividends.empty else None
    if ctx.company["is_financial"]:
        # Plano de contas de bancos/seguradoras é outro: só LPA, P/L e dividendos são confiáveis.
        return {
            "ticker": ticker,
            "as_of_date": as_of_date.isoformat(),
            "company": _company(ctx),
            "latest_filing": _latest_filing(ctx),
            "decision_price": _price(ctx),
            "note": "Financial company: balance-sheet, margin and cash-flow indicators do not apply "
                    "(different chart of accounts). Only EPS-based valuation and dividends are shown.",
            "valuation": {
                "pe_on_3y_avg_eps": num(pe, 2),
                "earnings_yield_3y": num(1 / pe) if pe else None,
                "dividend_yield_12m": num(dy),
                "eps_last_3y": {p[:4]: num(v, 2) for p, v in eps_3y.items()},
            },
        }
    return {
        "ticker": ticker,
        "as_of_date": as_of_date.isoformat(),
        "company": _company(ctx),
        "latest_filing": _latest_filing(ctx),
        "decision_price": _price(ctx),
        "units": "fractions (0.05 = 5%); money in BRL millions; per-share values in BRL",
        "valuation": {
            "pe_on_3y_avg_eps": num(pe, 2),
            "earnings_yield_3y": num(1 / pe) if pe else None,
            "price_to_book": num(pb, 2),
            "dividend_yield_12m": num(dy),
            "eps_last_3y": {p[:4]: num(v, 2) for p, v in eps_3y.items()},
            "book_value_per_share": num(ctx.book_value_per_share, 2),
        },
        "profitability": {k: num(ind.get(k)) for k in ("gross_margin", "ebit_margin", "net_margin", "roe")},
        "growth": {k: num(ind.get(k)) for k in ("revenue_growth_yoy", "net_income_growth_yoy", "revenue_cagr_3y")},
        "balance_sheet": {
            "current_ratio": num(ind.get("current_ratio"), 2),
            "net_debt": millions(ind.get("net_debt")),
            "net_debt_to_ebitda": num(ind.get("net_debt_to_ebitda"), 2),
            "net_debt_to_equity": num(ind.get("net_debt_to_equity"), 2),
        },
        "cash_flow": {
            "revenue": millions(ind.get("revenue")),
            "net_income": millions(ind.get("net_income")),
            "ebitda": millions(ind.get("ebitda")),
            "operating_cash_flow": millions(ind.get("operating_cash_flow")),
            "capex": millions(ind.get("capex")),
            "free_cash_flow": millions(ind.get("free_cash_flow")),
            "cash_conversion": num(ind.get("cash_conversion"), 2),
        },
    }


def get_financial_history(ticker: str, as_of_date: date, years: int = MAX_HISTORY_YEARS) -> dict:
    """Linhas principais dos últimos `years` exercícios (tendências)."""
    years = max(1, min(int(years), MAX_HISTORY_YEARS))
    ctx = load_context(ticker, as_of_date)
    table = ctx.annual.iloc[-years:]
    rows = []
    for period, r in table.iterrows():
        rows.append({
            "fiscal_year_end": period,
            "revenue": millions(r["revenue"]),
            "ebit": millions(r["ebit"]),
            "net_income": millions(r["net_income"]),
            "eps_adjusted": num(ctx.eps.get(period), 2),
            "equity": millions(r["equity"]),
            "current_ratio": num(fund._ratio(r["current_assets"], r["current_liabilities"]), 2),
            "long_term_debt": millions(r["long_term_debt"]),
            "operating_cash_flow": millions(r["operating_cash_flow"]),
            "dividends_paid": millions(r["dividends_paid"]),
        })
    return {"ticker": ticker, "as_of_date": as_of_date.isoformat(),
            "units": "money in BRL millions; eps in BRL per share (split-adjusted)", "years": rows}


# ---------------------------------------------------------------- schemas para a API

_TICKER = {"type": "string", "description": "B3 ticker without suffix, e.g. WEGE3."}

TOOLS = [
    {
        "name": "get_graham_checklist",
        "description": (
            "Evaluates Benjamin Graham's stock-selection checklist (adapted to Brazil) for a B3 "
            "stock, with thresholds set by the investor's risk profile, using only data published "
            "before the analysis date: size, current ratio, long-term debt vs. working capital, "
            "years of positive earnings, dividend record, EPS growth, P/E vs. Selic, and P/B (or "
            "P/E x P/B). Each criterion has status pass, fail, insufficient_data (missing data - "
            "NOT a failure) or not_applicable (financial companies). The summary groups the "
            "criteria into quality, balance and price scores. Also returns the decision price and "
            "the Selic context. Call this first."
        ),
        "input_schema": {"type": "object", "properties": {"ticker": _TICKER},
                         "required": ["ticker"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_fundamental_snapshot",
        "description": (
            "Returns the latest published annual fundamentals of a B3 stock: valuation at the "
            "decision price (P/E on 3-year average EPS, P/B, dividend yield), profitability "
            "(margins, ROE), growth, balance sheet (current ratio, net debt / EBITDA) and cash flow, "
            "plus the fiscal year and publication date of the filing used."
        ),
        "input_schema": {"type": "object", "properties": {"ticker": _TICKER},
                         "required": ["ticker"], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "get_financial_history",
        "description": (
            f"Returns up to {MAX_HISTORY_YEARS} fiscal years of revenue, EBIT, net income, "
            "split-adjusted EPS, equity, current ratio, long-term debt, operating cash flow and "
            "dividends paid. Use it to judge trends."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"ticker": _TICKER,
                           "years": {"type": "integer", "description": f"1 to {MAX_HISTORY_YEARS}."}},
            "required": ["ticker", "years"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

_HANDLERS = {
    "get_graham_checklist": get_graham_checklist,
    "get_fundamental_snapshot": get_fundamental_snapshot,
    "get_financial_history": get_financial_history,
}


def run_tool(name: str, tool_input: dict, as_of_date: date,
             profile: str = config.DEFAULT_RISK_PROFILE) -> dict:
    """Executa a ferramenta pedida pelo LLM, injetando `as_of_date` (e o perfil no checklist)."""
    if name not in _HANDLERS:
        raise ValueError(f"Ferramenta desconhecida: {name}")
    extra = {"profile": profile} if name == "get_graham_checklist" else {}
    return _HANDLERS[name](as_of_date=as_of_date, **tool_input, **extra)
