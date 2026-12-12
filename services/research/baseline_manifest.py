"""Load the additive research source scope with hashes of current bytes."""
import hashlib
import json
from pathlib import Path

from .contracts import CodeBaseline


_BASELINE = Path("docs/research/baselines/2026-12-01.json")
_INTEGRATION = Path("docs/research/baselines/2026-12-10-integration-sources.json")
_EXPLICIT_SOURCES = (
    "services/ict/replay.py",
    "scripts/benchmark_research.py",
    "api/research.py",
    "services/research_dashboard.py",
    "scripts/research_dashboard.py",
    "tests/test_research_dashboard.py",
    "tests/test_research_api.py",
)


def load_research_baseline(root: Path, *, approval_reference: str) -> CodeBaseline:
    """Return the synthetic research baseline without modifying its manifests."""
    original = json.loads((root / _BASELINE).read_text(encoding="utf-8"))
    names = set(original["source_manifest"])
    integration_path = root / _INTEGRATION
    if integration_path.is_file():
        integration = json.loads(integration_path.read_text(encoding="utf-8"))
        names.update(integration["source_manifest"])
    for folder in ("services/research", "tests/research"):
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
