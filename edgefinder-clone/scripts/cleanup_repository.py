"""Repository cleanup script for edgefinder-clone.

Usage:
    py scripts/cleanup_repository.py            # dry-run: report only
    py scripts/cleanup_repository.py --apply     # actually delete

Safely removes:
1. Ephemeral scratch scripts and logs starting with `_` in the repository root.
2. Leftover Chrome test profiles (.chrome-*).
3. Old log dumps that are now rotated under logs/.

Dry-run lists every candidate before touching anything so history is never
lost by accident — the audit trail itself is preserved in git.
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SCRATCH_LOG_FILES = ["api_restart.log", "edgefinder_api.log", "edgefinder_web.log",
                     "_api.log", "_pytest_err.txt", "_pytest_out.txt"]


def collect_candidates():
    """Return (files, dirs) of scratch artifacts that would be removed."""
    import time

    files, dirs = [], []
    for item in ROOT_DIR.iterdir():
        if item.is_file() and item.name.startswith("_"):
            files.append(item)
        elif item.is_dir() and item.name.startswith(".chrome-"):
            dirs.append(item)
        elif item.is_file() and item.name in SCRATCH_LOG_FILES:
            files.append(item)
    # Bounded data retention (30d): regenerable captures and browser profiles.
    # Release stores and daily bars are durable truth and are never touched.
    now = time.time()
    for rel in ("data/cache/chrome_profiles", "data/cache/investing_raw"):
        base = ROOT_DIR / rel
        if not base.is_dir():
            continue
        for item in base.iterdir():
            try:
                if now - item.stat().st_mtime > 30 * 86400:
                    (dirs if item.is_dir() else files).append(item)
            except OSError:
                continue
    return files, dirs


def cleanup(apply: bool = False) -> int:
    files, dirs = collect_candidates()
    removed_files, removed_dirs = 0, 0

    print(f"Repository cleanup in: {ROOT_DIR}")
    print(f"Mode: {'APPLY' if apply else 'DRY-RUN'}")
    if not files and not dirs:
        print("Nothing to clean — repository is tidy.")
        return 0

    if files:
        print("\nScratch/log files:")
        for item in files:
            print(f"  {'[remove] ' if apply else '[skip]    '}{item.name}")
    if dirs:
        print("\nChrome profile directories:")
        for item in dirs:
            print(f"  {'[remove] ' if apply else '[skip]    '}{item.name}")

    if apply:
        for item in files:
            try:
                item.unlink(missing_ok=True)
                removed_files += 1
            except Exception as exc:
                print(f"Failed to remove {item.name}: {exc}", file=sys.stderr)
        for item in dirs:
            try:
                shutil.rmtree(item, ignore_errors=True)
                removed_dirs += 1
            except Exception as exc:
                print(f"Failed to remove {item.name}: {exc}", file=sys.stderr)
        print(f"\nCleanup finished! Removed {removed_files} files and {removed_dirs} directories.")
    else:
        print(f"\n{len(files)} file(s) and {len(dirs)} directory/dirs would be removed. "
              f"Re-run with --apply to delete.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Clean scratch artifacts from the repository root.")
    parser.add_argument("--apply", action="store_true",
                        help="Actually delete the listed artifacts (default is dry-run).")
    args = parser.parse_args()
    raise SystemExit(cleanup(apply=args.apply))