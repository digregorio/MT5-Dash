"""Inventario observacional de ancoras por ativo/arquivo (R9/R4).

O oraculo AEI-004 registra, por arquivo, ``anchor_targets_utc`` (timestamps
esperados sob o relogio declarado) e ``anchor_targets_found`` (presenca exata).
Este modulo transforma esse diagnostico no inventario exigido pela spec:

- ``consistent``: ao menos uma ancora exata encontrada e nenhuma
  incompatibilidade observada; cobertura publica expected/found/missing;
- ``not_available``: nenhuma ancora exata encontrada (ausencia de dado e
  incerteza, nao prova de relogio incorreto);
- ``not_applicable``: ativo sem ancora de sessao aplicavel (BTCUSD 24/7);
- ``inconsistent``: evidencia observada de incompatibilidade; bloqueia G2.

Presenca de ancora nao promove ``declared_only`` para verificado. O estado
``inconsistent`` nao e inferido de ausencia; ele so existe se um produtor
futuro o declarar com evidencia (o validador falha fechado).
"""
from __future__ import annotations

from collections.abc import Mapping

from services.orb_research.contracts import ASSET_STEMS

__all__ = ["build_anchor_inventory", "validate_anchor_inventory"]

_SOURCE = "oracle_report:files[i].anchor_targets_found"
# O oraculo publica stems como ``NAS100-equivalent-export``; o manifesto e o
# gate usam os seis IDs internos (chaves de ASSET_STEMS), sem duplicar ativos.
_ORACLE_TO_ASSET = {stem: asset for asset, stem in ASSET_STEMS.items()}
_STATUSES = frozenset(
    {"consistent", "inconsistent", "not_available", "not_applicable"}
)


def build_anchor_inventory(report) -> dict[str, dict]:
    """Constroi o inventario a partir do report do oraculo (reexecucao)."""
    files = report.get("files") if isinstance(report, Mapping) else None
    inventory: dict[str, dict] = {}
    for entry in files if isinstance(files, list) else []:
        if not isinstance(entry, Mapping):
            continue
        oracle_asset = entry.get("asset")
        if not isinstance(oracle_asset, str) or not oracle_asset:
            continue
        asset = _ORACLE_TO_ASSET.get(oracle_asset)
        if asset is None and oracle_asset in ASSET_STEMS:
            # Compatibilidade com relatores sinteticos que ja usam o ID interno.
            asset = oracle_asset
        if asset is None:
            # Arquivos fora dos seis ativos permitidos nao entram no
            # inventario; em particular, nunca promover US100 por rotulo.
            continue
        targets = entry.get("anchor_targets_utc")
        found = entry.get("anchor_targets_found")
        targets = dict(targets) if isinstance(targets, Mapping) else {}
        found = dict(found) if isinstance(found, Mapping) else {}
        expected_names = sorted(targets)
        found_names = [name for name in expected_names if bool(found.get(name))]
        missing = [name for name in expected_names if name not in found_names]
        if not expected_names:
            status = "not_applicable" if asset == "BTCUSD" else "not_available"
        elif not found_names:
            status = "not_available"
        else:
            status = "consistent"
        inventory[asset] = {
            "asset": asset,
            "source_file": entry.get("source_file"),
            "status": status,
            "source": _SOURCE,
            "coverage": {
                "expected": len(expected_names),
                "found": len(found_names),
                "missing": missing,
                "found_targets": {
                    name: targets[name] for name in found_names
                },
            },
        }
    # O inventario cobre os seis ativos mesmo quando o report nao traz
    # ``files`` (ausencia = not_available; BTC 24/7 = not_applicable).
    for asset in ASSET_STEMS:
        if asset in inventory:
            continue
        inventory[asset] = {
            "asset": asset,
            "source_file": None,
            "status": "not_applicable" if asset == "BTCUSD" else "not_available",
            "source": "oracle_report:missing_file_entry",
            "coverage": {
                "expected": 0,
                "found": 0,
                "missing": [],
                "found_targets": {},
            },
        }
    return inventory


def _coverage_problems(asset: str, coverage) -> list[str]:
    problems: list[str] = []
    if not isinstance(coverage, Mapping):
        return [f"anchor_inventory_invalid_coverage:{asset}"]
    expected = coverage.get("expected")
    found = coverage.get("found")
    missing = coverage.get("missing")
    found_targets = coverage.get("found_targets")
    if (
        not isinstance(expected, int)
        or isinstance(expected, bool)
        or expected < 0
        or not isinstance(found, int)
        or isinstance(found, bool)
        or found < 0
        or found > expected
        or not isinstance(missing, list)
        or len(missing) != expected - found
        or not isinstance(found_targets, Mapping)
        or len(found_targets) != found
    ):
        problems.append(f"anchor_inventory_invalid_coverage:{asset}")
    return problems


def validate_anchor_inventory(inventory) -> list[str]:
    """Valida o inventario; retorna problemas (vazio = valido para G2)."""
    problems: list[str] = []
    if not isinstance(inventory, Mapping):
        return [f"anchor_inventory_invalid:{type(inventory).__name__}"]
    if set(inventory) != set(ASSET_STEMS):
        problems.append(
            "anchor_inventory_assets_mismatch:"
            f"missing={sorted(set(ASSET_STEMS) - set(inventory))}, "
            f"extra={sorted(set(inventory) - set(ASSET_STEMS))}"
        )
    for asset, entry in inventory.items():
        if asset not in ASSET_STEMS:
            continue
        if not isinstance(entry, Mapping):
            problems.append(f"anchor_inventory_invalid_entry:{asset}")
            continue
        if entry.get("asset") != asset:
            problems.append(f"anchor_inventory_asset_mismatch:{asset}")
        status = entry.get("status")
        if not isinstance(status, str) or status not in _STATUSES:
            problems.append(f"anchor_inventory_unknown_status:{asset}={status!r}")
        elif status == "inconsistent":
            problems.append(f"anchor_inventory_inconsistent:{asset}")
        source = entry.get("source")
        if not isinstance(source, str) or not source:
            problems.append(f"anchor_inventory_missing_source:{asset}")
        problems.extend(_coverage_problems(asset, entry.get("coverage")))
    return problems
