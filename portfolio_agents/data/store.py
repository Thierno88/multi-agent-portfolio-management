"""Consultas point-in-time à base fundamentalista.

Toda leitura feita pelos agentes passa por aqui e recebe `as_of_date`:
só retorna o que já era público ANTES dessa data.

Regra dos balanços: um exercício fica visível a partir do dia seguinte à
PRIMEIRA entrega à CVM (menor DT_RECEB). Os valores são os da versão mais
recente disponível nos arquivos abertos — a CVM não publica os valores das
versões anteriores (limitação documentada em docs/dataset.md).
"""

import sqlite3
from datetime import date

import pandas as pd

from portfolio_agents.data import db, eps


def _iso(d: date) -> str:
    return d.isoformat()


def selic_at(con: sqlite3.Connection, as_of_date: date) -> float | None:
    """Meta Selic (fração a.a.) vigente no último dia antes de `as_of_date`."""
    row = con.execute(
        "SELECT rate FROM selic WHERE date < ? ORDER BY date DESC LIMIT 1", (_iso(as_of_date),)
    ).fetchone()
    return row[0] if row else None


def selic_history(con: sqlite3.Connection, as_of_date: date, years: int = 10) -> pd.DataFrame:
    start = date(as_of_date.year - years, as_of_date.month, min(as_of_date.day, 28))
    return db.read(
        con, "SELECT date, rate FROM selic WHERE date >= ? AND date < ? ORDER BY date",
        (_iso(start), _iso(as_of_date)),
    )


def universe_at(con: sqlite3.Connection, as_of_date: date) -> list[str]:
    """Tickers do universo investível vigente no ano de `as_of_date` (ordenados por rank)."""
    rows = con.execute(
        "SELECT ticker FROM universe WHERE year = ? ORDER BY rank", (as_of_date.year,)
    ).fetchall()
    return [r[0] for r in rows]


def eligible_universe(con: sqlite3.Connection, as_of_date: date) -> list[str]:
    """Universo do ano filtrado: só tickers com empresa mapeada e balanço visível.

    Os demais são descartados (decisão do projeto: não tratar todos os casos).
    O preço é checado depois, por ticker, em data/quotes.py.
    """
    rows = con.execute(
        """SELECT u.ticker FROM universe u
           JOIN tickers t ON t.ticker = u.ticker
           WHERE u.year = ? AND EXISTS (
               SELECT 1 FROM filings f WHERE f.cnpj = t.cnpj AND f.doc_type = 'DFP'
               AND f.dt_receb < ?)
           GROUP BY u.ticker ORDER BY MIN(u.rank)""",
        (as_of_date.year, _iso(as_of_date)),
    ).fetchall()
    return [r[0] for r in rows]


def company_of(con: sqlite3.Connection, ticker: str) -> dict | None:
    """Empresa (CNPJ, nome, setor, is_financial) de um ticker."""
    row = con.execute(
        """SELECT c.cnpj, c.name, c.sector, c.is_financial
           FROM tickers t JOIN companies c ON c.cnpj = t.cnpj
           WHERE t.ticker = ? ORDER BY t.last_ref_year DESC LIMIT 1""",
        (ticker,),
    ).fetchone()
    if row is None:
        return None
    return dict(zip(["cnpj", "name", "sector", "is_financial"], row))


def visible_annual_filings(con: sqlite3.Connection, cnpj: str, as_of_date: date) -> pd.DataFrame:
    """Exercícios (DFP) já entregues antes de `as_of_date`, com a data da 1ª entrega."""
    return db.read(
        con,
        """SELECT dt_refer, MIN(dt_receb) AS first_receb, MAX(versao) AS last_version
           FROM filings WHERE cnpj = ? AND doc_type = 'DFP'
           GROUP BY dt_refer HAVING MIN(dt_receb) < ? ORDER BY dt_refer""",
        (cnpj, _iso(as_of_date)),
    )


def annual_accounts(con: sqlite3.Connection, cnpj: str, as_of_date: date) -> pd.DataFrame:
    """Contas anuais visíveis em `as_of_date`, uma linha por (exercício, demonstrativo, conta).

    Usa o valor do próprio DFP do exercício (ordem ULTIMO). Para exercícios sem
    DFP próprio na base (ex.: 2009), usa o comparativo (PENULTIMO) do DFP
    seguinte, se esse já estava visível.
    """
    visible = visible_annual_filings(con, cnpj, as_of_date)
    if visible.empty:
        return pd.DataFrame(columns=["period_end", "statement", "code", "description", "value",
                                     "dt_refer", "available_since"])
    acc = db.read(
        con,
        f"""SELECT dt_refer, ordem, period_end, statement, code, description, value
            FROM accounts WHERE cnpj = ? AND doc_type = 'DFP'
            AND dt_refer IN ({','.join('?' * len(visible))})""",
        (cnpj, *visible["dt_refer"]),
    )
    acc = acc.merge(visible[["dt_refer", "first_receb"]], on="dt_refer")
    acc = acc.rename(columns={"first_receb": "available_since"})
    # Preferir ULTIMO; PENULTIMO só preenche exercícios sem DFP próprio.
    acc["priority"] = (acc["ordem"] != "ULTIMO").astype(int)
    acc = acc.sort_values(["priority", "dt_refer"])
    acc = acc.drop_duplicates(["period_end", "statement", "code"], keep="first")
    cols = ["period_end", "statement", "code", "description", "value", "dt_refer", "available_since"]
    return acc[cols].sort_values(["period_end", "statement", "code"], ignore_index=True)


def annual_shares(con: sqlite3.Connection, cnpj: str, as_of_date: date) -> pd.DataFrame:
    visible = visible_annual_filings(con, cnpj, as_of_date)
    if visible.empty:
        return pd.DataFrame()
    return db.read(
        con,
        f"""SELECT * FROM shares WHERE cnpj = ? AND doc_type = 'DFP'
            AND dt_refer IN ({','.join('?' * len(visible))}) ORDER BY dt_refer""",
        (cnpj, *visible["dt_refer"]),
    )


def unit_composition(con: sqlite3.Connection, ticker: str) -> dict[str, int] | None:
    """Composição de uma unit (ex.: {'ON': 1, 'PN': 2}); None se não for unit ou não houver."""
    if eps.ticker_class(ticker) != "UNIT":
        return None
    row = con.execute("SELECT unit_composition FROM tickers WHERE ticker = ? "
                      "AND unit_composition IS NOT NULL LIMIT 1", (ticker,)).fetchone()
    return eps.parse_unit_composition(row[0] if row else None)


def annual_eps(con: sqlite3.Connection, ticker: str, as_of_date: date) -> pd.DataFrame:
    """LPA básico anual da classe do ticker, visível em `as_of_date`.

    Colunas: period_end, eps, source, available_since.
      source = 'reported' -> LPA informado pela empresa (classe pela descrição);
      source = 'computed' -> lucro dos controladores ÷ ações em circulação, para
                             exercícios sem LPA informado (só há ações a partir de 2020).
    Units somam o LPA das classes que as compõem (composição do FCA).
    """
    columns = ["period_end", "eps", "source", "available_since"]
    company = company_of(con, ticker)
    if company is None:
        return pd.DataFrame(columns=columns)
    acc = annual_accounts(con, company["cnpj"], as_of_date)
    dre = acc[acc["statement"] == "DRE"]
    unit = unit_composition(con, ticker)

    reported = eps.eps_for_class(eps.eps_by_class(dre), eps.ticker_class(ticker), unit)
    out = pd.DataFrame({"period_end": reported.index, "eps": reported.values, "source": "reported"})

    # Exercícios sem LPA informado: calcula com as ações em circulação (escala verificada).
    sh = annual_shares(con, company["cnpj"], as_of_date)
    if not sh.empty and unit is None:
        sh = sh[sh["scale_check"].isin(eps.VERIFIED_SCALES)]
        income = eps.net_income(dre)
        outstanding = (sh["total_shares"] - sh["total_treasury"].fillna(0)).set_axis(sh["dt_refer"])
        outstanding = outstanding[outstanding > 0]
        missing = [p for p in income.index if p in outstanding.index and p not in set(out["period_end"])]
        computed = pd.DataFrame({
            "period_end": missing,
            "eps": [income[p] / outstanding[p] for p in missing],
            "source": "computed",
        })
        out = pd.concat([out, computed], ignore_index=True)

    available = acc.drop_duplicates("period_end").set_index("period_end")["available_since"]
    out["available_since"] = out["period_end"].map(available)
    return out.sort_values("period_end", ignore_index=True)[columns]


def dividends(con: sqlite3.Connection, ticker: str, as_of_date: date) -> pd.DataFrame:
    """Dividendos com data ex anterior a `as_of_date` (R$ por ação, valor da época)."""
    return db.read(
        con, "SELECT ex_date, value FROM dividends WHERE ticker = ? AND ex_date < ? ORDER BY ex_date",
        (ticker, _iso(as_of_date)),
    )


def splits(con: sqlite3.Connection, ticker: str, as_of_date: date) -> pd.DataFrame:
    return db.read(
        con, "SELECT date, ratio FROM splits WHERE ticker = ? AND date < ? ORDER BY date",
        (ticker, _iso(as_of_date)),
    )
