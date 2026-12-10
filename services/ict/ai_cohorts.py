"""Shared financial population. Legacy data stays queryable, never relabelled."""
from __future__ import annotations

import math

import config

STAGES = frozenset({"armada", "na_zona"})


def select_rows(rows: list[dict], *, models: set[str], cohort_id: str) -> list[dict]:
    from services.ai.drex_adapter import review_version
    versions = {m: {review_version()} if m.startswith("drex-") else {"ict-review-v2", "ict-review-v3"} for m in models}
    ordered = sorted(rows, key=lambda r: (r.get("created_at_epoch") or 0, str(r.get("review_id") or "")), reverse=True)
    seen, selected = set(), []
    for row in ordered:
        if (row.get("model") not in models or row.get("cohort_id") != cohort_id
                or row.get("review_stage") not in STAGES
                or row.get("prompt_version") not in versions[row["model"]]
                or row.get("status", "valid") != "valid" or not row.get("idea_id")):
            continue
        dispatch = row.get("dispatch_started_at_epoch")
        if (row.get("prospective_eligible") not in (True, 1)
                or not isinstance(dispatch, (int, float)) or isinstance(dispatch, bool)
                or not math.isfinite(dispatch) or dispatch <= 0):
            continue
        key = tuple(row.get(k) for k in ("idea_id", "model", "prompt_version", "review_stage", "cohort_id"))
        if key not in seen:
            seen.add(key)
            selected.append(row)
    return selected


def financial_projection(store, *, models=None, cohort_id=None) -> dict:
    from services.ict import shadow
    from services.ai import settings
    names = set(config.ICT_AI_MODELS if models is None else models)
    excluded = {str(m).lower() for m in getattr(config, "ICT_AI_REMOVED_ARMS", ())}
    names = {m for m in names if not settings.is_removed_model(m) and str(m).strip().lower() not in excluded}
    cohort = config.ICT_AI_COHORT_ID if cohort_id is None else cohort_id
    rows = select_rows(store.ai_reviews_for_training(None, models=names, cohort_id=cohort), models=names, cohort_id=cohort)
    report = shadow.shadow_report(rows, min_labelled=config.ICT_SHADOW_MIN_LABELLED)
    paired = shadow.paired_v2v3(rows)
    decision = shadow.promotion_decision(report, paired, min_labelled=config.ICT_SHADOW_MIN_LABELLED,
                                         min_paired=config.ICT_SHADOW_MIN_PAIRED,
                                         paired_models={m for m in names if not m.startswith("drex-")})
    return {"cohort_id": cohort, "rows": rows, "shadow": report, "paired_v2v3": paired,
            "promotion": decision, "sample_unit": "idea/model/prompt/stage/cohort", "complete": True}
