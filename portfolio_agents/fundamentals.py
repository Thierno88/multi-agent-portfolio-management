"""Indicadores fundamentalistas: funções puras sobre as contas da CVM.

1. annual_table(): contas da CVM (código, valor) -> tabela anual com nomes
   legíveis (receita, lucro, ativo circulante...), uma linha por exercício.
2. Indicadores sobre essa tabela (margens, ROE, dívida, caixa, crescimento).
3. Ajustes por desdobramentos (LPA e ações) e valuation (P/L, P/VP, dividend yield).

Não acessa banco nem internet: recebe DataFrames e devolve números. Frações
(0.05 = 5%); NaN quando não há dado suficiente.
"""

import re

import numpy as np
import pandas as pd

# Nome legível -> código da conta CVM (plano padrão de empresas não financeiras).
ACCOUNTS = {
    "revenue": "3.01",
    "gross_profit": "3.03",
    "ebit": "3.05",
    "net_income_total": "3.11",
    "net_income_controlling": "3.11.01",
    "total_assets": "1",
    "current_assets": "1.01",
    "cash": "1.01.01",
    "short_investments": "1.01.02",
    "current_liabilities": "2.01",
    "short_term_debt": "2.01.04",
    "long_term_debt": "2.02.01",
    "equity": "2.03",
    "operating_cash_flow": "6.01",
    "depreciation": "7.04.01",
}

# Linhas da DFC sem código fixo, identificadas pelo nome (formatos reais da CVM):
# Petrobras "Aquisições de ativos imobilizados e intangíveis", WEG "Imobilizado",
# Vale "Adições ao Imobilizado"; dividendos "Pgto de Dividendos/JCP", "Dividendos pagos".
CAPEX_NAME = re.compile(r"imobiliz|intang", re.I)
NOT_CAPEX_NAME = re.compile(r"venda|aliena|recebimento|baixa|resultado", re.I)
DIVIDENDS_NAME = re.compile(r"dividend|jcp|juros s(?:obre|/)", re.I)
DFC_LINE = re.compile(r"^6\.0[23]\.\d\d$")


def _dfc_sum(accounts: pd.DataFrame, prefix: str, include: re.Pattern, exclude=None) -> pd.Series:
    """Soma, por exercício, as saídas de caixa (valores negativos) cujo nome casa com `include`."""
    lines = accounts[accounts["code"].str.match(DFC_LINE) & accounts["code"].str.startswith(prefix)]
    lines = lines[lines["description"].str.contains(include) & (lines["value"] < 0)]
    if exclude is not None:
        lines = lines[~lines["description"].str.contains(exclude)]
    return -lines.groupby("period_end")["value"].sum()  # positivo = dinheiro que saiu


def annual_table(accounts: pd.DataFrame) -> pd.DataFrame:
    """Contas (period_end, code, description, value[, available_since]) -> tabela anual.

    Índice = period_end (fim do exercício). Colunas: os nomes de ACCOUNTS, mais
    net_income (controladores; consolidado se a empresa não separa), capex,
    dividends_paid e available_since (1ª entrega do balanço à CVM).
    """
    by_code = accounts.drop_duplicates(["period_end", "code"]).pivot(
        index="period_end", columns="code", values="value")
    table = pd.DataFrame(index=by_code.index)
    for name, code in ACCOUNTS.items():
        table[name] = by_code[code] if code in by_code else np.nan
    table["net_income"] = table["net_income_controlling"].fillna(table["net_income_total"])
    table["depreciation"] = table["depreciation"].abs()
    table["capex"] = _dfc_sum(accounts, "6.02", CAPEX_NAME, NOT_CAPEX_NAME)
    table["dividends_paid"] = _dfc_sum(accounts, "6.03", DIVIDENDS_NAME)
    if "available_since" in accounts:
        table["available_since"] = accounts.groupby("period_end")["available_since"].min()
    return table.sort_index()


# ---------------------------------------------------------------- indicadores


def _ratio(a, b):
    """a / b com NaN quando b é zero ou ausente."""
    if b is None or pd.isna(b) or b == 0 or a is None or pd.isna(a):
        return np.nan
    return a / b


def indicators(table: pd.DataFrame) -> dict:
    """Indicadores do último exercício da tabela (e crescimento vs. anteriores)."""
    if table.empty:
        return {}
    last = table.iloc[-1]
    prev = table.iloc[-2] if len(table) > 1 else None
    ebitda = last["ebit"] + last["depreciation"] if pd.notna(last["depreciation"]) else np.nan
    cash = np.nansum([last["cash"], last["short_investments"]])
    debt = np.nansum([last["short_term_debt"], last["long_term_debt"]])
    net_debt = debt - cash
    avg_equity = np.nanmean([last["equity"], prev["equity"]]) if prev is not None else last["equity"]
    fcf = last["operating_cash_flow"] - last["capex"] if pd.notna(last["capex"]) else np.nan
    return {
        "period_end": table.index[-1],
        "revenue": last["revenue"],
        "net_income": last["net_income"],
        "gross_margin": _ratio(last["gross_profit"], last["revenue"]),
        "ebit_margin": _ratio(last["ebit"], last["revenue"]),
        "net_margin": _ratio(last["net_income"], last["revenue"]),
        "roe": _ratio(last["net_income"], avg_equity),
        "ebitda": ebitda,
        "net_debt": net_debt,
        "net_debt_to_ebitda": _ratio(net_debt, ebitda) if ebitda > 0 else np.nan,
        "net_debt_to_equity": _ratio(net_debt, last["equity"]),
        "current_ratio": _ratio(last["current_assets"], last["current_liabilities"]),
        "operating_cash_flow": last["operating_cash_flow"],
        "capex": last["capex"],
        "free_cash_flow": fcf,
        "cash_conversion": _ratio(last["operating_cash_flow"], last["net_income"]),
        "revenue_growth_yoy": _ratio(last["revenue"], prev["revenue"]) - 1 if prev is not None else np.nan,
        "net_income_growth_yoy": growth(prev["net_income"], last["net_income"]) if prev is not None else np.nan,
        "revenue_cagr_3y": cagr(table["revenue"], 3),
    }


def growth(old, new) -> float:
    """Variação relativa; NaN se a base for <= 0 (variação sem sentido)."""
    if pd.isna(old) or pd.isna(new) or old <= 0:
        return np.nan
    return new / old - 1


def cagr(series: pd.Series, years: int) -> float:
    """Crescimento anual composto dos últimos `years` exercícios."""
    s = series.dropna()
    if len(s) <= years or s.iloc[-1 - years] <= 0 or s.iloc[-1] <= 0:
        return np.nan
    return (s.iloc[-1] / s.iloc[-1 - years]) ** (1 / years) - 1


# ---------------------------------------------------------------- desdobramentos


def split_factor_after(splits: pd.DataFrame, after: str) -> float:
    """Produto das razões de splits com data > `after` (splits já filtrados por as_of).

    Um LPA do exercício `after` dividido por esse fator fica na base de ações
    atual (a mesma do preço de hoje). Ex.: desdobramento 2:1 depois -> LPA / 2.
    """
    if splits is None or splits.empty:
        return 1.0
    later = splits[splits["date"] > after]
    return float(later["ratio"].prod()) if not later.empty else 1.0


def adjust_eps(eps: pd.DataFrame, splits: pd.DataFrame) -> pd.Series:
    """LPA (period_end, eps) -> série period_end -> LPA na base de ações atual."""
    factors = eps["period_end"].map(lambda p: split_factor_after(splits, p))
    return pd.Series((eps["eps"] / factors).values, index=eps["period_end"].values)


def adjust_dividends(dividends: pd.DataFrame, splits: pd.DataFrame) -> pd.DataFrame:
    """Dividendos por ação (ex_date, value) -> na base de ações atual."""
    factors = dividends["ex_date"].map(lambda d: split_factor_after(splits, d))
    return dividends.assign(value=dividends["value"] / factors)


# ---------------------------------------------------------------- valuation


def book_value_per_share(equity: float, shares: float, split_factor: float = 1.0) -> float:
    """Patrimônio por ação na base atual (ações do exercício × splits posteriores)."""
    return _ratio(equity, shares * split_factor) if shares else np.nan


def price_to_earnings(price: float, eps_values: pd.Series) -> float:
    """P/L sobre a média do LPA; NaN se a média for <= 0 (P/L sem sentido)."""
    avg = eps_values.mean() if len(eps_values) else np.nan
    if pd.isna(avg) or avg <= 0:
        return np.nan
    return price / avg


def dividend_yield_12m(dividends: pd.DataFrame, price: float, as_of: str) -> float:
    """Dividendos com data ex nos 12 meses antes de `as_of`, sobre o preço."""
    start = str(int(as_of[:4]) - 1) + as_of[4:]
    window = dividends[(dividends["ex_date"] >= start) & (dividends["ex_date"] < as_of)]
    return _ratio(window["value"].sum(), price)
