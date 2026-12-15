"""Registry dos 6 ativos do ORB a partir da ``OrbConfig``.

Fail-closed (``ResearchError('invalid_orb_config')``): nega ``US100``
(chave ou stem), stem duplicado (dois simbolos -> mesmo arquivo), ativo
ausente, chave extra e qualquer desvio do mapeamento canonico
``ASSET_STEMS`` da v1. Nao ha pooling: o registry apenas publica o mapa
simbolo -> stem; estatisticas por ativo pertencem as tasks posteriores.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from services.orb_research.configuration import OrbConfig
from services.orb_research.contracts import ASSET_STEMS
from services.research.contracts import ResearchError

__all__ = ["OrbRegistry"]


@dataclass(frozen=True)
class OrbRegistry:
    assets: Mapping[str, str]

    def __post_init__(self) -> None:
        assets = dict(self.assets)
        if any(asset == "US100" or stem == "US100" for asset, stem in assets.items()):
            raise ResearchError(
                "invalid_orb_config", "US100 is forbidden; use the six ASSET_STEMS symbols"
            )
        if len(set(assets.values())) != len(assets):
            raise ResearchError("invalid_orb_config", "duplicate asset stem in [assets]")
        missing = [symbol for symbol in ASSET_STEMS if symbol not in assets]
        if missing:
            raise ResearchError(
                "invalid_orb_config", f"missing asset(s) in [assets]: {', '.join(missing)}"
            )
        extra = [symbol for symbol in assets if symbol not in ASSET_STEMS]
        if extra:
            raise ResearchError(
                "invalid_orb_config", f"unexpected asset(s) in [assets]: {', '.join(extra)}"
            )
        for symbol, expected_stem in ASSET_STEMS.items():
            if assets[symbol] != expected_stem:
                raise ResearchError(
                    "invalid_orb_config",
                    f"asset stem mismatch for {symbol}: {assets[symbol]!r} != {expected_stem!r}",
                )
        object.__setattr__(self, "assets", MappingProxyType(assets))

    @classmethod
    def from_config(cls, cfg: OrbConfig) -> OrbRegistry:
        return cls(assets=dict(cfg.assets))

    @property
    def asset_ids(self) -> tuple[str, ...]:
        return tuple(ASSET_STEMS)

    def stem_for(self, asset_id: str) -> str:
        return self.assets[asset_id]

    def __contains__(self, asset_id: object) -> bool:
        return asset_id in self.assets

    def __len__(self) -> int:
        return len(self.assets)
