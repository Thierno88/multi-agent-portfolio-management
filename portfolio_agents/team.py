"""Orquestrador do time: especialistas -> estado compartilhado -> consenso -> master.

Por ticker (os tickers rodam em sequência):
  1. os três especialistas rodam em paralelo (config.TEAM_PARALLEL), cada um com o
     próprio LLMClient; mede-se custo e latência de cada um;
  2. as saídas vão para o TeamState (estado compartilhado); falha ou descarte de um
     especialista vira `missing` com o motivo — o master decide sem ele;
  3. consensus.compute() calcula votos, pesos do perfil, score e divergências (Python);
  4. agents/master.decide() toma a decisão final (LLM) sobre esse estado;
  5. a decisão (autocontida: inclui as três saídas) vai para
     outputs/recommendations/<as_of>/<run_id>.jsonl.
Sem nenhum especialista, o ticker é descartado sem chamar o master.

O modo (live / backtest) é config.RUN_MODE para o time inteiro: preço de decisão e
notícias usam o mesmo instante. O orquestrador não tem LLM: é testável com
especialistas falsos (SPECIALIST_RUNNERS).
"""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from portfolio_agents import config, consensus, user_profile
from portfolio_agents.agents import fundamental, master, sentiment, technical
from portfolio_agents.contract import AgentOutput, MasterDecision
from portfolio_agents.llm import LLMClient, new_run_id, usage, usage_diff
from portfolio_agents.user_profile import UserProfile

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- especialistas

def _technical(ticker, as_of_date, llm, profile, mode, repetition=None):
    return technical.analyze(ticker, as_of_date, llm)


def _fundamental(ticker, as_of_date, llm, profile, mode, repetition=None):
    reason = fundamental.check_ticker(ticker, as_of_date)  # sem balanço/preço: sem custo de API
    if reason:
        raise LookupError(reason)
    return fundamental.analyze(ticker, as_of_date, llm, profile=profile)


def _sentiment(ticker, as_of_date, llm, profile, mode, repetition=None):
    return sentiment.analyze(ticker, as_of_date, llm, mode=mode, repetition=repetition)


# Assinatura: (ticker, as_of_date, llm, profile, mode, repetition). `repetition` é o índice
# da repetição nos experimentos (só o sentimento tem cache de LLM a separar).
# Trocável nos testes por especialistas falsos.
SPECIALIST_RUNNERS = {"technical": _technical, "fundamental": _fundamental,
                      "sentiment": _sentiment}


@dataclass
class SpecialistResult:
    agent: str
    output: AgentOutput | None
    error: str | None
    cost: dict
    latency_s: float


@dataclass
class TeamState:
    """Estado compartilhado de um ticker: o que o master enxerga."""
    ticker: str
    as_of_date: date
    mode: str
    profile: UserProfile
    results: dict[str, SpecialistResult] = field(default_factory=dict)

    def views(self) -> dict[str, dict]:
        """Sinal e confiança só dos especialistas que responderam."""
        return {a: {"signal": r.output.signal, "confidence": r.output.confidence}
                for a, r in self.results.items() if r.output is not None}

    def missing(self) -> dict[str, str]:
        return {a: r.error or "sem resultado" for a, r in self.results.items() if r.output is None}

    def to_dict(self) -> dict:
        """JSON do estado: permite congelar os pareceres e repetir só o master sobre eles."""
        return {"ticker": self.ticker, "as_of_date": self.as_of_date.isoformat(),
                "mode": self.mode, "profile": self.profile.to_dict(),
                "results": {a: {"output": r.output.to_dict() if r.output else None,
                                "error": r.error, "cost": r.cost, "latency_s": r.latency_s}
                            for a, r in self.results.items()}}

    @classmethod
    def from_dict(cls, data: dict, profile: UserProfile | None = None) -> "TeamState":
        """Reconstrói o estado; `profile` troca o perfil (mesmos pareceres, outro investidor)."""
        state = cls(data["ticker"], date.fromisoformat(data["as_of_date"]), data["mode"],
                    profile or UserProfile(**data["profile"]))
        state.results = {
            a: SpecialistResult(a, AgentOutput(**r["output"]) if r["output"] else None,
                                r["error"], r["cost"], r["latency_s"])
            for a, r in data["results"].items()}
        return state


def run_specialist(agent: str, ticker: str, as_of_date: date, llm, profile: UserProfile,
                   mode: str, repetition: int | None = None) -> SpecialistResult:
    """Roda um especialista; erro ou descarte não interrompe o time (vira `error`)."""
    before, start = usage(llm), time.perf_counter()
    try:
        output = SPECIALIST_RUNNERS[agent](ticker, as_of_date, llm, profile, mode, repetition)
        error = None
    except Exception as e:
        output, error = None, f"{type(e).__name__}: {e}"
        log.warning("%s %s falhou: %s", agent, ticker, error)
    return SpecialistResult(agent, output, error, usage_diff(usage(llm), before),
                            round(time.perf_counter() - start, 2))


def run_specialists(ticker: str, as_of_date: date, clients: dict, profile: UserProfile,
                    mode: str, parallel: bool = True,
                    repetition: int | None = None) -> TeamState:
    """Os três especialistas de um ticker (em paralelo: são independentes e esperam rede)."""
    state = TeamState(ticker, as_of_date, mode, profile)
    args = [(a, ticker, as_of_date, clients[a], profile, mode, repetition)
            for a in config.SPECIALISTS]
    if parallel:
        with ThreadPoolExecutor(max_workers=len(args)) as pool:
            results = list(pool.map(lambda x: run_specialist(*x), args))
    else:
        results = [run_specialist(*x) for x in args]
    state.results = {r.agent: r for r in results}
    return state


# ---------------------------------------------------------------- time completo

@dataclass
class TeamRun:
    run_id: str
    mode: str
    decisions: dict[str, MasterDecision]
    skipped: dict[str, str]
    clients: dict
    record_path: Path | None


def make_clients(run_id: str) -> dict:
    """Um cliente por agente (modelo e effort de config.AGENT_LLM), logs agrupados por run_id."""
    return {a: LLMClient(a, run_id=run_id) for a in (*config.SPECIALISTS, "master")}


def analyze_ticker(ticker: str, as_of_date: date, clients: dict, profile: UserProfile,
                   mode: str, request: str = "", parallel: bool = True,
                   repetition: int | None = None, on_progress=None) -> MasterDecision | None:
    """Especialistas -> consenso -> master para um ticker; None se nenhum especialista respondeu.

    on_progress(ticker, etapa, dados): opcional, chamado na thread principal (a interface
    usa para mostrar o andamento). Etapas: "specialists" (antes), "master" (dados = TeamState).
    """
    notify = on_progress or (lambda *_: None)
    start = time.perf_counter()
    notify(ticker, "specialists", None)
    state = run_specialists(ticker, as_of_date, clients, profile, mode, parallel, repetition)
    specialists_wall = time.perf_counter() - start
    notify(ticker, "master", state)
    return decide_on_state(state, clients["master"], request, start, specialists_wall, parallel)


def decide_on_state(state: TeamState, master_llm, request: str = "",
                    start: float | None = None, specialists_wall: float = 0.0,
                    parallel: bool | None = None) -> MasterDecision | None:
    """Consenso + master sobre um estado já montado (ou congelado: ver TeamState.from_dict).

    Num estado congelado, custo e latência dos especialistas são os da execução que o
    congelou; parallel = None indica que os especialistas não rodaram agora.
    """
    start = time.perf_counter() if start is None else start
    if not state.views():
        return None
    profile = state.profile
    cons = consensus.compute(state.views(), profile.risk_profile, profile.objective)
    before, master_start = usage(master_llm), time.perf_counter()
    decision = master.decide(state, cons, master_llm, request)
    master_cost = usage_diff(usage(master_llm), before)

    costs = {a: r.cost for a, r in state.results.items()} | {"master": master_cost}
    decision.details["cost"] = {**costs, "total": _sum_costs(costs.values())}
    decision.details["latency_s"] = {
        **{a: r.latency_s for a, r in state.results.items()},
        "specialists_wall": round(specialists_wall, 2),
        "master": round(time.perf_counter() - master_start, 2),
        "total": round(time.perf_counter() - start, 2),
        "parallel": parallel,
    }
    return decision


def run_team(
    tickers: list[str],
    as_of_date: date,
    profile: UserProfile | None = None,
    request: str = "",
    clients: dict | None = None,
    parallel: bool | None = None,
    record: bool = True,
    on_progress=None,
) -> TeamRun:
    """Roda o time para cada ticker. Devolve decisões, descartados e onde ficou o registro."""
    profile = profile or user_profile.load()
    mode = config.RUN_MODE
    parallel = config.TEAM_PARALLEL if parallel is None else parallel
    run_id = new_run_id()
    clients = clients or make_clients(run_id)
    path = config.RECOMMENDATIONS_DIR / as_of_date.isoformat() / f"{run_id}.jsonl" if record else None
    decisions, skipped = {}, {}
    for ticker in tickers:
        try:
            decision = analyze_ticker(ticker, as_of_date, clients, profile, mode, request, parallel,
                                      on_progress=on_progress)
        except Exception as e:  # falha do master num ticker não interrompe os demais
            skipped[ticker] = f"{ticker}: erro no master ({type(e).__name__}: {e})"
            log.warning(skipped[ticker])
            continue
        if decision is None:
            skipped[ticker] = f"{ticker}: nenhum especialista respondeu"
            continue
        decision.details["run_id"] = run_id
        decisions[ticker] = decision
        if path:
            _append(path, decision)
    return TeamRun(run_id, mode, decisions, skipped, clients, path)


def _sum_costs(costs) -> dict:
    total = {"usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0}
    for c in costs:
        for k in total:
            total[k] += c.get(k, 0)
    total["usd"] = round(total["usd"], 6)
    return total


def _append(path: Path, decision: MasterDecision) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(decision.to_dict(), ensure_ascii=False, default=str) + "\n")
