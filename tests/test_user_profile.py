"""Testes do perfil do usuário (user_profile.py) e de como ele entra na mensagem do agente."""

import json
from datetime import date

import pytest

from portfolio_agents import user_profile
from portfolio_agents.agents.base import build_user_message


def test_load_from_file_ignores_help_keys(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps({"_help": "x", "risk_profile": "moderado", "objective": "renda"}),
                    encoding="utf-8")
    p = user_profile.load(path)
    assert (p.risk_profile, p.objective) == ("moderado", "renda")


def test_missing_file_uses_default(tmp_path):
    p = user_profile.load(tmp_path / "nao_existe.json")
    assert (p.risk_profile, p.objective) == ("conservador", "equilibrado")


@pytest.mark.parametrize("kwargs", [{"risk_profile": "kamikaze"}, {"objective": "ficar rico"}])
def test_invalid_values(kwargs):
    with pytest.raises(ValueError):
        user_profile.UserProfile(**kwargs)


def test_profile_goes_into_first_message():
    p = user_profile.UserProfile(risk_profile="arrojado", objective="crescimento", notes="Horizonte longo")
    msg = build_user_message("WEGE3", date(2024, 6, 3), "Seja breve", p.as_prompt_lines())
    assert msg.startswith("Ticker: WEGE3\nAnalysis date: 2024-06-03\nInvestor risk profile: aggressive")
    assert "Investor objective: growth" in msg
    assert "Investor notes: Horizonte longo" in msg
    assert msg.endswith("Request:\nSeja breve")


def test_project_profile_file_is_valid():
    user_profile.load()  # o user_profile.json versionado precisa ser válido
