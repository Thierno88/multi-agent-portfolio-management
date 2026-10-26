"""Cliente de LLM com log completo de cada chamada.

Cada chamada vira uma linha em logs/<data>/<run_id>.jsonl com prompt,
resposta, tokens, custo e latência.
"""

import json
import threading
import time
import uuid
from datetime import datetime

import anthropic
from dotenv import load_dotenv

from portfolio_agents import config

load_dotenv(config.ROOT_DIR / ".env")


def call_cost(usage, model: str) -> float:
    """Custo em US$ de uma chamada (tokens de raciocínio contam como saída)."""
    price_in, price_out = config.MODEL_PRICES[model]
    return (usage.input_tokens * price_in + usage.output_tokens * price_out) / 1_000_000


def new_run_id() -> str:
    return f"{datetime.now():%H%M%S}_{uuid.uuid4().hex[:6]}"


def effort_of(llm, agent_name: str) -> str:
    """Effort do cliente (a avaliação pode usar outro); LLMs falsos caem no config do sistema."""
    return getattr(llm, "effort", None) or config.AGENT_LLM[agent_name]["effort"]


def usage(llm) -> dict:
    """Contadores acumulados de um cliente (US$, chamadas, tokens). Funciona com LLMs falsos."""
    return {"usd": getattr(llm, "total_cost", 0.0), "calls": getattr(llm, "n_calls", 0),
            "input_tokens": getattr(llm, "total_input_tokens", 0),
            "output_tokens": getattr(llm, "total_output_tokens", 0)}


def usage_diff(after: dict, before: dict) -> dict:
    """Uso entre dois instantes do mesmo cliente (o cliente pode servir vários tickers)."""
    out = {k: after[k] - before[k] for k in after}
    out["usd"] = round(out["usd"], 6)
    return out


class LLMClient:
    """Cliente de um agente: usa o modelo e o effort de config.AGENT_LLM[agent_name].

    run_id: agrupa os logs de vários agentes de uma mesma execução (ex.: o time do
    master); o arquivo fica logs/<data>/<run_id>_<agente>.jsonl.
    """

    def __init__(self, agent_name: str, model: str | None = None, run_id: str | None = None,
                 effort: str | None = None):
        self.client = anthropic.Anthropic()
        self.agent_name = agent_name
        self.model = model or config.AGENT_LLM[agent_name]["model"]
        self.effort = effort or config.AGENT_LLM[agent_name]["effort"]
        if self.model not in config.MODEL_PRICES:
            raise ValueError(f"modelo sem preço em config.MODEL_PRICES: {self.model!r} "
                             f"(use {', '.join(config.MODEL_PRICES)})")
        self.run_id = f"{run_id or new_run_id()}_{agent_name}"
        self.log_path = config.LOG_DIR / f"{datetime.now():%Y-%m-%d}" / f"{self.run_id}.jsonl"
        self.total_cost = 0.0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.n_calls = 0
        self._lock = threading.Lock()  # o mesmo cliente pode servir várias threads (avaliação)

    def create(self, system: str, messages: list, **kwargs):
        """Chama messages.create e registra a chamada no log (seguro entre threads)."""
        start = time.perf_counter()
        response = self.client.messages.create(
            model=self.model,
            max_tokens=config.LLM_MAX_TOKENS,
            system=system,
            messages=messages,
            **kwargs,
        )
        latency = time.perf_counter() - start
        cost = call_cost(response.usage, self.model)
        with self._lock:
            self.n_calls += 1
            self.total_cost += cost
            self.total_input_tokens += response.usage.input_tokens
            self.total_output_tokens += response.usage.output_tokens
            self._log(system, messages, kwargs, response, cost, latency)
        return response

    def _log(self, system, messages, kwargs, response, cost, latency):
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "run_id": self.run_id,
            "agent": self.agent_name,
            "call": self.n_calls,
            "model": response.model,
            "request_id": response._request_id,
            "request": {"system": system, "messages": messages, **kwargs},
            "response": {
                "stop_reason": response.stop_reason,
                "content": [b.to_dict() for b in response.content],
            },
            "usage": response.usage.to_dict(),
            "cost_usd": round(cost, 6),
            "latency_s": round(latency, 2),
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
