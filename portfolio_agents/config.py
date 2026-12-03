"""Configuração central do projeto. Toda constante ajustável fica aqui."""

from datetime import time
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
    "sentiment": {"model": "claude-haiku-5-5", "effort": "low"},  # classificação + decisão
    #"sentiment": {"model": "claude-sonnet-5-5", "effort": "low"},  # classificação + decisão
    "master": {"model": "claude-haiku-5-5", "effort": "low"},  # decisão final (ver agents/master.py)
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
# Consenso de analistas (Yahoo): base separada, cresce a cada coleta
# (scripts/update_consensus.py); a base fundamentalista continua congelada.
CONSENSUS_DB_PATH = DATASET_DIR / "analyst_consensus.db"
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
# Modo de execução: um só para o time inteiro (preço de decisão e notícias)
# ---------------------------------------------------------------------------
# live:     decisão agora, no meio do pregão (as_of_date = hoje);
# backtest: decisão na abertura do pregão de as_of_date (avaliação retroativa).
RUN_MODE = "live"


def set_run_mode(mode: str) -> None:
    """Troca o modo do time inteiro em tempo de execução (ex.: a avaliação força backtest).

    PRICE_MODE e NEWS_MODE são cópias de RUN_MODE feitas na importação; esta função
    mantém os três iguais.
    """
    if mode not in ("live", "backtest"):
        raise ValueError(f"modo inválido: {mode!r}")
    global RUN_MODE, PRICE_MODE, NEWS_MODE
    RUN_MODE = PRICE_MODE = NEWS_MODE = mode


# Preço de decisão (ver data/quotes.py)
# backtest: abertura do dia da decisão (1º preço observável no pregão);
# live: cotação do momento (Yahoo, ~15 min de atraso na B3).
PRICE_MODE = RUN_MODE
TIMEZONE = "America/Sao_Paulo"  # horário da B3; datas de notícias são convertidas para ele

# ---------------------------------------------------------------------------
# Notícias e agente de sentimento (ver data/news.py e docs/sentiment_agent.md)
# ---------------------------------------------------------------------------
# live: notícias até o momento da execução (uso diário: o usuário roda no meio do dia);
# backtest: notícias até a abertura do pregão de as_of_date, o mesmo instante do preço de
# decisão em backtest (abertura; data/quotes.py) — o agente vê a madrugada e a manhã.
NEWS_MODE = RUN_MODE
NEWS_BACKTEST_CUTOFF = time(10, 0)   # abertura da B3 (horário de Brasília)
# Peso de cada dia, pela distância ao dia do corte (0 = hoje, desde 00:00). Hoje pesa mais:
# a notícia nova tem mais chance de ainda não estar no preço. A janela de busca é esta:
# hoje + os 3 dias corridos anteriores (na segunda-feira cobre sexta, sábado e domingo).
NEWS_DAY_WEIGHTS = {0: 1.0, 1: 0.5, 2: 0.3, 3: 0.2}
NEWS_PREVIOUS_DAYS = max(NEWS_DAY_WEIGHTS)
NEWS_RSS_URL = "https://news.google.com/rss/search"
NEWS_QUERY_WINDOW_DAYS = 1   # o RSS devolve no máx. 100 itens: uma busca por dia
NEWS_MAX_HEADLINES = 150     # mais recentes enviadas ao classificador (limita custo)
NEWS_ALIASES_PATH = DATASET_DIR / "news_aliases.csv"
# Veículos aceitos (domínio do campo <source>). Ficam de fora páginas automáticas
# de cotação (Investing.com, ADVFN, Investidor10) e veículos sem foco em economia
# (o G1 traz muito noticiário local: "Vale do Paraíba" para VALE3).
NEWS_SOURCES = {
    "infomoney.com.br", "moneytimes.com.br", "valor.globo.com", "valorinveste.globo.com",
    "exame.com", "seudinheiro.com", "einvestidor.estadao.com.br", "estadao.com.br",
    "economia.uol.com.br", "cnnbrasil.com.br", "folha.uol.com.br", "oglobo.globo.com",
    "bloomberglinea.com.br", "braziljournal.com", "neofeed.com.br",
    "investnews.com.br", "suno.com.br", "forbes.com.br", "veja.abril.com.br",
    "poder360.com.br", "agenciabrasil.ebc.com.br", "borainvestir.b3.com.br",
}

# Agregação dos rótulos do classificador (sentiment.py): peso = relevância x peso do dia
SENTIMENT_RELEVANCE_WEIGHTS = {"company": 1.0, "market": 0.5, "irrelevant": 0.0}
# Rubrica do prompt (definida antes de ver resultados; calibrar com sentiment.rubric_signal)
SENTIMENT_MIN_NEWS = 2             # menos notícias relevantes na janela -> hold
SENTIMENT_BUY_MIN = 0.25           # saldo ponderado >= +0,25 -> buy
SENTIMENT_SELL_MAX = -0.25         # saldo ponderado <= -0,25 -> sell

# ---------------------------------------------------------------------------
# Agente master e orquestrador (ver consensus.py, team.py e docs/master_agent.md)
# ---------------------------------------------------------------------------
SPECIALISTS = ("technical", "fundamental", "sentiment")
# Horizonte de cada especialista, informado ao master (eles olham prazos diferentes).
SPECIALIST_HORIZON = {"technical": "~4 weeks", "fundamental": "6-12 months",
                      "sentiment": "days, up to ~2 weeks"}
# Peso de cada especialista no consenso, por perfil (definidos antes de ver resultados).
# Conservador confia mais nos fundamentos; arrojado, no momento (técnico + notícias).
MASTER_AGENT_WEIGHTS = {
    "conservador": {"technical": 0.25, "fundamental": 0.55, "sentiment": 0.20},
    "moderado": {"technical": 0.33, "fundamental": 0.40, "sentiment": 0.27},
    "arrojado": {"technical": 0.40, "fundamental": 0.25, "sentiment": 0.35},
}
# Ajuste multiplicativo pelo objetivo (os pesos são renormalizados depois).
MASTER_OBJECTIVE_ADJUST = {
    "renda": {"fundamental": 1.3},                       # dividendos vêm do fundamentalista
    "crescimento": {"technical": 1.15, "fundamental": 1.15},
    "equilibrado": {},
}
# Rubrica do master (prompt e consensus.rubric_signal)
MASTER_BUY_MIN = 0.30              # score ponderado >= +0,30 -> buy
MASTER_SELL_MAX = -0.30            # score ponderado <= -0,30 -> sell
MASTER_CONSERVATIVE_MIN_AGREEMENT = 2 / 3   # conservador: buy só com 2 de 3 concordando
MASTER_MISSING_MAX_CONFIDENCE = 0.6         # algum especialista ausente -> confiança limitada
TEAM_PARALLEL = True               # especialistas em paralelo (False: em sequência, p/ comparar)
RECOMMENDATIONS_DIR = ROOT_DIR / "outputs" / "recommendations"

# ---------------------------------------------------------------------------
# Checklist de Graham por perfil de investidor (ver graham.py e docs/fundamental_agent.md)
# ---------------------------------------------------------------------------
# conservador = investidor DEFENSIVO do livro (cap. 14), com P/L adaptado à Selic.
# arrojado    = critérios de balanço/histórico do investidor EMPREENDEDOR (cap. 15:
#               liquidez 1,5; dívida <= 110% do capital de giro; lucro em 5 anos;
#               lucro maior que 5 anos antes) + valuation
#               mais tolerante (adaptação do projeto).
# moderado    = meio-termo entre os dois (adaptação do projeto).
# Limites de preço: P/L <= max(pe_multiplier / Selic, pe_floor); P/L x P/VP <= pb_combined / Selic.
#
# Adaptação ao mercado brasileiro (03/12/2026, docs/fundamental_agent.md):
# - liquidez e dívida afrouxadas: os limites do livro (indústria americana com pouca dívida)
#   reprovavam ~75% das grandes da B3 (elétricas, telecom, saneamento, commodities);
# - piso no P/L (pe_floor): com a Selic em 10-15% (taxa de curto prazo), 1,25/Selic dava P/L
#   de 8 a 12 e reprovava quase o mercado todo; Graham usava juros de longo prazo;
# - critério de dividendos removido: a Lei das S.A. obriga a pagar dividendo mínimo quando há
#   lucro, então ele passava em ~94% dos casos e não mudava nenhuma decisão.
GRAHAM_PROFILES = {
    "conservador": {
        "current_ratio_min": 1.25,  # ativo circulante / passivo circulante (livro: 2,0)
        "debt_to_wc_max": 1.25,     # dívida LP / capital de giro (livro: 100%)
        "earnings_years": 10,       # anos seguidos com lucro
        "growth_years": 10,         # janela do crescimento do LPA
        "growth_avg_years": 3,      # anos na média do início e do fim da janela
        "growth_min": 1 / 3,        # crescimento mínimo do LPA na janela
        "pe_avg_years": 3,          # anos na média do LPA do P/L
        "pe_multiplier": 1.0,       # P/L <= 1,0 / Selic ...
        "pe_floor": 10.0,           # ... mas o limite nunca fica abaixo de 10
        "pb_max": 1.5,
        "pb_combined": 1.5,         # P/L x P/VP <= 1,5 / Selic (original: 22,5 = 1,5 x 15)
    },
    "moderado": {
        "current_ratio_min": 1.0,   # antes 1,75
        "debt_to_wc_max": 1.5,      # antes 105%
        "earnings_years": 7,
        "growth_years": 7,
        "growth_avg_years": 2,
        "growth_min": 0.2,
        "pe_avg_years": 3,
        "pe_multiplier": 1.25,
        "pe_floor": 12.0,
        "pb_max": 2.0,
        "pb_combined": 2.5,
    },
    "arrojado": {
        "current_ratio_min": 0.8,   # antes 1,5
        "debt_to_wc_max": 2.0,      # antes 110%
        "earnings_years": 5,
        "growth_years": 6,          # LPA do último ano vs. 5 anos antes
        "growth_avg_years": 1,
        "growth_min": 0.0,          # basta ter crescido
        "pe_avg_years": 3,
        "pe_multiplier": 1.5,
        "pe_floor": 15.0,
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
