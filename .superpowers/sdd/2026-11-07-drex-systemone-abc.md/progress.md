# SDD ledger — plan: docs/superpowers/plans/2026-11-07-drex-systemone-abc.md

Plan: docs/superpowers/plans/2026-11-07-drex-systemone-abc.md
Spec: docs/PLANO_DREX_SYSTEMONE.md (fases D1, D3, D4; ordem A→B→C acordada)
Branch: feature/drex-integration-and-fixes (estabelecida pelo operador; sem worktree isolado)
BASE inicial: (preenchido pelo task-start de cada task)

Pre-flight (interfaces compartilhadas):
- Task 1 produz `insert_drex_decision`/`list_drex_decisions` -> Task 2 consome `insert_drex_decision`, Task 5 consome `list_drex_decisions`: nomes/assinaturas consistentes no plano. Sem conflito.
- Task 3 produz `drex_policy.evaluate`/`PolicyThresholds` -> Task 4 consome no adapter; Task 5 independente do Task 4. Sem conflito.
- Task 2 muda `review_idea(idea, idea_id=None)` (default novo) -> chamador existente no ai_reviewer não quebra. Sem conflito.
Pre-flight: sem conflitos; sem rulings prévias.

Task 1: complete (commits 7b05ee7..3ec941a, tests: pytest tests/test_drex_decisions.py -> 4 passed). Ruling Task 1: list ordering uses rowid DESC tiebreaker - same-second inserts had identical created_at - cost: none.
Task 2: complete (commits 3ec941a..857fed7, tests: pytest tests/test_drex_decisions.py + reviewer/api suites -> 9 passed, 57 passed total).
Task 3: complete (commits 857fed7..af89065, tests: pytest tests/test_drex_policy.py -> 7 passed). Ruling Task 3: test data raised to h4=0.80 x m15=0.80 for SETUP_A - product-of-probabilities makes 0.70x0.75=0.525 fall below the 0.60 default; threshold stays per plan, only the fixture changed - cost: none (threshold is config-tunable).
Task 4: complete (commits af89065..f937a97, tests: pytest tests/test_drex_policy.py + test_drex_decisions.py -> 17 passed).
Task 5: complete (commits f937a97..5886e15, tests: pytest test_drex_calibration.py + test_ict_ai_api.py + test_drex_decisions.py -> 21 passed).
Task 6: complete (commits 5886e15..ff9aa54, tests: npm run build -> PASS; suite 361 passed / 1 failed = test_real_provider_answers_json, live VyceAI 503 external, pre-existing).