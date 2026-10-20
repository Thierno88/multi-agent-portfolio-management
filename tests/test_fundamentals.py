"""Testes dos indicadores fundamentalistas (fundamentals.py): tabela anual, indicadores, splits."""

import numpy as np
import pandas as pd
import pytest

from portfolio_agents import fundamentals as fund


def accounts(rows):
    return pd.DataFrame(rows, columns=["period_end", "code", "description", "value"])


Y1, Y2 = "2022-12-31", "2023-12-31"
BASE = [
    (Y1, "3.01", "Receita", 1000.0), (Y2, "3.01", "Receita", 1200.0),
    (Y1, "3.03", "Resultado Bruto", 400.0), (Y2, "3.03", "Resultado Bruto", 480.0),
    (Y1, "3.05", "EBIT", 200.0), (Y2, "3.05", "EBIT", 240.0),
    (Y1, "3.11", "Lucro Consolidado", 110.0), (Y2, "3.11", "Lucro Consolidado", 160.0),
    (Y2, "3.11.01", "Atribuído a Sócios da Controladora", 150.0),
    (Y1, "1.01", "Ativo Circulante", 600.0), (Y2, "1.01", "Ativo Circulante", 700.0),
    (Y2, "1.01.01", "Caixa", 100.0), (Y2, "1.01.02", "Aplicações", 50.0),
    (Y1, "2.01", "Passivo Circulante", 300.0), (Y2, "2.01", "Passivo Circulante", 350.0),
    (Y2, "2.01.04", "Empréstimos", 80.0), (Y2, "2.02.01", "Empréstimos", 220.0),
    (Y1, "2.03", "Patrimônio Líquido", 900.0), (Y2, "2.03", "Patrimônio Líquido", 1100.0),
    (Y2, "6.01", "Caixa Líquido Atividades Operacionais", 300.0),
    (Y2, "7.04.01", "Depreciação, Amortização e Exaustão", -60.0),
    # DFC sem código fixo: nomes reais de Petrobras, WEG e Vale
    (Y2, "6.02.01", "Aquisições de ativos imobilizados e intangíveis", -70.0),
    (Y2, "6.02.03", "Intangível", -10.0),
    (Y2, "6.02.04", "Recebimento na venda de Ativo Imobilizado e Intangível", 5.0),
    (Y2, "6.02.09", "Perda na alienação de imobilizado", -3.0),
    (Y2, "6.03.04", "Pgto de Dividendos/Juros s/ Capital Próprio", -40.0),
    (Y2, "6.03.05", "Dividendos pagos a acionistas não controladores", -5.0),
    (Y2, "6.03.01", "Captação de empréstimos", 90.0),
]


@pytest.fixture
def table():
    return fund.annual_table(accounts(BASE))


def test_annual_table_maps_codes_to_names(table):
    assert list(table.index) == [Y1, Y2]
    assert table.loc[Y2, "revenue"] == 1200
    assert table.loc[Y2, "long_term_debt"] == 220
    assert table.loc[Y2, "depreciation"] == 60  # sinal invertido: positivo


def test_net_income_prefers_controlling_then_total(table):
    assert table.loc[Y2, "net_income"] == 150   # 3.11.01
    assert table.loc[Y1, "net_income"] == 110   # sem 3.11.01: usa 3.11


def test_capex_and_dividends_found_by_name(table):
    assert table.loc[Y2, "capex"] == 80          # 70 + 10; exclui venda e alienação
    assert table.loc[Y2, "dividends_paid"] == 45  # 40 + 5; exclui captação


def test_indicators(table):
    ind = fund.indicators(table)
    assert ind["gross_margin"] == pytest.approx(0.4)
    assert ind["net_margin"] == pytest.approx(150 / 1200)
    assert ind["roe"] == pytest.approx(150 / 1000)        # patrimônio médio (900+1100)/2
    assert ind["ebitda"] == 300
    assert ind["net_debt"] == pytest.approx(300 - 150)    # (80+220) - (100+50)
    assert ind["net_debt_to_ebitda"] == pytest.approx(0.5)
    assert ind["current_ratio"] == pytest.approx(2.0)
    assert ind["free_cash_flow"] == 220                   # 300 - 80
    assert ind["revenue_growth_yoy"] == pytest.approx(0.2)


def test_growth_and_cagr():
    assert np.isnan(fund.growth(-10, 5))                  # base negativa: sem sentido
    assert fund.growth(100, 150) == pytest.approx(0.5)
    s = pd.Series([100.0, 110, 121, 133.1])
    assert fund.cagr(s, 3) == pytest.approx(0.10)
    assert np.isnan(fund.cagr(s, 5))


SPLITS = pd.DataFrame({"date": ["2015-04-01", "2021-04-28"], "ratio": [2.0, 2.0]})


def test_split_factor_after():
    assert fund.split_factor_after(SPLITS, "2014-12-31") == 4.0
    assert fund.split_factor_after(SPLITS, "2020-12-31") == 2.0
    assert fund.split_factor_after(SPLITS, "2022-12-31") == 1.0
    assert fund.split_factor_after(pd.DataFrame(), "2020-12-31") == 1.0


def test_adjust_eps_puts_old_eps_in_current_share_base():
    eps = pd.DataFrame({"period_end": ["2014-12-31", "2022-12-31"], "eps": [4.0, 1.0]})
    adj = fund.adjust_eps(eps, SPLITS)
    assert adj.to_dict() == {"2014-12-31": 1.0, "2022-12-31": 1.0}


def test_adjust_dividends():
    div = pd.DataFrame({"ex_date": ["2020-05-01", "2022-05-01"], "value": [0.5, 0.3]})
    assert fund.adjust_dividends(div, SPLITS)["value"].tolist() == [0.25, 0.3]


def test_valuation_helpers():
    assert fund.book_value_per_share(1000, 100, split_factor=2.0) == 5.0
    assert fund.price_to_earnings(30, pd.Series([2.0, 3.0, 4.0])) == 10.0
    assert np.isnan(fund.price_to_earnings(30, pd.Series([-1.0, -2.0, 1.0])))


def test_dividend_yield_12m_window():
    div = pd.DataFrame({"ex_date": ["2023-05-31", "2023-06-02", "2024-06-03"], "value": [9.0, 1.0, 9.0]})
    # janela [2023-06-03, 2024-06-03): nenhum dos três entra
    assert fund.dividend_yield_12m(div, 10.0, "2024-06-03") == 0
    assert fund.dividend_yield_12m(div, 10.0, "2024-06-04") == pytest.approx(0.9)
