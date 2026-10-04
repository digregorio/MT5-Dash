"""Inventory source divergences and archive recoverable work, without overwrites.

Run from the official checkout. Generated caches, credentials and operational
state are deliberately outside source reconciliation. Runtime state belongs to
the official checkout and must never be replaced with another account's cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

EXCLUDED = {'.git', '.kilo', '.codex', '.freebuff', 'node_modules', 'dist',
            '__pycache__', '.pytest_cache', '.ruff_cache', 'data', 'logs',
            'prints', 'pages', 'recovered-worktrees'}
EXTENSIONS = {'.py', '.jsx', '.js', '.ts', '.tsx', '.css', '.json', '.md',
              '.bat', '.toml', '.ini', '.html', '.txt', '.yml', '.yaml'}
ROOT = Path(__file__).resolve().parents[1]


def inventory(root):
    result = {}
    def walk(folder):
        for path in folder.iterdir():
            if path.name in EXCLUDED or path.is_symlink():
                continue
            if path.is_dir():
                walk(path)
            elif (path.suffix in EXTENSIONS or path.name in {'.gitignore', '.env.example', '.cursorrules'}) and not path.name.startswith('.env'):
                result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    walk(root)
    return result


def reconcile(source, archive=False):
    official, other = inventory(ROOT), inventory(source)
    only_other = sorted(other.keys() - official.keys())
    changed = sorted(p for p in official.keys() & other.keys() if official[p] != other[p])
    report = {'official_root': str(ROOT), 'reference_root': str(source),
              'official_only': sorted(official.keys() - other.keys()),
              'reference_only': only_other, 'different': changed,
              'equal_count': len(official.keys() & other.keys()) - len(changed)}
    if archive:
        target = ROOT / 'recovered-worktrees' / 'codex-7b1e'
        target.mkdir(parents=True, exist_ok=True)
        for name in only_other + changed:
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists() and dest.read_bytes() != (source / name).read_bytes():
                raise RuntimeError(f'Archive already differs: {name}')
            if not dest.exists():
                shutil.copy2(source / name, dest)
        (ROOT / 'docs' / 'WORKTREE_INVENTORY.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--archive', action='store_true')
    args = parser.parse_args()
    print(json.dumps(reconcile(args.source.resolve(), args.archive), indent=2))
