# Clonagem página a página (ordem do menu da matriz)

> **Status consolidado:** [`PARITY_REGISTER.md`](PARITY_REGISTER.md). A tabela
> abaixo é o mapa de clonagem/geometria; as linhas “pendente” das ondas de COT,
> Crowd Sentiment e Macro Scanners foram atualizadas, mas o registro continua
> sendo a fonte para P1/P2/P3/P4/P5 e para a divergência de cada página.

Ordem extraída do próprio menu do snapshot (`xap-nav-item-*-label`):

| # | página Matriz | estado | rota no app |
|---|---|---|---|
| 1 | Asset Scorecard | clonada | `?page=scorecard` |
| 2 | Forex Scorecard | clonada | `?page=forex` |
| 3 | **Top Setups** | **clonada** | `?page=top-setups` |
| 3.1 | Top Setups Indicator | **clonada** | `?page=indicator` |
| 3.2 | Trade Ideas | **clonada** | `?page=trade-ideas` |
| 4 | COT Data — Latest COT Report | **clonada** | `?page=latest-cot` |
| 4.1 | COT Data History | **clonada** | `?page=cot-history` |
| 4.2 | COT Velocity | **clonada** | `?page=cot-velocity` |
| 4.3 | COT Trends | **clonada** | `?page=cot-trends` |
| 5 | Crowd Sentiment | **clonada** (4 P1 · 1 P2 · 1 P5) | `?page=retail-sentiment` … `?page=walls` |
| 6 | Macro Scanners | **clonada** (2 P1 · 2 P2 · 1 P3 nos dados) | `?page=eco-strength`, `?page=eco-surprise`, `?page=stock-surprise`, `?page=real-yield`, `?page=carry` |
| 7 | Economic Heatmaps | **clonada** (9 P1 em Dados, P2 em Layout/Método) | `?page=us-heatmap`, `?page=eu-heatmap`, `?page=uk-heatmap`, `?page=jp-heatmap`, `?page=ca-heatmap`, `?page=au-heatmap`, `?page=nz-heatmap`, `?page=ch-heatmap`, `?page=cn-heatmap` |
| 8 | Economic Data — 6 seções (25 páginas) | **clonada** (18 P1 · 1 P2 · 6 P5 nos dados) | `?page=economic-data` (índice) + `?page=nfp`, `?page=cpi`, `?page=gdp-growth` … → slugs da tabela REF-30…54 |
| 9 | Seasonality Scanners — 2 páginas | **clonada** (P1 em Dados, P2 em Layout/Método) | `?page=monthly-seasonality`, `?page=annual-seasonality` |
| 10+ | Backtests, Technicals, News, Geopolitical, Market Heatmap, Calendar, Updates, Help | pendente | — |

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

As **54 linhas exatas da referência** (universo próprio
`api/top_setup_universe.py`: os 8 índices de moeda entram como linhas da
vista; os 19 instrumentos do catálogo fora da página ficam de fora),
ordenadas por Score decrescente com tie-break documentado (símbolo asc). Cada
célula é uma marca −2…+2 e **Score = Σ das 18 células impressas** em 54/54
linhas — identidade travada em teste, junto com Téc+Sent+ECO = Score. O
backbone é **uma marca por economia** (`api/currency_marks.py`, em nível de
valor sobre o surprise), derivada por ativo — as regras R1–R9 da engenharia
reversa (`docs/TOP_SETUPS_DIVERGENCE_PLAN.md` §4):

| coluna | regra |
|---|---|
| Trend (R5) | veredito do próprio ativo, ±2/±1 sem zero: \|spread\| SMA3/SMA14 ≥ 0.5 % → ±2, senão ±1; a dead zone cancela o voto, não a direção; índices sintéticos espelham o par USD da moeda pela perna |
| Seasonality (R6) | sinal do retorno médio do mês corrente, ±1 sempre; sem amostra → derivação base−quote (nunca 0, nunca ±2) |
| COT (R7) | livro CFTC por moeda (`REFERENCE_COT_CODES`), diferencial base−quote em nível de valor com dead zone; não-FX = livro do próprio ativo |
| Crowd (R8) | FXSSI contrarian ±1/0; sem fonte → derivação explícita ou +0 rotulado, nunca inventado |
| GDP…JOLTS (R1–R4) | marca por moeda (surprise z-calibrado, **±1 no máximo** — o ±2 pertence ao par); par FX = clamp(base−quote); não-FX cotado em USD = marca US × direção do ativo; índice estrangeiro = release local onde existe, linhas só-EUA = +0; cruzados = +0 nas linhas só-EUA |
| Interest Rates (R1–R4) | **direção** da taxa local (subindo = hawkish = +1, caindo = −1, igual = +0), nunca um surprise: o consensus de uma taxa é o próprio nível, então "actual − forecast" seria estruturalmente zero. Os EUA leem a média de 21 dias do 2yr yield contra a média de 21 dias anterior; as outras economias leem a linha "Interest Rates (…)" do store regional |
| Bias (R9) | bandas ±3/±7 (`_reference_verdict`) |
| Day Change (R9) | Score da sessão − Score anterior (`reference_score` no score history); sem sessão anterior → `null`, nunca zero inventado |

### Taxas de acerto finais (medidas, nunca presumidas)

Identidades das regras contra a matriz golden — Group B de
`tests/test_top_setups_reference.py`, contagens exatas travadas em teste:

| regra | acerto |
|---|---|
| R1 par = clamp(base−quote) | 343/392 células macro (87,5 %) |
| R2 safe havens invertem a linha US inteira | 42/42 |
| R2 risk-on = ±US com inflação descontada | 140/140 |
| R3/R4 linhas só-EUA | 16/16 (índices estrangeiros) · 84/84 (cruzados) · 32/32 (pares USD) |
| R5/R6 índice sintético espelha o par USD pela perna | 7/7 trend · 7/7 seasonality |
| R7 COT par = diferencial com dead zone | 21/28 (as 7 falhas são a dead zone sobre o diferencial arredondado) |
| R9 Score = Σ células · Bias | 54/54 · 54/54 |

O resíduo do R1 (49 células em mPMI/Cnsmr/PPI/PCE) é onde a referência
**diferencia os valores** de surprise em vez das marcas arredondadas — por
isso `currency_marks.raw_mark` opera em nível de valor (plano §4 R1); a
identidade em marcas tem teto de 87,5 % por construção da golden (que só
armazena marcas).

Diferencial célula a célula do modelo vivo contra a golden (harness
`scripts/tools/top_setups_diff.py`, reexecutável): **748/972 células · Score
9–11/54 (drift entre execuções) · Bias 35/54** na captura de 20/10/2026 23:41
(providers ligados); contra
a golden de 01:10 o mesmo modelo dava 748/972 · Score 11/54 · Bias 33/54 — as 21
células que mudaram entre as capturas são só trend (10) e crowd (11). Antes das
correções de 20/10/2026 o harness dava 563/972 · Score 2/54 · Bias 26/54. As
três correções foram **leis estruturais da referência**, não ajuste de número:

| lei medida na golden | correção | efeito |
|---|---|---|
| uma economia **nunca** imprime ±2 nas 14 colunas macro (0 células ±2 em 350); o ±2 pertence ao diferencial do par | `currency_marks.raw_mark` para no ±1 | gdp 26→52 · retail 23→52 · cnsmr 18→31 · cpi 19→38 · ppi 15→45 · pce 25→45 · urate 45→52 |
| a coluna **Interest Rates** é a *direção* da taxa local (subindo = hawkish = +1), não um surprise (o consensus de uma taxa **é** o próprio nível) | `currency_marks` lê a linha "Interest Rates (…)" do store regional; a taxa dos EUA passa a comparar a média de 21 dias com a de 21 dias antes | rates 20→32 · a frase do scorecard virou "The 2yr yield is rising (hawkish)", igual à da original |
| o +0 da referência é "sem informação de surprise" (consensus = actual, ou a economia não publica), **não** "surprise pequeno" | banda morta em σ removida (`DEAD_BAND_SIGMA = 0`) | spmi 18→38 · mpmi 29→38 |

Resíduo remanescente, por causa (medido na captura de 23:41): **trend** (28/54 —
a lei ±2/±1 do indicador é desconhecida, plano §7.3), **crowd** (23/54 — a
maioria das linhas depende de fonte retail que o clone não tem), **cot** (35/54
— R7 em nível de valor), **cnsmr/cpi/spmi/claims** (31–38/54 — faltam releases
com consensus no store: CA Services PMI não é minerado; CA CPI, JP CPI, JP PCE,
CA/GB/BOJ "Interest Rates" têm consensus = actual; US Claims 199 vs 199) e
**ppi** (45/54, com 7 inversões de sinal todas em pares com JPY — a referência
diferencia PPI/PCE por *valor*, plano §4 R1/D6). Trend e crowd são as únicas
colunas que se movem entre as duas capturas; as 14 macro e o COT estão
congelados, então o resíduo objetivo é o mesmo nas duas.

Isso é **dado, não regra**, em boa parte: a golden é o snapshot de 20/10/2026 e
o feed do clone evolui com o calendário; o harness documenta a taxa por coluna
para qualquer data (nfp/adp/jolts 54/54 sempre, pelas regras estruturais R4).

### Captura de 22/10/2026 (pasta `pages/Top Setups`)

O conjunto novo tem as **cinco páginas** congeladas por
`scripts/extract_top_setups_reference.py`: matriz 54×18
(`fixtures/contracts/v1/top_setups_reference_2026-10-22T0618.json`), Compact
54×9, Macro Only 54×17, Indicator (só controles e stamp — a série é desenhada) e
Trade Ideas (painel do EURUSD). As três tabelas compartilham o **mesmo stamp de
dados 06:18:52**, e mesmo assim **discordam entre si**: o Compact diverge da
matriz em 5 células e falha a identidade Score = Σ grupos em JP-YEN; o Macro
Only diverge em 2 (JP-YEN CPI e score). A captura fica verbatim; o clone deriva
as três de um payload só e não herda a discordância (D-41).

Contra essa captura: **616/972** células, Score **7/54** e Bias **31/54** no
modo hermético; **741/972** com providers (Score **10/54**, Bias **37/54**,
medidos na data da captura). O harness precisa apontar para a golden nova —
`py scripts/tools/top_setups_diff.py --golden fixtures/contracts/v1/top_setups_reference_2026-10-22T0618.json` —
porque o default continua a captura de 20/10. As 46 células que mudaram desde
20/10 estão em trend (15), crowd (15) e CPI (16) — dado, não regra. Trade Ideas:
o painel imprime viés **Bullish** e níveis 1,12183–1,12295 / 1,1216 / 1,12877;
o clone reproduz o viés e publica os seus (ATR 14 + SMA 3/14), medidos e não
ajustados.

**Centralidade:** as páginas do grupo (e as demais que mostram preço) leem a
mesma série diária. O store profundo dos cenários virou **arquivo** só das
sessões anteriores ao store central (`_archive_only`), o central vence em cada
data e `deep_series` lê a união; Indicator e Trade Ideas publicam o mesmo último
fechamento com a mesma precisão. O Scenario Backtests, que não traz stamp, mede
na janela `as_of=2026-10-19` gravada no fixture.

A mesma regra vale para os números que não são preço, e cada uma é medida em
`tests/test_page_data_centrality.py`: o card de sazonalidade e a página Monthly
Seasonality devolvem a mesma média por mês (mesma aritmética de retorno mensal,
mesma janela de anos completos); o COT do card e o board das páginas COT leem o
mesmo print da CFTC (data, contratos long/short, net e open interest); o gráfico
do Indicator publica o **Score da tabela** (`reference_score`) quando o snapshot
o tem, e o fallback para o composto é declarado em `score_source`; o Data
Updates Log lê o último fechamento do store canônico, não do cache de último
valor. Um dado, um registro — a duplicata que não aparece em nenhuma página
isolada é exatamente a que duas páginas mostram com valores diferentes.

### Diferenças intencionais restantes (declaradas, plano §7)

1. **Normalização de surprise** do EdgeFinder é proprietária: as bandas z0/z1
   são *calibradas* contra o snapshot de 20/10/2026, nunca copiadas. A precisão
   por coluna é reportada acima, nunca presumida.
2. **Tie-break da ordenação** = símbolo asc. A segunda captura (23:41) confirma
   que a referência reordena empates entre páginas (Compact e Macro Only não
   usam a mesma ordem da matriz), mas não revela uma chave estável; o clone
   mantém símbolo asc, declarado.
3. **Índices de moeda são sintéticos só desta vista**: o catálogo continua com
   66 instrumentos (contrato de API), então EURO…AU-DOLLAR nascem em
   `top_setup_universe`, não em `api/catalog.py` (ver `docs/DECISIONS.md`).
4. **Série de preço dos índices** é a do par base−quote da moeda, com a
   proveniência impressa na nota da célula — nunca apresentada como uma série
   própria inexistente. DXY lê proxy rotulado (UUP) quando o provider não
   serve o índice.
5. **Sem sessão anterior, Day Change é `null`** (o estado de "sem dado" é
   honesto; zero só quando o score não mudou de fato).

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

Verificação no navegador (20/10/2026, dev server): 54 linhas na grade, tabela
"Asset · 1 Day Change" com 54 entradas, 6 filtros funcionais (Search → 1 linha
para "GOLD"; Category "Currency Index" → 8; Technical Score "+1" → 6),
proveniência derivada nas notas dos índices, **0 erros de página**. Capturas
lado a lado com a original: `prints/top-setups-{clone,reference}-2026-10-20.png`.

Testes: `tests/test_top_setups.py` (contratos de layout/endpoint) e
`tests/test_top_setups_reference.py` (33 casos — golden 54×18, identidades
R1–R9 com contagens exatas, aritmética célula↔Score, escalas, ordenação,
day-change). Suíte completa: **340 testes passando** (`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest tests/ -q`).

### Segunda captura (20/10/2026 23:41) — deriva temporal, não regressão

A captura de 23:41 (`fixtures/contracts/v1/top_setups_reference_2026-10-20T2341.json`)
tem as mesmas 54 linhas e as 18 colunas; **Score = Σ 18 em 54/54**. Contra a
captura de 01:10, mudaram **21 células em 20 linhas**: 10 trend e 11 crowd
(mais 20 scores e 5 biases). As 14 colunas macro e o COT são idênticas. O
`day_change` da própria página é a diferença de score contra a captura
anterior em 52/54 linhas (NATGAS e ETHEREUM foram revisados), o que confirma
que a segunda captura é a sessão seguinte — a deriva é temporal, não estrutural.

O clone não tem sessão anterior no `score_history` com `reference_score` (só a
entrada de 20/10 16:15), por isso `day_change` sai `null` em 54/54. O campo é
honesto; passa a preencher quando o job diário tiver duas sessões.

### Páginas irmãs do grupo Top Setups — verificação de configuração

O grupo da referência tem cinco entradas: **Top Setups · Top Setups (Compact) ·
Top Setups (Macro Only) · Top Setups Indicator · Trade Ideas**. As cinco estão
clonadas (P0 para Compact e Macro Only, P1 para Indicator, P2 para Trade Ideas).
O clone mantém ainda **EdgeFinder Score History** nesse mesmo grupo: é uma
página real da referência, mas que não pertence ao grupo Top Setups — ficar
aqui é escolha de menu do clone, não divergência de cobertura.

| página | referência | clone | veredito |
|---|---|---|---|
| **Compact** | 9 colunas: Symbol, EdgeFinder Bias, Score, Technicals, Cot Data, Crowd Sentiment Signal, Economic Growth Data, Inflation Data, Jobs Market Data; painel "Macro Fundamentals" com Asset · 1 Day Change | `TopSetupsCompact.jsx` — 9 colunas + painel; Growth/Inflation/Jobs vêm de `growth_score`, `inflation_score`, `jobs_score` do `/api/top-setups` | **implementado (P0)** |
| **Macro Only** | Asset, Macro Bias, Macro Score + 14 colunas macro (GDP, mPMI, sPMI, Retail Sales, Cnsmr Conf., CPI, PPI, PCE, Interest Rates, NFP, Unemploy. Rate, Unemploy. Claims, ADP, JOLTS), com os grupos Economic Growth/Labor/Inflation | `TopSetupsMacro.jsx` — 17 colunas, faixas Economic Growth/Inflation/Labor; Macro Bias = bandas de cinco níveis sobre `eco_score`; fonte `/api/top-setups` | **implementado (P0)** |
| **Indicator** | OHLC diário + painel de Score (−10…+10), 45 símbolos, 1M/3M/6M/1Y/All, SMA 3/14/20/50/100/200, Score Flip Lines, atualização | `TopSetupsIndicator.jsx` + `GET /api/assets/{symbol}/indicator` (`api/indicator_service.py`): OHLC de `data/store/daily_bars`, SMAs recalculadas dos próprios closes, painel de score só nos dias com snapshot persistido, flip lines em ±4 e bias nas bandas de cinco níveis (±3/±4/±7) do scorecard | **implementado (P1)** |
| **Trade Ideas** | gráfico com Trend+/−, Close, Trend Close, Target, Stop Loss, Entry-Max/Min + painel com Algo Bias, Technical Bias, Entry Zone, Stop e Target | `TradeIdeasPage.jsx` + `GET /api/assets/{symbol}/setup-plan` (`api/trade_plan_service.py`): canal Trend+/−, Trend Close, zona de entrada, stop e alvo por aritmética explícita (ATR 14 + SMA 3/14) sobre as barras armazenadas; painel com Algo Bias, Technical Bias, Entry Zone, Stop, Target e Reward/Risk | **implementado (P2)** |

O que já existe de dado para as duas primeiras: `/api/top-setups` entrega as 18
colunas e o Score; a decomposição da Compact foi confirmada linha a linha
(53/54):

```
Technicals      = trend + seasonality
Cot Data        = cot
Crowd           = crowd
Economic Growth = gdp + mpmi + spmi + retail + cnsmr
Inflation       = cpi + ppi + pce + rates
Jobs            = nfp + urate + claims + adp + jolts
Score           = soma dos seis
```

O `technical_score` e o `sentiment_score` do payload já usam essa composição
(`trend+season` e `cot+crowd`). O P0 acrescentou ao payload `growth_score`,
`inflation_score`, `jobs_score` (a soma de `eco_score` em três blocos) e
`macro_bias`; a Compact passou a usar esses campos e os tooltips foram
corrigidos para a composição real (Technicals = trend + season; Cot Data = marca
COT, sem "COT change"; Crowd = marca raw-side). A única exceção de dados é
**JP-YEN**: a Compact imprime Inflation 0 e Score −4, enquanto a soma dos blocos
dá −3; a Macro Only imprime CPI 0 e Macro Score −2, enquanto a matriz imprime
CPI −1 e Score −4. A Macro Only é internamente consistente (a soma dos 14 dá
−2); a Compact não (a soma dos blocos dá −3, mas ela imprime o Score −4 da
matriz). As duas páginas da própria referência discordam entre si nessa célula
(vintage de CPI diferente entre os relatórios), então o clone deve escolher a
matriz como fonte canônica e documentar a divergência.

Indicator e Trade Ideas não saem de `/api/top-setups`: a primeira precisa de
OHLC + histórico de score + MAs/flip lines (a referência embute um Plotly
externo em `a1.solvethis.qzz.io/ohlcembed_dev?symbol=...`); a segunda precisa de
um modelo de níveis (entrada/stop/alvo) que o `/api/idea` atual não produz.
Por isso ganharam rotas próprias — `GET /api/assets/{symbol}/indicator` (P1) e
`GET /api/assets/{symbol}/setup-plan` (P2) — em vez de saírem do payload de
`/api/top-setups`.

A rota de P2 chama-se `setup-plan` (e não `trade-plan`) de propósito: o guard de
no-execution (`tests/test_api_contract.py`) varre o caminho de cada rota em
busca de "command", "order", "trade" e "execute", e o endpoint é uma leitura de
pesquisa, nunca uma superfície de execução — o mesmo motivo que fez
`/api/ideas` ser batizado assim (ver `docs/DECISIONS.md`).

Duas diferenças declaradas em relação à referência:

- **Universo de símbolos**: a referência fixa 45 instrumentos no embed externo;
  o clone serve o catálogo de preços inteiro (`?page=indicator` e
  `?page=trade-ideas` trocam de símbolo por seletor). A lista de 45 não é
  reproduzida verbatim.
- **Score sob o gráfico**: a referência desenha o score interpolado entre os
  dias; o clone só marca os dias com snapshot persistido e liga a linha apenas
  entre sessões consecutivas — vãos longos ficam visivelmente vazios. A cobertura
  (`score_snapshots`, nota "never interpolated") acompanha o gráfico. É uma
  divergência deliberada: a página nunca inventa um score que não foi gravado.

O `/api/ideas` legado (leitura de condições, sem gráfico e sem níveis) continua
vivo em `?page=ideas`, no grupo "Ideas & Scenarios", rotulado "Trade Ideas
(read-only)": é a leitura rules-based do scorecard, distinta da página de
gráfico e níveis que é a P2.

### Verificação P1/P2 (21/10/2026)

- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest tests/ -q` → **347 passed**;
  os contratos novos cobrem faixas, MA opcional, snapshots sem interpolação,
  bandas de bias, flips ±4 e os três estados do plano (bullish/bearish/neutral).
- `npm run build` → exit 0.
- Navegador (1350×603): `Trade Ideas` carrega `setup-plan`, desenha 3 níveis e
  3 condições, `overflow-x 0`; `Top Setups Indicator` mostra 21 snapshots,
  3 segmentos contíguos de score, alterna 1M/3M/6M/1Y/All e liga/desliga SMAs
  e flip lines, `overflow-x 0`.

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
índice do dólar da ICE, `US10T` é a nota de 10 anos do CBOT e `SPX` é o
**S&P 500 Consolidated** (`13874+`, não o e-mini) — contratos que não têm
equivalente no catálogo de preços.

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
- `Net % Change` = movimento da **fatia longa** em p.p. (não a variação do net):
  NIKKEI 54,71% → 65,62% imprime `10.91%`. É a chave de ordenação (desc) e a
  mesma métrica do painel semanal do Velocity.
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

- **COT Velocity** — três painéis (weekly / monthly(4 relatórios) / quarterly
  (11 relatórios)), 23 barras **horizontais** cada, uma cor por painel, cada
  painel ordenado pela própria variação.
- **COT Trends** — "Long % over time", uma linha em degraus por contrato; o
  filtro lista `USD, EUR, GBP, JPY, Gold, SPX, NASDAQ` e a legenda do gráfico
  (ordem própria) é `Gold, USD, NASDAQ, JPY, EUR, SPX, GBP`; o eixo X usa as
  **datas de publicação** (sexta), não as de relatório.
- **COT Data History** — série semanal de um contrato (long, short, long %,
  open interest) desde 2025-04-01, com seletor de contrato e tabela de 9
  colunas; o gráfico tem barras empilhadas + linha Long % e uma única gridline
  em 50 %.

A geometria de cada gráfico (viewBox, plot, passos, fontes) está transcrita em
`docs/COT_PARITY_PLAN.md` §3 e é verificável com
`py scripts/inspect_reference_svg.py`.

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

## Crowd Sentiment — as 6 páginas da matriz

Plano completo, fontes e geometria em `docs/CROWD_SENTIMENT_PARITY_PLAN.md`.
Resumo do que a auditoria dos exports (21/10/2026) estabeleceu:

- **Retail Sentiment / Retail Sent. History** — os pares de FX da matriz **são**
  o FXSSI Current Ratio (NZDUSD 74, EURUSD 69, USDCHF 62, USDJPY 54, GBPUSD 44,
  USDCAD 36 — idênticos no snapshot e na fonte). O clone serve FXSSI ao vivo
  nessas 7 linhas; as outras 13 (índices, metais, commodities) vêm da captura e
  vão rotuladas por linha, porque nenhum feed público cobre o mesmo livro — o
  `GOLD` da matriz é futuro (8.91% long) e o `XAUUSD` do FXSSI é spot (66% long).
  A faixa **Contrarian Signal** é a regra medida no SVG: long ≥ 60% vermelho,
  ≤ 40% azul, o resto cinza (reproduz as 20 linhas).
- **AAII Sentiment** — tabela pública da AAII, 16 semanas idênticas às do
  snapshot; o reporte de quarta é agrupado na segunda-feira da semana.
- **Put-Call Ratio** — a página da matriz abre em **SPX500** com limiares
  1.2114/1.0904; o clone agora cobre `SPX500 → ^SPX` (cadeia do índice, não o
  ETF) com a curva capturada e coleta ao vivo via `OPTIONS_PROVIDER=yahoo`.
- **Net Options Volume** — a matriz mostra um *corte transversal* de 13
  instrumentos; a página do clone mostra a série de um instrumento. Gap
  documentado, sem número inventado (SPX500 devolve 404 até ter sessões).
- **Put & Call Walls** — `SPY`, 14 call walls e 10 put walls no snapshot.

| rota | página |
|---|---|
| `GET /api/crowd/retail-sentiment` | Retail Sentiment |
| `GET /api/crowd/retail-history?symbol=EURUSD` | Retail Sent. History |
| `GET /api/crowd/aaii?weeks=16` | AAII Sentiment |
| `GET /api/options/SPX500/put-call-ratio` | Put-Call Ratio |

As fixtures de paridade são decodificadas por
`py scripts/extract_crowd_reference.py` em `fixtures/crowd_reference/`;
`tests/test_crowd_sentiment_parity.py` compara célula a célula (20 linhas, 20
faixas, 43 sessões, 16 semanas, curva/limiares do PCR) e
`tests/test_aaii_provider.py` cobre o parser e o desafio de bot da AAII.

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

---

## Economic Heatmaps — as 9 páginas da matriz

Artefato: `fixtures/economic_heatmap_reference/{us,eu,uk,jp,ca,au,nz,ch,cn}.json`
(decodificado por `py scripts/extract_economic_heatmap_reference.py`).

### Modelo (não é matriz de séries)

Cada página imprime uma tabela de releases, dois gauges e (só nos EUA) uma
tabela de scores. A coluna **Surprise** é `actual − forecast` do mesmo print.

| bloco | colunas/campos |
|---|---|
| tabela | Rank · Indicator · Weight · Date · Surprise · Actual · Forecast · Previous · `{CCY}` Impact · Stocks Impact |
| gauges | eco surprise da moeda (ex.: USD 46,15 %) e stock surprise do mercado (US Stocks 38,46 %) |
| scores | US: SILVER, GOLD, USOIL, SPX500, GBPUSD, EURUSD, USDJPY, USDCHF |

Cada região imprime só os ranks que possui: US 13, CA 8, EU/UK 7, JP/CH/CN 6,
AU 6, NZ 5. A tabela não é uniforme entre regiões.

### Impactos (regra decodificada)

Direção = sinal do surprise sob a polaridade do indicador:

- atividade (GDP, PMIs, retail, payrolls, JOLTS, employment): positivo = Bullish;
- inflação (CPI, PPI, PCE): positivo = Bullish para a moeda e Bearish para ações;
- desemprego e claims: positivo = Bearish para ambos;
- surprise 0 = Neutral.

A regra reproduz **55 dos 55** pares cujo rank tem linha impressa. Seis pares
têm impacto sem linha (rank 4 em CH/CN, 4 e 6 em NZ, 4 e 7 em JP): ficam como
captura, `verified=false`.

### Gauges e scores

São um índice ponderado proprietário. Só 5 dos 18 valores de gauge coincidem
com `beats/rows` da tabela (US eco, os dois do JP, os dois do AU); por isso o
payload carrega o valor da captura **e** `table_beats`/`table_rows`/`table_value`.
O mesmo vale para os 8 scores dos EUA (D-24).

### Store ao lado do print

`GET /api/economic-heatmap/{region}/releases` devolve cada linha com
`source` (`release store`/`reference`), `status`
(`match`/`revised`/`vintage`/`newer`/`missing`/`unmapped`/`empty`), `live`
(data, actual, forecast, previous) e `divergences`. O valor impresso nunca é
substituído; a diferença é medida na precisão impressa (D-25).

Medido em 21/10/2026: UK tem 3 vintages (CPI/PPI de 21/10 e desemprego de 20/10
não estão no store); CA CPI de 19/10 e AU CPI de 30/09 também faltam; US tem 4
revisões de `previous`/forecast; `Wage Growth YoY` (US) e `Services PMIs`
(CA/CH) não têm série mapeada.

### UI

`src/components/EconomicHeatmap.jsx` (rota `?page=*-heatmap`): header, chips de
cobertura, gauges, tabela de 12 colunas com a coluna **Store** e o status por
linha, bloco “Snapshot × release store”, impactos por rank e scores. A matriz
FRED antiga fica recolhida em “Clone-only FRED series matrix” — é outro modelo,
não a página. As abas de região navegam para a rota canônica
(`?page=eu-heatmap`), então a URL é compartilhável e recarregável; o alias
legado `?page=heatmap` redireciona para `?page=us-heatmap`.

### Verificação

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_economic_heatmap_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest tests/test_economic_heatmaps_parity.py tests/test_economic_heatmaps_render.py -q
```

`test_economic_heatmaps_parity.py` trava as 9 tabelas célula a célula, a
aritmética do surprise, a regra de impacto (55/61), os gauges (5/18), os scores
e as três classificações do overlay; `test_economic_heatmaps_render.py` roda o
JSX real via SSR e exige 13/7/6/8 linhas, 2 gauges e a reconciliação impressa.

---

## Economic Data (`src/EconomicData.jsx` + `/api/economic-data`)

As 25 páginas de `pages/Economic Data/<seção>/` foram decodificadas em
`scripts/extract_economic_data_reference.py` → `fixtures/economic_data_reference/*.json`.
O Looker imprime a tabela como texto e o resto como SVG; a página do clone serve,
nesta ordem: headline capturado, tabela célula a célula, série viva do release
store (quando existe) e reconciliação captura × store.

| seção | páginas | forma da captura |
|---|---|---|
| Economic Growth Data | 7 | 3 tabelas datadas + 2 sem eixo + 2 só gráfico |
| Inflation Data | 3 | 1 tabela datada + 2 sem eixo |
| Labor Market Data | 6 | 3 tabelas datadas + 2 sem eixo + 1 só store |
| Interest Rates Data | 3 | 1 tabela datada + 2 só gráfico |
| US Housing Data | 4 | 3 tabelas (2 datadas, 1 sem eixo) + 1 corte transversal |
| Market Spreads | 2 | 2 só gráfico |

### Menu (como no dashboard)

O menu lateral reproduz a separação da captura, não uma lista plana:
`Economic Data` é um grupo com as 5 seções aninhadas (Economic Growth Data,
Inflation Data, Labor Market Data, Interest Rates Data, US Housing Data) e
`Market Spreads` fica ao lado dele no nível de cima — igual ao
`Toggle Economic Data` do dashboard. Dentro de cada seção, a ordem e os rótulos
são os do print (`NFP (USA)`, `PCE YoY (USA)`, `Unemployment Claims (USA)` …).
A única entrada a mais é `Economic Data Index` (a visão geral das 25 páginas),
que o original não tem; páginas só do clone (Economic Context, CPI Year x Year,
Manufacturing PMI store, Carry Detail, GDP Growth Forecast legado) ficam no
grupo `Clone-only Pages` para não alterar os ramos originais — inclusive as que
antes apareciam duplicadas em Macro Scanners.

`tests/test_report_sidebar_menu.py` lê a árvore do snapshot e compara com o
sidebar renderizado (SSR), então mover uma página de seção quebra o teste.

---

Armadilhas tratadas no extrator (D-28): o eixo do ADP é o do gráfico do NFP
(datas vêm do store), o PPI imprime forecast antes de actual (a reconciliação
casa por valor), Wage Growth e Mortgage Applications não têm eixo (sem data),
e a última linha de Claims/CPI é só forecast/meta (o headline recua).

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_economic_data_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest \
  tests/test_economic_data_reference.py tests/test_economic_data_service.py \
  tests/test_economic_data_render.py -q
```

Medição de 21/10/2026: **25 páginas · 17 tabelas · 1 corte transversal (10×5) ·
6 só gráfico · 5 “coming soon” · 13 reconciliações `match` · 0 `revised`**.
O render SSR confirma 25 cards no índice, 3 tabelas na NFP, 5 headline cards,
o painel “Captured × store” e a lacuna declarada nas páginas só-gráfico.

---

## Seasonality Scanners (`src/SeasonalityScanner.jsx` + `/api/seasonality-scanner`)

Os dois exports de `pages/Seasonility Scanners/` **publicam os números**, ao
contrário do que a primeira leitura (D-29) concluiu: a tabela mensal é texto no
DOM e cada gráfico carrega uma `<table>` de acessibilidade fora da tela.
`scripts/extract_seasonality_reference.py` decodifica essas duas fontes (e
deduplica a cópia visível + a cópia do leitor de tela) em
`fixtures/seasonality_reference/*.json`.

| página | conteúdo travado |
|---|---|
| Monthly Seasonality | **12 linhas mensais** (This year / 10 Year Avg / Last five years, com o `null` impresso em nov/dez), a legenda do símbolo (`SPX500`) e a **curva de 52 semanas** |
| Annual Seasonality | **duas curvas de 52 semanas** (variação semanal e acumulada) e os **43 fechamentos YTD** impressos; a página não imprime agregado anual nem mensal |

A página do clone mostra a tabela impressa (rótulos e valores como no print),
um gráfico de barras redesenhado a partir dela e o painel **Captured × store**.
O overlay vivo calcula a média mês a mês (`monthly_from_sample`) e semana a
semana (`weekly_from_sample`) das barras diárias armazenadas para o **mesmo**
símbolo e classifica cada linha em `match`/`differs`/`missing`/`printed-null`
(tolerância de meio centésimo).

**O SPX500 está no store.** O símbolo impresso não é a chave usada em
`data/store/daily_bars/`: `api.aliases` resolve `SPX500 → US500`, e é `US500`
que o worker persiste (2.600 barras, `2016-06-16 → 2026-10-19`, proveniência
*proxy SPY for S&P 500*). Passar a string impressa direto para `daily_sample`
foi o que produziu o falso “no stored daily sample” (D-31).

A janela do overlay é a do original: **os dez anos completos anteriores à
captura (2016–2025)** — o “This year” de 2026 é coluna à parte e não entra na
média, e a própria página confirma essa moldura nas cinco linhas de 2021–2025.
`GET /api/seasonality-scanner/{slug}` devolve `store` (símbolo, barras, primeira
e última data), `window`, `store_note` e, quando a janela não está inteira em
disco, `coverage_note`.

O store começa em `2016-06-16`, então **janeiro a junho** usam 9 dos 10 anos
(falta o fechamento de dezembro/2015); julho a dezembro usam os 10. A nota da
página nomeia esses meses em vez de arredondar a média.

Armadilhas registradas em D-30: cabeçalhos que não descrevem as colunas, a curva
semanal chamada “Weekly Performance” mas com valores acumulados, o `null`
literal e o YTD que para na semana 43.

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_seasonality_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest \
  tests/test_seasonality_reference.py tests/test_seasonality_scanner_service.py \
  tests/test_seasonality_scanner_render.py -q
```

Medição de 21/10/2026: **12 + 52** valores no mensal, **52 + 52** no anual,
**43** fechamentos YTD. Overlay com o store real: **12 médias mensais e 52
semanais calculadas, 0 `missing`** — todas `differs` pelo feed (SPY × o feed do
original) e pela janela um ano deslocada nas linhas de jan–jun, não por falta de
amostra. Exemplos: janeiro `1.41%` impresso × `2.19%` calculado (9 anos), julho
`3.05%` × `3.52%` (10 anos), agosto `1.08%` × `1.06%` (10 anos).

## Scenario Backtests (`src/ScenarioBacktests.jsx` + `/api/scenario-backtests/{symbol}`)

`pages/Scenario Backtests.html` (símbolo `S&P500`) é um Looker **virtualizado**:
o HTML publica a matriz (rótulo, ocorrências e as cinco médias) apenas das
**18 linhas que cabiam na viewport** salva. `scripts/extract_scenario_backtests_reference.py`
congela essas 18 linhas em `fixtures/scenario_backtests_reference/sp500.json`,
com o texto impresso, o número parseado e o preenchimento condicional de cada
célula (`rgba(...)` ou `rgb(...)` sólido). As demais linhas do catálogo não são
inventadas: ficam `not-printed`.

A tabela do clone reproduz a matriz impressa (rótulos, `2,450`, `0%`,
`-0.04%`) com a **mesma rampa de cor** medida na captura — azul `63,72,204`
para médias positivas, vermelho `239,98,97` para negativas, alfa pela magnitude
contra o teto da coluna (`1d`/`1w` = 1, `1m` = 4, `6m` = 5, `12m` = 8 p.p.);
célula saturada pinta sólido e clareia o texto para `rgb(198,198,198)`. Três
colunas vivas (ocorrências, 12m e o chip de entrada) mostram o replay sem
substituir nenhum valor impresso.

O engine roda sobre o **store profundo** `data/store/scenario_bars/SPY.json`
(5.000 barras, `2006-12-01 → 2026-10-19`), separado do store de 10 anos dos
scorecards; um trigger só conta com a janela de 12 meses inteira dentro da
amostra. Cada linha recebe `reference_status`:

| status | significado |
|---|---|
| `match` | contagem e as cinco médias dentro de meio centésimo do impresso |
| `differs` | alguma coluna diverge (o motivo está em `divergence_note`) |
| `not-printed` | a linha não está no export (abaixo da dobra) — só o cálculo |
| `unverified` | transcrição de print sem imagem na árvore (matriz do ouro) |
| `unavailable` | a fonte da linha não está conectada |

Medição de 22/10/2026, store real: **18 linhas comparadas, 0 `match` estrito,
5 contagens exatas** (`< -10%` 478, `< -15%` 341, `< -20%` 244, três dias de
baixa 392, VIX −10% 248). As contagens exatas fixam a amostra, o lookback de 252
sessões e a janela forward; as médias divergem no segundo decimal porque a
última sessão da captura não é a do store. As linhas que não seguem o próprio
rótulo (up-streaks, spikes de alta do VIX, retornos positivos de 12m, acima das
4 SMAs) estão nomeadas em D-32 e nunca foram ajustadas para concordar.

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_scenario_backtests_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest \
  tests/test_scenario_backtests_reference.py tests/test_scenario_backtests_render.py -q
```

## Technical Scanners (`src/TechnicalScanners.jsx` + `/api/technical-scanners/{momentum,volatility}`)

`pages/Technical Scanners/` traz dois exports Looker de 22/10/2026. Ao contrário
da maioria do corpus, os dois **publicam os números**: a matriz de momentum
imprime cada célula (volatilidade, média de 1 dia e os quatro estados de SMA) com
a cor condicional aplicada inline, e o gráfico de volatilidade carrega uma
`<table>` de acessibilidade com as 50 barras. `scripts/extract_technical_scanners_reference.py`
congela ambos em `fixtures/technical_scanners_reference/{momentum-heatmap,volatility-heatmap}.json`,
guardando valor impresso, valor parseado e fill.

**Momentum Heatmap.** A matriz é servida como impressa: 24 linhas, o cabeçalho
verbatim e o fill de cada célula (`rgb(63,72,204)` para Bullish, `rgb(239,98,97)`
para Bearish, `transparent` para Neutral). O export rotula a primeira coluna como
“Recent volatility” mesmo contendo o ativo; o cabeçalho é mantido e a página
explica, em vez de “corrigir”. Ao lado de cada linha, o overlay vivo calcula a
média absoluta de 1 dia (7 sessões) e o estado das SMA 20/50/100/200 sobre as
barras diárias armazenadas. `US10T` é um yield do FRED, sem série no store: a
linha fica `missing`, com as quatro células vivas vazias — nunca zero.

**Volatility Heatmap.** As 50 barras imprimem a razão *7 day avg volatility / 90
day avg volatility* (7d ÷ 90d das variações absolutas de fechamento), ordenadas
de forma ascendente num eixo 0–160 %, com a banda normal de 75–125 %. O export
rotula só **25** barras (uma a cada duas); as outras 25 são redesenhadas com o
valor e sem nome. O overlay vivo é calculado para as 25 rotuladas e a página mede
a **correlação de postos** em vez de inventar um “match” por barra.

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_technical_scanners_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest \
  tests/test_technical_scanners_reference.py tests/test_technical_scanners_render.py -q
```

Medição de 22/10/2026, store real: o overlay lê a **última sessão fechada antes
da captura** (21/10), então as contagens não mudam quando o worker anexa uma
barra. Momentum **74/115 células** de SMA (20d 22/23, 50d 13/23, 100d 19/23,
200d 20/23) e **0/23** médias de 1 dia; volatilidade **2/25** barras dentro de
0,5 p.p., **rank correlation 0,808**, distribuição impressa 39,79 %–148,26 %
(banda: 9 abaixo, 36 dentro, 5 acima).
As divergências estão em D-35 e nenhum valor impresso foi ajustado.

## Others — as 5 páginas (`src/OthersPages.jsx` + `/api/others/*`)

O bucket “Others” do menu do original reúne cinco páginas que não são tabelas de
série: um **card grid**, um **calendário de dias**, duas **tabelas de status** e um
**gráfico de linha** gerado por modelo. Cada export publica o conteúdo de um jeito
diferente, e o extrator segue o formato real de cada um.

### Market Heatmap (`?page=market-heatmap`)

`pages/others → Market Heatmap` traz **54 cards** — 52 no grid principal ordenado
por *Daily Change %* e 2 num segundo componente (SPX500, UK100) — com preço,
variação absoluta, variação percentual e o **fill condicional de cada card**. O
fill **não** é função monotônica do percentual impresso: DAX +1,35 % é `#4682b4`,
USOIL +1,26 % é `#3f48cc`, GOLD +0,34 % é `#AED6F1`. Por isso o clone guarda a cor
de cada card e usa uma rampa própria só para a leitura viva.

O overlay lê os dois fechamentos da **última sessão fechada antes da captura**
(21/10) no store diário (ou no proxy declarado: DAX→GER40, DOW→US30,
GOLD→GLD, NIKKEI→JPN225, NASDAQ→NAS100, SPX500→US500). Fixar a sessão é o que
impede a comparação de andar sozinha quando o worker anexa uma barra nova:

| medição (22/10/2026, sessão de 21/10) | valor |
|---|---|
| cards com leitura viva | **53/54** (US10T é yield, não instrumento) |
| cards `match` (≤ 0,02 p.p.) | **6** — GOLD, RUSSELL, CHINA50 e NATGAS exatos; EURCHF −0,01; USDCAD −0,02 |
| mediana \|Δ\| | **0,19 p.p.** (máx. 2,14 p.p.) |
| proxies declarados | **6** |

### Economic Calendar (`?page=calendar`)

**38 day-cards** de 10/18 a 11/30, **44 eventos** (hora, moeda, indicador,
actual/expected/previous), o tom verde/vermelho do actual e a borda amarela
sólida de 7 px no dia corrente (**10/22**). As cores de fundo (`#878bc1` /
`#ff8989`) alternam como no print.

O store é consultado **na data do próprio evento** (±1 dia, porque o calendário
imprime hora local e o store grava UTC); nunca a ocorrência mais recente:

| medição (22/10/2026) | valor |
|---|---|
| eventos com chave de store | **17/44** |
| `store-pending` | **1** — UK CPI 21/10: página 3,5 %, store `actual=null`, forecast 3,4 ✓, previous 3,1 ✓ |
| `scheduled` | **12** (futuros, ainda sem actual) |
| `not-in-store` | **31** (CPI m/m, Core CPI, PMIs, leilões, eleições) |

### Data Updates Log (`?page=updates`)

**18 métricas** (Last Update, Update frequency, Time since, Time until) e **12 de
54** cotações impressas. A linha AAII imprime a frase de erro do fornecedor na
coluna de duração — mantida verbatim.

O overlay separa duas coisas que o print mistura: o **carimbo de ingestão** da
página e a **observação mais recente da fonte até a captura** (uma leitura feita
depois do print não é mostrada como se o print a tivesse).

| medição (22/10/2026) | valor |
|---|---|
| métricas com fonte viva | **15/18** |
| `same-day` | **1** (Economic calendar, atualizado no dia) |
| `behind` (1–3 d) | **5** |
| `stale` (> 3 d) | **9** (COT 100 d, rates 36 d, GDP/PCE 22 d) |
| `missing` | **3** (Carry scanner sem timestamp, AI news sem run, AAII sem cache) |

### Geopolitical Risk Tracker (`?page=geopolitical-risk`)

A tabela de acessibilidade do gráfico **não** traz os valores: só repete
`70 / 30`. Os **28 pontos** são decodificados dos círculos contra o eixo 0–100
(`valor = (336 − y) / 285 × 100`): 74,18–85,51, média 80,11, todos ≥ 70. As **15
datas** impressas (uma a cada dois dias) ficam nas posições do print; nenhuma é
interpolada. Não há feed de risco geopolítico: `live` é `null` e a página declara
a lacuna.

Uma leitura **DeepSeek V4.1 (Vyce AI)** pode ser gerada sob demanda sobre os seis
títulos capturados: `score` 0–100, `band` derivado do score, racional e fatores.
É rotulada `ai_generated` e **não** entra na série.

### AI News Feed (`?page=ai-news`)

**24 de 54** linhas de manchetes por ativo (o export virtualiza as outras 30,
que não são inventadas) + **6 itens** de notícia, com o `Test Score` 1–14
impresso. A geração viva roda no **DeepSeek V4.1** sobre até 12 movers lidos do
store e os 6 títulos capturados; cada item é validado (ativo da lista, 20–60
palavras, score 1–15) e itens fora do formato são descartados. Se a resposta vier
curta, **uma** segunda chamada pede só os instrumentos que faltaram — a tabela
nunca encolhe em silêncio (a execução real de 22/10 devolveu 12/12 em 30 s). O
run fica em `data/store/ai_news/` e nunca substitui a captura.

Configuração: `VYCEAI_API_KEY` (obrigatória para gerar), `VYCEAI_BASE_URL`
(default `https://vyceai.com/v1`) e `VYCEAI_MODEL` (default `deepseek-v4.1`).
Sem chave, os endpoints de geração respondem **503 `not_configured`** e a página
continua completa com a captura.

```bash
PYTHONIOENCODING=utf-8 py scripts/extract_others_reference.py
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest \
  tests/test_others_reference.py tests/test_others_service.py \
  tests/test_others_render.py tests/test_ai_commentary.py -q
```

As divergências medidas estão em **D-36…D-40**; nenhum valor impresso foi
ajustado para concordar com o print.
