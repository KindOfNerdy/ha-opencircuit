"""Constants for the OpenCircuit integration."""

from datetime import timedelta

DOMAIN = "opencircuit"
SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"
STORAGE_VERSION = 1
SEEN_SESSIONS_MAX = 120
EVENT_WOKE_UP = "woke_up"
# "woke_up" only for a night whose wake time is at most this old when the export arrives
ANNOUNCE_MAX_AGE = timedelta(hours=24)
# Raw samples kept per series, so an hour split over two exports is rebuilt from all of them
RECENT_SAMPLES = timedelta(hours=48)
