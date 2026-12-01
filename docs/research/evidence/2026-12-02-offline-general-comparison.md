# Comparação nominal da suíte geral offline

Execuções concluídas em 2 de dezembro de 2026. Comparação da base aprovada
`15bb796614e10c74b12a97e7f1a5bbcef58a29df`, do lote pré-correções
`5ca92e8ac796a0459e1b2cb1899a2cc1600abc23` e do alvo pós-correções
`cfa94b2f5ad88db7f64c6dafbeec11d5028177af`, sem SDK MT5 real ou conexões
de socket. Os três comandos terminaram com exit code 1; **a suíte geral
não está verde**. Commits documentais posteriores não alteram o código
verificado.

| Execução | Failed | Passed | Skipped | Warnings | Errors | Segundos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base | 87 | 1206 | 3 | 15 | 6 | 497,34 |
| Lote pré-correções | 87 | 1301 | 4 | 13 | 6 | 440,19 |
| Pós-correções | 87 | 1345 | 4 | 12 | 6 | 543,60 |

Foram comparados os node IDs completos e os arquivos com erro de coleta
nas três execuções: zero falhas novas/resolvidas e zero erros de coleta
novos/resolvidos. O delta pós-correções contra a base é **+139 passed e
+1 skipped**; contra o lote pré-correções, **+44 passed e zero skipped**.
Os warnings variaram em −3 contra a base e −1 contra o lote; não se atribui
à implementação essa diferença nem a de duração. O bloqueio de sockets
também impede self-pipes locais do asyncio no Windows; igualdade nominal
não prova correção global nem certifica integração com o ambiente real.

Comando comum às três execuções:

```powershell
py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py --continue-on-collection-errors -q
```

## Integridade dos logs locais

Diretório: `.superpowers/sdd/2026-12-01-historical-research/`.

| Artefato | SHA-256 dos bytes do arquivo |
| --- | --- |
| `baseline-complete.log` | `0327289c764facf91ec580d3685492ba8d4e9a30ea5cf87d0570350110c200de` |
| `final-general.log` | `74f454a0f27f5df4e3308dfdf3449f7ba3c3e544e29a5efe71ac8b91f7550c52` |
| `postfix-general.log` | `583d3e221d63ff2057338c3c66fedf0c7737cb707077f8847de00af44d3efa2e` |

O JSON local `general-comparison.json` preserva a comparação original;
`postfix-general-comparison.json` contém os três inventários completos,
contagens, hashes e conjuntos de diferenças vazios contra base e pré-correções.
`postfix-general.exitcode.txt` registra 1; `postfix-verification-target.txt`
identifica `cfa94b2`. O parser local reúne cabeçalhos `ERROR collecting` e
linhas finais `ERROR` sem duplicar arquivos; foi conferido contra os dois
logs anteriores antes da consolidação final.

`postfix-source-verification.json` confirma **522 fontes aprovados, zero
alterados e zero ausentes**. `postfix-evidence-sha256.csv` registra os
hashes dos artefatos locais concluídos; logs anteriores foram preservados.
A lista comum abaixo fica versionada para não depender exclusivamente de
artefatos ignorados. Os logs integrais continuam locais, não incorporados
a este relatório.

## Falhas comuns às três execuções — 87 node IDs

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

## Erros de coleta comuns — seis arquivos

```text
tests/test_execution_boundary.py
tests/test_no_direct_trade_execution.py
tests/test_notification_monitor_lifecycle.py
tests/test_phantom_flat_alert.py
tests/test_server_side_tp.py
tests/test_smc_concepts.py
```
