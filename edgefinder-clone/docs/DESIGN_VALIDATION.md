# Validação de design e padrão funcional das páginas de referência

**Status:** validado como direção de design e contrato de interação; paridade pixel-a-pixel pendente de screenshots/PDF legíveis ou inspeção autorizada.  
**Fonte:** 32 snapshots HTML em `pages/`, especialmente a estrutura de navegação observável em `Asset Scorecard`, além da auditoria em [`PAGES_AUDIT.md`](PAGES_AUDIT.md).

## 1. O que foi validado e o que não foi

### Validado com confiança suficiente

- O produto de referência é um dashboard analítico em Looker Studio/Data Studio.
- Existe uma casca de relatório com header superior, navegação lateral e área de conteúdo rolável.
- A navegação é hierárquica: páginas diretas (`Asset Scorecard`, `Forex Scorecard`) e grupos expansíveis (`Top Setups`, `COT Data`, `Crowd Sentiment`, `Macro Scanners` etc.).
- O relatório tem ações de alto nível no header, incluindo reset de filtros, compartilhar e menu de ações.
- O padrão é denso, utilitário e orientado a exploração de tabelas/visualizações, não uma landing page.
- As 32 capturas representam uma família coerente de análises: scorecards, rankings, históricos, heatmaps, macro, COT, sentiment e cenários.

### Não validado pelas capturas HTML locais

- Dimensões e posição exatas de cada visual.
- Tipo exato de gráfico de cada página, séries, eixos, escala, legenda, tooltip ou interação de cross-filter.
- Cabeçalhos, colunas, ordenação e paginação exatos das tabelas.
- Valores, unidades, thresholds, cores semânticas e regras de cálculo.
- Filtros visíveis, valores default, dependências entre filtros e comportamento de reset.
- Se gráficos são SVG, canvas, tabela renderizada ou visual proprietário do Looker.
- Fonte dos dados, atraso, timezone, lookback e licença.

**Conclusão:** já é possível validar a linguagem visual e a arquitetura de interação. Ainda não é correto declarar “clone visual” ou codificar uma réplica de gráfico/tabela específico sem uma evidência visual autorizada.

## 2. Padrão visual aprovado para o clone

### Direção

Usar um dashboard de pesquisa com alta densidade informacional, contraste escuro, grid rígido, bordas discretas, tipografia compacta e cor semântica reservada para direção/status. A interface deve parecer uma ferramenta de análise, não um produto promocional.

### Shell

- Header superior persistente para contexto global e ações.
- Sidebar persistente no desktop, com grupos colapsáveis e item ativo claramente marcado.
- Conteúdo com largura controlada, rolagem vertical e alinhamento consistente entre visuais.
- Estado global sempre visível: ativo selecionado, período, fonte/freshness e modo read-only.
- Ações de alto nível: reset filters, share/copy state e more actions. No clone, `share` deve copiar uma URL de pesquisa; não compartilhar credenciais ou dados não licenciados.
- No mobile, sidebar vira navegação recolhível; não transformar toda a navegação em uma sequência de cards.

### Tipografia e tokens

- Sans-serif legível para texto; números e metadados podem usar fonte monoespaçada.
- Títulos claros e compactos; labels secundários pequenos, mas nunca abaixo do limite de legibilidade.
- Paleta semântica: neutro para indisponível/misto, verde para positivo, vermelho para negativo, âmbar para atenção/impacto médio.
- Cor nunca é a única indicação: adicionar sinal, label ou ícone textual.
- Bordas de 1px e superfícies planas; evitar sombras decorativas, gradientes e excesso de arredondamento.
- Não copiar SVGs, ícones, fontes ou assets embutidos dos snapshots.

## 3. Contrato de informação comum às páginas

Toda página funcional deve apresentar, na mesma ordem de prioridade:

1. **Contexto:** título, descrição curta, ativo/região e período.
2. **Controles:** filtros relevantes, data/as-of, timeframe, reset e estado dos filtros.
3. **Resultado principal:** score, ranking, série ou heatmap.
4. **Evidência:** valores brutos, comparação, unidade, timestamp e fonte.
5. **Qualidade:** live/delayed/stale/missing/error/disabled e completude.
6. **Explicação:** metodologia, definição, limitações e mapping do instrumento.

Cada visual precisa declarar `source`, `observed_at`, `retrieved_at`, `timezone`, unidade, frequência e estado de qualidade. Não esconder essa informação apenas em hover.

## 4. Padrões de gráficos

### 4.1 Série histórica / linha

Aplicação: score history, COT history/trends/velocity, GDP, PMI, real yield, seasonality e histórico de preço.

**Requisitos de design:**

- Área de plotagem sem ruído e eixos com unidade explícita.
- Zero/limiar importante marcado quando a métrica possuir referência (`0`, `50` no PMI, threshold do score).
- Legenda curta e estável; não depender apenas de cor.
- Tooltip com timestamp, valor, unidade, fonte e qualidade.
- Seleção de intervalo e controle de granularidade quando houver histórico suficiente.
- Resumo textual acessível: tendência, último valor, mínimo/máximo no intervalo e amostra.
- Diferenciar observado, forecast e revisão por traço/label, não apenas por cor.

### 4.2 Candlestick/OHLCV

Aplicação: Asset Scorecard/Asset analysis e possíveis heatmaps técnicos.

**Requisitos:**

- Mostrar `open`, `high`, `low`, `close`, timeframe, timezone e tipo de volume.
- Overlays selecionáveis (EMA 20/50/200, níveis) com legenda e configuração explícita.
- Crosshair/tooltip e zoom/pan apenas se não prejudicarem performance.
- Timeframe deve alterar a consulta e a unidade temporal real; não apenas trocar o texto do título.
- Quando volume for tick volume, informar isso.
- Em mobile, preservar leitura do preço e fornecer tabela/resumo textual.

### 4.3 Barras divergentes / contribuições

Aplicação: scorecard e explicação de fatores.

- Eixo central em zero.
- Barras à direita/esquerda para contribuição positiva/negativa.
- Mostrar valor normalizado, peso, contribuição e status da fonte.
- Fatores excluídos aparecem em uma seção própria com motivo; não como barra zero.
- Dispersão/conflito entre grupos deve ser visível.

### 4.4 Heatmap

Aplicação: Market, Momentum, Volatility e heatmaps econômicos AU/CN/EU/JP/UK/US.

- Linhas e colunas devem ter rótulos persistentes, legíveis e ordenação estável.
- Escala, unidade e janela temporal devem estar no header/legend.
- Usar escala divergente apenas quando há ponto central significativo; para volatilidade, escala sequencial pode ser mais correta.
- Célula precisa ter tooltip/foco com valor bruto, normalizado, período, fonte e qualidade.
- Mostrar `—`/hatch/texto para missing, sem converter ausência em neutro.
- Permitir selecionar a célula e abrir detalhe; manter o estado de filtro.
- Evitar heatmap como decoração: ele precisa responder a uma comparação real.

### 4.5 Gauge/score/medidor

Aplicação: scorecard e Top Setups, caso confirmado na captura autorizada.

- O score deve sempre vir acompanhado de escala, direção, completude e modelo.
- Não exibir um número grande como sinal autônomo.
- Se threshold `+5` for usado, rotulá-lo como regra verificada ou como regra do modelo próprio; nunca como paridade presumida.
- Estado `insufficient_data` não pode virar ponteiro no centro.

## 5. Padrões de tabelas

### Ranking / Top Setups / Scanner

Colunas mínimas do clone próprio:

- ativo/símbolo e nome;
- classe e tipo de instrumento;
- último/preço e período;
- score/direção;
- subfatores ou resumo;
- completude e qualidade;
- observed/source.

Comportamento:

- header sticky em listas longas;
- ordenação explícita com seta e label acessível;
- filtro/search separado da tabela;
- seleção de linha por teclado e mouse;
- linha abre detalhe, sem ação de execução;
- `—` com motivo em foco/expansão;
- preservar ordem enquanto usuário lê; atualizar somente por refresh explícito ou política indicada;
- no mobile, scroll horizontal ou modo de linha empilhada, nunca cortar silenciosamente score/freshness.

### Histórico/COT/macro

- Colunas devem preservar período de referência separado de data de publicação.
- Actual, forecast, previous, revision e surprise precisam ser distintos.
- COT precisa exibir contrato, participante, report date e mapping do ativo.
- Tabelas de atualização precisam mostrar job, provider, início/fim, records, status, erro e retry.

### Densidade

Reproduzir a densidade analítica do relatório, mas com progressive disclosure para explicações longas. Não fazer um card isolado para cada número quando uma tabela ou matriz comunica melhor.

## 6. Padrões de filtros e interação

- Filtros globais: ativo, região/classe, período e timeframe.
- Filtros locais: participante COT, métrica macro, impacto, janela de correlação, cenário.
- Mostrar chips/summary do estado ativo.
- `Reset` restaura valores iniciais e informa o que foi limpo.
- URL deve ser serializável para reproduzir uma análise: page, symbol, region, timeframe, date range, sort e filters.
- Filtros que cruzam visuais devem atualizar todos os visuais dependentes de maneira consistente.
- Se um filtro não puder ser aplicado por falta de fonte, desabilitar com explicação em vez de fingir resultado.
- Ativo selecionado deve permanecer sincronizado ao navegar entre scorecard, macro, heatmap e histórico.

## 7. Matriz de páginas por template

| Template | Páginas | Elementos obrigatórios |
|---|---|---|
| Scorecard | Asset Scorecard, Forex Scorecard | Header de ativo, score, fatores, OHLCV, retornos, macro, qualidade |
| Ranking | Top Setups, Compact, Macro Only, Carry Trade Scanner | Controles, tabela rankeável, score/subscore, completude, atualização |
| Histórico | EdgeFinder Score History, COT Data History, Real Yield History, GDP Growth | Série/tabela, período, unidade, as-of, revisão/vintage, fonte |
| Positioning | Latest COT Report, COT Trends, COT Velocity | Contrato, participante, report date, net/long/short, atraso, método |
| Sentiment/surprise | Crowd Sentiment, Eco Surprise Index, Stock Surprise Meter | Amostra/consenso, actual/forecast, método, timestamp, limitações |
| Macro heatmap | AU/CN/EU/JP/UK/US Economic Heatmap | Região, indicador, período, escala, actual/forecast/previous, revisão |
| Activity macro | Eco Strength Index, GDP Growth Forecast, Services PMI | Série/forecast, frequência, release, unidade, metodologia |
| Market matrix | Market, Momentum, Volatility Heatmap | Matriz, legend, janela, normalização, comparação entre ativos |
| Calendar/log | Economic Calendar, Data Updates Log | Tabela temporal, filtros, status, fonte, retry/erro |
| Scenario | Scenario Backtests, Trade Ideas | Somente depois de snapshots históricos, regras, custos, disclaimer |

## 8. Gaps do clone atual contra este padrão

### P0 antes de contratos/MVP

1. Trocar o modelo “SPA com vistas genéricas” por uma arquitetura de templates de dashboard; não é necessário criar 32 componentes distintos.
2. Definir o estado visual dos dados e o envelope que alimentará gráficos/tabelas.
3. Corrigir o score e a cobertura exibida: o código atual exclui módulos, mas pode aparentar cobertura total.
4. Definir tabela/ranking e gráfico de scorecard como componentes-base.
5. Preservar contexto global (página, ativo, período e filtros).

### P1 no MVP visual

1. Header/sidebar hierárquicos com grupos da referência.
2. Tabela de ranking com sort, filtros, sticky header e seleção acessível.
3. Asset chart com OHLCV, timeframe, overlay toggle, tooltip e resumo textual.
4. Factor contribution chart centrado em zero, com exclusões explícitas.
5. Data-health/source line em cada visual.
6. Macro/calendar consumidos da API, sem arrays hard-coded.

### P2 após dados

1. Heatmap component com escala e estado missing.
2. Historical line/table component com vintage/revisão.
3. COT/seasonality/carry templates.
4. Update log e backtest templates.

## 9. Critérios para declarar o design validado

Antes de iniciar os contratos/MVP, o time deve aceitar este baseline visual. Antes de declarar paridade com a referência, ainda são necessários:

- screenshot/PDF autorizado por template e estado default;
- inventário de gráficos e tabelas com bounding box/ordem;
- lista de filtros e dependências;
- amostra de tooltip/legend/eixos;
- evidência do comportamento de cross-filter e reset;
- decisão de fonte/licença para cada campo;
- comparação visual do clone com dados próprios, sem copiar assets protegidos.

**Decisão atual:** implementar a estrutura visual e os componentes-base descritos neste documento; não implementar fórmulas, valores ou componentes específicos não confirmados apenas para “parecer igual”.

## 10. Calibração visual por evidência inline (10/09/2026)

Os snapshots, embora minificados, carregam CSS inline e atributos SVG que podem ser extraídos programaticamente. Foi feita uma extração de frequências (`grep`/`sort`/`uniq -c`) sobre os arquivos de `pages/` — **sem copiar nenhum asset, SVG, fonte ou conteúdo** — para calibrar os tokens do clone com evidência mensurável em vez de impressão visual.

### 10.1 Evidência extraída

**Tipografia (Asset Scorecard, 2.6MB inline CSS):**

- `font-family: Roboto` — 300 ocorrências (confirmado como a única família do relatório; fallbacks `helvetica,arial,sans-serif`).
- Tamanhos: `24px` (164×, títulos de widget Looker), `14px` (64×, corpo), `20px`, `12px`, `13px`, `16px`, `28px`.
- Pesos: `400` dominante (97×), `500` (12×), `700` (6×) — títulos em peso normal, ênfase pontual.

**Raios de borda (mesma captura):** `border-radius: 0px` — 105 ocorrências contra 2–3 ocorrências de `2px/4px/8px`. O relatório é visualmente **de cantos retos**; raios aparecem só em controles redondos (botões/avatars).

**Cores estruturais (consistindo em todas as capturas amostradas — Asset Scorecard, US Economic Heatmap, Top Setups, Economic Calendar):**

| Papel | Valor extraído | Frequência |
|---|---|---|
| Texto principal | `#202124` | 22+ |
| Acento / links / botões | `#1a73e8` | 39+ (23–39 por captura) |
| Acento hover | `#0b57d0` | 14+ |
| Acento escuro (texto sobre `--blue-soft`) | `#174ea6` | 21+ |
| Texto secundário | `#5f6368` | 13+ |
| Texto terciário/tick | `#80868b` / `#444746` | 14+/10+ |
| Superfície página | `#f8f9fa` | 13–14+ |
| Superfície alternada / linha | `#f1f3f4`, `#eee` | 5+/7+ |
| Divisor forte | `#d8d8d8` | 16+ |
| Vermelho semântico | `#d93025` | 19+ |

**Cores semânticas de dados (descoberta relevante):**

- **Top Setups** (barras divergentes): `rgb(63,72,204)` = `#3f48cc` (positivo, 257×) vs `rgb(239,98,97)` = `#ef6261` (negativo, 251×); neutro `rgb(75,73,82)` = `#4b4952`. **O par divergente da referência é azul/vermelho-suave, não verde/vermelho.**
- **Economic Calendar** (células de impacto): `#ff8989` (alto, 24×) e `#878bc1` (médio, 24×).
- **US Economic Heatmap**: rampa dominada por `#1a73e8`/`rgb(41,98,255)` sobre `#f8f9fa`/`#d8d8d8` — leitura sequencial azul, coerente com §4.4.
- Amarelo/âmbar aparece apenas como detalhe (`#ffb300` em 3 SVGs por captura — provavelmente ícone de aviso), não como escala de dados.

### 10.2 Mudanças aplicadas ao clone (`src/styles.css`, `src/main.jsx`)

1. **Corpo 13px → 14px** (evidência de 64× `font-size:14px`), line-height 1.5; nav-items também 14px.
2. **`.section-title h2` 16px/500 → 24px/400** — alinhado ao padrão de título de widget do Looker (164× `24px`).
3. **Cartões e `asset-header` de `border-radius:8px` → `0`** — evidência dominante de cantos retos (105× `0px`); pills de botões mantêm raio.
4. **Tokens novos com valor calibrado:** `--tick:#80868b` (era reaproveitado de `--muted`), `--line-strong:#d8d8d8`, `--blue-hover:#0b57d0`, `--red:#d93025` (era `#c5221f`).
5. **Par divergente dos factor bars e barras COT:** `--green/--red` → `--pos:#3f48cc` / `--neg:#ef6261` (evidência Top Setups). Verde/vermelho permanecem para chips de direção/quality, onde a semântica de status (não magnitude) é o código correto.
6. **Impacto do calendário:** dots usam `--impact-high:#ff8989` / `--impact-med:#878bc1` (evidência Economic Calendar) **com label textual ao lado** (“High”/“Medium”/“Low”) — cor nunca é a única indicação (§2).
7. **Todos os hex hard-coded no JSX tokenizados** (`#e8eaed`, `#fce8e6`, `#188038`, `#c5221f`, `#5f6368`, `#202124`, `#80868b`, `#1a73e8`) — antes disso, o modo escuro herdava cores claras congeladas no SVG.
8. **Hover de links/tabs usa `--blue-hover` (#0b57d0)** — padrão de interação extraído (14+ ocorrências).

### 10.3 Diferenças intencionais documentadas

- **Mono em números:** o clone usa Roboto Mono em valores tabulares; a referência não exibiu evidência de mono (Roboto puro). Mantido por acessibilidade de leitura de colunas numéricas — diferença intencional.
- **Neutro âmbar:** o clone mantém âmbar para `neutral/partial` em chips; a referência usa cinza `#4b4952` como neutro de dados. O clone reserva âmbar para atenção operacional (partial/delayed), não para magnitude — diferença intencional, alinhada a §2 (“âmbar para atenção”).
- **Rampa de heatmap:** a referência sugere azul sobre neutro; o clone mantém a rampa `#e8f0fe → #1a73e8` (sequencial, §4.4) e divergente verde/vermelho apenas na seasonality, onde o ponto central (0%) é significativo. Volatility heatmap usa escala sequencial (§4.4).
- **Sem replicação de widgets:** nenhum SVG, gradiente, ícone ou texto da referência foi copiado; a calibração é de tokens medidos, não de composição visual (que continua aguardando captura autorizada por template — §9).
