"""Contrato de saída comum a todos os agentes, e o do master (que o estende).

`details` é opcional e específico de cada agente (ex.: notícias classificadas do
agente de sentimento). É preenchido pelo código, nunca pelo LLM: fica fora do
AGENT_OUTPUT_SCHEMA.

MasterDecision é um AgentOutput com campos a mais (horizonte, riscos, divergências,
encaixe no perfil); `action` (comprar / manter / vender) e `agent_views` são
preenchidos pelo código.
"""

from dataclasses import asdict, dataclass, field

SIGNALS = ("buy", "hold", "sell")
ACTIONS = {"buy": "comprar", "hold": "manter", "sell": "vender"}
HORIZONS = ("curto", "medio", "longo")


@dataclass
class Evidence:
    source: str
    date: str
    content: str


@dataclass
class AgentOutput:
    ticker: str
    as_of_date: str
    signal: str
    confidence: float
    rationale: str
    evidence: list[Evidence] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.signal not in SIGNALS:
            raise ValueError(f"signal inválido: {self.signal!r}")
        if not 0 <= self.confidence <= 1:
            raise ValueError(f"confidence fora de [0, 1]: {self.confidence}")
        self.evidence = [
            e if isinstance(e, Evidence) else Evidence(**e) for e in self.evidence
        ]

    def to_dict(self) -> dict:
        return asdict(self)


# Schema JSON para saída estruturada do LLM.
AGENT_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "as_of_date": {"type": "string"},
        "signal": {"type": "string", "enum": list(SIGNALS)},
        "confidence": {"type": "number"},
        "rationale": {"type": "string"},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "date": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["source", "date", "content"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["ticker", "as_of_date", "signal", "confidence", "rationale", "evidence"],
    "additionalProperties": False,
}


@dataclass
class MasterDecision(AgentOutput):
    horizon: str = "medio"
    key_risks: list[str] = field(default_factory=list)
    divergences: list[str] = field(default_factory=list)
    profile_fit: str = ""
    action: str = ""                                        # derivado de signal
    agent_views: list[dict] = field(default_factory=list)   # preenchido pelo código

    def __post_init__(self):
        super().__post_init__()
        if self.horizon not in HORIZONS:
            raise ValueError(f"horizon inválido: {self.horizon!r}")
        self.action = ACTIONS[self.signal]


_MASTER_EXTRA = {
    "horizon": {"type": "string", "enum": list(HORIZONS)},
    "key_risks": {"type": "array", "items": {"type": "string"}},
    "divergences": {"type": "array", "items": {"type": "string"}},
    "profile_fit": {"type": "string"},
}
MASTER_OUTPUT_SCHEMA = {
    **AGENT_OUTPUT_SCHEMA,
    "properties": {**AGENT_OUTPUT_SCHEMA["properties"], **_MASTER_EXTRA},
    "required": AGENT_OUTPUT_SCHEMA["required"] + list(_MASTER_EXTRA),
}
