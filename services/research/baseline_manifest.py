"""Load the additive research source scope with hashes of current bytes."""
import hashlib
import json
from pathlib import Path

from .contracts import CodeBaseline


_BASELINE = Path("docs/research/baselines/2026-12-01.json")
_INTEGRATION = Path("docs/research/baselines/2026-12-10-integration-sources.json")
_CONSOLIDATED = Path("docs/research/baselines/2026-12-13-consolidated-sources.json")
_EXPLICIT_SOURCES = (
    "services/ict/replay.py",
    # Imported by G2/global tests outside the research-only selection; attest the loaded module.
    "scripts/audit_backtest_economics_history.py",
    "scripts/benchmark_research.py",
    "api/research.py",
    "services/research_dashboard.py",
    "scripts/research_dashboard.py",
    "tests/test_research_dashboard.py",
    "tests/test_research_api.py",
    # Imported by global tests after inserting tools/ on sys.path.
    "tools/api_watchdog.py",
    "tools/backup_ops_db.py",
    "tools/import_snapshots.py",
    "tools/restore_check.py",
)


def load_research_baseline(root: Path, *, approval_reference: str) -> CodeBaseline:
    """Return the synthetic research baseline without modifying its manifests."""
    original = json.loads((root / _BASELINE).read_text(encoding="utf-8"))
    names = set(original["source_manifest"])
    for manifest_path in (_INTEGRATION, _CONSOLIDATED):
        path = root / manifest_path
        if path.is_file():
            manifest = json.loads(path.read_text(encoding="utf-8"))
            names.update(manifest["source_manifest"])
    # capture_code rejects any loaded local module outside the baseline; a
    # global pytest process loads every collected test module, so attest the
    # whole tests tree, not only the research/backtest subsets.
    for folder in ("services/research", "tests"):
        names.update(
            path.relative_to(root).as_posix()
            for path in (root / folder).rglob("*.py")
        )
    names.update(_EXPLICIT_SOURCES)
    sources = {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest()
        for name in sorted(names)
    }
    return CodeBaseline(original["commit"], sources, (), approval_reference)
