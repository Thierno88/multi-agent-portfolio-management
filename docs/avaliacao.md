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
| **Kolmogorov-Smirnov** (`scipy.stats.ks_2samp`) | Se duas amostras vêm da mesma distribuição | Lotes de repetições entre si (estabilidade); variante com vs. sem uma etapa (a etapa muda o comportamento?) |
| **Wasserstein** (`scipy.stats.wasserstein_distance`) | **Quanto** duas distribuições diferem | Score contínuo `s × confiança` (−1 a +1) entre variantes e modelos |
| **Jensen-Shannon** (`scipy.spatial.distance.jensenshannon`) | Divergência entre distribuições categóricas (0 a 1) | Proporções buy/hold/sell entre repetições, variantes e modelos |
| **Teste de permutação** | Chance de a acurácia ser acaso | Embaralhar o gabarito milhares de vezes; acurácia real muito acima → não é acaso |
| Baselines | Piso de comparação | Aleatório; sempre a classe mais frequente; regressão simples |

`scipy` será uma dependência nova (pequena; só para esta etapa).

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
| Especialista sozinho vs. time + master | O valor do multiagente |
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
4. **Módulo estatístico** — acurácia, IC, KS, Wasserstein, JS, permutação, convergência.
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
