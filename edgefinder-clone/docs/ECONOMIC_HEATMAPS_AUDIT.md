# Economic Heatmaps — auditoria e recriação das 9 páginas (21/10/2026)

> **Evidência, não status.** O estado consolidado está em
> [`PARITY_REGISTER.md`](PARITY_REGISTER.md): REF-21…REF-29, `P1` em Dados e
> `P2` em Layout/Método, com as divergências **D-23** (modelo, resolvida),
> **D-24** (gauges/escores) e **D-25** (vintage do store). A matriz FRED de
> CA/NZ/CH continua 404 (D-16).

Pasta de origem: `pages/Economic Heatmaps` (9 exports, capturados em 21/10/2026
entre 19:20 e 19:24). Cada arquivo é um dump do Looker; a tabela de releases é
uma grade de `div.row` com `span.cell-value`, e as tabelas de score ligam o
símbolo a partir de um `<a>`. O relógio de dados do dashboard é 19:18:31 em
todos; o horário de cada captura vem do nome do arquivo (`captured_at`).

## 1. O que a referência publica

| bloco | conteúdo |
|---|---|
| Tabela de releases | rank, indicador, peso, data, **surprise** (= actual − forecast), actual, forecast, previous |
| Impactos | por rank, impacto na moeda (`USD`/`EUR`/`GBP`/`JPY`/`CAD`/`AUD`/`NZD`/`CHF`/`CNH`) e em **Stocks** (Bullish / Neutral / Bearish) |
| Gauges | Eco Surprise da moeda + Stock Surprise do mercado |
| Scores (EUA) | 4 ativos (SILVER, GOLD, USOIL, SPX500) e 4 pares (GBPUSD, EURUSD, USDJPY, USDCHF) |

Cada região imprime apenas os indicadores que possui — não são 13 linhas
uniformes:

| região | indicadores | impacts | gauges | scores |
|---|---:|---:|---|---:|
| US | 13 | 12 | USD 46,15 % · US Stocks 38,46 % | 8 |
| EU | 7 (ranks 1–6, 9) | 6 | EUR 75 % · 50 % | — |
| UK | 7 | 6 | GBP 85,71 % · 57,14 % | — |
| JP | 6 | 7 (2 sem linha) | JPY 33,33 % · 33,33 % | — |
| CA | 8 | 7 | CAD 66,67 % · 66,67 % | — |
| AU | 6 | 5 | AUD 66,67 % · 66,67 % | — |
| NZ | 5 | 6 (2 sem linha) | NZD 57,14 % · 28,57 % | — |
| CH | 6 | 6 (1 sem linha) | CHF 75 % · 50 % | — |
| CN | 6 | 6 (1 sem linha) | CHY 83,33 % · 83,33 % | — |

A coluna **surprise** é `actual − forecast` célula a célula (GDP dos EUA
2,2 − 1,5 = 0,7; CPI 3,7 − 3,6 = 0,1; NFP 29 − 89 = −60). O teste
`test_the_surprise_column_is_actual_minus_forecast` reprova qualquer outra
leitura. O rank 13 do CA (`Employment Change`) está **vazio** no print: peso 257,
data 06/02/26, sem actual/forecast/previous — é assim que a página o mostra.

## 2. O que o clone entrega hoje

`?page=*-heatmap` serve **`GET /api/economic-heatmap/{region}/releases`**:
a tabela de releases com os valores impressos, os impactos, os gauges e os
scores, mais a leitura do release store ao lado de cada linha.

```bash
curl -s "http://127.0.0.1:8000/api/economic-heatmap/US/releases?as_of=2026-10-21"
```

### 2.1 Tabela

As 9 tabelas reproduzem o print (rank, indicador, peso, data, surprise, actual,
forecast, previous) e o teste compara célula a célula. O clone **não** copia os
pesos de impacto por ativo: ele recalcula a direção a partir do surprise.

### 2.2 Impactos — regra decodificada

| classe | positivo | negativo | zero |
|---|---|---|---|
| atividade (GDP, PMIs, retail, payrolls, JOLTS, employment) | Bullish moeda + ações | Bearish ambos | Neutral |
| inflação (CPI, PPI, PCE) | Bullish moeda · Bearish ações | Bearish moeda · Bullish ações | Neutral |
| desemprego, claims | Bearish ambos | Bullish ambos | Neutral |

Resultado medido: **55/55** pares com linha impressa. Seis pares não têm linha
(rank 4 em CH e CN; 4 e 6 em NZ; 4 e 7 em JP) e ficam como captura,
`verified=false`.

### 2.3 Gauges e scores — captura declarada

Os gauges são um índice ponderado que a página não publica. Comparação com a
razão `actual > forecast` da própria tabela:

| região | gauge eco | tabela | gauge stocks | tabela |
|---|---:|---:|---:|---:|
| US | 46,15 % | **6/13 = 46,15** | 38,46 % | 46,15 |
| EU | 75 % | 3/7 = 42,86 | 50 % | 42,86 |
| UK | 85,71 % | 5/7 = 71,43 | 57,14 % | 71,43 |
| JP | 33,33 % | **2/6 = 33,33** | 33,33 % | **2/6 = 33,33** |
| CA | 66,67 % | 1/8 = 12,5 | 66,67 % | 12,5 |
| AU | 66,67 % | **4/6 = 66,67** | 66,67 % | **4/6 = 66,67** |
| NZ | 57,14 % | 3/5 = 60 | 28,57 % | 60 |
| CH | 75 % | 1/6 = 16,67 | 50 % | 16,67 |
| CN | 83,33 % | 3/6 = 50 | 83,33 % | 50 |

**5 de 18** valores coincidem. Por isso o gauge mostra o valor da captura e o
payload carrega `table_beats` / `table_rows` / `table_value` / `matches_table`.
Os 8 scores dos EUA são captura pela mesma razão: o peso de cada release no
score de um ativo não é publicado.

## 3. Store × captura (medido em 21/10/2026)

`/releases` devolve, por linha, `status`, `vintage_days`, `live` e
`divergences`; o valor impresso **nunca** é substituído.

| região | linhas | no store | match | revisões | vintage | sem série |
|---|---:|---:|---:|---:|---:|---:|
| US | 13 | 12 | 8 | 4 | 0 | 1 (`Wage Growth YoY`) |
| EU | 7 | 7 | 6 | 1 | 0 | 0 |
| UK | 7 | 7 | 3 | 1 | **3** | 0 |
| JP | 6 | 6 | 4 | 2 | 0 | 0 |
| CA | 8 | 7 | 2 | 3 | **1** | 1 (`Services PMIs`) |
| AU | 6 | 6 | 3 | 2 | **1** | 0 |
| NZ | 5 | 5 | 3 | 2 | 0 | 0 |
| CH | 6 | 5 | 4 | 1 | 0 | 1 (`Services PMIs`) |
| CN | 6 | 6 | 3 | 1 | **2** | 0 |

**Vintage (o store para antes do print):** UK CPI 3,5 % (21/10) vs 3,1 %
(16/09); UK PPI 4,6 % vs 3,7 %; UK desemprego 4,7 % vs 4,9 %; CA CPI 3,1 %
(19/10) vs 3,0 % (14/09); AU CPI 4,0 % (30/09) vs 3,9 % (29/07); CN GDP (QoQ
1,2 % de 19/10 vs YoY 4,3 % de 15/07) e desemprego 5,2 % vs 5,3 %.

**Revisões (mesmo print, `previous`/forecast atualizados):** US Retail
`previous` 1,2 → 1,3; NFP 162 → 133; ADP 38 → 36; claims forecast 200 → 199.
JP Mfg `previous` 54,1 → 54,9; JP Services 51,6 → 52,5; EU Services 53 → 51,6;
CA GDP/CPI/PPI; CH desemprego 3,0 → 3,1; NZ Mfg/Services.

**Sem série mapeada:** `Wage Growth YoY` (US), `Services PMIs` (CA, CH). O rank
13 do CA é vazio no print, e o store tem `CA Employment Change` de 09/10
(−68,3 k) — o status é `empty`, com o valor do store visível na coluna Store.

## 4. Artefatos e verificação

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_economic_heatmap_reference.py
PYTHONIOENCODING=utf-8 py scripts/snapshot_heatmap_store_overlay.py --as-of 2026-10-21
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONIOENCODING=utf-8 py -m pytest \
  tests/test_economic_heatmaps_parity.py tests/test_economic_heatmaps_render.py \
  tests/test_economic_heatmaps_store_overlay.py -q
node scripts/render_economic_heatmaps.mjs <payload-dir>
PYTHONIOENCODING=utf-8 py scripts/check_parity_register.py
```

- `fixtures/economic_heatmap_reference/*.json` — indicadores, impacts, gauges,
  scores, `raw_rows`, `snapshot` (relógio de dados) e `captured_at`;
- `api/economic_heatmap_service.py` — modelo, regra de impacto, overlay do store;
- `GET /api/economic-heatmap/{region}/releases` — contrato em `api/schemas.py`;
- `src/components/EconomicHeatmap.jsx` + CSS — a página recriada;
- `tests/test_economic_heatmaps_parity.py` — 12 testes (tabela, surprise,
  impactos 55/61, polaridade, gauges 5/18, scores, três status do overlay,
  invariantes, endpoint, matriz 404);
- `tests/test_economic_heatmaps_render.py` — 4 testes SSR (13/7/6/8 linhas,
  2 gauges, colunas e reconciliação no DOM);
- `fixtures/economic_heatmap_reference/store_overlay.json` — leituras e
  contagens medidas em 21/10 (61 chaves de store), geradas por
  `scripts/snapshot_heatmap_store_overlay.py`;
- `tests/test_economic_heatmaps_store_overlay.py` — 3 testes que **congelam**
  as contagens por região: **36 match · 17 revised · 7 vintage · 3 unmapped ·
  1 empty** em 64 linhas, mais os ranks exatos de cada status. O teste reexecuta
  as leituras gravadas, então uma mudança de regra falha sem depender do store
  vivo.

A matriz FRED antiga continua em `GET /api/economic-heatmap/{region}` e aparece
recolhida na página. Para CA/NZ/CH ela devolve **404** com a lista de IDs e o
link para `/releases` — antes, um `KeyError` virava `500` (D-16).
