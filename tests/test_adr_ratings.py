"""Testes do atualizador de ratings dos ADRs (scripts/update_adr_ratings.py), sem rede."""

import importlib.util
from pathlib import Path

import pandas as pd

_spec = importlib.util.spec_from_file_location(
    "update_adr_ratings", Path(__file__).resolve().parent.parent / "scripts" / "update_adr_ratings.py")
adr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(adr)


def _frame():
    idx = pd.to_datetime(["2026-10-01 10:00", "2026-11-03 09:30"])
    return pd.DataFrame({"Firm": ["JP Morgan", "UBS"], "ToGrade": ["Overweight", "Neutral"],
                         "FromGrade": ["Neutral", "Buy"], "Action": ["up", "down"]}, index=idx)


def test_rows_from_frame():
    rows = adr.rows_from_frame("VALE3", "VALE", _frame())
    assert rows[0] == {"ticker": "VALE3", "adr": "VALE", "date": "2026-10-01T10:00:00",
                       "firm": "JP Morgan", "to": "Overweight", "from": "Neutral", "action": "up"}
    assert adr.rows_from_frame("VALE3", "VALE", pd.DataFrame()) == []
    assert adr.rows_from_frame("VALE3", "VALE", None) == []


def test_insert_only_new_events(tmp_path):
    con = adr.connect(tmp_path / "r.db")
    rows = adr.rows_from_frame("VALE3", "VALE", _frame())
    assert adr.insert(con, rows, "2026-11-26") == 2
    assert adr.insert(con, rows, "2026-11-27") == 0          # rodar de novo não duplica
    changed = [{**rows[0], "to": "Underweight"}]               # Yahoo mudou um evento antigo
    assert adr.insert(con, changed, "2026-11-28") == 0         # o gravado é mantido
    assert con.execute("SELECT to_grade FROM ratings WHERE firm='JP Morgan'").fetchone() == ("Overweight",)
