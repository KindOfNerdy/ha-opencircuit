"""Shared base entity: one device per config entry."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN

if TYPE_CHECKING:
    from . import OpenCircuitConfigEntry


class OpenCircuitEntity(Entity):
    """Base for all OpenCircuit entities."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: OpenCircuitConfigEntry, key: str) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        state = entry.runtime_data.state
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="RingConn",
            model=state.model,
            sw_version=state.ring_firmware or None,
        )
