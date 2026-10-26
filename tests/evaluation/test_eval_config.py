"""Testes do config da avaliação: pasta por combinação de modelos e clientes com os modelos certos."""

import pytest

from evaluation import config as eval_config, runner
from evaluation.experiments import e1_consistency as e1
from portfolio_agents.llm import LLMClient

ALL_HAIKU = {a: {"model": "claude-haiku-5-5", "effort": "low"}
             for a in ("technical", "fundamental", "sentiment", "master")}


def test_model_tag_single_and_mixed():
    assert eval_config.model_tag(ALL_HAIKU) == "haiku-5-5-low"
    mixed = {**ALL_HAIKU, "master": {"model": "claude-sonnet-5-5", "effort": "medium"}}
    tag = eval_config.model_tag(mixed)
    assert tag.endswith("master-sonnet-5-5-medium") and tag.startswith("technical-haiku-5-5-low")
    assert eval_config.results_dir(mixed).name == tag


def test_make_clients_uses_eval_models_not_system_config():
    llm = {**ALL_HAIKU, "master": {"model": "claude-opus-5-5", "effort": "high"}}
    clients = runner.make_clients("rid", llm)
    assert clients["master"].model == "claude-opus-5-5" and clients["master"].effort == "high"
    assert clients["technical"].model == "claude-haiku-5-5"
    pool = runner.make_master_pool("rid", 3, llm)
    assert len(pool) == 3 and {c.model for c in pool} == {"claude-opus-5-5"}


def test_unknown_model_fails_fast():
    with pytest.raises(ValueError):
        LLMClient("master", model="anthropic-sonnet-4-5")


def test_cost_estimate_scales_with_model_price():
    haiku = e1.estimate_cost(10, 30, "master_only", ALL_HAIKU)
    sonnet_master = {**ALL_HAIKU, "master": {"model": "claude-sonnet-5-5", "effort": "low"}}
    assert e1.estimate_cost(10, 30, "master_only", sonnet_master) > 10 * haiku
