"""LPA por classe de ação e verificação da escala do número de ações.

Dois problemas dos dados da CVM resolvidos aqui (ver docs/dataset.md):

1. Os subcódigos do LPA (3.99.01.01, .02...) seguem a ordem das classes de cada
   empresa (na Vale, .01 é PNA e .02 é ON). A classe vem da DESCRIÇÃO.
   Algumas empresas informam um LPA único em 3.99 / 3.99.01, sem classe.
2. A composição do capital não informa a escala: algumas empresas reportam o
   número de ações em milhares. Comparamos com lucro ÷ LPA para descobrir.
"""

import re
import unicodedata

import pandas as pd

# Sufixo numérico do ticker -> classe da ação (padrão B3).
TICKER_CLASS = {"3": "ON", "4": "PN", "5": "PNA", "6": "PNB", "7": "PNC", "8": "PND", "11": "UNIT"}
EPS_CLASS_CODE = re.compile(r"^3\.99\.01\.\d\d$")
EPS_TOTAL_CODES = ("3.99.01", "3.99")
NET_INCOME_CODES = ("3.11.01", "3.11")  # atribuído aos controladores; senão, consolidado

SCALE_OK = (1 / 3, 3)          # lucro/LPA ÷ ações reportadas nessa faixa: escala correta
SCALE_THOUSANDS = (300, 3000)  # ~1000: ações reportadas em milhares


def ticker_class(ticker: str) -> str | None:
    """PETR4 -> 'PN', VALE3 -> 'ON', TAEE11 -> 'UNIT'."""
    match = re.search(r"(\d+)$", ticker)
    return TICKER_CLASS.get(match.group(1)) if match else None


def _token_class(token: str) -> str | None:
    """Classe de um termo da composição: ON, PNs, 'ordinária', 'preferenciais', KLBN4..."""
    if token in ("ON", "ORDINARIA", "ORDINARIAS"):
        return "ON"
    if token in ("PN", "PNS", "PREFERENCIAL", "PREFERENCIAIS"):
        return "PN"
    if re.fullmatch(r"PN[A-H]S?", token):
        return token[:3]
    if re.fullmatch(r"[A-Z]{4}\d{1,2}", token):  # escrito como ticker (KLBN4)
        return ticker_class(token)
    return None


def parse_unit_composition(text: str | None) -> dict[str, int] | None:
    """Composição da unit no FCA -> {'ON': 1, 'PN': 4}. None se não der para interpretar.

    Formatos reais: '1 ON / 2 PN', '1 ON + 2 PNs', '1 KLBN3 + 4 KLBN4',
    '1 ação ordinária e 4 ações preferenciais'.
    """
    if not isinstance(text, str):
        return None
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()
    out = {}
    for n, token in re.findall(r"(\d+)\s+(?:ACOES?\s+|ACAO\s+)?([A-Z0-9]+)", plain):
        cls = _token_class(token)
        if cls is None:
            return None  # termo desconhecido: melhor não adivinhar
        out[cls] = out.get(cls, 0) + int(n)
    return out or None


def eps_by_class(accounts: pd.DataFrame) -> pd.DataFrame:
    """Contas (period_end, code, description, value) -> LPA básico por (period_end, classe).

    Classe 'ALL' quando a empresa só informa um LPA geral. Valores zero são
    descartados: a CVM preenche com 0 as classes sem LPA (ex.: PNA da Vale).
    """
    rows = accounts[accounts["value"].fillna(0) != 0]
    by_class = rows[rows["code"].str.match(EPS_CLASS_CODE)]
    by_class = by_class.assign(share_class=by_class["description"].str.strip().str.upper())
    totals = rows[rows["code"].isin(EPS_TOTAL_CODES)]
    # LPA geral só para exercícios sem LPA por classe.
    totals = totals[~totals["period_end"].isin(by_class["period_end"])]
    totals = totals.sort_values("code", key=lambda s: s.str.len(), ascending=False)
    totals = totals.drop_duplicates("period_end").assign(share_class="ALL")
    out = pd.concat([by_class, totals])[["period_end", "share_class", "value"]]
    return out.rename(columns={"value": "eps"}).reset_index(drop=True)


def eps_for_class(table: pd.DataFrame, share_class: str | None,
                  unit: dict[str, int] | None = None) -> pd.Series:
    """LPA por exercício para uma classe (ou unit). Usa 'ALL' quando não há a classe."""
    pivot = table.pivot_table(index="period_end", columns="share_class", values="eps", aggfunc="first")
    if share_class == "UNIT":
        if not unit:
            return pd.Series(dtype=float)
        parts = [(pivot.get(cls, pivot.get("ALL")), n) for cls, n in unit.items()]
        if any(series is None for series, _ in parts):
            return pd.Series(dtype=float)
        return sum(series * n for series, n in parts).dropna()
    # Ordem de busca: classe exata -> "PN" genérico (ex.: Usiminas informa a PNA
    # como "PN") -> LPA geral da empresa.
    candidates = [share_class]
    if share_class and share_class.startswith("PN") and share_class != "PN":
        candidates.append("PN")
    candidates.append("ALL")
    result = pd.Series(dtype=float)
    for cls in candidates:
        series = pivot.get(cls)
        if series is not None:
            result = series if result.empty else result.fillna(series)
    return result.dropna()


def net_income(accounts: pd.DataFrame) -> pd.Series:
    """Lucro dos controladores por exercício (consolidado quando não há a quebra)."""
    rows = accounts[accounts["code"].isin(NET_INCOME_CODES)]
    rows = rows.sort_values("code", key=lambda s: s.str.len(), ascending=False)
    return rows.drop_duplicates("period_end").set_index("period_end")["value"]


def reference_eps(table: pd.DataFrame) -> pd.Series:
    """Um LPA por exercício para estimar o nº total de ações: ON, senão ALL, senão o 1º."""
    preferred = {"ON": 0, "ALL": 1}
    t = table.assign(order=table["share_class"].map(preferred).fillna(2))
    return t.sort_values("order").drop_duplicates("period_end").set_index("period_end")["eps"]


def scale_check(implied_shares: float | None, reported_shares: float | None) -> str:
    """Compara ações implícitas (lucro ÷ LPA) com as reportadas na composição do capital."""
    if implied_shares is None or pd.isna(implied_shares) or not reported_shares:
        return "unverified"
    ratio = abs(implied_shares) / reported_shares
    if SCALE_OK[0] < ratio < SCALE_OK[1]:
        return "ok"
    if SCALE_THOUSANDS[0] < ratio < SCALE_THOUSANDS[1]:
        return "x1000"
    return "mismatch"


BVPS_PLAUSIBLE = (0.01, 2000)  # R$ de patrimônio por ação plausível para uma ação da B3


def scale_check_bvps(equity: float | None, reported_shares: float | None) -> str:
    """Verificação alternativa para empresas sem LPA: patrimônio por ação plausível?

    Com ações em milhares, o patrimônio por ação fica ~1000x maior que o real
    (dezenas de milhares de reais por ação), o que não existe na B3.
    """
    if equity is None or pd.isna(equity) or equity <= 0 or not reported_shares:
        return "unverified"
    bvps = equity / reported_shares
    low, high = BVPS_PLAUSIBLE
    if low <= bvps <= high:
        return "ok_bvps"
    if low <= bvps / 1000 <= high:
        return "x1000_bvps"
    return "unverified"


VERIFIED_SCALES = ("ok", "x1000", "ok_inferred", "x1000_inferred", "ok_bvps", "x1000_bvps")


def infer_unverified(checks: pd.Series) -> pd.Series:
    """Para uma empresa: se todos os anos verificados concordam, estende aos não verificados."""
    verified = set(checks[checks.isin(["ok", "x1000"])])
    if len(verified) != 1:
        return checks
    inferred = f"{verified.pop()}_inferred"
    return checks.where(checks != "unverified", inferred)
