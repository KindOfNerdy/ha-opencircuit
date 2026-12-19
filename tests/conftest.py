"""Shared fixtures."""

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "export.json"


@pytest.fixture
def export_data() -> dict[str, Any]:
    """A synthetic export (all values made up)."""
    return json.loads(FIXTURE.read_text())



@pytest.fixture(autouse=True)
def no_cloud(monkeypatch):
    """The webhook flow imports the cloud integration, whose requirements the test env lacks.

    A real Home Assistant always ships it; here a stub says "no cloud subscription", so the
    flow takes the plain local/external webhook URL path.
    """
    import sys
    import types

    stub = types.ModuleType("homeassistant.components.cloud")
    stub.async_active_subscription = lambda hass: False
    stub.async_is_connected = lambda hass: False

    async def _no_cloudhook(*args, **kwargs):
        raise AssertionError("cloudhook must not be used in tests")

    stub.async_get_or_create_cloudhook = _no_cloudhook
    stub.async_delete_cloudhook = _no_cloudhook
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", stub)
