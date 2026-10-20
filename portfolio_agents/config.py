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

# ---------------------------------------------------------------------------
# Base de dados fundamentalista (ver docs/dataset.md)
# ---------------------------------------------------------------------------
DATASET_DIR = ROOT_DIR / "dataset"
DB_PATH = DATASET_DIR / "fundamentals.db"
DOWNLOAD_DIR = CACHE_DIR / "downloads"  # ZIPs temporários, apagados após o uso

CVM_BASE_URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC"
COTAHIST_URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{year}.ZIP"
BCB_SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{series}/dados"
SELIC_SERIES = 432  # meta Selic definida pelo Copom (% a.a.)

FCA_YEARS = range(2010, 2027)
DFP_YEARS = range(2010, 2027)
COTAHIST_YEARS = range(2009, 2026)  # liquidez de Y-1 define o universo de Y
SELIC_START_YEAR = 2000

# Universo investível: top N por volume financeiro no ano anterior
UNIVERSE_SIZE = 50
UNIVERSE_MIN_PRESENCE = 0.95  # fração dos pregões com negócio

# Contas da CVM guardadas na base (empresas não financeiras).
# Prefixo "^" = expressão regular sobre CD_CONTA.
CVM_ACCOUNTS = {
    "DRE": ["3.01", "3.02", "3.03", "3.05", "3.06", "3.07", "3.08", "3.09",
            "3.11", "3.11.01", "3.11.02", r"^3\.99(\.\d\d)*$"],
    "BPA": ["1", "1.01", "1.01.01", "1.01.02", "1.02"],
    "BPP": ["2", "2.01", "2.01.04", "2.02", "2.02.01", "2.03"],
    "DFC_MI": [r"^6\.0[1-5](\.\d\d)?$"],  # capex e dividendos pagos não têm código fixo
    "DVA": ["7.04.01"],
}
# Contas que a CVM marca com escala "MIL" mas já estão em R$ por ação.
CVM_PER_SHARE_PREFIX = "3.99"

FINANCIAL_SECTORS = {
    "Bancos",
    "Intermediação Financeira",
    "Seguradoras e Corretoras",
    "Arrendamento Mercantil",
    "Emp. Adm. Part. - Bancos",
    "Emp. Adm. Part. - Intermediação Financeira",
    "Emp. Adm. Part. - Seguradoras e Corretoras",
}
