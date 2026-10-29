# Agente master e orquestrador

**Status:** v1 implementada em 26/10/2026 (padrão de comunicação sequencial / hub-and-spoke).
v2 (agente como ferramenta) e v3 (debate) ficam como experimentos da avaliação
(`docs/avaliacao.md`). É o entregável 1 do escopo: o modelo rodando com as recomendações.

## Ideia

Um **orquestrador** em Python roda os três especialistas por ticker e reúne as saídas num
**estado compartilhado**; o Python calcula o **consenso** (votos, pesos por perfil,
divergência); o LLM master lê esse dossiê por ferramentas e dá a recomendação final —
**comprar, manter ou vender** — para o perfil e o objetivo do investidor. Mesmo padrão dos
outros agentes: Python calcula, LLM interpreta, parâmetros injetados pelo código, contrato
JSON, rubrica no prompt.

## Arquitetura

```
main.py  AGENT = "master", TICKERS, AS_OF_DATE, perfil
  └─► team.run_team()  — ORQUESTRADOR (Python)        um as_of_date, um modo (RUN_MODE), um run_id
        por ticker (tickers em sequência):
        ┌──────────── em paralelo (ThreadPoolExecutor, config.TEAM_PARALLEL) ────────────┐
        │ technical.analyze()   fundamental.analyze()   sentiment.analyze()             │
        │ cada um com o próprio LLMClient → custo e latência por agente                 │
        └──────────────────────────────┬─────────────────────────────────────────────────┘
                                       ▼
        TeamState  {SpecialistResult por agente: output | erro, custo, latência}
                                       ▼
        consensus.compute()            pesos, votos, score, acordo, divergências   Python
                                       ▼
        master.decide()                base.run_agent + tools/master.py            LLM
                                       ▼
        MasterDecision ──► outputs/recommendations/<as_of>/<run_id>.jsonl
```

Padrão **hub-and-spoke** com **estado compartilhado** (blackboard): especialistas isolados, o
master é o único que vê todos.

| Componente | Papel | Porquê computacional |
|---|---|---|
| `team.py` | Roda especialistas, monta `TeamState`, chama consenso e master, grava o registro | Separa orquestração de raciocínio; sem LLM, testável com especialistas falsos (`SPECIALIST_RUNNERS`) |
| `consensus.py` | Pesos, votos, score, acordo, divergências, `rubric_signal` | LLM não calcula números; `rubric_signal` é a **baseline sem LLM** da ablação |
| `tools/master.py` | `get_team_report`, `get_specialist_detail` | O master puxa o detalhe que quiser (menos tokens que tudo no prompt) |
| `agents/master.py` | Prompt + rubrica + `decide()` | Reaproveita o loop de `agents/base.py` com outro schema |
| `contract.py` | `MasterDecision` (estende `AgentOutput`) + `MASTER_OUTPUT_SCHEMA` | Compatível com o contrato comum |

**Paralelismo:** os especialistas são independentes e limitados por rede; rodam em threads
(cada um com seu cliente). Os tickers rodam em sequência (a conexão SQLite do
fundamentalista nunca é usada por duas threads ao mesmo tempo). `TEAM_PARALLEL = False`
roda em sequência — para medir o ganho de latência.

**Um modo para o time:** `config.RUN_MODE` (`live` | `backtest`); `PRICE_MODE` e `NEWS_MODE`
herdam dele, então preço de decisão e notícias usam o mesmo instante.

**Falhas:** especialista com erro ou descartado (ex.: fundamentalista sem balanço) vira
`missing` com o motivo e o master decide sem ele; sem nenhum especialista, o ticker é
descartado sem chamar o master; erro no master num ticker não interrompe os demais.

## Consenso (`consensus.py`)

| Métrica | Definição |
|---|---|
| `weights` | peso do perfil × ajuste do objetivo, renormalizado entre os que responderam |
| `votes` | quantos buy / hold / sell |
| `weighted_score` | `Σ peso × confiança × s / Σ peso`, s = +1 / 0 / −1; entre −1 e +1 |
| `majority_signal`, `agreement` | sinal da maioria (None em empate) e fração que o acompanha |
| `divergences` | pares buy vs. sell |
| `missing` | especialistas sem resultado |
| `rubric_signal` | a rubrica do master aplicada só aos números |

A confiança só **escala** o voto; um hold ocupa seu peso com valor 0. (Uma primeira versão
com a confiança também no denominador fazia um único buy dominar o score quando os outros
eram holds de baixa confiança: 1 buy a 60% + 1 hold a 40% dava +0,65; agora dá +0,30.)

Pesos (`config.MASTER_AGENT_WEIGHTS`, definidos antes de ver resultados):

| Perfil | Técnico | Fundamentalista | Sentimento |
|---|---|---|---|
| conservador | 0,25 | 0,55 | 0,20 |
| moderado | 0,33 | 0,40 | 0,27 |
| arrojado | 0,40 | 0,25 | 0,35 |

Objetivo (`MASTER_OBJECTIVE_ADJUST`, multiplica e renormaliza): renda → fundamentalista × 1,3;
crescimento → técnico e fundamentalista × 1,15; equilibrado → sem ajuste.

## Rubrica (prompt e `rubric_signal`; limites no `config`)

- buy: `weighted_score ≥ +0,30`; conservador também exige fundamentalista presente e ≠ sell
  e `agreement ≥ 2/3`, senão hold;
- sell: `weighted_score ≤ −0,30`;
- divergência (buy e sell ao mesmo tempo): hold, salvo se um lado for claramente mais forte
  na justificativa (só o LLM julga isso; `rubric_signal` dá hold);
- hold: o resto;
- especialista ausente: confiança ≤ 0,6 — **aplicado em código** (`details.confidence_capped`).
O LLM pode desviar com motivo explícito; `details.agrees_with_rubric` registra se seguiu.

## Dossiê do time (`tools/master.py`)

| Item | Como chega ao master | Conteúdo |
|---|---|---|
| **Relatório do time** (`get_team_report`) | **Na 1ª mensagem**, montado pelo código (obrigatório) | Por especialista: `signal`, `confidence`, horizonte, `rationale` (ou `missing` + motivo); do sentimento, também os saldos e até 3 notícias da empresa de hoje. Mais o perfil e o consenso inteiro |
| `get_specialist_detail(ticker, agent)` | Ferramenta, sob demanda | Evidências e `details` completos de um especialista (sem links, cache e custo) |

Estado, perfil e data são injetados por `run_tool` (`tool_kwargs={"team": ...}`).

**Por que o relatório deixou de ser ferramenta (26/10/2026):** no 1º teste de consistência
(PETR4, 3 datas × 5 repetições), em **2 de 15 decisões o master respondeu sem chamar
`get_team_report`** — decidiu sem ler os pareceres (identificado pelos logs: 1 chamada e
custo ~4× menor). Com o relatório na 1ª mensagem, ler os dados deixa de depender do LLM, e a
decisão sai em 1 chamada em vez de 2 (mais barata e rápida). O detalhe continua sob demanda.

## Contrato (`MasterDecision`)

O LLM preenche (schema forçado): `signal`, `confidence`, `rationale`, `horizon`
(curto / medio / longo), `key_risks`, `divergences`, `profile_fit`, `evidence`.

O código preenche: `ticker`, `as_of_date`, `action` (buy → comprar, hold → manter,
sell → vender), `agent_views` (sinal, confiança, peso e se concorda, por especialista) e
`details`: `mode`, `profile`, `consensus`, `rubric_signal`, `agrees_with_rubric`,
`confidence_capped`, `specialists` (as três saídas completas), `cost` e `latency_s` por
agente, `run_id`. Cada linha do registro é **autocontida** — permite repetir só o master sobre
os mesmos pareceres nos experimentos.

## Logs e custo

Os quatro agentes de uma execução compartilham o `run_id`:
`logs/<data>/<run_id>_<agente>.jsonl` (todo prompt, resposta, tokens e custo).

Primeira execução real (26/10/2026, live, PETR4, perfil conservador, tudo em Haiku 5.5):

| | Técnico | Fundamentalista | Sentimento | Master | Total |
|---|---|---|---|---|---|
| Sinal | hold 50% | sell 70% | hold 45% | **sell 60%** (vender) | |
| Custo (US$) | 0,0009 | 0,0014 | 0,0026 | 0,0012 | **0,0062** (9 chamadas) |
| Latência | | | | 12,5 s | **37,9 s** (especialistas em paralelo: 25,4 s) |

Consenso: score −0,385, acordo 0,667, `rubric_signal` = sell (o master seguiu a rubrica).

Trocar o modelo do master: `config.AGENT_LLM["master"]` (ex.: `claude-sonnet-5-5`).

## Padrões de comunicação (comparados na avaliação)

| Versão | Padrão | Como | Custo extra |
|---|---|---|---|
| **v1 (implementada)** | Sequencial / hub-and-spoke | Especialistas independentes; master lê o estado compartilhado | — |
| v2 | Agente como ferramenta | Master chama `ask_specialist(agent, pergunta)` (limite de N consultas) | +1–2 chamadas, só na dúvida |
| v3 | Debate | Com divergência, cada especialista vê os outros e pode revisar em 1 rodada (inspirado no TradingAgents) | +3 chamadas por rodada |

## Hipótese em estudo: master hierárquico (29/10/2026, não implementado)

Hoje o master faz uma **média ponderada** dos três votos (o fundamentalista pesa 0,40 no
moderado). A proposta separa duas perguntas:

```
Fundamentalista   ──► AÇÃO     comprar / manter / vender     ← comparada com o gabarito
Técnico + Sentim. ──► MOMENTO  agora / aguardar              ← extra para o usuário
                      (veto possível: notícia grave hoje rebaixa comprar → manter)
```

- **Porquê computacional:** os especialistas têm horizontes diferentes (fundamentalista
  6–12 meses; técnico ~4 semanas; sentimento dias). Somar votos de horizontes diferentes
  numa só nota mistura perguntas diferentes. Já o gabarito (consenso de analistas, 12 meses)
  responde só à de longo prazo.
- **O perfil** continua mudando os limites de Graham e passaria a definir o peso do momento
  (o arrojado entra com momento neutro; o conservador espera momento favorável).
- **O que mudaria:**
  - `config.MASTER_ARCHITECTURE = "weighted" | "hierarchical"` (chave de ablação);
  - em `consensus.py`, a ação pelo fundamentalista e um `timing_score` em Python;
  - um campo `timing` no `MasterDecision`;
  - a rubrica nova no prompt;
  - exibir "ação" e "momento" no `app.py` e no `main.py`;
  - a avaliação compara só a ação. Os especialistas não mudam.
- **Evidência até agora** (`docs/avaliacao.md`, "Simulação: só o fundamentalista"): usar só
  o fundamentalista melhora pouco a concordância com o gabarito (kappa ≈ 0). A distância
  maior vem da régua de Graham, então esta hipótese deve andar junto com a H2 (régua do
  fundamentalista).
- Em aberto:
  - o sentimento pode vetar um comprar, ou só afeta o momento?
  - `timing` vira campo do contrato ou fica só no texto?

## Testes

`test_consensus.py` (pesos, objetivo, redistribuição, score, maioria, divergência, rubrica
por perfil), `test_team.py` (especialistas falsos: `missing`, paralelo vs. sequencial,
registro JSONL, descarte, erro no master), `test_master_tools.py` (dossiê, resumo do
sentimento, injeção do estado), `test_master_agent.py` (LLM falso: schema próprio, campos do
código, limite de confiança), `test_contract.py` (`MasterDecision`).

## Decisões tomadas

- Ação final só **comprar / manter / vender** (sem posição do usuário; "manter" e "não
  comprar" são o mesmo estado).
- v1 primeiro; v2/v3 como experimentos.
- Master em Haiku 5.5 por enquanto (trocável no `config`).
- `RUN_MODE` único para o time.
- Pesos e limites das tabelas acima como ponto de partida (calibrar com os experimentos).
