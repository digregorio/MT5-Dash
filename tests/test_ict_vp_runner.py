"""On-demand, bounded and resumable value-profile diagnostic runs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import pytest

import config
from services.ict import alert_worker as aw
from services.ict import backfill
from services.ict import vp_observations
from services.ict.vp_runner import RunConflictError, request_run, run_chunk
from services.storage.sqlite_store import SQLiteStore


DETECTED = datetime(2026, 3, 20, 19, 15)  # server UTC+2
SESSION_START_SERVER = datetime(2026, 3, 18, 23, 0)


def _symbol_config(expected_m15_bars=4):
    return {"GOLD.pro": {"price_step": 1.0, "expected_m15_bars": expected_m15_bars}}


def _idea(idea_id, *, source="live", detected_at=DETECTED):
    resolved_at = "2026-03-20T20:00:00"
    return {
        "schema_version": 1,
        "idea_id": idea_id,
        "setup_id": f"setup-{idea_id}",
        "source": source,
        "symbol": "GOLD.pro",
        "canonical_symbol": "XAUUSD",
        "timeframe": "M15",
        "direction": "long",
        "state": "alvo",
        "tracking": False,
        "score": 80,
        "tier": "A",
        "detected_at": detected_at.isoformat(),
        "zone": {"zone_id": f"zone-{idea_id}", "kind": "OB", "top": 1.5, "bottom": 0.5, "ce": 1.0},
        "levels": {"entry_ref": 1.5, "stop": 0.25, "target": 4.0, "atr": 0.5},
        "sweep": {"pool": "PDL", "price": 2.75, "extreme": 2.95, "time": "2026-03-20T18:00:00"},
        "features": {"rr": 4.0, "unchanged": True},
        "outcome": "alvo",
        "result_r": 2.0,
        "resolved_at": resolved_at,
        "trade": {"status": "alvo", "at": resolved_at, "rr": 3.0},
        "limit_outcome": "stop",
        "limit_r": -1.0,
        "limit_trade": {"status": "stop", "at": resolved_at, "rr": 2.0},
    }


def _bar(minutes, low, high, close, volume):
    return {
        "time": (SESSION_START_SERVER + timedelta(minutes=minutes)).isoformat(),
        "open": close,
        "low": low,
        "high": high,
        "close": close,
        "tick_volume": volume,
    }


def _bars():
    return [
        _bar(0, 0.0, 3.0, 1.5, 12.0),
        _bar(15, 1.0, 2.0, 1.5, 2.0),
        _bar(30, 3.0, 4.0, 3.5, 1.0),
        _bar(24 * 60 - 15, 4.0, 4.0, 4.0, 0.0),
    ]


def _configure(monkeypatch, *, symbols=None, min_coverage=0.90, max_bins=512):
    monkeypatch.setattr(config, "ICT_VP_DIAGNOSTIC_ENABLED", True)
    monkeypatch.setattr(config, "ICT_VP_DIAGNOSTIC_MAX_SECONDS", 2.0)
    monkeypatch.setattr(config, "ICT_VP_MIN_COVERAGE", min_coverage)
    monkeypatch.setattr(config, "ICT_VP_MAX_BINS", max_bins)
    monkeypatch.setattr(
        config, "ICT_VP_SYMBOLS", json.dumps(_symbol_config() if symbols is None else symbols),
    )
    monkeypatch.setattr(config, "MT5_SERVER_UTC_OFFSET_HOURS", 2.0)


def _store(tmp_path, monkeypatch, *, idea_ids=("idea-b", "idea-a"), symbols=None):
    _configure(monkeypatch, symbols=symbols)
    store = SQLiteStore(tmp_path / "vp-runner.sqlite")
    store.upsert_ideas([_idea(idea_id) for idea_id in idea_ids])
    store.upsert_bars("GOLD.pro", "M15", _bars(), keep=0)
    return store


def _request(store):
    return request_run(store, days=10000, sources=("live",))


def _request_at(store, monkeypatch, cutoff, *, days=1, sources=("live",)):
    import services.ict.vp_runner as runner

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cutoff.replace(tzinfo=None) if tz is None else cutoff.astimezone(tz)

    monkeypatch.setattr(runner, "datetime", FixedDateTime)
    return request_run(store, days=days, sources=sources)


def _detected_server(utc, offset):
    return (utc + timedelta(hours=offset)).replace(tzinfo=None).isoformat(timespec="seconds")


def _cap_idea_reads(monkeypatch, store, size):
    import services.ict.vp_runner as runner

    monkeypatch.setattr(runner, "_IDEA_BATCH_SIZE", size, raising=False)
    original = store.list_ideas
    calls = []

    def capped(*args, **kwargs):
        requested = kwargs["limit"]
        kwargs["limit"] = min(requested, size)
        rows = original(*args, **kwargs)
        calls.append({"requested": requested, "rows": rows})
        return rows

    monkeypatch.setattr(store, "list_ideas", capped)
    return calls


class _FakeClock:
    def __init__(self, *values):
        self._values = values
        self._index = 0

    def __call__(self):
        value = self._values[min(self._index, len(self._values) - 1)]
        self._index += 1
        return value


def test_runner_does_no_profile_work_until_a_run_is_queued(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "empty.sqlite")
    monkeypatch.setattr(store, "get_idea", lambda *_: (_ for _ in ()).throw(AssertionError("idea read")))
    monkeypatch.setattr(store, "list_bars", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("bar read")))
    import services.ict.vp_runner as runner
    monkeypatch.setattr(runner, "summarize_run", lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("metrics")))

    assert run_chunk(store) is None
    assert store.list_vp_runs() == []


def test_runner_empty_symbol_config_excludes_instead_of_computing_profiles(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, symbols={})
    monkeypatch.setattr(
        vp_observations, "build_session_profile",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("profile computation")),
    )
    run = _request(store)

    result = run_chunk(store, max_seconds=30)

    assert result["run_id"] == run["run_id"]
    assert result["status"] == "completed"
    assert (result["total"], result["processed"], result["included"], result["excluded"], result["failed"]) == (2, 2, 0, 2, 0)
    observations = store.list_vp_observations(run["run_id"], limit=10)
    assert len(observations) == 2
    assert {row["exclusion_reason"] for row in observations} == {"missing_symbol_config"}
    assert result["summary"]["partial"] is False


def test_runner_request_freezes_sorted_ids_cutoff_and_configuration(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    original_profile = vp_observations.build_session_profile
    monkeypatch.setattr(
        vp_observations, "build_session_profile",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("POST computed a profile")),
    )

    queued = _request(store)
    monkeypatch.setattr(vp_observations, "build_session_profile", original_profile)
    store.upsert_ideas([_idea("idea-late")])
    monkeypatch.setattr(config, "ICT_VP_SYMBOLS", "{}")
    with pytest.raises(RunConflictError):
        _request(store)

    assert queued["status"] == "queued"
    assert queued["idea_ids"] == ["idea-a", "idea-b"]
    assert queued["total"] == 2
    assert queued["days"] == 10000 and queued["sources"] == ["live"]
    assert datetime.fromisoformat(queued["cutoff_at"].replace("Z", "+00:00")).tzinfo is not None
    assert queued["processed"] == queued["included"] == queued["excluded"] == queued["failed"] == 0

    result = run_chunk(store, max_seconds=30)
    assert result["status"] == "completed"
    assert result["idea_ids"] == ["idea-a", "idea-b"] and result["total"] == 2
    assert result["included"] == 2  # the valid configuration was frozen at queue time
    assert store.get_vp_observation(queued["run_id"], "idea-late") is None


@pytest.mark.parametrize("offset", [2.0, -5.0])
def test_runner_request_normalizes_naive_detection_at_lower_and_upper_bounds(tmp_path, monkeypatch, offset):
    _configure(monkeypatch)
    monkeypatch.setattr(config, "MT5_SERVER_UTC_OFFSET_HOURS", offset)
    store = SQLiteStore(tmp_path / "boundaries.sqlite")
    cutoff = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    since = cutoff - timedelta(days=1)
    cases = [
        ("lower-outside", since - timedelta(seconds=1)),
        ("lower-exact", since),
        ("upper-inside", cutoff - timedelta(seconds=1)),
        ("upper-exact", cutoff),
    ]
    ideas = []
    for idea_id, detected_utc in cases:
        idea = _idea(idea_id)
        idea["detected_at"] = _detected_server(detected_utc, offset)
        ideas.append(idea)
    store.upsert_ideas(ideas)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["lower-exact", "upper-inside"]
    assert queued["total"] == 2


def test_runner_request_normalizes_mixed_detection_suffixes_before_filtering(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "mixed-formats.sqlite")
    cutoff = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    since = cutoff - timedelta(days=1)
    cases = [
        ("mixed-z-inside", cutoff - timedelta(minutes=5), True),
        ("mixed-positive-inside", cutoff - timedelta(minutes=5), True),
        ("mixed-negative-lower", since, True),
        ("mixed-positive-cutoff", cutoff, False),
        ("mixed-z-cutoff", cutoff, False),
        ("mixed-negative-before-lower", since - timedelta(seconds=1), False),
    ]
    ideas = []
    for index, (idea_id, detected_utc, _eligible) in enumerate(cases):
        idea = _idea(idea_id)
        if index == 0 or index == 4:
            idea["detected_at"] = detected_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
        elif index in (1, 3):
            idea["detected_at"] = detected_utc.astimezone(timezone(timedelta(hours=2))).isoformat(timespec="seconds")
        else:
            idea["detected_at"] = detected_utc.astimezone(timezone(timedelta(hours=-5))).isoformat(timespec="seconds")
        ideas.append(idea)
    store.upsert_ideas(ideas)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["mixed-negative-lower", "mixed-positive-inside", "mixed-z-inside"]


def test_runner_request_applies_dst_offset_change_at_upper_bound(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "dst-upper.sqlite")
    cutoff = datetime(2026, 3, 29, 0, 30, tzinfo=timezone.utc)
    cases = [
        ("dst-before", "2026-03-29T01:45:00"),
        ("dst-after-inside", "2026-03-29T03:15:00"),
        ("dst-upper-exact", "2026-03-29T03:30:00"),
        ("dst-after-outside", "2026-03-29T03:31:00"),
    ]
    ideas = []
    for idea_id, detected_at in cases:
        idea = _idea(idea_id)
        idea["detected_at"] = detected_at
        ideas.append(idea)
    store.upsert_ideas(ideas)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["dst-after-inside", "dst-before"]


def test_runner_request_applies_dst_offset_change_at_lower_bound(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "dst-lower.sqlite")
    cutoff = datetime(2026, 3, 30, 0, 30, tzinfo=timezone.utc)
    cases = [
        ("dst-lower-before", "2026-03-29T03:15:00"),
        ("dst-lower-exact", "2026-03-29T03:30:00"),
        ("dst-lower-after", "2026-03-29T03:45:00"),
        ("dst-winter-before", "2026-03-29T01:45:00"),
    ]
    ideas = []
    for idea_id, detected_at in cases:
        idea = _idea(idea_id)
        idea["detected_at"] = detected_at
        ideas.append(idea)
    store.upsert_ideas(ideas)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["dst-lower-after", "dst-lower-exact"]


def test_runner_request_paginates_past_older_ineligible_history(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "paginated-history.sqlite")
    cutoff = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    ideas = []
    for index in range(5):
        idea = _idea(f"older-{index}")
        idea["detected_at"] = f"2020-01-{index + 1:02d}T12:00:00"
        ideas.append(idea)
    for idea_id, detected_utc in [
        ("newer-a", cutoff - timedelta(minutes=5)),
        ("newer-b", cutoff - timedelta(days=1)),
    ]:
        idea = _idea(idea_id)
        idea["detected_at"] = _detected_server(detected_utc, 2.0)
        ideas.append(idea)
    store.upsert_ideas(ideas)
    calls = _cap_idea_reads(monkeypatch, store, 2)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["newer-a", "newer-b"]
    assert len(calls) > 1
    assert {call["requested"] for call in calls} == {2}
    assert all(len(call["rows"]) <= 2 for call in calls)


def test_runner_request_cursor_handles_repeated_mixed_null_timestamps_and_sources(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "paginated-cursors.sqlite")
    cutoff = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    fixtures = [
        ("null-a", "live", None),
        ("null-b", "live", None),
        ("empty-a", "live", ""),
        ("empty-b", "live", ""),
        ("repeat-a", "live", "2020-01-01T12:00:00"),
        ("repeat-b", "live", "2020-01-01T12:00:00"),
        ("repeat-c", "live", "2020-01-01T12:00:00"),
        ("malformed-a", "live", "not-a-time"),
        ("malformed-b", "live", "not-a-time"),
        ("eligible-a", "live", "2026-01-15T13:55:00"),
        ("eligible-b", "live", "2026-01-15T13:55:00"),
        ("eligible-c", "live", "2026-01-15T13:55:00"),
        ("replay-null", "replay", None),
        ("replay-old", "replay", "2020-01-01T12:00:00"),
        ("replay-eligible", "replay", "2026-01-15T11:55:00Z"),
    ]
    ideas = []
    for idea_id, source, detected_at in fixtures:
        idea = _idea(idea_id, source=source)
        idea["detected_at"] = detected_at
        ideas.append(idea)
    store.upsert_ideas(ideas)
    calls = _cap_idea_reads(monkeypatch, store, 1)

    queued = _request_at(store, monkeypatch, cutoff, sources=("live", "replay"))

    assert queued["idea_ids"] == ["eligible-a", "eligible-b", "eligible-c", "replay-eligible"]
    assert len(queued["idea_ids"]) == len(set(queued["idea_ids"]))
    seen_by_source = {"live": [], "replay": []}
    for call in calls:
        for row in call["rows"]:
            seen_by_source[row["source"]].append(row["idea_id"])
    expected = {source: {idea_id for idea_id, row_source, _ in fixtures if row_source == source} for source in seen_by_source}
    for source, seen in seen_by_source.items():
        assert len(seen) == len(set(seen))
        assert set(seen) == expected[source]
    assert {call["requested"] for call in calls} == {1}


def test_runner_request_cursor_uses_sqlite_text_for_boolean_timestamp(tmp_path, monkeypatch):
    _configure(monkeypatch)
    store = SQLiteStore(tmp_path / "paginated-sqlite-types.sqlite")
    cutoff = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    fixtures = [
        ("malformed-bool", True),
        ("eligible-later", "2026-01-15T13:55:00"),
        ("eligible-last", "2026-01-15T13:56:00"),
    ]
    ideas = []
    for idea_id, detected_at in fixtures:
        idea = _idea(idea_id)
        idea["detected_at"] = detected_at
        ideas.append(idea)
    store.upsert_ideas(ideas)
    calls = _cap_idea_reads(monkeypatch, store, 1)

    queued = _request_at(store, monkeypatch, cutoff)

    assert queued["idea_ids"] == ["eligible-last", "eligible-later"]
    assert "malformed-bool" not in queued["idea_ids"]
    seen = [row["idea_id"] for call in calls for row in call["rows"]]
    assert len(seen) == len(set(seen))
    assert set(seen) == {idea_id for idea_id, _ in fixtures}
    assert {call["requested"] for call in calls} == {1}


def test_runner_persists_each_observation_and_finalizes_with_1000_bootstraps(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    outside = _idea("idea-b")
    outside["zone"].update(top=10.5, bottom=9.5, ce=10.0)
    store.upsert_ideas([outside])
    run = _request(store)
    import services.ict.vp_runner as runner
    real_summarize = runner.summarize_run
    final_flags = []
    monkeypatch.setattr(runner, "summarize_run", lambda rows, *, final: final_flags.append(final) or real_summarize(rows, final=final))

    result = run_chunk(store, max_seconds=30)

    assert final_flags == [False, True]
    assert result["status"] == "completed"
    assert (result["processed"], result["included"], result["excluded"], result["failed"]) == (2, 2, 0, 0)
    assert result["summary"]["partial"] is False
    bootstrap = result["summary"]["cohorts"]["live"]["limit"]["bootstrap"]
    assert bootstrap["requested"] == 1000
    assert bootstrap["valid"] == 1000
    assert bootstrap["seed"] == 20261202
    assert result["summary"]["cohorts"]["live"]["limit"]["delta_ci95"] is not None
    assert store.count_vp_observations(run["run_id"], status="included") == 2
    assert store.get_idea("idea-a")["features"] == {"rr": 4.0, "unchanged": True}


def test_runner_budget_checkpoint_resumes_next_id_after_restart(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    run = _request(store)
    import services.ict.vp_runner as runner
    original_builder = runner.build_observation
    built_ids = []
    monkeypatch.setattr(
        runner, "build_observation",
        lambda run, idea, *args, **kwargs: built_ids.append(idea["idea_id"]) or original_builder(run, idea, *args, **kwargs),
    )

    first = run_chunk(store, max_seconds=2.0, clock=_FakeClock(0.0, 0.0, 2.0))

    assert first["status"] == "running"
    assert first["processed"] == 1 and first["total"] == 2
    assert first["current_idea_id"] == "idea-b"
    assert first["summary"]["partial"] is True
    assert first["summary"]["coverage"]["total"] == 1
    assert store.get_vp_observation(run["run_id"], "idea-a")["status"] == "included"
    assert store.get_vp_observation(run["run_id"], "idea-b") is None

    # run_chunk has no in-memory queue: this second invocation is the restart path.
    second = run_chunk(store, max_seconds=2.0, clock=_FakeClock(0.0, 0.0, 0.0))

    assert second["status"] == "completed"
    assert second["processed"] == 2 and second["total"] == 2
    assert built_ids == ["idea-a", "idea-b"]
    assert second["summary"]["partial"] is False


def test_runner_exhausted_budget_defers_final_bootstrap_to_next_chunk(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))
    run = _request(store)
    import services.ict.vp_runner as runner
    real_summarize = runner.summarize_run
    final_flags = []
    monkeypatch.setattr(runner, "summarize_run", lambda rows, *, final: final_flags.append(final) or real_summarize(rows, final=final))

    first = run_chunk(store, max_seconds=2.0, clock=_FakeClock(0.0, 0.0, 2.0))

    assert first["status"] == "running"
    assert first["processed"] == 1
    assert first["summary"]["partial"] is True
    assert final_flags == [False]

    second = run_chunk(store, max_seconds=2.0, clock=_FakeClock(0.0, 0.0))

    assert second["status"] == "completed"
    assert second["summary"]["partial"] is False
    assert final_flags == [False, False, True]
    assert store.count_vp_observations(run["run_id"]) == 1


def test_runner_item_error_is_excluded_and_run_completes_with_errors(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    run = _request(store)
    import services.ict.vp_runner as runner
    original_builder = runner.build_observation

    def fail_first(run, idea, *args, **kwargs):
        if idea["idea_id"] == "idea-a":
            raise ValueError("bad cached row")
        return original_builder(run, idea, *args, **kwargs)

    monkeypatch.setattr(runner, "build_observation", fail_first)
    result = run_chunk(store, max_seconds=30)

    assert result["status"] == "completed_with_errors"
    assert (result["processed"], result["included"], result["excluded"], result["failed"]) == (2, 1, 1, 1)
    failed = store.get_vp_observation(run["run_id"], "idea-a")
    assert failed["status"] == "excluded" and failed["exclusion_reason"] == "processing_error"
    assert failed["profile"] is None and failed["diagnostics"] is None
    assert result["summary"]["exclusions"]["processing_error"] == 1
    assert result["summary"]["partial"] is False


def test_runner_fatal_error_marks_failed_and_keeps_last_valid_summary(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    run = _request(store)
    first = run_chunk(store, max_seconds=2.0, clock=_FakeClock(0.0, 0.0, 2.0))
    last_valid = first["summary"]
    import services.ict.vp_runner as runner
    monkeypatch.setattr(runner, "summarize_run", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("metrics boom")))

    failed = run_chunk(store, max_seconds=30)

    assert failed["run_id"] == run["run_id"]
    assert failed["status"] == "failed"
    assert "metrics boom" in failed["error"]
    assert failed["summary"] == last_valid
    assert failed["summary"]["partial"] is True


def test_runner_reuses_profiles_and_loads_m15_once_per_symbol_per_chunk(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    original_profile = vp_observations.build_session_profile
    profile_calls = []
    monkeypatch.setattr(
        vp_observations, "build_session_profile",
        lambda *args, **kwargs: profile_calls.append(1) or original_profile(*args, **kwargs),
    )
    original_list_bars = store.list_bars
    bar_calls = []
    monkeypatch.setattr(
        store, "list_bars",
        lambda symbol, timeframe, limit=2000: bar_calls.append((symbol, timeframe)) or original_list_bars(symbol, timeframe, limit),
    )

    first = run_chunk(store, max_seconds=30)  # no queued run: no cache reads
    assert first is None and profile_calls == [] and bar_calls == []
    _request(store)
    completed = run_chunk(store, max_seconds=30)

    assert completed["included"] == 2
    assert len(profile_calls) == 1  # both ideas share one canonical symbol/session/profile
    assert bar_calls == [("GOLD.pro", "M15")]

    _request(store)
    repeated = run_chunk(store, max_seconds=30)
    assert repeated["included"] == 2
    assert len(profile_calls) == 1  # the second run reuses the immutable persisted profile
    assert bar_calls == [("GOLD.pro", "M15"), ("GOLD.pro", "M15")]


def test_runner_changed_expected_bars_recomputes_without_overwriting_old_profile(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))
    first_run = _request(store)
    first = run_chunk(store, max_seconds=30)
    first_observation = store.get_vp_observation(first_run["run_id"], "idea-a")
    first_profile_id = first_observation["profile_id"]
    first_profile = store.find_vp_profile(first_profile_id)
    assert first["included"] == 1 and first_profile["expected_bars"] == 4

    monkeypatch.setattr(config, "ICT_VP_SYMBOLS", json.dumps(_symbol_config(5)))
    second_run = _request(store)
    second = run_chunk(store, max_seconds=30)

    second_observation = store.get_vp_observation(second_run["run_id"], "idea-a")
    assert second["run_id"] != first["run_id"]
    assert second_observation["status"] == "excluded"
    assert second_observation["exclusion_reason"] == "insufficient_coverage"
    assert second_observation["profile"] is None
    assert store.find_vp_profile(first_profile_id) == first_profile
    assert store.get_vp_observation(first_run["run_id"], "idea-a") == first_observation


def test_runner_invalid_expected_bars_is_excluded_even_with_cached_profile(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))
    first_run = _request(store)
    run_chunk(store, max_seconds=30)
    first_observation = store.get_vp_observation(first_run["run_id"], "idea-a")
    first_profile_id = first_observation["profile_id"]
    first_profile = store.find_vp_profile(first_profile_id)

    monkeypatch.setattr(config, "ICT_VP_SYMBOLS", json.dumps(_symbol_config(0)))
    second_run = _request(store)
    second = run_chunk(store, max_seconds=30)

    second_observation = store.get_vp_observation(second_run["run_id"], "idea-a")
    assert second["run_id"] != first_run["run_id"]
    assert second_observation["status"] == "excluded"
    assert second_observation["exclusion_reason"] == "invalid_symbol_config"
    assert second_observation["profile"] is None
    assert store.find_vp_profile(first_profile_id) == first_profile
    assert store.get_vp_observation(first_run["run_id"], "idea-a") == first_observation


@pytest.mark.parametrize(
    ("min_coverage", "max_bins", "expected_bars", "status", "reason"),
    [
        (0.75, 512, 5, "included", None),
        (0.90, 2, 4, "excluded", "too_many_bins"),
    ],
)
def test_runner_uses_frozen_coverage_and_bin_limits(
    tmp_path, monkeypatch, min_coverage, max_bins, expected_bars, status, reason,
):
    _configure(
        monkeypatch, symbols=_symbol_config(expected_bars),
        min_coverage=min_coverage, max_bins=max_bins,
    )
    store = SQLiteStore(tmp_path / "limits.sqlite")
    store.upsert_ideas([_idea("idea-a")])
    store.upsert_bars("GOLD.pro", "M15", _bars(), keep=0)
    run = _request(store)

    completed = run_chunk(store, max_seconds=30)

    observation = store.get_vp_observation(run["run_id"], "idea-a")
    assert observation["status"] == status
    assert observation["exclusion_reason"] == reason


def test_runner_prunes_only_terminal_runs_beyond_twenty(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))
    for index in range(20):
        store.create_vp_run({
            "run_id": f"terminal-{index:02d}", "status": "completed",
            "created_at": f"2026-01-{index + 1:02d}T00:00:00",
        })

    _request(store)
    run_chunk(store, max_seconds=30)
    runs = store.list_vp_runs(limit=30)

    assert len(runs) == 20
    assert store.get_vp_run("terminal-00") is None
    assert all(run["status"] in {"completed", "completed_with_errors", "failed"} for run in runs)


def test_runner_prunes_terminal_runs_after_fatal_failure(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))
    for index in range(20):
        store.create_vp_run({
            "run_id": f"terminal-{index:02d}", "status": "completed",
            "created_at": f"2026-01-{index + 1:02d}T00:00:00",
        })
    queued = _request(store)
    import services.ict.vp_runner as runner
    monkeypatch.setattr(runner, "summarize_run", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("fatal retention")))

    failed = run_chunk(store, max_seconds=30)
    runs = store.list_vp_runs(limit=30)

    assert failed["status"] == "failed"
    assert failed["error"] == "fatal retention"
    assert len(runs) == 20
    assert store.get_vp_run("terminal-00") is None
    assert store.get_vp_run(queued["run_id"])["status"] == "failed"


def test_runner_never_trains_replays_or_calls_bridge_or_notifier(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch, idea_ids=("idea-a",))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("forbidden operational side effect")

    monkeypatch.setattr(aw, "train_models", forbidden)
    monkeypatch.setattr(backfill, "replay_symbol", forbidden)
    monkeypatch.setattr(aw.OperationalBridge, "read_snapshot", forbidden)
    monkeypatch.setattr(aw.OperationalBridge, "submit_command", forbidden)
    monkeypatch.setattr(aw.IctNotifier, "notify", forbidden)

    _request(store)
    result = run_chunk(store, max_seconds=30)

    assert result["status"] == "completed"
    assert result["included"] == 1
