# Auditoria individual da pasta `pages`

> **Documento histórico (07/09/2026).** Refere-se aos 32 snapshots de setembro,
> removidos da árvore. O estado atual de implementação e paridade está em
> [`PARITY_REGISTER.md`](PARITY_REGISTER.md).

**Data da auditoria:** 07/09/2026 (data indicada pelos nomes dos arquivos)  
**Escopo:** 32 capturas HTML exportadas de um relatório Google Looker Studio/Data Studio chamado `EdgeFinder Free Week: 8/31/2026-9/7/2026`.  
**Objetivo:** transformar as capturas em requisitos verificáveis sem tratar o nome da página como prova de fórmula, componente ou fonte.

## 1. Conclusão executiva

A pasta contém **32 snapshots do relatório**, não páginas React prontas para reutilização. Os arquivos são HTML de runtime do Looker Studio, com CSS/JS do Google, SVGs embutidos e conteúdo dinâmico. A leitura local confirma a casca do relatório, a navegação lateral e o título em pelo menos uma captura (`Asset Scorecard`), mas **não confirma de forma confiável os gráficos, valores, filtros, conectores, pesos ou fórmulas exibidos em cada tela**.

O projeto atual possui uma fundação independente e segura para desenvolvimento — Vite, FastAPI, catálogo de 39 ativos, fixtures determinísticas e rotas GET —, porém a implementação funcional ainda cobre apenas uma fração pequena do inventário:

- **Implementado parcialmente:** Overview, Scanner, Asset analysis, Macro, Methodology e Data health.
- **Implementado apenas como contrato/documentação:** famílias COT, sentimento, seasonality, histórico, heatmaps, backtests, carry e atualizações.
- **Não implementado:** fontes live, armazenamento histórico, jobs de atualização, schemas Pydantic, watchlists persistentes e a maior parte das rotas previstas em `API_SPEC.md`.

A recomendação é fechar primeiro um **MVP funcional próprio**, com dados rastreáveis e linguagem de pesquisa, e somente depois calibrar a aparência com evidência autorizada. Não é seguro tentar reproduzir o painel a partir destas capturas ou inferir a fórmula proprietária.

## 2. Como as capturas foram avaliadas

### Evidência disponível

- Os nomes dos 32 arquivos funcionam como evidência de que esses estados/páginas foram exportados.
- A estrutura HTML é majoritariamente uma aplicação renderizada pelo Google; arquivos muito grandes contêm SVGs, estilos e componentes do próprio Looker Studio.
- A navegação lateral observada na captura de `Asset Scorecard` expõe, entre outros, `Asset Scorecard`, `Forex Scorecard`, `Top Setups`, `Top Setups (Compact)`, `Top Setups (Macro Only)`, `EdgeFinder Score History`, `Trade Ideas`, `COT Data`, e itens de macro/economia.
- A captura traz identificadores de página do Looker e o filtro `USOIL` no contexto do relatório original, mas não há um inventário confiável de valores de widgets.

### Limitações e classificação

- **Confirmado:** nome no arquivo ou elemento de navegação claramente encontrado no HTML.
- **Inferido:** finalidade de produto deduzida do nome da página e de descrições públicas; útil para backlog, não para implementar fórmula.
- **Desconhecido:** valor, unidade, seleção padrão, filtro, fonte, janela histórica, timezone, atualização, regra de score e interação entre componentes.

Os requisitos abaixo usam `Inferido` deliberadamente. Cada item só pode virar requisito de paridade após screenshot/PDF autorizado ou inspeção interativa autorizada.

## 3. Inventário página a página

| # | Captura | Finalidade funcional provável | Dados e componentes a modelar | Situação no projeto / risco |
|---:|---|---|---|---|
| 1 | `Asset Scorecard` | Análise profunda de um ativo selecionado; é a página de referência explícita do relatório. | Cotação, retorno, score composto, fatores técnicos/macro/sentimento/posicionamento/seasonality, qualidade e contexto relacionado. | Há uma análise parcial para todos os ativos, mas baseada em fixture. Falta confirmar layout, pesos, contrato do USOIL e filtros. |
| 2 | `Forex Scorecard` | Scorecard específico para pares de moedas. | Par, moeda base/cotada, diferencial de juros, DXY, momentum, volatilidade, macro por país e posicionamento. | Não existe tela/rota própria. Risco de misturar direção do par com direção de cada moeda. |
| 3 | `Top Setups` | Ranking dos ativos com melhor contexto/bias. | Universo, ranking, score, sub-scores, retorno, timeframe, filtros e atualização. | O Scanner cobre ranking genérico, mas não “setup”, limiar, janela ou semântica da referência. Não criar recomendação operacional. |
| 4 | `Top Setups (Compact)` | Versão densa do ranking para leitura rápida. | Mesmo conjunto mínimo do ranking, com menor densidade visual e possível seleção de colunas. | Não implementado. Deve ser uma projeção do mesmo endpoint, não uma segunda regra de score. |
| 5 | `Top Setups (Macro Only)` | Ranking filtrado por evidência macro. | Score macro, países/ativos relacionados, eventos, taxas, crescimento e surpresa. | Não implementado. Depende de macro asset-specific e de uma definição de “macro only”. |
| 6 | `EdgeFinder Score History` | Evolução histórica do score de um ativo ou universo. | Snapshot por data, modelo, fatores, completude, score e alterações de metodologia. | Não há armazenamento nem endpoint de histórico. Alto risco de look-ahead bias e impossibilidade de reproduzir scores antigos. |
| 7 | `Trade Ideas` | Apresentação de hipóteses/ideias derivadas do contexto. | Ativo, tese, evidências favoráveis/contrárias, horizonte, invalidação e timestamp. | Fora do MVP como “trade”. Só deve entrar como pesquisa não executável, sem ordem, alvo ou promessa. Requer revisão de linguagem/compliance. |
| 8 | `Latest COT Report` | Último relatório de posicionamento institucional. | Contrato CFTC, categoria de participante, long/short/net, open interest, data do relatório e atraso. | Não implementado. COT é semanal e de futuros; não pode ser ligado diretamente a um CFD USOIL sem mapeamento explícito. |
| 9 | `COT Data History` | Série histórica de posicionamento. | Relatórios semanais, revisões, contrato, participante, net position e percentis. | Não implementado. Requer ingestão, normalização de contratos e política de retenção/licença. |
| 10 | `COT Trends` | Tendência da posição institucional. | Variação semanal/média, direção, extremos e comparação com preço. | Não implementado. Regra trend-following versus contrarian é desconhecida. |
| 11 | `COT Velocity` | Velocidade de mudança do posicionamento. | Delta/derivada da posição e open interest, janela, unidade e normalização. | Não implementado. É uma métrica derivada sem fórmula confirmada; requer teste de estabilidade. |
| 12 | `Eco Strength Index` | Força econômica relativa entre países/regiões. | País, indicadores agregados, normalização, frequência, revisão e score relativo. | Não implementado. Fonte e composição desconhecidas; não assumir que “strength” é GDP ou PMI. |
| 13 | `Eco Surprise Index` | Surpresa econômica em relação a consenso. | Actual, forecast, previous, desvio padronizado, evento, país, revisão e data de publicação. | Calendário fixture existe, mas sem ingestão de consenso/actual e sem revisão histórica. Fonte de consenso é desconhecida. |
| 14 | `Stock Surprise Meter` | Surpresa fundamental/earnings de ações. | Empresa, estimativa, resultado, surpresa percentual, período fiscal, revisão e fonte. | Não implementado. “Surprise” pode significar earnings, preço ou macro; não implementar sem definição. |
| 15 | `Carry Trade Scanner` | Comparação de retorno de carry entre moedas. | Diferencial de juros, funding/target currency, spot, volatilidade, retorno realizado e risco de unwind. | Não implementado. Exige yield curves, calendário de decisões e convenção de financiamento; não usar apenas US10Y/DXY. |
| 16 | `AU Economic Heatmap` | Heatmap macro da Austrália. | Indicadores AU, actual/forecast/previous, surpresa, impacto, período, revisão e moeda AUD. | Não implementado. Precisa de fonte macro e calendário com cobertura AU. |
| 17 | `CN Economic Heatmap` | Heatmap macro da China. | Indicadores CN, CNY, crescimento, comércio, atividade, surpresa e revisão. | Não implementado. Cobertura, tradução, timezone e disponibilidade histórica são desconhecidos. |
| 18 | `EU Economic Heatmap` | Heatmap macro da zona do euro. | Indicadores agregados, EUR, ECB, crescimento/inflação/atividade, actual/forecast/previous. | Não implementado. Definir se “EU” é zona do euro, União Europeia ou países individuais. |
| 19 | `JP Economic Heatmap` | Heatmap macro do Japão. | Indicadores JP, JPY, BoJ, inflação, atividade e surpresa. | Não implementado. Precisa normalizar calendário JST/UTC e revisões. |
| 20 | `UK Economic Heatmap` | Heatmap macro do Reino Unido. | Indicadores UK, GBP, BoE, inflação, atividade e surpresa. | Não implementado. Fonte, licença e séries elegíveis são desconhecidas. |
| 21 | `US Economic Heatmap` | Heatmap macro dos Estados Unidos. | Indicadores US, USD, Fed, inflação, emprego, crescimento, actual/forecast/previous e impacto. | Macro atual é apenas fixture de três observações; não há heatmap, consenso, revisões nem endpoint de séries. |
| 22 | `GDP Growth` | Histórico de crescimento do PIB. | País, valor, unidade, frequência, período de referência, release, revisão e fonte. | Não implementado. GDP é publicado com defasagem e revisões; o score precisa usar vintage/as-of, não apenas o último valor. |
| 23 | `GDP Growth Forecast` | Projeções futuras de PIB. | País, horizonte, cenário, consenso, instituição, data da previsão e revisão. | Não implementado. Fonte de forecast e direitos de redistribuição desconhecidos; não confundir com valor observado. |
| 24 | `Services PMI` | Atividade do setor de serviços. | País, PMI, limiar 50, período, release, consenso, composição e fonte. | Não implementado. Cobertura e licença de PMI não definidas; valor de fixture não deve ser exibido como live. |
| 25 | `Monthly Seasonality` | Tendência histórica por mês/calendário. | Retorno médio/mediano, frequência positiva, amostra, lookback, instrumento, contrato e período atual. | Não implementado. Requer histórico contínuo, regra de rolagem e proteção contra survivorship/look-ahead bias. |
| 26 | `Market Heatmap` | Visão matricial de desempenho de vários ativos. | Universo, retorno por janela, escala de cor, timestamp, sessão e classe comparável. | Não implementado. Scanner é tabela, não heatmap. Definir se retornos são comparáveis entre spot, CFD, ações, ETFs e cripto. |
| 27 | `Momentum Heatmap` | Matriz de momentum por ativo e/ou timeframe. | ROC/RSI/trend, janelas, normalização, direção e cobertura. | Não implementado. Depende de dados históricos multi-timeframe e de fórmula não confirmada. |
| 28 | `Volatility Heatmap` | Matriz de volatilidade/regime. | ATR, realized vol, percentile, implied vol/VIX quando disponível, janela e status. | Não implementado. Volatilidade não deve virar viés direcional sem regra documentada. |
| 29 | `Economic Calendar` | Agenda de eventos econômicos. | ID estável, evento, país/moeda, impacto, scheduled, actual, forecast, previous, revisão, timezone e status. | API tem quatro eventos fixture e filtros limitados; falta fonte, IDs estáveis, janela de datas, paginação e atualizações. |
| 30 | `Real Yield History` | Histórico de juros reais. | Nominal yield, inflação/breakeven, yield real, vencimento, método, frequência, revisão e fonte. | Não implementado. FRED US10Y nominal não é suficiente; definir cálculo e série de inflação/breakeven. |
| 31 | `Scenario Backtests` | Teste histórico de cenários/filtros. | Regra, período, universo, entrada, saída, custos, slippage, dados disponíveis no momento, métricas e versão. | Não implementado. Alto risco de viés retrospectivo. Só iniciar após score histórico versionado e política explícita de backtest. |
| 32 | `Data Updates Log` | Auditoria das atualizações de dados. | Provedor, capability, job, início/fim, registros, sucesso/erro, atraso, retry e request ID. | Data health estático existe; falta log persistido, jobs, retries, observabilidade e endpoint paginado. |

## 4. Mapa contra o código atual

### Frontend existente

`src/main.jsx` implementa uma aplicação de página única com estado local e seis vistas lógicas:

- `overview`: tabela dos cinco primeiros resultados, seleção de ativo e eventos hard-coded;
- `scanner`: busca, filtro por classe e tabela dos 39 ativos;
- `analysis`: quote, retornos, gráfico de linha, contribuições e módulos;
- `macro`: três cards e quatro eventos hard-coded;
- `methodology`: tabela de fatores e política de missing data;
- `health`: tabela retornada pela API, acessível pelo ícone do topo, mas não pela navegação principal.

Havia um problema de produto importante: o frontend informava `Coverage 100%` para o score, enquanto posicionamento/sentimento e seasonality eram excluídos. A Fase 1 corrige a completude canônica para refletir o peso coberto do modelo (`0.90` no fixture atual); a UI ainda deve consumir esse campo, em vez de hard-code.

Também há divergências funcionais:

1. Macro e eventos são duplicados no frontend, em vez de consumirem `/api/macro/overview` e `/api/calendar`.
2. O botão `☆ Add to watchlist` não tem ação.
3. Clicar em uma linha do Scanner seleciona o ativo, mas não abre automaticamente a análise.
4. A navegação não altera URL, não suporta deep link, refresh de rota ou histórico do navegador.
5. O seletor de timeframe visível na especificação ainda não existe na UI.
6. O modo offline bloqueia a UI inteira, apesar de a documentação prometer modo fixture/offline; falta um repositório local de fixtures no frontend ou uma mensagem de estado parcial mais útil.
7. O texto de data/hora da análise é hard-coded (`07 Sep · 14:30 UTC`) e não vem do envelope da resposta.
8. O gráfico aceita `timeframe` na API, mas o gerador sempre avança em dias e não valida a unidade pedida.
9. A tabela mostra `fixture` de forma genérica, mas não expõe `retrieved_at`, `freshness_seconds`, timezone, unidade ou `quality_flags` por campo.

### API existente

As únicas rotas implementadas em `api/main.py` são:

- `GET /health`;
- `GET /api/data-health`;
- `GET /api/instruments`;
- `GET /api/scanner`;
- `GET /api/assets/{symbol}/overview`;
- `GET /api/assets/{symbol}/chart`;
- `GET /api/assets/{symbol}/factors`;
- `GET /api/calendar`;
- `GET /api/macro/overview`;
- `GET /api/methodology`.

Faltam, apesar de já constarem no contrato documental: séries macro, overview/módulos de asset para macro/sentiment/seasonality/correlations, histórico de score, backtests, log de atualizações, watchlists e paginação/cursor completos.

### Inconsistências de domínio que devem ser resolvidas

- `SCORING_METHODOLOGY.md` diz que volatilidade é direction-neutral, mas `api/catalog.py` agrega o valor normalizado de `volatility_regime` diretamente ao score.
- O código exclui `positioning_sentiment` e `seasonality`, mas o endpoint de metodologia lista apenas `positioning_sentiment`; os pesos documentados e os pesos efetivamente usados não estão alinhados.
- A implementação anterior calculava `completeness` sobre `0.9`, fazendo os quatro fatores ativos parecerem 100% completos. A implementação da Fase 1 usa o denominador do modelo (`1.0`), resultando em `0.90` enquanto positioning/sentiment permanece excluído; seasonality não é um fator ativo do `edgefinder-v0` e deve ser tratado como módulo indisponível, não como fator implicitamente coberto.
- A especificação exige `observed_at`, `retrieved_at`, `freshness_seconds`, timezone, status e quality flags; as respostas atuais fornecem apenas parte disso.
- `US10Y`, `US02Y` e `DXY` estão no mesmo catálogo de “assets”, mas não têm o mesmo tipo de observação, unidade, sessão ou regra de retorno de um CFD, ação ou cripto.
- O catálogo é explicitamente provider-neutral, porém `provider_symbol` é preenchido com o símbolo canônico e não representa um mapping real.

## 5. Gargalos de dados identificados

### P0 — impedem uma conclusão funcional confiável

1. **Fonte de preço não escolhida:** não há provedor aprovado para quote/OHLCV, cobertura histórica, latência, direitos de armazenamento ou redistribuição.
2. **Identidade do USOIL:** falta decidir CFD, spot, front-month ou continuous future, rollover, timezone, sessão e volume real/tick.
3. **Fórmula de score desconhecida:** as capturas não revelam pesos/normalização. O `edgefinder-v0` deve permanecer explicitamente original.
4. **Calendário e macro sem fonte produtiva:** os dados atuais são fixtures; actual/forecast/previous, consenso e revisões não têm origem operacional.
5. **Sem histórico persistido:** impossibilita seasonality, score history, real yield history e backtests sem reconstrução posterior.
6. **Licenciamento:** COT, PMI, consenso, sentiment, options, news e dados de mercado exigem decisões de display, cache, histórico, export e atribuição.

### P1 — impedem cobertura das páginas de enriquecimento

7. **Mapping cross-asset:** símbolos de broker, bolsa, ETF, futuro e índice não têm IDs comuns nem regras de comparabilidade.
8. **Vintage/revisões macro:** GDP, PMI e surprise exigem conservar o que era conhecido em cada data para evitar look-ahead.
9. **Frequências incompatíveis:** quote/intraday, daily macro, semanal COT e mensal/quarterly GDP não podem compartilhar um timestamp simplificado.
10. **Definição de surprise:** falta uma fonte de consenso e uma política para revisões, desvios, unidades e releases cancelados.
11. **Qualidade operacional:** não existem jobs, cache last-good, backoff, limites por provedor, retry_at ou log persistente.
12. **Amostra seasonality:** não há histórico contínuo nem convenção de contrato/roll para construir uma amostra auditável.

### P2 — riscos de produto e operação

13. **Sem teste visual autorizado:** não é possível medir paridade ou confirmar que o inventário semântico corresponde ao conteúdo das telas.
14. **Cópias HTML carregam dependências e dados de terceiros:** os snapshots incluem runtime Google, SVG/base64 e identificadores de sessão/conta visíveis. Não devem virar assets de produção.
15. **Possível dado pessoal no snapshot:** foi observado um identificador de conta Google em HTML. Os arquivos devem ser tratados como material sensível, removidos/anonimizados antes de distribuição e avaliados para histórico Git.
16. **Data futura/estática:** a data de 2026 e o título de “Free Week” são contexto da captura, não relógio de produção. Não exibir como “live”.

## 6. Fontes conhecidas, desconhecidas e decisão necessária

| Família | Fonte hoje | Fonte produtiva | Decisão necessária |
|---|---|---|---|
| Catálogo | `api/catalog.py` | Registro canônico + adapters | Definir se 39 ativos são MVP ou reduzir ao universo focado. |
| Quote/OHLCV | Fixture determinística | Um provedor aprovado ou adapter MT5 somente leitura | Contrato, cobertura, custo, direitos, timezone e símbolo. |
| US10Y | Texto “FRED fixture” | FRED se chave e termos permitirem | Séries, cache, revisão e atribuição. |
| DXY | “Market fixture” | Provedor aprovado | DXY spot/futuro/CFD e mapping. |
| Calendar | Quatro eventos fixture | Provedor licenciado; fallback somente compatível | IDs, consenso, impacto, timezone e licença. |
| COT | Nenhuma | CFTC + mapping de futuros | Contrato, participantes, atraso e interpretação. |
| PMI/GDP/surprise | Nenhuma produtiva | Fonte macro com consenso e vintages | Direitos de histórico, revisão e forecast. |
| Retail sentiment | Nenhuma | Provedor licenciado | Amostra, metodologia, atraso e redistribuição. |
| Options/IV/news | Nenhuma | Provedor licenciado opcional | Adiar do MVP até fonte e orçamento aprovados. |
| Seasonality | Nenhuma | Calculada a partir de histórico permitido | Regra de retorno, roll, lookback e sample size. |
| Backtests | Nenhuma | Snapshots históricos próprios/auditados | Proibir até eliminar look-ahead e documentar custos. |

## 7. Critério de aceite da auditoria

A auditoria de `pages` estará convertida em requisito verificável quando, para cada página que entrar no escopo, existir:

- screenshot/PDF ou inspeção autorizada associada;
- lista de controles, filtros e estados;
- matriz de campos com unidade, timezone, frequência e timestamp;
- fonte e licença aprovadas;
- endpoint/schema/fixture;
- regra de missing, stale, delayed e error;
- cálculo versionado, quando houver derivação;
- teste de contrato e teste de UI;
- decisão documentada sobre diferenças intencionais.

Até lá, qualquer implementação desses nomes deve ser marcada como **inspirada/inferida**, nunca como réplica confirmada.
