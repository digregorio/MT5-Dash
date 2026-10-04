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

### Update-safety rules derived from the three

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

## Questions for the dashboard owner

1. Can you provide an authorized PDF or screenshots of every page with `USOIL` selected?
2. Can you provide the list of visible controls and page names?
3. Are the report’s data connectors and formulas available for reuse, or should we build an independent model?
4. Does `USOIL` refer to a CFD, spot index, or a specific futures contract?
5. Which components are essential for parity versus optional reference context?
6. Is historical export authorized, and for which fields?
