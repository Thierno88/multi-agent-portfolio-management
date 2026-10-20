# TCC — Sistema multiagente de LLMs para gestão de portfólio

## Contexto
Trabalho de conclusão de curso (Ciência da Computação, PUC-Rio).
Sistema multiagente em que agentes especialistas (fundamentalista, técnico,
sentimento e, depois, risco) emitem análises para um agente gestor (master),
que toma a decisão final de portfólio com base em princípios e restrições definidos.
Mercado: **ações brasileiras (B3)**.
Referências principais: FinCon (arXiv 2407.06567), TradingAgents (arXiv 2412.20138),
AlphaAgents/BlackRock (arXiv 2508.11152). Notas em `docs/papers/`.

> **Migração de objetivo planejada (não executada):** o projeto vai deixar de ser um
> otimizador de portfólio e virar um **time de agentes assistente de investimentos** — o
> usuário informa as ações e o time diz comprar / vender / não fazer nada. Plano completo
> em `docs/migracao_assistente.md`. Por ora, continuar construindo os agentes que faltam
> (sentimento, risco, master) de forma compatível com os dois objetivos; não remover
> universo/funil/backtest até a migração ser executada.

## Fase atual: exploratória
Construir um agente por vez, depois a comunicação entre eles. Ordem:
0. ✅ Base comum (estrutura do repo, cliente de LLM com log, contrato dos agentes)
1. ✅ Agente técnico — snapshot de indicadores (retornos, volatilidade, SMA, RSI, MACD,
   força relativa vs. Ibovespa) via tool calling
2. ✅ Agente fundamentalista — base curada da CVM + checklist de Graham adaptado
   (ver `docs/fundamental_agent.md`); depois texto dos relatórios (RAG por seção)
3. ✅ Agente de sentimento — Google News RSS + rótulo por título feito pelo próprio LLM
   (sem FinBERT) + agregação em Python (ver `docs/sentiment_agent.md`). Falta calibrar a
   rubrica com execuções reais. Fatos relevantes da CVM (IPE) ficam para depois.
4. Comunicação — sequencial → debate → estado estruturado compartilhado
5. Mini-backtest — poucos tickers, poucas semanas; medir custo, latência, consistência

Fora do escopo agora: RAG histórico 2000–2020, reflexão do master.
(O agente de risco entra no escopo com a migração para assistente.)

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
  10h, em backtest; até o momento da execução em live, `NEWS_MODE`).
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
informado ao LLM na 1ª mensagem. Será usado também pelo agente master.

## Agente fundamentalista — checklist de Graham por perfil
Detalhes, origem dos limites e calibração em `docs/fundamental_agent.md`.
Calculado em Python; cada critério retorna valor, limite, passou/falhou/dados insuficientes
(falta de dado nunca reprova). Limites em `config.GRAHAM_PROFILES`:
| Critério | Conservador (defensivo) | Moderado | Arrojado (empreendedor) |
|---|---|---|---|
| Tamanho | no universo top 50 | idem | idem |
| Liquidez corrente | ≥ 2,0 | ≥ 1,75 | ≥ 1,5 |
| Dívida LP / capital de giro | ≤ 100% | ≤ 105% | ≤ 110% |
| Lucro positivo | 10 anos | 7 anos | 5 anos |
| Dividendos | 10 anos | 5 anos | último ano |
| Crescimento do LPA | +1/3 em 10 anos (médias 3a) | +20% em 7 anos (médias 2a) | último ano > 5 anos antes |
| P/L (LPA médio 3 anos) | ≤ 1,0/Selic | ≤ 1,25/Selic | ≤ 1,5/Selic |
| P/VP | ≤ 1,5 ou P/L×P/VP ≤ 1,5/Selic | ≤ 2,0 ou ≤ 2,5/Selic | ≤ 2,5 ou ≤ 3,75/Selic |
- Base de LPA ≤ 0 no crescimento reprova; lucro médio ≤ 0 no P/L reprova.
- Placar por grupo (quality / balance / price) e rubrica de decisão sobre os grupos no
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

## Execução e custo
- Uma execução do agente por ticker. Modelo e effort por agente em `config.AGENT_LLM`.
- **Funil semanal:** triagem 100% Python (checklist de Graham + score técnico, custo zero)
  → top 10 → agentes LLM → gestor. Pesos do score definidos ANTES de ver resultados.
  Comparar "só triagem" vs. "triagem + agentes" para medir o valor do LLM.
- Fundamentalista roda quando há balanço novo (`DT_RECEB`) ou mensalmente, não toda semana.
- Para backtests: considerar Batch API (50% de desconto) e cache de resultados.
- O campo de horizonte (técnico ~4 semanas vs. fundamentalista 6–12 meses) será tratado
  no agente gestor.

## Limitações a documentar no TCC
- O LLM foi treinado com dados posteriores às datas do backtest e pode "lembrar" o que
  aconteceu, mesmo com dados point-in-time. Teste possível: anonimizar ticker e empresa.
- Dividendos não descontados dos preços; universo é uma aproximação do IBrX-50 oficial.
- Sentimento retroativo: cobertura do Google para datas antigas é incompleta, e o LLM
  pode lembrar manchetes famosas.

## Estrutura do código
`portfolio_agents/`: `config.py`, `contract.py`, `llm.py` (cliente + log),
`data/` (fontes, point-in-time, `news.py`), `indicators.py` / `sentiment.py` (matemática pura),
`tools/` (snapshots + schemas de ferramentas + `run_tool`), `agents/` (prompt + loop).
Rodar com o venv: `.\.venv\Scripts\python.exe main.py`; testes: `pytest` (`-m network`
para os que acessam a internet).

## Estilo
- Python, código simples e legível; funções pequenas e testáveis.
- Todo arquivo .py começa com uma docstring dizendo o que ele faz (inclusive testes e
  `__init__.py`).
- Testes para as ferramentas determinísticas (indicadores, filtro temporal).
