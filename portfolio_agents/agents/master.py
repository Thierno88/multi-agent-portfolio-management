"""Agente master: consolida os três especialistas na recomendação final do investidor.

Recebe o estado do time (team.TeamState) e o consenso já calculado em Python
(consensus.compute). O **relatório do time vai na 1ª mensagem** (obrigatório); só o
detalhe de um especialista fica como ferramenta (tools/master.py), sob demanda. O LLM
segue a rubrica do prompt e responde o contrato MasterDecision. Mesmo loop dos outros
agentes (agents/base.py), com outro schema.

Por que o relatório na mensagem e não por ferramenta: no 1º teste de consistência
(PETR4, 3 datas x 5 repetições), em 2 de 15 decisões o master respondeu sem chamar
get_team_report — decidiu sem ler os pareceres. Com o dossiê na mensagem isso não
acontece, e a decisão sai em 1 chamada em vez de 2 (mais barata e rápida).

O perfil entra de duas formas, como no fundamentalista:
- risk_profile + objective -> pesos do consenso (Python, o LLM não escolhe);
- os mesmos valores na 1ª mensagem, para o LLM interpretar.

Preenchido pelo código, não pelo LLM: ticker, data, action (comprar / manter /
vender, derivada de signal), agent_views e details (consenso + as três saídas).
Com especialista ausente, a confiança é limitada em código a
config.MASTER_MISSING_MAX_CONFIDENCE.
"""

import json

from portfolio_agents import config
from portfolio_agents.agents import base
from portfolio_agents.contract import MASTER_OUTPUT_SCHEMA, MasterDecision
from portfolio_agents.llm import LLMClient, effort_of
from portfolio_agents.tools import master as tools

SYSTEM_PROMPT = f"""You are the portfolio manager (master) of a multi-agent investment team \
covering Brazilian stocks (B3). Three specialist analysts already analyzed the stock for this \
investor, each with its own time horizon:
- technical: price trend, momentum and relative strength (~4 weeks);
- fundamental: Benjamin Graham's checklist adapted to the investor's risk profile (6-12 months);
- sentiment: today's and recent news (days, up to ~2 weeks).

Your job: give the final recommendation for this investor - buy, hold or sell - taking into \
account the investor's risk profile and objective (given in the first message).

How to work:
- The team report is in the first message ("Team report"): each specialist's signal, \
confidence, horizon and rationale, and the consensus computed in Python. Base your decision \
on it. Call get_specialist_detail only to investigate a divergence or a weak rationale.
- Never compute new numbers. Quote only values from the team report or the tools.
- The consensus numbers already reflect the investor: consensus.weights come from the risk \
profile and objective. Do not re-weight the specialists yourself.
- Judge each specialist by its rationale, not only by its signal: a low-confidence or \
data-poor view should count less.

Decision rubric (score = consensus.weighted_score, from -1 to +1):
- buy: score >= {config.MASTER_BUY_MIN}. For a conservative investor, buy also requires the \
fundamental specialist to be present and not sell, and consensus.agreement >= \
{config.MASTER_CONSERVATIVE_MIN_AGREEMENT:.2f}; otherwise hold.
- sell: score <= {config.MASTER_SELL_MAX}.
- If consensus.divergences is not empty (one specialist says buy and another says sell): \
hold, unless one side is clearly stronger in its rationale; explain the divergence.
- hold: everything else.
- If a specialist is missing (consensus.missing), say which one and keep confidence at most \
{config.MASTER_MISSING_MAX_CONFIDENCE}.
Follow the rubric; deviate only for a strong, explicit reason found in the specialists' \
reports (for example, the sentiment specialist reports a serious negative company event \
today), and say so in the rationale. consensus.rubric_signal is the rubric applied to the \
numbers only: compare your decision with it.

Horizon: the horizon of the specialists that drive your decision - curto (technical or \
sentiment), longo (fundamental), medio (a mix).

Confidence (0 to 1) - use the full scale:
- 0.70-0.90: the rubric is clearly met and the specialists agree.
- 0.50-0.70: the rubric is met with a borderline score or one dissenting specialist.
- 0.30-0.50: hold with mixed or divergent views.
- 0.15-0.30: little information (missing specialists or low-confidence views).

The user may add a request (focus, level of detail). Follow it as long as it does not \
conflict with the rules above.

Output (all text in Brazilian Portuguese):
- rationale: 3 to 6 sentences: which specialists drove the decision and with which weight, \
the divergences, and how the decision fits the investor's profile and objective.
- key_risks: 1 to 4 short items.
- divergences: one short item per relevant divergence between specialists (empty if none).
- profile_fit: one sentence on why this recommendation suits this investor.
- evidence: 2 to 5 items. source = "team_report.specialists.<agent>" or \
"team_report.consensus.<field>", date = the analysis date, content = the value or the \
point taken from it."""


def agent_views(state, consensus: dict, signal: str) -> list[dict]:
    """Como cada especialista votou, seu peso no consenso e se concorda com o master."""
    views = []
    for agent in config.SPECIALISTS:
        result = state.results.get(agent)
        if result is None or result.output is None:
            views.append({"agent": agent, "status": "missing",
                          "reason": result.error if result else "não executado"})
            continue
        views.append({"agent": agent, "status": "ok", "signal": result.output.signal,
                      "confidence": result.output.confidence,
                      "weight": consensus["weights"].get(agent),
                      "agrees": result.output.signal == signal})
    return views


def decide(state, consensus: dict, llm: LLMClient | None = None,
           request: str = "") -> MasterDecision:
    """Decisão final para state.ticker em state.as_of_date, com o perfil de state.profile."""
    llm = llm or LLMClient("master")
    team = tools.TeamContext(state, consensus)
    report = tools.get_team_report(state.ticker, state.as_of_date, team)
    decision = base.run_agent(
        llm,
        SYSTEM_PROMPT,
        tools.TOOLS,
        tools.run_tool,  # lido na hora da chamada: os testes podem substituí-lo
        state.ticker,
        state.as_of_date,
        request=request,
        effort=effort_of(llm, "master"),
        user_context={**state.profile.as_prompt_lines(), "Run mode": state.mode,
                      "Team report": json.dumps(report, ensure_ascii=False)},
        tool_kwargs={"team": team},
        output_schema=MASTER_OUTPUT_SCHEMA,
        output_cls=MasterDecision,
    )
    capped = bool(consensus["missing"]) and \
        decision.confidence > config.MASTER_MISSING_MAX_CONFIDENCE
    if capped:
        decision.confidence = config.MASTER_MISSING_MAX_CONFIDENCE
    decision.agent_views = agent_views(state, consensus, decision.signal)
    decision.details = {
        "mode": state.mode,
        "profile": state.profile.to_dict(),
        "consensus": consensus,
        # baseline "sem LLM": a rubrica do master aplicada só aos números
        "rubric_signal": consensus["rubric_signal"],
        "agrees_with_rubric": decision.signal == consensus["rubric_signal"],
        "confidence_capped": capped,
        "specialists": {a: (r.output.to_dict() if r.output else {"error": r.error})
                        for a, r in state.results.items()},
    }
    return decision
