from typing import Protocol

from ..contracts import ChunkRequest, FetchResult


class HistoricalProvider(Protocol):
    def fetch(self, request: ChunkRequest) -> FetchResult: ...
