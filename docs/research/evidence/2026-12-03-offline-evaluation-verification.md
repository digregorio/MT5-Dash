# Verificação integral e inventário nominal — 11A–11C

Data: 3 de dezembro de 2026. BASE real da implementação:
`023168c2091d3502b27d4c8eb34f6ec17e8a8efc`.
Fontes finais testadas: `7b1af5372fbbfc6b23a79fc0feef753cb07e40f6`.
Mudanças posteriores são documentais ou utilitários próprios de evidência;
nenhuma fonte/teste de produto foi alterada depois das duas suítes completas.
G3 aguarda aceite humano explícito; não há autorização de integração nem de 12–14.

## Execuções concluídas

| Execução | Resumo pytest | Exit | Duração wrapper |
| --- | --- | ---: | ---: |
| Baseline original | 87 failed, 1206 passed, 3 skipped, 15 warnings, 6 errors in 497.34s | 1 | registro herdado |
| Baseline 7A | 87 failed, 1502 passed, 4 skipped, 11 warnings, 6 errors in 580.42s | 1 | registro herdado |
| Baseline 7–9 | 87 failed, 1621 passed, 4 skipped, 11 warnings, 6 errors in 2113.10s | 1 | registro herdado |
| Baseline métricas | 87 failed, 1692 passed, 4 skipped, 11 warnings, 6 errors in 2496.60s | 1 | registro herdado |
| Pesquisa final | 643 passed, 1 skipped in 913.71s | 0 | 914,833s |
| Projeto final | 87 failed, 1849 passed, 4 skipped, 11 warnings, 6 errors in 1385.12s | 1 | 1.386,584s |

Comandos efetivamente concluídos, sequencialmente e sem relançamento para publicação:

```text
py -3.14 -B .superpowers/sdd/2026-12-03-historical-evaluation/evidence.py test final-research-complete tests/research -q
py -3.14 -B .superpowers/sdd/2026-12-03-historical-evaluation/evidence.py test final-project-complete -q --continue-on-collection-errors
```

Cada capturador invocou o launcher offline herdado e inalterado
`.superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py`,
com `sys.executable`, `-B` e os argumentos pytest acima. Os recibos completos
registram comando, HEAD, duração, exit, hashes das fontes antes/depois e hash do log.
Ambos registram `sources_unchanged=true`, com as mesmas 576 fontes do manifesto.
Os testes existentes de `tests/research/test_fingerprints.py` integram a pesquisa
completa, inclusive alteração transitiva, dependência não manifestada e mudança
de código invalidando checkpoint; não foi preciso repeti-los isoladamente.

As tentativas incompletas `11c-evaluation-green` (limite de 120s) e `final-research`
(900s) foram preservadas sem recibo de conclusão. Não entram nas contagens de sucesso.
Não havia suíte em andamento quando a comparação foi iniciada.

## Comparação dos quatro inventários

```text
py -3.14 -B .superpowers/sdd/2026-12-03-historical-evaluation/compare_delivery.py
```

Conclusão: exit 0, `research_green=true`, `nominal_equal=true`.
Em cada baseline, conjuntos de novos/resolvidos nodeids falhos e novos/resolvidos
arquivos com erro de coleta estão vazios. As diferenças de contagem são:

| Baseline | Δ failed | Δ passed | Δ skipped | Δ warnings | Δ errors |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 0 | +643 | +1 | −4 | 0 |
| 7A | 0 | +347 | 0 | 0 | 0 |
| 7–9 | 0 | +228 | 0 | 0 | 0 |
| Métricas | 0 | +157 | 0 | 0 | 0 |

O [comparativo publicado](2026-12-03-offline-evaluation-comparison.json) contém
os conjuntos completos atual e históricos, caminhos, resumos, hashes e deltas.
**Mesmos nomes não certificam mesmas causas, ausência de toda regressão ou suíte
geral verde.** O projeto permanece com exit 1; não se corrigiu legado neste lote.

### Leitura do log geral sem modificar evidência

A primeira tentativa do comparador falhou antes de criar `final-comparison.json`:
UTF-8 inválido no offset 126604 do log geral de 464368 bytes, no trecho
`configured \x97 the gate has already passed` de um traceback.
Pesquisa e quatro baselines mantêm decodificação estrita UTF-8/UTF-16 conforme BOM.
Somente o arquivo geral final exato recebe mapeamento byte-a-byte Latin-1 após
falha estrita. Isso não afirma que todo o log esteja originalmente nessa codificação.
Resumo, 87 nodeids e seis paths de coleta são ASCII, validados explicitamente.
Não se usou substituição/remoção de bytes, nem se regravou log/leitor herdado.

O novo `check_log_reader.py` demonstrou RED **1 failed, 1 passed**, na rejeição
do byte alheio ao inventário; após a alteração apenas do adaptador próprio,
GREEN **2 passed**. O parser herdado foi reaproveitado em memória, sem editar
seu arquivo. A comparação concluída validou também os seis logs, os recibos,
o manifesto e a estabilidade do HEAD testado. Nenhuma suíte foi repetida.

## Hashes dos logs e recibos finais

Todos os caminhos brutos abaixo são relativos a
`.superpowers/sdd/2026-12-03-historical-evaluation/`:

| Arquivo | SHA-256 |
| --- | --- |
| `final-research-complete.log` | `b85093a1c630f725dccba32750f37dfcb9d01b5ffb4900c889d1b5063026800e` |
| `final-research-complete.json` | `1904f6dccf8d17eac7914a38c5ad2776d8e944790fb27dddd845ea656cce90ee` |
| `final-project-complete.log` | `f9bec9c01d85a6df734fe96d9e7303a825ba46e2dc9ed9298d93e5e849a6f5bb` |
| `final-project-complete.json` | `132bf660efa47834f740c783b5df975ddc6476155bcb489b3dcf77fbf67f2d71` |

Hashes de logs históricos lidos integralmente, sem reescrita:

| Baseline | SHA-256 |
| --- | --- |
| Original | `0327289c764facf91ec580d3685492ba8d4e9a30ea5cf87d0570350110c200de` |
| 7A | `43360143050b5cefc0d96acb0fb5bac197c2deb3d67dc779fb1c16ff2c9a584a` |
| 7–9 | `8bbf4199d41207a2023aac49667be3eb2b9a07f1eb49a4fa018d7ad75f241e5b` |
| Métricas | `4ba277ef25ba7b412055f94945a3a92db8f5203f857b7a09863bbd5b3e194b10` |

## Revisão, correções e preservação

Uma revisão independente read-only cobriu BASE→`3d14a1a`: dois Important,
nenhum Critical/Minor. A [resposta original](2026-12-03-offline-evaluation-review.md)
permanece integral, com parecer pré-correção; SHA-256
`1c51817913ac9a2d3b9a6ce8e7fd1813c5344df3f3cba218afe9f42ebe78ca8d`.
Ambos os Important foram aceitos por consequência e corrigidos em uma passagem
TDD: RED **9 failed, 70 deselected** → GREEN **157 passed**, exit 0,
69,20s, commit `7b1af53`. Não houve re-review. A pesquisa final verde acima
foi executada após essas correções.

```text
py -3.14 -B .superpowers/sdd/2026-12-03-historical-evaluation/evidence.py verify
```

Verificação exit 0: **230 artefatos herdados**, **47 caminhos inventariados do
destino**, HEADs/branches dos demais worktrees e **576 fontes** preservados,
incluindo os **570 hashes herdados**. As seis adições são exatamente o módulo
de avaliação, sua fixture e quatro arquivos de teste declarados no plano.
Contratos, métricas, custos, runner, motores, live e backtests não foram alterados.
O snapshot inicial cobre os 47 caminhos atuais; não os força aos 46 de um resumo
histórico. Destino em `15bb796614e10c74b12a97e7f1a5bbcef58a29df`.
Não se certifica todo byte não rastreado dos demais checkouts.

O novo `package_delivery.py` é create-only: verifica preservação, captura snapshots
do ledger/plano e produz comparação JSON, CSV SHA-256 e recibo deste lote.
O recibo exclui a própria identidade, o próprio CSV, o commit documental futuro,
os arquivos vivos mutáveis de ledger/plano (snapshots incluídos) e os bytes não
inventariados de outros worktrees. Os artefatos brutos ignorados permanecem locais;
o inventário os referencia, sem implicar transporte remoto.
Nenhum antigo modo de criação/compare/seal foi executado para fechar este lote.
Nenhum temporário descartável desta entrega foi identificado: preservar o workspace.

## Inventário nominal atual — seis erros de coleta

```text
tests/test_execution_boundary.py
tests/test_no_direct_trade_execution.py
tests/test_notification_monitor_lifecycle.py
tests/test_phantom_flat_alert.py
tests/test_server_side_tp.py
tests/test_smc_concepts.py
```

## Inventário nominal atual — 87 testes falhos

```text
tests/test_api_contract.py::test_runtime_command_batch_filters
tests/test_automation_resilience.py::test_boot_reconciliation_does_not_clear_a_plan_without_a_confirmed_flat_read
tests/test_automation_resilience.py::test_runtime_snapshot_does_not_claim_dead_poll_thread_is_alive
tests/test_bar_symbol_case.py::test_dst_evaluate_finds_canonical_uppercase_symbol
tests/test_context_endpoint.py::test_alias_resolves_via_health_mapping
tests/test_context_endpoint.py::test_corrupted_schema_is_unavailable
tests/test_context_endpoint.py::test_future_close_tf_dropped
tests/test_context_endpoint.py::test_missing_cache_is_unavailable
tests/test_context_endpoint.py::test_missing_offset_drops_tf
tests/test_context_endpoint.py::test_partial_cache_drops_invalid_tf_keeps_valid
tests/test_context_endpoint.py::test_stale_tf_marked_but_returned
tests/test_context_endpoint.py::test_state_code_derived_per_tf_and_not_persisted
tests/test_context_endpoint.py::test_state_code_not_persisted
tests/test_context_endpoint.py::test_valid_cache_returns_timeframes_with_state_code_and_fresh
tests/test_dema_supertrend_board.py::test_backtest_route_survives_infinite_profit_factor
tests/test_dema_supertrend_board.py::test_board_empty_store_is_ok
tests/test_dema_supertrend_board.py::test_board_merges_open_trade_into_symbol
tests/test_dema_supertrend_board.py::test_board_merges_snapshot_with_ledger
tests/test_dema_supertrend_board.py::test_board_shows_open_trades_missing_from_snapshot
tests/test_dema_supertrend_board.py::test_board_tolerates_corrupt_snapshot_record
tests/test_dema_supertrend_board.py::test_chart_insufficient_bars_returns_not_ready
tests/test_dema_supertrend_board.py::test_chart_returns_bars_and_indicator_series
tests/test_drex_context_api.py::test_auth_gate_uses_constant_time_compare
tests/test_drex_context_api.py::test_drex_context_change_pct_last10_is_10_bar_window
tests/test_drex_context_api.py::test_task10_market_context_reaches_query_and_scan
tests/test_fase345_api.py::test_ai_status_uses_shadow_module
tests/test_fase345_api.py::test_command_exposes_promotion_and_paired
tests/test_fase345_api.py::test_drift_endpoint_empty_is_clean
tests/test_fase345_api.py::test_tester_endpoint_runs_bounded_cycle
tests/test_ict_ai_api.py::test_ai_reviews_feed
tests/test_ict_ai_api.py::test_ai_status_reports_provider
tests/test_ict_ai_api.py::test_command_hides_retired_rows_from_active_health
tests/test_ict_ai_api.py::test_on_demand_review_not_configured
tests/test_ict_ai_api.py::test_on_demand_review_not_found
tests/test_ict_ai_api.py::test_on_demand_review_valid
tests/test_ict_ai_api.py::test_shadow_comparison_gate_needs_100_labelled
tests/test_ict_ai_reviewer.py::test_reviewer_full_flow_validates_and_caches
tests/test_ict_ai_reviewer.py::test_reviewer_hourly_cap
tests/test_ict_ai_reviewer.py::test_reviewer_provider_error_is_recorded
tests/test_ict_ai_reviewer.py::test_reviewer_retries_invalid_reply_then_records_invalid
tests/test_ict_api.py::test_board_lists_ideas_in_progress_first_with_utc_times_and_live_distance
tests/test_ict_api.py::test_chart_frames_a_past_idea_from_cached_bars_without_the_bridge
tests/test_ict_api.py::test_detail_and_history_scope
tests/test_ict_api.py::test_health_exposes_persisted_outbox_counts_through_real_worker_summary
tests/test_ict_api.py::test_track_record_reports_both_entries_and_the_definition
tests/test_ict_chart_ideas.py::test_chart_carries_per_asset_digits
tests/test_ict_chart_ideas.py::test_chart_ideas_newest_first_capped
tests/test_ict_chart_ideas.py::test_chart_includes_idea_markers_payload
tests/test_ict_feed_pagination.py::test_http_pagination_and_validation
tests/test_ict_health_expiry.py::test_health_reclassifies_watermarks_with_now_and_broker_bar_close[False-False]
tests/test_ict_health_expiry.py::test_health_reclassifies_watermarks_with_now_and_broker_bar_close[False-True]
tests/test_ict_health_expiry.py::test_health_reclassifies_watermarks_with_now_and_broker_bar_close[True-False]
tests/test_ict_health_expiry.py::test_health_reclassifies_watermarks_with_now_and_broker_bar_close[True-True]
tests/test_ict_health_expiry.py::test_health_reports_fresh_heartbeat_and_fresh_broker_close_independently
tests/test_ict_performance_api.py::test_performance_endpoint_kind_param
tests/test_ict_performance_api.py::test_performance_endpoint_reconciles_with_track_record
tests/test_ict_performance_api.py::test_performance_endpoint_respects_days_filter
tests/test_ict_performance_api.py::test_performance_endpoint_returns_empty_on_fresh_store
tests/test_ict_performance_api.py::test_performance_endpoint_shows_mute_state
tests/test_ict_performance_api.py::test_performance_prefers_fresh_worker_published_protections
tests/test_ict_performance_api.py::test_performance_recomputes_when_published_stale
tests/test_ict_sessions.py::test_worker_and_http_use_identical_config_and_http_reclassifies_on_read
tests/test_market_close_service.py::test_rollover_warning_fires_once_per_ticket_and_milestone
tests/test_market_close_service.py::test_unknown_positions_reading_does_not_clear_rollover_dedup
tests/test_operation_cycle_reset.py::test_history_cycle_filter_scopes_the_curve_and_hides_membership
tests/test_operation_cycle_reset.py::test_invalid_reading_never_reaches_the_tracker
tests/test_operation_cycle_reset.py::test_poll_publishes_one_cycle_with_its_own_extremes
tests/test_operation_cycle_reset.py::test_reset_tracking_command_starts_a_new_cycle_from_a_fresh_reading
tests/test_operation_cycle_reset.py::test_reset_tracking_rejects_an_invalid_positions_reading
tests/test_operation_cycle_reset.py::test_sync_history_async_endpoints
tests/test_operation_cycle_reset.py::test_worker_restart_between_flat_and_open_resets_the_metrics
tests/test_protections_api.py::test_protections_endpoint_empty_store
tests/test_protections_api.py::test_protections_endpoint_global_mute
tests/test_protections_api.py::test_protections_endpoint_prefers_fresh_published_state
tests/test_protections_api.py::test_protections_endpoint_shows_muted_symbol
tests/test_runtime_contract.py::test_failed_poll_keeps_last_published_journal_and_alerts
tests/test_runtime_contract.py::test_runtime_poll_does_not_race_notification_journal_observer
tests/test_runtime_contract.py::test_runtime_snapshot_contract
tests/test_session_tracking.py::test_profit_tracking_persists_until_new_cycle
tests/test_sweep_reversal.py::test_chart_route_includes_sweeps
tests/test_sweep_reversal.py::test_chart_route_without_sweeps_when_not_ready
tests/test_trade_analysis_audit.py::test_analytics_and_periods_deduplicate_reconciled_journal_record
tests/test_trade_analysis_audit.py::test_periods_do_not_sum_mixed_currencies
tests/test_trade_analytics_periods.py::test_ai_insights_requires_trades
tests/test_trade_analytics_periods.py::test_ai_insights_returns_structured_analysis
tests/test_trade_analytics_periods.py::test_periods_bucket_by_calendar_boundaries
tests/test_trade_analytics_periods.py::test_periods_empty_history
```

As 14 decisões do executor, seus custos e os quatro minors herdados adiados
constam integralmente no [handoff](../2026-12-03-historical-evaluation.md).
O pacote não demonstra lucro, autenticidade de dados, poder estatístico ou paridade
operacional. `native_input_parity` segue diagnóstico/`unverified`;
`historical_verified` continua restrito a UTC/calendário UTC e offset zero documentado.
Sem push/merge, aquisição, campanhas reais, MT5 real, treinamento ou mudança live.
