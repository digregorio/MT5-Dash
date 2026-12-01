"""Physical identities, explicit classifications and research path guards."""
from collections.abc import Mapping, Sequence
import json
import os
from pathlib import Path
import unicodedata

from .contracts import AssetClassEntry, AssetClassMap, Config, ResearchError, fingerprint, immutable


def source_uid(broker_server: str, feed_label: str) -> str:
    values = [unicodedata.normalize('NFC', v.strip()) for v in (broker_server, feed_label)]
    if not all(values):
        raise ResearchError('invalid_source', 'server and feed must be explicit')
    return fingerprint(['source-v1', *values])


def freeze_aliases(symbols: Sequence[str], *, contract_path: Path | None = None) -> Config:
    # Import constants only: canonical_symbol() would consult config and mutable
    # environment-driven resources. The explicitly selected contract is data.
    from services.instrument_identity import _FALLBACK_ALIASES, _SUFFIXES, normalize_symbol
    aliases = dict(_FALLBACK_ALIASES)
    distinct = {}
    path = contract_path if contract_path is not None else Path(__file__).resolve().parents[2] / 'shared-contracts/instrument_aliases.v1.json'
    if path.is_file():
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
            if payload.get('schema_version') != 1 or not isinstance(payload.get('aliases'), dict):
                raise ResearchError('unsupported_alias_schema')
            aliases.update(payload['aliases'])
            distinct = payload.get('distinct_instruments', {})
        except (OSError, ValueError) as exc:
            raise ResearchError('invalid_alias_contract', str(exc)) from exc
    index = {}
    for canonical, names in aliases.items():
        for name in (canonical, *names):
            index.setdefault(normalize_symbol(name), canonical)
    # An explicit overlay wins over fallback aliases as in the shared contract.
    if path.is_file():
        for canonical, names in payload['aliases'].items():
            for name in (canonical, *names):
                index[normalize_symbol(name)] = canonical
    for name in distinct:
        index.pop(normalize_symbol(name), None)
    frozen = {}
    for raw in symbols:
        normalized = normalize_symbol(raw)
        canonical = index.get(normalized)
        if normalized in distinct:
            canonical = normalized
        if canonical is None:
            for suffix in _SUFFIXES:
                if normalized.endswith(suffix) and normalized[:-len(suffix)] in index:
                    canonical = index[normalized[:-len(suffix)]]
                    break
        if canonical is None:
            canonical = next((c for c in aliases if normalized.startswith(c)
                              and len(normalized) <= len(c) + 4), normalized)
        frozen[raw] = canonical
    return immutable(frozen)


def freeze_asset_classes(version: str, entries: Mapping[tuple[str, str], str]) -> AssetClassMap:
    allowed = {'forex', 'crypto', 'metals', 'indices', 'stocks', 'commodities', 'other', 'unknown'}
    if any(v not in allowed for v in entries.values()):
        raise ResearchError('invalid_asset_class')
    return AssetClassMap(version, tuple(AssetClassEntry(*key, value) for key, value in sorted(entries.items())))


def paths_overlap(path: Path, other: Path) -> bool:
    a, b = path.resolve(), other.resolve()
    aa, bb = os.path.normcase(str(a)), os.path.normcase(str(b))
    if aa == bb or aa.startswith(bb + os.sep):
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError:
        return False


def assert_research_path(path: Path, *, root: Path, forbidden: Sequence[Path]) -> Path:
    resolved = Path(path).resolve()
    base = Path(root).resolve()
    if not paths_overlap(resolved, base) or any(paths_overlap(resolved, Path(p)) for p in forbidden):
        raise ResearchError('unsafe_path', 'target outside research root or aliases protected storage')
    if resolved.name.casefold() in {'ops.sqlite', 'ops.sqlite-wal', 'ops.sqlite-shm'}:
        raise ResearchError('unsafe_path', 'operational storage name is reserved')
    return resolved
