"""Parser and state tests (no running Home Assistant needed)."""

from copy import deepcopy
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path

import pytest

from custom_components.opencircuit.parser import ExportError, hourly, parse_export
from custom_components.opencircuit.state import RingState

UTC = timezone.utc


def test_latest_values_and_units(export_data):
    export = parse_export(export_data)
    assert export.schema_version == 3
    assert export.ring_generation == "Gen 3"
    assert export.latest["heart_rate"] == (datetime(2026, 1, 2, 5, 20, tzinfo=UTC), 58.0)
    # spo2 arrives as a fraction, we report percent
    assert export.latest["spo2"][1] == pytest.approx(95.0)
    assert export.latest["respiratory_rate"][1] == 14.5
    # samples "temperature" and daytimeTemperatures form one series, newest wins
    assert export.latest["skin_temperature"] == (datetime(2026, 1, 2, 5, 30, tzinfo=UTC), 35.0)
    assert export.series["skin_temperature"][0][0] == datetime(2026, 1, 1, 18, tzinfo=UTC)


def test_hourly_buckets(export_data):
    hours = hourly(parse_export(export_data).series["heart_rate"])
    assert [h.start.hour for h in hours] == [22, 23, 5]
    first = hours[0]
    assert (first.mean, first.min, first.max) == (58.0, 56.0, 60.0)
    assert all(h.start.minute == 0 and h.start.tzinfo is not None for h in hours)


def test_steps_take_newest_day(export_data):
    export = parse_export(export_data)
    assert (export.steps_day, export.steps) == (date(2026, 1, 2), 300)


def test_last_night(export_data):
    night = parse_export(export_data).last_night
    assert night.session_id == "session-0001"
    assert night.night == date(2026, 1, 2)
    assert night.wake_time == datetime(2026, 1, 2, 5, 20, tzinfo=UTC)
    assert night.sleep_onset.utcoffset().total_seconds() == 3600
    assert night.efficiency == 90.0
    assert night.sleep_score == 85
    # 0 means "not measured" in the export
    assert night.stress_score is None
    assert night.hr_awake is None


def test_schema2_falls_back_to_sleep_rows(export_data):
    data = deepcopy(export_data)
    del data["sleepSessions"]
    data["meta"]["schemaVersion"] = 2
    night = parse_export(data).last_night
    assert night.session_id == "night-2026-01-02"
    assert night.wake_time is None
    assert night.asleep_min == 420


@pytest.mark.parametrize(
    "payload",
    [[], "x", {"samples": []}, {"meta": {"schemaVersion": 1, "exportedAt": "2026-01-02T06:00:00Z"}, "samples": []}],
)
def test_rejects_foreign_payloads(payload):
    with pytest.raises(ExportError):
        parse_export(payload)


def test_bad_values_are_skipped(export_data):
    data = deepcopy(export_data)
    data["samples"].append({"kind": "heartRate", "start": "not a date", "value": 70})
    data["samples"].append({"kind": "heartRate", "start": "2026-01-02T06:00:00Z", "value": "70"})
    data["samples"].append({"kind": "heartRate", "start": "2026-01-02T06:00:00Z", "value": True})
    data["samples"].append({"kind": "heartRate", "start": "2026-01-02T06:00:00Z", "value": float("nan")})
    data["samples"].append({"kind": "heartRate", "start": "2026-01-02T06:00:00Z", "value": float("inf")})
    assert parse_export(data).latest["heart_rate"][1] == 58.0


def test_non_finite_numbers_from_json(export_data):
    raw = json.dumps(export_data).replace('"schemaVersion": 3', '"schemaVersion": Infinity')
    with pytest.raises(ExportError):
        parse_export(json.loads(raw))


def test_session_without_id_uses_night_like_schema2(export_data):
    data = deepcopy(export_data)
    del data["sleepSessions"][0]["sessionID"]
    assert parse_export(data).last_night.session_id == "night-2026-01-02"


def test_merge_announces_a_new_night_once(export_data):
    state = RingState()
    export = parse_export(export_data)
    assert state.merge(export).announce is not None
    assert state.merge(export).announce is None  # same file again
    assert state.last_night.session_id == "session-0001"


def test_no_announce_for_a_stale_night(export_data):
    data = deepcopy(export_data)
    data["meta"]["exportedAt"] = "2026-01-05T08:00:00.000+01:00"  # three days after waking up
    state = RingState()
    assert state.merge(parse_export(data)).announce is None
    assert state.last_night.session_id == "session-0001"


def test_seen_sessions_keep_the_newest_nights(export_data):
    data = deepcopy(export_data)
    template = data["sleepSessions"][0]
    sessions = []
    for i in range(130):  # newest first, more than SEEN_SESSIONS_MAX
        day = date(2026, 1, 2).toordinal() - i
        night = date.fromordinal(day).isoformat()
        sessions.append({**template, "sessionID": f"s{i}", "night": night})
    data["sleepSessions"] = sessions
    state = RingState()
    state.merge(parse_export(data))
    assert "s0" in state.seen_sessions and "s129" not in state.seen_sessions
    assert state.merge(parse_export(data)).announce is None  # resend: still known


def test_hour_split_over_two_exports_keeps_all_samples(export_data):
    first = deepcopy(export_data)
    first["samples"] = [s for s in first["samples"] if s["start"] < "2026-01-01T22:30"]
    second = deepcopy(export_data)
    second["samples"] = [s for s in second["samples"] if s["start"] >= "2026-01-01T22:30"]
    state = RingState()
    state.merge(parse_export(first))
    hours = state.merge(parse_export(second)).hourly["heart_rate"]
    first_hour = next(h for h in hours if h.start.hour == 22)
    assert (first_hour.mean, first_hour.min, first_hour.max) == (58.0, 56.0, 60.0)


def test_merge_keeps_newer_values(export_data):
    state = RingState()
    state.merge(parse_export(export_data))
    older = deepcopy(export_data)
    older["meta"]["exportedAt"] = "2025-12-31T06:00:00.000Z"
    for sample in older["samples"]:
        sample["start"] = sample["start"].replace("2026-01-0", "2025-12-2")
        sample["value"] = 99 if sample["kind"] == "heartRate" else sample["value"]
    older["sleepSessions"][0].update(sessionID="session-old", night="2025-12-22")
    older["daily"] = [{"day": "2025-12-22", "steps": 99999}]
    # a backfilled older night is not announced and does not replace the newer one
    assert state.merge(parse_export(older)).announce is None
    assert state.latest["heart_rate"][1] == 58.0
    assert state.steps == 300
    assert state.last_night.session_id == "session-0001"
    assert state.last_export == datetime(2026, 1, 2, 6, tzinfo=UTC)


def test_merge_same_day_steps_only_grow(export_data):
    state = RingState()
    state.merge(parse_export(export_data))
    later = deepcopy(export_data)
    later["daily"] = [{"day": "2026-01-02", "steps": 250}]
    state.merge(parse_export(later))
    assert state.steps == 300


def test_state_roundtrip(export_data):
    state = RingState()
    state.merge(parse_export(export_data))
    restored = RingState.from_dict(json.loads(json.dumps(state.to_dict())))
    assert restored == state
    assert RingState.from_dict(None) == RingState()


@pytest.mark.skipif(not os.environ.get("OPENCIRCUIT_REAL_EXPORT"), reason="no real export given")
def test_real_export_parses():
    """Local check against a real file: OPENCIRCUIT_REAL_EXPORT=/path/to/export.json."""
    export = parse_export(json.loads(Path(os.environ["OPENCIRCUIT_REAL_EXPORT"]).read_text()))
    assert export.last_night is not None
    assert export.last_night.wake_time is not None
    assert {"heart_rate", "hrv", "spo2", "respiratory_rate"} <= set(export.series)
    assert 80 <= export.latest["spo2"][1] <= 100
