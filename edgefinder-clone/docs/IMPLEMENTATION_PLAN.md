# Plano de implementação e conclusão funcional

## 0. Baseline real (07/09/2026)

### Já existe

- Aplicação separada do console MT5.
- Frontend React 19 + Vite, em `5174`.
- API FastAPI mínima, em `8174`, somente com métodos GET.
- Catálogo determinístico de 39 instrumentos provider-neutral.
- Fixtures de quote, OHLCV, fatores técnicos/macro, calendário e metodologia.
- Contratos Pydantic estritos com envelopes de proveniência e testes automatizados.
- Fixtures versionadas em `fixtures/contracts/v1` para USOIL, score golden e estados de qualidade.
- Documentação de produto, UX, dados, score, arquitetura, API e decisões.
- Auditoria visual da pasta `pages` em [`PAGES_AUDIT.md`](PAGES_AUDIT.md).

### Ainda não existe

- Fonte live aprovada **para o universo completo**; a Fase 3 entregou o primeiro provider live (Twelve Data) restrito à allowlist inicial com XAUUSD, metais e FX majors.
- Jobs de atualização, cache last-good, retries e log de ingestão.
- Histórico persistido para scores, barras, macro vintages e seasonality.
- Watchlist funcional/persistente.
- Rotas de macro-series, sentiment, seasonality, correlations, score history, backtests e update log.
- Telas correspondentes às 32 capturas.
- Paridade visual verificável com o Looker Studio.

## 1. Regra de escopo

As 32 capturas são referência de inventário e intenção, não implementação pronta. O produto deve atingir primeiro equivalência funcional original e rastreável. Fórmulas, dados, conectores, imagens e conteúdo privados do relatório não devem ser copiados ou inferidos como fatos.

Toda feature derivada das capturas deve ter estado `confirmed`, `inferred` ou `unknown`. A lista detalhada está em [`PAGES_AUDIT.md`](PAGES_AUDIT.md).

## 2. Ordem recomendada de execução

### Fase 0 — decisões bloqueadoras

**Objetivo:** impedir que o time construa em cima de uma fonte ou semântica errada.

1. Confirmar se o alvo é equivalência funcional, visual, reprodução licenciada ou produto inspirado.
2. Obter captura/PDF/inspeção autorizada de cada página que será priorizada.
3. Escolher o universo inicial: recomendação é começar com commodities, FX, índices e rates, em vez dos 39 ativos.
4. Definir o instrumento de referência do ativo principal: **decidido — XAUUSD é o leading asset** (ouro spot, `instrument_type=spot`); USOIL permanece secundário.
5. Selecionar uma fonte aprovada para preço/histórico e uma para calendário/macro.
6. Registrar licença de display, cache, histórico, export, atribuição, atraso, rate limit e custo.

**Saída:** decisões preenchidas em `DECISIONS.md`, provider decision record, mapping inicial e matriz de evidência.

### Fase 1 — contratos e dados locais executáveis

**Status:** concluída em 07/09/2026.

**Objetivo:** converter documentação em software testável sem rede.

#### Entregas

1. Schemas Pydantic estritos para instrumento, quote, barra, macro, evento, fator, score, saúde e respostas de API.
2. Envelope comum em registros observados/normalizados/derivados: `source`, `provider_symbol`, `observed_at`, `retrieved_at`, `timezone`, `status`, freshness, flags de qualidade, licença e classe do dado.
3. Separação entre `instrument.id` canônico e `provider_symbols` namespaced. O catálogo de desenvolvimento usa `development:<SYMBOL>` e não afirma que o símbolo é um identificador real.
4. Estados explícitos `live`, `delayed`, `stale`, `missing`, `error`, `disabled` e `fixture`, com validação dos flags de stale/delayed e ausência de timestamp.
5. Endpoints do núcleo anotados com `response_model`, validando as respostas na fronteira FastAPI.
6. Fixtures versionadas em `fixtures/contracts/v1`: USOIL, golden score e qualidade.
7. Score corrigido: somente fatores direcionais contribuem; volatilidade é `direction_neutral`; fatores indisponíveis não contribuem; pesos direcionais são renormalizados; exclusões e completude são expostas.
8. Metadados de conflito adicionados ao snapshot: dispersão, extremos positivo/negativo e rótulo quando há sinais direcionais opostos.
9. Testes unitários, golden, de estados de qualidade, OHLC, mapping, endpoints e timeframe.

#### Critérios de aceite atendidos

- Cada resposta do núcleo valida contra um schema Pydantic.
- Fixture idêntica produz o mesmo score.
- Dado ausente/stale/error/disabled não é convertido em zero neutro.
- Completude não mascara o módulo de posicionamento desabilitado.
- Volatilidade não altera a direção por contribuição artificial.
- Mapeamentos provider-specific não são apresentados como mapping canônico.
- O frontend existente continua consumindo os campos legados necessários, enquanto recebe a proveniência canônica.

#### Verificação

```text
24 passed
npm run build -> successful
```

### Fase 2 — MVP funcional do núcleo

**Status:** concluída em 07/09/2026.

**Objetivo:** entregar uma aplicação útil em fixture mode.

#### Rotas

- `GET /health`
- `GET /api/data-health`
- `GET /api/instruments`
- `GET /api/scanner`
- `GET /api/assets/{symbol}/overview`
- `GET /api/assets/{symbol}/chart`
- `GET /api/assets/{symbol}/factors`
- `GET /api/calendar`
- `GET /api/macro/overview`
- `GET /api/methodology`

As rotas existentes devem ser completadas com filtros, timestamps, unidades e estados do contrato, não apenas com novos mock values.

#### UI

1. Overview e Scanner sobre universo definido.
2. Asset analysis de USOIL e demais instrumentos suportados.
3. Gráfico com timeframe real e resumo textual.
4. Macro e calendário consumidos pela API, sem arrays hard-coded no React.
5. Data health navegável pelo menu principal.
6. Watchlist local funcional.
7. URL deep-link para página, símbolo, filtros e timeframe.
8. Estados loading, empty, partial, stale, error e unavailable em cada módulo.

**Aceite:** fluxo Scanner → Asset analysis → Methodology funciona; refresh do browser preserva estado; nenhum botão sem ação; UI deixa claro que fixture não é live.

#### Entregas realizadas

- API de scanner com filtro server-side de `min_score`, classe, direção, busca, ordenação e limite.
- Timeframe real para `15M`, `1H`, `4H` e `1D`, com espaçamento temporal correspondente nas barras.
- Macro e calendário consumidos pela API no frontend; arrays hard-coded foram removidos da interface.
- Deep links por query string para página, símbolo, classe, busca e timeframe.
- Watchlist local via `localStorage`, com ação funcional na Asset analysis.
- Estados de qualidade visíveis em quote, gráfico, macro, calendário, módulos e Data Health.
- Identificação de conflitos e exclusões na tela de fatores.
- Tabelas navegáveis por teclado e gráficos com texto alternativo.
- Testes de filtros, IDs de eventos, timeframe e build do frontend.

#### Verificação

```text
29 passed
npm run build -> successful
```

### Fase 3 — primeiro provider live

**Status:** implementada em 09/09/2026.

**Objetivo:** substituir fixtures de uma família sem quebrar o domínio.

**Decisão de leading asset:** XAUUSD (ouro spot) é o ativo principal do produto — primeiro símbolo live, default de deep analysis e instrumento do contrato. USOIL permanece no catálogo como ativo secundário (era apenas o filtro da URL de referência).

#### Entregas realizadas

1. Contrato de provider vendor-neutral em `core/protocols.py` (`ProviderRequest`/`ProviderResult`/`ProviderRecord`, `ProviderError` com códigos documentados).
2. Mapping explícito de símbolos em `api/provider_registry.py` (XAUUSD → `XAU/USD`, metais, FX majors, `I:US10Y`); símbolo sem mapping nunca improvisa fallback.
3. Adapter isolado `providers/twelvedata.py` com rate limiter client-side (7 créditos/min no free tier), timeout, retries com backoff, códigos `rate_limited`, `network_error`, `schema_error`, `unmapped_symbol`, `unsupported_timeframe`.
4. Cache last-good atômico + log bruto append-only em `data/store.py` (`data/cache`, `data/store`, fora do Git).
5. Camada de composição `api/market_data_service.py`: allowlist de símbolos (`LIVE_SYMBOL_ALLOWLIST`), fallback explícito para fixture, renderização de quote/chart compatível com os schemas canônicos, marcação stale por `STALE_AFTER_SECONDS`.
6. Rotas `/api/assets/{symbol}/overview` e `/chart` consomem snapshot live quando habilitado; `/health` e `/api/data-health` expõem o estado do provider live a partir de evidência de cache, sem bloquear a página.
7. Testes cobrem mapping, adapter (payload gravado, 429, schema change, unmapped), allowlist, stale/last-good e fallback fixture.

**Aceite:** sem `MARKET_DATA_API_KEY` o produto roda 100% fixture; com a chave e `XAUUSD` na allowlist, quote/chart servem dados live com proveniência; falha do provider degrada para fixture/stale sem quebrar o contrato; nenhum segredo em logs.

**Aceite:** desligar a chave retorna fixture/offline de modo explícito; nenhum segredo aparece em logs; provider nunca vaza payload proprietário para a UI.

### Fase 4 — macro e calendário confiáveis

**Objetivo:** fechar o contexto necessário para Overview/Macro e as heatmaps econômicas.

1. Criar endpoint de séries macro com unidade, periodicidade, release, revision e vintage/as-of.
2. Substituir eventos hard-coded por provider licenciado e IDs estáveis.
3. Adicionar actual/forecast/previous, surpresa padronizada e revisão.
4. Definir timezone do evento e apresentação localizada.
5. Implementar primeiro `US Economic Heatmap`; somente depois AU, CN, EU, JP e UK.
6. Adicionar GDP, GDP forecast e Services PMI apenas quando fonte, consenso e licença estiverem aprovados.

#### Entregas realizadas (Fase 4)

1. Contratos vendor-neutral de macro/calendário em `core/macro_protocols.py` (`MacroRequest`/`MacroObservation`/`MacroResult`, `CalendarEvent`/`CalendarResult`) com release/revision provenance.
2. Adapter `providers/fred.py` com catálogo aprovado de séries (DGS10, DGS2, T10YIE, DCOILWTICO, CPIAUCSL, FEDFUNDS), `observation_end` como vintage/as-of (sem look-ahead) e códigos de erro documentados.
3. Camada de composição `api/macro_service.py`: séries com labeled fixture determinística como fallback explícito, regime derivado (curva 10Y−2Y) e heatmap US.
4. Endpoints novos: `/api/macro/series/{series_id}` (unidade, periodicidade, release, revision, vintage), `/api/economic-heatmap/{region}` (US apenas; demais regiões retornam 404 explícito).
5. Calendário consolidado em `macro_service.get_calendar` com actual/forecast/previous e status fixture rotulado; provider licenciado encaixa atrás do mesmo envelope.
6. Política de consenso: forecast permanece vazio ("—") porque nenhuma fonte gratuita licencia consenso de mercado — missing nunca é falsificado (DATA_SPEC §4).
7. Testes cobrem adapter (key ausente, série não aprovada, payload malformado, missing markers), fallback fixture, regime sem look-ahead, shape do heatmap e contratos dos endpoints.

#### UI alinhada à referência (pages/)

- Tema claro estilo relatório Looker derivado dos snapshots: superfícies brancas, bordas 1px `#dadce0`, acento Google blue `#1a73e8`, tipografia Roboto + Roboto Mono.
- Sidebar hierárquica com grupos (Scorecards, Rankings, Macro, Reference) e seção "Not connected" honesta para COT/Sentiment/Seasonality.
- Asset Scorecard: header de ativo com quote/score/meta, gauge de score −10..+10 com agulha, factor bars centradas em zero com eixo, tabela de fatores macro (actual/forecast "—"), chart com grid e timeframe tabs reais.
- Páginas novas conforme templates da referência: Top Setups (ranking com sort), US Economic Heatmap (matriz com janela e nota de consenso), Economic Calendar (tabela temporal com actual/forecast/previous), Macro Context, Methodology e Data Health em cards claros.

**Aceite:** um evento/observação pode ser reprocessado com o conhecimento disponível na data, sem look-ahead; dashboard distingue observado, forecast e derived.

### Fase 5 — histórico e módulos de enriquecimento

**Status:** implementada em 09/09/2026 (primeira onda: Score History, Updates Log, Seasonality, COT, Real Yield, Market Heatmaps, Carry Scanner; Trade Ideas/Backtests permanecem para onda posterior).

#### Entregas realizadas

1. **Score History** — snapshots persistidos em `data/store/score_history/` (JSONL append-only, fora do Git) a cada renderização de overview; guarda `once-per-day + score-change` para não inflar o arquivo; nunca reprocessado retroativamente; modo fixture serve série demo determinística rotulada.
2. **Data Updates Log** — endpoint `/api/updates-log` lê o log de ingestão append-only da Fase 3 (JSONL), mais recentes primeiro; entrada vazia é `missing` honesto.
3. **Monthly Seasonality** — `/api/seasonality/{symbol}`: média de retorno por mês civil + win rate, sobre a amostra diária armazenada (fixture determinística quando não há barras reais); rótulo da amostra viaja no payload.
4. **COT (primeiro módulo de enriquecimento com provider real gratuito)** — adapter `providers/cot.py` para o dataset público CFTC Legacy Futures-Only (`publicreporting.cftc.gov/resource/6dca-aqww`, Socrata, sem chave), mapping explícito de contratos (`XAUUSD → 088691` COMEX gold, XAGUSD, USOIL, COPPER, NATGAS), probe de disponibilidade com cache de processo; semântica do relatório Legacy confirmada contra o dataset real: **noncommercial** (especulativo/alavancado) e **commercial** (hedgers) — categorias managed-money pertencem ao relatório Disaggregated e não são atribuídas aqui; endpoints `/api/cot/{symbol}/latest` e `/history`; fallback fixture rotulado com `mapping_confirmed: false`.
5. **Real Yield History** — `/api/real-yield/US10Y`: derivado (nominal DGS10 − breakeven T10YIE), períodos sem as duas pernas são omitidos, nunca interpolados.
6. **Market Heatmaps (momentum/volatilidade)** — `/api/market-heatmap/{symbol}`: dados derivados da amostra do gráfico, com nota de derivação.
7. **Carry Trade Scanner** — `/api/carry-scanner`: decomposição de carry (juro US − juro local) com rates rotulados como fixture; ordenado do menor para o maior carry.
8. **UI** — sidebar com novo grupo "History" (Score History, Data Updates Log, Monthly Seasonality, COT Positioning) e remoção de COT/Seasonality da seção "Not connected" (resta apenas Crowd Sentiment); páginas novas no tema Looker.
9. **Dark mode** — toggle na topbar com persistência em `localStorage` e fallback `prefers-color-scheme`; implementado por troca de tokens CSS (`[data-theme="dark"]`), mantendo o tema claro da referência como default.

**Aceite por módulo atendido:** fonte/licença (CFTC público; demais fixture rotulado), schema Pydantic, fixture determinística, endpoint, visualização, estado de qualidade, nota de metodologia, testes (23 novos) e limitações documentadas.

**Onda 2 da Fase 5 (implementada em 09/09/2026):**

10. **COT Disaggregated (managed money)** — segundo adapter `DisaggregatedCotAdapter` (`providers/cot.py`) para o dataset CFTC Disaggregated Futures-Only (`72hh-3qpy`), com proveniência própria (`source: CFTC Disaggregated Futures-Only`) e nunca mesclado ao Legacy; spread de managed money mantido como categoria separada (categoria própria da CFTC); endpoint `/api/cot/{symbol}/disaggregated`; fallback fixture rotulado.
11. **COT Trends** — `/api/cot/{symbol}/trends`: derivado do histórico Disaggregated (net latest, WoW delta, média 8 semanas, extremos e range); nota de derivação explícita; interpretação trend-following vs contrarian permanece não decidida.
12. **COT Velocity** — `/api/cot/{symbol}/velocity`: variação semanal do net em contratos (não percentual) + média móvel de 4 semanas; sem normalização inventada (PAGES_AUDIT página 11).
13. **Job de persistência diária** — `jobs/persist_daily.py` (CLI idempotente, sem daemon): busca barras 1D via camada da Fase 3, mescla em `data/store/daily_bars/<SYMBOL>.json` com rótulo de proveniência (`provider` | `fixture_seed`), grava snapshot de score e linha no log de ingestão; `--fixture` semeia offline; a amostra armazenada passa a alimentar seasonality (`daily_sample`), que só recebe `live` quando a proveniência é `provider`/`provider_cache` — seed de fixture nunca vira 'live'.

**Onda 3 da Fase 5 (implementada em 09/09/2026, com FRED key configurada):**

14. **FRED key ativa** — macro/heatmaps/real-yield passam a `live` com séries reais do St. Louis Fed; a key fica em `.env` (fora do Git), e o serviço re-verifica a presença de key a cada 60s sem restart.
15. **Trade Ideas (read-only)** — `/api/ideas` e `/api/assets/{symbol}/idea`: leitura rules-based do scorecard atual (3 condições direcionais, missing = "not met", nunca neutro); estado `aligned_bullish|aligned_bearish|mixed|no_signal`; sem target/stop/tamanho/previsão (não-executável por design); rota nomeada `/ideas` para respeitar o guard de no-execution.
16. **Scenario Backtests** — `/api/assets/{symbol}/backtest/{scenario}` com `trend_continuation` (score ≥ +5) e `score_reversal` (≤ −5); replay determinístico sobre os closes diários persistidos pelo job (302 closes provider para XAUUSD); trigger derivado (retorno 10d mapeado à escala −10..+10) explicitamente rotulado como proxy; horizontes 5/10/20d, janelas parciais excluídas (sem look-ahead — coberto por teste que injeta série sintética), limitações listadas no payload; hit-rate/mediana/best/worst por horizonte.
17. **Multi-region Economic Heatmaps** — `/api/economic-heatmap/{region}` para US, AU, CN, EU, JP, UK; catálogo FRED internacional validado por probe contra a API real antes da inclusão; notas de cobertura honestas (CPI OECD com lag; JP CPI descontinuado em 2021; CN sem 10Y — usa 3M interbank); fixture rotulada por região quando não há key; endpoint de região não aprovada retorna 404 com a lista de regiões válidas.
18. **Job diário completo + agendamento** — `py -m jobs.persist_daily` agora também faz snapshot COT (Legacy + Disaggregated) em `data/store/cot_history/` com merge por `report_date` (idempotente, linha live nunca é sobrescrita por fixture); scripts de agendamento em `scripts/crontab.txt` (cron) e `scripts/run_daily.ps1` (Task Scheduler); job executado com dados reais (302 barras + 8 relatórios COT por fonte).

**Fase 7b (10/09/2026) — provider de opções ao vivo (Tradier):** etapa 3 do plano concluída. `providers/options_provider.py` (adapter Tradier com endpoints verificados — `/markets/options/expirations` + `/markets/options/chains` com Bearer auth; retries/backoff/rate-limit como os demais adapters; sandbox → status `delayed`, nunca `live`); `OPTIONS_API_KEY`/`OPTIONS_ENV` no `config.py` + `.env.example`; store durável de PCR em `data/history.py` (`data/store/pcr_history/`, merge idempotente por data — linha fixture nunca sobrescreve linha live, mesma regra do histórico de COT); coleta 1×/sessão via `jobs/persist_daily.py` (passo `_persist_pcr`) ou no primeiro acesso do dia; serviço com status honestos (`live` / `delayed` / `fixture` com aviso `live_provider_no_observations.showing_labeled_fixture`) e MA-5 **nunca retroalimentada** (pontos sem janela completa ficam `null`, aviso `history_building.5d_ma_pending`); contratos atualizados (`pcr_5d_ma`/`sentiment_zone`/`latest_pcr_5d_ma` anuláveis, `provider`/`warnings` no payload); UI renderiza pontos crus + estado "history building"; `conftest.py` zera `OPTIONS_API_KEY` (hermeticidade). 12 testes novos (138 no total). Alternativas avaliadas e registradas no plano: OCC (arquivos diários públicos, parser de layout fixo), CBOE DataShop (pago), Polygon/FMP (comercial).

**Fase 7b (13/09/2026) — réplica fiel do Asset Scorecard (print + pages/):** estrutura extraída por evidência do HTML de referência (`pages/Asset Scorecard`) e replicada 1:1: linha de controles (Symbol / Date / Country), split de score com números de componente **Technical / Sentiment / ECO Score** (derivados dos fatores edgefinder-v0; sentimento usa proxy institucional + sazonalidade do mês corrente), cards **COT - Net Positioning** (Long/Short/Change %) e **COT - Latest Buys/Sells**, widget **Summary verdict** com as 6 linhas ordem-exata do print (Technicals / Institutional activity / Economic growth / Inflation / Jobs market / Crowd sentiment signal) na escala −12..+12 (marcador visual + veredito; `null` = "No data" honesto), tabelas macro com os rótulos exatos do HTML ("Manufacturing PMIS", "2 Yr Yield (21 day SMA)", "JOLTS Job Openings", "Non-Farm Payroll"…) e rodapé "Data Last Updated". Em modo live FRED as **15 linhas de referência são mantidas**: só 3 têm série FRED direta (Unemployment Rate %, Interest Rates (Fed Funds), 2 Yr Yield SMA21) — as demais permanecem na tabela com status `missing` (estrutura existe, lacuna honesta; DATA_SPEC §4). `DataStatus` ganhou `"partial"` (já era emitido por correlations/macro — contrato agora cobre o estado agregado misto). Frontend tolera payloads antigos (`summary_verdict?.rows`). Testes: 140 no total (+1 estrutura de réplica, +1 live-mode mantém 15 linhas).

**Fase 7 (10/09/2026) — inteligência de opções e Scorecard de referência:** plano `PUT_CALL_RATIO_PLAN.md` executado nas etapas 1, 2, 4 e 5 (fixture-first): fixture golden `put_call_ratio.json` (curva GOLD calibrada no print, limiares 0.65/0.39, SMA5 com janela parcial descartada — nunca média parcial), `api/options_service.py` (PCR + posicionamento líquido derivado + cobertura), rotas `/api/options/{symbol}/put-call-ratio`, `/api/options/{symbol}/positioning`, `/api/options/coverage` e `/api/assets/{symbol}/scorecard-pack` (pack do Scorecard de referência: macro groups com Actual/Forecast/Surprise — live FRED primeiro, forecast/surprise `null` em live por ausência de consenso gratuito, fixture estimates rotulados em fixture mode; score split; COT Long%/Short%/Change% + Buys/Sells; Technical Signal; Total Score −12..+12 com veredito Very Bearish…Very Bullish). Frontend: página **Put-Call Ratio (5d MA)** (zonas com gradientes vermelho/azul do print, linhas tracejadas rotuladas "High Put/Call Volume", eixo 0–1.6, seletor `Symbol:` e faixas de data) e pack de referência embutido no Asset Scorecard. 11 testes novos (126 no total). **Pendência honesta:** Etapa 3 do plano (provider live OCC/Tradier/CME) — sem fonte licenciada o status permanece `fixture` e nunca `live`; demais símbolos do catálogo sem mercado de opções mapeado retornam 404 (dado ausente nunca é inventado, DATA_SPEC §4).

**Fase 6 (em andamento, atualizada em 10/09/2026):** skip-link de acessibilidade, `aria-current` na navegação, `aria-pressed` nos grupos de botões, breakpoint mobile ≤560px (tabelas com scroll horizontal), footer de termos reforçado (fontes, não-recomendação, ausência de execução) e dark mode já existente. **Novo (10/09/2026):** endpoint de **correlações cross-asset** (`/api/assets/{symbol}/correlations`, previsto na API_SPEC §4 e antes não servido) — Pearson sobre retornos diários no intersection de datas entre as duas pernas, juntas com menos de 30 retornos alinhados ficam honestamente `missing` (com motivo no payload), zero-variância é `null` (nunca 0), proveniência por par via `data/history.daily_sample` (mesma verdade compartilhada da seasonality), status agregado `live|fixture|partial|missing`, `related_symbols` explícitos validados (404) e self-reference rejeitada (422); 7 testes novos (115 no total). **Pendências da Fase 6:** calibração visual final contra capturas autorizadas; `pages/` foi excluído do Git via `.gitignore` (mantido em disco apenas como referência de design — não é mais um risco de commit acidental, P2/G15 parcialmente endereçado). **Calibração por evidência inline (10/09/2026):** tokens re-extraídos do CSS inline das 32 capturas (ver `DESIGN_VALIDATION.md` §10) — corpo 14px, títulos de widget 24px/400, cantos retos (radius 0), par divergente azul `#3f48cc`/vermelho-suave `#ef6261` (Top Setups), impacto do calendário `#ff8989`/`#878bc1` com label textual, vermelho `#d93025`, hover `#0b57d0`; hex hard-coded do JSX tokenizados para o dark mode herdar corretamente. Diferenças intencionais documentadas (mono em números, âmbar para atenção). Composição visual por template segue aguardando captura autorizada.

Ordem recomendada original:

1. Score History e Data Updates Log — criam a base de auditabilidade.
2. Monthly Seasonality — após histórico e regra de contrato/roll.
3. COT: Latest, History, Trends, Velocity — após mapping de futuros e interpretação aprovada.
4. Real Yield History — após definir nominal + inflação/breakeven e método.
5. Market/Momentum/Volatility Heatmaps — projeções de dados já normalizados.
6. Carry Trade Scanner — após funding/yield curve e volatilidade.
7. Eco Strength/Surprise e Stock Surprise — após fontes macro/consenso.
8. Trade Ideas e Scenario Backtests — por último, com linguagem não executável, snapshots históricos e controles contra viés retrospectivo.

**Aceite por módulo:** fonte/licença, schema, fixture, endpoint, visualização, qualidade, metodologia, testes e documentação de limitações.

### Fase 6 — refinamento visual e publicação

Somente depois de captura autorizada:

- mapear componentes do relatório para componentes próprios;
- ajustar densidade, navegação e filtros;
- criar gráficos originais;
- registrar diferenças intencionais;
- revisar acessibilidade, responsividade e desempenho;
- remover/anonimizar HTML exportado e qualquer dado pessoal;
- revisar disclaimer e termos de uso.

## 3. Backlog priorizado

### P0 — bloquear conclusão

- Decisões de fonte, ativo principal (XAUUSD) e escopo.
- Schemas e envelopes executáveis.
- Correção de completude e score.
- Garantia de que fixtures são identificadas como fixtures.
- Auditoria/limpeza de dados pessoais nas capturas.

### P1 — MVP utilizável

- API completa para núcleo de análise.
- Overview/Scanner/Asset analysis com filtros, URL state e timeframe.
- Macro/calendar sem hard-code de UI.
- Watchlist local.
- Data health e estados de falha.
- Primeiro provider de preço.

### P2 — cobertura EdgeFinder-like

- Macro series/heatmaps.
- Score History e Updates Log.
- Seasonality.
- COT.
- Correlations e heatmaps de momentum/volatilidade.

### P3 — risco e escala

- Carry e surprise avançados.
- Options/news/social/valuation.
- Backtests e Trade Ideas.
- Persistência multiusuário, autenticação, workers hosted e failover.

## 4. Critérios de pronto do produto

### Funcional

- App inicia com fixtures sem credenciais externas.
- Qualquer ativo suportado abre uma análise coerente com seu tipo.
- Busca, filtros, ordenação, timeframe, watchlist e deep links funcionam.
- Macro/eventos vêm do contrato da API.
- Módulos indisponíveis explicam o motivo e não inventam score.

### Dados

- Todo valor tem origem, timestamps, unidade/timezone e qualidade.
- Mappings CFD/futuro/spot são explícitos.
- Dados macro preservam revisão/vintage quando usados historicamente.
- Cache, stale, erro e rate limit são observáveis.
- Licença permite o uso pretendido.

### Score

- Modelo e pesos são versionados.
- Exclusions, completude e escala aparecem na UI.
- Testes golden e de missing/stale/conflict existem.
- Nenhum resultado é descrito como previsão ou recomendação garantida.

### Segurança e escopo

- Somente API read-only.
- Nenhuma importação do runtime/rotas de execução MT5.
- Nenhuma chave no repositório ou logs.
- Capturas de referência não são entregues como assets de produção sem autorização.

## 5. Verificações antes de cada marco

- `npm run build`.
- `pytest` e testes de contrato.
- Validação de schemas e fixtures.
- Teste de todas as rotas GET e de 404/partial/stale/error.
- Acessibilidade por teclado e texto equivalente de gráficos.
- Verificação de responsividade em desktop/tablet/mobile.
- Revisão de logs e segredos.
- Atualização de `PAGES_AUDIT.md`, `DECISIONS.md` e changelog do modelo quando houver nova evidência.
