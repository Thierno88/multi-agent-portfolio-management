# Migração planejada: de otimizador de portfólio para assistente de investimentos

**Status:** decidida em 20/10/2026; **parcialmente substituída** em 23/10/2026 pelo escopo
definido com o orientador (`docs/avaliacao.md`).

> **O que mudou em 23/10/2026:** continua valendo a ideia de o usuário informar os tickers
> e o time recomendar comprar / vender / manter para o seu perfil, e continuam os agentes
> (técnico, fundamentalista, sentimento, master; risco depois). **Deixa de valer a seção
> "Nova avaliação"** (diário de recomendações com acerto após 5/21/63 dias, retorno vs.
> Ibovespa): a avaliação agora é **robustez estatística contra um gabarito** em cenários
> congelados, e retorno financeiro está fora do escopo. A rotina diária (`daily_run.py`)
> perde prioridade e o modo live fica como demonstração. O restante deste documento é
> mantido como histórico das decisões.

## O novo objetivo

Em vez de um sistema que escolhe ações e monta uma carteira, o TCC passa a ser um
**time de agentes LLM assistente de investimentos**: o usuário informa as ações que
quer analisar e o time (técnico, fundamentalista, sentimento, risco + master) diz se
ele deveria **comprar, vender ou não fazer nada**, com justificativa.

Continua havendo análise diária para acompanhar a performance, mas o foco sai de um
backtest intenso e vai para a arquitetura multiagente, a explicabilidade das decisões
e a avaliação do assistente.

## O que continua igual

| Componente | Por quê |
|---|---|
| Agentes técnico e fundamentalista | Já analisam "uma ação numa data" e devolvem buy/hold/sell com justificativa |
| `agents/base.py`, ferramentas, contrato dos especialistas | O padrão "Python calcula, LLM interpreta" fica intacto |
| Point-in-time (`as_of_date`) | Necessário para a avaliação retroativa curta; no uso diário, `as_of_date` = hoje |
| Preço de decisão (`data/quotes.py`, modo `live`) | Já pensado para a decisão durante o pregão |
| Log de prompts, tokens e custo | Vira métrica central (custo e latência por recomendação) |

## O que muda

| Item | Antes (otimizador) | Depois (assistente) |
|---|---|---|
| Entrada | Sistema escolhe ações do universo top 50 | **Usuário informa** as ações (watchlist) |
| Saída final | Pesos da carteira | Por ação: **comprar / vender / não fazer nada** + justificativa, riscos, confiança |
| Agente master | Montaria a carteira | Consolida os 4 pareceres considerando **se o usuário tem a ação** e seu **perfil de risco** ("vender" sem posição = "não comprar") |
| Agente de risco | Fora do escopo | **Entra**: volatilidade, drawdown, beta vs. Ibovespa, liquidez, concentração na carteira do usuário |
| Sentimento | Exigiria notícias históricas | Notícias **atuais** bastam |
| Balanços | DFP anual bastava | **ITR trimestral** ganha importância (balanço de 14 meses é velho para o usuário) |
| Avaliação | Backtest de 7 anos, Sharpe, simulador de carteira | **Diário de recomendações** + retroativa curta + métricas de engenharia |

## O que sai ou perde prioridade

- **Funil de triagem semanal (top 10):** quem escolhe as ações é o usuário. `graham.py`
  continua como ferramenta do fundamentalista; a triagem pode voltar como recurso
  opcional ("sugestões de ações").
- **Simulador de carteira, backtest 2019–2026, Batch API:** deixam de ser necessários.
- **Universo IBrX-50 como restrição:** perde o papel central; viés de sobrevivência
  importa bem menos.
- **Critério "tamanho" de Graham:** hoje é "estar no top 50"; deve virar uma regra
  aplicável a qualquer ação (ex.: volume mínimo negociado).

## O que entra

| Componente | Função |
|---|---|
| `agents/risk.py` + `tools/risk.py` | Agente de risco |
| `agents/master.py` | Decisão final a partir dos 4 pareceres + situação do usuário; padrões de comunicação (sequencial, debate, estado compartilhado) |
| Contrato do master | `action` (comprar/vender/manter), `confidence`, resumo por especialista, principais riscos, divergências entre agentes, horizonte |
| Contexto do usuário | Ex.: `user_profile.json` com posições atuais e perfil (conservador/moderado/arrojado) |
| `scripts/daily_run.py` | Atualiza dados (preços, Selic, novos ITR/DFP), roda o time para a watchlist, grava cada recomendação com o preço do momento |
| Registro de recomendações | Data, ticker, os 5 pareceres, decisão, preço, custo |
| `scripts/evaluate.py` | Mede o desempenho das recomendações |
| Interface (opcional) | Hoje `main.py`; depois, talvez uma tela simples (ex.: Streamlit) |

## Nova avaliação

1. **Diário de recomendações (principal):** cada recomendação gravada com o preço;
   após 5, 21 e 63 dias mede-se taxa de acerto, retorno vs. Ibovespa, calibração da
   confiança e concordância entre agentes. Sem o problema de o LLM "conhecer o futuro".
2. **Retroativa curta:** reviver alguns meses passados com poucas ações usando o
   point-in-time já existente (com a ressalva da memória do LLM).
3. **Métricas de engenharia:** custo e latência por recomendação; consistência
   (mesma análise 5 vezes); comparação de arquiteturas (sequencial vs. debate) e de
   modelos (Haiku vs. Opus no master).

Custo estimado do uso diário (10 ações × 5 agentes): ~US$ 0,05/dia com Haiku;
US$ 2–5/dia com Opus em todos; bem menos com Opus só no master.

## Nova ordem das etapas (após a migração)

```
✅ 0. Base comum   ✅ 1. Técnico   ✅ 2. Fundamentalista
   ✅ 3. Sentimento (notícias atuais; rótulos pelo próprio LLM)
   4. Risco (novo no escopo)
   5. Master + contexto do usuário + comunicação (sequencial → debate)
   6. Rotina diária + registro de recomendações + ITR trimestral
   7. Avaliação (diário + retroativa curta + métricas de engenharia)
   (opcional) Interface web
```

## Já adiantado

- **Perfil do usuário** (`user_profile.json`): apetite ao risco (conservador / moderado /
  arrojado) e objetivo (renda / crescimento / equilibrado). Já usado pelo agente
  fundamentalista (limites de Graham por perfil); o master deverá usá-lo também.
  Falta acrescentar as **posições atuais** do usuário (tem / não tem a ação).

## Decisões em aberto (resolver na migração)

1. **Cobertura:** só as ~112 empresas já na base, ou todas as ações líquidas da B3
   (refazer a base sem o filtro do universo)? Recomendação: todas as líquidas.
2. **Posições do usuário no master:** decidido que o master usa o perfil; falta incluir
   se o usuário já tem a ação (para "vender" virar "não comprar").
3. **Interface:** só terminal por enquanto, ou já planejar uma tela simples?
