"""Cenários de avaliação: (ticker, data de decisão) com o gabarito dos analistas.

Um cenário por (ticker, mês) da base de consenso (dataset/analyst_consensus.db):
  - só meses **fechados** (final = 1): o consenso do mês já não muda;
  - data de decisão = último dia útil (seg-sex) do mês; o sistema roda em backtest nessa
    data, vendo só o que era público antes dela (point-in-time);
  - gabarito = label_from_mean(média das contagens do mês) — evaluation/labels.py.
sample() sorteia um subconjunto reproduzível (seed), estratificado pelo gabarito para
não ficar só com "buy" (os analistas recomendam compra na maioria das vezes).
"""

import random
import sqlite3
from calendar import monthrange
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from evaluation import labels
from portfolio_agents.data import analyst_consensus

COUNT_COLUMNS = tuple(labels.COUNT_WEIGHTS)


@dataclass(frozen=True)
class Scenario:
    id: str                 # TICKER_AAAA-MM
    ticker: str
    month: str              # AAAA-MM do consenso
    as_of_date: date        # data da decisão (último dia útil do mês)
    label: str              # gabarito: buy | hold | sell
    analyst_mean: float     # 1 = compra forte ... 5 = venda forte
    analyst_score: float    # -1 ... +1
    n_analysts: int

    def to_dict(self) -> dict:
        return {**asdict(self), "as_of_date": self.as_of_date.isoformat()}


def decision_date(month: str) -> date:
    """Último dia útil (segunda a sexta) do mês AAAA-MM."""
    year, m = map(int, month.split("-"))
    d = date(year, m, monthrange(year, m)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def from_row(row: dict) -> Scenario:
    mean = labels.recommendation_mean(row)
    return Scenario(id=f"{row['ticker']}_{row['month']}", ticker=row["ticker"], month=row["month"],
                    as_of_date=decision_date(row["month"]), label=labels.label_from_mean(mean),
                    analyst_mean=round(mean, 4), analyst_score=round(labels.analyst_score(mean), 4),
                    n_analysts=int(row["n_analysts"]))


def build(con: sqlite3.Connection | None = None, tickers: list[str] | None = None,
          months: list[str] | None = None) -> list[Scenario]:
    """Todos os cenários dos meses fechados (filtráveis por ticker e mês), em ordem estável."""
    con = con or analyst_consensus.connect()
    sql = (f"SELECT ticker, month, {', '.join(COUNT_COLUMNS)}, n_analysts "
           "FROM consensus_monthly WHERE final = 1 AND n_analysts > 0")
    cols = ["ticker", "month", *COUNT_COLUMNS, "n_analysts"]
    rows = [dict(zip(cols, r)) for r in con.execute(sql + " ORDER BY ticker, month")]
    rows = [r for r in rows if (not tickers or r["ticker"] in tickers)
            and (not months or r["month"] in months)]
    return [from_row(r) for r in rows]


def for_dates(dates: list[date], con: sqlite3.Connection | None = None,
              tickers: list[str] | None = None) -> list[Scenario]:
    """Cenários em datas escolhidas (ex.: uma semana): gabarito = consenso do mês da data.

    Só datas de meses fechados; id = TICKER_AAAA-MM-DD. Fins de semana são ignorados.
    """
    out = []
    for d in dates:
        if d.weekday() >= 5:
            continue
        month = f"{d.year:04d}-{d.month:02d}"
        for s in build(con, tickers=tickers, months=[month]):
            out.append(Scenario(**{**s.__dict__, "id": f"{s.ticker}_{d.isoformat()}",
                                   "as_of_date": d}))
    return out


def sample_tickers(scenarios: list[Scenario], n: int, seed: int = 0) -> list[str]:
    """n tickers sorteados com seed, equilibrando o gabarito (um cenário por ticker conta)."""
    one_per_ticker = {}
    for s in scenarios:
        one_per_ticker.setdefault(s.ticker, s)
    return sorted(s.ticker for s in sample(list(one_per_ticker.values()), n, seed))


def sample(scenarios: list[Scenario], n: int, seed: int = 0) -> list[Scenario]:
    """n cenários sorteados com seed, alternando entre os gabaritos (estratificado).

    Pega um de cada classe por vez enquanto houver; classes raras entram todas antes de
    a classe majoritária completar o resto.
    """
    rng = random.Random(seed)
    by_label = defaultdict(list)
    for s in scenarios:
        by_label[s.label].append(s)
    for group in by_label.values():
        rng.shuffle(group)
    picked, order = [], sorted(by_label)
    while len(picked) < min(n, len(scenarios)):
        for lab in order:
            if by_label[lab] and len(picked) < n:
                picked.append(by_label[lab].pop())
    return sorted(picked, key=lambda s: s.id)
