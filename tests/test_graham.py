"""Testes do checklist de Graham (graham.py): cada critério nos estados pass/fail/insufficient/NA.

Limites do perfil padrão (conservador, adaptado ao mercado brasileiro): liquidez >= 1,25;
dívida LP <= 125% do capital de giro; P/L <= max(1,0 / Selic, 10).
"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from portfolio_agents import graham

YEARS = [f"{y}-12-31" for y in range(2014, 2024)]  # 10 exercícios


def annual(**overrides):
    data = {
        "net_income": [100.0] * 10,
        "current_assets": [500.0] * 10,
        "current_liabilities": [200.0] * 10,
        "long_term_debt": [100.0] * 10,
    }
    data.update(overrides)
    return pd.DataFrame(data, index=YEARS)


def inputs(**overrides):
    base = graham.GrahamInputs(
        as_of_year=2024,
        is_financial=False,
        in_universe=True,
        annual=annual(),
        eps=pd.Series([1.0, 1.0, 1.0, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8], index=YEARS),
        dividends_by_year=pd.Series(1.0, index=range(2010, 2024)),
        dividends_source="yahoo",
        price=10.0,
        selic=0.10,
        book_value_per_share=8.0,
    )
    return replace(base, **overrides)


def by_name(i):
    return {c.name: c for c in graham.evaluate(i)}


def test_strong_company_passes_everything():
    result = by_name(inputs())
    assert {c.status for c in result.values()} == {graham.PASS}
    assert graham.summary(list(result.values()))["score"] == "7 de 7 avaliados"


def test_size():
    assert by_name(inputs(in_universe=False))["size"].status == graham.FAIL


def test_current_ratio():
    c = by_name(inputs(annual=annual(current_assets=[240.0] * 10)))["current_ratio"]
    assert c.status == graham.FAIL and c.value == pytest.approx(1.2)
    empty = annual().drop(columns=["current_assets"]).assign(current_assets=np.nan)
    assert by_name(inputs(annual=empty))["current_ratio"].status == graham.INSUFFICIENT


def test_debt_vs_working_capital():
    # capital de giro = 500 - 200 = 300; limite = 125% x 300 = 375
    assert by_name(inputs(annual=annual(long_term_debt=[376.0] * 10)))["debt"].status == graham.FAIL
    assert by_name(inputs(annual=annual(long_term_debt=[375.0] * 10)))["debt"].status == graham.PASS


def test_earnings_stability_one_loss_fails():
    income = [100.0] * 10
    income[3] = -5.0
    c = by_name(inputs(annual=annual(net_income=income)))["earnings_stability"]
    assert c.status == graham.FAIL and "2017" in c.detail


def test_earnings_stability_short_history_is_insufficient():
    short = annual().iloc[-7:]
    c = by_name(inputs(annual=short))["earnings_stability"]
    assert c.status == graham.INSUFFICIENT and c.years_covered == 7


def test_no_dividend_criterion():
    # removido na adaptação ao mercado brasileiro (dividendo mínimo obrigatório por lei)
    assert "dividend_record" not in by_name(inputs())


def test_eps_growth():
    c = by_name(inputs())["eps_growth"]
    assert c.value == pytest.approx(1.7 / 1.0 - 1)  # média 1.6..1.8 vs 1.0
    flat = pd.Series([1.0] * 10, index=YEARS)
    assert by_name(inputs(eps=flat))["eps_growth"].status == graham.FAIL
    negative_start = pd.Series([-1.0, -1.0, 0.5] + [2.0] * 7, index=YEARS)
    assert by_name(inputs(eps=negative_start))["eps_growth"].status == graham.FAIL
    assert by_name(inputs(eps=flat.iloc[-5:]))["eps_growth"].status == graham.INSUFFICIENT


def test_pe_limit_follows_selic():
    # LPA médio dos 3 últimos = 1.7 -> com preço 20, P/L = 11.8
    c = by_name(inputs(price=20.0, selic=0.02))["pe_ratio"]                # limite 50 (Selic 2%)
    assert c.status == graham.PASS and c.threshold == pytest.approx(50)


def test_pe_limit_has_a_floor_when_selic_is_high():
    # Selic 20%: 1,0 / 0,20 = 5, mas o piso do conservador é 10
    ok = by_name(inputs(selic=0.20))["pe_ratio"]                           # P/L 5.9
    assert ok.status == graham.PASS and ok.threshold == pytest.approx(10)
    assert by_name(inputs(price=20.0, selic=0.20))["pe_ratio"].status == graham.FAIL  # P/L 11.8


def test_pe_with_losses_fails():
    eps = pd.Series([1.0] * 7 + [-2.0, -2.0, 1.0], index=YEARS)
    assert by_name(inputs(eps=eps))["pe_ratio"].status == graham.FAIL


def test_pb_rule_and_combined_rule_adapted_to_selic():
    # P/VP = 10/5 = 2 (> 1,5); P/L 5.9 x 2 = 11.8 vs limite 1,5/Selic
    assert by_name(inputs(book_value_per_share=5.0, selic=0.10))["pb_ratio"].status == graham.PASS   # 15
    assert by_name(inputs(book_value_per_share=5.0, selic=0.14))["pb_ratio"].status == graham.FAIL   # 10.7
    assert by_name(inputs(book_value_per_share=-1.0))["pb_ratio"].status == graham.FAIL
    assert by_name(inputs(book_value_per_share=None))["pb_ratio"].status == graham.INSUFFICIENT


def test_missing_price_makes_valuation_insufficient():
    result = by_name(inputs(price=None))
    assert result["pe_ratio"].status == graham.INSUFFICIENT
    assert result["pb_ratio"].status == graham.INSUFFICIENT


def test_group_scores():
    groups = graham.summary(graham.evaluate(inputs(price=None)))["groups"]
    assert groups["quality"] == {"passed": 2, "evaluated": 2, "of": 2, "text": "2/2"}
    assert groups["price"]["text"] == "n/a"  # sem preço: nada avaliado


# ------------------------------------------------------------------ perfis


def test_profiles_are_progressively_looser():
    c, m, a = (graham.get_profile(n) for n in ("conservador", "moderado", "arrojado"))
    assert c.current_ratio_min > m.current_ratio_min > a.current_ratio_min
    assert c.earnings_years > m.earnings_years > a.earnings_years
    assert c.debt_to_wc_max < m.debt_to_wc_max < a.debt_to_wc_max
    assert c.pe_multiplier < m.pe_multiplier < a.pe_multiplier
    assert c.pe_floor < m.pe_floor < a.pe_floor


def test_aggressive_profile_accepts_what_conservative_rejects():
    # liquidez 1,0; prejuízo há 8 anos
    income = [100.0] * 10
    income[2] = -5.0
    i = inputs(annual=annual(current_assets=[200.0] * 10, net_income=income))
    cons = {c.name: c.status for c in graham.evaluate(i, graham.get_profile("conservador"))}
    aggr = {c.name: c.status for c in graham.evaluate(i, graham.get_profile("arrojado"))}
    assert cons["current_ratio"] == graham.FAIL and aggr["current_ratio"] == graham.PASS
    assert cons["earnings_stability"] == graham.FAIL and aggr["earnings_stability"] == graham.PASS


def test_aggressive_pe_limit_is_looser():
    # P/L = 20 / 1.7 = 11.8; Selic 20%: conservador limite 10 (piso), arrojado 15 (piso)
    assert by_name(inputs(price=20.0, selic=0.20))["pe_ratio"].status == graham.FAIL
    aggr = {c.name: c for c in graham.evaluate(inputs(price=20.0, selic=0.20), graham.get_profile("arrojado"))}
    assert aggr["pe_ratio"].status == graham.PASS and aggr["pe_ratio"].threshold == pytest.approx(15)


def test_aggressive_growth_compares_single_years():
    # arrojado: LPA do último ano vs. 5 anos antes (janela de 6), basta ter crescido
    eps = pd.Series([1.0] * 4 + [2.0, 1.0, 1.0, 1.0, 1.0, 2.1], index=YEARS)
    c = {x.name: x for x in graham.evaluate(inputs(eps=eps), graham.get_profile("arrojado"))}
    assert c["eps_growth"].status == graham.PASS and c["eps_growth"].value == pytest.approx(0.05)


def test_unknown_profile():
    with pytest.raises(ValueError):
        graham.get_profile("kamikaze")


def test_financial_company_not_applicable():
    result = graham.evaluate(inputs(is_financial=True))
    assert len(result) == 7 and {c.status for c in result} == {graham.NOT_APPLICABLE}
    assert graham.summary(result)["score"] == "nenhum critério avaliável"
