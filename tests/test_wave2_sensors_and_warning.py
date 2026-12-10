#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_wave2_sensors_and_warning.py
# Description: Tests for plugin 1.14.0: the sensor arrangements (two contacts,
#              one closed-end contact, one tilt sensor) and the pre-close
#              warning (an action group, then a wait, before a remote close).
# Author:      CliveS & Claude Sonnet 5.5
# Date:        10-12-2026
# Version:     1.0
#
# WHERE THE FIXTURES COME FROM. No door here has one sensor and no house here
# has a pre-close sounder, so nothing below is a recording. The one-sensor
# behaviour follows the arrangement described in papamac's Virtual Garage Door
# README (Unlicense; closed sensor, open sensor, tilt sensor or travel timer,
# and "an action group and/or a delay ... before the garage door is opened or
# closed"). The tilt sensor's `tilt` / `tilted` state names are an assumption:
# no vendor document was read for them, which is why the plugin says the
# arrangement is not proven. The tests prove the plugin's own logic, not any
# sensor.
#
# Uses the stubbed-Indigo `plugin` fixture (shared through conftest.py): door 1,
# bottom contact 101, top contact 102, relay 103, garage light 104. Every
# command lands in ind.commands. The relay is only ever pressed in a fake.

import logging
import sys
import types

import pytest

from conftest import SRC

sys.path.insert(0, SRC)
import garage_logic as G  # noqa: E402  (the pure logic; the plugin fixture reloads its own copy)
from test_deep_review_gd2 import _Clock, _fired, _listen, _live, _said
from test_deep_review_gd2 import _set_contacts


@pytest.fixture(autouse=True)
def _logger_put_back():
    yield
    shared = logging.getLogger("garagedoor.test")
    for name in ("warning", "info", "error", "debug"):
        shared.__dict__.pop(name, None)


def _single(door, arrangement="closedOnly", **extra):
    door.pluginProps["sensorArrangement"] = arrangement
    door.pluginProps.update(extra)


# ── the logic ──────────────────────────────────────────────────────────

def test_a_door_with_no_arrangement_is_a_two_contact_door():
    assert G.arrangement({}) == "two"
    assert G.arrangement(None) == "two"
    assert G.arrangement({"sensorArrangement": ""}) == "two"
    assert G.arrangement({"sensorArrangement": "banana"}) == "two"
    assert G.is_single({}) is False


def test_the_two_single_arrangements_are_single():
    assert G.is_single({"sensorArrangement": "closedOnly"})
    assert G.is_single({"sensorArrangement": "tilt"})
    assert not G.is_single({"sensorArrangement": "two"})


@pytest.mark.parametrize("sensor, moving, want", [
    (True, 0, "closed"),
    (True, 999, "closed"),            # at the closed end whatever the clock says
    (False, 0, "moving"),
    (False, 20, "moving"),            # the travel time itself is still travel
    (False, 20.5, "open"),
    (None, 0, "unknown"),
    ("garbage", 0, "unknown"),
])
def test_derive_state_single(sensor, moving, want):
    state, healthy = G.derive_state_single(sensor, moving, {})
    assert (state, healthy) == (want, True)


def test_the_one_sensor_travel_time_is_read_from_the_settings():
    cfg = {"singleSensorTravelSeconds": "40"}
    assert G.derive_state_single(False, 39, cfg)[0] == "moving"
    assert G.derive_state_single(False, 41, cfg)[0] == "open"


@pytest.mark.parametrize("raw", ["", "abc", "1", "0", "-5", "100000", None])
def test_a_silly_travel_time_falls_back_to_the_default(raw):
    assert G.single_travel_seconds({"singleSensorTravelSeconds": raw}) == 20


def test_a_one_sensor_door_never_reads_stuck():
    assert G.derive_state_single(False, 10 ** 6, {})[0] == "open"


def test_assess_door_ignores_the_top_contact_on_a_one_sensor_door():
    cfg = {"sensorArrangement": "closedOnly"}
    # Two made reeds contradict each other on a two-contact door; here the
    # second one is not part of the door at all.
    assert G.assess_door(True, True, 0, cfg) == ("closed", True, "")
    assert G.assess_door(True, None, 0, cfg, top_problem="is offline") == ("closed", True, "")
    assert G.assess_door(None, None, 0, cfg, bottom_problem="is offline")[:2] == ("unknown", False)


def test_assess_door_is_unchanged_for_two_contacts():
    assert G.assess_door(True, True, 0, {})[:2] == ("unknown", False)
    assert G.assess_door(True, False, 0, {}) == ("closed", True, "")
    assert G.assess_door(False, True, 0, {}) == ("open", True, "")
    assert G.assess_door(False, False, 999, {}) == ("stuck", True, "")


@pytest.mark.parametrize("value, closed", [
    (True, False), (False, True), ("true", False), ("False", True),
    ("on", False), ("off", True), (1, False), (0, True),
    (2, None), (45.0, None), (3.5, None), ("12.5", None), (None, None), ("", None),
])
def test_a_tilt_reading_is_closed_only_when_it_is_a_plain_flag(value, closed):
    assert G.tilt_closed(value) is closed


def test_position_source():
    assert G.position_source("open", {}) == "sensors"
    assert G.position_source("closed", {}) == "sensors"
    one = {"sensorArrangement": "closedOnly"}
    assert G.position_source("open", one) == "timer"
    assert G.position_source("closed", one) == "sensor"
    assert G.position_source("moving", one) == "sensor"
    assert G.position_source("unknown", one) == "sensor"


def test_the_pre_close_settings_read_safely():
    assert G.pre_close_active({}) is False
    assert G.pre_close_active({"preCloseActionGroupId": "0"}) is False
    assert G.pre_close_active({"preCloseActionGroupId": "", "preCloseWaitSeconds": ""}) is False
    assert G.pre_close_active({"preCloseActionGroupId": "55"}) is True
    assert G.pre_close_active({"preCloseWaitSeconds": "5"}) is True
    assert G.pre_close_wait({"preCloseWaitSeconds": "abc"}) == 0
    assert G.pre_close_wait({"preCloseWaitSeconds": "-3"}) == 0
    assert G.pre_close_wait({"preCloseWaitSeconds": "9999"}) == G.PRE_CLOSE_MAX_SECONDS
    assert G.pre_close_group({"preCloseActionGroupId": "0"}) == ""
    assert G.pre_close_group({"preCloseActionGroupId": "55"}) == "55"


def test_clean_pickers_clears_the_action_group_none():
    out = G.clean_pickers({"preCloseActionGroupId": "0", "relayId": "9"})
    assert out["preCloseActionGroupId"] == "" and out["relayId"] == "9"


def test_validation_of_the_new_fields():
    assert G.validate_door_config({}) == {}
    assert G.validate_door_config({"sensorArrangement": "closedOnly",
                                   "singleSensorTravelSeconds": "25",
                                   "preCloseWaitSeconds": "10"}) == {}
    bad = G.validate_door_config({"sensorArrangement": "two2",
                                  "singleSensorTravelSeconds": "2",
                                  "preCloseWaitSeconds": "61"})
    assert set(bad) == {"sensorArrangement", "singleSensorTravelSeconds", "preCloseWaitSeconds"}
    assert "singleSensorTravelSeconds" in G.validate_door_config(
        {"singleSensorTravelSeconds": "abc"})
    assert "preCloseWaitSeconds" in G.validate_door_config({"preCloseWaitSeconds": "-1"})


def test_the_same_device_for_both_contacts_is_only_an_error_for_two_contacts():
    both = {"bottomContactId": "5", "topContactId": "5"}
    assert "topContactId" in G.validate_door_config(both)
    assert G.validate_door_config(dict(both, sensorArrangement="closedOnly")) == {}


# ── a one-sensor door in the plugin ────────────────────────────────────

def test_a_one_sensor_door_reads_closed_from_its_sensor(plugin):
    p, ind, door, _ = plugin
    _single(door)
    _set_contacts(ind, True, True)           # the top contact is not part of this door
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    assert door.states["positionSource"] == "sensor"
    assert door.states["sensorsHealthy"] is True


def test_a_one_sensor_door_runs_closed_moving_open_closed(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _single(door, singleSensorTravelSeconds="20")
    p.startup()
    _listen(p, "doorOpened", "doorClosed", "doorStartedOpening")
    p.deviceStartComm(door)

    ind.devices[101].states["contact"] = False
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"
    assert door.states["positionSource"] == "sensor"
    assert "doorStartedOpening" in _fired(ind)

    clock.advance(15)
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"          # still inside the travel time

    clock.advance(10)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert door.states["isOpen"] is True
    assert door.states["positionSource"] == "timer"
    assert "doorOpened" in _fired(ind)
    assert door.states["lastOpened"]

    # And it stays open: the travel clock is cleared once open, and a door that
    # fell back to "moving" every tick would fire Started Moving again and again.
    ind.commands.clear()
    for _ in range(5):
        clock.advance(7)
        p._evaluate(door.id)
        assert door.states["doorState"] == "open"
    assert _fired(ind) == []

    ind.devices[101].states["contact"] = True
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert door.states["positionSource"] == "sensor"
    assert "doorClosed" in _fired(ind)


def test_a_one_sensor_door_does_not_record_the_timer_as_travel_time(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _single(door)
    p.startup()
    p.deviceStartComm(door)
    ind.devices[101].states["contact"] = False
    p._evaluate(door.id)
    clock.advance(30)
    p._evaluate(door.id)
    ind.devices[101].states["contact"] = True
    p._evaluate(door.id)
    assert door.states.get("travelSeconds") in (None, 0), \
        "a one-sensor door has no measured travel, only the setting"


def test_a_restart_with_a_one_sensor_door_open_reads_open_at_once(plugin):
    p, ind, door, _ = plugin
    _single(door)
    ind.devices[101].states["contact"] = False
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "open"
    assert door.states["positionSource"] == "timer"


def test_a_one_sensor_door_is_never_stuck_and_still_raises_the_left_open_alarm(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _single(door, firstAlertMinutes="15", escalateAfterMinutes="45")
    p.startup()
    _listen(p, "doorStuck", "doorLeftOpen")
    p.deviceStartComm(door)
    ind.devices[101].states["contact"] = False
    p._evaluate(door.id)
    for _ in range(18):
        clock.advance(60)
        p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert "doorStuck" not in _fired(ind)
    assert "doorLeftOpen" in _fired(ind)
    assert door.states["alertLevel"] >= 1


def test_the_top_contact_is_not_watched_on_a_one_sensor_door(plugin):
    p, ind, door, _ = plugin
    _single(door)
    p.startup()
    p.deviceStartComm(door)
    assert 101 in p._watched and p._watched[101] == {door.id}
    assert not p._watched.get(102)


def test_a_two_contact_door_still_watches_both(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    assert p._watched[101] == {door.id} and p._watched[102] == {door.id}
    assert door.states["positionSource"] == "sensors"


def test_a_one_sensor_door_with_a_dead_sensor_is_unknown_and_says_why(plugin):
    p, ind, door, _ = plugin
    _single(door)
    ind.devices[101].errorState = "offline"
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "closed-end sensor" in door.states["sensorProblem"]
    assert any("is offline" in m for m in said["warning"])


def test_a_press_from_an_inferred_open_door_is_not_given_the_15_second_check(plugin, monkeypatch):
    """A one-sensor door shown as open cannot be seen leaving that end, so the
    15 second 'did not move' check would blame a door still on its way down.
    The press starts the door's travel time instead (test_audit_1140_fixes.py)."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _single(door)
    ind.devices[101].states["contact"] = False
    _live(p)
    _listen(p, "doorDidNotMove")
    p.deviceStartComm(door)
    assert door.states["doorState"] == "open"
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert ("on", 103) in ind.commands                  # the press went
    assert p.doors[door.id].get("press_check") is None
    clock.advance(G.PRESS_CONFIRM_SECONDS + 1)          # 16 s: inside the 20 s travel time
    p._evaluate(door.id)
    assert door.states["doorState"] == "closing"
    assert "doorDidNotMove" not in _fired(ind)


def test_a_press_from_a_closed_one_sensor_door_is_still_checked(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _single(door)
    _live(p)
    _listen(p, "doorDidNotMove")
    p.deviceStartComm(door)
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    clock.advance(G.PRESS_CONFIRM_SECONDS + 1)
    p._evaluate(door.id)                                # the sensor never let go
    assert "doorDidNotMove" in _fired(ind)


def test_the_one_sensor_arrangement_logs_one_not_yet_proven_line(plugin):
    p, ind, door, _ = plugin
    _single(door)
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    p.deviceStartComm(door)                               # a restart of the device
    lines = [m for m in said["info"] if "not been proven" in m]
    assert len(lines) == 1, said["info"]
    assert "closed-end contact" in lines[0] and "report it" in lines[0]


def test_a_two_contact_door_logs_no_not_yet_proven_line(plugin):
    p, ind, door, _ = plugin
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    assert not [m for m in said["info"] if "proven" in m]


# ── a tilt sensor ──────────────────────────────────────────────────────

def _tilt_door(ind, door, states):
    ind.devices[101].states.clear()
    ind.devices[101].states.update(states)
    _single(door, "tilt")


def test_a_tilt_sensor_reads_closed_when_not_tilted(plugin):
    p, ind, door, _ = plugin
    _tilt_door(ind, door, {"tilt": False})
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"


def test_a_tilted_door_reads_open_after_the_travel_time(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _tilt_door(ind, door, {"tilted": False})
    p.startup()
    p.deviceStartComm(door)
    ind.devices[101].states["tilted"] = "true"
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"
    clock.advance(21)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"


def test_a_tilt_sensor_that_also_has_a_contact_state_is_read_as_a_contact(plugin):
    p, ind, door, _ = plugin
    _tilt_door(ind, door, {"contact": True, "tilt": True})   # tilt ignored: contact wins
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"


def test_a_tilt_angle_is_not_a_reading(plugin):
    p, ind, door, _ = plugin
    _tilt_door(ind, door, {"tilt": 2})
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown", \
        "an angle of 2 degrees must not be taken as 'tilted' (or 'upright')"
    assert door.states["sensorsHealthy"] is True


def test_a_tilt_sensor_with_none_of_the_states_says_so(plugin):
    p, ind, door, _ = plugin
    _tilt_door(ind, door, {"battery": 90})
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert "no 'contact', 'tilt' or 'tilted' state" in door.states["sensorProblem"]


def test_the_setup_test_checks_a_tilt_sensor_and_skips_the_top_contact(plugin, monkeypatch):
    p, ind, door, mod = plugin
    monkeypatch.setattr(mod, "log_startup_banner", None)
    _tilt_door(ind, door, {"battery": 90})
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    p.menuTestSetup()
    text = " | ".join(said["info"] + said["error"])
    assert "FAIL  tilt sensor" in text
    assert "top contact" not in text


# ── the pre-close warning ──────────────────────────────────────────────
#
# The wait is not slept on the action's thread (that held up every other door
# and every contact change for up to a minute). The action writes the close
# down with the time it is due, and the tick thread presses when it comes. So
# these tests move a clock and run the tick's two steps by hand (_tick), and
# two of them go through runConcurrentThread itself.

class _Warning:
    """A fake action group that records when it ran."""

    def __init__(self, ind, gid=55, name="Garage Beeper", fail=False):
        self.ran = []
        ind.actionGroups = {gid: types.SimpleNamespace(id=gid, name=name)}
        self.fail = fail

        def execute(i):
            if self.fail:
                raise RuntimeError("no such group")
            self.ran.append(i)
            ind.commands.append(("group", i))
        ind.actionGroup = types.SimpleNamespace(execute=execute)


def _open_door(ind):
    _set_contacts(ind, False, True)


def _sleeps(p, during=None):
    """Replace the plugin's sleep with a recorder; `during` runs inside each sleep."""
    waits = []

    def fake(seconds):
        waits.append(seconds)
        if during:
            during()
    p.sleep = fake
    return waits


def _close_action(p, door):
    p.actionCloseDoor(types.SimpleNamespace(deviceId=door.id, props={}))


def _tick(p, door):
    """What the tick thread does for one door: read it, then press a close that is due."""
    p._evaluate(door.id)
    for dev_id in list(p._pending_close):
        p._close_when_due(dev_id)


def _order(ind):
    """The group run and the relay presses, in the order they happened."""
    return [c[0] + str(c[1]) for c in ind.commands if c[0] in ("group", "on")]


def test_with_nothing_set_a_close_presses_at_once(plugin):
    p, ind, door, _ = plugin
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    waits = _sleeps(p)
    ind.commands.clear()
    _close_action(p, door)
    assert ("on", 103) in ind.commands
    assert [w for w in waits if w > 1.5] == []         # only the pulse itself sleeps
    assert p._pending_close == {}


def test_a_close_runs_the_group_waits_then_presses(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="7")
    warn = _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    waits = _sleeps(p)
    ind.commands.clear()
    _close_action(p, door)
    assert warn.ran == [55]
    assert _order(ind) == ["group55"], "the warning has run and nothing is pressed yet"
    assert waits == [], "the action came straight back: it slept for nothing"

    clock.advance(6.9)
    _tick(p, door)
    assert _order(ind) == ["group55"], "not pressed before the wait is up"

    clock.advance(0.2)
    _tick(p, door)
    assert _order(ind) == ["group55", "on103"], "the warning comes first, then the press"
    assert ("off", 103) in ind.commands
    assert p._pending_close == {}

    clock.advance(30)
    _tick(p, door)
    assert _order(ind) == ["group55", "on103"], "one close asked for is one press"


def test_the_action_does_not_hold_up_another_door_during_the_wait(plugin, monkeypatch):
    """Indigo runs a plugin's actions and device updates on one thread. Until
    the wait was moved to the tick, a 60 second wait on one door held up a
    press on any other door, and every contact change, for a minute."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="60")
    _Warning(ind)
    from test_plugin_smoke import FakeDevice
    ind.devices.add(FakeDevice(111, "Bottom 2", {"contact": True}))
    ind.devices.add(FakeDevice(112, "Top 2", {"contact": False}))
    ind.devices.add(FakeDevice(113, "Relay 2", {"onOffState": False}))
    other = FakeDevice(2, "Side Door", plugin_id=door.pluginId,
                       props={"bottomContactId": "111", "topContactId": "112",
                              "relayId": "113"})
    ind.devices.add(other)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    p.deviceStartComm(other)
    waits = _sleeps(p)
    ind.commands.clear()

    _close_action(p, door)                             # 60 s of warning begins
    p.actionOpenDoor(types.SimpleNamespace(deviceId=other.id, props={}))
    assert ("on", 113) in ind.commands, "the other door was pressed at once"
    assert ("on", 103) not in ind.commands
    assert [w for w in waits if w > 1.5] == [], "nothing slept for the wait"

    # And a contact change on the other door is handled while the first waits.
    ind.devices[111].states["contact"] = False
    p.deviceUpdated(ind.devices[111], ind.devices[111])
    assert other.states["doorState"] == "opening"

    clock.advance(60)
    _tick(p, door)
    assert ("on", 103) in ind.commands


def test_the_real_tick_presses_a_waiting_close_when_it_is_due(plugin, monkeypatch):
    """Through runConcurrentThread itself, not the two steps by hand."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="3")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)
    pressed_at = []
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if ("on", 103) in ind.commands and not pressed_at:
            pressed_at.append(clock.t)
        if len(slept) > 12:
            raise p.StopThread()
        clock.advance(seconds)
    p.sleep = sleep
    start = clock.t
    p.runConcurrentThread()
    assert pressed_at, "the tick never pressed the waiting close"
    assert 3 <= pressed_at[0] - start <= 3 + mod.TICK_SECONDS
    assert _order(ind) == ["group55", "on103"]


def test_the_real_tick_presses_on_time_when_the_close_falls_between_two_ticks(plugin, monkeypatch):
    """Asked for half a second after a tick, so the due time falls half-way
    through a later one. The tick cuts that sleep short and presses on time,
    not half a second late."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="3")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)
    asked = clock.t
    clock.advance(0.5)                                  # the tick thread's next pass
    pressed_at = []
    slept = []

    def sleep(seconds):
        if ("on", 103) in ind.commands and not pressed_at:
            pressed_at.append(clock.t)
        slept.append(seconds)
        if len(slept) > 8:
            raise p.StopThread()
        clock.advance(seconds)
    p.sleep = sleep
    p.runConcurrentThread()
    assert pressed_at and abs((pressed_at[0] - asked) - 3.0) < 0.01, pressed_at
    assert any(abs(sec - 0.5) < 0.01 for sec in slept), slept
    assert slept[-1] == mod.TICK_SECONDS, "back to the plain tick once nothing is waiting"


def test_two_real_threads_the_action_returns_and_the_tick_presses(plugin):
    """No fake clock and no fake sleep: the tick runs on its own thread, as it
    does under Indigo, and the action is called from this one."""
    import threading
    import time as real_time
    p, ind, door, mod = plugin
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="1",
                            pulseMilliseconds="50")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    stop = threading.Event()

    def sleep(seconds):
        if stop.wait(seconds):
            raise p.StopThread()
    p.sleep = sleep
    ind.commands.clear()
    tick = threading.Thread(target=p.runConcurrentThread, daemon=True)
    tick.start()
    try:
        began = real_time.time()
        _close_action(p, door)
        returned = real_time.time() - began
        assert returned < 0.5, f"the action took {returned:.2f} s to come back"
        assert _order(ind) == ["group55"]
        pressed = None
        while real_time.time() - began < 5:
            if ("on", 103) in ind.commands:
                pressed = real_time.time() - began
                break
            real_time.sleep(0.01)
    finally:
        stop.set()
        tick.join(timeout=5)
    assert not tick.is_alive()
    assert pressed is not None, "the tick thread never pressed the waiting close"
    assert 0.95 <= pressed <= 2.5, f"pressed {pressed:.2f} s after a 1 s wait"
    assert _order(ind) == ["group55", "on103"]


def test_a_door_whose_tick_is_failing_still_has_its_waiting_close_dropped(plugin, monkeypatch):
    """The due close is looked at apart from the door's own pass, so a pass
    that fails every time cannot leave a close waiting for ever, unsaid, with
    the tick spinning at its shortest sleep."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="3")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)

    def broken(_dev_id, initial=False):
        raise RuntimeError("the door cannot be read")
    monkeypatch.setattr(p, "_evaluate", broken)
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) > 8:
            raise p.StopThread()
        clock.advance(seconds)
    p.sleep = sleep
    said = _said(p)
    p.runConcurrentThread()
    assert ("on", 103) not in ind.commands
    assert any("could not be read again" in m for m in said["warning"])
    assert not any("was stopping" in m for m in said["warning"]), "it was dropped when due"
    assert slept[-3:] == [mod.TICK_SECONDS] * 3, slept


def test_a_fault_in_the_due_close_does_not_stop_the_tick(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="3")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    _close_action(p, door)
    looked = []

    def broken(dev_id):
        looked.append(dev_id)
        raise RuntimeError("boom")
    monkeypatch.setattr(p, "_close_when_due", broken)
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) > 4:
            raise p.StopThread()
        clock.advance(seconds)
    p.sleep = sleep
    said = _said(p)
    p.runConcurrentThread()
    assert len(looked) == 5, "the loop went on, pass after pass"
    assert sum("A close after its warning failed" in m for m in said["error"]) == 1


def test_the_tick_sleeps_less_when_a_close_falls_due_inside_it(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="3")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    assert p._tick_sleep() == mod.TICK_SECONDS         # nothing waiting
    _close_action(p, door)
    assert p._tick_sleep() == mod.TICK_SECONDS         # due in 3 s: a full tick
    clock.advance(2.6)
    assert 0.39 < p._tick_sleep() < 0.41               # due in 0.4 s
    clock.advance(5)
    assert p._tick_sleep() == 0.05                     # overdue: at once, never 0


def test_a_wait_alone_delays_without_a_group(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="3")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)
    assert ("on", 103) not in ind.commands
    clock.advance(3)
    _tick(p, door)
    assert ("on", 103) in ind.commands


def test_a_group_alone_runs_and_presses_straight_after(plugin):
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55")
    warn = _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    waits = _sleeps(p)
    ind.commands.clear()
    _close_action(p, door)
    assert warn.ran == [55] and ("on", 103) in ind.commands
    assert [w for w in waits if w > 1.5] == []
    assert p._pending_close == {}


def test_a_second_close_during_the_wait_neither_warns_nor_presses_again(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="10")
    warn = _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(4)
    _close_action(p, door)                             # HomeKit asking again
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert warn.ran == [55], "the sounder ran once"
    assert ("on", 103) not in ind.commands
    assert any("already due in 6 seconds" in m for m in said["info"])
    clock.advance(6)
    _tick(p, door)
    assert _order(ind) == ["group55", "on103"]
    clock.advance(20)
    _tick(p, door)
    assert _order(ind) == ["group55", "on103"], "the first due time stood, and one press"


def test_open_during_the_wait_cancels_the_close(plugin, monkeypatch):
    """Open is the last thing asked for, so the close that was waiting goes."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="10")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(3)
    p.actionOpenDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert p._pending_close == {}
    assert any("Open was asked for" in m and "not closed" in m for m in said["warning"])
    clock.advance(10)
    _tick(p, door)
    assert ("on", 103) not in ind.commands


def test_a_close_long_overdue_is_dropped_not_pressed_late(plugin, monkeypatch):
    """The tick thread held up, or the Mac asleep: a press a minute after the
    sounder stopped is a close with no warning."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(5 + mod.PRE_CLOSE_LATE_SECONDS + 1)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    assert p._pending_close == {}
    assert any("did not end when it should have" in m and "not closed" in m
               for m in said["warning"])


def test_a_close_a_little_late_is_still_pressed(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="5")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(5 + mod.PRE_CLOSE_LATE_SECONDS - 1)
    _tick(p, door)
    assert ("on", 103) in ind.commands


@pytest.mark.parametrize("step", [-3600, 3600])
def test_a_change_of_the_clock_neither_shortens_nor_stretches_the_wait(plugin, monkeypatch, step):
    """The wait is on the monotonic clock (1.14.0). Until then the Mac's clock
    put back an hour dropped the close, and put forward would have pressed it
    at once, before the warning had run its time."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="5")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.step(step)                                    # the time of day changes, nothing else
    _tick(p, door)
    assert ("on", 103) not in ind.commands, "not pressed before the wait is up"
    assert door.id in p._pending_close
    clock.advance(4.9)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    clock.advance(0.2)
    _tick(p, door)
    assert ("on", 103) in ind.commands, "pressed when the 5 s are up"
    assert not any("did not end when it should have" in m for m in said["warning"])


def test_a_tick_held_up_past_the_wait_still_drops_the_close(plugin, monkeypatch):
    """The Mac asleep, or the tick held up: long past due is not pressed."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="5")
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(5 + mod.PRE_CLOSE_LATE_SECONDS + 1)
    _tick(p, door)
    assert ("on", 103) not in ind.commands and p._pending_close == {}
    assert any("did not end when it should have" in m for m in said["warning"])


def test_the_door_is_not_pressed_if_somebody_closed_it_during_the_wait(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    _set_contacts(ind, True, False)                    # somebody shuts it
    clock.advance(5)
    _tick(p, door)
    assert door.states["doorState"] == "closed"
    assert ("on", 103) not in ind.commands, "a press now would open a closed door"
    assert any("already closed" in m for m in said["info"])
    assert p._pending_close == {}


def test_the_door_is_not_pressed_if_it_is_already_closing_after_the_wait(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(3)
    _set_contacts(ind, False, False)                   # the wall button: left the top
    _tick(p, door)
    clock.advance(2)
    _tick(p, door)
    assert door.states["doorState"] == "closing"
    assert ("on", 103) not in ind.commands, "a second press would stop or reverse the door"
    assert any("no longer open (it reads closing)" in m for m in said["warning"])


def test_the_door_is_not_pressed_if_its_sensors_dropped_out_during_the_wait(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    ind.devices[101].errorState = "offline"
    clock.advance(5)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    assert any("no longer open (it reads unknown)" in m for m in said["warning"])


def test_a_warning_that_cannot_run_stops_the_close_and_says_so(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind, fail=True)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    assert p._pending_close == {}, "nothing is left waiting to press later"
    clock.advance(5)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    assert any("not closing" in m and "could not be run" in m for m in said["error"])


def test_a_deleted_action_group_stops_the_close(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="99", preCloseWaitSeconds="5")
    _Warning(ind, gid=55)                              # group 99 does not exist
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    clock.advance(5)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    assert any("not closing" in m for m in said["error"])


def test_pulse_relay_never_waits_or_warns(plugin):
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    warn = _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    p.actionPulseRelay(types.SimpleNamespace(deviceId=door.id, props={}))
    assert ("on", 103) in ind.commands
    assert warn.ran == [] and p._pending_close == {}


def test_opening_never_waits_or_warns(plugin):
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    warn = _Warning(ind)
    _live(p)
    p.deviceStartComm(door)                             # closed
    ind.commands.clear()
    p.actionOpenDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert ("on", 103) in ind.commands
    assert warn.ran == [] and p._pending_close == {}


def test_a_toggle_from_an_open_door_is_warned(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="4")
    warn = _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert warn.ran == [55] and _order(ind) == ["group55"]
    clock.advance(4)
    _tick(p, door)
    assert _order(ind) == ["group55", "on103"]
    assert door.states["lastOperatedBy"] == "action:toggle"


def test_a_toggle_from_a_closed_door_opens_it_without_a_warning(plugin):
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="4")
    warn = _Warning(ind)
    _live(p)
    p.deviceStartComm(door)                             # closed
    ind.commands.clear()
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert ("on", 103) in ind.commands
    assert warn.ran == [] and p._pending_close == {}


def test_a_toggle_gives_way_if_the_door_changed_during_the_wait(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="4")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    _set_contacts(ind, True, False)                    # shut by hand meanwhile
    clock.advance(4)
    _tick(p, door)
    assert ("on", 103) not in ind.commands
    assert any("not toggled after the warning" in m and "it reads closed" in m
               for m in said["warning"])


def test_shadow_mode_runs_no_warning_and_waits_for_nothing(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    warn = _Warning(ind)
    _open_door(ind)
    p.startup()                                         # shadow mode is on by default
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close_action(p, door)
    assert warn.ran == [] and p._pending_close == {}
    clock.advance(5)
    _tick(p, door)
    assert [c for c in ind.commands if c[0] in ("on", "off", "group")] == []
    assert any("would run the pre-close warning" in m for m in said["info"])


def test_shadow_mode_switched_on_during_the_wait_does_not_press(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)
    p.pluginPrefs["shadowMode"] = True
    clock.advance(5)
    _tick(p, door)
    assert ("on", 103) not in ind.commands


def test_the_plugin_stopping_during_the_wait_does_not_press(plugin, monkeypatch):
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    _open_door(ind)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close_action(p, door)

    def stopping(_s):
        raise p.StopThread()
    p.sleep = stopping
    said = _said(p)
    p.runConcurrentThread()                             # Indigo stops the thread
    assert ("on", 103) not in ind.commands
    assert p._pending_close == {}
    assert any("was stopping" in m and "not closed" in m for m in said["warning"])


def test_a_close_that_changes_nothing_is_still_refused_before_any_warning(plugin):
    """An already closed door is refused first, so no sounder goes off for
    a close that would not press anything."""
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    warn = _Warning(ind)
    _live(p)
    p.deviceStartComm(door)                             # closed
    waits = _sleeps(p)
    _close_action(p, door)
    assert warn.ran == [] and 5 not in waits


def test_the_pre_close_not_yet_proven_line_is_logged_once(plugin):
    p, ind, door, _ = plugin
    door.pluginProps.update(preCloseActionGroupId="55")
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    p.deviceStartComm(door)
    assert len([m for m in said["info"] if "pre-close warning" in m]) == 1


def test_the_setup_test_names_the_warning_and_a_missing_group(plugin, monkeypatch):
    p, ind, door, mod = plugin
    monkeypatch.setattr(mod, "log_startup_banner", None)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds="5")
    _Warning(ind)
    p.startup()
    said = _said(p)
    p.deviceStartComm(door)
    p.menuTestSetup()
    assert any("PASS  pre-close warning" in m and "Garage Beeper" in m for m in said["info"])
    door.pluginProps["preCloseActionGroupId"] = "99"
    p.deviceStartComm(door)
    said = _said(p)
    p.menuTestSetup()
    assert any("FAIL  pre-close warning" in m for m in said["error"])


def test_the_action_group_list_offers_none_first(plugin):
    p, ind, door, _ = plugin
    ind.actionGroups = type(ind.devices)()
    ind.actionGroups.add(types.SimpleNamespace(id=7, name="Beeper"))
    ind.actionGroups.add(types.SimpleNamespace(id=8, name="Alarm"))
    items = p.getActionGroupList()
    assert items[0] == (G.NONE_PICKED, "- none -")
    assert [n for _, n in items[1:]] == ["Alarm", "Beeper"]
