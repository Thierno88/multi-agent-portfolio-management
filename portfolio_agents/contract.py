"""Contrato de saída comum a todos os agentes.

`details` é opcional e específico de cada agente (ex.: notícias classificadas do
agente de sentimento). É preenchido pelo código, nunca pelo LLM: fica fora do
AGENT_OUTPUT_SCHEMA.
"""

from dataclasses import asdict, dataclass, field

SIGNALS = ("buy", "hold", "sell")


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
