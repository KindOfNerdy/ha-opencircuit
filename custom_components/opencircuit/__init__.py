"""OpenCircuit: receive RingConn ring data exported by the OpenCircuit iOS app."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import logging

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_WEBHOOK_ID, PERCENTAGE, Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_entry_flow, device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store

from .const import DOMAIN, SIGNAL_UPDATE, STORAGE_VERSION
from .parser import Export, ExportError, SleepNight, parse_export
from .state import RingState

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.EVENT, Platform.SENSOR]

# Series imported as external statistics: key -> (name, unit, unit_class)
STATISTICS: dict[str, tuple[str, str, str | None]] = {
    "heart_rate": ("Heart rate", "bpm", None),
    "hrv": ("Heart rate variability", "ms", None),
    "spo2": ("Blood oxygen", PERCENTAGE, None),
    "respiratory_rate": ("Respiratory rate", "breaths/min", None),
    "skin_temperature": ("Skin temperature", UnitOfTemperature.CELSIUS, "temperature"),
}


@dataclass
class RuntimeData:
    """Per entry: the merged state, its store and the event entity's callback."""

    state: RingState
    store: Store
    announce: Callable[[SleepNight], None] | None = None  # set by the event platform


type OpenCircuitConfigEntry = ConfigEntry[RuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: OpenCircuitConfigEntry) -> bool:
    """Set up OpenCircuit from a config entry."""
    store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    entry.runtime_data = RuntimeData(state=RingState.from_dict(await store.async_load()), store=store)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_webhook(
        hass: HomeAssistant, webhook_id: str, request: web.Request
    ) -> web.Response:
        body = await request.read()
        if not body.strip():
            # The Shortcuts action returns nothing when there is no new night
            return web.json_response({"ok": True, "new_night": False, "note": "empty body"})
        try:
            export = parse_export(json.loads(body))
        except (ValueError, UnicodeDecodeError) as err:
            _LOGGER.warning("OpenCircuit webhook: rejected payload: %s", err)
            return web.json_response({"ok": False, "error": str(err)}, status=400)
        night = _apply_export(hass, entry, export)
        await entry.runtime_data.store.async_save(entry.runtime_data.state.to_dict())
        return web.json_response({"ok": True, "new_night": night is not None})

    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        entry.data[CONF_WEBHOOK_ID],
        handle_webhook,
        local_only=False,
        allowed_methods=["POST"],
    )
    return True


@callback
def _apply_export(hass: HomeAssistant, entry: OpenCircuitConfigEntry, export: Export) -> SleepNight | None:
    """Merge an export into the state, import statistics, update entities, announce a new night."""
    data = entry.runtime_data
    result = data.state.merge(export)
    night = result.announce

    for key, hours in result.hourly.items():
        name, unit, unit_class = STATISTICS[key]
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=f"{entry.title} {name}",
            source=DOMAIN,
            statistic_id=f"{DOMAIN}:{key}",
            unit_class=unit_class,
            unit_of_measurement=unit,
        )
        async_add_external_statistics(
            hass,
            metadata,
            [StatisticData(start=h.start, mean=h.mean, min=h.min, max=h.max) for h in hours],
        )

    state = data.state
    registry = dr.async_get(hass)
    if device := registry.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id):
        registry.async_update_device(
            device.id,
            model=state.model,
            sw_version=state.ring_firmware or None,
        )

    async_dispatcher_send(hass, SIGNAL_UPDATE.format(entry.entry_id))
    if night is not None and data.announce is not None:
        data.announce(night)
    _LOGGER.debug(
        "OpenCircuit export %s: %d series, %d nights, new night: %s",
        export.exported_at, len(result.hourly), len(export.nights), night is not None,
    )
    return night


async def async_unload_entry(hass: HomeAssistant, entry: OpenCircuitConfigEntry) -> bool:
    """Unload a config entry."""
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: OpenCircuitConfigEntry) -> None:
    """Remove the stored state (and a cloudhook, if one was created)."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
    await config_entry_flow.webhook_async_remove_entry(hass, entry)
