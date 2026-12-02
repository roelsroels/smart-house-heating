"""Serve the bundled dashboard module without editing dashboards or resources."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION

DATA_FRONTEND = f"{DOMAIN}_frontend_registration"
FRONTEND_PATH = f"/{DOMAIN}/smart-house-heating-card.js"
FRONTEND_URL = f"{FRONTEND_PATH}?v={VERSION}"
FRONTEND_FILE = Path(__file__).parent / "frontend" / "smart-house-heating-card.js"


@dataclass(slots=True)
class _Registration:
    static_registered: bool = False
    module_registered: bool = False
    task: asyncio.Task[None] | None = None


async def _async_register(hass: HomeAssistant, state: _Registration) -> None:
    if not state.static_registered:
        # Serve only the public module, never the integration or configuration
        # directory. The version query changes when the shipped module changes.
        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_PATH, str(FRONTEND_FILE), cache_headers=True)]
        )
        state.static_registered = True
    if not state.module_registered:
        frontend.add_extra_js_url(hass, FRONTEND_URL)
        state.module_registered = True


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register once per HA process, sharing work across configured zones.

    A cancelled setup waiter must not cancel registration for other entries.
    A failed attempt can retry without registering an already successful static
    route twice. Registrations intentionally survive entry reload/unload, so a
    dashboard that already uses the card remains usable until HA restarts.
    No Lovelace resource collection or dashboard configuration is modified.
    """
    state = hass.data.setdefault(DATA_FRONTEND, _Registration())
    if state.module_registered:
        return
    if state.task is None or state.task.done():
        state.task = hass.async_create_task(
            _async_register(hass, state), f"{DOMAIN} dashboard module registration"
        )
    await asyncio.shield(state.task)
