"""Atomic plan persistence; corruption never revives a legacy plan."""
import json
import os
import tempfile
import threading
from dataclasses import asdict
from pathlib import Path
from services.automation_domain import AutomationPlan

DATA_DIR = Path(__file__).resolve().parents[1] / 'data'
AUTOMATION_FILE = DATA_DIR / 'automation_control.json'
LEGACY_FILE = DATA_DIR / 'alerts_config.json'


class AutomationRepository:
    _lock = threading.RLock()

    def __init__(self, path=AUTOMATION_FILE, legacy_path=None):
        self.path = Path(path)
        self.legacy_path = Path(legacy_path) if legacy_path else (LEGACY_FILE if self.path == AUTOMATION_FILE else self.path.with_name('alerts_config.json'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.load_error = None

    def load(self):
        with self._lock:
            try:
                if self.path.exists():
                    data = json.loads(self.path.read_text(encoding='utf-8'))
                elif self.legacy_path.exists():
                    data = json.loads(self.legacy_path.read_text(encoding='utf-8')).get('automation', {})
                else:
                    return AutomationPlan()
                if data.get('format') not in (None, 'automation-control/2', 'automation-control/3'):
                    raise ValueError('Unsupported automation format')
                return AutomationPlan.parse(data)
            except (OSError, ValueError, AttributeError) as exc:
                self.load_error = f'plan_unreadable: {exc}'
                return AutomationPlan()

    def save(self, plan):
        with self._lock:
            fd, temporary = tempfile.mkstemp(prefix='automation-', dir=self.path.parent)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    json.dump({'format': 'automation-control/3', **asdict(plan)}, handle, indent=2, allow_nan=False)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
                self.load_error = None
            finally:
                if os.path.exists(temporary): os.unlink(temporary)
        return plan

    def append_event(self, event):
        with self._lock:
            with self.path.with_name('automation_events.jsonl').open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n')
                handle.flush()
                os.fsync(handle.fileno())

    def list_events(self, limit=200, offset=0):
        from collections import deque
        with self._lock:
            try:
                with self.path.with_name('automation_events.jsonl').open(encoding='utf-8') as handle:
                    lines = deque(handle, maxlen=min(10000, max(1, limit + offset)))
            except OSError:
                return []
        result = []
        for line in reversed(lines):
            try:
                value = json.loads(line)
                if isinstance(value, dict): result.append(value)
            except ValueError:
                continue
        return result[offset:offset + limit]
