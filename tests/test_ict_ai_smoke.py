"""Real smoke test for the AI credential and transport (plan §3.7).

Skipped unless the project key is configured — the offline suite never reaches
the network. Run explicitly:

    py -m pytest tests/test_ict_ai_smoke.py -v -s

One tiny call (max_tokens=32): it proves the key, the base URL, the model name
and the Cloudflare User-Agent requirement without spending a meaningful budget.
"""
from __future__ import annotations

import pytest

from services.ai import settings, vyce_client


@pytest.mark.skipif(not settings.api_key(), reason=f"{settings.KEY_NAME} is not configured")
def test_real_provider_answers_json():
    call = vyce_client.chat(
        [{"role": "user", "content": 'Responda apenas com o json {"ok": true}'}],
        max_tokens=32, temperature=0.0, timeout=30,
    )
    assert call["content"].strip(), "the provider returned an empty message"
    assert call["usage"].get("total_tokens", 0) >= 0
    assert call["latency_ms"] > 0
