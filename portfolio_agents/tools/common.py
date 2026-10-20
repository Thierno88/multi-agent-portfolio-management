"""Helpers comuns às ferramentas: números prontos para o JSON enviado ao LLM."""

import math


def num(x, digits: int = 4):
    """Arredonda e troca NaN/None por None (JSON válido, menos tokens)."""
    if x is None:
        return None
    try:
        value = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return round(value, digits)


def millions(x, digits: int = 1):
    """Valor em R$ -> R$ milhões arredondado (balanços em escala legível)."""
    value = num(x, 6)
    return None if value is None else round(value / 1e6, digits)
