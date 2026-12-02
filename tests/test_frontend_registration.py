"""Verify public-module registration with HA's actual URL manager."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.core import HomeAssistant

from custom_components.smart_house_heating.const import VERSION
from custom_components.smart_house_heating.frontend_registration import (
    DATA_FRONTEND,
    FRONTEND_FILE,
    FRONTEND_PATH,
    FRONTEND_URL,
    async_register_frontend,
)


@pytest.fixture
async def registration_hass(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    hass.http = SimpleNamespace(async_register_static_paths=AsyncMock())
    changes = Mock()
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(changes, ["/existing-dashboard-module.js"])
    with patch("homeassistant.core.ServiceRegistry.async_call", new_callable=AsyncMock) as calls:
        try:
            yield hass, changes, calls
        finally:
            await hass.async_block_till_done()
            await hass.async_stop(force=True)


async def test_registers_exact_public_file_and_version_without_heating_or_dashboard_writes(
    registration_hass,
):
    hass, changes, calls = registration_hass
    existing_states = hass.states.async_all()
    await async_register_frontend(hass)

    configs = hass.http.async_register_static_paths.await_args.args[0]
    assert len(configs) == 1
    config = configs[0]
    assert config.url_path == FRONTEND_PATH
    assert config.path == str(FRONTEND_FILE)
    assert FRONTEND_FILE.name == "smart-house-heating-card.js"
    assert FRONTEND_FILE.parent.name == "frontend"
    assert config.cache_headers is True
    assert FRONTEND_URL == f"{FRONTEND_PATH}?v={VERSION}"
    assert hass.data[DATA_EXTRA_MODULE_URL].urls == {
        "/existing-dashboard-module.js",
        FRONTEND_URL,
    }
    changes.assert_called_once_with("added", FRONTEND_URL)
    calls.assert_not_awaited()
    assert hass.states.async_all() == existing_states
    assert "lovelace" not in hass.data


async def test_multiple_zones_and_reloads_register_only_once(registration_hass):
    hass, changes, _ = registration_hass
    await asyncio.gather(*(async_register_frontend(hass) for _ in range(8)))
    await async_register_frontend(hass)
    hass.http.async_register_static_paths.assert_awaited_once()
    changes.assert_called_once_with("added", FRONTEND_URL)


async def test_static_failure_can_retry(registration_hass):
    hass, changes, _ = registration_hass
    hass.http.async_register_static_paths.side_effect = [OSError("unavailable"), None]
    with pytest.raises(OSError, match="unavailable"):
        await async_register_frontend(hass)
    changes.assert_not_called()
    assert not hass.data[DATA_FRONTEND].static_registered

    await async_register_frontend(hass)
    assert hass.http.async_register_static_paths.await_count == 2
    changes.assert_called_once_with("added", FRONTEND_URL)


async def test_module_failure_retries_without_duplicating_static_route(registration_hass):
    hass, changes, _ = registration_hass
    from homeassistant.components import frontend

    real_add = frontend.add_extra_js_url
    with patch.object(frontend, "add_extra_js_url", side_effect=RuntimeError("not ready")):
        with pytest.raises(RuntimeError, match="not ready"):
            await async_register_frontend(hass)
    assert hass.data[DATA_FRONTEND].static_registered
    assert not hass.data[DATA_FRONTEND].module_registered
    changes.assert_not_called()

    with patch.object(frontend, "add_extra_js_url", wraps=real_add) as add:
        await async_register_frontend(hass)
        add.assert_called_once_with(hass, FRONTEND_URL)
    hass.http.async_register_static_paths.assert_awaited_once()
    changes.assert_called_once_with("added", FRONTEND_URL)


async def test_cancelled_waiter_does_not_cancel_other_zone_registration(registration_hass):
    hass, changes, _ = registration_hass
    entered, finish = asyncio.Event(), asyncio.Event()

    async def delayed_static(_configs):
        entered.set()
        await finish.wait()

    hass.http.async_register_static_paths.side_effect = delayed_static
    first = asyncio.create_task(async_register_frontend(hass))
    await entered.wait()
    shared = hass.data[DATA_FRONTEND].task
    second = asyncio.create_task(async_register_frontend(hass))
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert not shared.cancelled()
    assert not shared.done()
    finish.set()
    await second
    assert shared.done()
    hass.http.async_register_static_paths.assert_awaited_once()
    changes.assert_called_once_with("added", FRONTEND_URL)


async def test_cancelled_only_waiter_finishes_and_later_entry_reuses_it(registration_hass):
    hass, changes, _ = registration_hass
    entered, finish = asyncio.Event(), asyncio.Event()

    async def delayed_static(_configs):
        entered.set()
        await finish.wait()

    hass.http.async_register_static_paths.side_effect = delayed_static
    waiter = asyncio.create_task(async_register_frontend(hass))
    await entered.wait()
    shared = hass.data[DATA_FRONTEND].task
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    finish.set()
    await shared
    await async_register_frontend(hass)
    hass.http.async_register_static_paths.assert_awaited_once()
    changes.assert_called_once_with("added", FRONTEND_URL)
