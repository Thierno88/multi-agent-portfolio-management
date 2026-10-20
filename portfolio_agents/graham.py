"""Checklist de Graham ("O Investidor Inteligente") por perfil de investidor.

Os mesmos 8 critérios, com limites que dependem do perfil (config.GRAHAM_PROFILES):
conservador (investidor defensivo), moderado (meio-termo) e arrojado (critérios
do investidor empreendedor + valuation mais tolerante).

Cada critério devolve um Criterion com valor, limite e status:
  pass | fail | insufficient_data | not_applicable
Falta de dado NUNCA reprova (insufficient_data). Financeiras: not_applicable.

O placar também é agrupado em três blocos, que a rubrica do agente usa:
  quality = earnings_stability, dividend_record, eps_growth
  balance = current_ratio, debt
  price   = pe_ratio, pb_ratio
(size fica fora dos grupos: é pré-requisito, não qualidade.)

Funções puras: recebem GrahamInputs já montado (ver tools/fundamental.py) e não
acessam banco nem internet. Usadas pelo agente e, depois, pela triagem.
"""

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from portfolio_agents import config
from portfolio_agents.fundamentals import price_to_earnings

PASS, FAIL, INSUFFICIENT, NOT_APPLICABLE = "pass", "fail", "insufficient_data", "not_applicable"
GROUPS = {
    "quality": ("earnings_stability", "dividend_record", "eps_growth"),
    "balance": ("current_ratio", "debt"),
    "price": ("pe_ratio", "pb_ratio"),
}


@dataclass(frozen=True)
class Profile:
    """Limites de um perfil (ver config.GRAHAM_PROFILES)."""
    name: str
    current_ratio_min: float
    debt_to_wc_max: float
    earnings_years: int
    dividend_years: int
    growth_years: int
    growth_avg_years: int
    growth_min: float
    pe_avg_years: int
    pe_multiplier: float
    pb_max: float
    pb_combined: float


def get_profile(name: str = config.DEFAULT_RISK_PROFILE) -> Profile:
    if name not in config.GRAHAM_PROFILES:
        raise ValueError(f"Perfil desconhecido: {name!r}")
    return Profile(name=name, **config.GRAHAM_PROFILES[name])


@dataclass
class Criterion:
    name: str
    rule: str
    status: str
    value: float | str | None = None
    threshold: float | str | None = None
    years_covered: int | None = None
    detail: str = ""


@dataclass
class GrahamInputs:
    """Tudo o que os critérios precisam, já filtrado por as_of_date."""
    as_of_year: int
    is_financial: bool
    in_universe: bool
    annual: pd.DataFrame            # fundamentals.annual_table (índice = period_end)
    eps: pd.Series                  # LPA ajustado por splits, índice = period_end
    dividends_by_year: pd.Series    # ano-calendário -> R$/ação pagos (Yahoo)
    dividends_source: str           # "yahoo" | "cvm_dfc" | "none"
    price: float | None
    selic: float | None
    book_value_per_share: float | None
    notes: list[str] = field(default_factory=list)


def _last_n(series: pd.Series, n: int) -> pd.Series:
    return series.dropna().sort_index().iloc[-n:]


# ---------------------------------------------------------------- critérios


def size(i: GrahamInputs, p: Profile) -> Criterion:
    rule = "estar no universo investível (top 50 por liquidez)"
    return Criterion("size", rule, PASS if i.in_universe else FAIL, value=i.in_universe)


def current_ratio(i: GrahamInputs, p: Profile) -> Criterion:
    rule = f"ativo circulante / passivo circulante >= {p.current_ratio_min}"
    row = i.annual[["current_assets", "current_liabilities"]].dropna()
    if row.empty or row.iloc[-1]["current_liabilities"] <= 0:
        return Criterion("current_ratio", rule, INSUFFICIENT, threshold=p.current_ratio_min)
    last = row.iloc[-1]
    value = last["current_assets"] / last["current_liabilities"]
    return Criterion("current_ratio", rule, PASS if value >= p.current_ratio_min else FAIL,
                     value, p.current_ratio_min, detail=f"exercício {row.index[-1]}")


def debt(i: GrahamInputs, p: Profile) -> Criterion:
    rule = f"dívida de longo prazo <= {p.debt_to_wc_max:.0%} do capital de giro (ativo circ. - passivo circ.)"
    row = i.annual[["current_assets", "current_liabilities", "long_term_debt"]].dropna()
    if row.empty:
        return Criterion("debt", rule, INSUFFICIENT)
    last = row.iloc[-1]
    limit = p.debt_to_wc_max * (last["current_assets"] - last["current_liabilities"])
    return Criterion("debt", rule, PASS if last["long_term_debt"] <= limit else FAIL,
                     value=last["long_term_debt"], threshold=limit,
                     detail=f"exercício {row.index[-1]}; value = dívida LP, threshold = limite pelo capital de giro")


def earnings_stability(i: GrahamInputs, p: Profile) -> Criterion:
    n = p.earnings_years
    rule = f"lucro positivo em cada um dos últimos {n} exercícios"
    income = _last_n(i.annual["net_income"], n)
    if len(income) < n:
        return Criterion("earnings_stability", rule, INSUFFICIENT, years_covered=len(income),
                         detail=f"só {len(income)} exercícios disponíveis")
    positive = int((income > 0).sum())
    losses = [per[:4] for per, v in income.items() if v <= 0]
    return Criterion("earnings_stability", rule, PASS if positive == n else FAIL,
                     value=f"{positive}/{n} anos com lucro", threshold=f"{n}/{n}", years_covered=n,
                     detail=f"prejuízo em {', '.join(losses)}" if losses else "")


def dividend_record(i: GrahamInputs, p: Profile) -> Criterion:
    n = p.dividend_years
    rule = f"dividendos pagos em cada um dos últimos {n} anos" if n > 1 else "pagou dividendos no último ano"
    years = range(i.as_of_year - n, i.as_of_year)
    paid = i.dividends_by_year
    if i.dividends_source == "none" or paid.empty or paid.index.min() > years[0]:
        covered = len([y for y in years if y in paid.index]) if not paid.empty else 0
        return Criterion("dividend_record", rule, INSUFFICIENT, years_covered=covered,
                         detail=f"fonte: {i.dividends_source}; histórico não cobre {years[0]}-{years[-1]}")
    missing = [y for y in years if paid.get(y, 0) <= 0]
    return Criterion("dividend_record", rule, FAIL if missing else PASS,
                     value=f"{n - len(missing)}/{n} anos com dividendos", threshold=f"{n}/{n}",
                     years_covered=n,
                     detail=(f"sem dividendos em {', '.join(map(str, missing))}; " if missing else "")
                     + f"fonte: {i.dividends_source}")


def eps_growth(i: GrahamInputs, p: Profile) -> Criterion:
    n, k = p.growth_years, p.growth_avg_years
    what = "LPA" if k == 1 else f"média do LPA de {k} anos"
    rule = f"{what} no fim >= (1 + {p.growth_min:.0%}) x {what} no início, numa janela de {n} anos"
    eps = _last_n(i.eps, n)
    if len(eps) < n:
        return Criterion("eps_growth", rule, INSUFFICIENT, years_covered=len(eps),
                         detail=f"só {len(eps)} anos de LPA")
    start, end = eps.iloc[:k].mean(), eps.iloc[-k:].mean()
    if start <= 0:  # base negativa: crescimento sem sentido; Graham exige lucro estável -> reprova
        return Criterion("eps_growth", rule, FAIL, value=np.nan, threshold=p.growth_min,
                         years_covered=n, detail=f"LPA inicial <= 0 ({start:.2f})")
    value = end / start - 1
    ok = value >= p.growth_min and end > start
    return Criterion("eps_growth", rule, PASS if ok else FAIL, value, p.growth_min, years_covered=n,
                     detail=f"LPA {eps.index[0][:4]}-{eps.index[k - 1][:4]}: {start:.2f}; "
                            f"{eps.index[-k][:4]}-{eps.index[-1][:4]}: {end:.2f}")


def pe_ratio(i: GrahamInputs, p: Profile) -> tuple[Criterion, float]:
    k = p.pe_avg_years
    rule = f"preço / média do LPA dos últimos {k} anos <= {p.pe_multiplier} / Selic"
    eps = _last_n(i.eps, k)
    if i.price is None or not i.selic or len(eps) < k:
        return Criterion("pe_ratio", rule, INSUFFICIENT, years_covered=len(eps)), np.nan
    limit = p.pe_multiplier / i.selic
    pe = price_to_earnings(i.price, eps)
    if pd.isna(pe):
        return Criterion("pe_ratio", rule, FAIL, value=np.nan, threshold=limit, years_covered=k,
                         detail="LPA médio <= 0 (prejuízo)"), np.nan
    return Criterion("pe_ratio", rule, PASS if pe <= limit else FAIL, pe, limit, years_covered=k,
                     detail=f"Selic {i.selic:.2%}"), pe


def pb_ratio(i: GrahamInputs, p: Profile, pe: float) -> Criterion:
    combined = p.pb_combined / i.selic if i.selic else np.nan
    rule = f"P/VP <= {p.pb_max} ou P/L x P/VP <= {p.pb_combined} / Selic"
    bvps = i.book_value_per_share
    if i.price is None or bvps is None or pd.isna(bvps):
        return Criterion("pb_ratio", rule, INSUFFICIENT)
    if bvps <= 0:
        return Criterion("pb_ratio", rule, FAIL, detail="patrimônio líquido negativo")
    pb = i.price / bvps
    product = pe * pb if pd.notna(pe) else np.nan
    ok = pb <= p.pb_max or (pd.notna(product) and product <= combined)
    return Criterion("pb_ratio", rule, PASS if ok else FAIL, pb, p.pb_max,
                     detail=f"P/L x P/VP = {product:.1f} (limite {combined:.1f})" if pd.notna(product)
                     else f"P/L indisponível: só a regra P/VP <= {p.pb_max}")


# ---------------------------------------------------------------- checklist


def evaluate(i: GrahamInputs, profile: Profile | None = None) -> list[Criterion]:
    """Os 8 critérios, na ordem do livro, com os limites do perfil."""
    p = profile or get_profile()
    if i.is_financial:
        names = ["size", "current_ratio", "debt", "earnings_stability", "dividend_record",
                 "eps_growth", "pe_ratio", "pb_ratio"]
        return [Criterion(n, "", NOT_APPLICABLE,
                          detail="empresa financeira: balanço sem ativo/passivo circulante")
                for n in names]
    pe_criterion, pe = pe_ratio(i, p)
    return [size(i, p), current_ratio(i, p), debt(i, p), earnings_stability(i, p),
            dividend_record(i, p), eps_growth(i, p), pe_criterion, pb_ratio(i, p, pe)]


def group_scores(criteria: list[Criterion]) -> dict:
    """Por grupo: quantos passaram entre os avaliados (pass ou fail)."""
    status = {c.name: c.status for c in criteria}
    out = {}
    for group, names in GROUPS.items():
        evaluated = [n for n in names if status.get(n) in (PASS, FAIL)]
        passed = sum(status[n] == PASS for n in evaluated)
        out[group] = {"passed": passed, "evaluated": len(evaluated), "of": len(names),
                      "text": f"{passed}/{len(evaluated)}" if evaluated else "n/a"}
    return out


def summary(criteria: list[Criterion]) -> dict:
    """Placar geral + por grupo."""
    count = {s: sum(c.status == s for c in criteria) for s in (PASS, FAIL, INSUFFICIENT, NOT_APPLICABLE)}
    evaluated = count[PASS] + count[FAIL]
    return {
        "passed": count[PASS],
        "failed": count[FAIL],
        "insufficient_data": count[INSUFFICIENT],
        "not_applicable": count[NOT_APPLICABLE],
        "score": f"{count[PASS]} de {evaluated} avaliados" if evaluated else "nenhum critério avaliável",
        "groups": group_scores(criteria),
    }


def to_dict(criterion: Criterion) -> dict:
    return asdict(criterion)
