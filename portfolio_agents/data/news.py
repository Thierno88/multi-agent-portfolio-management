"""Notícias de um ticker com filtro point-in-time, prontas para o classificador.

Pipeline de get_news(ticker, as_of_date):
  1. termos de busca: o ticker + nomes de dataset/news_aliases.csv;
  2. busca no Google News (sources/google_news.py), uma janela por semana;
  3. filtros (funções puras, testáveis):
     - janela: de 00:00 de (dia do corte - 3 dias) até o corte, exclusive;
     - veículos: só domínios de config.NEWS_SOURCES;
     - relevância mínima: o título cita o ticker (ou a raiz, ex. PETR) ou um nome;
     - duplicadas: mesmo título normalizado conta uma vez (n_sources = em quantos veículos);
  4. cache congelado em cache/news/<ticker>/<arquivo>.json: rodar de novo a mesma
     análise lê o mesmo conjunto de notícias (e os rótulos já gravados).

Corte (cutoff), no horário da B3 (config.TIMEZONE); modo padrão config.NEWS_MODE:
  - live:     o momento da execução (uso diário: o usuário roda no meio do dia);
              exige as_of_date = hoje;
  - backtest: abertura do pregão de as_of_date (config.NEWS_BACKTEST_CUTOFF, 10h), o mesmo
              instante do preço de decisão em backtest (data/quotes.py). É a mesma exceção
              ao point-in-time do preço: a madrugada e a manhã do próprio dia entram.
"""

import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from portfolio_agents import config
from portfolio_agents.data.sources import google_news

TZ = ZoneInfo(config.TIMEZONE)
MULTI_TICKER_MIN = 3  # títulos que citam 3+ tickers (ex.: calendário de balanços)
_TICKER_RE = re.compile(r"\b[A-Z]{4}\d{1,2}\b")


@dataclass
class NewsBatch:
    """Notícias de um (ticker, corte), com os rótulos do classificador por modelo."""
    ticker: str
    as_of_date: str
    mode: str
    cutoff: str                  # ISO, horário da B3
    terms: list[str]
    fetched_at: str
    items: list[dict]            # id, published, date, source, domain, title, link, n_sources, multi_ticker
    labels: dict[str, list[dict]] = field(default_factory=dict)  # modelo -> rótulos
    path: str = ""

    def save(self) -> None:
        if not self.path:  # lote montado em memória (testes)
            return
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        Path(self.path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "NewsBatch":
        return cls(**json.loads(path.read_text(encoding="utf-8")), path=str(path))


# ---------------------------------------------------------------- termos e corte

def load_aliases(path: Path | None = None) -> dict[str, list[str]]:
    """ticker -> nomes usados na busca (dataset/news_aliases.csv)."""
    path = path or config.NEWS_ALIASES_PATH
    if not path.exists():
        return {}
    df = pd.read_csv(path, dtype=str, comment="#").fillna("")
    return {r.ticker: [a.strip() for a in r.aliases.split("|") if a.strip()] for r in df.itertuples()}


def search_terms(ticker: str, aliases: dict[str, list[str]]) -> list[str]:
    return [ticker, *aliases.get(ticker, [])]


def cutoff_for(as_of_date: date, mode: str, now: datetime | None = None) -> datetime:
    """Momento-limite das notícias visíveis na decisão (horário da B3)."""
    if mode == "live":
        cutoff = (now or datetime.now(TZ)).astimezone(TZ)
        if cutoff.date() != as_of_date:
            raise ValueError(f"Modo live usa as notícias de agora: as_of_date deve ser hoje "
                             f"({cutoff.date()}), não {as_of_date}. Para outra data, use backtest.")
        return cutoff
    return datetime.combine(as_of_date, config.NEWS_BACKTEST_CUTOFF, tzinfo=TZ)


def window_start(cutoff: datetime, previous_days: int = config.NEWS_PREVIOUS_DAYS) -> datetime:
    """00:00 do dia mais antigo da janela (hoje + `previous_days` dias corridos antes)."""
    return datetime.combine(cutoff.date() - timedelta(days=previous_days), time(0, 0), tzinfo=TZ)


# ---------------------------------------------------------------- filtros (puros)

def normalize(text: str) -> str:
    """Minúsculas, sem acento e sem pontuação: base para comparar títulos e nomes."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def mentions(title: str, ticker: str, names: list[str]) -> bool:
    """O título cita o ticker, outra classe da mesma empresa (PETR3 para PETR4) ou um nome.

    A raiz exige dígito: "vale" sozinho não conta como VALE3 (só via nome)."""
    norm = f" {normalize(title)} "
    if re.search(rf"\b{ticker[:4].lower()}\d{{1,2}}\b", norm):
        return True
    return any(f" {normalize(n)} " in norm for n in names if normalize(n))


def tickers_in(title: str) -> set[str]:
    return set(_TICKER_RE.findall(title))


def allowed_source(domain: str, allowed: set[str]) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in allowed)


def prepare(raw: list[dict], ticker: str, terms: list[str], cutoff: datetime,
            previous_days: int = config.NEWS_PREVIOUS_DAYS,
            allowed: set[str] | None = None,
            max_items: int = config.NEWS_MAX_HEADLINES) -> list[dict]:
    """Itens crus do RSS -> notícias filtradas, sem duplicadas, mais recentes primeiro."""
    allowed = config.NEWS_SOURCES if allowed is None else allowed
    start = window_start(cutoff, previous_days)
    groups: dict[str, list[dict]] = {}
    for it in raw:
        published = it["published"].astimezone(TZ)
        if not (start <= published < cutoff):
            continue
        if not allowed_source(it["domain"], allowed) or not mentions(it["title"], ticker, terms[1:]):
            continue
        groups.setdefault(normalize(it["title"]), []).append({**it, "published": published})

    items = []
    for group in groups.values():
        first = min(group, key=lambda x: x["published"])  # a 1ª publicação é a que conta
        items.append({
            "published": first["published"].isoformat(timespec="minutes"),
            "date": first["published"].date().isoformat(),
            "source": first["source"],
            "domain": first["domain"],
            "title": first["title"],
            "link": first["link"],
            "n_sources": len({g["source"] for g in group}),
            "multi_ticker": len(tickers_in(first["title"])) >= MULTI_TICKER_MIN,
        })
    items.sort(key=lambda x: x["published"], reverse=True)
    return [{"id": i, **it} for i, it in enumerate(items[:max_items], start=1)]


# ---------------------------------------------------------------- cache + busca

def cache_path(ticker: str, as_of_date: date, mode: str, cutoff: datetime) -> Path:
    """cache/news/<ticker>/<as_of>_<HHMM do corte>_<modo>.json"""
    name = f"{as_of_date.isoformat()}_{cutoff:%H%M}_{mode}"
    return config.CACHE_DIR / "news" / ticker / f"{name}.json"


def get_news(ticker: str, as_of_date: date, mode: str | None = None,
             now: datetime | None = None) -> NewsBatch:
    """Notícias de `ticker` visíveis na decisão de `as_of_date` (do cache, se já buscadas)."""
    mode = mode or config.NEWS_MODE
    cutoff = cutoff_for(as_of_date, mode, now)
    path = cache_path(ticker, as_of_date, mode, cutoff)
    if path.exists():
        return NewsBatch.load(path)

    terms = search_terms(ticker, load_aliases())
    start = window_start(cutoff).date()
    end = cutoff.date() + timedelta(days=1)  # `before:` do Google é aproximado; o corte é refeito
    raw = google_news.search(terms, start, end)
    batch = NewsBatch(
        ticker=ticker, as_of_date=as_of_date.isoformat(), mode=mode,
        cutoff=cutoff.isoformat(timespec="minutes"), terms=terms,
        fetched_at=datetime.now(TZ).isoformat(timespec="seconds"),
        items=prepare(raw, ticker, terms, cutoff), path=str(path),
    )
    batch.save()
    return batch
