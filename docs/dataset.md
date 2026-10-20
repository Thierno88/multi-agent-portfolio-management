# Base de dados fundamentalista

Base curada, em SQLite, com tudo o que o agente fundamentalista e a triagem
(checklist de Graham) precisam: universo investível, balanços da CVM, Selic,
dividendos e splits. Arquivo único: `dataset/fundamentals.db`.

## Como construir

```powershell
.\.venv\Scripts\python.exe scripts\build_dataset.py                # tudo (~12 min)
.\.venv\Scripts\python.exe scripts\build_dataset.py --only dfp     # uma etapa
.\.venv\Scripts\python.exe scripts\build_dataset.py --force        # refaz anos já baixados
```

Não requer instalação de banco de dados: o SQLite vem com o Python (`sqlite3`).
Os ZIPs baixados vão para `cache/downloads/` e são apagados logo após o uso.
Cada etapa registra quando terminou na tabela `build_log`.

## Arquitetura

```
  FONTES                       ETAPA (scripts/build_dataset.py)         TABELAS
  ───────────────────────────  ────────────────────────────────────    ─────────────────
  Banco Central (API SGS) ───► 1. selic      sources/bcb.py         ─► selic
  B3 (COTAHIST, ZIP anual) ──► 2. liquidity  sources/b3.py          ─► liquidity
                               3. universe   data/universe.py       ─► universe
  CVM (FCA, ZIP anual) ──────► 4. fca        sources/cvm.py         ─► companies, tickers
                                             data/mapping.py           (+ relatório)
  CVM (DFP, ZIP anual) ──────► 5. dfp        sources/cvm.py         ─► filings, accounts, shares
                               6. clean      data/eps.py            ─► shares (escala corrigida)
  Yahoo (yfinance) ──────────► 7. yahoo      sources/yahoo.py       ─► dividends, splits

  LEITURA PELOS AGENTES:  data/store.py — toda consulta recebe as_of_date (point-in-time)
```

A ordem importa: o universo (3) define quais tickers mapear (4); o mapeamento
define de quais empresas extrair balanços (5) e buscar dividendos (6).

## Fontes

| Fonte | URL | Formato | Período | Campo point-in-time |
|---|---|---|---|---|
| Selic (meta Copom), série SGS 432 | `https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados` | JSON (API) | 2000+ | data de vigência |
| COTAHIST (B3) | `https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{ano}.ZIP` | texto de largura fixa, ~80 MB/ano zipado | 2009–2025 | data do pregão |
| FCA (CVM) | `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip` | CSV `;` latin1 | 2010–2026 | — |
| DFP (CVM) | `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_{ano}.zip` | CSV `;` latin1, ~10 MB/ano zipado | 2010–2026 | `DT_RECEB` (entrega) |
| Dividendos e splits | yfinance (`PETR4.SA`) | API não oficial | 2005/2008+ | data ex / data do evento |

Dicionários de dados: `.../DOC/DFP/META/` e `.../DOC/FCA/META/` no portal da CVM;
layout do COTAHIST no PDF "SeriesHistoricas_Layout" da B3.

## Passo a passo de cada etapa

### 1. Selic (`sources/bcb.py`)
- A API só aceita janelas de até 10 anos em séries diárias: buscamos em
  janelas (2000–2009, 2010–2019, 2020–hoje) e concatenamos.
- Guardada como fração ao ano (13,75% → 0.1375).

### 2. Liquidez (`sources/b3.py`)
- Baixa o COTAHIST do ano e **lê direto do ZIP, linha a linha** (o arquivo
  descompactado tem centenas de MB).
- Mantém só ações à vista em lote padrão: `TIPREG=01`, `CODBDI=02`,
  `TPMERC=010` e especificação `ON`, `PN`, `PNA..PNH` ou `UNT`. Exclui FIIs,
  ETFs, BDRs, direitos, recibos, fracionário e opções.
- Campos usados (posições 1-based): DATA 3–10, CODBDI 11–12, CODNEG 13–24,
  TPMERC 25–27, NOMRES 28–39, ESPECI 40–49, PREULT 109–121 (2 decimais),
  TOTNEG 148–152, VOLTOT 171–188 (2 decimais).
- Agrega por (ticker, mês): volume financeiro, pregões com negócio e total de
  pregões da bolsa no mês. Validação: PETR4 em 31/05/2024 fechou a R$ 38,79.

### 3. Universo (`data/universe.py`)
- Universo do ano Y = top 50 por volume financeiro médio diário no ano Y-1,
  entre papéis com negócio em ≥ 95% dos pregões. Aproximação anual do IBrX-50
  (o índice oficial rebalanceia a cada 4 meses e usa um índice de liquidez próprio).
- O denominador de presença é o total de pregões da **bolsa**, não do papel:
  um papel sem negócio num mês inteiro conta como ausente.
- Gera os universos de 2010 a 2026.

### 4. FCA e mapeamento ticker → empresa (`sources/cvm.py`, `data/mapping.py`)
- `companies`: dados mais recentes de cada CNPJ (nome, código CVM, setor).
  `is_financial = 1` para setores bancários, de seguros, intermediação e
  arrendamento (lista em `config.FINANCIAL_SECTORS`).
- **O FCA só preenche o código de negociação a partir de 2018.** Para mapear
  tickers do universo, em ordem de prioridade:
  1. `manual` — `dataset/manual_ticker_map.csv` (versionado, preenchido à mão);
  2. `fca` — o ticker aparece no FCA;
  3. `root` — a raiz de 4 letras aparece no FCA com um único CNPJ.
- Gera `dataset/ticker_mapping_report.csv` com o nome no COTAHIST ao lado do
  nome na CVM, para conferência humana dos mapeamentos `root`/`manual` e
  listagem dos não mapeados.

### 5. Balanços anuais — DFP (`sources/cvm.py`)
- Só empresas do universo (CNPJs mapeados) e só as contas listadas em
  `config.CVM_ACCOUNTS` (~30 contas de DRE, BPA, BPP, DFC e DVA).
- **Consolidado** quando existe; senão, individual.
- **Escala:** `ESCALA_MOEDA = MIL` é multiplicado por 1000, **exceto o LPA
  (contas 3.99)**, que a CVM marca como MIL mas já está em R$/ação.
- `filings`: uma linha por entrega (todas as versões), com `DT_RECEB`.
- `accounts`: valores do exercício do documento (`ULTIMO`) e o comparativo do
  ano anterior (`PENULTIMO`). Ao final, os comparativos de exercícios que já
  têm DFP próprio são apagados; sobram só os que preenchem exercícios sem DFP
  na base (ex.: 2009, vindo do DFP de 2010).
- `shares`: composição do capital (só existe a partir do DFP 2020).
- **LPA:** os subcódigos `3.99.01.01`, `3.99.01.02`... seguem a ordem das classes de
  ações de cada empresa (na Vale, `.01` é PNA e `.02` é ON). Identificar a classe pela
  descrição (`ON`, `PN`, `PNA`...), nunca pelo código.
- Capex e dividendos pagos não têm código fixo na DFC: guardamos as linhas
  `6.01`–`6.05` até o 3º nível e a classificação por nome fica para a camada
  de indicadores.

### 6. Correção da escala do número de ações (`data/eps.py`, etapa `clean`)
- O arquivo de composição do capital não informa a escala, e várias empresas
  reportam o número de ações **em milhares**. Para cada (empresa, exercício):
  1. compara lucro dos controladores ÷ LPA (ações implícitas) com as ações em
     circulação reportadas: razão ~1 → `ok`; ~1000 → `x1000` (multiplica por 1000);
  2. anos sem LPA herdam a conclusão dos outros anos da empresa (`_inferred`);
  3. se ainda indefinido, testa se o patrimônio por ação é plausível
     (R$ 0,01 a R$ 2.000): `ok_bvps` ou `x1000_bvps`;
  4. o que sobra fica `mismatch` (razão fora das faixas, geralmente LPA diferente
     por classe) ou `unverified`.
- Só processa linhas `NULL`/`unverified` (nunca multiplicadas): rodar de novo é seguro.

### LPA por classe (`data/eps.py`, `store.annual_eps`)
- A classe vem da **descrição** da conta (ON, PN, PNA...), não do subcódigo.
- Busca: classe exata do ticker → "PN" genérico (a Usiminas informa a PNA como
  "PN") → LPA geral da empresa (`3.99` / `3.99.01`).
- Units somam as classes conforme a composição do FCA (ex.: TAEE11 = 1 ON + 2 PN;
  formatos aceitos: "1 ON / 2 PN", "1 ON + 2 PNs", "1 KLBN3 + 4 KLBN4",
  "1 ação ordinária e 4 ações preferenciais").
- Exercício sem LPA informado: lucro dos controladores ÷ ações em circulação
  (`source = computed`), só com escala verificada — portanto só de 2020 em diante.

### 7. Dividendos e splits (`sources/yahoo.py`)
- Para cada ticker que já esteve no universo.
- O Yahoo corrige dividendos por splits posteriores; revertemos para o valor
  realmente pago por ação na época.
- O build lista os tickers sem dados no Yahoo (tipicamente empresas que
  saíram da bolsa).

## Regras point-in-time (`data/store.py`)

| Dado | Visível em `as_of_date` se... |
|---|---|
| Selic | data de vigência < as_of_date (vale o último valor) |
| Universo | ano de as_of_date (calculado com dados do ano anterior) |
| Balanço de um exercício | **primeira** entrega (`MIN(DT_RECEB)`) < as_of_date |
| Comparativo (PENULTIMO) | a entrega do DFP que o contém < as_of_date |
| Dividendo | data ex < as_of_date |

## Schema

| Tabela | Chave | Colunas principais |
|---|---|---|
| `selic` | date | rate |
| `liquidity` | ticker, month | name, volume, sessions_traded, sessions_total |
| `universe` | year, ticker | rank, avg_daily_volume, presence |
| `companies` | cnpj | cd_cvm, name, sector, is_financial |
| `tickers` | ticker, cnpj | security_type, first/last_ref_year, trading_start/end, map_source |
| `filings` | cnpj, doc_type, dt_refer, versao | dt_receb |
| `accounts` | cnpj, doc_type, dt_refer, ordem, statement, code | versao, period_end, description, value |
| `shares` | cnpj, doc_type, dt_refer | on/pn/total shares e tesouraria |
| `dividends` | ticker, ex_date | value |
| `splits` | ticker, date | ratio |
| `build_log` | step | finished_at, details |

## Limitações conhecidas

1. **Reapresentações:** o índice do DFP lista todas as versões com data, mas os
   demonstrativos abertos só trazem os valores da **versão mais recente**. A data
   de disponibilidade é correta (1ª entrega), mas o valor pode ser o de uma
   reapresentação posterior — pequeno vazamento de informação futura.
   Verificado no DFP 2024: 139 de 709 empresas têm mais de uma versão no índice;
   nenhuma tem mais de uma versão nos demonstrativos.
2. **Mapeamento antes de 2018:** depende da raiz do ticker e de mapeamento
   manual. A raiz pode ter sido reutilizada por outra empresa — conferir no
   relatório. Tickers reutilizados no tempo resolvem para a empresa mais recente.
3. **Universo aproximado:** rebalanceamento anual e critério de liquidez
   simplificado em relação ao IBrX-50 oficial.
4. **Empresas que saíram da bolsa:** o Yahoo pode não ter dividendos/preços.
5. **Financeiras:** guardadas com as mesmas contas, mas o plano de contas é
   diferente; marcadas com `is_financial` (Graham não aplicável).
6. **Arquivos da CVM mudam:** são atualizados semanalmente. Por isso a base
   construída deve ser congelada (versionada) para o backtest ser reproduzível.

7. **Dividendos de tickers extintos ou renomeados:** o Yahoo não tem dividendos
   de 66 dos 141 tickers do universo — empresas que saíram da bolsa (OGXP3,
   CRUZ3...) e também tickers renomeados (CCRO3→MOTV3, KROT3→COGN3, VALE5...).
   Usar só o Yahoo no critério de dividendos de Graham reintroduziria viés de
   sobrevivência. Alternativa já disponível na base: linhas de dividendos pagos
   da DFC (`6.03.xx`) da CVM.
8. **Erros de cadastro na CVM:** o FCA da CSN traz o código "4030" e o do BTG
   Pactual "000000" no lugar do ticker; corrigidos em `manual_ticker_map.csv`.
9. **Escala do número de ações (corrigida na etapa `clean`):** 175 registros de 40
   empresas estavam em milhares e foram multiplicados por 1000. Restam 50 registros
   (19 empresas) `mismatch` — em geral LPA diferente por classe — e 2 `unverified`;
   esses não são usados no LPA calculado.
10. **LPA ausente ou por classe (tratado em `store.annual_eps`):** a Telefônica Brasil
    não informa LPA; o LPA é calculado a partir de 2020 (quando há número de ações).
    Antes de 2020, exercícios sem LPA ficam sem valor. O LPA calculado usa o total de
    ações, uma aproximação quando as classes têm direitos diferentes.
    Cobertura: 90 de 118 tickers não financeiros do universo têm LPA em ≥ 10
    exercícios; TAMM4, TCSL4 e VIVO4 não têm nenhum.
11. **Exercício social fora de dezembro:** a Cosan fechava o ano em março até 2013.
    Cálculos anuais devem usar o exercício (`period_end`), não o ano-calendário.

## Resultados da construção (17/10/2026)

Tempo total: ~12 min. Banco final: **21 MB** (após `VACUUM`).

| Tabela | Linhas | Observação |
|---|---|---|
| selic | 9.787 | 2000-01-01 a 2026-10-17 |
| liquidity | 82.303 | COTAHIST 2009–2025 |
| universe | 850 | 50 por ano, 2010–2026; **141 tickers distintos** |
| companies | 1.266 | todas as empresas do FCA 2010–2026 |
| tickers | 793 | FCA + mapeamentos `root`/`manual` |
| filings | 2.138 | entregas de DFP (todas as versões) das 112 empresas do universo |
| accounts | 89.255 | após remover 74.905 comparativos redundantes |
| shares | 569 | composição do capital (DFP 2020+); escala verificada em `scale_check` |
| dividends | 3.550 | 75 tickers com dados no Yahoo |
| splits | 229 | |

Mapeamento dos 141 tickers do universo: 108 pelo FCA, 8 pela raiz (todos
conferidos pelo nome), 17 manuais e **8 sem mapeamento** (ALLL3, ALLL11,
AMBV4, BBTG11, ECOD3, GVTT3, LLXL3, RUMO3 — CNPJ não confirmado com segurança).
133 de 141 tickers têm balanços na base.

Conferências contra valores conhecidos:

| Verificação | Esperado | Na base |
|---|---|---|
| PETR4, fechamento 31/05/2024 (COTAHIST) | R$ 38,79 | R$ 38,79 ✅ |
| Petrobras, lucro 2022 (DRE 3.11) | R$ 189,0 bi | R$ 189,0 bi ✅ |
| Petrobras, LPA ON 2022 (3.99.01.01) | R$ 14,44 | R$ 14,44 ✅ |
| DFP 2023 da Petrobras visível a partir de | 09/03/2024 (entregue 08/03) | 09/03/2024 ✅ |
| Selic em 04/01/2021 | 2,00% | 2,00% ✅ |
| Dividendos PETR4 2015–2017 | suspensos | ausentes ✅ |
| Top 2 do universo 2024 | VALE3, PETR4 | VALE3, PETR4 ✅ |

Para explorar a base: `portfolio_agents/data/test.py` (consultas comentadas).
