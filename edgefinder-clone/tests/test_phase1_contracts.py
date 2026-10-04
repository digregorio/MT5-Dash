"""Phase 1 acceptance tests: fixtures, response schemas, and score semantics."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from api.catalog import ASSETS, build_asset_overview
from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)
from api.schemas import (
    AssetOverviewResponse,
    Bar,
    CalendarResponse,
    ChartResponse,
    DataHealthResponse,
    EconomicEvent,
    FactorObservation,
    InstrumentListResponse,
    MacroOverviewResponse,
    Provenance,
    ScannerResponse,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "contracts" / "v1"


def test_versioned_fixture_metadata_is_present():
    payload = json.loads((FIXTURES / "usoil.json").read_text())
    assert payload["fixture_version"] == "contracts-v1"
    assert payload["instrument"]["provider_symbols"]["market_data"] == "development:USOIL"
    assert payload["instrument"]["provider_symbol"] is None


def test_golden_score_renormalizes_directional_factors():
    payload = json.loads((FIXTURES / "golden_score.json").read_text())
    weights = payload["weights"]
    values = payload["normalized_factors"]
    directional = [key for key in values if key != "volatility_regime"]
    directional_weight = sum(weights[key] for key in directional)
    score = round(sum(values[key] * weights[key] / directional_weight * 10 for key in directional), 2)
    assert directional_weight == payload["expected"]["directional_weight"]
    assert score == payload["expected"]["score"]
    assert payload["expected"]["volatility_contribution"] is None


def test_all_catalog_overviews_validate_as_canonical_responses():
    for record in ASSETS:
        response = client.get(f"/api/assets/{record['symbol']}/overview")
        assert response.status_code == 200
        parsed = AssetOverviewResponse.model_validate(response.json())
        assert parsed.instrument.id == record["id"]
        assert parsed.quote.instrument_id == record["id"]
        assert parsed.score.instrument_id == record["id"]
        assert parsed.score.completeness == 0.9
        assert all(factor.instrument_id == record["id"] for factor in parsed.score.factors)
        assert all(factor.contribution is None for factor in parsed.score.factors if factor.direction_role == "direction_neutral")


def test_all_collection_endpoints_validate_as_canonical_responses():
    InstrumentListResponse.model_validate(client.get("/api/instruments").json())
    ScannerResponse.model_validate(client.get("/api/scanner").json())
    DataHealthResponse.model_validate(client.get("/api/data-health").json())
    CalendarResponse.model_validate(client.get("/api/calendar").json())
    MacroOverviewResponse.model_validate(client.get("/api/macro/overview").json())
    ChartResponse.model_validate(client.get("/api/assets/USOIL/chart", params={"points": 20}).json())


@pytest.mark.parametrize("status,observed_at,is_stale,is_delayed", [
    ("fixture", "2026-09-07T14:30:00Z", False, False),
    ("stale", "2026-09-07T10:00:00Z", True, False),
    ("missing", None, False, False),
    ("error", None, False, False),
    ("disabled", None, False, False),
])
def test_quality_states_are_explicit(status, observed_at, is_stale, is_delayed):
    record = Provenance(
        source="test-provider",
        provider_symbol=None if status == "disabled" else "provider:USOIL",
        observed_at=observed_at,
        retrieved_at="2026-09-07T14:30:02Z",
        timezone="UTC",
        status=status,
        is_stale=is_stale,
        is_delayed=is_delayed,
    )
    assert record.status == status


def test_invalid_quality_state_flags_and_directional_neutral_contribution_fail():
    with pytest.raises(ValidationError):
        Provenance(source="test", observed_at="2026-09-07T14:30:00Z", retrieved_at="2026-09-07T14:30:02Z", timezone="UTC", status="stale")

    with pytest.raises(ValidationError):
        FactorObservation(
            source="test", provider_symbol="provider:USOIL", observed_at="2026-09-07T14:30:00Z", retrieved_at="2026-09-07T14:30:02Z", timezone="UTC", status="fixture",
            instrument_id="instrument:usoil:development", key="volatility_regime", label="Volatility", normalized_value=0.8,
            direction="elevated", direction_role="direction_neutral", weight=0.15, contribution=1.2,
            calculation_version="edgefinder-v0", quality="development_fixture",
        )


def test_score_exposes_conflict_metadata_when_directional_evidence_disagrees():
    snapshots = [AssetOverviewResponse.model_validate(client.get(f"/api/assets/{record['symbol']}/overview").json()).score for record in ASSETS]
    conflict = next((snapshot for snapshot in snapshots if snapshot.conflict), None)
    assert conflict is not None
    assert conflict.conflict_label
    assert conflict.strongest_positive_key
    assert conflict.strongest_negative_key
    assert conflict.dispersion is not None

    conflict_fixture = json.loads((FIXTURES / "conflict.json").read_text())
    assert conflict_fixture["expected"]["conflict"] is True


def test_unavailable_factor_cannot_be_smuggled_into_score():
    with pytest.raises(ValidationError):
        FactorObservation(
            source="test", provider_symbol="provider:USOIL", observed_at=None, retrieved_at="2026-09-07T14:30:02Z", timezone="UTC", status="missing",
            instrument_id="instrument:usoil:development", key="macro_context", label="Macro", normalized_value=None,
            direction="insufficient_data", weight=0.25, contribution=0.0,
            calculation_version="edgefinder-v0", quality="missing",
        )


def test_chart_timeframe_is_carried_into_each_bar():
    parsed = ChartResponse.model_validate(client.get("/api/assets/USOIL/chart", params={"timeframe": "4H", "points": 20}).json())
    assert parsed.timeframe == "4H"
    assert all(bar.timeframe == "4H" for bar in parsed.bars)
