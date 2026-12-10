#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    garage_logic.py
# Description: Every decision this plugin makes, as pure functions with no
#              Indigo import — the door's state, when to raise the alarm, when
#              to light the garage, and what to publish for HomeKit.
# Author:      CliveS & Claude Opus 5, Claude Opus 5.5
# Date:        10-12-2026
# Version:     1.7
#
# v1.7 (10-12-2026): sensor arrangements. A door may have two contacts (as
# always), one closed-end contact, or one tilt sensor on the door: the single
# sensor reads the closed end, and "open" is then worked out from a travel
# time (derive_state_single). position_source() says which kind of evidence a
# state rests on. pre_close_* read the pre-close warning settings (an action
# group, then a wait, before a remote Close). validate_door_config() checks
# the new fields.
#
# v1.6 (07-12-2026): contact_silence() says when a contact has not been heard
# from for silentContactHours (report only, the door's position is not
# changed). clean_pickers() turns a device picker's "none" ("0", "-1" or "")
# into "" so every reader can test it the same way. describe() writes whole
# sentences: a full stop, one space, "1 minute", and hours past sixty minutes.
#
# v1.5 (07-12-2026): light_decision() has no opinion on an unknown door, so a
# sensor outage no longer switches the garage light. alarm_decision() gives an
# unknown door that was last seen shut the first-alert minutes before it may
# alarm. contact_problem() takes plugin_running, so a contact whose own plugin
# has stopped is no reading. validate_door_config() checks the door's settings.
#
# v1.4 (01-11-2026): homekit_value() shows an unknown or stuck door as open,
# never leaving HomeKit on a stale "closed"; PRESS_CONFIRM_SECONDS for the
# check that a press actually moved the door.
#
# v1.3 (05-10-2026): contact_problem() and assess_door() — a contact that is
# disabled, in error or reported offline is no reading at all, so the door is
# unknown and the sensors unhealthy rather than "closed" on a stale value.
# seed_left_closed_at() lets a restart keep the time the door was opened.
#
# v1.2 (27-09-2026): the pulse length and repeat-press window are now real
# DEFAULTS, so cfg_get reads them instead of returning None; the lux threshold
# is a float so "12.5" is honoured; log_level() for the Logging level pref; and
# light_decision can judge "dark" from the Dark variable when there is no
# light-level sensor, instead of never lighting the garage at all.
#
# v1.1 (31-08-2026): REF_UNKNOWN — a restore reference that is configured but
# cannot be read is its own answer, not "off". Found live, where the reference
# still named a lamp retired months earlier: every close turned the hall and
# conservatory lamps off, and the restore branch had never once run.
#
# WHY THIS FILE EXISTS SEPARATELY
# The plugin around it is plumbing: read a device, write a state, fire an event.
# Everything that could be WRONG lives here, and none of it needs Indigo, a
# radio or a door. tests/test_garage_logic.py drives these functions directly,
# so the tests exercise what actually ships rather than a copy of it.

import math
from datetime import datetime

# ── door states ──────────────────────────────────────────────────────────
CLOSED  = "closed"
OPEN    = "open"
MOVING  = "moving"
STUCK   = "stuck"
UNKNOWN = "unknown"

# ── alert levels ─────────────────────────────────────────────────────────
ALERT_NONE   = 0
ALERT_OPEN   = 1     # left open past the first threshold
ALERT_URGENT = 2     # empty house, stuck, dark, or open a long time

DEFAULTS = {
    "travelTimeoutSeconds":  30,
    "firstAlertMinutes":     15,
    "escalateAfterMinutes":  45,
    "repeatEveryMinutes":    15,
    "urgentWhenAway":        True,
    "urgentWhenDark":        True,
    "lightOnlyIfDark":       True,
    "lightOnlyIfPresent":    False,
    "luxThreshold":          30.0,   # float: "12.5" is a fair thing to type
    "lampsFollowDoor":       True,
    # These two were read through cfg_get but missing here, so it returned None
    # for any value and the callers' `or` fell back to 1 s and 5 s every time.
    "pulseMilliseconds":        1000,
    "operationDebounceSeconds": 5,
    # A contact not heard from for this long is reported (sensorFault), but
    # its last reading is still used. 0 turns the check off. z2m's own
    # battery-device timeout is 25 hours, so this says it first. A typical
    # Zigbee contact checks in every few hours, so 17 hours allows about four
    # missed check-ins.
    "silentContactHours":       17,
    # Which sensors the door has: "two" (a contact at each end, the original
    # arrangement and the default), "closedOnly" (one contact at the closed
    # end) or "tilt" (one tilt sensor on the door). See ARRANGEMENTS.
    "sensorArrangement":        "two",
    # With one sensor, how long the door takes to run from its closed end to
    # its open end. Once it has been off the closed end this long it is taken
    # to be open.
    "singleSensorTravelSeconds": 20,
    # The pre-close warning: seconds to wait, after the action group has run,
    # before a remote Close presses the button. 0 and no group = no warning.
    "preCloseWaitSeconds":      0,
}

PULSE_MAX_MS = 10000    # a momentary press, never a held button

# ── sensor arrangements ──────────────────────────────────────────────────
ARRANGE_TWO         = "two"
ARRANGE_CLOSED_ONLY = "closedOnly"
ARRANGE_TILT        = "tilt"
ARRANGEMENTS        = (ARRANGE_TWO, ARRANGE_CLOSED_ONLY, ARRANGE_TILT)
SINGLE_ARRANGEMENTS = (ARRANGE_CLOSED_ONLY, ARRANGE_TILT)

MAX_SINGLE_TRAVEL_SECONDS = 300
PRE_CLOSE_MAX_SECONDS     = 60      # the action waits this long at most

# How long after a press from a fully open or fully closed door its end
# sensor must have let go. A reed parts within a second or two of the door
# starting to move; fifteen seconds allows for a slow opener and a slow radio.
PRESS_CONFIRM_SECONDS = 15


def cfg_get(cfg, key):
    """Read a tunable, falling back to the shipped default.

    A blank config field must never become 0 or an exception — every install
    starts with nothing filled in, and the alarm has to work anyway.
    """
    cfg = cfg or {}
    raw = cfg.get(key, None)
    default = DEFAULTS.get(key)
    if raw is None or raw == "":
        return default
    if isinstance(default, bool):
        return as_bool(raw, default)
    try:
        value = type(default)(raw)
    except (TypeError, ValueError):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default                  # "nan" and "inf" parse, and mean nothing
    return value


def pulse_seconds(cfg):
    """How long to hold the relay for one press, in seconds.

    Zero or less would be no press at all, so it falls back to the default.
    Anything past PULSE_MAX_MS is capped: a garage opener wants a press, and a
    relay held on for minutes is a fault, not a setting.
    """
    ms = cfg_get(cfg, "pulseMilliseconds")
    if ms <= 0:
        ms = DEFAULTS["pulseMilliseconds"]
    return min(ms, PULSE_MAX_MS) / 1000.0


def debounce_seconds(cfg):
    """How soon after one press another is ignored. 0 turns the check off."""
    return max(0, cfg_get(cfg, "operationDebounceSeconds"))


_LOG_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30}


def log_level(value):
    """The Logging level pref as a logging int, for the Event Log handler.

    Capped at WARNING: faults must always reach the Event Log, whatever the
    menu says. Blank or unrecognised is INFO, the shipped default.
    """
    if isinstance(value, bool):
        return 20
    if isinstance(value, (int, float)):
        return max(10, min(30, int(value)))
    s = str(value or "").strip().upper()
    if s in _LOG_LEVELS:
        return _LOG_LEVELS[s]
    try:
        return max(10, min(30, int(s)))
    except ValueError:
        return 20


def as_bool(value, default=False):
    """Coerce a value that may be a real bool, a number, or a string.

    Indigo re-serialises saved dialog values as strings, and bool("false") is
    True — which is exactly the wrong answer. An unrecognised string is unknown,
    so it returns the DEFAULT rather than silently False.
    """
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return default


def as_reed(value):
    """Read one contact sensor. True = reed made, False = apart, None = UNKNOWN.

    THE TRAP THIS EXISTS FOR: an absent state reads back as None, and in Python
    `None == False` is True. A sensor that has never reported once would
    therefore satisfy a test for "reed apart" and the door would be declared
    open or closed on the word of one working sensor and one silent one.
    Absent is never an answer here, in either direction.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    s = str(value).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return None            # a string we do not recognise is not a reading


def arrangement(cfg):
    """The door's sensor arrangement. Anything unrecognised or blank is "two".

    A door made before 1.14 has no such setting, and must keep reading two
    contacts exactly as it always did.
    """
    raw = str((cfg or {}).get("sensorArrangement") or "").strip()
    return raw if raw in ARRANGEMENTS else ARRANGE_TWO


def is_single(cfg):
    """True when the door has one sensor (a closed-end contact or a tilt sensor)."""
    return arrangement(cfg) in SINGLE_ARRANGEMENTS


def single_travel_seconds(cfg):
    """How long a one-sensor door takes to run its full travel, in seconds.

    Below the minimum (or over the maximum) is a mistake, not a setting, and
    falls back to the default: a time of 1 s would call the door open the
    moment it left the sensor.
    """
    n = cfg_get(cfg, "singleSensorTravelSeconds")
    if n < MIN_TRAVEL_SECONDS or n > MAX_SINGLE_TRAVEL_SECONDS:
        return DEFAULTS["singleSensorTravelSeconds"]
    return n


def as_flag(value):
    """True, False or None for a plain on/off reading, with no numbers but 0 and 1.

    For a tilt sensor's own state. as_reed() would read an angle of 2 degrees
    as True, and a closed door that has settled a little would then read as
    tilted, which is the one answer that must not be guessed.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("true", "1", "yes", "on"):
            return True
        if s in ("false", "0", "no", "off"):
            return False
    return None


def tilt_closed(value):
    """A tilt sensor's reading as "door is at the closed end", or None.

    A tilt sensor on the door reports tilted (True) once the door has swung
    away from upright, so closed is the opposite. Not a boolean: not a reading.
    """
    tilted = as_flag(value)
    return None if tilted is None else (not tilted)


def derive_state_single(sensor, moving_seconds=0.0, cfg=None):
    """Where a one-sensor door is, from its closed-end sensor and the clock.

    `sensor` is True when the door is at the closed end. Made means CLOSED.
    Not made means the door has left the closed end: MOVING for the travel
    time, then OPEN, which is inferred from the time and not seen. A door that
    stops part-way after that also reads OPEN, so this arrangement has no
    STUCK, and the left-open alarm is what catches it.

    Returns (state, sensors_healthy). One sensor cannot contradict itself.
    """
    closed = as_reed(sensor)
    if closed is None:
        return UNKNOWN, True          # silent sensor, not a faulty one
    if closed:
        return CLOSED, True
    if moving_seconds > single_travel_seconds(cfg):
        return OPEN, True
    return MOVING, True


def position_source(state, cfg=None, timed=False):
    """What the door's state rests on: "sensors", "sensor" or "timer".

    "sensors": two contacts, so every settled position is seen. "sensor": one
    sensor, and the state is what it sees (or no position at all). "timer": a
    one-sensor door shown as open, which is worked out from the travel time,
    or (timed) one shown as travelling because the button was pressed, which
    is worked out from the press and the travel time.
    """
    if not is_single(cfg):
        return "sensors"
    return "timer" if (state == OPEN or timed) else "sensor"


def pre_close_group(cfg):
    """The action group to run before a remote close, as an id string, or ""."""
    return _picked((cfg or {}).get("preCloseActionGroupId"))


def pre_close_wait(cfg):
    """Seconds to wait after the warning, 0 to PRE_CLOSE_MAX_SECONDS."""
    return max(0, min(cfg_get(cfg, "preCloseWaitSeconds"), PRE_CLOSE_MAX_SECONDS))


def pre_close_active(cfg):
    """True when a remote close is to be warned of or delayed."""
    return bool(pre_close_group(cfg)) or pre_close_wait(cfg) > 0


def derive_state(bottom_contact, top_contact, moving_seconds=0.0, cfg=None):
    """Work out where the door is from its two position sensors.

    Mirrors Garage_Door_Controller.py's get_door_state(). Both sensors report
    whether the door is at THAT END of its travel, so `contact` means the reed
    is made. Note this is the exact inverse of the devices' own `onState`, which
    is why nothing here touches onState.

    Returns (state, sensors_healthy).
    """
    bottom = as_reed(bottom_contact)
    top    = as_reed(top_contact)

    if bottom is None or top is None:
        return UNKNOWN, True          # silent sensor, not a faulty one

    if bottom and top:
        # The door cannot be at the bottom and the top at once. One sensor is
        # lying, or a magnet has come adrift.
        return UNKNOWN, False

    if bottom and not top:
        return CLOSED, True
    if top and not bottom:
        return OPEN, True

    # Neither reed made: the door is between the two ends. That is normal for
    # about twenty seconds and a problem after that.
    timeout = cfg_get(cfg, "travelTimeoutSeconds")
    if moving_seconds > timeout:
        return STUCK, True
    return MOVING, True


CONTRADICTION = ("both contact sensors report the door is at their end, "
                 "which cannot both be true")


def contact_problem(enabled=True, error_state="", availability=None,
                    plugin_running=True):
    """Why a contact sensor's reading cannot be used, or None if it can.

    A sensor's plugin can lose it and keep its last value: Zigbee2MQTTBridge
    sets the device's error to "offline" and leaves `contact` as it was. Read
    straight, that stale value is indistinguishable from a live one, so a
    garage bridge that dropped left the door "closed" with healthy sensors.
    Disabled, in error, or reported offline: none of these is a reading.

    plugin_running False means the sensor's own plugin has stopped. A stopped
    plugin marks nothing in error, it simply stops writing, so every state it
    owns keeps its last value and reads exactly like a live one (1.13.1).
    """
    if enabled is False:
        return "is disabled"
    if plugin_running is False:
        return "belongs to a plugin that is not running"
    err = str(error_state or "").strip()
    if err:
        return "is offline" if err.lower() == "offline" else f"is in error ({err})"
    if str(availability or "").strip().lower() == "offline":
        return "is offline"
    return None


def contact_silence(last_seen, now, limit_hours):
    """Why a contact counts as silent, or None.

    last_seen is the contact's own "last heard from" state: Zigbee2MQTT
    Bridge writes `lastSeen` as local "YYYY-MM-DD HH:MM:SS"; an epoch in
    seconds or milliseconds is read too. A sensor with no such state, or one
    that cannot be read, is never called silent: many contacts (Z-Wave, a
    wired input) have nothing of the kind. Not lastChanged, which moves on any
    state write, including a bridge restart re-publishing old values.

    A silent contact is reported, not ignored: the reading it last gave may
    still be right, and a door that has not moved sends nothing.
    """
    try:
        limit = float(limit_hours)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(limit) or limit <= 0:
        return None
    seen = None
    if isinstance(last_seen, bool):
        seen = None
    elif isinstance(last_seen, (int, float)):
        seen = float(last_seen)
        if seen > 1e11:
            seen /= 1000.0                     # milliseconds
    else:
        seen = parse_stamp(last_seen)
    if seen is None or not math.isfinite(seen) or seen <= 0:
        return None
    if (now - seen) < limit * 3600:
        return None
    hours = int(limit) if float(limit).is_integer() else limit
    unit = "hour" if hours == 1 else "hours"
    return f"has not been heard from for more than {hours} {unit}"


def assess_door(bottom_contact, top_contact, moving_seconds=0.0, cfg=None,
                bottom_problem=None, top_problem=None):
    """derive_state, plus what is wrong with the sensors.

    Returns (state, sensors_healthy, problem). A contact that cannot be used
    (bottom_problem / top_problem, each a sentence naming the sensor) makes
    the door UNKNOWN and the sensors unhealthy, whatever its last value said.
    A sensor that simply has no reading yet stays unknown and healthy, as it
    always has; two contacts that contradict each other stay unknown and
    unhealthy. `problem` is "" when there is nothing to say.
    """
    if is_single(cfg):
        # One sensor: the top contact, if one is still set, plays no part.
        if bottom_problem:
            return UNKNOWN, False, bottom_problem
        state, healthy = derive_state_single(bottom_contact, moving_seconds, cfg)
        return state, healthy, ""
    problems = [p for p in (bottom_problem, top_problem) if p]
    if problems:
        return UNKNOWN, False, " and ".join(problems)
    state, healthy = derive_state(bottom_contact, top_contact, moving_seconds, cfg)
    return state, healthy, ("" if healthy else CONTRADICTION)


STAMP_FORMAT = "%Y-%m-%d %H:%M:%S"
SEED_MAX_AGE_S   = 30 * 86400   # a door "open for a month" is a bad clock, not a door
SEED_HEARTBEAT_S = 30 * 60      # the plugin was watching this recently enough to trust
SEED_SKEW_S      = 60


def parse_stamp(text):
    """A state written as STAMP_FORMAT, back to epoch seconds, or None."""
    try:
        return datetime.strptime(str(text or "").strip(), STAMP_FORMAT).timestamp()
    except (TypeError, ValueError):
        return None


def seed_left_closed_at(now, stored=None, heartbeat=None, contact_changed=None,
                        contact_usable=True):
    """When an already-open door left closed, for a plugin that has just started.

    Returns (epoch, source), source being "stored", "contact" or "now".

    - "stored": the time this plugin saved before it stopped. Trusted only if
      the door device was written recently (`heartbeat`, its lastChanged — an
      open door's minute counter is rewritten every minute), because during a
      long outage the door could have shut and opened again unseen.
    - "contact": the bottom contact's lastChanged. Any later state write on
      that device moves it forward, never back, so it can only UNDER-state how
      long the door has been open — late, never early.
    - "now": nothing believable, so the clock starts again, as it always did.
    Every candidate must be in the past and less than SEED_MAX_AGE_S old.
    """
    def sane(t):
        return t is not None and (now - SEED_MAX_AGE_S) <= t <= (now + SEED_SKEW_S)

    if (sane(stored) and heartbeat is not None
            and -SEED_SKEW_S <= (now - heartbeat) <= SEED_HEARTBEAT_S):
        return min(stored, now), "stored"
    if contact_usable and sane(contact_changed):
        return min(contact_changed, now), "contact"
    return now, "now"


OPENING = "opening"
CLOSING = "closing"
NO_DIRECTION = "none"


def door_direction(state, last_settled):
    """Which way a door that is between its two ends is travelling.

    The door was last SEEN at one end, so it is heading for the other: seen
    closed means it is opening, seen open means it is closing. Only a door that
    is moving (or stuck part-way, still pointing the way it went) has a
    direction, and a plugin that starts while the door is already between the
    ends has not seen it settle, so it says "none" rather than guess.
    """
    if state not in (MOVING, STUCK):
        return NO_DIRECTION
    if last_settled == CLOSED:
        return OPENING
    if last_settled == OPEN:
        return CLOSING
    return NO_DIRECTION


def published_state(state, direction):
    """The door's state as everything outside the plugin sees it.

    Inside, the door is simply "moving"; outside it is opening or closing
    whenever the direction is known, so a trigger, a dashboard or a script
    never has to work the direction out for itself. Only a door whose
    direction is unknown (the plugin started mid-travel) stays "moving".
    """
    if state == MOVING:
        if direction == OPENING:
            return OPENING
        if direction == CLOSING:
            return CLOSING
    return state


def is_shut(state):
    """Only CLOSED counts as shut. Unknown is not reassurance."""
    return state == CLOSED


def alarm_decision(state, open_minutes, away, night, cfg=None,
                   last_level=ALERT_NONE, last_notified_minutes=None,
                   unknown_after_closed=False):
    """Decide the alert level, and whether to say something about it now.

    Urgency is not a flat fifteen minutes. A door open in daylight with somebody
    home is an oversight. The same door with the house empty is a different
    event and should not wait.

    unknown_after_closed: the door is unknown because its sensors dropped out
    while it was seen shut. Unknown is still not reassurance, so it can alarm,
    but only once the first-alert minutes have passed. Until 1.13.1 an empty
    house made it urgent on the first tick of a sensor outage, on a door that
    had not moved.

    Returns (level, notify).
    """
    if is_shut(state):
        return ALERT_NONE, False

    first    = cfg_get(cfg, "firstAlertMinutes")
    escalate = cfg_get(cfg, "escalateAfterMinutes")
    repeat   = cfg_get(cfg, "repeatEveryMinutes")

    if state == UNKNOWN and unknown_after_closed and open_minutes < first:
        return ALERT_NONE, False

    if state == STUCK:
        level = ALERT_URGENT                       # jammed part-way, tell me now
    elif away and cfg_get(cfg, "urgentWhenAway"):
        level = ALERT_URGENT                       # empty house: a security event
    elif open_minutes >= escalate:
        level = ALERT_URGENT
    elif open_minutes >= first:
        level = ALERT_URGENT if (night and cfg_get(cfg, "urgentWhenDark")) else ALERT_OPEN
    else:
        level = ALERT_NONE

    if level == ALERT_NONE:
        return level, False

    # Say it once, then only when it gets worse or the repeat interval passes.
    if level > last_level:
        return level, True
    if last_notified_minutes is None:
        return level, True
    if repeat > 0 and (open_minutes - last_notified_minutes) >= repeat:
        return level, True
    return level, False


def light_decision(state, present, lux, cfg=None, dark=None, lux_configured=True):
    """Should the garage light be on?

    On when the door is not shut and it is dark enough to want it, off the
    moment the door closes. Presence-gating is available but OFF by default:
    a light that waits until it is certain somebody is in the garage leaves
    you standing in the dark, which is not what a garage light is for.

    With no light-level sensor configured (lux_configured False), "dark" comes
    from the Dark variable instead (`dark`: True, False or None). If that
    cannot be read either, there is nothing to judge darkness by, so the light
    comes on whenever the door opens. Until v1.8 this case returned None, and
    the light was switched off on every close but never on.

    An unknown door is no opinion: the sensors have dropped out, and the door
    has not been seen to move. Until 1.13.1 it counted as not shut, so a
    sensor outage after dark switched the garage light on for its length.

    Returns True (on), False (off), or None (no opinion — leave it alone).
    """
    if state == UNKNOWN:
        return None
    if is_shut(state):
        return False

    if cfg_get(cfg, "lightOnlyIfPresent"):
        p = as_reed(present)
        if p is None:
            return None                # no presence reading: do not guess
        if not p:
            return False

    if cfg_get(cfg, "lightOnlyIfDark") and not lux_configured:
        if as_reed(dark) is False:
            return False                   # the Dark variable says it is light
    elif cfg_get(cfg, "lightOnlyIfDark"):
        # A sensor IS configured: a missing reading is a gap, not an answer.
        if lux is None or lux == "":
            return None                # no lux reading: do not guess
        try:
            if float(lux) > cfg_get(cfg, "luxThreshold"):
                return False
        except (TypeError, ValueError):
            return None

    return True


# ── lamp signalling ──────────────────────────────────────────────────────
# The house lamps that announce the door: blue while it moves, red while it is
# open, and on closing they go back to matching a reference lamp elsewhere in
# the house. Ported from Garage_Door_Controller.py so the scripts can retire.
#
# Every part is optional. A plugin that carries one house's decoration is no
# use to anyone else, so nothing here fires unless the devices are configured,
# and "no opinion" is a first-class answer.

HALL_MOVING  = "moving"
HALL_OPEN    = "open"
HALL_RESTORE = "restore"
HALL_OFF     = "off"


class _RefUnknown:
    """A restore reference IS configured, and could not be read.

    This has to be its own value because the two states it sits between are
    already spoken for: None means "no reference configured at all", which is
    a shut door with nothing to restore to and therefore lamps off; False
    means "the reference is there and it says off", same answer by a different
    route. A configured reference pointing at a device that has been deleted,
    renamed away or never reports gives NEITHER answer, and treating it as
    off is how the lamps get switched out from under somebody.

    Falsy on purpose: any path that has not been taught about this value
    behaves exactly as it did before rather than wrongly restoring.
    """

    __slots__ = ()

    def __bool__(self):
        return False

    def __repr__(self):
        return "REF_UNKNOWN"


REF_UNKNOWN = _RefUnknown()


def lamp_plan(state, restore_reference_on=None, cfg=None):
    """What the lamps should do for a given door state.

    Returns {"hall": <HALL_* or None>, "conservatory": True/False/None}, where
    None means leave it alone. Pure — the plugin turns this into commands.
    """
    if not cfg_get(cfg, "lampsFollowDoor"):
        return {"hall": None, "conservatory": None}

    if state in (MOVING, UNKNOWN):
        # Moving is a transient. Say so on the hall lamp and touch nothing else,
        # or the conservatory flickers on every pass of the door.
        return {"hall": HALL_MOVING, "conservatory": None}

    if state == OPEN:
        return {"hall": HALL_OPEN, "conservatory": True}

    if state == CLOSED:
        # Closing restores the house to whatever the reference lamp says. With
        # no reference configured, "off" is the sane reading of a shut door.
        if restore_reference_on is REF_UNKNOWN:
            # A reference was configured and could not be read — the device has
            # been deleted, or has never reported. That is not the same as the
            # reference saying "off", and acting on it switches lamps out from
            # under somebody on the word of a reading we never got. Leave both
            # alone and let the plugin say so in the log.
            return {"hall": None, "conservatory": None}
        if restore_reference_on:
            return {"hall": HALL_RESTORE, "conservatory": True}
        return {"hall": HALL_OFF, "conservatory": False}

    if state == STUCK:
        # Leave the signal showing. A stuck door should not look tidy.
        return {"hall": HALL_MOVING, "conservatory": None}

    return {"hall": None, "conservatory": None}


def parse_rgb(text, default=(100, 100, 100)):
    """Read an "R,G,B" config field into three 0-100 ints.

    Config fields are free text, so this has to survive anything: blanks,
    spaces, too few values, junk, and numbers outside the range.
    """
    if text is None:
        return default
    parts = [p.strip() for p in str(text).replace(";", ",").split(",")]
    parts = [p for p in parts if p != ""]
    if len(parts) < 3:
        return default
    out = []
    for p in parts[:3]:
        try:
            out.append(max(0, min(100, int(float(p)))))
        except (TypeError, ValueError):
            return default
    return tuple(out)


def homekit_value(state, invert=True):
    """What to write to the HomeKit mirror variable.

    HomeKitLink-Siri maps ON to Closed here, so the variable runs inverted
    against every instinct: "on" means the garage is SHUT.

    HomeKit has only open and closed, no "unknown". Until v1.12 an unknown or
    stuck door published nothing, which left the variable on its last value —
    so a door that was closed when its sensors dropped went on showing Closed
    in the Home app for the whole outage. Now only a PROVEN closed door shows
    closed; unknown and stuck show open. MOVING still returns None: it is a
    transient of about twenty seconds, and the door reaching an end (or going
    stuck) settles it.
    """
    if state == CLOSED:
        return "on" if invert else "off"
    if state in (OPEN, UNKNOWN, STUCK):
        return "off" if invert else "on"
    return None


# The door's device pickers, with the name a person knows each one by. The relay
# must be none of the others: a light or lamp that is really the door relay
# would press the door every time the light logic switched it.
DEVICE_FIELDS = (
    ("bottomContactId",    "bottom contact"),
    ("topContactId",       "top contact"),
    ("presenceSensorId",   "presence sensor"),
    ("garageLightId",      "garage light"),
    ("luxSensorId",        "light-level sensor"),
    ("hallLampId",         "signal lamp"),
    ("conservatoryId",     "second lamp"),
    ("restoreReferenceId", "restore reference"),
)

MIN_TRAVEL_SECONDS = 5


# Every device picker on the door, the relay included.
PICKER_FIELDS = (("relayId",) + tuple(key for key, _ in DEVICE_FIELDS)
                 + ("preCloseActionGroupId",))

# What a picker holds when nothing is picked. Indigo drops a list item whose
# value is "", so "- none -" carries "0" (1.13.2); "" and "-1" still mean the
# same, for settings saved before.
NONE_PICKED = "0"


def _picked(value):
    """A device picker's value, or "" when nothing is picked."""
    s = str(value if value is not None else "").strip()
    return "" if s in ("", "0", "-1") else s


picked = _picked


def clean_pickers(props):
    """The door's settings with every unpicked device picker as "".

    Until 1.13.2 the "- none -" item was "", and Indigo drops a list item
    with that value, so an optional device could not be cleared. It is "0"
    now, and "0" is truthy, so every `if not props.get(key)` in the plugin
    would have read it as a device. Cleaning once, where the settings are
    read, keeps every one of those tests right.
    """
    out = dict(props or {})
    for key in PICKER_FIELDS:
        if key in out:
            out[key] = _picked(out[key])
    return out


def _whole_number(value):
    """(number, ok) for a textfield: (None, True) when blank."""
    s = str(value if value is not None else "").strip()
    if s == "":
        return None, True
    try:
        return int(s), True
    except ValueError:
        return None, False


def validate_door_config(values):
    """Check a door's settings. Returns {field id: plain-English error}.

    Blank numbers are fine: they fall back to the shipped defaults. Until
    1.13.1 nothing was checked, so a travel time of 0 made every journey look
    stuck, and the door relay could be picked as the garage light.
    """
    values = values or {}
    errors = {}

    relay = _picked(values.get("relayId"))
    if relay:
        for key, name in DEVICE_FIELDS:
            if _picked(values.get(key)) == relay:
                errors[key] = (f"This is the door relay. Pick a different device for the "
                               f"{name}, or the door would be pressed whenever it is switched.")

    chosen = str(values.get("sensorArrangement") or "").strip()
    if chosen and chosen not in ARRANGEMENTS:
        errors["sensorArrangement"] = "Pick one of the choices in the list."
    single = arrangement(values) in SINGLE_ARRANGEMENTS

    bottom = _picked(values.get("bottomContactId"))
    top    = _picked(values.get("topContactId"))
    if (not single and bottom and top and bottom == top
            and "topContactId" not in errors):
        errors["topContactId"] = ("The top and bottom contacts must be two different sensors, "
                                  "one at each end of the door's travel.")

    travel, ok = _whole_number(values.get("travelTimeoutSeconds"))
    if not ok or (travel is not None and travel < MIN_TRAVEL_SECONDS):
        errors["travelTimeoutSeconds"] = (
            f"Enter a whole number of seconds, {MIN_TRAVEL_SECONDS} or more. A smaller "
            f"figure makes every journey look stuck.")

    run, ok_run = _whole_number(values.get("singleSensorTravelSeconds"))
    if not ok_run or (run is not None and not (
            MIN_TRAVEL_SECONDS <= run <= MAX_SINGLE_TRAVEL_SECONDS)):
        errors["singleSensorTravelSeconds"] = (
            f"Enter a whole number of seconds from {MIN_TRAVEL_SECONDS} to "
            f"{MAX_SINGLE_TRAVEL_SECONDS}: the time the door takes to run from its "
            f"closed end to fully open.")

    wait, ok_wait = _whole_number(values.get("preCloseWaitSeconds"))
    if not ok_wait or (wait is not None and not (0 <= wait <= PRE_CLOSE_MAX_SECONDS)):
        errors["preCloseWaitSeconds"] = (
            f"Enter a whole number of seconds from 0 to {PRE_CLOSE_MAX_SECONDS}. "
            f"0 means the door closes as soon as the warning has run.")

    first, ok_first = _whole_number(values.get("firstAlertMinutes"))
    if not ok_first or (first is not None and first < 1):
        errors["firstAlertMinutes"] = ("Enter a whole number of minutes, 1 or more. "
                                       "0 would raise the alarm every time the door opens.")

    escalate, ok_esc = _whole_number(values.get("escalateAfterMinutes"))
    if not ok_esc:
        errors["escalateAfterMinutes"] = "Enter a whole number of minutes."
    elif escalate is not None and ok_first:
        start = first if first is not None else DEFAULTS["firstAlertMinutes"]
        if escalate < start:
            errors["escalateAfterMinutes"] = (
                f"The alarm cannot become urgent before it first goes off. Enter "
                f"{start} minutes or more.")

    silent, ok_silent = _whole_number(values.get("silentContactHours"))
    if not ok_silent or (silent is not None and silent < 0):
        errors["silentContactHours"] = ("Enter a whole number of hours, or 0 to turn the "
                                        "check off.")

    return errors


def duration_words(minutes):
    """A span as a person says it: "1 minute", "2 hours and 5 minutes"."""
    try:
        total = max(0, int(minutes))
    except (TypeError, ValueError, OverflowError):
        total = 0
    hours, mins = divmod(total, 60)

    def plural(n, word):
        return f"{n} {word}" if n == 1 else f"{n} {word}s"

    if hours and mins:
        return f"{plural(hours, 'hour')} and {plural(mins, 'minute')}"
    if hours:
        return plural(hours, "hour")
    return plural(mins, "minute")


def describe(state, open_minutes=None, away=False, night=False, direction=NO_DIRECTION,
             tail=""):
    """Plain English sentences for a log or a notification.

    tail is added to the first sentence before its full stop, e.g.
    ", as it was before its position was lost". Until 1.13.2 the head had no
    full stop, the extra sentences followed two spaces, and one minute read
    "1 minutes".
    """
    if state == CLOSED:
        return f"Garage door is closed{tail}."

    if state == STUCK:
        head = "Garage door is stuck part-way"
    elif state == MOVING:
        head = ("Garage door is opening" if direction == OPENING
                else "Garage door is closing" if direction == CLOSING
                else "Garage door is moving")
    elif state == UNKNOWN:
        head = "Garage door position is unknown"
    else:
        head = "Garage door is open"

    if open_minutes is not None and open_minutes >= 1:
        span = duration_words(open_minutes)
        if state == OPEN:
            head = f"Garage door has been open for {span}"
        else:
            head += f", and it has not been seen shut for {span}"

    sentences = [f"{head}{tail}."]
    if away:
        sentences.append("Nobody is home.")
    if night:
        sentences.append("It is dark.")
    return " ".join(sentences)
