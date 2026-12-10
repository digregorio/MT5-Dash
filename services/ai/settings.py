"""Single AI credential for the whole project (MetaTrader Dash + edgefinder-clone).

One key, one file: ``.env.ai`` at the repository root, gitignored, read by every
AI feature in this project. The variable names are project-scoped on purpose —
``VYCEAI_API_KEY`` is the name other services use for *their* keys, so this
project never reads it.

* ``METATRADER_DASH_AI_API_KEY``   - the key (empty disables the caller)
* ``METATRADER_DASH_AI_BASE_URL``  - default ``https://integrate.api.nvidia.com/v1``
* ``METATRADER_DASH_AI_MODEL``     - default ``minimaxai/minimax-m3.1-flash``
  (generic chat default only; the ICT AI central runs Drex alone since
  MiniMax was removed from it on 2026-12-09 — see config.ICT_AI_REMOVED_ARMS)
* ``METATRADER_DASH_AI2_*``       - provider 2 (legacy anyrouter; no active arm)
* ``METATRADER_DASH_AI3_*``       - provider 3, NVIDIA NIM (minimaxai/*,
  also the default provider)

VyceAI arms were removed from the model race on 2026-11-25; the historical
``vyce_client.py`` module name is kept for the shared transport.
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

DEFAULT_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "minimaxai/minimax-m3.1-flash"
# Exact operational identities, not provider-wide prefixes. Never route these
# even if an old environment or an on-demand request still names them.
REMOVED_MODELS = ("stepfun-ai/step-5-preview", "moonshotai/kimi-k3.1-pro")
KEY_NAME = "METATRADER_DASH_AI_API_KEY"
BASE_URL_NAME = "METATRADER_DASH_AI_BASE_URL"
MODEL_NAME = "METATRADER_DASH_AI_MODEL"

# Provedor 2 (legado): anyrouter. Nenhum braço ativo o usa (o MiniMax foi
# promovido a principal na NVIDIA sob o id canônico minimaxai/...).
KEY2_NAME = "METATRADER_DASH_AI2_API_KEY"
BASE2_URL_NAME = "METATRADER_DASH_AI2_BASE_URL"
DEFAULT_BASE2_URL = "https://anyrouter.dev/api/v1"
# Prefixos resolvidos para o provedor 2 (mantido para histórico).
PROVIDER2_PREFIXES = ("minimax/", "minimax-")

# Provedor 3 (corrida de modelos + provedor padrão): NVIDIA NIM.
KEY3_NAME = "METATRADER_DASH_AI3_API_KEY"
BASE3_URL_NAME = "METATRADER_DASH_AI3_BASE_URL"
DEFAULT_BASE3_URL = "https://integrate.api.nvidia.com/v1"
PROVIDER3_PREFIXES = ("minimaxai/",)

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

# (Sem fallback ativo: o MiniMax foi promovido a principal na NVIDIA e o
# tier :free do WusRouter deixou de existir.)
FALLBACKS: dict[str, str] = {}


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
    """The project AI key ('' when unset — callers must treat that as disabled).

    Falls back to the NVIDIA credential (provider 3): NVIDIA is the
    default provider since the VyceAI race arms were removed.
    """
    return _get(KEY_NAME) or api_key_3()


def base_url() -> str:
    return _get(BASE_URL_NAME, DEFAULT_BASE_URL)


def model() -> str:
    name = _get(MODEL_NAME, DEFAULT_MODEL)
    return DEFAULT_MODEL if is_removed_model(name) else name


def is_removed_model(model: str) -> bool:
    return str(model or "").strip().lower() in REMOVED_MODELS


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

    NVIDIA NIM (provider 3) is the default: ``minimaxai/*``
    resolves to the NVIDIA credential, and any other
    model uses the default (NVIDIA) endpoint. Provider 4 (Nace/Drex) is for
    decision models in the financial sector; providers 5/6 are legacy
    (WusRouter / ExperientialLabs).
    """
    name = str(model or "")
    if is_removed_model(name):
        raise ValueError("removed model is not available")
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
        "provider": "nvidia",
        "model": model(),
        "base_url": base_url(),
        "enabled": bool(key),
        "key_env": KEY3_NAME,
        "status": "live" if key else "disabled",
        "reason": None if key else f"{KEY_NAME} is not configured",
    }
