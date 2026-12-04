# Agente fundamentalista

Analisa uma ação da B3 com os critérios de **Benjamin Graham** (*O Investidor
Inteligente*), com limites ajustados ao **perfil de risco do usuário**, e devolve
`buy | hold | sell` no contrato comum dos agentes. Horizonte: 6 a 12 meses.

## Arquitetura

```
main.py ── user_profile.json (risco + objetivo)
  └─► agents/fundamental.py   prompt + rubrica; analyze() / analyze_many()
        └─► agents/base.py     loop: API -> ferramentas -> API -> JSON do contrato   (LLM)
              └─► tools/fundamental.py   3 ferramentas; as_of e perfil injetados    ─┐
                    ├─► graham.py        5 critérios por perfil + placar por grupo   │ Python
                    ├─► fundamentals.py  tabela anual + indicadores (matemática pura)│ determinístico
                    ├─► data/store.py    consultas point-in-time à base SQLite       │
                    └─► data/quotes.py   preço de decisão (abertura / live)         ─┘
```

O LLM só aparece no topo. Tudo abaixo de `tools/` é determinístico e testável.

## Perfil do usuário (`user_profile.json`, `portfolio_agents/user_profile.py`)

```json
{"risk_profile": "conservador", "objective": "equilibrado", "notes": ""}
```

| Campo | Valores | Efeito |
|---|---|---|
| `risk_profile` | conservador, moderado, arrojado | Escolhe os **limites** do checklist (injetado na ferramenta, o LLM não escolhe) e é informado ao LLM |
| `objective` | renda, crescimento, equilibrado | Informado ao LLM: "renda" pesa dividendos, "crescimento" pesa crescimento do LPA; só desempata casos limítrofes |
| `notes` | texto livre | Contexto extra para o LLM |

O mesmo perfil vai ser usado pelo agente master (ver `docs/migracao_assistente.md`).

## Os 5 critérios por perfil (`graham.py`, `config.GRAHAM_PROFILES`)

| Critério | Conservador | Moderado | Arrojado |
|---|---|---|---|
| size | no universo top 50 | idem | idem |
| earnings_stability | lucro em 10 anos | lucro em 7 anos | lucro em 5 anos |
| eps_growth | média 3 anos: +1/3 em 10 anos | média 2 anos: +20% em 7 anos | LPA do último ano > LPA de 5 anos antes |
| pe_ratio (P/L sobre LPA médio de 3 anos) | ≤ máx(1,0 / Selic; 10) | ≤ máx(1,25 / Selic; 12) | ≤ máx(1,5 / Selic; 15) |
| pb_ratio | P/VP ≤ 1,5 ou P/L×P/VP ≤ 1,5/Selic | P/VP ≤ 2,0 ou ≤ 2,5/Selic | P/VP ≤ 2,5 ou ≤ 3,75/Selic |

**De onde vêm os limites:**
- **Conservador** = investidor **defensivo** do livro (cap. 14), com o P/L 15 e o 22,5
  adaptados à Selic (15 ≈ 1/juros da época; 22,5 = 1,5 × 15).
- **Arrojado** = critérios de histórico do investidor **empreendedor** (cap. 15: sem
  prejuízo em 5 anos; lucro maior que o de anos antes). O preço (P/L e P/VP mais tolerantes) é
  **adaptação do projeto**: o livro usa P/VP ≤ 1,2 para o empreendedor, pensado para
  "pechinchas", não para apetite a risco.
- **Moderado** = meio-termo entre os dois (adaptação do projeto).

**Adaptação ao mercado brasileiro (03/12/2026).** A régua já não é a do livro (8 critérios):
- **Critérios de balanço removidos** (liquidez corrente ≥ 2,0 / 1,75 / 1,5 e dívida LP ≤ 100% /
  105% / 110% do capital de giro). Foram pensados para a indústria americana, com pouca dívida;
  nos cenários de avaliação (gabarito ADR) reprovavam ~75% das grandes da B3, de capital
  intensivo (elétricas, telecom, saneamento, commodities). Afrouxar não bastou: com o limite de
  dívida em 150%, ainda reprovava 72%, porque o capital de giro dessas empresas é pequeno ou
  **negativo** (o limite fica ≤ 0 e qualquer dívida reprova) — o problema é a fórmula, não o
  número. Alavancagem e liquidez seguem como **contexto** no snapshot (dívida líquida / EBITDA,
  liquidez corrente), fora do checklist.
- **Piso no limite de P/L** (`pe_floor`, `graham.pe_limit`). Graham ligava o P/L aos juros de
  **longo prazo**; a Selic é taxa de curto prazo e passou longos períodos em 10–15%, o que dava
  limites de P/L de 8 a 12 e reprovava quase o mercado todo nos ciclos de juros altos. Com
  Selic baixa, o limite continua seguindo os juros.
- **Critério de dividendos (`dividend_record`) removido.** A Lei das S.A. obriga a distribuir
  um dividendo mínimo quando há lucro: o critério passava em ~94% dos cenários e não mudava
  nenhuma decisão (simulação de 26/11/2026). Quem não paga já reprova em `earnings_stability`.
  O objetivo "renda" passa a olhar o `dividend_yield` do snapshot.
- A rubrica ficou com dois grupos (quality e price). Com dividendos quase sempre passando,
  "quality ≥ 2 de 3" equivalia a "≥ 1 dos outros 2".
- **Efeito medido** (706 cenários ADR 2018–2026, simulação sem API; `docs/avaliacao.md`):
  fundamentalista sozinho de kappa −0,01 (régua original, LLM) para **+0,16**; sistema de
  +0,03 para +0,05; separação buy × sell pelo KS de D = 0,05 para **D = 0,33**. A melhora se
  concentra em 2024–2026. A calibração abaixo é da régua antiga.

Status de cada critério: `pass`, `fail`, `insufficient_data` (falta dado — nunca
reprova) ou `not_applicable` (financeiras). LPA ajustado por desdobramentos.

## Placar por grupo e rubrica

O checklist agrupa os critérios (`summary.groups`):

| Grupo | Critérios |
|---|---|
| quality | earnings_stability, eps_growth |
| price | pe_ratio, pb_ratio |

Rubrica do prompt (o LLM segue; pode desviar só com motivo explícito nos dados):
- **buy:** pe_ratio passa E ≥ 1 critério de price passa E quality ≥ 1;
- **sell:** nenhum critério de price passa E nenhum de quality passa;
- **hold:** o resto.

**Calibração da régua antiga** (antes de 03/12/2026; rubrica aplicada em Python a todo o universo elegível, sem LLM):

| Data | Conservador (buy/hold/sell) | Moderado | Arrojado |
|---|---|---|---|
| 03/06/2019 | 1 / 11 / 13 | 4 / 12 / 9 | 5 / 13 / 7 |
| 01/06/2021 | 0 / 14 / 12 | 4 / 12 / 10 | 8 / 13 / 5 |
| 03/06/2024 | 1 / 20 / 12 | 4 / 18 / 11 | 11 / 16 / 6 |

Quanto maior o apetite ao risco, mais `buy` e menos `sell`. O conservador quase nunca
compra — é o Graham defensivo, que o próprio autor dizia ser seletivo.

Uma versão anterior da rubrica (todos os critérios de preço + estabilidade + dívida)
dava `buy` em praticamente nenhuma ação e o LLM respondia sempre `hold`; por isso a
troca para grupos.

**Confiança:** o prompt traz uma escala explícita (0,80–0,95 rubrica com folga;
0,60–0,80 rubrica atendida com algo limítrofe; 0,40–0,60 sinais mistos; 0,20–0,40
pouco dado ou financeira), para evitar que o modelo responda sempre o mesmo valor.

## Uma análise passo a passo

1. `analyze("WEGE3", 2024-06-03, profile=...)` monta a 1ª mensagem: ticker, data,
   perfil de risco, objetivo e pedido do usuário.
2. **Chamada 1:** o LLM pede `get_graham_checklist` e `get_fundamental_snapshot`.
3. `run_tool` executa em Python, injetando a data e o perfil. `load_context()` reúne só o
   que era público antes da data: balanços (até o DFP 2023), LPA da classe do ticker
   ajustado por splits, dividendos, Selic e faixa de 10 anos, preço de decisão (abertura
   do dia) e patrimônio por ação.
4. `graham.evaluate(inputs, perfil)` aplica os 5 critérios; `fundamentals.indicators()`
   calcula o resto.
5. **Chamada 2:** o LLM aplica a rubrica e responde o contrato (formato forçado pelo schema).
6. `AgentOutput` valida; ticker e data são sobrescritos pelo código.

## As 3 ferramentas (`tools/fundamental.py`)

| Ferramenta | Conteúdo |
|---|---|
| `get_graham_checklist` | perfil, empresa, preço de decisão, último balanço, contexto da Selic (taxa, percentil em 10 anos, limites do perfil), 5 critérios, placar geral e por grupo |
| `get_fundamental_snapshot` | valuation, rentabilidade, crescimento, balanço, caixa. Financeiras: só LPA, P/L e dividendos |
| `get_financial_history` | até 10 exercícios das linhas principais |

## Descarte de tickers

`analyze_many` testa cada ticker antes de chamar o LLM (`check_ticker`): sem empresa,
sem balanço publicado ou sem preço → descartado, sem custo de API.

## Execuções reais (Haiku, 03/06/2024)

Por perfil (objetivo equilibrado):

| Ticker | Conservador | Moderado | Arrojado |
|---|---|---|---|
| KLBN11 | BUY 60% | BUY 62% | BUY 60% |
| CSAN3 | HOLD 45% | BUY 55% | BUY 60% |
| LREN3 | HOLD 60% | HOLD 60% | BUY 65% |
| WEGE3 | HOLD 65% | HOLD 65% | HOLD 62% |
| PETR4 | SELL 65% | SELL 65% | BUY 70% |

Custo: US$ 0,022 por 15 análises (30 chamadas).

## Testes

`tests/test_fundamentals.py`, `test_graham.py` (inclui perfis e grupos),
`test_quotes.py`, `test_fundamental_tools.py` (banco sintético; perfil muda os
limites), `test_fundamental_agent.py` (LLM falso; data e perfil injetados),
`test_user_profile.py`. Nenhum acessa internet ou API.
