"""Execução repetida dos cenários: entradas congeladas, LLM repetido, uma linha JSONL por execução.

Por que congelar: a variação medida deve ser só a do modelo. Os dados (preços, base
CVM, notícias) já são point-in-time e ficam em cache; aqui congelam-se também os
**pareceres dos especialistas**, para repetir só o master sobre eles.

Duas variantes:
  master_only  -> especialistas rodam UMA vez por (cenário, perfil) e o TeamState vai para
                  results/frozen/; cada repetição chama só o master (barato);
  full         -> cada repetição roda o time inteiro (team.analyze_ticker com
                  repetition=r: o sentimento rotula de novo; notícias e dados iguais).

Sempre em modo backtest (config.set_run_mode): os cenários são datas passadas.
Retomável: execuções já gravadas no JSONL (mesmo cenário, perfil, variante e repetição)
são puladas — interromper e rodar de novo continua de onde parou, sem gastar de novo.

Paralelismo (master_only, workers > 1): as repetições de um cenário são independentes e
rodam em threads. Cada thread pega emprestado um cliente do master de um pool, para que
o custo medido em cada linha seja só o daquela decisão.
"""

import json
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluation import config as eval_config, stats
from evaluation.scenarios import Scenario
from portfolio_agents import config, team
from portfolio_agents.llm import LLMClient
from portfolio_agents.team import TeamState
from portfolio_agents.user_profile import UserProfile

EVAL_DIR = eval_config.EVAL_DIR
VARIANTS = ("master_only", "full")


def make_clients(run_id: str, llm: dict | None = None) -> dict:
    """Um cliente por agente com os modelos da avaliação (evaluation/config.py)."""
    llm = llm or eval_config.EVAL_LLM
    return {a: LLMClient(a, model=s["model"], effort=s["effort"], run_id=run_id)
            for a, s in llm.items()}


def make_master_pool(run_id: str, workers: int, llm: dict | None = None) -> list:
    """Clientes extras do master, um por thread (custo por execução continua exato)."""
    spec = (llm or eval_config.EVAL_LLM)["master"]
    return [LLMClient("master", model=spec["model"], effort=spec["effort"],
                      run_id=f"{run_id}_w{i}") for i in range(max(1, workers))]


def frozen_path(scenario: Scenario, profile: UserProfile, root: Path | None = None) -> Path:
    """Pareceres congelados ficam na pasta da combinação de modelos (dependem deles)."""
    root = root or eval_config.results_dir() / "frozen"
    return root / f"{scenario.id}_{profile.risk_profile}_{profile.objective}.json"


def freeze(scenario: Scenario, clients: dict, profile: UserProfile,
           root: Path | None = None) -> TeamState:
    """Pareceres dos especialistas para o cenário (rodados uma vez; depois lidos do disco).

    O perfil entra porque o fundamentalista usa os limites de Graham do perfil.
    """
    path = frozen_path(scenario, profile, root)
    if path.exists():
        return TeamState.from_dict(json.loads(path.read_text(encoding="utf-8")))
    config.set_run_mode("backtest")
    state = team.run_specialists(scenario.ticker, scenario.as_of_date, clients, profile,
                                 "backtest", parallel=config.TEAM_PARALLEL, repetition=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
    return state


def run_key(row: dict) -> tuple:
    return (row["scenario_id"], row["risk_profile"], row["objective"], row["variant"],
            row["repetition"])


def load_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def make_row(experiment: str, variant: str, scenario: Scenario, profile: UserProfile,
             repetition: int, decision, latency_s: float, error: str | None = None) -> dict:
    """Uma execução: saída do sistema + gabarito + custo, tudo numa linha."""
    row = {"experiment": experiment, "variant": variant, "scenario_id": scenario.id,
           "ticker": scenario.ticker, "month": scenario.month,
           "as_of_date": scenario.as_of_date.isoformat(),
           "risk_profile": profile.risk_profile, "objective": profile.objective,
           "repetition": repetition, "label": scenario.label,
           "analyst_mean": scenario.analyst_mean, "analyst_score": scenario.analyst_score,
           "error": error, "latency_s": round(latency_s, 2)}
    row["models"] = eval_config.model_tag()
    if decision is None:
        return {**row, "signal": None, "confidence": None, "score": None}
    d = decision.details
    master_cost = d.get("cost", {}).get("master", {})
    total_cost = d.get("cost", {}).get("total", {})
    return {**row, "signal": decision.signal, "confidence": decision.confidence,
            "score": stats.signal_score(decision.signal, decision.confidence),
            "rubric_signal": d.get("rubric_signal"),
            "specialists": {v["agent"]: v.get("signal") for v in decision.agent_views},
            "cost_master_usd": master_cost.get("usd"),
            # master_only: custo dos especialistas é o da execução que congelou (pago 1 vez)
            "cost_total_usd": total_cost.get("usd")}


def spent_usd(clients) -> float:
    """Soma do gasto dos clientes (LLMs falsos sem contador contam 0)."""
    return sum(getattr(c, "total_cost", 0.0) for c in clients)


_write_lock = threading.Lock()


def _append(path: Path, row: dict) -> None:
    with _write_lock:  # várias threads gravam no mesmo JSONL
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _execute(variant: str, scenario: Scenario, state, clients: dict, master_llm,
             profile: UserProfile, rep: int):
    """Uma execução -> (decisão ou None, erro ou None, latência)."""
    start, decision, error = time.perf_counter(), None, None
    try:
        if variant == "master_only":
            decision = team.decide_on_state(state, master_llm)
        else:
            decision = team.analyze_ticker(scenario.ticker, scenario.as_of_date, clients,
                                           profile, "backtest", repetition=rep)
        if decision is None:
            error = "nenhum especialista respondeu"
    except Exception as e:  # uma execução com erro não interrompe o experimento
        error = f"{type(e).__name__}: {e}"
    return decision, error, time.perf_counter() - start


def run(experiment: str, scenarios: list[Scenario], n_repetitions: int, clients: dict,
        profile: UserProfile, variant: str = "master_only", out_path: Path | None = None,
        frozen_root: Path | None = None, log=print, master_pool: list | None = None,
        max_usd: float | None = None) -> Path:
    """Roda cenários x repetições e grava cada execução assim que termina (retomável).

    master_pool: clientes do master para rodar as repetições em paralelo (master_only);
                 None ou 1 cliente = em sequência com clients["master"].
    max_usd: teto de gasto da execução; checado antes de cada cenário (pode passar do teto
             no máximo pelo custo de um cenário).
    """
    if variant not in VARIANTS:
        raise ValueError(f"variante inválida: {variant!r}")
    config.set_run_mode("backtest")
    out_path = out_path or eval_config.results_dir() / experiment / "runs.jsonl"
    done = {run_key(r) for r in load_rows(out_path)}
    pool = master_pool or [clients["master"]]
    free = queue.Queue()
    for c in pool:
        free.put(c)

    def task(scenario, state, rep):
        master_llm = free.get()           # cliente exclusivo durante esta execução
        try:
            decision, error, latency = _execute(variant, scenario, state, clients, master_llm,
                                                profile, rep)
        finally:
            free.put(master_llm)
        _append(out_path, make_row(experiment, variant, scenario, profile, rep, decision,
                                   latency, error))

    workers = len(pool) if variant == "master_only" else 1
    for i, scenario in enumerate(scenarios, start=1):
        if max_usd is not None:
            spent = spent_usd([*clients.values(), *pool])
            if spent >= max_usd:  # teto de gasto: para antes de abrir outro cenário
                log(f"teto de US$ {max_usd:.2f} atingido (gasto US$ {spent:.4f}): "
                    f"parado antes de {scenario.id}; rodar de novo continua daqui")
                break
        todo = [rep for rep in range(n_repetitions)
                if (scenario.id, profile.risk_profile, profile.objective, variant, rep) not in done]
        if todo:
            state = None
            if variant == "master_only":
                try:
                    state = freeze(scenario, clients, profile, frozen_root)
                except Exception as e:
                    for rep in todo:
                        _append(out_path, make_row(experiment, variant, scenario, profile, rep,
                                                   None, 0.0, f"{type(e).__name__}: {e}"))
                    log(f"[{i}/{len(scenarios)}] {scenario.id} erro ao congelar: {e}")
                    continue
            with ThreadPoolExecutor(max_workers=workers) as ex:
                list(ex.map(lambda rep: task(scenario, state, rep), todo))
        log(f"[{i}/{len(scenarios)}] {scenario.id} ok ({len(todo)} execuções)")
    return out_path
