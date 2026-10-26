# Multi-agent portfolio management

Sistema multiagente de LLMs que gera recomendações de investimento para ações da B3
(TCC — Ciência da Computação, PUC-Rio). Agentes especialistas (técnico, fundamentalista,
sentimento) emitem pareceres para um agente gestor (master), que recomenda comprar, vender
ou manter conforme o perfil e o objetivo do investidor. A avaliação mede se essas
recomendações são **estatisticamente robustas** contra um gabarito, e se a robustez vem da
arquitetura (ablações).

## Documentação

| Documento | Conteúdo |
|---|---|
| `CLAUDE.md` | Visão geral, escopo, regras de implementação |
| `docs/avaliacao.md` | Escopo e desenho da avaliação (gabarito, métricas, ablação) |
| `docs/master_agent.md` | Agente master e orquestrador (planejado) |
| `docs/fundamental_agent.md` | Agente fundamentalista (checklist de Graham por perfil) |
| `docs/sentiment_agent.md` | Agente de sentimento (Google News + duas chamadas ao LLM) |
| `docs/dataset.md` | Base fundamentalista (CVM, B3, Selic, dividendos) |
| `docs/migracao_assistente.md` | Histórico: plano de assistente (parcialmente substituído) |

## Setup

```powershell
py -3.12 -m venv .venv --prompt portfolio-agents
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # e preencha ANTHROPIC_API_KEY
```

## Uso

Edite as variáveis no topo de `main.py` (`AGENT`, `TICKERS`, `AS_OF_DATE`) e rode
`python main.py`. Modelos e parâmetros ficam em `portfolio_agents/config.py`.

## Testes

```powershell
pytest              # sem rede nem API
pytest -m network   # testes que acessam a internet
```
