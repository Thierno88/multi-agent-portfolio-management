"""Exploração da base dataset/fundamentals.db — rode e edite à vontade.

Uso (na raiz do projeto):
  .\\.venv\\Scripts\\python.exe -m portfolio_agents.data.test

Jeito mais rápido: escreva o SQL em MINHA_CONSULTA (bloco EDITE AQUI) e rode.
Os blocos de exemplo rodam com RODAR_EXEMPLOS = True.
Duas formas de consultar dentro do código:
  q("SELECT ...")                -> SQL direto, devolve um DataFrame
  store.<função>(con, ..., as_of) -> consultas point-in-time usadas pelos agentes
"""

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pandas as pd

# Permite rodar pelo botão ▶ (Code Runner) além de `python -m`: põe a raiz no path.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from portfolio_agents import config  # noqa: E402
from portfolio_agents.data import store  # noqa: E402

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 20)
pd.set_option("display.max_colwidth", 45)
pd.set_option("display.float_format", lambda x: f"{x:,.2f}")

# ============================ EDITE AQUI ============================
# Escreva qualquer SQL e rode o arquivo (▶). Deixe vazio ("") para pular.
MINHA_CONSULTA = """
SELECT * FROM companies LIMIT 20
"""

"""
EXEMPLOS CONSULTAS:
-- Tudo de uma tabela (com limite)
SELECT * FROM companies LIMIT 20

-- Achar uma empresa pelo nome
SELECT cnpj, name, sector, is_financial FROM companies WHERE name LIKE '%WEG%'

-- Quais tickers são de uma empresa
SELECT * FROM tickers WHERE ticker LIKE 'ITUB%'

-- Lucro anual da WEG, em bilhões
SELECT period_end, value / 1e9 AS lucro_bi
FROM accounts
WHERE cnpj = '84.429.695/0001-11' AND code = '3.11'
ORDER BY period_end

-- Lucro de qualquer ticker, sem saber o CNPJ (JOIN)
SELECT a.period_end, a.value / 1e9 AS lucro_bi
FROM accounts a JOIN tickers t ON t.cnpj = a.cnpj
WHERE t.ticker = 'VALE3' AND a.code = '3.11'
ORDER BY a.period_end

-- Empresas do universo de 2024 que tiveram prejuízo em 2023
SELECT u.ticker, a.value / 1e9 AS lucro_bi
FROM universe u
JOIN tickers t ON t.ticker = u.ticker
JOIN accounts a ON a.cnpj = t.cnpj
WHERE u.year = 2024 AND a.code = '3.11' AND a.period_end = '2023-12-31' AND a.value < 0

-- Dividendos por ano de um ticker
SELECT substr(ex_date, 1, 4) AS ano, SUM(value) AS total
FROM dividends WHERE ticker = 'BBAS3'
GROUP BY ano ORDER BY ano

-- Selic média por ano
SELECT substr(date, 1, 4) AS ano, AVG(rate) * 100 AS selic_media
FROM selic GROUP BY ano ORDER BY ano

-- Quantos anos cada ticker passou no universo
SELECT ticker, COUNT(*) AS anos FROM universe GROUP BY ticker ORDER BY anos DESC
"""


MOSTRAR_COLUNAS = False  # True: lista as tabelas e as colunas de cada uma
RODAR_EXEMPLOS = False   # True: roda também os 8 blocos de exemplo abaixo
MAX_LINHAS = 100         # limite de linhas impressas por consulta
# ====================================================================

# Somente leitura: impede alterar a base sem querer.
con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)


def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Roda uma consulta SQL e devolve um DataFrame."""
    return pd.read_sql_query(sql, con, params=params)


def title(text: str) -> None:
    print(f"\n{'=' * 80}\n{text}\n{'=' * 80}")


def run_my_query(sql: str) -> None:
    """Roda a consulta do bloco EDITE AQUI e imprime o resultado (ou o erro de SQL)."""
    title("Minha consulta")
    print(sql.strip() + "\n")
    try:
        df = q(sql)
    except Exception as e:  # erro de digitação no SQL: mostra a mensagem sem traceback
        print(f"ERRO no SQL: {e}")
        return
    print(df.head(MAX_LINHAS).to_string())
    extra = f" (mostrando {MAX_LINHAS})" if len(df) > MAX_LINHAS else ""
    print(f"\n{len(df)} linhas{extra}")


def show_columns() -> None:
    """Tabelas e colunas da base, para ajudar a escrever consultas."""
    title("Tabelas e colunas")
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    for t in tables:
        cols = [f"{c[1]} ({c[2]})" for c in con.execute(f"PRAGMA table_info({t})")]
        print(f"{t}: {', '.join(cols)}")


# ---------------------------------------------------------------- 1. visão geral


def overview():
    title("1. Tabelas e numero de linhas")
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    print(pd.DataFrame({"tabela": tables, "linhas": [q(f"SELECT COUNT(*) n FROM {t}").n[0] for t in tables]}))
    title("Quando cada etapa da construcao terminou (build_log)")
    print(q("SELECT * FROM build_log"))


# ---------------------------------------------------------------- 2. Selic


def selic():
    title("2. Selic: valor vigente em algumas datas (point-in-time)")
    for d in [date(2016, 1, 4), date(2021, 1, 4), date(2024, 1, 2)]:
        rate = store.selic_at(con, d)
        print(f"{d}: Selic {rate:.2%}  ->  P/L maximo pela regra A = {1 / rate:.1f}")

    title("Selic: mudancas de taxa desde 2020 (decisoes do Copom)")
    # LAG compara cada dia com o anterior: só mostra os dias em que a taxa mudou.
    print(q("""
        SELECT date AS desde, rate * 100 AS taxa_pct
        FROM (SELECT date, rate, LAG(rate) OVER (ORDER BY date) AS anterior FROM selic)
        WHERE date >= '2020-01-01' AND rate != anterior
        ORDER BY date"""))


# ---------------------------------------------------------------- 3. universo


def universe():
    title("3. Universo de 2024 (top 10 por volume medio diario em 2023)")
    print(q("""
        SELECT u.rank, u.ticker, c.name AS empresa, c.is_financial,
               u.avg_daily_volume / 1e6 AS volume_medio_mi, u.presence
        FROM universe u
        LEFT JOIN tickers t ON t.ticker = u.ticker
        LEFT JOIN companies c ON c.cnpj = t.cnpj
        WHERE u.year = 2024 ORDER BY u.rank LIMIT 10"""))

    title("Quem entrou e quem saiu do universo de 2023 para 2024")
    print(q("""
        SELECT 'entrou' AS mov, ticker FROM universe WHERE year = 2024
          AND ticker NOT IN (SELECT ticker FROM universe WHERE year = 2023)
        UNION ALL
        SELECT 'saiu', ticker FROM universe WHERE year = 2023
          AND ticker NOT IN (SELECT ticker FROM universe WHERE year = 2024)"""))

    title("Tickers que mais anos estiveram no universo (20102026)")
    print(q("""SELECT ticker, COUNT(*) AS anos, MIN(year) AS de, MAX(year) AS ate
               FROM universe GROUP BY ticker ORDER BY anos DESC, ticker LIMIT 15"""))


# ---------------------------------------------------------------- 4. empresas


def companies():
    title("4. Ticker -> empresa (PETR4)")
    print(store.company_of(con, "PETR4"))
    print(q("SELECT * FROM tickers WHERE ticker LIKE 'PETR%'"))

    title("Financeiras que estiveram no universo (Graham nao aplicavel)")
    print(q("""
        SELECT DISTINCT u.ticker, c.name, c.sector
        FROM universe u JOIN tickers t ON t.ticker = u.ticker JOIN companies c ON c.cnpj = t.cnpj
        WHERE c.is_financial = 1 ORDER BY u.ticker"""))

    title("Tickers do universo sem empresa mapeada (preencher dataset/manual_ticker_map.csv)")
    print(q("""
        SELECT u.ticker, MAX(l.name) AS nome_cotahist, GROUP_CONCAT(DISTINCT u.year) AS anos
        FROM universe u LEFT JOIN tickers t ON t.ticker = u.ticker
        LEFT JOIN liquidity l ON l.ticker = u.ticker
        WHERE t.cnpj IS NULL GROUP BY u.ticker ORDER BY u.ticker"""))


# ---------------------------------------------------------------- 5. balanços


PETROBRAS = "33.000.167/0001-01"
WEG = "84.429.695/0001-11"


def filings():
    title("5. Entregas do DFP da Petrobras (todas as versoes, com data de entrega)")
    print(q("""SELECT dt_refer AS exercicio, versao, dt_receb AS entregue_em
               FROM filings WHERE cnpj = ? ORDER BY dt_refer DESC, versao LIMIT 12""", (PETROBRAS,)))


def accounts():
    # Atenção: 3.99.01.01 é o LPA ON da Petrobras, mas a ordem das classes muda por
    # empresa (na Vale, .01 é PNA e .02 é ON). Confira a coluna description.
    title("6. Lucro liquido (3.11) e LPA (3.99.01.01) da Petrobras por ano, em R$")
    print(q("""
        SELECT substr(period_end, 1, 4) AS ano,
               MAX(CASE WHEN code = '3.11' THEN value END) / 1e9 AS lucro_bi,
               MAX(CASE WHEN code = '3.99.01.01' THEN value END) AS lpa_on,
               MAX(CASE WHEN code = '3.01' THEN value END) / 1e9 AS receita_bi
        FROM accounts WHERE cnpj = ? AND statement = 'DRE'
        GROUP BY ano ORDER BY ano""", (PETROBRAS,)))

    title("Contas disponiveis para a WEG no ultimo exercicio (para ver o que existe)")
    print(q("""
        SELECT statement, code, description, value / 1e6 AS valor_mi
        FROM accounts WHERE cnpj = ? AND dt_refer = (SELECT MAX(dt_refer) FROM accounts WHERE cnpj = ?)
          AND ordem = 'ULTIMO' ORDER BY statement, code""", (WEG, WEG)))


def eps_examples():
    title("LPA por ticker com store.annual_eps (classe certa, units, LPA calculado)")
    # source: reported = informado pela empresa; computed = lucro / acoes (sem LPA informado)
    for t in ["VALE3", "USIM5", "TAEE11", "VIVT3"]:
        print(f"\n{t}:")
        print(store.annual_eps(con, t, date(2025, 6, 1)).tail(4).to_string(index=False))


def point_in_time():
    title("7. Point-in-time: o que se sabia da Petrobras em 08/03/2024 vs. 09/03/2024")
    # O DFP 2023 da Petrobras foi entregue em 08/03/2024: só aparece a partir do dia 09.
    for d in [date(2024, 3, 8), date(2024, 3, 9)]:
        acc = store.annual_accounts(con, PETROBRAS, d)
        lucro = acc[acc.code == "3.11"][["period_end", "value", "available_since"]].tail(3)
        print(f"\nas_of_date = {d}:")
        print(lucro.assign(value=lucro.value / 1e9).rename(columns={"value": "lucro_bi"}))


# ---------------------------------------------------------------- 6. dividendos


def dividends():
    title("8. Dividendos da PETR4 por ano (R$ por acao, valor da epoca)")
    print(q("""SELECT substr(ex_date, 1, 4) AS ano, COUNT(*) AS pagamentos, SUM(value) AS total
               FROM dividends WHERE ticker = 'PETR4' GROUP BY ano ORDER BY ano"""))
    print("\nRepare nos anos ausentes: a Petrobras suspendeu dividendos em 20152017.")

    title("Splits/grupamentos registrados (ex.: MGLU3 0.1 = grupamento 10:1)")
    print(q("SELECT * FROM splits WHERE ticker IN ('MGLU3', 'WEGE3', 'ITUB4') ORDER BY ticker, date"))


def main():
    if MOSTRAR_COLUNAS:
        show_columns()
    if MINHA_CONSULTA.strip():
        run_my_query(MINHA_CONSULTA)
    if RODAR_EXEMPLOS:
        overview()
        selic()
        universe()
        companies()
        filings()
        accounts()
        eps_examples()
        point_in_time()
        dividends()


if __name__ == "__main__":
    main()
