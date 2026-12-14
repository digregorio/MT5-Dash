"""Build an unsigned, additive research-source proposal from a clean commit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.research.fingerprints import _imports_and_resources, _local_paths
from services.research.hash_basis import classify_file_hash_basis, detect_hash_basis


ORIGINAL = Path("docs/research/baselines/2026-12-01.json")
PREDECESSOR = Path("docs/research/baselines/2026-12-03-integration-sources.json")
OUTPUT = Path("docs/research/baselines/2026-12-10-integration-sources.json")
REVIEW_BASE = "15bb796"
_RESERVED_OUTPUT_STEMS = {
    "con", "prn", "aux", "nul",
    *(f"com{index}" for index in range(10)),
    *(f"lpt{index}" for index in range(10)),
}
EXPLICIT_SOURCES = (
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


def _git(root, *args):
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()


def _clean_commit(root):
    if _git(root, "status", "--porcelain", "--untracked-files=all"):
        raise RuntimeError("a clean working tree is required before building a manifest")
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}")


def _inventory(root):
    result = set()
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if name not in (".git", "__pycache__", "node_modules")]
        for filename in files:
            if filename.endswith(".py"):
                result.add((Path(directory) / filename).relative_to(root).as_posix())
    return result


def _source_closure(root, declared):
    names = set(declared)
    inventory = _inventory(root)
    while True:
        additions = set()
        for name in sorted(names):
            source = (root / name).read_text(encoding="utf-8-sig")
            imports, _ = _imports_and_resources(name, source)
            parent = name.rpartition("/")[0]
            for module in imports:
                additions.update(_local_paths(module, parent, inventory) - names)
        if not additions:
            return names
        names.update(additions)


def build_manifest(repository=ROOT):
    """Return a proposal without writing it or modifying either predecessor."""
    root = Path(repository).resolve()
    head = _clean_commit(root)
    review_base = _git(root, "rev-parse", "--verify", f"{REVIEW_BASE}^{{commit}}")
    _git(root, "merge-base", "--is-ancestor", review_base, head)

    original = json.loads((root / ORIGINAL).read_text(encoding="utf-8"))
    predecessor = json.loads((root / PREDECESSOR).read_text(encoding="utf-8"))
    previous = predecessor["source_hashes"]
    predecessor_commit = predecessor.get("commit") or predecessor.get("target_head")
    if not predecessor_commit or predecessor_commit != review_base:
        raise RuntimeError("predecessor commit does not match the review base")
    if original.get("commit") != predecessor_commit:
        raise RuntimeError("original baseline and predecessor commits diverge")
    if not set(original["source_manifest"]) <= set(previous):
        raise RuntimeError("the additive predecessor omits original baseline sources")

    declared = set(previous)
    # Mirror baseline_manifest: a global pytest process loads every collected
    # test module and capture_code requires each loaded module to be attested.
    for folder in ("services/research", "tests"):
        declared.update(
            path.relative_to(root).as_posix()
            for path in (root / folder).rglob("*.py")
        )
    declared.update(EXPLICIT_SOURCES)
    names = _source_closure(root, declared)
    if not set(previous) <= names:
        raise RuntimeError("additive closure dropped predecessor sources")
    tracked = set(_git(root, "ls-tree", "-r", "--name-only", head).splitlines())
    uncommitted = sorted(names - tracked)
    if uncommitted:
        raise RuntimeError(f"uncommitted_source: sources absent from HEAD: {uncommitted}")

    source_bytes = {name: (root / name).read_bytes() for name in sorted(names)}
    mixed = [name for name, data in source_bytes.items() if classify_file_hash_basis(data) == "mixed"]
    if mixed:
        raise RuntimeError(f"mixed LF/CRLF within source files: {mixed}")
    source_manifest = {
        name: hashlib.sha256(data).hexdigest() for name, data in source_bytes.items()
    }
    added = sorted(names - set(previous))
    superseded = sorted(
        name for name in names & set(previous) if source_manifest[name] != previous[name]
    )
    unchanged = sorted(
        name for name in names & set(previous) if source_manifest[name] == previous[name]
    )
    return {
        "schema_version": 1,
        "status": "proposed",
        "predecessor": PREDECESSOR.as_posix(),
        "predecessor_commit": predecessor_commit,
        "commit": head,
        "review_range": f"{REVIEW_BASE}..{head}",
        "approval_reference": "",
        "approved_patch_hashes": [],
        "hash_basis": detect_hash_basis(source_bytes),
        "source_manifest": source_manifest,
        "added_sources": added,
        "superseded_sources": superseded,
        "unchanged_sources": unchanged,
        "delta_counts": {
            "added": len(added),
            "superseded": len(superseded),
            "unchanged": len(unchanged),
            "total": len(source_manifest),
        },
    }


def _resolve_output(root, output):
    relative = OUTPUT if output is None else Path(output)
    if relative.is_absolute() or ".." in relative.parts:
        raise RuntimeError(f"output must be a relative path under {OUTPUT.parent.as_posix()}: {relative}")
    if (relative.suffix != ".json" or ":" in relative.name
            or relative.name.endswith((".", " "))
            or relative.stem.casefold() in _RESERVED_OUTPUT_STEMS):
        raise RuntimeError(f"output must be a portable .json filename: {relative}")
    target = root / relative
    baselines = (root / OUTPUT.parent).resolve()
    if target.resolve().parent != baselines:
        raise RuntimeError(f"output must be under {OUTPUT.parent.as_posix()}: {relative}")
    return relative, target


def write_manifest(repository=ROOT, output=None):
    """Write the unsigned proposal only after the clean-commit checks succeed."""
    root = Path(repository).resolve()
    proposal = build_manifest(root)
    relative, output_path = _resolve_output(root, output)
    output = output_path
    payload = json.dumps(proposal, indent=2, sort_keys=True) + "\n"
    try:
        with output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
    except FileExistsError:
        raise RuntimeError(f"{relative.as_posix()} already exists; refusing to overwrite") from None
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    root = args.repository.resolve()
    proposal = write_manifest(root, output=args.output)
    output_display = OUTPUT if args.output is None else args.output
    counts = proposal["delta_counts"]
    print(
        f"proposal {output_display.as_posix()}: {counts['total']} sources; "
        f"{counts['added']} added, {counts['superseded']} superseded, "
        f"{counts['unchanged']} unchanged; hash_basis={proposal['hash_basis']}"
    )
    previous = json.loads((root / PREDECESSOR).read_text(encoding="utf-8"))["source_hashes"]
    for name in proposal["superseded_sources"]:
        print(f"SUPERSEDE {name} {previous[name]} -> {proposal['source_manifest'][name]}")
    for name in proposal["added_sources"]:
        print(f"ADD {name} {proposal['source_manifest'][name]}")
    print("approval_reference is empty; human review and a separate signature are required")


if __name__ == "__main__":
    main()
