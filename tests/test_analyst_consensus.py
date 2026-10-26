"""Testes do consenso de analistas: leitura do Yahoo e regras de "novo vs. já gravado"."""

from datetime import date

import pandas as pd

from portfolio_agents.data import analyst_consensus as consensus
from portfolio_agents.data.sources import yahoo_consensus as yc

OCT = date(2026, 10, 26)


def yahoo_trend(rows):
    return pd.DataFrame(rows, columns=["period", "strongBuy", "buy", "hold", "sell", "strongSell"])


def test_month_offset_crosses_year():
    assert yc.month_offset(OCT, 0) == "2026-10"
    assert yc.month_offset(date(2026, 1, 5), 1) == "2025-12"
    assert yc.month_offset(date(2026, 2, 5), 3) == "2025-11"


def test_parse_trend_maps_periods_to_months():
    df = yc.parse_trend(yahoo_trend([["0m", 4, 8, 1, 0, 0], ["-1m", 4, 8, 1, 0, 0],
                                     ["-3m", 0, 0, 0, 0, 0]]), "PETR4", OCT)
    assert list(df["month"]) == ["2026-10", "2026-09"]   # mês sem analistas é descartado
    assert df.loc[0, "n_analysts"] == 13 and df.loc[0, "strong_buy"] == 4


def test_parse_trend_empty():
    assert yc.parse_trend(None, "X", OCT).empty
    assert yc.parse_trend(pd.DataFrame(), "X", OCT).empty


def test_parse_info():
    info = {"recommendationKey": "buy", "recommendationMean": 1.9, "numberOfAnalystOpinions": 16,
            "targetMeanPrice": 57.2, "currentPrice": 42.7}
    row = yc.parse_info(info, "WEGE3", OCT)
    assert row["recommendation_key"] == "buy" and row["n_analysts"] == 16
    assert row["collected_on"] == "2026-10-26" and row["target_high"] is None
    assert yc.parse_info({"recommendationKey": "none"}, "X", OCT) is None
    assert yc.parse_info(None, "X", OCT) is None


def monthly(month, buy, ticker="PETR4"):
    return pd.DataFrame([{"ticker": ticker, "month": month, "strong_buy": 1, "buy": buy,
                          "hold": 1, "sell": 0, "strong_sell": 0, "n_analysts": buy + 2}])


def stored(con, month, ticker="PETR4"):
    return con.execute("SELECT buy, final, first_seen, last_seen FROM consensus_monthly "
                       "WHERE ticker=? AND month=?", (ticker, month)).fetchone()


def test_new_rows_and_final_flag(tmp_path):
    con = consensus.connect(tmp_path / "c.db")
    rows = pd.concat([monthly("2026-10", 5), monthly("2026-09", 4)])
    assert consensus.merge_monthly(con, rows, OCT)["new"] == 2
    assert stored(con, "2026-10")[1] == 0          # mês atual: ainda aberto
    assert stored(con, "2026-09")[1] == 1          # mês passado: fechado


def test_rerun_same_data_adds_nothing(tmp_path):
    con = consensus.connect(tmp_path / "c.db")
    consensus.merge_monthly(con, monthly("2026-10", 5), OCT)
    stats = consensus.merge_monthly(con, monthly("2026-10", 5), OCT)
    assert stats == {"new": 0, "updated": 0, "finalized": 0, "unchanged": 1, "conflict": 0}


def test_open_month_is_updated_then_finalized(tmp_path):
    con = consensus.connect(tmp_path / "c.db")
    consensus.merge_monthly(con, monthly("2026-10", 5), OCT)
    assert consensus.merge_monthly(con, monthly("2026-10", 6), date(2026, 10, 30))["updated"] == 1
    assert stored(con, "2026-10")[:2] == (6, 0)
    # em novembro, outubro aparece como "-1m": grava o valor final e fecha
    assert consensus.merge_monthly(con, monthly("2026-10", 7), date(2026, 11, 3))["finalized"] == 1
    buy, final, first_seen, last_seen = stored(con, "2026-10")
    assert (buy, final, first_seen, last_seen) == (7, 1, "2026-10-26", "2026-11-03")


def test_closed_month_never_changes(tmp_path):
    con = consensus.connect(tmp_path / "c.db")
    consensus.merge_monthly(con, monthly("2026-09", 4), OCT)
    stats = consensus.merge_monthly(con, monthly("2026-09", 9), date(2026, 11, 3))
    assert stats["conflict"] == 1 and stored(con, "2026-09")[0] == 4


def test_snapshots_one_per_ticker_per_day(tmp_path):
    con = consensus.connect(tmp_path / "c.db")
    snap = {"ticker": "PETR4", "collected_on": "2026-10-26", "recommendation_key": "buy",
            "recommendation_mean": 1.5, "n_analysts": 12}
    assert consensus.add_snapshots(con, [snap]) == {"new": 1, "existing": 0}
    assert consensus.add_snapshots(con, [{**snap, "recommendation_mean": 9}]) == {"new": 0, "existing": 1}
    assert consensus.add_snapshots(con, [{**snap, "collected_on": "2026-10-27"}])["new"] == 1
    s = consensus.summary(con)
    assert s["snapshots"]["rows"] == 2 and s["snapshots"]["days"] == 2
