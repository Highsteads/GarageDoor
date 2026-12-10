#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_reaudit_1140_lows.py
# Description: Tests for the four low findings of the re-audit of 1.14.0: a
#              one-sensor press whose travel time ends during a sensor outage
#              (L2), the press record kept across a plugin restart (L3), and a
#              Close on an opening door or on a door that left Open during the
#              pre-close wait (L4). L1, the wait on the monotonic clock, is in
#              test_wave2_sensors_and_warning.
# Author:      CliveS & Claude Opus 5.5
# Date:        10-12-2026
# Version:     1.0
#
# WHERE THE FIXTURES COME FROM. No door here has one sensor and no house here
# has a pre-close sounder, so nothing below is a recording: each sequence is
# the one the re-audit wrote down, driven through the stubbed-Indigo `plugin`
# fixture (door 1, bottom contact 101, top contact 102, relay 103). The relay
# is only ever pressed in a fake.

import json
import logging

import pytest

from test_audit_1140_fixes import (EVENTS, _close, _one_sensor_open, _open, _presses, _run,
                                   _waiting_close)
from test_deep_review_gd2 import _Clock, _fired, _listen, _live, _said, _set_contacts


@pytest.fixture(autouse=True)
def _logger_put_back():
    yield
    shared = logging.getLogger("garagedoor.test")
    for name in ("warning", "info", "error", "debug"):
        shared.__dict__.pop(name, None)


# -- L2: an outage across the end of a press's travel time -------------------

def _press_then_outage(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    said = _said(p)
    _close(p, door)
    _run(p, door, clock, 5)
    ind.devices[101].errorState = "offline"
    _run(p, door, clock, 30)                            # the 20 s run out while it is away
    assert door.states["doorState"] == "unknown"
    assert door.id in p._single_press, "kept until the sensor can settle it"
    return p, ind, door, clock, said


def test_back_from_an_outage_still_open_is_did_not_move(plugin, monkeypatch):
    p, ind, door, clock, said = _press_then_outage(plugin, monkeypatch)
    opened = door.states.get("lastOpened")
    ind.devices[101].errorState = ""                    # back, still not at its closed end
    _run(p, door, clock, 1)
    assert door.states["doorState"] == "open"
    assert "doorDidNotMove" in _fired(ind)
    assert "doorOpened" not in _fired(ind), "it never stopped being open"
    assert door.states.get("lastOpened") == opened
    assert any("not answering" in m for m in said["warning"])
    assert p._single_press == {}
    _close(p, door)                                     # the next Close is free
    assert len(_presses(ind)) == 2


def test_back_from_an_outage_at_the_closed_end_is_door_closed(plugin, monkeypatch):
    p, ind, door, clock, said = _press_then_outage(plugin, monkeypatch)
    ind.devices[101].errorState = ""
    ind.devices[101].states["contact"] = True
    _run(p, door, clock, 1)
    assert door.states["doorState"] == "closed"
    assert "doorClosed" in _fired(ind)
    assert "doorDidNotMove" not in _fired(ind) and "doorOpened" not in _fired(ind)
    assert p._single_press == {}


def test_an_outage_ending_inside_the_travel_time_is_unchanged(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    _run(p, door, clock, 3)
    ind.devices[101].errorState = "offline"
    _run(p, door, clock, 3)
    ind.devices[101].errorState = ""
    _run(p, door, clock, 2)
    assert door.states["doorState"] == "closing"
    _run(p, door, clock, 14)
    assert door.states["doorState"] == "open"
    assert _fired(ind).count("doorDidNotMove") == 1


# -- L3: the press record survives a plugin restart ---------------------------

def _restart(p, ind, door, mod):
    """A new plugin instance from the saved prefs, as Indigo starts it."""
    p.deviceStopComm(door)
    p2 = mod.Plugin(p.pluginId, p.pluginDisplayName, p.pluginVersion, dict(p.pluginPrefs))
    _live(p2)
    _listen(p2, *EVENTS)
    p2.deviceStartComm(door)
    return p2


def test_a_close_just_after_a_restart_mid_travel_does_not_press_again(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch,
                                                operationDebounceSeconds="0")
    _close(p, door)
    _run(p, door, clock, 6)
    saved = json.loads(p.pluginPrefs[mod.SINGLE_PRESS_PREF])
    assert saved[str(door.id)]["from"] == "open"
    p2 = _restart(p, ind, door, mod)
    assert door.states["doorState"] == "moving", "still travelling, not 'open' at once"
    said = _said(p2)
    _close(p2, door)
    _open(p2, door)
    assert len(_presses(ind)) == 1, "a press after the restart would stop or reverse it"
    assert said["warning"], "the refusal is said"


def test_the_kept_record_ends_with_its_travel_time(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch,
                                                operationDebounceSeconds="0")
    _close(p, door)
    _run(p, door, clock, 6)
    p2 = _restart(p, ind, door, mod)
    _run(p2, door, clock, 16)
    assert door.states["doorState"] == "open"
    assert "doorDidNotMove" in _fired(ind)
    assert p2._single_press == {}
    assert json.loads(p2.pluginPrefs[mod.SINGLE_PRESS_PREF]) == {}
    _close(p2, door)
    assert len(_presses(ind)) == 2, "free again once the travel time is over"


def test_a_record_already_past_its_travel_time_is_dropped_at_start(plugin, monkeypatch):
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch,
                                                operationDebounceSeconds="0")
    _close(p, door)
    p.deviceStopComm(door)
    clock.advance(60)                                   # the plugin was stopped a minute
    p2 = mod.Plugin(p.pluginId, p.pluginDisplayName, p.pluginVersion, dict(p.pluginPrefs))
    _live(p2)
    p2.deviceStartComm(door)
    assert door.states["doorState"] == "open"
    assert p2._single_press == {}
    assert json.loads(p2.pluginPrefs[mod.SINGLE_PRESS_PREF]) == {}
    _close(p2, door)
    assert len(_presses(ind)) == 2


@pytest.mark.parametrize("raw", ["not json", "[]", '{"x": {"at": 1}}',
                                 '{"1": {"at": "nan", "from": "open"}}',
                                 '{"1": {"at": 5, "from": "closed"}}'])
def test_an_unreadable_record_is_ignored(plugin, raw):
    p, ind, door, mod = plugin
    p2 = mod.Plugin(p.pluginId, p.pluginDisplayName, p.pluginVersion,
                    {"shadowMode": "true", mod.SINGLE_PRESS_PREF: raw})
    assert p2._single_press == {}


def test_a_two_contact_door_writes_no_record(plugin, monkeypatch):
    p, ind, door, mod = plugin
    _Clock(monkeypatch, mod)
    _set_contacts(ind, False, True)
    _live(p)
    p.deviceStartComm(door)
    _close(p, door)
    assert mod.SINGLE_PRESS_PREF not in p.pluginPrefs


# -- L4: Close on an opening door, and a door that left Open during the wait --

def test_a_close_on_an_opening_door_is_refused_with_a_warning_set(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    door.pluginProps.update(preCloseWaitSeconds="10")
    _live(p)
    p.deviceStartComm(door)                             # closed
    _set_contacts(ind, False, False)
    _run(p, door, clock, 2)
    assert door.states["doorState"] == "opening"
    said = _said(p)
    ind.commands.clear()
    _close(p, door)
    assert p._pending_close == {} and _presses(ind) == []
    assert any("while the door is opening" in m for m in said["info"])


def test_a_close_on_an_opening_door_still_presses_with_no_warning_set(plugin, monkeypatch):
    p, ind, door, mod = plugin
    clock = _Clock(monkeypatch, mod)
    _live(p)
    p.deviceStartComm(door)
    _set_contacts(ind, False, False)
    _run(p, door, clock, 2)
    ind.commands.clear()
    _close(p, door)
    assert len(_presses(ind)) == 1, "as in 1.13.4"


def test_a_door_that_closed_and_opened_again_during_the_wait_is_not_pressed(plugin, monkeypatch):
    """It reads Open when the wait ends, but it is not the door the warning was for."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch)
    said = _said(p)
    _set_contacts(ind, False, False)
    _run(p, door, clock, 3)                             # closing, by hand
    _set_contacts(ind, True, False)
    _run(p, door, clock, 3)                             # shut
    _set_contacts(ind, False, True)
    _run(p, door, clock, 14)                            # and open again as the wait ends
    assert door.states["doorState"] == "open"
    assert p._pending_close == {}
    assert _presses(ind) == []
    assert any("seen to close or move during the wait" in m for m in said["warning"])


def test_a_door_that_only_lost_its_sensors_during_the_wait_is_still_pressed(plugin, monkeypatch):
    """An outage is not the door leaving Open."""
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch)
    ind.devices[101].errorState = "offline"
    _run(p, door, clock, 3)
    ind.devices[101].errorState = ""
    _run(p, door, clock, 17)
    assert len(_presses(ind)) == 1


def test_a_door_left_open_all_the_wait_is_pressed(plugin, monkeypatch):
    p, ind, door, mod, clock = _waiting_close(plugin, monkeypatch)
    _run(p, door, clock, 20)
    assert len(_presses(ind)) == 1


def test_an_old_record_is_dropped_even_if_the_sensor_is_out_at_start(plugin, monkeypatch):
    """Kept through the outage, an hour-old press would be reported as Did
    Not Move when the sensor came back."""
    p, ind, door, mod, clock = _one_sensor_open(plugin, monkeypatch)
    _close(p, door)
    p.deviceStopComm(door)
    clock.advance(3600)
    ind.devices[101].errorState = "offline"
    p2 = _restart(p, ind, door, mod)
    assert door.states["doorState"] == "unknown"
    assert p2._single_press == {}
    ind.devices[101].errorState = ""
    _run(p2, door, clock, 1)
    assert door.states["doorState"] == "open"
    assert "doorDidNotMove" not in _fired(ind)
