# Fluxo completo do projeto

Este documento segue o caminho dos dados e das chamadas, do clique do usuário até a
recomendação final, citando o arquivo e a função de cada passo. Para detalhes de cada
peça, ver os documentos específicos em `docs/`: `dataset.md`, `fundamental_agent.md`,
`sentiment_agent.md`, `master_agent.md` e `avaliacao.md`.

Estado descrito: 05/11/2026 (painel Streamlit, time com master v1, avaliação E1/E2).

---

## 0. Mapa das pastas

```
TCC/
├── app.py                     painel Streamlit (entrada + exibição)
├── main.py                    mesma coisa pelo terminal (variáveis "EDITE AQUI")
├── user_profile.json          perfil padrão do investidor (risco, objetivo, notas)
├── .env                       ANTHROPIC_API_KEY (nunca vai para o Git)
│
├── portfolio_agents/          O SISTEMA
│   ├── config.py              toda constante ajustável (modelos, pesos, limites, modos)
│   ├── contract.py            contrato JSON: AgentOutput, MasterDecision, schemas
│   ├── llm.py                 LLMClient: chama a API e registra cada chamada no log
│   ├── user_profile.py        UserProfile (risco + objetivo), load()
│   ├── team.py                ORQUESTRADOR: especialistas -> consenso -> master
│   │
│   ├── agents/                prompt + loop de conversa de cada agente (onde há LLM)
│   │   ├── base.py            run_agent(): loop genérico de tool calling
│   │   ├── technical.py       agente técnico
│   │   ├── fundamental.py     agente fundamentalista
│   │   ├── sentiment_classifier.py  chamada 1 do sentimento (rotula as notícias)
│   │   ├── sentiment.py       agente de sentimento (chamada 2)
│   │   └── master.py          agente master (decisão final)
│   │
│   ├── tools/                 ferramentas que o LLM pode chamar (Python, sem LLM)
│   │   ├── technical.py       get_technical_snapshot, get_recent_prices
│   │   ├── fundamental.py     get_graham_checklist, get_fundamental_snapshot, get_financial_history
│   │   ├── sentiment.py       get_sentiment_snapshot, get_headlines
│   │   ├── master.py          get_team_report (vai na 1ª mensagem), get_specialist_detail
│   │   └── common.py          arredondamento e formatação de números
│   │
│   ├── indicators.py          matemática do técnico (SMA, RSI, MACD, força relativa...)
│   ├── fundamentals.py        matemática do fundamentalista (tabela anual, P/L, DY, CAGR...)
│   ├── graham.py              os 7 critérios de Graham por perfil + placar por grupo
│   ├── sentiment.py           matemática do sentimento (pesos, saldos, rubrica)
│   ├── consensus.py           matemática do master (pesos, score, divergências, rubrica)
│   │
│   └── data/                  acesso a dados, sempre point-in-time
│       ├── store.py           TODA leitura da base SQLite passa por aqui
│       ├── prices.py          preços do Yahoo (reverte o ajuste de splits) + cache CSV
│       ├── quotes.py          preço de decisão (abertura em backtest / cotação em live)
│       ├── news.py            notícias do Google News filtradas + cache congelado
│       ├── eps.py             LPA por classe de ação, checagem de escala
│       ├── analyst_consensus.py  base do gabarito (consenso dos analistas)
│       ├── db.py, mapping.py, universe.py, sources/   construção da base
│       └── test.py            arquivo para você rodar consultas SQL na base
│
├── scripts/
│   ├── build_dataset.py       constrói dataset/fundamentals.db
│   └── update_consensus.py    atualiza dataset/analyst_consensus.db
│
├── dataset/                   bases versionadas (fundamentals.db, analyst_consensus.db, CSVs)
├── evaluation/                A AVALIAÇÃO (separada do sistema)
├── tests/                     pytest (sem rede nem API, exceto os marcados "network")
│
├── cache/      (fora do Git)  preços, notícias e rótulos das notícias
├── logs/       (fora do Git)  todo prompt, resposta, tokens e custo
└── outputs/    (fora do Git)  recomendações gravadas (JSONL)
```

**Regra para se orientar:** `agents/` é onde o LLM aparece. Tudo em `tools/`, `data/` e
nos módulos de matemática (`indicators.py`, `graham.py`, `sentiment.py`, `consensus.py`...)
é Python determinístico e testável.

---

## 1. O fluxo numa página

```
 FASE A — dados (de vez em quando, sem LLM)
   scripts/build_dataset.py ──► dataset/fundamentals.db
   scripts/update_consensus.py ──► dataset/analyst_consensus.db
   (preços e notícias entram no cache/ sozinhos, na hora do uso)

 FASE B — uma execução do time (a cada clique em "Analisar")
   app.py / main.py
     └─► team.run_team(tickers, data, perfil)
           para cada ticker:
             ├─ thread 1: agents/technical.analyze   ──► tools/technical ──► data/prices
             ├─ thread 2: agents/fundamental.analyze ──► tools/fundamental ──► data/store, quotes
             └─ thread 3: agents/sentiment.analyze   ──► data/news ──► classifier ──► tools/sentiment
                    │ (os três usam agents/base.run_agent + llm.LLMClient)
                    ▼
             TeamState (estado compartilhado)
                    ▼
             consensus.compute()   (Python: pesos, score, divergências, rubric_signal)
                    ▼
             agents/master.decide() (LLM)  ──► MasterDecision
                    ▼
             outputs/recommendations/<data>/<run_id>.jsonl   +   logs/<data>/*.jsonl
     ◄── decisões voltam para a tela

 FASE C — avaliação (sob demanda)
   evaluation/scenarios ──► runner (backtest, pareceres congelados) ──► results/ (JSONL)
                                                              └──► experiments/e1, e2 ──► reports/
```

---

## 2. Fase A — preparação dos dados

### 2.1 Base fundamentalista: `scripts/build_dataset.py`

Roda uma vez (ou quando quiser atualizar) e gera `dataset/fundamentals.db` (SQLite).
Etapas, nesta ordem:

| Etapa | Fonte | O que faz | Tabela |
|---|---|---|---|
| `selic` | Banco Central (SGS série 432) | Meta Selic diária, em janelas de 10 anos | `selic` |
| `liquidity` | B3 COTAHIST (arquivo de largura fixa dentro do ZIP) | Volume financeiro diário por ticker | `liquidity` |
| `universe` | `liquidity` | Top 50 por volume dos 12 meses anteriores, presença ≥ 95%, rebalanceado todo janeiro | `universe` |
| `fca` | CVM FCA (2018+) + `dataset/manual_ticker_map.csv` | Liga ticker → empresa (CNPJ) | `companies`, `tickers` |
| `dfp` | CVM DFP (balanços anuais) | Contas do balanço, DRE e DFC; data da 1ª entrega (`MIN(DT_RECEB)`) | `filings`, `accounts`, `shares` |
| `clean` | — | Corrige ações que vieram em milhares (`scale_check`) | `shares` |
| `yahoo` | yfinance | Dividendos e splits | `dividends`, `splits` |

Os ZIPs grandes são baixados, recortados e apagados. Detalhes e limitações em `docs/dataset.md`.

### 2.2 Gabarito: `scripts/update_consensus.py`

Baixa do Yahoo (yfinance) as contagens de recomendação dos analistas (strong buy … strong
sell) e grava em `dataset/analyst_consensus.db`, tabela `consensus_monthly`. O Yahoo só
guarda 4 meses, então **o histórico é o que a base acumula**: rodar de tempos em tempos.
Mês encerrado (`final = 1`) nunca muda.

### 2.3 O que entra sozinho no cache (`cache/`)

| O quê | Quem grava | Por quê |
|---|---|---|
| Histórico de preços (CSV por ticker) | `data/prices.load_history` | Não baixar de novo; o ajuste de split do Yahoo é revertido |
| Notícias de um ticker numa data | `data/news.get_news` → `cache/news/<ticker>/<data>_<HHMM>_<modo>.json` | Congelar o conjunto de notícias: repetir a análise vê exatamente as mesmas |
| Rótulos das notícias | `agents/sentiment_classifier.classify` (no mesmo JSON, por modelo) | Não pagar duas vezes pela mesma classificação; trocar de modelo gera rótulos novos |

---

## 3. Fase B — uma execução, passo a passo

Exemplo: o usuário abre o painel, digita **PETR4**, deixa a data de **hoje**, escolhe
perfil **moderado** e objetivo **equilibrado**, e clica em **Analisar**.

### Passo 1 — Entrada: `app.py`

1. `sidebar_profile()` lê `user_profile.json` (via `user_profile.load()`) para preencher a
   barra lateral. O usuário pode trocar risco, objetivo, notas e o pedido ao time. O
   resultado é um `UserProfile("moderado", "equilibrado", "")`, que valida os valores.
2. `parse_tickers("PETR4")` → `["PETR4"]` (maiúsculas, sem `.SA`, sem repetidos).
3. `run()` decide o **modo**: data = hoje → `live`; data passada → `backtest`. Chama
   `config.set_run_mode(mode)`, que iguala `RUN_MODE`, `PRICE_MODE` e `NEWS_MODE` (um modo
   só para o time inteiro).
4. Chama `team.run_team(tickers, data, perfil, request=..., on_progress=...)`.
   `on_progress` é a função que escreve o andamento na caixa de status da tela.

`main.py` faz o mesmo pelo terminal, com as variáveis do bloco "EDITE AQUI".

### Passo 2 — Preparação da execução: `team.run_team()` (`portfolio_agents/team.py`)

1. `run_id = new_run_id()` (ex.: `235053_6dc321`): identifica esta execução em todos os logs.
2. `make_clients(run_id)` cria **um `LLMClient` por agente** (técnico, fundamentalista,
   sentimento, master), cada um com o modelo e o `effort` de `config.AGENT_LLM`. Cada
   cliente soma o próprio custo e grava em `logs/<data>/<run_id>_<agente>.jsonl`.
3. Define onde gravar: `outputs/recommendations/<data>/<run_id>.jsonl`.
4. Para cada ticker, chama `analyze_ticker()`. Se der erro no master, o ticker vai para
   `skipped` e os outros seguem.

### Passo 3 — Especialistas em paralelo: `analyze_ticker()` → `run_specialists()`

1. `on_progress("PETR4", "specialists", None)`: a tela mostra "especialistas rodando…".
2. `run_specialists()` abre um `ThreadPoolExecutor` com 3 threads (se
   `config.TEAM_PARALLEL`). Os três especialistas são independentes e passam a maior parte
   do tempo esperando rede (API e Yahoo), por isso o paralelismo reduz a latência.
3. Cada thread roda `run_specialist(agent, ...)`:
   - guarda o uso do cliente antes (`usage(llm)`) e o relógio;
   - chama o especialista via `SPECIALIST_RUNNERS[agent]` (`_technical`, `_fundamental`,
     `_sentiment`);
   - **se der erro** (sem balanço, sem notícias, falha de rede), não derruba o time: vira
     `error` com o motivo;
   - devolve um `SpecialistResult(agent, output, error, cost, latency_s)`, com o custo
     calculado como a diferença de uso antes/depois (`usage_diff`).
4. Os três resultados formam o **`TeamState`**: o estado compartilhado que o master vai ler.
5. `on_progress("PETR4", "master", state)`: a tela mostra o sinal de cada especialista.

O que cada especialista faz por dentro está nos passos 4 a 7.

### Passo 4 — O loop comum dos especialistas: `agents/base.run_agent()`

Técnico, fundamentalista, sentimento (chamada 2) e master usam **o mesmo loop**. Cada
agente só fornece o `SYSTEM_PROMPT`, a lista de ferramentas (`TOOLS`) e a função `run_tool`.

```
build_user_message()      "Ticker: PETR4 / Analysis date: 2026-11-05 / Investor risk profile: ... / Request: ..."
        │
        ▼
llm.create(system, messages, tools, output_config={effort, format: json_schema})   ← CHAMADA À API
        │
        ├── stop_reason = "tool_use"  → o LLM pediu ferramentas
        │       _run_tools(): para cada pedido, run_tool(nome, input, as_of_date, **tool_kwargs)
        │       (data e perfil INJETADOS pelo código; erro vira tool_result com is_error)
        │       adiciona a resposta + os resultados à conversa → volta para llm.create
        │
        ├── stop_reason = "end_turn"  → resposta final: JSON no formato do schema
        │       data.update(ticker=..., as_of_date=...)   (sobrescreve o que o LLM escreveu)
        │       return AgentOutput(**data)                 (valida signal e confidence)
        │
        └── "refusal" / "max_tokens" → erro (vira `missing` no time)
```

Pontos importantes:
- **Saída estruturada:** `output_config.format` com o JSON Schema
  (`contract.AGENT_OUTPUT_SCHEMA`) obriga o modelo a responder exatamente
  `{ticker, as_of_date, signal, confidence, rationale, evidence[]}`.
- **Injeção:** `as_of_date` e `tool_kwargs` (perfil, notícias, estado do time) são passados
  pelo código a cada ferramenta; o LLM só escolhe *qual* ferramenta e argumentos inofensivos
  (ex.: quantos anos de histórico).
- **Normalmente são 2 chamadas:** a 1ª pede as ferramentas; a 2ª, com os resultados,
  responde o JSON. O limite é `MAX_TURNS = 6`.
- **Log:** cada `llm.create` grava uma linha no JSONL do agente, com o prompt inteiro, a
  resposta, os tokens, o custo (`call_cost` com `config.MODEL_PRICES`) e a latência.

### Passo 5 — Agente técnico

`team._technical` → `agents/technical.analyze()` → `base.run_agent(...)` com
`tools/technical.TOOLS`.

1. O LLM pede `get_technical_snapshot`.
2. `tools/technical.get_technical_snapshot("PETR4", data)`:
   - `data/prices.get_ohlcv()` busca ~400 dias de preços **anteriores** à data (cache CSV;
     o ajuste de split do Yahoo é revertido para ter o preço realmente negociado);
   - `indicators.split_adjust()` reajusta só pelos splits já ocorridos antes da data;
   - o mesmo para o Ibovespa (`^BVSP`);
   - calcula em Python (`indicators.py`): retornos (1d, 5d, 21d, 63d, 126d, 252d),
     volatilidade anualizada, SMA 20/50/200 e a distância do preço a cada uma, RSI 14,
     MACD 12/26/9 (com o último cruzamento) e força relativa contra o Ibovespa.
3. Opcionalmente, `get_recent_prices` (últimos pregões).
4. O LLM interpreta tendência, momento e força relativa e devolve buy/hold/sell para ~4 semanas.

### Passo 6 — Agente fundamentalista

`team._fundamental` primeiro chama `fundamental.check_ticker()`: sem empresa, sem balanço
ou sem preço → `LookupError` (descartado **sem gastar API**). Depois,
`agents/fundamental.analyze(..., profile=perfil)` → `base.run_agent(...)` com
`user_context = perfil.as_prompt_lines()` e `tool_kwargs = {"profile": "moderado"}`.

1. O LLM pede `get_graham_checklist` e `get_fundamental_snapshot` (às vezes
   `get_financial_history`).
2. As ferramentas usam `tools/fundamental.load_context(ticker, data)` (com cache em memória),
   que reúne **só o que era público antes da data**:
   - `store.company_of` (ticker → empresa);
   - `store.annual_accounts` (balanços com 1ª entrega antes da data) → `fundamentals.annual_table`;
   - `store.annual_eps` (LPA da classe do ticker) ajustado por splits;
   - `store.dividends`, `store.splits`;
   - `quotes.decision_price` (em live, a cotação do momento; em backtest, a abertura do dia);
   - `store.selic_at` e `store.selic_history` (10 anos);
   - patrimônio por ação e se o ticker está no universo top 50.
3. `graham.evaluate(inputs, perfil)` aplica os 7 critérios com os limites de
   `config.GRAHAM_PROFILES["moderado"]`. Cada critério sai como pass/fail/insufficient_data/
   not_applicable. `graham.summary()` agrupa em **quality / balance / price**.
4. O prompt traz a **rubrica dos grupos** (buy se P/L passa, quality ≥ 2 e balance ≥ 1; sell
   se o preço não passa e a qualidade é fraca, ou o balanço falha e há prejuízos). O LLM a
   segue e só desvia com motivo explícito. O objetivo do investidor (renda/crescimento)
   desempata casos limítrofes.
5. Financeiras: "Graham não aplicável"; o LLM julga só por LPA, P/L e dividendos.

### Passo 7 — Agente de sentimento (duas chamadas ao LLM)

`team._sentiment` → `agents/sentiment.analyze(ticker, data, llm, mode)`:

1. **Busca (Python):** `data/news.get_news()`:
   - corte: live = agora; backtest = 10h do dia (`config.NEWS_BACKTEST_CUTOFF`);
   - janela: de 00:00 de 3 dias antes até o corte;
   - termos: o ticker + nomes de `dataset/news_aliases.csv`;
   - Google News RSS (`data/sources/google_news.py`) com `intitle:` e `after:/before:`;
   - filtros: veículos permitidos (`config.NEWS_SOURCES`), título precisa citar a empresa,
     duplicadas viram uma (com `n_sources`);
   - grava o lote em `cache/news/...` (congelado).
2. **Chamada 1 — classificação (LLM, sem ferramentas):**
   `sentiment_classifier.classify()` envia os títulos em lotes de 40 e recebe, por título,
   `sentiment` (positive/neutral/negative), `relevance` (company/market/irrelevant) e uma
   nota. Os rótulos ficam no cache, por modelo.
3. **Agregação (Python):** `sentiment.summary()` dá peso a cada notícia
   (relevância × dia: hoje 1,0; −1 dia 0,5; −2 0,3; −3 0,2) e calcula `net_today`,
   `net_previous`, `net_weighted` e a virada `shift_today_vs_previous`.
4. **Sem notícia relevante:** `no_news_output()` → hold com confiança 0,2, **sem** a chamada 2.
5. **Chamada 2 — decisão (LLM):** `base.run_agent(...)` com `tool_kwargs={"news": ctx}`.
   O LLM pede `get_sentiment_snapshot` (o resumo) e, se quiser, `get_headlines`; segue a
   rubrica (saldo ≥ +0,25 → buy; ≤ −0,25 → sell; menos de 2 notícias → hold).
6. `build_details()` anexa em `output.details` as notícias rotuladas, o resumo, a
   `rubric_signal` só em Python e o custo separado (classificação vs. decisão). Quem preenche
   é o código, não o LLM.

O sentimento **não usa o perfil**: notícia é dado de mercado; quem cruza com o perfil é o master.

### Passo 8 — Estado compartilhado: `TeamState`

```
TeamState(ticker="PETR4", as_of_date=..., mode="live", profile=UserProfile(moderado, equilibrado))
  results = {
    "technical":   SpecialistResult(output=AgentOutput(signal="buy",  confidence=0.70, ...), cost, latency),
    "fundamental": SpecialistResult(output=AgentOutput(signal="sell", confidence=0.60, ...), ...),
    "sentiment":   SpecialistResult(output=AgentOutput(signal="buy",  confidence=0.50, details={news...}), ...),
  }
  views()   -> {"technical": {"signal": "buy", "confidence": 0.7}, ...}   (só quem respondeu)
  missing() -> {}                                                        (quem falhou e por quê)
  to_dict() / from_dict()  -> congela os pareceres (a avaliação repete só o master sobre eles)
```

Se nenhum especialista respondeu, `decide_on_state()` devolve `None` e o ticker é
descartado sem chamar o master.

### Passo 9 — Consenso em Python: `consensus.compute(views, "moderado", "equilibrado")`

1. **Pesos** (`weights`): `config.MASTER_AGENT_WEIGHTS["moderado"]` = técnico 0,33,
   fundamentalista 0,40, sentimento 0,27; × ajuste do objetivo
   (`MASTER_OBJECTIVE_ADJUST`; equilibrado não muda nada); renormalizados entre os
   especialistas presentes (ausente não pesa).
2. **Score ponderado** (−1 a +1): `Σ peso × confiança × s / Σ peso`, com s = +1 buy,
   0 hold, −1 sell. No exemplo:
   `0,33×0,70×(+1) + 0,40×0,60×(−1) + 0,27×0,50×(+1) = 0,231 − 0,240 + 0,135 = 0,126`.
3. **Votos e maioria:** 2 buy, 1 sell → maioria buy, `agreement` = 2/3.
4. **Divergências:** pares buy × sell → `["technical(buy) vs fundamental(sell)", "sentiment(buy) vs fundamental(sell)"]`.
5. **`rubric_signal`:** a rubrica do master aplicada só aos números. Com divergência → hold
   (mesmo sem divergência, 0,126 está entre −0,30 e +0,30 → hold). Serve de baseline
   "sem LLM" nas ablações.

### Passo 10 — Master: `agents/master.decide(state, consensus, llm, request)`

1. `tools/master.get_team_report()` monta o **dossiê**: sinal, confiança, horizonte e
   justificativa de cada especialista, o resumo do sentimento (saldos + até 3 manchetes de
   hoje) e o consenso inteiro. Vai **na 1ª mensagem** (como ferramenta, o master às vezes
   decidia sem ler).
2. `base.run_agent(...)` com `output_schema=MASTER_OUTPUT_SCHEMA` e
   `output_cls=MasterDecision`. O LLM só chama `get_specialist_detail` se quiser investigar
   uma divergência (evidências e `details` completos de um especialista).
3. O LLM segue a rubrica (score ≥ +0,30 buy; ≤ −0,30 sell; divergência → hold salvo motivo
   claro; conservador exige fundamentalista presente e não-sell e acordo ≥ 2/3) e devolve:
   `signal`, `confidence`, `rationale`, `evidence`, `horizon` (curto/medio/longo),
   `key_risks`, `divergences`, `profile_fit`.
4. **O código completa** (o LLM não escreve isto):
   - `action` = comprar/manter/vender (derivado de `signal`);
   - confiança limitada a 0,6 se faltou especialista (`MASTER_MISSING_MAX_CONFIDENCE`);
   - `agent_views`: voto, peso e se concorda com o master, por especialista;
   - `details`: modo, perfil, consenso, `rubric_signal`, `agrees_with_rubric`, as três saídas.
5. De volta em `team.decide_on_state()`: `details["cost"]` (por agente + total) e
   `details["latency_s"]` (por agente, especialistas em paralelo, master, total).

### Passo 11 — Registro: `team._append()` e `logs/`

- `outputs/recommendations/2026-11-05/<run_id>.jsonl`: uma linha por ticker com a
  `MasterDecision` inteira (decisão + as três saídas + consenso + custo + latência).
  É autocontida: dá para reconstruir a análise sem os logs.
- `logs/2026-11-05/<run_id>_technical.jsonl`, `..._fundamental.jsonl`,
  `..._sentiment.jsonl`, `..._master.jsonl`: cada chamada à API, com o prompt completo, a
  resposta, os tokens, o custo e a latência. Os quatro compartilham o `run_id`.

### Passo 12 — Exibição: `app.py`

`run_team` devolve um `TeamRun(run_id, mode, decisions, skipped, clients, record_path)`,
que fica em `st.session_state["run"]` (interagir com a página não chama a API de novo).
`show_run()` desenha:
- **Resumo:** tabela com uma linha por ticker;
- **uma aba por ticker** (`show_ticker`):
  - `show_master`: recomendação, confiança, horizonte, score, explicação, riscos e divergências;
  - `show_specialist` × 3: sinal, confiança, peso, explicação, evidências (e notícias no sentimento);
  - `show_cost`: custo e latência por agente.

---

## 4. Fase C — avaliação (`evaluation/`)

A avaliação é separada do sistema: importa `portfolio_agents`, mas o sistema não sabe que
ela existe. Os modelos dos experimentos ficam em `evaluation/config.py` (`EVAL_LLM`),
independentes do `config.AGENT_LLM` do painel.

```
dataset/analyst_consensus.db
   └─► evaluation/scenarios.build()    um cenário por (ticker, mês fechado)
         data de decisão = último dia útil do mês; gabarito = labels.label_from_mean()
   └─► scenarios.sample()              subconjunto reproduzível, estratificado pelo gabarito
   └─► evaluation/runner.run()         SEMPRE em backtest (config.set_run_mode("backtest"))
         master_only: especialistas 1x → results/<modelos>/frozen/<cenário>.json (TeamState.to_dict)
                      cada repetição: só o master (team.decide_on_state sobre o estado congelado)
         full:        cada repetição roda o time inteiro (o sentimento rotula de novo)
         retomável: pula o que já está no JSONL
   └─► results/<modelos>/<experimento>/*.jsonl   (fora do Git)
   └─► experiments/e1_consistency.py   repetido N vezes, responde o mesmo? (KS, concordância, curva)
       experiments/e2_validity.py      concorda com o gabarito? (acurácia ± desvio, IC bootstrap,
                                       kappa, permutação, baselines, Wasserstein, JS, nº mínimo)
   └─► reports/<modelos>/<experimento>/  summary.json + CSVs (versionados)
```

- **Gabarito** (`labels.py`): média das contagens dos analistas (1 = compra forte … 5 = venda
  forte); < 2,5 buy, 2,5–3,5 hold, ≥ 3,5 sell. Comparado com o sistema em perfil moderado.
- **"Seed" do LLM:** a API não tem seed; seed = índice da repetição sobre entradas
  congeladas. Seeds do Python só sorteiam cenários, metades e bootstrap.
- **Custo:** `e1_consistency.py` sem `--run` só mostra o plano e o custo estimado;
  `--run` gasta API; `--analyze` só analisa o que já rodou.
- **Estado atual:** E2 nos cenários mensais: sistema 13,5% de acurácia, só o fundamentalista
  ≈ 22%, kappa ≈ 0 nos dois. Hipóteses H1 (master hierárquico) e H2 (régua do
  fundamentalista) em `docs/avaliacao.md`.

---

## 5. Onde cada regra do projeto é garantida

| Regra | Onde está no código |
|---|---|
| **Point-in-time** (só dados antes de `as_of_date`) | `data/store.py` (filings por `MIN(DT_RECEB)`, dividendos, splits, Selic, universo), `data/prices.filter_before`, `data/news.window_start`/`cutoff_for`, `indicators.split_adjust` (só splits conhecidos) |
| Exceção: o instante da decisão | `data/quotes.decision_price` (abertura / cotação do momento) e o corte de `data/news` (10h / agora), ambos por `config.RUN_MODE` |
| **LLM não calcula** | Todo número vem de `tools/*` → `indicators`, `fundamentals`, `graham`, `sentiment`, `consensus`; os prompts dizem "never compute new numbers" |
| **Data e perfil injetados** | `base._run_tools` passa `as_of_date` e `tool_kwargs`; os schemas das ferramentas não têm campo de data |
| **Contrato JSON** | `contract.py` (schemas + validação); `base.run_agent` sobrescreve ticker e data |
| **`details` pelo código** | `sentiment.build_details`, `master.decide`, `team.decide_on_state` |
| **Modelo fixo + configuração única** | `config.AGENT_LLM` (IDs completos), `llm.LLMClient` recusa modelo sem preço |
| **Log de tudo** | `llm.LLMClient.create` → `_log` |
| **Reprodutibilidade** | caches congelados (`cache/news`, rótulos por modelo), `TeamState.to_dict/from_dict`, `run_id` |
| **Falha não derruba o time** | `team.run_specialist` (erro vira `missing`), `team.run_team` (erro no master vira `skipped`), `base._run_tools` (erro de ferramenta vira `is_error` para o LLM) |

---

## 6. Arquivos gerados numa execução

| Arquivo | Conteúdo | Git? |
|---|---|---|
| `outputs/recommendations/<data>/<run_id>.jsonl` | Uma `MasterDecision` completa por ticker | Não |
| `logs/<data>/<run_id>_<agente>.jsonl` | Cada chamada à API (prompt, resposta, tokens, custo, latência) | Não |
| `cache/news/<ticker>/<data>_<HHMM>_<modo>.json` | Notícias do lote + rótulos por modelo | Não |
| `cache/` (preços) | Histórico OHLCV por ticker | Não |
| `evaluation/results/<modelos>/...` | Execuções brutas e pareceres congelados | Não |
| `evaluation/reports/<modelos>/...` | Relatórios dos experimentos | **Sim** |

---

## 7. Ordem sugerida para ler o código

1. `contract.py`: o que todo agente devolve.
2. `agents/base.py`: o loop de tool calling (o coração do sistema).
3. `agents/technical.py` + `tools/technical.py` + `indicators.py`: o agente mais simples, ponta a ponta.
4. `llm.py`: como cada chamada é feita e registrada.
5. `agents/fundamental.py` + `tools/fundamental.py` + `graham.py` + `data/store.py`.
6. `agents/sentiment.py` → `data/news.py` → `agents/sentiment_classifier.py` → `sentiment.py` → `tools/sentiment.py`.
7. `team.py` → `consensus.py` → `agents/master.py` + `tools/master.py`.
8. `app.py` (ou `main.py`): como tudo é chamado.
9. `evaluation/runner.py` → `experiments/e2_validity.py` → `stats.py`.

Para experimentar sem gastar API: `main.py` com `SNAPSHOT_ONLY = True` mostra o que as
ferramentas devolvem (o que o LLM receberia). `pytest` roda todos os testes com LLMs falsos.
