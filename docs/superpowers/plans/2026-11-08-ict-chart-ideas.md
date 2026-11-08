# Chart Idea Markers — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Checkbox steps.

**Goal:** Mark stored ICT ideas on the chart (not just the focused one), driven by the API payload — markers appear/disappear with the response.

**Architecture:** `/api/ict/chart` gains an `ideas` array (recent ideas of the resolved symbol+timeframe: idea_id, direction, state, tier, score, detected_at, outcome). `src/ict/IctChart.jsx` gains an "Ideias" layer (`LAYERS.ideas`) drawing small markers at each idea's detection bar (color by state, arrow by direction), skipped for the focused idea (already fully drawn). Existing layers untouched.

**Tech Stack:** FastAPI endpoint change; React/Lightweight-Charts markers (`createSeriesMarkers` already in use).

**Spec:** Roadmap Phase 6 (the sweep/MSS/zone/killzone annotations already exist in `IctChart.jsx`; the ideas layer is the remaining gap). Done-when: chart payload lists the symbol's ideas; filtering the list removes the markers.

---

### Task 1: API payload
**Files:** Modify `api/main.py` `ict_chart` (add ideas query near zones); Test `tests/test_ict_api.py` (extend) or `tests/test_ict_chart_ideas.py`.
- [ ] Step 1 failing test: `test_chart_includes_idea_markers_payload` (seeded store: idea for GOLD M15 → GET /api/ict/chart?symbol=GOLD&timeframe=M15 → body["ideas"] contains idea_id/direction/state/detected_at/score; other-timeframe ideas excluded; limit 20 newest).
- [ ] Step 2 RED (KeyError 'ideas'). Step 3 implement (reuse `storage.sql.list_ideas(source="live", symbol=symbol, timeframe=timeframe, limit=20)`, project fields only). Step 4 GREEN. Step 5 commit `feat(api): /api/ict/chart carries idea markers`.

### Task 2: Frontend layer
**Files:** Modify `src/ict/IctChart.jsx` (LAYERS.ideas, marker building in the data effect).
- [ ] Step 1 implement: `LAYERS.ideas = 'Ideias'`; when `layers.ideas && data.ideas`, push markers at `snap(times, ep(idea.detected_at))` — circle, color by state (alvo UP / stop DOWN / active GOLD), text `tier score`, skipping `idea?.idea_id`. Markers deduplicated by (time,text).
- [ ] Step 2 verify the dashboard builds: `npm run build` (or `npx vite build`) exit 0.
- [ ] Step 3 commit `feat(ui): idea markers layer on the ICT chart`.

### Task 3: Suite + commit
- [ ] `py -3.14 -m pytest -q` all pass; commit fixups.
