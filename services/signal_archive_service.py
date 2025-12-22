"""Signal archiving service.

Encapsulates archiving logic so UI doesn't manipulate storage directly.
"""

from __future__ import annotations

from typing import Any, Dict, List, Set


class SignalArchiveService:
    def __init__(self, data_storage):
        self.data_storage = data_storage

    def list_archived(self, limit: int = 200) -> List[Dict[str, Any]]:
        return self.data_storage.get_archived_smart_money_signals(limit=limit)

    def archived_ids(self) -> Set[str]:
        return {s.get('id') for s in self.list_archived(limit=1000) if s.get('id')}

    def archive(self, signal: Dict[str, Any]) -> None:
        self.data_storage.archive_smart_money_signal(signal)
