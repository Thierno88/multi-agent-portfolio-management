"""Cliente de LLM com log completo de cada chamada.

Cada chamada vira uma linha em logs/<data>/<run_id>.jsonl com prompt,
resposta, tokens, custo e latência.
"""

import json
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


class LLMClient:
    """Cliente de um agente: usa o modelo e o effort de config.AGENT_LLM[agent_name]."""

    def __init__(self, agent_name: str, model: str | None = None):
        self.client = anthropic.Anthropic()
        self.agent_name = agent_name
        self.model = model or config.AGENT_LLM[agent_name]["model"]
        self.effort = config.AGENT_LLM[agent_name]["effort"]
        self.run_id = f"{datetime.now():%H%M%S}_{agent_name}_{uuid.uuid4().hex[:6]}"
        self.log_path = config.LOG_DIR / f"{datetime.now():%Y-%m-%d}" / f"{self.run_id}.jsonl"
        self.total_cost = 0.0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.n_calls = 0

    def create(self, system: str, messages: list, **kwargs):
        """Chama messages.create e registra a chamada no log."""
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
