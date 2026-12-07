#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_plugin_smoke.py
# Description: Loads plugin.py against a stubbed Indigo and drives a whole door
#              cycle, so a typo in the plugin is caught here rather than by a
#              restart that fails to start.
# Author:      CliveS & Claude Opus 5
# Date:        02-08-2026
# Version:     1.0
#
# WHY: garage_logic.py is pure and thoroughly tested, but the plugin around it
# is where the Indigo API is used, and none of that runs without a server. A
# stub is enough to prove the module imports, the class constructs, the device
# lifecycle runs, states get written, events fire and — the one that matters —
# that SHADOW MODE never sends a command to the relay.

import os
import sys
import types
from datetime import datetime, timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "GarageDoor.indigoPlugin", "Contents", "Server Plugin")


# ── the smallest Indigo that will hold still ──────────────────────────

class FakeDevice:
    def __init__(self, dev_id, name, states=None, plugin_id="other.plugin", props=None):
        self.id = dev_id
        self.name = name
        self.states = dict(states or {})
        self.pluginId = plugin_id
        self.pluginProps = dict(props or {})
        self.onState = self.states.get("onState")
        self.written = []
        # Like Indigo: every device has these, and a state write refreshes
        # lastChanged and clears the error unless told not to.
        self.enabled = True
        self.errorState = ""
        self.lastChanged = datetime.now()

    def updateStateOnServer(self, key, value, clearErrorState=True):
        self.states[key] = value
        self.written.append((key, value))
        self.lastChanged = datetime.now()
        if clearErrorState:
            self.errorState = ""

    def updateStatesOnServer(self, changes, clearErrorState=True):
        # Like Indigo: a list of {"key", "value"} dicts in one call. Each one
        # goes through updateStateOnServer, so a test that makes that refuse
        # makes this refuse too. self.batches records each call.
        self.batches = getattr(self, "batches", [])
        self.batches.append([c["key"] for c in changes])
        for c in changes:
            self.updateStateOnServer(c["key"], c["value"], clearErrorState=clearErrorState)


class FakeVariable:
    def __init__(self, var_id, name, value):
        self.id, self.name, self.value = var_id, name, value


class FakeCollection(dict):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._by_name = {}

    def add(self, obj):
        self[obj.id] = obj
        self._by_name[obj.name] = obj

    def __getitem__(self, key):
        if isinstance(key, str):
            if key in self._by_name:
                return self._by_name[key]
            if key.isdigit() and int(key) in self:
                return dict.__getitem__(self, int(key))
            raise KeyError(key)
        return dict.__getitem__(self, key)

    def __iter__(self):
        return iter(list(self.values()))

    def iter(self, _filter=None):
        return iter([])

    @staticmethod
    def subscribeToChanges():
        return None


def build_indigo():
    ind = types.ModuleType("indigo")
    ind.devices = FakeCollection()
    ind.variables = FakeCollection()
    ind.commands = []

    class PluginBase:
        StopThread = type("StopThread", (Exception,), {})

        def __init__(self, pid, name, version, prefs):
            self.pluginId, self.pluginDisplayName = pid, name
            self.pluginVersion, self.pluginPrefs = version, dict(prefs)
            import logging
            self.logger = logging.getLogger("garagedoor.test")
            self.logger.addHandler(logging.NullHandler())

        def sleep(self, _s):
            return None

        def deviceUpdated(self, *_a):
            return None

    ind.PluginBase = PluginBase

    # Indigo accepts EITHER a device id or a device object here, and the plugin
    # uses both — the hall lamp is looked up first so it can take a colour, the
    # conservatory is switched by id. A fake that only understood ids raised
    # inside the plugin's own try/except and the failure came out as a logged
    # error with the command simply missing.
    def _ref(i):
        return int(getattr(i, "id", i))

    dev_ns = types.SimpleNamespace(
        turnOn=lambda i: ind.commands.append(("on", _ref(i))),
        turnOff=lambda i: ind.commands.append(("off", _ref(i))),
    )
    ind.device = dev_ns
    # The lamp signalling drives a dimmer. Without this the hall-lamp branch
    # raises AttributeError, which no test noticed because none of them had a
    # hall lamp configured.
    ind.dimmer = types.SimpleNamespace(
        setColorLevels=lambda d, **kw: ind.commands.append(
            ("color", getattr(d, "id", d), dict(kw))),
        setBrightness=lambda d, value=None, **kw: ind.commands.append(
            ("bright", getattr(d, "id", d), value)))
    ind.variable = types.SimpleNamespace(
        updateValue=lambda vid, val: ind.commands.append(("var", vid, val)))
    ind.trigger = types.SimpleNamespace(
        execute=lambda t: ind.commands.append(("trigger", t.pluginTypeId)))
    ind.server = types.SimpleNamespace(log=lambda *a, **k: None)
    return ind


@pytest.fixture()
def plugin(monkeypatch):
    ind = build_indigo()
    monkeypatch.setitem(sys.modules, "indigo", ind)
    monkeypatch.syspath_prepend(SRC)
    for mod in ("plugin", "garage_logic", "plugin_utils"):
        sys.modules.pop(mod, None)
    import plugin as plugin_mod
    monkeypatch.setattr(plugin_mod, "indigo", ind, raising=False)

    ind.devices.add(FakeDevice(101, "Bottom Contact", {"contact": True}))
    ind.devices.add(FakeDevice(102, "Top Contact", {"contact": False}))
    ind.devices.add(FakeDevice(103, "Door Relay", {"onOffState": False}))
    ind.devices.add(FakeDevice(104, "Garage Light", {"onOffState": False}))
    ind.devices.add(FakeDevice(105, "Presence", {"onState": True}))
    ind.devices.add(FakeDevice(106, "Lux", {"illuminance": 3}))
    ind.variables.add(FakeVariable(201, "Away", "false"))
    ind.variables.add(FakeVariable(202, "Nightime", "false"))
    ind.variables.add(FakeVariable(203, "garage_door_state", "on"))

    door = FakeDevice(1, "Garage Door", plugin_id="com.clives.indigoplugin.garagedoor",
                      props={
                          "bottomContactId": "101", "topContactId": "102",
                          "relayId": "103", "garageLightId": "104",
                          "presenceSensorId": "105", "luxSensorId": "106",
                          "awayVariable": "Away", "nightVariable": "Nightime",
                          "homekitVariable": "garage_door_state",
                          "pulseMilliseconds": "1000",
                      })
    ind.devices.add(door)

    p = plugin_mod.Plugin("com.clives.indigoplugin.garagedoor", "Garage Door", "1.0",
                          {"shadowMode": "true"})
    return p, ind, door, plugin_mod


# ── the tests ─────────────────────────────────────────────────────────

def test_the_plugin_starts_and_reads_a_closed_door(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    assert door.states["isOpen"] is False
    assert door.states["sensorsHealthy"] is True


def test_an_unconfigured_door_does_not_crash(plugin):
    """Every install begins with nothing filled in."""
    p, ind, _, _ = plugin
    blank = FakeDevice(9, "New Door",
                       plugin_id="com.clives.indigoplugin.garagedoor", props={})
    ind.devices.add(blank)
    p.startup()
    p.deviceStartComm(blank)           # must not raise
    assert blank.states["doorState"] == "unknown"


def test_a_full_open_cycle_writes_states_and_fires_events(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)

    trig = types.SimpleNamespace(id=7, name="t", pluginTypeId="doorOpened",
                                 pluginProps={})
    p.triggerStartProcessing(trig)

    ind.devices[101].states["contact"] = False        # leaves the bottom
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening"

    ind.devices[102].states["contact"] = True         # reaches the top
    p._evaluate(door.id)
    assert door.states["doorState"] == "open"
    assert door.states["isOpen"] is True
    assert ("trigger", "doorOpened") in ind.commands
    assert door.states["lastOpened"]


def test_shadow_mode_never_touches_the_relay(plugin):
    """The single most important guarantee in v1.0."""
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()

    action = types.SimpleNamespace(deviceId=door.id, props={})
    p.actionToggleDoor(action)
    p.actionOpenDoor(action)
    p.actionPulseRelay(action)

    relay_cmds = [c for c in ind.commands if c[0] in ("on", "off") and c[1] == 103]
    assert relay_cmds == [], f"shadow mode sent commands to the relay: {relay_cmds}"


def test_with_shadow_off_the_relay_is_pulsed_and_released(plugin):
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()

    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    relay = [c for c in ind.commands if c[1] == 103]
    assert relay == [("on", 103), ("off", 103)], relay


def test_the_relay_is_released_even_when_the_off_command_is_late(plugin):
    """A failed release leaves a door relay energised — it must always try."""
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()

    calls = {"n": 0}
    original = ind.device.turnOff

    def flaky(i):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient")
        original(i)

    ind.device.turnOff = flaky
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert ("off", 103) in ind.commands


def test_opening_an_already_open_door_does_nothing(plugin):
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    ind.devices[101].states["contact"] = False
    ind.devices[102].states["contact"] = True
    p.deviceStartComm(door)
    ind.commands.clear()

    p.actionOpenDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert [c for c in ind.commands if c[1] == 103] == []


def test_a_repeat_press_inside_the_debounce_is_dropped(plugin):
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()

    a = types.SimpleNamespace(deviceId=door.id, props={})
    p.actionToggleDoor(a)
    p.actionToggleDoor(a)
    assert len([c for c in ind.commands if c == ("on", 103)]) == 1


def test_our_own_device_updates_do_not_re_enter(plugin):
    """Without the loop guard, writing a state re-enters deviceUpdated forever."""
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    p.deviceUpdated(door, door)        # our own plugin id — must return at once


def test_homekit_variable_is_written_inverted(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()
    ind.devices[101].states["contact"] = False
    ind.devices[102].states["contact"] = True
    p._evaluate(door.id)
    var_writes = [c for c in ind.commands if c[0] == "var"]
    assert var_writes and var_writes[-1][2] == "off"   # open -> "off"
    assert isinstance(var_writes[-1][2], str)          # variables take STRINGS


def test_the_light_is_re_evaluated_after_the_door_settles(plugin):
    """The bug a real door found: _apply_light only ran inside the state-change
    branch, so nothing looked at the light again once the door had settled.
    Driven here through the presence gate because that is the input which
    changes long after the door stops moving."""
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    door.pluginProps["lightOnlyIfPresent"] = "true"
    p.startup()
    ind.devices[105].states["onState"] = False      # nobody there yet
    ind.devices[105].onState = False
    ind.devices[101].states["contact"] = False      # door open
    ind.devices[102].states["contact"] = True
    p.deviceStartComm(door)
    ind.commands.clear()

    p._evaluate(door.id)                            # settled, still empty
    assert ("on", 104) not in ind.commands

    ind.devices[105].states["onState"] = True       # somebody walks in
    ind.devices[105].onState = True
    p._evaluate(door.id)                            # no door change at all
    assert ("on", 104) in ind.commands, "the light must be looked at again"


def test_opening_a_dark_garage_lights_it_without_anyone_present(plugin):
    """The behaviour actually asked for: door opens, it is dark, light on."""
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    ind.devices[105].states["onState"] = False       # nobody in the garage
    ind.devices[105].onState = False
    p.deviceStartComm(door)
    ind.commands.clear()
    ind.devices[101].states["contact"] = False       # door opens
    ind.devices[102].states["contact"] = True
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands


def test_the_light_is_not_commanded_over_and_over(plugin):
    """Every tick evaluates it, but only a change is sent."""
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    ind.devices[101].states["contact"] = False
    ind.devices[102].states["contact"] = True
    p.deviceStartComm(door)
    ind.commands.clear()
    for _ in range(10):
        p._evaluate(door.id)
    light = [c for c in ind.commands if c[1] == 104]
    assert len(light) <= 1, f"light commanded {len(light)} times for one state"


# ══════════════════════════════════════════════════════════════════════
# Restore reference — configured but unreadable is NOT "off" (v1.6.0)
# ══════════════════════════════════════════════════════════════════════
#
# Found live 31-Aug-2026. The reference still pointed at the Gold Lamp, retired
# 11-Aug-2026, so _state_of returned None for it, None fell through as falsy,
# and every close switched the hall and conservatory lamps OFF. The restore
# branch had never run once, and nothing was logged — a missing device and a
# lamp that is off are the same None.

def _lamp_door(ind, restore_ref):
    """A door wired to both signalling lamps, with the given restore reference.

    NB every caller must also switch shadow mode OFF (`_lamps_live`). The
    fixture builds the plugin in shadow mode, where nothing is ever commanded —
    so a test asserting "no lamp commands" passes there no matter what the code
    does. That is exactly how the first draft of the unreadable-reference test
    below passed while proving nothing.
    """
    d = FakeDevice(2, "Lamp Door", plugin_id="com.clives.indigoplugin.garagedoor",
                   props={"bottomContactId": "101", "topContactId": "102",
                          "relayId": "103",
                          "hallLampId": "301", "conservatoryId": "302",
                          "restoreReferenceId": restore_ref,
                          "lampsFollowDoor": "true"})
    ind.devices.add(d)
    return d


def _lamp_commands(ind):
    return [c for c in ind.commands if len(c) > 1 and c[1] in (301, 302)]


def _lamps_live(p, ind):
    """Shadow mode off, and prove the harness CAN record a lamp command."""
    p.pluginPrefs["shadowMode"] = "false"
    ind.commands.clear()


def test_an_unreadable_restore_reference_leaves_the_lamps_alone(plugin):
    """The live bug. A reference pointing at a deleted device must not read as
    "the reference says off" — that switches lamps out from under somebody on
    the strength of a reading that never arrived."""
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    door = _lamp_door(ind, "999999")          # no such device
    p.startup()
    p.deviceStartComm(door)                   # contacts say closed
    assert door.states["doorState"] == "closed"
    assert _lamp_commands(ind) == [], "a shut door must not touch the lamps when it cannot tell"


def test_an_unreadable_reference_is_warned_about_once(plugin):
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    door = _lamp_door(ind, "999999")
    said = []
    p.logger.warning = lambda m, *a, **k: said.append(str(m))
    p.startup()
    p.deviceStartComm(door)
    p._apply_lamps(door, "closed", dict(door.pluginProps))   # the door shutting
    p._apply_lamps(door, "closed", dict(door.pluginProps))
    p._apply_lamps(door, "closed", dict(door.pluginProps))
    hits = [m for m in said if "restore reference" in m]
    assert len(hits) == 1, f"expected exactly one warning, got {said}"
    assert "999999" in hits[0] and "cannot be read" in hits[0]


def test_no_reference_configured_still_turns_the_lamps_off(plugin):
    """Unchanged behaviour: nothing to restore to means a shut door is dark.
    This is the case the fix must NOT break."""
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    door = _lamp_door(ind, "")
    p.startup()
    p.deviceStartComm(door)
    assert _lamp_commands(ind) == []                     # starting is not a door change
    p._apply_lamps(door, "closed", dict(door.pluginProps))   # the door shutting
    assert ("off", 301) in ind.commands and ("off", 302) in ind.commands


def test_a_readable_reference_that_is_on_restores(plugin):
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": False}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": False}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": True}))
    door = _lamp_door(ind, "303")
    p.startup()
    p.deviceStartComm(door)
    assert _lamp_commands(ind) == []                     # starting is not a door change
    p._apply_lamps(door, "closed", dict(door.pluginProps))   # the door shutting
    assert ("on", 302) in ind.commands, "the conservatory should come back on"
    assert any(c[0] == "color" and c[1] == 301 for c in ind.commands), "the hall lamp should restore"


def test_a_readable_reference_that_is_off_turns_them_off(plugin):
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": False}))
    door = _lamp_door(ind, "303")
    p.startup()
    p.deviceStartComm(door)
    assert _lamp_commands(ind) == []                     # starting is not a door change
    p._apply_lamps(door, "closed", dict(door.pluginProps))   # the door shutting
    assert ("off", 301) in ind.commands and ("off", 302) in ind.commands



def test_starting_the_plugin_leaves_the_lamps_alone(plugin):
    """03-12-2026: every start drove the lamps as if the door had just shut. A
    server that starts Garage Door before the Zigbee bridge, each start logged two
    "device plugin Zigbee2MQTT Bridge not running" errors, and with the bridge
    up a plugin restart switched the hall and conservatory lamps off."""
    p, ind, _, _ = plugin
    _lamps_live(p, ind)
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": False}))
    door = _lamp_door(ind, "303")
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    assert _lamp_commands(ind) == [], f"a start sent lamp commands: {_lamp_commands(ind)}"

# ══════════════════════════════════════════════════════════════════════
# v1.8 — settings and notes that were ignored
# ══════════════════════════════════════════════════════════════════════

def _live(p, door):
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)


def test_the_pulse_length_setting_decides_how_long_the_relay_is_held(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["pulseMilliseconds"] = "1500"
    slept = []
    p.sleep = lambda s: slept.append(s)
    _live(p, door)
    ind.commands.clear()
    p.actionToggleDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert slept == [1.5], slept
    assert [c for c in ind.commands if c[1] == 103] == [("on", 103), ("off", 103)]


def test_the_repeat_press_window_setting_is_honoured(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    door.pluginProps["operationDebounceSeconds"] = "1"
    clock = {"t": 1000.0}
    monkeypatch.setattr(plugin_mod.time, "time", lambda: clock["t"])
    _live(p, door)
    ind.commands.clear()
    a = types.SimpleNamespace(deviceId=door.id, props={})
    p.actionToggleDoor(a)
    clock["t"] += 0.5
    p.actionToggleDoor(a)                     # inside 1 s: dropped
    clock["t"] += 1.0
    p.actionToggleDoor(a)                     # 1.5 s after the first: allowed
    assert len([c for c in ind.commands if c == ("on", 103)]) == 2


def test_the_logging_level_setting_reaches_the_event_log_handler(plugin):
    import logging
    p, _, _, _ = plugin
    p.indigo_log_handler = logging.Handler()
    p.pluginPrefs["logLevel"] = "WARNING"
    p.startup()
    assert p.indigo_log_handler.level == logging.WARNING
    p.closedPrefsConfigUi({"logLevel": "DEBUG", "shadowMode": True}, False)
    assert p.indigo_log_handler.level == logging.DEBUG


def test_the_pulse_relay_note_is_shown_as_last_operated_by(plugin):
    p, _, door, _ = plugin
    _live(p, door)
    p.actionPulseRelay(types.SimpleNamespace(deviceId=door.id, props={"source": "Bench test"}))
    assert door.states["lastOperatedBy"] == "Bench test"


def test_the_re_read_note_goes_into_the_log_line(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    said = []
    p.logger.info = lambda m, *a, **k: said.append(str(m))
    p.actionRefreshState(types.SimpleNamespace(deviceId=door.id, props={"source": "Hall panel"}))
    assert any("Hall panel" in m and "closed" in m for m in said), said
    assert [c for c in ind.commands if c[1] == 103] == []   # never the relay


def _no_lux_door(ind, night_var):
    d = FakeDevice(3, "No Lux Door", plugin_id="com.clives.indigoplugin.garagedoor",
                   props={"bottomContactId": "101", "topContactId": "102",
                          "relayId": "103", "garageLightId": "104",
                          "luxSensorId": "", "nightVariable": night_var})
    ind.devices.add(d)
    return d


def _open_it(p, ind, door):
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()
    ind.devices[101].states["contact"] = False
    ind.devices[102].states["contact"] = True
    p._evaluate(door.id)


def test_without_a_lux_sensor_the_light_comes_on_when_it_is_dark(plugin):
    """The fault: "Only light it when it is dark" is ticked by default, and with
    no light-level sensor the light went off on every close but never on."""
    p, ind, _, _ = plugin
    ind.variables["Nightime"].value = "true"
    door = _no_lux_door(ind, "Nightime")
    _open_it(p, ind, door)
    assert ("on", 104) in ind.commands


def test_without_a_lux_sensor_the_light_stays_off_in_daylight(plugin):
    p, ind, _, _ = plugin
    ind.variables["Nightime"].value = "false"
    door = _no_lux_door(ind, "Nightime")
    _open_it(p, ind, door)
    assert ("on", 104) not in ind.commands


def test_with_nothing_to_judge_dark_by_the_light_follows_the_door(plugin):
    p, ind, _, _ = plugin
    door = _no_lux_door(ind, "")
    _open_it(p, ind, door)
    assert ("on", 104) in ind.commands


def test_a_missing_dark_variable_is_warned_about_once(plugin):
    p, ind, _, _ = plugin
    door = _no_lux_door(ind, "NoSuchVariable")
    said = []
    p.logger.warning = lambda m, *a, **k: said.append(str(m))
    _open_it(p, ind, door)
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands
    assert len([m for m in said if "NoSuchVariable" in m]) == 1, said


def test_the_setup_check_covers_the_three_lamps(plugin, monkeypatch):
    p, ind, _, plugin_mod = plugin
    monkeypatch.setattr(plugin_mod, "log_startup_banner", None)   # needs a real server
    ind.devices.add(FakeDevice(301, "Hall Lamp", {"onState": True}))
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    door = _lamp_door(ind, "999999")          # the reference has gone
    p.startup()
    p.deviceStartComm(door)
    info, err = [], []
    p.logger.info = lambda m, *a, **k: info.append(str(m))
    p.logger.error = lambda m, *a, **k: err.append(str(m))
    p.menuTestSetup()
    assert any("PASS" in m and "signal lamp" in m and "Hall Lamp" in m for m in info), info
    assert any("PASS" in m and "second lamp" in m and "Conservatory" in m for m in info), info
    assert any("FAIL" in m and "restore reference" in m and "999999" in m for m in err), err


def test_the_setup_check_fails_a_signal_lamp_that_cannot_show_colours(plugin, monkeypatch):
    p, ind, _, plugin_mod = plugin
    monkeypatch.setattr(plugin_mod, "log_startup_banner", None)
    plain = FakeDevice(301, "Plain Lamp", {"onState": True})
    plain.supportsRGB = False
    ind.devices.add(plain)
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": True}))
    ind.devices.add(FakeDevice(303, "Reference Lamp", {"onState": True}))
    door = _lamp_door(ind, "303")
    p.startup()
    p.deviceStartComm(door)
    info, err = [], []
    p.logger.info = lambda m, *a, **k: info.append(str(m))
    p.logger.error = lambda m, *a, **k: err.append(str(m))
    p.menuTestSetup()
    assert any("signal lamp" in m and "cannot show colours" in m for m in err), err
    assert any("PASS" in m and "restore reference" in m for m in info), info


def test_the_direction_state_follows_the_end_the_door_was_last_seen_at(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"         # the fixture starts shut

    ind.devices[101].states["contact"] = False          # leaves the bottom
    p._evaluate(door.id)
    assert door.states["doorState"] == "opening" and door.states["direction"] == "opening"

    ind.devices[102].states["contact"] = True           # reaches the top
    p._evaluate(door.id)
    assert door.states["direction"] == "none"

    ind.devices[102].states["contact"] = False          # leaves the top
    p._evaluate(door.id)
    assert door.states["doorState"] == "closing" and door.states["direction"] == "closing"

    ind.devices[101].states["contact"] = True           # back at the bottom
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed" and door.states["direction"] == "none"


def test_a_plugin_started_mid_travel_says_none_until_the_door_settles(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].states["contact"] = False
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "moving"
    assert door.states["direction"] == "none"


# ══════════════════════════════════════════════════════════════════════
# v1.11 — a contact that is offline, disabled or in error is not a reading
# ══════════════════════════════════════════════════════════════════════
#
# Zigbee2MQTTBridge marks a sensor it has lost "offline" in errorState and
# leaves its last `contact` value in place. Read straight, that stale value
# kept the door "closed" with healthy sensors while the garage bridge was down.

def _said(p):
    out = {"warning": [], "info": [], "error": []}
    for level in out:
        setattr(p.logger, level, lambda m, *a, _l=level, **k: out[_l].append(str(m)))
    return out


def test_a_contact_in_error_is_unknown_not_closed(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].errorState = "offline"          # contact still True, but stale
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "Bottom Contact" in door.states["sensorProblem"]
    assert "offline" in door.states["sensorProblem"]


def test_a_disabled_contact_is_unknown(plugin):
    p, ind, door, _ = plugin
    ind.devices[102].enabled = False
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "Top Contact" in door.states["sensorProblem"]
    assert "disabled" in door.states["sensorProblem"]


def test_a_contact_whose_availability_is_offline_is_unknown(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].states["availability"] = "offline"
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False


def test_a_contact_device_that_has_gone_is_unknown_and_unhealthy(plugin):
    p, ind, door, _ = plugin
    door.pluginProps["bottomContactId"] = "999999"
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "999999" in door.states["sensorProblem"]


def test_both_contacts_going_stale_is_a_sensor_fault_not_a_closed_door(plugin):
    """The finding: the garage bridge drops, both sensors go offline, and the
    door must stop claiming closed."""
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    trig = types.SimpleNamespace(id=8, name="f", pluginTypeId="sensorFault", pluginProps={})
    p.triggerStartProcessing(trig)
    said = _said(p)
    ind.devices[101].errorState = "offline"
    ind.devices[102].errorState = "offline"
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert ("trigger", "sensorFault") in ind.commands
    hits = [m for m in said["warning"] if "Bottom Contact" in m and "Top Contact" in m]
    assert len(hits) == 1, said["warning"]
    p._evaluate(door.id)                              # said once, not every tick
    assert len([m for m in said["warning"] if "Bottom Contact" in m]) == 1


def test_a_contact_coming_back_clears_the_problem(plugin):
    p, ind, door, _ = plugin
    ind.devices[101].errorState = "offline"
    p.startup()
    p.deviceStartComm(door)
    ind.devices[101].errorState = ""
    p._evaluate(door.id)
    assert door.states["doorState"] == "closed"
    assert door.states["sensorsHealthy"] is True
    assert door.states["sensorProblem"] == ""


def test_a_contact_with_no_reading_yet_is_still_unknown_and_healthy(plugin):
    """Unchanged: a sensor that has never reported is silent, not faulty.

    Its `contact` state exists with no value yet. A device with no `contact`
    state at all is a different thing, a sensor of the wrong kind, and is
    reported (1.13.2, test_deep_review_gd2.py)."""
    p, ind, door, _ = plugin
    ind.devices[101].states["contact"] = None
    p.startup()
    p.deviceStartComm(door)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is True


def test_contradictory_contacts_still_read_unknown_and_unhealthy(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    trig = types.SimpleNamespace(id=9, name="f", pluginTypeId="sensorFault", pluginProps={})
    p.triggerStartProcessing(trig)
    ind.devices[102].states["contact"] = True         # both ends at once
    p._evaluate(door.id)
    assert door.states["doorState"] == "unknown"
    assert door.states["sensorsHealthy"] is False
    assert "cannot both be true" in door.states["sensorProblem"]
    assert ("trigger", "sensorFault") in ind.commands


def test_open_and_close_refuse_to_guess_while_the_position_is_unknown(plugin):
    """A press on a door whose position is unknown could do the opposite of
    what was asked, so Open and Close leave it alone."""
    p, ind, door, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    ind.devices[101].errorState = "offline"
    ind.devices[102].errorState = "offline"
    p.startup()
    p.deviceStartComm(door)
    ind.commands.clear()
    p.actionOpenDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    p.actionCloseDoor(types.SimpleNamespace(deviceId=door.id, props={}))
    assert [c for c in ind.commands if c[1] == 103] == []


# ══════════════════════════════════════════════════════════════════════
# v1.11 — a restart does not restart the left-open clock
# ══════════════════════════════════════════════════════════════════════

def _open_contacts(ind):
    ind.devices[101].states["contact"] = False
    ind.devices[102].states["contact"] = True


def _stamp(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def test_a_restart_keeps_the_time_the_door_was_opened(plugin):
    p, ind, door, _ = plugin
    _open_contacts(ind)
    door.states["leftClosedAt"] = _stamp(datetime.now() - timedelta(minutes=20))
    door.lastChanged = datetime.now() - timedelta(seconds=30)    # we were alive just now
    p.startup()
    p.deviceStartComm(door)
    assert door.states["openDurationMinutes"] == 20


def test_without_a_saved_time_the_bottom_contact_dates_the_opening(plugin):
    p, ind, door, _ = plugin
    _open_contacts(ind)
    ind.devices[101].lastChanged = datetime.now() - timedelta(minutes=12)
    p.startup()
    p.deviceStartComm(door)
    assert door.states["openDurationMinutes"] == 12


def test_a_saved_time_from_a_long_outage_is_not_trusted(plugin):
    """The door may have shut and opened again while nothing was watching."""
    p, ind, door, _ = plugin
    _open_contacts(ind)
    door.states["leftClosedAt"] = _stamp(datetime.now() - timedelta(hours=5))
    door.lastChanged = datetime.now() - timedelta(hours=3)
    ind.devices[101].lastChanged = datetime.now() - timedelta(minutes=7)
    p.startup()
    p.deviceStartComm(door)
    assert door.states["openDurationMinutes"] == 7


def test_an_impossible_contact_time_falls_back_to_now(plugin):
    p, ind, door, _ = plugin
    _open_contacts(ind)
    ind.devices[101].lastChanged = datetime.now() + timedelta(hours=2)
    p.startup()
    p.deviceStartComm(door)
    assert door.states["openDurationMinutes"] == 0


def test_a_restart_does_not_repeat_an_alert_already_sent(plugin):
    p, ind, door, _ = plugin
    _open_contacts(ind)
    now = datetime.now()
    door.states["leftClosedAt"] = _stamp(now - timedelta(minutes=20))
    door.states["alertLevel"] = 1
    door.states["lastAlertSent"] = _stamp(now - timedelta(minutes=5))
    door.lastChanged = now - timedelta(seconds=30)
    for tid, ev in ((10, "doorLeftOpen"), (11, "doorStillOpen")):
        p.triggerStartProcessing(types.SimpleNamespace(id=tid, name=ev, pluginTypeId=ev,
                                                       pluginProps={}))
    p.startup()
    p.deviceStartComm(door)
    assert door.states["alertLevel"] == 1
    assert [c for c in ind.commands if c[0] == "trigger"] == []


def test_the_saved_times_are_cleared_when_the_door_closes(plugin):
    p, ind, door, _ = plugin
    p.startup()
    p.deviceStartComm(door)
    _open_contacts(ind)
    p._evaluate(door.id)
    assert door.states["leftClosedAt"]
    ind.devices[101].states["contact"] = True
    ind.devices[102].states["contact"] = False
    p._evaluate(door.id)
    assert door.states["leftClosedAt"] == ""
    assert door.states["lastAlertSent"] == ""


# ══════════════════════════════════════════════════════════════════════
# v1.11 — the light is only "done" once the command has gone
# ══════════════════════════════════════════════════════════════════════

def test_a_failed_light_command_is_tried_again(plugin, monkeypatch):
    p, ind, door, plugin_mod = plugin
    clock = {"t": 1000.0}
    monkeypatch.setattr(plugin_mod.time, "time", lambda: clock["t"])
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    p.deviceStartComm(door)
    original = ind.device.turnOn
    ind.device.turnOn = lambda i: (_ for _ in ()).throw(RuntimeError("busy"))
    _open_contacts(ind)
    p._evaluate(door.id)                              # the command raises
    ind.device.turnOn = original
    clock["t"] += 120
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands, "a light command that failed must be retried"


def test_turning_shadow_mode_off_brings_the_light_into_line(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)                           # shadow: would turn it on
    assert ("on", 104) not in ind.commands
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert ("on", 104) in ind.commands, "the light must be commanded once control is live"


# ══════════════════════════════════════════════════════════════════════
# v1.11.1 — the saved Shadow Mode, and the lamps follow a mode change
# ══════════════════════════════════════════════════════════════════════

def _info_lines(p):
    said = []
    p.logger.info = lambda m, *a, **k: said.append(str(m))
    return said


@pytest.mark.parametrize("stale, saved, word", [
    ("true", False, "ENABLED"),            # Shadow Mode switched off
    ("true", "false", "ENABLED"),          # ... saved as a string, as Indigo does
    ("false", True, "SHADOW MODE"),        # Shadow Mode switched on
    ("false", "true", "SHADOW MODE"),
])
def test_the_saved_dialog_names_the_new_mode_not_the_old_one(plugin, stale, saved, word):
    """Indigo may not have copied the new values into pluginPrefs when
    closedPrefsConfigUi runs, so the log line has to come from valuesDict."""
    p, _, _, _ = plugin
    p.pluginPrefs["shadowMode"] = stale             # what pluginPrefs still holds
    said = _info_lines(p)
    p.closedPrefsConfigUi({"logLevel": "INFO", "shadowMode": saved}, False)
    line = [m for m in said if "Configuration saved" in m]
    assert len(line) == 1 and word in line[0], line


def test_a_blank_shadow_field_in_the_saved_dialog_keeps_the_current_mode(plugin):
    p, _, _, _ = plugin
    p.pluginPrefs["shadowMode"] = "false"
    said = _info_lines(p)
    p.closedPrefsConfigUi({"logLevel": "INFO"}, False)
    line = [m for m in said if "Configuration saved" in m]
    assert line and "ENABLED" in line[0], line


def _wired_lamps(ind, hall_on=False, hall_rgb=None, cons_on=False, ref=""):
    hall = FakeDevice(301, "Hall Lamp", {"onState": hall_on})
    if hall_rgb is not None:
        hall.redLevel, hall.greenLevel, hall.blueLevel = hall_rgb
        hall.brightness = 100
    ind.devices.add(hall)
    ind.devices.add(FakeDevice(302, "Conservatory", {"onOffState": cons_on}))
    ind.devices[302].onState = cons_on
    return _lamp_door(ind, ref)


def test_turning_shadow_mode_off_sets_the_lamps_for_an_open_door(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind)
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)                           # shadow: nothing sent
    assert _lamp_commands(ind) == []
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert ("on", 302) in ind.commands, "the conservatory lamp must come on"
    assert any(c[0] == "color" and c[1] == 301 and c[2] == {
        "redLevel": 100, "greenLevel": 0, "blueLevel": 0} for c in ind.commands), \
        "the hall lamp must show the open colour"


def test_the_lamp_reconcile_runs_once_not_every_tick(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind)
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    sent = len(_lamp_commands(ind))
    assert sent
    p._evaluate(door.id)
    p._evaluate(door.id)
    assert len(_lamp_commands(ind)) == sent, "a person's own change to a lamp must not be fought"


def test_the_reconcile_leaves_a_lamp_that_is_already_right(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind, hall_on=True, hall_rgb=(100, 0, 0), cons_on=False)
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert not any(c[1] == 301 for c in _lamp_commands(ind)), "the hall lamp already shows open"
    assert ("on", 302) in ind.commands, "the conservatory lamp was off and must come on"


def test_the_reconcile_leaves_both_lamps_when_both_are_right(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind, hall_on=True, hall_rgb=(100, 0, 0), cons_on=True)
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert _lamp_commands(ind) == []


def test_the_reconcile_switches_lamps_off_for_a_shut_door(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind, hall_on=True, hall_rgb=(100, 0, 0), cons_on=True)
    p.startup()
    p.deviceStartComm(door)                           # shut, shadow
    assert _lamp_commands(ind) == []
    p.pluginPrefs["shadowMode"] = "false"
    p._evaluate(door.id)
    assert ("off", 301) in ind.commands and ("off", 302) in ind.commands


def test_the_reconcile_does_nothing_in_shadow_mode(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind)
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)
    p.pluginPrefs["shadowMode"] = "false"
    p.pluginPrefs["shadowMode"] = "true"              # flipped back before a tick
    p._evaluate(door.id)
    p._evaluate(door.id)
    assert _lamp_commands(ind) == []


def test_going_back_into_shadow_mode_sends_nothing(plugin):
    p, ind, _, _ = plugin
    door = _wired_lamps(ind)
    p.pluginPrefs["shadowMode"] = "false"
    p.startup()
    _open_contacts(ind)
    p.deviceStartComm(door)
    ind.commands.clear()
    p.pluginPrefs["shadowMode"] = "true"
    p._evaluate(door.id)
    assert _lamp_commands(ind) == []
