"""The DeepSeek V4.1 provider behind the two generative Others pages.

No test reaches the network: ``_chat`` / ``compose_market`` are replaced with
deterministic seams.  What is asserted here is the part that would silently hurt
the product — a key echoed in a payload, a fenced reply parsed as garbage, an
item that does not match the requested shape shown to a user, a generation
replaced by a cached one, or a 403 read as a bad key.
"""
from __future__ import annotations

import io
import json
import urllib.error

import pytest

import config
from providers import ai_commentary
from providers.ai_commentary import AiError

MOVERS = [
    {"asset": "GOLD", "symbol": "GLD", "price": 379.0, "change_pct": 1.2},
    {"asset": "USDJPY", "symbol": "USDJPY", "price": 157.9, "change_pct": -0.1},
]
NEWS = [{"headline": "Oil rises", "body": "Brent rose 0.8%."}]
LONG = "Gold advanced as the dollar softened and real yields eased, keeping demand for the metal firm through the session despite mixed equity risk appetite."
SHORT = "Gold rose."


def test_the_provider_is_disabled_without_a_key(monkeypatch) -> None:
    monkeypatch.setattr(config, "VYCEAI_API_KEY", None)
    info = ai_commentary.provider_info()
    assert info == {
        "provider": "vyceai",
        "model": "deepseek-v4.1",
        "base_url": "https://vyceai.com/v1",
        "enabled": False,
        "status": "disabled",
        "reason": "VYCEAI_API_KEY is not configured",
    }
    assert ai_commentary.enabled() is False


def test_provider_info_never_echoes_the_key(monkeypatch) -> None:
    monkeypatch.setattr(config, "VYCEAI_API_KEY", "sk-secret-value")
    info = ai_commentary.provider_info()
    assert info["enabled"] is True
    assert "sk-secret" not in json.dumps(info)


def test_a_fenced_reply_is_parsed_and_prose_is_tolerated() -> None:
    assert ai_commentary._json_block('```json\n{"score": 81}\n```') == {"score": 81}
    assert ai_commentary._json_block('Here you go: {"items": []} — done') == {"items": []}
    with pytest.raises(AiError) as failure:
        ai_commentary._json_block("no object here")
    assert failure.value.code == "bad_json"


def test_compose_market_keeps_only_items_that_match_the_requested_shape(monkeypatch) -> None:
    reply = {
        "summary": "Gold firmed while the yen slipped.",
        "items": [
            {"asset": "GOLD", "headline": LONG, "score": 9},
            {"asset": "NOT-LISTED", "headline": LONG, "score": 4},
            {"asset": "USDJPY", "headline": SHORT, "score": 4},
            {"asset": "USDJPY", "headline": LONG, "score": 99},
        ],
    }
    monkeypatch.setattr(ai_commentary, "_chat", lambda *args, **kwargs: json.dumps(reply))
    payload = ai_commentary.compose_market(MOVERS, NEWS)
    assert [item["asset"] for item in payload["items"]] == ["GOLD"]
    assert payload["items"][0]["score"] == 9
    assert payload["requested"] == 2
    assert payload["summary"] == "Gold firmed while the yen slipped."


def test_compose_market_fails_loudly_when_nothing_survives(monkeypatch) -> None:
    monkeypatch.setattr(ai_commentary, "_chat", lambda *args, **kwargs: json.dumps(
        {"items": [{"asset": "NOT-LISTED", "headline": LONG, "score": 3}]}
    ))
    with pytest.raises(AiError) as failure:
        ai_commentary.compose_market(MOVERS, NEWS)
    assert failure.value.code == "bad_json"


def test_a_complete_reply_costs_one_call(monkeypatch) -> None:
    calls = []
    reply = json.dumps({"summary": "Both moved.", "items": [
        {"asset": "GOLD", "headline": LONG, "score": 9},
        {"asset": "USDJPY", "headline": LONG, "score": 4},
    ]})
    monkeypatch.setattr(ai_commentary, "_chat", lambda *args, **kwargs: calls.append(args[0]) or reply)
    payload = ai_commentary.compose_market(MOVERS, NEWS)
    assert len(calls) == 1
    assert [item["asset"] for item in payload["items"]] == ["GOLD", "USDJPY"]


def test_a_short_reply_is_completed_by_one_missing_only_retry(monkeypatch) -> None:
    prompts = []
    replies = [
        json.dumps({"summary": "Gold firmed.", "items": [{"asset": "GOLD", "headline": LONG, "score": 9}]}),
        json.dumps({"summary": "The yen slipped.", "items": [{"asset": "USDJPY", "headline": LONG, "score": 4}]}),
    ]

    def fake_chat(messages, *args, **kwargs):
        prompts.append(messages)
        return replies[len(prompts) - 1]

    monkeypatch.setattr(ai_commentary, "_chat", fake_chat)
    payload = ai_commentary.compose_market(MOVERS, NEWS)
    assert len(prompts) == 2
    retry = prompts[1][1]["content"]
    assert "- USDJPY" in retry and "- GOLD" not in retry
    assert [item["asset"] for item in payload["items"]] == ["GOLD", "USDJPY"]
    assert payload["requested"] == 2


def test_a_failed_retry_keeps_the_first_reply(monkeypatch) -> None:
    replies = iter([
        json.dumps({"summary": "Gold firmed.", "items": [{"asset": "GOLD", "headline": LONG, "score": 9}]}),
        AiError("timeout", "no response"),
    ])

    def fake_chat(*args, **kwargs):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(ai_commentary, "_chat", fake_chat)
    payload = ai_commentary.compose_market(MOVERS, NEWS)
    assert [item["asset"] for item in payload["items"]] == ["GOLD"]
    assert payload["summary"] == "Gold firmed."


def test_compose_market_needs_at_least_one_instrument() -> None:
    with pytest.raises(AiError) as failure:
        ai_commentary.compose_market([], NEWS)
    assert failure.value.code == "no_input"


@pytest.mark.parametrize(("score", "band"), [(85, "high"), (70, "high"), (50, "elevated"), (30, "low"), (10, "low")])
def test_the_risk_band_is_derived_from_the_score(monkeypatch, score: int, band: str) -> None:
    monkeypatch.setattr(ai_commentary, "_chat", lambda *args, **kwargs: json.dumps(
        {"score": score, "rationale": "Shipping risk and energy prices.", "factors": ["Red Sea", "Oil", "Yields"]}
    ))
    payload = ai_commentary.assess_geopolitical(NEWS)
    assert payload["score"] == score
    assert payload["band"] == band
    assert payload["factors"] == ["Red Sea", "Oil", "Yields"]


def test_an_out_of_range_risk_score_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(ai_commentary, "_chat", lambda *args, **kwargs: json.dumps(
        {"score": 130, "rationale": "too high", "factors": []}
    ))
    with pytest.raises(AiError) as failure:
        ai_commentary.assess_geopolitical(NEWS)
    assert failure.value.code == "bad_json"


def test_a_run_is_memoized_until_an_explicit_refresh(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(ai_commentary, "STORE", tmp_path / "ai-news")
    calls = []

    def fake_compose(movers, context):
        calls.append((len(movers), len(context)))
        return {"summary": f"run {len(calls)}", "items": [{"asset": "GOLD", "headline": LONG, "score": 7}], "requested": 2}

    monkeypatch.setattr(ai_commentary, "compose_market", fake_compose)
    first = ai_commentary.generate_market(MOVERS, NEWS)
    second = ai_commentary.generate_market(MOVERS, NEWS)
    assert len(calls) == 1
    assert second["generated_at"] == first["generated_at"]
    assert first["status"] == "ai_generated" and first["model"] == "deepseek-v4.1"
    refreshed = ai_commentary.generate_market(MOVERS, NEWS, refresh=True)
    assert len(calls) == 2
    assert refreshed["generated_at"] != first["generated_at"]


def test_a_corrupt_run_file_is_ignored(monkeypatch, tmp_path) -> None:
    store = tmp_path / "ai-news"
    store.mkdir()
    (store / "market.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(ai_commentary, "STORE", store)
    assert ai_commentary.read_run("market") is None


def test_the_edge_403_is_reported_with_its_hint(monkeypatch) -> None:
    monkeypatch.setattr(config, "VYCEAI_API_KEY", "sk-test")

    def forbidden(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://vyceai.com/v1/chat/completions", 403, "Forbidden", {},
            io.BytesIO(b'{"error":"error code: 1010"}'),
        )

    monkeypatch.setattr(ai_commentary.urllib.request, "urlopen", forbidden)
    with pytest.raises(AiError) as failure:
        ai_commentary._post("/chat/completions", {"model": "deepseek-v4.1"})
    assert failure.value.code == "http_403"
    assert "Cloudflare 1010" in failure.value.detail


def test_generation_without_a_key_fails_as_not_configured(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(ai_commentary, "STORE", tmp_path / "ai-news")
    monkeypatch.setattr(config, "VYCEAI_API_KEY", None)
    with pytest.raises(AiError) as failure:
        ai_commentary.generate_market(MOVERS, NEWS, refresh=True)
    assert failure.value.code == "not_configured"
