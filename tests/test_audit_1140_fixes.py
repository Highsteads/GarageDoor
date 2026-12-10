#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_audit_1140_fixes.py
# Description: Tests for the faults the independent audit of 1.14.0 found
#              before it was released: a one-sensor door pressed twice
#              mid-travel (F1), the pre-close wait holding up the plugin's one
#              callback thread (F2, mostly in test_wave2_sensors_and_warning),
#              a one-sensor door reading "closing" after a sensor outage (F3),
#              the re-check before a delayed press (F4), and two guards no test
#              held (F5).
# Author:      CliveS & Claude Fable 5.2
# Date:        10-12-2026
# Version:     1.0
#
# WHERE THE FIXTURES COME FROM. No door here has one sensor and no house here
# has a pre-close sounder, so nothing below is a recording: each sequence is
# the one the audit wrote down for the fault, driven through the stubbed-Indigo
# `plugin` fixture (door 1, bottom contact 101, top contact 102, relay 103).
# The tests prove the plugin's own logic, not any door. The relay is only ever
# pressed in a fake.

import logging
import sys
import types
from pathlib import Path

import pytest

from conftest import SRC

sys.path.insert(0, SRC)
import garage_logic as G  # noqa: E402
from test_deep_review_gd2 import _Clock, _fired, _listen, _live, _said
from test_deep_review_gd2 import _set_contacts
from test_plugin_smoke import FakeDevice

REPO = Path(__file__).resolve().parent.parent

EVENTS = ("doorOpened", "doorClosed", "doorStartedMoving", "doorStartedOpening",
          "doorStartedClosing", "doorDidNotMove", "doorStuck", "sensorFault")


@pytest.fixture(autouse=True)
def _logger_put_back():
    yield
    shared = logging.getLogger("garagedoor.test")
    for name in ("warning", "info", "error", "debug"):
        shared.__dict__.pop(name, None)


def _presses(ind):
    return [c for c in ind.commands if c == ("on", 103)]


def _act(p, door, name):
    getattr(p, name)(types.SimpleNamespace(deviceId=door.id, props={}))


def _close(p, door):
    _act(p, door, "actionCloseDoor")


def _open(p, door):
    _act(p, door, "actionOpenDoor")


def _run(p, door, clock, seconds):
    """The tick, once a second, for this many seconds."""
    for _ in range(int(seconds)):
        clock.advance(1)
        p._evaluate(door.id)
        for dev_id in list(p._pending_close):
            p._close_when_due(dev_id)


def _one_sensor_open(plugin, monkeypatch, **props):
    """A live one-sensor door that is open (worked out from the clock)."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps["sensorArrangement"] = "closedOnly"
    door.pluginProps["singleSensorTravelSeconds"] = "20"
    door.pluginProps.update(props)
    ind.devices[101].states["contact"] = False
    _live(p)
    _listen(p, *EVENTS)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "open" and door.states["positionSource"] == "timer"
    ind.commands.clear()
    return p, ind, door, mod, clock


def _one_sensor_closed(plugin, monkeypatch, **props):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps["sensorArrangement"] = "closedOnly"
    door.pluginProps["singleSensorTravelSeconds"] = "20"
    door.pluginProps.update(props)
    _live(p)
    _listen(p, *EVENTS)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    ind.commands.clear()
    return p, ind, door, mod, clock


class _Group:
    def __init__(self, ind, gid=55):
        self.ran = []
        ind.actionGroups = {gid: types.SimpleNamespace(id=gid, name="Garage Beeper")}
        ind.actionGroup = types.SimpleNamespace(execute=lambda i: self.ran.append(i))


def _plugins(ind, **running):
    """Say which contact-owning plugins are running, by plugin id."""
    class Info:
        def __init__(self, pid):
            self.pid = pid

        def isInstalled(self):
            return True

        def isRunning(self):
            return running.get(self.pid.replace(".", "_"), True)

    ind.server.getPlugin = lambda pid: Info(pid)


# ── F1: one press per command on a one-sensor door ──────────────────────

def test_a_second_close_a_few_seconds_later_does_not_press_again(plugin, monkeypatch):
    """The audit's sequence. The door read "open" all the way down, so a Close
    asked for again 6 s later (HomeKit retrying, a second tap) pressed the
    button a second time and stopped or reversed a door that was closing."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    said = _said(p)
    _close(p, door)                                     # press 1: the door starts down
    _run(p, door, clock, 6)
    assert door.states["doorState"] == "closing"
    assert door.states["direction"] == "closing"
    assert door.states["positionSource"] == "timer", "worked out from the press, not seen"
    _close(p, door)                                     # the retry
    assert len(_presses(ind)) == 1
    assert any("already closing" in m for m in said["info"])
    assert "doorStartedClosing" in _fired(ind) and "doorStartedMoving" in _fired(ind)

    _run(p, door, clock, 5)
    ind.devices[101].states["contact"] = True           # it arrives, 11 s after the press
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert door.states["positionSource"] == "sensor"
    assert "doorClosed" in _fired(ind)
    assert "doorDidNotMove" not in _fired(ind)
    assert p._single_press == {}


@pytest.mark.parametrize("gap", [0, 1, 6, 19])
def test_no_second_press_at_any_point_in_the_travel_time(plugin, monkeypatch, gap):
    """With the repeat-press window switched off and no tick in between, so
    nothing but the travelling state itself stands in the way."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch,
                                                operationDebounceSeconds="0")
    _close(p, door)
    clock.advance(gap)                                  # no tick has run since the press
    _close(p, door)
    assert len(_presses(ind)) == 1, f"a second Close {gap} s after the first pressed again"


def test_a_close_that_never_arrives_is_reported_and_the_next_close_is_free(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    opened_before = door.states.get("lastOpened")
    said = _said(p)
    _close(p, door)
    _run(p, door, clock, 20)
    assert door.states["doorState"] == "closing", "still inside the travel time"
    _run(p, door, clock, 2)
    assert door.states["doorState"] == "open"
    assert door.states["positionSource"] == "timer"
    assert _fired(ind).count("doorDidNotMove") == 1
    assert "doorOpened" not in _fired(ind), "nobody saw the door stop being open"
    assert door.states.get("lastOpened") == opened_before
    warned = [m for m in said["warning"] if "has not reached its closed end" in m]
    assert len(warned) == 1 and "action:close" in warned[0]

    _run(p, door, clock, 30)
    assert _fired(ind).count("doorDidNotMove") == 1, "said once"
    _close(p, door)                                     # travel is over: a new command
    assert len(_presses(ind)) == 2


def test_a_close_that_never_arrives_is_reported_even_if_no_tick_saw_it_travel(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    clock.advance(40)                                   # the tick was held up throughout
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert _fired(ind).count("doorDidNotMove") == 1


def test_open_during_a_close_presses_once_then_nothing_more_until_travel_ends(plugin, monkeypatch):
    """A door heading the other way is still pressed, as on a two-contact door.
    After that press nothing says which way it is going, so it reads "moving"
    and neither Open nor Close presses again until the travel time is up."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    said = _said(p)
    _close(p, door)
    _run(p, door, clock, 6)
    _open(p, door)                                      # changed their mind: press 2
    assert len(_presses(ind)) == 2
    _run(p, door, clock, 6)
    assert door.states["doorState"] == "moving" and door.states["direction"] == "none"
    assert door.states["positionSource"] == "timer"
    _open(p, door)
    _close(p, door)
    assert len(_presses(ind)) == 2, "no third press on a door moving who knows which way"
    assert sum("has not seen which way" in m for m in said["warning"]) == 2

    _run(p, door, clock, 16)                            # 22 s after press 2
    assert door.states["doorState"] == "open"
    assert "doorOpened" in _fired(ind)
    assert "doorDidNotMove" not in _fired(ind), "a press mid-travel may only have stopped it"


def test_a_close_while_the_sensor_saw_it_opening_presses_once(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_closed(plugin, monkeypatch)
    ind.devices[101].states["contact"] = False          # opened from the wall button
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"
    _run(p, door, clock, 8)
    _close(p, door)                                     # heading the other way: pressed
    assert len(_presses(ind)) == 1
    _run(p, door, clock, 6)
    assert door.states["doorState"] == "moving"
    _close(p, door)
    assert len(_presses(ind)) == 1
    ind.devices[101].states["contact"] = True           # it came back down
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed" and p._single_press == {}


def test_toggle_and_pulse_are_still_a_deliberate_press(plugin, monkeypatch):
    """Toggle and Pulse Relay press whatever the door is doing: that is what
    they are for. Each such press starts the travel time again."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    _run(p, door, clock, 6)
    _act(p, door, "actionToggleDoor")
    assert len(_presses(ind)) == 2
    _run(p, door, clock, 6)
    _act(p, door, "actionPulseRelay")
    assert len(_presses(ind)) == 3
    _run(p, door, clock, 19)
    assert door.states["doorState"] == "moving", "19 s after the last press, not the first"
    _run(p, door, clock, 3)
    assert door.states["doorState"] == "open"


def test_a_raw_press_straight_after_a_close_is_read_as_a_press_mid_travel(plugin, monkeypatch):
    """Pulse Relay in the same second as a Close, before any tick. The door is
    already on its way down, so the second press may have stopped or reversed
    it: "moving", not a fresh "closing" with a false Did Not Move to follow."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch,
                                                operationDebounceSeconds="0")
    _close(p, door)
    _act(p, door, "actionPulseRelay")                   # no tick has run since the Close
    assert len(_presses(ind)) == 2
    assert p._single_press[door.id]["from"] == "moving"
    _run(p, door, clock, 3)
    assert door.states["doorState"] == "moving" and door.states["direction"] == "none"
    _run(p, door, clock, 20)
    assert door.states["doorState"] == "open"
    assert "doorDidNotMove" not in _fired(ind)


@pytest.mark.parametrize("back, want", [(2, "closing"), (3600, "open")])
def test_a_clock_put_back_during_a_press_travel_time(plugin, monkeypatch, back, want):
    """Put back a second or two, the travel time carries on. Put back an hour,
    it is over at once, where it would otherwise read "closing" for the hour
    and turn every Close away."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    _run(p, door, clock, 5)
    clock.advance(-back)
    p._evaluate(door.id)
    assert door.states["doorState"] == want


def test_a_close_that_falls_short_puts_the_lamps_back_to_open(plugin, monkeypatch):
    """The signal lamp went to its moving colour when the press set the door
    closing. Back at open with no Door Opened, it must not be left there."""
    p, ind, door, mod = plugin
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": False}))
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch, hallLampId="301")
    _close(p, door)
    _run(p, door, clock, 2)
    assert door.states["doorState"] == "closing"
    moving = [c for c in ind.commands if len(c) > 1 and c[1] == 301]
    assert moving, "the lamp showed the door travelling"
    _run(p, door, clock, 17)
    ind.commands.clear()
    _run(p, door, clock, 3)
    assert door.states["doorState"] == "open"
    back = [c for c in ind.commands if len(c) > 1 and c[1] == 301]
    assert back and back != moving, f"the lamp was left on its moving colour: {back}"
    assert "doorOpened" not in _fired(ind)


def test_the_lateness_limit_is_the_15_seconds_the_guide_gives(plugin):
    _p, _ind, _door, mod = plugin
    assert mod.PRE_CLOSE_LATE_SECONDS == 15
    for page in ("docs/settings.md", "docs/changelog.md"):
        text = (REPO / page).read_text(encoding="utf-8")
        assert "within 15 seconds of the wait ending" in text, page


@pytest.mark.parametrize("action", ["actionCloseDoor", "actionOpenDoor",
                                    "actionToggleDoor", "actionPulseRelay"])
def test_a_two_contact_door_is_not_read_again_by_an_action(plugin, monkeypatch, action):
    """Only a one-sensor door is re-read before a press. A two-contact door
    acts on its last evaluation, exactly as it did in 1.13.4."""
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    _live(p)
    p.deviceStartComm(door)
    looked = []
    real = p._evaluate
    monkeypatch.setattr(p, "_evaluate",
                        lambda *a, **k: (looked.append(a), real(*a, **k))[1])
    _act(p, door, action)
    assert looked == []


def test_the_travel_time_of_a_press_outlives_a_device_restart(plugin, monkeypatch):
    """Saving the door's settings mid-travel restarts its device. The repeat
    window is kept across that (1.13.1), and so is the travelling state."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    _run(p, door, clock, 6)
    p.deviceStopComm(door)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "moving", "not 'open' at once, as a plain start would say"
    _close(p, door)
    _open(p, door)
    assert len(_presses(ind)) == 1
    _run(p, door, clock, 16)
    assert door.states["doorState"] == "open"
    assert _fired(ind).count("doorDidNotMove") == 1


def test_a_finished_close_does_not_shorten_the_next_opening(plugin, monkeypatch):
    """The press's record goes when the door arrives. Left behind, it made a
    door opened again a few seconds later read open at the old press's time."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    said = _said(p)
    _close(p, door)
    _run(p, door, clock, 8)
    ind.devices[101].states["contact"] = True
    p._evaluate(door.id)                                # closed, 8 s after the press
    _run(p, door, clock, 6)
    _open(p, door)                                      # 14 s after the first press
    clock.advance(1)
    ind.devices[101].states["contact"] = False
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"
    assert door.states["positionSource"] == "sensor"
    _run(p, door, clock, 15)                            # 30 s after the first press
    assert door.states["doorState"] == "opening", "its own 20 s, from when the sensor let go"
    _run(p, door, clock, 6)
    assert door.states["doorState"] == "open"
    assert "doorDidNotMove" not in _fired(ind)
    assert not [m for m in said["warning"] if "has not reached" in m]


def test_a_press_from_a_closed_one_sensor_door_keeps_the_15_second_check(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_closed(plugin, monkeypatch)
    _open(p, door)
    assert p._single_press == {}, "the sensor will see this door leave: no travel record"
    assert p.doors[door.id]["press_check"]["from"] == "closed"
    _open(p, door)                                      # still pending: refused
    assert len(_presses(ind)) == 1


def test_shadow_mode_and_a_failed_press_start_no_travel_time(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    p.pluginPrefs["shadowMode"] = True
    _close(p, door)
    assert p._single_press == {} and _presses(ind) == []
    p.pluginPrefs["shadowMode"] = False

    def refuse(_i):
        raise RuntimeError("relay offline")
    monkeypatch.setattr(ind.device, "turnOn", refuse)
    _close(p, door)
    assert p._single_press == {}
    p._evaluate(door.id)
    assert door.states["doorState"] == "open", "the button was never pressed"


def test_a_two_contact_door_never_gets_a_travel_record(plugin, monkeypatch):
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    _set_contacts(ind, False, True)
    _live(p)
    p.deviceStartComm(door)
    _close(p, door)
    assert p._single_press == {}
    assert p.doors[door.id]["press_check"]["from"] == "open"
    assert door.states["doorState"] == "open", "a two-contact door moves when its contact says so"


def test_a_door_changed_back_to_two_contacts_drops_its_travel_record(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    assert door.id in p._single_press
    door.pluginProps["sensorArrangement"] = "two"
    p.deviceStopComm(door)
    p.deviceStartComm(door)
    assert p._single_press == {}


def test_position_source_says_timer_for_a_press_led_run():
    one = {"sensorArrangement": "closedOnly"}
    assert G.position_source("moving", one, timed=True) == "timer"
    assert G.position_source("moving", one) == "sensor"
    assert G.position_source("closed", one, timed=False) == "sensor"
    assert G.position_source("moving", {}, timed=True) == "sensors"


# ── F3: a one-sensor door after a sensor outage ─────────────────────────

def _outage(p, ind, door, clock, seconds=60):
    ind.devices[101].errorState = "offline"
    clock.advance(5)
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    ind.commands.clear()
    ind.devices[101].errorState = ""
    clock.advance(seconds)
    p._evaluate(door.id)


def test_an_open_door_is_open_again_at_once_after_an_outage_with_no_event(plugin, monkeypatch):
    """The audit's sequence: the door read "closing" for the travel time and
    then fired Door Opened, on a door nobody had touched."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    opened_before = door.states.get("lastOpened")
    seen = []
    real = door.updateStateOnServer

    def record(key, value, **kw):
        if key == "doorState":
            seen.append(value)
        real(key, value, **kw)
    door.updateStateOnServer = record
    _outage(p, ind, door, clock)
    assert door.states["doorState"] == "open"
    assert door.states["positionSource"] == "timer"
    _run(p, door, clock, 30)
    assert seen == ["unknown", "open"], "never 'closing' or 'moving' on the way back"
    assert [e for e in _fired(ind) if e != "sensorFault"] == []
    assert door.states.get("lastOpened") == opened_before


def test_a_closed_door_is_closed_again_after_an_outage_with_no_event(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_closed(plugin, monkeypatch)
    _outage(p, ind, door, clock)
    assert door.states["doorState"] == "closed"
    assert [e for e in _fired(ind) if e != "sensorFault"] == []


def test_a_door_opened_during_an_outage_reads_open_at_once_and_says_so_once(plugin, monkeypatch):
    """It was shut before the outage and is off its closed end after it. That
    is a real opening, reported as on a two-contact door, but the sensor's
    return says nothing about when it left, so there is no "opening" spell."""
    p, ind, door, mod, clock = _one_sensor_closed(plugin, monkeypatch)
    ind.devices[101].errorState = "offline"
    clock.advance(5)
    p._evaluate(door.id)
    ind.commands.clear()
    ind.devices[101].states["contact"] = False
    ind.devices[101].errorState = ""
    clock.advance(60)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    _run(p, door, clock, 30)
    fired = [e for e in _fired(ind) if e != "sensorFault"]
    assert fired == ["doorOpened"], fired


def test_a_door_shut_during_an_outage_reads_closed_and_says_so(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    ind.devices[101].errorState = "offline"
    clock.advance(5)
    p._evaluate(door.id)
    ind.commands.clear()
    ind.devices[101].states["contact"] = True
    ind.devices[101].errorState = ""
    clock.advance(60)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert [e for e in _fired(ind) if e != "sensorFault"] == ["doorClosed"]


def test_a_sensor_with_no_reading_yet_gives_open_at_once_when_it_first_reports(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps["sensorArrangement"] = "closedOnly"
    ind.devices[101].states["contact"] = None
    _live(p)
    _listen(p, *EVENTS)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    ind.devices[101].states["contact"] = False
    clock.advance(3)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"


def test_an_outage_inside_a_press_travel_time_does_not_free_a_second_press(plugin, monkeypatch):
    """The travel time of a press is counted from the press, whatever the
    sensor does meanwhile, so a blip cannot let Close press twice."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    _run(p, door, clock, 3)
    ind.devices[101].errorState = "offline"
    _run(p, door, clock, 3)
    assert door.states["doorState"] == "unknown"
    ind.devices[101].errorState = ""
    _run(p, door, clock, 2)
    assert door.states["doorState"] == "closing"
    _close(p, door)
    assert len(_presses(ind)) == 1


# ── F4: the look at the door before a delayed press ─────────────────────

def _waiting_close(plugin, monkeypatch, wait="20", **props):
    """A live two-contact door, open, with a Close waiting out its warning."""
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseActionGroupId="55", preCloseWaitSeconds=wait)
    door.pluginProps.update(props)
    _Group(ind)
    _set_contacts(ind, False, True)
    _live(p)
    p.deviceStartComm(door)
    ind.commands.clear()
    _close(p, door)
    assert door.id in p._pending_close and _presses(ind) == []
    return p, ind, door, mod, clock


def test_a_door_shut_and_opened_again_during_the_wait_is_not_pressed(plugin, monkeypatch):
    """The audit's sequence. Somebody shut the door and opened it again inside
    the wait. The plain Close check lets a door that is opening be pressed
    (heading the other way), so the delayed press stopped or reversed a door
    somebody had just opened."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch)
    said = _said(p)
    _set_contacts(ind, False, False)
    _run(p, door, clock, 3)                             # closing, by hand
    _set_contacts(ind, True, False)
    _run(p, door, clock, 3)                             # shut
    _set_contacts(ind, False, False)
    _run(p, door, clock, 14)                            # and on its way up as the wait ends
    assert door.states["doorState"] == "opening"
    assert p._pending_close == {}
    assert _presses(ind) == []
    assert any("no longer open (it reads opening)" in m for m in said["warning"])


@pytest.mark.parametrize("state, settled, reads", [
    ("moving", None, "moving"), ("moving", "closed", "opening"),
    ("moving", "open", "closing"), ("stuck", "open", "stuck"),
    ("unknown", "open", "unknown"), (None, None, "unknown")])
def test_only_an_open_door_gets_the_delayed_press(plugin, state, settled, reads):
    p, ind, door, mod = plugin
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    st = dict(p.doors[door.id], state=state, last_settled=settled)
    for toggle in (False, True):
        assert p._delayed_press_blocked(door, st, toggle) is True
    assert sum(f"(it reads {reads})" in m for m in said["warning"]) == 2
    open_st = dict(p.doors[door.id], state="open", last_settled="open")
    assert p._delayed_press_blocked(door, open_st, False) is False
    assert p._delayed_press_blocked(door, open_st, True) is False


def test_a_one_sensor_door_whose_sensor_now_reads_closed_is_not_pressed(plugin, monkeypatch):
    """The sensor is read afresh at the moment the wait ends, not taken from
    the last tick: a door that reached the sensor a moment ago is shut, and a
    press would open it again."""
    p, ind, door, mod, clock = _one_sensor_open(
        plugin, monkeypatch, preCloseActionGroupId="55", preCloseWaitSeconds="10")
    _Group(ind)
    said = _said(p)
    _close(p, door)
    assert door.id in p._pending_close
    _run(p, door, clock, 9)
    clock.advance(1)
    ind.devices[101].states["contact"] = True           # shut by hand, and no tick since
    assert p.doors[door.id]["state"] == "open", "the last tick still says open"
    p._close_when_due(door.id)
    assert _presses(ind) == []
    assert door.states["doorState"] == "closed"
    assert any("already closed" in m for m in said["info"])


def test_a_one_sensor_door_with_a_warning_closes_once_from_end_to_end(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(
        plugin, monkeypatch, preCloseActionGroupId="55", preCloseWaitSeconds="10")
    group = _Group(ind)
    _close(p, door)
    _run(p, door, clock, 4)
    _close(p, door)                                     # asked again during the wait
    _run(p, door, clock, 6)
    assert group.ran == [55] and len(_presses(ind)) == 1
    _run(p, door, clock, 1)
    assert door.states["doorState"] == "closing"
    _close(p, door)                                     # and again on its way down
    _run(p, door, clock, 8)
    ind.devices[101].states["contact"] = True
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert group.ran == [55] and len(_presses(ind)) == 1
    assert "doorDidNotMove" not in _fired(ind)


def test_a_one_sensor_door_set_travelling_during_the_wait_is_not_pressed(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(
        plugin, monkeypatch, preCloseActionGroupId="55", preCloseWaitSeconds="10")
    _Group(ind)
    said = _said(p)
    _close(p, door)
    _run(p, door, clock, 6)
    _act(p, door, "actionPulseRelay")                   # the raw press: it starts down now
    assert len(_presses(ind)) == 1
    _run(p, door, clock, 5)
    assert len(_presses(ind)) == 1, "the waiting close gave way"
    assert any("no longer open (it reads closing)" in m for m in said["warning"])


def test_a_delayed_press_gives_way_to_a_press_still_waiting_to_move_the_door(plugin, monkeypatch):
    """With the repeat window off, so only the press check stands in the way."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch, wait="10",
                                              operationDebounceSeconds="0")
    _run(p, door, clock, 6)
    _act(p, door, "actionPulseRelay")                   # pressed; the top contact still made
    assert len(_presses(ind)) == 1
    _run(p, door, clock, 5)
    assert door.states["doorState"] == "open"
    assert len(_presses(ind)) == 1


def test_a_delayed_press_is_refused_while_a_contact_plugin_is_stopped(plugin, monkeypatch):
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch, wait="10")
    said = _said(p)
    _plugins(ind, other_plugin=False)
    _run(p, door, clock, 11)
    assert _presses(ind) == []
    assert any("belongs to a plugin that is not running" in m for m in said["warning"])


def test_a_door_that_cannot_be_read_again_is_not_pressed(plugin, monkeypatch):
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch, wait="5")
    said = _said(p)
    clock.advance(5)

    def broken(_dev_id, initial=False):
        raise RuntimeError("no reading")
    monkeypatch.setattr(p, "_evaluate", broken)
    p._close_when_due(door.id)
    assert _presses(ind) == [] and p._pending_close == {}
    assert any("could not be read again" in m for m in said["warning"])


# ── F5: two guards that no test held ────────────────────────────────────

def test_a_device_restart_during_the_wait_drops_the_close(plugin, monkeypatch):
    """Saving the door's settings restarts its device, and the relay or the
    warning may be what was changed. The close that was waiting must not be
    pressed from what the door was told before. The door is still open here,
    so nothing but the restart stands in the way of the press."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch, wait="10")
    said = _said(p)
    _run(p, door, clock, 4)
    p.deviceStopComm(door)
    p.deviceStartComm(door)
    assert p._pending_close == {}
    assert any("device was stopped or restarted during the wait" in m and "not closed" in m
               for m in said["warning"])
    _run(p, door, clock, 10)
    assert door.states["doorState"] == "open"
    assert _presses(ind) == []


def test_the_due_close_reads_the_door_as_it_is_now(plugin, monkeypatch):
    """The entry the door had when Close was asked for is not kept: a press
    after the wait is decided from the door's current runtime entry."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch, wait="10")
    asked_with = p.doors[door.id]
    waiting = dict(p._pending_close[door.id])
    p.deviceStopComm(door)
    _set_contacts(ind, True, False)                     # shut by hand while it restarts
    p.deviceStartComm(door)
    assert p.doors[door.id] is not asked_with
    assert asked_with["state"] == "open", "the old entry still says open"
    p._pending_close[door.id] = waiting                 # as if the restart had not dropped it
    clock.advance(10)
    p._close_when_due(door.id)
    assert _presses(ind) == [], "pressed on the word of an entry that no longer exists"


def test_a_one_sensor_door_ignores_a_left_over_top_contact_whose_plugin_stopped(plugin, monkeypatch):
    """Changing a door from two contacts to one leaves the top contact's id in
    its settings. It plays no part, so its plugin being stopped must not stop
    Open and Close."""
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    ind.devices[102].pluginId = "dead.plugin"
    _plugins(ind, dead_plugin=False)
    door.pluginProps["sensorArrangement"] = "closedOnly"
    ind.devices[101].states["contact"] = False
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close(p, door)
    assert len(_presses(ind)) == 1
    assert not [m for m in said["warning"] if "not running" in m]


def test_a_two_contact_door_is_still_refused_for_that_top_contact(plugin, monkeypatch):
    """The same setup on a two-contact door, where the top contact does count:
    without this the test above would pass on a check that had stopped working."""
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    ind.devices[102].pluginId = "dead.plugin"
    _plugins(ind, dead_plugin=False)
    _set_contacts(ind, False, True)
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    _close(p, door)
    assert _presses(ind) == []
    assert any("top contact sensor" in m and "not running" in m for m in said["warning"])


def test_a_one_sensor_door_is_refused_when_its_own_sensor_plugin_stopped(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    said = _said(p)
    _plugins(ind, other_plugin=False)
    _close(p, door)
    assert _presses(ind) == []
    assert any("The closed-end sensor 'Bottom Contact' belongs to a plugin that is not running"
               in m for m in said["warning"])


# ── one press of a door at a time ───────────────────────────────────────

def test_a_press_from_another_thread_during_a_press_is_refused(plugin, monkeypatch):
    """A delayed close presses from the tick thread while an action may press
    from Indigo's callback thread. The second to arrive is turned away even
    with the repeat window off, and before the first has been recorded."""
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    door.pluginProps["operationDebounceSeconds"] = "0"
    _live(p)
    p.deviceStartComm(door)
    said = _said(p)
    ind.commands.clear()
    results = []
    real_on = ind.device.turnOn

    def on_then_the_other_thread_arrives(i):
        if not results:
            results.append(p._pulse(door, "the other thread"))
        real_on(i)
    monkeypatch.setattr(ind.device, "turnOn", on_then_the_other_thread_arrives)
    assert p._pulse(door, "first") is True
    assert results == [False]
    assert len(_presses(ind)) == 1
    assert any("another press of the door button is under way" in m for m in said["warning"])
    assert p._pressing == set()
    assert p._pulse(door, "later") is True, "the guard lets go when the press is over"


def test_the_press_guard_lets_go_after_a_press_that_failed(plugin, monkeypatch):
    p, ind, door, mod = plugin
    _live(p)
    p.deviceStartComm(door)
    calls = []

    def refuse(_i):
        calls.append(1)
        raise RuntimeError("relay offline")
    monkeypatch.setattr(ind.device, "turnOn", refuse)
    assert p._pulse(door, "one") is False
    assert p._pressing == set()
    assert p._pulse(door, "two") is False
    assert len(calls) == 2, "the second attempt reached the relay: it was not turned away"


def test_a_side_door_is_untouched_by_all_of_this(plugin, monkeypatch):
    """A second, two-contact door beside a one-sensor door with a waiting close."""
    p, ind, door, mod, clock = _one_sensor_open(
        plugin, monkeypatch, preCloseWaitSeconds="10")
    ind.devices.add(FakeDevice(111, "Bottom 2", {"contact": False}))
    ind.devices.add(FakeDevice(112, "Top 2", {"contact": True}))
    ind.devices.add(FakeDevice(113, "Relay 2", {"onOffState": False}))
    other = FakeDevice(2, "Side Door", plugin_id=door.pluginId,
                       props={"bottomContactId": "111", "topContactId": "112",
                              "relayId": "113"})
    ind.devices.add(other)
    p.deviceStartComm(other)
    _close(p, door)
    _close(p, other)
    assert ("on", 113) in ind.commands and _presses(ind) == []
    assert other.id not in p._pending_close and other.id not in p._single_press
    assert p.doors[other.id]["press_check"]["from"] == "open"
