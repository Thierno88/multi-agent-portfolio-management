"""Consenso entre os especialistas (matemática pura, sem I/O e sem LLM).

Entrada: o sinal e a confiança de cada especialista que respondeu, e o perfil do
investidor. Saída: os números que o master interpreta — e, em rubric_signal, a
rubrica do master aplicada só em Python (baseline "sem LLM" das ablações).

Peso de um especialista = peso do perfil (config.MASTER_AGENT_WEIGHTS)
                          x ajuste do objetivo (config.MASTER_OBJECTIVE_ADJUST),
renormalizado entre os especialistas que responderam (ausente não pesa).

Score ponderado, entre -1 e +1:
    sum(peso * confiança * s) / sum(peso),   s = +1 (buy) / 0 (hold) / -1 (sell)
A confiança só escala o voto; um hold ocupa o seu peso com valor 0. (Com a confiança
também no denominador, um hold de baixa confiança quase sumia da média e um único buy
dominava o score.)
"""

from collections import Counter

from portfolio_agents import config

SCORES = {"buy": 1, "hold": 0, "sell": -1}


def weights(risk_profile: str, objective: str, available: list[str]) -> dict[str, float]:
    """Pesos do perfil x objetivo, normalizados para somar 1 entre os `available`."""
    base = config.MASTER_AGENT_WEIGHTS[risk_profile]
    adjust = config.MASTER_OBJECTIVE_ADJUST.get(objective, {})
    raw = {a: base[a] * adjust.get(a, 1.0) for a in available}
    total = sum(raw.values())
    return {a: w / total for a, w in raw.items()} if total else {}


def weighted_score(views: dict[str, dict], w: dict[str, float]) -> float | None:
    """Votos escalados pela confiança, ponderados pelo peso; None sem especialistas."""
    total = sum(w[a] for a in views)
    if total == 0:
        return None
    return sum(w[a] * v["confidence"] * SCORES[v["signal"]] for a, v in views.items()) / total


def divergences(views: dict[str, dict]) -> list[str]:
    """Pares de especialistas com sinais opostos (buy vs. sell)."""
    buys = [a for a, v in views.items() if v["signal"] == "buy"]
    sells = [a for a, v in views.items() if v["signal"] == "sell"]
    return [f"{b}(buy) vs {s}(sell)" for b in buys for s in sells]


def majority(views: dict[str, dict]) -> tuple[str | None, float]:
    """(sinal da maioria ou None em empate, fração dos especialistas com esse sinal)."""
    if not views:
        return None, 0.0
    counts = Counter(v["signal"] for v in views.values()).most_common()
    top, n = counts[0]
    tie = len(counts) > 1 and counts[1][1] == n
    return (None if tie else top), n / len(views)


def compute(views: dict[str, dict], risk_profile: str, objective: str) -> dict:
    """views: {agente: {"signal", "confidence"}} só dos especialistas que responderam."""
    w = weights(risk_profile, objective, list(views))
    score = weighted_score(views, w)
    signal, agreement = majority(views)
    out = {
        "weights": {a: round(x, 3) for a, x in w.items()},
        "votes": {s: sum(1 for v in views.values() if v["signal"] == s) for s in SCORES},
        "weighted_score": None if score is None else round(score, 3),
        "majority_signal": signal,
        "agreement": round(agreement, 3),
        "divergences": divergences(views),
        "missing": [a for a in config.SPECIALISTS if a not in views],
    }
    out["rubric_signal"] = rubric_signal(out, views, risk_profile)
    return out


def rubric_signal(c: dict, views: dict[str, dict], risk_profile: str) -> str:
    """Rubrica do master só com números (comparar com a decisão do LLM).

    - sem especialistas, ou buy e sell ao mesmo tempo -> hold;
    - score >= MASTER_BUY_MIN -> buy (conservador: exige fundamentalista presente e
      diferente de sell, e acordo >= MASTER_CONSERVATIVE_MIN_AGREEMENT);
    - score <= MASTER_SELL_MAX -> sell;
    - o resto -> hold.
    """
    score = c["weighted_score"]
    if score is None or c["divergences"]:
        return "hold"
    if score >= config.MASTER_BUY_MIN:
        if risk_profile == "conservador":
            fundamental = views.get("fundamental", {}).get("signal")
            if fundamental in (None, "sell") or \
                    c["agreement"] < config.MASTER_CONSERVATIVE_MIN_AGREEMENT - 1e-9:
                return "hold"
        return "buy"
    if score <= config.MASTER_SELL_MAX:
        return "sell"
    return "hold"
