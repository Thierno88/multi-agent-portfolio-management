# TCC — Sistema multiagente de LLMs para gestão de portfólio

## Contexto
Trabalho de conclusão de curso (Ciência da Computação, PUC-Rio).
Sistema multiagente em que agentes especialistas (fundamentalista, técnico,
sentimento e, depois, risco) emitem análises para um agente gestor (master),
que gera a **recomendação** final para o perfil e o objetivo do investidor.
Mercado: **ações brasileiras (B3)**.

## Escopo (reunião com o orientador, 23/10/2026) — ver `docs/avaliacao.md`
O TCC avalia se a recomendação do sistema multiagente é **estatisticamente robusta** e se
essa robustez vem da **arquitetura**, não de acaso. **Retorno financeiro não é escopo.**
Entregáveis: (1) modelo rodando com as recomendações (especialistas + master);
(2) **gabarito** — dado um cenário (perfil + informações dos ativos), a resposta esperada;
(3) **acurácia por técnicas estatísticas** (repetições, média ± desvio, KS, Wasserstein,
Jensen-Shannon, teste de permutação) e o **número mínimo de testes** para um resultado robusto.
Recomendado: **ablação** (isolar a contribuição de cada etapa do pipeline) e pequenos
**RAGs / injeções de conhecimento**. Os agentes continuam os mesmos.
Referências principais: FinCon (arXiv 2407.06567), TradingAgents (arXiv 2412.20138),
AlphaAgents/BlackRock (arXiv 2508.11152). Notas em `docs/papers/`.

## Foco do TCC: computação, não finanças
A banca é de Ciência da Computação: o que será avaliado é a **parte computacional**. Finanças
é o domínio de aplicação, não a contribuição. Isso orienta código, documentação e apresentação:
- **Documentar sempre** (em `docs/` e ao explicar decisões): arquitetura dos agentes, como
  eles se comunicam (contrato JSON, `details`, padrões sequencial → debate → estado
  compartilhado), técnicas usadas (tool calling, saída estruturada por JSON Schema,
  pipeline em duas chamadas, separação "Python calcula / LLM interpreta", injeção de
  parâmetros pelo orquestrador, point-in-time como controle de vazamento de dados, cache
  para reprodutibilidade), escolha de modelos e `effort`, e métricas de engenharia
  (custo, tokens, latência, consistência entre execuções, comparação de modelos).
- Toda decisão de projeto deve ter o **porquê computacional** registrado (ex.: por que duas
  chamadas e não uma; por que o LLM não calcula números; por que cache por modelo).
- Regras financeiras (Graham, rubricas, pesos) entram como **configuração do domínio**:
  explicadas o suficiente para se entender o sistema, sem buscar precisão financeira.
- Preferir avaliações que a banca valoriza: comparação de arquiteturas e de modelos,
  ablações (ex.: "só números" vs. LLM — `rubric_signal`), custo × qualidade, reprodutibilidade,
  robustez estatística (o escopo atual — ver acima).

> **Histórico:** `docs/migracao_assistente.md` (20/10/2026) planejava um assistente avaliado
> por diário de recomendações. Foi **parcialmente substituído** pelo escopo acima: a ideia
> de "usuário informa os tickers → comprar/vender/manter" continua; a avaliação passa a ser
> por cenários com gabarito. O modo live fica como demonstração.

## Fase atual
Ordem:
0. ✅ Base comum (estrutura do repo, cliente de LLM com log, contrato dos agentes)
1. ✅ Agente técnico — snapshot de indicadores (retornos, volatilidade, SMA, RSI, MACD,
   força relativa vs. Ibovespa) via tool calling
2. ✅ Agente fundamentalista — base curada da CVM + checklist de Graham adaptado
   (ver `docs/fundamental_agent.md`); depois texto dos relatórios (RAG por seção)
3. ✅ Agente de sentimento — Google News RSS + rótulo por título feito pelo próprio LLM
   (sem FinBERT) + agregação em Python (ver `docs/sentiment_agent.md`). Falta calibrar a
   rubrica com execuções reais. Fatos relevantes da CVM (IPE) ficam para depois.
4. ✅ Master v1 + orquestrador (`docs/master_agent.md`) — comunicação sequencial /
   hub-and-spoke com estado compartilhado; v2 (agente como ferramenta) e v3 (debate)
   ficam como experimentos
5. ✅ Cenários + gabarito — gabarito principal: **consenso das corretoras nos ADRs**
   (ratings datados, `dataset/adr_ratings.db`), 11 empresas × último dia útil de cada mês,
   **jan/2018–out/2026 = 706 cenários**, perfil moderado, backtest. O consenso mensal do Yahoo
   para a B3 (`scripts/update_consensus.py`) fica como fonte secundária (só desde jul/2026).
6. ✅ Pasta `evaluation/` (separada do sistema): cenários + gabarito, executor retomável
   (`master_only` com pareceres congelados / `full`), `stats.py` (KS por permutação, K1, K2).
   Métricas: acurácia, acurácia balanceada, **kappa** (principal), IC por bootstrap por ação,
   baselines/ablação, KS (K4), Wasserstein, Jensen-Shannon; teste de permutação da acurácia e
   Spearman saíram da metodologia (02/12/2026). **Teto humano:** uma corretora contra o consenso
   das outras = acurácia 53,8%, kappa 0,19.
   Resultados (`evaluation/reports/haiku-5-5-low/adr_2018/`, `docs/avaliacao.md`): sistema com a
   régua original (real, LLM) 52,5% / kappa +0,03 (sempre hold: 56,2%); com a **régua de Graham
   adaptada** (simulação sem API): fundamentalista 56,7% / kappa +0,16, sistema 56,7% / +0,05,
   KS buy × sell D = 0,33. Melhora concentrada em 2024–2026.
   Faltam: **repetições do master** (K1, K2, média ± desvio; ~US$ 0,60 por repetição nos 706),
   confirmar a régua nova com o LLM (~US$ 1,80), relações metamórficas entre perfis.
7. Ablações (chaves no `config`) e RAG / injeções de conhecimento.
   Diagnóstico atual: o gargalo é o **limiar do master** (score ≥ +0,30): o fundamentalista
   diz buy em 225 de 706 casos, o sistema em 43. Em estudo: **H1** master hierárquico (ação
   pelo fundamentalista, momento por técnico + sentimento) ou limiar fixado antes de medir.
(O agente de risco entra depois do master.)

Fora do escopo: retorno financeiro como métrica, backtest de carteira, RAG histórico
2000–2020, reflexão do master.

## Restrições de infraestrutura
- Sem GPU e com pouco disco local: LLMs SEMPRE via API. Nunca baixar modelos localmente.
- Sem fine-tuning.
- Começar sem frameworks de orquestração (chamadas diretas com tool calling).
  Não adicionar LangChain/LangGraph/AutoGen sem perguntar antes.
- Arquivos grandes (ZIPs da CVM, COTAHIST): baixar, recortar o necessário, apagar o original.

## Regras de implementação (obrigatórias)
- **Point-in-time:** toda ferramenta de dados recebe `as_of_date` e só retorna
  informação disponível ANTES dessa data (pregões com data < as_of_date). Para filings,
  usar a data da PRIMEIRA entrega à CVM (`MIN(DT_RECEB)`), nunca a data de fim do período.
  Toda leitura da base passa por `data/store.py`. Nunca introduzir look-ahead bias.
  Única exceção: o **instante da decisão**, durante o pregão do próprio dia — o **preço de
  decisão** (`data/quotes.py`: abertura em backtest, cotação do momento em live,
  `PRICE_MODE`) e as **notícias** do agente de sentimento (`data/news.py`: até a abertura,
  10h, em backtest; até o momento da execução em live, `NEWS_MODE`). Os dois herdam de
  `config.RUN_MODE` (um modo só para o time inteiro).
- **`as_of_date` é injetado pelo orquestrador** em `run_tool`; o LLM nunca escolhe a data.
- **LLM não calcula números:** todo número vem de uma ferramenta determinística em Python.
  O LLM apenas interpreta. Comparações (ex.: distância do preço à média) já vêm calculadas.
- **Contrato de saída de todo agente (JSON):**
  `{"ticker", "as_of_date", "signal": "buy|hold|sell", "confidence": 0-1,
    "rationale", "evidence": [{"source", "date", "content"}]}`
  Ticker e data são sobrescritos pelo orquestrador, não confiados ao LLM.
  Campo opcional `details` (dict) com dados específicos do agente (ex.: notícias rotuladas
  do sentimento): preenchido pelo código, fora do schema do LLM; o master poderá lê-lo.
- **Reprodutibilidade:** ID de modelo fixo (nunca alias que muda sozinho), configuração em
  um único arquivo (`portfolio_agents/config.py`). O Haiku 5.5 não aceita temperatura
  customizada: o controle é `effort` fixo; a variação entre execuções deve ser medida.
  A API **não tem `seed`**: nos experimentos, "seed" do LLM = índice da repetição sobre
  entradas congeladas; seeds do Python só para sortear cenários, subamostras e bootstrap.
  Cada repetição precisa poder forçar chamada nova (o cache de rótulos reaproveita por modelo).
- **Logging:** salvar todo prompt, resposta, tokens e custo de cada chamada.
- Chaves de API apenas em `.env` (nunca commitadas; nunca no `.env.example`).

## Dados
- **Preços:** yfinance (`PETR4.SA`). Usar preço REAL negociado (sem ajuste por dividendos).
  O Yahoo corrige retroativamente por splits — isso é revertido em `data/prices.py`; os
  indicadores ajustam apenas pelos splits já ocorridos antes de `as_of_date`.
  Para empresas que saíram da bolsa, usar COTAHIST (B3) se o Yahoo não tiver.
- **Balanços:** CVM Dados Abertos — DFP (anual, 2010+) e ITR (trimestral, 2011+), arquivos
  ZIP/CSV. O índice lista todas as versões entregues com `DT_RECEB`, mas os demonstrativos
  só trazem os valores da ÚLTIMA versão (vazamento pequeno, documentado).
  NÃO usar balanços nem indicadores do yfinance (`.info` é só o valor atual; para PETR4 e
  VALE3 os balanços vêm em USD rotulados como BRL).
  Atenção ao LPA (`3.99`): vem com escala "MIL" mas já está em R$/ação, e os subcódigos
  (`3.99.01.01`, `.02`...) seguem a ordem das classes de cada empresa — identificar ON/PN
  pela descrição, nunca pelo código. Algumas empresas não informam LPA.
  Composição do capital (`shares`) só existe a partir do DFP 2020 e parte vem em milhares
  (corrigido na etapa `clean`; ver `scale_check`). Para LPA, usar sempre `store.annual_eps`.
- **Ticker → empresa:** FCA da CVM (`Codigo_Negociacao` → CNPJ). O FCA só tem tickers a
  partir de 2018; antes disso, raiz do ticker + `dataset/manual_ticker_map.csv`.
- **Dividendos:** yfinance, pela data ex. Faltam para tickers extintos/renomeados — usar a
  DFC da CVM (dividendos pagos) como alternativa, para não reintroduzir viés de sobrevivência.
- **Base curada:** `dataset/fundamentals.db`, construída por `scripts/build_dataset.py`;
  documentação completa em `docs/dataset.md`.
- **Selic:** Banco Central SGS série 432 (meta Copom), valor vigente em `as_of_date`.
  A API limita séries diárias a janelas de 10 anos por consulta.
- **Armazenamento da base curada:** SQLite.
- **Consenso de analistas (gabarito da avaliação):** Yahoo via yfinance, em base separada
  `dataset/analyst_consensus.db` (a fundamentalista fica congelada). Atualizar com
  `python scripts/update_consensus.py` (compara com a base e grava só o novo; mês encerrado
  nunca muda). O Yahoo só guarda 4 meses: o histórico é o que a base acumula. Ver
  `docs/avaliacao.md`.
- **Gabarito alternativo em estudo — ratings datados dos ADRs** (`upgrades_downgrades`,
  desde 2012; vazio para `.SA`): consenso reconstruído point-in-time (última nota de cada
  corretora nos 12 meses anteriores, ≥ 2 corretoras). Só 11 empresas valem a pena (VALE3,
  PETR4, UGPA3, ABEV3, TIMS3, ITUB4, BBDC4, VIVT3, SANB11, GGBR4, CSAN3). Regras, cobertura e
  limitações em `docs/avaliacao.md` ("Estratégia em estudo: gabarito pelos ADRs").
  Base versionada `dataset/adr_ratings.db`, atualizada por `python scripts/update_adr_ratings.py`
  (grava só eventos novos; evento gravado nunca muda). O `events.json` do teste `adr_2anos`
  continua congelado como o gabarito exato daquela rodada.

## Universo investível
- IBrX-50 aproximado: **top 50 por volume financeiro médio nos 12 meses anteriores**,
  presença ≥ 95% dos pregões (COTAHIST). Rebalanceado **todo janeiro**.
- Nunca usar a composição atual do índice para datas passadas (viés de sobrevivência).
- A base de dados coleta a **união** de todas as listas anuais (inclui empresas que caíram
  ou saíram da bolsa); o universo investível em cada data é só a lista vigente.

## Perfil do usuário
`user_profile.json` (lido por `portfolio_agents/user_profile.py`): `risk_profile`
(conservador | moderado | arrojado), `objective` (renda | crescimento | equilibrado), `notes`.
O perfil de risco é **injetado** nas ferramentas (como `as_of_date`, o LLM não escolhe) e
informado ao LLM na 1ª mensagem. No master, define os pesos do consenso (injetados) e
também vai na 1ª mensagem.

## Agente fundamentalista — checklist de Graham por perfil
Detalhes, origem dos limites e calibração em `docs/fundamental_agent.md`.
Calculado em Python; cada critério retorna valor, limite, passou/falhou/dados insuficientes
(falta de dado nunca reprova). Limites em `config.GRAHAM_PROFILES`:
| Critério | Conservador (defensivo) | Moderado | Arrojado (empreendedor) |
|---|---|---|---|
| Tamanho | no universo top 50 | idem | idem |
| Lucro positivo | 10 anos | 7 anos | 5 anos |
| Crescimento do LPA | +1/3 em 10 anos (médias 3a) | +20% em 7 anos (médias 2a) | último ano > 5 anos antes |
| P/L (LPA médio 3 anos) | ≤ máx(1,0/Selic; 10) | ≤ máx(1,25/Selic; 12) | ≤ máx(1,5/Selic; 15) |
| P/VP | ≤ 1,5 ou P/L×P/VP ≤ 1,5/Selic | ≤ 2,0 ou ≤ 2,5/Selic | ≤ 2,5 ou ≤ 3,75/Selic |
- **Adaptação ao mercado brasileiro (03/12/2026) — 5 critérios em vez dos 8 do livro:**
  critérios de **balanço removidos** (liquidez corrente e dívida LP / capital de giro reprovavam
  ~75% das grandes da B3, de capital intensivo; mesmo afrouxada, a dívida reprovava 72% porque o
  capital de giro é pequeno ou negativo — alavancagem fica só como contexto no snapshot);
  **piso no limite de P/L** (com a Selic, taxa de curto prazo, em 10–15%, 1,25/Selic reprovava
  quase o mercado todo); **dividendos removidos** (dividendo mínimo obrigatório pela Lei das S.A.:
  passava em ~94% dos casos). Rubrica: buy = P/L passa, ≥ 1 de price e quality ≥ 1;
  sell = nenhum de price e nenhum de quality; hold = o resto.
- Base de LPA ≤ 0 no crescimento reprova; lucro médio ≤ 0 no P/L reprova.
- Placar por grupo (quality / price) e rubrica de decisão sobre os grupos no
  prompt; o LLM segue a rubrica e só desvia com motivo explícito. Escala de confiança
  explícita no prompt.
- Financeiras (bancos, seguradoras): "Graham não aplicável"; o LLM as julga só por LPA,
  P/L e dividendos. Não buscar precisão financeira além disso (foco do TCC é a arquitetura).
- Tickers sem empresa, sem balanço ou sem preço são **descartados** (não tratar todos os casos).
- O LLM decide o sinal seguindo a rubrica do prompt (não há regra fixa no código).
- Patrimônio usado no P/VP: consolidado (inclui minoritários).
- A ferramenta informa a Selic e sua posição nos últimos 10 anos (só passado), e o prompt
  traz uma regra genérica sobre juros em extremos. Nunca narrar eventos específicos
  (ex.: pandemia) no prompt — isso é look-ahead em texto.
- Período 2020–2021 (Selic 2%) não é excluído; analisar separadamente.

## Agente de sentimento
Detalhes em `docs/sentiment_agent.md`. Duas chamadas ao LLM por ticker:
1. **classificação** (sem ferramentas): cada título recebe sentiment (positive/neutral/
   negative) + relevance (company/market/irrelevant) + nota; rótulos gravados no cache por modelo;
2. **decisão** (`base.run_agent`): ferramentas com o resumo agregado em Python
   (`sentiment.py`); o LLM segue a rubrica (limites `config.SENTIMENT_*`).
- **Uso: live, no meio do dia.** Notícias de **hoje** (00:00 até o corte, peso maior) +
  **3 dias corridos anteriores** (peso menor): `NEWS_DAY_WEIGHTS` = hoje 1,0; −1 0,5;
  −2 0,3; −3 0,2. Peso final = relevância (company 1,0; market 0,5) × dia.
  Saldos `net_today`, `net_previous`, `net_weighted` (o da rubrica) e a virada
  `shift_today_vs_previous`. Horizonte curto (dias, até ~2 semanas).
- Corte (`NEWS_MODE`, padrão live): live = momento da execução (exige as_of_date = hoje);
  backtest = abertura do pregão de as_of_date (10h), o mesmo instante do preço de decisão.
- Notícias: Google News RSS (`intitle:` + `after:/before:`, uma busca por dia).
  Nunca combinar `site:` com OR na busca: o Google passa a ignorar as datas. Veículos são
  filtrados em Python (`config.NEWS_SOURCES`). Nomes de busca em `dataset/news_aliases.csv`.
- Cache congelado em `cache/news/<ticker>/<as_of>_<HHMM>_<modo>.json`.
- Sem notícia relevante: hold com confiança 0,2, sem a chamada de decisão.
- Não usa o perfil do usuário; ticker sem notícia não é descartado.

## Agente master e orquestrador
Detalhes em `docs/master_agent.md`. `team.run_team()` roda, por ticker, os três especialistas
em paralelo (`TEAM_PARALLEL`) → `TeamState` (estado compartilhado; falha vira `missing`) →
`consensus.compute()` (Python: pesos por perfil × objetivo, votos, `weighted_score =
Σ peso × confiança × s / Σ peso`, acordo, divergências, `rubric_signal`) → `master.decide()`
(LLM, `base.run_agent` com `MASTER_OUTPUT_SCHEMA`) → registro JSONL autocontido em
`outputs/recommendations/<as_of>/<run_id>.jsonl`.
- Ação final: **comprar / manter / vender** (= buy / hold / sell; sem posição do usuário).
- Preenchido pelo código: `action`, `agent_views`, `details` (consenso, as três saídas,
  custo e latência por agente); confiança ≤ 0,6 com especialista ausente, aplicado em código.
- Pesos e limites em `config.MASTER_*`; modelo em `config.AGENT_LLM["master"]` (Haiku por ora).
- Os quatro agentes de uma execução compartilham o `run_id` nos logs.

## Execução e custo
- Uma execução do agente por ticker. Modelo e effort por agente em `config.AGENT_LLM`.
- Os tickers vêm do usuário (por ora, lista fixa no `main.py`).
- **Experimentos** são o maior custo (ex.: 50 cenários × 30 repetições × 6 variantes ≈
  9.000 execuções ≈ US$ 63 tudo em Haiku): usar Batch API (50% de desconto), reaproveitar
  pareceres congelados e repetir só a etapa ablada, e a curva de convergência para não
  rodar repetições além do necessário. Estimar o custo e pedir aprovação antes de rodar.
- O horizonte (técnico ~4 semanas, fundamentalista 6–12 meses, sentimento dias–2 semanas)
  é tratado no master.
- Funil semanal (triagem Python → top 10 → agentes) perdeu prioridade com o novo escopo;
  `graham.py` continua como ferramenta do fundamentalista.

## Limitações a documentar no TCC
- O LLM foi treinado com dados posteriores às datas do backtest e pode "lembrar" o que
  aconteceu, mesmo com dados point-in-time. Teste possível: anonimizar ticker e empresa.
- Dividendos não descontados dos preços; universo é uma aproximação do IBrX-50 oficial.
- Sentimento retroativo: cobertura do Google para datas antigas é incompleta, e o LLM
  pode lembrar manchetes famosas.
- Gabarito por regras (oráculo) é parcialmente circular — o LLM recebe a mesma rubrica no
  prompt; mede aderência, não "acerto". Cenários sintéticos têm gabarito inequívoco, mas
  são artificiais.

## Estrutura do código
`portfolio_agents/`: `config.py`, `contract.py`, `llm.py` (cliente + log + `usage`),
`data/` (fontes, point-in-time, `news.py`), `indicators.py` / `sentiment.py` /
`consensus.py` (matemática pura), `tools/` (snapshots + schemas de ferramentas +
`run_tool`), `agents/` (prompt + loop), `team.py` (orquestrador do time).
`app.py` (raiz): painel Streamlit — só entrada e exibição; chama `team.run_team()` com
`on_progress` (andamento na thread principal); data de hoje = live, passada = backtest
(`config.set_run_mode`).
`evaluation/`: `labels.py`, `scenarios.py`, `runner.py`, `stats.py`, `experiments/`
(rodar com `python -m evaluation.experiments.<nome>`); `results/` fora do Git, `reports/` versionado.
Rodar com o venv: `.\.venv\Scripts\python.exe main.py` ou `.\.venv\Scripts\streamlit.exe run app.py`; testes: `pytest` (`-m network`
para os que acessam a internet).

## Estilo
- Python, código simples e legível; funções pequenas e testáveis.
- Todo arquivo .py começa com uma docstring dizendo o que ele faz (inclusive testes e
  `__init__.py`).
- Testes para as ferramentas determinísticas (indicadores, filtro temporal).
