# Escopo e desenho da avaliação

**Status:** definido na reunião com o orientador de 23/10/2026. Substitui o objetivo de
avaliação por retorno financeiro (backtest de carteira, diário de recomendações).
Nada desta parte está implementado ainda.

## A pergunta do TCC

> Um sistema multiagente de LLMs gera recomendações de compra/venda para um investidor.
> **A recomendação é estatisticamente robusta — e essa robustez vem da arquitetura, e não
> de acaso probabilístico?**

Exemplo de afirmação-alvo: *"com N avaliações, o sistema acerta o gabarito em 80% dos
cenários, com desvio-padrão de 5% entre repetições"*.

**Fora do escopo:** saber se a recomendação gera retorno. O sistema é avaliado contra uma
**resposta esperada (gabarito)**, não contra o mercado futuro.

Os agentes não mudam (técnico, fundamentalista, sentimento, master; risco depois). O que muda
é o foco: de "assistente que acompanha o mercado" para "sistema de recomendação com
robustez medida".

## Os três entregáveis exigidos

1. **Modelo rodando com as recomendações** — especialistas + master + orquestrador
   (`docs/master_agent.md`).
2. **Gabarito** — dado um cenário (perfil do investidor + informações dos ativos), qual
   deveria ser a recomendação. Pode começar do básico (ex.: regressão simples).
3. **Acurácia extraída por técnicas estatísticas** — com repetições, dispersão e testes de
   distribuição.

Recomendado: **ablação** (isolar a contribuição de cada etapa do pipeline) e **pequenos RAGs /
injeções de conhecimento** (no espírito de skills / CLAUDE.md / plugins).

## Fonte do gabarito escolhida: consenso de analistas (Yahoo Finance) — 26/10/2026

Pesquisa de fontes gratuitas (26/10/2026): o **Yahoo Finance (yfinance)** é a única testada
que é gratuita, sem chave e cobre a B3. brapi.dev não traz campos de analistas; Finnhub e
Financial Modeling Prep exigem plano pago para ações fora dos EUA (não confirmado);
valueinvesting.io, MarketScreener, TipRanks e Investing.com não têm API. Simulados da ANBIMA
(CPA-20/CEA) foram descartados: não são públicos (só o programa detalhado é) e cobrem
adequação de produtos ao perfil, não compra/venda de ações.

- **Coleta:** `scripts/update_consensus.py` (rodar periodicamente, ex.: toda semana) grava em
  `dataset/analyst_consensus.db` as contagens mensais (strong buy … strong sell, últimos 4 meses)
  e a fotografia do dia (`recommendation_key`, `recommendation_mean` 1–5, nº de analistas,
  preços-alvo). Compara com o que já está na base e grava só o novo; meses encerrados nunca
  mudam (point-in-time). Regras em `portfolio_agents/data/analyst_consensus.py`.
- **1ª coleta (26/10/2026):** 49 dos 50 tickers do universo com cobertura (BBDC3 sem);
  meses 2026-07 a 2026-10; 6 a 18 analistas por ação (média 13). Distribuição do consenso do
  dia: buy 26, strong_buy 12, hold 9, underperform 3, sell 0.
- **Limitações:** histórico de só 4 meses no Yahoo (a base acumula daqui em diante); fonte não
  oficial; viés otimista dos analistas brasileiros (poucas vendas → classes desbalanceadas:
  usar kappa de Cohen, acurácia balanceada, F1 macro); o consenso é para um investidor
  genérico (comparar com o sistema em perfil moderado) e de horizonte ~12 meses.
- **O que se afirma:** concordância com especialistas humanos, não "acerto".

As opções abaixo (sintéticos, oráculo por regras, regressão) ficam como alternativas e
complementos (ex.: testes metamórficos não precisam de rótulo).

## Implementação (`evaluation/`, 26/10/2026)

Pasta separada do sistema: `evaluation/` importa `portfolio_agents/`, nunca o contrário.

| Arquivo | Papel |
|---|---|
| `evaluation/labels.py` | Gabarito: média das contagens (escala do Yahoo, 1–5) → buy (< 2,5) / hold / sell (≥ 3,5) — as faixas do próprio `recommendationKey` do Yahoo, agrupadas; e `analyst_score = (3 − média)/2` contínuo |
| `evaluation/scenarios.py` | Um cenário por (ticker, mês **fechado**) da base de consenso; data de decisão = último dia útil do mês (sistema em backtest); `sample()` sorteia com seed, **estratificado** pelo gabarito |
| `evaluation/runner.py` | Cenário × repetição → uma linha JSONL. `master_only`: especialistas rodam 1 vez (TeamState congelado em `results/frozen/`) e só o master repete; `full`: o time todo repete (`repetition=r` → o sentimento rotula de novo). Força backtest; **retomável** (pula execuções já gravadas) |
| `evaluation/stats.py` | Matemática pura: `signal_score`, KS (estatística, **p-valor por permutação**, D crítico), metades sorteadas (K1), curva de convergência e nº mínimo (K2), concordância modal |
| `evaluation/experiments/e1_consistency.py` | E1: sem argumentos só mostra plano e custo; `--run` executa; `--analyze` gera o relatório |
| `evaluation/config.py` | **Modelos dos experimentos** (`EVAL_LLM`), independentes do `config.AGENT_LLM` do `main.py`; `model_tag()` dá o nome da pasta de cada combinação |
| `evaluation/results/<modelos>/` (fora do Git) / `evaluation/reports/<modelos>/` (versionado) | Execuções brutas e pareceres congelados / tabelas finais — **uma pasta por combinação de modelos** (ex.: `haiku-5-5-low/`), para rodadas com modelos diferentes nunca se misturarem |

A avaliação roda separada do `main.py` (`python -m evaluation.experiments.<nome>`): usa o mesmo
código dos agentes, mas os próprios modelos e as próprias pastas. Opções do E1: `--tickers`,
`--months` (escolher datas), `--scenarios`, `--reps`, `--variant`, `--profile`, `--workers`,
`--name`; sem `--run`, só mostra plano e custo estimado (escalado pelo preço dos modelos).

Mudanças no sistema para a avaliação: `config.set_run_mode()` (troca o modo do time em tempo
de execução); `TeamState.to_dict/from_dict` (congelar pareceres; `from_dict` aceita outro
perfil); `team.decide_on_state()` (master sobre um estado já montado); `repetition` nos
especialistas → chave de rótulos `modelo#r<n>` no cache do sentimento.

### Como o KS é usado

- **Score contínuo:** `score = s × confiança` (s = +1 buy, 0 hold, −1 sell).
- **p-valor por permutação** (`ks_permutation_test`): exato com empates — muitos aqui (todo
  hold vale 0; as confianças se repetem) — ao contrário da fórmula assintótica do
  `scipy.stats.ks_2samp`, que supõe distribuições contínuas. Reproduzível por seed.
- **Poder:** com 30 × 30, só D > ~0,35 é detectável a 5% (`ks_critical_value`) — justifica N.
- **K1 repetibilidade:** KS entre duas metades sorteadas das repetições de cada cenário;
  modelo estável → ~5% dos cenários com p < 0,05 (o esperado por acaso).
- **K2 nº mínimo de testes:** D entre subamostras de tamanho n e todas as repetições;
  o mínimo é o menor n com D (percentil 95) ≤ limite (padrão 0,2).
- **K3 ablação / K4 separação:** KS entre variantes / entre cenários buy e sell (próximos experimentos).

### Métrica principal

O resultado central é a **decisão final do master contra o gabarito** (concordância com os
analistas) e a **consistência dessa decisão** nas repetições. Os sinais dos especialistas
entram só como **ablação** (cada especialista sozinho e o consenso em Python contra o mesmo
gabarito: o master agrega?) e como **diagnóstico** de erros.

### E2 — validade contra o gabarito (`evaluation/experiments/e2_validity.py`)

Só analisa execuções já gravadas (as do E1): **não chama a API**.
`python -m evaluation.experiments.e2_validity [--name e1_consistency] [--profile moderado]`.

- **Rodada** r = a repetição r de todos os cenários → R rodadas → R acurácias →
  **média ± desvio** (ruído do modelo). **IC 95% por bootstrap sobre os cenários**
  (generalização). São duas fontes de variação diferentes: repetições não substituem cenários.
- **Concordância:** acurácia, **acurácia balanceada** (não premia "sempre comprar") e
  **kappa de Cohen** (desconta o acaso), por rodada e da decisão modal de cada cenário.
- **Contra o acaso:** kappa de Cohen e baselines — classe majoritária, `rubric_signal`
  (consenso em Python) e cada especialista sozinho.
- **Estabilidade entre seeds:** rodadas em duas metades sorteadas → **KS** por permutação e
  **Wasserstein** entre as acurácias das metades; **Jensen-Shannon** entre os sinais.
- **Quantos testes:** curva da acurácia média em função do nº de rodadas (subamostras com
  seed) → nº mínimo de rodadas com desvio p95 ≤ `--tolerance` (2%); e nº de cenários para
  margem ±5% (`n = 1,96² p(1−p) / 0,05²`).
- **Sistema vs. analistas como distribuições:** Wasserstein entre o score médio do sistema e
  o score contínuo dos analistas; Jensen-Shannon entre as proporções de sinais.
- Saída: frase-resumo no terminal + `reports/<modelos>/e2_validity/<execuções>/`
  (`summary.json`, `per_round.csv`, `per_scenario.csv`, `convergence.csv`).

Funções novas em `stats.py`: `wasserstein`, `distribution`, `js_divergence`, `accuracy`,
`balanced_accuracy`, `cohen_kappa`, `bootstrap_ci`. (`spearman` e `permutation_p_value`
continuam no código, mas saíram da metodologia em 02/12/2026 — ver "Métricas estatísticas".)

Falta para a afirmação final: **critérios de robustez fixados antes de rodar** (decisão com o
orientador) e **rodar** com cenários suficientes (~246 para ±5%; hoje 150 meses fechados).

### Teste piloto (PETR4, 3 datas × 5 repetições, `master_only`, 26/10/2026, US$ 0,035)

- Concordância modal 1,0 nos 3 cenários (mesmo sinal nas 5 repetições; confiança variou
  0,40–0,45); K1: D = 0, p = 1.
- Gabarito: 1 de 3 (set/26 buy = buy; jul e ago: sistema hold, analistas buy).
- **Achado:** em 2 das 15 decisões o master não chamou `get_team_report` (decidiu sem ler
  os pareceres). Corrigido: o relatório vai na 1ª mensagem (`docs/master_agent.md`).
- Execuções do master em paralelo (`--workers`, pool de clientes para o custo por linha
  continuar exato).

### E1 — plano

`python -m evaluation.experiments.e1_consistency` (26/10/2026): 40 cenários (estratificados:
17 buy, 17 hold, 6 sell — todos os sells disponíveis; meses 2026-07 a 09) × 30 repetições,
`master_only`, perfil moderado, master Haiku 5.5 → **~US$ 1,64**. Variante `full` com
10 cenários × 30 → ~US$ 1,86.

### Perfil do investidor vs. consenso (investidor médio)

1. **Principal:** comparar o gabarito só com o sistema em perfil **moderado**.
2. **Relações metamórficas entre perfis** (sem inventar rótulos): para o mesmo cenário,
   P(comprar | conservador) ≤ P(comprar | moderado) ≤ P(comprar | arrojado) e o inverso para
   vender; métrica = taxa de violação (lógica da CVM Res. 30: menor tolerância a risco →
   mais evidência para comprar). `TeamState.from_dict(..., profile=...)` reaproveita os pareceres.
3. **Opcional:** gabarito ajustado por perfil com regras fixadas antes (força do consenso,
   divergência entre analistas, dispersão dos preços-alvo).

### Simulação: só o fundamentalista (29/10/2026, sem API)

**Pergunta:** se a decisão viesse só do fundamentalista (perfil moderado, objetivo
equilibrado), o sistema chegaria mais perto do gabarito?

**Como:** nos mesmos cenários das rodadas já avaliadas (`e2_validity/mensal_150` e
`semana_2026-09-21`), o checklist de Graham foi recalculado em Python
(`tools.fundamental.get_graham_checklist`, backtest) e a **rubrica dos grupos** do prompt do
fundamentalista foi aplicada em código. Custo zero. Os pareceres originais do LLM
(`evaluation/results/`, fora do Git) não estavam na máquina; a linha "fundamentalista (LLM)"
vem dos baselines do relatório. Financeiras (Graham não aplicável) ficam de fora:
24 cenários no mensal, 5 na semana.

| Cenários | Graham em Python (moderado) | Fundamentalista (LLM, relatório) | Sistema completo (master) |
|---|---|---|---|
| Mensal, 126 | acurácia 22,2%, bal. 23,6%, kappa −0,01 | 18,7% | 13,5%, bal. 17,4%, kappa −0,09 |
| Semana 21/09, 45 | acurácia 33,3%, bal. 25,0%, kappa 0,00 | 30,0% | 28,9%, bal. 21,7%, kappa −0,12 |
| Mensal, Graham **arrojado** | acurácia 32,5%, kappa 0,01 | — | — |
| Semana, Graham **arrojado** | acurácia 44,4%, kappa 0,06 | — | — |

Distribuição dos sinais (mensal, 150 cenários):

| | buy | hold | sell |
|---|---|---|---|
| Analistas (gabarito) | 71% | 25% | 4% |
| Graham moderado (126 não financeiras) | 10% | 61% | 29% |
| Sistema completo | 2% | 81% | 17% |

**Leitura:**
- Usar só o fundamentalista melhora pouco e não passa do acaso (kappa ≈ 0). Técnico e
  sentimento puxam o sistema ainda mais para hold: misturar horizontes curtos com um
  gabarito de 12 meses atrapalha um pouco, mas **não é a causa principal**.
- **A distância principal está na régua do fundamentalista.** Graham (valor, defensivo)
  quase nunca diz buy, enquanto os analistas dizem buy em 71% dos casos. Nos 107 cenários
  com gabarito buy, Graham moderado disse hold em 56 e sell em 27. Afrouxar a régua
  (arrojado) melhora a acurácia, mas o kappa continua ≈ 0.
- Conclusão para a arquitetura: com este gabarito, **trocar como o master combina os
  votos tem efeito pequeno**; o que domina é a régua do especialista principal. Essa é a
  primeira ablação "especialista sozinho vs. time".

### Hipóteses em estudo (29/10/2026)

- **H1 — master hierárquico:** a **ação** (comprar / manter / vender) vem do fundamentalista;
  técnico e sentimento só indicam o **momento** (agora / aguardar). Motivo computacional:
  descasamento de horizonte. O gabarito é de 12 meses, o técnico olha ~4 semanas e o
  sentimento olha dias. Detalhes em `docs/master_agent.md`.
  A combinação ponderada atual continua como variante de comparação.
- **H2 — a régua do fundamentalista explica a discordância:** testar lentes mais próximas
  das dos analistas, como valuation contra o histórico da empresa ou do setor (em vez da
  Selic), peso para crescimento e ROE, e ITR trimestral (o balanço anual tem até 14 meses).
- **Cuidado (circularidade):** regras e pesos novos precisam ser justificados e fixados
  **antes** de medir contra o gabarito. Escolhê-los olhando a acurácia é sobreajuste ao
  gabarito. Reportar todas as variantes, inclusive as piores.
- Próximo passo: transformar a simulação num experimento versionado em
  `evaluation/experiments/` e repeti-la com os sinais do LLM (pareceres congelados).

### Estratégia em estudo: gabarito pelas recomendações datadas dos ADRs (06/11/2026)

**Problema do gabarito atual:** o consenso do Yahoo para ações da B3 (`.recommendations`)
é **mensal** e só cobre os **últimos 4 meses**. O histórico é só o que a base acumula
desde a 1ª coleta (out/2026), então hoje há 4 meses fechados.

**A fonte nova:** `yf.Ticker(<ADR>).upgrades_downgrades` traz cada evento de rating com
**data e hora**, corretora, nota nova e anterior, ação (up / down / main) e preço-alvo,
**desde 2012**. Para os tickers `.SA` vem vazio; para os ADRs (ações brasileiras
negociadas em Nova York) vem completo. É a mesma API não oficial do Yahoo usada no
resto do projeto.

**Reconstrução point-in-time do consenso numa data d** (regras fixadas antes de medir):
1. para cada corretora, vale a **última nota dada antes de d**, se tiver sido dada nos
   12 meses anteriores (nota mais antiga é considerada abandonada);
2. notas → escala de 1 a 5: Strong Buy 1; Buy / Overweight / Outperform / Sector
   Outperform 2; Neutral / Hold / Equal-Weight / Sector, Market e Peer Perform 3;
   Underperform / Underweight / Reduce 4; Sell 5;
3. média → buy / hold / sell com as mesmas faixas de `labels.py` (< 2,5; ≥ 3,5);
4. menos de **2 corretoras ativas**: sem gabarito (cenário fora).

**Que empresas valem a pena** (universo de 2026; levantamento de 06/11/2026). Das 50
ações, 33 têm ADR, 20 têm algum evento de rating, e só **12 tickers (11 empresas)** têm
≥ 2 corretoras ativas:

| Ticker | ADR | Eventos (2012–2026) | Corretoras ativas (out/26) | Observação |
|---|---|---|---|---|
| VALE3 | VALE | 238 | 11 | melhor cobertura |
| PETR4 (e PETR3) | PBR-A + PBR | 122 | 5 | mesma empresa: usar só PETR4, juntando os eventos dos dois ADRs |
| UGPA3 | UGP | 40 | 6 | |
| ABEV3 | ABEV | 54 | 5 | |
| TIMS3 | TIMB | 42 | 5 | |
| ITUB4 | ITUB | 50 | 3 | financeira (Graham não aplicável) |
| BBDC4 | BBD | 51 | 3 | financeira; buraco de cobertura em 2025 |
| VIVT3 | VIV | 35 | 3 | |
| SANB11 | BSBR | 27 | 3 | financeira |
| GGBR4 | GGB | 31 | 2 | buracos de cobertura em 2024–25 |
| CSAN3 | CSAN | 10 | 2 | só a partir de meados de 2025 |

Por que as outras ficam de fora:
- **ADR na NYSE com cobertura fraca** (0–1 corretora em 12 meses): SBSP3, SUZB3, CMIG4,
  CSNA3, BBDC3;
- **ADR de balcão (OTC, nível 1):** BBAS3, B3SA3, WEGE3, PRIO3, EQTL3, MGLU3, RADL3, HAPV3,
  BBSE3, ASAI3, CYRE3, TOTS3, ENGI11, MULT3, COGN3, KLBN11, HYPE3. É negociado, mas as
  corretoras americanas quase não publicam ratings;
- **sem ADR:** BPAC11, RENT3, ITSA4, LREN3, RAIL3, VBBR3, RDOR3, BRAV3, ENEV3, SMFT3,
  PSSA3, ALOS3, POMO4, VIVA3, AZZA3, BEEF3.

**Validação contra o gabarito atual** (jul–set/2026, 8 empresas, 24 cenários):
- as duas fontes **discordam no rótulo** (50% de acordo, kappa 0,23): os analistas dos ADRs
  são mais pessimistas (média 0,3–0,9 ponto acima). Os cortes das faixas mudam o gabarito
  tanto quanto a fonte, o que reforça usar o score contínuo ou um gabarito relativo;
- o sistema acertou 46% contra o gabarito ADR (IC por ação 25–67%) e 33% contra o Yahoo B3.
  A diferença vem de o ADR ter mais hold/sell, como o sistema. **Não** é motivo para trocar
  de gabarito: escolher o gabarito em que o sistema vai melhor é sobreajuste.

**O que a fonte nova permite:** um gabarito **diário e de vários anos** para ~11 empresas,
em vez de 4 meses mensais. Os rótulos mensais desde 2024 trocam a cada 1–2 anos por
empresa (~23 trocas em ~300 meses), então **datas mensais bastam**: rodar todo dia
repetiria quase o mesmo cenário. Pela mesma razão, **várias empresas em poucas datas**
valem mais que poucas empresas em muitas datas: a amostra efetiva é ≈ o nº de empresas.

**Limitações:**
1. só ~11 empresas, grandes e com ADR (não representa o universo);
2. analistas de Nova York, que avaliam o ADR em dólar (podem não ser as mesmas casas da B3);
3. o mapeamento de notas é uma escolha do projeto;
4. histórico do Yahoo possivelmente incompleto;
5. **memória do LLM:** datas de 2024–25 provavelmente estão no treino do modelo. Teste:
   comparar o acerto em 2024–25 com o de 2026.

**Teste de 2 anos (06/11/2026, concluído):** relatório completo em
`evaluation/reports/haiku-5-5-low/adr_2anos/README.md`.
- Desenho: 11 empresas × último dia útil de cada mês, nov/2024 a out/2026 → 215 cenários
  com gabarito (214 válidos). Tudo em Haiku, `master_only` com 1 repetição, perfil
  moderado/equilibrado. 4 threads, 18 min, **US$ 0,85**.
- **Acurácia de 46,7%** (IC por ação 29–63%), igual a "sempre hold" (47,2%); kappa 0,06.
- **Ordenação na direção certa:** score médio buy +0,01 > hold −0,08 > sell −0,24;
  KS buy × sell D = 0,39. Quase nenhum erro oposto (buy ↔ sell).
- O sistema diz hold em 88% dos casos (os analistas, buy em 45%). O erro dominante é
  buy → hold: problema de calibração e limiar, não de direção.
- `rubric_signal` (Python) ≈ master (LLM). Sem indício de memória do LLM: 2024–25 vai pior
  que 2026. O sentimento fica sem notícia relevante em 50–72% das datas antigas.

### Coleta versionada dos ratings (26/11/2026)

`scripts/update_adr_ratings.py` grava os eventos em `dataset/adr_ratings.db` (versionado):
importou os 700 eventos congelados do `events.json` do adr_2anos e acrescenta só eventos
novos (evento gravado nunca muda, mesmo que o Yahoo altere o histórico). Cobertura:
09/02/2012 a 11/11/2026, 701 eventos. Corretoras mais frequentes: Barclays, JP Morgan,
Goldman Sachs, UBS, BofA, Morgan Stanley. O `events.json` do adr_2anos continua sendo o
gabarito exato das rodadas (copiado em `reports/.../adr_2018/events.json`).

### Extensão para jan/2018–out/2026: 706 cenários (03/12/2026) — resultado principal

Tudo versionado em `evaluation/reports/haiku-5-5-low/adr_2018/`: `run_adr.py` (execução),
`runs.jsonl` + `frozen/` (pareceres congelados), `run.log`, `analyze.py` (análise conjunta →
`summary.json`, `per_scenario.csv`) e `analyze_new_rule.py` (régua nova → `summary_new_rule.json`).

- **Desenho:** o mesmo do teste de 2 anos, só mudando o período (jan/2018–out/2024, 492 cenários
  novos com ≥ 2 corretoras; 410 meses sem gabarito). Time completo em Haiku, `master_only`,
  1 repetição, perfil moderado/equilibrado. 45 min, **US$ 1,94**, 0 erros. Somado ao adr_2anos:
  **706 cenários** (397 hold, 248 buy, 61 sell), ~US$ 2,80 no total.
- **Correção registrada:** simulações anteriores (26/11) chamavam o checklist com o sistema em
  modo `live`, ou seja, com a **cotação de hoje** para datas passadas (look-ahead no P/L e no
  P/VP). Corrigido com `config.set_run_mode("backtest")`; só valem os números desta seção.

| Previsor (706 cenários) | Acurácia [IC 95% por ação] | Acur. bal. | Kappa | buy/hold/sell |
|---|---|---|---|---|
| Sempre hold | 56,2% [47–66%] | 33,3% | 0,00 | 0/706/0 |
| Sistema, régua original (master LLM, **real**) | 52,5% [43–64%] | 35,3% | +0,03 | 15/624/67 |
| Consenso em Python, régua original (real) | 52,8% | 35,5% | +0,03 | 15/627/64 |
| Só técnico (real) | 47,5% | 37,3% | +0,04 | 69/504/133 |
| Só fundamentalista, régua original (real) | 40,5% | 29,3% | −0,01 | 72/439/195 |
| Só sentimento (real) | 50,1% | 33,0% | +0,01 | 84/558/64 |
| **Só fundamentalista, régua adaptada (sim.)** | **56,7%** [48–64%] | **39,3%** | **+0,16** | 225/461/20 |
| **Sistema, régua adaptada (sim.)** | **56,7%** [49–65%] | 35,4% | +0,05 | 43/651/12 |
| **Teto humano** (1 corretora vs. consenso das outras) | 53,8% | 50,8% | **+0,19** | — |

(sim.) = simulação sem API: checklist recalculado com a régua adaptada e rubrica do prompt
aplicada em Python; técnico e sentimento congelados; decisão final = consenso em Python
(que nas execuções reais empatou com o master); confiança do fundamentalista = mediana do LLM.

| Distribuições | Score médio buy/hold/sell | KS buy × sell | Wasserstein | JS |
|---|---|---|---|---|
| Régua original (real) | −0,03 / −0,05 / −0,07 | D = 0,05 (p = 0,43) | 0,23 | 0,15 |
| Régua adaptada (sim.) | +0,11 / +0,02 / +0,01 | **D = 0,33 (p < 0,001)** | 0,14 | 0,13 |

| Kappa por período | 2018–19 | 2020–21 | 2022–23 | 2024 | 2025–26 |
|---|---|---|---|---|---|
| Sistema, régua original (real) | −0,08 | −0,01 | +0,02 | +0,11 | +0,07 |
| Fundamentalista, régua adaptada (sim.) | −0,12 | +0,09 | −0,01 | +0,56 | +0,34 |
| Sistema, régua adaptada (sim.) | −0,05 | −0,11 | +0,07 | +0,16 | +0,12 |

**Leitura:**
1. **Com a régua original, o sistema fica no nível do acaso** (kappa +0,03, abaixo de "sempre
   hold" em acurácia). Mais dados não melhoraram o sistema; deixaram a conclusão mais firme.
2. **O sinal de ordenação do teste de 2 anos não se sustentou:** KS buy × sell de D = 0,39
   (214 cenários, 2024–26) para D = 0,05 nos 706 — era específico do período recente.
3. **A régua adaptada é a maior melhora medida:** o fundamentalista chega a kappa +0,16, perto
   do teto humano (0,19), e o sistema volta a separar buy de sell (KS D = 0,33). A melhora se
   concentra em 2024–2026; em 2018–2023 fica perto do acaso. A régua foi definida por argumento
   (setores de capital intensivo, Selic de curto prazo, Lei das S.A.), mas parte da intuição veio
   de olhar 2024–26: 2018–2023 funciona como teste fora da amostra.
4. **O gargalo passou a ser o master:** o fundamentalista diz buy em 225 casos, o sistema em 43.
   Técnico e sentimento (quase sempre hold) diluem o voto e o score não chega a +0,30.
5. **Sem sinal de memória do LLM:** os períodos antigos, com certeza no treino, são os piores.
6. **Perfil arrojado** (simulado): praticamente não muda o resultado (kappa do sistema +0,05 →
   +0,06; do fundamentalista sem balanço, +0,15 → +0,10).

### Concordância entre as corretoras (teto humano)

Mesma regra do gabarito, em cada cenário: cada corretora ativa vira buy/hold/sell.

| Período | Cenários | Corretoras/cenário | Pares que concordam | Unanimidade | Alfa de Krippendorff | 1 corretora vs. outras: acurácia / kappa |
|---|---|---|---|---|---|---|
| nov/2024–out/2026 | 215 | 4,4 | 49,9% | 23% | +0,12 | 51,6% / +0,12 |
| jan/2018–out/2026 | 706 | ~4,5 | 53,0% | — | — | 53,8% / +0,19 |
| jan/2013–out/2026 | 1.053 | 4,5 | 47,5% | 26% | +0,13 | 52,2% / +0,17 |

A tarefa é ambígua até para especialistas: o kappa de um analista individual contra os colegas
(~0,19) é a referência realista para o sistema. Parte da discordância vem de notas antigas
(janela de 12 meses). Só ~4–5 corretoras por cenário porque a fonte registra **eventos**
(mudança de nota, início de cobertura); janelas maiores ganham pouco (18 meses: 4,9; 24: 5,5).

### Próximos passos da avaliação

1. Repetições do master sobre os pareceres congelados (K1, K2, média ± desvio): ~US$ 0,60 por
   repetição nos 706 cenários.
2. Confirmar a régua adaptada com o LLM (fundamentalista + master reais): ~US$ 1,80.
3. Limiar do master ou H1 (master hierárquico), com a regra fixada antes de medir e 2018–2023
   como período de teste.

## Cenários e gabarito

Um **cenário** = perfil do investidor (`risk_profile`, `objective`) + as entradas dos agentes
**congeladas** (saídas das ferramentas: snapshot técnico, checklist de Graham, notícias
rotuladas). O cache que já existe (`cache/news/...`, base point-in-time) vira o mecanismo
de congelamento.

| Opção | Como | Papel proposto |
|---|---|---|
| **A. Sintéticos controlados** | Cenários montados com resposta inequívoca por construção (ex.: fundamentos fortes + técnico positivo + notícias boas + perfil arrojado → buy; prejuízo + fraude hoje → sell) e **variações controladas** (muda só o perfil, só uma notícia) | **Gabarito principal**: indiscutível e permite testar uma variável por vez |
| **B. Oráculo por regras em dados reais** | Cenários reais (ticker × data × perfil) com gabarito = regras determinísticas existentes (rubrica de Graham, `sentiment.rubric_signal`, consenso em Python) | Gabarito para dados reais; mede **aderência às regras** (parcialmente circular: o LLM recebe a rubrica) |
| **C. Regressão simples** | Regressão logística sobre as variáveis (P/L, RSI, saldo de sentimento, perfil) | **Baseline** de comparação; como gabarito, exigiria rótulos de treino (de onde?) |

Pendente de confirmação com o orientador (ver "Decisões em aberto").

## Desenho experimental

- **Entradas congeladas, LLM repetido:** cada cenário é executado N vezes sobre as mesmas
  entradas congeladas → a variância medida é **só a do modelo**, sem ruído de dados.
- **Seeds:** a API da Anthropic **não tem parâmetro `seed`**, e Haiku 5.5 / Opus 5.5 não
  aceitam temperatura customizada. Portanto:
  - "seed" do LLM = **índice da repetição** (a variação vem da amostragem do modelo e é
    exatamente o que se quer medir);
  - seed do **Python** (reproduzível) para sortear cenários, subamostras e bootstrap.
- **Cache vs. repetição:** hoje o cache reaproveita rótulos do mesmo modelo. Nos
  experimentos, cada repetição precisa poder **forçar uma chamada nova** (chave de cache com
  o índice da repetição, ou cache desligado para a etapa medida).
- **Registro:** cada execução vira uma linha JSONL (cenário, variante, repetição, modelo,
  saídas de todos os agentes, gabarito, custo, latência).

## Métricas estatísticas

| Métrica | Mede | Aplicação |
|---|---|---|
| **Acurácia** (média ± desvio entre repetições; IC por bootstrap) | Acerto vs. gabarito | A afirmação-alvo ("80% ± 5%") |
| **Acurácia balanceada** e **kappa de Cohen** | Acerto sem premiar a classe majoritária; concordância além do acaso | Comparar sistema, variantes, baselines e o teto humano |
| **Kolmogorov-Smirnov** (`stats.ks_permutation_test`; p-valor por permutação, exato com empates) | Se duas amostras vêm da mesma distribuição | K1 metades das repetições (estabilidade); K2 nº mínimo de testes; K4 scores por classe do gabarito; variante com vs. sem uma etapa |
| **Wasserstein** (`stats.wasserstein`) | **Quanto** duas distribuições diferem | Score contínuo `s × confiança` (−1 a +1) entre variantes, modelos e analistas |
| **Jensen-Shannon** (`stats.js_divergence`) | Divergência entre distribuições categóricas (0 a 1) | Proporções buy/hold/sell entre repetições, variantes e modelos |
| Baselines | Piso de comparação | Sempre a classe mais frequente; `rubric_signal`; cada especialista sozinho |

**Decisão (02/12/2026): teste de permutação da acurácia e correlação de Spearman saíram da
metodologia.** A significância contra o acaso fica com o kappa (que já desconta o acerto
esperado por acaso) e com os baselines; a comparação entre o score do sistema e o dos
analistas fica com Wasserstein e Jensen-Shannon, e a separação entre classes com o KS (K4).
O p-valor **por permutação dentro do KS** continua: é só o método de calcular o p-valor do KS
com empates, não o teste de permutação da acurácia. As funções (`spearman`,
`permutation_p_value`) seguem em `stats.py`; relatórios anteriores (ex.:
`reports/.../adr_2anos/README.md`) ainda as citam como registro histórico.

## Número mínimo de testes

1. **Analítico:** `n = z² · p(1−p) / E²`. Ex.: acurácia ~80%, margem ±5%, 95% de confiança →
   `n = 1,96² × 0,8 × 0,2 / 0,05² ≈ 246` avaliações.
2. **Empírico (curva de convergência):** para N = 5, 10, 20, 50…, sortear subamostras e medir
   quando acurácia, KS e JS estabilizam (ex.: largura do IC < 5%). É o "número mínimo de
   testes" medido — e um gráfico central da apresentação.

## Ablação — fatiar o pipeline

Cada variante liga/desliga uma etapa por configuração (sem mudar o código dos agentes):

| Variante | Isola |
|---|---|
| Só Python (`rubric_signal`, consenso) | O valor do LLM |
| LLM **sem pré-processamento** (dados crus) vs. **com** (snapshots calculados) | "Python calcula, LLM interpreta" |
| Sentimento em **uma** chamada vs. **duas** (rotular → agregar → decidir) | O pipeline em duas etapas |
| Master com vs. sem métricas de consenso | O consenso calculado |
| Especialista sozinho vs. time + master | O valor do multiagente (1ª simulação: só fundamentalista, ver acima) |
| Master ponderado (atual) vs. **hierárquico** (ação pelo fundamentalista, momento por técnico + sentimento) | A forma de combinar especialistas de horizontes diferentes |
| Régua do fundamentalista: Graham vs. lente "de analista" | Se a discordância com o gabarito vem do especialista principal |
| Com vs. sem perfil do investidor | Se o perfil muda a decisão como deveria |
| Com vs. sem conhecimento injetado (RAG) | O valor da injeção |
| Haiku vs. Sonnet vs. Opus; `effort` low vs. medium | O efeito do modelo |
| Aleatório / classe majoritária | O piso do acaso |

## RAG e injeções de conhecimento

Módulos de conhecimento em markdown (trechos de Graham, glossário, regras de cada perfil,
fatos relevantes da CVM) carregados **sob demanda por tool calling** (`get_knowledge(tema)`),
no mesmo mecanismo das ferramentas atuais — o mesmo conceito de skills / CLAUDE.md, sem
framework de orquestração. Entra como ablação (com vs. sem).

## Custo

Exemplo: 50 cenários × 30 repetições × 6 variantes = 9.000 execuções.

| Configuração | Por execução | Total |
|---|---|---|
| Pipeline todo em Haiku 5.5 | ~US$ 0,007 | ~US$ 63 |
| Especialistas Haiku + master Sonnet 5.5 | ~US$ 0,035 | ~US$ 300 |

Redutores: **Batch API** (50% de desconto); reaproveitar pareceres congelados e repetir só a
etapa ablada; usar a curva de convergência para não rodar repetições além do necessário.

## Plano de implementação

1. **Master v1 + orquestrador** ("modelo rodando") — `docs/master_agent.md`.
2. **Cenários + gabarito** — começar pelos sintéticos (opção A).
3. **Executor de experimentos** — cenário × variante × repetição → JSONL.
4. **Módulo estatístico** — acurácia, kappa, IC, KS, Wasserstein, JS, convergência.
5. **Ablações** — chaves no `config`.
6. **RAG / injeções.**

Arquivos previstos: `scenarios/` (cenários + gabarito), `portfolio_agents/experiments.py`
(executor), `portfolio_agents/stats.py` (métricas, matemática pura com testes),
chaves de ablação em `config.py`.

## Relação com o que já existe

- **Continua:** os três especialistas, o plano do master, point-in-time, cache congelado,
  log de custo por chamada, `details.cost`, `rubric_signal` (vira baseline de ablação).
- **Perde prioridade:** rotina diária live e diário de recomendações
  (`docs/migracao_assistente.md`); o live continua como **demonstração**. Funil semanal e
  backtest de carteira deixam de ser a avaliação.

## Decisões em aberto (levar ao orientador)

1. **Gabarito:** sintéticos (A) + oráculo por regras (B), com regressão (C) como baseline?
   Se a regressão for o gabarito, de onde vêm os rótulos?
2. **"Robusto com a realidade":** métrica principal = acerto vs. gabarito ou estabilidade
   entre repetições? (O desenho cobre ambas.)
3. **Unidade da recomendação:** buy/hold/sell por ativo (atual) ou pesos de carteira? A ata
   diz "otimização de portfólio", mas o gabarito descrito é compra/venda.
