"""Painel (Streamlit) para o usuário rodar o time de agentes e ver as recomendações.

Rodar: .\\.venv\\Scripts\\streamlit.exe run app.py   (abre no navegador, porta 8501)

O usuário informa os tickers, a data e o perfil; o painel chama team.run_team() (o mesmo
orquestrador do main.py) e mostra, por ticker, a decisão do master e, separadamente, o
sinal, a confiança e a explicação de cada especialista. Não há lógica de decisão aqui:
a interface só monta a entrada e exibe o contrato de saída.

Modo: data de hoje = live (preço e notícias do momento); data passada = backtest
(abertura do pregão daquele dia). O resultado fica em st.session_state, para que
interagir com a página não chame a API de novo.
"""

from datetime import date

import pandas as pd
import streamlit as st

from portfolio_agents import config, team, user_profile
from portfolio_agents.user_profile import UserProfile

AGENT_LABEL = {"technical": "Técnico", "fundamental": "Fundamentalista",
               "sentiment": "Sentimento", "master": "Master"}
SIGNAL_LABEL = {"buy": "COMPRAR", "hold": "MANTER", "sell": "VENDER"}
SIGNAL_COLOR = {"buy": "green", "hold": "orange", "sell": "red"}
SENTIMENT_ICON = {"positive": "🟢", "neutral": "⚪", "negative": "🔴"}
HORIZON_LABEL = {"curto": "curto", "medio": "médio", "longo": "longo"}

DEFAULT_PROMPT = ("Analise a ação e diga se devo comprar, vender ou manter. "
                  "Explique de forma resumida o raciocínio para a decisão.")


# ---------------------------------------------------------------- entrada

def parse_tickers(text: str) -> list[str]:
    """'petr4, vale3 itub4' -> ['PETR4', 'VALE3', 'ITUB4'] (sem repetidos, na ordem)."""
    seen = []
    for t in text.replace(";", ",").replace(",", " ").split():
        t = t.strip().upper().removesuffix(".SA")
        if t and t not in seen:
            seen.append(t)
    return seen


def sidebar_profile() -> tuple[UserProfile, str]:
    """Perfil do investidor (padrão: user_profile.json) e pedido opcional ao time."""
    saved = user_profile.load()
    st.sidebar.header("Perfil do investidor")
    risk = st.sidebar.selectbox("Apetite ao risco", config.RISK_PROFILES,
                                index=config.RISK_PROFILES.index(saved.risk_profile))
    objective = st.sidebar.selectbox("Objetivo", config.INVESTMENT_OBJECTIVES,
                                     index=config.INVESTMENT_OBJECTIVES.index(saved.objective))
    notes = st.sidebar.text_area("Observações (opcional)", saved.notes)
    request = st.sidebar.text_area("Pedido ao time", DEFAULT_PROMPT, height=110)
    st.sidebar.divider()
    st.sidebar.caption("Modelos (config.AGENT_LLM)")
    for agent, cfg in config.AGENT_LLM.items():
        st.sidebar.caption(f"{AGENT_LABEL.get(agent, agent)}: `{cfg['model']}` · effort {cfg['effort']}")
    return UserProfile(risk, objective, notes), request


# ---------------------------------------------------------------- execução

def run(tickers: list[str], as_of: date, profile: UserProfile, request: str):
    """Roda o time mostrando o andamento; guarda o resultado na sessão."""
    mode = "live" if as_of == date.today() else "backtest"
    config.set_run_mode(mode)
    with st.status(f"Rodando o time para {len(tickers)} ticker(s) — modo {mode}",
                   expanded=True) as status:

        def on_progress(ticker, stage, state):
            # chamado pelo orquestrador na thread principal
            if stage == "specialists":
                status.update(label=f"{ticker}: especialistas em paralelo...")
                st.write(f"**{ticker}** — técnico, fundamentalista e sentimento rodando...")
                return
            parts = []
            for agent, r in state.results.items():
                parts.append(f"{AGENT_LABEL[agent]} {SIGNAL_LABEL[r.output.signal]} "
                             f"{r.output.confidence:.0%}" if r.output
                             else f"{AGENT_LABEL[agent]} ausente")
            st.write(f"**{ticker}** — {' · '.join(parts)}")
            status.update(label=f"{ticker}: master decidindo...")

        result = team.run_team(tickers, as_of, profile, request=request, on_progress=on_progress)
        status.update(label=f"Concluído — {len(result.decisions)} recomendação(ões)",
                      state="complete", expanded=False)
    st.session_state["run"] = result


# ---------------------------------------------------------------- exibição

def signal_badge(signal: str, prefix: str = "") -> None:
    st.badge(f"{prefix}{SIGNAL_LABEL[signal]}", color=SIGNAL_COLOR[signal])


def show_summary(run) -> None:
    """Uma linha por ticker: decisão do master, consenso e custo."""
    rows = []
    for ticker, d in run.decisions.items():
        c = d.details["consensus"]
        row = {"Ticker": ticker, "Recomendação": d.action.upper(),
               "Confiança": d.confidence, "Horizonte": HORIZON_LABEL[d.horizon]}
        for v in d.agent_views:
            row[AGENT_LABEL[v["agent"]]] = (f"{SIGNAL_LABEL[v['signal']]} {v['confidence']:.0%}"
                                           if v["status"] == "ok" else "ausente")
        row |= {"Score consenso": c["weighted_score"], "Rubrica (Python)": c["rubric_signal"],
                "Custo US$": d.details["cost"]["total"]["usd"]}
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Confiança": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
        "Custo US$": st.column_config.NumberColumn(format="%.4f")})


def show_master(d) -> None:
    det, c = d.details, d.details["consensus"]
    cols = st.columns(4)
    cols[0].metric("Recomendação", d.action.upper())
    cols[1].metric("Confiança", f"{d.confidence:.0%}",
                   help="Limitada a 60% quando falta um especialista" if det["confidence_capped"] else None)
    cols[2].metric("Horizonte", HORIZON_LABEL[d.horizon])
    cols[3].metric("Score do consenso", c["weighted_score"],
                   help="Σ peso × confiança × sinal / Σ peso (−1 vender, +1 comprar), em Python")
    st.markdown(f"**Explicação.** {d.rationale}")
    st.markdown(f"**Encaixe no perfil.** {d.profile_fit}")
    if d.key_risks:
        st.markdown("**Riscos**\n" + "\n".join(f"- {r}" for r in d.key_risks))
    divergences = d.divergences or c["divergences"]
    if divergences:
        st.markdown("**Divergências entre os agentes**\n" + "\n".join(f"- {x}" for x in divergences))
    agree = "concorda" if det["agrees_with_rubric"] else "não concorda"
    st.caption(f"Rubrica só com números (sem LLM): {SIGNAL_LABEL[c['rubric_signal']]} — o master {agree}. "
               f"Acordo entre especialistas: {c['agreement']:.0%}. "
               f"Pesos do perfil: " + ", ".join(f"{AGENT_LABEL[a]} {w:.2f}" for a, w in c["weights"].items()))


def show_specialist(agent: str, out: dict, view: dict, cost: dict, latency: float) -> None:
    """Card de um especialista: sinal, confiança, explicação e evidências."""
    with st.container(border=True):
        st.subheader(AGENT_LABEL[agent])
        if "error" in out:
            st.warning(f"Ausente: {out['error']}")
            return
        signal_badge(out["signal"])
        st.progress(out["confidence"], text=f"Confiança {out['confidence']:.0%}")
        st.caption(f"Peso no consenso {view.get('weight', 0):.2f} · "
                   f"{'concorda' if view.get('agrees') else 'discorda'} do master · "
                   f"US$ {cost.get('usd', 0):.4f} · {latency} s")
        st.markdown(out["rationale"])
        with st.expander(f"Evidências ({len(out['evidence'])})"):
            for e in out["evidence"]:
                st.markdown(f"- **{e['source']}** ({e['date']}): {e['content']}")
        if agent == "sentiment" and out.get("details", {}).get("news") is not None:
            show_news(out["details"])


def show_news(det: dict) -> None:
    s = det["summary"]
    with st.expander(f"Notícias ({s['n_news']} encontradas, {s['n_classified']} rotuladas)"):
        st.caption(f"Até {det['news_cutoff']} ({det['mode']}) · saldo ponderado {s['net_weighted']} · "
                   f"hoje {s['net_today']} · dias anteriores {s['net_previous']} · "
                   f"rubrica (Python): {det['rubric_signal']}")
        news = [n for n in det["news"] if n["relevance"] != "irrelevant"]
        if not news:
            st.write("Nenhuma notícia relevante.")
            return
        df = pd.DataFrame([{"": SENTIMENT_ICON[n["sentiment"]],
                            "Dia": "hoje" if n["days_ago"] == 0 else f"−{n['days_ago']}d",
                            "Hora": n["published"][11:16], "Relevância": n["relevance"],
                            "Título": n["title"], "Veículo": n["source"], "Link": n["link"]}
                           for n in sorted(news, key=lambda n: n["published"], reverse=True)])
        st.dataframe(df, hide_index=True, width="stretch",
                     column_config={"Link": st.column_config.LinkColumn(display_text="abrir")})


def show_cost(d) -> None:
    cost, lat = d.details["cost"], d.details["latency_s"]
    rows = [{"Agente": AGENT_LABEL.get(a, a), "US$": cost[a]["usd"], "Chamadas": cost[a]["calls"],
             "Tokens entrada": cost[a]["input_tokens"], "Tokens saída": cost[a]["output_tokens"],
             "Latência s": lat.get(a)} for a in (*config.SPECIALISTS, "master", "total")]
    with st.expander(f"Custo e latência — US$ {cost['total']['usd']:.4f}, {lat['total']} s"):
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch",
                     column_config={"US$": st.column_config.NumberColumn(format="%.5f")})
        st.caption(f"Especialistas {'em paralelo' if lat['parallel'] else 'em sequência'}: "
                   f"{lat['specialists_wall']} s de relógio.")


def show_ticker(d) -> None:
    show_master(d)
    st.divider()
    det = d.details
    views = {v["agent"]: v for v in d.agent_views}
    for col, agent in zip(st.columns(len(config.SPECIALISTS)), config.SPECIALISTS):
        with col:
            show_specialist(agent, det["specialists"].get(agent, {"error": "não executado"}),
                            views.get(agent, {}), det["cost"].get(agent, {}),
                            det["latency_s"].get(agent))
    show_cost(d)


def show_run(run) -> None:
    p = next(iter(run.decisions.values())).details["profile"] if run.decisions else None
    st.subheader("Resumo")
    if p:
        st.caption(f"Execução `{run.run_id}` · modo {run.mode} · "
                   f"perfil {p['risk_profile']} / {p['objective']}")
    for reason in run.skipped.values():
        st.warning(f"Descartado — {reason}")
    if not run.decisions:
        return
    show_summary(run)
    for tab, (ticker, d) in zip(st.tabs(list(run.decisions)), run.decisions.items()):
        with tab:
            show_ticker(d)
    if run.record_path:
        st.caption(f"Registro: `{run.record_path}`")


# ---------------------------------------------------------------- página

def main() -> None:
    st.set_page_config(page_title="Time de Agentes B3", page_icon="📈", layout="wide")
    st.title("Time de agentes — recomendações B3")
    st.caption("Técnico, fundamentalista e sentimento analisam; o master decide para o seu perfil.")
    profile, request = sidebar_profile()

    with st.form("entrada"):
        c1, c2 = st.columns([3, 1])
        tickers_text = c1.text_input("Tickers (separados por vírgula ou espaço)", "PETR4, WEGE3")
        as_of = c2.date_input("Data da decisão", date.today(), max_value=date.today(),
                              format="DD/MM/YYYY")
        submitted = st.form_submit_button("Analisar", type="primary")
    mode = "live" if as_of == date.today() else "backtest"
    st.caption("Hoje = **live** (preço e notícias do momento). Data passada = **backtest** "
               "(abertura do pregão; os agentes só veem dados anteriores)." +
               f" Modo selecionado: **{mode}**.")

    if submitted:
        tickers = parse_tickers(tickers_text)
        if not tickers:
            st.error("Informe pelo menos um ticker.")
        else:
            try:
                run(tickers, as_of, profile, request)
            except Exception as e:  # ex.: sem ANTHROPIC_API_KEY, sem internet
                st.error(f"Falha ao rodar o time: {type(e).__name__}: {e}")

    if "run" in st.session_state:
        show_run(st.session_state["run"])


main()
