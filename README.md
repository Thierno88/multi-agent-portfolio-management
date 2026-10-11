# Multi-agent portfolio management

Sistema multiagente de LLMs para gestão de portfólio (TCC — Ciência da Computação, PUC-Rio).
Agentes especialistas (fundamentalista, técnico, sentimento) emitem análises para um
agente gestor, que toma a decisão final de portfólio.

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env   # e preencha as chaves
```

## Testes

```powershell
pytest
```
