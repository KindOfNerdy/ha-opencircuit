"""Integration tests against a real Home Assistant core (pytest-homeassistant-custom-component)."""

from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path

import pytest

from homeassistant import config_entries
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr

from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.opencircuit.const import DOMAIN

UTC = timezone.utc


async def _setup(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "/api/webhook/" in result["description_placeholders"]["webhook_url"]
    await hass.async_block_till_done()
    return result["result"]


async def test_webhook_updates_entities_and_statistics(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, hass_client_no_auth, export_data
) -> None:
    entry = await _setup(hass)
    client = await hass_client_no_auth()
    url = f"/api/webhook/{entry.data['webhook_id']}"

    event_before = hass.states.get("event.opencircuit_sleep")
    assert event_before is not None and event_before.state == "unknown"

    resp = await client.post(url, json=export_data)
    assert resp.status == 200
    assert (await resp.json()) == {"ok": True, "new_night": True}
    await hass.async_block_till_done()

    assert hass.states.get("sensor.opencircuit_heart_rate").state == "58.0"
    assert hass.states.get("sensor.opencircuit_heart_rate").attributes["measured_at"] == "2026-01-02T05:20:00+00:00"
    assert hass.states.get("sensor.opencircuit_blood_oxygen").state == "95.0"
    assert hass.states.get("sensor.opencircuit_steps").state == "300"
    assert hass.states.get("sensor.opencircuit_sleep_duration").state == "420"
    assert hass.states.get("sensor.opencircuit_sleep_score").state == "85"
    assert hass.states.get("sensor.opencircuit_stress_score").state == "unknown"
    assert hass.states.get("sensor.opencircuit_woke_up").state == "2026-01-02T05:20:00+00:00"

    event = hass.states.get("event.opencircuit_sleep")
    assert event.attributes["event_type"] == "woke_up"
    assert event.attributes["night"] == "2026-01-02"
    fired_at = event.state

    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert (device.model, device.sw_version) == ("RingConn Gen 3", "FR05.000")

    # Same file again: values stay, no second "woke up"
    resp = await client.post(url, json=export_data)
    assert (await resp.json())["new_night"] is False
    await hass.async_block_till_done()
    assert hass.states.get("event.opencircuit_sleep").state == fired_at

    await async_wait_recording_done(hass)
    stats = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 3, tzinfo=UTC),
        {"opencircuit:heart_rate", "opencircuit:spo2"},
        "hour",
        None,
        {"mean", "min", "max"},
    )
    hr = stats["opencircuit:heart_rate"]
    assert [datetime.fromtimestamp(r["start"], UTC).hour for r in hr] == [22, 23, 5]
    assert (hr[0]["mean"], hr[0]["min"], hr[0]["max"]) == (58.0, 56.0, 60.0)
    assert stats["opencircuit:spo2"][0]["mean"] == 97.0


async def test_webhook_rejects_and_ignores(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, hass_client_no_auth, export_data
) -> None:
    entry = await _setup(hass)
    client = await hass_client_no_auth()
    url = f"/api/webhook/{entry.data['webhook_id']}"

    resp = await client.post(url, data=b"")
    assert resp.status == 200 and (await resp.json())["new_night"] is False

    resp = await client.post(url, data=b"{not json")
    assert resp.status == 400

    resp = await client.post(url, json={"hello": "world"})
    assert resp.status == 400

    # GET is not allowed
    resp = await client.get(url)
    assert resp.status == 405
    assert hass.states.get("sensor.opencircuit_heart_rate").state == "unknown"


async def test_state_survives_reload(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, hass_client_no_auth, export_data
) -> None:
    entry = await _setup(hass)
    client = await hass_client_no_auth()
    await client.post(f"/api/webhook/{entry.data['webhook_id']}", json=export_data)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.opencircuit_heart_rate").state == "58.0"
    assert hass.states.get("sensor.opencircuit_sleep_duration").state == "420"

    # A newer night after the reload is announced
    newer = deepcopy(export_data)
    newer["meta"]["exportedAt"] = "2026-01-03T07:00:00.000+01:00"
    newer["sleepSessions"][0].update(
        sessionID="session-0002", night="2026-01-03", sleepWake="2026-01-03T06:40:00.000+01:00"
    )
    client = await hass_client_no_auth()
    resp = await client.post(f"/api/webhook/{entry.data['webhook_id']}", json=newer)
    assert (await resp.json())["new_night"] is True
    await hass.async_block_till_done()
    assert hass.states.get("event.opencircuit_sleep").attributes["night"] == "2026-01-03"


async def test_unload_and_remove(recorder_mock, enable_custom_integrations, hass: HomeAssistant, hass_client_no_auth) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    client = await hass_client_no_auth()
    resp = await client.post(f"/api/webhook/{entry.data['webhook_id']}", json={})
    assert resp.status == 200  # unknown webhooks answer 200 without doing anything
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.skipif(not os.environ.get("OPENCIRCUIT_REAL_EXPORT"), reason="no real export given")
async def test_real_export_end_to_end(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, hass_client_no_auth
) -> None:
    """Local check: OPENCIRCUIT_REAL_EXPORT=/path/to/export.json."""
    entry = await _setup(hass)
    client = await hass_client_no_auth()
    body = Path(os.environ["OPENCIRCUIT_REAL_EXPORT"]).read_bytes()
    resp = await client.post(f"/api/webhook/{entry.data['webhook_id']}", data=body)
    assert resp.status == 200
    await hass.async_block_till_done()
    for name in ("heart_rate", "blood_oxygen", "sleep_duration", "woke_up", "steps"):
        assert hass.states.get(f"sensor.opencircuit_{name}").state not in ("unknown", "unavailable")
