# Teste de 2 anos com gabarito dos ADRs (06/11/2026)

**Pergunta:** ao longo de 2 anos, a recomendação do sistema multiagente concorda com o
consenso dos analistas reconstruído a partir dos ratings datados dos ADRs?

**Resposta curta:** quase não, na classificação buy/hold/sell. A acurácia (46,7%) é igual à de
"sempre dizer hold" (47,2%), e o kappa fica em 0,06. **Na ordenação há sinal fraco e na
direção certa:** o score do sistema é maior quando os analistas dizem buy e menor quando
dizem sell (Spearman 0,33; KS buy × sell D = 0,39). O sistema "sabe para que lado", mas
comprime quase tudo em *hold* (88% das decisões).

## Desenho

| Item | Valor |
|---|---|
| Empresas | 11 com ADR e cobertura de corretoras: VALE3, PETR4, ITUB4, BBDC4, ABEV3, GGBR4, CSAN3, VIVT3, TIMS3, UGPA3, SANB11 |
| Datas | último dia útil de cada mês, nov/2024 a out/2026 (24 meses) |
| Cenários | 264 possíveis → **215 com gabarito** (49 sem 2 corretoras ativas) → **214 válidos** (1 erro) |
| Gabarito | para cada corretora, a última nota antes da data (até 12 meses); notas → 1..5; média → buy/hold/sell com as faixas de `labels.py`; ≥ 2 corretoras. Regras fixadas antes de rodar (`docs/avaliacao.md`) |
| Sistema | time completo (técnico, fundamentalista, sentimento + master), **tudo em Haiku 5.5 / effort low**, backtest (abertura do pregão; notícias até 10h) |
| Variante | `master_only`, 1 repetição (pareceres congelados para repetições e outros modelos) |
| Perfil | moderado / equilibrado |
| Execução | 4 threads (grupos de empresas), **18 min**, **US$ 0,85** (~US$ 0,004 por cenário) |

Arquivos: `per_scenario.csv` (uma linha por cenário), `summary.json`. Dados brutos fora do
Git em `evaluation/results/haiku-5-5-low/adr_2anos/` (`runs.jsonl`, `frozen/`,
`events.json` com os ratings congelados, `run_adr.py`).

## Resultados

### Concordância com o gabarito (214 cenários, 11 ações)

| Previsor | Acurácia | Acurácia balanceada | Kappa |
|---|---|---|---|
| **Sistema (master)** | **46,7%** (IC 95% por ação 29–63%; permutação por ação p = 0,04) | 44,5% | +0,06 |
| `rubric_signal` (consenso em Python, sem LLM no master) | 47,7% | 45,1% | +0,07 |
| Só o técnico | 41,1% | 37,4% | +0,02 |
| Só o fundamentalista | 42,1% | 42,9% | +0,04 |
| Só o sentimento | 46,7% | 33,3% | +0,04 |
| Sempre *hold* (classe majoritária) | 47,2% | 33,3% | 0 |

### Distribuição dos sinais

| | buy | hold | sell |
|---|---|---|---|
| Gabarito ADR | 96 (45%) | 101 (47%) | 17 (8%) |
| **Sistema** | **4 (2%)** | **189 (88%)** | 21 (10%) |
| Técnico | 18 | 157 | 39 |
| Fundamentalista | 8 | 166 | 40 |
| Sentimento | 36 | 167 | 11 |

### Matriz de confusão (linhas = gabarito, colunas = sistema)

| | buy | hold | sell |
|---|---|---|---|
| **buy** | 4 | 90 | 2 |
| **hold** | 0 | 89 | 12 |
| **sell** | 0 | 10 | 7 |

O sistema quase nunca erra "para o lado oposto" (só 2 buy → sell e nenhum sell → buy). O
erro dominante é **buy → hold** (90 dos 114 erros).

### Ordenação (scores contínuos, score = sinal × confiança)

- **Spearman** entre o score do sistema e o score dos analistas: **0,33**.
- Score médio do sistema por classe do gabarito: buy **+0,01**, hold **−0,08**, sell **−0,24**
  (monotônico, na direção certa).
- **KS (K4)** entre os scores do sistema por classe do gabarito: buy × sell D = 0,39
  (p < 0,001); hold × sell D = 0,29 (p = 0,007); buy × hold D = 0,10 (p = 0,009). Os p-valores
  supõem cenários independentes; com a mesma ação em 24 meses, a confiança real é menor.

### Por período (teste de memória do LLM)

| Período | Cenários | Acurácia (IC por ação) | Kappa |
|---|---|---|---|
| nov/2024–dez/2025 | 126 | 42,9% (22–64%) | +0,02 |
| jan/2026–out/2026 | 88 | 52,3% (33–71%) | +0,11 |

Não há sinal de vazamento: o passado (mais provável no treino do modelo) **não** vai melhor.

### Por ação

| Ação | Cenários | Acerto | Gabarito | Sistema |
|---|---|---|---|---|
| TIMS3 | 24 | 92% | 24 hold | 22 hold, 2 sell |
| ABEV3 | 24 | 75% | 18 hold, 6 sell | 24 hold |
| CSAN3 | 13 | 62% | 8 sell, 5 hold | 11 sell, 2 hold |
| VALE3 | 24 | 62% | 18 hold, 6 buy | 20 hold, 4 sell |
| VIVT3 | 24 | 62% | 16 hold, 5 buy, 3 sell | 23 hold, 1 sell |
| ITUB4 | 21 | 38% | 15 buy, 6 hold | 19 hold, 2 buy |
| SANB11 | 8 | 25% | 5 buy, 3 hold | 7 hold, 1 sell |
| UGPA3 | 24 | 25% | 18 buy, 6 hold | 24 hold |
| BBDC4 | 15 | 20% | 11 buy, 4 hold | 14 hold, 1 sell |
| GGBR4 | 13 | 15% | 12 buy, 1 hold | 12 hold, 1 buy |
| PETR4 | 24 | 4% | 24 buy | 22 hold, 1 buy, 1 sell |

O acerto depende quase só de o gabarito ser *hold*: onde os analistas dizem hold, o sistema
acerta; onde dizem buy, erra.

### Cobertura do sentimento (notícias do Google News por data de decisão)

| Semestre | Notícias encontradas (média) | Relevantes | Sem notícia relevante (hold 0,2 automático) |
|---|---|---|---|
| 2024 S2 | 0,9 | 0,7 | 72% |
| 2025 S1 | 1,6 | 1,2 | 64% |
| 2025 S2 | 2,1 | 1,9 | 50% |
| 2026 S1 | 2,5 | 2,2 | 51% |
| 2026 S2 | 10,6 | 7,5 | 35% |

O Google News devolve pouca notícia antiga: em datas passadas o sentimento é, na maioria das
vezes, um *hold* automático.

## Leitura

1. **O sistema é conservador demais para este gabarito.** Ele diz *hold* em 88% dos cenários,
   e os analistas dizem *buy* em 45%. A acurácia empata com "sempre hold"; o kappa ≈ 0.
2. **Mas o sinal não é ruído.** A ordenação está na direção certa (Spearman 0,33; scores
   monotônicos por classe), e quase não há erros opostos (buy ↔ sell). O problema principal
   é de **calibração/limiar**: os votos positivos não chegam ao corte de *buy* do master
   (score ≥ +0,30).
3. **O LLM do master não acrescenta sobre a rubrica em Python.** `rubric_signal` (47,7%,
   kappa 0,07) ≈ master (46,7%, kappa 0,06). É o resultado da ablação "só Python × LLM".
4. **Combinar os três especialistas ajuda pouco**, mas ajuda: o master supera técnico e
   fundamentalista sozinhos na acurácia balanceada (44,5% contra 37,4% e 42,9%).
5. **O sentimento quase não participa em datas antigas** (50–72% sem notícia relevante).
   Em backtest longo, ele é mais uma limitação da fonte do que um especialista.
6. **Sem indício de memória do LLM** (2024–25 não vai melhor que 2026).

## Próximos passos sugeridos

- **H1 (master hierárquico) e limiar:** testar sobre estes mesmos pareceres congelados
  (`master_only`, custo só do master). Ex.: ação pelo fundamentalista; ou o corte de *buy*
  fixado antes por um critério que não use o gabarito.
- **Repetições** (robustez K1/K2): 214 cenários × N repetições do master em Haiku ≈
  US$ 0,25 por repetição.
- **Master em Opus** sobre os mesmos pareceres (~US$ 10): ablação de modelo.
- **Permutação por ação no K4** (o `stats.py` hoje supõe cenários independentes).

## Problemas encontrados na execução

- **1 erro (ADR_CSAN3_2025-09):** o master gerou texto até o limite de 8.000 tokens
  (`stop_reason = max_tokens`) sem fechar o JSON. Cenário fora da análise.
- **Linha de preço zerada no cache:** `cache/prices/` gravou abertura/máxima/mínima = 0 em
  28/10/2026 para PETR4, WEGE3, TAEE11 e Ibovespa (cache feito durante o pregão, no teste do
  painel). Efeito aqui: só a "distância da mínima de 52 semanas" da PETR4 em out/2026
  (divisão por zero). Correção pendente em `data/prices.py` (descartar linhas com preço 0).
