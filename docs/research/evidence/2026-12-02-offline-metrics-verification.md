# Verificação integral e inventário nominal — etapa 10

Data: 2 de dezembro de 2026. Fontes verificadas em `0c960fb99175eb51c04172e4866f1de2b43153f8`.
As duas execuções pós-correção terminaram; não foram relançadas para publicar este inventário.
Mudanças posteriores são documentais. Contratos, motores, custos e runner permanecem intactos.

## Resultados

| Execução | Resumo pytest | Exit |
| --- | --- | ---: |
| Baseline original | 87 failed, 1206 passed, 3 skipped, 15 warnings, 6 errors in 497.34s (0:08:17) | 1 |
| Baseline 7A | 87 failed, 1502 passed, 4 skipped, 11 warnings, 6 errors in 580.42s (0:09:40) | 1 |
| Baseline 7–9 | 87 failed, 1621 passed, 4 skipped, 11 warnings, 6 errors in 2113.10s (0:35:13) | 1 |
| Pesquisa pós-correção | 486 passed, 1 skipped in 1697.83s (0:28:17) | 0 |
| Projeto pós-correção | 87 failed, 1692 passed, 4 skipped, 11 warnings, 6 errors in 2496.60s (0:41:36) | 1 |

`verify_evidence.py compare` terminou com exit 0. Os conjuntos dos 87 testes falhos
e seis arquivos com erro de coleta são idênticos aos três baselines: nenhuma adição
ou resolução nominal. Passed: +486 contra original, +190 contra 7A e +71 contra 7–9.
Skipped: +1/0/0; warnings: -4/0/0. **A suíte geral permanece vermelha.**
Igualdade nominal não prova igualdade causal das falhas, mensagens ou trajetórias,
nem ausência de toda regressão. As sentinelas offline não foram relaxadas.

## Comandos pós-correção

```text
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research -q
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py -q --continue-on-collection-errors
py -3.14 -B .superpowers/sdd/2026-12-02-historical-metrics/verify_evidence.py compare
```

Os recibos `final-research-result.json` e `final-project-result.json` registram exit,
comando, início/fim UTC e o mesmo HEAD antes/depois. Os 570 hashes de fontes foram
verificados novamente. Não é aceitação humana G2/G3.

## Logs e SHA-256

| Evidência | SHA-256 |
| --- | --- |
| `.superpowers/sdd/2026-12-01-historical-research/baseline-complete.log` | `0327289c764facf91ec580d3685492ba8d4e9a30ea5cf87d0570350110c200de` |
| `.superpowers/sdd/2026-12-02-ict-clock-policy/task-7A-postfix-general.log` | `43360143050b5cefc0d96acb0fb5bac197c2deb3d67dc779fb1c16ff2c9a584a` |
| `.superpowers/sdd/2026-12-02-historical-offline-7-9/final-project-2.log` | `8bbf4199d41207a2023aac49667be3eb2b9a07f1eb49a4fa018d7ad75f241e5b` |
| `.superpowers/sdd/2026-12-02-historical-metrics/final-research.log` | `2506c8dfee4f2d32fc15453e3a57cb2247f91ff55349b78e4add59bb5de8acb2` |
| `.superpowers/sdd/2026-12-02-historical-metrics/final-project.log` | `4ba277ef25ba7b412055f94945a3a92db8f5203f857b7a09863bbd5b3e194b10` |

## Testes falhos comuns aos quatro inventários gerais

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

## Arquivos com erro de coleta comuns

```text
tests/test_execution_boundary.py
tests/test_no_direct_trade_execution.py
tests/test_notification_monitor_lifecycle.py
tests/test_phantom_flat_alert.py
tests/test_server_side_tp.py
tests/test_smc_concepts.py
```

## Revisão, correção e preservação

Revisão independente única sobre `f7034bc..10120c8`, antes da correção: nenhum
Critical, um Important I1 e um Minor. Parecer original With fixes; sem re-review.
I1 reproduzido: net 200 e evidência vazia recebiam cobertura completa. RED I1:
20 failed/1 passed; GREEN focado: 131 passed/1 skipped; os 71 casos permanentes
de métricas passaram na pesquisa integral pós-correção.
A revisão publicada é byte-idêntica ao original, SHA-256
`387b0e3e2886871dd257155936cb7aa42431099809eddc1b2523b7f3546c6a3e`.
O hard break Markdown da linha 28 é preservado com exceção de whitespace só
no arquivo da revisão; todos os demais paths mantêm checks normais.

O comparador validou 1.330 artefatos herdados e 46 caminhos sujos/não rastreados
do checkout local do destino, com HEAD e status inalterados. Manifestos e recibos
anteriores preservados. O workspace próprio retém logs completos, reprodução,
ledger, snapshots e comparadores.

## Recibos e limites

`2026-12-02-offline-metrics-comparison.json` publica inventários e deltas estruturados.
`2026-12-02-offline-metrics-sha256.csv` sela evidências técnicas com paths relativos,
tamanhos e hashes. Exclui a si próprio, ledger mutável, plano vivo e registro de
integração mutável; snapshots pré-integração do plano/ledger são incluídos.
O fechamento de transporte terá registro e recibo separados, sem invalidar o técnico.
Não há promessa de persistência atômica futura, histórico longo ou prontidão operacional.
