"""Task 10 (plano G1-G3): CLI unica ``tools/orb_research.py``.

Somente sintetico: TSVs em ``tmp_path`` gerados de ``helpers.make_session_bars``,
oraculo FALSO (script canned), repo git temporario. Nenhum CSV financeiro real,
nenhum oraculo real, nenhum P&L real.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.orb_research.contracts import ASSET_STEMS, TemporalEvidence
from services.orb_research.datasets import iter_csv_high_low, sha256_file
from services.orb_research.events import build_sessions, classify_e0
from tests.orb_research.helpers import make_session_bars

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI_PATH = REPO_ROOT / "tools" / "orb_research.py"
HEADER = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
SESSION_DAY = date(2024, 1, 2)


def _load_cli():
    spec = importlib.util.spec_from_file_location("orb_research_cli", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(args):
    module = _load_cli()
    try:
        return module.main(list(args))
    except SystemExit as exc:  # --help / erro de uso do argparse
        return int(exc.code or 0)


def _bars(day=SESSION_DAY, **kwargs):
    # Barras extremas fixam H/L do range (PRE e OR15 = 100/110, como nos
    # testes de execucao); sem elas o range e degenerado e todo record
    # sai ``invalid`` (o que invalida contrastes em run-g3).
    extreme = (105.0, 110.0, 100.0, 105.0)
    overrides = {
        8 * 60 + 12: extreme,
        9 * 60 + 30: extreme,
        9 * 60 + 45: (115.0, 116.0, 115.0, 115.0),
    }
    overrides.update(kwargs.get("overrides") or {})
    kwargs["overrides"] = overrides
    kwargs.setdefault("pre", (100.0, 110.0))
    kwargs.setdefault("or15", (100.0, 110.0))
    return make_session_bars(day, **kwargs)


def _write_tsv(path: Path, bars) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [HEADER]
    for bar in bars:
        moment = datetime.fromtimestamp(bar.epoch_utc, tz=timezone.utc)
        spread = 0 if bar.spread_points is None else bar.spread_points
        lines.append(
            "\t".join(
                [
                    moment.strftime("%Y.%m.%d"),
                    moment.strftime("%H:%M"),
                    repr(bar.open),
                    repr(bar.high),
                    repr(bar.low),
                    repr(bar.close),
                    str(bar.tick_volume),
                    str(bar.real_volume),
                    str(spread),
                ]
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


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


def _report():
    return {
        "generated_utc": "2026-01-01T00:00:00+00:00",
        "summaries": {"XAUUSD": {"triggered_days": 1}},
    }


def _write_preserved(preserved_dir: Path, rows):
    preserved_dir.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({k for r in rows for k in r})
    with (preserved_dir / "daily_event_rows.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    (preserved_dir / "report.json").write_text(
        json.dumps(_report(), indent=2), encoding="utf-8"
    )
    return preserved_dir


def _write_fake_oracle(script_path: Path, rows):
    script_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({k for r in rows for k in r})
    script = (
        "import argparse, csv, json\n"
        "from pathlib import Path\n"
        f"ROWS = {rows!r}\n"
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
        "    rep = {'generated_utc': '2026-01-01T00:00:00+00:00', 'summaries': {'XAUUSD': {'triggered_days': 1}}, 'outputs': {'daily_event_rows': str(a.output_dir / 'daily_event_rows.csv')}}\n"
        "    (a.output_dir / 'report.json').write_text(json.dumps(rep, indent=2), encoding='utf-8')\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    script_path.write_text(script, encoding="utf-8")
    return script_path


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


def _g1_setup(tmp_path: Path):
    bars = _bars()
    csv_args = []
    csv_map = {}
    for asset in ASSET_STEMS:
        path = _write_tsv(tmp_path / "csvs" / f"{asset}_M1_2024.csv", bars)
        csv_args += ["--csv", f"{asset}={path}"]
        csv_map[asset] = path
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", [_base_row()])
    preserved = _write_preserved(tmp_path / "preserved", [_base_row()])
    replay_report = _write_replay_report(
        tmp_path / "replay.json",
        csv_files=csv_map,
        oracle=oracle,
        preserved=preserved,
    )
    artifacts_root = tmp_path / "artifacts" / "orb_research"
    args = [
        "run-g1",
        "--run-id", "testrun",
        "--artifacts-root", str(artifacts_root),
        "--config", str(REPO_ROOT / "config" / "orb_research_v1.toml"),
        "--oracle", str(oracle),
        "--preserved-dir", str(preserved),
        "--replay-report", str(replay_report),
        *csv_args,
    ]
    return args, artifacts_root, replay_report


def _expected_new_rows(csv_path: Path, asset="XAUUSD"):
    from services.orb_research.datasets import iter_csv_bars

    sessions = build_sessions(iter_csv_bars(csv_path))
    return [
        classify_e0(s, asset=asset, source_file=csv_path.name).to_dict()
        for s in sessions
    ]


def _git(repo: Path, *args, commit_prefix=False):
    cmd = ["git", "-C", str(repo)]
    if commit_prefix:
        cmd += ["-c", "user.email=synthetic@example.com", "-c", "user.name=Synthetic"]
    cmd += list(args)
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def _committed_repo(
    tmp_path: Path, *, commit=True, bars_by_asset=None, raw_append_by_asset=None
):
    """Repo git sintetico com manifesto final (harness de T4).

    ``raw_append_by_asset`` permite acrescentar linhas TSV brutas (inclusive
    OHLC incoerente) antes da auditoria/manifesto, mantendo hashes e replay
    inputs consistentes.
    """
    from services.orb_research.manifests import (
        G0_DECISIONS,
        build_candidate_manifest,
        build_final_manifest,
    )

    repo = tmp_path / "repo"
    synth = repo / "synthetic"
    synth.mkdir(parents=True)
    _git(repo, "init", "-q")
    bars = _bars()
    csv_files = {}
    for asset in ASSET_STEMS:
        asset_bars = bars if bars_by_asset is None else bars_by_asset[asset]
        csv_path = _write_tsv(synth / f"{asset}_M1_2024.csv", asset_bars)
        for raw_line in (raw_append_by_asset or {}).get(asset, ()):
            with csv_path.open("a", encoding="utf-8") as handle:
                handle.write(raw_line + "\n")
        csv_files[asset] = csv_path
    oracle = _write_fake_oracle(synth / "fake_oracle.py", [_base_row()])
    code_file = synth / "synthetic_code.py"
    code_file.write_text("# synthetic code\n", encoding="utf-8")
    config_path = synth / "orb_config.toml"
    config_path.write_text("schema_version = 1\n# synthetic\n", encoding="utf-8")
    preserved = _write_preserved(synth / "preserved", [_base_row()])
    replay_report = _write_replay_report(
        synth / "replay.json",
        csv_files=csv_files,
        oracle=oracle,
        preserved=preserved,
    )
    candidate = build_candidate_manifest(
        csv_files=csv_files,
        oracle_path=oracle,
        preserved_dir=preserved,
        config_path=config_path,
        code_files=[code_file],
        replay_report_path=replay_report,
        source_clock_status={a: "declared_only" for a in ASSET_STEMS},
        decisions=G0_DECISIONS,
        contrasts=[{"contrast_id": f"C{i}"} for i in range(18)],
        frozen_parameters={"block_weeks": 4, "replicas": 10000},
    )
    final = build_final_manifest(candidate)
    manifest_path = repo / "manifest_final.json"
    manifest_path.write_text(json.dumps(final, indent=2), encoding="utf-8")
    if commit:
        _git(repo, "add", "--", manifest_path.name)
        _git(repo, "commit", "-q", "-m", "synthetic final manifest", commit_prefix=True)
    return repo, manifest_path


def _complete_calibration_payload() -> dict:
    scenarios = ("iid", "ar1_0.5", "heteroskedastic", "student_t3")
    metrics = {}
    for scenario in scenarios:
        metrics[scenario] = {}
        for blocks in (5, 13, 26, 52):
            metrics[scenario][str(blocks)] = {
                "type1": 0.05,
                "coverage_combined": 0.95,
                "coverage_annual": 0.95,
                "valid_type1": 5000,
                "valid_coverage_combined": 5000,
                "valid_coverage_annual": 5000,
                "ext_reps": 5000,
                "int_reps": 2000,
                "small_block_count": blocks == 5,
            }
    return {
        "status": {"status": "calibrated", "reasons": []},
        "ext_reps": 5000,
        "int_reps": 2000,
        "block_counts": [5, 13, 26, 52],
        "scenarios": list(scenarios),
        "seed_namespace": "4004",
        "metrics_by_scenario": metrics,
    }


def _write_empty_g2_trades(artifacts_root: Path) -> None:
    run_dir = artifacts_root / "g2run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "trades.json").write_text(
        json.dumps({"run_id": "g2run", "records": []}), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# --help de cada subcomando (exit 0)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "subcommand",
    ["audit-csv", "replay-e0", "run-g1", "run-g2", "calibrate", "run-g3"],
)
def test_help_each_subcommand_exit0(subcommand, capsys):
    assert _run([subcommand, "--help"]) == 0
    assert "usage" in capsys.readouterr().out.lower()


def test_no_subcommand_is_usage_exit4(capsys):
    assert _run([]) == 4


# ---------------------------------------------------------------------------
# audit-csv
# ---------------------------------------------------------------------------


def test_audit_csv_ok(tmp_path, capsys):
    bars = _bars()
    path = _write_tsv(tmp_path / "XAUUSD_M1_2024.csv", bars)
    assert _run(["audit-csv", str(path)]) == 0
    audits = json.loads(capsys.readouterr().out)
    assert audits[0]["header_ok"] is True
    assert audits[0]["rows"] == len(bars)
    assert len(audits[0]["sha256"]) == 64


def test_audit_csv_bad_header_exit3(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("DATE\tTIME\n2024.01.02\t09:30\n", encoding="utf-8")
    assert _run(["audit-csv", str(path)]) == 3


# ---------------------------------------------------------------------------
# replay-e0 (oraculo falso sintetico)
# ---------------------------------------------------------------------------


def _replay_rows_for(csv_map):
    rows = []
    for symbol, path in csv_map.items():
        asset = ASSET_STEMS[symbol]
        for session in build_sessions(iter_csv_high_low(path)):
            rows.append(
                classify_e0(session, asset=asset, source_file=path.name).to_dict()
            )
    return rows


def _replay_setup(tmp_path):
    bars = _bars()
    csv_map = {}
    for symbol in ASSET_STEMS:
        csv_map[symbol] = _write_tsv(
            tmp_path / "csvs" / f"{symbol}_M1_2024.csv", bars
        )
    rows = _replay_rows_for(csv_map)
    preserved = _write_preserved(tmp_path / "preserved", rows)
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", rows)
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return csv_map, preserved, oracle, data_dir


def _replay_args(csv_map):
    args = []
    for symbol, path in csv_map.items():
        args += ["--csv", f"{symbol}={path}"]
    return args


def test_replay_e0_matched_with_fake_oracle(tmp_path, capsys):
    csv_map, preserved, oracle, data_dir = _replay_setup(tmp_path)
    output = tmp_path / "replay.json"
    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            *_replay_args(csv_map),
            "--out-dir", str(tmp_path / "reexec"),
            "--output", str(output),
        ]
    )
    assert code == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "matched"
    assert set(payload["inputs"]["csv_files"]) == set(ASSET_STEMS)
    assert set(payload["anchor_inventory"]) == set(ASSET_STEMS)


def test_replay_e0_ignores_sessions_outside_oracle_window(tmp_path):
    bars = _bars()
    csv_map = {
        symbol: _write_tsv(tmp_path / "csvs" / f"{symbol}_M1_2024.csv", bars)
        for symbol in ASSET_STEMS
    }
    rows = _replay_rows_for(csv_map)
    # Domingo 17:00 NY (22:00 UTC): existe no CSV, mas o oraculo nao cria
    # registro porque nao ha barra em [08:12, 16:00) NY.
    with csv_map["XAUUSD"].open("a", encoding="utf-8") as handle:
        handle.write("2024.01.07\t22:00\t100\t101\t99\t100\t0\t0\t0\n")
    preserved = _write_preserved(tmp_path / "preserved", rows)
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", rows)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    output = tmp_path / "replay.json"

    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            *_replay_args(csv_map),
            "--out-dir", str(tmp_path / "reexec"),
            "--output", str(output),
        ]
    )

    assert code == 0
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "matched"


def test_replay_e0_requires_six_assets_exit4(tmp_path):
    csv_map, preserved, oracle, data_dir = _replay_setup(tmp_path)
    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            "--csv", f"XAUUSD={csv_map['XAUUSD']}",
            "--out-dir", str(tmp_path / "reexec"),
        ]
    )
    assert code == 4


def test_replay_e0_mismatch_exit3(tmp_path):
    csv_map, preserved, oracle, data_dir = _replay_setup(tmp_path)
    # Nova via diverge: XAUUSD de outra sessao contra preservado/oraculo.
    csv_map["XAUUSD"] = _write_tsv(
        tmp_path / "other" / "XAUUSD_M1_2024.csv",
        make_session_bars(date(2024, 1, 3)),
    )
    output = tmp_path / "replay.json"
    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            *_replay_args(csv_map),
            "--out-dir", str(tmp_path / "reexec"),
            "--output", str(output),
        ]
    )
    assert code == 3
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "mismatch"


def test_replay_e0_translates_usatechidxusd_and_uses_csv_basename(tmp_path):
    bars = _bars()
    csv_map = {}
    for symbol in ASSET_STEMS:
        name = "broker-export.csv" if symbol == "USATECHIDXUSD" else f"{symbol}_M1_2024.csv"
        csv_map[symbol] = _write_tsv(tmp_path / "csvs" / name, bars)
    rows = _replay_rows_for(csv_map)
    tech_row = next(
        row for row in rows if row["asset"] == "NAS100-equivalent-export"
    )
    assert tech_row["source_file"] == "broker-export.csv"
    preserved = _write_preserved(tmp_path / "preserved", rows)
    oracle = _write_fake_oracle(tmp_path / "fake_oracle.py", rows)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    output = tmp_path / "replay.json"

    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            *_replay_args(csv_map),
            "--out-dir", str(tmp_path / "reexec"),
            "--output", str(output),
        ]
    )

    assert code == 0
    assert json.loads(output.read_text(encoding="utf-8"))["status"] == "matched"


@pytest.mark.parametrize("symbol", ["US100", "UNKNOWN"])
def test_replay_e0_rejects_unknown_or_forbidden_symbol_exit4(tmp_path, symbol):
    csv_path, preserved, oracle, data_dir = _replay_setup(tmp_path)

    code = _run(
        [
            "replay-e0",
            "--oracle", str(oracle),
            "--preserved-dir", str(preserved),
            "--data-dir", str(data_dir),
            "--csv", f"{symbol}={csv_path}",
            "--out-dir", str(tmp_path / "reexec"),
        ]
    )

    assert code == 4


# ---------------------------------------------------------------------------
# run-g1: candidato + final sob artifacts/orb_research/<run_id>/
# ---------------------------------------------------------------------------


def test_run_g1_writes_candidate_and_final_with_evidence_hashes(tmp_path, capsys):
    from services.orb_research.manifests import G0_DECISIONS

    args, artifacts_root, replay_report = _g1_setup(tmp_path)
    assert _run(args) == 0

    run_dir = artifacts_root / "testrun"
    candidate = json.loads((run_dir / "candidate_manifest.json").read_text("utf-8"))
    final = json.loads((run_dir / "final_manifest.json").read_text("utf-8"))
    assert candidate["manifest_stage"] == "candidate"
    assert final["manifest_stage"] == "final"
    assert set(final["csv_files"]) == set(ASSET_STEMS)
    assert final["e0_replay_status"] == "matched"
    assert final["replay_report"] == {
        "path": str(replay_report.resolve()),
        "sha256": sha256_file(replay_report),
        "hash_basis": "raw_bytes",
    }
    assert final["decisions"] == G0_DECISIONS
    assert final["source_clock_status"] == {
        asset: "declared_only" for asset in ASSET_STEMS
    }
    out = capsys.readouterr().out
    assert "docs/forensics/evidence/orb-reversal-g1/" in out


def test_run_g1_without_replay_report_exit4(tmp_path):
    args, _artifacts_root, _replay_report = _g1_setup(tmp_path)
    index = args.index("--replay-report")
    del args[index:index + 2]
    assert _run(args) == 4


def test_run_g1_derives_replay_status_from_report(tmp_path):
    args, artifacts_root, replay_report = _g1_setup(tmp_path)
    payload = json.loads(replay_report.read_text(encoding="utf-8"))
    payload["status"] = "mismatch"
    replay_report.write_text(json.dumps(payload), encoding="utf-8")

    assert _run(args) == 3
    final = json.loads(
        (artifacts_root / "testrun" / "final_manifest.json").read_text("utf-8")
    )
    assert final["e0_replay_status"] == "mismatch"


def test_run_g1_classifies_temporal_evidence(tmp_path):
    args, artifacts_root, _replay_report = _g1_setup(tmp_path)
    evidence = _write_temporal_evidence(tmp_path / "temporal.json")

    assert _run([*args, "--temporal-evidence", f"XAUUSD={evidence}"]) == 0
    final = json.loads(
        (artifacts_root / "testrun" / "final_manifest.json").read_text("utf-8")
    )
    assert final["source_clock_status"]["XAUUSD"] == "independently_verified"
    assert all(
        status == "declared_only"
        for asset, status in final["source_clock_status"].items()
        if asset != "XAUUSD"
    )
    assert final["temporal_evidence"]["XAUUSD"] == {
        "path": str(evidence.resolve()),
        "sha256": sha256_file(evidence),
        "hash_basis": "raw_bytes",
    }


@pytest.mark.parametrize(
    ("flag", "value"),
    [("--e0-replay-status", "matched"), ("--temporal-status", "XAUUSD=contradicted")],
)
def test_run_g1_rejects_legacy_textual_status_overrides(tmp_path, flag, value):
    args, _artifacts_root, _replay_report = _g1_setup(tmp_path)
    assert _run([*args, flag, value]) == 4


@pytest.mark.parametrize("mode", ["missing", "extra"])
def test_run_g1_rejects_non_strict_temporal_evidence_keys(tmp_path, mode):
    args, _artifacts_root, _replay_report = _g1_setup(tmp_path)
    evidence = _write_temporal_evidence(tmp_path / "temporal.json")
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    if mode == "missing":
        del payload["doc_hash"]
    else:
        payload["unexpected"] = True
    evidence.write_text(json.dumps(payload), encoding="utf-8")

    assert _run([*args, "--temporal-evidence", f"XAUUSD={evidence}"]) == 4


# ---------------------------------------------------------------------------
# run-g2: fail-closed antes de trades; commitado => gross + net=null
# ---------------------------------------------------------------------------


def test_run_g2_without_commit_exit2_no_trade_artifact(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=False)
    artifacts_root = tmp_path / "artifacts"
    code = _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    )
    assert code == 2
    assert not (artifacts_root / "g2run").exists()


def test_run_g2_invalid_utf8_text_hash_is_structured_gate_block(tmp_path, capsys):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    (repo / "synthetic" / "orb_config.toml").write_bytes(b"\xff\xfe\x00")
    artifacts_root = tmp_path / "artifacts"
    code = _run([
        "run-g2",
        "--manifest", str(manifest_path),
        "--repo-root", str(repo),
        "--run-id", "g2run",
        "--artifacts-root", str(artifacts_root),
    ])
    assert code == 2
    assert "config_invalid_utf8" in capsys.readouterr().err
    assert not (artifacts_root / "g2run").exists()


def test_run_g2_committed_generates_gross_and_net_null(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    code = _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    )
    assert code == 0
    run_dir = artifacts_root / "g2run"
    trades = json.loads((run_dir / "trades.json").read_text("utf-8"))
    assert trades["net"] is None
    assert trades["records"]
    assert all("gross_r" in r and "contract_id" in r for r in trades["records"])
    assert (run_dir / "opportunities.json").exists()
    assert (run_dir / "curves.json").exists()


def test_run_g2_counts_and_excludes_declared_invalid_ohlc_sessions(tmp_path):
    invalid_day = date(2024, 1, 3)
    bars_by_asset = {asset: _bars() for asset in ASSET_STEMS}
    bars_by_asset["XAUUSD"] = _bars() + _bars(invalid_day)
    # 2024-01-04 00:00 UTC = 2024-01-03 19:00 NY. A linha fica depois das
    # barras validas (monotonica), tem high < low e pertence a sessao NY 01-03.
    raw_append = {
        "XAUUSD": ["2024.01.04\t00:00\t100\t99\t101\t100\t0\t0\t0"]
    }
    repo, manifest_path = _committed_repo(
        tmp_path,
        commit=True,
        bars_by_asset=bars_by_asset,
        raw_append_by_asset=raw_append,
    )
    manifest = json.loads(manifest_path.read_text("utf-8"))
    assert manifest["invalid_ohlc_sessions"] == [
        {"asset": "XAUUSD", "ny_date": "2024-01-03", "bad_rows": 1}
    ]
    artifacts_root = tmp_path / "artifacts"
    assert _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    ) == 0

    run_dir = artifacts_root / "g2run"
    ledger = json.loads((run_dir / "invalid_sessions.json").read_text("utf-8"))
    assert ledger["observed_invalid_rows"] == 1
    assert ledger["excluded_sessions"] == manifest["invalid_ohlc_sessions"]
    records = json.loads((run_dir / "trades.json").read_text("utf-8"))["records"]
    assert any(
        r["asset_id"] == "XAUUSD" and r["ny_date"] == SESSION_DAY.isoformat()
        for r in records
    )
    assert not any(
        r["asset_id"] == "XAUUSD" and r["ny_date"] == invalid_day.isoformat()
        for r in records
    )

    # G3 deve reconstruir exatamente a coorte pos-ledger: a linha invalida
    # nao pode abortar a leitura e a sessao declarada nao pode voltar como
    # zero nos denominadores dos contrastes.
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps({"status": "uncalibrated_bootstrap", "reasons": ["smoke"]}),
        encoding="utf-8",
    )
    assert _run(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--reps", "3",
        ]
    ) == 0
    report = json.loads((run_dir / "report.json").read_text("utf-8"))
    assert all(row["n_sessions"] == 1 for row in report["contrasts"])
    assert report["promoted"] == []


def test_g2_outputs_carry_declared_only_provenance(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    assert _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    ) == 0
    run_dir = artifacts_root / "g2run"
    note = (
        "Resultados condicionais à declaração UTC+0/abertura M1 do export; "
        "não constituem validação independente do relógio de origem."
    )
    manifest = json.loads(manifest_path.read_text("utf-8"))
    assert manifest["temporal_provenance"] == "declared_only"
    assert manifest["temporal_provenance_note"] == note
    for name in ("trades.json", "opportunities.json", "curves.json"):
        payload = json.loads((run_dir / name).read_text("utf-8"))
        assert payload["temporal_provenance"] == "declared_only"
        assert payload["temporal_provenance_note"] == note


def test_primary_common_reporting_records_year_boundaries():
    module = _load_cli()
    days = (
        date(2023, 12, 29),
        date(2024, 1, 2),
        date(2026, 12, 31),
        date(2027, 1, 1),
    )
    records = [
        SimpleNamespace(asset_id="XAUUSD", ny_date=day.isoformat())
        for day in days
    ]
    sessions = {
        "XAUUSD": [
            SimpleNamespace(
                ny_date=day,
                primary_common=True,
                pre_complete=True,
                or15_complete=True,
                post_complete=True,
            )
            for day in days
        ]
    }
    included, metadata = module._primary_common_reporting_records(records, sessions)
    assert [record.ny_date for record in included] == [
        "2024-01-02",
        "2026-12-31",
    ]
    assert metadata["records_total"] == 4
    assert metadata["records_included"] == 2
    assert metadata["records_excluded"] == 2
    assert metadata["excluded_by_reason"] == {"outside_2024_2026": 2}


def test_run_g2_curves_separate_primary_common_from_other_sessions(tmp_path):
    saturday = date(2024, 1, 6)
    sunday = date(2024, 1, 7)
    bars_by_asset = {asset: _bars() for asset in ASSET_STEMS}
    bars_by_asset["BTCUSD"] = _bars() + _bars(saturday)
    bars_by_asset["XAUUSD"] = _bars() + _bars(sunday)[:5]
    repo, manifest_path = _committed_repo(
        tmp_path, commit=True, bars_by_asset=bars_by_asset
    )
    artifacts_root = tmp_path / "artifacts"
    assert _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    ) == 0

    run_dir = artifacts_root / "g2run"
    curves = json.loads((run_dir / "curves.json").read_text("utf-8"))
    trades = json.loads((run_dir / "trades.json").read_text("utf-8"))["records"]
    assert curves["temporal_provenance"] == "declared_only"
    cohorts = curves["cohorts"]
    assert set(cohorts) == {"primary_common", "outside_primary_common"}
    assert set(cohorts["primary_common"]) == set(ASSET_STEMS)
    assert set(cohorts["outside_primary_common"]) == {"BTCUSD", "XAUUSD"}
    for cohort_name, included_day in (
        ("primary_common", SESSION_DAY.isoformat()),
        ("outside_primary_common", None),
    ):
        for asset, by_contract in cohorts[cohort_name].items():
            for contract_id, curve in by_contract.items():
                assert "dd_closed_trades_r" in curve
                assert "dd_mtm_r" not in curve
                expected = sum(
                    r["asset_id"] == asset
                    and r["contract_id"] == contract_id
                    and r["status"] == "filled"
                    and r["exit_reason"] != "end"
                    and r["gross_r"] is not None
                    and (
                        r["ny_date"] == SESSION_DAY.isoformat()
                        if included_day is not None
                        else r["ny_date"] != SESSION_DAY.isoformat()
                    )
                    for r in trades
                )
                assert len(curve["closed_points_r"]) == expected


# ---------------------------------------------------------------------------
# calibrate (smoke) e run-g3 nao calibrado
# ---------------------------------------------------------------------------


def test_calibrate_smoke(tmp_path, capsys):
    output = tmp_path / "calibration.json"
    code = _run(
        [
            "calibrate",
            "--ext-reps", "2",
            "--int-reps", "5",
            "--block-counts", "13",
            "--scenarios", "iid",
            "--output", str(output),
        ]
    )
    assert code == 0
    payload = json.loads(output.read_text("utf-8"))
    assert payload["ext_reps"] == 2
    assert payload["int_reps"] == 5
    assert payload["status"]["status"] in ("calibrated", "uncalibrated_bootstrap")


def test_run_g3_uncalibrated_promoted_empty_exit0(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    assert _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    ) == 0
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps(
            {
                "status": "uncalibrated_bootstrap",
                "reasons": ["synthetic smoke: dual coverage not approved"],
                "ext_reps": 2,
                "int_reps": 5,
            }
        ),
        encoding="utf-8",
    )
    code = _run(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--reps", "3",
        ]
    )
    assert code == 0
    report = json.loads(
        (artifacts_root / "g2run" / "report.json").read_text("utf-8")
    )
    assert report["promoted"] == []
    assert report["temporal_provenance"] == "declared_only"
    assert "não constituem validação independente" in json.dumps(
        report, ensure_ascii=False
    )
    assert len(report["contrasts"]) == 18
    assert all(
        c["status"] == "uncalibrated_bootstrap" for c in report["contrasts"]
    )
    sensitivities = report["sensitivities"]
    assert set(sensitivities) == {
        "contrasts",
        "tp_first",
        "hypothetical_r",
        "hypothetical_percent_range",
        "equilibrium_cost",
        "trim_1pct",
    }
    assert len(sensitivities["contrasts"]) == 72
    assert {
        (row["block_weeks"], row["scheme"])
        for row in sensitivities["contrasts"]
    } == {(1, "ht"), (1, "pps"), (8, "ht"), (8, "pps")}
    assert all(
        row["status"] == "uncalibrated_bootstrap" and row["ci95"] is None
        for row in sensitivities["contrasts"]
    )
    assert all(
        "gate_p" not in row and "p_calc" not in row
        for row in sensitivities["contrasts"]
    )
    assert report["metrics"]
    assert all(
        {"e_r_gross", "fill_rate", "dd_mtm_r", "dd_closed_trades_r"} <= set(row)
        for row in report["metrics"]
    )


def test_run_g3_descriptive_blocks_use_primary_common_and_preserve_full_inventory(tmp_path):
    saturday = date(2024, 1, 6)
    sunday = date(2024, 1, 7)
    bars_by_asset = {asset: _bars() for asset in ASSET_STEMS}
    bars_by_asset["BTCUSD"] = _bars() + _bars(saturday)
    bars_by_asset["XAUUSD"] = _bars() + _bars(sunday)[:5]
    repo, manifest_path = _committed_repo(
        tmp_path, commit=True, bars_by_asset=bars_by_asset
    )
    artifacts_root = tmp_path / "artifacts"
    assert _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    ) == 0
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps({"status": "uncalibrated_bootstrap", "reasons": ["smoke"]}),
        encoding="utf-8",
    )
    assert _run(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--reps", "3",
        ]
    ) == 0

    run_dir = artifacts_root / "g2run"
    trades = json.loads((run_dir / "trades.json").read_text("utf-8"))["records"]
    report = json.loads((run_dir / "report.json").read_text("utf-8"))
    primary = [r for r in trades if r["ny_date"] == SESSION_DAY.isoformat()]
    saturday_records = [r for r in trades if r["ny_date"] == saturday.isoformat()]
    sunday_records = [r for r in trades if r["ny_date"] == sunday.isoformat()]
    cohort = report["reporting_cohort"]
    assert cohort["name"] == "primary_common"
    assert cohort["records_total"] == len(trades)
    assert cohort["records_included"] == len(primary)
    assert cohort["records_excluded"] == len(saturday_records) + len(sunday_records)
    assert cohort["excluded_by_reason"] == {
        "incomplete_or_censored": len(sunday_records),
        "weekend": len(saturday_records),
    }
    assert report["attempt_inventory"]["attempts"] == len(trades)
    assert sum(row["attempts"] for row in report["metrics"]) == len(primary)
    assert sum(
        row["n_attempts"] for row in report["sensitivities"]["tp_first"]
    ) == len(primary)
    expected_trim_n = sum(
        r["ny_date"] == SESSION_DAY.isoformat()
        and r["status"] == "filled"
        and r["exit_reason"] in ("tp", "sl", "gap_sl", "gap_tp", "session_close")
        and r["gross_r"] is not None
        for r in trades
    )
    assert sum(
        row["n"] for row in report["sensitivities"]["trim_1pct"]
    ) == expected_trim_n


def test_g2_g3_primary_outputs_are_invariant_to_outside_cohort_sessions(tmp_path):
    def execute(root, bars_by_asset):
        repo, manifest_path = _committed_repo(
            root, commit=True, bars_by_asset=bars_by_asset
        )
        artifacts_root = root / "artifacts"
        assert _run([
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]) == 0
        calibration = root / "calibration.json"
        calibration.write_text(
            json.dumps({"status": "uncalibrated_bootstrap", "reasons": ["smoke"]}),
            encoding="utf-8",
        )
        assert _run([
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--reps", "3",
        ]) == 0
        run_dir = artifacts_root / "g2run"
        return {
            "report": json.loads((run_dir / "report.json").read_text("utf-8")),
            "curves": json.loads((run_dir / "curves.json").read_text("utf-8")),
        }

    baseline_bars = {asset: _bars() for asset in ASSET_STEMS}
    augmented_bars = dict(baseline_bars)
    augmented_bars["BTCUSD"] = _bars() + _bars(date(2024, 1, 6))
    augmented_bars["XAUUSD"] = _bars() + _bars(date(2024, 1, 7))[:5]
    baseline = execute(tmp_path / "baseline", baseline_bars)
    augmented = execute(tmp_path / "augmented", augmented_bars)

    # A transformacao acrescenta sessoes reais fora da coorte; nao e vacua.
    assert baseline["report"]["reporting_cohort"]["records_excluded"] == 0
    assert augmented["report"]["reporting_cohort"]["records_excluded"] > 0
    assert augmented["report"]["attempt_inventory"]["attempts"] > (
        baseline["report"]["attempt_inventory"]["attempts"]
    )
    for field in ("metrics", "sensitivities", "contrasts", "promoted"):
        assert augmented["report"][field] == baseline["report"][field]
    assert (
        augmented["curves"]["cohorts"]["primary_common"]
        == baseline["curves"]["cohorts"]["primary_common"]
    )


def test_run_g3_repo_root_default_matches_run_g2():
    parser = _load_cli()._build_parser()
    g2 = parser.parse_args(["run-g2", "--manifest", "m.json", "--run-id", "r"])
    g3 = parser.parse_args(["run-g3", "--manifest", "m.json", "--run-id", "r"])
    assert g3.repo_root == g2.repo_root == str(REPO_ROOT)


def test_run_g3_invalid_manifest_exit2_without_report(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=False)
    artifacts_root = tmp_path / "artifacts"
    _write_empty_g2_trades(artifacts_root)
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps({"status": "uncalibrated_bootstrap", "reasons": ["smoke"]}),
        encoding="utf-8",
    )

    code = _run(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
        ]
    )

    assert code == 2
    assert not (artifacts_root / "g2run" / "report.json").exists()


def test_run_g3_incomplete_calibrated_claim_exit4_without_report(
    tmp_path, monkeypatch
):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    _write_empty_g2_trades(artifacts_root)
    calibration = tmp_path / "calibration.json"
    calibration.write_text(json.dumps({"status": "calibrated"}), encoding="utf-8")
    module = _load_cli()

    def contrasts_must_not_run(*args, **kwargs):
        raise AssertionError("run_contrasts must not accept an incomplete claim")

    monkeypatch.setattr(module, "run_contrasts", contrasts_must_not_run)
    code = module.main(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
        ]
    )

    assert code == 4
    assert not (artifacts_root / "g2run" / "report.json").exists()


def test_run_g3_calibrated_rejects_reps_different_from_frozen_config(
    tmp_path, monkeypatch
):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    _write_empty_g2_trades(artifacts_root)
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps(_complete_calibration_payload()), encoding="utf-8"
    )
    module = _load_cli()

    def contrasts_must_not_run(*args, **kwargs):
        raise AssertionError("run_contrasts must not use non-frozen reps")

    monkeypatch.setattr(module, "run_contrasts", contrasts_must_not_run)
    code = module.main(
        [
            "run-g3",
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
            "--calibration", str(calibration),
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--reps", "9999",
        ]
    )

    assert code == 4
    assert not (artifacts_root / "g2run" / "report.json").exists()


def test_run_g3_passes_all_six_assets_to_contrasts_not_manifest_subset(
    tmp_path, monkeypatch
):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["csv_files"] = {"XAUUSD": manifest["csv_files"]["XAUUSD"]}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    artifacts_root = tmp_path / "artifacts"
    _write_empty_g2_trades(artifacts_root)
    calibration = tmp_path / "calibration.json"
    calibration.write_text(
        json.dumps({"status": "uncalibrated_bootstrap", "reasons": ["smoke"]}),
        encoding="utf-8",
    )
    module = _load_cli()
    monkeypatch.setattr(module, "validate_final_manifest_for_g2", lambda *args: [])
    captured = {}

    class AssetsCaptured(Exception):
        pass

    def capture_assets(records, sessions, status, *, assets, **kwargs):
        captured["assets"] = assets
        raise AssetsCaptured

    monkeypatch.setattr(module, "run_contrasts", capture_assets)
    args = SimpleNamespace(
        run_id="g2run",
        artifacts_root=str(artifacts_root),
        calibration=str(calibration),
        manifest=str(manifest_path),
        repo_root=str(repo),
        reps=10,
    )
    with pytest.raises(AssetsCaptured):
        module._cmd_run_g3(args)

    assert captured["assets"] == list(ASSET_STEMS)


# ---------------------------------------------------------------------------
# Escrita multi-arquivo: destino diretorio pre-checado => nenhum parcial
# ---------------------------------------------------------------------------


def test_run_g1_directory_destination_writes_no_partial_file(tmp_path):
    args, artifacts_root, _replay_report = _g1_setup(tmp_path)
    run_dir = artifacts_root / "testrun"
    (run_dir / "final_manifest.json").mkdir(parents=True)
    code = _run(args)
    assert code == 3
    assert not (run_dir / "candidate_manifest.json").exists()
    assert (run_dir / "final_manifest.json").is_dir()


def test_run_g2_directory_destination_writes_no_partial_file(tmp_path):
    repo, manifest_path = _committed_repo(tmp_path, commit=True)
    artifacts_root = tmp_path / "artifacts"
    run_dir = artifacts_root / "g2run"
    # Ultimo arquivo planejado: sem pre-checagem, trades/opportunities ja
    # teriam sido escritos quando curves.json (diretorio) falhasse.
    (run_dir / "curves.json").mkdir(parents=True)
    code = _run(
        [
            "run-g2",
            "--manifest", str(manifest_path),
            "--repo-root", str(repo),
            "--run-id", "g2run",
            "--artifacts-root", str(artifacts_root),
        ]
    )
    assert code == 3
    assert not (run_dir / "trades.json").exists()
    assert not (run_dir / "opportunities.json").exists()
    assert (run_dir / "curves.json").is_dir()
