"""Testes do contrato de saída dos agentes (AgentOutput): validação de signal e confidence."""

import pytest

from portfolio_agents.contract import AgentOutput, Evidence


def make_output(**overrides):
    base = dict(
        ticker="PETR4",
        as_of_date="2024-06-03",
        signal="buy",
        confidence=0.7,
        rationale="Tendência de alta.",
        evidence=[{"source": "rsi_14", "date": "2024-05-31", "content": "RSI=58"}],
    )
    return AgentOutput(**{**base, **overrides})


def test_valid_output_converts_evidence():
    out = make_output()
    assert isinstance(out.evidence[0], Evidence)
    assert out.to_dict()["evidence"][0]["source"] == "rsi_14"


def test_details_is_optional_and_not_in_llm_schema():
    from portfolio_agents.contract import AGENT_OUTPUT_SCHEMA
    assert make_output().details == {}
    assert make_output(details={"news": []}).to_dict()["details"] == {"news": []}
    assert "details" not in AGENT_OUTPUT_SCHEMA["properties"]


def test_master_decision_derives_action_and_validates_horizon():
    from portfolio_agents.contract import MASTER_OUTPUT_SCHEMA, MasterDecision
    base = dict(ticker="PETR4", as_of_date="2024-06-03", confidence=0.6, rationale="r",
                horizon="medio", key_risks=["x"], divergences=[], profile_fit="ok")
    assert MasterDecision(signal="buy", **base).action == "comprar"
    assert MasterDecision(signal="hold", **base).action == "manter"
    assert MasterDecision(signal="sell", **base).action == "vender"
    with pytest.raises(ValueError):
        MasterDecision(signal="buy", **{**base, "horizon": "eterno"})
    assert {"horizon", "key_risks", "profile_fit"} <= set(MASTER_OUTPUT_SCHEMA["required"])
    assert "action" not in MASTER_OUTPUT_SCHEMA["properties"]   # derivado pelo código


@pytest.mark.parametrize("signal", ["strong_buy", "BUY", ""])
def test_invalid_signal(signal):
    with pytest.raises(ValueError):
        make_output(signal=signal)


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_invalid_confidence(confidence):
    with pytest.raises(ValueError):
        make_output(confidence=confidence)
