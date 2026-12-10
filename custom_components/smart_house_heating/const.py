"""Integration constants."""

DOMAIN = "smart_house_heating"
VERSION = "0.6.1"
PLATFORMS = ["sensor", "switch"]
DEFAULTS = {
    "price_format": "custom",  # Preserve existing explicit mappings until users opt into detection.
    "control_mode": "advice",
    "autonomous_confirmed": False,
    "name": "Smart house heating",
    "price_source": "home_assistant",
    "electricity_price_attributes": "prices",
    "electricity_fetched_at_attribute": "fetched_at",
    "gas_fetched_at_attribute": "fetched_at",
    "electricity_start_key": "start",
    "electricity_end_key": "end",
    "electricity_value_key": "price",
    "electricity_interval_minutes": 60,
    "electricity_price_factor": 1.0,
    "gas_price_factor": 1.0,
    "prices_all_in_confirmed": False,
    "indoor_max_age_seconds": 1800,
    "temperature_timeout_action": "turn_off",
    "min_dwell_seconds": 900,
    "inside_temperature": 19.5,
}
