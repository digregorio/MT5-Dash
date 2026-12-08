# G1 — Contrato conservador de simulação e estatísticas

**Status:** aprovado pelo usuário na opção A, em 2026-12-08.
**Especificação de origem:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md`, especialmente BT-01/02/05/06/13 e DST-03/04.
**Implementação autorizada:** B2a, B3, B4b, B5 e a convenção global de breakeven DST, em commits locais na branch `feature/forensic-remediation`, sem merge ou push. G2 começa somente após a conclusão de G1.

## Intenção

Produzir resultados de backtest causalmente delimitados e estatisticamente explícitos, sem apresentar convenções otimistas ou ausência de dados como fatos observados. O contrato vale para o motor clássico existente e para os agregados DEMA Supertrend; não cria API pública nova nem amplia o escopo operacional.

## Goals

1. Impedir trades, posições e equity anteriores ao período solicitado.
2. Declarar uma política determinística para barras ambíguas e gaps de stop, sem alegar reconstrução intrabar.
3. Reconciliar equity/drawdown com posições abertas e fechadas, inclusive END e falhas de análise/entrada.
4. Tornar PF, breakeven, win rate, expectancy e Sharpe coerentes, serializáveis e comparáveis.
5. Manter testes sintéticos e determinísticos para cada regra.

## Non-goals e anti-goals

- Não medir moeda, tick value, spread ou comissão por broker; isso pertence a G2.
- Não introduzir custo ou slippage arbitrário, remover conversão cambial nem alterar `target_on_first_bar` ICT.
- Não preencher dias, ticks ou trajetórias OHLC ausentes.
- Não transformar PF infinito, Sharpe sem amostra ou excursão desconhecida em números plausíveis.
- Não criar endpoints, migrar dados de produção, usar conta MT5/rede ou habilitar flags operacionais.

## Abordagens consideradas

- **A — contrato conservador (escolhida):** prefixo apenas para warmup, período inclusivo, stop-first/gap explícito, equity no fechamento e métricas indisponíveis quando não houver base causal/estatística. Custo: resultados menos otimistas e alguns campos `None`.
- **B — somente métricas:** menor patch, mas deixa período, gaps e posições abertas incorretos; rejeitada por não cumprir o objetivo.
- **C — simulação intrabar completa:** exigiria timeframe inferior ou caminho artificial; rejeitada por precisão fictícia e ausência de evidência.

## Decisões vinculantes

### 1. Período e warmup

- O intervalo contabilizado é inclusivo: `[start_date, end_date]`, usando a convenção de datas naive já existente.
- Barras anteriores a `start_date` servem somente para aquecer indicadores/estado. Não abrem posição, não geram trades/sinais aceitos e não entram em equity/drawdown.
- Nenhuma posição é herdada do warmup. A primeira entrada possível ocorre em `max(50, analysis_start_position)`.
- Dados posteriores a `end_date` são cortados antes de indicadores/loops; a última barra inclusiva fecha posição restante como `END`.
- Histórico sem barra no período retorna resultado vazio legítimo. `start_date > end_date` retorna erro estruturado, não fallback para índice zero.
- Índices pandas não sequenciais são resolvidos por posição, nunca por label.

### 2. Execução OHLC e gaps

- No helper básico, gap adverso de stop na abertura executa no preço de abertura; depois SL tem precedência sobre TP na mesma barra.
- BUY com `open < stop` e SELL com `open > stop` executam no open. TP permanece no nível, sem melhoria favorável presumida.
- A política é determinística, não uma alegação de ordem real dos toques. Slippage adicional/custos continuam fora do escopo até G2.
- Saídas customizadas mantêm seu critério discricionário; quando retornam SL/TP, o preenchimento segue a mesma regra de gap/nível.
- Reentrada na barra de saída continua permitida, mas uma posição nova não recebe high/low retrospectivo da barra de entrada.

### 3. Equity e drawdown

- `equity_curve` usa uma amostra por barra processada, marcada no fechamento, mais o seed inicial. Um ponto final no mesmo timestamp é substituído, não duplicado.
- Posições abertas são valoradas no close com o mesmo modelo monetário de `profit.py`, sem cobrar spread/custo duas vezes.
- END usa a rotina comum de fechamento e reconcilia saldo, equity e drawdown.
- O drawdown principal é calculado sobre a curva de fechamentos, não apresentado como excursão intrabar observada.
- Low anterior à entrada não gera exposição retrospectiva. Falha SMC ou erro de entrada não suprime a marcação da barra.
- `max_ohlc_adverse_drawdown` permanece `None` quando a sequência necessária não for causalmente conhecida. Não se inventa caminho OHLC para preencher esse campo.

### 4. Métricas clássicas

- Trades com profit>0 são wins, <0 losses e ==0 breakevens. `total_trades` inclui todos os trades fechados; `breakeven_trades` é aditivo.
- Win rate = wins / todos os trades fechados; `avg_loss` usa somente losses.
- PF = gross profit / gross loss quando há perdas; `None` quando há ganho e nenhuma perda; zero quando não há ganho nem perda.
- Sharpe usa o último fechamento observado por dia, retornos simples, taxa livre de risco zero, desvio amostral `ddof=1` e anualização `sqrt(252)`.
- Sharpe é `None` com menos de dois retornos válidos, base não positiva ou desvio zero. Dias sem observação não são inventados.
- Resultados versionam a convenção: `metrics_version='2'`, `sharpe_basis='observed_daily_close_252'`. PF/Sharpe indisponíveis aparecem como `N/D` no relatório, e JSON estrito não admite inf/NaN.

### 5. DEMA Supertrend

- Global e por bucket: closed = wins + losses + breakevens; posições abertas ficam fora desse denominador.
- Win rate = wins/closed; expectancy = total R/closed; breakevens têm contagem própria e não são losses.
- Ranking usa expectancy desc, total R desc e key asc. Open trades continuam visíveis, sem alterar expectancy.
- PF preserva a representação JSON segura existente. Resultados seguem brutos; a UI de “sem slippage/custo” permanece.

## Verificação mínima obrigatória

- Warmup com sinais antes/depois das fronteiras, índice descontínuo, fim inclusivo, período vazio e datas invertidas.
- SL+TP na mesma barra, gap BUY/SELL, toque exato e reentrada sem stop retrospectivo.
- END lucrativo/prejudicado, close 100→90→100 com posição aberta e low anterior à entrada.
- Lucros +10/0, +10/-5/0, somente zeros; Sharpe com densidade intradiária variável e amostras insuficientes.
- DST com +1/-1/0 e um aberto: wins=1, losses=1, breakevens=1, closed=3, open=1, win rate=1/3.
- Suítes focadas RED→GREEN por tarefa e suíte Python completa no HEAD final; `git diff --check` limpo.

## Builder check

Revisão realizada pelo próprio executor, sem subagente por preferência do usuário. Não restaram decisões de produto abertas para G1. Detalhes internos de implementação que não alterem este contrato ficam a cargo do executor.
