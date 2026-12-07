#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_deep_review_gd1.py
# Description: Regression tests for the December 2026 deep review, batch GD1
#              (plugin 1.13.1): sensor outages, a stopped contact plugin, a
#              stuck door, the start-up race, the garage light at start, the
#              repeat-press window, a press cut short and the settings check.
# Author:      CliveS & Claude Opus 5.5
# Date:        07-12-2026
# Version:     1.0
#
# Uses the stubbed-Indigo `plugin` fixture from test_plugin_smoke.py (shared
# through conftest.py): door 1, bottom contact 101, top contact 102, relay 103,
# garage light 104, presence 105, lux 106 (reads 3, so it is dark). Nothing
# here can reach a real device: every command lands in ind.commands.

import time
import types

import pytest

from test_plugin_smoke import FakeDevice


DOOR_PLUGIN = "com.clives.indigoplugin.garagedoor"


def _act(door, **props):
    return types.SimpleNamespace(deviceId=door.id, props=props)


def _trigger(tid, event_id):
    return types.SimpleNamespace(id=tid, name=f"t{tid}", pluginTypeId=event_id,
                                 pluginProps={"doorDeviceId": ""})


def _listen(p, *events):
    for i, ev in enumerate(events, start=100):
        p.triggerStartProcessing(_trigger(i, ev))


def _fired(ind):
    return [c[1] for c in ind.commands if c[0] == "trigger"]


def _presses(ind):
    return [c for c in ind.commands if c == ("on", 103)]


def _set_contacts(ind, bottom, top):
    ind.devices[101].states["contact"] = bottom
    ind.devices[102].states["contact"] = top


def _drop(ind):
    ind.devices[101].errorState = "offline"
    ind.devices[102].errorState = "offline"


def _restore(ind):
    ind.devices[101].errorState = ""
    ind.devices[102].errorState = ""


def _live(p):
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()


@pytest.fixture(autouse=True)
def _logger_put_back():
    """_said() swaps methods on the fixture's logger, which is one shared
    logging.getLogger object, so the swap would outlive the test and blind
    every caplog test that runs after this file. Take it off again."""
    import logging
    yield
    shared = logging.getLogger("garagedoor.test")
    for name in ("warning", "info", "error", "debug"):
        shared.__dict__.pop(name, None)


def _said(p):
    out = {"warning": [], "info": [], "error": []}
    for level in out:
        setattr(p.logger, level, lambda m, *a, _l=level, **k: out[_l].append(str(m)))
    return out


class _Clock:
    def __init__(self, monkeypatch, plugin_mod):
        self.t = time.time()
        monkeypatch.setattr(plugin_mod.time, "time", lambda: self.t)

    def advance(self, seconds):
        self.t += seconds


def _owner(ind, running=True, installed=True, raises=False):
    """Give the fake server a getPlugin for the contacts' own plugin."""
    box = {"running": running}

    class Info:
        def isInstalled(self):
            return installed

        def isRunning(self):
            return box["running"]

    def get_plugin(_pid):
        if raises:
            raise RuntimeError("no such call")
        return Info()

    ind.server.getPlugin = get_plugin
    return box


def _lamp_door(ind, ref_on=False):
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": False}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": False}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": ref_on}))
    d = FakeDevice(2, "Lamp Door", plugin_id=DOOR_PLUGIN,
                   props={"bottomContactId": "101", "topContactId": "102",
                          "relayId": "103", "hallLampId": "301",
                          "conservatoryId": "302", "restoreReferenceId": "303"})
    ind.devices.add(d)
    return d


def _lamp_cmds(ind):
    return [c for c in ind.commands if len(c) > 1 and c[1] in (301, 302)]


# ══════════════════════════════════════════════════════════════════════
# F1, F4, F13: a sensor outage on a door that has not moved
# ══════════════════════════════════════════════════════════════════════

def test_closed_unknown_closed_is_not_a_door_closing(plugin):
    p, ind, door, _ = plugin
    _live(p)
    _listen(p, "doorClosed", "doorOpened", "sensorFault")
    p.deviceStartComm(door)
    door.states["lastClosed"] = "2026-12-01 09:00:00"
    _drop(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    _restore(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert "doorClosed" not in _fired(ind)
    assert door.states["lastClosed"] == "2026-12-01 09:00:00"
    assert _fired(ind) == ["sensorFault"]


def test_open_unknown_open_is_not_a_door_opening(plugin):
    p, ind, door, _ = plugin
    _live(p)
    _listen(p, "doorOpened", "doorClosed")
    _set_contacts(ind, False, True)
    p.deviceStartComm(door)
    door.states["lastOpened"] = "2026-12-01 09:00:00"
    left = p.doors[door.id]["left_closed_at"]
    _drop(ind)
    p._evaluate(door.id)
    _restore(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert _fired(ind) == []
    assert door.states["lastOpened"] == "2026-12-01 09:00:00"
    assert p.doors[door.id]["left_closed_at"] == left, "the open-since time must survive"


def test_a_door_that_really_moved_during_the_outage_still_fires(plugin):
    p, ind, door, _ = plugin
    _live(p)
    _listen(p, "doorOpened")
    p.deviceStartComm(door)                     # closed
    _drop(ind)
    p._evaluate(door.id)
    _restore(ind)
    _set_contacts(ind, False, True)             # open when the sensors return
    p._evaluate(door.id)
    assert _fired(ind) == ["doorOpened"]
    assert door.states["lastOpened"]


def test_a_dark_outage_leaves_the_garage_light_alone(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)                     # shut, lux 3 = dark
    ind.commands.clear()
    _drop(ind)
    for _ in range(3):
        p._evaluate(door.id)
    _restore(ind)
    p._evaluate(door.id)
    assert [c for c in ind.commands if c[0] in ("on", "off") and c[1] == 104] == []


def test_an_away_outage_on_a_shut_door_is_not_urgent_at_once(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    clock = _Clock(monkeypatch, plugin_mod)
    ind.variables["Away"].value = "true"
    p.startup()
    _listen(p, "doorLeftOpen", "doorStillOpen")
    p.deviceStartComm(door)                     # closed
    _drop(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    assert door.states["alertLevel"] == 0
    assert _fired(ind) == []
    clock.advance(14 * 60)
    p._evaluate(door.id)
    assert _fired(ind) == []
    clock.advance(2 * 60)                       # past the 15-minute first alert
    p._evaluate(door.id)
    assert _fired(ind) == ["doorStillOpen"]     # unknown is still not reassurance
    assert door.states["alertLevel"] == 2


def test_an_outage_puts_the_signal_lamp_back_and_leaves_the_second_lamp(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind, ref_on=False)
    p.deviceStartComm(door)                     # closed, lamps untouched at start
    assert _lamp_cmds(ind) == []
    _drop(ind)
    p._evaluate(door.id)                        # the hall lamp goes blue, as designed
    assert any(c[0] == "color" and c[1] == 301 for c in _lamp_cmds(ind))
    ind.devices[301].onState = True             # it is on now
    ind.commands.clear()
    _restore(ind)
    p._evaluate(door.id)
    assert ("off", 301) in ind.commands, "the outage's blue must not be left showing"
    assert not any(c[1] == 302 for c in _lamp_cmds(ind)), "the second lamp is never touched"


def test_the_first_reading_after_an_unknown_start_is_quiet(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    _listen(p, "doorClosed", "doorOpened")
    _drop(ind)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    _restore(ind)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert _fired(ind) == []
    assert _lamp_cmds(ind) == []


def test_the_logic_has_no_light_opinion_on_an_unknown_door():
    import garage_logic as g
    assert g.light_decision(g.UNKNOWN, present=True, lux=0) is None


def test_the_logic_gives_an_unknown_after_closed_its_grace():
    import garage_logic as g
    assert g.alarm_decision(g.UNKNOWN, 0, True, True, unknown_after_closed=True) == \
        (g.ALERT_NONE, False)
    assert g.alarm_decision(g.UNKNOWN, 15, True, False, unknown_after_closed=True)[0] == \
        g.ALERT_URGENT
    assert g.alarm_decision(g.UNKNOWN, 0, True, False)[0] == g.ALERT_URGENT


# ══════════════════════════════════════════════════════════════════════
# F2, F26: a contact whose own plugin has stopped
# ══════════════════════════════════════════════════════════════════════

def test_a_stopped_contact_plugin_makes_the_door_unknown_after_the_grace(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    clock = _Clock(monkeypatch, plugin_mod)
    owner = _owner(ind)
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    owner["running"] = False
    clock.advance(10)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed", "a plugin restart is not an outage"
    clock.advance(plugin_mod.PLUGIN_DOWN_GRACE_SECONDS)
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "plugin that is not running" in door.states["sensorProblem"]
    owner["running"] = True
    clock.advance(plugin_mod.PLUGIN_CHECK_SECONDS + 1)
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"


@pytest.mark.parametrize("action,open_door", [("actionOpenDoor", False),
                                              ("actionCloseDoor", True)])
def test_open_and_close_refuse_at_once_while_a_contact_plugin_is_stopped(plugin, action,
                                                                         open_door):
    p, ind, door, _ = plugin
    owner = _owner(ind)
    _live(p)
    if open_door:
        _set_contacts(ind, False, True)
    p.deviceStartComm(door)                     # an end, on what may be a frozen reading
    owner["running"] = False
    said = _said(p)
    getattr(p, action)(_act(door))
    assert _presses(ind) == []
    assert any("not running" in m and "Toggle" in m for m in said["warning"]), said
    p.actionToggleDoor(_act(door))              # the deliberate press still works
    assert len(_presses(ind)) == 1


@pytest.mark.parametrize("kind", ["not_installed", "raises"])
def test_a_plugin_that_cannot_be_judged_does_not_block(plugin, kind):
    p, ind, door, _ = plugin
    if kind == "not_installed":
        _owner(ind, running=False, installed=False)
    else:
        _owner(ind, raises=True)
    _live(p)
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    p.actionOpenDoor(_act(door))
    assert len(_presses(ind)) == 1


def test_contact_problem_names_a_stopped_plugin():
    import garage_logic as g
    assert g.contact_problem(plugin_running=False) == "belongs to a plugin that is not running"
    assert g.contact_problem(plugin_running=True) is None


# ══════════════════════════════════════════════════════════════════════
# F5, F28: Open and Close never press a stuck door
# ══════════════════════════════════════════════════════════════════════

def _stick(p, ind, door, last_settled):
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    st = p.doors[door.id]
    st["last_settled"] = last_settled
    st["moving_since"] = time.time() - 60       # past the 30 s travel timeout
    p._evaluate(door.id)
    assert door.states["doorState"] == "stuck"


@pytest.mark.parametrize("last_settled", ["closed", "open", None])
@pytest.mark.parametrize("action", ["actionOpenDoor", "actionCloseDoor"])
def test_open_and_close_refuse_a_stuck_door(plugin, last_settled, action):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)
    _stick(p, ind, door, last_settled)
    said = _said(p)
    getattr(p, action)(_act(door))
    assert _presses(ind) == []
    assert any("stopped part-way" in m and "Toggle" in m for m in said["warning"]), said
    p.actionToggleDoor(_act(door))
    assert len(_presses(ind)) == 1


# ══════════════════════════════════════════════════════════════════════
# F6, F11: the stuck path through the plugin
# ══════════════════════════════════════════════════════════════════════

def test_a_door_past_its_travel_time_goes_stuck_once_and_then_open(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorStuck", "doorStillOpen", "doorLeftOpen", "doorOpened")
    p.deviceStartComm(door)                     # closed; HomeKit "on"
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"
    p.doors[door.id]["moving_since"] -= 31
    for _ in range(3):
        p._evaluate(door.id)
    assert door.states["doorState"] == "stuck"
    assert _fired(ind) == ["doorStuck"], "one jam is one event, not Stuck and Still Open"
    assert door.states["alertLevel"] == 2
    assert [c[2] for c in ind.commands if c[0] == "var"][-1] == "off"   # HomeKit: open
    assert door.states["lastAlertSent"]
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert _fired(ind) == ["doorStuck", "doorOpened"]


def test_the_alarm_message_names_the_direction(plugin):
    p, ind, door, _ = plugin
    ind.variables["Away"].value = "true"
    p.startup()
    p.deviceStartComm(door)
    said = _said(p)
    _set_contacts(ind, False, False)
    p._evaluate(door.id)
    assert any("Garage door is opening" in m for m in said["warning"]), said["warning"]


# ══════════════════════════════════════════════════════════════════════
# F24: the alarm levels through the plugin
# ══════════════════════════════════════════════════════════════════════

def test_an_unknown_open_door_raises_exactly_the_first_alert(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorLeftOpen", "doorStillOpen")
    _set_contacts(ind, False, True)
    p.deviceStartComm(door)
    ind.devices[102].errorState = "offline"
    p._evaluate(door.id)
    p.doors[door.id]["left_closed_at"] = time.time() - 16 * 60
    p._evaluate(door.id)
    assert _fired(ind) == ["doorLeftOpen"]
    assert door.states["alertLevel"] == 1


def test_the_alarm_escalates_at_45_minutes_and_repeats_every_15(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorLeftOpen", "doorStillOpen")
    _set_contacts(ind, False, True)
    p.deviceStartComm(door)
    st = p.doors[door.id]
    st["left_closed_at"] = time.time() - 16 * 60
    p._evaluate(door.id)
    assert _fired(ind) == ["doorLeftOpen"]
    st["left_closed_at"] -= 30 * 60             # 46 minutes
    p._evaluate(door.id)
    assert _fired(ind) == ["doorLeftOpen", "doorStillOpen"]
    assert door.states["alertLevel"] == 2
    p._evaluate(door.id)
    assert len(_fired(ind)) == 2                # not every tick
    st["left_closed_at"] -= 15 * 60             # 61 minutes
    p._evaluate(door.id)
    assert _fired(ind) == ["doorLeftOpen", "doorStillOpen", "doorStillOpen"]


# ══════════════════════════════════════════════════════════════════════
# F8, F14: the first look is the first look, whoever takes it
# ══════════════════════════════════════════════════════════════════════

def test_a_tick_that_beats_the_start_pass_is_still_a_start(plugin):
    p, ind, _, _ = plugin
    _live(p)
    door = _lamp_door(ind)
    _listen(p, "doorClosed", "doorOpened")
    with p._lock:
        p._start_door(door, dict(door.pluginProps))
    p._evaluate(door.id)                        # the tick thread gets there first
    p._evaluate(door.id, initial=True)          # then deviceStartComm's own pass
    assert door.states["doorState"] == "closed"
    assert _fired(ind) == []
    assert _lamp_cmds(ind) == []


def test_the_start_pass_runs_inside_the_same_hold_as_the_new_entry(plugin):
    p, ind, door, _ = plugin
    p.startup()
    held = []
    real = p._evaluate_held

    def spy(dev_id, initial=False):
        held.append(p._lock._is_owned())
        return real(dev_id, initial)

    p._evaluate_held = spy
    p.deviceStartComm(door)
    assert held == [True]


# ══════════════════════════════════════════════════════════════════════
# F9, F15: starting the plugin leaves the garage light alone
# ══════════════════════════════════════════════════════════════════════

def test_a_start_does_not_switch_off_a_light_put_on_by_hand(plugin):
    p, ind, door, _ = plugin
    ind.devices[104].onState = True             # on by hand, door shut
    _live(p)
    p.deviceStartComm(door)
    for _ in range(3):
        p._evaluate(door.id)
    assert [c for c in ind.commands if c[1] == 104] == []


def test_the_light_still_follows_a_real_door_change_after_a_start(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands
    _set_contacts(ind, True, False)
    p._evaluate(door.id)
    assert ("off", 104) in ind.commands


def test_a_light_with_no_reading_at_start_still_comes_on_when_the_door_opens(plugin):
    p, ind, door, _ = plugin
    del ind.devices[106].states["illuminance"]   # no lux reading yet
    _live(p)
    p.deviceStartComm(door)
    ind.devices[106].states["illuminance"] = 3
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands


def test_the_shadow_reconcile_leaves_a_light_already_right(plugin):
    p, ind, door, _ = plugin
    p.startup()                                 # shadow
    _set_contacts(ind, False, True)
    p.deviceStartComm(door)
    ind.devices[104].onState = True             # already on, as an open dark door wants
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert [c for c in ind.commands if c[1] == 104] == []


# ══════════════════════════════════════════════════════════════════════
# F29: no second press while the first is still due to move the door
# ══════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("action,open_door", [("actionOpenDoor", False),
                                              ("actionCloseDoor", True)])
def test_a_retry_inside_the_confirm_wait_does_not_press_again(plugin, action, open_door):
    p, ind, door, _ = plugin
    _live(p)
    if open_door:
        _set_contacts(ind, False, True)
    p.deviceStartComm(door)
    getattr(p, action)(_act(door))
    assert len(_presses(ind)) == 1
    p._last_pulse[door.id] -= 6                 # past the 5 s repeat window
    p.doors[door.id]["press_check"]["at"] -= 6
    getattr(p, action)(_act(door))
    assert len(_presses(ind)) == 1
    p._last_pulse[door.id] -= 10
    p.doors[door.id]["press_check"]["at"] -= 10   # 16 s: Did Not Move territory
    getattr(p, action)(_act(door))
    assert len(_presses(ind)) == 2


# ══════════════════════════════════════════════════════════════════════
# F25, F35: deviceStopComm and actions with no runtime state
# ══════════════════════════════════════════════════════════════════════

def test_device_stop_clears_the_door_and_its_contacts(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    assert door.id in p.doors and door.id in p._watched[101]
    p.deviceStopComm(door)
    assert door.id not in p.doors
    assert door.id not in p._watched[101] and door.id not in p._watched[102]


@pytest.mark.parametrize("action", ["actionOpenDoor", "actionCloseDoor"])
def test_open_and_close_with_no_runtime_state_do_not_press(plugin, action):
    p, ind, door, _ = plugin
    _live(p)                                    # no deviceStartComm
    getattr(p, action)(_act(door))
    assert _presses(ind) == []


def test_a_double_toggle_with_no_runtime_state_presses_once(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.actionToggleDoor(_act(door))
    p.actionToggleDoor(_act(door))
    assert len(_presses(ind)) == 1


def test_the_repeat_window_survives_a_device_restart(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)
    p.actionToggleDoor(_act(door))
    p.deviceStopComm(door)
    p.actionToggleDoor(_act(door))              # between stop and start
    p.deviceStartComm(door)
    p.actionToggleDoor(_act(door))              # just after the restart
    assert len(_presses(ind)) == 1


# ══════════════════════════════════════════════════════════════════════
# F36: a press cut short by the plugin stopping; a relay on at start
# ══════════════════════════════════════════════════════════════════════

def test_a_press_cut_short_by_stopping_is_released_and_said_plainly(plugin):
    p, ind, door, _ = plugin
    _live(p)
    p.deviceStartComm(door)

    def stopping(_s):
        raise p.StopThread()

    p.sleep = stopping
    said = _said(p)
    assert p._pulse(door, "test") is True
    assert [c for c in ind.commands if c[1] == 103] == [("on", 103), ("off", 103)]
    assert any("plugin was stopping" in m and "cut short" in m for m in said["warning"]), said
    assert not any("first release failed" in m for m in said["warning"])


def test_a_relay_on_at_start_is_warned_about_and_left_alone(plugin):
    p, ind, door, _ = plugin
    ind.devices[103].onState = True
    _live(p)
    said = _said(p)
    p.deviceStartComm(door)
    assert [c for c in ind.commands if c[1] == 103] == [], "nothing may be sent to the relay"
    assert any("reads on" in m and "Nothing" in m for m in said["warning"]), said


def test_a_relay_off_at_start_says_nothing(plugin):
    p, ind, door, _ = plugin
    ind.devices[103].onState = False
    _live(p)
    said = _said(p)
    p.deviceStartComm(door)
    assert not any("reads on" in m for m in said["warning"])


# ══════════════════════════════════════════════════════════════════════
# F30, F12: the door's settings are checked when saved
# ══════════════════════════════════════════════════════════════════════

GOOD = {"bottomContactId": "101", "topContactId": "102", "relayId": "103",
        "garageLightId": "104", "presenceSensorId": "105", "luxSensorId": "106",
        "hallLampId": "", "conservatoryId": "", "restoreReferenceId": "",
        "travelTimeoutSeconds": "30", "firstAlertMinutes": "15",
        "escalateAfterMinutes": "45"}


def test_good_settings_and_blank_numbers_pass():
    import garage_logic as g
    assert g.validate_door_config(GOOD) == {}
    blank = dict(GOOD, travelTimeoutSeconds="", firstAlertMinutes="", escalateAfterMinutes="")
    assert g.validate_door_config(blank) == {}
    assert g.validate_door_config({}) == {}


@pytest.mark.parametrize("field", ["garageLightId", "hallLampId", "conservatoryId",
                                   "restoreReferenceId", "bottomContactId", "topContactId",
                                   "presenceSensorId", "luxSensorId"])
def test_the_relay_cannot_also_be_another_device(field):
    import garage_logic as g
    errors = g.validate_door_config(dict(GOOD, **{field: "103"}))
    assert field in errors and "door relay" in errors[field]


def test_the_two_contacts_must_differ():
    import garage_logic as g
    assert "topContactId" in g.validate_door_config(dict(GOOD, topContactId="101"))


@pytest.mark.parametrize("field,value", [("travelTimeoutSeconds", "0"),
                                         ("travelTimeoutSeconds", "4"),
                                         ("travelTimeoutSeconds", "thirty"),
                                         ("firstAlertMinutes", "0"),
                                         ("firstAlertMinutes", "-5"),
                                         ("escalateAfterMinutes", "10"),
                                         ("escalateAfterMinutes", "soon")])
def test_numbers_that_would_misbehave_are_refused(field, value):
    import garage_logic as g
    errors = g.validate_door_config(dict(GOOD, **{field: value}))
    assert field in errors and errors[field].endswith(".")


def test_none_picked_values_are_not_a_clash():
    import garage_logic as g
    assert g.validate_door_config(dict(GOOD, relayId="0", garageLightId="0")) == {}


def test_the_dialog_refuses_bad_settings_with_field_errors(plugin):
    p, _, _, _ = plugin
    ok = p.validateDeviceConfigUi(dict(GOOD), "garageDoor", 1)
    assert ok[0] is True
    bad = p.validateDeviceConfigUi(dict(GOOD, garageLightId="103"), "garageDoor", 1)
    assert bad[0] is False and "garageLightId" in bad[2]
