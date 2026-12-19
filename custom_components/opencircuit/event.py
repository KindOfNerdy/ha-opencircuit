"""Event entity: fires "woke_up" when an export brings a new night."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OpenCircuitConfigEntry
from .const import EVENT_WOKE_UP
from .entity import OpenCircuitEntity
from .parser import SleepNight


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenCircuitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sleep event entity."""
    entity = SleepEvent(entry)
    entry.runtime_data.announce = entity.announce
    async_add_entities([entity])


class SleepEvent(OpenCircuitEntity, EventEntity):
    """Fires once per new night, when the phone delivers it (usually after waking up)."""

    _attr_event_types = [EVENT_WOKE_UP]

    def __init__(self, entry: OpenCircuitConfigEntry) -> None:
        super().__init__(entry, "sleep")

    @callback
    def announce(self, night: SleepNight) -> None:
        """Fire woke_up for this night."""
        if self.hass is None:  # entity disabled or not added yet
            return
        self._trigger_event(
            EVENT_WOKE_UP,
            {
                "night": night.night.isoformat(),
                "sleep_onset": night.sleep_onset.isoformat() if night.sleep_onset else None,
                "wake_time": night.wake_time.isoformat() if night.wake_time else None,
                "asleep_min": night.asleep_min,
                "sleep_score": night.sleep_score,
            },
        )
        self.async_write_ha_state()
