# G2 — correção econômica do backtest modular

**Data:** 2026-12-10  
**Estado:** aprovado em 2026-12-10  
**Autoridade:** Trilha C aprovada em `2026-12-09-forensic-g2-track-c-design.md`; contrato modular em `2026-12-08-backtest-contract-v1.md`

## 1. Objetivo

Eliminar P&L plausível porém incorreto. Nenhum run pode usar USD fixo, bid atual, taxa inventada, dupla conversão ou metadado bloqueado. A policy aprovada é usada somente dentro de seu escopo: `PepperstoneBS-MT5-Live01`, conta USD, símbolo bruto exato.

## 2. Contrato de policy e entrada

- `BacktestEngine(..., economics_policy=None)` injeta a policy; a default usa `default_economics_policy()`.
- `mt5.account_info()` fornece `currency` e `server`; ausência é falha, nunca default USD.
- `symbol_info` fornece tick size/value, direcionais, contrato, volume e moeda de lucro.
- Todo símbolo, inclusive mesma moeda, exige `economics_basis == "verified_metadata"` conforme Trilha C.
- `server_mismatch`, `account_currency_mismatch`, símbolo desconhecido, policy inválida ou metadado ausente produzem `blocked`.
- Não haverá chamada FX, par sintético, tabela de fallback ou conversão de `tick_value`.

O contrato `shared-contracts/mt5_economics.v1.json` e os escopos ETHUSD/BTCUSD não serão alterados nem ampliados.

## 3. Propagação monetária

`tick_value_profit/loss` será capturado e passado a **todos** os caminhos:

- `_close_trade()` para TP/SL/sinal/END;
- `_record_bar_close()` para MTM;
- `_update_intrabar_adverse()` para adverse excursion;
- `_mark_to_market()` para posições abertas;
- `calculate_trade_profit()` para spread/custo.

Símbolo com `directional=true` exige ambos os valores válidos e positivos. Para os demais, fallback ao valor único é permitido pelo contrato existente. `tick_size=0`, tick value inválido ou moeda ausente falha antes de qualquer trade.

## 4. Resultado e erros tipados

`BacktestResult` ganha campos aditivos com defaults compatíveis:

- `status` (`succeeded`/`failed`);
- `error` e `error_code`;
- `economics_version`, `economics_basis`, `economics_reason`, `evidence`, `evidence_scope`, `directional`;
- `costs`, `spread_points`, `account_currency`;
- `symbol_info_snapshot` contendo moeda, tick metadata, volume e `captured_at` no início do run.

`create_empty_result()` aceita erro, código e economia. Falhas do engine retornam esse objeto tipado; o caminho atual que devolve `failed_run` dict em `symbol_info` será removido. `SYMBOL_INFO_UNAVAILABLE` é o código para metadado de símbolo ausente/inválido; policy recusada usa `ECONOMICS_UNVERIFIED`; direcionais ausentes usa `DIRECTIONAL_TICK_VALUES_REQUIRED`; demais causas usam códigos explícitos, nunca exceção convertida em zeros plausíveis.

Sucesso declara `economics_basis` aprovado. Falha declara `blocked` e seus motivos. O snapshot é identificado como metadado do início do run e não como câmbio histórico.

## 5. Relatório e fachada

- `calculate_metrics()` recebe a economia para publicar no resultado sem recalculá-la.
- `generate_report()` publica `status`, `error_code/error`, economia, custos, spread e snapshot; valores bloqueados/ausentes são `N/D`, nunca `$0.00` como se fossem lucro medido.
- `BacktestService` preserva o retorno `BacktestResult`; nenhum consumidor recebe dict inesperado.
- `backtest_contract.failed_run()` continua sendo o envelope dos adapters canônicos, sem mudar sua API.

## 6. Matriz e histórico

`build_matrix()`:

- exclui `status=failed`, `error`, `economics_basis=blocked` e `legacy_unverified` de células, agregados e `best`;
- para runs monetários (`unit != "R"`), ausência de `economics_basis` classifica o run como `legacy_unverified` e o exclui;
- runs em R não carregam economia MT5 e permanecem elegíveis, desde que não estejam falhos; o filtro econômico não os elimina por ausência do campo;
- publica contadores/motivos de exclusão para não esconder dados;
- mantém separação R×money, janela, unidade e regra Sharpe existentes.

Um script read-only de inventário listará runs/matrizes/relatórios não-USD desde 2025-12-25, classificando evidência antiga como `legacy_unverified` quando não houver base aprovada. Só examinará bancos disponíveis na worktree, sem tocar dados de produção; ausência será registrada como limite, não como universo zero.

## 7. TDD obrigatório

Novas regressões cobrirão:

1. cross verificado sem FX e cross desconhecido bloqueado, inclusive mesma moeda não verificada;
2. servidor/moeda divergente e policy malformada;
3. USDJPY exigindo ambos direcionais;
4. direcionais alterando fechamento, MTM, adverse e END;
5. `tick_size=0`, moeda ausente e `SYMBOL_INFO_UNAVAILABLE` com tipo `BacktestResult`;
6. resultado/relatório com custos/economia/snapshot e `N/D`;
7. matriz excluindo falhas/bloqueados e sem `best` contaminado;
8. testes existentes de equity/Sharpe/fechamento continuam verdes com policy fake válida.

## 8. Não objetivos

Sem nova coleta, alteração do buffer, alteração dos JSONs brutos/policy, mudança de TP vivo, restauração do engine antigo, novos modelos de custo ou certificação de fidelidade histórica/câmbio.
