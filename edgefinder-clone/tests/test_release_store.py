"""Release-store contracts — hermetic, no network, no Chrome.

The investing.com release store answers the Scorecard's Actual / Forecast /
Surprise cells from full publication history. These tests pin the integrity
rules that make that trustworthy: merges are idempotent and revision-aware, a
fixture row never overwrites a live row, consensus always describes ONE release
(the scheduled next event never displaces the last published actual), unit
conversion never mixes scales, and the API surface exposes the store for audit.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app
from providers import investing_calendar as inv

client = TestClient(app)


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """Point the release store at a temp dir and reset the memo cache."""
    releases_dir = tmp_path / "store" / "releases"
    raw_dir = tmp_path / "cache" / "investing_raw"
    monkeypatch.setattr(inv, "RELEASES_DIR", releases_dir)
    monkeypatch.setattr(inv, "RAW_DIR", raw_dir)
    inv._RELEASES_CACHE.clear()
    return releases_dir


def _release(occurrence_id: int, when: str, actual=None, forecast=None, previous=None,
             unit="%", reference_period="Aug", event_id=733) -> dict:
    return {
        "occurrence_id": occurrence_id,
        "event_id": event_id,
        "occurrence_time": when,
        "date": when[:10],
        "reference_period": reference_period,
        "actual": actual,
        "forecast": forecast,
        "previous": previous,
        "unit": unit,
        "preliminary": False,
        "actual_to_forecast": "neutral",
        "revised_to_previous": "neutral",
    }


# --- mapping (event identity) ---------------------------------------------------


def test_price_index_rows_mine_the_year_over_year_event():
    """The three inflation rows are YoY, so they must mine the YoY events.

    The reference Scorecard print (GOLD, 14/09/2026) shows PPI YoY 5.40% /
    5.30% / +0.10% — event 734 ("PPI YoY"). Event 238 is "PPI MoM" (values
    ~0.0–0.4%), and mining it into the YoY row displayed a month-over-month
    reading under a year-over-year label. CPI 733 and Core PCE 905 are the YoY
    events on the same calendar. Pinned here so the variant cannot drift again.
    """
    assert inv.EVENT_IDS["CPI YoY"]["id"] == 733
    assert inv.EVENT_IDS["PPI YoY"]["id"] == 734
    assert inv.EVENT_IDS["PCE YoY"]["id"] == 905


# --- event identity (the mapping guard) -----------------------------------------

# The names the source itself returned for these ids (captured 15/09/2026 from
# br.investing.com; www.investing.com returns the English wording). They are the
# evidence that each id is the indicator the row claims — the check that would
# have caught "PPI YoY" being fed by the MoM event.
CAPTURED_TITLES = {
    "CPI YoY": "IPC EUA - Inflação nos Estados Unidos (Anual)",
    "PPI YoY": "EUA - Índice de Preços ao Produtor (Anual)",
    "GDP Growth QoQ": "PIB EUA - Produto Interno Bruto (Trimestral)",
    "Manufacturing PMIS": "EUA - Índice de atividade dos gerentes de compras (PMI) Industrial do ISM",
    "Services PMIS": "EUA - Índice de atividade dos gerentes de compras (PMI) ISM Não-Manufatura",
    "Retail Sales MoM": "EUA - Vendas no Varejo (Mensal)",
    "Consumer Confidence": "EUA - Confiança do Consumidor Conference Board (CB)",
    "Non-Farm Payroll": "EUA - Relatório de Emprego (Payroll) não-agrícola",
    "Unemployment Rate %": "Taxa de Desemprego nos EUA",
    "Weekly Jobless Claims": "EUA - Pedidos Iniciais por Seguro-Desemprego",
    "ADP Employment Change": "EUA - Variação de Empregos Privados Não-Agrícolas ADP",
    "JOLTS Job Openings": "EUA - Ofertas de Emprego JOLTS",
    "Interest Rates (Fed Funds)": "EUA - Taxa-alvo de Fundos da Reserva Federal (Fed)",
    "PCE YoY": "EUA - Núcleo do Índice de Preços das Despesas de Consumo Pessoal (PCE) (Anual)",
}


def test_every_mapping_declares_its_identity():
    """No key may rely on its id alone — the id is a pointer, not evidence."""
    for key, spec in inv.EVENT_IDS.items():
        assert spec.get("variant") in {"yoy", "mom", "qoq", "level"}, key
        assert spec.get("subject"), key


def test_captured_event_names_match_their_keys():
    assert set(CAPTURED_TITLES) == set(inv.EVENT_IDS)
    for key, name in CAPTURED_TITLES.items():
        ok, reason = inv.verify_event_name(key, name)
        assert ok, f"{key}: {reason}"


def test_english_titles_are_accepted_for_the_same_events():
    ok, reason = inv.verify_event_name("PPI YoY", "United States Producer Price Index (PPI) YoY")
    assert ok, reason
    ok, reason = inv.verify_event_name("GDP Growth QoQ", "United States GDP Growth Rate QoQ")
    assert ok, reason


def test_a_month_over_month_ppi_can_never_answer_the_ppi_yoy_row():
    """The exact failure the reference print exposed (event 238 into "PPI YoY")."""
    ok, reason = inv.verify_event_name("PPI YoY", "EUA - Índice de Preços ao Produtor (Mensal)")
    assert not ok and "mom" in reason
    ok, _ = inv.verify_event_name("PPI YoY", "United States Producer Price Index (PPI) MoM")
    assert not ok


def test_an_unrelated_event_is_rejected():
    ok, reason = inv.verify_event_name("PPI YoY", "United States Retail Sales MoM")
    assert not ok and reason
    ok, _ = inv.verify_event_name("Non-Farm Payroll", None)
    assert not ok


def test_a_capture_of_the_wrong_event_never_reaches_the_store(store, monkeypatch):
    """The gate sits in front of the write: a wrong event cannot overwrite data."""
    monkeypatch.setattr(inv, "fetch_occurrences", lambda specs, timeout_seconds=None: [{
        "event_id": specs[0]["id"],
        "ok": True,
        "event_name": "EUA - Índice de Preços ao Produtor (Mensal)",
        "occurrences": [{
            "occurrence_id": 1, "event_id": 734, "occurrence_time": "2026-09-10T12:30:00Z",
            "reference_period": "Ago", "actual": 0.4, "forecast": 0.4, "previous": 0.1, "unit": "%",
        }],
    }])

    summary = inv.update_releases(["PPI YoY"])

    assert summary["ok"] == 0 and summary["failed"] == 1
    assert "event_identity_mismatch" in summary["events"][0]["reason"]
    assert inv.load_releases("PPI YoY") is None  # the store was left untouched


def test_a_stored_payload_from_the_wrong_event_is_refused_at_read_time(store):
    """A store written before the guard existed is refused, not served."""
    inv.save_parsed_releases(
        "PPI YoY", 734, [_release(1, "2026-09-10T12:30:00Z", actual=0.4, forecast=0.4)],
        event_name="EUA - Índice de Preços ao Produtor (Mensal)",
    )

    assert inv.consensus_for_label("PPI YoY", "%") is None
    ok, reason = inv.store_identity("PPI YoY")
    assert not ok and "mom" in reason
    reported = {entry["key"]: entry for entry in inv.identity_report()}
    assert reported["PPI YoY"]["stored"] is True
    assert reported["PPI YoY"]["ok"] is False


def test_store_identity_checks_the_recorded_event_id(store):
    """Legacy payloads without a name are checked by id at least."""
    inv.save_parsed_releases("PPI YoY", 238, [_release(1, "2026-09-10T12:30:00Z", actual=0.4, forecast=0.4)])

    ok, reason = inv.store_identity("PPI YoY")
    assert not ok and "238" in reason


def test_a_matching_store_is_served_and_reported_ok(store):
    inv.save_parsed_releases(
        "PPI YoY", 734, [_release(1, "2026-09-10T12:30:00Z", actual=5.4, forecast=5.3)],
        event_name="EUA - Índice de Preços ao Produtor (Anual)",
    )

    block = inv.consensus_for_label("PPI YoY", "%")
    assert block["actual"] == 5.4
    assert block["source_event"] == "EUA - Índice de Preços ao Produtor (Anual)"
    ok, _ = inv.store_identity("PPI YoY")
    assert ok


# --- parse ---------------------------------------------------------------------


def test_parse_drops_epoch_sentinel():
    rows = [
        {"occurrence_time": "1970-01-01T09:00:00Z", "actual": 6.2, "forecast": None, "previous": 0, "occurrence_id": 1, "event_id": 733, "reference_period": "Dec", "unit": "%"},
        _release(2, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.4, previous=3.4),
    ]
    parsed = inv.parse_occurrences(rows)
    assert len(parsed) == 1
    assert parsed[0]["occurrence_time"].startswith("2026-09-11")


def test_parse_normalizes_portuguese_months():
    rows = [
        _release(1, "2026-09-10T12:30:00Z", actual=0.4, reference_period="Ago"),
        _release(2, "2026-10-01T14:00:00Z", actual=54.0, reference_period="Set", event_id=173),
        _release(3, "2026-07-02T12:30:00Z", actual=57.0, reference_period="jun", unit="K", event_id=227),
    ]
    parsed = inv.parse_occurrences(rows)
    # Rows come back oldest → newest (sort is by occurrence_time, not input order).
    assert [row["reference_period"] for row in parsed] == ["Jun", "Aug", "Sep"]


def test_parse_orders_oldest_to_newest():
    rows = [
        _release(3, "2026-09-11T12:30:00Z", actual=3.4),
        _release(1, "2026-08-11T12:30:00Z", actual=3.3),
        _release(2, "2026-07-11T12:30:00Z", actual=3.2),
    ]
    parsed = inv.parse_occurrences(rows)
    stamps = [row["occurrence_time"] for row in parsed]
    assert stamps == sorted(stamps)
    assert parsed[0]["date"] == "2026-07-11"
    assert parsed[-1]["date"] == "2026-09-11"


# --- merge integrity ------------------------------------------------------------


def test_merge_is_idempotent(store):
    first = inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.4, previous=3.4)])
    second = inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.4, previous=3.4)])
    assert first == second == 1
    payload = inv.load_releases("CPI YoY")
    assert payload["count"] == 1


def test_merge_accepts_revision_with_new_occurrence_id(store):
    inv.save_parsed_releases("CPI YoY", 733, [_release(555915, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.4)])
    inv.save_parsed_releases("CPI YoY", 733, [_release(556000, "2026-09-11T12:30:00Z", actual=3.5, forecast=3.4)])
    payload = inv.load_releases("CPI YoY")
    assert payload["count"] == 2
    # Newest revision wins at the top of the series (same timestamp, later id).
    assert payload["releases"][-1]["actual"] == 3.5


def test_fixture_row_never_overwrites_live_row(store):
    inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=3.4)], status="live")
    inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=99.0)], status="fixture")
    payload = inv.load_releases("CPI YoY")
    assert payload["releases"][-1]["actual"] == 3.4
    assert payload["releases"][-1]["status"] == "live"


# --- unit conversion ------------------------------------------------------------


def test_row_value_k_units_convert_to_thousands():
    # Site reports NFP in 'K' (thousands): 162 K -> 162.0 in a k row.
    assert inv._row_value(162, "K", "k") == 162.0
    # JOLTS is reported in 'M' (millions): 7.271 M -> 7271.0 in a k row.
    assert inv._row_value(7.271, "M", "k") == 7271.0
    # A count never fills a percent row.
    assert inv._row_value(162, "K", "%") is None
    # A percent never fills a count row.
    assert inv._row_value(3.4, "%", "k") is None


def test_row_value_percent_rows():
    assert inv._row_value(3.4, "%", "%") == 3.4
    assert inv._row_value(None, "%", "%") is None


# --- consensus selection ---------------------------------------------------------


def test_consensus_prefers_newest_published_over_scheduled(store):
    inv.save_parsed_releases("Retail Sales MoM", 256, [
        _release(1, "2026-08-15T12:30:00Z", actual=-0.6, forecast=0.1, previous=0.3, reference_period="Jul"),
        _release(2, "2026-09-16T12:30:00Z", actual=None, forecast=0.8, previous=-0.6, reference_period="Aug"),
    ])
    block = inv.consensus_for_label("Retail Sales MoM", "%")
    assert block is not None
    assert block["released"] is True
    assert block["actual"] == -0.6          # last published, not the scheduled row
    assert block["surprise"] == -0.7
    assert block["forecast_basis"] == "same_release"
    assert block["next_forecast"] == 0.8    # upcoming consensus travels alongside
    assert block["next_event_date"].startswith("2026-09-16")


def test_consensus_pending_when_no_release_published(store):
    inv.save_parsed_releases("GDP Growth QoQ", 375, [
        _release(1, "2026-09-30T12:30:00Z", actual=None, forecast=1.5, previous=1.2, reference_period="Q2"),
    ])
    block = inv.consensus_for_label("GDP Growth QoQ", "%")
    assert block["released"] is False
    assert block["forecast"] == 1.5
    assert block["surprise"] is None
    assert block["surprise_reason"] == "release pending"
    assert block["forecast_basis"] == "next_release"


def test_consensus_unknown_label_returns_none(store):
    assert inv.consensus_for_label("2 Yr Yield (21 day SMA)", "%") is None
    assert inv.consensus_for_label("Not A Real Row", "%") is None


def test_select_releases_published_filter(store):
    inv.save_parsed_releases("CPI YoY", 733, [
        _release(1, "2026-08-11T12:30:00Z", actual=3.2, forecast=3.1),
        _release(2, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.4),
        _release(3, "2026-10-14T12:30:00Z", actual=None, forecast=3.4, reference_period="Sep"),
    ])
    published = inv.select_releases("CPI YoY", published=True)
    assert len(published) == 2
    scheduled = inv.select_releases("CPI YoY", published=False)
    assert len(scheduled) == 1


# --- scorecard wiring ------------------------------------------------------------


def test_scorecard_uses_store_before_calendar(store, monkeypatch):
    # Store has the release: the calendar feed must not be consulted at all.
    inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.1, previous=3.2)])

    def _explode(label, events):  # the feed path must never be reached
        raise AssertionError("calendar feed consulted despite store hit")

    monkeypatch.setattr("api.scorecard_service.consensus_for", _explode)
    from api import scorecard_service as svc
    block = svc._consensus_block("CPI YoY", "%", [])
    assert block["released"] is True
    assert block["actual"] == 3.4
    assert block["surprise"] == 0.3


def test_scorecard_falls_back_to_calendar_feed(store, monkeypatch):
    # No store rows: the ForexFactory path answers as before.
    from api import scorecard_service as svc

    class FakeEvent:
        title = "CPI y/y"
        country = "US"
        impact = "High"
        when = __import__("datetime").datetime(2026, 9, 11, 12, 30, tzinfo=__import__("datetime").timezone.utc)
        forecast_raw = "3.1%"
        previous_raw = "3.2%"
        actual_raw = "3.4%"

        forecast = 3.1
        previous = 3.2
        actual = 3.4
        unit = "%"
        released = True

        def as_dict(self):
            return {"title": self.title, "country": self.country, "impact": self.impact,
                    "event_date": self.when.isoformat(), "forecast": 3.1, "previous": 3.2,
                    "actual": 3.4, "unit": "%", "released": True}

    monkeypatch.setattr(inv, "consensus_for_label", lambda label, unit: None)
    monkeypatch.setattr("api.scorecard_service.consensus_for", lambda label, events: {**FakeEvent().as_dict(), "source": "test", "surprise": 0.3, "surprise_reason": None})
    block = svc._consensus_block("CPI YoY", "%", [FakeEvent()])
    assert block is not None
    assert block["released"] is True
    assert block["actual"] == 3.4


# --- macro row integration --------------------------------------------------------


def test_macro_row_consumes_store_block(store):
    from api import scorecard_service as svc
    inv.save_parsed_releases("CPI YoY", 733, [
        _release(1, "2026-09-11T12:30:00Z", actual=3.4, forecast=3.1, previous=3.2, reference_period="Aug"),
    ])
    block = svc._consensus_block("CPI YoY", "%", [])
    row = svc._macro_row("CPI YoY", None, "%", None, None, None, None, "live",
                         "investing.com", "inflation", frequency="monthly", consensus=block)
    assert row["actual"] == 3.4
    assert row["forecast"] == 3.1
    assert row["surprise"] == 0.3
    assert row["sentiment"] == "Bullish"
    assert row["forecast_basis"] == "same_release"
    assert row["mark_basis_kind"] == "surprise"


# --- store freshness / job ---------------------------------------------------------


def test_store_updated_at_reads_newest_write(store):
    assert inv.store_updated_at() is None
    inv.save_parsed_releases("CPI YoY", 733, [_release(1, "2026-09-11T12:30:00Z", actual=3.4)])
    assert inv.store_updated_at() is not None


def test_coverage_reports_empty_indicators(store):
    from jobs.persist_releases import coverage
    result = coverage()
    assert result["indicators"] == len(inv.EVENT_IDS)
    assert result["empty"] == len(inv.EVENT_IDS)  # nothing stored yet in tmp dir


# --- API surface --------------------------------------------------------------------


def test_api_releases_store_lists_indicators(store):
    response = client.get("/api/releases")
    assert response.status_code == 200
    payload = response.json()
    keys = {item["key"] for item in payload["indicators"]}
    assert "CPI YoY" in keys
    assert payload["indicators"][0]["count"] == 0  # tmp store is empty


def test_api_releases_history_unknown_key(store):
    response = client.get("/api/releases/Not%20Real/history")
    assert response.status_code == 404


def test_api_releases_update_unknown_key(store):
    response = client.post("/api/releases/update", params={"only": "Not Real"})
    assert response.status_code == 404


def test_detached_release_refresh_is_queued_processed_and_polled(store, tmp_path, monkeypatch):
    import importlib

    api = importlib.import_module("api.main")
    from jobs import refresh_worker, persist_releases

    request_dir = tmp_path / "store" / "refresh_requests"
    monkeypatch.setattr(api.config, "STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(api.config, "API_EMBEDDED_WORKERS", False)
    monkeypatch.setattr(api, "_refresh_worker_health", lambda: {"alive": True})
    monkeypatch.setattr(refresh_worker, "_REQUESTS_PATH", request_dir)
    summary = {"ok": 1, "failed": 0, "requested": 1, "events": []}
    captured = []
    monkeypatch.setattr(inv, "update_releases", lambda keys=None: captured.append(keys) or summary)
    monkeypatch.setattr(persist_releases, "_append_job_log", lambda result: captured.append(result))

    response = client.post("/api/releases/update", params={"only": "CPI YoY"})
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    assert client.get(f"/api/releases/update/{job_id}").json()["status"] == "queued"

    refresh_worker._process_requests()
    completed = client.get(f"/api/releases/update/{job_id}")
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["summary"] == summary
    assert captured == [["CPI YoY"], summary]
    assert not (request_dir / f"{job_id}.processing").exists()


def test_detached_release_refresh_reports_failure(store, tmp_path, monkeypatch):
    import importlib

    api = importlib.import_module("api.main")
    from jobs import refresh_worker

    request_dir = tmp_path / "store" / "refresh_requests"
    monkeypatch.setattr(api.config, "STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(api.config, "API_EMBEDDED_WORKERS", False)
    monkeypatch.setattr(api, "_refresh_worker_health", lambda: {"alive": True})
    monkeypatch.setattr(refresh_worker, "_REQUESTS_PATH", request_dir)

    def fail(_keys):
        raise RuntimeError("capture unavailable")

    monkeypatch.setattr(inv, "update_releases", fail)
    response = client.post("/api/releases/update", params={"only": "CPI YoY"})
    job_id = response.json()["job_id"]
    refresh_worker._process_requests()
    assert client.get(f"/api/releases/update/{job_id}").json()["status"] == "failed"
    assert (request_dir / f"{job_id}.failed").exists()
    assert client.get("/api/releases/update/invalid").status_code == 400
