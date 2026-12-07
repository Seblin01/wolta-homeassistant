"""Tests for custom_components/wolta/__init__.py (TDD)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.wolta.const import (
    CONF_BATT_IN,
    CONF_BATT_OUT,
    CONF_GRID_IN,
    CONF_GRID_OUT,
    CONF_LINK_TOKEN,
    CONF_PLANT_ID,
    CONF_SOLAR,
    CONF_TOKEN,
    CONF_ZONE,
    DOMAIN,
    WOLTA_API_BASE,
)

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

TOKEN = "tok-init-test"
ZONE = "SE3"

ENTRY_DATA = {
    CONF_TOKEN: TOKEN,
    CONF_ZONE: ZONE,
    CONF_BATT_IN: "sensor.batt_in",
    CONF_BATT_OUT: "sensor.batt_out",
    CONF_GRID_IN: "sensor.grid_in",
    CONF_GRID_OUT: "sensor.grid_out",
    CONF_SOLAR: "sensor.solar",
    # A modern entry (>= v0.16.0) carries its own random plant id; the legacy migration
    # tests below build entries without one on purpose.
    CONF_PLANT_ID: "a" * 32,
}


def _close_task(hass, coro, name=None):
    """Stand-in for ConfigEntry.async_create_background_task on a MagicMock entry:
    close the coroutine so it is not reported as never awaited."""
    coro.close()


def _make_mock_coordinator():
    """Return a mock WoltaCoordinator."""
    coord = MagicMock()
    coord.async_config_entry_first_refresh = AsyncMock()
    coord.async_unload = AsyncMock(return_value=True)
    return coord


# ---------------------------------------------------------------------------
# Test: async_setup_entry sets runtime_data and forwards platforms
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_setup_entry_sets_runtime_data_and_forwards_platforms(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
):
    """async_setup_entry must set entry.runtime_data and forward platforms.

    Also mints the read link on setup (spec 2026-08-24): a successful mint must update
    the entry with the fresh CONF_LINK_TOKEN. async_update_entry is patched because it
    raises UnknownEntry for a MagicMock entry that was never registered with
    hass.config_entries (config_entries.py: `if entry.entry_id not in self._entries`).
    """
    aioclient_mock.post(
        f"{WOLTA_API_BASE}/api/v1/profile/link", json={"link_token": "wpl_setup"}
    )
    mock_coord = _make_mock_coordinator()
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()
    mock_entry.entry_id = "test_entry_id"
    mock_entry.domain = DOMAIN
    mock_entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    mock_entry.async_create_background_task = _close_task  # the price refresh, see __init__

    with (
        patch(
            "custom_components.wolta.WoltaCoordinator",
            return_value=mock_coord,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            new_callable=AsyncMock,
        ) as mock_forward,
        patch(
            "homeassistant.config_entries.ConfigEntries.async_update_entry",
        ) as mock_update_entry,
    ):
        from custom_components.wolta import async_setup_entry

        result = await async_setup_entry(hass, mock_entry)

    assert result is True
    # runtime_data must be set to the coordinator
    assert mock_entry.runtime_data == mock_coord
    # async_config_entry_first_refresh must have been called
    mock_coord.async_config_entry_first_refresh.assert_awaited_once()
    # the freshly minted link is written back onto the entry
    mock_update_entry.assert_called_once()
    _, kwargs = mock_update_entry.call_args
    assert kwargs["data"][CONF_LINK_TOKEN] == "wpl_setup"


@pytest.mark.asyncio
async def test_async_setup_entry_survives_mint_link_failure(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
):
    """A failed mint (offline, older backend, …) must never fail the entry (spec
    2026-08-24) – setup proceeds and entry.data is left untouched."""
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/link", status=503)
    mock_coord = _make_mock_coordinator()
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()
    mock_entry.entry_id = "test_entry_id"
    mock_entry.domain = DOMAIN
    mock_entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    mock_entry.async_create_background_task = _close_task  # the price refresh, see __init__

    with (
        patch(
            "custom_components.wolta.WoltaCoordinator",
            return_value=mock_coord,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            new_callable=AsyncMock,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_update_entry",
        ) as mock_update_entry,
    ):
        from custom_components.wolta import async_setup_entry

        result = await async_setup_entry(hass, mock_entry)

    assert result is True
    mock_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_async_setup_entry_survives_mint_link_offline(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
):
    """Kodgranskning (kritiskt fynd 1): the property that actually matters to a user
    whose internet is down when HA restarts – a real connection failure (not an HTTP
    error status) out of mint_link must still leave the entry set up."""
    connection_key = aiohttp.client_reqrep.ConnectionKey(
        host="wolta.se", port=443, is_ssl=True, ssl=None,
        proxy=None, proxy_auth=None, proxy_headers_hash=None)
    aioclient_mock.post(
        f"{WOLTA_API_BASE}/api/v1/profile/link",
        exc=aiohttp.ClientConnectorError(connection_key=connection_key, os_error=OSError("offline")),
    )
    mock_coord = _make_mock_coordinator()
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()
    mock_entry.entry_id = "test_entry_id"
    mock_entry.domain = DOMAIN
    mock_entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    mock_entry.async_create_background_task = _close_task  # the price refresh, see __init__

    with (
        patch(
            "custom_components.wolta.WoltaCoordinator",
            return_value=mock_coord,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            new_callable=AsyncMock,
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_update_entry",
        ) as mock_update_entry,
    ):
        from custom_components.wolta import async_setup_entry

        result = await async_setup_entry(hass, mock_entry)

    assert result is True
    mock_update_entry.assert_not_called()
    mock_coord.async_config_entry_first_refresh.assert_awaited_once()


# ---------------------------------------------------------------------------
# Test: async_unload_entry unloads platforms
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_unload_entry_unloads_platforms(hass: HomeAssistant):
    """async_unload_entry returns True when unload succeeds."""
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()

    with patch(
        "homeassistant.config_entries.ConfigEntries.async_unload_platforms",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_unload:
        from custom_components.wolta import async_unload_entry

        result = await async_unload_entry(hass, mock_entry)

    assert result is True


# ---------------------------------------------------------------------------
# Test: async_remove_entry calls client.delete with token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_remove_entry_deletes_profile(hass: HomeAssistant):
    """async_remove_entry must call client.delete(token)."""
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()

    mock_client = MagicMock()
    mock_client.delete = AsyncMock()

    with (
        patch("custom_components.wolta.WoltaApiClient", return_value=mock_client),
        patch("custom_components.wolta.async_get_clientsession"),
    ):
        from custom_components.wolta import async_remove_entry

        await async_remove_entry(hass, mock_entry)

    mock_client.delete.assert_awaited_once_with(TOKEN)


@pytest.mark.asyncio
async def test_async_remove_entry_deletes_only_its_own_repairs(hass: HomeAssistant):
    """The issue registry does not clean up per config entry (spec 2026-10-15 F3): a
    removed plant's repairs would stand until the next restart. Another entry's stay."""
    from homeassistant.helpers import issue_registry as ir

    from custom_components.wolta.const import CONF_CREATED_BY_HA

    for issue_id in ("upload_stalled_abc", "battery_direction_abc",
                     "upload_stalled_other"):
        ir.async_create_issue(hass, DOMAIN, issue_id, is_fixable=False,
                              severity=ir.IssueSeverity.WARNING,
                              translation_key="upload_stalled")
    mock_entry = MagicMock()
    mock_entry.entry_id = "abc"
    mock_entry.data = {**ENTRY_DATA, CONF_CREATED_BY_HA: False}

    from custom_components.wolta import async_remove_entry

    await async_remove_entry(hass, mock_entry)
    reg = ir.async_get(hass)
    assert reg.async_get_issue(DOMAIN, "upload_stalled_abc") is None
    assert reg.async_get_issue(DOMAIN, "battery_direction_abc") is None
    assert reg.async_get_issue(DOMAIN, "upload_stalled_other") is not None


# ---------------------------------------------------------------------------
# Test: async_remove_entry swallows errors (best-effort delete)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_remove_entry_swallows_client_error(hass: HomeAssistant):
    """async_remove_entry must not raise even when client.delete fails."""
    import aiohttp

    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()

    mock_client = MagicMock()
    mock_client.delete = AsyncMock(side_effect=aiohttp.ClientError("gone"))

    with (
        patch("custom_components.wolta.WoltaApiClient", return_value=mock_client),
        patch("custom_components.wolta.async_get_clientsession"),
    ):
        from custom_components.wolta import async_remove_entry

        # Must not raise
        await async_remove_entry(hass, mock_entry)


# ---------------------------------------------------------------------------
# B8: radera-skydd – länkade profiler (created_by_ha=False) överlever borttagning
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_async_remove_entry_keeps_linked_profile(hass: HomeAssistant):
    """created_by_ha=False (koppla-spåret) → INGEN server-DELETE vid borttagning.
    Webbprofilen inkl. CSV-historik är inte vår att radera."""
    from custom_components.wolta.const import CONF_CREATED_BY_HA

    mock_entry = MagicMock()
    mock_entry.data = {**ENTRY_DATA, CONF_CREATED_BY_HA: False}

    mock_client = MagicMock()
    mock_client.delete = AsyncMock()

    with (
        patch("custom_components.wolta.WoltaApiClient", return_value=mock_client),
        patch("custom_components.wolta.async_get_clientsession"),
    ):
        from custom_components.wolta import async_remove_entry

        await async_remove_entry(hass, mock_entry)

    mock_client.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_async_remove_entry_legacy_entry_still_deletes(hass: HomeAssistant):
    """Nyckeln saknas (pre-v0.10.0-entry) → default True → DELETE som dokumenterat."""
    mock_entry = MagicMock()
    mock_entry.data = ENTRY_DATA.copy()
    assert "created_by_ha" not in mock_entry.data

    mock_client = MagicMock()
    mock_client.delete = AsyncMock()

    with (
        patch("custom_components.wolta.WoltaApiClient", return_value=mock_client),
        patch("custom_components.wolta.async_get_clientsession"),
    ):
        from custom_components.wolta import async_remove_entry

        await async_remove_entry(hass, mock_entry)

    mock_client.delete.assert_awaited_once_with(TOKEN)


# ---------------------------------------------------------------------------
# View-only smoke: real coordinator + real platform setup over an entry
# without any stream/entity fields
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_view_only_entry_platforms_smoke(hass: HomeAssistant):
    """Real WoltaCoordinator + real sensor/button setup over a view-only entry.

    A view-only entry has NO stream fields (batt_in/out, grid_in/out, solar) - this pins
    that neither the coordinator constructor nor the platform setups assume them.
    (Coverage pin: green from day one; guards future platform code against reading
    entry.data streaming keys unconditionally.)
    """
    from homeassistant.config_entries import ConfigEntry

    from custom_components.wolta import button as button_mod
    from custom_components.wolta import sensor as sensor_mod
    from custom_components.wolta.const import CONF_VIEW_ONLY
    from custom_components.wolta.coordinator import WoltaCoordinator

    results = {
        "status": "done",
        "currency": "SEK",
        "period": {"start": "2025-01-01", "end": "2025-05-31", "n_days": 150},
        "job": {"status": "done", "step": None},
        "betyg": {"holistic": {"score_on": 0.67}},
        "decision": {"irr": 0.1},
        "history": {"yearly": []},
    }

    entry = MagicMock(spec=ConfigEntry)
    entry.entry_id = "view_only_smoke"
    entry.domain = DOMAIN
    entry.data = {CONF_TOKEN: TOKEN, CONF_ZONE: ZONE, CONF_VIEW_ONLY: True}
    entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    entry.unique_id = "uid-view-smoke"

    coordinator = WoltaCoordinator(hass, entry)
    client = MagicMock()
    client.results = AsyncMock(return_value=results)
    client.get_profile = AsyncMock(side_effect=Exception("sync skipped in test"))
    coordinator.client = client
    coordinator._state = {}
    coordinator._store = MagicMock()
    coordinator._store.async_save = AsyncMock()

    data = await coordinator._async_update_data()
    coordinator.async_set_updated_data(data)
    client.put_data.assert_not_called()

    entry.runtime_data = coordinator

    async def _run_platform(mod):
        entities: list = []
        await mod.async_setup_entry(hass, entry, lambda new: entities.extend(new))
        return entities

    sensors = await _run_platform(sensor_mod)
    buttons = await _run_platform(button_mod)
    assert len(sensors) == len(sensor_mod.SENSOR_DESCRIPTIONS) + len(
        sensor_mod.MONTHLY_COST_DESCRIPTIONS
    ) + 1  # + the monthly saving sensor
    assert len(buttons) >= 1

    # Varje entitets värde/attribut ska gå att läsa utan att kasta.
    for ent in sensors:
        _ = ent.native_value
        _ = ent.extra_state_attributes
        _ = ent.available


# ---------------------------------------------------------------------------
# Migrering bort från entry_id som identitet (Wolta säkerhetsgranskning 2026-10-16, D7)
# ---------------------------------------------------------------------------


async def _setup_with(hass, aioclient_mock, data, entry_id="01J9ZK3Q8V4X6Y2B7C5D0E1F2G"):
    """Kör async_setup_entry med en entry som bär `data` och returnerar (adopt-anrop,
    entry-uppdateringar)."""
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/link", json={"link_token": "wpl_x"})
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/adopt",
                        json={"adopted": False, "plant_id_set": True})
    mock_entry = MagicMock()
    mock_entry.data = dict(data)
    mock_entry.entry_id = entry_id
    mock_entry.domain = DOMAIN
    mock_entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    mock_entry.async_create_background_task = _close_task  # the price refresh, see __init__
    with (
        patch("custom_components.wolta.WoltaCoordinator", return_value=_make_mock_coordinator()),
        patch("homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
              new_callable=AsyncMock),
        patch("homeassistant.config_entries.ConfigEntries.async_update_entry") as upd,
    ):
        from custom_components.wolta import async_setup_entry
        assert await async_setup_entry(hass, mock_entry) is True
    adopts = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/profile/adopt")]
    return adopts, upd


@pytest.mark.asyncio
@pytest.mark.parametrize("plant_id", [None, "01J9ZK3Q8V4X6Y2B7C5D0E1F2G"])
async def test_setup_replaces_legacy_plant_id(hass, aioclient_mock, plant_id):
    """Före v0.16.0 fanns inget eget id, och reauth föll tillbaka på HA:s entry_id - som HA
    visar i adressfältet (#config_entry=<id>). Medan tokenen fortfarande gäller byter
    setup till en färsk 128-bitars hemlighet och stämplar om raden via adopt."""
    data = {k: v for k, v in ENTRY_DATA.items() if k != CONF_PLANT_ID}
    if plant_id:
        data[CONF_PLANT_ID] = plant_id
    adopts, upd = await _setup_with(hass, aioclient_mock, data)

    assert len(adopts) == 1
    sent = adopts[0][2]["client_plant_id"]
    assert len(sent) == 32 and int(sent, 16) >= 0
    written = [c.kwargs["data"] for c in upd.call_args_list if CONF_PLANT_ID in c.kwargs["data"]]
    assert written and written[-1][CONF_PLANT_ID] == sent


@pytest.mark.asyncio
async def test_setup_keeps_a_random_plant_id(hass, aioclient_mock):
    adopts, _ = await _setup_with(hass, aioclient_mock, {**ENTRY_DATA, CONF_PLANT_ID: "f" * 32})
    assert adopts == []


@pytest.mark.asyncio
async def test_setup_never_migrates_a_view_only_entry(hass, aioclient_mock):
    """Visningslägets anläggning ägs av sin bindning (Sonnen/Reduxi). HA ska aldrig stämpla
    sin identitet på den - backend 409:ar dessutom adopt för bundna rader."""
    from custom_components.wolta.const import CONF_VIEW_ONLY
    adopts, _ = await _setup_with(hass, aioclient_mock, {**ENTRY_DATA, CONF_VIEW_ONLY: True})
    assert adopts == []


@pytest.mark.asyncio
async def test_setup_survives_failed_identity_migration(hass, aioclient_mock):
    """Migreringen är best-effort: ett fel får aldrig fälla setup, och id:t lämnas orört
    så nästa start försöker igen."""
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/link", json={"link_token": "wpl_x"})
    aioclient_mock.post(f"{WOLTA_API_BASE}/api/v1/profile/adopt", status=503)
    mock_entry = MagicMock()
    mock_entry.data = {k: v for k, v in ENTRY_DATA.items() if k != CONF_PLANT_ID}
    mock_entry.entry_id = "01J9ZK3Q8V4X6Y2B7C5D0E1F2G"
    mock_entry.domain = DOMAIN
    mock_entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    mock_entry.async_create_background_task = _close_task  # the price refresh, see __init__
    with (
        patch("custom_components.wolta.WoltaCoordinator", return_value=_make_mock_coordinator()),
        patch("homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
              new_callable=AsyncMock),
        patch("homeassistant.config_entries.ConfigEntries.async_update_entry") as upd,
    ):
        from custom_components.wolta import async_setup_entry
        assert await async_setup_entry(hass, mock_entry) is True
    assert not any(CONF_PLANT_ID in c.kwargs["data"] for c in upd.call_args_list)


def test_not_both_reload_mechanisms():
    """Omladdningen sker i koordinatorn (§4.7): varken OptionsFlowWithReload eller update listener."""
    import inspect

    from homeassistant.config_entries import OptionsFlowWithReload

    import custom_components.wolta as pkg
    from custom_components.wolta import config_flow

    assert not issubclass(config_flow.WoltaOptionsFlow, OptionsFlowWithReload)
    assert "add_update_listener" not in inspect.getsource(pkg)
