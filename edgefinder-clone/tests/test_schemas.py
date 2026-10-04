"""Executable contract tests for canonical market-intelligence records."""
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from api.schemas import (
    Bar,
    EconomicEvent,
    FactorObservation,
    Instrument,
    Provenance,
    ScoreSnapshot,
)

UTC = timezone.utc
OBSERVED_AT = datetime(2026, 9, 7, 14, 30, tzinfo=UTC)
RETRIEVED_AT = datetime(2026, 9, 7, 14, 30, 2, tzinfo=UTC)


def provenance(**overrides):
    payload = {
        "source": "development-fixture",
        "provider_symbol": "USOIL",
        "observed_at": OBSERVED_AT,
        "retrieved_at": RETRIEVED_AT,
        "timezone": "UTC",
        "status": "fixture",
        "freshness_seconds": 2,
        "license_scope": "internal-display",
    }
    payload.update(overrides)
    return payload


def test_instrument_requires_canonical_identity_and_mapping():
    instrument = Instrument(
        id="instrument:usoil:fixture",
        symbol="USOIL",
        name="US Oil",
        asset_class="commodities",
        subclass="energy",
        sector="energy",
        instrument_type="cfd_or_reference",
        currency="USD",
        provider_symbols={"market_data": "USOIL"},
        provider_symbol="USOIL",
    )
    assert instrument.id.startswith("instrument:")
    assert instrument.provider_symbols["market_data"] == "USOIL"


def test_provenance_supports_stale_and_disabled_states():
    stale = Provenance(**provenance(status="stale", is_stale=True, quality_flags=["last_good_cache"]))
    disabled = Provenance(**provenance(status="disabled", provider_symbol=None, observed_at=None))
    assert stale.is_stale is True
    assert disabled.provider_symbol is None


def test_bar_rejects_invalid_price_range():
    with pytest.raises(ValidationError):
        Bar(
            **provenance(),
            timeframe="1D",
            timestamp=OBSERVED_AT,
            open=70,
            high=68,
            low=69,
            close=69.5,
            volume=100,
            volume_type="tick",
        )


def test_factor_normalization_is_bounded():
    factor = FactorObservation(
        **provenance(),
        key="technical_trend",
        label="Technical trend",
        instrument_id="instrument:usoil:development",
        raw_value=0.8,
        raw_unit="normalized",
        normalized_value=0.8,
        direction="constructive",
        weight=0.35,
        contribution=2.8,
        calculation_version="edgefinder-v0",
        quality="development_fixture",
    )
    assert -1 <= factor.normalized_value <= 1

    with pytest.raises(ValidationError):
        FactorObservation(
            **provenance(),
            key="bad",
            label="Bad factor",
            instrument_id="instrument:usoil:development",
            normalized_value=1.1,
            direction="mixed",
            weight=0.1,
            quality="invalid",
        )


def test_score_allows_insufficient_data_without_fabricated_score():
    snapshot = ScoreSnapshot(
        instrument_id="instrument:usoil:fixture",
        score=None,
        direction="insufficient_data",
        completeness=0.35,
        model_version="edgefinder-v0",
        calculated_at=RETRIEVED_AT,
    )
    assert snapshot.score is None
    assert snapshot.direction == "insufficient_data"


def test_event_requires_stable_id_and_impact():
    event = EconomicEvent(
        **provenance(provider_symbol=None),
        event_id="evt-eia-2026-09-09",
        title="EIA crude oil inventories",
        country="US",
        currency="USD",
        impact="high",
        scheduled_at=datetime(2026, 9, 9, 14, 30, tzinfo=UTC),
        forecast="-1.2M",
    )
    assert event.event_id.startswith("evt-")
