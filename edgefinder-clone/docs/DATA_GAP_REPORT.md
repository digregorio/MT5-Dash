# Relatório — Gargalos de Dados e Pesquisa de APIs Gratuitas

**Projeto:** EdgeFinder clone — market intelligence platform
**Data:** 2026-09-09
**Escopo:** (1) identificação dos gargalos de dados do projeto; (2) pesquisa de APIs gratuitas / freemium e soluções de mineração de dados; (3) recomendações por fase do `IMPLEMENTATION_PLAN.md`.
**Fontes internas:** `docs/PAGES_AUDIT.md`, `docs/DATA_SPEC.md`, `docs/DATA_REQUIREMENTS.md`, `docs/DECISIONS.md`, `docs/IMPLEMENTATION_PLAN.md`, `.env.example`, `api/catalog.py`, `api/main.py`, `README.md`.
**Nota de idioma:** as mensagens de commit, código e alguns documentos internos estão em português; este relatório segue o mesmo padrão e cita termos técnicos em inglês.

---

## 1. Sumário executivo

O projeto está **fixture-first por design**: todas as telas funcionais (Overview, Scanner, Asset analysis, Macro, Methodology, Data health) consomem fixtures determinísticas de `api/catalog.py`. Isso foi uma decisão correta para a Fase 1, mas significa que **nenhum dado exibido tem origem operacional real**. O gargalo dominante não é código — é **fonte de dados**: não existe provedor aprovado para preço/OHLCV, calendário, macro, COT ou sentimento, e não existe armazenamento histórico.

A boa notícia: **quase todas as famílias de dados exigidas pelo produto têm fonte pública ou free tier viável**. O universo de 39 ativos cabe integralmente em fontes gratuitas, com três exceções importantes (CFTC COT — público mas sem cobertura de CFD; sentimento retail — apenas parcialmente gratuito; consenso de indicadores macro — quase sempre pago).

**Recomendação central:** começar a Fase 3 com **Twelve Data (preço/FX/índices/cripto) + FRED (macro/rates) + CoinGecko/Binance (cripto) + CFTC COT (posicionamento)**, todos gratuitos nos volumes de desenvolvimento, mantendo fixtures como fallback explícito. yfinance apenas como backfill de desenvolvimento, não como fonte de produção.

---

## 2. Gargalos identificados

Os gargalos abaixo consolidam o que já está registrado em `docs/PAGES_AUDIT.md` §5, `docs/DATA_REQUIREMENTS.md` e `docs/DECISIONS.md`, cruzando cada ponto com o código atual e classificando por impacto.

### 2.1 P0 — bloqueiam dados confiáveis

| # | Gargalo | Evidência no projeto | Impacto | Status |
|---|---|---|---|---|
| G1 | **Nenhuma fonte de preço/OHLCV aprovada** — quote, barras e retornos de todos os 39 ativos vêm de fixture determinística com preços hard-coded (`USOIL: 68.42`, `BTCUSD: 108420.0` em `_base_price`). | `api/catalog.py` (`_base_price`, `_factor`, `build_chart`), `status: "fixture"` em toda resposta | Toda a camada de score/técnico é não-produtiva; impossível validar o modelo contra mercado real | Documentado em `DECISIONS.md` como decisão aberta |
| G2 | **Identidade do USOIL indefinida** — CFD, spot, front-month ou continuous future? Rollover, timezone, sessão, volume real ou tick? | `instrument_type: "cfd_or_reference"` em `api/catalog.py`; `DATA_SPEC.md` §7 | Qualquer combinação de CFD com COT de futuros (regra do `DATA_SPEC.md` §7) é hoje impossível de etiquetar corretamente | Bloqueia Fase 3 |
| G3 | **Sem armazenamento histórico** — scores, barras, vintages macro e seasonality não são persistidos; só existe cache JSON configuracional | `DATA_REQUIREMENTS.md` §4 (Fase 2 pendente); `IMPLEMENTATION_PLAN.md` §0 "Ainda não existe" | Impossibilita Seasonality, Score History, Real Yield History, Backtests (páginas 6, 25, 30, 31 do inventário) e inviabiliza backfill | P1 do plano, dependência transversal |
| G4 | **Calendário e macro sem fonte produtiva** — 4 eventos e 3 observações macro hard-coded no backend; sem actual/forecast/previous, consenso ou revisões | `PAGES_AUDIT.md` §4; rotas `/api/calendar` e `/api/macro/overview` servem fixture | Heatmaps econômicos (páginas 16–23), Eco Surprise, calendar real: bloqueados | Fase 4 do plano |
| G5 | **Fórmula de score de referência desconhecida** — não copiável e não inferível; o `edgefinder-v0` é próprio | `PAGES_AUDIT.md` §5.3; `SCORING_METHODOLOGY.md` | Não é um gargalo de integração, mas condiciona quais dados precisam de cobertura de campo por campo | Resolvido por decisão (produto inspirado) |

### 2.2 P1 — bloqueiam cobertura das páginas de enriquecimento

| # | Gargalo | Evidência | Impacto |
|---|---|---|---|
| G6 | **COT sem ingestão** — nenhuma conexão com CFTC; mapping de contratos de futuros↔CFD inexistente | `PAGES_AUDIT.md` §6; módulo `positioning: disabled` em `api/catalog.py` | Páginas 8–11 (COT) bloqueadas |
| G7 | **Sentimento retail sem provedor** — módulo `sentiment: disabled` | `api/catalog.py` (`optional_modules`) | Página 1 (fator de score) e sentimento por ativo bloqueados |
| G8 | **Vintage/consenso macro ausente** — sem série histórica de indicadores, sem consenso, sem revisões | `PAGES_AUDIT.md` §5.8 | GDP Growth/Forecast, PMI, surprise (páginas 12–14, 22–24) bloqueados |
| G9 | **Mapping cross-asset** — 39 ativos com `provider_symbols: {"market_data": "development:<SYMBOL>"}`; nenhum mapping real para broker/bolsa/futuro/ETF | `api/catalog.py` (`asset()`) | Ingestão de qualquer provider exige tabela de mapping primeiro |
| G10 | **Frequências incompatíveis** — quote (segundos), diário macro, semanal COT e mensal/quarterly GDP compartilham timestamps simplificados | `PAGES_AUDIT.md` §5.9 | Heatmaps e correlações cross-asset arriscadas sem normalização temporal explícita |
| G11 | **Qualidade operacional ausente** — sem jobs de atualização, cache last-good, retries, backoff, rate-limit handling ou log de ingestão | `IMPLEMENTATION_PLAN.md` §0, Fase 3 | Qualquer provider live quebra a promessa de `data-health` (status stale/error observável) |
| G12 | **Seasonality sem amostra** — exige histórico contínuo + regra de contrato/roll auditável | `PAGES_AUDIT.md` §5.12 | Página 25 bloqueada; derivada de G1 + G3 |

### 2.3 P2 — riscos de produto/operação

| # | Gargalo | Evidência |
|---|---|---|
| G13 | **Licenciamento não decidido** — display, cache, histórico, export e atribuição por fonte; `.env.example` ainda tem chaves vazias | `.env.example`; `DATA_REQUIREMENTS.md` §6 |
| G14 | **Risco de rate limit/free tier** — nenhum controle de cota por provider no código; fontes gratuitas têm limites baixos (8 req/min em Twelve Data free, 25/dia Alpha Vantage) | Pesquisa §4; Fase 3 do plano |
| G15 | **Snapshots HTML de referência com possível PII** — arquivos em `pages/` incluem runtime Google e identificadores; não devem virar assets de produção | `PAGES_AUDIT.md` §5.14–15 |

**Síntese:** a cadeia crítica é **G1 → G9 → G11** (escolher fonte → mapear símbolos → operar com limites/retries) e **G1 + G3 → G12/G3** (histórico habilita seasonality/history/backtests). Macro (G4) e COT (G6) são trilhas paralelas que não dependem de preço.

---

## 3. Metodologia da pesquisa

- **Ferramentas:** busca web (Serper) para estado atual (2025–2026) de limites e termos; Gravity Index para checagem de catálogo de integrações (sem cobertura relevante para dados financeiros — nenhum serviço recomendado por lá foi adotado).
- **Critérios de avaliação** (derivados de `DATA_REQUIREMENTS.md` §6): cobertura de ativos, profundidade histórica, latência/delay, limites do free tier, necessidade de chave, licenciamento/redistribuição, estabilidade, esforço de adapter.
- **Período da pesquisa:** setembro de 2026. Limites de free tier mudam com frequência; revalidar antes de cada integração.
- **Não avaliados:** provedores puramente pagos (Polygon.io, Intrinio, Bloomberg, Refinitiv), fora do escopo "gratuito".

---

## 4. Fontes pesquisadas por família de dados

### 4.1 Ações, ETFs e índices (OHLCV/quote)

| Fonte | Free tier (verificado set/2026) | Cobertura no universo do projeto | Riscos / observações |
|---|---|---|---|
| **yfinance** (biblioteca Python, não oficial) | Sem chave; sem SLA; sujeito a 429 "Too Many Requests" | AAPL, MSFT, NVDA, TSLA, AMZN, META, SPY, QQQ, GLD, TLT, US30, US500, NAS100, GER40, UK100, JPN225, VIX, US10Y (`^TNX`), DXY (proxy `DX-Y.NYB`) | **ToS do Yahoo proíbem redistribuição**; endpoints não oficiais e instáveis; relatos recorrentes de bloqueio. Usar só para backfill/dev, nunca como fonte de produção |
| **Alpha Vantage** | 25 req/dia, 5 req/min | Ações/ETFs globais, FX, cripto, índices parciais | Limite diário muito baixo para 39 ativos diários + intraday; útil só para enriquecimento pontual |
| **Twelve Data** | **800 créditos/dia, 8 req/min**; real-time US, forex, cripto; time series 5000+ símbolos | Melhor cobertura geral: ações, ETFs, FX, cripto, índices, commodities via símbolos equivalentes | Crédito por requisição; intraday consome mais plano; indicadores técnicos (RSI/EMA/ATR) são endpoints separados que também consomem créditos |
| **Finnhub** | 60 req/min (API key gratuita) | Ações US, FX, cripto, fundamentals, **economic calendar incluído** | Índices/commodities CFD não cobertos no free tier |
| **Financial Modeling Prep (FMP)** | 250 req/dia (free) | Ações, ETFs, índices, FX, COT, calendário | Atraso em dados intraday no free tier |
| **Stooq** | CSV público sem chave | Ações, índices, FX, commodities (símbolos próprios) | Sem garantia de disponibilidade; EOD only; interface não oficial |
| **Investpy / Investing.com (scraping)** | Sem chave | Cobertura ampla multi-asset | **Frágil e ToS-problemático**; quebra com mudanças de DOM; não recomendado |

**Leitura:** para o universo do projeto, **Twelve Data é a melhor base gratuita única** (cobre classes de ativos que yfinance cobre mal — FX e índices — e tem limite diário utilizável). yfinance é o complemento de backfill histórico.

### 4.2 Cripto

| Fonte | Free tier | Observações |
|---|---|---|
| **CoinGecko** | Sem chave: ~10–30 req/min; demo key disponível; OHLCV e histórico completo | Agregador multi-exchange; ideal para BTC/ETH/SOL no painel |
| **Binance public API** | Sem chave para market data; klines/OHLCV completos; WS real-time <50ms | Fonte de exchange, não agregada; latência melhor; restrições regionais aplicáveis |
| **Coinbase / Kraken public** | Sem chave, endpoints públicos de ticker/candles | Alternativas regionais |
| **CoinMarketCap API** | Free tier limitado (~10k créditos/mês) | Menos generoso que CoinGecko para começar |

**Leitura:** **CoinGecko** para o painel (simplicidade, sem chave), **Binance** se precisar de real-time/intraday de alta frequência depois.

### 4.3 Macro, rates e séries econômicas

| Fonte | Free tier | Cobertura relevante | Observações |
|---|---|---|---|
| **FRED (St. Louis Fed)** | Gratuito com API key; **120 req/min** | US10Y (`DGS10`), US02Y (`DGS2`), breakevens (`T10YIE`), WTI (`DCOILWTICO`), VIX (`VIXCLS`), DXY-components, CPI, GDP, PMI (via ISM não; via FRED só proxies) | **ALFRED fornece vintages** (valores as-known-at-date) — resolve parcialmente G8 para séries de origem oficial; ToS permitem exibição com atribuição, redistribuição em massa restrita |
| **BLS / BEA / Eurostat / OECD SDMX** | APIs públicas gratuitas | CPI, emprego, PIB, PMI (via OECD) | Requer normalização própria; sem consenso de mercado |
| **World Bank API** | Gratuita sem chave | Indicadores anuais por país | Frequência anual — serve GDP Growth histórico, não ponto de entrada |
| **Trading Economics** | Guest:limited (ex.: poucas séries sem conta) | Cobertura ampla com consenso e calendário | **Guest access insuficiente** para produção; plano pago necessário para escala |
| **IMF SDMX / DBnomics** | Gratuitas | GDP, contas nacionais, forecasts (IMF WEO) | Boas para GDP forecast (página 23) em frequência trimestral/anual |

**Leitura:** **FRED é a espinha dorsal macro gratuita** — e o ALFRED ataca diretamente o gargalo de vintages (G8) para séries americanas. Para GDP/PMI por país (heatmaps AU/CN/EU/JP/UK), combinar OECD/Eurostat/IMF; consenso de mercado (actual vs forecast) continuará sendo o item mais difícil de obter grátis.

### 4.4 Calendário econômico

| Fonte | Free tier | Actual/forecast/previous? | Observações |
|---|---|---|---|
| **JBlanked Calendar API** | Gratuito (documentado em fev/2026) | Sim (agrega Forex Factory, MQL5 etc.) | Comunidade MT5; estabilidade e licença de exibição a confirmar; ideal para PoC da Fase 4 |
| **FMP Economic Calendar** | Incluído no free tier (250 req/dia) | Sim | Documentação estável; bom fallback |
| **Finnhub economic calendar** | Incluído no free tier | Parcial | Cobertura de impacto/consenso limitada no free |
| **Trading Economics** | Pago para uso sério | Sim, com revisões | Referência de qualidade; fora do free |
| **Forex Factory / FXStreet (scraping)** | Sem API oficial | Sim na página | **ToS-problemático**; só como referência manual |

**Leitura:** **JBlanked ou FMP** para a Fase 4; Trading Economics continua sendo o alvo pago se o produto exigir consenso confiável e revisões auditáveis.

### 4.5 COT / posicionamento institucional

| Fonte | Custo | Observações |
|---|---|---|
| **CFTC Public Reporting Environment (PRE)** | **Público, gratuito, com API** (`publicreporting.cftc.gov`, Socrata) | Fonte oficial; formato JSON/CSV; séries semanais desde 2006+; **cobertura de futuros regulados — não CFD**; exige mapping de contratos (CL→USOIL etc.) e nota de incerteza conforme `DATA_SPEC.md` §7 |
| **FMP COT Report API** | Incluído no free tier | Espelha CFTC com símbolos normalizados; útil para prototipar o mapping antes de integrar a fonte primária |
| **COT reports via `cot_reports` (PyPI)** | Gratuito | Wrapper Python para os arquivos oficiais; agiliza ingestão |

**Leitura:** **CFTC PRE é a fonte correta** (pública, auditável, gratuita) — o gargalo aqui não é acesso, é o **mapping contrato↔CFD** (G2) e a política de interpretação. COT fecha as páginas 8–11 sem custo.

### 4.6 Sentimento retail e dados derivados

| Fonte | Custo | Observações |
|---|---|---|
| **Myfxbook / Dukascopy / FXCM** (sentimento retail) | Página pública; sem API oficial gratuita | Únicos proxies gratuitos; scraping frágil e ToS incerto; manter módulo `disabled` no MVP |
| **Calculado internamente ( proxies técnicos)** | — | Momentum/volatilidade calculados sobre OHLCV livre; recomendação: tratar "sentimento" como módulo pago futuro |

**Leitura:** mantém-se a decisão atual (`sentiment: disabled`) — não há fonte gratuita confiável e licenciável hoje.

### 4.7 Opções/IV, notícias e alternativos

- **Opções/IV:** CBOE publica alguns dados públicos (VIX e índices); cadeia de opções com greeks/IV completa é domínio pago. Mantém `P2/P3`.
- **Notícias:** Finnhub free inclui news genérica; alphas de NLP ficam para P3.
- **Alternativos:** fora do escopo gratuito.

### 4.8 Mineração de dados (web scraping) — avaliação e advertência

O termo "mineração de dados" foi interpretado em duas frentes:

1. **Ingestão de fontes públicas via API** (recomendado): CFTC PRE, FRED, CoinGecko, Binance, Stooq, FMP — todas consultáveis por HTTP sem custo e com termos explícitos.
2. **Web scraping de portais financeiros** (Yahoo, Investing, Forex Factory): tecnicamente viável (Playwright/BeautifulSoup/Apify), mas **não recomendado como fonte de produção** — viola a maioria dos ToS, quebra silenciosamente e conflita com os princípios do projeto (`DATA_REQUIREMENTS.md` §6: confirmar direitos antes de conectar qualquer fonte). Exceção pragmática: yfinance para **backfill de desenvolvimento**, com dados nunca expostos como "live".

---

## 5. Matriz de cobertura — fontes gratuitas × universo do projeto

| Família | Ativos do projeto | Fonte gratuita recomendada | Cobre tudo? | Bloqueio restante |
|---|---|---|---|---|
| Quote/OHLCV ações/ETFs | AAPL, MSFT, NVDA, TSLA, AMZN, META, SPY, QQQ, GLD, TLT | Twelve Data (+ yfinance p/ histórico longo) | ✅ | Nenhum |
| Quote/OHLCV FX | 8 pares FX | Twelve Data / exchangerate.host | ✅ | Nenhum |
| Quote/OHLCV índices | US30, US500, NAS100, GER40, UK100, JPN225, VIX | Twelve Data (índices), yfinance `^` symbols p/ histórico | ⚠️ Parcial | Símbolos de índice variam por provider; mapping exigido (G9) |
| Cripto | BTC, ETH, SOL | CoinGecko / Binance | ✅ | Nenhum |
| Commodities (CFD) | USOIL, UKOIL, NATGAS, XAUUSD, XAGUSD, COPPER, WHEAT, CORN | Twelve Data (WTI/Brent/Gold spot equivalents) ou proxies ETF (USO, BNO, GLD, SLV, CPER, WEAT, CORN) | ⚠️ Parcial | Definir identidade do instrumento (G2); CFD de broker não existe em fonte pública |
| Rates/macro | US10Y, US02Y, DXY | FRED (`DGS10`, `DGS2`, `DTWEXBGS`) | ✅ | Nenhum (frequência diária) |
| Calendário | Global | JBlanked / FMP | ⚠️ Parcial | Consenso estável e IDs — validar na Fase 4 |
| COT | Futuros mapeáveis | CFTC PRE | ✅ p/ futuros | Mapping CFD↔futuro + nota de incerteza (G2) |
| Macro com consenso/vintage | Heatmaps AU/CN/EU/JP/UK | FRED/ALFRED (US), OECD/Eurostat/IMF (resto) | ⚠️ Parcial | Consenso de mercado (actual×forecast) raramente grátis (G8) |
| Sentiment | — | Nenhuma gratuita confiável | ❌ | Manter `disabled` |
| Seasonality | Derivada | Calculada sobre histórico próprio (G1+G3 resolvidos) | ✅ | Depende de armazenamento (G3) |

---

## 6. Recomendações e roadmap

### 6.1 Stack gratuito recomendado (Fase 3 — primeiro provider live)

1. **Twelve Data** — preço/OHLCV de ações, ETFs, FX, cripto e índices. 800 req/dia gratuitos são suficientes para o universo de 39 ativos em 1D com cache diário (~50 req/dia); intraday 15M/1H cabe nos limites com cache por timeframe.
2. **FRED** — US10Y, US02Y, DXY (proxy), VIX, WTI spot para referência. Key gratuita, 120 req/min; ALFRED fornece vintages para future-proofing de macro.
3. **CoinGecko** — cripto sem chave, como redundância de cripto e para validação cruzada.
4. **CFTC PRE** — COT oficial gratuito; começa a resolver G6 sem custo, respeitando a regra de mapping explícito CFD↔futuro do `DATA_SPEC.md` §7.
5. **yfinance** — apenas backfill de histórico longo em desenvolvimento, com dados rotulados `source: "yfinance-dev-backfill"`, nunca `live`.

### 6.2 Arquitetura de ingestão (endereça G11, G14)

- **Adapter por provider** atrás do contrato existente (`core/protocols.py`), sem lógica de vendor no domínio — já previsto em `DECISIONS.md`.
- **Rate-limit client-side** por provider com token bucket + cache last-good; marcar `stale` em vez de falhar a página.
- **Persistir payload bruto** (raw store) + normalizado, com retenção documentada por provider (`DATA_SPEC.md` §8).
- **Observabilidade:** log de ingestão por capability no Data health (endpoint previsto no contrato).
- **Tabela de mapping de símbolos** (G9): `canonical_symbol → {provider, provider_symbol, instrument_type, notes}` — pré-requisito de qualquer adapter; populada primeiro para os 8 ativos focused (USOIL + FX majors + US30/US500).

### 6.3 Decisões que continuam bloqueadoras (para `DECISIONS.md`)

1. **Identidade do USOIL** (G2): recomenda-se fixar **continuous front-month WTI future (CL)** como referência analítica, com o CFD do broker opcional via MT5 read-only — assim COT (CL) e preço (CL) compartilham a mesma identidade de contrato e a nota de incerteza desaparece do score.
2. **Universo inicial**: recomenda-se reduzir o MVP aos grupos commodities+FX+indices+rates (~24 ativos), mantendo equities/ETFs/cripto na segunda onda — reduz o consumo de free tier e o esforço de mapping.
3. **Política de export/redistribuição**: fontes gratuitas têm termos heterogêneos (Twelve Data permite display com atribuição; FRED permite com restrições; yfinance não permite). Definir antes de expor dados além de `internal-display`.

### 6.4 Sequência sugerida de integração

| Passo | Ação | Gargalos resolvidos |
|---|---|---|
| 1 | Tabela de mapping de símbolos para universo focused | G9 |
| 2 | Adapter Twelve Data (1D, close-only) + rate limiter + last-good cache | G1, G11, G14 |
| 3 | Adapter FRED para rates + ALFRED vintages | G4 (parte), G8 (US) |
| 4 | Adapter CFTC PRE + mapping CL↔USOIL | G6 |
| 5 | Histórico persistido (raw + normalizado) e cron de ingestão | G3 |
| 6 | Adapter CoinGecko (cripto) e expansão para equities/ETFs | cobertura |
| 7 | Calendário JBlanked/FMP com validação de consenso | G4 |
| 8 | Seasonality/Score History sobre o histórico próprio | G12 |

### 6.5 Riscos e mitigações

| Risco | Mitigação |
|---|---|
| Free tier muda/é reduzido (ex.: Alpha Vantage já reduziu de 500→25/dia) | Contrato de adapter já isola o vendor; fixture volta a ser fallback explícito `status: fixture` |
| yfinance bloqueado (429s recorrentes) | Tratado como fonte não confiável; nunca dependência de produção |
| Commodities CFD sem fonte pública exata | Identidade CL (futuro) + ETFs como proxies; nota de incerteza na UI |
| Consenso macro não disponível grátis | Eco Surprise fica P3/pago; heatmaps usam observed apenas, rotulado |
| Scraper quebra sem aviso | Proibido em produção (princípio `DATA_REQUIREMENTS.md` §6) |

---

## 7. Conclusões

1. **O gargalo dominante é a ausência de fontes aprovadas, não de código.** O projeto já tem contratos, schemas, fixtures versionadas, testes e estados de qualidade — a infraestrutura para receber um provider live existe e está pronta (Fase 3).
2. **O universo de 39 ativos é quase inteiramente coberto por fontes gratuitas** — com exceções declaradas: sentimento retail, consenso macro (não-US) e CFD puro de broker.
3. **O custo de entrada é zero**: Twelve Data + FRED + CoinGecko + CFTC cobrem quote/OHLCV, macro, cripto e posicionamento sem pagamento, dentro dos limites de desenvolvimento.
4. **As decisões bloqueadoras de `DECISIONS.md` continuam sendo o passo 1** — especialmente a identidade do USOIL (G2), que determina o mapping de COT e a comparabilidade do preço.
5. **Web scraping não é solução de dados para este projeto** — em conflito com os princípios de licenciamento e com a regra de qualidade; fontes públicas com API são suficientes.

---

## 8. Referências da pesquisa

1. EODHD — *The 2026 Market Data API Scorecard: Comparing 6 leading providers*: https://eodhd.com/financial-academy/financial-faq/the-2026-market-data-api-scorecard-comparing-6-leading-providers
2. Stackademic — *Stock Price API: Best Free vs Paid Options (2026)*: https://blog.stackademic.com/stock-price-api-best-free-vs-paid-options-2026-82370a377819
3. NB-Data — *Best Financial Data APIs in 2026*: https://www.nb-data.com/p/best-financial-data-apis-in-2026
4. InsiderFinance — *EODHD vs Alpha Vantage: Stock API Comparison (2026)*: https://wire.insiderfinance.io/eodhd-vs-alpha-vantage-stock-api-comparison-2026-932de2c4a378
5. Macroption — *Getting and Using Alpha Vantage API Key* (limites do plano free): https://www.marketdata.app/alternatives/yahoo-finance-api/
6. Twelve Data — *Pricing* e *Support/Trial* (free = 8 req/min, 800/dia): https://twelvedata.com/pricing ; https://support.twelvedata.com/en/articles/5335783-trial
7. Finnhub — *Stock APIs*: https://finnhub.io/
8. Financial Modeling Prep — *COT Report List API* e *Economic Data Releases Calendar API*: https://site.financialmodelingprep.com/developer/docs/stable/cot-report-list ; https://site.financialmodelingprep.com/developer/docs/stable/economics-calendar
9. Scrapfly — *How to Get Yahoo Finance Data in Python (2026)* (rate limits, endpoint não oficial): https://scrapfly.io/blog/posts/guide-to-yahoo-finance-api
10. Medium — *Why yfinance Keeps Getting Blocked, and What to Use Instead* (429s): https://medium.com/@trading.dude/why-yfinance-keeps-getting-blocked-and-what-to-use-instead-92d84bb2cc01
11. Market Data — *How To Use The Yahoo Finance API* (status 2026): https://www.marketdata.app/alternatives/yahoo-finance-api/
12. Yahoo — *Yahoo Developer API Terms of Use* (rate limits a critério do Yahoo): https://legal.yahoo.com/us/en/yahoo/terms/product-atos/apiforydn/index.html
13. CFTC — *Commitments of Traders* e *Public Reporting Environment (PRE)*: https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm ; https://publicreporting.cftc.gov/stories/s/User-s-Guide/p2fg-u73y/
14. `cot_reports` (PyPI) — wrapper Python para relatórios CFTC: https://github.com/NDelventhal/cot_reports
15. JBlanked — *News Calendar API Documentation*: https://www.jblanked.com/news/api/docs/calendar/
16. Trading Economics — *API* (calendário e séries; guest limitado): https://tradingeconomics.com/api/
17. CoinGecko — *API* e *Best Free Crypto APIs in 2026*: https://www.coingecko.com/en/api ; https://www.coingecko.com/learn/best-free-crypto-api
18. altFINS — *Best Free Crypto API in 2026* (Binance public API, latência WS): https://altfins.com/knowledge-base/best-free-crypto-api-in-2026-9-no-cost-options-compared/
19. FRED — *API Terms of Use*, *API Keys*, *ALFRED vintages*: https://fred.stlouisfed.org/docs/api/terms_of_use.html ; https://fred.stlouisfed.org/docs/api/api_key.html
20. apis.io — *FRED Plans/Pricing* (120 req/min por key): https://apis.io/plans/fred/fred-plans-pricing/
21. ksred — *Financial Data APIs Compared* (25+ APIs, free tiers): https://www.ksred.com/the-complete-guide-to-financial-data-apis-building-your-own-stock-market-data-pipeline-in-2025/

*Limites e planos verificados em setembro de 2026 via busca web; sujeitos a mudança. Revalidar no momento da integração e registrar em `docs/DECISIONS.md`.*
