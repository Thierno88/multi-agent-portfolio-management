"""Perfil do usuário: apetite ao risco e objetivo de investimento.

Lido de user_profile.json (raiz do projeto). Usado pelos agentes como contexto:
- risk_profile (conservador | moderado | arrojado) escolhe as regras de Graham
  do agente fundamentalista e, depois, guiará o agente master;
- objective (renda | crescimento | equilibrado) diz o que o usuário busca
  (dividendos, valorização ou os dois) e é considerado na interpretação.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from portfolio_agents import config

OBJECTIVE_DESCRIPTION = {
    "renda": "income: values a steady, growing dividend stream",
    "crescimento": "growth: values earnings growth and price appreciation over dividends",
    "equilibrado": "balanced: values both dividends and growth",
}
RISK_DESCRIPTION = {
    "conservador": "conservative: low risk appetite, strict Graham defensive-investor rules",
    "moderado": "moderate: medium risk appetite, intermediate rules",
    "arrojado": "aggressive: high risk appetite, Graham enterprising-investor rules with "
                "more tolerant valuation",
}


@dataclass(frozen=True)
class UserProfile:
    risk_profile: str = config.DEFAULT_RISK_PROFILE
    objective: str = "equilibrado"
    notes: str = ""

    def __post_init__(self):
        if self.risk_profile not in config.RISK_PROFILES:
            raise ValueError(f"risk_profile inválido: {self.risk_profile!r} "
                             f"(use {', '.join(config.RISK_PROFILES)})")
        if self.objective not in config.INVESTMENT_OBJECTIVES:
            raise ValueError(f"objective inválido: {self.objective!r} "
                             f"(use {', '.join(config.INVESTMENT_OBJECTIVES)})")

    def as_prompt_lines(self) -> dict[str, str]:
        """Linhas de contexto enviadas ao LLM na primeira mensagem."""
        lines = {
            "Investor risk profile": RISK_DESCRIPTION[self.risk_profile],
            "Investor objective": OBJECTIVE_DESCRIPTION[self.objective],
        }
        if self.notes.strip():
            lines["Investor notes"] = self.notes.strip()
        return lines

    def to_dict(self) -> dict:
        return asdict(self)


def load(path: Path | None = None) -> UserProfile:
    """Lê o perfil do arquivo; sem arquivo, usa o padrão (conservador, equilibrado)."""
    path = Path(path or config.USER_PROFILE_PATH)
    if not path.exists():
        return UserProfile()
    data = json.loads(path.read_text(encoding="utf-8"))
    return UserProfile(**{k: v for k, v in data.items() if not k.startswith("_")})
