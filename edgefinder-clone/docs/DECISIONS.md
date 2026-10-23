# Decisions and open questions## Decisions

### 2026-09-16 — Fórmula do Sentiment score (COT + COT change + crowd do livro de opções)
**Regra (registrada pelo usuário, confirmada nos dois prints):** `Sentiment = COT - Net Positioning + COT - Latest Change + Crowd sentiment`, onde o **crowd** que pontua é o **livro de opções do ativo** (proxy listado; GOLD ⇒ GLD), lido de forma **contrarian** — livro com dominance de puts (PCR ≥ High Put) é uma multidão bearish, então o sinal é **Bullish**. GOLD: COT net +1, COT change +1, crowd +1 ⇒ **Sentiment 3** (print ✓). SPX500: net 0 (banda neutra), change −1, crowd +1 ⇒ **0** (print ✓).
**Implementação:** `scorecard_service._options_crowd` (primeira fonte do card; livro de varejo FXSSI só para símbolos sem opções) + banda neutra do COT net `_COT_NET_BAND_PCT = 20` (SPX500 41.92/58.08 ⇒ Neutral; GOLD 89.99/10.01 ⇒ Bullish). O `_reference_verdict` ficou simétrico (−4 ⇒ Bearish, −7 ⇒ Very Bearish) conforme a régua do próprio gauge.

### 2026-09-16 — Put-Call Ratio e Net Options Volume com calibração da referência + coleta live
Os dois prints de 16/set foram transcritos (pixel-calibrados) para `fixtures/contracts/v1/options_volume_reference.json`: a MA-5 do PCR GOLD (Jul 27 – Sep 15, 36 sessões; thresholds reais **0.77/0.42** lidos das linhas tracejadas) e o spread diário `(call−put)/(call+put)` do Net Options Volume (Jun 18 – Sep 15, 61 barras). A página serve essa janela e **acrescenta** sessões coletadas live da cadeia de opções do proxy (coletor keyless Yahoo, `OPTIONS_PROVIDER=yahoo`, rotulado `delayed`; Tradier continua sendo o caminho licenciado com chave). A sessão live sobrescreve a calibração na própria data; volumes diários da janela calibrada ficam `null` (a referência publica a média, não os volumes — nunca inventados). Net Options Volume: nova página `netvol` + `GET /api/options/{symbol}/net-volume`; a fórmula `(1−pcr)/(1+pcr)` foi testada contra os dois prints e **não** fecha (diferenças de até 0.5), provando que o spread é calculado dos volumes de uma sessão, não derivado da MA-5.
 already made

| Decision | Rationale |
|---|---|
| Separate application | This product serves market research, not MT5 operations. |
| Read-only in all releases | Prevents accidental coupling to execution and clarifies product purpose. |
| XAUUSD as leading asset (2026-09-09) | Gold spot is the product's priority instrument: default deep-analysis asset and first live-provider symbol. USOIL was only the filter value of the supplied reference URL and remains a secondary catalog asset. |
| Fixtures before live providers | Makes UI, score, and failure states testable without credentials or network instability. |
| Explainable score | A market-context summary is only useful when the user can inspect its evidence. |
| Provider adapters | Avoids coupling the domain model to a vendor or broker symbol format. |
| Freshness as first-class data | A stale macro or positioning observation can materially change interpretation. |
| No guessed proprietary formula | The supplied report’s formula was not exposed; any initial formula must be our own and labeled. |
| Reference macro scope is asset-specific (2026-09-15) | Top Setups cannot share one US macro block across all instruments. USD instruments use the approved US release rows; FX pairs use base-minus-quote exposure, with regional AUD/EUR/GBP/JPY series when available. Missing local evidence remains missing and is surfaced in `macro_scope`; it is never replaced with a US value. |
| Reference universe expanded to 66 instruments (2026-09-15) | The Top Setups snapshot contains 54 symbols, including 27 crosses/indices that were previously marked `REFERENCE_ONLY`. They are now first-class catalog entries with explicit price mappings; provider proxies and unsupported COT/macro coverage remain labeled. |
| Allowlist must follow explicit mappings (2026-09-15) | A stale 39-symbol `LIVE_SYMBOL_ALLOWLIST` could leave newly catalogued instruments permanently unrefreshed. Unless `LIVE_SYMBOL_ALLOWLIST_STRICT=1` is set, configured values are unioned with all verified provider mappings. |

## Open decisions before provider integration

### Market universe

Choose one:

- **Focused:** commodities, FX, indices, and rates.
- **Broad:** focused universe plus equities, ETFs, bonds, and crypto.

Recommendation: start focused, because instrument mapping and comparable scoring are easier to validate.

### Price-data strategy

**Decided (2026-09-09, Phase 3):** Twelve Data free tier is the first live provider, behind the vendor-neutral contract (`core/protocols.py`), an explicit symbol mapping (`api/provider_registry.py`), a symbol allowlist, and a last-good cache with declared fixture fallback. The original recommendation stands: canonical contract first, one provider, no silent combination.

### Positioning (COT) source

**Decided (2026-09-09, Phase 5):** the CFTC Public Reporting Environment (Legacy Futures-Only, Socrata dataset `6dca-aqww`) is the approved positioning source — public US government data, no key, no fee. Semantics confirmed against the live dataset: noncommercial = speculative/leveraged, commercial = producer/merchant hedging. Managed-money categories (Disaggregated report) are **not** used; a future Disaggregated adapter would be a separate, explicitly labeled source. Contracts are mapped explicitly (`XAUUSD → 088691` COMEX gold, XAGUSD, USOIL, COPPER, NATGAS) and an unmapped symbol never falls back to a sibling contract.

**Amended (2026-09-09, Phase 5 wave 2):** the Disaggregated Futures-Only dataset (`72hh-3qpy`) is approved as a **second, separately labeled** positioning source for managed-money views. Its adapter carries its own `source` string; Legacy (noncommercial/commercial) and Disaggregated (producer/swap/managed-money/other) taxonomies are never merged into one series.

**Amended (2026-09-15, COT print parity):** the reference COT pages' derived columns are pinned by the two COT Data History prints (AUD, NZD, 2026-09-11): **`Net Change %` is the week-over-week move of the Long % share in percentage points**, computed once from unrounded shares (AUD 43.68−42.64 → +1.04; NZD 56.78−36.90 → +19.87) — *not* the % move of the net position, which survives under the explicit name `net_pct_change_of_net`. Row dates and the "Last Update" stamp use the **publication Friday** (Tuesday report + 3 days; report 2026-09-08 → "Sep 11, 2026"). Δ Long/Δ Short are raw contract diffs; Net Position = L−S; Long %/Short % split the non-commercial book. The COT Data History page renders the print's full layout: stacked Long/Short bars + Long % line (dual axis) plus the 9-column weekly table. Every contract in `REFERENCE_COT_INSTRUMENTS` gets this treatment from the same service, so a new COT instrument is one mapping entry, never new arithmetic.

~~Choose:~~

- one approved commercial market-data provider;
- exchange data plus separate CFD/broker data;
- optional local read-only MT5 adapter for the user’s broker.

### Hosting model

Choose:

- local single-user app;
- hosted read-only beta with shared data;
- multi-user product with accounts and private watchlists.

Recommendation: local-first during model validation; postpone authentication and cloud persistence.

### Score behavior

Choose:

- fixed model owned by the application;
- user-configurable weights;
- multiple named models.

Recommendation: fixed versioned model for MVP, with user customization only after golden tests and methodology UI are stable.

### Reference parity

Need explicit confirmation of whether the goal is:

- functional equivalence;
- visual equivalence;
- exact data/score reproduction under a license;
- or an inspired product with original UX.

Recommendation: target functional equivalence plus evidence-based visual similarity. Exact formula/data reproduction requires authorized access and rights.

### Data licensing

For every source, approve:

- display rights;
- historical storage rights;
- redistribution/export rights;
- attribution requirements;
- delayed-data requirements;
- rate limits and commercial pricing.

### Research language

Confirm the legal/compliance wording for scores, bias labels, rankings, and disclaimers in the intended country and audience.

### Multi-region heatmaps (decided 09/09/2026)

Implementadas na onda 3 da Fase 5 com séries FRED validadas por probe contra a API real antes da inclusão (US, AU, CN, EU, JP, UK). Cobertura é declarada por região, nunca escondida: CPI OECD (AU/UK/CN) chega com lag; CPI do Japão está descontinuado desde 2021 na FRED; China não possui série de 10Y (usa 3M interbank como proxy rotulado). Nenhum valor é interpolado para mascarar defasagem, e região fora do catálogo retorna 404 com a lista de regiões válidas.

### Trade ideas e backtests (decided 09/09/2026)

Trade ideas são leitura rules-based do scorecard (não-executável, sem target/stop/tamanho/previsão) — a rota usa `/api/ideas` deliberadamente, para nunca colidir com o guard de no-execution. Backtests são replay determinístico sobre closes persistidos, com trigger derivado explicitamente rotulado como proxy (snapshots de score só existem desde o history store), janelas parciais excluídas (sem look-ahead) e limitações listadas no payload e na UI.

## Recurrence prevention (decided 15/09/2026)

Three failures surfaced by comparing the GOLD scorecard against the reference print
(`prints/NEW prints/GOLD.png`). Each is recorded with its origin and the mechanism
that now stops it from returning on the next automatic update (`_releases_refresh_worker`,
every `RELEASES_REFRESH_HOURS`).

### 1. A mapped event was the wrong release variant (origin: identity by id alone)

`EVENT_IDS["PPI YoY"]` pointed at event **238**, which the site titles *"Índice de
Preços ao Produtor (Mensal)"* — PPI **MoM**. The Scorecard row is year-over-year, so
the row displayed `0.4% / 0.4% / +0.0%` where the reference shows
`5.40% / 5.30% / +0.10%` (event **734**, *"(Anual)"*).

**Origin:** the id was treated as identity. The occurrences endpoint answers for
whatever id it is given, so a wrong id yields a perfectly well-formed payload of the
wrong indicator; nothing downstream could tell. The 6-hourly refresh then re-mined
the same wrong event forever, so the error survived every "update".

**Prevention:**

- the capture reads the event's own title from the page and the store records it
  (`event_name`) — the payload is self-describing;
- every `EVENT_IDS` entry declares `subject` + `variant` (`yoy`/`mom`/`qoq`/`level`)
  and `verify_event_name()` checks the captured title before **anything is written**
  (a refusal leaves the existing store untouched and is reported per event);
- `store_identity()` applies the same expectation at **read** time, so a store
  written by an older build is refused rather than served;
- `/api/data-health` lists a `Release store mapping — <key>` item with status `error`
  whenever a stored series contradicts its indicator — the failure is observable
  instead of reconstructible only from a screenshot;
- both title vocabularies are accepted (the capture tries `br.investing.com`, then
  `www.investing.com`), and the real titles for all 14 events are pinned as test
  fixtures (`tests/test_release_store.py::CAPTURED_TITLES`).

### 2. The readiness probe answered 500, so the launcher never started the UI

`GET /health` put `release_store_updated_at` (an ISO timestamp) inside `providers`,
typed `dict[str, HealthStatus]`. Response validation failed on every call, and
`run_edgefinder.bat` — which polls that route — reported *"API failed to become
ready"* while the API was in fact up. The same class of leak existed for the feed
vocabulary (`"empty"`, `"unavailable"`), which also broke `/api/data-health`.

**Origin:** the payload was assembled as an untyped dict and only checked at the
response boundary, so a value that is not a status literal could be *added* without
touching a contract; no test asserted the route validates against its own model.

**Prevention:** `providers` carries statuses only (freshness travels top-level),
`health_status()` maps provider vocabulary onto the contract instead of raising, and
`tests/test_api_contract.py` validates both health routes against their response
models — including the degraded paths (empty release store, unavailable feeds).

### 3. The row bias used an inferred rule, not the reference's documented one

The reference platform documents its own scoring rule in the reference HTML:
*a higher-than-expected GDP print is scored as bullish for indices and industrial
commodities, but bearish for safe havens like Gold* and *a higher-than-expected CPI
print is scored as bearish for indices, gold and industrial commodities, but bullish
for the currency*. The prints confirm it: on the same day, with the same surprises,
GOLD shows PPI `+0.10% → Bearish` while US-DOLLAR shows `+0.10% → Bullish`.

Our engine applies one absolute sign (positive surprise → Bullish) for every asset,
so it reproduces the US-DOLLAR print and inverts the GOLD one (8 of 15 rows, plus the
Macroeconomic score: `-4.8` vs `+2`).

**Origin:** the rule was *inferred* from the screenshots instead of transcribed from
the reference's own documentation. **Status:** documented here; the per-asset,
per-family direction is the next parity change (with the score-scale and UI items:
group chips, COT `Change %` = Δ long share in p.p. with the publication date, JOLTS
in millions, release-date labels).

### 4. Unemployment Rate was not an inverse indicator outside the FX standalone path (origin: two inverse sets diverged)

`api/scorecard_service.py:687` `_INVERSE_INDICATORS` contained only `{"Weekly Jobless Claims"}`. A higher-than-forecast Unemployment print means a weaker labour market, so the row must vote Bearish for risk assets and Bullish for safe havens — the same inversion as Jobless Claims. The FX standalone path already knew this: `_FX_STANDALONE_INVERSE` at `:1186` contained `{"Unemployment Rate %", "Weekly Jobless Claims"}` and the EURUSD print `2026-09-17` (6.40% vs 6.30% consensus → Bearish chip) proved it (see `prints/NEW prints/EURUSD.png`). The global scorecard path, which prices indices, commodities and the `risk_asset` basis, did not. Result: RUSSELL Unemployment 4.2 vs 4.1 surprise +0.10 was marked `Bullish +1` instead of `Bearish −1` — a systemic inversion across all 66 assets. `docs/ANALISE_INVERSOES_LOGICAS.md` flagged it; `prints/russell_scorecard_debug.json` (pre-fix) reproduced it.

**Prevention:**
- `_INVERSE_INDICATORS` is now `{"Weekly Jobless Claims", "Unemployment Rate %"}` with a comment citing `docs/DECISIONS.md:203-209`, `scorecard_service.py:1186` and the EURUSD print — the inversion is intrinsic to the row, applied before the per-asset direction, so rising unemployment is Bearish for every instrument.
- `_FX_STANDALONE_INVERSE` is kept separate: the two sets have different purposes (global scorecard vs FX standalone base-region row). Alignment, not merge.
- `scripts/audit_analytic_gaps.py` (`--all-assets` over 66) flags any `risk_asset` with Unemployment surprise>0 and mark>0 as `FLAG`; after the fix RUSSELL is `OK Bearish −1` and XAUUSD `safe_haven` with +0.10 stays `Bullish +1` — no regression. Reproduced by `py scripts/audit_analytic_gaps.py` offline.

### 5. Score History scaffold vs live was indistinguishable (origin: same chart, no status)

`data/history.py:447` `seed_demo_history` is a deterministic sinusoidal scaffold (`wave+drift`) until the fixed date `2026-09-07`, served with `status=fixture` when no stored snapshots exist. `data/history.py:400` `append_score_snapshot_once` + `read_score_history` is the live path: append-only JSONL, once per day and only when the score changes, producing real series like RUSSELL 15 live snapshots `2026-09-15 → 2026-10-18` all `0.56` with expected gaps `Sep 19→28 (9d)` and `Oct 04→16 (12d)` and flat-line shape. `api/enrichment_service.py:443` `get_score_history` already returned `status` (`live` vs `fixture`), but the frontend chart (`src/components/ScoreHistoryPage.jsx` + `src/Scorecard.jsx:323`) showed the same polyline and only two labels (`fmtDate` with `timeZone:'UTC'`), so the user — seeing `prints/russell.png` timeline `Aug 23 - Aug 29 - sep - *sep 0 - ~Sep 16 - ~Sep 22 - ~Sep 28 - oct*oct40` — mixed demo and live into one axis, read gaps as missing data, and read the flat live series as a divergence from the demo wave. Labels `sep 0` / `oct40` are not in the payload (ISO dates are correct); they came from tick overlap on a narrow canvas or from another heatmap/ranking chart with a different `tickFormat`.

**Prevention:**
- `src/components/ScoreHistoryPage.jsx` now renders a `Chip` with the payload's own `status`, a fixture amber note (“deterministic scaffold until 2026-09-07”), a live gap note derived from the payload itself (`Sep 19 → Sep 28 (9d)` etc., “gaps are expected”), and a flat-series note when all scores are equal — so the empty-chart, flat-chart, and fixture cases are self-explaining. `Latest vs window` also shows `status` + `retrieved_at`.
- The contract is status-first: `GET /api/assets/{symbol}/score-history` returns `status` alongside `points`; an unknown symbol returns `fixture` (demo), a stored symbol returns `live`. No scaffold is ever mixed with live on the same axis without a label.
- `scripts/audit_analytic_gaps.py` includes `NOTE ScoreHistory: RUSSELL tem 15 snapshots live flat 0.56 (Sep 15-Oct 18) — gaps Sep 19->28 e Oct 04->16 sao esperados (append_once), nao falha; demo scaffold termina 2026-09-07` as a reproducible offline check.

### Update-safety rules derived from the five

- Verified data must be as verifiable later as it is when written: store the
  identity (source event, title) with the numbers.
- A guard belongs in front of the write **and** in front of the read; a wrong event
  must never overwrite good data, and a stale wrong store must never be served.
- Never let a provider's vocabulary reach a contract field unchecked at runtime.
- Automatic refresh must be able to *reject* an update: partial success is fine,
  silent acceptance of an unverified capture is not.

## Compact score arithmetic + CPI page (decided 15/09/2026)

### `Score = Technical + Sentiment + ECO` (the compact model)

Reverse-engineered from `prints/NEW prints/TOPSETUPS-compact*.png`: **every one of
the 39 printed rows adds up** — AUDNZD `3+1+8=12`, JP-YEN `1+2+5=8`, EURAUD
`−3−3−6=−12`, EURJPY `−1−3−8=−12`. The Bias column is the reference's own
five-level band on that sum: `≥7 Very Bullish · 4…6 Bullish · −3…3 Neutral ·
−4…−6 Bearish · ≤−7 Very Bearish` — exactly `_REFERENCE_BANDS`, already used by
the scorecard. The former ranking used a normalized ±12 weighted composite that
matched neither print; `/api/top-setups` now returns the same three integer sums
(`technical_score`/`sentiment_score`/`eco_score`) the scorecard's `score_split`
produces, so a ranking row and the scorecard it ranks can no longer disagree.

### Inverse indicators (Jobless Claims)

The GOLD and USOIL prints both print `+1k → Bearish`: a rise in claims is a
weaker labour market, so the row votes against the economy regardless of the
asset's growth sign. `_INVERSE_INDICATORS` inverts the reading **before** the
per-asset direction, on both legs of an FX differential. With this, USOIL's
macro section is `−6`, matching its print exactly.

### COT Latest Change neutral band

The reference chip is Neutral while the weekly long-share move is within 0.05 p.p.
(`_COT_CHANGE_BAND`): GOLD prints a bearish `−0.03%` as Neutral while `+1.04%` is
Bullish. This is what makes USOIL's Sentiment score `1` (Net 1 + Change 0 + Crowd 0)
and its EdgeFinder score `−2` — an exact print match.

### CPI Year x Year

One monthly series per country, read from the unified release store
(`/api/cpi/{currency}/year-x-year`). Rules taken from the prints: a release prints
its bar at the **release month**; months between releases **carry the last reading
forward** (a quarterly country still paints a full bar series); the forecast line
covers every month and runs past the last bar; the target is 2% on all eight. The
three countries the heatmaps did not cover (NZ/CA/CH) were added to the regional
miner for the `CPI YoY` row only, so all eight prints are served.

**Gap noted:** NZ/CA/CH still carry only CPI — their full heatmap sets (growth,
PMI, jobs…) need the same event-id research the AU/CN/EU/JP/UK sets received, so
cross pairs with those legs currently score a smaller ECO than the print.

### Seasonality leg is graded from the seasonality reading

The Technicals section is `trend ±2` (the 4H leg + the daily leg behind the single
"4H / Daily Chart Trend" row) plus `seasonality ±1`. The seasonality mark used to
read the *trend* reading, which duplicated the trend and meant the seasonality
never entered the score: GBPAUD printed a Bearish seasonality chip while its mark
scored `+1`. `_reference_marks` now reads `seasonality_signal`, so the chip on the
page and the number in the score are the same reading.

### Seasonality sample is 10 years, not 3

The reference row is literally "Current month's **10yr** seasonality". The daily-bar
store kept 900 rows (~3.5 years) and the miner asked for 800, so 10 September
samples were impossible to average. Both are now 2600 rows (~9.5 years):
`PERSIST_DAILY_POINTS` and `MAX_STORED_DAILY_BARS`. Stores written before the
change carry `requested_points=800`, which `daily_bars_are_current` treats as "not
deep enough", so the detached worker refetches them at the new depth on its next
sweep — no manual migration. With the deeper sample EURUSD flips from Neutral to
the print's Bearish `−0.82%` (Technical `−3`, EdgeFinder `−5`, an exact match).

### COT `net_change_pct` was measured against the wrong neighbour

CFTC serves rows newest-first and the adapter appended them in that order while
pairing each row with `reports[-1]` — the row *after* it, i.e. the newer week. Every
figure was inverted (NZD printed `−228.71%` where the reference shows `+8.26`).
`fill_net_change_pct` now fills the series after it is parsed, so a row is measured
against the week that precedes it and only the oldest row is null.

Two different numbers share the name "Net Change %" and both are kept:

| where | meaning |
|---|---|
| provider `net_change_pct` | week-over-week move of the **net** position, in percent (named as such in `CotPack`) |
| page/scorecard `change_pct` / `net_change` | move of the **long share of the book**, in p.p. — the reference's column (verified on all 20 rows of the NZD and AUD history prints) |

### US-DOLLAR reads the ICE dollar index contract

`NO_CFTC_REPORT` claimed "the ICE dollar index is not in the legacy Futures-Only
report". It is: `098662 — USD INDEX - ICE FUTURES U.S.` (verified against the live
dataset; the print's `72.45% / 27.55% / +0.87% / Sep 11` are exactly this
contract's Sep 8 report). Because the mapping was missing, the US-DOLLAR
scorecard's whole COT/figure card fell back to a labelled fixture, dropping two
sentiment points and the Confidence signal. DXY is now mapped, and the print's
two blank rows on that page (CPI YoY, Weekly Jobless Claims — `0.0/0.0/0.0 null`)
are a reference-side gap, not ours: the same day's USOIL page prints
`206k / 205k / 1k · Sep 10` for Claims, which is what this platform serves.

## Top Setups divergence correction — the reference model (decided 20/10/2026)

Full analysis and plan: `docs/TOP_SETUPS_DIVERGENCE_PLAN.md`. Golden snapshot:
`fixtures/contracts/v1/top_setups_reference.json` (the 54×18 mark matrix of the
20/10/2026 EdgeFinder page). The page's own arithmetic is the contract:
**Score = Σ of the 18 printed cells** (54/54 snapshot rows) and the Bias bands
at ±3/±7.

### Rules R1–R9 (reverse-engineered; identities locked in `tests/test_top_setups_reference.py`)

- **R1** an FX pair's macro cell is `clamp(base − quote, −2, +2)` over the two
  currencies' value-level marks — 343/392 exact at mark level. The residual 49
  cells (mPMI/Cnsmr/PPI/PCE) are where the reference differences surprise
  *values* instead of the rounded marks, which is why `currency_marks.raw_mark`
  works at value level.
- **R2** a non-FX USD-quoted asset is `US mark × asset direction`: safe havens
  invert the whole US row (42/42), risk assets share growth and discount
  inflation (140/140).
- **R3/R4** US-only release rows print +0 on foreign indices and crosses; USD
  pairs answer them from the dollar leg (16/16 · 84/84 · 32/32 exact).
- **R5** Trend is one ±2/±1 verdict on the asset's own price — never the sum of
  two timeframe legs. Two intensity levels on the SMA3-vs-SMA14 distance
  (|spread| ≥ 0.5 % → ±2, weaker → ±1), and the dead zone cancels the *vote*,
  never the direction: a Neutral reading still grades weak ±1 from the raw
  spread's sign. The snapshot holds 46×±2 / 8×±1 with no zero at all.
- **R6** Seasonality is the sign of the current month's mean return, ±1 always
  (33×+1 / 21×−1 — never 0, never ±2). No sample → derived from the base−quote
  pair, still ±1.
- **R7** COT is the books' net-positioning differential in value space with a
  dead zone (mark-level identity 21/28; the 7 residuals are exactly the dead
  zone swallowing the rounded differential).
- **R8** Crowd is the contrarian retail vote, ±1/0 (23×−1, 22×0, 9×+1).
- **R9** Score = Σ cells; **1 Day Change** = session Score minus the previous
  session's, read from the persisted `reference_score` (unknown stays `null`).

### Decisions taken while implementing

1. **The seven currency-index rows (EURO … AU-DOLLAR) are synthetic to the Top
   Setups view** (`api/top_setup_universe.py`), not catalog records: the catalog
   stays at 66 instruments because `tests/test_api_contract.py` pins that count
   as a public API contract. Their price series is the currency's own base−quote
   pair (CA-DOLLAR reads USDCAD, mirrored for the quote leg) with the provenance
   printed in the cell note — the snapshot's 14 derived cells (7 trend + 7
   seasonality) follow that exact mirror. US-DOLLAR is the catalog's DXY under
   the reference's display name.
2. **The 4H trend leg became an explicit input of `_reference_marks`.** The
   function took every reading as a parameter except the 4H one, which it read
   from the live store — a hidden dependency that made "hermetic" print tests
   drift whenever the cached 4H bars changed vote. `get_scorecard` already
   attached `technical["four_hour"]`; the function now honors the caller's
   reading first and falls back to the store only when absent. The print tests
   pass the print's own 4H reading (identical assertions).
3. **Trend intensity is graded on `spread_pct`, not `normalized_value`** — the
   latter carries the discrete verdict sign (±1/0) and made the ±1 tier
   unreachable (the table printed only ±2 and 0).
4. **A labeled +0 remains the last resort** (a flat series with no sign
   anywhere, an unmapped CFTC book, no sentiment source): the plan's "never 0"
   for Trend/Seasonality is met by derivation chains that resolve on real data,
   and an invented direction would be worse than a labeled zero (plan §7.4).

### Residuals (reported, never presumed)

- The surprise normalization bands are *calibrated* against the snapshot, not
  copied (EdgeFinder's normalization is proprietary). Per-column accuracy is
  measured by `scripts/tools/top_setups_diff.py` and pinned at its measured
  values in the golden test.
- The ranking tie-break is symbol ascending; the reference's own key is not
  recoverable from a single snapshot (it is not alphabetical).

## Top Setups Indicator & Trade Ideas pages (decided 21/10/2026)

The Indicator page reads persisted score snapshots and never an interpolated
series; regime flips are published as crossings of the ±4 thresholds derived
from those same snapshots. The Trade Ideas page layers deterministic ATR/SMA
research levels on the stored daily bars.

### The plan route is `/api/assets/{symbol}/setup-plan`, not `trade-plan`

The no-execution guard (`tests/test_api_contract.py`) scans every route path
for the words "command", "order", "trade" and "execute". The first draft of the
plan route was `/api/assets/{symbol}/trade-plan`, which tripped that guard
because "trade" appears in the path — even though the endpoint is GET-only and
labels its own output as research levels that are "not an order".

The route was renamed rather than the guard weakened. The guard is a blunt
substring scan by design, and the earlier `/api/ideas` route (09/09/2026) was
named for exactly this reason. Relaxing a safety rail to accommodate one new
read-only page would trade a durable invariant for a naming preference, and the
scan cannot tell a research path from an execution path by intent — only by
name. Python identifiers (`trade_plan_service`, `get_trade_plan`) are
unaffected: the guard reads route paths, not symbols.

## AI commentary for the Others pages (decided 22/10/2026)

Two pages in `pages/others` are generative rather than measured: **AI News Feed**
(asset headlines + a “Test Score”) and **Geopolitical Risk Tracker** (a Geo Risk
Score nobody publishes a formula for). The clone keeps the captured run as the
page and adds a live generation, because a generative page without a model would
be a screenshot.

**Provider:** DeepSeek V4.1 through Vyce AI's OpenAI-compatible endpoint
(`deepseek-v4.1`, `https://vyceai.com/v1`). Configuration is environment only —
`VYCEAI_API_KEY`, optional `VYCEAI_BASE_URL` / `VYCEAI_MODEL` — and no key is
written to the repository, a fixture or a payload. `provider_info()` exposes the
model and whether a key is configured, never the key.

**The capture is the truth.** Generated text is labeled `ai_generated`, carries
its model and timestamp, and is shown beside the printed table/series; it never
replaces a printed value or a measured field. The AI risk score is not merged
into the 28 decoded points.

**Validated, not trusted.** The reply must be a JSON object (fenced or not); each
market item must name an instrument from the input list, be 20–60 words and carry
a score in 1–15, or it is dropped. A risk score outside 0–100 fails the call. A
reply with no surviving item is an error, not an empty table.

**Memoized, and opt-in.** A run is stored in `data/store/ai_news/<kind>.json`
(git-ignored) and reused until an explicit refresh, so a page load never triggers
a paid call. With no key the generation endpoints answer 503 `not_configured`
and the pages keep the capture.

**Two operational details.** The provider's edge rejects Python's default user
agent (HTTP 403, body `error code: 1010`), so the request sends an explicit one
and maps that 403 to a clear error instead of blaming the key. And the AI is not
used on the other three Others pages: the heatmap, the calendar and the updates
log have measurable sources, and a model would only add noise there.

**Measured live on 22/10/2026** (DeepSeek V4.1, key in the shell only): the risk
read returned 72/100 `high` with a rationale and three factors; the news read
returned **12 of 12** instruments in ~30 s. The 12-row answer was not always
complete on the first try, so a short reply now triggers **one** follow-up call
for the missing instruments only — never a silently short table.

## Overlays are read at capture time (decided 22/10/2026)

A reference capture is a snapshot of a moment. Comparing its printed numbers
with "the latest stored session" made the comparison move on its own: when the
refresh worker appended 2026-10-21, the Market Heatmap went from 1 to 7 matches
and the technical scanners' 20-day window from 18 to 22 — with no code change.
The measured counts were therefore not a property of the replica at all.

**Decision:** every live reading is taken as of the capture. `daily_sample`
accepts `before` and keeps sessions that closed strictly before that date;
heatmap cards, technical-scanner overlays and the updates-log observations
(bar, release, crowd, PCR, COT, AI run, provider cache) all pass the capture
stamp. Two consequences are intended:

* the number a page reports cannot change because data arrived later, so the
  locked parity counts are reproducible;
* the AI News movers are **not** pinned — they are the input of a fresh run and
  must be today's moves. The updates-log AI row *is* pinned: a run generated
  after the capture is not presented as what the page showed.

The re-measurement with the capture session improved the agreement (technical
scanners 74/115 cells, volatility r = 0.808, heatmap median |Δ| 0.19 p.p.), which
is the expected direction: the printed "today" change belongs to the session that
closed before the capture, not to the next one.

## One daily series, one record (decided 22/10/2026)

A price is not a page's private property: the Indicator, Trade Ideas, Technical
Scanners, Seasonality, the heatmaps and the scenario matrix all talk about the
same session's close for the same instrument. Two copies of the daily series
made them disagree — on 22/10 the Indicator printed XAUUSD **4090.05** while
the Scenario Backtests series ended at **4120.87**, and AAPL differed by a
session for the same reason.

**Rule:** `data/store/daily_bars` is the single canonical series. The scenario
deep store is now an **archive of the sessions that predate the central store's
first bar** (`_archive_only` on write, central wins on every overlapping date
when reading). Reading never returns a date twice, and `deep_series` labels the
window (`daily store` or `deep archive + daily store`).

**Presentation:** Indicator and Trade Ideas round the same close to the same
display precision, so the two payloads cannot publish two "latest close"
values for one instrument.

**Scenario window:** the Scenario Backtests export carries no capture stamp.
The fixture now records `as_of=2026-10-19` (the last deep-store session on which
the printed occurrence counts reproduce) and the service measures on that
window. Without it, appending one session silently changed `VIX Drops 10%` from
248 to 250 occurrences — the matrix moved instead of being measured.

**Reference siblings disagree.** The 22/10 captures of Top Setups, Compact and
Macro Only share one data stamp (06:18:52), yet the Compact differs from the
wide table in five cells and fails `Score = Σ groups` on JP-YEN; Macro Only
differs in two. The captures are kept verbatim; the clone's three pages derive
from a single `/api/top-setups` payload by construction, so they cannot inherit
the reference's own inconsistency. The five + two cells are registered in D-41.

## One number, every page (decided 22/10/2026)

Recreating the pages page-by-page produced sibling readers of the same datum:
two implementations of a monthly return, two COT readers, two "last close"
sources and two score models. Each page looked right alone; the divergence only
appeared when two pages showed the same asset. The rule is the same one already
applied to price: **a datum has one implementation, one store and one label, and
every page reads it**.

* **Monthly seasonality.** `data.history.monthly_returns` is the only month
  arithmetic; `monthly_seasonality` (card) and `monthly_from_sample` (scanner)
  both apply the same ten-completed-year frame. Before this the card averaged
  *daily* returns while the page averaged month-ends, so no month agreed. The
  card's fixture sample now spans the frame (the old 61-bar demo had no
  completed year at all and printed twelve empty months). The scorecard's
  seasonality mark keeps its **within-month** basis, declared in the helper:
  two measured questions, one implementation.
* **COT.** The setups card and the COT pages read the same stored CFTC print
  (`report_date`/`date`, long/short contracts, net, open interest). The card's
  one-hour cache and the board's history are two views, not two datasets.
* **Score on the Indicator.** A snapshot stores the composite
  `edgefinder-v0` score and the Top Setups `reference_score`. The chart now
  plots the reference score when present — the number the table prints — and
  falls back to the composite only for older snapshots, with `score_source`
  naming which one each point is. Flip markers are computed from the displayed
  series, so they cannot disagree with the line.
* **Last session.** The Data Updates Log reads `load_daily_bars`, the canonical
  store, instead of the provider's last-good payload; a cache can lag a store
  write, and then the log and the chart disagree about the last session.
* **Persistence.** Daily bars are one file per symbol keyed by date (idempotent
  merge), score snapshots are append-only and once per day/score, and the
  Top Setups table persists one payload from which all three tables derive.
  There is no second copy of a datum for a page to drift from.

`tests/test_page_data_centrality.py` locks each pair at the reader level; the
suite clears the services' provider caches between tests so a memoized payload
cannot answer a test that seeded a different store.

## Questions for the dashboard owner

1. Can you provide an authorized PDF or screenshots of every page with `USOIL` selected?
2. Can you provide the list of visible controls and page names?
3. Are the report’s data connectors and formulas available for reuse, or should we build an independent model?
4. Does `USOIL` refer to a CFD, spot index, or a specific futures contract?
5. Which components are essential for parity versus optional reference context?
6. Is historical export authorized, and for which fields?
