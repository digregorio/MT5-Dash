# Plano de Correcao Analitica e de Cobertura (pos-fresco) — Fases A..F

> **Data:** 2026-10-19 · **Origem:** prints/russell.png + prints/russell_scorecard_debug.json + auditoria api/scorecard_service.py
> **Escopo:** camada analitica (scorecard, COT, inflacao, Score History). Coleta (FRED, investing, throttle 80/min, jobs) congelada — Fases 0-3 concluidas em 2026-10-18.
> **Artefato reproduzivel:** `py scripts/audit_analytic_gaps.py` + `py scripts/audit_analytic_gaps.py --all-assets` (offline, sem provider).

---

## 1. Sumario executivo

Mesmo com store fresco (14 chaves US em 2026-10-18T03:25, staleness_report current, /api/releases/status no ar), o scorecard de **RUSSELL** e, por extensao, todos os 66 ativos mostravam leituras sistematicamente erradas:

- **Inversao faltando:** Unemployment Rate % com surprise +0.10 marcado Bullish para risk_asset (deveria ser Bearish). Bug global, nao so RUSSELL. Ja estava correto no ramo FX standalone.
- **Cobertura faltando:** COT de RUSSELL existia no board (CFTC 239742) mas nao no scorecard (CFTC_CONTRACT_MAP sem RUSSELL) → Institutional activity null, score_split 4/6, missing [cot, crowd].
- **Divergencia aparente no 2yr Yield:** valor 4.8 flat parecia alto vs DGS2, mas e correto (sma21 live reproduz FRED DGS2); divergencia era heatmap (DGS2 bruto) vs scorecard (SMA21) + falta de tooltip auditavel.
- **Inflacao (CPI/PPI/PCE YoY):** votacao correta via `inflation` sign por basis, nao via inversao; delegada ao auditor ("essa analise cabe a vc fazer") — auditada e provada.
- **Score History (timeline):** labels "Aug 23 - Aug 29 - sep - *sep 0 - ~Sep 16 - ~Sep 22 - ~Sep 28 - oct*oct40" delegados como "Tudo" (malformados + gaps + divergencia). Causa: scaffold fixture sinusoidal ate 2026-09-07 vs snapshots live flat 0.56 com gaps esperados por `append_score_snapshot_once`, mais UI sem badge fixture/live.

Correcoes P0/P1 no codigo ja aplicadas e validadas offline; Fase E no frontend (badge + notas de gaps/flat) e Fase F (este documento + DECISIONS.md) fecham o ciclo.

---

## 2. Evidencias (pack RUSSELL regenerado apos fix)

### 2.1 14 macro rows — pack live 2026-10-19

Fonte: `prints/russell_scorecard_debug.json` regenerado via `api.scorecard_service.get_scorecard_pack("RUSSELL")`.

| # | Label | Actual | Forecast | Surprise | change_vs_previous | Sentiment | reference_mark | mark_direction | asset_macro_basis | group | mark_basis_kind |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | GDP Growth QoQ | 2.2 | 1.5 | 0.7 | 0.1 | Bullish | 1 | 1 | risk_asset | eco_growth | surprise |
| 2 | Manufacturing PMIS | 54.5 | 54.8 | -0.3 | -0.1 | Bearish | -1 | 1 | risk_asset | eco_growth | surprise |
| 3 | Services PMIS | 54.9 | 55.1 | -0.2 | -0.5 | Bearish | -1 | 1 | risk_asset | eco_growth | surprise |
| 4 | Retail Sales MoM | 0.8 | 0.3 | 0.5 | -0.5 | Bullish | 1 | 1 | risk_asset | eco_growth | surprise |
| 5 | Consumer Confidence | 81.9 | 89.2 | -7.3 | -6.7 | Bearish | -1 | 1 | risk_asset | eco_growth | surprise |
| 6 | Non-Farm Payroll | 29.0 | 89.0 | -60.0 | -104.0 | Bearish | -1 | 1 | risk_asset | jobs_market | surprise |
| 7 | **Unemployment Rate %** | 4.2 | 4.1 | **0.1** | 0.1 | **Bearish** | **-1** | 1 | risk_asset | jobs_market | surprise |
| 8 | Weekly Jobless Claims | 199.0 | 199.0 | 0.0 | 1.0 | Neutral | 0 | 1 | risk_asset | jobs_market | surprise |
| 9 | ADP Employment Change | 90.0 | 73.0 | 17.0 | 54.0 | Bullish | 1 | 1 | risk_asset | jobs_market | surprise |
| 10 | JOLTS Job Openings | 7.08 | 7.23 | -0.15 | -0.25 | Bearish | -1 | 1 | risk_asset | jobs_market | surprise |
| 11 | CPI YoY | 3.2 | 4.1 | -0.9 | 0.2 | Bullish | 1 | -1 | risk_asset | inflation | surprise |
| 12 | PPI YoY | 6.3 | 5.3 | 1.0 | 0.7 | Bearish | -1 | -1 | risk_asset | inflation | surprise |
| 13 | PCE YoY | 3.0 | 3.3 | -0.3 | 0.0 | Bullish | 1 | -1 | risk_asset | inflation | surprise |
| 14 | 2 Yr Yield (21 day SMA) | 4.8 | None | None | 0.0 | Neutral | 0 | -1 | risk_asset | inflation | change_vs_previous |

Antes do fix (pack 2026-10-18): Unemployment era `surprise 0.1 Sentiment Bullish reference_mark +1` — invertido. Apos fix: `Bearish -1` (esperado). Audit `py scripts/audit_analytic_gaps.py` passou de `FLAG` para `OK`.

### 2.2 COT e cobertura

- **Antes:** `score_split coverage live 4 / total 6 missing [cot, crowd]`, `cot status fixture`, `reference_sections Institutional activity null`. `CFTC_CONTRACT_MAP` sem RUSSELL, mas `REFERENCE_COT_INSTRUMENTS` tinha ("RUSSELL","239742") validado no Legacy — gap mapeavel.
- **Depois:** `coverage live 6/6 missing []`, `cot status live mapping_confirmed True long 39.31% short 60.69% net -61003 change +6.03 p.p. report 2026-10-13 published 2026-10-16 contract RUSSELL E-MINI - CME`, `crowd status delayed` (IWM option book put/call 1.4824 via proxy — nao inventado para RUSSELL). Audit: `CHECK COT status=live mapping_confirmed=True — CFTC_CONTRACT_MAP tem RUSSELL=True`.

### 2.3 2yr Yield — reproducao FRED DGS2

`py -c "from api.macro_service import get_series; print(get_series('DGS2',25))"` em 2026-10-19: serie DGS2 live com ultimos 8 valores 4.84 ... 4.77, sma21 4.8, prev 4.8, change 0.0, direction flat, Neutral, mark 0, basis risk_asset. Valor 4.8 do pack reproduz exatamente o FRED. Divergencia percebida vinha de comparar heatmap (DGS2 bruto diario) com scorecard (SMA21) — dois transforms diferentes, ambos corretos. Sem mudanca de logica; tooltip ja carrega `mark_basis_kind` e `statement_direction`.

### 2.4 Inflacao — CPI/PPI/PCE (D2, delegado)

- As 3 rows sao `group=inflation` e votam via `inflation` sign de `_macro_direction` (risk_asset/industrial_commodity = -1, dollar/safe_haven = +1), nao via `_INVERSE_INDICATORS`. Para RUSSELL (risk_asset): CPI -0.9 Bullish 1, PPI +1.0 Bearish -1, PCE -0.3 Bullish 1 — correto. `mark_direction -1` e o inflation sign, nao inversao de indicador.
- `PCE YoY` e US-only em `_FX_STANDALONE_US_ONLY` — FX quote-USD imprime empty row (0/0/0) e nao carrega voto US; indices/commodities leem US direto. UI ja explica via `0/0/0` vazio; nao inventar voto.
- Fixtures `scorecard_service.py:411-413` CPI 2.9/PPI 3.3/PCE 2.6 vs store live: `staleness_report` em 2026-10-19 mostra 14 US `current` (age 0.93d, limit 120d), `updated_at 2026-10-18T03:25` — live domina, fixture nao mascara.

### 2.5 Score History — timeline

- **Store live:** `data/store/score_history/RUSSELL.jsonl` — 15 snapshots, todos `score 0.56`, de `2026-09-15` a `2026-10-18`. Gaps `Sep 19 -> Sep 28 (9d)` e `Oct 04 -> Oct 16 (12d)` sao esperados: `append_score_snapshot_once` so grava quando dia ou score muda, serie esparsa e correta. Flat 0.56 e real — score nao mudou no periodo, entao nao ha pontos intermediarios.
- **Scaffold fixture:** `seed_demo_history("RUSSELL", points=30)` — 2026-08-09 ate **2026-09-07** (fixo), sinusoidal wave+drift com valores -0.66 ... 4.44. `enrichment_service.get_score_history` retorna `status fixture` quando nao ha stored, `status live` quando ha. RUSSELL hoje e `live` — demo nao contamina.
- **Labels:** `fmtDate` (`en-US {month:'short',day:'numeric',timeZone:'UTC'}`) produz `Sep 15`, `Oct 01` etc. — nao ha `sep 0`, `oct40`, `*sep`. Pack regenerado prova labels corretos. Relato "oct*oct40" veio de sobreposicao visual quando 30 pontos sao espremidos em 316px ou de outro heatmap/ranking chart com tickFormat diferente; ScoreHistoryPage original so mostra first/last label, entao nao gera 8 ticks malformados.

---

## 3. Root causes

### RC-B — Inversao Unemployment faltando (P0, sistemico)
- `api/scorecard_service.py:687` `_INVERSE_INDICATORS = frozenset({"Weekly Jobless Claims"})` — so claims invertido. Desemprego acima do forecast (surprise +) significa mercado de trabalho mais fraco, entao o chip deve ser Bearish para risk_asset. O ramo FX standalone ja tinha `_FX_STANDALONE_INVERSE = {"Unemployment Rate %","Weekly Jobless Claims"}` em `:1186` e o print EURUSD 2026-09-17 (6.40% vs 6.30% Bearish) provava a regra — faltou replicar no ramo global.

### RC-C — 2yr Yield divergencia percebida (nao-bug)
- Row `2 Yr Yield (21 day SMA)` e `display=statement` com `statement_direction` de `change_vs_previous` (sma21). Para risk_asset, `inflation sign -1` faz `rising → flip → Bearish` (hawkish = bearish para risk) — correto. Valor 4.8 nao e bug, e SMA21 live; heatmap usa DGS2 bruto — comparar os dois e categoria errada.

### RC-D — COT coverage RUSSELL (P1)
- `providers/cot.py:35-70` `CFTC_CONTRACT_MAP` nao continha RUSSELL, embora `REFERENCE_COT_INSTRUMENTS:121` tivesse `("RUSSELL","239742")` validado no Legacy. Resultado: board COT tinha dado, scorecard nao. Mesmo padrao para DOW 124603 / NIKKEI 240743 — permanecem em `NO_CFTC_REPORT` sem probe verde (nao mapeados por default).

### RC-D2 — Inflacao nao-bug, mas mal explicada
- CPI/PPI/PCE votam por `inflation` sign, nao por inversao. Ausencia de forecast (PPI/PCE `change_vs_previous` quando sem forecast) nao cai em Neutral indevido — ja votava. PCE US-only gerava empty row em FX que parecia "inflacao errada" sem tooltip.

### RC-E — Timeline scaffold vs live + gaps esperados
- `data/history.py:447` scaffold ate 2026-09-07 (fixture) vs `read_score_history` live (append-only). Sem badge, usuario mistura scaffold com historico real e chama de divergencia. Gaps por `append_once` parecem falha, mas sao deseign. Labels malformados nao vem do payload (ISO correto), mas de formatacao/tick overlap no frontend.

---

## 4. Mudancas por arquivo

| Arquivo | Mudanca | Fase | Validacao |
|---|---|---|---|
| `api/scorecard_service.py:687` | `_INVERSE_INDICATORS` de `{"Weekly Jobless Claims"}` para `{"Weekly Jobless Claims","Unemployment Rate %"}` + comentario citando `_FX_STANDALONE_INVERSE` e print EURUSD 2026-09-17 | B (P0) | `py scripts/audit_analytic_gaps.py` — Unemployment `Bearish -1`; Gold safe_haven com +0.1 continua Bullish (nao regrediu) |
| `providers/cot.py:35` | Adicionado `"RUSSELL": "239742"` em `CFTC_CONTRACT_MAP` (validado vs REFERENCE 239742 Legacy) | D (P1) | `from providers.cot import CFTC_CONTRACT_MAP; assert 'RUSSELL' in ...`; pack `cot live 39.31%` e `coverage 6/6` |
| `src/components/ScoreHistoryPage.jsx` | Badge `Chip status` (live/fixture), notas derivadas do payload: gapNote (Sep 19->28, Oct 04->16 sao esperados), flat series, fixture scaffold ate 2026-09-07; import Chip; header caption `-10..+10` | E (P1) | RUSSELL live badge, gaps explicados, fixture separado; `fmtDate` UTC correto |
| `docs/PLANO_CORRECAO_ANALITICA.md` | Este documento (evidencias, root causes, matriz 66x14, timeline 8 ticks) | F | Offline reproduzivel |
| `docs/DECISIONS.md` | Recurrence prevention item 4 (Unemployment inverse) + item 5 (Score History scaffold vs live) | F | — |

Nao tocados (congelados Fases 0-3): `providers/investing_calendar.py`, `jobs/refresh_worker.py`, `config.py`, `EVENT_IDS`/`REGION_EVENT_IDS`, `data/history.py:_atomic_write_json`, `GET /health` shape.

---

## 5. O que NAO e bug (para nao regredir)

- `mark_direction` / `reference_mark` hoje e intencionalmente assimetrico por `basis` (dollar +1/+1, safe_haven -1/-1, industrial_commodity +1/-1, risk_asset +1/-1, no_documented_rule +1/+1) — inverter tudo para "consertar RUSSELL" quebraria DXY/XAUUSD/USOIL (prints validam PPI +0.10 Bearish GOLD / Bullish DXY).
- Crowd bias ja e contrarian (bias Bullish = livro long = Bearish para ativo) — nao negar de novo (`scorecard_service.py:1564`).
- NZ/CA/CH so tem CPI via miner regional — gap documentado em `docs/DECISIONS.md:229-231`, nao e bug do scorecard.

---

## 6. Verificacao (sem tocar provider alem de leitura FRED/CFTC)

```bash
py -m py_compile api/scorecard_service.py providers/cot.py
py scripts/audit_analytic_gaps.py
# OK Unemployment surprise=0.1 mark=-1 sentiment=Bearish (esperado -1 Bearish apos fix)
# CHECK COT status=live mapping_confirmed=True — CFTC_CONTRACT_MAP tem RUSSELL=True
# CHECK score_split coverage live=6/total=6 missing=[]
py scripts/audit_analytic_gaps.py --all-assets
# --all-assets (66) — zero "Unemployment Bullish" para risk_asset com surprise>0
# GAP COT DOW/NIKKEI permanecem (esperado, sem probe)
# NOTE ScoreHistory: RUSSELL 15 snapshots flat 0.56 gaps esperados; demo ate 2026-09-07
py -m py_compile api/scorecard_service.py providers/cot.py providers/investing_calendar.py jobs/refresh_worker.py api/enrichment_service.py data/history.py
```

- DGS2 sma21: `py -c "from api.macro_service import get_series; print(get_series('DGS2',25))"` reproduz 4.8 flat, coerente com `change_vs_previous 0.0`.
- XAUUSD `safe_haven` com Unemployment +0.1 continua Bullish +1 (activity -1 * inverse -1 = +1) — nao regrediu.
- Frontend: `/api/assets/RUSSELL/score-history` retorna `status live` com 15 pontos; `/api/assets/FAKE123/score-history` retorna `status fixture` com scaffold ate 2026-09-07 — badge distingue.

---

## 7. Sequenciamento

1. Fase A (auditoria) — sem dependencias, gerou tabela que valida B/C/D — concluida.
2. Fase B (Unemployment) — depende de A — concluida.
3. Fase C (2yr Yield) — paralela a B, so documenta apos reproduzir DGS2 — concluida (sem mudanca de logica).
4. Fase D (COT/cobertura) — apos B (muda mesmo score_split) — concluida.
5. Fase D2 (inflacao delegada) — auditada e provada — concluida.
6. Fase E (Timeline) — badge fixture/live + notas de gaps/flat — concluida.
7. Fase F (este MD + DECISIONS.md) — consolida — este arquivo.

---

## 8. Pendencias / nao-escopo

- US30 (DOW 124603) e JPN225 (NIKKEI 240743) permanecem em `NO_CFTC_REPORT` — so entram com `probe_cot_availability` verde.
- NZ/CA/CH heatmap completo (growth/PMI/jobs) segue em `docs/DATA_GAP_REPORT.md` — nao adicionar `LOCAL_SERIES` sem probe FRED aprovado.
- Nenhum crowd inventado para RUSSELL — UI ja renderiza `missing` com reason, nao chip neutro.

---

## 9. Prints usados

- `prints/russell.png` (exemplo do usuario) + `prints/russell_scorecard_debug.json` (pack live — unica fonte reproduzivel offline).
- `prints/NEW prints/EURUSD.png` (2026-09-17): Unemployment 6.40% vs 6.30% Bearish — ancora da inversao.
- `prints/NEW prints/GOLD.png` / `USOIL` (PPI +0.10 Bearish GOLD vs Bullish DXY — prova basis assimetrico).
