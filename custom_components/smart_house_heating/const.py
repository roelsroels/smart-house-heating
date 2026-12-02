"""Integration constants."""

DOMAIN = "smart_house_heating"
VERSION = "0.2.0"
PLATFORMS = ["sensor", "switch"]
DEFAULTS = {
    "name": "Smart house heating",
    "price_source": "home_assistant",
    "electricity_price_attributes": "prices",
    "electricity_start_key": "start",
    "electricity_end_key": "end",
    "electricity_value_key": "price",
    "electricity_interval_minutes": 60,
    "electricity_price_factor": 1.0,
    "gas_price_factor": 1.0,
    "prices_all_in_confirmed": False,
    "indoor_max_age_seconds": 300,
    "min_dwell_seconds": 900,
    "inside_temperature": 19.5,
}
