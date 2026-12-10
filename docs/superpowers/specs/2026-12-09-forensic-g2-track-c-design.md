# G2 — Trilha C: regra monetária verificada

**Status:** implementado e verificado em 2026-12-10; execução nativa aprovada em 2026-12-09.

## Intenção

Transformar as duas coletas estáveis e a revisão do histórico realizado em uma regra durável por servidor/ativo, sem câmbio inventado, sem tabela de preços e sem bloquear o projeto por arredondamento inferior a um centavo.

## Evidência aceita

- `PepperstoneBS-MT5-Live01`, conta USD, terminal build 6380, coletor SHA-256 `e75678faa39ee71db305bffe04938d8adecaf8e012749b414c5aa87a9725f14b`.
- Execuções `2026-12-09T20:29:19Z` e `20:34:21Z`: mesmas 18 classificações `verified`, sem falhas; BTCUSD/ETHUSD permanecem `native_zero` no JSON bruto e têm sonda grande verificada.
- Os 18 metadados verificados são: USDJPY, EURJPY, EURCHF, EURUSD, GBPUSD, AUDUSD, XAUUSD, JPN225, HK50, GER40, UK100, AUS200, US30, NAS100, US500, FRA40, SWI20 e XAGUSD.
- USDJPY exige valores direcionais (`trade_tick_value_profit/loss`).
- BTCUSD foi aceito com 269/269 operações reais da conta atual dentro da tolerância, BUY e SELL. ETHUSD foi aceito pelo usuário com a sonda grande BUY/SELL e 10/10 operações SELL do mesmo servidor/USD; o escopo secundário/outro login fica registrado, sem apagar a limitação.
- EU50, USOIL e WTI ficam fora. O coletor e seus JSONs brutos não serão alterados.

## Contrato

Novo `shared-contracts/mt5_economics.v1.json`, sem login, preços ou tick values. Cada entrada contém `economics_version='1'`, `economics_basis='verified_metadata'`, evidência, escopo e se é direcional. A resolução exige correspondência exata de servidor, moeda da conta e nome bruto do símbolo; qualquer ausência ou divergência produz `blocked`.

`services/economics_policy.py` é puro e injetável. O carregamento padrão lê o contrato; dados ausentes ou malformados falham fechado.

### Backtest clássico

- O motor recebe uma policy opcional no construtor; a default é usada em produção.
- Tanto cross quanto mesma moeda exigem `verified_metadata`; símbolo desconhecido retorna erro estruturado, sem trades e `economics_basis='blocked'`.
- Metadado verificado é usado diretamente, sem consulta FX, bid atual ou tabela de conversão.
- `calculate_trade_profit` aceita valores profit/loss opcionais e escolhe pelo sinal do P&L de preço. Símbolo marcado direcional exige ambos válidos.
- `BacktestResult` e o relatório declaram `economics_version`, `economics_basis`, `costs` e `spread_points`. Sem spread informado, `costs='gross'`.

### TP vivo

- `MT5Service` anexa os campos da policy às posições e às linhas de instalação.
- A prioridade permanece: projeção nativa → sensibilidade observada real → metadado verificado.
- Projeção nativa e sensibilidade observada usam `account_currency_projection`; o fallback usa `verified_metadata` somente quando a policy confirma. Um símbolo estrangeiro verificado não fica refém da ausência da projeção nativa.
- Preço de entrada não pode ser inferido de metadado bloqueado.
- Cada linha declara sua base; o agregado declara bases por símbolo e usa `mixed` apenas no sumário quando houver mais de uma base.

### Swap

- O modo em pontos mantém o comportamento para mesma moeda.
- Cross só usa tick metadata quando `economics_version='1'` e `economics_basis='verified_metadata'`; ausência desses campos permanece `amount=None, exact=False`.
- NotificationService e OperationalRuntime anexam a policy ao payload já existente.

## Não objetivos

Sem G3–G8, UI clássica nova, alterações no DEMA Supertrend, ordens, `history_deals_get`, novas coletas, slippage/comissão modelados, alteração do coletor ou reclassificação dos JSONs brutos.

## Verificação

TDD por componente, testes de servidor/moeda/símbolo divergentes, direcionais, mixed bases e payload de swap; ao final, suíte completa, validação do contrato e `git diff --check`. Nenhum commit sem confirmação específica exigida pelo ambiente.
