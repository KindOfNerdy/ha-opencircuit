"""What the integration remembers between exports (and restarts)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date, datetime, timedelta, timezone
from typing import Any

from .const import ANNOUNCE_MAX_AGE, RECENT_SAMPLES, SEEN_SESSIONS_MAX
from .parser import Export, HourStat, SleepNight, hourly


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _night_to_dict(night: SleepNight) -> dict[str, Any]:
    return {key: _iso(value) for key, value in asdict(night).items()}


def _night_from_dict(raw: dict[str, Any]) -> SleepNight:
    values: dict[str, Any] = {}
    for item in fields(SleepNight):
        value = raw.get(item.name)
        if item.name == "night":
            value = date.fromisoformat(value)
        elif isinstance(value, str) and item.name != "session_id":
            value = datetime.fromisoformat(value)
        values[item.name] = value
    return SleepNight(**values)


def _is_fresh(night: SleepNight, exported_at: datetime) -> bool:
    """Only a night that just ended is worth a "woke up" (not one from days ago)."""
    if night.wake_time is not None:
        return exported_at - night.wake_time <= ANNOUNCE_MAX_AGE
    return night.night >= exported_at.date() - timedelta(days=1)


@dataclass
class MergeResult:
    """What changed with one export."""

    announce: SleepNight | None
    hourly: dict[str, list[HourStat]]


@dataclass
class RingState:
    """Newest known values, merged over all exports received so far."""

    last_export: datetime | None = None
    app_version: str = ""
    ring_model: str = ""
    ring_generation: str = ""
    ring_firmware: str = ""
    latest: dict[str, tuple[datetime, float]] = field(default_factory=dict)
    steps_day: date | None = None
    steps: int | None = None
    last_night: SleepNight | None = None
    # session id -> night (ISO date); trimmed by night, oldest first
    seen_sessions: dict[str, str] = field(default_factory=dict)
    # Samples of the last hours per series, so an hour split over two exports keeps all of them
    recent: dict[str, dict[datetime, float]] = field(default_factory=dict)

    @property
    def model(self) -> str | None:
        """Ring model and generation for the device registry, e.g. "RingConn Gen 3"."""
        return " ".join(p for p in (self.ring_model, self.ring_generation) if p) or None

    def merge(self, export: Export) -> MergeResult:
        """Take what is newer from export; return the night to announce and the hours to (re)import."""
        if self.last_export is None or export.exported_at >= self.last_export:
            self.last_export = export.exported_at
            self.app_version = export.app_version or self.app_version
            self.ring_model = export.ring_model or self.ring_model
            self.ring_generation = export.ring_generation or self.ring_generation
            self.ring_firmware = export.ring_firmware or self.ring_firmware

        for key, (when, value) in export.latest.items():
            current = self.latest.get(key)
            if current is None or when >= current[0]:
                self.latest[key] = (when, value)

        if export.steps_day is not None and (
            self.steps_day is None
            or export.steps_day > self.steps_day
            or (export.steps_day == self.steps_day and (export.steps or 0) >= (self.steps or 0))
        ):
            self.steps_day, self.steps = export.steps_day, export.steps

        return MergeResult(announce=self._merge_nights(export), hourly=self._merge_series(export))

    def _merge_nights(self, export: Export) -> SleepNight | None:
        new_ids = {n.session_id for n in export.nights if n.session_id not in self.seen_sessions}
        for night in export.nights:
            self.seen_sessions[night.session_id] = night.night.isoformat()
        if len(self.seen_sessions) > SEEN_SESSIONS_MAX:
            keep = sorted(self.seen_sessions.items(), key=lambda item: item[1])[-SEEN_SESSIONS_MAX:]
            self.seen_sessions = dict(keep)

        newest = export.last_night
        if newest is None or (self.last_night is not None and newest.sort_key < self.last_night.sort_key):
            return None
        announce = newest.session_id in new_ids and _is_fresh(newest, export.exported_at)
        self.last_night = newest
        return newest if announce else None

    def _merge_series(self, export: Export) -> dict[str, list[HourStat]]:
        result: dict[str, list[HourStat]] = {}
        for key, values in export.series.items():
            recent = self.recent.setdefault(key, {})
            recent.update(values)
            cutoff = max(recent) - RECENT_SAMPLES
            self.recent[key] = recent = {when: v for when, v in recent.items() if when >= cutoff}
            touched = {
                when.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
                for when, _ in values
            }
            # Hours still in the window are rebuilt from everything seen; older ones from this file
            combined = dict(values)
            combined.update(recent)
            result[key] = [
                stat
                for stat in hourly(sorted(combined.items()))
                if stat.start in touched
            ]
        return result

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form for the Store."""
        return {
            "last_export": _iso(self.last_export),
            "app_version": self.app_version,
            "ring_model": self.ring_model,
            "ring_generation": self.ring_generation,
            "ring_firmware": self.ring_firmware,
            "latest": {key: [_iso(when), value] for key, (when, value) in self.latest.items()},
            "steps_day": _iso(self.steps_day),
            "steps": self.steps,
            "last_night": _night_to_dict(self.last_night) if self.last_night else None,
            "seen_sessions": self.seen_sessions,
            "recent": {
                key: {_iso(when): value for when, value in values.items()}
                for key, values in self.recent.items()
            },
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> RingState:
        """Inverse of to_dict; tolerant of missing keys."""
        if not raw:
            return cls()
        seen = raw.get("seen_sessions") or {}
        return cls(
            last_export=datetime.fromisoformat(raw["last_export"]) if raw.get("last_export") else None,
            app_version=raw.get("app_version", ""),
            ring_model=raw.get("ring_model", ""),
            ring_generation=raw.get("ring_generation", ""),
            ring_firmware=raw.get("ring_firmware", ""),
            latest={
                key: (datetime.fromisoformat(when), value)
                for key, (when, value) in (raw.get("latest") or {}).items()
            },
            steps_day=date.fromisoformat(raw["steps_day"]) if raw.get("steps_day") else None,
            steps=raw.get("steps"),
            last_night=_night_from_dict(raw["last_night"]) if raw.get("last_night") else None,
            seen_sessions=dict(seen) if isinstance(seen, dict) else {},
            recent={
                key: {datetime.fromisoformat(when): value for when, value in values.items()}
                for key, values in (raw.get("recent") or {}).items()
            },
        )
