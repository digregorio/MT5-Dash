# Crowd Sentiment — auditoria, fontes e paridade das 6 páginas

> **Evidência, não status.** O estado consolidado está em
> [`PARITY_REGISTER.md`](PARITY_REGISTER.md). Em particular, a página *Put &
> Call Walls* tem uma divergência aberta (D-09): a captura lista 14 call walls e
> 10 put walls, enquanto o clone mostra top 3 por lado em janela ±15%.

Pasta de origem: `pages/Crowd Sentiment` (7 exports, 6 páginas — *Retail Sent.
History* foi capturada duas vezes, em 16:04:20 e 16:08:45).

| página | instrumento padrão | dados que publica |
|---|---|---|
| Retail Sentiment | todos (20) | long/short % por instrumento + faixa *Contrarian Signal* |
| Retail Sent. History | EURUSD | 43 sessões de long/short + preço + net positioning |
| Put-Call Ratio (5 day MA) | SPX500 | MA-5 do PCR, limiares High Put / High Call |
| Net Options Volume | SPX500 | net volume por instrumento (13) no dia |
| Put & Call Walls | SPY | open interest por strike, 14 call walls / 10 put walls |
| AAII Sentiment | — | Bullish/Neutral/Bearish semanais (16 semanas) |

## 1. O que o clone já tinha

Três páginas existiam (Put-Call Ratio, Net Options Volume, Put & Call Walls) e
três estavam **desabilitadas no menu** (“No licensed retail-sentiment source is
configured”). A auditoria de dados encontrou três divergências reais:

1. **Instrumento padrão.** As páginas de opções da referência abrem em **SPX500**
   (PCR e net volume) e **SPY** (walls). O clone abria em **XAUUSD** e nem tinha
   SPX500 no `OPTIONS_COVERAGE` — a página não conseguia reproduzir o original.
2. **Limiares.** O snapshot traz os limiares do SPX500 medidos no próprio SVG:
   High Put **1.2114**, High Call **1.0904** (eixo 0.8–1.5, 100 px por 0.1). O
   clone só tinha a calibração do GOLD (0.65/0.39).
3. **Livro de opções compartilhado.** O padrão antigo apontava XAUUSD→GLD; para
   o SPX500 o proxy correto é **^SPX** (o próprio índice), não o SPY — o livro do
   ETF carrega fluxos próprios e tem PCR em outro patamar.

## 2. De onde vêm os dados (e como isso foi provado)

### Retail Sentiment / Retail Sent. History → **FXSSI Current Ratio**

O snapshot de 21/10/2026 16:03 imprime, para os pares de FX, exatamente os
números que o FXSSI publica:

| contrato | matriz | FXSSI (mesmo dia) |
|---|---|---|
| NZDUSD | 74.00 | 74 |
| EURUSD | 69.00 | 69 |
| USDCHF | 62.00 | 62 |
| USDJPY | 54.00 | 54 |
| GBPUSD | 44.00 | 44 |
| USDCAD | 36.00 | 36 |
| AUDUSD | 45.00 | 45 (46 na hora da coleta) |

Isso identifica a fonte: os pares de FX da página **são** o FXSSI. O clone serve
essa fonte ao vivo nessas 7 linhas.

**Metais não são a mesma coisa.** O `GOLD` da matriz lê **8.91% long**, enquanto
o `XAUUSD` do FXSSI lê 66% long. São livros de mercados diferentes (futuros vs
spot CFD) — por isso o clone **não substitui** GOLD/SILVER pela leitura spot; as
duas linhas ficam com a captura de referência e rotuladas como tal.

**Índices/commodities:** não existe feed público multi-ativo equivalente
(FXSSI publica 16 pares; Myfxbook exige conta; OANDA/Dukascopy/IG exigem
credencial; o *non-reportable* da CFTC — que é um proxy de varejo — lê 75.9%
long em ouro, ou seja, é outro livro e outra definição). As 13 linhas restantes
são servidas da captura, com `source` e carimbo por linha.

### Retail Sent. History → captura + arquivo append-only

O FXSSI não publica histórico. A janela de 43 sessões (24/08 → 21/10/2026) é
semeada no arquivo local `data/store/crowd_history/<SYMBOL>.json` a partir do
snapshot; cada leitura ao vivo **acrescenta** a sessão do dia (idempotente por
data) e nunca reescreve o passado. A linha de preço vem das barras diárias
armazenadas quando existem (medido) e da captura quando não (rotulado).

### AAII Sentiment → **aaii.com (páginas públicas)**

`/sentimentsurvey` (semana corrente + médias 37.5/31.0/31.5) e
`/sentimentsurvey/sent_results` (21 semanas em tabela). As 16 semanas do
snapshot batem **semana a semana** com a tabela publicada — 31.4, 36.3, 44.9,
29.6, 31, 37, 34.7, 35.5, 32.9, 39.7, 38, 28.8, 32.7, 34.6, 40.3, 38.7 de
bullish, e o bearish correspondente. A AAII reporta na **quarta**; a página
agrupa na **segunda-feira** da semana (`Jun 29, 2026 to Jul 5, 2026`), então o
provedor converte `reported - 2 dias` e a fixture `aaii_source.json` guarda a
tabela publicada como testemunha de paridade.

O site fica atrás de um desafio de bot (Imperva) que responde **HTTP 200** com
uma página “Pardon Our Interruption”; o provedor exige um marcador do conteúdo
real antes de cachear e reporta `aaii_challenge` em vez de servir uma pesquisa
vazia.

## 3. Geometria transcrita dos SVGs

| página | canvas | detalhes |
|---|---|---|
| Retail Sentiment | 222 + 1437 × 763 | nomes à direita em x 113 (18 px), barra 100% empilhada de x 132 a 1331, passo 36.26, barra 29 px, long % na borda do próprio segmento, short % alinhado à direita em x 1375; faixa de 180×29 por linha |
| Retail Sent. History | 1457×435 + 1452×311 | combo: zero em y 234.8, barras de net com ~3 px/%, linha de preço branca de 5 px no eixo direito; empilhado: base 222, topo 41, eixo 0–100% de 20 em 20, rótulos a cada 2 sessões rotacionados −30° |
| AAII | 1376×725 / 390 / 426 | empilhado 0–100% de 10 em 10, largura 70, cores #3f48cc / #d1d1d1 / #ee6262, rótulos truncados (`Jun 29, 2026…`); linhas com o valor impresso em cada ponto e eixo 20–60 / 20–70 |
| Put-Call Ratio | 1487×824 | eixo 0.8–1.5 (0.1 por 100 px), duas linhas de limiar com o texto dentro do plot |
| Net Options Volume | 1443×725 | barras horizontais por instrumento, eixo 0–300K, coluna `close` |
| Put & Call Walls | 1373×698 | barras por strike + tabela de 24 linhas (14 call / 10 put) |

A regra da faixa *Contrarian Signal* foi **medida**, não escolhida: os 9 blocos
vermelhos têm long ≥ 62%, os 6 azuis long ≤ 36%, os 5 cinzas ficam entre 44% e
58% — a banda 60/40 reproduz as 20 linhas.

## 4. Implementação

Novos:

- `providers/aaii.py` — pesquisa semanal (tabela + gauge), cache em disco 6 h,
  recusa explícita do desafio de bot.
- `api/crowd_service.py` — `retail_sentiment()`, `retail_history()`,
  `aaii_sentiment()`, arquivo append-only e a regra 60/40.
- `src/CrowdPages.jsx` — as três páginas (SVG com a geometria acima).
- `scripts/extract_crowd_reference.py` — decodifica os 7 exports para
  `fixtures/crowd_reference/*.json` (o mesmo papel do extrator do COT).
- `tests/test_crowd_sentiment_parity.py`, `tests/test_aaii_provider.py`.

Alterados:

- `config.OPTIONS_PROXY_MAP` — `SPX500 → ^SPX`.
- `api/options_service.py` — SPX500 no `OPTIONS_COVERAGE`; o net volume de um
  símbolo sem histórico capturado devolve *miss* em vez de uma série vazia.
- `fixtures/contracts/v1/options_volume_reference.json` — curva de PCR e
  limiares do SPX500 transcritos do snapshot.
- `src/components/Sidebar.jsx`, `src/components/utils.js`, `src/main.jsx` —
  as três rotas (`retail-sentiment`, `retail-history`, `aaii`) saem do estado
  “sem fonte” e entram no menu.

### API

| rota | página |
|---|---|
| `GET /api/crowd/retail-sentiment` | Retail Sentiment |
| `GET /api/crowd/retail-history?symbol=EURUSD&sessions=60` | Retail Sent. History |
| `GET /api/crowd/aaii?weeks=16` | AAII Sentiment |

## 5. Limitações conhecidas (explícitas, não silenciosas)

- **13 das 20 linhas** do Retail Sentiment vêm da captura (sem feed público
  multi-ativo). A página mostra `7 live · 13 snapshot` no cabeçalho e a fonte de
  cada linha no tooltip.
- **Net Options Volume**: a página da referência é um *corte transversal* (13
  instrumentos no mesmo dia); a do clone plota a série de um instrumento. O
  SPX500 entra no PCR com a curva capturada, mas não tem histórico de net volume
  — o endpoint devolve 404 até existirem sessões coletadas, em vez de inventar.
- **Retail Sent. History** só tem histórico semeado para EURUSD; os outros pares
  começam vazios e crescem uma sessão por dia.
- **Retail Sentiment** compõe os dois widgets da referência (faixa 222 px +
  gráfico 1437 px) num único SVG: no original eles se sobrepõem no canvas, o que
  esconderia a faixa em telas menores.

## 6. Verificação

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. py -m pytest tests/test_crowd_sentiment_parity.py -q
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. py -m pytest -q     # suíte completa
py scripts/extract_crowd_reference.py                             # regenera as fixtures
npx vite build
```

Os testes de paridade reprovam célula a célula: 20 linhas × 2 lados, as 20
faixas, as 43 sessões (long, short, net e preço), as 16 semanas da AAII (contra
a tabela publicada) e a curva/limiares do PCR do SPX500.
