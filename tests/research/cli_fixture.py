"""Small TOML writer for tests; no runtime TOML-writing dependency required."""
import json
from pathlib import Path

from services.research.contracts import to_jsonable


def toml(value):
    value = to_jsonable(value)
    if isinstance(value, dict):
        return '{'+', '.join(json.dumps(k)+' = '+toml(v) for k,v in value.items() if v is not None)+'}'
    if isinstance(value, list):
        return '['+', '.join(toml(v) for v in value)+']'
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def config(path, **values):
    path = Path(path)
    path.write_text('\n'.join(json.dumps(k)+' = '+toml(v) for k,v in values.items())+'\n', encoding='utf-8')
    return path
