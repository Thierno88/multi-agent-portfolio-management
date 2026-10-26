"""Gabarito: consenso dos analistas (Yahoo) -> comprar / manter / vender.

A partir das contagens mensais (data/analyst_consensus.py):
  média = (1 x strong_buy + 2 x buy + 3 x hold + 4 x sell + 5 x strong_sell) / nº de analistas
  (a mesma escala do recommendationMean do Yahoo: 1 = compra forte ... 5 = venda forte)

Faixas = as do próprio Yahoo (recommendationKey), agrupadas em 3 classes — não são
limites inventados pelo projeto:
  média < 2,5          -> buy   (strong_buy < 1,5 e buy < 2,5)
  2,5 <= média < 3,5   -> hold
  média >= 3,5         -> sell  (underperform < 4,5 e sell)
Conferido na 1ª coleta: PETR4 1,46 = strong_buy; WEGE3 1,88 = buy; TAEE11 3,77 = underperform.

Versão contínua (para KS / Wasserstein / correlação com o score do sistema):
  analyst_score = (3 - média) / 2,  entre -1 (venda forte) e +1 (compra forte).

O consenso vale para um investidor genérico: o gabarito é comparado com o sistema em
perfil moderado (ver docs/avaliacao.md).
"""

BUY_BELOW = 2.5
SELL_FROM = 3.5
COUNT_WEIGHTS = {"strong_buy": 1, "buy": 2, "hold": 3, "sell": 4, "strong_sell": 5}


def recommendation_mean(counts: dict) -> float | None:
    """Média ponderada das contagens; None se não há analistas."""
    n = sum(counts.get(k, 0) for k in COUNT_WEIGHTS)
    if n == 0:
        return None
    return sum(w * counts.get(k, 0) for k, w in COUNT_WEIGHTS.items()) / n


def label_from_mean(mean: float) -> str:
    if mean < BUY_BELOW:
        return "buy"
    if mean >= SELL_FROM:
        return "sell"
    return "hold"


def analyst_score(mean: float) -> float:
    """1 -> +1,  3 -> 0,  5 -> -1."""
    return (3 - mean) / 2
