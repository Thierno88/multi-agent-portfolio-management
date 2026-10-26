"""Configuração da avaliação: modelos dos agentes nos experimentos e onde gravar.

Independente de portfolio_agents/config.py (AGENT_LLM), que é o que o main.py usa:
trocar aqui muda só os experimentos. Cada combinação de modelos grava numa pasta
própria (model_tag), para que rodadas com modelos diferentes nunca se misturem:

  evaluation/results/<model_tag>/frozen/             pareceres congelados (dependem dos modelos)
  evaluation/results/<model_tag>/<experimento>/      execuções brutas (JSONL; fora do Git)
  evaluation/reports/<model_tag>/<experimento>/      relatórios (versionados)

IDs válidos: os de portfolio_agents.config.MODEL_PRICES (claude-haiku-5-5,
claude-sonnet-5-5, claude-opus-5-5).
"""

from pathlib import Path

EVAL_LLM = {
    "technical": {"model": "claude-haiku-5-5", "effort": "low"},
    "fundamental": {"model": "claude-haiku-5-5", "effort": "low"},
    "sentiment": {"model": "claude-haiku-5-5", "effort": "low"},
    "master": {"model": "claude-haiku-5-5", "effort": "low"},
}

EVAL_DIR = Path(__file__).resolve().parent
RESULTS_ROOT = EVAL_DIR / "results"
REPORTS_ROOT = EVAL_DIR / "reports"


def _short(spec: dict) -> str:
    """{"model": "claude-haiku-5-5", "effort": "low"} -> "haiku-5-5-low"."""
    return f"{spec['model'].removeprefix('claude-')}-{spec['effort']}"


def model_tag(llm: dict | None = None) -> str:
    """Nome da pasta da combinação de modelos.

    Todos iguais -> "haiku-5-5-low"; senão um pedaço por agente, ex.:
    "technical-haiku-5-5-low_fundamental-haiku-5-5-low_sentiment-haiku-5-5-low_master-sonnet-5-5-low".
    """
    llm = llm or EVAL_LLM
    parts = {agent: _short(spec) for agent, spec in llm.items()}
    if len(set(parts.values())) == 1:
        return next(iter(parts.values()))
    return "_".join(f"{agent}-{p}" for agent, p in parts.items())


def results_dir(llm: dict | None = None) -> Path:
    return RESULTS_ROOT / model_tag(llm)


def reports_dir(llm: dict | None = None) -> Path:
    return REPORTS_ROOT / model_tag(llm)
