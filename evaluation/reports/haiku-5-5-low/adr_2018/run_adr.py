"""Extensão do teste ADR para jan/2018-out/2024 — tudo VERSIONADO nesta pasta.

Mesmo desenho do teste de 2 anos (results/.../adr_2anos/run_adr.py), só muda o período:
nov/2024-out/2026 já rodou lá; aqui ficam jan/2018-out/2024. Os dois juntos dão 706 cenários.

Tudo o que a execução produz fica nesta pasta (evaluation/reports/, que vai para o Git):
  run_adr.py     este script
  events.json    cópia do gabarito congelado (ratings dos ADRs, coletados em 06/11/2026)
  runs.jsonl     uma linha por cenário: decisão do sistema, gabarito, custo, latência
  frozen/        pareceres congelados dos especialistas (permitem repetir só o master)
  run.log        progresso e custo da execução
Os logs de cada chamada ao LLM (prompt, resposta, tokens) ficam em logs/<data>/ (fora do Git).

Gabarito: para cada corretora, a última nota dada ao ADR antes da data (até 12 meses antes);
notas -> 1..5 (GRADE); média -> buy/hold/sell com as faixas de evaluation/labels.py;
>= 2 corretoras, senão o cenário fica de fora. Eventos do MESMO events.json congelado do
adr_2anos (o gabarito das duas rodadas é exatamente o mesmo); copiado para cá na 1ª execução.
Execução: runner.run, master_only, 1 repetição, perfil moderado/equilibrado, teto MAX_USD.
Paralelo: WORKERS threads, cada uma com um grupo de empresas e os próprios clientes de LLM.
Retomável: rodar de novo continua de onde parou (Ctrl+C a qualquer momento é seguro).
Progresso, custo e estimativa no terminal e em run.log (mesma pasta).

Uso (da raiz do projeto):
  .venv\\Scripts\\python.exe -X utf8 -u evaluation\\reports\\haiku-5-5-low\\adr_2018\\run_adr.py         # só o plano
  .venv\\Scripts\\python.exe -X utf8 -u evaluation\\reports\\haiku-5-5-low\\adr_2018\\run_adr.py --run   # executa
"""
import ctypes, json, logging, sys, threading, time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

from evaluation import labels, runner, scenarios as scen
from evaluation.scenarios import Scenario
from portfolio_agents.llm import new_run_id
from portfolio_agents.user_profile import UserProfile

HERE = Path(__file__).resolve().parent
EVENTS = HERE / "events.json"                           # cópia versionada do gabarito
EVENTS_SOURCE = ROOT / "evaluation" / "results" / "haiku-5-5-low" / "adr_2anos" / "events.json"
LOG = HERE / "run.log"
EXPERIMENT = "adr_2018"
MAX_USD = 5.0              # teto global: a execução para sozinha ao atingir
EST_PER_SCENARIO = 0.0045  # custo médio observado no adr_2anos (~US$ 0,004)
WORKERS = 4
ADRS = ["VALE3", "PETR4", "ITUB4", "BBDC4", "ABEV3", "GGBR4", "CSAN3", "VIVT3", "TIMS3",
        "UGPA3", "SANB11"]
GRADE = {"Strong Buy": 1,
         **dict.fromkeys(["Buy", "Overweight", "Outperform", "Sector Outperform"], 2),
         **dict.fromkeys(["Neutral", "Hold", "Equal-Weight", "Sector Perform", "Market Perform",
                          "Peer Perform"], 3),
         **dict.fromkeys(["Underperform", "Underweight", "Reduce"], 4), "Sell": 5}
MONTHS = [f"{y}-{m:02d}" for y in range(2018, 2025) for m in range(1, 13)
          if "2018-01" <= f"{y}-{m:02d}" <= "2024-10"]
MIN_FIRMS, WINDOW_DAYS = 2, 365

_log_lock = threading.Lock()


def log(msg: str) -> None:
    """Imprime com horário no terminal e acrescenta em run.log."""
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    with _log_lock:
        print(line, flush=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def load_events() -> dict:
    """Gabarito congelado; na 1ª vez copia o events.json do adr_2anos para esta pasta."""
    if not EVENTS.exists():
        if not EVENTS_SOURCE.exists():
            sys.exit(f"gabarito congelado não encontrado: {EVENTS_SOURCE}")
        EVENTS.write_text(EVENTS_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return json.loads(EVENTS.read_text(encoding="utf-8"))


def consensus_at(events: list[dict], d) -> tuple[float, int] | None:
    last = {}
    for e in events:
        t = datetime.fromisoformat(e["date"]).date()
        if d - timedelta(days=WINDOW_DAYS) <= t < d and e["to"] in GRADE:
            last[e["firm"]] = GRADE[e["to"]]
    if len(last) < MIN_FIRMS:
        return None
    return sum(last.values()) / len(last), len(last)


def build() -> tuple[list[Scenario], list[str]]:
    events, out, skipped = load_events(), [], []
    for ticker in ADRS:
        for month in MONTHS:
            d = scen.decision_date(month)
            c = consensus_at(events[ticker], d)
            if c is None:
                skipped.append(f"{ticker}_{month}")
                continue
            mean, n = c
            out.append(Scenario(id=f"ADR_{ticker}_{month}", ticker=ticker, month=month,
                                as_of_date=d, label=labels.label_from_mean(mean),
                                analyst_mean=round(mean, 4),
                                analyst_score=round(labels.analyst_score(mean), 4), n_analysts=n))
    return out, skipped


def warm_price_cache(tickers: list[str]) -> None:
    """Preenche o cache de preços antes das threads (o do Ibovespa é compartilhado por todas)."""
    from portfolio_agents import config
    from portfolio_agents.data.prices import load_history
    last = scen.decision_date(MONTHS[-1])
    for t in [config.BENCHMARK_TICKER, *tickers]:
        load_history(t, last)


def main():
    picked, skipped = build()
    out_path = HERE / "runs.jsonl"
    done_ids = {r["scenario_id"] for r in runner.load_rows(out_path)}
    todo = [s for s in picked if s.id not in done_ids]
    by_year = Counter(s.month[:4] for s in picked)
    log(f"PLANO {EXPERIMENT}: {len(picked)} cenários ({len(skipped)} sem gabarito) | "
        f"gabaritos {dict(Counter(s.label for s in picked))}")
    log(f"por ano: {dict(sorted(by_year.items()))}")
    log(f"já feitos: {len(done_ids)} | pendentes: {len(todo)} | custo estimado dos pendentes "
        f"~US$ {len(todo) * EST_PER_SCENARIO:.2f} | teto US$ {MAX_USD}")
    if "--run" not in sys.argv:
        print("nada executado (use --run)")
        return
    if not todo:
        log("nada pendente: tudo já executado")
        return
    # impede a suspensão automática do Windows enquanto o processo roda
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    profile = UserProfile("moderado", "equilibrado")
    log("aquecendo cache de preços...")
    warm_price_cache(ADRS)

    # grupos de empresas balanceados pelo nº de cenários pendentes
    groups = [[] for _ in range(WORKERS)]
    by_ticker = Counter(s.ticker for s in todo)
    for ticker, _ in by_ticker.most_common():
        min(groups, key=lambda g: sum(by_ticker[t] for t in g)).append(ticker)
    run_id = new_run_id()
    clients = [runner.make_clients(f"{run_id}_t{i}") for i in range(WORKERS)]
    lock = threading.Lock()
    state = {"done": 0, "errors": 0, "stop": False}
    start = time.time()

    def spent() -> float:
        return sum(c.total_cost for cs in clients for c in cs.values())

    def worker(i: int) -> None:
        for s in [s for s in todo if s.ticker in groups[i]]:
            with lock:
                if state["stop"] or spent() >= MAX_USD:
                    state["stop"] = True
                    return
            before = spent()
            try:
                runner.run(EXPERIMENT, [s], 1, clients[i], profile, "master_only", out_path,
                           frozen_root=HERE / "frozen", log=lambda m: None)
                status = "ok"
            except Exception as e:  # registra e segue: rodar de novo tenta outra vez
                status = f"ERRO {type(e).__name__}: {str(e)[:80]}"
                with lock:
                    state["errors"] += 1
            with lock:
                state["done"] += 1
                d, total_usd, el = state["done"], spent(), time.time() - start
                eta = el / d * (len(todo) - d) / 60
                proj = total_usd / d * len(todo)
                log(f"{d}/{len(todo)} ({d / len(todo):.0%}) {s.id} gabarito={s.label} | "
                    f"cenário US$ {total_usd - before:.4f} | total US$ {total_usd:.3f} "
                    f"(projeção ~US$ {proj:.2f}) | {el / 60:.0f} min, faltam ~{eta:.0f} min | {status}")

    log(f"{len(todo)} pendentes em {WORKERS} threads: {groups}")
    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(WORKERS)]
    for t in threads:
        t.start()
    try:
        for t in threads:
            while t.is_alive():
                t.join(timeout=1)
    except KeyboardInterrupt:
        state["stop"] = True
        log("interrompido (Ctrl+C): rodar de novo continua de onde parou")
    rows = runner.load_rows(out_path)
    why = (f"TETO DE US$ {MAX_USD} ATINGIDO" if spent() >= MAX_USD
           else "interrompido" if state["stop"] else "concluído")
    log(f"FIM ({why}): gasto nesta sessão US$ {spent():.4f} | linhas {len(rows)}/{len(picked)} | "
        f"erros nesta sessão {state['errors']} | {(time.time() - start) / 60:.0f} min")


if __name__ == "__main__":
    main()
