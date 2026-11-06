# Avaliação completa inicial — 06/11/2026

Relatório consolidado de todas as avaliações do sistema multiagente feitas até 06/11/2026:
o que foi medido, como, os resultados e o que eles permitem concluir. O desenho geral da
avaliação está em `docs/avaliacao.md`; os relatórios brutos de cada rodada, em
`evaluation/reports/haiku-5-5-low/`.

---

## 1. Resumo

- **Pergunta do TCC:** a recomendação do sistema multiagente (técnico + fundamentalista +
  sentimento → master) é estatisticamente robusta contra um gabarito, e essa robustez vem
  da arquitetura?
- **Gabarito:** consenso de analistas. Duas fontes foram usadas: o consenso mensal do Yahoo
  para ações da B3 (4 meses de histórico) e, a partir de hoje, um consenso **reconstruído
  dia a dia a partir dos ratings datados dos ADRs** (2 anos, 11 empresas).
- **Resultado principal (teste de 2 anos, 214 cenários, US$ 0,85):**
  - **Classificação:** o sistema acerta 46,7% (IC 95% por ação 29–63%), o mesmo que
    "sempre hold" (47,2%); kappa 0,06.
  - **Ordenação:** na direção certa (Spearman 0,33 com o score dos analistas; score médio
    buy > hold > sell), quase sem erros opostos (buy ↔ sell).
  - **Diagnóstico:** o sistema é conservador demais (88% hold). O erro dominante é
    buy → hold, um problema de **calibração/limiar**, não de direção.
- **Achados de arquitetura:**
  1. o master em LLM não acrescenta sobre a mesma rubrica aplicada em Python;
  2. a régua do fundamentalista (Graham) explica boa parte da distância para os analistas;
  3. o sentimento quase não atua em datas antigas, por falta de notícias na fonte;
  4. não há indício de "memória" do LLM sobre o passado.

---

## 2. O que foi avaliado

**Sistema:**
- três especialistas (técnico ~4 semanas, fundamentalista 6–12 meses com checklist de
  Graham por perfil, sentimento com notícias de dias) rodam em paralelo;
- um **consenso em Python** (pesos por perfil, score ponderado, divergências) alimenta o
  **master**, que decide buy / hold / sell;
- todos os números vêm de ferramentas determinísticas; o LLM interpreta.

**Configuração comum às rodadas:**

| Item | Valor |
|---|---|
| Modelos | **todos os agentes em Claude Haiku 5.5, effort low** (`evaluation/config.py`) |
| Modo | backtest: preço de decisão = abertura do pregão; notícias até 10h; demais dados estritamente anteriores à data (point-in-time) |
| Perfil do investidor | moderado / equilibrado (o gabarito é de um investidor genérico) |
| Variante | `master_only`: especialistas rodam 1 vez e ficam congelados; o master pode ser repetido sobre os mesmos pareceres |
| Repetições | 1 por cenário nas rodadas grandes (piloto: 5) |

---

## 3. Gabaritos

### 3.1 Consenso mensal do Yahoo para a B3 (gabarito original)

- Fonte: `yf.Ticker("PETR4.SA").recommendations`, que traz a contagem mensal de analistas
  por categoria (strong buy … strong sell) dos **últimos 4 meses**. A coleta
  (`scripts/update_consensus.py`) acumula o histórico em `dataset/analyst_consensus.db`;
  mês fechado nunca é alterado.
- Rótulo: média = (1·SB + 2·B + 3·H + 4·S + 5·SS) / n; < 2,5 buy, 2,5–3,5 hold, ≥ 3,5 sell
  (faixas do próprio Yahoo).
- Cobertura hoje: 50 ações × jul–out/2026 (199 meses fechados).
- Limitações: só 4 meses de histórico; granularidade mensal; viés de compra (71% buy em
  jul–set).

### 3.2 Consenso reconstruído dos ratings dos ADRs (gabarito novo)

- Fonte: `yf.Ticker(<ADR>).upgrades_downgrades`, com cada mudança ou reafirmação de rating
  com **data**, corretora, nota e preço-alvo, desde 2012. Vem vazio para tickers `.SA`.
- Reconstrução em cada data d (regras fixadas antes de medir):
  1. para cada corretora, a última nota antes de d, desde que dada nos 12 meses anteriores;
  2. notas → 1..5 (Buy/Overweight/Outperform → 2; Neutral/Hold/Equal-Weight/… → 3;
     Underperform/Underweight → 4; Sell → 5);
  3. a mesma conversão para buy/hold/sell do gabarito original;
  4. menos de 2 corretoras: sem gabarito.
- **Cobertura:**
  - do universo de 50 ações, 33 têm ADR, 20 têm algum rating e só **11 empresas**
    têm cobertura suficiente: VALE3, PETR4, UGPA3, ABEV3, TIMS3, ITUB4, BBDC4, VIVT3,
    SANB11, GGBR4, CSAN3;
  - os ADRs de balcão (BBAS3, WEGE3, B3SA3…) quase não recebem ratings.
- **Validação contra o gabarito original** (jul–set/2026, 8 empresas, 24 cenários):
  - as duas fontes **ordenam as ações quase igual** (Spearman 0,83 entre os scores);
  - mas **concordam no rótulo só em 50%** (kappa 0,23): os analistas dos ADRs são mais
    pessimistas. O corte das faixas pesa tanto quanto a fonte.

---

## 4. Métodos estatísticos

| Método | Para quê |
|---|---|
| Acurácia, **acurácia balanceada**, **kappa de Cohen** | Concordância com o gabarito. A balanceada não premia "sempre a classe majoritária"; o kappa desconta o acaso (0 = sorte) |
| **IC 95% por bootstrap por ação** | Generalização. Sorteia ações, não cenários: a mesma ação em meses seguidos não é independente |
| **Teste de permutação** (gabarito embaralhado entre ações) | Probabilidade de acertar tanto por acaso |
| **Baselines** | Sempre a classe majoritária; `rubric_signal` (consenso em Python, sem LLM no master); cada especialista sozinho |
| **Spearman** | Ordenação: o score do sistema (sinal × confiança, −1 a +1) acompanha o score dos analistas? |
| **Kolmogorov-Smirnov (K4)**, p por permutação | O sistema dá distribuições de score diferentes para cenários buy, hold e sell? |
| Wasserstein, Jensen-Shannon | Quanto as distribuições do sistema e dos analistas diferem |

---

## 5. Rodadas e resultados

### 5.1 Piloto de consistência — PETR4, 3 meses × 5 repetições (26/10/2026, US$ 0,035)

- Concordância modal 1,0 (mesmo sinal nas 5 repetições dos 3 cenários); KS entre metades
  D = 0, p = 1. A confiança variou entre 0,40 e 0,45.
- Achado de engenharia: em 2 das 15 decisões o master **não chamou** a ferramenta com o
  relatório do time. Corrigido enviando o relatório já na 1ª mensagem.

### 5.2 Gabarito Yahoo B3 — `mensal_150` (50 ações × jul–set/2026) e `semana_2026-09-21` (10 ações × 5 dias)

| Rodada | Cenários | Acurácia (IC por ação) | Kappa | Melhor baseline |
|---|---|---|---|---|
| mensal_150 | 150 | 16,0% (8–25%) | −0,08 | sempre buy, 71,3% |
| semana 21/09 | 50 | 26,0% (0–52%) | −0,15 | técnico sozinho, 38% |

| Distribuição (mensal) | buy | hold | sell |
|---|---|---|---|
| Analistas | 71% | 25% | 4% |
| Sistema | 2% | 81% | 17% |

- No mensal, cada especialista sozinho foi melhor que o master: técnico 20%,
  fundamentalista 18,7%, sentimento 30%.
- **KS por classe do gabarito (mensal):** buy × hold D = 0,29, p < 0,001, com o sistema dando
  score maior a buy (na direção certa); buy × sell D = 0,10, p = 0,89 (só 6 cenários sell:
  sem poder para detectar).
- Sistema × analistas: Wasserstein 0,45, Spearman 0,18, KS D = 0,83.

### 5.3 Simulação "só o fundamentalista" (Graham em Python, sem API)

Rubrica de grupos de Graham aplicada em código, nos mesmos cenários (financeiras de fora):

| Cenários | Graham moderado | Graham arrojado | Sistema completo |
|---|---|---|---|
| mensal, 126 | 22,2%, kappa −0,01 | 32,5%, kappa 0,01 | 13,5%, kappa −0,09 |
| semana, 45 | 33,3%, kappa 0,00 | 44,4%, kappa 0,06 | 28,9%, kappa −0,12 |

- Graham moderado diz buy em 10% dos casos, contra 71% dos analistas.
- **A distância está principalmente na régua do fundamentalista**, não na forma de o master
  combinar os votos.

### 5.4 Teste de 2 anos com gabarito ADR — `adr_2anos` (06/11/2026)

Relatório detalhado: `evaluation/reports/haiku-5-5-low/adr_2anos/README.md`.

| Desenho | |
|---|---|
| Cenários | 11 empresas × último dia útil de cada mês, nov/2024–out/2026 → 215 com gabarito, **214 válidos** |
| Execução | 4 threads, 18 min, **US$ 0,85** (~US$ 0,004 por cenário) |
| Gabarito | 96 buy (45%), 101 hold (47%), 17 sell (8%) |

**Concordância:**

| Previsor | Acurácia | Balanceada | Kappa |
|---|---|---|---|
| **Sistema (master)** | **46,7%** (IC 29–63%; permutação por ação p = 0,04) | 44,5% | +0,06 |
| `rubric_signal` (Python) | 47,7% | 45,1% | +0,07 |
| Só técnico | 41,1% | 37,4% | +0,02 |
| Só fundamentalista | 42,1% | 42,9% | +0,04 |
| Só sentimento | 46,7% | 33,3% | +0,04 |
| Sempre hold | 47,2% | 33,3% | 0 |

**Matriz de confusão** (linhas = gabarito, colunas = sistema):

| | buy | hold | sell |
|---|---|---|---|
| buy | 4 | **90** | 2 |
| hold | 0 | 89 | 12 |
| sell | 0 | 10 | 7 |

**Ordenação:**
- Spearman 0,33.
- Score médio do sistema por classe do gabarito: buy +0,01 > hold −0,08 > sell −0,24.
- KS: buy × sell D = 0,39 (p < 0,001); hold × sell D = 0,29 (p = 0,007). Os p supõem
  independência entre cenários.

**Por período:**

| Período | Acurácia | Kappa |
|---|---|---|
| nov/2024–dez/2025 | 42,9% | +0,02 |
| 2026 | 52,3% | +0,11 |

Não há indício de memória do LLM.

**Por ação:**
- Acerta onde o gabarito é hold: TIMS3 92%, ABEV3 75%.
- Erra onde é buy: PETR4 4%, GGBR4 15%, BBDC4 20%, UGPA3 25%.

**Sentimento:** sem notícia relevante em 72% das datas de 2024 S2, 50–64% em 2025 e 35% em
2026 S2. A cobertura antiga do Google News é fraca.

---

## 6. Conclusões

1. **Direção certa, calibração errada.** Nas duas fontes de gabarito, o score do sistema é
   maior onde os analistas são otimistas e menor onde são pessimistas, e quase não há erros
   opostos. Mas o sistema converte esse sinal em hold na grande maioria dos casos. A
   classificação em 3 classes empata com o baseline trivial.
2. **O LLM do master não supera a regra em Python.** `rubric_signal` ≈ master nas duas
   fontes. O valor do LLM, hoje, não está na agregação final.
3. **A régua do especialista principal domina o resultado.** Graham sozinho já fica longe
   dos analistas; trocar os pesos do master tem efeito pequeno.
4. **O gabarito é frágil nas bordas das classes.** Duas fontes que ordenam as ações quase
   igual (Spearman 0,83) concordam só 50% no rótulo. Métricas de ordenação (Spearman,
   KS por classe) são mais robustas que a acurácia em 3 classes.
5. **Engenharia:** o teste de 2 anos custou US$ 0,85 e levou 18 min. Pareceres congelados
   tornam as próximas variantes do master baratíssimas (~US$ 0,25 por rodada em Haiku).

## 7. Limitações

- **Poucas ações independentes:** 11 empresas no gabarito ADR; a amostra efetiva é ≈ o nº de
  empresas, e os ICs são largos.
- **Uma repetição por cenário:** ainda não há média ± desvio entre repetições nem número
  mínimo de testes (E1 pendente).
- **Gabarito ADR:** analistas de Nova York avaliando o ADR em dólar; mapeamento das notas
  escolhido pelo projeto; só empresas grandes com ADR.
- **Sentimento retroativo** limitado pela cobertura da fonte de notícias.
- **Os p-valores do KS** supõem cenários independentes (o mesmo ticker se repete).
- **Problemas de execução:** 1 cenário perdido (o master atingiu o limite de 8.000 tokens);
  uma linha de preço zerada no cache em 28/10/2026, com efeito mínimo e correção pendente
  em `data/prices.py`.

## 8. Próximos passos

1. **Variantes do master sobre os pareceres congelados** (só o master é pago): H1 (ação pelo
   fundamentalista, momento por técnico e sentimento) e limiar de buy, fixados antes de
   medir.
2. **E1 — repetições** sobre os 214 cenários (K1/K2: estabilidade e nº mínimo de
   repetições), ~US$ 0,25 por repetição.
3. **Ablação de modelo:** master em Opus sobre os mesmos pareceres (~US$ 10).
4. **H2:** régua do fundamentalista mais próxima da dos analistas (valuation relativo,
   crescimento, ROE, ITR trimestral).
5. **Estatística:** permutação por ação também no KS; adotar Spearman e KS por classe como
   métricas centrais ao lado da acurácia.
6. **Correções:** descartar preços zerados no cache; tratar o `max_tokens` do master.
