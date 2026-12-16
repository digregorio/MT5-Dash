"""Task 4 (plano G1-G3): replay E0 em tres vias, artefatos e manifesto.

Somente sintetico: oraculo FALSO em ``tmp_path`` (aceita ``--data-dir`` /
``--output-dir`` e escreve rows/report canned), CSVs sinteticos e repo git
temporario em ``tmp_path``. Nenhum CSV real, nenhum oraculo real.
"""
from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

from services.orb_research.contracts import ASSET_STEMS, TemporalEvidence
from services.orb_research.datasets import sha256_file
from services.orb_research.events import E0Row
from services.research.contracts import ResearchError


# ---------------------------------------------------------------------------
# Builders sinteticos
# ---------------------------------------------------------------------------


def _base_row(**overrides):
    row = {
        "asset": "XAUUSD",
        "source_file": "XAUUSD_M1_2024.csv",
        "session_date": "2024-01-02",
        "range_bars": 60,
        "range_complete": True,
        "range_high": 110.0,
        "range_low": 100.0,
        "range_size": 10.0,
        "preopen_break_up": False,
        "preopen_break_down": False,
        "preopen_break": False,
        "trigger": "up",
        "trigger_time_ny": "2024-01-02 09:45:00",
        "opposite_reached": True,
        "opposite_time_ny": "2024-01-02 10:15:00",
        "time_to_opposite_minutes": 30,
        "post_bars": 390,
        "post_unique_minutes": 390,
        "post_last_minute_ny": 959,
        "window_reaches_15_59": True,
        "post_both_bars": 0,
    }
    row.update(overrides)
    return row


def _second_row(**overrides):
    base = _base_row(
        session_date="2024-01-03",
        trigger="down",
        trigger_time_ny="2024-01-03 10:00:00",
        opposite_reached=False,
        opposite_time_ny=None,
        time_to_opposite_minutes=None,
        range_high=120.0,
        range_size=20.0,
    )
    base.update(overrides)
    return base


def _report(summaries=None, **overrides):
    report = {
        "generated_utc": "2026-01-01T00:00:00+00:00",
        "timezone_input": "UTC+0, no DST, per synthetic export metadata",
        "strategy_timezone": "America/New_York",
        "protocol": {
            "range_ny": "[08:12, 09:12)",
            "first_break_ny": "first strict high > range_high or low < range_low at [09:30, 16:00)",
        },
        "files": [{"asset": "XAUUSD", "rows": 2, "sha256": "synthetic"}],
        "summaries": summaries
        if summaries is not None
        else {
            "XAUUSD": {
                "observed_session_dates": 2,
                "range_complete_days": 2,
                "evaluation_eligible_days": 2,
                "triggered_days": 2,
                "opposite_reached_days": 1,
                "opposite_rate_all_triggers": 0.5,
            }
        },
        "outputs": {"daily_event_rows": "/synthetic/preserved/daily_event_rows.csv"},
    }
    report.update(overrides)
    return report


def _write_preserved(preserved_dir: Path, rows, report) -> Path:
    preserved_dir.mkdir(parents=True, exist_ok=True)
    rows_path = preserved_dir / "daily_event_rows.csv"
    # Replica a escrita do oraculo: DictWriter com fieldnames ordenadas.
    fieldnames = sorted({k for r in rows for k in r})
    with rows_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    (preserved_dir / "report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    return preserved_dir


def _write_fake_oracle(script_path: Path, rows, report) -> Path:
    """Script-oraculo falso: aceita --data-dir/--output-dir, escreve canned."""
    script_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({k for r in rows for k in r})
    script = (
        "import argparse, csv, json\n"
        "from pathlib import Path\n"
        f"ROWS = {rows!r}\n"
        f"REPORT = {report!r}\n"
        f"FIELDNAMES = {fieldnames!r}\n"
        "def main():\n"
        "    p = argparse.ArgumentParser()\n"
        "    p.add_argument('--data-dir', type=Path, required=True)\n"
        "    p.add_argument('--output-dir', type=Path, required=True)\n"
        "    a = p.parse_args()\n"
        "    a.output_dir.mkdir(parents=True, exist_ok=True)\n"
        "    with (a.output_dir / 'daily_event_rows.csv').open('w', newline='', encoding='utf-8') as h:\n"
        "        w = csv.DictWriter(h, fieldnames=FIELDNAMES)\n"
        "        w.writeheader()\n"
        "        w.writerows(ROWS)\n"
        "    rep = dict(REPORT)\n"
        "    rep['outputs'] = {'daily_event_rows': str(a.output_dir / 'daily_event_rows.csv')}\n"
        "    (a.output_dir / 'report.json').write_text(json.dumps(rep, indent=2), encoding='utf-8')\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    script_path.write_text(script, encoding="utf-8")
    return script_path


def _reexec_dir(tmp_path: Path, rows, report, name="reexec"):
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", rows, report)
    from services.orb_research.replay import run_oracle_reexec

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_path / name
    report_out, rows_out = run_oracle_reexec(oracle, data_dir, out_dir)
    return out_dir, report_out, rows_out


# ---------------------------------------------------------------------------
# artifacts.write_artifact
# ---------------------------------------------------------------------------


def test_write_artifact_idempotent_same_hash(tmp_path):
    from services.orb_research.artifacts import write_artifact

    path = tmp_path / "sub" / "report.json"
    first = write_artifact(path, b'{"a": 1}')
    assert first == path
    assert path.read_bytes() == b'{"a": 1}'
    second = write_artifact(path, b'{"a": 1}')
    assert second == path
    assert path.read_bytes() == b'{"a": 1}'


def test_write_artifact_conflict_different_hash_never_overwrites(tmp_path):
    from services.orb_research.artifacts import write_artifact

    path = tmp_path / "report.json"
    write_artifact(path, b"original")
    with pytest.raises(ResearchError) as excinfo:
        write_artifact(path, b"different")
    assert excinfo.value.code == "artifact_conflict"
    assert path.read_bytes() == b"original"


@pytest.mark.parametrize("bad_content", ["text", {"a": 1}, 123, None])
def test_write_artifact_non_bytes_raises_type_error(tmp_path, bad_content):
    # C2/minor (iii): tipo errado e TypeError, nunca artifact_conflict.
    from services.orb_research.artifacts import write_artifact

    path = tmp_path / "report.json"
    with pytest.raises(TypeError):
        write_artifact(path, bad_content)  # type: ignore[arg-type]
    assert not path.exists()


def test_write_artifact_directory_target_raises_research_error(tmp_path):
    # Minor (iii): alvo diretorio e erro tratado documentado --
    # ResearchError('artifact_conflict'), sem tocar no diretorio.
    from services.orb_research.artifacts import write_artifact

    target = tmp_path / "adir"
    target.mkdir()
    with pytest.raises(ResearchError) as excinfo:
        write_artifact(target, b"data")
    assert excinfo.value.code == "artifact_conflict"
    assert target.is_dir()


# ---------------------------------------------------------------------------
# parse_daily_rows / compare_rows / compare_reports
# ---------------------------------------------------------------------------


def test_parse_daily_rows_types_int_float_bool_none_str(tmp_path):
    from services.orb_research.replay import parse_daily_rows

    rows = [_base_row(), _second_row()]
    preserved = _write_preserved(tmp_path / "preserved", rows, _report())
    parsed = parse_daily_rows(preserved / "daily_event_rows.csv")
    by_date = {r["session_date"]: r for r in parsed}
    first = by_date["2024-01-02"]
    assert first["range_bars"] == 60 and isinstance(first["range_bars"], int)
    assert first["range_high"] == 110.0 and isinstance(first["range_high"], float)
    assert first["range_complete"] is True
    assert first["window_reaches_15_59"] is True
    assert first["trigger"] == "up"
    second = by_date["2024-01-03"]
    assert second["opposite_reached"] is False
    assert second["opposite_time_ny"] is None
    assert second["time_to_opposite_minutes"] is None


def test_compare_rows_tolerance_accepts_1e13():
    from services.orb_research.replay import compare_rows

    a = [_base_row()]
    b = [_base_row(range_high=110.0 + 1e-13, range_size=10.0)]
    assert compare_rows(a, b, tol=1e-12).equal


def test_compare_rows_tolerance_rejects_1e10():
    from services.orb_research.replay import compare_rows

    a = [_base_row()]
    b = [_base_row(range_high=110.0 + 1e-10)]
    report = compare_rows(a, b, tol=1e-12)
    assert not report.equal
    assert report.differences


def test_compare_rows_ints_and_states_exact():
    from services.orb_research.replay import compare_rows

    assert not compare_rows([_base_row()], [_base_row(range_bars=61)]).equal
    assert not compare_rows([_base_row()], [_base_row(trigger="down")]).equal
    assert not compare_rows(
        [_base_row()], [_base_row(range_complete=False)]
    ).equal
    assert not compare_rows(
        [_base_row()], [_base_row(post_bars=391)]
    ).equal


def test_compare_rows_keyed_by_asset_and_date():
    from services.orb_research.replay import compare_rows

    a = [_base_row(), _second_row()]
    # Ordem invertida nao e divergencia: chave (asset, session_date).
    assert compare_rows(a, list(reversed(a))).equal
    # Linha extra (nova data) e divergencia.
    extra = _second_row(session_date="2024-01-04")
    assert not compare_rows(a, a + [extra]).equal


def test_compare_rows_mixed_int_float_requires_exact_equality():
    # Minor (i): tolerancia so vale float x float; int x float e exato.
    from services.orb_research.replay import compare_rows

    assert compare_rows([_base_row(range_bars=60)], [_base_row(range_bars=60.0)]).equal
    assert not compare_rows(
        [_base_row(range_bars=60)], [_base_row(range_bars=60.0 + 1e-13)]
    ).equal


def test_compare_rows_duplicate_keys_flagged():
    # Minor (ii): (asset, session_date) duplicado nao pode colapsar no dict.
    from services.orb_research.replay import compare_rows

    row = _base_row()
    assert not compare_rows([row, dict(row)], [dict(row)]).equal
    assert not compare_rows([dict(row)], [row, dict(row)]).equal


def test_compare_reports_excludes_only_named_volatiles():
    from services.orb_research.replay import compare_reports

    a = _report()
    b = _report(
        generated_utc="2099-12-31T23:59:59+00:00",
        outputs={"daily_event_rows": "/some/other/abs/path/daily_event_rows.csv"},
    )
    assert compare_reports(a, b).equal


def test_compare_reports_nonvolatile_differences_flagged():
    from services.orb_research.replay import compare_reports

    a = _report()
    changed_summary = _report(
        summaries={"XAUUSD": {"observed_session_dates": 3, "opposite_rate_all_triggers": 0.5}}
    )
    assert not compare_reports(a, changed_summary).equal
    changed_float = _report(
        summaries={"XAUUSD": {"observed_session_dates": 2, "opposite_rate_all_triggers": 0.5 + 1e-10}}
    )
    assert not compare_reports(a, changed_float).equal
    changed_protocol = _report(protocol={"range_ny": "[09:00, 09:12)"})
    assert not compare_reports(a, changed_protocol).equal


def test_compare_reports_summaries_timestamp_divergence_flagged():
    # C1: strip volatil e SOMENTE na raiz; summaries.X.timestamp diverge.
    from services.orb_research.replay import compare_reports

    a = _report(
        summaries={
            "XAUUSD": {
                "observed_session_dates": 2,
                "timestamp": "2026-01-01T00:00:00+00:00",
            }
        }
    )
    b = _report(
        summaries={
            "XAUUSD": {
                "observed_session_dates": 2,
                "timestamp": "2099-12-31T23:59:59+00:00",
            }
        }
    )
    report = compare_reports(a, b)
    assert not report.equal
    assert any("timestamp" in d for d in report.differences)


def test_compare_reports_mixed_int_float_requires_exact_equality():
    # Minor (i) em reports: int x float exato (60==60.0; 60!=60.0+1e-13).
    from services.orb_research.replay import compare_reports

    a = _report(summaries={"XAUUSD": {"observed_session_dates": 60}})
    equal_float = _report(summaries={"XAUUSD": {"observed_session_dates": 60.0}})
    off_float = _report(
        summaries={"XAUUSD": {"observed_session_dates": 60.0 + 1e-13}}
    )
    assert compare_reports(a, equal_float).equal
    assert not compare_reports(a, off_float).equal


def test_compare_reports_normalizes_only_exact_files_source_path(tmp_path):
    from services.orb_research.replay import compare_reports

    relative = _report(
        files=[{
            "asset": "XAUUSD",
            "rows": 2,
            "sha256": "synthetic",
            "source_path": "exports/../DATA/NAS100-Equivalent-Export.csv",
        }]
    )
    absolute = _report(
        files=[{
            "asset": "XAUUSD",
            "rows": 2,
            "sha256": "synthetic",
            "source_path": str(tmp_path / "data" / "nas100-equivalent-export.CSV"),
        }]
    )
    assert compare_reports(relative, absolute).equal

    different_basename = _report(
        files=[{
            "asset": "XAUUSD",
            "rows": 2,
            "sha256": "synthetic",
            "source_path": str(tmp_path / "data" / "renamed.csv"),
        }]
    )
    basename_diff = compare_reports(relative, different_basename)
    assert not basename_diff.equal
    assert any("files[0].source_path" in d for d in basename_diff.differences)

    nested_a = _report(summaries={"XAUUSD": {"source_path": "data/export.csv"}})
    nested_b = _report(
        summaries={"XAUUSD": {"source_path": str(tmp_path / "data" / "EXPORT.CSV")}}
    )
    nested_diff = compare_reports(nested_a, nested_b)
    assert not nested_diff.equal
    assert any("summaries.XAUUSD.source_path" in d for d in nested_diff.differences)


# ---------------------------------------------------------------------------
# run_oracle_reexec (oraculo falso)
# ---------------------------------------------------------------------------


def test_run_oracle_reexec_with_fake_oracle(tmp_path):
    rows = [_base_row(), _second_row()]
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", rows, _report())
    from services.orb_research.replay import run_oracle_reexec

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    out_dir = tmp_path / "out"
    report, parsed_rows = run_oracle_reexec(oracle, data_dir, out_dir)
    assert (out_dir / "daily_event_rows.csv").exists()
    assert (out_dir / "report.json").exists()
    assert report["summaries"]["XAUUSD"]["observed_session_dates"] == 2
    assert {r["session_date"] for r in parsed_rows} == {"2024-01-02", "2024-01-03"}
    by_date = {r["session_date"]: r for r in parsed_rows}
    assert by_date["2024-01-02"]["range_high"] == 110.0
    assert by_date["2024-01-02"]["trigger"] == "up"


# ---------------------------------------------------------------------------
# three_way_replay
# ---------------------------------------------------------------------------


def test_three_way_matched_with_e0row_new_rows(tmp_path):
    from services.orb_research.replay import three_way_replay

    preserved_rows = [_base_row(), _second_row()]
    preserved = _write_preserved(tmp_path / "preserved", preserved_rows, _report())
    reexec_out, _, _ = _reexec_dir(tmp_path, preserved_rows, _report())
    # new_rows via E0Row.to_dict (events), campo a campo igual ao preservado.
    new_rows = [
        E0Row(**{k: v for k, v in preserved_rows[0].items()}).to_dict(),
        E0Row(**{k: v for k, v in preserved_rows[1].items()}).to_dict(),
    ]
    result = three_way_replay(preserved, reexec_out, new_rows)
    assert result.status == "matched"
    assert result.preserved_vs_reexec.equal
    assert result.preserved_vs_new.equal
    assert result.new_vs_reexec.equal


def test_three_way_oracle_unreconciled_rows_precedence_over_new_mismatch(tmp_path):
    from services.orb_research.replay import three_way_replay

    preserved_rows = [_base_row(), _second_row()]
    preserved = _write_preserved(tmp_path / "preserved", preserved_rows, _report())
    divergent = [_base_row(trigger="down"), _second_row()]
    reexec_out, _, _ = _reexec_dir(tmp_path, divergent, _report())
    new_rows = [_base_row(trigger="none")]  # novo tambem diverge do reexec
    result = three_way_replay(preserved, reexec_out, new_rows)
    # Precedencia fixa: reexec != preservado prevalece sobre mismatch do novo.
    assert result.status == "oracle_unreconciled"
    assert not result.preserved_vs_reexec.equal
    assert not result.new_vs_reexec.equal


def test_three_way_oracle_unreconciled_aggregates_only(tmp_path):
    from services.orb_research.replay import three_way_replay

    preserved_rows = [_base_row(), _second_row()]
    preserved = _write_preserved(tmp_path / "preserved", preserved_rows, _report())
    different_summary = _report(
        summaries={"XAUUSD": {"observed_session_dates": 99, "opposite_rate_all_triggers": 0.5}}
    )
    reexec_out, _, _ = _reexec_dir(tmp_path, preserved_rows, different_summary)
    new_rows = [dict(r) for r in preserved_rows]  # novo bate com ambos nas linhas
    result = three_way_replay(preserved, reexec_out, new_rows)
    assert result.status == "oracle_unreconciled"
    assert not result.preserved_vs_reexec.equal
    assert result.new_vs_reexec.equal
    assert result.preserved_vs_new.equal


def test_three_way_mismatch_when_only_new_diverges(tmp_path):
    from services.orb_research.replay import three_way_replay

    preserved_rows = [_base_row(), _second_row()]
    preserved = _write_preserved(tmp_path / "preserved", preserved_rows, _report())
    reexec_out, _, _ = _reexec_dir(tmp_path, preserved_rows, _report())
    new_rows = [_base_row(opposite_reached=False), _second_row()]
    result = three_way_replay(preserved, reexec_out, new_rows)
    assert result.status == "mismatch"
    assert result.preserved_vs_reexec.equal
    assert not result.new_vs_reexec.equal
    assert not result.preserved_vs_new.equal


@pytest.mark.parametrize("missing", ["preserved_report", "preserved_rows", "reexec_dir"])
def test_three_way_unavailable_missing_artifact(tmp_path, missing):
    from services.orb_research.replay import three_way_replay

    preserved_rows = [_base_row()]
    preserved = _write_preserved(tmp_path / "preserved", preserved_rows, _report())
    reexec_out, _, _ = _reexec_dir(tmp_path, preserved_rows, _report())
    if missing == "preserved_report":
        (preserved / "report.json").unlink()
    elif missing == "preserved_rows":
        (preserved / "daily_event_rows.csv").unlink()
    else:
        reexec_out = tmp_path / "does-not-exist"
    result = three_way_replay(preserved, reexec_out, [dict(r) for r in preserved_rows])
    assert result.status == "unavailable"


# ---------------------------------------------------------------------------
# Manifesto candidato -> final
# ---------------------------------------------------------------------------


def _write_replay_report(
    path: Path,
    status="matched",
    *,
    csv_files=None,
    oracle=None,
    preserved=None,
) -> Path:
    payload = {"status": status, "differences": {}}
    if csv_files is not None and oracle is not None and preserved is not None:
        from services.orb_research.manifests import build_replay_inputs

        payload["inputs"] = build_replay_inputs(
            csv_files=csv_files, oracle_path=oracle, preserved_dir=preserved
        )
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_temporal_evidence(path: Path, **overrides) -> Path:
    payload = dict(
        doc_hash="synthetic-doc-hash",
        doc_version="v1",
        declares_utc0_no_dst=True,
        time_is_m1_open=True,
        independent_source_id="synthetic-independent-source",
        source_equivalence_predeclared=True,
        match_rate_offset_0=0.99,
        match_rate_offset_minus1=0.90,
        match_rate_offset_plus1=0.91,
        denominator_bars=1000,
        years_used=(2024, 2025),
        min_dst_transitions_per_year=2,
        anchored_assets=("XAUUSD",),
        discriminant="identifiable_event",
        material_superiority_offset=0,
    )
    payload.update(overrides)
    path.write_text(json.dumps(asdict(TemporalEvidence(**payload))), encoding="utf-8")
    return path


def _synthetic_tree(root: Path):
    """CSVs sinteticos (6 ativos), oraculo falso, codigo sintetico, config."""
    root.mkdir(parents=True, exist_ok=True)
    header = (
        "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
    )
    row = "2024.01.02\t08:12:00\t100\t101\t99\t100\t1\t0\t0"
    csv_files = {}
    for asset in ASSET_STEMS:
        path = root / f"{asset}_M1_2024.csv"
        path.write_text(f"{header}\n{row}\n", encoding="utf-8")
        csv_files[asset] = path
    oracle = _write_fake_oracle(root / "fake_oracle.py", [_base_row()], _report())
    code_file = root / "synthetic_code.py"
    code_file.write_text("# synthetic code\n", encoding="utf-8")
    config_path = root / "orb_config.toml"
    config_path.write_text('schema_version = 1\n# synthetic\n', encoding="utf-8")
    preserved = _write_preserved(root / "preserved", [_base_row(), _second_row()], _report())
    replay_report = _write_replay_report(
        root / "replay.json",
        csv_files=csv_files,
        oracle=oracle,
        preserved=preserved,
    )
    return {
        "csv_files": csv_files,
        "oracle_path": oracle,
        "config_path": config_path,
        "code_files": [code_file],
        "preserved_dir": preserved,
        "replay_report_path": replay_report,
    }


def _candidate_manifest(root: Path, **overrides):
    from services.orb_research.manifests import G0_DECISIONS, build_candidate_manifest

    tree = _synthetic_tree(root)
    replay_status = overrides.pop("e0_replay_status", "matched")
    _write_replay_report(
        tree["replay_report_path"],
        status=replay_status,
        csv_files=tree["csv_files"],
        oracle=tree["oracle_path"],
        preserved=tree["preserved_dir"],
    )
    kwargs = {
        "csv_files": tree["csv_files"],
        "oracle_path": tree["oracle_path"],
        "preserved_dir": tree["preserved_dir"],
        "config_path": tree["config_path"],
        "code_files": tree["code_files"],
        "replay_report_path": tree["replay_report_path"],
        "source_clock_status": {asset: "declared_only" for asset in ASSET_STEMS},
        "decisions": G0_DECISIONS,
        "contrasts": [{"contrast_id": f"C{i}"} for i in range(18)],
        "frozen_parameters": {"block_weeks": 4, "replicas": 10000},
    }
    kwargs.update(overrides)
    return build_candidate_manifest(**kwargs), tree


def test_candidate_to_final_manifest_contents(tmp_path):
    from services.orb_research.manifests import G0_DECISIONS, build_final_manifest

    candidate, tree = _candidate_manifest(tmp_path / "synthetic")
    assert candidate["manifest_stage"] == "candidate"
    assert candidate["schema_version"] == 2
    assert candidate["e0_replay_status"] == "matched"
    assert candidate["source_clock_status"] == {
        asset: "declared_only" for asset in ASSET_STEMS
    }
    assert candidate["temporal_provenance"] == "declared_only"
    assert candidate["temporal_provenance_note"]
    # oracle_metadata_errata presente, nomeando inclusivo x estrito.
    errata = candidate["oracle_metadata_errata"]
    assert errata
    assert "strict" in errata.lower()
    assert "inclusive" in errata.lower()
    # Hashes conferem com os arquivos sinteticos em disco.
    for asset, path in tree["csv_files"].items():
        entry = candidate["csv_files"][asset]
        assert entry["hash_basis"] == "raw_bytes"
        assert entry["sha256"] == sha256_file(path)
        assert Path(entry["path"]) == path.resolve()
    for section, path in (
        ("oracle_script", tree["oracle_path"]),
        ("config", tree["config_path"]),
    ):
        entry = candidate[section]
        assert entry["hash_basis"] == "text_lf"
        canonical = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        assert entry["sha256"] == hashlib.sha256(canonical).hexdigest()
    assert candidate["replay_report"]["hash_basis"] == "raw_bytes"
    assert candidate["replay_report"]["sha256"] == sha256_file(
        tree["replay_report_path"]
    )
    code_entry = candidate["code_files"][0]
    assert code_entry["hash_basis"] == "text_lf"
    code_bytes = tree["code_files"][0].read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    assert code_entry["sha256"] == hashlib.sha256(code_bytes).hexdigest()
    for name in ("daily_event_rows.csv", "report.json"):
        entry = candidate["preserved_artifacts"][name]
        assert entry["hash_basis"] == "raw_bytes"
        assert entry["sha256"] == sha256_file(tree["preserved_dir"] / name)
    # Versoes registradas.
    versions = candidate["versions"]
    assert versions["python"]
    assert versions["numpy"]
    assert versions["tzdata"]
    # Decisoes verbatim + 18 contrastes + parametros congelados.
    assert candidate["decisions"] == G0_DECISIONS
    assert len(candidate["contrasts"]) == 18
    assert candidate["frozen_parameters"]["block_weeks"] == 4

    final = build_final_manifest(candidate)
    assert final["manifest_stage"] == "final"
    for key, value in candidate.items():
        if key == "manifest_stage":
            continue
        assert final[key] == value


def _rebuild_candidate_from_tree(tree):
    from services.orb_research.manifests import G0_DECISIONS, build_candidate_manifest

    return build_candidate_manifest(
        csv_files=tree["csv_files"],
        oracle_path=tree["oracle_path"],
        preserved_dir=tree["preserved_dir"],
        config_path=tree["config_path"],
        code_files=tree["code_files"],
        replay_report_path=tree["replay_report_path"],
        source_clock_status={asset: "declared_only" for asset in ASSET_STEMS},
        decisions=G0_DECISIONS,
        contrasts=[{"contrast_id": f"C{i}"} for i in range(18)],
        frozen_parameters={"block_weeks": 4, "replicas": 10000},
    )


def test_candidate_v2_text_lf_hashes_ignore_crlf_lf_and_cr(tmp_path):
    _candidate, tree = _candidate_manifest(tmp_path / "synthetic")
    entries = (
        ("oracle_script", tree["oracle_path"]),
        ("config", tree["config_path"]),
        ("code_files", tree["code_files"][0]),
    )
    for section, path in entries:
        lf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        path.write_bytes(lf)
        first = _rebuild_candidate_from_tree(tree)
        original_digest = (
            first[section][0]["sha256"]
            if section == "code_files"
            else first[section]["sha256"]
        )
        for eol in (b"\r\n", b"\r"):
            path.write_bytes(lf.replace(b"\n", eol))
            rebuilt = _rebuild_candidate_from_tree(tree)
            digest = (
                rebuilt[section][0]["sha256"]
                if section == "code_files"
                else rebuilt[section]["sha256"]
            )
            assert digest == original_digest
        path.write_bytes(lf + b"\n# semantic content change\n")
        changed = _rebuild_candidate_from_tree(tree)
        changed_digest = (
            changed[section][0]["sha256"]
            if section == "code_files"
            else changed[section]["sha256"]
        )
        assert changed_digest != original_digest


def test_candidate_v2_raw_csv_hash_still_detects_eol_change(tmp_path):
    _candidate, tree = _candidate_manifest(tmp_path / "synthetic")
    path = tree["csv_files"]["XAUUSD"]
    lf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    path.write_bytes(lf)
    baseline = _rebuild_candidate_from_tree(tree)
    original = baseline["csv_files"]["XAUUSD"]["sha256"]
    path.write_bytes(lf.replace(b"\n", b"\r\n"))
    rebuilt = _rebuild_candidate_from_tree(tree)
    entry = rebuilt["csv_files"]["XAUUSD"]
    assert entry["hash_basis"] == "raw_bytes"
    assert entry["sha256"] == sha256_file(path)
    assert entry["sha256"] != original


# ---------------------------------------------------------------------------
# validate_final_manifest_for_g2 em repo git temporario (tmp_path)
# ---------------------------------------------------------------------------


def _git(repo: Path, *args, commit_prefix=False):
    cmd = ["git", "-C", str(repo)]
    if commit_prefix:
        cmd += ["-c", "user.email=synthetic@example.com", "-c", "user.name=Synthetic"]
    cmd += list(args)
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def _git_repo_with_final_manifest(tmp_path: Path, **manifest_overrides):
    from services.orb_research.manifests import build_final_manifest

    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q")
    candidate, tree = _candidate_manifest(repo / "synthetic", **manifest_overrides)
    final = build_final_manifest(candidate)
    manifest_path = repo / "manifest_final.json"
    manifest_path.write_text(json.dumps(final, indent=2), encoding="utf-8")
    return repo, manifest_path, tree


def _commit_manifest(repo: Path, manifest_path: Path):
    _git(repo, "add", "--", manifest_path.name)
    _git(repo, "commit", "-q", "-m", "synthetic final manifest", commit_prefix=True)


def _tampered_committed_manifest(tmp_path: Path, mutate, **manifest_overrides):
    """Manifesto final adulterado ANTES do commit (limpo/rastreado no Git)."""
    repo, manifest_path, tree = _git_repo_with_final_manifest(
        tmp_path, **manifest_overrides
    )
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    mutate(data)
    manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    _commit_manifest(repo, manifest_path)
    return repo, manifest_path, tree


def test_validate_g2_without_commit_fails(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(tmp_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("not_tracked" in p or "untracked" in p or "tracked" in p for p in problems)


def test_validate_g2_committed_clean_ok(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    # Sujeira alheia ao manifesto nao bloqueia (porcelain escopado).
    (repo / "unrelated_dirty.txt").write_text("dirty but unrelated\n", encoding="utf-8")
    assert validate_final_manifest_for_g2(manifest_path, repo) == []


def test_validate_g2_text_lf_accepts_crlf_but_raw_csv_eol_fails(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    for path in (tree["oracle_path"], tree["config_path"], *tree["code_files"]):
        lf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        path.write_bytes(lf.replace(b"\n", b"\r\n"))
    assert validate_final_manifest_for_g2(manifest_path, repo) == []

    csv_path = tree["csv_files"]["XAUUSD"]
    original_csv = csv_path.read_bytes()
    lf = original_csv.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    changed_csv = lf if b"\r\n" in original_csv else lf.replace(b"\n", b"\r\n")
    csv_path.write_bytes(changed_csv)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("csv_files.XAUUSD_hash_mismatch" in p for p in problems)


def test_validate_g2_text_lf_invalid_utf8_returns_structured_problem(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    tree["config_path"].write_bytes(b"\xff\xfe\x00")
    try:
        problems = validate_final_manifest_for_g2(manifest_path, repo)
    except UnicodeDecodeError as exc:
        pytest.fail(f"invalid UTF-8 escaped validation: {exc}")
    assert any(problem.startswith("config_invalid_utf8:") for problem in problems)


def test_validate_g2_unknown_schema_version_fails_closed(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["schema_version"] = 3

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert "manifest_schema_version_unsupported:3" in problems


def test_validate_g2_v1_text_lf_is_not_reinterpreted(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["schema_version"] = 1
        assert data["config"]["hash_basis"] == "text_lf"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("config_hash_basis_mismatch" in problem for problem in problems)


def test_validate_g2_v2_rejects_wrong_or_missing_hash_basis(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["config"]["hash_basis"] = "raw_bytes"
        data["csv_files"]["XAUUSD"].pop("hash_basis", None)

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("config_hash_basis_mismatch" in p for p in problems)
    assert any("csv_files.XAUUSD_missing_hash_basis" in p for p in problems)


def test_validate_g2_v1_without_hash_basis_keeps_raw_byte_semantics(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(tmp_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["schema_version"] = 1

    def convert_to_legacy_raw(value):
        if isinstance(value, dict):
            if "path" in value and "sha256" in value:
                value.pop("hash_basis", None)
                value["sha256"] = sha256_file(value["path"])
            for nested in value.values():
                convert_to_legacy_raw(nested)
        elif isinstance(value, list):
            for nested in value:
                convert_to_legacy_raw(nested)

    convert_to_legacy_raw(data)
    manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    _commit_manifest(repo, manifest_path)
    assert validate_final_manifest_for_g2(manifest_path, repo) == []


def test_validate_g2_dirty_manifest_fails(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    manifest_path.write_text(manifest_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("dirty" in p for p in problems)


def test_validate_g2_tampered_manifest_fails(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["e0_replay_status"] = "oracle_unreconciled"  # adulteracao pos-commit
    manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems


def test_validate_g2_csv_hash_divergent_fails(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    asset = next(iter(tree["csv_files"]))
    tree["csv_files"][asset].write_text("tampered synthetic csv\n", encoding="utf-8")
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("hash" in p for p in problems)


def test_validate_g2_contradicted_clock_fails_even_committed_clean(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    contradicted = {asset: "declared_only" for asset in ASSET_STEMS}
    contradicted["XAUUSD"] = "contradicted"
    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, source_clock_status=contradicted
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("contradicted" in p for p in problems)


def test_validate_g2_unmatched_e0_fails_even_committed_clean(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, e0_replay_status="mismatch"
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("e0" in p.lower() for p in problems)


# ---------------------------------------------------------------------------
# C2: manifesto commitado adulterado (fail-closed) + I1: relogio malformado
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["missing", "wrong"])
def test_validate_g2_oracle_metadata_errata_problem_fails_committed_clean(
    tmp_path, mode
):
    # C2(a): sem errata (ou errata != ORACLE_METADATA_ERRATA) bloqueia G2.
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        if mode == "missing":
            del data["oracle_metadata_errata"]
        else:
            data["oracle_metadata_errata"] = "tampered errata"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("oracle_metadata_errata" in p or "errata" in p for p in problems)


@pytest.mark.parametrize(
    "section",
    ["csv_files", "preserved_artifacts", "oracle_script", "config", "replay_report"],
)
def test_validate_g2_missing_required_section_fails_committed_clean(
    tmp_path, section
):
    # C2(b): secao esperada ausente/vazia bloqueia G2.
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        del data[section]

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any(section in p for p in problems)


@pytest.mark.parametrize("field", ["sha256", "path"])
def test_validate_g2_csv_entry_without_path_or_sha256_fails_committed_clean(
    tmp_path, field
):
    # C2(c): entrada presente sem sha256 (ou sem path) nao e ignorada.
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        first = next(iter(data["csv_files"].values()))
        del first[field]

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("csv_files" in p and field in p for p in problems)


def test_validate_g2_outputs_wrong_hash_fails_committed_clean(tmp_path):
    # C2(d): outputs presente com hash errado bloqueia G2.
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        preserved_path = data["preserved_artifacts"]["daily_event_rows.csv"]["path"]
        data["outputs"] = {
            "daily_event_rows.csv": {
                "path": preserved_path,
                "sha256": "0" * 64,
                "hash_basis": "raw_bytes",
            }
        }

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any(
        problem.startswith("outputs.daily_event_rows.csv_hash_mismatch:")
        for problem in problems
    )


def test_validate_g2_outputs_correct_hash_ok(tmp_path):
    # outputs presente e correto nao bloqueia (validacao nao e falsa-positiva).
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        entry = data["preserved_artifacts"]["daily_event_rows.csv"]
        data["outputs"] = {"daily_event_rows.csv": dict(entry)}

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    assert validate_final_manifest_for_g2(manifest_path, repo) == []


def test_validate_g2_malformed_source_clock_status_string_fails(tmp_path):
    # I1: string solta em source_clock_status e malformada (fail-closed).
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["source_clock_status"] = "contradicted"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("source_clock_status" in p for p in problems)


@pytest.mark.parametrize("bad_value", [123, None])
def test_validate_g2_malformed_source_clock_status_non_str_value_fails(
    tmp_path, bad_value
):
    # I1: Mapping com valor nao-str e malformado, antes do scan contradicted.
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["source_clock_status"] = {"XAUUSD": bad_value}

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert problems
    assert any("source_clock_status" in p for p in problems)


# ---------------------------------------------------------------------------
# R2: evidencia canonica vinculada por hash, seis ativos e decisoes G0
# ---------------------------------------------------------------------------


def test_validate_g2_empty_code_files_fails_committed_clean(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, code_files=[]
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("code_files" in problem for problem in problems)


@pytest.mark.parametrize("mode", ["missing_asset", "forbidden_us100"])
def test_validate_g2_csv_assets_must_be_exactly_canonical_six(tmp_path, mode):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        if mode == "missing_asset":
            del data["csv_files"]["XAUUSD"]
        else:
            data["csv_files"]["US100"] = dict(data["csv_files"]["XAUUSD"])

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("csv_files" in problem for problem in problems)


def test_validate_g2_decisions_must_match_g0(tmp_path):
    from services.orb_research.manifests import G0_DECISIONS, validate_final_manifest_for_g2

    decisions = dict(G0_DECISIONS)
    decisions["E3"] = "tampered decision"
    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, decisions=decisions
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("decisions" in problem for problem in problems)


def test_validate_g2_replay_report_wrong_hash_fails_committed_clean(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["replay_report"]["sha256"] = "0" * 64

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "replay_report" in problem and "hash" in problem for problem in problems
    )


def test_validate_g2_replay_status_must_match_hashed_report(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["e0_replay_status"] = "mismatch"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "replay_report" in problem and "status" in problem for problem in problems
    )


@pytest.mark.parametrize("mode", ["unknown_status", "incomplete_assets"])
def test_validate_g2_temporal_status_vocabulary_and_keys_fail_closed(tmp_path, mode):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    statuses = {asset: "declared_only" for asset in ASSET_STEMS}
    if mode == "unknown_status":
        statuses["XAUUSD"] = "verified_by_cli"
    else:
        del statuses["XAUUSD"]
    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, source_clock_status=statuses
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("source_clock_status" in problem for problem in problems)


def test_validate_g2_independently_verified_requires_temporal_evidence(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    statuses = {asset: "declared_only" for asset in ASSET_STEMS}
    statuses["XAUUSD"] = "independently_verified"
    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, source_clock_status=statuses
    )
    _commit_manifest(repo, manifest_path)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "temporal_evidence" in problem and "XAUUSD" in problem
        for problem in problems
    )


def test_validate_g2_temporal_status_must_match_evidence_classification(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    evidence = _write_temporal_evidence(tmp_path / "temporal.json")

    def mutate(data):
        data["source_clock_status"]["XAUUSD"] = "declared_only"

    repo, manifest_path, _tree = _tampered_committed_manifest(
        tmp_path,
        mutate,
        temporal_evidence={"XAUUSD": evidence},
    )
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "temporal_evidence" in problem and "classification" in problem
        for problem in problems
    )


def test_validate_g2_independently_verified_with_valid_evidence_ok(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    evidence = _write_temporal_evidence(tmp_path / "temporal.json")
    repo, manifest_path, _tree = _git_repo_with_final_manifest(
        tmp_path, temporal_evidence={"XAUUSD": evidence}
    )
    _commit_manifest(repo, manifest_path)
    assert validate_final_manifest_for_g2(manifest_path, repo) == []


@pytest.mark.parametrize("mode", ["missing", "extra"])
def test_validate_g2_temporal_evidence_json_requires_exact_keys(tmp_path, mode):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    valid_evidence = _write_temporal_evidence(tmp_path / "valid-temporal.json")
    malformed = tmp_path / "malformed-temporal.json"
    payload = json.loads(valid_evidence.read_text(encoding="utf-8"))
    if mode == "missing":
        del payload["doc_hash"]
    else:
        payload["unexpected"] = True
    malformed.write_text(json.dumps(payload), encoding="utf-8")

    def mutate(data):
        data["temporal_evidence"]["XAUUSD"] = {
            "path": str(malformed.resolve()),
            "sha256": sha256_file(malformed),
        }

    repo, manifest_path, _tree = _tampered_committed_manifest(
        tmp_path,
        mutate,
        temporal_evidence={"XAUUSD": valid_evidence},
    )
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "temporal_evidence" in problem and "keys" in problem
        for problem in problems
    )

# ---------------------------------------------------------------------------
# R9: gates R1-R4 explicitos (replay vinculado, auditoria, ancoras, proveniencia)
# ---------------------------------------------------------------------------


def test_validate_g2_replay_inputs_must_match_manifest_csvs(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    repo, manifest_path, tree = _git_repo_with_final_manifest(tmp_path)
    _commit_manifest(repo, manifest_path)
    payload = json.loads(tree["replay_report_path"].read_text(encoding="utf-8"))
    payload["inputs"]["csv_files"]["XAUUSD"]["sha256"] = "0" * 64
    tree["replay_report_path"].write_text(json.dumps(payload), encoding="utf-8")
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "replay_inputs.csv_files.XAUUSD_hash_mismatch" in p for p in problems
    )


def test_validate_g2_replay_inputs_must_be_recorded_in_manifest(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data.pop("replay_inputs", None)

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("replay_inputs_missing_or_invalid" in p for p in problems)


def test_validate_g2_blocks_csv_audit_duplicates(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["csv_audits"]["XAUUSD"]["duplicate_epochs"] = 1

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("csv_audits.XAUUSD_duplicate_epochs" in p for p in problems)


def test_validate_g2_blocks_bad_ohlc_without_declared_invalid_session(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["csv_audits"]["XAUUSD"]["bad_ohlc"] = 1
        data["csv_audits"]["XAUUSD"]["bad_ohlc_ny_dates"] = {"2024-01-02": 1}
        data["invalid_ohlc_sessions"] = []

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any(
        "invalid_ohlc_sessions_missing:XAUUSD:2024-01-02" in p for p in problems
    )


def test_validate_g2_blocks_inconsistent_anchor_inventory(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["anchor_inventory"]["BTCUSD"]["status"] = "inconsistent"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("anchor_inventory_inconsistent:BTCUSD" in p for p in problems)


def test_validate_g2_blocks_provenance_mismatch(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["temporal_provenance"] = "independently_verified"

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    problems = validate_final_manifest_for_g2(manifest_path, repo)
    assert any("temporal_provenance_mismatch" in p for p in problems)

def test_validate_g2_accepts_bad_ohlc_when_sessions_declared(tmp_path):
    from services.orb_research.manifests import validate_final_manifest_for_g2

    def mutate(data):
        data["csv_audits"]["XAUUSD"]["bad_ohlc"] = 2
        data["csv_audits"]["XAUUSD"]["bad_ohlc_ny_dates"] = {"2024-01-02": 2}
        data["invalid_ohlc_sessions"] = [
            {"asset": "XAUUSD", "ny_date": "2024-01-02", "bad_rows": 2}
        ]

    repo, manifest_path, _tree = _tampered_committed_manifest(tmp_path, mutate)
    assert validate_final_manifest_for_g2(manifest_path, repo) == []
