#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_deep_review_gd2.py
# Description: Regression tests for the December 2026 deep review, batch GD2
#              (plugin 1.13.2): a contact of the wrong kind or silent too long,
#              the light-level and presence sensors, the "none" device choice,
#              travel time, tick errors, the alarm wording, the deviceUpdated
#              route, the states written together, the signal lamp after a
#              restart during an outage, the light at a start mid-travel, and
#              Still Open with the repeat at 0.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
#
# Uses the stubbed-Indigo `plugin` fixture from test_plugin_smoke.py (shared
# through conftest.py): door 1, bottom contact 101, top contact 102, relay 103,
# garage light 104, presence 105, lux 106 (reads 3, so it is dark). Nothing
# here can reach a real device: every command lands in ind.commands. No test
# here presses the relay.

import logging
import os
import re
import time
import types
import xml.etree.ElementTree as ET
from datetime import datetime

import pytest

from conftest import SRC
from test_plugin_smoke import FakeDevice


DOOR_PLUGIN = "com.clives.indigoplugin.garagedoor"


def _trigger(tid, event_id):
    return types.SimpleNamespace(id=tid, name=f"t{tid}", pluginTypeId=event_id,
                                 pluginProps={"doorDeviceId": ""})


def _listen(p, *events):
    for i, ev in enumerate(events, start=100):
        p.triggerStartProcessing(_trigger(i, ev))


def _fired(ind):
    return [c[1] for c in ind.commands if c[0] == "trigger"]


def _relay(ind):
    return [c for c in ind.commands if len(c) > 1 and c[1] == 103]


def _set_contacts(ind, bottom, top):
    ind.devices[101].states["contact"] = bottom
    ind.devices[102].states["contact"] = top


def _live(p):
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()


def _drop(ind):
    ind.devices[101].errorState = "offline"
    ind.devices[102].errorState = "offline"


def _restore(ind):
    ind.devices[101].errorState = ""
    ind.devices[102].errorState = ""


@pytest.fixture(autouse=True)
def _logger_put_back():
    yield
    shared = logging.getLogger("garagedoor.test")
    for name in ("warning", "info", "error", "debug"):
        shared.__dict__.pop(name, None)


def _said(p):
    out = {"warning": [], "info": [], "error": [], "debug": []}
    for level in out:
        setattr(p.logger, level, lambda m, *a, _l=level, **k: out[_l].append(str(m)))
    return out


class _Clock:
    """The wall clock and the monotonic clock, moved together by advance().

    step() moves the wall clock alone, as a change of the Mac's time does.
    """
    def __init__(self, monkeypatch, plugin_mod):
        self.t = time.time()
        self.m = 1000.0
        monkeypatch.setattr(plugin_mod.time, "time", lambda: self.t)
        monkeypatch.setattr(plugin_mod.time, "monotonic", lambda: self.m)

    def advance(self, seconds):
        self.t += seconds
        self.m += seconds

    def step(self, seconds):
        self.t += seconds


def _owner(ind, running=True):
    box = {"running": running}

    class Info:
        def isInstalled(self):
            return True

        def isRunning(self):
            return box["running"]

    ind.server.getPlugin = lambda _pid: Info()
    return box


def _stamp_hours_ago(hours):
    return datetime.fromtimestamp(time.time() - hours * 3600).strftime("%Y-%m-%d %H:%M:%S")


# ══════════════════════════════════════════════════════════════════════
# F7: a contact with no `contact` state is a sensor of the wrong kind
# ══════════════════════════════════════════════════════════════════════

def test_a_contact_with_no_contact_state_is_reported_once(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "sensorFault")
    p.deviceStartComm(door)
    said = _said(p)
    del ind.devices[102].states["contact"]
    for _ in range(3):
        p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "no 'contact' state" in door.states["sensorProblem"]
    assert _fired(ind) == ["sensorFault"]
    assert len([m for m in said["warning"] if "no 'contact' state" in m]) == 1


def test_a_start_with_a_contact_of_the_wrong_kind_warns(plugin):
    p, ind, door, _ = plugin
    del ind.devices[101].states["contact"]
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    assert any("no 'contact' state" in m for m in said["warning"])


# ══════════════════════════════════════════════════════════════════════
# F20: a contact silent too long
# ══════════════════════════════════════════════════════════════════════

def test_contact_silence_reads_the_bridge_stamp_and_epochs():
    import garage_logic as g
    now = time.time()
    assert g.contact_silence(_stamp_hours_ago(14), now, 13) == \
        "has not been heard from for more than 13 hours"
    assert g.contact_silence(_stamp_hours_ago(2), now, 13) is None
    assert g.contact_silence(now - 14 * 3600, now, 13)               # seconds
    assert g.contact_silence((now - 14 * 3600) * 1000, now, 13)      # milliseconds
    assert g.contact_silence(_stamp_hours_ago(2), now, 1) == \
        "has not been heard from for more than 1 hour"


@pytest.mark.parametrize("seen", [None, "", "never", True, 0, "2026-13-45 99:00:00"])
def test_no_last_seen_is_never_silent(seen):
    import garage_logic as g
    assert g.contact_silence(seen, time.time(), 13) is None


@pytest.mark.parametrize("limit", [0, -1, "", None, "x", float("nan")])
def test_the_silence_check_can_be_turned_off(limit):
    import garage_logic as g
    assert g.contact_silence(_stamp_hours_ago(100), time.time(), limit) is None


def test_a_silent_contact_is_reported_and_the_door_still_read(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].states["lastSeen"] = _stamp_hours_ago(1)
    ind.devices[102].states["lastSeen"] = _stamp_hours_ago(1)
    p.startup()
    _listen(p, "sensorFault", "doorClosed", "doorOpened")
    p.deviceStartComm(door)
    assert door.states["sensorsHealthy"] is True
    said = _said(p)
    ind.devices[102].states["lastSeen"] = _stamp_hours_ago(18)
    for _ in range(3):
        p._evaluate(door.id)
    assert door.states["doorState"] == "closed", "report only: the position stands"
    assert door.states["sensorsHealthy"] is False
    assert "Top Contact' has not been heard from" in door.states["sensorProblem"]
    assert _fired(ind) == ["sensorFault"]
    assert len([m for m in said["warning"] if "not been heard from" in m]) == 1
    ind.devices[102].states["lastSeen"] = _stamp_hours_ago(0)
    p._evaluate(door.id)
    assert door.states["sensorsHealthy"] is True
    assert door.states["sensorProblem"] == ""
    assert any("reporting again" in m for m in said["info"])


def test_the_silence_hours_setting_is_read_and_0_turns_it_off(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].states["lastSeen"] = _stamp_hours_ago(3)
    door.pluginProps["silentContactHours"] = "2"
    p.startup()
    p.deviceStartComm(door)
    assert door.states["sensorsHealthy"] is False
    door.pluginProps["silentContactHours"] = "0"
    p.deviceStopComm(door)
    p.deviceStartComm(door)
    assert door.states["sensorsHealthy"] is True


def test_the_silence_setting_is_checked_when_saved():
    import garage_logic as g
    assert "silentContactHours" in g.validate_door_config({"silentContactHours": "-1"})
    assert "silentContactHours" in g.validate_door_config({"silentContactHours": "soon"})
    assert "silentContactHours" not in g.validate_door_config({"silentContactHours": "0"})
    assert "silentContactHours" not in g.validate_door_config({"silentContactHours": ""})


# ══════════════════════════════════════════════════════════════════════
# F16: light-level and presence sensors that cannot be used
# ══════════════════════════════════════════════════════════════════════

def _open_door(p, ind, door):
    _set_contacts(ind, False, True)
    p._evaluate(door.id)


def test_a_disabled_lux_sensor_is_warned_about_and_not_used(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.devices[106].enabled = False
    _open_door(p, ind, door)
    p._evaluate(door.id)
    assert ("on", 104) not in ind.commands
    hits = [m for m in said["warning"] if "light-level sensor 'Lux' is disabled" in m]
    assert len(hits) == 1, said["warning"]


def test_a_lux_sensor_without_its_state_is_warned_about(plugin):
    p, ind, door, _ = plugin
    _live(p)
    del ind.devices[106].states["illuminance"]
    ind.devices[106].states["temperature"] = 12
    said = _said(p)
    p.deviceStartComm(door)
    _open_door(p, ind, door)
    assert any("has none of the states illuminance or sensorValue" in m
               for m in said["warning"]), said["warning"]


def test_a_lux_sensor_whose_plugin_stopped_is_not_used(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    clock = _Clock(monkeypatch, plugin_mod)
    ind.devices[106].pluginId = "lux.plugin"
    up = {"lux.plugin": True}

    def get_plugin(pid):
        return types.SimpleNamespace(isInstalled=lambda: True,
                                     isRunning=lambda: up.get(pid, True))

    ind.server.getPlugin = get_plugin
    _live(p)
    p.deviceStartComm(door)
    up["lux.plugin"] = False
    clock.advance(plugin_mod.PLUGIN_CHECK_SECONDS + 1)   # past the cached answer
    p._evaluate(door.id)                        # first seen stopped
    said = _said(p)
    _open_door(p, ind, door)
    assert ("on", 104) in ind.commands, "inside the grace the last reading still counts"
    _set_contacts(ind, True, False)
    p._evaluate(door.id)
    ind.commands.clear()
    clock.advance(plugin_mod.PLUGIN_DOWN_GRACE_SECONDS + 1)
    _open_door(p, ind, door)
    assert door.states["doorState"] == "open"
    assert ("on", 104) not in ind.commands
    assert any("plugin that is not running" in m for m in said["warning"])


def test_an_offline_presence_sensor_is_no_reading(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["lightOnlyIfPresent"] = "true"
    _live(p)
    p.deviceStartComm(door)
    ind.devices[105].errorState = "offline"
    said = _said(p)
    _open_door(p, ind, door)
    assert ("on", 104) not in ind.commands
    assert any("presence sensor 'Presence' is offline" in m for m in said["warning"])


def test_good_lux_and_presence_sensors_still_light_the_garage(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["lightOnlyIfPresent"] = "true"
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    _open_door(p, ind, door)
    assert ("on", 104) in ind.commands
    assert not any("sensor" in m for m in said["warning"])


def test_the_setup_test_checks_lux_and_presence_states(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    monkeypatch.setattr(plugin_mod, "log_startup_banner", None)
    p.startup()
    p.deviceStartComm(door)
    del ind.devices[106].states["illuminance"]
    said = _said(p)
    p.menuTestSetup()
    assert any("FAIL  lux: Lux has none of the states" in m for m in said["error"]), said
    assert any("PASS  presence: Presence" in m for m in said["info"])


# ══════════════════════════════════════════════════════════════════════
# F17: the "none" device choice survives Indigo, and reads as none
# ══════════════════════════════════════════════════════════════════════

def test_the_none_item_has_a_value_indigo_keeps(plugin):
    p, _, _, _ = plugin
    first = p.getDeviceList()[0]
    assert first == ("0", "- none -")
    assert p.getDoorList()[0][0] == "0"


def test_every_device_picker_is_a_self_list():
    root = ET.parse(os.path.join(SRC, "Devices.xml")).getroot()
    pickers = [f for f in root.iter("Field") if f.get("type") == "menu"
               and f.find("List") is not None
               and f.find("List").get("method") in ("getDeviceList", "getActionGroupList")]
    assert len(pickers) == 10          # nine devices and, from 1.14, an action group
    for f in pickers:
        assert f.find("List").get("class") == "self", f.get("id")
    import garage_logic as g
    assert {f.get("id") for f in pickers} == set(g.PICKER_FIELDS)


def test_a_door_with_every_optional_device_set_to_none_is_quiet(plugin):
    p, ind, door, _ = plugin
    for key in ("presenceSensorId", "garageLightId", "luxSensorId", "hallLampId",
                "conservatoryId", "restoreReferenceId"):
        door.pluginProps[key] = "0"
    _live(p)
    said = _said(p)
    p.deviceStartComm(door)
    _open_door(p, ind, door)
    _set_contacts(ind, True, False)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert said["warning"] == [] and said["error"] == [], said
    assert [c for c in ind.commands if c[0] in ("on", "off", "color", "bright")] == []


def test_contacts_set_to_none_are_not_configured_rather_than_missing(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["bottomContactId"] = "0"
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    assert any("not configured yet (bottomContactId)" in m for m in said["info"])
    assert not any("does not exist" in m for m in said["warning"])


def test_a_relay_set_to_none_cannot_be_pressed(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["relayId"] = "0"
    _live(p)
    p.deviceStartComm(door)
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert [c for c in ind.commands if c[0] in ("on", "off")] == []


def test_a_trigger_scoped_to_none_fires_for_any_door(plugin):
    p, ind, door, _ = plugin
    p.startup()
    trig = types.SimpleNamespace(id=5, name="t", pluginTypeId="doorOpened",
                                 pluginProps={"doorDeviceId": "0"})
    p.triggerStartProcessing(trig)
    p.deviceStartComm(door)
    _open_door(p, ind, door)
    assert _fired(ind) == ["doorOpened"]


# ══════════════════════════════════════════════════════════════════════
# F10: travel time is a full run from one end to the other
# ══════════════════════════════════════════════════════════════════════

def test_a_full_run_is_timed(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 14
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert door.states["travelSeconds"] == 14


def test_a_start_mid_travel_is_not_timed(plugin):
    p, ind, door, _ = plugin
    _set_contacts(ind, False, False)
    p.startup()
    p.deviceStartComm(door)
    p.doors[door.id]["moving_since"] -= 6
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert "travelSeconds" not in door.states


def test_a_reversal_back_to_the_same_end_is_not_timed(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 9
    _set_contacts(ind, True, False)              # back down again
    p._evaluate(door.id)
    assert "travelSeconds" not in door.states


def test_a_run_that_went_stuck_leaves_travel_time_alone(plugin):
    """GD5 (1.13.4): time spent stuck is not travel. Until 1.13.4 a door that
    jammed and later closed recorded the whole stuck spell (4465 s)."""
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _set_contacts(ind, True, False)              # shut
    p._evaluate(door.id)
    _set_contacts(ind, False, False)             # leaves the bottom
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 10
    door.states["travelSeconds"] = 14            # the previous full run
    p.doors[door.id]["moving_since"] -= 4451
    p._evaluate(door.id)                         # stuck
    assert door.states["doorState"] == "stuck"
    _set_contacts(ind, False, True)              # reaches the top much later
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert door.states["travelSeconds"] == 14


def test_a_full_run_after_a_stuck_one_is_timed_again(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _set_contacts(ind, True, False)
    p._evaluate(door.id)
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 100
    p._evaluate(door.id)
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert "travelSeconds" not in door.states
    _set_contacts(ind, False, False)             # closing
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 13
    _set_contacts(ind, True, False)
    p._evaluate(door.id)
    assert door.states["travelSeconds"] == 13


# ══════════════════════════════════════════════════════════════════════
# F18: a failing tick is logged in full once, not every second
# ══════════════════════════════════════════════════════════════════════

def test_a_persistent_tick_failure_is_logged_once_with_a_traceback(plugin, caplog):
    p, ind, door, _ = plugin
    p.logger.setLevel(logging.DEBUG)
    p.startup()
    p.deviceStartComm(door)
    box = {"fail": True}
    real = p._evaluate_locked

    def flaky(dev_id, initial=False):
        if box["fail"]:
            raise ValueError("bad reading")
        return real(dev_id, initial)

    p._evaluate_locked = flaky
    calls = {"n": 0}

    def sleep(_s):
        calls["n"] += 1
        if calls["n"] == 4:
            box["fail"] = False
        if calls["n"] >= 6:
            raise p.StopThread()

    p.sleep = sleep
    caplog.set_level(logging.DEBUG, logger="garagedoor.test")
    p.runConcurrentThread()
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    assert errors[0].exc_info, "the first sight carries its traceback"
    assert "ValueError: bad reading" in errors[0].getMessage()
    assert len([r for r in caplog.records if r.levelno == logging.DEBUG
                and "failed again" in r.getMessage()]) == 3
    assert len([r for r in caplog.records if r.levelno == logging.INFO
                and "working again" in r.getMessage()]) == 1


def test_a_new_tick_error_is_logged_in_full_again(plugin, caplog):
    p, _, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    caplog.set_level(logging.DEBUG, logger="garagedoor.test")
    p._failed(("tick", 1), "The door tick", ValueError("one"))
    p._failed(("tick", 1), "The door tick", ValueError("one"))
    p._failed(("tick", 1), "The door tick", KeyError("two"))
    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 2


def test_a_failing_contact_update_is_logged_once(plugin, caplog):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)

    def broken(dev_id, initial=False):
        raise RuntimeError("no luck")

    p._evaluate_locked = broken
    caplog.set_level(logging.DEBUG, logger="garagedoor.test")
    for _ in range(4):
        p.deviceUpdated(ind.devices[101], ind.devices[101])
    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 1


# ══════════════════════════════════════════════════════════════════════
# F19: the alarm sentence follows the estate's plain-English rules
# ══════════════════════════════════════════════════════════════════════

def test_describe_uses_singular_hours_and_one_space():
    import garage_logic as g
    assert g.describe(g.OPEN, open_minutes=1) == "Garage door has been open for 1 minute."
    assert g.describe(g.OPEN, open_minutes=15, away=True) == \
        "Garage door has been open for 15 minutes. Nobody is home."
    assert g.describe(g.OPEN, open_minutes=61) == \
        "Garage door has been open for 1 hour and 1 minute."
    assert g.describe(g.OPEN, open_minutes=125) == \
        "Garage door has been open for 2 hours and 5 minutes."
    assert g.describe(g.OPEN, open_minutes=120) == "Garage door has been open for 2 hours."
    assert g.describe(g.STUCK, open_minutes=20) == \
        "Garage door is stuck part-way, and it has not been seen shut for 20 minutes."
    assert g.describe(g.CLOSED, tail=", as before") == "Garage door is closed, as before."


@pytest.mark.parametrize("state", ["closed", "open", "moving", "stuck", "unknown"])
@pytest.mark.parametrize("minutes", [None, 0, 1, 2, 59, 60, 61, 119, 120, 1500])
@pytest.mark.parametrize("away,night", [(False, False), (True, False), (True, True)])
def test_every_alarm_sentence_is_plain(state, minutes, away, night):
    import garage_logic as g
    for direction in ("none", "opening", "closing"):
        msg = g.describe(state, minutes, away, night, direction=direction)
        assert msg.endswith("."), msg
        assert "  " not in msg, msg
        assert "|" not in msg and "=" not in msg, msg
        assert msg.isascii(), msg
        assert not re.search(r"\b1 (minutes|hours)\b", msg), msg
        assert not re.search(r"\b([02-9]|\d\d+) (minute|hour)\b(?!s)", msg), msg
        assert "(" not in msg, msg


# ══════════════════════════════════════════════════════════════════════
# F23: the deviceUpdated route, and a loop guard that can fail
# ══════════════════════════════════════════════════════════════════════

def test_a_contact_change_reaches_the_door_through_device_updated(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    _set_contacts(ind, False, True)
    p.deviceUpdated(ind.devices[102], ind.devices[102])
    assert door.states["doorState"] == "open"
    assert _fired(ind) == ["doorOpened"]


def test_the_loop_guard_ignores_our_own_devices(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    # Watch the door's own id, so only the guard stands between a write to it
    # and another evaluation.
    p._watched.setdefault(door.id, set()).add(door.id)
    calls = []
    p._evaluate = lambda dev_id, initial=False: calls.append(dev_id)
    p.deviceUpdated(door, door)
    assert calls == []
    other = FakeDevice(door.id, "Same id, another plugin", plugin_id="other.plugin")
    p.deviceUpdated(other, other)
    assert calls == [door.id], "the guard test must be able to fail"


# ══════════════════════════════════════════════════════════════════════
# F31: the door's states are written together
# ══════════════════════════════════════════════════════════════════════

def test_a_transition_writes_its_states_in_one_call(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    door.batches = []
    _open_door(p, ind, door)
    assert len(door.batches) == 1, door.batches
    batch = door.batches[0]
    for key in ("doorState", "isOpen", "leftClosedAt", "lastOpened"):
        assert key in batch, batch
    assert door.states["doorState"] == "open" and door.states["isOpen"] is True


def test_a_refused_batch_falls_back_to_single_writes(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)

    def refuse(_changes, clearErrorState=True):
        raise AttributeError("no batch writes here")

    door.updateStatesOnServer = refuse
    _open_door(p, ind, door)
    assert door.states["doorState"] == "open"
    assert door.states["isOpen"] is True


# ══════════════════════════════════════════════════════════════════════
# Audit carry 1: the signal lamp after a restart during an outage
# ══════════════════════════════════════════════════════════════════════

def _lamp_door(ind, hall_on=False):
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": hall_on}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": False}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": False}))
    d = FakeDevice(2, "Lamp Door", plugin_id=DOOR_PLUGIN,
                   props={"bottomContactId": "101", "topContactId": "102",
                          "relayId": "103", "hallLampId": "301",
                          "conservatoryId": "302", "restoreReferenceId": "303"})
    ind.devices.add(d)
    return d


def _show(lamp, rgb, on=True, brightness=100):
    lamp.onState = on
    lamp.brightness = brightness
    lamp.redLevel, lamp.greenLevel, lamp.blueLevel = rgb


def _lamp_cmds(ind):
    return [c for c in ind.commands if len(c) > 1 and c[1] in (301, 302)]


def test_a_restart_during_an_outage_still_puts_the_signal_lamp_right(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    p.deviceStartComm(door)
    _drop(ind)
    p._evaluate(door.id)                        # blue for the outage
    _show(ind.devices[301], (0, 0, 100))
    p.deviceStopComm(door)                      # the door restarts mid-outage
    p.deviceStartComm(door)
    ind.commands.clear()
    _restore(ind)
    p._evaluate(door.id)
    assert ("off", 301) in ind.commands, "the outage's blue must not outlive a restart"
    assert not any(c[1] == 302 for c in _lamp_cmds(ind)), "never the second lamp"
    assert _relay(ind) == []


def test_a_start_at_an_end_with_the_lamp_still_blue_puts_it_right(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    _show(ind.devices[301], (0, 0, 100))
    p.deviceStartComm(door)
    assert ("off", 301) in ind.commands
    assert not any(c[1] == 302 for c in _lamp_cmds(ind))


def test_a_start_leaves_a_lamp_in_any_other_colour_alone(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    _show(ind.devices[301], (100, 100, 100))    # white, put on by somebody
    p.deviceStartComm(door)
    assert _lamp_cmds(ind) == []


def test_recovery_with_no_outage_command_leaves_a_hand_set_lamp_alone(plugin):
    """Kills the mutation `if outage_hall:` forced True."""
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    _drop(ind)
    p.deviceStartComm(door)                     # starts in the outage: no lamp sent
    _show(ind.devices[301], (100, 100, 100))    # somebody puts the hall lamp on
    ind.commands.clear()
    _restore(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert _lamp_cmds(ind) == []


def test_recovery_does_not_resend_a_lamp_that_is_already_right(plugin):
    """Kills the mutation that drops only_if_different on the recovery re-apply."""
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    p.deviceStartComm(door)
    _drop(ind)
    p._evaluate(door.id)                        # blue for the outage
    ind.devices[301].onState = False            # but it is off again by the end
    ind.commands.clear()
    _restore(ind)
    p._evaluate(door.id)
    assert _lamp_cmds(ind) == []


# ══════════════════════════════════════════════════════════════════════
# Audit carry 2: a start mid-travel after dark
# ══════════════════════════════════════════════════════════════════════

def test_a_start_mid_travel_after_dark_lights_the_garage(plugin):
    p, ind, door, _ = plugin
    _set_contacts(ind, False, False)            # the door is moving as the plugin starts
    _live(p)
    p.deviceStartComm(door)
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert ("on", 104) in ind.commands
    assert len([c for c in ind.commands if c == ("on", 104)]) == 1
    assert _relay(ind) == []


def test_a_start_at_an_end_still_sends_nothing_to_the_light(plugin):
    p, ind, door, _ = plugin
    _set_contacts(ind, False, True)             # open and dark at start
    _live(p)
    p.deviceStartComm(door)
    for _ in range(3):
        p._evaluate(door.id)
    assert [c for c in ind.commands if len(c) > 1 and c[1] == 104] == []


# ══════════════════════════════════════════════════════════════════════
# Audit carry 3: Still Open with "Repeat every" at 0
# ══════════════════════════════════════════════════════════════════════

def _jam(p, ind, door):
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    p.doors[door.id]["moving_since"] -= 31
    for _ in range(3):
        p._evaluate(door.id)


def test_with_repeat_at_0_a_stuck_door_fires_still_open_once(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["repeatEveryMinutes"] = "0"
    p.startup()
    _listen(p, "doorStuck", "doorStillOpen")
    p.deviceStartComm(door)
    _jam(p, ind, door)
    p.doors[door.id]["left_closed_at"] -= 120 * 60
    p._evaluate(door.id)
    assert sorted(_fired(ind)) == ["doorStillOpen", "doorStuck"]


def test_with_a_repeat_a_stuck_door_fires_door_stuck_only_at_first(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorStuck", "doorStillOpen")
    p.deviceStartComm(door)
    _jam(p, ind, door)
    assert _fired(ind) == ["doorStuck"]
    p.doors[door.id]["left_closed_at"] -= 16 * 60
    p._evaluate(door.id)
    assert _fired(ind) == ["doorStuck", "doorStillOpen"]


def test_a_sensor_that_plays_no_part_is_not_warned_about(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["lightOnlyIfDark"] = "false"
    _live(p)
    p.deviceStartComm(door)
    ind.devices[105].errorState = "offline"     # presence: lightOnlyIfPresent is off
    ind.devices[106].enabled = False            # lux: lightOnlyIfDark is now off
    said = _said(p)
    _open_door(p, ind, door)
    assert ("on", 104) in ind.commands
    assert said["warning"] == []


# ══════════════════════════════════════════════════════════════════════
# GD3: the state batch always goes out; wording; the 17 hour default
# ══════════════════════════════════════════════════════════════════════

def _fail_the_light_once(p, times=1):
    box = {"left": times}

    def boom(*a, **k):
        if box["left"] > 0:
            box["left"] -= 1
            raise RuntimeError("light stage failed")

    p._apply_light = boom
    return box


def test_a_later_stage_failing_does_not_lose_the_passes_states(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    _fail_the_light_once(p)
    _set_contacts(ind, False, True)
    with pytest.raises(RuntimeError, match="light stage failed"):
        p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert door.states["isOpen"] is True
    assert door.states["lastOpened"], "the transition's own write is kept"
    # The state moved on in that pass, so its event goes out in that pass too.
    assert _fired(ind) == ["doorOpened"]


def test_a_stage_failing_every_tick_still_publishes_the_true_door_state(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _fail_the_light_once(p, times=99)
    _set_contacts(ind, False, True)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert door.states["isOpen"] is True


def test_a_failed_pass_still_reaches_the_tick_guard(plugin, caplog):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _fail_the_light_once(p, times=99)
    _set_contacts(ind, False, True)
    caplog.set_level(logging.DEBUG, logger="garagedoor.test")

    def sleep(_s):
        raise p.StopThread()

    p.sleep = sleep
    p.runConcurrentThread()
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "light stage failed" in errors[0].getMessage()
    assert door.states["doorState"] == "open"


# ── mutation gaps from the 1.13.2 audit ────────────────────────────────

def test_silence_is_not_checked_when_a_contact_already_has_a_problem(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    ind.devices[101].states["lastSeen"] = _stamp_hours_ago(100)
    del ind.devices[102].states["contact"]            # a real problem
    p._evaluate(door.id)
    problem = door.states["sensorProblem"]
    assert "has no 'contact' state" in problem
    assert "not been heard from" not in problem, problem


def test_stopping_the_plugin_ends_the_tick_loop_and_is_not_logged(plugin, monkeypatch, caplog):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    slept = {"n": 0}

    def stop(_dev_id, initial=False):
        raise p.StopThread()

    def sleep(_s):
        slept["n"] += 1
        raise p.StopThread()

    monkeypatch.setattr(p, "_evaluate", stop)
    monkeypatch.setattr(p, "sleep", sleep)
    caplog.set_level(logging.DEBUG, logger="garagedoor.test")
    p.runConcurrentThread()
    assert slept["n"] == 0, "a stop from inside the tick ends the loop at once"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


# ── wording ────────────────────────────────────────────────────────────

def test_a_silent_contact_warning_does_not_say_the_position_is_unknown(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    said = _said(p)
    ind.devices[102].states["lastSeen"] = _stamp_hours_ago(100)
    p._evaluate(door.id)
    hits = [m for m in said["warning"] if "not been heard from" in m]
    assert len(hits) == 1
    assert "position is unknown" not in hits[0]
    assert "cannot be sure the reading is current" in hits[0]


def test_the_wrong_kind_of_contact_warning_has_one_so(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    said = _said(p)
    del ind.devices[102].states["contact"]
    p._evaluate(door.id)
    hit = [m for m in said["warning"] if "has no 'contact' state" in m][0]
    assert hit.count(" so ") == 1, hit
    assert "position is unknown" in hit


def test_the_default_silence_limit_is_17_hours():
    import garage_logic as g
    assert g.cfg_get({}, "silentContactHours") == 17
    assert g.cfg_get({"silentContactHours": "13"}, "silentContactHours") == 13
    root = ET.parse(os.path.join(SRC, "Devices.xml")).getroot()
    field = [f for f in root.iter("Field") if f.get("id") == "silentContactHours"][0]
    assert field.get("defaultValue") == "17"
