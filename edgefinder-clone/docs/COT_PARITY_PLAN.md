# COT Data — plano de paridade com as páginas originais

Fonte de verdade: os quatro snapshots em `pages/COT Data/` (exportação do Looker
Studio de 21/10/2026, semana do relatório CFTC de 2026-10-13). Este documento
registra o que a página original mostra, o que o clone calculava, e o que foi
alterado. A auditoria é reproduzível:

```bash
PYTHONPATH=. py scripts/extract_cot_reference.py   # tabelas + textos das 4 páginas
PYTHONPATH=. py scripts/decode_cot_charts.py       # geometria dos gráficos → números
PYTHONPATH=. py scripts/audit_cot_parity.py        # diff célula a célula
PYTHONPATH=. py scripts/fit_cot_velocity.py        # qual fórmula cada painel usa
```

Artefatos decodificados: `fixtures/cot_reference/pages.json` (tabelas e textos)
e `fixtures/cot_reference/charts.json` (valores lidos dos SVGs), mais
`cftc_rows.json` (linhas CFTC cruas da semana). O `.gitignore` da raiz ignora
`*.json`, então esses três arquivos têm uma exceção explícita — sem eles o teste
offline `tests/test_cot_reference_parity.py` não roda num clone limpo.

## 1. Inventário das páginas originais

Canvas `#2e2d33`, header de tabela `#4b4952`, texto `#bdbdbd`, Roboto. Todas as
quatro têm, no topo direito, o par **Last Update / Next update**.

| página | widgets |
|---|---|
| `Latest COT Report (Non-Commercial)` | título · barras **100 % empilhadas Long/Short** por contrato (1571×457, ordem crescente de Long %), com o parágrafo explicativo como nota de rodapé · tabela 11 colunas com 23 contratos + linha `Last update:` |
| `COT Data History` | título · filtro `Symbol :` · período `Apr 1, 2025 - Dec 31, 2026` · gráfico combo 1494×600 (barras Long/Short empilhadas + linha Long % em degraus, legenda dentro do SVG, uma gridline em 50 %) · tabela 9 colunas |
| `COT Velocity` | título · três painéis de barras **horizontais** 472×774: `Weekly change` / `Monthly change` / `Quarterly change` |
| `COT Trends` | título `COT Trends (Long % over time)` · legenda dentro do SVG com traços de 40 px · gráfico de **degraus** 1401×696, eixo Y 0–100 % de 10 em 10, eixo X em **datas de publicação** (31/07 → 16/10) com ticks de 4 em 4 dias em duas linhas |

`Last Update` = sexta-feira de publicação às **16:10:31 ET** (o horário do ETL da
matriz, 40 min depois do release das 15:30 ET); rótulo impresso como
`2026-10-16 4:10:31` no widget e `Oct 16, 2026, 4:10:31 PM` na linha da tabela.
`Next update` = contagem até a sexta seguinte às 16:10 ET (`64:30:46` na captura,
que fecha exatamente com 2026-10-23 20:10 UTC − 2026-10-21 05:40 UTC).

## 2. Divergências de dados

Todas as células do board (23 × 10) foram conferidas contra o dataset CFTC
Legacy Futures-Only (`6dca-aqww`). Depois das correções abaixo, **23/23 linhas e
230/230 células casam** com a página original.

| # | divergência | original | clone (antes) | correção |
|---|---|---|---|---|
| 1 | contrato do `SPX` | `13874+` — **S&P 500 Consolidated** (long 224.888 / short 367.597 / OI 1.948.056) | `13874A` — E-Mini S&P 500 (224.804 / 365.799 / 1.931.607) | `REFERENCE_COT_INSTRUMENTS["SPX"] = "13874+"`. O catálogo de preços (`CFTC_CONTRACT_MAP["US500"]`) continua no E-mini: são instrumentos diferentes e o teste garante que não colidem. |
| 2 | métrica do COT Velocity | variação da **fatia longa** em pontos percentuais (NIKKEI +10,91; NZD −7,15) | variação percentual do **net** (NIKKEI +232,68; NZD −60,16) | `_share_change()` (Δ long share), igual ao `Net % Change` do board. |
| 3 | janela do painel *Quarterly* | **11 relatórios** (2026-07-28) — ajuste medido: erro médio 0,09 p.p. contra 2,38 p.p. com 13 | 13 relatórios | `QUARTERLY_LAG = 11`. |
| 4 | janela do COT Trends | **12 pontos** semanais (31/07 → 16/10) | 13 | `_TREND_WEEKS = 12`. |
| 5 | janela do COT Data History | desde **2025-04-01** (80 pontos, `Apr 4, 2025 → Oct 16, 2026`) | 104 semanas (2 anos) | filtro `published_date >= 2025-04-01`, constante `HISTORY_START`. |
| 6 | carimbo *Last Update* | sexta de publicação às 16:10:31 ET | data do relatório (terça) sem hora | `publication_stamp()` em `America/New_York`. |
| 7 | carimbo *Next update* | contagem até a próxima sexta 16:10 ET | sexta 21:30 UTC contada da data do relatório | `next_update()` a partir do carimbo de publicação. |
| 8 | formatação do Open Interest | `1948K`, `24K`, `5820K` (piso em milhar, sem decimais) | `1.9M`, `24K` | formatação K no cliente; Δ Open Interest segue inteiro com separador (`2.705`). |

### O que **não** é divergência de dados

- As 22 outras linhas do board casam célula a célula (long, short, Δ long, Δ short,
  long %, short %, net % change, net position, open interest, Δ open interest).
- O COT Data History (USD) reproduz as 9 colunas das 15 linhas visíveis.
- A série do Trends é exatamente `long / (long + short)` (o desvio de 1,48 p.p.
  que aparece num primeiro decode é o offset de baseline do rótulo do eixo, não
  do dado).
- O `Net % Change` do clone já era correto (Δ da fatia longa em p.p.). A
  documentação em `PAGE_CLONES.md` é que dizia `(net − net anterior)/|net anterior|`
  e foi corrigida.

### Cobertura do feed (não é divergência de cálculo)

O gráfico do History no snapshot tem **79 pontos** (contados pela quantidade de
barras do SVG); o feed CFTC atual entrega **81** no mesmo intervalo
(`2025-04-04 → 2026-10-16`). As duas semanas extras são relatórios que o export
do Looker não plotou — o clone mostra os dois, o que é estritamente mais
completo. Por isso o clone imprime 28 rótulos de data no eixo (27 no original)
e as barras ficam ~0,5 px mais estreitas; nenhum valor é diferente.

### Anomalia do original (não replicada)

A linha do relatório de **2026-09-15** aparece como `Sep 19, 2026` (um sábado) na
tabela e no eixo do Trends; todas as outras semanas são a sexta seguinte à terça
(report + 3). O gráfico do Trends mostra o intervalo de 8 dias entre 11/09 e
19/09 e volta a 6 dias para 25/09, o que confirma um erro de data na fonte da
matriz — não uma regra. O clone mantém a regra da sexta (2026-09-18) e registra a
diferença em uma linha só.

## 3. Divergências de UI

| página | original | clone (antes) |
|---|---|---|
| Latest | título `Latest COT Report (Non-Commercial)`, parágrafo fixo sobre o relatório CFTC, barras Long/Short por contrato, tabela com a linha `Last update:` | só a tabela, com subtítulo inventado (`23 of 23 contracts reported`) e rodapé inventado |
| Velocity | barras **horizontais**, símbolo no eixo Y, eixo X em %, uma cor por painel (`#ef6261` semanal, `#bdbdbd` mensal, `#669df6` trimestral), ticks automáticos (−10…15 / −40…10 / −20…30) | barras verticais coloridas por sinal, rótulos rotacionados |
| Trends | degraus (sem interpolação), cores `#ffb300 #ffccbc #ffecb3 #c8e6c9 #5c6bc0 #e1bee7 #e57373`, eixo Y de 10 em 10, rótulo `Jul 31` | polilinha com cores próprias, eixo Y em 25 %, rótulo `07/31` |
| History | barras `#3f48cc`/`#ee6262` sem alpha, linha Long % `#ffff00` 4 px, legenda inline, eixo esquerdo 0–100 % (25 %), direito 0–60K (10K), rótulo `4/4/25` | alpha 0,85, linha `#ffd400`, eixo direito no máximo da série, rótulo `MM-DD` |
| todas | par Last Update/Next update em tabela `#4b4952` | par em cartões `#3a3840`, sem hora |

### Geometria transcrita (px do canvas do export)

Os valores abaixo foram lidos dos SVG originais com
`py scripts/inspect_reference_svg.py <página> --chart <n>` e são os usados no
clone. Não são aproximações de proporção: são as coordenadas do export.

| gráfico | viewBox | plot | marcas |
|---|---|---|---|
| Latest Long/Short | 1571×457 | 140,32 1411×356 | 23 barras de 49 px (passo 61,35), empilhadas em 100 %; rótulos em duas linhas (y 416,5 / 442,5, 20 px); legenda `Long`/`Short` em swatches 32×16 |
| Velocity | 472×774 | 92,43 335×681 | barras horizontais de 24 px (passo 29,61), zero em x 226, símbolos à direita de x 87,5, escala no rodapé y 747,6 |
| Trends | 1401×696 | 73,50 1288×567 | legenda em y 29/36 (traço 40 px, texto 20 px), eixos sólidos `#bdbdbd`, Y de 10 em 10 (24 px), X de 4 em 4 dias alternando y 649,4 / 680,4 |
| History | 1494×600 | 60,39 1377×501 | barras de 14 px, linha Long % `#ffff00` 4 px em degraus, uma gridline sólida em 50 %, eixos 0–100 % (esq.) e 0–60K (dir.) a cada 25 % / 10K |

O export ainda contém um segundo gráfico do Latest, `Weekly flow` (400×474),
posicionado em `left=1611` — fora do canvas de 1600 px, portanto invisível na
página original. Ele não foi reproduzido; o clone não inventa widget que o
original não mostra.

O canvas do export é 1600×1500 com `transform: scale(0.688)`; o clone usa a
mesma geometria em unidades do SVG (viewBox), então as proporções se mantêm em
qualquer largura de viewport.

## 4. Fontes alternativas (e por que a atual basta)

| fonte | o que entrega | situação |
|---|---|---|
| **CFTC Public Reporting API** (`publicreporting.cftc.gov`, Socrata) | Legacy Futures-Only `6dca-aqww` (usada), Legacy Combined `jun7-fc8e`, Disaggregated `72hh-3qpy`, TFF `gpe5-46if`, CIT `4zgm-a668` | **primária**: sem chave, sem licença, semanal; reproduz a matriz célula a célula. |
| CFTC bulk files (`fut_fin_xls.zip`, `fut_disagg_xls.zip`) | mesmos dados, arquivo anual | fallback offline/carga histórica longa (1 request por ano). |
| Nasdaq Data Link (Quandl) `CFTC/...` | COT normalizado | requer chave e plano pago; mesma origem CFTC — sem ganho de fidelidade. |
| Barchart / Investing.com / TradingView | COT apresentado ao varejo | sem API pública estável, sem histórico completo e sem garantia de contrato; usar só como conferência visual. |
| CME "Commitments of Traders" (site próprio) | relatório por exchange | subconjunto do CFTC; não cobre ICE/CBOE. |

Conclusão: a divergência era de **mapeamento** (`SPX` Consolidado) e de
**fórmula/janela** (Velocity, Trends, History), não de fonte. Nenhuma fonte
alternativa é necessária — e trocar de fonte perderia a rastreabilidade do código
CFTC (`cftc_contract_market_code`) que hoje permite provar cada célula.

## 5. Mudanças implementadas

- `providers/cot.py` — `SPX → 13874+`, comentário com a evidência; helper de
  fuso/horário de publicação.
- `api/cot_service.py` — `publication_stamp()`, `next_update()` (sexta 16:10 ET),
  `_share_change()` + lags 1/4/11 no Velocity, janelas de Trends (12) e History
  (2025-04-01), eixo de contratos arredondado para 10K no History, textos e
  ordenação dos gráficos do Latest.
- `src/CotPages.jsx` + `src/styles.css` — as quatro páginas recompostas com a
  geometria, cores e rótulos do original: barras 100 % empilhadas no Latest,
  legenda dentro do SVG no Trends (em datas de publicação), barras de 24 px e
título dentro do SVG no Velocity, gridline única de 50 % e linha em degraus no
  History. Tabelas sem separadores de linha, header de 60 px e 40 px por linha.
- `scripts/inspect_reference_svg.py` — decodificador dos SVG do export (usado
  para transcrever a geometria acima).
- `tests/test_cot_board.py` — corrige as asserções que fixavam as fórmulas
  erradas (SPX E-mini, Velocity em % do net, trimestre de 13 semanas).
- `tests/test_cot_reference_parity.py` — novo: compara o serviço com os números
  decodificados dos snapshots (sem rede).
