"""The heartbeat sensor: when the AC last answered, to the minute, kept while it's quiet."""

import asyncio
from datetime import datetime, timezone
import types

import pytest

import ha_stubs

from custom_components.ac_mitm import coordinator as coordinator_module
from custom_components.ac_mitm import native, sensor
from custom_components.ac_mitm.api import AcMitmApiError

from test_local import CONFIG, Device


def at(hour, minute):
    return datetime(1970, 1, 1, hour, minute, tzinfo=timezone.utc)


@pytest.mark.parametrize("when", [None, "1000", True])
def test_no_time_is_no_value(when):
    assert sensor.minute(when) is None


def test_to_the_minute():
    assert sensor.minute(125.5) == at(0, 2)
    assert sensor.minute(1000) == sensor.minute(1019) == at(0, 16)


def test_one_diagnostic_timestamp_sensor_per_ac():
    found = ha_stubs.setup_entities(sensor, ha_stubs.FakeCoordinator({"ps": "off"}))
    last = found["Last answer"]
    assert list(found) == ["Last answer"]
    assert last._attr_unique_id == "entry_last_answer"
    assert last._attr_device_class == "timestamp" and last._attr_entity_category == "diagnostic"


def test_unknown_until_the_ac_first_answers():
    last = ha_stubs.setup_entities(sensor, ha_stubs.FakeCoordinator({"ps": "off"}))["Last answer"]
    assert not last.available and last.native_value is None


def test_it_changes_once_a_minute():
    coordinator = ha_stubs.FakeCoordinator({"ps": "off"})
    last = ha_stubs.setup_entities(sensor, coordinator)["Last answer"]
    coordinator.data["local"]["last_update"] = 1000
    assert last.available and last.native_value == at(0, 16)
    coordinator.data["local"]["last_update"] = 1010     # the same minute: the same value, no new row
    assert last.native_value == at(0, 16)
    coordinator.data["local"]["last_update"] = 1020
    assert last.native_value == at(0, 17)


class Api:
    """Answers with a status stamped at the time of the reply, or fails."""

    def __init__(self, clock):
        self.clock, self.answering = clock, True

    async def async_get_state(self):
        if not self.answering:
            raise AcMitmApiError("No valid local status reply")
        return {"ac": {"ps": "off"}, "local": {"enabled": True, "available": True,
                                               "last_update": self.clock.now}}


@pytest.mark.asyncio
async def test_it_keeps_the_last_answer_while_the_ac_is_quiet():
    clock = types.SimpleNamespace(now=1000.0)
    api = Api(clock)
    entry = types.SimpleNamespace(entry_id="entry", data={}, title="AC")
    coordinator = coordinator_module.AcMitmCoordinator(None, api, entry)
    hass = types.SimpleNamespace(data={"ac_mitm": {"entry": {"coordinator": coordinator}}})
    added = []
    await sensor.async_setup_entry(hass, entry, added.extend)
    last = added[0]
    await ha_stubs.refresh(coordinator)
    assert last.native_value == at(0, 16)
    api.answering = False
    for _ in range(30):                              # quiet for five minutes: its age grows
        clock.now += 10
        await ha_stubs.refresh(coordinator)
    assert last.available and last.native_value == at(0, 16)
    api.answering = True
    await ha_stubs.refresh(coordinator)
    assert last.native_value == at(0, 21)


def test_the_local_api_stamps_each_reply(monkeypatch):
    monkeypatch.setattr(native.time, "time", lambda: 1000.0)
    api = native.NativeApi(CONFIG, Device())
    state = asyncio.run(api.async_get_state())
    assert sensor.minute(state["local"]["last_update"]) == at(0, 16)
