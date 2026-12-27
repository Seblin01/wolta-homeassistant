"""Sensor platform for the Wolta integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .battery_params import is_active, quantity
from .const import CONF_LINK_TOKEN, DOMAIN, KEY_BATTERY_STATUS, WOLTA_API_BASE, link_url
from .coordinator import WoltaCoordinator, WoltaData
from .price_coordinator import (
    FULL_FORECAST_KEY,
    PURCHASE_KEY,
    WoltaPriceCoordinator,
    current_price,
    current_purchase,
    current_sale,
    forecast_day_info,
    forecast_days,
    price_series,
    purchase_covers,
    purchase_has_points,
    purchase_series,
    sale_series,
    with_forecast_series,
)


# ---------------------------------------------------------------------------
# Extended description dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class WoltaSensorEntityDescription(SensorEntityDescription):
    """Sensor description with value/availability/attribute callables."""

    value_fn: Callable[[WoltaData], Any] = lambda d: None
    attr_fn: Callable[[WoltaData], dict[str, Any]] = lambda d: {}
    available_fn: Callable[[WoltaData], bool] = lambda d: True


# ---------------------------------------------------------------------------
# Sensor descriptions
# ---------------------------------------------------------------------------


def _window_block(results: dict) -> dict | None:
    """The owner's grade window (backend spec 2026-10-21 section 4.5): results.betyg.window,
    {score_on, score_pct, period_start, period_end, preliminary, n_days, start_date,
    rolling_days, clipped}. Present only in data mode and only when the owner has set a
    window; absent (not None) in legacy mode and on every payload cached before it. A block
    without a score_on is not a grade, so it counts as absent and the sensor falls back to
    the comparison grade rather than going unavailable."""
    window = (results.get("betyg") or {}).get("window")
    if isinstance(window, dict) and window.get("score_on") is not None:
        return window
    return None


def _comparison_score(results: dict) -> float | None:
    """Comparison grade in percent: holistic.score_on x 100 (the grade that is compared
    with other installations), published RAW. See _betyg_score for the no-clamping rule."""
    holistic = (results.get("betyg") or {}).get("holistic") or {}
    score_on = holistic.get("score_on")
    if score_on is None:
        return None
    return round(score_on * 100, 2)


def _betyg_score(data: WoltaData) -> float | None:
    """Optimisation grade in percent, in the same order as wolta.se (spec 2026-11-11 4.4):
    the owner's window grade (window.score_on x 100), else the owner's own-values grade
    (own_grade.score x 100, only while battery_params.active), else holistic.score_on x 100.
    Always x 100 and published RAW.

    The window grade is the owner's own view (their start date or rolling window); the
    comparison grade over the last full months stays on its own sensor (jamforelsebetyg).
    Both use the same raw publishing rule below.

    Spec 2026-07-27 (nettoperiod): the grade is now net of battery wear on both sides, so
    score_on has no lower bound - a plant that cycles harder than is profitable scores
    BELOW zero (worse than a fully passive battery). The value is deliberately not floored
    at 0 here, unlike wolta.se, which refuses to render a negative grade as a number at all
    and shows an "under the baseline" state instead.

    The two surfaces differ because they serve different consumers. A number on a web page
    is a claim made to a reader, and "0" would read as "exactly at the baseline" - a lie
    about a plant that did materially worse. A sensor state is data: it feeds automations,
    history and statistics, where the sign is the actionable signal and flooring would
    silently erase how bad the situation is (and make "at baseline" and "far below
    baseline" indistinguishable forever in the recorder).

    Upper end is untouched too: the backend clamps score_on at 1.05, so values slightly
    above 100 percent are expected and are not an error.
    """
    basis, block = _grade_choice(data)
    if basis == "window":
        return round(block["score_on"] * 100, 2)
    if basis == "own":
        return round(block["score"] * 100, 2)
    return _comparison_score(data.results)


def _own_grade_block(data: WoltaData) -> dict | None:
    """results.betyg.own_grade, read only while the server runs rule 3 (battery_params.active).
    A block without a score is not a grade and counts as absent. Before the flip the block
    does not exist; the active condition also covers a server flipped back to rule 2 while a
    stored rule 3 result lingers - the site then stops showing it and so does the sensor."""
    if not is_active(data.battery_params):
        return None
    own = (data.results.get("betyg") or {}).get("own_grade")
    if isinstance(own, dict) and own.get("score") is not None:
        return own
    return None


def _grade_choice(data: WoltaData) -> tuple[str, dict | None]:
    """Which grade the grade sensor shows and the block that produced the number:
    ("window", window), ("own", own_grade) or ("comparison", None). Value and attributes
    both derive from this so they cannot disagree."""
    window = _window_block(data.results)
    if window is not None:
        return "window", window
    own = _own_grade_block(data)
    if own is not None:
        return "own", own
    return "comparison", None


def _period_end_ts(results: dict) -> datetime | None:
    """period.end is a date string ('YYYY-MM-DD'); a TIMESTAMP sensor requires an
    aware datetime, otherwise the state becomes invalid in HA. Parse + attach UTC if naive."""
    end = (results.get("period") or {}).get("end")
    if not end:
        return None
    try:
        parsed = datetime.fromisoformat(end)
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _grade_withheld(results: dict) -> dict | None:
    """results.betyg.grade_withheld, {reason} (server api 0.173.0): the data check has rejected
    the metering data and the server sends no grade figures at all. Absent otherwise and on older
    servers, which leaves everything as it was."""
    return (results.get("betyg") or {}).get("grade_withheld")


def _grade_withheld_attr(results: dict) -> dict[str, Any]:
    """Why there is no grade, on the status sensor: Home Assistant drops every attribute of an
    unavailable entity, so the grade sensors cannot say it themselves. The server's code as it
    is (data_untrustworthy), like the other codes there; omitted when the grade is not withheld."""
    withheld = _grade_withheld(results)
    return {} if withheld is None else {"grade_withheld": withheld.get("reason")}


def _betyg_available(data: WoltaData) -> bool:
    return _betyg_score(data) is not None


def _comparison_available(results: dict) -> bool:
    return _comparison_score(results) is not None


def _capacity_preliminary(data: WoltaData) -> bool:
    """The capacity the grade rests on is not measured yet (battery_params.capacity.state ==
    "preliminary": the datasheet's figure, or the measurement from before the battery's latest
    change, until the battery is measured again). Read only while the server runs rule 3, as on
    wolta.se (ownGradePreliminary)."""
    if not is_active(data.battery_params):
        return False
    capacity = quantity(data.battery_params, "capacity")
    return capacity is not None and capacity.get("state") == "preliminary"


def _grade_preliminary(data: WoltaData, own_flag: Any) -> Any:
    """Maturity of an own-values or comparison grade, by the same rule as wolta.se
    (displayedGradePreliminary): preliminary while the capacity is not measured, else the
    grade's own flag (few days). Before rule 3 only the grade's own flag, as in v0.57.0."""
    return True if _capacity_preliminary(data) else own_flag


def _comparison_grade_attrs(data: WoltaData) -> dict[str, Any]:
    """Attributes that describe the COMPARISON grade (holistic.score_on): its percentile and
    sample size, its period (betyg.period_start/period_end at the top level of the betyg
    block), its maturity, and the details of how it was computed (annual basis, measured
    period figures, price skill, components, external control, benchmark class). Rule:
    an attribute that describes a specific grade follows that grade, so these live on the
    comparison grade sensor always, and on the grade sensor only while it shows the
    comparison grade."""
    results = data.results
    betyg = results.get("betyg") or {}
    peer = betyg.get("peer") or {}
    holistic = betyg.get("holistic") or {}
    return {
        "peer_percentile": peer.get("percentile"),
        "peer_n": peer.get("n"),
        "period_start": betyg.get("period_start"),
        "period_end": betyg.get("period_end"),
        "preliminary": _grade_preliminary(data, betyg.get("preliminary")),
        "n_days": betyg.get("n_days"),
        "annual_basis": (betyg.get("annual") or {}).get("basis"),
        "measured_period_sek": holistic.get("measured_period_sek"),
        "measured_wear_sek": holistic.get("measured_wear_sek"),
        "price_skill": betyg.get("price_skill"),
        "components": betyg.get("components"),
        **_external_control_attr(results),
        **_benchmark_attr(results),
    }


def _grade_basis_attr(data: WoltaData) -> dict[str, Any]:
    """Which grade the grade sensor shows (basis: window | own | comparison) and the
    attributes of that grade. A window or own grade carries only its own dates and maturity
    plus which quantities are the owner's; everything else that describes a grade
    (percentile, annual basis, measured figures, components, benchmark class ...) belongs to
    the comparison grade and is added only for basis == comparison (it is always on the
    comparison grade sensor)."""
    basis, block = _grade_choice(data)
    if block is None:
        return {
            "basis": "comparison",
            "on_own_values": False,
            **_comparison_grade_attrs(data),
        }
    quantities = block.get("own_quantities")
    attrs: dict[str, Any] = {
        "basis": basis,
        "on_own_values": bool(quantities),
    }
    if quantities:
        attrs["own_quantities"] = quantities
    if basis == "own" and block.get("measured_score") is not None:
        attrs["measured_score"] = round(block["measured_score"] * 100, 2)
    attrs.update(
        period_start=block.get("period_start"),
        period_end=block.get("period_end"),
        # The window carries its own maturity; an own-values grade follows the site's rule.
        preliminary=(
            _grade_preliminary(data, block.get("preliminary"))
            if basis == "own" else block.get("preliminary")
        ),
        n_days=block.get("n_days"),
    )
    return attrs


def _decision_available(results: dict) -> bool:
    return results.get("decision") is not None


def _measured_battery_value(results: dict) -> float | None:
    """Annualized measured battery value: holistic.measured_period_sek x annual.factor.

    Spec 2026-07-27 (nettoperiod): the payload went period-first - measured_period_sek is
    a WINDOW sum, not a pre-annualized figure, so the sensor does the x annual.factor
    multiplication itself to keep a stable kr/year unit (HA statistics require it, and the
    energy dashboard would break on a rolling-window unit).

    GROSS, not net. measured_period_sek is the measured battery value BEFORE the wear
    deduction (the backend sets it from g.measured_total_sek and reports the wear
    separately as measured_wear_sek). Keeping gross here is deliberate: it preserves
    continuity of the long-term HA statistics for this entity (the value did not silently
    shift basis mid-history) and it matches the decision.avg_battery_sek fallback in
    _battery_value below, which is a gross modelled figure - a fallback that changed
    meaning depending on which branch produced it would be worse than a documented
    mismatch with the website. Do not "fix" this by subtracting measured_wear_sek without
    also changing the fallback and accepting the statistics discontinuity.

    Comparing this against wolta.se: two things differ, WEAR and UNIT, and only the wear
    part is a basis choice. This sensor is always SEK/year. The site's "Du fangade" figure
    follows the upload length: below 365 days (annual.basis "extrapolated") it is a SUM IN
    KR FOR THE PERIOD, and only from 365 days ("measured") is it a kr/year average. The
    directly comparable figure on the site is therefore the greyed "uppraknat till helar"
    line below 365 days, and "Du fangade" itself from 365 days. That figure is net while
    the site's wear toggle is on (default), so it sits measured_wear_sek x annual.factor
    below this sensor; with the toggle off it matches exactly.

    Worked example, 120-day plant (period 1123, wear 210, factor 3.044): sensor 3418
    kr/year, site "Du fangade 913 kr" (period sum, net), site's yearly projection 2779
    kr/year. 3418 - 2779 = 639 = the wear; the rest of the way down to 913 is the unit.
    An earlier version of this note claimed the gap was measured_wear_sek x 3.65 against
    "Du fangade" - that only ever held for >= 365-day plants, where the units agree.

    Note that the GRADE (see _betyg_score) IS net of wear on both sides. Grade and battery
    value answer different questions - how well you controlled it, versus what it earned -
    and do not have to share a wear convention.

    Gate: annual must be present WITH a factor, AND score_on must be set. annual's presence
    is the backend-owned maturity threshold (same 30-day floor as the old preliminary flag,
    now computed server-side) - but annual is also present on >= 30-day FALLBACK payloads
    (score_on still None), so the score_on check must stay or a fallback plant would start
    showing a value where it correctly shows none today.

    The factor check is DEFENSIVE, not a live branch. Since the F12 audit (2026-08-20) the
    backend refuses to annualise a window shorter than 180 days - a 32-day summer window
    x 11.4 is not a yearly figure (two HA instances against the SAME battery reported 3713
    and 5789 SEK/year for exactly that reason) - but it signals that by omitting the whole
    `annual` block, which the `not annual` leg above already handles. It deliberately does
    NOT send a factor-less dict: versions up to v0.27.0 did `annual["factor"]` as soon as
    the block was truthy, which raises KeyError inside native_value/available and leaves a
    dead sensor until the user updates. Keep this check anyway so a future payload change
    degrades to "no value" instead of throwing.

    Reversed charge/discharge fields (backend spec 2026-10-12): when the server reports
    battery_direction.state == "reversed" the measured value was measured the wrong way
    round, so this returns None and _battery_value falls back to the modelled decision
    value - the same figure the economics then use.

    Data mode (backend spec 2026-10-16 §8.2, R14): once the grade is computed against the
    data-driven benchmark, the grade card's own `annual` and holistic.measured_period_sek
    follow the benchmark's period, while the economics stay anchored on the legacy window.
    The backend carries those legacy figures in the public block betyg.economy =
    {annual, measured_period_sek, score_on}, and its own anchor
    (warm.measured_battery_annual_from) reads that block first. This reads in the same
    order, with the same gate applied to the block itself - never a mix of the two, and no
    fallback to the top level when the block is present but immature. Without the block
    (legacy mode, older caches) the top-level fields apply as before."""
    betyg = results.get("betyg") or {}
    direction = betyg.get("battery_direction")
    if isinstance(direction, dict) and direction.get("state") == "reversed":
        return None
    economy = betyg.get("economy")
    if isinstance(economy, dict):
        annual, score_on, period = (economy.get("annual"), economy.get("score_on"),
                                    economy.get("measured_period_sek"))
    else:
        holistic = betyg.get("holistic") or {}
        annual, score_on, period = (betyg.get("annual"), holistic.get("score_on"),
                                    holistic.get("measured_period_sek"))
    if not annual or annual.get("factor") is None or score_on is None:
        return None
    return round(period * annual["factor"], 2) if period is not None else None


def _battery_value(results: dict) -> float | None:
    """Battery value per year – MEASURED from a mature grade when available
    (holistic.measured_period_sek x annual.factor; wolta.se itself shows the raw window
    sum primarily under 365 days, the sensor applies the same factor to stay annualized),
    otherwise the decision engine's modeled battery share (avg_battery_sek).
    NEVER decision.avg_annual_sek – that's the whole plant's savings
    including the solar value (plan 33)."""
    measured = _measured_battery_value(results)
    if measured is not None:
        return measured
    return (results.get("decision") or {}).get("avg_battery_sek")


def _battery_value_available(results: dict) -> bool:
    return _battery_value(results) is not None


def _history_available(results: dict) -> bool:
    hist = results.get("history")
    if hist is None:
        return False
    yearly = hist.get("yearly") if isinstance(hist, dict) else None
    return bool(yearly)


def _currency(results: dict) -> str:
    return results.get("currency") or "SEK"


def _applied_tariff_attr(results: dict) -> dict[str, Any]:
    """applied_tariff (plan 35 / issue #1): the grid fee/markup/export premium the
    grade calculation actually used (own values or the Swedish default). Top-level
    key on /results — omitted entirely (not None) when the backend hasn't sent it,
    so older cached responses don't show a stale/empty attribute."""
    applied = results.get("applied_tariff")
    if applied is None:
        return {}
    return {"applied_tariff": applied}


def _capex_scope_attr(results: dict) -> dict[str, Any]:
    """capex_scope (backend 2026-07-18): whether the decision block's irr/payback are
    attributed to the battery alone ("battery", plan 33 – native HA profiles) or to the
    whole plant ("plant" – profiles whose scalar purchase price covers solar + battery,
    e.g. wolta.se guide profiles adopted into HA). Omitted entirely when the backend
    hasn't sent it (older API), so cached responses stay clean."""
    scope = (results.get("decision") or {}).get("capex_scope")
    if scope is None:
        return {}
    return {"capex_scope": scope}


def _applied_reserve_attr(results: dict) -> dict[str, Any]:
    """applied_reserve (plan 38 / issue #1): the SoC reserve floor the grade
    calculation actually used, when one is configured. Top-level key on /results —
    omitted entirely (not None) when the backend hasn't sent one (no reserve
    configured, or no grade cached yet), so existing automations checking for its
    presence keep working unchanged."""
    applied = results.get("applied_reserve")
    if applied is None:
        return {}
    return {"applied_reserve": applied}


def _capacity_hint_attr(results: dict) -> dict[str, Any]:
    """capacity_hint (plan 37 / issue #1): set by the backend when the entered battery
    capacity is clearly higher than what the measured data shows (nameplate vs usable).
    Omitted entirely (not None) when absent, so older cached responses stay clean."""
    hint = (results.get("betyg") or {}).get("capacity_hint")
    if hint is None:
        return {}
    return {"capacity_hint": hint}


def _external_control_attr(results: dict) -> dict[str, Any]:
    """external_control (spec 2026-08-26): the backend's ADDITIVE block on results.betyg,
    present only when at least one interval in the grade's window was flagged as
    externally controlled by a flex-market service (e.g. Tibber Grid Rewards). Omitted
    entirely (not None) for an unflagged plant and for every payload cached before this
    backend deploy - same absent-vs-false contract as _capacity_hint_attr above, and the
    same lesson as the annual["factor"] KeyError (<= v0.27.0): a truthy-but-keyless block
    check here would kill this sensor for every user on an older backend/cache."""
    ext = (results.get("betyg") or {}).get("external_control")
    if ext is None:
        return {}
    return {"external_control": ext}


def _benchmark_attr(results: dict) -> dict[str, Any]:
    """benchmark (backend spec 2026-10-16 §8.2): the public block on results.betyg,
    {method, comparable, reasons}, saying whether the grade is compared with other plants
    (comparable) or is a grade of the plant's own, and why. Derived in one place by the
    backend worker and handed over verbatim - the sensor never re-derives the class.
    Present only in data mode; omitted entirely (not None) in legacy mode and for every
    payload cached before the flip, the same absent-vs-None contract as
    _external_control_attr."""
    block = (results.get("betyg") or {}).get("benchmark")
    if block is None:
        return {}
    return {"benchmark": block}


def _comparison_attr(results: dict) -> dict[str, Any]:
    """in_comparison / comparison_reasons (spec 2026-11-11 4.5): read from the same
    results.betyg.benchmark block as the grade, {comparable, reasons}. Describes the plant,
    not the number on the sensor, so it sits on both grade sensors. {} when the block is
    absent.

    comparable only says that the grade can be compared. Whether the plant takes part is
    results.betyg.peer.opted_out (server api 0.170.0): true when the comparison is switched
    off for the plant or for a copy of it. Absent otherwise and on older servers, where
    comparable is the whole answer.

    The reason codes say why the grade is not comparable. They pass through untouched
    (unknown codes included) and only come along when it is not and the list is not empty.
    Opting out has no code from the server, so none is made up here."""
    betyg = results.get("betyg") or {}
    block = betyg.get("benchmark")
    if not isinstance(block, dict) or block.get("comparable") is None:
        return {}
    comparable = bool(block["comparable"])
    opted_out = bool((betyg.get("peer") or {}).get("opted_out"))
    attrs: dict[str, Any] = {"in_comparison": comparable and not opted_out}
    reasons = block.get("reasons")
    if not comparable and reasons:
        attrs["comparison_reasons"] = reasons
    return attrs


def _flex_compensation_attr(results: dict) -> dict[str, Any]:
    """flex_compensation (spec 2026-08-28): the backend's ADDITIVE block on results.betyg
    holding what the flex-market participation paid - measured from the amounts the owner
    entered (or read off the compensation sensor) and/or estimated from the aggregator's
    capacity prices - so it can be shown next to what that participation cost in foregone
    spot value. Present only when at least one of the two amounts exists; omitted entirely
    (not None) for a plant with no flex signal at all and for every payload cached before
    this backend deploy, exactly like _external_control_attr above.

    Handed over VERBATIM, never rebuilt field by field. Two reasons, both load-bearing:
    the amounts have DIFFERENT bases (the estimate spans the whole grade window, the
    measured amount only the months actually entered) so the coverage ratios must travel
    with them for the comparison to mean anything, and a keyed lookup into an optional
    block is the annual["factor"] KeyError (<= v0.27.0) that took the whole sensor down for
    every user on an older backend."""
    flex = (results.get("betyg") or {}).get("flex_compensation")
    if flex is None:
        return {}
    return {"flex_compensation": flex}


def _measured_params_attr(results: dict) -> dict[str, Any]:
    """Measured battery parameters: capacity/power/efficiency as the uploaded meter data
    actually shows them (the observed_* dicts, in the payload since the v0.12.0
    adopt-repairs era), plus a status enum (ok/immature/unmeasurable) explaining why a
    value is absent (observed_*_status, backend api 0.51.0). Mirrors the payload as-is –
    no preliminary-gating here, unlike the adopt repairs
    (coordinator._evaluate_measured_params), which suggest CHANGING the config and
    therefore must not act on immature measurements. Every key is omitted entirely (not
    None) when its payload field is absent – an older cached grade can carry values
    without statuses, or neither – same absent-vs-false contract as _capacity_hint_attr
    above."""
    betyg = results.get("betyg") or {}
    attrs: dict[str, Any] = {}
    for field, value_key, value_attr, status_attr in (
        ("observed_capacity", "kwh", "measured_capacity_kwh", "measured_capacity_status"),
        ("observed_power", "kw", "measured_power_kw", "measured_power_status"),
        ("observed_eff", "eff", "measured_efficiency", "measured_efficiency_status"),
    ):
        obs = betyg.get(field)
        if obs:
            attrs[value_attr] = obs[value_key]
        status = betyg.get(f"{field}_status")
        if status is not None:
            attrs[status_attr] = status
    return attrs


# Server status → stable enum state (slug) for the status sensor. The display is translated via
# translation_key (sv: Klar/Beräknar/Väntar på data/Fel; en: Done/Computing/...) – v0.4.3.
_STATUS_MAP = {
    "done": "done",
    "pending": "computing",
    "running": "computing",
    "error": "error",
    "cold": "waiting_for_data",
    "no_data": "waiting_for_data",
}
_STATUS_OPTIONS = [
    "done", "computing", "waiting_for_data", "error",
    "measuring_battery", "needs_battery_input",
]
# Serverns battery_status → statussensorns slug (spec 2026-09-14 §7.2). Bara de två
# väntande lägena mappas; measured/nameplate/none betyder att jobbstatusen är det
# intressanta igen.
_BATTERY_STATUS_FIRST = {"pending": "measuring_battery", "needs_input": "needs_battery_input"}


def _status_value(r: dict) -> str:
    # Batteritillståndet har företräde (spec 2026-09-14 §7.2): utan känd kapacitet finns
    # inget jobb att rapportera status för.
    bs = _BATTERY_STATUS_FIRST.get(r.get(KEY_BATTERY_STATUS) or "")
    return bs or _STATUS_MAP.get(r.get("status"), "waiting_for_data")


SENSOR_DESCRIPTIONS: tuple[WoltaSensorEntityDescription, ...] = (
    WoltaSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=_STATUS_OPTIONS,
        value_fn=lambda d: _status_value(d.results),
        attr_fn=lambda data: {
            "server_status": data.results.get("status"),
            "job": (data.results.get("job") or {}).get("status"),
            "step": (data.results.get("job") or {}).get("step"),
            # Mätningens framsteg (spec 2026-09-14 §7.2): dygn hittills mot serverns
            # minsta krav, så väntan går att visa utan att gissa hur länge den håller på.
            KEY_BATTERY_STATUS: data.battery_status,
            "detect_days": (data.battery_detect or {}).get("n_days"),
            "detect_min_days": data.detect_min_days,
            **_grade_withheld_attr(data.results),
        },
    ),
    WoltaSensorEntityDescription(
        key="optimeringsbetyg",
        translation_key="optimeringsbetyg",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_betyg_score,
        available_fn=_betyg_available,
        attr_fn=lambda data: (
            {
                **_grade_basis_attr(data),
                **_comparison_attr(data.results),
                # Owner-field attributes (the owner's inputs vs the data, not a grade) stay
                # whichever grade is shown.
                **_applied_tariff_attr(data.results),
                **_applied_reserve_attr(data.results),
                **_capacity_hint_attr(data.results),
                # Rule 3 (active): the measured figures live in the battery sensors instead.
                **(
                    {}
                    if is_active(data.battery_params)
                    else _measured_params_attr(data.results)
                ),
                **_flex_compensation_attr(data.results),
            }
            if _betyg_available(data)
            else {"reason": "not enough data for a grade yet"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="jamforelsebetyg",
        translation_key="jamforelsebetyg",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        # Always the comparison grade (holistic.score_on), whether or not the owner has a
        # grade window: this is the grade that is compared with other installations.
        value_fn=lambda d: _comparison_score(d.results),
        available_fn=lambda d: _comparison_available(d.results),
        attr_fn=lambda data: (
            {
                **_comparison_grade_attrs(data),
                **_comparison_attr(data.results),
            }
            if _comparison_available(data.results)
            else {"reason": "not enough data for a grade yet"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="batterivarde_ar",
        translation_key="batterivarde_ar",
        # unit set dynamically in sensor class
        suggested_display_precision=0,
        value_fn=lambda d: _battery_value(d.results),
        available_fn=lambda d: _battery_value_available(d.results),
        attr_fn=lambda data: (
            {
                # Samma mognadsgrind som value_fn: ett omoget betyg får inte stämpla
                # modellvärdet som "measured".
                "source": (
                    "measured"
                    if _measured_battery_value(data.results) is not None
                    else "modelled"
                ),
                "plant_total_sek": (data.results.get("decision") or {}).get(
                    "avg_annual_sek"
                ),
            }
            if _battery_value_available(data.results)
            else {"reason": "not enough data for a grade yet"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="anlaggningsbesparing_ar",
        translation_key="anlaggningsbesparing_ar",
        # unit set dynamically in sensor class
        suggested_display_precision=0,
        value_fn=lambda d: (d.results.get("decision") or {}).get("avg_annual_sek"),
        available_fn=lambda d: _decision_available(d.results),
        attr_fn=lambda data: (
            {
                "battery_sek": (data.results.get("decision") or {}).get(
                    "avg_battery_sek"
                ),
                "solar_sek": (data.results.get("decision") or {}).get(
                    "avg_solar_sek"
                ),
            }
            if _decision_available(data.results)
            else {"reason": "economy calculations are only available for Swedish price zones"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="irr",
        translation_key="irr",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: (
            round((d.results.get("decision") or {}).get("irr") * 100, 2)
            if (d.results.get("decision") or {}).get("irr") is not None
            else None
        ),
        available_fn=lambda d: _decision_available(d.results),
        attr_fn=lambda data: (
            _capex_scope_attr(data.results)
            if _decision_available(data.results)
            else {"reason": "economy calculations are only available for Swedish price zones"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="payback",
        translation_key="payback",
        native_unit_of_measurement="yr",
        value_fn=lambda d: (d.results.get("decision") or {}).get("payback_years"),
        available_fn=lambda d: _decision_available(d.results),
        attr_fn=lambda data: (
            _capex_scope_attr(data.results)
            if _decision_available(data.results)
            else {"reason": "economy calculations are only available for Swedish price zones"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="facit_i_ar",
        translation_key="facit_i_ar",
        # unit set dynamically in sensor class
        suggested_display_precision=0,
        value_fn=lambda d: (
            (d.results.get("history") or {}).get("yearly", [{}])[-1].get("total_sek")
            if (d.results.get("history") or {}).get("yearly")
            else None
        ),
        available_fn=lambda d: _history_available(d.results),
        attr_fn=lambda data: (
            {
                "yearly": (data.results.get("history") or {}).get("yearly"),
                "breakeven_date": (data.results.get("history") or {}).get(
                    "breakeven_date"
                ),
                "breakeven_total_years": (data.results.get("history") or {}).get(
                    "breakeven_total_years"
                ),
            }
            if _history_available(data.results)
            else {"reason": "economy calculations are only available for Swedish price zones"}
        ),
    ),
    WoltaSensorEntityDescription(
        key="datastatus",
        translation_key="datastatus",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _period_end_ts(d.results),
        available_fn=lambda d: _period_end_ts(d.results) is not None,
        attr_fn=lambda data: {
            "n_days": data.n_days,
            "pending": data.pending,
            "last_uploaded": (
                data.last_uploaded.isoformat() if data.last_uploaded else None
            ),
        },
    ),
)

# ---------------------------------------------------------------------------
# Battery diagnostic sensors (egna batterivärden, spec 2026-11-11 §4.6)
# ---------------------------------------------------------------------------
# Only created when the server runs rule 3 (battery_params.active) - see async_setup_entry.
# A missing value is an unknown state with the attributes kept, never "unavailable".


def _bp_quantity(data: WoltaData, q: str) -> dict | None:
    return quantity(data.battery_params, q)


def _bp_pct(value: Any) -> float | None:
    """A fraction (eff) as percent with one decimal."""
    return round(value * 100, 1) if isinstance(value, (int, float)) else None


def _battery_attrs(q: str, *, percent: bool = False) -> Callable[[WoltaData], dict[str, Any]]:
    def attrs(data: WoltaData) -> dict[str, Any]:
        block = _bp_quantity(data, q)
        if block is None:
            return {}
        out: dict[str, Any] = {
            "state": block.get("state"),
            "source": block.get("source"),
            "period_start": block.get("period_start"),
            "period_end": block.get("period_end"),
        }
        # "measured" is the server's name for Wolta's own value next to the owner's: a
        # measurement, the datasheet figure or an assumption (measured_state/_source say which).
        measured = block.get("measured")
        if block.get("state") == "owner" and isinstance(measured, dict):
            value = measured.get("value")
            if q == "capacity":
                # The sensor's number is net, so Wolta's own value is the net one too.
                value = (data.battery_params or {}).get("measured_dispatchable_kwh")
            elif percent:
                value = _bp_pct(value)
            out["measured_value"] = value
            out["measured_state"] = measured.get("state")
            out["measured_source"] = measured.get("source")
        if q == "capacity":
            if (
                isinstance(measured, dict)
                and measured.get("basis") == "gross"
                and measured.get("value") is not None
            ):
                out["measured_gross_kwh"] = measured["value"]
        return out

    return attrs


def _bp_value(q: str) -> Callable[[WoltaData], Any]:
    def value(data: WoltaData) -> Any:
        block = _bp_quantity(data, q)
        return block.get("value") if block is not None else None

    return value


BATTERY_PARAM_DESCRIPTIONS: tuple[WoltaSensorEntityDescription, ...] = (
    WoltaSensorEntityDescription(
        key="battery_capacity",
        translation_key="battery_capacity",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.battery_params.get("dispatchable_kwh") if d.battery_params else None,
        available_fn=lambda d: d.battery_params is not None,
        attr_fn=_battery_attrs("capacity"),
    ),
    WoltaSensorEntityDescription(
        key="battery_power",
        translation_key="battery_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_bp_value("power"),
        available_fn=lambda d: d.battery_params is not None,
        attr_fn=_battery_attrs("power"),
    ),
    WoltaSensorEntityDescription(
        key="battery_efficiency",
        translation_key="battery_efficiency",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: _bp_pct((_bp_quantity(d, "eff") or {}).get("value")),
        available_fn=lambda d: d.battery_params is not None,
        attr_fn=_battery_attrs("eff", percent=True),
    ),
    WoltaSensorEntityDescription(
        key="battery_reserve",
        translation_key="battery_reserve",
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_bp_value("reserve"),
        available_fn=lambda d: d.battery_params is not None,
        attr_fn=_battery_attrs("reserve"),
    ),
)


# ---------------------------------------------------------------------------
# Monthly cost sensors (results.monthly_cost)
# ---------------------------------------------------------------------------
# Server block: {unavailable_reason, tz, current, previous}. The sensors read only
# current/previous and their fields, so a month that is a dict is usable even when the
# server sets unavailable_reason (e.g. "input_error") for the other one. A missing block,
# month or field is unavailable without any logging.


def _monthly(results: dict, which: str = "current") -> dict | None:
    """monthly_cost[which], or None when the block or the month is missing."""
    block = results.get("monthly_cost")
    if not isinstance(block, dict):
        return None
    month = block.get(which)
    return month if isinstance(month, dict) else None


def _monthly_attrs(results: dict, field: str) -> dict[str, Any]:
    """Attributes shared by the monthly sensors: which month the value covers, how far the
    data reaches, whether it is preliminary (month not complete), and the previous month's
    value of `field` with its source and completeness. `source`/`preliminary` describe the
    running month (always computed from flows, so in practice preliminary); the
    previous_month_* ones tell whether the closed month's figure is final."""
    current = _monthly(results) or {}
    previous = _monthly(results, "previous") or {}
    return {
        "month": current.get("month"),
        "source": current.get("source"),
        "through": current.get("through"),
        "days_covered": current.get("days_covered"),
        "days_in_month": current.get("days_in_month"),
        "preliminary": not current.get("complete"),
        "previous_month": previous.get("month"),
        "previous_month_value": previous.get(field),
        "previous_month_source": previous.get("source"),
        "previous_month_complete": previous.get("complete"),
    }


def _monthly_value(field: str) -> Callable[[WoltaData], Any]:
    def value(data: WoltaData) -> Any:
        return (_monthly(data.results) or {}).get(field)

    return value


def _monthly_available(field: str) -> Callable[[WoltaData], bool]:
    def available(data: WoltaData) -> bool:
        return (_monthly(data.results) or {}).get(field) is not None

    return available


def _monthly_attr_fn(
    field: str,
    extra: dict[str, str],
    previous_extra: dict[str, str] | None = None,
) -> Callable[[WoltaData], dict[str, Any]]:
    """Common attributes plus `extra` (attribute name -> field in the current month) and
    `previous_extra` (attribute name -> field in the previous month)."""

    def attrs(data: WoltaData) -> dict[str, Any]:
        current = _monthly(data.results) or {}
        previous = _monthly(data.results, "previous") or {}
        return {
            **_monthly_attrs(data.results, field),
            **{name: current.get(src) for name, src in extra.items()},
            **{name: previous.get(src) for name, src in (previous_extra or {}).items()},
        }

    return attrs


MONTHLY_COST_DESCRIPTIONS: tuple[WoltaSensorEntityDescription, ...] = (
    WoltaSensorEntityDescription(
        key="avg_cost_consumed_month",
        translation_key="avg_cost_consumed_month",
        suggested_display_precision=2,
        value_fn=_monthly_value("avg_consumed"),
        available_fn=_monthly_available("avg_consumed"),
        attr_fn=_monthly_attr_fn(
            "avg_consumed",
            {
                "consumed_kwh": "load_kwh",
                "cost": "cost_sek",
                "cost_without_battery": "cost_no_battery_sek",
            },
        ),
    ),
    WoltaSensorEntityDescription(
        key="avg_cost_consumed_month_no_battery",
        translation_key="avg_cost_consumed_month_no_battery",
        suggested_display_precision=2,
        value_fn=_monthly_value("avg_consumed_no_battery"),
        available_fn=_monthly_available("avg_consumed_no_battery"),
        attr_fn=_monthly_attr_fn("avg_consumed_no_battery", {}),
    ),
    WoltaSensorEntityDescription(
        key="avg_price_bought_month",
        translation_key="avg_price_bought_month",
        suggested_display_precision=2,
        value_fn=_monthly_value("avg_bought"),
        available_fn=_monthly_available("avg_bought"),
        attr_fn=_monthly_attr_fn(
            "avg_bought",
            {
                "without_battery": "avg_bought_no_battery",
                "spot_part": "avg_spot_bought",
                "bought_kwh": "import_kwh",
            },
        ),
    ),
)


# The battery's saving this month in currency. A total that restarts every month, so the
# entity reports last_reset (WoltaMonthlySavingSensor) and statistics sum it per month.
MONTHLY_SAVING_DESCRIPTION = WoltaSensorEntityDescription(
    key="battery_saving_month",
    translation_key="battery_saving_month",
    device_class=SensorDeviceClass.MONETARY,
    state_class=SensorStateClass.TOTAL,
    suggested_display_precision=0,
    value_fn=_monthly_value("battery_saving_sek"),
    available_fn=_monthly_available("battery_saving_sek"),
    attr_fn=_monthly_attr_fn(
        "battery_saving_sek",
        {},
        {"previous_month_stored_delta_kwh": "stored_delta_kwh"},
    ),
)


# Keys whose unit depends on results.currency
_CURRENCY_KEYS = frozenset({"batterivarde_ar", "facit_i_ar", "battery_saving_month"})
# Same, but per kWh ("SEK/kWh")
_CURRENCY_PER_KWH_KEYS = frozenset(d.key for d in MONTHLY_COST_DESCRIPTIONS)


# ---------------------------------------------------------------------------
# Entity class
# ---------------------------------------------------------------------------


def _device_info(entry: ConfigEntry) -> DeviceInfo:
    """The one Wolta device every sensor of an entry attaches to."""
    link = entry.data.get(CONF_LINK_TOKEN)
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name="Wolta",
        manufacturer="Wolta",
        entry_type="service",
        configuration_url=link_url(link) if link else f"{WOLTA_API_BASE}/anlaggning",
    )


# The sensors whose value is a grade: these forget it when the server withholds the grade.
_GRADE_KEYS = frozenset({"optimeringsbetyg", "jamforelsebetyg"})


class WoltaSensor(CoordinatorEntity[WoltaCoordinator], SensorEntity):
    """A single Wolta sensor backed by the coordinator."""

    entity_description: WoltaSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WoltaCoordinator,
        entry: ConfigEntry,
        description: WoltaSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._entry = entry
        # v0.4.2: last known value/attribute – served during an in-progress server
        # computation (recompute changes the fingerprint → betyg/decision is missing for a minute)
        # so the sensors avoid the unavailable blip. In-memory only: after an HA restart
        # mid-computation, the sensor is unavailable until the computation finishes (fine).
        self._last_value: Any = None
        self._last_attrs: dict[str, Any] | None = None
        self._attr_unique_id = f"{entry.unique_id}_{description.key}"
        # Läslänk, aldrig ägar-tokenet (spec 2026-08-24). Saknas den cachade länken
        # (mint har aldrig lyckats) faller vi tillbaka på den tokenlösa sidan.
        self._attr_device_info = _device_info(entry)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def available(self) -> bool:
        """Sensor is available when coordinator has data and source is not None.
        During an in-progress server computation (pending), the sensor counts as available
        if a previously known value is there to keep."""
        if not self.coordinator.last_update_success or self.coordinator.data is None:
            return False
        if self.entity_description.available_fn(self.coordinator.data):
            return True
        return self.coordinator.data.pending and self._last_value is not None

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        val = self.entity_description.value_fn(self.coordinator.data)
        if val is None and self.coordinator.data.pending:
            return self._last_value
        if val is not None:
            self._last_value = val
        return val

    @property
    def native_unit_of_measurement(self) -> str | None:
        """For currency sensors, read unit from results.currency dynamically."""
        if self.entity_description.key in _CURRENCY_KEYS:
            if self.coordinator.data is None:
                return None
            return _currency(self.coordinator.data.results)
        if self.entity_description.key in _CURRENCY_PER_KWH_KEYS:
            if self.coordinator.data is None:
                return None
            return f"{_currency(self.coordinator.data.results)}/kWh"
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self.coordinator.data is None:
            return {}
        data = self.coordinator.data
        if (
            not self.entity_description.available_fn(data)
            and data.pending
            and self._last_attrs is not None
        ):
            # Retained attributes during recompute, flagged so it's visible in the UI (v0.4.4: eng. keys)
            return {**self._last_attrs, "computing": True}
        attrs = self.entity_description.attr_fn(data)
        if self.entity_description.available_fn(data):
            self._last_attrs = attrs
        return attrs

    @callback
    def _handle_coordinator_update(self) -> None:
        """A withheld grade is forgotten before the state is written: otherwise the figure from
        before the data check rejected the data would come back as the last known value during
        this or a later recompute."""
        data = self.coordinator.data
        if (
            self.entity_description.key in _GRADE_KEYS
            and data is not None
            and _grade_withheld(data.results) is not None
        ):
            self._last_value = None
            self._last_attrs = None
        super()._handle_coordinator_update()


class WoltaMonthlySavingSensor(WoltaSensor):
    """battery_saving_sek for the running month; a total with last_reset at the month start.

    last_reset is read from the same data as the value, so a month rollover changes both in
    one update. While the block is missing (a server computation) the last known last_reset
    is kept, like the value is."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._last_reset: datetime | None = None

    @property
    def last_reset(self) -> datetime | None:
        return self._last_reset

    def _refresh_last_reset(self) -> None:
        """Recompute last_reset from the current data; keep the old one when the block or
        month is missing. Zone lookup is HA's cached helper (no disk read once preloaded)."""
        data = self.coordinator.data
        if data is None:
            return
        block = data.results.get("monthly_cost")
        month = (_monthly(data.results) or {}).get("month")
        if not isinstance(block, dict) or not isinstance(month, str):
            return
        try:
            year, mon = (int(part) for part in month.split("-"))
            tz_name = block.get("tz")
            tz = None
            if isinstance(tz_name, str) and tz_name:
                try:
                    tz = dt_util.get_time_zone(tz_name)
                except (ValueError, TypeError):
                    tz = None  # odd name (absolute path, "..", NUL): use the default zone
            tz = tz or dt_util.get_default_time_zone()
            self._last_reset = datetime(year, mon, 1, tzinfo=tz)
        except (ValueError, TypeError):
            pass

    async def async_added_to_hass(self) -> None:
        # Load the zone off the event loop once, so the sync lookups below hit the cache.
        data = self.coordinator.data
        block = data.results.get("monthly_cost") if data is not None else None
        tz_name = block.get("tz") if isinstance(block, dict) else None
        if isinstance(tz_name, str) and tz_name:
            try:
                await dt_util.async_get_time_zone(tz_name)
            except (ValueError, TypeError):
                pass  # odd name: _refresh_last_reset falls back to the default zone
        self._refresh_last_reset()
        await super().async_added_to_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        # Before the base class writes state, so value and last_reset switch together.
        self._refresh_last_reset()
        super()._handle_coordinator_update()


class WoltaSpotPriceSensor(CoordinatorEntity[WoltaPriceCoordinator], SensorEntity):
    """Current spot price (SEK/kWh, excluding VAT) with the price series as an attribute.

    Information only: backed by WoltaPriceCoordinator and nothing else, so it reads and
    writes nothing the grade, the upload or the profile use, and a failing price endpoint
    only makes these two sensors unavailable. The with_forecast variant adds the forecast
    points (up to three days ahead) to the series; it is disabled by default, and only an
    enabled one makes the coordinator fetch the days beyond tomorrow.
    """

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "SEK/kWh"
    _attr_suggested_display_precision = 3
    # The series is hundreds of points; the recorder would store it on every change.
    _unrecorded_attributes = frozenset({"prices"})

    def __init__(
        self,
        coordinator: WoltaPriceCoordinator,
        entry: ConfigEntry,
        *,
        with_forecast: bool,
    ) -> None:
        super().__init__(coordinator)
        self._with_forecast = with_forecast
        key = "spot_price_with_forecast" if with_forecast else "spot_price"
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_entity_registry_enabled_default = not with_forecast
        self._attr_device_info = _device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._with_forecast:
            # Only an enabled entity is ever added to hass (a disabled one is just a
            # registry entry), so being here means the user wants the forecast: ask the
            # coordinator to fetch the days beyond tomorrow too. The spot-only sensor never
            # asks, so it causes no extra request. Enabling or disabling the entity
            # reloads the entry, which re-evaluates this.
            self.async_on_remove(self.coordinator.async_request_full_forecast())
        # The coordinator polls every 15 minutes, unaligned to the quarter. Re-evaluate
        # the state at each quarter boundary so it flips on time without a poll.
        self.async_on_remove(
            async_track_utc_time_change(
                self.hass, self._quarter_boundary, minute=(0, 15, 30, 45), second=1
            )
        )

    @callback
    def _quarter_boundary(self, _now: datetime) -> None:
        self.async_write_ha_state()

    def _current(self) -> float | None:
        data = self.coordinator.data
        return None if data is None else current_price(data, dt_util.utcnow())

    @property
    def available(self) -> bool:
        # data is None until the first price refresh has finished: that refresh runs
        # after platform setup and last_update_success defaults to True before it.
        # _current() is None when no point covers this quarter (stale data) or the
        # covering point has no price (no exchange rate).
        return self.coordinator.last_update_success and self._current() is not None

    @property
    def native_value(self) -> float | None:
        return self._current()

    def _forecast(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        forecast = data.get("forecast") if self._with_forecast else None
        return forecast if isinstance(forecast, dict) else None

    @property
    def attribution(self) -> str | None:
        data = self.coordinator.data or {}
        source = data.get("source")
        forecast = self._forecast()
        forecast_source = forecast.get("source") if forecast else None
        if forecast_source is None and self._with_forecast and forecast_days(data):
            # Tomorrow's prices are out, so /prices/now has no forecast any more, but the
            # days beyond tomorrow are forecast and need the same credit.
            full = data.get(FULL_FORECAST_KEY)
            forecast_source = full.get("source") if isinstance(full, dict) else None
        if source and forecast_source:
            return f"{source} {forecast_source}"
        return source or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {}
        attrs: dict[str, Any] = {
            "prices": price_series(data, with_forecast=self._with_forecast),
            "vat_factor": data.get("vat_factor"),
            "tomorrow_complete": data.get("tomorrow_complete"),
        }
        if self._with_forecast:
            forecast = self._forecast()
            attrs["forecast_issued_at"] = forecast.get("issued_at") if forecast else None
            # The API's accuracy object, passed through unchanged.
            attrs["forecast_accuracy"] = forecast.get("accuracy") if forecast else None
            # Days 2 and 3: issue time and accuracy per day (the points are in `prices`).
            attrs["forecast_days"] = forecast_days(data)
        return attrs


class _WoltaProfilePriceSensor(CoordinatorEntity[WoltaPriceCoordinator], SensorEntity):
    """Base of the four sensors that read the owner's GET /profile/prices answer: the
    purchase and the sale price, each with and without the forecast days. The subclasses
    only name the price (`_kind`), the translation key and whether the forecast is in.

    Information only, like the spot sensors: backed by WoltaPriceCoordinator and nothing
    else, so it reads and writes nothing the grade, the upload or the profile use. The
    server works the price out from the tariff the owner has set; the integration only
    reads it. All four are disabled by default, and an enabled one makes the coordinator
    call the endpoint (one request per poll, however many of them are enabled). The state
    switches at each quarter boundary from the series already fetched, without a poll.

    The two prices are available separately on the server (`available` / `sale_available`,
    with `reason` / `sale_reason`): the purchase side needs the import tariff, the sale side
    the grid benefit. A sensor whose own side has no price shows the state `unknown` with
    `reason` (that side's reason) and stays available, because Home Assistant drops every
    attribute of an unavailable entity and the reason is the point of the answer. It is
    `unavailable` only when there is no data at all (see `available`).

    The purchase side has no quarter-hour price with a monthly-price contract (`reason`
    `monthly_price_contract`: the price is set after the month is over). `prices` of the
    purchase sensors carries `grid_fee` per quarter (SEK/kWh excluding VAT, the quarter's whole
    variable grid fee) and the sale sensors `grid_benefit` (SEK/kWh, the quarter's whole grid
    benefit, its percentage of spot included), each following its own time periods.
    """

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "SEK/kWh"
    _attr_suggested_display_precision = 3
    _attr_entity_registry_enabled_default = False
    # The series is up to ~190 points (about 400 with the forecast days); the recorder would
    # store it on every change.
    _unrecorded_attributes = frozenset({"prices"})

    # Set by the subclasses.
    _kind: str  # "purchase" or "sale"
    _key: str  # translation key and unique-id suffix
    _with_forecast: bool

    def __init__(self, coordinator: WoltaPriceCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = self._key
        self._attr_unique_id = f"{entry.unique_id}_{self._key}"
        self._attr_device_info = _device_info(entry)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Only an enabled entity is ever added to hass (a disabled one is just a registry
        # entry), so being here means the user wants the price: ask the coordinator to
        # fetch it. Enabling or disabling the entity reloads the entry, which re-evaluates
        # this.
        self.async_on_remove(self.coordinator.async_request_purchase_prices())
        self.async_on_remove(
            async_track_utc_time_change(
                self.hass, self._quarter_boundary, minute=(0, 15, 30, 45), second=1
            )
        )

    @callback
    def _quarter_boundary(self, _now: datetime) -> None:
        self.async_write_ha_state()

    def _purchase(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        purchase = data.get(PURCHASE_KEY)
        return purchase if isinstance(purchase, dict) else None

    def _own_side_priced(self, purchase: dict[str, Any]) -> bool:
        """Whether the server says this sensor's price (purchase or sale) is available."""
        flag = "available" if self._kind == "purchase" else "sale_available"
        return purchase.get(flag) is True

    def _current(self) -> float | None:
        purchase, now = self._purchase(), dt_util.utcnow()
        if self._kind == "purchase":
            return current_purchase(purchase, now)
        return current_sale(purchase, now)

    @property
    def available(self) -> bool:
        # Unavailable: /prices/now failed (the coordinator fails, like the spot sensors),
        # there is no data (not fetched yet, a server before 0.118.0, or the request failed
        # with no earlier answer to fall back on) or the data is stale (no quarter covers
        # now). A failed poll alone does not make it unavailable: the coordinator keeps the
        # last good response, and this check ends it once that series no longer covers now.
        #
        # When the server ANSWERED that it has no price on this sensor's side (with a
        # `reason`), or the covering quarter has none (that year's energy-tax rule is
        # missing, no spot price), the entity is available with the state `unknown` instead:
        # Home Assistant drops every attribute of an unavailable entity, and `reason` (what
        # the owner has to do) is the whole point of that answer. A server before 0.119.0
        # has no `sale_available`, so the sale sensors sit at `unknown` there.
        #
        # The coverage bound applies to the not-priced side too. The coordinator keeps an
        # answer in which only the OTHER side was priced (e.g. a sale-only answer); after a
        # failed fetch that answer would otherwise show this sensor's old `reason` for good.
        # An answer with no points at all has nothing to bound and keeps showing its reason.
        purchase = self._purchase()
        if not self.coordinator.last_update_success or purchase is None:
            return False
        if not self._own_side_priced(purchase) and not purchase_has_points(purchase):
            return True
        return purchase_covers(purchase, dt_util.utcnow())

    @property
    def native_value(self) -> float | None:
        return self._current()

    @property
    def attribution(self) -> str | None:
        # The spot price inside these prices is the same market data the spot sensors show;
        # the credit comes from /prices/now. The forecast variants add the forecast sources
        # when the server sent forecast days (it sends the credit exactly then).
        source = (self.coordinator.data or {}).get("source") or None
        forecast_source = self._forecast_source()
        if source and forecast_source:
            return f"{source} {forecast_source}"
        return source or forecast_source

    def _forecast_source(self) -> str | None:
        if not self._with_forecast:
            return None
        purchase = self._purchase()
        source = purchase.get("forecast_source") if purchase else None
        return source if isinstance(source, str) and source else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        purchase = self._purchase()
        if purchase is None:
            return {}
        reason_key = "reason" if self._kind == "purchase" else "sale_reason"
        if self._with_forecast:
            prices = with_forecast_series(purchase, self._kind)
        elif self._kind == "purchase":
            prices = purchase_series(purchase)
        else:
            prices = sale_series(purchase)
        attrs: dict[str, Any] = {
            "prices": prices,
            "components": purchase.get("components"),
            # The reason of THIS sensor's side: the other side's reason is on the other sensor.
            "reason": purchase.get(reason_key),
            "tomorrow_complete": purchase.get("tomorrow_complete"),
        }
        if self._with_forecast:
            # Required wherever the forecast is shown (the server's attribution string);
            # None when there are no forecast days.
            attrs["forecast_source"] = self._forecast_source()
            # Issue time per forecast day (the points are in `prices`).
            attrs["forecast_days"] = forecast_day_info(purchase)
        return attrs


class WoltaPurchasePriceSensor(_WoltaProfilePriceSensor):
    """What the owner pays for electricity right now: SEK/kWh INCLUDING VAT, for the
    current quarter-hour (spot + supplier markup + energy tax after any reduction + variable
    grid fee, VAT on all of it). Subscription, fuse fee, power tariff and fixed-price
    contracts are not in it. The spot price sensors next to it stay EXCLUDING VAT.

    States: a price; `unknown` with the `reason` attribute when the server has no price for
    the owner (tariff not set, ...) or the covering quarter has none; `unavailable` only when
    there is no data at all (see the base class).
    """

    _kind = "purchase"
    _key = "purchase_price"
    _with_forecast = False


class WoltaSalePriceSensor(_WoltaProfilePriceSensor):
    """What the owner is paid for sold electricity right now: SEK/kWh EXCLUDING VAT (a
    private person sells without VAT), for the current quarter-hour: spot + the grid benefit
    of that quarter (the time-period price when the quarter is in one of the owner's time
    periods, else the base price, plus its percentage of spot) + the retailer's terms + the tax
    reduction for micro-production. `prices` carries `grid_benefit` per quarter (SEK/kWh) so the
    owner can see why the grid benefit differs.

    `reason` is the server's `sale_reason`: `grid_benefit_not_set` (enter the grid benefit
    under Configure -> Settings -> Tariffs), `fx_missing` or `zone_not_supported`.
    """

    _kind = "sale"
    _key = "sale_price"
    _with_forecast = False


class WoltaPurchasePriceWithForecastSensor(_WoltaProfilePriceSensor):
    """The purchase price with the forecast days in `prices` (points marked `forecast` and
    `horizon`), as the spot price with forecast is to the spot price. A separate sensor
    because whoever reads `prices` of the purchase price sensor must not suddenly get
    forecast points. The state is the current published price, as on the plain sensor; the
    forecast sources are in `forecast_source` and in `attribution`."""

    _kind = "purchase"
    _key = "purchase_price_with_forecast"
    _with_forecast = True


class WoltaSalePriceWithForecastSensor(_WoltaProfilePriceSensor):
    """The sale price with the forecast days in `prices`: see WoltaPurchasePriceWithForecastSensor."""

    _kind = "sale"
    _key = "sale_price_with_forecast"
    _with_forecast = True


# ---------------------------------------------------------------------------
# Platform setup
# ---------------------------------------------------------------------------


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Wolta sensors from a config entry."""
    coordinator: WoltaCoordinator = entry.runtime_data
    async_add_entities(
        WoltaSensor(coordinator=coordinator, entry=entry, description=desc)
        for desc in SENSOR_DESCRIPTIONS
    )
    # Monthly cost averages: for every plant (also without a battery).
    async_add_entities(
        WoltaSensor(coordinator=coordinator, entry=entry, description=desc)
        for desc in MONTHLY_COST_DESCRIPTIONS
    )
    async_add_entities(
        [
            WoltaMonthlySavingSensor(
                coordinator=coordinator, entry=entry, description=MONTHLY_SAVING_DESCRIPTION
            )
        ]
    )
    # Diagnostic battery values: only when the server runs rule 3. What was built is noted
    # on the coordinator, which asks for a reload when the server later switches (§4.7).
    # Entities already in the registry stay there if the server switches back (§4.12).
    active = is_active(coordinator.data.battery_params if coordinator.data else None)
    coordinator.diagnostics_built = active
    if active:
        async_add_entities(
            WoltaSensor(coordinator=coordinator, entry=entry, description=desc)
            for desc in BATTERY_PARAM_DESCRIPTIONS
        )
    # Spot prices: only when the price coordinator exists. Separate from the entities
    # above on purpose - see WoltaSpotPriceSensor.
    if coordinator.prices is not None:
        async_add_entities(
            WoltaSpotPriceSensor(coordinator.prices, entry, with_forecast=flag)
            for flag in (False, True)
        )
        async_add_entities(
            cls(coordinator.prices, entry)
            for cls in (
                WoltaPurchasePriceSensor,
                WoltaSalePriceSensor,
                WoltaPurchasePriceWithForecastSensor,
                WoltaSalePriceWithForecastSensor,
            )
        )
