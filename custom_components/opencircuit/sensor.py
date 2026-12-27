"""Sensors: newest measurements, last night's sleep, steps."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OpenCircuitConfigEntry
from .const import SIGNAL_UPDATE
from .entity import OpenCircuitEntity
from .state import RingState


@dataclass(frozen=True, kw_only=True)
class OpenCircuitSensorDescription(SensorEntityDescription):
    """Sensor description with a value and attributes from the merged state."""

    value_fn: Callable[[RingState], Any]
    attrs_fn: Callable[[RingState], dict[str, Any]] | None = None


def _latest(key: str) -> Callable[[RingState], Any]:
    return lambda s: s.latest[key][1] if key in s.latest else None


def _measured_at(key: str) -> Callable[[RingState], dict[str, Any]]:
    return lambda s: {"measured_at": s.latest[key][0].isoformat()} if key in s.latest else {}


def _night(attr: str) -> Callable[[RingState], Any]:
    return lambda s: getattr(s.last_night, attr) if s.last_night else None


def _night_attrs(s: RingState) -> dict[str, Any]:
    n = s.last_night
    if n is None:
        return {}
    return {
        "night": n.night.isoformat(),
        "hr_deep": n.hr_deep,
        "hr_light": n.hr_light,
        "hr_rem": n.hr_rem,
        "hr_awake": n.hr_awake,
    }


def _minutes(key: str) -> OpenCircuitSensorDescription:
    return OpenCircuitSensorDescription(
        key=key,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_night(key),
    )


# No state_class on purpose: values arrive in batches after the fact, so the history
# lives in external statistics (opencircuit:<key>) with the right timestamps instead.
SENSORS: tuple[OpenCircuitSensorDescription, ...] = (
    OpenCircuitSensorDescription(
        key="heart_rate",
        native_unit_of_measurement="bpm",
        value_fn=_latest("heart_rate"),
        attrs_fn=_measured_at("heart_rate"),
    ),
    OpenCircuitSensorDescription(
        key="hrv",
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
        suggested_display_precision=0,
        value_fn=_latest("hrv"),
        attrs_fn=_measured_at("hrv"),
    ),
    OpenCircuitSensorDescription(
        key="spo2",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=_latest("spo2"),
        attrs_fn=_measured_at("spo2"),
    ),
    OpenCircuitSensorDescription(
        key="respiratory_rate",
        native_unit_of_measurement="breaths/min",
        suggested_display_precision=1,
        value_fn=_latest("respiratory_rate"),
        attrs_fn=_measured_at("respiratory_rate"),
    ),
    OpenCircuitSensorDescription(
        key="skin_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=_latest("skin_temperature"),
        attrs_fn=_measured_at("skin_temperature"),
    ),
    OpenCircuitSensorDescription(
        key="steps",
        native_unit_of_measurement="steps",
        value_fn=lambda s: s.steps,
        attrs_fn=lambda s: {"day": s.steps_day.isoformat()} if s.steps_day else {},
    ),
    OpenCircuitSensorDescription(
        key="sleep_duration",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value_fn=_night("asleep_min"),
        attrs_fn=_night_attrs,
    ),
    _minutes("deep_min"),
    _minutes("light_min"),
    _minutes("rem_min"),
    _minutes("awake_min"),
    OpenCircuitSensorDescription(
        key="sleep_efficiency",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=_night("efficiency"),
    ),
    OpenCircuitSensorDescription(key="sleep_score", value_fn=_night("sleep_score")),
    OpenCircuitSensorDescription(key="stress_score", value_fn=_night("stress_score")),
    OpenCircuitSensorDescription(
        key="sleep_onset",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_night("sleep_onset"),
    ),
    OpenCircuitSensorDescription(
        key="wake_time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_night("wake_time"),
    ),
    OpenCircuitSensorDescription(
        key="last_export",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.last_export,
        attrs_fn=lambda s: {"app_version": s.app_version} if s.app_version else {},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OpenCircuitConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(OpenCircuitSensor(entry, description) for description in SENSORS)


class OpenCircuitSensor(OpenCircuitEntity, SensorEntity):
    """A value from the merged ring state."""

    entity_description: OpenCircuitSensorDescription

    def __init__(self, entry: OpenCircuitConfigEntry, description: OpenCircuitSensorDescription) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description

    async def async_added_to_hass(self) -> None:
        """Follow updates from the webhook."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_UPDATE.format(self._entry.entry_id), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> Any:
        """Current value."""
        return self.entity_description.value_fn(self._entry.runtime_data.state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes, if any."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self._entry.runtime_data.state) or None
