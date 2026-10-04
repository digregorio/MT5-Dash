# Revisão das fontes em `Datasources/` — o que serve, o que substitui, o que falta

Data: 2026-09-13 · símbolo de referência: XAUUSD

Este documento responde a três perguntas: **o que a pasta `Datasources/`
oferece**, **cada sugestão foi testada contra a rede real** e **o que ela
resolve ou não resolve** nas lacunas da página-matriz. Onde uma sugestão foi
adotada, ela virou um provider em `providers/` e está ligada ao Scorecard.

Legenda de decisão: **adotado** (substitui o que havia), **complementa**
(novo dado), **rejeitado** (não resolve ou não é honesto usar).

---

## 1. Veredito por arquivo

| arquivo em `Datasources/` | o que promete | teste contra a rede real | decisão |
|---|---|---|---|
| `cot.py` | COT da CFTC via Socrata (Legacy/Disaggregated/TFF), sem chave | **funciona** — HTTP 200, 4,6 KB, GOLD report 2026-09-08 | **complementa** — o projeto já usa a mesma fonte (`providers/cot.py`), mas o módulo revela os datasets **Disaggregated** e **TFF**, que cobrem moedas e índices |
| `economic_calendar.py` | calendário do ForexFactory via `nfs.faireconomy.media`, free, sem chave | **funciona** — HTTP 200, 13 KB, 97 eventos com `forecast` e `previous` | **adotado** — é a fonte de *consensus* que faltava; virou `providers/calendar.py` |
| `sentiment.py` | Myfxbook (API oficial, grátis com conta) + scraping do FXSSI | **parcial** — Myfxbook exige credencial (não configurada); o **scraping do FXSSI funciona** (16 pares com long/short reais) | **adotado com correção** — virou `providers/sentiment.py`, mas o parser do arquivo original **não funcionava**: ele procurava `data-symbol`/`data-long`, que não existem no HTML |
| `strength.py` | "Forex Scorecard" via Frankfurter API (BCE) | **quebrado como escrito** — v1 (`api.frankfurter.app`) redireciona 301 e o v2 devolve **lista**, não `{"rates": {...}}`; `data.get("rates", {})` estoura | **rejeitado por enquanto** — a correção é trivial, mas o dado (variação diária do BCE) não alimenta nenhuma lacuna da página-matriz |
| `aggregator.py` | junta tudo num snapshot | — | **rejeitado** — é um script de arquivo único (`python aggregator.py > snapshot.json`), incompatível com o padrão de provider + serviço do projeto |

**Limitação que o próprio README declara:** "não testei contra a rede real".
Confirmado: as duas fontes que resolvem lacunas reais funcionam; o parser do
FXSSI e o cliente do Frankfurter não funcionam como escritos.

---

## 2. O que a matriz revela sobre como os dados não-objetivos foram construídos

Os dados objetivos (CPI, payroll, PCE) são observações públicas — não há
mistério. O valor está nos outros, e o `_spec.json` (DOM congelado da
página-matriz) permite engenharia reversa de como cada um é composto:

| bloco da matriz | o que o DOM mostra | o que isso revela |
|---|---|---|
| Linha macro | `No data \| Bearish \| 162k \| 55k \| 107k \| Sep 04 \| Normal` | a matriz **não** usa vintage do FRED: usa **calendário de release** com Actual, Forecast, Surprise e data do evento. `107 = 162 − 55`, `1 = 206 − 205`, `−9 = 38 − 47`, `−0.06 = 7.27 − 7.33` — **Surprise é aritmética de um único release** |
| Último campo (`Normal` / `Red`) | `Aug 12* Red` vs `Sep 04 Normal` | é um **status do calendário**, não um dado de mercado (o asterisco marca data não confirmada). Não é reproduzível de fonte gratuita → removido da cópia |
| Crowd sentiment | `Long Short 7.36% 92.64%` e `Sentiment Bias … Bullish` | com a multidão **92,64% short** o veredito é **Bullish** → o viés é **contrário à multidão**. Bate com o FXSSI, cuja própria flag é `buy` num livro 70% short e `sell` num livro 69% long |
| COT | `Long % Short % 88.95% 11.05` | os dois **somam 100%** → é um *split* do livro non-commercial, não fatias do open interest |
| Technicals | `4H / Daily Chart Trend` → `Trend reading Bearish` | é uma leitura de **preço** (tendência em 4H/diário), não um fator de sentimento |
| Seasonality | `Seasonality Bearish` | leitura sazonal do mês corrente, separada da tendência |
| Score | `Total Score ▼ Technical Score Sentiment Score ECO Score` + `Sentiment + COT score` | os componentes são **calculados a partir dos blocos acima**: o "Sentiment Score" soma **sentimento + COT**, exatamente como implementado agora |

**Conclusão:** a matriz não tem nenhum "modelo proprietário" misterioso nos
dados macro. Ela publica um **calendário de releases** (actual/forecast/surprise
por evento) e deriva os não-objetivos de forma declarada — tendência do preço,
posição institucional, posição de varejo, sazonalidade. Tudo isso é
reproduzível com fonte gratuita.

---

## 3. O "Bearish" do technical do XAUUSD: é real?

**Não.** Antes desta mudança a leitura vinha de `api/catalog.py`:

```python
def _raw_factor(asset_record, offset):
    value = ((_seed(asset_record["symbol"]) + offset * 29) % 160 - 80) / 80
```

É um **hash do nome do símbolo**, sem nenhum preço envolvido. Para XAUUSD:

```
seed('XAUUSD') = 2584
(2584 % 160 - 80) / 80 = -0.70   →  "Bearish"
```

Ou seja: o "Bearish" do ouro era `hash('XAUUSD')`. Como o ouro estava subindo
(2676 → 4398 nas barras reais), a leitura contradizia o próprio preço.

**Substituído** primeiro por uma leitura real de barras (EMA10/EMA30 + slope) e
depois, com a regra descoberta no arquivo matriz, por **SMA(3) vs SMA(14) do
gráfico diário** — que é o que o widget "4H / Daily Chart Trend" mostra. O
segundo cálculo também estava errado para o padrão de referência.

```
SMA3  = 4348.52 · SMA14 = 4389.45   (800 barras diárias do provedor)
spread = (SMA3/SMA14 − 1) × 100 = −0.932%
SMA3 < SMA14  →  Bearish  →  normalized = −1
```

A regra foi verificada contra o snapshot congelado: na matriz o GOLD traz
trend **−1** e a manchete do Asset Scorecard traz `Trend reading = Bearish`,
ambos compatíveis com o spread negativo de −1,06% na mesma data.

A direção é binária porque a referência gradua um **cruzamento**, não uma
magnitude; a distância entre as médias vai no payload como `spread_pct`. O
método completo vai em `technical_signal.method` e no tooltip da tela.

Fragmento do JSON:

```json
{
  "signal": "Bearish", "normalized_value": -1.0, "status": "live",
  "source": "Daily bars (provider), SMA3 vs SMA14 on the daily chart",
  "sma_fast": 4348.52123, "sma_slow": 4389.44699,
  "spread_pct": -0.9324, "bars": 800, "as_of": "2026-09-13"
}
```

**Ressalva:** a matriz lê "4H / Daily"; só existe barra **diária** armazenada.
A perna de 4H não é inventada — o método diz isso explicitamente.

---

## 4. Estado das lacunas, uma por uma

| lacuna anterior | fonte nova | estado |
|---|---|---|
| **Forecast** ("não há consensus gratuito") | calendário ForexFactory | **resolvida parcialmente.** Consensus real para os eventos da janela corrente (ex.: Retail Sales `0.80%`, Claims `209k`). A janela é de **uma semana** e o feed só publica `actual` depois da divulgação |
| **Surprise** | derivado | **resolvida pela regra correta:** `actual − forecast` do **mesmo** release. Enquanto o release não sai, fica vazio com o motivo declarado — nunca cruzando releases |
| **Crowd sentiment** ("não existe fonte de varejo") | FXSSI Current Ratio | **resolvida.** 16 pares, ex.: XAUUSD `69% long / 31% short` → viés `Bearish` (contrário) |
| **Long % + Short % = 70,53%** | CFTC non-commercial | **resolvida.** Agora `long/(long+short)` = **89,99% / 10,01%** (a matriz: 88,95/11,05). A fatia do open interest (70,53%) virou campo separado e documentado |
| **CPI YoY parado em jan/2024** | `CPIAUCSL` → YoY | **resolvida.** 3,71% em **Aug 2026** |
| **PPI YoY = all commodities** | `PPIFIS` (final demand) → YoY | **resolvida.** 5,41% em Aug 2026 |
| **Consumer Confidence parado em jan/2024** | `UMCSENT` (U. Michigan) | **resolvida, com troca de série:** 55,2 (Jul 2026). É outra pesquisa que a Conference Board — o rótulo da fonte diz qual |
| **Technical / ECO / Sentiment Score vinham de fixture** | barras + CFTC + calendário + FXSSI | **resolvida.** O score agora é 6/6 entradas live e não contradiz mais as barras de grupo (ECO 4,0 ⟷ "Economic growth" Bullish) |
| **Seasonality** | barras diárias | **não resolvida por falta de história:** há 1,2 ano de barras, e uma média por mês do calendário precisa de ≥ 3 anos. A linha diz "1 year(s) for month 09; 3 needed" em vez de inventar um viés |
| **Manufacturing/Services PMI e ADP** | — | **não resolvida.** Nenhuma série gratuita existe: `NAPM`, `NAPMPMI`, `MANPMI`, `SPUSMPMI`, `NAPMNONMFG`, `NMFCTRIRSA`, `SPUSMSMI`, `ADPTOTNUSME` **todas** retornam `invalid_series` no FRED. As três linhas ficam `n/a` com tooltip, e passam a `live` apenas quando o release entra na janela do calendário |
| **Filtros Symbol/Country decorativos** | — | **em aberto.** O `Country` é hard-coded (`USD, EUR, JPY`) e o seletor de símbolo lista a classe do ativo. Não é dado falso, mas é placeholder |
| **Status `Normal`/`Red` da matriz** | — | **não reproduzido de propósito.** É estado do calendário da matriz (data confirmada ou não), sem fonte gratuita equivalente |

---

## 5. Onde as fontes novas foram plugadas

| arquivo | papel |
|---|---|
| `providers/calendar.py` | consensus/actual por release, cache 1 h, respeita `Retry-After` do 429 |
| `providers/sentiment.py` | FXSSI (principal) + Myfxbook quando houver credencial; parser por regex no markup real |
| `providers/feed_cache.py` | cache em disco compartilhado (feeds gratuitos são rate-limited; reiniciar a API não pode virar um novo poll) |
| `providers/fred.py` | catálogo corrigido: entram `CPIAUCSL`, `PPIFIS`, `UMCSENT`; saem as séries inexistentes |
| `api/scorecard_service.py` | linhas macro com bloco `consensus`, `crowd_sentiment`, tendência por barras, score só com entradas live |
| `api/main.py` | `/health` e `/api/data-health` passam a reportar `consensus_calendar` e `crowd_sentiment` |

Testes de contrato: `tests/test_datasources_integration.py` (16 casos) —
unidades do calendário, título exato vs. substring, surprise de release único,
parser do FXSSI + viés contrário, split do COT em 100%, tendência por barras
(subindo → Very Bullish, caindo → Very Bearish) e o recado de história
insuficiente na sazonalidade.

Suíte completa: **175 testes passando**.

---

## 6. Cobertura de preço: os 39 ativos em todas as abas

O catálogo tem 39 instrumentos e as três abas de relatório (Asset Scorecard,
Forex Scorecard, Top Setups) mostram o mesmo conjunto. O que limitava isso não
era o motor, era o **mapeamento de símbolos**: existiam 11 entradas para o
provedor de preço e o allowlist estava em `XAUUSD`. Hoje há mapeamento explícito
para **39/39** e o allowlist padrão é o conjunto mapeado inteiro
(`config.LIVE_SYMBOL_ALLOWLIST`, derivado do registro quando a variável não está
definida).

### Direto vs. proxy nomeado

O plano do provedor (Twelve Data *basic*) não serve vários instrumentos. Em vez
de deixar a linha vazia ou de trocar o instrumento em silêncio, cada um deles
tem um **stand-in declarado** em `api/provider_registry.py`, com o símbolo real,
o que ele representa e — quando a relação é inversa — a inversão de sinal:

| instrumento | via | por quê |
|---|---|---|
| USOIL / UKOIL / NATGAS / COPPER / WHEAT / CORN | USO, BNO, UNG, CPER, WEAT, CORN | futuros de commodity não são servidos no plano |
| US30 / US500 / NAS100 / GER40 / UK100 / JPN225 / VIX | DIA, SPY, QQQ, EWG, EWU, EWJ, VIXY | índices não são servidos; ETFs que os replicam são |
| DXY | UUP | índice do dólar não é servido |
| XAGUSD | SLV | a prata spot não é servida (`XAU/USD` é, `XAG/USD` não) |
| US10Y / US02Y | TLT, SHY (**sinal invertido**) | ETF de título cai quando o juro sobe: a direção é invertida para descrever o **juro** |

A procedência viaja com o dado: `technical_signal.proxy` no payload, o sufixo
`via proxy …` no `source`/`method`, e um selo visível na barra "Technicals" da
tela. Nada é apresentado como sendo o instrumento quando não é.

### Nomes: um instrumento, vários nomes

Erro de nome era indistinguível de fonte quebrada — `DOW`, `Dow Jones`, `DJI`,
`DJIA` e `YM` são o mesmo mercado do `US30`, e `NASDAQ` / `US100` / `NDX` o mesmo
do `NAS100`. Isso agora está resolvido num lugar só: `api/aliases.py` é a tabela
única (39 instrumentos, 209 nomes aceitos), `resolve()` é o único resolvedor,
`GET /api/instruments/resolve` expõe a resposta, e cada instrumento e cada linha
do Top Setups viajam com `aliases` — então a busca por "Dow Jones" encontra a
linha do `US30`. Duas categorias são separadas de propósito: nomes
**legítimos** (plataforma/broker) e nomes **parecidos porém distintos** — `GC`
(ouro futuro, não `XAUUSD`), `DIA` (ETF que representa o Dow, não o índice) —
que resolvem para **nada**, com a razão na mensagem. Servir o preço de outro
mercado sob um rótulo conhecido é pior do que dizer que não há dado. Inventário
completo em [`SYMBOL_ALIASES.md`](SYMBOL_ALIASES.md).

### Sem fonte de posicionamento

`providers/cot.py` documenta a lista `NO_CFTC_REPORT`: US30, GER40, UK100,
JPN225, DXY, os seis papéis e os quatro ETFs **não têm** relatório de
compromissos do CFTC. É ausência da fonte, não mapeamento faltando — por isso a
célula fica "No data" em vez de emprestar um contrato vizinho. A cobertura de
COT subiu de 5 para **22/39** com a inclusão dos contratos reais (FX do CME,
crypto, grãos, Brent, S&P, Nasdaq, VIX e as notas do Tesouro) e com a correção
do contrato de cobre, que estava apontando para um código morto desde 1989.

O sentimento de multidão fica em **10/39**: a FXSSI publica 16 símbolos e
apenas 10 deles existem neste catálogo. Também é ausência da fonte.

### Atualização automática

As leituras técnicas e a sazonalidade são calculadas de barras **persistidas**
(`data/store/daily_bars/<SYMBOL>.json`), então a página só é tão recente quanto
o arquivo. O worker `daily-bars-refresh` (`api/main.py`) fecha essa lacuna:

- roda uma varredura no boot e depois a cada `PERSIST_REFRESH_HOURS` (padrão 8 h);
- busca um símbolo quando não há nada guardado, quando a série ainda é semente
de fixture, quando está mais rasa do que a busca que deveria tê-la produzido,
  ou quando passou o cooldown;
- nunca refaz o mesmo símbolo dentro de `PERSIST_REFRESH_COOLDOWN_HOURS`
  (padrão 8 h) — é isso que limita o custo a ~1 crédito por símbolo por janela
  (uma varredura completa = 39 créditos, contra 800/dia do plano);
- é uma thread daemon: não bloqueia resposta e morre com o processo.

Cada série guarda 900 barras diárias (~3,5 anos), o suficiente para a
sazonalidade comparar o mês corrente em 3 anos. Profundidade e procedência
ficam gravadas no próprio arquivo (`requested_points`, `source`), então uma
busca rasa antiga é reconhecida como lacuna e uma única vez, sem loop de
rebusca para símbolos que o provedor simplesmente tem menos história.
