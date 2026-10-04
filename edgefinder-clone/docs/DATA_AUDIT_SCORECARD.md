# Auditoria de dados — Asset Scorecard

Data da auditoria: 2026-09-13 · símbolo auditado: XAUUSD · payload: `/api/assets/XAUUSD/scorecard-pack`

> **Atualização (mesma data, após revisar `Datasources/`):** várias conclusões
> abaixo foram **resolvidas ou corrigidas**. O documento novo é
> [`DATASOURCES_REVIEW.md`](DATASOURCES_REVIEW.md); o que mudou de fato:
>
> | afirmação original | estado agora |
> |---|---|
> | "Não existe consensus de mercado nas fontes gratuitas" | **incorreto** — o feed do ForexFactory (sugerido em `Datasources/economic_calendar.py`) fornece forecast. É a fonte do consensus atual |
> | "Sem fonte: Crowd sentiment" | **resolvido** — FXSSI Current Ratio (16 pares, ex.: XAUUSD 69% long / 31% short) |
> | "Retail $+3,22\%$ de surprise antigo" | **resolvido** — Surprise é `actual − forecast` do mesmo release; sem release publicado fica vazio com motivo |
> | "Technical Signal é fixture" | **corrigido** — era um hash do nome do símbolo (`hash('XAUUSD') = −0,70` → "Bearish"); agora é **SMA(3) vs SMA(14)** sobre as barras diárias persistidas (800 por ativo, 39/39 ativos) — a regra do widget "4H / Daily Chart Trend" |
> | "2 séries paradas desde jan/2024" | **corrigido** — CPI→`CPIAUCSL`, PPI→`PPIFIS`, Consumer Confidence→`UMCSENT` (todas atuais) |
> | "Long % + Short % = 70,53%" | **corrigido** — virou um split que soma 100% (89,99/10,01); a fatia do open interest é campo separado |
> | "ECO Score contradiz Economic growth" | **corrigido** — o score usa as mesmas leituras da tela, 6/6 entradas live |
> | defeitos #5 (séries inexistentes) | **não resolvível de graça** — PMI e ADP não têm série gratuita; as linhas ficam `n/a` e só enchem quando o release entra na janela do calendário |
> | defeitos #9, #10 (limiar da marca, filtros decorativos) | **em aberto** — sem mudança nesta rodada |
>
> As seções seguintes foram mantidas como registro da auditoria original.

Cada valor da tela foi rastreado até a origem. Rótulos de veracidade usados abaixo:

| rótulo | significa |
|---|---|
| **live** | observação real, buscada de um provedor e com data de referência atual |
| **parado** | observação real, mas a série não publica mais (valor com meses/anos de atraso) |
| **fixture** | valor de desenvolvimento, gerado por fórmula determinística — **não é dado de mercado** |
| **derivado** | cálculo do próprio sistema, a partir de valores acima (não é observação) |
| **sem fonte** | nenhuma fonte conectada — o campo aparece como "No data" |

Como reproduzir:

```bash
curl -s "http://127.0.0.1:8174/api/assets/XAUUSD/scorecard-pack" -o _pack_audit.json   # payload cru
node _audit.cjs "http://127.0.0.1:5174/?page=scorecard&symbol=XAUUSD" 1920x1080        # geometria + conteúdo renderizado
py _review.py                                                                          # âncoras e legenda contra o print
```

---

## 1. Tabelas macro (15 linhas)

| # | linha | série | valor exibido | período | veracidade | observação |
|---|---|---|---|---|---|---|
| 1 | GDP Growth QoQ | FRED `GDPC1` | 0.37% | Q2 2026 | **live** | PIB real encadeado; transformação Q/Q. Correto. |
| 2 | Manufacturing PMIS | `NAPM` | 99.98 | Sep 2026 | **fixture** | A série **não existe** no FRED (`invalid_series`). O valor é do gerador de fixture, que usa base 100.0 para série desconhecida. |
| 3 | Services PMIS | `NAPMNONMFG` | 99.98 | Sep 2026 | **fixture** | Idem — e o valor é idêntico ao da linha 2 **porque as duas caem na mesma base 100.0** do gerador. |
| 4 | Retail Sales MoM | FRED `RSAFSNA` | 0.90% | Jul 2026 | **live** | Comércio varejista, variação mês a mês. Correto. |
| 5 | Consumer Confidence | FRED `CSCICP03USM665S` | 98.91 | **Jan 2024** | **parado** | Série OECD descontinuada: último dado é de jan/2024 (~980 dias). Estava sendo exibida como leitura atual. |
| 6 | Non-Farm Payroll | FRED `PAYEMS` | +162k | Aug 2026 | **live** | Variação mensal em milhares. Correto. |
| 7 | Unemployment Rate % | FRED `UNRATE` | 4.10% | Aug 2026 | **live** | Correto. |
| 8 | Weekly Jobless Claims | FRED `ICSA` | 206k | Sep 05 | **live** | Semanal, convertido para milhares. Correto. |
| 9 | ADP Employment Change | `ADPTOTNUSME` | 0.00k | Sep 2026 | **fixture** | A série **não existe** no FRED. |
| 10 | JOLTS Job Openings | FRED `JTSJOL` | 7,271k | Jul 2026 | **live** | Correto. |
| 11 | CPI YoY | FRED `FPCPITOTLZGUSA` | 2.95% | **Jan 2024** | **parado** | Série **anual** da OECD, último dado 2024. O catálogo a declara "monthly", por isso o rótulo saiu "Jan 2024" em vez de "2024". |
| 12 | PPI YoY | FRED `PPIACO` | 9.85% | Aug 2026 | **live** | Real, mas `PPIACO` é *All Commodities* (commodities), não o PPI geral — 9.85% é plausível para commodities e **enganoso** rotulado como "PPI YoY" do país. |
| 13 | PCE YoY | FRED `PCEPI` | 3.70% | Jul 2026 | **live** | Correto. |
| 14 | Interest Rates (Fed Funds) | FRED `FEDFUNDS` | 3.63% | Aug 2026 | **live** | Taxa efetiva mensal. Correto. |
| 15 | 2 Yr Yield (21 day SMA) | FRED `DGS2` | 4.28% | Sep 10 | **live** | Média móvel 21d. Correto. |

Resumo: **12 live (2 delas paradas) · 3 fixture**.

### O caso "1º de janeiro"

Não é dado inventado: o FRED carimba observações **mensais e trimestrais no dia 1** do mês. Como a data era impressa só com dia e mês ("Sep 01", "Jan 01"), uma leitura trimestral parecia um dado de Ano Novo. Dois casos eram piores que aparência:

* Consumer Confidence e CPI YoY são de **jan/2024** — 980 dias de atraso, exibidos como se fossem atuais.

Corrigido: a data agora sai na granularidade da série (**`Aug 2026`**, **`Q2 2026`**, **`Sep 05`**) e leituras antigas recebem a marca **stale** com a idade no tooltip.

---

## 2. Forecast e Surprise (a inconsistência que você apontou)

Você está certo: *surprise* é `atual − forecast`. Não existe consensus de mercado no conjunto de fontes gratuitas, então **não existe forecast** — e portanto não pode existir surprise.

O que o código fazia: quando `forecast` era nulo, ele preenchia `surprise = atual − release anterior` e usava esse número para a marca Bullish/Bearish. Era um número rotulado errado. Exemplos do absurdo que isso produzia:

| linha | valor | "surprise" antigo | por que era sem sentido |
|---|---|---|---|
| Retail Sales MoM | 0.90% | **+3.22%** | "surprise" maior que a própria leitura (comparava com o mês anterior, −2.32%) |
| Non-Farm Payroll | +162k | +141k | era só a diferença contra a leitura anterior (+21k) |
| PPI YoY | 9.85% | +1.15% | idem |

**Corrigido:**

* `surprise` = estritamente `actual − forecast` → **"No data" nas 15 linhas** enquanto não houver fonte de consensus (verificado: 15/15 células).
* novo campo **`change_vs_previous`** = atual − release anterior, e **`mark_basis`** deixando explícito o que alimenta a marca.
* a marca Bullish/Bearish continua existindo, agora declarada como "mudança contra o release anterior" (o tooltip da célula Surprise diz exatamente isso).

Nota metodológica pendente (fase de dados): o limiar da marca é ±0.05 **na unidade da série**, o que significa 0.05% para inflação e 50 unidades para payroll — não é comparável entre linhas.

---

## 3. Barras de seção e painel de score

| widget | valor | fonte | veracidade |
|---|---|---|---|
| Technicals — Bearish | — | `build_asset_overview` → `_raw_factor` | **fixture** ("Development market fixture", normalizado −0.338). Não vem de preço real. |
| Crowd sentiment signal | No data | nenhuma | **sem fonte** (correto: não há provedor de sentimento de varejo) |
| Institutional activity — Very Bullish | +7 | CFTC (`/api/cot/.../history`) | **live** (relatório de 2026-09-08) |
| Economic growth / Inflation / Jobs market — Neutral | +2 / 0 / +2 | média das marcas das linhas macro | **derivado**, e 2 das 5 linhas de *growth* são fixture → ~40% do veredito vem de valor de desenvolvimento |
| Total Score | 1.2 → +1 | `score_split.total` (composite 0.97 escalado p/ −12..12) | **derivado de fixture** |
| Technical Score | −4.1 → −4 | fator técnico (fixture) | **derivado de fixture** |
| Sentiment Score | −0.7 → −1 | `_component_scores` → **seasonality** | **derivado de fixture** — e **ignora o COT live**, que é a única posição institucional real da tela |
| ECO Score | 9.0 → +9 | fator `macro_context` (fixture) | **derivado de fixture** — contradiz a barra "Economic growth" (+2), que vem do FRED |
| gráfico de votos | Bullish 2 · Neutral 1 · Bearish 1 | contagem dos fatores | **derivado de fixture** |
| completude | 90% | modelo | 10% (`positioning_sentiment`) desabilitado |

---

## 4. COT (Institutional activity)

| dado | valor | fonte | veracidade |
|---|---|---|---|
| contrato | GOLD - COMMODITY EXCHANGE INC. | CFTC | **live** |
| Long % / Short % | 63.47% / 7.06% | não-comercial ÷ open interest | **derivado de dado live** |
| Change % | +1.68% | `wow_delta ÷ net` (o provedor devolve `change_pct` nulo) | **derivado** |
| relatórios semanais | 231,960 net (2026-09-08) | CFTC | **live** |

Defeito: 63.47 + 7.06 = **70.53%**, não 100% — são fatias do *open interest* (que inclui spreads e outras categorias). Na página-matriz os dois somam 100% (88.95/11.05), ou seja lá é um *split* long/short. Do jeito que está, os dois números não formam um split.

---

## 5. Cotação, filtros e gráficos

| dado | valor | fonte | veracidade |
|---|---|---|---|
| preço | 4348.33 | Twelve Data (`XAU/USD`), snapshot last-good | **live** (observado hoje 00:00 UTC; servido do cache last-good, sem nova chamada ao provedor) |
| Data / hora | Sep 13, 2026 12:00:00 AM | `date_widget.data_last_updated` = `observed_at` da cotação | **live** |
| Symbol | XAUUSD (5) | lista fixa da mesma classe do ativo (5 de 39) | placeholder: o `<select>` troca o ativo, mas a lista não é o catálogo |
| Country | USD, EUR, JPY (3) | **hard-coded** no serviço | placeholder: o filtro não filtra nada |
| Score history | vazio | `score history store` | **sem fonte** (1 snapshot guardado; mostra aviso em vez de "tendência" de um ponto) |
| Econ. surprise index | ±1 | `(atual − release anterior) ÷ |anterior|` | **derivado** — o eixo e a legenda dizem "acima/abaixo do release anterior", não "surprise" |

---

## 6. Defeitos encontrados

| # | gravidade | defeito | situação |
|---|---|---|---|
| 1 | alta | "Surprise" preenchido com `atual − release anterior` (semântica falsa) | **corrigido**: surprise = atual − forecast; novos campos `change_vs_previous` / `mark_basis` |
| 2 | alta | 3 linhas de fixture indistinguíveis de dado real (2 com valor idêntico por base 100.0) | **corrigido**: marca `fx` na linha + tooltip com a fonte |
| 3 | alta | datas mensais/trimestrais impressas como "dia 1" (pareciam 1º de janeiro) | **corrigido**: rótulo por granularidade (`Aug 2026`, `Q2 2026`) |
| 4 | alta | 2 séries paradas desde jan/2024 exibidas como atuais | **corrigido** (marca `stale` + idade). Trocar as séries fica para a fase de dados |
| 5 | média | 3 séries do catálogo não existem no FRED e caem em fixture silenciosamente | pendente (fase de dados): remover do catálogo ou marcar "sem fonte" |
| 6 | média | Long % + Short % = 70.53% — não é um split | pendente |
| 7 | média | Sentiment Score usa seasonality (fixture) e ignora o COT live; ECO Score (9) contradiz Economic growth (2) | pendente |
| 8 | média | PPI YoY mapeado para `PPIACO` (all commodities) | pendente |
| 9 | média | limiar da marca (±0.05 na unidade da série) não é comparável entre linhas | pendente |
| 10 | baixa | filtros Symbol/Country decorativos; `FPCPITOTLZGUSA` catalogado como mensal sendo anual | pendente |

## 7. Como a veracidade aparece na própria tela

O rótulo não fica só neste documento — o painel publica a veracidade de cada leitura:

| sinal na UI | onde | significa |
|---|---|---|
| selo **`fx`** | ao lado do rótulo da linha | valor de fixture de desenvolvimento, não observação de mercado (3 linhas). Tooltip traz a fonte declarada. |
| selo **`stale`** | ao lado do rótulo da linha | a série parou de publicar; tooltip traz o período e a idade em dias (2 linhas). |
| selo **`n/a`** | ao lado do rótulo da linha | série sem valor disponível. |
| **"No data"** | colunas Forecast / Surprise | não existe fonte conectada — e Surprise depende de Forecast, então os dois ficam vazios juntos. |
| título de coluna com **sublinhado pontilhado** | cabeçalhos Forecast / Surprise / Date | tooltip explica a definição e a fonte (ex.: *Surprise = Actual − Forecast, nada mais*). |
| **"No data"** | barras de seção / Crowd sentiment | fator sem fonte; o veredito de grupo vem da média das linhas. |

Ou seja: nenhuma célula vazia ou não-observada é apresentada como se fosse leitura de mercado.

## 8. O que a tela diz hoje

* **Real:** cotação (Twelve Data), 12 linhas macro do FRED (2 delas marcadas `stale`), COT (CFTC).
* **Fixture, agora marcado:** 3 linhas macro (`fx`) e todo o modelo de score/técnico/seasonality.
* **Sem fonte, exibido como "No data":** Crowd sentiment, Forecast, Surprise, histórico de score.
* **Derivado, com o método no payload:** vereditos de grupo, `change_vs_previous`, Change %, gráfico de surprise.
