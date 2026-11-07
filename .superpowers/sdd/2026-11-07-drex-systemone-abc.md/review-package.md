# Review package — plan 2026-11-07-drex-systemone-abc (Fases A+B+C do doc Drex System One)

Range: 7b05ee7..ff9aa54 (12 arquivos, +778/-12)

Commits:
- 3ec941a feat: drex_decisions table for decision triples
- 857fed7 feat: persist drex decision triples with as_of and schema version
- af89065 feat: drex policy engine with per-action thresholds
- f937a97 feat: scan items carry policy action and are ranked by policy score
- 5886e15 feat: drex calibration report (brier/ece vs realized R)
- ff9aa54 feat: drex calibration panel on the race board

Arquivos: services/storage/sqlite_store.py (migration v6 + insert/list drex_decisions),
services/ai/drex_state.py (novo), services/ai/drex_adapter.py (triplos + policy no scan),
services/ai/drex_policy.py (novo), services/ai/drex_calibration.py (novo),
services/ict/ai_reviewer.py (passa idea_id ao drex), api/main.py (endpoint calibrate +
campo aditivo no status/command + ordenação por policy no scan),
src/pages/AiCommand.jsx (painel aditivo), tests/{test_drex_decisions,test_drex_policy,test_drex_calibration}.py (novos).

Ver o diff com: git diff 7b05ee7..ff9aa54
