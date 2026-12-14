"""Hash-basis classification preserves the physical source bytes contract."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading

import pytest

from services.research.contracts import CodeBaseline, ResearchError, from_dict
from services.research.fingerprints import capture_code
from services.research.hash_basis import classify_file_hash_basis, detect_hash_basis


def capture_single_file(tmp_path, data, hash_basis):
    (tmp_path / "source.py").write_bytes(data)
    baseline = CodeBaseline(
        "commit", {"source.py": "approved"}, (), "approval", hash_basis=hash_basis,
    )
    return capture_code(baseline, repository=tmp_path)


def test_file_modes_lf_crlf_mixed_and_neutral():
    assert classify_file_hash_basis(b"first\nsecond\n") == "lf"
    assert classify_file_hash_basis(b"first\r\nsecond\r\n") == "crlf"
    assert classify_file_hash_basis(b"first\r\nsecond\n") == "mixed"
    assert classify_file_hash_basis(b"without a newline") == "none"
    assert classify_file_hash_basis(b"") == "none"


def test_aggregate_mixed_modes():
    assert detect_hash_basis({
        "lf.py": b"first\n",
        "crlf.py": b"first\r\n",
        "neutral.py": b"first",
    }) == "mixed"
    assert detect_hash_basis({"lf.py": b"first\n", "neutral.py": b"first"}) == "lf"
    assert detect_hash_basis({"neutral.py": b"first"}) == "none"


def test_legacy_baseline_has_unknown_hash_basis():
    baseline = CodeBaseline("commit", {}, (), "approval")

    assert baseline.hash_basis == ""


def test_capture_rejects_incompatible_hash_basis(tmp_path):
    with pytest.raises(ResearchError) as caught:
        capture_single_file(tmp_path, b"value = 1\n", "crlf")

    assert caught.value.code == "incompatible_hash_basis"
    assert caught.value.message


def test_capture_accepts_neutral_file(tmp_path):
    data = b"value = 1"

    code = capture_single_file(tmp_path, data, "crlf")

    assert code.sources["source.py"] == hashlib.sha256(data).hexdigest()


def test_capture_rejects_mixed_file(tmp_path):
    with pytest.raises(ResearchError) as caught:
        capture_single_file(tmp_path, b"first = 1\r\nsecond = 2\n", "lf")

    assert caught.value.code == "incompatible_hash_basis"


def test_capture_allows_legacy_unknown_basis(tmp_path):
    data = b"first = 1\r\nsecond = 2\n"

    code = capture_single_file(tmp_path, data, "")

    assert code.sources["source.py"] == hashlib.sha256(data).hexdigest()


def test_capture_rejects_null_hash_basis_from_dict(tmp_path):
    baseline = from_dict(CodeBaseline, {
        "commit": "commit",
        "source_manifest": {"source.py": "approved"},
        "approved_patch_hashes": [],
        "approval_reference": "approval",
        "hash_basis": None,
    })
    (tmp_path / "source.py").write_bytes(b"first = 1\r\nsecond = 2\n")

    with pytest.raises(ResearchError) as caught:
        capture_code(baseline, repository=tmp_path)

    assert caught.value.code == "incompatible_hash_basis"


def test_capture_mixed_file_fails_even_with_mixed_declared_basis(tmp_path):
    with pytest.raises(ResearchError) as caught:
        capture_single_file(tmp_path, b"first = 1\r\nsecond = 2\n", "mixed")

    assert caught.value.code == "incompatible_hash_basis"


def test_capture_accepts_aggregate_mixed_basis_with_separate_lf_crlf_files(tmp_path):
    (tmp_path / "lf.py").write_bytes(b"value = 1\n")
    (tmp_path / "crlf.py").write_bytes(b"value = 2\r\n")
    baseline = CodeBaseline(
        "commit", {"lf.py": "approved", "crlf.py": "approved"}, (), "approval",
        hash_basis="mixed",
    )

    code = capture_code(baseline, repository=tmp_path)

    assert set(code.sources) == {"lf.py", "crlf.py"}


def test_shared_loader_unifies_integration_manifest_and_preserves_synthetic_reference(
    tmp_path, monkeypatch,
):
    from scripts import benchmark_research
    from services.research.baseline_manifest import load_research_baseline
    from tests.research import runner_fixture

    explicit = (
        "services/ict/replay.py",
        "scripts/audit_backtest_economics_history.py",
        "scripts/benchmark_research.py",
        "api/research.py",
        "services/research_dashboard.py",
        "scripts/research_dashboard.py",
        "tests/test_research_dashboard.py",
        "tests/test_research_api.py",
        "tools/api_watchdog.py",
        "tools/backup_ops_db.py",
        "tools/import_snapshots.py",
        "tools/restore_check.py",
    )
    research = (
        "services/research/nested/service.py",
        "tests/research/nested/test_example.py",
    )
    original_path = tmp_path / "docs/research/baselines/2026-12-01.json"
    integration_path = tmp_path / "docs/research/baselines/2026-12-10-integration-sources.json"
    original_path.parent.mkdir(parents=True)
    original_path.write_text(json.dumps({
        "commit": "original-commit",
        "source_manifest": {"inherited.py": "stale-hash"},
    }), encoding="utf-8")
    integration_path.write_text(json.dumps({
        "source_manifest": {"integration/new.py": "stale-hash"},
    }), encoding="utf-8")
    names = ("inherited.py", "integration/new.py", *explicit, *research)
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"# {name}\n".encode())
    original_bytes = original_path.read_bytes()
    integration_bytes = integration_path.read_bytes()

    loaded = load_research_baseline(
        tmp_path, approval_reference="synthetic-test-scope-only",
    )

    assert set(loaded.source_manifest) == set(names)
    assert loaded.source_manifest == {
        name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
        for name in sorted(names)
    }
    assert original_path.read_bytes() == original_bytes
    assert integration_path.read_bytes() == integration_bytes

    monkeypatch.setattr(runner_fixture, "ROOT", tmp_path)
    monkeypatch.setattr(benchmark_research, "ROOT", tmp_path)
    fixture = runner_fixture.baseline()
    benchmark = benchmark_research._baseline()
    assert fixture.source_manifest == loaded.source_manifest
    assert benchmark.source_manifest == loaded.source_manifest
    assert fixture.approval_reference == "synthetic-test-scope-only"
    assert benchmark.approval_reference == (
        "synthetic-test-scope-only; NOT approval for a real campaign"
    )


def _git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _manifest_repository(root):
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Manifest Test")
    _git(root, "config", "user.email", "manifest-test@example.invalid")
    _git(root, "config", "core.autocrlf", "false")
    _git(root, "commit", "--allow-empty", "-q", "-m", "review base")
    base = _git(root, "rev-parse", "HEAD")
    _git(root, "tag", "15bb796", base)

    explicit = (
        "services/ict/replay.py",
        "scripts/audit_backtest_economics_history.py",
        "scripts/benchmark_research.py",
        "api/research.py",
        "services/research_dashboard.py",
        "scripts/research_dashboard.py",
        "tests/test_research_dashboard.py",
        "tests/test_research_api.py",
        "tools/api_watchdog.py",
        "tools/backup_ops_db.py",
        "tools/import_snapshots.py",
        "tools/restore_check.py",
    )
    approved = {
        "pkg/changed.py": b"value = 'old'\n",
        "pkg/same.py": b"value = 'same'\n",
        "pkg/root.py": b"from pkg import added\n",
        **{name: b"" for name in explicit},
    }
    for name, data in approved.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in approved.items()}
    original = root / "docs/research/baselines/2026-12-01.json"
    predecessor = root / "docs/research/baselines/2026-12-03-integration-sources.json"
    original.parent.mkdir(parents=True)
    original.write_text(json.dumps({
        "schema_version": 1,
        "commit": base,
        "source_manifest": hashes,
        "approved_patch_hashes": [],
        "approval_reference": "historical-approval",
    }), encoding="utf-8")
    predecessor.write_text(json.dumps({
        "schema_version": 1,
        "target_head": base,
        "source_hashes": hashes,
    }), encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "approved predecessor")

    (root / "pkg/changed.py").write_bytes(b"value = 'new'\n")
    (root / "pkg/added.py").write_bytes(b"value = 'added'\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "code under review")
    return base, _git(root, "rev-parse", "HEAD"), set(hashes)


def test_generator_closure_covers_audit_script_imported_by_global_g2_test():
    from scripts import build_research_baseline as generator

    root = Path(__file__).resolve().parents[2]
    consumer = "tests/backtest/test_backtest_economics_policy.py"
    dependency = "scripts/audit_backtest_economics_history.py"

    consumer_closure = generator._source_closure(root, {consumer})
    assert dependency in consumer_closure
    generator_closure = generator._source_closure(root, set(generator.EXPLICIT_SOURCES))
    assert dependency in generator_closure


def test_generator_and_loader_attest_tools_imported_via_tools_sys_path():
    from scripts import build_research_baseline as generator
    from services.research import baseline_manifest

    tools = {
        "tools/api_watchdog.py",
        "tools/backup_ops_db.py",
        "tools/import_snapshots.py",
        "tools/restore_check.py",
    }
    assert tools <= set(generator.EXPLICIT_SOURCES)
    assert tools <= set(baseline_manifest._EXPLICIT_SOURCES)


def test_manifest_generator_preserves_predecessor_and_records_real_commit_and_deltas(tmp_path):
    from scripts.build_research_baseline import write_manifest

    base, head, approved_names = _manifest_repository(tmp_path)
    original = tmp_path / "docs/research/baselines/2026-12-01.json"
    predecessor = tmp_path / "docs/research/baselines/2026-12-03-integration-sources.json"
    original_bytes = original.read_bytes()
    predecessor_bytes = predecessor.read_bytes()

    output = tmp_path / "docs/research/baselines/2026-12-10-integration-sources.json"
    script = Path(__file__).resolve().parents[2] / "scripts/build_research_baseline.py"
    completed = subprocess.run(
        [sys.executable, str(script), "--repository", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert completed.returncode == 0, completed.stderr
    proposal = json.loads(output.read_text(encoding="utf-8"))
    assert proposal["commit"] == head
    assert proposal["predecessor_commit"] == base
    assert proposal["review_range"] == f"15bb796..{head}"
    assert proposal["approval_reference"] == ""
    assert proposal["status"] == "proposed"
    assert proposal["hash_basis"] == "lf"
    assert set(proposal["source_manifest"]) == approved_names | {"pkg/added.py"}
    assert proposal["source_manifest"]["pkg/changed.py"] == hashlib.sha256(
        b"value = 'new'\n",
    ).hexdigest()
    assert proposal["source_manifest"]["pkg/added.py"] == hashlib.sha256(
        b"value = 'added'\n",
    ).hexdigest()
    assert proposal["added_sources"] == ["pkg/added.py"]
    assert proposal["superseded_sources"] == ["pkg/changed.py"]
    assert proposal["delta_counts"] == {
        "added": 1, "superseded": 1, "unchanged": 14, "total": 16,
    }
    assert original.read_bytes() == original_bytes
    assert predecessor.read_bytes() == predecessor_bytes

    output_bytes = output.read_bytes()
    with pytest.raises(RuntimeError, match="clean working tree"):
        write_manifest(tmp_path)
    assert output.read_bytes() == output_bytes

    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "proposal preserved")
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        write_manifest(tmp_path)
    assert output.read_bytes() == output_bytes


def test_manifest_generator_rejects_ignored_source_even_with_clean_status(tmp_path):
    from scripts.build_research_baseline import write_manifest

    _manifest_repository(tmp_path)
    (tmp_path / ".gitignore").write_bytes(b"probe_*.py\n")
    _git(tmp_path, "add", ".gitignore")
    _git(tmp_path, "commit", "-q", "-m", "ignore probes")
    head = _git(tmp_path, "rev-parse", "HEAD")
    ignored_name = "services/research/probe_ignored.py"
    ignored = tmp_path / ignored_name
    ignored.parent.mkdir(parents=True)
    ignored.write_bytes(b"value = 'not committed'\n")
    output = tmp_path / "docs/research/baselines/2026-12-10-integration-sources.json"

    assert _git(tmp_path, "status", "--porcelain", "--untracked-files=all") == ""
    tracked = _git(tmp_path, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
    assert ignored_name not in tracked
    assert "pkg/added.py" in tracked

    with pytest.raises(RuntimeError) as caught:
        write_manifest(tmp_path)

    assert "uncommitted_source" in str(caught.value)
    assert ignored_name in str(caught.value)
    assert not output.exists()

    ignored.unlink()
    assert _git(tmp_path, "status", "--porcelain", "--untracked-files=all") == ""
    proposal = write_manifest(tmp_path)
    assert proposal["commit"] == head
    assert "pkg/added.py" in proposal["source_manifest"]
    assert ignored_name not in proposal["source_manifest"]


def test_unsigned_manifest_is_not_production_approval():
    from services.research.configuration import load_config

    path = Path(__file__).resolve().parents[2] / "docs/research/examples/run-dst.toml"
    approved = path.read_bytes()
    loaded = load_config(path, kind="run", contents=approved)
    assert loaded["spec"].code_baseline.approval_reference
    unsigned = approved.replace(
        b'approval_reference = "ILLUSTRATIVE: replace only after human scope/source review"',
        b'approval_reference = ""',
    )
    assert unsigned != approved

    with pytest.raises(ResearchError) as caught:
        load_config(path, kind="run", contents=unsigned)

    assert caught.value.code == "invalid_config"


def test_shared_loader_includes_tests_tree_audit_script_and_consolidated_manifest(tmp_path):
    from services.research.baseline_manifest import load_research_baseline

    explicit = (
        "services/ict/replay.py",
        "scripts/audit_backtest_economics_history.py",
        "scripts/benchmark_research.py",
        "api/research.py",
        "services/research_dashboard.py",
        "scripts/research_dashboard.py",
        "tests/test_research_dashboard.py",
        "tests/test_research_api.py",
        "tools/api_watchdog.py",
        "tools/backup_ops_db.py",
        "tools/import_snapshots.py",
        "tools/restore_check.py",
    )
    baselines = tmp_path / "docs/research/baselines"
    baselines.mkdir(parents=True)
    (baselines / "2026-12-01.json").write_text(json.dumps({
        "commit": "original-commit",
        "source_manifest": {"inherited.py": "stale-hash", "shared.py": "original-stale"},
    }), encoding="utf-8")
    (baselines / "2026-12-10-integration-sources.json").write_text(json.dumps({
        "source_manifest": {"integration/new.py": "stale-hash", "shared.py": "integration-stale"},
    }), encoding="utf-8")
    (baselines / "2026-12-13-consolidated-sources.json").write_text(json.dumps({
        "source_manifest": {"consolidated/new.py": "stale-hash", "shared.py": "consolidated-stale"},
    }), encoding="utf-8")
    names = (
        "inherited.py", "integration/new.py", "consolidated/new.py", "shared.py",
        *explicit,
        "tests/backtest/test_backtest_economics_policy.py",
        "tests/backtest/test_probe.py",
        "tests/test_probe.py",
        "tests/test_ai_retirement.py",
    )
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"# {name}\n".encode())

    loaded = load_research_baseline(
        tmp_path, approval_reference="synthetic-test-scope-only",
    )

    assert set(loaded.source_manifest) == set(names)
    assert loaded.source_manifest["consolidated/new.py"] == hashlib.sha256(
        b"# consolidated/new.py\n",
    ).hexdigest()
    assert loaded.source_manifest["shared.py"] == hashlib.sha256(b"# shared.py\n").hexdigest()
    assert "scripts/audit_backtest_economics_history.py" in loaded.source_manifest
    assert "tests/backtest/test_backtest_economics_policy.py" in loaded.source_manifest
    assert "tests/test_ai_retirement.py" in loaded.source_manifest


def test_generator_declared_closure_includes_tests_tree_and_its_local_imports(tmp_path):
    from scripts.build_research_baseline import write_manifest
    from services.research.baseline_manifest import load_research_baseline

    _manifest_repository(tmp_path)
    probe = tmp_path / "tests/backtest/test_probe.py"
    probe.parent.mkdir(parents=True)
    probe.write_bytes(b"value = 'probe'\n")
    top_probe = tmp_path / "tests/test_probe.py"
    top_probe.write_bytes(b"import pkg.probe_helper\n")
    helper = tmp_path / "pkg/probe_helper.py"
    helper.write_bytes(b"value = 'helper'\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "add tests probes")

    proposal = write_manifest(tmp_path)

    assert "tests/backtest/test_probe.py" in proposal["source_manifest"]
    assert "tests/test_probe.py" in proposal["source_manifest"]
    assert "pkg/probe_helper.py" in proposal["source_manifest"]
    assert "scripts/audit_backtest_economics_history.py" in proposal["source_manifest"]
    loaded = load_research_baseline(tmp_path, approval_reference="synthetic-test-scope-only")
    assert loaded.source_manifest == proposal["source_manifest"]


def test_manifest_generator_concurrent_publication_has_one_winner(tmp_path, monkeypatch):
    from scripts import build_research_baseline as generator

    relative = Path("docs/research/baselines/2026-12-13-race-sources.json")
    output = tmp_path / relative
    output.parent.mkdir(parents=True)
    proposal = {"status": "proposed", "marker": "deterministic"}
    monkeypatch.setattr(generator, "build_manifest", lambda root: proposal)
    barrier = threading.Barrier(2)
    original_exists = Path.exists

    def synchronized_exists(path):
        present = original_exists(path)
        if path == output and not present:
            barrier.wait(timeout=10)
        return present

    monkeypatch.setattr(Path, "exists", synchronized_exists)

    def publish():
        try:
            generator.write_manifest(tmp_path, output=relative)
            return "written"
        except RuntimeError as error:
            assert "refusing to overwrite" in str(error)
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: publish(), range(2)))

    assert sorted(outcomes) == ["refused", "written"]
    assert json.loads(output.read_text(encoding="utf-8")) == proposal


@pytest.mark.parametrize("name", [
    "proposal.json:review", "trailing.", "trailing ", "CON.json", "proposal.txt",
])
def test_manifest_generator_rejects_unsafe_output_name(tmp_path, name):
    from scripts.build_research_baseline import _resolve_output

    relative = Path("docs/research/baselines") / name
    with pytest.raises(RuntimeError, match="output must"):
        _resolve_output(tmp_path, relative)


def test_manifest_generator_writes_to_explicit_output_and_refuses_overwrite(tmp_path):
    from scripts.build_research_baseline import write_manifest

    _manifest_repository(tmp_path)
    custom = Path("docs/research/baselines/2026-12-13-consolidated-sources.json")

    proposal = write_manifest(tmp_path, output=custom)

    output = tmp_path / custom
    assert output.is_file()
    assert json.loads(output.read_text(encoding="utf-8"))["commit"] == proposal["commit"]
    default_output = tmp_path / "docs/research/baselines/2026-12-10-integration-sources.json"
    assert not default_output.exists()
    output_bytes = output.read_bytes()
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "proposal preserved")
    with pytest.raises(RuntimeError, match="refusing to overwrite"):
        write_manifest(tmp_path, output=custom)
    assert output.read_bytes() == output_bytes

    script = Path(__file__).resolve().parents[2] / "scripts/build_research_baseline.py"
    cli_output = Path("docs/research/baselines/2026-12-13-cli-sources.json")
    completed = subprocess.run(
        [sys.executable, str(script), "--repository", str(tmp_path),
         "--output", cli_output.as_posix()],
        capture_output=True, text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert (tmp_path / cli_output).is_file()
