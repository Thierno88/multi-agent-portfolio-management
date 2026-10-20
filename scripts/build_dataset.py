"""Constrói a base fundamentalista em dataset/fundamentals.db.

Uso:
  python scripts/build_dataset.py                 # todas as etapas
  python scripts/build_dataset.py --only dfp      # uma etapa
  python scripts/build_dataset.py --force         # refaz anos já baixados

Etapas (em ordem): selic, liquidity, universe, fca, dfp, clean, yahoo.
Passo a passo, fontes e decisões em docs/dataset.md.
"""

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from portfolio_agents import config  # noqa: E402
from portfolio_agents.data import db, eps, mapping, universe  # noqa: E402
from portfolio_agents.data.sources import b3, bcb, cvm, yahoo  # noqa: E402

STEPS = ["selic", "liquidity", "universe", "fca", "dfp", "clean", "yahoo"]
SHARE_COLUMNS = ["on_shares", "pn_shares", "total_shares", "on_treasury", "pn_treasury", "total_treasury"]
MANUAL_MAP = config.DATASET_DIR / "manual_ticker_map.csv"
MAPPING_REPORT = config.DATASET_DIR / "ticker_mapping_report.csv"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def universe_tickers(con) -> list[str]:
    return [r[0] for r in con.execute("SELECT DISTINCT ticker FROM universe ORDER BY ticker")]


def step_selic(con, force):
    df = bcb.fetch_selic()
    db.upsert(con, "selic", df)
    db.log_step(con, "selic", f"{len(df)} dias, {df.date.min()} a {df.date.max()}")
    log(f"selic: {len(df)} registros")


def step_liquidity(con, force):
    for year in config.COTAHIST_YEARS:
        done = con.execute("SELECT COUNT(*) FROM liquidity WHERE month LIKE ?", (f"{year}-%",)).fetchone()[0]
        if done and not force:
            log(f"liquidity {year}: já na base, pulando")
            continue
        df = b3.fetch_year_liquidity(year)
        db.upsert(con, "liquidity", df)
        log(f"liquidity {year}: {df.ticker.nunique()} papéis")
    db.log_step(con, "liquidity", f"COTAHIST {config.COTAHIST_YEARS.start}-{config.COTAHIST_YEARS.stop - 1}")


def step_universe(con, force):
    liq = db.read(con, "SELECT * FROM liquidity")
    con.execute("DELETE FROM universe")
    years = range(config.COTAHIST_YEARS.start + 1, config.COTAHIST_YEARS.stop + 1)
    for year in years:
        db.upsert(con, "universe", universe.build_universe(liq, year))
    n = len(universe_tickers(con))
    db.log_step(con, "universe", f"anos {years.start}-{years.stop - 1}, {n} tickers distintos")
    log(f"universe: {n} tickers distintos em {len(years)} anos")


def step_fca(con, force):
    tickers, companies = [], []
    for year in config.FCA_YEARS:
        t, c = cvm.fetch_fca_year(year)
        tickers.append(t)
        companies.append(c)
        log(f"fca {year}: {len(t)} tickers, {len(c)} empresas")
    fca = cvm.consolidate_tickers(pd.concat(tickers))
    db.upsert(con, "companies", cvm.consolidate_companies(pd.concat(companies)))

    mapped = mapping.map_tickers(universe_tickers(con), fca, mapping.load_manual(MANUAL_MAP))
    fca_rows = fca.assign(map_source="fca")
    extra = mapped[mapped["map_source"].isin(["root", "manual"])]
    con.execute("DELETE FROM tickers")
    db.upsert(con, "tickers", pd.concat([fca_rows, extra], ignore_index=True))
    write_mapping_report(con, mapped)
    missing = mapped["cnpj"].isna().sum()
    db.log_step(con, "fca", f"{len(fca)} tickers no FCA; universo sem mapeamento: {missing}")
    log(f"fca: universo {len(mapped)} tickers, {missing} sem mapeamento -> {MAPPING_REPORT.name}")


def write_mapping_report(con, mapped: pd.DataFrame) -> None:
    """Relatório para conferência humana: nome no COTAHIST vs. nome da empresa na CVM."""
    names = db.read(con, "SELECT ticker, name AS cotahist_name, MIN(month) AS first_month, "
                         "MAX(month) AS last_month FROM liquidity GROUP BY ticker")
    years = db.read(con, "SELECT ticker, GROUP_CONCAT(year) AS universe_years FROM universe GROUP BY ticker")
    comp = db.read(con, "SELECT cnpj, name AS cvm_name, sector FROM companies")
    report = (mapped.merge(names, on="ticker", how="left").merge(years, on="ticker", how="left")
              .merge(comp, on="cnpj", how="left").sort_values(["map_source", "ticker"], na_position="first"))
    report.to_csv(MAPPING_REPORT, index=False)


def step_dfp(con, force):
    cnpjs = {r[0] for r in con.execute(
        "SELECT DISTINCT t.cnpj FROM tickers t JOIN universe u ON u.ticker = t.ticker")}
    log(f"dfp: {len(cnpjs)} empresas do universo")
    for year in config.DFP_YEARS:
        done = con.execute("SELECT COUNT(*) FROM filings WHERE doc_type='DFP' AND dt_refer LIKE ?",
                           (f"{year}-%",)).fetchone()[0]
        if done and not force:
            log(f"dfp {year}: já na base, pulando")
            continue
        parts = cvm.fetch_dfp_year(year, cnpjs)
        for table, df in parts.items():
            db.upsert(con, table, df)
        log(f"dfp {year}: {len(parts['filings'])} entregas, {len(parts['accounts'])} contas")
    drop_redundant_comparatives(con)
    db.log_step(con, "dfp", f"DFP {config.DFP_YEARS.start}-{config.DFP_YEARS.stop - 1}")


def drop_redundant_comparatives(con) -> None:
    """Apaga comparativos (PENULTIMO) de exercícios que já têm DFP próprio (ULTIMO)."""
    cur = con.execute("""
        DELETE FROM accounts WHERE ordem = 'PENULTIMO' AND EXISTS (
            SELECT 1 FROM accounts a WHERE a.ordem = 'ULTIMO' AND a.cnpj = accounts.cnpj
            AND a.period_end = accounts.period_end AND a.statement = accounts.statement
            AND a.code = accounts.code)""")
    con.commit()
    log(f"dfp: {cur.rowcount} comparativos redundantes removidos")


def step_clean(con, force):
    """Corrige a escala do número de ações (algumas empresas reportam em milhares).

    1º: compara lucro ÷ LPA com as ações em circulação reportadas.
    2º: anos sem LPA herdam a conclusão dos outros anos da mesma empresa.
    3º: se ainda não verificado, testa se o patrimônio por ação é plausível.
    Só processa linhas ainda não verificadas (NULL ou 'unverified', que nunca
    foram multiplicadas), então rodar de novo não multiplica duas vezes.
    """
    shares = db.read(con, "SELECT * FROM shares WHERE scale_check IS NULL OR scale_check = 'unverified'")
    counts = {}
    for cnpj, group in shares.groupby("cnpj"):
        acc = db.read(con, """SELECT period_end, code, description, value FROM accounts
                              WHERE cnpj = ? AND (code LIKE '3.99%' OR code IN ('3.11', '3.11.01', '2.03'))""",
                      (cnpj,))
        ref_eps = eps.reference_eps(eps.eps_by_class(acc))
        income = eps.net_income(acc)
        equity = acc[acc["code"] == "2.03"].set_index("period_end")["value"]
        checks, outstanding = {}, {}
        for row in group.itertuples():
            out = row.total_shares - (row.total_treasury or 0)
            outstanding[row.dt_refer] = out if out > 0 else row.total_shares
            e, n = ref_eps.get(row.dt_refer), income.get(row.dt_refer)
            implied = n / e if e and n is not None else None
            checks[row.dt_refer] = eps.scale_check(implied, outstanding[row.dt_refer])
        checks = eps.infer_unverified(pd.Series(checks))
        checks = checks.where(checks != "unverified", pd.Series({
            d: eps.scale_check_bvps(equity.get(d), outstanding[d]) for d in checks.index}))
        for dt_refer, check in checks.items():
            factor = 1000 if check.startswith("x1000") else 1
            sets = ", ".join(f"{c} = {c} * {factor}" for c in SHARE_COLUMNS)
            con.execute(f"UPDATE shares SET {sets}, scale_check = ? WHERE cnpj = ? AND dt_refer = ?",
                        (check, cnpj, dt_refer))
            counts[check] = counts.get(check, 0) + 1
    con.commit()
    db.log_step(con, "clean", f"escala das ações: {counts}")
    log(f"clean: escala das ações {counts}")


def step_yahoo(con, force):
    tickers = universe_tickers(con)
    empty = []
    for i, t in enumerate(tickers, 1):
        try:
            div, spl = yahoo.fetch_actions(t)
        except Exception as e:  # ticker inexistente no Yahoo, erro de rede etc.
            log(f"yahoo {t}: erro {e}")
            div, spl = pd.DataFrame(), pd.DataFrame()
        db.upsert(con, "dividends", div)
        db.upsert(con, "splits", spl)
        if div.empty:
            empty.append(t)
        if i % 20 == 0:
            log(f"yahoo: {i}/{len(tickers)}")
    db.log_step(con, "yahoo", f"{len(tickers)} tickers; sem dividendos no Yahoo: {','.join(empty)}")
    log(f"yahoo: {len(empty)} tickers sem dividendos: {', '.join(empty)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=STEPS, action="append", help="rodar só esta(s) etapa(s)")
    parser.add_argument("--force", action="store_true", help="refazer anos já presentes na base")
    args = parser.parse_args()

    con = db.connect()
    for step in args.only or STEPS:
        start = time.time()
        log(f"=== {step} ===")
        globals()[f"step_{step}"](con, args.force)
        log(f"=== {step} concluída em {time.time() - start:.0f}s ===")
    con.execute("VACUUM")  # devolve o espaço de linhas apagadas (o arquivo encolhe)
    size = config.DB_PATH.stat().st_size / 1e6
    log(f"base: {config.DB_PATH} ({size:.1f} MB)")


if __name__ == "__main__":
    main()
