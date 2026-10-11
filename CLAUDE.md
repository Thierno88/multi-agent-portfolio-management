# TCC — Sistema multiagente de LLMs para gestão de portfólio

## Contexto
Trabalho de conclusão de curso (Ciência da Computação, PUC-Rio).
Sistema multiagente em que agentes especialistas (fundamentalista, técnico,
sentimento e, depois, risco) emitem análises para um agente gestor (master),
que toma a decisão final de portfólio com base em princípios e restrições definidos.
Referências principais: FinCon (arXiv 2407.06567), TradingAgents (arXiv 2412.20138),
AlphaAgents/BlackRock (arXiv 2508.11152). Notas em `docs/papers/`.

## Fase atual: exploratória
Construir um agente por vez, depois a comunicação entre eles. Ordem:
0. Base comum (estrutura do repo, cliente de LLM, contrato dos agentes)
1. Agente técnico — ferramentas de indicadores (retornos, volatilidade, SMA, RSI, MACD)
2. Agente fundamentalista — yfinance + 10-K/10-Q do SEC EDGAR; contexto longo, depois RAG por seção
3. Agente de sentimento — notícias + FinBERT (API Hugging Face) + agregação por LLM
4. Comunicação — sequencial → debate → estado estruturado compartilhado
5. Mini-backtest — poucos tickers, poucas semanas; medir custo, latência, consistência

Fora do escopo agora: agente de risco, RAG histórico 2000–2020, reflexão do master.

## Restrições de infraestrutura
- Sem GPU e com pouco disco local: LLMs SEMPRE via API. Nunca baixar modelos localmente.
- Sem fine-tuning.
- Começar sem frameworks de orquestração (chamadas diretas com tool calling).
  Não adicionar LangChain/LangGraph/AutoGen sem perguntar antes.

## Regras de implementação (obrigatórias)
- **Point-in-time:** toda ferramenta de dados recebe `as_of_date` e só retorna
  informação disponível ANTES dessa data. Para filings, usar a data de publicação,
  não a de fim do período. Nunca introduzir look-ahead bias.
- **LLM não calcula números:** todo número vem de uma ferramenta determinística em Python.
  O LLM apenas interpreta.
- **Contrato de saída de todo agente (JSON):**
  `{"ticker", "as_of_date", "signal": "buy|hold|sell", "confidence": 0-1,
    "rationale", "evidence": [{"source", "date", "content"}]}`
- **Reprodutibilidade:** versão do modelo fixa (string com data, nunca alias "latest"),
  temperatura baixa, configuração em um único arquivo.
- **Logging:** salvar todo prompt, resposta, tokens e custo de cada chamada.
- Chaves de API apenas em `.env` (nunca commitadas).

## Estilo
- Python, código simples e legível; funções pequenas e testáveis.
- Testes para as ferramentas determinísticas (indicadores, filtro temporal).