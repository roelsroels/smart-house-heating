"""Shared guards for Home Assistant event-loop tests."""

import threading
from zoneinfo import ZoneInfo, _common

import pytest
from aiozoneinfo import CachedZoneInfo


@pytest.fixture
def guard_cold_time_zone_reads(monkeypatch):
    """Activate after fixture/settings setup to test an actually cold cache."""

    def guard():
        loop_thread = threading.get_ident()
        load_data = _common.load_data
        reads = []

        def guarded_load_data(file):
            thread = threading.get_ident()
            assert thread != loop_thread, "Timezone database read on the event-loop thread"
            reads.append(thread)
            return load_data(file)

        ZoneInfo.clear_cache()
        CachedZoneInfo.clear_cache()
        monkeypatch.setattr(_common, "load_data", guarded_load_data)
        return reads

    return guard
