"""Config flow for OpenCircuit: one webhook per ring."""

from homeassistant.helpers import config_entry_flow

from .const import DOMAIN

config_entry_flow.register_webhook_flow(
    DOMAIN,
    "OpenCircuit",
    {"docs_url": "https://github.com/KindOfNerdy/ha-opencircuit#set-up-the-shortcut"},
)
