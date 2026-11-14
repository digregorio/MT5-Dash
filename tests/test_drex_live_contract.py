"""Live contract for the Drex batteries (Task 8).

The ONLY test file that talks to the real provider. The whole network block
comes from the ``_no_network`` autouse fixture in conftest (plus the
collection-time skip), so these tests run only with ``PROVIDER_SMOKE=1``:

    $env:PROVIDER_SMOKE='1'; py -3.14 -m pytest tests/test_drex_live_contract.py -q

Each test is one real ``/systemone`` call (two total). Contract: no HTTP
error, and every question in the battery comes back answered (``score`` for
score questions, ``choice`` for choice questions). If the provider answers
422 again, STOP and read the error body before touching Tasks 9-10.
"""
from __future__ import annotations

import pytest

from services.ai import settings
from services.ai.drex_adapter import (
    _systemone,
    battery_questions,
    dst_battery_questions,
)


def _assert_battery_contract(qs, resp):
    answers = resp.get("answers")
    assert isinstance(answers, dict), f"missing answers envelope: {resp!r}"
    for name, q in qs.items():
        ans = answers.get(name)
        assert isinstance(ans, dict), f"question {name!r} unanswered: {answers!r}"
        if q["type"] == "score":
            assert "score" in ans, f"score question {name!r} missing 'score': {ans!r}"
        else:
            assert "choice" in ans, f"choice question {name!r} missing 'choice': {ans!r}"


@pytest.mark.live_provider
def test_live_battery_contract_ict():
    """Real provider accepts the ICT battery (string criteria) and answers it."""
    if not settings.api_key_4():
        pytest.skip("METATRADER_DASH_AI4_API_KEY not configured")
    qs = battery_questions()
    resp = _systemone({"symbol": "EURUSD"}, qs, settings.api_key_4(), timeout=30)
    _assert_battery_contract(qs, resp)


@pytest.mark.live_provider
def test_live_battery_contract_dst():
    """Real provider accepts the DST risk battery (string criteria) and answers it."""
    if not settings.api_key_4():
        pytest.skip("METATRADER_DASH_AI4_API_KEY not configured")
    qs = dst_battery_questions()
    resp = _systemone({"symbol": "EURUSD"}, qs, settings.api_key_4(), timeout=30)
    _assert_battery_contract(qs, resp)
