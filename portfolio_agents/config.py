"""Configuração central do projeto. Toda constante ajustável fica aqui."""

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / "cache"
LOG_DIR = ROOT_DIR / "logs"

# LLM — ID fixo (nunca alias). Haiku 5.5 não aceita temperatura customizada;
# o controle de variabilidade/custo é o effort. Um modelo por agente: para trocar
# (ex.: gestor com claude-opus-5-5), mude aqui e confira MODEL_PRICES.
AGENT_LLM = {
    "technical": {"model": "claude-haiku-5-5", "effort": "low"},
    "fundamental": {"model": "claude-haiku-5-5", "effort": "low"},
}
LLM_MAX_TOKENS = 8000  # inclui tokens de raciocínio
# US$ por milhão de tokens (entrada, saída), usado no log de custo.
MODEL_PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),   # prompts até 100K tokens
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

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

# ---------------------------------------------------------------------------
# Preço de decisão (ver data/quotes.py)
# ---------------------------------------------------------------------------
# backtest: abertura do dia da decisão (1º preço observável no pregão);
# live: cotação do momento (Yahoo, ~15 min de atraso na B3).
PRICE_MODE = "backtest"

# ---------------------------------------------------------------------------
# Checklist de Graham por perfil de investidor (ver graham.py e docs/fundamental_agent.md)
# ---------------------------------------------------------------------------
# conservador = investidor DEFENSIVO do livro (cap. 14), com P/L adaptado à Selic.
# arrojado    = critérios de balanço/histórico do investidor EMPREENDEDOR (cap. 15:
#               liquidez 1,5; dívida <= 110% do capital de giro; lucro em 5 anos;
#               algum dividendo atual; lucro maior que 5 anos antes) + valuation
#               mais tolerante (adaptação do projeto).
# moderado    = meio-termo entre os dois (adaptação do projeto).
# Limites de preço: P/L <= pe_multiplier / Selic; P/L x P/VP <= pb_combined / Selic.
GRAHAM_PROFILES = {
    "conservador": {
        "current_ratio_min": 2.0,   # ativo circulante / passivo circulante
        "debt_to_wc_max": 1.0,      # dívida LP / capital de giro
        "earnings_years": 10,       # anos seguidos com lucro
        "dividend_years": 10,       # anos seguidos com dividendos
        "growth_years": 10,         # janela do crescimento do LPA
        "growth_avg_years": 3,      # anos na média do início e do fim da janela
        "growth_min": 1 / 3,        # crescimento mínimo do LPA na janela
        "pe_avg_years": 3,          # anos na média do LPA do P/L
        "pe_multiplier": 1.0,       # P/L <= 1,0 / Selic
        "pb_max": 1.5,
        "pb_combined": 1.5,         # P/L x P/VP <= 1,5 / Selic (original: 22,5 = 1,5 x 15)
    },
    "moderado": {
        "current_ratio_min": 1.75,
        "debt_to_wc_max": 1.05,
        "earnings_years": 7,
        "dividend_years": 5,
        "growth_years": 7,
        "growth_avg_years": 2,
        "growth_min": 0.2,
        "pe_avg_years": 3,
        "pe_multiplier": 1.25,
        "pb_max": 2.0,
        "pb_combined": 2.5,
    },
    "arrojado": {
        "current_ratio_min": 1.5,
        "debt_to_wc_max": 1.1,
        "earnings_years": 5,
        "dividend_years": 1,        # "algum dividendo atual": pagou no último ano
        "growth_years": 6,          # LPA do último ano vs. 5 anos antes
        "growth_avg_years": 1,
        "growth_min": 0.0,          # basta ter crescido
        "pe_avg_years": 3,
        "pe_multiplier": 1.5,
        "pb_max": 2.5,
        "pb_combined": 3.75,
    },
}
DEFAULT_RISK_PROFILE = "conservador"

# Perfil do usuário (apetite ao risco e objetivo); ver portfolio_agents/user_profile.py
USER_PROFILE_PATH = ROOT_DIR / "user_profile.json"
RISK_PROFILES = tuple(GRAHAM_PROFILES)
INVESTMENT_OBJECTIVES = ("renda", "crescimento", "equilibrado")

FINANCIAL_SECTORS = {
    "Bancos",
    "Intermediação Financeira",
    "Seguradoras e Corretoras",
    "Arrendamento Mercantil",
    "Emp. Adm. Part. - Bancos",
    "Emp. Adm. Part. - Intermediação Financeira",
    "Emp. Adm. Part. - Seguradoras e Corretoras",
}
