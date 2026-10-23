"""Manifest of the ``pages/`` Looker exports — evidence that stays out of git.

``pages/`` is 121 files / ~158 MB of captured reference exports: versioning it
directly needs a repository-size decision (git-lfs or a bulk commit) that is
still open (docs/PARITY_REGISTER.md D-50, the pending-decisions list). Until
that decision, this manifest freezes the evidence *integrity*: every file's
size and SHA-256, so a changed or missing capture is detectable and the
pages the register cites are identifiable. The manifest itself is small and
versioned under ``fixtures/``.

Usage::

    py scripts/pages_manifest.py            # write fixtures/pages_manifest.json
    py scripts/pages_manifest.py --verify   # exit 1 on any drift
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "pages"
OUT = ROOT / "fixtures" / "pages_manifest.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build() -> dict:
    if not PAGES.is_dir():
        raise SystemExit(f"{PAGES} is not present in this checkout")
    files = {}
    for path in sorted(PAGES.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(ROOT).as_posix()
        files[relative] = {"bytes": path.stat().st_size, "sha256": _sha256(path)}
    return {
        "contract": "pages-evidence-manifest/v1",
        "generated_at": datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
        "source": "pages/ (Looker Studio exports, reference evidence only)",
        "note": (
            "pages/ stays out of git pending the versioning decision (commit, "
            "git-lfs or this manifest). This manifest freezes its integrity: "
            "every capture the register cites is identified by size and hash."
        ),
        "file_count": len(files),
        "total_bytes": sum(entry["bytes"] for entry in files.values()),
        "files": files,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true",
                        help="compare the pages/ tree against the written manifest")
    args = parser.parse_args()
    if args.verify:
        if not OUT.exists():
            print(f"missing manifest: {OUT}")
            return 1
        stored = json.loads(OUT.read_text(encoding="utf-8"))
        current = build()
        drift = sorted(
            name for name in set(stored["files"]) | set(current["files"])
            if stored["files"].get(name) != current["files"].get(name)
        )
        if drift:
            print(f"drift in {len(drift)} file(s):")
            for name in drift:
                print(f"  {name}")
            return 1
        print(f"ok: {current['file_count']} files, {current['total_bytes']} bytes match the manifest")
        return 0
    payload = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {payload['file_count']} files, {payload['total_bytes']} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
