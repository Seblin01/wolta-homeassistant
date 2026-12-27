"""Tests for custom_components/wolta/sensor.py (TDD)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from custom_components.wolta.coordinator import WoltaCoordinator, WoltaData
from custom_components.wolta.sensor import (
    MONTHLY_COST_DESCRIPTIONS,
    SENSOR_DESCRIPTIONS,
    WoltaSensor,
    _measured_battery_value,
    async_setup_entry,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TOKEN = "tok-test-b6"
ENTRY_ID = "entry_b6"

RESULTS_FULL = {
    "status": "ready",
    "currency": "SEK",
    "period": {
        "start": "2025-01-01",
        "end": "2025-05-31",
        "n_days": 150,
    },
    "betyg": {
        "score_pct": 82.0,
        "holistic": {
            "score_on": 0.82,
            "score_off": 0.61,
            "gross_score_on": 0.85,
            "measured_period_sek": 9800.0,
            "measured_wear_sek": 340.0,
            "model_on_period_sek": 11200.0,
            "model_on_wear_sek": 410.0,
            "model_off_period_sek": 7100.0,
        },
        # factor 1.0 keeps existing native_value assertions (e.g. 9800.0) valid; the
        # x annual.factor multiplication itself is proven separately below with a
        # non-trivial factor (test_measured_battery_value_reads_period_times_factor).
        "annual": {"basis": "measured", "factor": 1.0},
        "price_skill": 0.74,
        "peer": {"n": 312, "percentile": 68},
        "components": [
            {"key": "timing", "label": "Laddtidpunkt", "captured": 0.80, "possible": 1.0, "possible_on": 0.95},
        ],
        "worst_days": [],
    },
    "decision": {
        "avg_annual_sek": 12500.0,
        "avg_battery_sek": 2900.0,
        "avg_solar_sek": 9600.0,
        "irr": 0.073,
        "payback_years": 8.5,
        "effective_capex": 85000.0,
        "years": [],
    },
    "history": {
        "yearly": [
            {"year": 2024, "total_sek": 11800.0},
            {"year": 2025, "total_sek": 12200.0},
        ],
        "breakeven_date": "2030-06-01",
        "breakeven_total_years": 5.5,
        "savings_today_sek": 18000.0,
        "paid_sek": 12500.0,
    },
}

RESULTS_EUR = {
    "status": "ready",
    "currency": "EUR",
    "period": {
        "start": "2025-01-01",
        "end": "2025-05-31",
        "n_days": 150,
    },
    "betyg": {
        "score_pct": 75.0,
        "holistic": {
            "score_on": 0.75,
            "score_off": 0.55,
            "gross_score_on": 0.78,
            "measured_period_sek": 800.0,
            "measured_wear_sek": 28.0,
            "model_on_period_sek": 950.0,
            "model_on_wear_sek": 33.0,
            "model_off_period_sek": 600.0,
        },
        "annual": {"basis": "measured", "factor": 1.0},
        "price_skill": 0.68,
        "peer": {"n": 200, "percentile": 55},
        "components": [],
        "worst_days": [],
    },
    "decision": None,
    "history": None,
}

RESULTS_NO_BETYG = {
    "status": "pending",
    "currency": "SEK",
    "period": {"start": "2025-01-01", "end": "2025-05-31", "n_days": 10},
    "betyg": None,
    "decision": None,
    "history": None,
}

RESULTS_NO_DECISION = {
    "status": "ready",
    "currency": "SEK",
    "period": {"start": "2025-01-01", "end": "2025-05-31", "n_days": 150},
    "betyg": {
        "score_pct": 80.0,
        "holistic": {
            "score_on": 0.80,
            "score_off": 0.58,
            "gross_score_on": 0.83,
            "measured_period_sek": 8000.0,
            "measured_wear_sek": 300.0,
            "model_on_period_sek": 9500.0,
            "model_on_wear_sek": 360.0,
            "model_off_period_sek": 6000.0,
        },
        "annual": {"basis": "measured", "factor": 1.0},
        "price_skill": 0.70,
        "peer": {"n": 280, "percentile": 60},
        "components": [],
        "worst_days": [],
    },
    "decision": None,
    "history": None,
}

RESULTS_NO_HISTORY = {
    "status": "ready",
    "currency": "SEK",
    "period": {"start": "2025-01-01", "end": "2025-05-31", "n_days": 150},
    "betyg": {
        "score_pct": 80.0,
        "holistic": {
            "score_on": 0.80,
            "score_off": 0.58,
            "gross_score_on": 0.83,
            "measured_period_sek": 8000.0,
            "measured_wear_sek": 300.0,
            "model_on_period_sek": 9500.0,
            "model_on_wear_sek": 360.0,
            "model_off_period_sek": 6000.0,
        },
        "annual": {"basis": "measured", "factor": 1.0},
        "price_skill": 0.70,
        "peer": {"n": 280, "percentile": 60},
        "components": [],
        "worst_days": [],
    },
    "decision": {
        "avg_annual_sek": 11000.0,
        "irr": 0.065,
        "payback_years": 9.0,
        "effective_capex": 75000.0,
        "years": [],
    },
    "history": None,
}


def _make_coordinator(results: dict, battery_params: dict | None = None) -> WoltaCoordinator:
    """Return a mocked WoltaCoordinator with given results."""
    coord = MagicMock(spec=WoltaCoordinator)
    coord.last_update_success = True
    coord.data = WoltaData(
        results=results,
        last_uploaded=datetime(2025, 5, 31, 0, 0, 0, tzinfo=timezone.utc),
        n_days=results["period"]["n_days"],
        pending=results.get("status") in ("pending", "running"),
        battery_params=battery_params,
    )
    return coord


def _make_entry(entry_id: str = ENTRY_ID) -> MagicMock:
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.unique_id = entry_id
    entry.data = {"token": "tok-test"}
    entry.runtime_data = None  # will be set per test
    return entry


# ---------------------------------------------------------------------------
# Helper: find sensor by key
# ---------------------------------------------------------------------------


def _sensor(key: str, results: dict, battery_params: dict | None = None) -> WoltaSensor:
    """Build a WoltaSensor for the given key with given results fixture."""
    coord = _make_coordinator(results, battery_params)
    entry = _make_entry()
    entry.runtime_data = coord

    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
    sensor = WoltaSensor(coordinator=coord, entry=entry, description=description)
    return sensor


# ---------------------------------------------------------------------------
# optimeringsbetyg
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_value():
    """Score is score_on * 100 rounded to 2 decimals."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert s.native_value == pytest.approx(82.0, abs=0.01)


def test_optimeringsbetyg_unit():
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert s.native_unit_of_measurement == "%"


def test_optimeringsbetyg_attributes():
    """Attributes must use real API keys; stale keys (diagnos/mal) must be absent."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    # Real keys present
    assert "peer_percentile" in attrs
    assert attrs["peer_percentile"] == 68
    assert "peer_n" in attrs
    assert attrs["peer_n"] == 312
    assert "annual_basis" in attrs
    assert attrs["annual_basis"] == "measured"
    assert "measured_period_sek" in attrs
    assert attrs["measured_period_sek"] == pytest.approx(9800.0)
    assert "measured_wear_sek" in attrs
    assert attrs["measured_wear_sek"] == pytest.approx(340.0)
    assert "price_skill" in attrs
    assert attrs["price_skill"] == pytest.approx(0.74)
    assert "components" in attrs
    # Stale keys must NOT be present
    assert "diagnos" not in attrs
    assert "mal" not in attrs
    assert "peer_percentil" not in attrs  # svensk v0.4.3-nyckel, ersatt i v0.4.4
    assert "komponenter" not in attrs
    assert "gap_sek" not in attrs  # utgått (nettoperiod-payload, 2026-07-27)


def test_optimeringsbetyg_publishes_negative_score_raw():
    """A negative grade is published as-is, NOT floored at 0.

    Since spec 2026-07-27 the grade is net of battery wear on both sides, so score_on has
    no lower bound: a plant cycling harder than is profitable lands below zero (worse than
    a passive battery). wolta.se refuses to render that as a number and shows an "under
    the baseline" state instead, but a sensor state is data, not a claim to a reader -
    flooring would make "at the baseline" and "far below it" indistinguishable in the
    recorder forever and hide the sign that automations act on. Entity stays available."""
    results = {**RESULTS_FULL, "betyg": {"holistic": {"score_on": -0.44}}}
    s = _sensor("optimeringsbetyg", results)
    assert s.available is True
    assert s.native_value == pytest.approx(-44.0, abs=0.01)


def test_optimeringsbetyg_does_not_clamp_above_100():
    """Upper end is raw too - the backend clamps score_on at 1.05, so 105 % reaches the
    sensor and is expected, not an error."""
    results = {**RESULTS_FULL, "betyg": {"holistic": {"score_on": 1.05}}}
    assert _sensor("optimeringsbetyg", results).native_value == pytest.approx(105.0, abs=0.01)


def test_optimeringsbetyg_unavailable_when_betyg_none():
    s = _sensor("optimeringsbetyg", RESULTS_NO_BETYG)
    assert s.available is False


def test_optimeringsbetyg_unavailable_when_score_on_missing():
    """None score_on → unavailable, no crash."""
    results = {
        **RESULTS_FULL,
        "betyg": {"holistic": {"score_on": None}},
    }
    s = _sensor("optimeringsbetyg", results)
    assert s.available is False


# ---------------------------------------------------------------------------
# batterivarde_ar
# ---------------------------------------------------------------------------


def test_batterivarde_ar_value_is_measured_battery_value():
    """v0.5.0 (plan 33): the sensor shows the grade's MEASURED battery value
    (holistic.measured_period_sek x annual.factor - factor is 1.0 in this fixture, so
    the value equals the raw period sum) – not decision.avg_annual_sek which is the
    ENTIRE plant's savings (solar+battery)."""
    s = _sensor("batterivarde_ar", RESULTS_FULL)
    assert s.native_value == pytest.approx(9800.0)


def test_batterivarde_ar_falls_back_to_modelled_battery_value():
    """Without grade but with decision → decision.avg_battery_sek (battery-only), NEVER
    the plant total."""
    results = {
        **RESULTS_FULL,
        "betyg": None,
    }
    s = _sensor("batterivarde_ar", results)
    assert s.native_value == pytest.approx(2900.0)


def test_batterivarde_ar_exposes_plant_total_attr():
    s = _sensor("batterivarde_ar", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert attrs.get("source") == "measured"
    assert attrs.get("plant_total_sek") == pytest.approx(12500.0)


def test_batterivarde_ar_unit_sek():
    s = _sensor("batterivarde_ar", RESULTS_FULL)
    assert s.native_unit_of_measurement == "SEK"


def test_batterivarde_ar_unit_eur():
    """EUR currency is used when results.currency == EUR."""
    # EUR profile has decision=None → unavailable, but we test unit when available
    results = {
        **RESULTS_FULL,
        "currency": "EUR",
        "decision": {
            "avg_annual_sek": 1200.0,
            "irr": 0.07,
            "payback_years": 8.0,
            "verdict": "keep",
        },
    }
    s = _sensor("batterivarde_ar", results)
    assert s.native_unit_of_measurement == "EUR"


def test_batterivarde_ar_available_from_grade_without_decision():
    """v0.5.0: measured battery value comes from the GRADE → available even when
    decision is missing (e.g. non-SE profiles)."""
    s = _sensor("batterivarde_ar", RESULTS_NO_DECISION)
    assert s.available is True
    assert s.native_value == pytest.approx(8000.0)
    assert s.extra_state_attributes.get("source") == "measured"


def test_batterivarde_ar_unavailable_without_grade_and_decision():
    results = {**RESULTS_NO_DECISION, "betyg": None}
    s = _sensor("batterivarde_ar", results)
    assert s.available is False


# ---------------------------------------------------------------------------
# irr
# ---------------------------------------------------------------------------


def test_irr_value():
    s = _sensor("irr", RESULTS_FULL)
    assert s.native_value == pytest.approx(7.3, abs=0.01)


def test_irr_unit():
    s = _sensor("irr", RESULTS_FULL)
    assert s.native_unit_of_measurement == "%"


def test_irr_unavailable_when_decision_none():
    s = _sensor("irr", RESULTS_NO_DECISION)
    assert s.available is False


# ---------------------------------------------------------------------------
# payback
# ---------------------------------------------------------------------------


def test_payback_value():
    s = _sensor("payback", RESULTS_FULL)
    assert s.native_value == pytest.approx(8.5)


def test_payback_unit():
    s = _sensor("payback", RESULTS_FULL)
    assert s.native_unit_of_measurement == "yr"


def test_payback_unavailable_when_decision_none():
    s = _sensor("payback", RESULTS_NO_DECISION)
    assert s.available is False


# ---------------------------------------------------------------------------
# facit_i_ar
# ---------------------------------------------------------------------------


def test_facit_i_ar_value():
    """Uses last entry in yearly list."""
    s = _sensor("facit_i_ar", RESULTS_FULL)
    assert s.native_value == pytest.approx(12200.0)


def test_facit_i_ar_unit_sek():
    s = _sensor("facit_i_ar", RESULTS_FULL)
    assert s.native_unit_of_measurement == "SEK"


def test_facit_i_ar_attributes():
    """Attributes expose breakeven_total_years (not breakeven_years) and breakeven_date."""
    s = _sensor("facit_i_ar", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "yearly" in attrs
    assert "breakeven_date" in attrs
    assert attrs["breakeven_date"] == "2030-06-01"
    assert "breakeven_total_years" in attrs
    assert attrs["breakeven_total_years"] == pytest.approx(5.5)
    # Old stale key must NOT be present
    assert "breakeven_years" not in attrs


def test_facit_i_ar_unavailable_when_history_none():
    s = _sensor("facit_i_ar", RESULTS_NO_HISTORY)
    assert s.available is False


# ---------------------------------------------------------------------------
# datastatus
# ---------------------------------------------------------------------------


def test_datastatus_value():
    """Value is period.end parsed to an aware datetime (TIMESTAMP device class requires
    a datetime, not a string, or HA marks the state invalid)."""
    from datetime import datetime, timezone

    s = _sensor("datastatus", RESULTS_FULL)
    assert s.native_value == datetime(2025, 5, 31, tzinfo=timezone.utc)
    assert s.native_value.tzinfo is not None


def test_datastatus_attributes():
    s = _sensor("datastatus", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "n_days" in attrs
    assert "pending" in attrs
    assert "last_uploaded" in attrs


def test_datastatus_always_available():
    """datastatus is always available (period.end is always in results)."""
    s = _sensor("datastatus", RESULTS_NO_BETYG)
    assert s.available is True


# ---------------------------------------------------------------------------
# SP3 – non-SE profile: betyg OK, economy unavailable
# ---------------------------------------------------------------------------


def test_sp3_nonse_grade_available():
    """Non-SE profile: optimeringsbetyg is available (has betyg)."""
    s = _sensor("optimeringsbetyg", RESULTS_EUR)
    assert s.available is True
    assert s.native_value == pytest.approx(75.0, abs=0.01)


def test_sp3_nonse_economy_sensors_unavailable():
    """Non-SE profile: IRR/payback/plant-savings require decision (SE-only).
    The battery value has been MEASURED from the grade since v0.5.0 → available even non-SE."""
    for key in ("irr", "payback", "anlaggningsbesparing_ar"):
        s = _sensor(key, RESULTS_EUR)
        assert s.available is False, f"{key} should be unavailable for non-SE"


def test_sp3_nonse_battery_value_available_from_grade():
    s = _sensor("batterivarde_ar", RESULTS_EUR)
    assert s.available is True
    assert s.native_value == pytest.approx(800.0)


def test_sp3_nonse_facit_unavailable():
    """Non-SE profile: facit_i_ar unavailable (history=None)."""
    s = _sensor("facit_i_ar", RESULTS_EUR)
    assert s.available is False


def test_sp3_nonse_datastatus_available():
    """datastatus always available regardless of zone."""
    s = _sensor("datastatus", RESULTS_EUR)
    assert s.available is True


# ---------------------------------------------------------------------------
# unique_id
# ---------------------------------------------------------------------------


def test_unique_id_format():
    """unique_id is entry.unique_id + '_' + key."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert s.unique_id == f"{ENTRY_ID}_optimeringsbetyg"


# ---------------------------------------------------------------------------
# v0.4.1: configuration_url → the profile's full results on wolta.se
# ---------------------------------------------------------------------------


def test_configuration_url_bar_aldrig_agar_tokenet() -> None:
    """Kärninvarianten (spec 2026-08-24): ägar-tokenet lämnar aldrig entry.data –
    configuration_url bygger på LÄSLÄNKEN. Ersätter test_device_info_configuration_url
    + test_profile_url_quotes_token."""
    from custom_components.wolta.const import link_url
    url = link_url("wpl_läsbar/token")
    # Läslänken i fragmentet (Woltas C-härdning): når aldrig servern, växlas mot en kaka.
    assert url.startswith("https://wolta.se/anlaggning#link=")
    assert "wpl_l%C3%A4sbar%2Ftoken" in url        # URL-encodat, som profile_url var
    assert "profile=" not in url


def test_profile_url_ar_borttagen() -> None:
    """profile_url() raderas (spec fynd I) – enda konsumenterna var device-vägarna."""
    from custom_components.wolta import const
    assert not hasattr(const, "profile_url")


def test_sensor_device_info_configuration_url_anvander_laslanken() -> None:
    """Kodgranskning (kritiskt fynd 2): den TIDIGARE testsviten kollade bara
    link_url() i isolering, aldrig den faktiska ledningen i sensor.py – ett
    copy-paste-fel som läste entry.data[CONF_TOKEN] i stället för CONF_LINK_TOKEN
    (exakt vad den gamla koden gjorde) hade gått igenom obemärkt. Bygger en RIKTIG
    WoltaSensor från en entry med BÅDE ett distinkt ägar-token och ett distinkt
    länk-token, och kollar det producerade configuration_url."""
    from custom_components.wolta.const import CONF_LINK_TOKEN, CONF_TOKEN

    coord = _make_coordinator(RESULTS_FULL)
    entry = _make_entry()
    entry.data = {CONF_TOKEN: "OWNER-SECRET-DO-NOT-LEAK", CONF_LINK_TOKEN: "wpl_readonly"}
    entry.runtime_data = coord

    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "optimeringsbetyg")
    sensor = WoltaSensor(coordinator=coord, entry=entry, description=description)
    url = sensor._attr_device_info["configuration_url"]

    assert "wpl_readonly" in url
    assert "OWNER-SECRET-DO-NOT-LEAK" not in url


def test_sensor_device_info_configuration_url_fallback_utan_lanken() -> None:
    """Ingen cachad länk (mint har aldrig lyckats) → tokenlös sida, och fortfarande
    ALDRIG ägar-tokenet."""
    from custom_components.wolta.const import CONF_TOKEN

    coord = _make_coordinator(RESULTS_FULL)
    entry = _make_entry()
    entry.data = {CONF_TOKEN: "OWNER-SECRET-DO-NOT-LEAK"}  # no CONF_LINK_TOKEN
    entry.runtime_data = coord

    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "optimeringsbetyg")
    sensor = WoltaSensor(coordinator=coord, entry=entry, description=description)
    url = sensor._attr_device_info["configuration_url"]

    assert url == "https://wolta.se/anlaggning"
    assert "OWNER-SECRET-DO-NOT-LEAK" not in url


# ---------------------------------------------------------------------------
# v0.4.2: retain values during ongoing recompute + status sensor
# ---------------------------------------------------------------------------

RESULTS_RECOMPUTING = {
    # recompute changed fingerprint → grade/decision/history missing while the worker is computing
    "status": "running",
    "currency": "SEK",
    "period": {"start": "2025-01-01", "end": "2025-05-31", "n_days": 150},
    "betyg": None,
    "decision": None,
    "history": None,
}


def _swap_results(sensor: WoltaSensor, results: dict) -> None:
    """Simulate a new coordinator update with different results."""
    sensor.coordinator.data = WoltaData(
        results=results,
        last_uploaded=datetime(2025, 5, 31, 0, 0, 0, tzinfo=timezone.utc),
        n_days=results["period"]["n_days"],
        pending=results.get("status") in ("pending", "running"),
    )


def test_retains_value_during_recompute():
    """Ongoing recompute (pending) → the sensor retains the last known value
    instead of an unavailable blip."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert s.native_value == pytest.approx(82.0, abs=0.01)  # populates last-value

    _swap_results(s, RESULTS_RECOMPUTING)
    assert s.available is True, "should be available during ongoing computation"
    assert s.native_value == pytest.approx(82.0, abs=0.01), "the last value should be retained"


def test_retained_attrs_flag_computing():
    """Retained attributes are flagged with computing: True during the recompute."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    _ = s.native_value
    _ = s.extra_state_attributes  # populates last-attrs

    _swap_results(s, RESULTS_RECOMPUTING)
    attrs = s.extra_state_attributes
    assert attrs.get("computing") is True
    assert attrs.get("peer_percentile") == 68, "the previous attribute should be retained"


def test_unavailable_when_missing_and_not_pending():
    """Missing value WITHOUT an ongoing computation → unavailable as before (no masking)."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    _ = s.native_value
    _swap_results(s, {**RESULTS_RECOMPUTING, "status": "done"})
    assert s.available is False


def test_fresh_sensor_during_recompute_still_unavailable():
    """Without a previously known value (e.g. after an HA restart) → unavailable even during pending."""
    s = _sensor("optimeringsbetyg", RESULTS_RECOMPUTING)
    assert s.available is False


# The data check has rejected the metering data (server api 0.173.0): grade_withheld says so and
# every grade figure is null, also in a window or an own grade (those blocks are absent).
RESULTS_WITHHELD = {
    **RESULTS_FULL,
    "betyg": {
        **RESULTS_FULL["betyg"],
        "holistic": {**RESULTS_FULL["betyg"]["holistic"], "score_on": None},
        "peer": {"n": 0, "percentile": None},
        "components": [],
        "grade_withheld": {"reason": "data_untrustworthy"},
    },
}

_GRADE_SENSORS = ("optimeringsbetyg", "jamforelsebetyg")


def _update(sensor: WoltaSensor, results: dict) -> None:
    """A new coordinator response, delivered the way Home Assistant delivers it."""
    _swap_results(sensor, results)
    sensor.async_write_ha_state = lambda: None
    sensor._handle_coordinator_update()


def _seen(key: str) -> WoltaSensor:
    """A sensor that has already published a grade and its attributes."""
    s = _sensor(key, RESULTS_FULL)
    assert s.native_value is not None
    assert "reason" not in s.extra_state_attributes
    return s


@pytest.mark.parametrize("status", ["done", "running"])
@pytest.mark.parametrize("key", _GRADE_SENSORS)
def test_withheld_grade_is_unavailable_at_once(key, status):
    """No grade is shown, not even the last known one while the server computes."""
    s = _seen(key)
    _update(s, {**RESULTS_WITHHELD, "status": status})
    assert s.available is False
    assert s.native_value is None


@pytest.mark.parametrize("status, state", [("done", "done"), ("running", "computing")])
def test_status_sensor_says_why_the_grade_is_withheld(status, state):
    """Home Assistant drops every attribute of an unavailable entity, so the reason is on the
    status sensor, which is always available. The server's code, as it is; the state is still
    that of the computation."""
    s = _sensor("status", {**RESULTS_WITHHELD, "status": status})
    assert s.available is True
    assert s.native_value == state
    assert s.extra_state_attributes["grade_withheld"] == "data_untrustworthy"


@pytest.mark.parametrize("results", [
    RESULTS_FULL,
    RESULTS_RECOMPUTING,
    {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], "grade_withheld": None}},
], ids=["absent", "no_grade_block", "null"])
def test_status_sensor_has_no_grade_withheld_otherwise(results):
    assert "grade_withheld" not in _sensor("status", results).extra_state_attributes


@pytest.mark.parametrize("key", _GRADE_SENSORS)
def test_withheld_grade_does_not_come_back_during_a_recompute(key):
    """The figure from before the data check rejected the data is forgotten: a later recompute
    (no grade block at all) must not bring it back."""
    s = _seen(key)
    _update(s, {**RESULTS_WITHHELD, "status": "done"})
    _update(s, RESULTS_RECOMPUTING)
    assert s.available is False
    assert s.native_value is None
    assert "computing" not in s.extra_state_attributes
    _update(s, {**RESULTS_RECOMPUTING, "status": "done"})
    assert s.available is False


@pytest.mark.parametrize("key", _GRADE_SENSORS)
def test_grade_returns_once_the_data_is_accepted(key):
    s = _seen(key)
    _update(s, {**RESULTS_WITHHELD, "status": "done"})
    _update(s, RESULTS_FULL)
    assert s.available is True
    assert s.native_value == pytest.approx(82.0, abs=0.01)
    _update(s, RESULTS_RECOMPUTING)
    assert s.native_value == pytest.approx(82.0, abs=0.01), "retained again, as before"


def test_withheld_grade_leaves_other_sensors_retained_values_alone():
    """Only the grade is withheld: the economy sensors still ride out a recompute."""
    s = _sensor("irr", RESULTS_FULL)
    irr = s.native_value
    assert irr is not None
    _update(s, {**RESULTS_WITHHELD, "decision": None, "status": "running"})
    assert s.available is True
    assert s.native_value == irr


@pytest.mark.parametrize("extra", [{}, {"grade_withheld": None}], ids=["absent", "null"])
@pytest.mark.parametrize("key", _GRADE_SENSORS)
def test_missing_grade_without_grade_withheld_is_as_before(key, extra):
    """Older servers send no grade_withheld: unavailable when nothing is computing, the last
    value and attributes flagged computing while something is."""
    betyg = {k: v for k, v in RESULTS_WITHHELD["betyg"].items() if k != "grade_withheld"}
    results = {**RESULTS_WITHHELD, "betyg": {**betyg, **extra}}
    s = _seen(key)
    _update(s, {**results, "status": "running"})
    assert s.available is True
    assert s.native_value == pytest.approx(82.0, abs=0.01)
    assert s.extra_state_attributes["computing"] is True
    _update(s, {**results, "status": "done"})
    assert s.available is False


def test_status_sensor_mapping():
    """The status sensor maps server status → stable slugs (the display is translated via translation_key)."""
    cases = [
        ({**RESULTS_FULL, "status": "done"}, "done"),
        (RESULTS_RECOMPUTING, "computing"),
        ({**RESULTS_RECOMPUTING, "status": "pending"}, "computing"),
        ({**RESULTS_RECOMPUTING, "status": "error"}, "error"),
        ({**RESULTS_RECOMPUTING, "status": "cold"}, "waiting_for_data"),
        ({**RESULTS_RECOMPUTING, "status": "no_data"}, "waiting_for_data"),
    ]
    for results, expected in cases:
        s = _sensor("status", results)
        assert s.available is True
        assert s.native_value == expected, f"{results['status']} → {expected}"


def test_status_sensor_battery_pending_states():
    """Väntande/ogiltig batterikapacitet har företräde över jobbstatusen (spec 2026-09-14
    §7.2): utan känd kapacitet finns inget betyg, så "Klar" vore en lögn."""
    for status, expected in (("pending", "measuring_battery"), ("needs_input", "needs_battery_input")):
        s = _sensor("status", {**RESULTS_RECOMPUTING, "status": "cold", "battery_status": status})
        assert s.native_value == expected
    # känd kapacitet → jobbstatus som förr
    s = _sensor("status", {**RESULTS_RECOMPUTING, "status": "done", "battery_status": "measured"})
    assert s.native_value == "done"


def test_status_sensor_battery_states_are_declared_options():
    """ENUM-sensorns options måste rymma de två nya lägena, annars blir tillståndet ogiltigt."""
    desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == "status")
    assert {"measuring_battery", "needs_battery_input"} <= set(desc.options)


def test_status_sensor_exposes_battery_detect_attrs():
    """Detektionens framsteg syns som attribut (dygn hittills vs minsta krav) så en
    dashboard kan visa väntan utan att gissa."""
    s = _sensor("status", {**RESULTS_RECOMPUTING, "status": "cold", "battery_status": "pending"})
    s.coordinator.data.battery_status = "pending"
    s.coordinator.data.battery_detect = {"n_days": 12}
    s.coordinator.data.detect_min_days = 30
    attrs = s.extra_state_attributes
    assert attrs["battery_status"] == "pending"
    assert attrs["detect_days"] == 12
    assert attrs["detect_min_days"] == 30


def test_sek_sensors_suggest_zero_decimals():
    """The two kr-valued sensors display without decimals by default
    (dashboard entity cards can't set precision – it must come from the
    integration via suggested_display_precision)."""
    for key in ("batterivarde_ar", "facit_i_ar"):
        desc = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
        assert desc.suggested_display_precision == 0, key


# ---------------------------------------------------------------------------
# anlaggningsbesparing_ar (plan 33)
# ---------------------------------------------------------------------------


def test_plant_savings_value_is_avg_annual():
    s = _sensor("anlaggningsbesparing_ar", RESULTS_FULL)
    assert s.native_value == pytest.approx(12500.0)


def test_plant_savings_unavailable_without_decision():
    s = _sensor("anlaggningsbesparing_ar", RESULTS_NO_DECISION)
    assert s.available is False


# ---------------------------------------------------------------------------
# applied_tariff on optimeringsbetyg (plan 35 / task 6)
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_applied_tariff_user():
    """When results carries a top-level applied_tariff (user override), the grade
    sensor's attributes expose it (source + the three values)."""
    results = {
        **RESULTS_FULL,
        "applied_tariff": {
            "source": "user",
            "grid_var_ore": 40.0,
            "surcharge_ore": 8.0,
            "export_extra_ore": 5.0,
            "currency": "SEK",
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("applied_tariff") == {
        "source": "user",
        "grid_var_ore": 40.0,
        "surcharge_ore": 8.0,
        "export_extra_ore": 5.0,
        "currency": "SEK",
    }


def test_optimeringsbetyg_exposes_applied_tariff_country_default():
    """Source can be country_default when no override was set."""
    results = {
        **RESULTS_FULL,
        "applied_tariff": {
            "source": "country_default",
            "grid_var_ore": 25.0,
            "surcharge_ore": 6.0,
            "export_extra_ore": 0.0,
            "currency": "SEK",
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs["applied_tariff"]["source"] == "country_default"


def test_optimeringsbetyg_applied_tariff_absent_when_missing():
    """No applied_tariff in results (older backend/no data yet) → key omitted,
    no crash."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "applied_tariff" not in attrs


# ---------------------------------------------------------------------------
# capacity_hint on optimeringsbetyg (plan 37 / issue #1)
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_capacity_hint():
    """When betyg carries capacity_hint (entered capacity >> observed usable),
    the grade sensor exposes it as a structured attribute."""
    results = {
        **RESULTS_FULL,
        "betyg": {
            **RESULTS_FULL["betyg"],
            "capacity_hint": {
                "entered_kwh": 15.0,
                "observed_usable_kwh": 10.45,
                "suggested_kwh": 10.5,
            },
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("capacity_hint") == {
        "entered_kwh": 15.0,
        "observed_usable_kwh": 10.45,
        "suggested_kwh": 10.5,
    }


def test_optimeringsbetyg_omits_capacity_hint_when_absent():
    """No capacity_hint key in betyg (backend didn't flag, or older cached
    response) -> attribute omitted entirely, not None."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert "capacity_hint" not in s.extra_state_attributes


# ---------------------------------------------------------------------------
# measured battery parameters on optimeringsbetyg (backend api 0.51.0)
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_measured_params():
    """When betyg carries the observed_* measurements (backend api 0.51.0), the
    grade sensor exposes them as flat attributes: value + status per parameter."""
    results = {
        **RESULTS_FULL,
        "betyg": {
            **RESULTS_FULL["betyg"],
            "observed_capacity": {"kwh": 19.8, "plateau_days": 12, "n_days": 150},
            "observed_power": {"kw": 9.6, "n_days": 150},
            "observed_eff": {"eff": 0.91, "n_days": 150},
            "observed_capacity_status": "ok",
            "observed_power_status": "ok",
            "observed_eff_status": "ok",
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("measured_capacity_kwh") == 19.8
    assert attrs.get("measured_capacity_status") == "ok"
    assert attrs.get("measured_power_kw") == 9.6
    assert attrs.get("measured_power_status") == "ok"
    assert attrs.get("measured_efficiency") == 0.91
    assert attrs.get("measured_efficiency_status") == "ok"


def test_optimeringsbetyg_measured_status_without_value():
    """Statuses are always sent by a fresh backend even when a measurement has
    not matured (observed_* dict omitted): the status attribute explains the
    absence, and the value attribute is omitted entirely (not None)."""
    results = {
        **RESULTS_FULL,
        "betyg": {
            **RESULTS_FULL["betyg"],
            "observed_power": {"kw": 4.2, "n_days": 18},
            "observed_capacity_status": "immature",
            "observed_power_status": "ok",
            "observed_eff_status": "unmeasurable",
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert "measured_capacity_kwh" not in attrs
    assert attrs.get("measured_capacity_status") == "immature"
    assert attrs.get("measured_power_kw") == 4.2
    assert attrs.get("measured_power_status") == "ok"
    assert "measured_efficiency" not in attrs
    assert attrs.get("measured_efficiency_status") == "unmeasurable"


def test_optimeringsbetyg_measured_value_without_status():
    """A grade cached before backend api 0.51.0 can carry the observed_* value
    dicts (sent since the v0.12.0 adopt-repairs era) without the status fields
    (new in 0.51.0): values appear, status attributes are omitted."""
    results = {
        **RESULTS_FULL,
        "betyg": {
            **RESULTS_FULL["betyg"],
            "observed_capacity": {"kwh": 19.8, "plateau_days": 12, "n_days": 150},
            "observed_eff": {"eff": 0.91, "n_days": 150},
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("measured_capacity_kwh") == 19.8
    assert attrs.get("measured_efficiency") == 0.91
    for key in (
        "measured_capacity_status",
        "measured_power_kw",
        "measured_power_status",
        "measured_efficiency_status",
    ):
        assert key not in attrs


def test_optimeringsbetyg_measured_params_absent_on_older_payload():
    """A payload with none of the measured fields (a very old cached grade, or
    no measurable battery data) -> none of the six attributes appear (absent,
    not None)."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    for key in (
        "measured_capacity_kwh",
        "measured_capacity_status",
        "measured_power_kw",
        "measured_power_status",
        "measured_efficiency",
        "measured_efficiency_status",
    ):
        assert key not in attrs


# ---------------------------------------------------------------------------
# applied_reserve on optimeringsbetyg (plan 38 / task 6)
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_applied_reserve():
    """When results carries a top-level applied_reserve (a reserve floor was
    configured), the grade sensor's attributes expose it."""
    results = {
        **RESULTS_FULL,
        "applied_reserve": {
            "reserve_pct": 10.0,
            "effective_kwh": 9.45,
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("applied_reserve") == {
        "reserve_pct": 10.0,
        "effective_kwh": 9.45,
    }


def test_optimeringsbetyg_applied_reserve_absent_when_null():
    """Backend sends applied_reserve: null (no grade cached yet, or no reserve
    configured) -> attribute omitted entirely, not set to None."""
    results = {**RESULTS_FULL, "applied_reserve": None}
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert "applied_reserve" not in attrs


def test_optimeringsbetyg_applied_reserve_absent_when_missing():
    """No applied_reserve key in results at all (older backend) -> attribute
    omitted, no crash."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "applied_reserve" not in attrs


# ---------------------------------------------------------------------------
# capex_scope attribute (backend 2026-07-18)
# ---------------------------------------------------------------------------


def test_irr_payback_capex_scope_attribute_present():
    results = {**RESULTS_FULL, "decision": {**RESULTS_FULL["decision"], "capex_scope": "plant"}}
    for key in ("irr", "payback"):
        s = _sensor(key, results)
        assert s.extra_state_attributes.get("capex_scope") == "plant"


def test_irr_payback_capex_scope_attribute_absent_on_older_api():
    for key in ("irr", "payback"):
        s = _sensor(key, RESULTS_FULL)  # ingen capex_scope i svaret (äldre backend)
        assert "capex_scope" not in s.extra_state_attributes


def test_batterivarde_ar_fallback_grade_never_shows_annualized_scrap():
    """En anläggning med 3 dygns data (2026-07-20): ett OMOGET betyg (fallback-läge,
    score_on=None) bär ändå measured_period_sek - historiskt sett annualiserat med
    365/n_days, dvs. tre sommardagar presenterade som årsvärde. Mognadsgrinden är
    score_on (samma som betygssensorn): utan score → aldrig measured; utan decision
    → otillgänglig. Gate leg 2 (score_on None) blockerar även om annual saknas här."""
    results = {
        **RESULTS_FULL,
        "betyg": {"holistic": {"score_on": None, "measured_period_sek": 2566.0}},
        "decision": None,
    }
    s = _sensor("batterivarde_ar", results)
    assert s.native_value is None
    assert s.available is False


def test_batterivarde_ar_fallback_grade_with_decision_says_modelled():
    """Omoget betyg MEN varm decision → modellvärdet används, och source-attributet måste
    säga 'modelled' (inte 'measured' bara för att measured_period_sek råkar finnas)."""
    results = {
        **RESULTS_FULL,
        "betyg": {"holistic": {"score_on": None, "measured_period_sek": 2566.0}},
    }
    s = _sensor("batterivarde_ar", results)
    assert s.native_value == pytest.approx(2900.0)
    assert s.extra_state_attributes.get("source") == "modelled"


def test_optimeringsbetyg_exposes_preliminary_attrs():
    """v0.19.0: preliminära betyg (backend 7-29 dygn) visas MED score men attributen
    preliminary + n_days låter dashboards/automationer märka osäkerheten."""
    results = {**RESULTS_FULL,
               "betyg": {**RESULTS_FULL["betyg"], "preliminary": True, "n_days": 10}}
    s = _sensor("optimeringsbetyg", results)
    assert s.native_value is not None
    attrs = s.extra_state_attributes
    assert attrs.get("preliminary") is True
    assert attrs.get("n_days") == 10


def test_optimeringsbetyg_mature_attrs_say_not_preliminary():
    results = {**RESULTS_FULL,
               "betyg": {**RESULTS_FULL["betyg"], "preliminary": False, "n_days": 150}}
    s = _sensor("optimeringsbetyg", results)
    assert s.extra_state_attributes.get("preliminary") is False


def test_batterivarde_ar_preliminary_measured_never_used():
    """Nettoperiod-payload (2026-07-27): score_on kan vara satt innan betyget är moget
    (< 30 dygn), men då saknas annual-blocket helt - grinden kräver BÅDA (annual + score_on),
    så measured_period_sek får inte visas som årsvärde förrän backend skickar annual."""
    base = {"holistic": {"score_on": 0.5, "measured_period_sek": 2566.0}}
    s = _sensor("batterivarde_ar", {**RESULTS_FULL, "betyg": base, "decision": None})
    assert s.native_value is None and s.available is False
    # Med varm decision → modellvärdet, ärligt källmärkt.
    s2 = _sensor("batterivarde_ar", {**RESULTS_FULL, "betyg": base})
    assert s2.native_value == pytest.approx(2900.0)
    assert s2.extra_state_attributes.get("source") == "modelled"


# ---------------------------------------------------------------------------
# _measured_battery_value (nettoperiod spec, 2026-07-27): period x annual.factor,
# gated on BOTH annual presence and score_on. Unit tests on the raw function so the
# multiplication and both gate legs are proven independently of the sensor plumbing.
# ---------------------------------------------------------------------------


def test_measured_battery_value_reads_period_times_factor():
    """The sensor keeps kr/year semantics itself: measured_period_sek (a window sum)
    x annual.factor. Backend no longer pre-annualizes this field."""
    results = {
        "betyg": {
            "holistic": {"score_on": 0.8, "measured_period_sek": 100.0},
            "annual": {"basis": "extrapolated", "factor": 8.117},
        }
    }
    assert _measured_battery_value(results) == pytest.approx(811.7)


def test_measured_battery_value_is_gross_not_net_of_wear():
    """measured_period_sek is GROSS - the wear is reported separately as
    measured_wear_sek and must NOT be subtracted here.

    An earlier docstring claimed this field was net of wear on both sides. It never was
    (the backend sets it from g.measured_total_sek), and the wrong claim made a
    net-looking "fix" look like a bugfix. Publishing gross is the deliberate choice: it
    keeps the entity's long-term statistics on one basis and matches the modelled
    decision.avg_battery_sek fallback. This test fails the moment someone subtracts the
    wear."""
    results = {
        "betyg": {
            "holistic": {
                "score_on": 0.8,
                "measured_period_sek": 100.0,
                "measured_wear_sek": 30.0,   # present, and deliberately ignored
            },
            "annual": {"basis": "extrapolated", "factor": 2.0},
        }
    }
    assert _measured_battery_value(results) == pytest.approx(200.0)   # gross, not 140.0


def test_measured_battery_value_none_when_annual_missing():
    """Gate leg 1: annual is null (< 30 days of data) even though score_on is set →
    None. annual's presence is the backend-owned maturity threshold; without it the
    window sum must not be presented as an annual figure."""
    results = {
        "betyg": {
            "holistic": {"score_on": 0.8, "measured_period_sek": 100.0},
            "annual": None,
        }
    }
    assert _measured_battery_value(results) is None


def test_measured_battery_value_none_on_factorless_annual():
    """DEFENSIVE (F12, audit 2026-08-20). The backend signals "too short to annualise" by
    omitting `annual` entirely - it must never send a factor-less dict, because versions up
    to v0.27.0 raise KeyError on one. This locks in that a factor-less block degrades to
    "no value" here instead of throwing inside native_value/available."""
    results = {
        "betyg": {
            "holistic": {"score_on": 0.8, "measured_period_sek": 500.0},
            "annual": {"basis": "short"},
        }
    }
    assert _measured_battery_value(results) is None


def test_measured_battery_value_old_payload_without_basis_short_still_works():
    """Backwards compatibility: payloads cached before the F12 change carry a factor and
    no "short" basis. They must keep working unchanged."""
    results = {
        "betyg": {
            "holistic": {"score_on": 0.8, "measured_period_sek": 500.0},
            "annual": {"basis": "extrapolated", "factor": 2.0},
        }
    }
    assert _measured_battery_value(results) == pytest.approx(1000.0)


def test_measured_battery_value_none_when_score_on_missing():
    """Gate leg 2: annual IS present (>= 30-day fallback payloads carry it too) but
    score_on is None → still None. Dropping this check would make a fallback plant
    start showing a value where it correctly shows none today - a future simplification
    of the `if not annual or holistic.get("score_on") is None` gate must not merge these
    into a single condition that loses this case."""
    results = {
        "betyg": {
            "holistic": {"score_on": None, "measured_period_sek": 100.0},
            "annual": {"basis": "extrapolated", "factor": 8.0},
        }
    }
    assert _measured_battery_value(results) is None


# ---------------------------------------------------------------------------
# external_control on optimeringsbetyg (spec 2026-08-26): the backend's ADDITIVE
# block (results.betyg.external_control), present only while at least one
# interval in the window was flagged. Must be key-safe - this exact block shape
# is new, and the sensor has been bitten before by an unguarded lookup on an
# optional payload block (annual["factor"] KeyError, <= v0.27.0).
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_external_control():
    """When betyg carries the external_control block, the grade sensor exposes
    it verbatim as a structured attribute."""
    results = {
        **RESULTS_FULL,
        "betyg": {
            **RESULTS_FULL["betyg"],
            "external_control": {
                "share": 0.12,
                "period_cost_sek": -45.6,
                "corpus_cap": 0.3,
            },
        },
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("external_control") == {
        "share": 0.12,
        "period_cost_sek": -45.6,
        "corpus_cap": 0.3,
    }


def test_optimeringsbetyg_omits_external_control_when_absent():
    """Unflagged plant (no session in the window) or a payload cached before this
    backend deploy -> the block is entirely absent, not None, and the sensor must
    render without error (no KeyError on an unguarded lookup)."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "external_control" not in attrs
    # native_value/available must also not raise for this same payload
    assert s.native_value is not None
    assert s.available is True


# ---------------------------------------------------------------------------
# flex_compensation on optimeringsbetyg (spec 2026-08-28): the backend's ADDITIVE
# block (results.betyg.flex_compensation) - what the flex participation paid,
# measured or estimated, next to what it cost in foregone spot value. Same
# absent-vs-None contract as external_control above, and the same key-safety
# rule: the two amounts carry DIFFERENT bases (the estimate spans the whole grade
# window, the measured amount only the months actually entered), so the coverage
# ratios travel with them and the block must be handed over whole. A field-wise
# rebuild here would drop whatever the backend adds next AND re-open the
# annual["factor"] KeyError (<= v0.27.0) on an older backend or cached payload.
# ---------------------------------------------------------------------------


def test_optimeringsbetyg_exposes_flex_compensation():
    """When betyg carries the flex_compensation block, the grade sensor exposes it
    verbatim - nested estimate dict and all - as a structured attribute."""
    block = {
        "compensation_period_sek": 812.0,
        "compensation_coverage": 0.08,
        "estimate_period_sek": {"low": 4200.0, "high": 9100.0},
        "estimate_coverage": 0.97,
        "source": "manual",
        "aggregator": "checkwatt",
        "bid_kw": 12.5,
    }
    results = {
        **RESULTS_FULL,
        "betyg": {**RESULTS_FULL["betyg"], "flex_compensation": block},
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs.get("flex_compensation") == {
        "compensation_period_sek": 812.0,
        "compensation_coverage": 0.08,
        "estimate_period_sek": {"low": 4200.0, "high": 9100.0},
        "estimate_coverage": 0.97,
        "source": "manual",
        "aggregator": "checkwatt",
        "bid_kw": 12.5,
    }


def test_optimeringsbetyg_passes_flex_compensation_through_unchanged():
    """Verbatim means verbatim: a block whose shape we did not anticipate - an
    estimate-only plant (no entered months, so no measured amount), plus a key this
    client has never heard of - must arrive with nothing dropped, nothing invented
    and no None-filled placeholders. This is what a field-wise `.get()` rebuild of
    the block would silently fail, while the test above would still pass it."""
    block = {
        "estimate_period_sek": {"low": 1500.0, "high": 3300.0},
        "estimate_coverage": 1.0,
        "source": "estimate",
        "aggregator": "tibber",
        "bid_kw": 8.0,
        "future_backend_field": "unknown-to-this-client",
    }
    results = {
        **RESULTS_FULL,
        "betyg": {**RESULTS_FULL["betyg"], "flex_compensation": block},
    }
    s = _sensor("optimeringsbetyg", results)
    attrs = s.extra_state_attributes
    assert attrs["flex_compensation"] == block
    assert "compensation_period_sek" not in attrs["flex_compensation"]


def test_optimeringsbetyg_omits_flex_compensation_when_absent():
    """No compensation entered, no aggregator, no estimable bid - or any payload
    cached before this backend deploy -> the block is entirely absent, not None,
    and the sensor must render without error (no KeyError on an unguarded lookup)."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    attrs = s.extra_state_attributes
    assert "flex_compensation" not in attrs
    # native_value/available must also not raise for this same payload
    assert s.native_value is not None
    assert s.available is True


def test_battery_value_ignores_reversed_measurement():
    """Omkastade laddfält (backend spec 2026-10-12): det uppmätta värdet är mätt åt fel håll.
    Sensorn faller till beslutsvägens modellerade värde - samma tal som ekonomin då räknar med."""
    from custom_components.wolta.sensor import _battery_value, _measured_battery_value
    results = {"betyg": {"holistic": {"score_on": 0.4, "measured_period_sek": 1000.0},
                         "annual": {"factor": 2.0},
                         "battery_direction": {"state": "reversed", "form": "all"}},
               "decision": {"avg_battery_sek": 1500.0}}
    assert _measured_battery_value(results) is None
    assert _battery_value(results) == 1500.0
    results["betyg"]["battery_direction"]["state"] = "verified"
    assert _measured_battery_value(results) == 2000.0


# ---------------------------------------------------------------------------
# Data mode (backend spec 2026-10-16 §8.2, R14). After the flip the grade card's own
# `annual` and holistic.measured_period_sek follow the data benchmark's period, while
# the economics stay anchored on the legacy window, carried in the public block
# betyg.economy = {annual, measured_period_sek, score_on}. The server's anchor
# (warm.measured_battery_annual_from) reads that block first; the sensor must read in
# the same order or the two surfaces publish different battery values.
# ---------------------------------------------------------------------------


def _data_mode_betyg(**economy) -> dict:
    return {
        "holistic": {"score_on": 0.9, "measured_period_sek": 100.0},
        "annual": {"basis": "extrapolated", "factor": 3.0},
        "economy": {
            "annual": {"basis": "extrapolated", "factor": 2.0},
            "measured_period_sek": 300.0,
            "score_on": 0.7,
            **economy,
        },
    }


def test_measured_battery_value_reads_economy_block_in_data_mode():
    """economy present -> its period x its factor (300 x 2), never the grade card's
    own figures (100 x 3) and never a mix of the two."""
    assert _measured_battery_value({"betyg": _data_mode_betyg()}) == pytest.approx(600.0)


def test_measured_battery_value_economy_gate_does_not_fall_back_to_top_level():
    """The gate applies to the economy block itself: economy.annual missing means the
    legacy window is too short to annualise, and the top-level annual (the benchmark's
    period) must not stand in for it - the server returns no anchor in that case."""
    assert _measured_battery_value({"betyg": _data_mode_betyg(annual=None)}) is None
    assert _measured_battery_value({"betyg": _data_mode_betyg(score_on=None)}) is None


def test_measured_battery_value_economy_respects_reversed_direction():
    betyg = {**_data_mode_betyg(), "battery_direction": {"state": "reversed"}}
    assert _measured_battery_value({"betyg": betyg}) is None


def test_optimeringsbetyg_exposes_benchmark_class():
    """The backend's public benchmark block (method, comparable, reasons) is derived in
    one place server-side and handed over verbatim, like external_control."""
    block = {"method": "data", "comparable": False, "reasons": ["no_soc"]}
    results = {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], "benchmark": block}}
    attrs = _sensor("optimeringsbetyg", results).extra_state_attributes
    assert attrs.get("benchmark") == block


def test_optimeringsbetyg_omits_benchmark_when_absent():
    """Legacy mode and older caches carry no benchmark block -> no attribute, no error."""
    s = _sensor("optimeringsbetyg", RESULTS_FULL)
    assert "benchmark" not in s.extra_state_attributes
    assert s.native_value is not None


# ---------------------------------------------------------------------------
# Grade window (backend spec 2026-10-21 §4.5): the grade sensor shows the owner's
# window grade when results.betyg.window exists, else the comparison grade; a second
# sensor always shows the comparison grade with its percentile.
# ---------------------------------------------------------------------------

_WINDOW = {
    "score_on": 0.72,
    "score_pct": 72.0,
    "period_start": "2025-03-01",
    "period_end": "2025-05-31",
    "preliminary": False,
    "n_days": 92,
    "start_date": "2025-03-01",
    "rolling_days": None,
    "clipped": False,
}


def _with_window(window: dict | None = None) -> dict:
    return {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], "window": window or _WINDOW}}


def test_grade_sensor_prefers_window():
    """window.score_on (0.72) wins over holistic.score_on (0.82); the percentile belongs
    to the comparison grade and is therefore absent while the window grade is shown."""
    s = _sensor("optimeringsbetyg", _with_window())
    assert s.native_value == pytest.approx(72.0, abs=0.01)
    attrs = s.extra_state_attributes
    assert attrs["basis"] == "window"
    assert attrs["period_start"] == "2025-03-01"
    assert attrs["period_end"] == "2025-05-31"
    assert "peer_percentile" not in attrs
    assert "peer_n" not in attrs


def test_grade_sensor_window_maturity_follows_the_window():
    """preliminary / n_days describe the grade shown, so they come from the window."""
    window = {**_WINDOW, "preliminary": True, "n_days": 12}
    attrs = _sensor("optimeringsbetyg", _with_window(window)).extra_state_attributes
    assert attrs["preliminary"] is True
    assert attrs["n_days"] == 12


def test_grade_sensor_window_available_without_comparison_grade():
    """A window grade stands on its own: available even when holistic is missing."""
    results = {**RESULTS_FULL, "betyg": {"window": _WINDOW}}
    s = _sensor("optimeringsbetyg", results)
    assert s.available is True
    assert s.native_value == pytest.approx(72.0, abs=0.01)


def test_grade_sensor_window_without_score_falls_back_to_comparison():
    """A window block with no score_on is not a grade: fall back, basis comparison."""
    s = _sensor("optimeringsbetyg", _with_window({**_WINDOW, "score_on": None}))
    assert s.native_value == pytest.approx(82.0, abs=0.01)
    assert s.extra_state_attributes["basis"] == "comparison"


# Distinct, non-None values for every attribute that describes the comparison grade, all
# different from the window's own values (_WINDOW) and from each other, so a test that
# asserts the exact value fails if an attribute is wired to the wrong field.
_COMPARISON_COMPONENTS = [
    {"key": "timing", "label": "Laddtidpunkt", "captured": 0.55, "possible": 0.9, "possible_on": 0.8},
]
_COMPARISON_EXTERNAL_CONTROL = {"n_intervals": 7, "share": 0.13}
_COMPARISON_BENCHMARK = {"method": "data", "comparable": True, "reasons": ["ok_sample"]}


def _with_comparison_details(base: dict) -> dict:
    """base plus distinct values for every comparison-grade detail (period, maturity,
    annual basis, measured figures, price skill, components, external control, benchmark,
    peer). Window-free base -> comparison grade only; _with_window() base -> both."""
    betyg = {
        **base["betyg"],
        "holistic": {
            **base["betyg"]["holistic"],
            "measured_period_sek": 7654.0,
            "measured_wear_sek": 123.0,
        },
        "annual": {"basis": "estimated", "factor": 1.0},
        "price_skill": 0.61,
        "components": _COMPARISON_COMPONENTS,
        "peer": {"n": 211, "percentile": 41},
        "period_start": "2024-10-01",
        "period_end": "2025-09-30",
        "preliminary": True,
        "n_days": 211,
        "benchmark": _COMPARISON_BENCHMARK,
        "external_control": _COMPARISON_EXTERNAL_CONTROL,
    }
    return {**base, "betyg": betyg}


# Attributes that describe a specific grade follow that grade.
_COMPARISON_ONLY_ATTRS = (
    "peer_percentile", "peer_n", "annual_basis", "measured_period_sek",
    "measured_wear_sek", "price_skill", "components", "external_control", "benchmark",
)

# Exact values the comparison grade sensor (and the grade sensor with basis comparison)
# must publish for _with_comparison_details(...).
_EXPECTED_COMPARISON_ATTRS = {
    "peer_percentile": 41,
    "peer_n": 211,
    "period_start": "2024-10-01",
    "period_end": "2025-09-30",
    "preliminary": True,
    "n_days": 211,
    "annual_basis": "estimated",
    "measured_period_sek": 7654.0,
    "measured_wear_sek": 123.0,
    "price_skill": 0.61,
    "components": _COMPARISON_COMPONENTS,
    "external_control": _COMPARISON_EXTERNAL_CONTROL,
    "benchmark": _COMPARISON_BENCHMARK,
}


def _assert_comparison_attrs(attrs: dict) -> None:
    for key, expected in _EXPECTED_COMPARISON_ATTRS.items():
        assert key in attrs, key
        assert attrs[key] == expected, key


def test_grade_sensor_comparison_without_window():
    """No window block (legacy mode, no owner window): the comparison grade, with its
    percentile, its period and every detail attribute at its exact value, labelled as such."""
    s = _sensor("optimeringsbetyg", _with_comparison_details(RESULTS_FULL))
    assert s.native_value == pytest.approx(82.0, abs=0.01)
    attrs = s.extra_state_attributes
    assert attrs["basis"] == "comparison"
    _assert_comparison_attrs(attrs)


def test_grade_sensor_window_omits_comparison_grade_attributes():
    """With a window grade shown, attributes that describe the comparison grade are
    absent from the grade sensor (they live on the comparison grade sensor), and the
    period and maturity are the window's own, not the comparison grade's."""
    results = _with_comparison_details(_with_window())
    attrs = _sensor("optimeringsbetyg", results).extra_state_attributes
    assert attrs["basis"] == "window"
    for key in _COMPARISON_ONLY_ATTRS:
        assert key not in attrs, key
    assert attrs["period_start"] == "2025-03-01"
    assert attrs["period_end"] == "2025-05-31"
    assert attrs["preliminary"] is False
    assert attrs["n_days"] == 92


def test_grade_sensor_window_keeps_owner_field_attributes():
    """Owner-field attributes describe the owner's inputs against the data, not a grade,
    so they stay on the grade sensor whichever grade it shows."""
    results = _with_window()
    results["applied_tariff"] = {
        "source": "user", "grid_var_ore": 40.0, "surcharge_ore": 8.0,
        "export_extra_ore": 5.0, "currency": "SEK",
    }
    results["betyg"]["capacity_hint"] = {
        "entered_kwh": 15.0, "observed_usable_kwh": 10.45, "suggested_kwh": 10.5,
    }
    results["betyg"]["observed_capacity"] = {"kwh": 19.8, "plateau_days": 12, "n_days": 150}
    results["betyg"]["observed_capacity_status"] = "ok"
    attrs = _sensor("optimeringsbetyg", results).extra_state_attributes
    assert attrs["basis"] == "window"
    assert attrs.get("capacity_hint") == results["betyg"]["capacity_hint"]
    assert attrs.get("measured_capacity_kwh") == 19.8
    assert attrs.get("measured_capacity_status") == "ok"
    assert "applied_tariff" in attrs


def test_grade_sensor_comparison_benchmark_attribute_kept():
    block = {"method": "data", "comparable": False, "reasons": ["no_soc"]}
    results = {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], "benchmark": block}}
    attrs = _sensor("optimeringsbetyg", results).extra_state_attributes
    assert attrs["basis"] == "comparison"
    assert attrs["benchmark"] == block


def test_comparison_sensor_always_comparison():
    """The comparison sensor ignores the window: holistic.score_on x 100 with the
    percentile attributes."""
    results = {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], "window": _WINDOW}}
    results["betyg"]["holistic"] = {**results["betyg"]["holistic"], "score_on": 0.61}
    s = _sensor("jamforelsebetyg", results)
    assert s.native_value == pytest.approx(61.0, abs=0.01)
    assert s.native_unit_of_measurement == "%"
    attrs = s.extra_state_attributes
    assert attrs["peer_percentile"] == 68
    assert attrs["peer_n"] == 312
    assert s.unique_id == f"{ENTRY_ID}_jamforelsebetyg"


def test_comparison_sensor_unavailable_without_comparison_grade():
    results = {**RESULTS_FULL, "betyg": {"window": _WINDOW}}
    s = _sensor("jamforelsebetyg", results)
    assert s.available is False


def test_comparison_sensor_translation_key():
    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "jamforelsebetyg")
    assert description.translation_key == "jamforelsebetyg"


def test_comparison_sensor_carries_all_comparison_attributes_with_window():
    """The comparison grade sensor carries every attribute that describes the comparison
    grade at its exact value, also while the owner has a window, and the period and
    maturity are the comparison grade's, not the window's."""
    results = _with_comparison_details(_with_window())
    attrs = _sensor("jamforelsebetyg", results).extra_state_attributes
    _assert_comparison_attrs(attrs)
    assert "basis" not in attrs


def test_comparison_sensor_carries_all_comparison_attributes_without_window():
    results = _with_comparison_details(RESULTS_FULL)
    attrs = _sensor("jamforelsebetyg", results).extra_state_attributes
    _assert_comparison_attrs(attrs)
    assert "basis" not in attrs


# ---------------------------------------------------------------------------
# Egna batterivärden: betygets företräde (spec 2026-11-11 §4.4) och jämförbarhet (§4.5)
# ---------------------------------------------------------------------------

_ACTIVE = {"active": True}
_OWN_GRADE = {
    "score": 0.81,
    "measured_score": 0.64,
    "own_quantities": ["capacity", "eff"],
    "preliminary": False,
    "n_days": 120,
    "period_start": "2025-02-01",
    "period_end": "2025-05-31",
}


def _with_betyg(**blocks) -> dict:
    return {**RESULTS_FULL, "betyg": {**RESULTS_FULL["betyg"], **blocks}}


def _no_holistic(**blocks) -> dict:
    betyg = {k: v for k, v in RESULTS_FULL["betyg"].items() if k != "holistic"}
    return {**RESULTS_FULL, "betyg": {**betyg, **blocks}}


def test_own_grade_when_active():
    s = _sensor("optimeringsbetyg", _with_betyg(own_grade=_OWN_GRADE), _ACTIVE)
    assert s.native_value == 81.0
    attrs = s.extra_state_attributes
    assert attrs["basis"] == "own"
    assert attrs["measured_score"] == 64.0
    assert attrs["on_own_values"] is True
    assert attrs["own_quantities"] == ["capacity", "eff"]
    assert attrs["period_start"] == "2025-02-01"
    assert attrs["n_days"] == 120
    assert attrs["preliminary"] is False


def test_window_wins_over_own_grade():
    window = {**_WINDOW, "score_on": 0.70}
    s = _sensor("optimeringsbetyg", _with_betyg(window=window, own_grade=_OWN_GRADE), _ACTIVE)
    assert s.native_value == 70.0
    attrs = s.extra_state_attributes
    assert attrs["basis"] == "window"
    assert "measured_score" not in attrs


def test_own_grade_ignored_when_inactive():
    s = _sensor("optimeringsbetyg", _with_betyg(own_grade=_OWN_GRADE), {"active": False})
    assert s.native_value == pytest.approx(82.0)
    assert s.extra_state_attributes["basis"] == "comparison"


def test_own_grade_ignored_without_battery_params():
    s = _sensor("optimeringsbetyg", _with_betyg(own_grade=_OWN_GRADE), None)
    assert s.native_value == pytest.approx(82.0)
    assert s.extra_state_attributes["basis"] == "comparison"


def test_only_own_grade():
    results = _no_holistic(own_grade={**_OWN_GRADE, "score": 0.72})
    s = _sensor("optimeringsbetyg", results, _ACTIVE)
    assert s.available is True
    assert s.native_value == 72.0
    assert _sensor("jamforelsebetyg", results, _ACTIVE).available is False


def test_own_grade_score_none_falls_back():
    s = _sensor("optimeringsbetyg", _with_betyg(own_grade={**_OWN_GRADE, "score": None}), _ACTIVE)
    assert s.native_value == pytest.approx(82.0)
    assert s.extra_state_attributes["basis"] == "comparison"


def test_on_own_values():
    attrs = _sensor("optimeringsbetyg", _with_window(), None).extra_state_attributes
    assert attrs["on_own_values"] is False
    assert "own_quantities" not in attrs
    window = {**_WINDOW, "own_quantities": ["capacity", "eff"]}
    attrs = _sensor("optimeringsbetyg", _with_window(window), None).extra_state_attributes
    assert attrs["on_own_values"] is True
    assert attrs["own_quantities"] == ["capacity", "eff"]
    attrs = _sensor("optimeringsbetyg", RESULTS_FULL, None).extra_state_attributes
    assert attrs["on_own_values"] is False


def test_no_benchmark_no_comparison_attrs():
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, RESULTS_FULL, _ACTIVE).extra_state_attributes
        assert "in_comparison" not in attrs
        assert "comparison_reasons" not in attrs


def test_benchmark_not_comparable():
    block = {"method": "data", "comparable": False, "reasons": ["soc_gate:count", "reserve_floor_high"]}
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, _with_betyg(benchmark=block), _ACTIVE).extra_state_attributes
        assert attrs["in_comparison"] is False
        assert attrs["comparison_reasons"] == ["soc_gate:count", "reserve_floor_high"]
        assert attrs["benchmark"] == block


def test_benchmark_comparable():
    block = {"method": "data", "comparable": True, "reasons": []}
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, _with_betyg(benchmark=block), _ACTIVE).extra_state_attributes
        assert attrs["in_comparison"] is True
        assert "comparison_reasons" not in attrs


# What the server sends as results.betyg.peer while the comparison is switched off for the
# house (server api 0.170.0): the placement is hidden and the flag says why.
_PEER_OPTED_OUT = {"n": 0, "percentile": None, "opted_out": True}


def test_opted_out_of_comparison():
    """The grade can be compared, but the comparison is switched off: the plant is not in
    it. No reason code is invented, the server sends none."""
    block = {"method": "data", "comparable": True, "reasons": []}
    results = _with_betyg(benchmark=block, peer=_PEER_OPTED_OUT)
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, results, _ACTIVE).extra_state_attributes
        assert attrs["in_comparison"] is False
        assert "comparison_reasons" not in attrs
        assert attrs["benchmark"] == block


def test_opted_out_keeps_reasons_of_a_grade_that_is_not_comparable():
    block = {"method": "data", "comparable": False, "reasons": ["no_soc"]}
    results = _with_betyg(benchmark=block, peer=_PEER_OPTED_OUT)
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, results, _ACTIVE).extra_state_attributes
        assert attrs["in_comparison"] is False
        assert attrs["comparison_reasons"] == ["no_soc"]


@pytest.mark.parametrize(
    "peer",
    [None, {"n": 0, "percentile": None}, {"n": 211, "percentile": 41},
     {"n": 211, "percentile": 41, "opted_out": False}],
)
def test_not_opted_out_stays_in_comparison(peer):
    """Older servers send no opted_out: the answer is comparable alone, also when there is
    nobody to compare with (n 0)."""
    block = {"method": "data", "comparable": True, "reasons": []}
    results = _with_betyg(benchmark=block, peer=peer)
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, results, _ACTIVE).extra_state_attributes
        assert attrs["in_comparison"] is True
        assert "comparison_reasons" not in attrs


def test_opted_out_without_benchmark_gives_no_comparison_attrs():
    for key in ("optimeringsbetyg", "jamforelsebetyg"):
        attrs = _sensor(key, _with_betyg(peer=_PEER_OPTED_OUT), _ACTIVE).extra_state_attributes
        assert "in_comparison" not in attrs
        assert "comparison_reasons" not in attrs


_OBSERVED = {
    "observed_capacity": {"kwh": 19.8, "plateau_days": 12, "n_days": 150},
    "observed_capacity_status": "ok",
    "observed_power": {"kw": 5.0},
    "observed_eff": {"eff": 0.9},
}


def test_inactive_keeps_v057_attrs():
    results = _with_betyg(**_OBSERVED)
    for bp in (None, {"active": False}):
        s = _sensor("optimeringsbetyg", results, bp)
        assert s.native_value == pytest.approx(82.0)
        attrs = s.extra_state_attributes
        assert attrs["basis"] == "comparison"
        assert attrs["measured_capacity_kwh"] == 19.8
        assert attrs["measured_capacity_status"] == "ok"
        assert attrs["measured_power_kw"] == 5.0
        assert attrs["measured_efficiency"] == 0.9
        assert attrs["peer_percentile"] == 68


def test_measured_params_attr_gone_when_active():
    results = _with_betyg(**_OBSERVED)
    attrs = _sensor("optimeringsbetyg", results, _ACTIVE).extra_state_attributes
    for key in ("measured_capacity_kwh", "measured_capacity_status", "measured_power_kw", "measured_efficiency"):
        assert key not in attrs, key
    assert attrs["basis"] == "comparison"


# ---------------------------------------------------------------------------
# Battery diagnostic sensors (egna batterivärden, spec §4.6)
# ---------------------------------------------------------------------------

from homeassistant.const import EntityCategory  # noqa: E402

from custom_components.wolta.sensor import BATTERY_PARAM_DESCRIPTIONS  # noqa: E402

_BATTERY_KEYS = ("battery_capacity", "battery_power", "battery_efficiency", "battery_reserve")


def _bp_full(**over) -> dict:
    bp = {
        "active": True,
        "dispatchable_kwh": 22.9,
        "measured_dispatchable_kwh": 20.2,
        "capacity": {
            "value": 25.3, "state": "owner", "source": "own", "basis": "gross",
            "period_start": "2025-01-01", "period_end": "2025-05-31", "own": 25.0,
            "measured": {"value": 25.3, "state": "measured", "source": "soc", "basis": "gross"},
        },
        "power": {"value": 5.0, "state": "owner", "source": "own", "period_start": None,
                  "period_end": None, "measured": {"value": 4.0, "state": "datasheet",
                                                   "source": "datasheet"}},
        "eff": {"value": 0.912, "state": "owner", "source": "own", "period_start": None,
                "period_end": None, "measured": {"value": 0.88, "state": "measured",
                                                 "source": "flows"}},
        "reserve": {"value": 10.0, "state": "computed", "source": "soc", "period_start": None,
                    "period_end": None, "measured": {"value": 10.0, "state": "measured",
                                                     "source": "soc"}},
    }
    bp.update(over)
    return bp


def _battery_sensor(key: str, bp: dict | None) -> WoltaSensor:
    coord = _make_coordinator(RESULTS_FULL, bp)
    entry = _make_entry()
    desc = next(d for d in BATTERY_PARAM_DESCRIPTIONS if d.key == key)
    return WoltaSensor(coordinator=coord, entry=entry, description=desc)


def test_diagnostic_sensors_category():
    assert tuple(d.key for d in BATTERY_PARAM_DESCRIPTIONS) == _BATTERY_KEYS
    assert all(d.entity_category is EntityCategory.DIAGNOSTIC for d in BATTERY_PARAM_DESCRIPTIONS)
    assert all(d.key not in {s.key for s in SENSOR_DESCRIPTIONS} for d in BATTERY_PARAM_DESCRIPTIONS)


def test_diagnostic_enabled_defaults():
    by_key = {d.key: d for d in BATTERY_PARAM_DESCRIPTIONS}
    assert by_key["battery_power"].entity_registry_enabled_default is False
    assert by_key["battery_reserve"].entity_registry_enabled_default is False
    assert by_key["battery_capacity"].entity_registry_enabled_default is True
    assert by_key["battery_efficiency"].entity_registry_enabled_default is True


def test_capacity_sensor_owner_attrs():
    s = _battery_sensor("battery_capacity", _bp_full())
    assert s.native_value == 22.9
    attrs = s.extra_state_attributes
    assert attrs["state"] == "owner"
    assert attrs["source"] == "own"
    assert attrs["period_start"] == "2025-01-01"
    assert attrs["measured_value"] == 20.2
    assert attrs["measured_gross_kwh"] == 25.3
    assert attrs["measured_state"] == "measured"
    assert attrs["measured_source"] == "soc"
    assert "basis" not in attrs


def test_capacity_sensor_without_own():
    bp = _bp_full()
    bp["capacity"]["state"] = "measured"
    s = _battery_sensor("battery_capacity", bp)
    attrs = s.extra_state_attributes
    assert "measured_value" not in attrs
    assert attrs["measured_gross_kwh"] == 25.3


def test_capacity_sensor_missing_state():
    bp = _bp_full(dispatchable_kwh=None)
    bp["capacity"] = {"value": None, "state": "missing", "source": None,
                      "period_start": None, "period_end": None, "measured": None}
    s = _battery_sensor("battery_capacity", bp)
    assert s.available is True
    assert s.native_value is None
    assert s.extra_state_attributes["state"] == "missing"


def test_efficiency_in_percent():
    s = _battery_sensor("battery_efficiency", _bp_full())
    assert s.native_value == 91.2
    assert s.native_unit_of_measurement == "%"
    assert s.extra_state_attributes["measured_value"] == 88.0


def test_power_and_reserve_values():
    assert _battery_sensor("battery_power", _bp_full()).native_value == 5.0
    assert _battery_sensor("battery_power", _bp_full()).native_unit_of_measurement == "kW"
    assert _battery_sensor("battery_reserve", _bp_full()).native_value == 10.0
    assert _battery_sensor("battery_reserve", _bp_full()).native_unit_of_measurement == "%"


def test_battery_sensors_unavailable_without_params():
    for key in _BATTERY_KEYS:
        assert _battery_sensor(key, None).available is False


# --- Setup against a real hass: creation, registry, flip back ------------------------

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker  # noqa: E402

from homeassistant.config_entries import ConfigEntryState  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers import entity_registry as er  # noqa: E402

from custom_components.wolta.const import (  # noqa: E402
    CONF_BATT_IN, CONF_BATT_OUT, CONF_GRID_IN, CONF_GRID_OUT, CONF_PLANT_ID, CONF_SOLAR,
    CONF_TOKEN, CONF_ZONE, DOMAIN, WOLTA_API_BASE,
)

_UID = "uid-battery-diag"


def _real_entry() -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, unique_id=_UID, data={
        CONF_TOKEN: "tok-diag", CONF_ZONE: "DE",
        CONF_BATT_IN: "sensor.batt_in", CONF_BATT_OUT: "sensor.batt_out",
        CONF_GRID_IN: "sensor.grid_in", CONF_GRID_OUT: "sensor.grid_out",
        CONF_SOLAR: "sensor.solar", CONF_PLANT_ID: "a" * 32})


async def _setup_real(hass, aioclient_mock, bp, entry=None):
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/link", json={"link_token": "wpl_x"})
    first_time = entry is None
    entry = entry or _real_entry()
    if first_time:
        entry.add_to_hass(hass)

    async def _first(self) -> None:
        self.async_set_updated_data(WoltaData(
            results=RESULTS_FULL, last_uploaded=datetime(2025, 5, 31, tzinfo=timezone.utc),
            n_days=150, pending=False, battery_params=bp))

    with patch("custom_components.wolta.coordinator.WoltaCoordinator."
               "async_config_entry_first_refresh", _first):
        if first_time:
            assert await hass.config_entries.async_setup(entry.entry_id)
        else:
            assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    return entry


def _diag_ids(hass) -> dict[str, str | None]:
    reg = er.async_get(hass)
    return {k: reg.async_get_entity_id("sensor", DOMAIN, f"{_UID}_{k}") for k in _BATTERY_KEYS}


@pytest.mark.asyncio
@pytest.mark.usefixtures("enable_custom_integrations")
async def test_setup_creates_diagnostic_sensors_when_active(
        hass: HomeAssistant, aioclient_mock: AiohttpClientMocker):
    entry = await _setup_real(hass, aioclient_mock, _bp_full())
    ids = _diag_ids(hass)
    assert all(ids.values())
    assert entry.runtime_data.diagnostics_built is True
    reg = er.async_get(hass)
    for key in ("battery_power", "battery_reserve"):
        assert reg.async_get(ids[key]).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    for key in ("battery_capacity", "battery_efficiency"):
        assert reg.async_get(ids[key]).disabled_by is None
        assert reg.async_get(ids[key]).entity_category is EntityCategory.DIAGNOSTIC
    assert hass.states.get(ids["battery_capacity"]).state == "22.9"


@pytest.mark.asyncio
@pytest.mark.usefixtures("enable_custom_integrations")
@pytest.mark.parametrize("bp", [None, {"active": False}], ids=["missing", "inactive"])
async def test_no_diagnostic_sensors_when_inactive(
        hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, bp):
    entry = await _setup_real(hass, aioclient_mock, bp)
    assert not any(_diag_ids(hass).values())
    assert entry.runtime_data.diagnostics_built is False


@pytest.mark.asyncio
@pytest.mark.usefixtures("enable_custom_integrations")
async def test_entities_kept_after_flip_back(
        hass: HomeAssistant, aioclient_mock: AiohttpClientMocker):
    entry = await _setup_real(hass, aioclient_mock, _bp_full())
    assert all(_diag_ids(hass).values())
    await _setup_real(hass, aioclient_mock, {"active": False}, entry)
    assert entry.runtime_data.diagnostics_built is False
    assert all(_diag_ids(hass).values())          # står kvar i registret (§4.12)


# --- preliminary follows wolta.se after the switch (displayedGradePreliminary) -----------


def _cap_bp(state: str, source: str | None = "datasheet", *, active: bool = True) -> dict:
    return {"active": active, "capacity": {"value": 10.0, "state": state, "source": source}}


@pytest.mark.parametrize("source", ["datasheet", "previous_stage"])
def test_own_grade_preliminary_while_capacity_is_not_measured(source):
    """The owner's grade is mature by its days, but the capacity is the datasheet's (or the
    measurement from before the battery's latest change): preliminary, as on wolta.se."""
    s = _sensor("optimeringsbetyg", _with_betyg(own_grade=_OWN_GRADE),
                _cap_bp("preliminary", source))
    attrs = s.extra_state_attributes
    assert attrs["basis"] == "own"
    assert attrs["preliminary"] is True


def test_own_grade_preliminary_by_its_own_days():
    own = {**_OWN_GRADE, "preliminary": True}
    attrs = _sensor("optimeringsbetyg", _with_betyg(own_grade=own),
                    _cap_bp("measured", "soc")).extra_state_attributes
    assert attrs["preliminary"] is True
    attrs = _sensor("optimeringsbetyg", _with_betyg(own_grade=_OWN_GRADE),
                    _cap_bp("measured", "soc")).extra_state_attributes
    assert attrs["preliminary"] is False


@pytest.mark.parametrize("key", ["optimeringsbetyg", "jamforelsebetyg"])
def test_comparison_grade_preliminary_while_capacity_is_not_measured(key):
    results = _with_betyg(preliminary=False)
    attrs = _sensor(key, results, _cap_bp("preliminary")).extra_state_attributes
    assert attrs["preliminary"] is True
    # A measured capacity leaves the grade's own flag.
    attrs = _sensor(key, results, _cap_bp("measured", "soc")).extra_state_attributes
    assert attrs["preliminary"] is False
    attrs = _sensor(key, _with_betyg(preliminary=True),
                    _cap_bp("measured", "soc")).extra_state_attributes
    assert attrs["preliminary"] is True


@pytest.mark.parametrize("key", ["optimeringsbetyg", "jamforelsebetyg"])
@pytest.mark.parametrize("bp", [None, _cap_bp("preliminary", active=False)],
                         ids=["no_block", "inactive"])
def test_capacity_state_not_read_before_the_switch(key, bp):
    attrs = _sensor(key, _with_betyg(preliminary=False), bp).extra_state_attributes
    assert attrs["preliminary"] is False


def test_window_grade_keeps_its_own_preliminary():
    attrs = _sensor("optimeringsbetyg", _with_window(),
                    _cap_bp("preliminary")).extra_state_attributes
    assert attrs["basis"] == "window"
    assert attrs["preliminary"] is False


# --- The whole chain: the server switches rule, the entry reloads itself ----------------


@pytest.mark.asyncio
@pytest.mark.usefixtures("enable_custom_integrations")
async def test_rule_switch_reloads_and_builds_the_new_sensors(
        hass: HomeAssistant, aioclient_mock: AiohttpClientMocker):
    """A profile with active: true arrives on the side poll, the entry reloads itself (a
    real reload), and afterwards the diagnostic sensors exist and the grade sensor shows
    the owner's grade."""
    from unittest.mock import AsyncMock

    results = _with_betyg(own_grade=_OWN_GRADE)
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/link", json={"link_token": "wpl_x"})
    entry = _real_entry()
    entry.add_to_hass(hass)
    built: list = []

    async def _first(self) -> None:
        # Stands in for the first refresh (no recorder here). The block is the coordinator's
        # own: None before the switch, seeded from the config entry after the reload.
        built.append(self._battery_params)
        self.async_set_updated_data(WoltaData(
            results=results, last_uploaded=datetime(2025, 5, 31, tzinfo=timezone.utc),
            n_days=150, pending=False, battery_params=self._battery_params))

    grade_uid = f"{_UID}_optimeringsbetyg"
    reg = er.async_get(hass)
    with patch("custom_components.wolta.coordinator.WoltaCoordinator."
               "async_config_entry_first_refresh", _first):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        before = entry.runtime_data
        assert before.diagnostics_built is False
        assert not any(_diag_ids(hass).values())
        grade_id = reg.async_get_entity_id("sensor", DOMAIN, grade_uid)
        assert hass.states.get(grade_id).attributes["basis"] == "comparison"
        assert hass.states.get(grade_id).state == "82.0"

        before.client = MagicMock()
        before.client.get_profile = AsyncMock(
            return_value={CONF_ZONE: "DE", "battery_params": _bp_full()})
        await before.async_check_profile_sync()
        await hass.async_block_till_done()

    after = entry.runtime_data
    assert after is not before                      # reloaded: a new coordinator
    assert entry.state is ConfigEntryState.LOADED
    assert built == [None, {"active": True}]
    assert after.diagnostics_built is True
    assert all(_diag_ids(hass).values())
    state = hass.states.get(grade_id)
    assert state.attributes["basis"] == "own"
    assert state.state == "81.0"
    assert state.attributes["own_quantities"] == ["capacity", "eff"]


# ---------------------------------------------------------------------------
# Monthly cost sensors (results.monthly_cost)
# ---------------------------------------------------------------------------

MONTHLY = {
    "unavailable_reason": None,
    "tz": "Europe/Stockholm",
    "current": {
        "month": "2026-12", "source": "preliminary", "complete": False,
        "days_covered": 6, "days_in_month": 31, "through": "2026-12-06",
        "load_kwh": 412.3, "import_kwh": 455.0, "cost_sek": 612.40,
        "cost_no_battery_sek": 701.15, "battery_saving_sek": 88.75,
        "avg_consumed": 1.485, "avg_consumed_no_battery": 1.701,
        "avg_bought": 1.352, "avg_bought_no_battery": 1.645,
        "avg_spot_bought": 0.512, "stored_delta_kwh": None,
    },
    "previous": {
        "month": "2026-11", "source": "analysis", "complete": True,
        "avg_consumed": 1.21, "avg_consumed_no_battery": 1.44,
        "avg_bought": 1.30, "battery_saving_sek": 310.0,
        "stored_delta_kwh": 3.4,
    },
}

_MISSING = object()
_MONTHLY_KEYS = (
    "avg_cost_consumed_month",
    "avg_cost_consumed_month_no_battery",
    "avg_price_bought_month",
)


def _monthly_results(block=_MISSING, currency: str = "SEK") -> dict:
    import copy

    results = {**copy.deepcopy(RESULTS_FULL), "currency": currency}
    if block is not _MISSING:
        results["monthly_cost"] = copy.deepcopy(block)
    return results


def _monthly_sensor(key: str, results: dict) -> WoltaSensor:
    coord = _make_coordinator(results)
    entry = _make_entry()
    entry.runtime_data = coord
    description = next(d for d in MONTHLY_COST_DESCRIPTIONS if d.key == key)
    return WoltaSensor(coordinator=coord, entry=entry, description=description)


def test_monthly_avg_sensors_values_units_classes():
    results = _monthly_results(MONTHLY)
    expected = dict(zip(_MONTHLY_KEYS, (1.485, 1.701, 1.352)))
    for key, value in expected.items():
        s = _monthly_sensor(key, results)
        assert s.available is True
        assert s.native_value == value
        assert s.native_unit_of_measurement == "SEK/kWh"
        assert s.entity_description.device_class is None
        assert s.entity_description.state_class is None
        assert s.entity_description.suggested_display_precision == 2


def test_monthly_avg_attributes():
    results = _monthly_results(MONTHLY)
    attrs = _monthly_sensor("avg_cost_consumed_month", results).extra_state_attributes
    assert attrs["month"] == "2026-12"
    assert attrs["source"] == "preliminary"
    assert attrs["through"] == "2026-12-06"
    assert attrs["days_covered"] == 6
    assert attrs["days_in_month"] == 31
    assert attrs["preliminary"] is True
    assert attrs["previous_month"] == "2026-11"
    assert attrs["previous_month_value"] == 1.21
    assert attrs["previous_month_source"] == "analysis"
    assert attrs["previous_month_complete"] is True
    assert attrs["consumed_kwh"] == 412.3
    assert attrs["cost"] == 612.40
    assert attrs["cost_without_battery"] == 701.15
    bought = _monthly_sensor("avg_price_bought_month", results).extra_state_attributes
    assert bought["previous_month_value"] == 1.30
    assert bought["without_battery"] == 1.645
    assert bought["spot_part"] == 0.512
    assert bought["bought_kwh"] == 455.0


def test_monthly_preliminary_follows_complete_only():
    block = {**MONTHLY, "current": {**MONTHLY["current"], "complete": True}}
    attrs = _monthly_sensor(
        "avg_cost_consumed_month", _monthly_results(block)
    ).extra_state_attributes
    assert attrs["source"] == "preliminary"
    assert attrs["preliminary"] is False


def test_monthly_unit_follows_currency():
    results = _monthly_results(MONTHLY, currency="EUR")
    for key in _MONTHLY_KEYS:
        assert _monthly_sensor(key, results).native_unit_of_measurement == "EUR/kWh"


def test_monthly_usable_despite_input_error_reason():
    block = {**MONTHLY, "unavailable_reason": "input_error"}
    s = _monthly_sensor("avg_price_bought_month", _monthly_results(block))
    assert s.available is True
    assert s.native_value == 1.352


@pytest.mark.parametrize(
    "block",
    [
        None,
        _MISSING,
        {"unavailable_reason": "x", "tz": "Europe/Stockholm", "current": None, "previous": None},
    ],
)
def test_monthly_sensors_unavailable_without_block(block, caplog):
    results = _monthly_results(block)
    for key in _MONTHLY_KEYS:
        s = _monthly_sensor(key, results)
        assert s.available is False
        assert s.native_value is None
        assert s.extra_state_attributes is not None
    assert not [r for r in caplog.records if r.levelno >= 30]


def test_single_null_value_only_affects_its_sensor():
    block = {**MONTHLY, "current": {**MONTHLY["current"], "avg_bought": None}}
    results = _monthly_results(block)
    assert _monthly_sensor("avg_price_bought_month", results).available is False
    for key, value in (("avg_cost_consumed_month", 1.485),
                       ("avg_cost_consumed_month_no_battery", 1.701)):
        s = _monthly_sensor(key, results)
        assert s.available is True
        assert s.native_value == value


# ---------------------------------------------------------------------------
# Monthly battery saving sensor
# ---------------------------------------------------------------------------


def _saving_sensor(results: dict):
    from custom_components.wolta.sensor import (
        MONTHLY_SAVING_DESCRIPTION,
        WoltaMonthlySavingSensor,
    )

    coord = _make_coordinator(results)
    entry = _make_entry()
    entry.runtime_data = coord
    return WoltaMonthlySavingSensor(
        coordinator=coord, entry=entry, description=MONTHLY_SAVING_DESCRIPTION
    )


def test_saving_sensor_value_and_classes():
    from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

    s = _saving_sensor(_monthly_results(MONTHLY))
    assert s.available is True
    assert s.native_value == 88.75
    assert s.native_unit_of_measurement == "SEK"
    assert s.entity_description.device_class == SensorDeviceClass.MONETARY
    assert s.entity_description.state_class == SensorStateClass.TOTAL
    assert s.entity_description.suggested_display_precision == 0
    attrs = s.extra_state_attributes
    assert attrs["month"] == "2026-12"
    assert attrs["previous_month_value"] == 310.0
    assert attrs["preliminary"] is True
    assert "stored_delta_kwh" not in attrs
    assert attrs["previous_month_stored_delta_kwh"] == 3.4
    assert attrs["previous_month_source"] == "analysis"
    assert attrs["previous_month_complete"] is True


def test_saving_last_reset_is_local_month_start():
    from zoneinfo import ZoneInfo

    s = _saving_sensor(_monthly_results(MONTHLY))
    s._refresh_last_reset()
    assert s.last_reset == datetime(2026, 12, 1, 0, 0, tzinfo=ZoneInfo("Europe/Stockholm"))


def test_saving_month_rollover_changes_value_and_last_reset_together():
    from zoneinfo import ZoneInfo

    s = _saving_sensor(_monthly_results(MONTHLY))
    assert s.native_value == 88.75
    s._refresh_last_reset()
    new_block = {
        **MONTHLY,
        "current": {**MONTHLY["current"], "month": "2027-01", "battery_saving_sek": 4.0},
    }
    s.coordinator.data = _make_coordinator(_monthly_results(new_block)).data
    assert s.native_value == 4.0
    s._refresh_last_reset()
    assert s.last_reset == datetime(2027, 1, 1, 0, 0, tzinfo=ZoneInfo("Europe/Stockholm"))


def test_saving_sensor_switches_value_and_last_reset_in_the_same_update():
    from zoneinfo import ZoneInfo

    s = _saving_sensor(_monthly_results(MONTHLY))
    s._refresh_last_reset()
    assert s.native_value == 88.75
    written = []
    s.async_write_ha_state = lambda: written.append((s.native_value, s.last_reset))
    new_block = {
        **MONTHLY,
        "current": {**MONTHLY["current"], "month": "2027-01", "battery_saving_sek": 4.0},
    }
    s.coordinator.data = _make_coordinator(_monthly_results(new_block)).data
    s._handle_coordinator_update()
    assert written == [(4.0, datetime(2027, 1, 1, 0, 0, tzinfo=ZoneInfo("Europe/Stockholm")))]


def test_saving_keeps_last_reset_while_pending():
    s = _saving_sensor(_monthly_results(MONTHLY))
    assert s.native_value == 88.75
    s._refresh_last_reset()
    first = s.last_reset
    assert first is not None
    pending = _monthly_results()
    pending.pop("monthly_cost", None)
    pending["status"] = "pending"
    s.coordinator.data = _make_coordinator(pending).data
    s._refresh_last_reset()
    assert s.available is True
    assert s.native_value == 88.75
    assert s.last_reset == first


def test_saving_unit_follows_currency():
    s = _saving_sensor(_monthly_results(MONTHLY, currency="EUR"))
    assert s.native_unit_of_measurement == "EUR"


@pytest.mark.parametrize("tz", [None, "Not/AZone", ""])
def test_saving_last_reset_falls_back_to_default_zone(tz, caplog):
    from homeassistant.util import dt as dt_util

    block = {**MONTHLY, "tz": tz}
    s = _saving_sensor(_monthly_results(block))
    with caplog.at_level("WARNING"):
        s._refresh_last_reset()
    assert s.last_reset == datetime(2026, 12, 1, tzinfo=dt_util.get_default_time_zone())
    assert not [r for r in caplog.records if r.levelno >= 30]


def test_saving_previous_month_from_flows_has_no_stored_delta():
    block = {
        **MONTHLY,
        "previous": {
            **MONTHLY["previous"], "source": "preliminary", "complete": False,
            "stored_delta_kwh": None,
        },
    }
    attrs = _saving_sensor(_monthly_results(block)).extra_state_attributes
    assert attrs["previous_month_source"] == "preliminary"
    assert attrs["previous_month_complete"] is False
    assert attrs["previous_month_stored_delta_kwh"] is None


@pytest.mark.parametrize("tz", ["/etc/localtime", "../x", "a\x00b"])
async def test_saving_added_to_hass_survives_odd_tz(tz):
    from unittest.mock import AsyncMock, patch

    from homeassistant.util import dt as dt_util

    s = _saving_sensor(_monthly_results({**MONTHLY, "tz": tz}))
    with patch.object(
        dt_util, "async_get_time_zone", AsyncMock(side_effect=ValueError("bad"))
    ), patch.object(WoltaSensor, "async_added_to_hass", AsyncMock()):
        await s.async_added_to_hass()
    assert s.last_reset == datetime(2026, 12, 1, tzinfo=dt_util.get_default_time_zone())
