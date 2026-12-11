"""Load timezone data off the event loop before synchronous model validation."""

from datetime import tzinfo

from homeassistant.util import dt as dt_util

DEFAULT_TIME_ZONE = "Europe/Amsterdam"


async def async_load_time_zones(name: str) -> tuple[tzinfo, tzinfo]:
    """Keep both model-default and configured zones alive for cache-only lookups.

    The HA-independent models also validate the default zone while loading
    settings. Resolve both with HA before calling them on the event loop.
    """
    if not isinstance(name, str) or not name:
        raise ValueError("Invalid time zone")
    default = await dt_util.async_get_time_zone(DEFAULT_TIME_ZONE)
    configured = default if name == DEFAULT_TIME_ZONE else await dt_util.async_get_time_zone(name)
    if default is None or configured is None:
        raise ValueError(f"Unknown time zone: {name}")
    return default, configured
