# Macro Scanners — as 5 páginas, do snapshot ao teste

> **Evidência, não status.** O estado consolidado está em
> [`PARITY_REGISTER.md`](PARITY_REGISTER.md) (REF-16…REF-20, divergências
> D-17…D-22). Este documento explica *como* cada número foi decodificado e
> *onde* o clone deixa de coincidir com a captura.

Pasta de origem: `pages/Macro Scanners` (5 exports, 5 páginas, capturados em
21/10/2026 entre 19:08 e 19:10).

| página | snapshot | o que publica |
|---|---|---|
| Eco Surprise Index | 19:08:58 | 11 gauges + AVG, ranking de 11 linhas, histórico diário de 28 sessões |
| Eco Strength Index | 19:09:28 | 8 scores 0–100, tabela 0–25 por indicador, 20 linhas fundamentais, 139 pontos long-term, histórico de 317 datas |
| Real Yield History | 19:09:57 | 49 meses de juro, CPI YoY e real yield, eixo esquerdo 0–8 / direito −4–3 |
| Stock Surprise Meter | 19:10:17 | 8 gauges de mercados + AVG |
| Carry Trade Scanner | 19:10:51 | 20 pares com taxa base/cotação, divergência e direção |

## 1. Como os snapshots foram decodificados

Os cinco arquivos são dumps do DOM do Looker: tabelas são grades de `div`
posicionadas com `span.cell-value` por célula, e os gráficos são SVGs inline com
coordenadas absolutas. `scripts/extract_macro_scanner_reference.py` decodifica:

| fixture | conteúdo |
|---|---|
| `eco_strength.json` | 8 níveis, 8×4 scores, 8 totais, 20 linhas fundamentais (de 32), 139 pontos long-term, 317 pontos de histórico por moeda (CHF 293), geometria do gráfico |
| `eco_surprise.json` | 11 gauges, AVG, ranking de 11 linhas, 28 datas × 8 moedas, eixo 0–120 %, geometria |
| `stock_surprise.json` | 8 gauges + AVG, textos *About* e *Average*, canvas 234×234 |
| `real_yield.json` | 49 linhas mensais, legenda, eixos, `bar_count` 48, geometria do plot |
| `carry_trade.json` | 20 linhas, texto *Carry Trade Explained*, nota de broker |

O extrator aborta se a página não tiver linhas suficientes (`eco strength: only
N table rows decoded`), em vez de gerar uma fixture vazia.

## 2. Dados: de onde vêm e o que foi provado

### Eco Strength — a fórmula foi reproduzida, os níveis não são os mesmos

O score é **min-max entre as oito moedas, 0…25 por indicador**, somado:

- GDP e taxa de juros: maior é mais forte;
- desemprego e CPI: menor é mais forte;
- Total = soma dos quatro (0…100); Bias ≥60 Bullish, ≤30 Bearish, senão Neutral.

Alimentada com os níveis da captura, a regra reproduz **as 8 linhas × 4
componentes, os 8 totais e os 8 Bias sem uma diferença** — é o que
`test_the_reference_levels_reproduce_the_relative_strength_table` trava.

O que **não** coincide é o nível vivo: o release store estava uma revisão atrás
na data da captura em quatro moedas, e o total acompanha:

| moeda | captura | store (21/10) | total ref → clone |
|---|---|---|---|
| CHF | desemprego 3,0 % | 3,1 % | 68 → 67 |
| GBP | desemprego 4,7 % / CPI 3,5 % | 4,9 % / 3,1 % | 40 → 42 |
| AUD | CPI 4,0 % | 3,9 % | 40 → 41 |
| CAD | GDP 0,8 % / CPI 3,1 % | 0,2 % / 3,0 % | 28 → 21 |

As outras quatro (USD, JPY, EUR, NZD) batem célula a célula. Essa diferença é
**D-17**, não um bug de derivação. A reconciliação é explícita no payload:
`reference_total`, `reference_levels` e `level_divergences` por linha, mais um
bloco `reconciliation` com as moedas afetadas e a base do CAD (o store só tem
GDP **MoM**; a referência imprime **QoQ**). A página mostra as colunas
*Snapshot* e *Δ snap* e um parágrafo com cada insumo divergente — o valor vivo
nunca é sobrescrito pelo da captura.

A tabela **long-term** de 139 pontos é uma captura: seus scores não são função
monotônica dos níveis publicados (CHF GDP 1,90 % pontua 46, USD 2,20 % pontua
44). O clone a exibe com `source='reference'` e um `long_term_note`; não a
recalcula.

O histórico sai da captura (2.512 pontos; CHF tem 293, as outras 317) e recebe
**um ponto vivo por moeda** quando a data é posterior à última capturada.

### Eco Surprise — a fração é a regra, a cobertura é a diferença

Cada gauge é a **fração de releases do país, na janela, cujo actual superou o
forecast**. A captura imprime frações exatas: USD 46,15 % = 6/13, GBP 85,71 % =
6/7, EUR 75 % = 6/8. O clone usa a mesma conta e exclui apenas
`Weekly Jobless Claims` (duplicata semanal); com isso o USD lê **6/12**, não
6/13 — o store não vê um dos 13 prints (D-18).

Sete gauges têm leitura viva; quatro (NZD, ZAR, GER, CHY) não têm releases
regionais no store e são servidos da captura, com `source='reference'` e o
carimbo do snapshot. O AVG é a média dos oito majors (47 % no clone, 63 % na
captura, porque seis dos oito gauges mudaram).

O ranking tem **11 linhas como o original**: todas as moedas exceto GER, mais
TRY (que tem rank e não tem gauge). O histórico é diário, 28 datas × 8 séries
(224 pontos), com cauda viva quando há leitura.

### Stock Surprise — captura rotulada, não proxy

O gauge da referência pondera cada release pelo impacto **em ações** (um CPI
acima do esperado não é automaticamente altista para bolsa). Esse peso não é
publicado e o store não o carrega. Substituí-lo pela fração do Eco Surprise
seria inventar semântica; o clone serve os 8 gauges e o AVG 49 da captura, com
`status=fixture` e `source='reference'` (D-19).

### Real Yield History — 47 dos 49 pontos exatos

A página mensal é `taxa de juros − CPI YoY`. O ponto que exigiu medição foi
**qual mês rotula o CPI**: a referência plota o print no **mês de publicação**
(Dez '24 é o 2,7 % divulgado em 11/12/2024; Abr '26 é o 3,3 % divulgado em
10/04/2026), não no mês de referência do índice. A implementação anterior usava
`reference_period` e deslocava a série inteira um mês; o teste novo trava a
regra contra a fixture.

Com a chave de publicação:

- **46 dos 49** CPIs batem exatamente; os dois primeiros rótulos da referência
  (Out/Nov '22) estão um mês adiantados em relação ao print que mostram
  (Out '22 = 7,7 %, que é o print divulgado em 10/11; o clone usa 8,2 %, o print
  divulgado em 13/10) — **D-20**;
- Nov '25 não teve print (o relatório de outubro foi pulado) e mostra o 3,0 % de
  Out '25, marcado `cpi_carried_forward`;
- as 49 taxas de juros batem quando a referência tem taxa, e **47 meses** têm as
  duas pernas (Out '22 e Out '26 ficam sem barra).

O teste `test_the_cpi_is_keyed_by_release_month_and_matches_47_of_49_points`
compara ponto a ponto; `test_a_month_without_a_cpi_release_carries_the_previous_print`
trava o carry do Nov '25.

### Carry Trade — 18 pares vivos, 2 taxas capturadas

Divergência = `|taxa base − taxa cotação|`; direção **Buy** quando a base paga
mais, **Sell** quando a cotação paga mais. As 8 moedas do G10 vêm do release
store e reproduzem **18 dos 20 pares** célula a célula, incluindo a ordem da
referência. TRY (37 %) e ZAR (7,25 %) não têm série aprovada no store: as duas
taxas são as da captura e cada linha carrega `rate_source='reference'` (D-21).

## 3. Geometria transcrita

| página | geometria |
|---|---|
| Eco Strength | gráfico 1231×589, plot 52…1179 × 50…524, eixo 0…100 de 20 em 20, 8 séries nas cores da referência |
| Eco Surprise | gauge 202×202 (anel externo 77, interno 57,75; 0 à esquerda, 1 à direita) e degraus 1403×405, eixo 0…120 % de 20 em 20 |
| Stock Surprise | mesmo gauge em 234×234, 8 mercados + AVG |
| Real Yield | combo 1422×777, plot 50…1355 × 50…700, eixo esquerdo 0…8 (1), direito −4…3 (1), barras `#ffb300`, linhas `#1976d2` / `#b71c1c` |
| Carry | tabela de 5 colunas na ordem da referência, 20 linhas, sem gráfico |

O clone **não** reproduz a moldura do Looker (barra do Data Studio, `Reset`,
`Share`, seletores de filtro, “Data Last Updated”, “Privacy Policy”). Em vez
disso, cada página tem cabeçalho, chips de cobertura e uma nota de método — uma
adição deliberada, registrada em **D-22**.

## 4. Implementação

Novos:

- `api/macro_scanners_service.py` — as cinco leituras e as derivações acima.
- `src/MacroScanners.jsx` — as cinco páginas (SVG/HTML com a geometria da seção 3).
- `scripts/extract_macro_scanner_reference.py` — decodifica os cinco exports.
- `fixtures/macro_scanner_reference/*.json` — a referência congelada.
- `tests/test_macro_scanners_parity.py` — 24 testes (fórmula, séries, reconciliação, contratos HTTP).
- `tests/test_macro_scanners_render.py` + `scripts/render_macro_scanners.mjs` — renderiza as cinco páginas via SSR (Vite) e trava gauges, linhas e textos no markup.

Alterados:

- `api/main.py` — as cinco rotas; `api/schemas.py` — os envelopes de resposta.
- `src/main.jsx`, `src/components/utils.js`, `src/components/Sidebar.jsx` — rotas
  `eco-strength`, `eco-surprise`, `stock-surprise`, `real-yield`, `carry` no menu
  **Macro Scanners**.
- `src/styles.css` — grade de gauges, cartões, tabelas e cores da família.
- `src/main.jsx` — as cinco rotas saem do bloco genérico `ReportDataPage`, que
  acrescentava um painel “No source data returned” abaixo da página dedicada.

### API

| rota | página |
|---|---|
| `GET /api/macro-scanners/eco-strength?as_of=YYYY-MM-DD` | Eco Strength Index |
| `GET /api/macro-scanners/eco-surprise?as_of=…&window_days=30` | Eco Surprise Index |
| `GET /api/macro-scanners/stock-surprise` | Stock Surprise Meter |
| `GET /api/macro-scanners/real-yield?as_of=…&months=49` | Real Yield History |
| `GET /api/macro-scanners/carry?as_of=…` | Carry Trade Scanner |

`as_of` inválido devolve **400**; a data também congela leituras para o teste.

## 5. Limitações conhecidas (explícitas)

- **Eco Strength**: níveis vivos podem estar uma revisão à frente/atrás da
  captura (D-17); o total muda com isso. A página reconcilia os dois valores
  (Snapshot/Δ + insumos divergentes), mas não corrige a fonte: o print de CAD
  CPI de 19/10 ainda não está no store e o GDP canadense é MoM. A tabela
  long-term não é recalculável.
- **Eco Surprise**: denominadores dependem da cobertura do store (D-18); quatro
  gauges regionais são captura. O AVG vivo não é o 63 % da captura.
- **Stock Surprise**: 100 % captura; não há feed com o peso por ação (D-19).
- **Real Yield**: os dois primeiros rótulos da referência estão um mês
  adiantados (D-20); o clone não copia o deslocamento. Nov '25 é carry-forward.
- **Carry**: TRY/ZAR são captura (D-21); a página adiciona um painel de taxas de
  política que o original não tem (D-22).

## 6. Verificação

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_macro_scanner_reference.py   # regenera as fixtures
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONIOENCODING=utf-8 py -m pytest tests/test_macro_scanners_parity.py tests/test_macro_scanners_render.py -q
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONIOENCODING=utf-8 py -m pytest -q  # suíte completa
PYTHONIOENCODING=utf-8 py scripts/check_parity_register.py
npx vite build
```

Os 24 testes cobrem: 8×4 componentes + totais/Bias, a banda 60/30, as 20 linhas
fundamentais, o real yield da tabela, os 317 pontos de histórico + cauda viva,
a fração 6/12 do USD, o fallback NZD, o AVG dos oito majors, as 28 datas, os 8
gauges de ações, os 49 meses (CPI, taxa e carry-forward), os 20 pares, a
reconciliação das 4 moedas e os cinco contratos HTTP. O teste de renderização
confere 12 gauges no Eco Surprise, 9 no Stock Surprise, 4 tabelas no Eco
Strength, 54 linhas no Real Yield e 32 no Carry.
