from pathlib import Path
from typing import Protocol

from ..contracts import AdapterInput, AdapterResult, Config, DataRequirements


class ResearchAdapter(Protocol):
    strategy_id: str
    version: str

    def requirements(self, config: Config) -> DataRequirements: ...
    def run(self, data: AdapterInput, config: Config) -> AdapterResult: ...
    def implementation_files(self) -> tuple[Path, ...]: ...
