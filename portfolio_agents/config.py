"""Configuração central do projeto. Toda constante ajustável fica aqui."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / "cache"
LOG_DIR = ROOT_DIR / "logs"

# LLM — ID fixo (nunca alias). Haiku 5.5 não aceita temperatura customizada;
# o controle de variabilidade/custo é o effort.
LLM_MODEL = "claude-haiku-5-5"
LLM_EFFORT = "low"
LLM_MAX_TOKENS = 8000  # inclui tokens de raciocínio
# US$ por milhão de tokens (prompts até 100K tokens), usado no log de custo.
LLM_PRICE_INPUT_PER_MTOK = 0.10
LLM_PRICE_OUTPUT_PER_MTOK = 0.50

# Dados de mercado
PRICE_PROVIDER = "yfinance"
B3_SUFFIX = ".SA"
BENCHMARK_TICKER = "^BVSP"
DEFAULT_LOOKBACK_DAYS = 365
TICKERS = ["PETR4", "VALE3", "ITUB4", "BBDC4", "WEGE3"]
