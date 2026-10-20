# Agente de sentimento

Uso diário: **no meio do dia** o usuário informa os tickers e o agente lê as **notícias de
hoje (peso maior)** e as dos **3 dias corridos anteriores (peso menor)**, e devolve
`buy | hold | sell` no contrato comum dos agentes, com as notícias rotuladas em `details`.
Horizonte: curto prazo (próximos dias, até ~2 semanas). Não usa o perfil do usuário
(sentimento é dado de mercado; quem cruza com o perfil é o master).

## Janela e corte (`data/news.py`, `config.NEWS_*`)

| Modo (`NEWS_MODE`) | Corte | Uso |
|---|---|---|
| `live` (padrão) | o momento da execução; exige `as_of_date` = hoje | uso diário |
| `backtest` | abertura do pregão de `as_of_date` (`NEWS_BACKTEST_CUTOFF` = 10h) | avaliação retroativa |

Janela: de **00:00 de (dia do corte − 3 dias)** até o corte. Hoje = desde 00:00 até o corte.
Na segunda-feira, a janela cobre sexta, sábado e domingo.

**Por que 10h no backtest:** o preço de decisão em backtest é a abertura (`data/quotes.py`);
cortar as notícias no mesmo instante é coerente (o agente não vê notícia posterior ao preço
em que opera) e faz o grupo "hoje" ter as notícias da madrugada e da manhã — com corte às
00:00, "hoje" ficaria sempre vazio e o backtest testaria outro agente. É a mesma exceção ao
point-in-time que já vale para o preço de decisão.

## Pesos (`sentiment.py`)

Peso de uma notícia = **relevância × dia**:

| Relevância | Peso | | Dia (`NEWS_DAY_WEIGHTS`) | Peso |
|---|---|---|---|---|
| company | 1,0 | | hoje | 1,0 |
| market | 0,5 | | ontem | 0,5 |
| irrelevant | 0 | | anteontem | 0,3 |
| | | | 3 dias atrás | 0,2 |

Hoje pesa mais porque a notícia nova tem mais chance de ainda não estar no preço; as
anteriores dão contexto. Os dias são corridos, no horário da B3.

## Arquitetura

```
main.py (TICKERS)
  └─► agents/sentiment.py            analyze() / analyze_many(); monta details
        ├─► data/news.py               termos, busca, corte, filtros, cache        ─┐ Python
        │     └─► sources/google_news.py   RSS do Google News                       ─┘
        ├─► agents/sentiment_classifier.py   CHAMADA 1: rótulo por título           (LLM)
        └─► agents/base.py              CHAMADA 2: loop com ferramentas -> contrato (LLM)
              └─► tools/sentiment.py     snapshot e títulos; as_of e notícias injetados ─┐ Python
                    └─► sentiment.py     pesos e saldos (matemática pura)               ─┘
```

O LLM aparece duas vezes, com papéis diferentes: **rotular** (chamada 1) e **decidir**
(chamada 2). Entre as duas, o Python conta e pondera os rótulos — o LLM não calcula números.

## Passo a passo de uma análise

1. **Termos de busca** — o ticker + nomes de `dataset/news_aliases.csv` (ex.: PETR4 →
   "Petrobras"; MGLU3 → "Magazine Luiza", "Magalu"). Ticker fora do CSV: só o ticker.
2. **Corte e janela** — ver acima.
3. **Busca** — `intitle:PETR4 OR intitle:Petrobras after:... before:...`, uma busca por dia
   da janela (o RSS devolve no máximo 100 itens por busca).
4. **Filtros** (`news.prepare`, funções puras):
   - publicada dentro da janela — refeito em Python, a data do Google é aproximada;
   - veículo em `config.NEWS_SOURCES` (imprensa econômica; ficam de fora Investing.com,
     ADVFN, Investidor10 e G1);
   - título cita o ticker, outra classe da empresa (PETR3) ou um nome do CSV;
   - títulos iguais (normalizados) contam uma vez; `n_sources` = em quantos veículos saiu;
   - `multi_ticker` = o título cita 3+ tickers (calendários, resumos de mercado);
   - no máximo 150 (`NEWS_MAX_HEADLINES`), as mais recentes.
5. **Cache congelado** — `cache/news/<ticker>/<as_of>_<HHMM do corte>_<modo>.json`, com as
   notícias e, depois, os rótulos por modelo. Rodar de novo com o mesmo corte lê o cache;
   em live, cada execução (minuto diferente) busca de novo e fica registrada.
6. **Chamada 1 — classificação** (`sentiment_classifier.py`, sem ferramentas, saída forçada
   por schema, 40 títulos por chamada). Para cada título:
   - `sentiment`: positive | neutral | negative (efeito provável no preço da ação);
   - `relevance`: company | market | irrelevant ("vale a pena", Itaú Cultural…);
   - `note`: uma frase.
   Rótulo de id desconhecido, repetido ou fora do enum é ignorado; notícia sem rótulo fica
   de fora e é contada em `details.unclassified`.
7. **Agregação** (`sentiment.py`) — ver abaixo.
8. **Chamada 2 — decisão** (`agents/base.py`, como os outros agentes): o LLM pede
   `get_sentiment_snapshot` (resumo + todas as notícias relevantes, hoje primeiro, com
   `days_ago` e `weight`), aplica a rubrica e responde o contrato. Sem nenhuma notícia
   relevante, não há chamada 2: `hold` com confiança 0,2.
9. **details** — o código anexa custo, resumo, notícias rotuladas e o sinal da rubrica
   numérica; nada disso é copiado pelo LLM.

## Métricas do resumo

| Métrica | Definição |
|---|---|
| `net_weighted` | saldo de todas as notícias, peso = relevância × dia; entre −1 e +1 — **o número da rubrica** |
| `net_today` | saldo só das notícias de hoje (peso = relevância) |
| `net_previous` | saldo só dos 3 dias anteriores (relevância × dia) |
| `shift_today_vs_previous` | `net_today − net_previous`: a virada do dia |
| `relevant_news` / `_today` / `_previous` | notícias company + market |
| `company_negative_today` / `_previous` | notícias negativas sobre a própria empresa |
| `counts_today` / `counts_previous` | positivas, neutras, negativas e irrelevantes |
| `truncated` | atingiu o limite de 150 títulos |

Saldo = `Σ peso × s / Σ peso`, s = +1 / 0 / −1; None quando não há notícia relevante.

## Rubrica (prompt da chamada 2; limites em `config`)

- `relevant_news < 2` e nenhuma notícia grave → **hold**, confiança ≤ 0,40;
- **sell**: `net_weighted ≤ −0,25` **ou** notícia negativa grave sobre a empresa **hoje**
  (fraude, investigação, problema contábil, prejuízo forte ou corte de guidance, corte de
  dividendos, rebaixamento de crédito, acidente grave, intervenção) — vale com uma só notícia.
  Notícia grave de dias anteriores entra só pelo saldo (pode já estar no preço);
- **buy**: `net_weighted ≥ +0,25` e nenhuma notícia negativa grave hoje;
- **hold**: o resto;
- **virada do dia**: se `net_today` e `net_previous` apontam em direções opostas, a direção
  de hoje pode decidir um caso limítrofe.

O LLM pode desviar só com motivo explícito. `sentiment.rubric_signal()` aplica a parte
numérica da rubrica em Python (sem o julgamento de "notícia grave" e sem a virada) e vai em
`details.rubric_signal`, para comparar "só números" vs. "LLM" e calibrar os limites.
**Calibração ainda não feita** (precisa dos rótulos, ou seja, de execuções com a API).

## Saída (contrato comum + `details`)

```json
{
  "ticker": "VALE3", "as_of_date": "2026-10-20",
  "signal": "hold", "confidence": 0.45,
  "rationale": "…",
  "evidence": [{"source": "get_sentiment_snapshot.headlines[id=3]", "date": "2026-10-20",
                "content": "…"}],
  "details": {
    "cost": {"classification": {"usd": 0.0004, "calls": 1, "input_tokens": 1500, "output_tokens": 1300},
             "decision": {"usd": 0.0007, "calls": 2, "input_tokens": 5600, "output_tokens": 400},
             "total": {"usd": 0.0011, "calls": 3, "input_tokens": 7100, "output_tokens": 1700}},
    "news_cutoff": "2026-10-20T12:11-03:00", "mode": "live",
    "summary": {"n_news": 29, "n_classified": 29, "truncated": false,
                "net_weighted": 0.21, "net_today": 0.4, "net_previous": -0.1,
                "shift_today_vs_previous": 0.5, "relevant_news": 18, "relevant_today": 7,
                "relevant_previous": 11, "company_negative_today": 0,
                "company_negative_previous": 2, "counts_today": {"…": 0}, "counts_previous": {"…": 0}},
    "rubric_signal": "hold",
    "unclassified": 0,
    "news": [{"published": "2026-10-20T09:32-03:00", "days_ago": 0, "source": "Money Times",
              "title": "…", "sentiment": "positive", "relevance": "company", "note": "…",
              "n_sources": 1, "link": "…"}],
    "cache": "cache/news/VALE3/2026-10-20_1211_live.json"
  }
}
```

`details` é um campo opcional do contrato (`contract.py`), fora do schema do LLM.
Técnico e fundamentalista deixam vazio.

## Volume e custo

Busca real em 20/10/2026, live às 12h11 (notícias por dia: hoje / −1 / −2 / −3):

| Ticker | Total | Hoje | −1 | −2 | −3 |
|---|---|---|---|---|---|
| PETR4 | 21 | 5 | 14 | 1 | 1 |
| VALE3 | 29 | 11 | 10 | 5 | 3 |
| ITUB4 | 10 | 2 | 5 | 3 | 0 |
| BBDC4 | 4 | 3 | 1 | 0 | 0 |
| WEGE3 | 6 | 2 | 3 | 0 | 1 |
| MGLU3 | 10 | 4 | 3 | 0 | 3 |

Em geral cabe tudo em **uma** chamada de classificação + ~2 de decisão por ticker.
O custo de cada ticker vai em `details.cost` (`classification`, `decision`, `total`: US$,
chamadas e tokens); classificação lida do cache aparece com 0 chamadas. O log
`logs/<data>/<run_id>.jsonl` continua registrando o custo de cada chamada (`cost_usd`).
Os rótulos ficam no cache por modelo: trocar para um modelo mais forte gera rótulos novos
sem apagar os antigos (permite comparar modelos sobre as mesmas notícias).

## Fonte: Google News RSS (verificado em 20/10/2026)

- Sem chave, gratuito, não oficial (pode mudar sem aviso).
- Máximo de 100 itens por busca → uma busca por dia.
- `after:`/`before:` são **ignorados** quando a busca combina `site:` com OR (devolveu
  notícias de 2020 numa busca de 2024); por isso o filtro de veículos é feito em Python.
- Só títulos: o texto completo fica atrás de paywall em vários veículos.

## Limitações e próximos passos

1. **Dias corridos, não pregões:** na segunda-feira, a sexta (último pregão) fica em "3
   dias atrás", com peso 0,2. Refinamento possível: contar a distância em pregões, ou
   tratar como "hoje" tudo o que saiu depois do fechamento do último pregão (~17h), que o
   mercado ainda não negociou.
2. **Poucas notícias** em empresas menos cobertas: muitos `hold` de baixa confiança.
3. **Retroativo fraco:** a cobertura do Google para datas antigas é incompleta e muda com
   o tempo, e o LLM pode "lembrar" manchetes famosas (pior que com números). O uso
   principal é o live; o cache torna reproduzíveis as análises feitas.
4. **Nomes ambíguos** ("Vale", "Itaú", "TIM") trazem ruído; o classificador marca como irrelevant.
5. **Duplicadas parciais:** a mesma notícia com títulos diferentes em cada veículo não é
   unificada; o LLM vê as duas.
6. **Rede corporativa:** se um proxy inspecionar HTTPS, a busca falha com
   `CERTIFICATE_VERIFY_FAILED` (aconteceu nesta máquina).

## Testes

`test_google_news.py` (leitura do RSS, busca, janelas; `-m network` faz uma busca real),
`test_news.py` (corte live/backtest, janela de 3 dias em horário da B3, veículos, menção,
duplicadas, cache), `test_sentiment.py` (dias, pesos, saldos, virada, rubrica),
`test_sentiment_classifier.py` (mensagem, validação dos rótulos, cache por modelo, lotes),
`test_sentiment_tools.py` (ordem hoje → anteriores, pesos), `test_sentiment_agent.py`
(LLM falso: duas chamadas, details, custo, caso sem notícias).
