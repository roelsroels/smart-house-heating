"""Verify the patched JSON backend in the isolated development/CI environment."""

from importlib.machinery import PathFinder
from importlib.metadata import PackageNotFoundError, distribution, version


def main():
    """Fail if vulnerable code remains or Home Assistant misses the fixed backend."""
    try:
        distribution("orjson")
    except PackageNotFoundError:
        pass
    else:
        raise SystemExit(
            "Vulnerable orjson is still installed; remove it from this CI/dev environment."
        )

    # Bypass the compatibility import hook to also detect orphaned legacy code.
    legacy = PathFinder.find_spec("orjson")
    if legacy is not None and legacy.origin is not None:
        raise SystemExit(f"Legacy orjson code remains at {legacy.origin}")

    import meteorjson
    import orjson
    from homeassistant.helpers.json import json_bytes
    from homeassistant.util import json as ha_json

    if orjson is not meteorjson or ha_json.orjson is not meteorjson:
        raise SystemExit("Home Assistant is not using the patched meteorjson backend")
    if orjson.dumps is not meteorjson.dumps or orjson.loads is not meteorjson.loads:
        raise SystemExit("The orjson compatibility functions do not use meteorjson")
    sample = {"temperature": 19.5, "sources": ["hp", "gas"], "enabled": True, "missing": None}
    if ha_json.json_loads(json_bytes(sample)) != sample:
        raise SystemExit("Home Assistant JSON round-trip failed with the patched backend")
    print(
        f"Verified meteorjson {version('meteorjson')}: HA compatibility works; legacy orjson is absent."
    )


if __name__ == "__main__":
    main()
