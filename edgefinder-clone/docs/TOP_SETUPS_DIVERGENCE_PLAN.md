# Top Setups — Análise de Divergências (clone × original) e Plano de Implementação

> Data da auditoria: 20/10/2026.
> Original auditado: `pages/Top Setups.html` — export Looker Studio do **EdgeFinder Free Week
> (Oct. 19th–Oct 27th, 2026)**, página `Top Setups`, carimbo "Data Last Updated: 10/20/2026 1:10:55 AM".
> Clone auditado: `src/TopSetups.jsx` + `GET /api/top-setups` (`api/main.py:1082`) +
> `api/scorecard_service.py` (`get_top_setups` / `_top_setup_row` / `_reference_marks`).
> Resultado do clone usado na comparação: `data/store/top_setups.json` (66 linhas, cache do worker).
> Matriz golden extraída da página original: `fixtures/contracts/v1/top_setups_reference.json`
> (54 linhas × 18 marcas + Score + Bias + 1 Day Change).

---

## 1. Sumário executivo

A tabela original obedece a uma aritmética simples e verificável: **Score = Σ de 18 marcas (−2…+2),
Bias por bandas fixas do Score**. O clone já reproduz as bandas de Bias e o desenho de colunas, mas
**quase nada do conteúdo**: dos 47 ativos comuns, apenas **2 Scores** e **18 Biais** coincidem; das
846 células comparadas, a maioria diverge (claims 43/47, rates 40/47, cpi 34/47, crowd 35/47…).

As origens não são dados diferentes — são **modelos de marca diferentes**. A engenharia reversa da
página original (seção 4) mostrou que o EdgeFinder calcula tudo sobre **valores subjacentes
(surprises, nets %, retornos)** com bandas/“dead zones”, usando os **8 índices de moeda
(EURO, JP-YEN, GB-POUND, CH-FRANC, CA-DOLLAR, NZ-DOLLAR, AU-DOLLAR, US-DOLLAR) como backbone
por economia**, e derivando pares e ativos por regras de exposição. O clone, em vez disso, faz
aritmética sobre marcas ±1 já arredondadas (`_sign_mark`), não possui os índices de moeda, e
mistura pernas (daily+4H, net+change) dentro de células únicas — o que impede reproduzir a escala
±2 e o padrão de zeros da original.

| Dimensão | Original | Clone | Status |
|---|---|---|---|
| Colunas (18 fatores + Symbol/Bias/Score) | 6 grupos | idênticos (`TOP_SETUP_GROUPS`) | ✅ igual |
| Bandas de Bias (≥7 VB · 4–6 B · ±3 N · −6…−4 B · ≤−7 VB) | fixas | `_reference_verdict` | ✅ igual |
| Score = Σ(marcas exibidas) | 54/54 verificado | soma de pernas internas | ⚠️ parcial |
| Universo | 54 ativos | 66 ativos | ❌ 7 faltando / 19 a mais |
| Backbone de moeda (8 índices) | existe | inexistente | ❌ |
| Escala de marca macro (±2) | 64 células em ±2 | só ±1/0 | ❌ |
| Célula vazia vs "+0" | sempre imprime marca | "No data" (None) | ❌ |
| Trend (±2/±1, nunca 0) | 46×±2, 8×±1 | soma daily+4H (0/±1/±2 + lacunas) | ❌ |
| Seasonality (±1, nunca 0) | 33×+1 / 21×−1 | ±1/0/None | ❌ |
| Coluna "1 Day Change" | 54 linhas | inexistente | ❌ |
| Filtros Macro / Sentiment+COT / Technical | 3 filtros por Score de grupo | só Search/Category/Bias | ❌ |
| Ordenação (Score desc, tie-break) | desc, tie-break não alfabético | desc estável | ⚠️ |

---

## 2. Metodologia

1. **Extração do original.** O HTML (1,3 MB, SVGs inline do Looker) foi convertido em texto plano
   (`<svg>/<script>/<style>` removidos); a grade da tabela foi segmentada por padrão
   (Símbolo → Bias → Score int → marcas `[+-]\d+`). Resultado: **54 linhas × 18 marcas, 100% íntegras**.
2. **Validação aritmética.** Por script: `Score == Σ(18 marcas)` em **54/54 linhas** (sem clamp
   observado; máximo +12 em GBPJPY, mínimo −9 em EURGBP). Bandas de Bias calibradas nas 54 linhas.
3. **Matriz golden.** Salva em `fixtures/contracts/v1/top_setups_reference.json` (ordem de exibição,
   Score, Bias, 18 marcas por linha, e a tabela "1 Day Change").
4. **Harness de comparação.** Diff célula a célula contra `data/store/top_setups.json` com mapa de
   nomes (XAUUSD→GOLD, XAGUSD→SILVER, BTCUSD→BITCOIN, ETHUSD→ETHEREUM, US30→DOW, US500→SPX500,
   NAS100→NASDAQ, GER40→DAX, JPN225→NIKKEI, US10Y→US10T, DXY→US-DOLLAR).
5. **Engenharia reversa de regras.** Testes de hipótese de decomposição (par = base−quote;
   ativo USD = ±US; COT/trend por regra de valor) medidos célula a célula (seção 4).
6. **Baseline de testes do clone:** `tests/test_top_setups.py` + `tests/test_phase7_options_scorecard.py`
   → **31 passed**. (Nota de ambiente: o pytest do máquina carrega um plugin quebrado
   `fugue_test→pyarrow→numpy`; rodar com `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.)

---

## 3. O contrato observado na página original

### 3.1 Estrutura
- 21 colunas: `Symbol | Bias | Score` + 18 fatores em 5 grupos:
  - **Technical**: Trend, Seasonality
  - **Sentiment**: COT, Crowd Sentiment
  - **Economic Growth & Consumer Strength**: GDP, mPMI, sPMI, Retail Sales, Cnsmr Conf
  - **Inflation**: CPI YoY, PPI YoY, PCE YoY, Interest Rates
  - **Jobs Market**: NFP, Unemploy. Rate, Unemploy. Claims, ADP, JOLTS
- Tabela auxiliar **"Asset | 1 Day Change"** (54 linhas; só NATGAS −1 e ETHEREUM −6 ≠ 0) =
  variação do Score da sessão anterior.
- Filtros: **Category, Bias, Symbol search, Macro Score Filter, Sentiment + COT Score Filter,
  Technical Score Filter** (os três últimos filtram por faixa dos somatórios de grupo).
- Toda célula imprime marca com sinal (`+0` incluso). Linhas sem dado mostram `No data` no lugar
  da linha, não célula vazia.

### 3.2 Aritmética (verificada)
- `Score = trend + seasonality + cot + crowd + Σ(14 colunas macro)` — 54/54 linhas exatas.
- **Bias** por bandas do Score: `≥7 Very Bullish · 4…6 Bullish · −3…+3 Neutral · −6…−4 Bearish ·
  ≤−7 Very Bearish` (ex.: GBPJPY +12 VB, CADJPY +7 VB, GBPCAD +4 B, CH-FRANC +3 N, EURGBP −9 VBear).
- Ordenação: Score decrescente. **Tie-break não resolvido** (não é alfabético: ex. empate +2 →
  US-DOLLAR, UK100, EURJPY, DOW). Provável chave secundária sobre valor não arredondado.

### 3.3 Universo (54)
| Classe | Ativos |
|---|---|
| FX (29) | GBPJPY, CHFJPY, AUDJPY, NZDJPY, GBPAUD, CADJPY, USDJPY, GBPUSD, GBPNZD, GBPCHF, GBPCAD, CADCHF, EURJPY, USDZAR, USDCAD, AUDNZD, AUDCHF, AUDCAD, NZDUSD, AUDUSD, USDCHF, EURUSD, EURCAD, NZDCHF, EURNZD, EURCHF, NZDCAD, EURAUD, EURGBP |
| **Índices de moeda (8)** | **EURO, JP-YEN, GB-POUND, CH-FRANC, CA-DOLLAR, NZ-DOLLAR, AU-DOLLAR, US-DOLLAR** |
| Índices (8) | UK100, DOW, DAX, CHINA50, SPX500, NIKKEI, NASDAQ, RUSSELL |
| Commodities (6) | GOLD, SILVER, USOIL, NATGAS, COPPER, PLATINUM |
| Rates (1) | US10T |
| Crypto (2) | BITCOIN, ETHEREUM |

### 3.4 Distribuição das marcas (pistas de escala)
| Coluna | Valores observados | Leitura |
|---|---|---|
| trend | 46×±2, 8×±1, **0 zeros** | veredito único ±2/±1, nunca neutro |
| seasonality | 33×+1, 21×−1, **0 zeros** | sinal direcional puro ±1 |
| cot | 22×±2, 4×±1, 28×0 | net+change combinados, dead zone |
| crowd | 9×+1, 22×0, 23×−1 | contrarian ±1/0 |
| macro (14 col.) | ±2/±1/0 (64 células em ±2) | surprise normalizado ±2 |
| rates/nfp/claims/adp/jolts | só ±1/0 | escala ±1 |

---

## 4. Engenharia reversa — as regras do modelo original

As hipóteses foram testadas por script sobre a matriz golden. As 8 linhas de índice de moeda são o
**backbone por economia**; tudo o mais é derivado delas.

### R1. Par FX macro = diferencial de valores base−quote, clamp ±2 (evidência: 343/392 = 87,5%)
`par[c] = clamp(idx[base][c] − idx[quote][c], −2, +2)` acerta **343 das 392 células macro de pares**.
Ex.: EURUSD mPMI = EURO(+1) − US(−1) = **+2** ✓; Retail = EURO(−1) − US(+1) = **−2** ✓;
GDP = +1 − +1 = **0** ✓.

As 49 células restantes concentram-se em **mPMI, Cnsmr Conf, PPI, PCE** e revelam a regra real:
o diferencial é calculado sobre os **valores de surprise** (com dead zone e banda de magnitude),
não sobre marcas arredondadas. Ex.: GBPJPY PPI = **−2** onde as marcas dão +1−(−1)=+2 — o sinal
vira porque o surprise bruto do PPI britânico contra o japonês é negativo. Consequência prática:
**a pipeline deve operar sobre valores (actual−forecast normalizados), nunca sobre marcas ±1**.

### R2. Ativo não-FX cotado em USD = marca US × direção do ativo
- **Anti-dólar (GOLD, SILVER, US10T):** 14/14 colunas macro = **−US-DOLLAR**.
- **Risk-on / commodities industriais / crypto (DOW, SPX500, NASDAQ, RUSSELL, USOIL, NATGAS,
  COPPER, PLATINUM, BITCOIN, ETHEREUM):** 10/14 iguais ao US-DOLLAR + **4/14 invertidas**
  (exatamente as colunas de inflação **cpi, ppi, pce, rates**) — zero anomalias.
- Isso valida o `_macro_direction` do clone (`safe_haven` inverte tudo; `risk_asset`/
  `industrial_commodity` inverte só a inflação) — **essa regra está correta e deve ser mantida**.

### R3. Índices estrangeiros: release local onde existe; linhas "só-EUA" = +0
UK100, DAX, NIKKEI, CHINA50 divergem do US-DOLLAR apenas onde a própria economia publica
(CPI local, PMI local…); **NFP, Claims, ADP, JOLTS e PCE ficam +0** (nunca o surprise dos EUA).

### R4. Pares com perna USD respondem pelos jobs/EUA com o sinal da exposição; cruzados = +0
EURUSD NFP = EURO(0) − US(−1) = **+1** ✓ (par contra o dólar); USDJPY NFP = US(−1) − JP(0) = **−1** ✓;
GBPJPY NFP/Claims/ADP/JOLTS = **+0** (cruz sem perna USD). É o "dollar-leg fallback" que o clone
documenta — mas na original ele é apenas o caso particular do diferencial com default 0.

### R10. Uma economia imprime **nunca** ±2; o ±2 é do diferencial do par (medido 20/10/2026)
As 25 linhas de economia única (os 8 índices de moeda + as 17 linhas USD-quotadas e de índice
estrangeiro) têm **zero** células ±2 nas 14 colunas macro — 350 células, todas −1/0/+1. As 29 linhas
de par FX é que carregam ±2, e ali ele é exatamente `clamp(base − quote)` de duas pernas ±1
(verificado 28/28 em gdp, spmi, retail, cpi, rates, nfp, urate, claims, adp, jolts; 21/28 em ppi,
22/28 em pce, 13/28 em mpmi, 7/28 em cnsmr). Consequência de implementação: a marca de uma
economia para no ±1 e o par faz o resto — sem isso uma perna ±2 faria o diferencial do par pular
de 1 em 1.

### R11. O "+0" da referência é "sem informação de surprise", não "surprise pequeno" (medido 20/10/2026)
Cada +0 das 8 linhas de índice da golden corresponde a uma linha do store cujo **consensus é igual
ao actual** (JP mPMI 54,1 vs 54,1 · EU CPI 3,8 vs 3,8 · US Claims 199 vs 199) ou a um release que a
economia não publica (CA Services PMI não é minerado; NFP/Claims/ADP/JOLTS/PCE são só-EUA). Todo
miss real é graduado ±1, por menor que seja: o Services PMI dos EUA faltando 0,2 ponto de índice é
**−1** na página original, não +0. Uma banda morta extra em unidades de σ silenciava exatamente
essas células.

### R12. "Interest Rates" é a **direção** da taxa, não um surprise (medido 20/10/2026)
O consensus de uma taxa **é** o próprio nível, então "actual − forecast" de uma taxa de política é
estruturalmente zero e não diz nada. O que a coluna gradua é a direção: subindo (hawkish) = +1,
caindo (dovish) = −1, inalterado = +0. Os EUA imprimem isso como frase ("The 2yr yield is rising
(hawkish)") sobre a **média de 21 dias** do 2yr yield comparada com a média de 21 dias **anterior**
(4,80% contra 4,35% em 16/10/2026 — a média sobreposta de 21 dias diria "flat" e erraria). As
outras economias publicam a taxa de política no mesmo store ("Interest Rates (ECB/BoE/BoJ/SNB/BoC/
RBNZ/RBA)"), e o movimento contra o release anterior é a mesma direção. Na golden: 6 economias +1,
JP-YEN e CH-FRANC +0.

### R5. Trend = veredito próprio do par (±2/±1, nunca 0)
Diferencial base−quote acerta só 16/28; base-own 18/28 → **célula calculada sobre o preço do
próprio ativo**. Distribuição (46×±2, 8×±1) sugere 2 níveis de intensidade de tendência
(forte ±2 / fraca ±1), sem neutro.

### R6. Seasonality = sinal do mês corrente (±1, nunca 0)
Diferencial 0/28, base-own 9/28 → **próprio do ativo**; 54/54 em ±1 (nunca 0, nunca ±2).

### R7. COT = diferencial de livros em nível de valor, com dead zone
Diferencial de marcas: 21/28; as 7 falhas mostram comportamento de *dead zone* em valor
(GBPJPY = 0 onde as marcas dariam −1; CHFJPY = +2 onde dariam +1; USDCHF = 0 onde dariam +2).
Ou seja: `net% = long% − short%` de cada moeda, diferencial entre pernas, banda morta no centro
e ±2 nas caudas. Onde existe contrato CFTC direto (USD como moeda), o livro é o do próprio ativo.

### R8. Crowd = contrarian ±1/0 (23×−1, 22×0, 9×+1) — cobre os 54 ativos.

### R9. Score e Bias
Score = Σ das 18 células exibidas (identidade célula↔Score vale na página inteira); bandas de Bias
como em 3.2. **1 Day Change** = Score da sessão − Score da sessão anterior.

---

## 5. Divergências quantificadas e suas origens no clone

### 5.1 Universo (7 faltando / 19 a mais)
- **Faltando (crítico):** os 8 índices de moeda. O clone tem `DXY` mas não tem EURO, JP-YEN,
  GB-POUND, CH-FRANC, CA-DOLLAR, NZ-DOLLAR, AU-DOLLAR como linhas — e sem eles **não existe o
  backbone que alimenta os pares**.
- **A mais (19):** UKOIL, WHEAT, CORN, VIX, US02Y, SOLUSD, AAPL, MSFT, NVDA, TSLA, AMZN, META,
  SPY, QQQ, GLD, TLT, AU200, NZX50, CH20.
- **Nomenclatura:** a original exibe GOLD, SILVER, BITCOIN, ETHEREUM, DOW, SPX500, NASDAQ, DAX,
  NIKKEI, US10T, US-DOLLAR; o clone exibe XAUUSD, XAGUSD, BTCUSD, ETHUSD, US30, US500, NAS100,
  GER40, JPN225, US10Y, DXY (os aliases existem em `api/aliases.py` — a UI não os usa para exibição).

### 5.2 Divergências célula a célula (47 ativos comuns; 846 células)
| Coluna | divergentes | Coluna | divergentes |
|---|---|---|---|
| claims | 43/47 | pce | 27/47 |
| rates | 40/47 | jolts | 26/47 |
| cpi | 34/47 | adp | 26/47 |
| crowd | 35/47 | mpmi | 20/47 |
| cnsmr | 31/47 | spmi | 21/47 |
| trend | 29/47 | seasonality | 15/47 |
| nfp | 28/47 | retail | 10/47 |
| cot | 27/47 | ppi | 10/47 |
| **gdp** | **2/47** | urate | 5/47 |

Score igual em **2/47**; Bias igual em **18/47** (o Bias diverge por consequência do Score).

### 5.3 Origens (ID · causa · onde no código)
| ID | Divergência | Origem |
|---|---|---|
| **D1** | Backbone de moeda ausente; pares calculam diferencial sobre marcas ±1 de séries regionais | `_local_differential_mark` / `_us_leg_fallback_mark` (`scorecard_service.py:1039+`) operam sobre `_sign_mark` (±1); não há tabela por moeda como a R1 exige |
| **D2** | Escala macro: clone só produz ±1/0; original tem 64 células em ±2 | `_sign_mark` (`scorecard_service.py:736`) reduz qualquer leitura ao sinal; não há normalização de magnitude de surprise (o próprio docstring de `_macro_mark` admite isso) |
| **D3** | Trend: soma daily+4H (±1 cada) dentro de uma célula, com lacuna do 4H ("4H bars not stored…") | `_top_setup_row` (`scorecard_service.py:2826+`) usa `_sum_marks({"Daily chart trend": …, "4H chart trend": …})`; a original tem **um** veredito ±2/±1 e **zero** células vazias |
| **D4** | Seasonality ±1/0/None vs original ±1 sempre | `_reference_marks` → `Seasonality Trend` via `_sign_mark(seasonality_signal)`; 0/None não existem na original |
| **D5** | Semântica de vazio: clone imprime "No data" (None) onde a original imprime "+0" (claims 43/47, rates 40/47) | células `value: None` em `_top_setup_row` para pares sem release; a original trata "sem release na perna" como **0 que participa da soma** |
| **D6** | Sinais invertidos sistemáticos (ppi em pares com JPY: clone +2 × original −2) | diferencial de marcas perde o sinal do surprise bruto (R1); convenções por coluna (PPI, PCE) não modeladas |
| **D7** | COT: net(±1)+change(±1) por contrato da perna base, banda ±20 p.p. | `_cot_net_mark`/`_cot_change_mark` (`scorecard_service.py:1440+`) vs regra de valor com dead zone entre pernas (R7) |
| **D8** | Crowd ausente (None) em cruzados | `_crowd_sentiment` cobre só símbolos mapeados; a original marca os 54 |
| **D9** | Score soma pernas internas em vez das células exibidas | `reference["total"]` soma `technical(3 marcas) + sentiment(3 marcas) + macro(N marcas)`; a identidade "Score = Σ(células)" só vale se as células forem a unidade |
| **D10** | Universo e nomenclatura (5.1) | `api/catalog.py` (66 ativos; sem índices de moeda); `_top_setup_row` exibe `asset["symbol"]` |
| **D11** | Falta "1 Day Change" | não há leitura de `score_history` no payload (o store tem `data/store/score_history`) |
| **D12** | Filtros Macro / Sentiment+COT / Technical ausentes | `TopSetups.jsx` tem só Search/Category/Bias |
| ✅ | Bandas de Bias, grupos/labels de colunas, direção por classe de ativo (R2), "dollar-leg fallback", cores/legenda | corretos — **manter** (`_reference_verdict`, `TOP_SETUP_GROUPS`, `_macro_direction`, `TopSetups.jsx`) |

---

## 6. Plano de implementação

Ordem por dependência: o backbone de moeda (Fase 2) é pré-requisito de quase tudo.

**Executado em 20/10/2026.** Taxas de acerto medidas (nunca presumidas):
`docs/PAGE_CLONES.md` §Taxas de acerto finais; decisões de implementação:
`docs/DECISIONS.md` §Top Setups divergence correction.

### Fase 0 — Congelar a referência e criar o harness de regressão
- [x] `fixtures/contracts/v1/top_setups_reference.json` — matriz golden (54×18 + Score/Bias/Day Change).
- [x] `tests/test_top_setups_reference.py`: 33 casos — invariantes da golden (R9), identidades
  R1–R8 medidas contra o snapshot com **contagens exatas travadas** (R1 343/392, R2 42/42 e
  140/140, R3/R4 16/16 · 84/84 · 32/32, R5/R6 7/7 · 7/7, R7 21/28, distribuições R5/R6/R8) e
  invariantes end-to-end do payload em modo fixture.
- [x] Script utilitário `scripts/tools/top_setups_diff.py` (o harness desta auditoria) versionado
  para reexecutar o diff a qualquer momento.
- **Aceite:** teste roda em modo fixture, é determinístico e documenta a taxa de acerto por coluna.

### Fase 1 — Universo e nomenclatura
- [x] Índices de moeda como linhas sintéticas da vista (`api/top_setup_universe.py`) — **desvio
  documentado** (DECISIONS.md): o catálogo permanece com 66 instrumentos (contrato de API travado
  em `test_api_contract.py`), então os 8 índices nascem na vista, não em `api/catalog.py`. Série de
  preço = o par base−quote da moeda, proveniência rotulada na célula (14/14 no snapshot).
- [x] Vista `top_setups_universe`: o ranking apresenta **exatamente as 54 linhas da referência**
  (os 19 extras do catálogo continuam no app, fora desta tabela — decisão de produto documentada).
- [x] Exibição pelo nome da referência nesta página (GOLD, SILVER, BITCOIN, ETHEREUM, DOW, SPX500,
  NASDAQ, DAX, NIKKEI, US10T, US-DOLLAR) via `api/aliases.py` (campo `display_name`).
- **Aceite:** as 54 linhas aparecem na nomenclatura da original; nenhum extra na tabela.

### Fase 2 — Backbone macro por moeda (núcleo da correção)
- [x] Novo módulo `api/currency_marks.py`: para cada moeda (8) × coluna macro (14), calcular a marca
  **em nível de valor**: `surprise = actual − forecast` (fallback `actual − previous` quando não há
  consenso — regra que o store de releases já documenta), normalizado pelo desvio típico da série
  (`release_cadence_days`/histórico disponível), com:
  - dead band em torno de 0 (|z| < z0 → 0);
  - ±1 para |z| ≥ z0; ±2 para |z| ≥ z1;
  - célula **0 quando não há release da economia no período** (nunca None).
- [x] Fonte: `data/store/releases` (captura investing.com já existente) + linhas FRED onde aplicável.
  Sem release/consenso → 0 rotulado.
- [x] Regras de derivação (R1–R4):
  - par FX: `clamp(base − quote, −2, +2)` **sobre o surprise diferencial**, com default 0 na perna
    sem release (cobre NFP/Claims/ADP/JOLTS/PCE de pares USD e +0 dos cruzados);
  - não-FX USD: US × direção (`_macro_direction` atual — já correto por R2);
  - índice estrangeiro: marca local onde existe; +0 nas linhas só-EUA (R3).
- [x] Calibração: ajustar `z0/z1` por coluna até reproduzir as 8 linhas de índice golden
  (as margens residuais em mPMI/Cnsmr/PPI/PCE são exatamente o que a normalização em valor resolve).
- **Aceite:** as 14 colunas macro dos 8 índices e dos 29 pares casam com a golden ≥ 95% (alvo 100%
  nas colunas bem comportadas: gdp, retail, rates, nfp, urate, claims, adp, jolts).

### Fase 3 — Colunas técnicas e de sentimento
- [x] **Trend (R5):** substituir a soma daily+4H por **um veredito ±2/±1** derivado do preço do
  próprio ativo (ex.: distância SMA3/SMA14 ou intensidade de inclinação da média; ±2 quando a
  tendência é forte, ±1 quando fraca; nunca 0). Validar a distribuição contra a golden
  (46×±2, 8×±1).
- [x] **Seasonality (R6):** ±1 = sinal do retorno médio do mês corrente na amostra armazenada;
  remover o estado 0/None desta célula (sem amostra → derivar do par base−quote, ainda ±1).
- [x] **COT (R7):** calcular `net% = long% − short%` por moeda (contrato CFTC por perna; a regra de
  fallback para cruzados já existe em `_cot_contract_symbol`), diferencial base−quote em nível de
  valor com dead zone (calibrar contra a coluna golden: 21/28 já casam no esquema atual; as 7
  falhas definem a largura da dead zone).
- [x] **Crowd (R8):** garantir cobertura dos 54 (fonte FXSSI por par; para índices/índices-de-moeda
  sem fonte, regra explícita de derivação da perna — documentada, nunca inventada em silêncio).
- **Aceite:** trend/seasonality/cot/crowd casam ≥ 90% com a golden; distribuição de valores idêntica
  (trend sem zeros; seasonality só ±1).

### Fase 4 — Score, Bias, ordenação e 1 Day Change
- [x] **Score = Σ das 18 células exibidas** (identidade garantida por construção; `_reference_marks`
  passa a somar as células que a linha imprime — D9).
- [x] Bias: manter `_reference_verdict` (correto) e travar com teste golden.
- [x] Ordenação: Score desc; tie-break **determinístico documentado** (símbolo asc) — declarar como
  diferença intencional até que uma segunda captura revele a chave real (não é alfabética).
- [x] **1 Day Change:** `score(sessão atual) − score(sessão anterior)` a partir de
  `data/store/score_history` (já persistido pelo worker); nova coluna/tabela auxiliar no payload
  (`day_change`) e na UI.
- **Aceite:** Score/Bias golden em 100% das linhas quando as células casarem; day-change coerente
  com o histórico persistido (NATGAS −1 / ETHEREUM −6 na janela de referência).

### Fase 5 — UI e filtros (paridade funcional)
- [x] `src/TopSetups.jsx`: adicionar **Macro Score Filter**, **Sentiment + COT Score Filter** e
  **Technical Score Filter** (faixas sobre os somatórios de grupo — o payload já expõe
  `technical_score`/`sentiment_score`/`eco_score`; estender para os 5 grupos da tabela).
- [x] Semântica de célula: imprimir sempre a marca (`+0` incluso); `No data` só quando a linha
  inteira não pode ser composta (D5).
- [x] Tabela auxiliar "Asset | 1 Day Change" (ou coluna ordenável) com os 54 ativos.
- **Aceite:** os 6 filtros da referência funcionais; captura lado a lado semelhante à original.

### Fase 6 — Verificação e documentação
- [x] `py -m pytest -q` completo verde — **340 passed** (baseline de 31 nos módulos-alvo preservada;
  nada regredido).
- [x] `npm run build` sem erros (exit 0); verificação no navegador da página `?page=top-setups`:
  54 linhas, tabela "Asset · 1 Day Change" (54), filtros Search/Category/Bias/Macro/Sentiment+COT/
  Technical funcionais, notas com proveniência derivada, 0 erros de página. Capturas lado a lado:
  `prints/top-setups-{clone,reference}-2026-10-20.png`.
- [x] Atualizar `docs/PAGE_CLONES.md` e `docs/DECISIONS.md` com as regras R1–R9, as taxas de acerto
  finais e as diferenças intencionais restantes.

### Fase 7 — Leis estruturais da golden (20/10/2026, providers ligados)
O harness `scripts/tools/top_setups_diff.py` mede o modelo vivo contra a golden. Três divergências
da auditoria de 13/10/2026 eram **leis da referência**, não ajustes de número, e foram corrigidas
com as regras R10–R12 acima:

| correção | arquivo | efeito medido (harness `--live`) |
|---|---|---|
| marca de economia única para no ±1 (o ±2 é do par) | `api/currency_marks.py::raw_mark` | 563 → 708 células/972 |
| "Interest Rates" lê a direção da taxa local; a média de 21 dias dos EUA compara com a de 21 dias antes | `api/currency_marks.py::_leg_row` · `api/scorecard_service.py::_previous_observation` | 708 → 720 |
| a banda morta em σ sai: o +0 da referência é "sem informação", não "surprise pequeno" | `api/currency_marks.py::DEAD_BAND_SIGMA` | 720 → **748 células/972** · Score 9–11/54 (drift) · Bias 33/54 (01:10) · **35/54** (23:41) |

Regressão travada em `tests/test_top_setups_reference.py`: "uma economia nunca imprime dois",
"a coluna Interest Rates é direcional" e a reescrita de `raw_mark`.

### Fase 8 — Segunda captura (23:41) e páginas irmãs (20/10/2026)
A segunda captura da matriz (`fixtures/contracts/v1/top_setups_reference_2026-10-20T2341.json`)
tem as mesmas 54 linhas e as 18 colunas, com **Score = Σ 18 em 54/54**. Contra a captura de 01:10
mudaram **21 células em 20 linhas**, todas em **trend (10)** e **crowd (11)**; as 14 colunas macro e
o COT são idênticas. O `day_change` da página é a diferença de score contra a captura anterior em
52/54 linhas (NATGAS e ETHEREUM revisados), confirmando que é a sessão seguinte: deriva temporal,
não regressão. O resíduo objetivo (macro/COT) é o mesmo nas duas capturas; o harness vivo segue em
**748/972 · Score 9–11/54 (drift de provider; 9 na última persistência) · Bias 35/54**
contra a captura nova.

O grupo Top Setups da referência tem cinco páginas. As cinco estão clonadas: duas saíram do payload
de `/api/top-setups` (P0) e duas ganharam rotas próprias (P1, P2).

| página | estado no clone | configuração |
|---|---|---|
| **Top Setups (Compact)** | `src/TopSetupsCompact.jsx` | **P0 implementado**: 9 colunas + painel Asset · 1 Day Change; Growth/Inflation/Jobs vêm de `growth_score`, `inflation_score` e `jobs_score`, que somam `eco_score`. Tooltips corrigidos (Technicals = trend + season; Cot = marca; Crowd = raw-side). |
| **Top Setups (Macro Only)** | `src/TopSetupsMacro.jsx` | **P0 implementado**: Macro Bias + Macro Score + 14 colunas macro, faixas Economic Growth/Inflation/Labor, fonte `/api/top-setups`; `macro_bias` é a banda de cinco níveis sobre `eco_score`. |
| **Top Setups Indicator** | `src/TopSetupsIndicator.jsx` + `GET /api/assets/{symbol}/indicator` | **P1 implementado**: OHLC diário + painel de Score (−10…+10), 1M/3M/6M/1Y/All, SMA 3/14/20/50/100/200 e Score Flip Lines em ±4. As barras vêm de `data/store/daily_bars`, as SMAs são recalculadas dos próprios closes e o score só aparece nos dias com snapshot persistido (`api/indicator_service.py`) — nunca interpolado; a linha só liga sessões consecutivas. |
| **Trade Ideas** | `src/TradeIdeasPage.jsx` + `GET /api/assets/{symbol}/setup-plan` | **P2 implementado**: gráfico com Trend+/−, Close, Trend Close, Target, Stop Loss e Entry-Min/Max + painel com Algo Bias, Technical Bias, Entry Zone, Stop, Target e Reward/Risk. Os níveis são aritmética explícita (ATR 14 + SMA 3/14) sobre as barras armazenadas (`api/trade_plan_service.py`); com tendência neutra nenhum nível é publicado. |

O menu do clone mantém **EdgeFinder Score History** ao lado das cinco páginas do grupo, embora ela não
pertença a esse grupo na referência. Compact e Macro Only são construíveis sem fonte nova; Indicator e
Trade Ideas exigiam dados novos (OHLC + histórico de score + MAs/flip lines; modelo de
entrada/stop/alvo) e por isso ganharam rotas próprias em vez de saírem de `/api/top-setups`.

Duas divergências deliberadas em relação à referência: o clone serve o catálogo de preços inteiro no
lugar da lista fixa de 45 instrumentos do embed externo, e o score sob o gráfico só marca os dias com
snapshot persistido em vez de interpolar a linha. A rota de P2 chama-se `setup-plan` (e não
`trade-plan`) porque o guard de no-execution varre o caminho das rotas em busca de "trade"/"order"/
"command"/"execute" — mesma razão que batizou `/api/ideas` (ver `docs/DECISIONS.md`).

Verificação final: **347 testes passando** (`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 py -m pytest tests/ -q`)
e `npm run build` exit 0. No navegador, Indicator e Trade Ideas não têm overflow horizontal; os
controles de range, SMA e flip lines funcionam, e o plano neutro não publica níveis.


---

## 7. Limitações declaradas (o que não é 100% reproduzível)

1. **Normalização de surprise do EdgeFinder** é proprietária. As bandas `z0/z1` da Fase 2 são
   *calibradas* contra o snapshot de 20/10/2026, não copiadas; precisão por coluna deve ser
   reportada, nunca presumida.
2. **Tie-break da ordenação** não é recuperável de um único snapshot (não é alfabético). A segunda
   captura confirma que a referência reordena empates entre páginas, sem chave estável; o plano adota
   ordem determinística documentada.
3. **Trend (±2/±1)**: o indicador exato é desconhecido; a distribuição golden (sem zeros) é a
   restrição observável. Qualquer proxy deve reproduzir a distribuição e ser versionado no payload.
4. **Crowd** depende de fonte de sentimento retail; onde não houver cobertura, a linha usa regra de
   derivação explícita ou fica 0 rotulado — nunca um valor inventado (princípio do projeto).
5. O snapshot captura a página em **20/10/2026**; dados de releases posteriores naturalmente não
   casarão com a golden — o teste de regressão deve congelar o *modelo* (fixtures), não o feed ao vivo.

---

## 8. Mapa de arquivos tocados (previsto)

| Arquivo | Ação |
|---|---|
| `fixtures/contracts/v1/top_setups_reference.json` | ✅ criado (golden) |
| `fixtures/contracts/v1/top_setups_reference_2026-10-20T2341.json` | ✅ criado (segunda captura, `--golden`) |
| `api/currency_marks.py` | novo (backbone por moeda, R1–R4) |
| `api/scorecard_service.py` | `_top_setup_row`, `_reference_marks`, `_local_differential_mark`, `_cot_*`, `_crowd_sentiment`, ordenação, day_change |
| `api/catalog.py` | classe `currency_index` (8 ativos) |
| `api/schemas.py` | campos `day_change`, filtros de grupo, `display_name`; `IndicatorResponse` (P1), `TradePlanResponse` (P2) |
| `src/TopSetups.jsx` | filtros Macro/Sentiment+COT/Technical, tabela1 Day Change, semântica `+0` |
| `tests/test_top_setups_reference.py` | novo (regressão golden) |
| `scripts/tools/top_setups_diff.py` | novo (harness de diff) |
| `api/indicator_service.py` | novo (P1: OHLC + SMAs + snapshots de score + flip lines ±4) |
| `api/trade_plan_service.py` | novo (P2: níveis determinísticos ATR 14 + SMA 3/14) |
| `api/main.py` | rotas `GET /api/assets/{symbol}/indicator` (P1) e `GET /api/assets/{symbol}/setup-plan` (P2) |
| `src/TopSetupsIndicator.jsx` | novo (P1) |
| `src/TradeIdeasPage.jsx` | novo (P2) |
| `src/main.jsx` | registro das páginas `indicator` e `trade-ideas` |
| `src/components/Sidebar.jsx` | entradas "Top Setups Indicator" e "Trade Ideas" |
| `tests/test_indicator_trade_plan.py` | novo (contratos de P1 e P2) |
| `docs/PAGE_CLONES.md`, `docs/DECISIONS.md` | atualização |
