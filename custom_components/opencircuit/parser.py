"""Parse an OpenCircuit "Export Wearable Data" JSON file.

Pure Python on purpose (no Home Assistant imports), so it can be tested on its own.
Tested against export schemaVersion 3 (OpenCircuit 1.0.7).

Time handling, as the export documents it in meta.timestampPolicy:
- samples, sleep, daily, stepSamples, daytimeTemperatures: ISO-8601 in UTC ending in "Z"
- meta, sleepSessions: ISO-8601 with the phone's UTC offset
- night / day: plain local dates (yyyy-MM-dd)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import math
from statistics import fmean
from typing import Any

# Export sample kind -> our key, factor applied to the value
SAMPLE_KINDS: dict[str, tuple[str, float]] = {
    "heartRate": ("heart_rate", 1.0),
    "hrvSDNN": ("hrv", 1.0),
    "spo2": ("spo2", 100.0),  # export: fraction 0..1, we use percent
    "respiratoryRate": ("respiratory_rate", 1.0),
    "temperature": ("skin_temperature", 1.0),
}
SERIES_KEYS: tuple[str, ...] = tuple(key for key, _ in SAMPLE_KINDS.values())


class ExportError(ValueError):
    """The payload is not an OpenCircuit export we understand."""


@dataclass(frozen=True)
class HourStat:
    """Mean, min and max of one series within one UTC hour."""

    start: datetime
    mean: float
    min: float
    max: float


@dataclass(frozen=True)
class SleepNight:
    """One night as OpenCircuit staged it."""

    session_id: str
    night: date
    sleep_onset: datetime | None
    wake_time: datetime | None
    in_bed_start: datetime | None
    in_bed_end: datetime | None
    asleep_min: int | None
    deep_min: int | None
    light_min: int | None
    rem_min: int | None
    awake_min: int | None
    efficiency: float | None  # percent
    sleep_score: int | None
    stress_score: int | None
    hr_deep: int | None
    hr_light: int | None
    hr_rem: int | None
    hr_awake: int | None

    @property
    def sort_key(self) -> tuple[date, datetime]:
        """Newest night last: by night, then by wake time."""
        return (self.night, self.wake_time or datetime.min.replace(tzinfo=timezone.utc))


@dataclass
class Export:
    """Everything Home Assistant uses from one export file."""

    exported_at: datetime
    schema_version: int
    app_version: str
    ring_model: str
    ring_generation: str
    ring_firmware: str
    latest: dict[str, tuple[datetime, float]] = field(default_factory=dict)
    series: dict[str, list[tuple[datetime, float]]] = field(default_factory=dict)
    steps_day: date | None = None
    steps: int | None = None
    nights: list[SleepNight] = field(default_factory=list)

    @property
    def last_night(self) -> SleepNight | None:
        """The newest night in this file."""
        return max(self.nights, key=lambda n: n.sort_key, default=None)


def _dt(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp; naive values are treated as UTC."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _num(value: Any) -> float | None:
    """Finite number, or None (json.loads accepts NaN and Infinity)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _int(value: Any) -> int | None:
    """Whole number, or None. 0 means "not measured" in the export's score/HR fields."""
    number = _num(value)
    return None if number is None else int(round(number))


def _positive(value: int | None) -> int | None:
    return value if value is not None and value > 0 else None


def _night(raw: dict[str, Any], summary: dict[str, Any], session_id: str) -> SleepNight | None:
    night = _date(raw.get("night") or summary.get("night"))
    if night is None:
        return None
    efficiency = _num(summary.get("efficiency"))
    return SleepNight(
        session_id=session_id,
        night=night,
        sleep_onset=_dt(raw.get("sleepOnset")),
        wake_time=_dt(raw.get("sleepWake")),
        in_bed_start=_dt(raw.get("inBedStart") or summary.get("inBedStart")),
        in_bed_end=_dt(raw.get("inBedEnd") or summary.get("inBedEnd")),
        asleep_min=_int(summary.get("asleepMin")),
        deep_min=_int(summary.get("deepMin")),
        light_min=_int(summary.get("lightMin")),
        rem_min=_int(summary.get("remMin")),
        awake_min=_int(summary.get("awakeMin")),
        efficiency=round(efficiency * 100, 1) if efficiency is not None else None,
        sleep_score=_positive(_int(summary.get("sleepScore"))),
        stress_score=_positive(_int(summary.get("stressScore"))),
        hr_deep=_positive(_int(summary.get("hrDeep"))),
        hr_light=_positive(_int(summary.get("hrLight"))),
        hr_rem=_positive(_int(summary.get("hrRem"))),
        hr_awake=_positive(_int(summary.get("hrAwake"))),
    )


def _nights(data: dict[str, Any]) -> list[SleepNight]:
    nights: list[SleepNight] = []
    for raw in data.get("sleepSessions") or []:
        if not isinstance(raw, dict):
            continue
        summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else raw
        session_id = str(raw.get("sessionID") or f"night-{raw.get('night')}")
        if night := _night(raw, summary, session_id):
            nights.append(night)
    if nights:
        return nights
    # Older files (schema 2) only have the summary rows: no onset/wake, id = night date
    for raw in data.get("sleep") or []:
        if isinstance(raw, dict) and (night := _night(raw, raw, f"night-{raw.get('night')}")):
            nights.append(night)
    return nights


def _series(data: dict[str, Any]) -> dict[str, list[tuple[datetime, float]]]:
    series: dict[str, list[tuple[datetime, float]]] = {key: [] for key in SERIES_KEYS}
    for raw in data.get("samples") or []:
        if not isinstance(raw, dict) or raw.get("kind") not in SAMPLE_KINDS:
            continue
        key, factor = SAMPLE_KINDS[raw["kind"]]
        when = _dt(raw.get("start"))
        value = _num(raw.get("value"))
        if when is not None and value is not None:
            series[key].append((when, value * factor))
    # Daytime skin temperature lives in its own section
    for raw in data.get("daytimeTemperatures") or []:
        if not isinstance(raw, dict):
            continue
        when = _dt(raw.get("time"))
        value = _num(raw.get("celsius"))
        if when is not None and value is not None:
            series["skin_temperature"].append((when, value))
    for values in series.values():
        values.sort(key=lambda item: item[0])
    return series


def hourly(values: list[tuple[datetime, float]]) -> list[HourStat]:
    """Group samples into UTC hours."""
    buckets: dict[datetime, list[float]] = {}
    for when, value in values:
        start = when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        buckets.setdefault(start, []).append(value)
    return [
        HourStat(start=start, mean=round(fmean(vals), 2), min=min(vals), max=max(vals))
        for start, vals in sorted(buckets.items())
    ]


def parse_export(data: Any) -> Export:
    """Turn the decoded JSON of an export into an Export. Raises ExportError."""
    if not isinstance(data, dict):
        raise ExportError("payload is not a JSON object")
    meta = data.get("meta")
    if not isinstance(meta, dict) or "samples" not in data:
        raise ExportError("payload has no meta/samples: not an OpenCircuit export")
    schema = _int(meta.get("schemaVersion") or data.get("schemaVersion")) or 0
    if schema < 2:
        raise ExportError(f"unsupported export schemaVersion {schema}")
    exported_at = _dt(meta.get("exportedAt") or data.get("exportedAt"))
    if exported_at is None:
        raise ExportError("export has no exportedAt")

    result = Export(
        exported_at=exported_at,
        schema_version=schema,
        app_version=str(meta.get("appVersion") or ""),
        ring_model=str(meta.get("ringModel") or ""),
        ring_generation=str(meta.get("ringGeneration") or ""),
        ring_firmware=str(meta.get("ringFirmware") or ""),
    )
    for key, values in _series(data).items():
        if values:
            result.latest[key] = values[-1]
            result.series[key] = values

    days = [
        (day, steps)
        for raw in data.get("daily") or []
        if isinstance(raw, dict)
        and (day := _date(raw.get("day"))) is not None
        and (steps := _int(raw.get("steps"))) is not None
    ]
    if days:
        result.steps_day, result.steps = max(days)

    result.nights = _nights(data)
    return result

