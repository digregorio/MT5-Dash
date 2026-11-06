"""Single AI credential for the whole project (MetaTrader Dash + edgefinder-clone).

One key, one file: ``.env.ai`` at the repository root, gitignored, read by every
AI feature in this project. The variable names are project-scoped on purpose —
``VYCEAI_API_KEY`` is the name other services use for *their* keys, so this
project never reads it.

* ``METATRADER_DASH_AI_API_KEY``   - the key (empty disables the caller)
* ``METATRADER_DASH_AI_BASE_URL``  - default ``https://vyceai.com/v1``
* ``METATRADER_DASH_AI_MODEL``     - default ``deepseek-v4.1``
* ``METATRADER_DASH_AI2_*``       - provider 2 (minimax/* arms)
* ``METATRADER_DASH_AI3_*``       - provider 3, NVIDIA NIM (stepfun-ai/* arms)
* ``METATRADER_DASH_AI5_*``       - provider 5, WusRouter (GPT + MiniMax fallback)
* ``METATRADER_DASH_AI6_*``       - provider 6, ExperientialLabs (HY4)

Rules for every future AI feature:

* read the credential through this module (``from services.ai import settings``)
  or through the ``config.AI_*`` aliases — never a new per-feature env var;
* the key never goes into a payload, a log line or an error message;
* an empty key means the feature runs disabled/offline, never a crash.

The file is loaded lazily so tests can monkeypatch ``settings.API_KEY`` (or the
environment) after import and have every reader see it.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env.ai"

DEFAULT_BASE_URL = "https://vyceai.com/v1"
DEFAULT_MODEL = "deepseek-4.1-flash-1017"
KEY_NAME = "METATRADER_DASH_AI_API_KEY"
BASE_URL_NAME = "METATRADER_DASH_AI_BASE_URL"
MODEL_NAME = "METATRADER_DASH_AI_MODEL"

# Provedor 2 (corrida de modelos): modelos que vivem em outro endpoint.
KEY2_NAME = "METATRADER_DASH_AI2_API_KEY"
BASE2_URL_NAME = "METATRADER_DASH_AI2_BASE_URL"
DEFAULT_BASE2_URL = "https://anyrouter.dev/api/v1"
# Modelos servidos pelo provedor 2 (prefixo → provedor 2).
PROVIDER2_PREFIXES = ("minimax/", "minimax-")

# Provedor 3 (corrida de modelos): NVIDIA NIM, braços stepfun-ai/*.
KEY3_NAME = "METATRADER_DASH_AI3_API_KEY"
BASE3_URL_NAME = "METATRADER_DASH_AI3_BASE_URL"
DEFAULT_BASE3_URL = "https://integrate.api.nvidia.com/v1"
PROVIDER3_PREFIXES = ("stepfun-ai/", "stepfun-")

# Provedor 4 (corrida de modelos): Nace.AI / Drex (decision model para finanças).
KEY4_NAME = "METATRADER_DASH_AI4_API_KEY"
BASE4_URL_NAME = "METATRADER_DASH_AI4_BASE_URL"
DEFAULT_BASE4_URL = "https://console.nace.ai/v1"
PROVIDER4_PREFIXES = ("drex/", "drex-")

# Provedor 5: a URL não tem default intencionalmente. WusRouter deve ser
# configurado explicitamente no ambiente local, sem adivinhar endpoints.
KEY5_NAME = "METATRADER_DASH_AI5_API_KEY"
BASE5_URL_NAME = "METATRADER_DASH_AI5_BASE_URL"
PROVIDER5_PREFIXES = ("wusrouter/",)

# Provedor 6: ExperientialLabs. The credential can be provisioned locally from
# OpenCode's own provider configuration, but is copied only to the gitignored
# project .env.ai so the running worker never reads OpenCode config directly.
KEY6_NAME = "METATRADER_DASH_AI6_API_KEY"
BASE6_URL_NAME = "METATRADER_DASH_AI6_BASE_URL"
DEFAULT_BASE6_URL = "https://api.experientiallabs.ai/v1"
PROVIDER6_PREFIXES = ("experientiallabs/",)

# Fallback do MiniMax no WusRouter: a identidade persistida continua sendo a
# do braço primário, enquanto ``via_fallback`` informa a recuperação.
FALLBACKS = {
    "minimax/minimax-m3.1-flash": "wusrouter/minimax-m3.1-flash:free",
}


def fallback_model_for(model: str) -> str:
    """Equivalent fallback model name ('' when the arm has no fallback)."""
    return FALLBACKS.get(str(model or ""), "")

_cache: dict[str, Any] = {}


def _read_env_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE reader (no dependency, quotes and trailing comments tolerated)."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    out: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if value.startswith('"') and '"' in value[1:]:
            value = value[1:value.index('"', 1)]
        elif value.startswith("'") and "'" in value[1:]:
            value = value[1:value.index("'", 1)]
        else:  # strip an inline comment only on unquoted values
            if " #" in value:
                value = value.split(" #", 1)[0]
            value = value.strip()
        if key.strip():
            out[key.strip()] = value
    return out


def _env(name: str, default: str = "") -> str:
    """Real environment first, then ``.env.ai`` (dotenv never overrides the OS env)."""
    value = os.environ.get(name)
    if value:
        return value
    if "values" not in _cache:
        _cache["values"] = _read_env_file(ENV_FILE)
    return _cache["values"].get(name, default)


def _get(name: str, default: str = "") -> str:
    value = _env(name, default)
    return value.strip() if isinstance(value, str) else value


def api_key() -> str:
    """The project AI key ('' when unset — callers must treat that as disabled)."""
    return _get(KEY_NAME)


def base_url() -> str:
    return _get(BASE_URL_NAME, DEFAULT_BASE_URL)


def model() -> str:
    return _get(MODEL_NAME, DEFAULT_MODEL)


def api_key_2() -> str:
    return _get(KEY2_NAME)


def base_url_2() -> str:
    return _get(BASE2_URL_NAME, DEFAULT_BASE2_URL)


def api_key_3() -> str:
    return _get(KEY3_NAME)


def base_url_3() -> str:
    return _get(BASE3_URL_NAME, DEFAULT_BASE3_URL)


def api_key_4() -> str:
    return _get(KEY4_NAME)


def base_url_4() -> str:
    return _get(BASE4_URL_NAME, DEFAULT_BASE4_URL)


def api_key_5() -> str:
    return _get(KEY5_NAME)


def base_url_5() -> str:
    return _get(BASE5_URL_NAME)


def api_key_6() -> str:
    return _get(KEY6_NAME)


def base_url_6() -> str:
    return _get(BASE6_URL_NAME, DEFAULT_BASE6_URL)


def provider_for(model: str) -> tuple[str, str]:
    """(api_key, base_url) of the provider that serves ``model``.

    Provider 1 (VyceAI) is the default; models with a provider-2 prefix
    (e.g. ``minimax/...``) resolve to the second credential, models with a
    provider-3 prefix (e.g. ``stepfun-ai/...``) to the NVIDIA NIM one.
    Provider 4 (Nace/Drex) is for decision models in the financial sector;
    provider 5 is WusRouter and provider 6 is ExperientialLabs.
    """
    name = str(model or "")
    if name.startswith(PROVIDER4_PREFIXES):
        return api_key_4(), base_url_4()
    if name.startswith(PROVIDER5_PREFIXES):
        return api_key_5(), base_url_5()
    if name.startswith(PROVIDER6_PREFIXES):
        return api_key_6(), base_url_6()
    if name.startswith(PROVIDER3_PREFIXES):
        return api_key_3(), base_url_3()
    if name.startswith(PROVIDER2_PREFIXES):
        return api_key_2(), base_url_2()
    return api_key(), base_url()


def provider_info() -> dict[str, Any]:
    """Public description — never includes the key."""
    key = api_key()
    return {
        "provider": "vyceai",
        "model": model(),
        "base_url": base_url(),
        "enabled": bool(key),
        "key_env": KEY_NAME,
        "status": "live" if key else "disabled",
        "reason": None if key else f"{KEY_NAME} is not configured",
    }
