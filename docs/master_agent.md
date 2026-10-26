# Agente master (planejado)

**Status:** planejamento (20/10/2026), **não implementado**; decisões em aberto no fim.
É o entregável 1 do escopo de avaliação (`docs/avaliacao.md`).

## Ideia

Um **orquestrador** em Python roda os três especialistas por ticker e reúne as saídas num
**estado compartilhado**; o Python calcula o **consenso** (votos, pesos por perfil,
divergência); o LLM master lê esse dossiê por ferramentas e toma a decisão final para o
perfil e o objetivo do investidor. Mesmo padrão dos outros agentes: Python calcula, LLM
interpreta, parâmetros injetados pelo código, contrato JSON, rubrica no prompt.

## Arquitetura

```
main.py (TICKERS, perfil)
  └─► team.py  — ORQUESTRADOR (Python)                          um as_of_date, um modo, um run_id
        ├─► technical.analyze()      ─┐
        ├─► fundamental.analyze()     ├─► AgentOutput ×3 ──► TeamState (estado compartilhado, JSON)
        ├─► sentiment.analyze()      ─┘                         │
        │                                                       ▼
        ├─► consensus.py — agregação pura (votos, pesos por perfil, divergência)   Python
        └─► agents/master.py — base.run_agent()                                    LLM
              └─► tools/master.py   get_team_report / get_specialist_detail
                                    (as_of, perfil e estado injetados)
                    ▼
              MasterDecision (contrato do master) ──► registro JSONL
```

Padrão **hub-and-spoke** com **estado compartilhado** (blackboard): especialistas isolados,
o master é o único que vê todos.

| Componente | Papel | Porquê computacional |
|---|---|---|
| `team.py` | Roda especialistas, monta `TeamState`, chama o master, grava o registro | Separa orquestração de raciocínio; fluxo determinístico e testável sem LLM |
| `consensus.py` | Votos, score ponderado, divergência | LLM não calcula números; serve de **baseline** de ablação |
| `tools/master.py` | Dossiê sob demanda | O master puxa o detalhe que quiser (menos tokens que tudo no prompt) |
| `agents/master.py` | Prompt + rubrica por perfil + `base.run_agent` | Reaproveita o loop de tool calling dos outros agentes |

## Entradas do master

- `get_team_report(ticker)` (primeiro): por especialista `signal`, `confidence`, `rationale`,
  **horizonte** (técnico ~4 semanas, fundamentalista 6–12 meses, sentimento dias–2 semanas),
  resumo do `details` (sentimento: `net_weighted`, `net_today`, notícias graves — não a lista
  inteira), o consenso calculado e os especialistas ausentes.
- `get_specialist_detail(agent)`: evidências e `details` completos de um especialista.
- Perfil: `risk_profile` e `objective` na 1ª mensagem e **injetados** nas ferramentas (definem
  os pesos do consenso; o LLM não escolhe).

## Consenso (`consensus.py`, matemática pura)

| Métrica | Definição |
|---|---|
| `votes` | quantos buy / hold / sell |
| `weighted_score` | `Σ peso × confiança × s / Σ peso × confiança`, s = +1/0/−1 |
| `agreement` | fração dos especialistas com o sinal da maioria |
| `divergence` | há buy e sell ao mesmo tempo? qual par diverge? |
| `missing` | agentes sem resultado (peso redistribuído) |

Pesos por perfil (`config.MASTER_AGENT_WEIGHTS`, definidos antes de ver resultados; ponto de
partida a confirmar):

| Perfil | Técnico | Fundamentalista | Sentimento |
|---|---|---|---|
| conservador | 0,25 | 0,55 | 0,20 |
| moderado | 0,33 | 0,40 | 0,27 |
| arrojado | 0,40 | 0,25 | 0,35 |

O objetivo ajusta: "renda" puxa o fundamentalista; "crescimento", técnico e fundamentalista.

## Rubrica (prompt; limites no `config`)

- Base: `weighted_score` ≥ +0,30 → buy; ≤ −0,30 → sell (limites podem variar por perfil).
- conservador: buy exige fundamentalista ≠ sell e `agreement` ≥ 2/3; na dúvida, hold.
- arrojado: aceita buy com técnico + sentimento a favor, mesmo com fundamentalista em hold.
- divergência forte (buy e sell juntos): hold, confiança limitada, divergência explicada.
- especialista ausente: confiança limitada (ex.: ≤ 0,6) e aviso no `rationale`.
- Pode desviar com motivo explícito; "consenso em Python vs. master LLM" é uma ablação.

## Contrato

Compatível com o contrato comum + campos próprios (schema próprio):
`ticker`, `as_of_date`, `signal`, `confidence`, `rationale`, `horizon`,
`agent_views[{agent, signal, confidence, weight, agrees}]`, `divergences`, `key_risks`,
`profile_fit`, `details{consensus, specialists, cost}`.
`ticker`, `as_of_date`, `weight` e `details` são preenchidos pelo código. `details.specialists`
guarda as três saídas completas: cada registro é autocontido para a avaliação.

## Padrões de comunicação (comparados na avaliação)

| Versão | Padrão | Como | Custo extra |
|---|---|---|---|
| v1 | Sequencial / hub-and-spoke | Especialistas independentes; master lê o estado compartilhado | — |
| v2 | Agente como ferramenta | Master chama `ask_specialist(agent, pergunta)` (limite de N consultas) | +1–2 chamadas, só na dúvida |
| v3 | Debate | Com divergência, cada especialista vê os outros e pode revisar em 1 rodada (inspirado no TradingAgents) | +3 chamadas por rodada |

## Engenharia

- **Modelos heterogêneos:** especialistas em Haiku, master em Sonnet/Opus
  (`config.AGENT_LLM["master"]`); comparação de modelos no master com os **mesmos** pareceres.
- **Paralelismo:** especialistas independentes e limitados por rede → `ThreadPoolExecutor`;
  latência por ticker ≈ a do especialista mais lento.
- **Um modo para o time:** hoje `PRICE_MODE = "backtest"` e `NEWS_MODE = "live"` diferem; o
  orquestrador deve impor **um modo** à execução inteira.
- **Falhas:** especialista sem resultado → master roda sem ele (`missing`); todos falham →
  ticker descartado.

Custo estimado por ticker: tudo Haiku ~US$ 0,007; especialistas Haiku + master Sonnet
~US$ 0,035; + master Opus ~US$ 0,07.

## Arquivos previstos

`portfolio_agents/team.py`, `consensus.py`, `tools/master.py`, `agents/master.py`;
`MasterDecision` em `contract.py`; `AGENT_LLM["master"]`, `MASTER_AGENT_WEIGHTS`, limites e
`TEAM_MODE` em `config.py`; `AGENT = "master"` no `main.py`; testes de `consensus`, `team`
(especialistas falsos) e `master` (LLM falso).
Ordem: consenso → orquestrador v1 → master v1 → registro → v2/v3 como experimentos.

## Decisões em aberto

1. Incluir no `user_profile.json` as ações que o usuário **já tem** ("vender" vs. "não
   comprar")? Recomendação: sim.
2. Começar pela v1 e deixar v2/v3 como experimentos? Recomendação: sim.
3. Modelo padrão do master: Sonnet 5.5 (Opus na comparação)? Recomendação: Sonnet.
4. Os pesos por perfil da tabela servem de ponto de partida?
5. Com o novo escopo: a saída final continua buy/hold/sell por ativo ou vira pesos de
   carteira? (ver `docs/avaliacao.md`).
