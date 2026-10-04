# Clonagem página a página (ordem do menu da matriz)

Ordem extraída do próprio menu do snapshot (`xap-nav-item-*-label`):

| # | página Matriz | estado | rota no app |
|---|---|---|---|
| 1 | Asset Scorecard | clonada | `?page=scorecard` |
| 2 | Forex Scorecard | clonada | `?page=forex` |
| 3 | **Top Setups** | **clonada** | `?page=top-setups` |
| 4 | COT Data — Latest COT Report | **clonada** | `?page=latest-cot` |
| 4.1 | COT Data History | **clonada** | `?page=cot-history` |
| 4.2 | COT Velocity | **clonada** | `?page=cot-velocity` |
| 4.3 | COT Trends | **clonada** | `?page=cot-trends` |
| 5 | Crowd Sentiment | pendente | — |
| 6 | Macro Scanners | pendente | — |
| 7+ | Economic Heatmaps, Data, Spreads, Seasonality, Backtests, Technicals, News, Geopolitical, Market Heatmap, Calendar, Updates, Help | pendente | — |

Cada arquivo em `pages/` é um snapshot Looker autocontido. A geometria é extraída
com `_mx.py` / `_fxs.py` (para `_mxs/*.json`) e o HTML bruto é a fonte de verdade
para larguras, cores e conteúdo.

---

## Top Setups (`src/TopSetups.jsx` + `/api/top-setups`)

### Geometria (do snapshot)

- Área do relatório: **x 64…1583 / y 88…833**; canvas recortado **1519×785** e
  escalado ao viewport (a faixa de 40px no fim é legenda nossa).
- Grade de **21 colunas fixas**, larguras tiradas uma a uma dos `headerCell` da
  matriz (soma exata = 1519px): Symbol 101.75, Bias 94.49, Score 74.66,
  Trend 52.97, Seasonality 80.14, COT 65.95, Crowd Sentiment 92.44,
  GDP 61.94, mPMI 67.54, sPMI 66.67, Retail Sales 63.32, Cnsmr Conf 66.09,
  CPI YoY 64.64, PPI YoY 64.58, PCE YoY 63.13, Interest Rates 78.44,
  NFP 57.57, Unemploy. Rate 90.40, Unemploy. Claims 88.92, ADP 55.60, JOLTS 67.76.
- Faixa de grupos em y 156 com os **seis spans** da matriz — verificados no DOM:
  `Output[0..271] Technical[271..404] Sentiment[404..562]
  Economic Growth & Consumer Strength[562..888] Inflation[888..1159] Jobs Market[1159..1519]`.
- As linhas ficam num painel de **647px com rolagem interna**, como o
  `pancake{height:647px;overflow:auto}` da matriz.

### Cores (medidas nas células da matriz)

- Marca de fator: **azul `#3f48cc`** (positivo), **cinza `#4b4952`** (zero),
  **vermelho `#ef6261`** (negativo); sem dado = "No data" apagado, sem fundo.
- Bloco Symbol / Bias / Score: a mesma rampa azul→cinza→vermelho, tingida pelo
  tamanho do score. Fórmula ajustada às cores reais (centro `rgb(75,73,82)`,
  extremos em |score| 10): `lerp(centro, azul|vermelho, min(|score|/10, 1))`.
  Confere exato: score 9 → `rgb(64,72,192)`, score 6 → `rgb(68,72,155)`,
  score −5 → `rgb(157,86,90)`.

### Dados (`GET /api/top-setups`)

Uma linha por instrumento do catálogo (39), ordenada por score decrescente.
Cada marca sai da **mesma leitura que o Asset Scorecard mostra** para o símbolo:

| coluna | fonte |
|---|---|
| Symbol / Bias / Score | `_score_split(_live_score_inputs(...))` — modelo edgefinder-v0, escala −12…+12 |
| Trend | `_technical_signal` — barras diárias, SMA(3) vs SMA(14) (regra do widget "4H / Daily Chart Trend") |
| Seasonality | `_seasonality_signal` — retorno do mês corrente nas barras guardadas |
| COT | `_cot_pack` — CFTC (split long/short do livro non-commercial) |
| Crowd Sentiment | `_crowd_sentiment` — FXSSI, viés contrário |
| GDP, mPMI, sPMI, Retail Sales, Cnsmr Conf, CPI, PPI, PCE, Interest Rates, NFP, Unemploy. Rate, Unemploy. Claims, ADP, JOLTS | linhas macro do scorecard (`sentiment` da própria linha) |

O endpoint monta a linha direto das primitivas de score em vez de compor o pack
inteiro por símbolo (o pack recomputava o bloco macro 39×).

### Limitações honestas (não inventadas)

1. **Colunas macro são globais.** O modelo avalia um bloco macro (séries dos EUA);
   não existe exposição por país por ativo. Consequência: as colunas macro leem
   **o mesmo em todas as linhas** e não são um score macro por ativo. O cabeçalho
   do grupo traz a nota no tooltip e o rodapé do canvas repete por escrito.
2. **Magnitude das marcas macro = sinal (±1 / 0).** O payload não carrega
   normalização de volatilidade por série, então nenhum ±2 é inventado — fica
   para a fase de dados.
3. **Cobertura de Trend/Seasonality** depende de barras guardadas. O mapeamento
   real do provider (`api/provider_registry.py`) tem 11 símbolos; o restante
   imprime "No data" com o motivo.
4. **`1D Δ`** existe na matriz apenas como widget de coluna congelada em
   `left=-80` (fora do recorte, é artefato do Looker) — não foi clonado.

### Cache

`enrichment_service.get_cot_history` ganhou TTL de 1 h chaveado por
`símbolo:contagem`. Sem ele, uma leitura cross-asset pagava 5 idas ao CFTC por
render. `/api/top-setups`: **~4,4 s frio → ~0,41 s quente**.

### Verificação

Auditoria de layout (`_audit.cjs`) em 1920×1080, 1600×900 e 1366×768:
`overflowX 0 · overflowY 0`, **0 widgets cortados, 0 textos transbordando,
0 sobreposições não-aninhadas, 0 erros de console**; 39 linhas × 21 colunas;
grupos e colunas nas posições exatas da matriz. Prints:
`prints/top-setups-{1920x1080,1600x900,1366x768}.png`.

Testes de contrato: `tests/test_top_setups.py` (5 casos — layout de colunas e
spans, célula↔tom consistente, ordenação por score, colunas macro nomeando a
linha de origem, contrato do endpoint). Suíte completa: **161 testes passando**.

---

## COT Data — as 4 páginas da matriz

As páginas COT da matriz não são páginas de símbolo: são **quatro visões de um
único dataset** (CFTC Commitments of Traders, Legacy Futures-Only). O conjunto de
instrumentos é o da matriz, que **não** é o catálogo de preços:

```
NZD NASDAQ SILVER DOW CAD EUR AUD PLATINUM USOil US10T Gold ZAR
SPX NATGAS COPPER CHF ETHEREUM GBP BTC USD NIKKEI RUSSELL JPY
```

23 contratos. `Gold` é o ouro COMEX (o mesmo mercado de `XAUUSD`), mas `USD` é o
índice do dólar da ICE, `US10T` é a nota de 10 anos do CBOT e `SPX` é o e-mini
S&P — contratos que não têm equivalente no catálogo de preços.

### Mapeamento verificado, não adivinhado

`providers/cot.py` → `REFERENCE_COT_INSTRUMENTS`. Cada código foi conferido
contra o relatório real: a semana de **2026-09-01** reproduz **exatamente** os
valores que a matriz imprime. Exemplos (matriz → CFTC):

| matriz | código | Long | Short | Open Interest |
|---|---|---|---|---|
| Gold | `088691` | 260,485 | 32,361 | 415K |
| DOW | `124603` | 26,546 | 9,218 | 86,927 |
| USD | `098662` | 28,240 | 11,215 | 50K |
| US10T | `043602` | 562,537 | 1,471,812 | 5,277K |
| JPY | `097741` | 117,169 | 209,396 | 412K |

O `DOW` (`124603`, "DJIA x $5 — CBOT") existe no relatório, mas não aparece nas
primeiras semanas por data; ele está no dataset e casa célula a célula.

### Colunas (idênticas às da matriz)

`Symbol · Long Contracts · Short Contracts · Δ Long Contracts · Δ Short
Contracts · Long % · Short % · Net % Change · Net Position · Open Interest ·
Δ Open Interest`

- `Long %` = long / (long + short) — a própria razão da matriz (Gold: 88.95%).
- `Net % Change` = (net − net anterior) / |net anterior| — é a chave de
  ordenação da tabela (desc).
- Δ são sempre contra a **semana anterior do mesmo contrato**; um contrato sem
  semana anterior fica com a célula vazia, nunca preenchido por um contrato
  vizinho.

### Cores (regra extraída das células da matriz)

| coluna | regra |
|---|---|
| Symbol, Net % Change | azul/vermelho pelo sinal, `alpha = min(1, |v| / 5)` |
| Long/Short Contracts, Long %/Short % | `0.04 + 0.96 · v / máximo da coluna` |
| Δ Long / Δ Short | `0.04 + 0.96 · (v − mín) / (máx − mín)` da coluna |
| Net Position | sólido pelo sinal |
| Open Interest | `v / 1.000.000` |
| Δ Open Interest | `\|v\| / 100.000` |

Conferido contra a matriz: Gold Long % 88.95 → alpha `1.000`; NZD Net % Change
8.26 → sólido; DOW Net % Change 2.50 → `0.498`. O texto vira branco (`#f9f9f9`)
a partir de alpha `0.55`, como na matriz.

### As outras três páginas

- **COT Velocity** — três painéis (weekly / monthly(4s) / quarterly(13s)), 23
  barras cada, cada painel ordenado pela própria variação.
- **COT Trends** — "Long % over time", uma linha por contrato; a seleção padrão
  é a do filtro da matriz: `Gold, USD, NASDAQ, EUR, SPX, JPY, GBP`; os 23
  contratos ficam clicáveis na legenda.
- **COT Data History** — série semanal de um contrato (long, short, long %,
  open interest), com o seletor e os cartões-resumo.

### API

| rota | página |
|---|---|
| `GET /api/cot-board` | Latest COT Report |
| `GET /api/cot-board/velocity` | COT Velocity |
| `GET /api/cot-board/trends?symbols=Gold,JPY&weeks=13` | COT Trends |
| `GET /api/cot-board/history?symbol=Gold&weeks=104` | COT Data History |

Um único request ao CFTC traz o board inteiro (`fetch_series`, `in (...)`), com
TTL de 1 h. Frio ~1,4 s; quente ~7 ms.

### Verificação (`_cotcheck.cjs`)

`_audit.cjs` só enxerga o canvas do Asset Scorecard, então as páginas COT têm um
verificador próprio, em nível de DOM. Em 1920×1080 e 1366×768, nas quatro
páginas: **linhas 23/23 · células 11/11 · 0 células cortadas · 0 textos
transbordando · 0 overflow horizontal · 0 erros de console**.

Dois defeitos reais que só a medição pegou e que ficaram corrigidos:

1. o tom `sign-pct5` (a escala ±5% do Symbol e do Net % Change) não tinha caso no
   mapa de cores do componente e a coluna saía **transparente** (`alpha 0`);
2. a tabela encolhia as colunas abaixo de 134px em 1366px de viewport e a célula
   `ETHEREUM` era **cortada** — agora a tabela tem `min-width` de 1483px (11 ×
   134.818, a largura real da matriz) e rola dentro do próprio wrapper, como o
   `horizontalScrolling` da matriz.

Testes de contrato: `tests/test_cot_board.py` (17 casos).

### Disponibilidade de ativos

`symbol_selector` do Asset Scorecard listava **5** símbolos (o atual + 4 vizinhos
da mesma classe), o que deixava 34 dos 39 ativos inalcançáveis pela página. Agora
ele oferece o catálogo inteiro.

### CPI/PPI/Surprise — o que falta e por quê

Este é o ponto **ainda em aberto**. A regra correta é a que você descreveu:
`Surprise = Actual − Forecast` **do mesmo release**, e é passado, não futuro.
O único source gratuito de consenso é o feed semanal do ForexFactory
(`ff_calendar_thisweek.json`), já integrado em `providers/calendar.py`, e ele
**funciona**: a janela atual tem 103 eventos com `forecast` e `previous`.

O problema é a **janela**: o feed serve só a semana corrente
(`ff_calendar_lastweek.json` e `_nextweek.json` devolvem HTTP 404). O CPI de
agosto, publicado por volta de 10/09, já não está em nenhuma janela disponível —
por isso `Forecast`/`Surprise` ficam vazios, e não por o cálculo estar errado.

Sem inventar critério, as saídas honestas são:

1. **arquivar o feed toda semana** (job pequeno): em poucas semanas todo
   indicador mensal passa a ter forecast+actual do próprio release, e o Surprise
   se preenche sozinho com o tempo;
2. ou contratar um provedor de calendário com histórico de consenso.

A opção 1 usa exatamente a fonte já analisada em `Datasources/economic_calendar.py`
e é a recomendada — não foi implementada ainda para não decidir sozinho sobre
persistência nova.
