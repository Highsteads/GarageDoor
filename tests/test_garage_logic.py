#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_garage_logic.py
# Description: Contract tests for the garage door's decisions — state, alarm,
#              light, and the HomeKit mirror.
# Author:      CliveS & Claude Opus 5
# Date:        02-08-2026
# Version:     1.0
#
# Run: python3 -m pytest tests -q     (or tests/run.sh for the full gate)

import os
import sys

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "GarageDoor.indigoPlugin", "Contents", "Server Plugin"))

import garage_logic as g  # noqa: E402


# ══════════════════════════════════════════════════════════════════════
# Reading the two position sensors
# ══════════════════════════════════════════════════════════════════════

def test_closed_is_bottom_reed_made_only():
    assert g.derive_state(True, False) == (g.CLOSED, True)


def test_open_is_top_reed_made_only():
    assert g.derive_state(False, True) == (g.OPEN, True)


def test_both_reeds_apart_is_moving():
    assert g.derive_state(False, False) == (g.MOVING, True)


def test_moving_past_the_travel_timeout_is_stuck():
    assert g.derive_state(False, False, moving_seconds=31) == (g.STUCK, True)
    # And not a moment before — the boundary is where a real door lives.
    assert g.derive_state(False, False, moving_seconds=30) == (g.MOVING, True)


def test_both_reeds_made_is_a_sensor_fault():
    """A door cannot be at the bottom and the top at once."""
    state, healthy = g.derive_state(True, True)
    assert state == g.UNKNOWN
    assert healthy is False


@pytest.mark.parametrize("bottom, top", [
    (None, True), (True, None), (None, None),
    ("", True), ("n/a", False),
])
def test_a_silent_sensor_never_yields_a_position(bottom, top):
    """THE trap. `None == False` is True in Python, so a sensor that has never
    reported would otherwise satisfy a test for 'reed apart' and the door would
    be declared open or closed on one working sensor and one dead one."""
    state, healthy = g.derive_state(bottom, top)
    assert state == g.UNKNOWN
    assert healthy is True          # silent, not faulty — a different problem


def test_string_booleans_from_the_v2_api_are_understood():
    """Custom states can arrive as the strings "True"/"False"."""
    assert g.derive_state("true", "false") == (g.CLOSED, True)
    assert g.derive_state("False", "True") == (g.OPEN, True)
    assert g.derive_state(0, 1) == (g.OPEN, True)


def test_unknown_is_not_reassurance():
    assert g.is_shut(g.CLOSED) is True
    for s in (g.OPEN, g.MOVING, g.STUCK, g.UNKNOWN):
        assert g.is_shut(s) is False


# ══════════════════════════════════════════════════════════════════════
# The alarm
# ══════════════════════════════════════════════════════════════════════

def test_a_closed_door_never_alarms():
    level, notify = g.alarm_decision(g.CLOSED, 999, away=True, night=True)
    assert (level, notify) == (g.ALERT_NONE, False)


def test_quiet_until_the_first_threshold():
    level, notify = g.alarm_decision(g.OPEN, 14, away=False, night=False)
    assert (level, notify) == (g.ALERT_NONE, False)


def test_first_alert_at_fifteen_minutes():
    level, notify = g.alarm_decision(g.OPEN, 15, away=False, night=False)
    assert level == g.ALERT_OPEN
    assert notify is True


def test_an_empty_house_is_urgent_immediately():
    """Not an oversight — a different event, and it should not wait 15 minutes."""
    level, notify = g.alarm_decision(g.OPEN, 0, away=True, night=False)
    assert level == g.ALERT_URGENT
    assert notify is True


def test_stuck_part_way_is_urgent_immediately():
    level, notify = g.alarm_decision(g.STUCK, 0, away=False, night=False)
    assert level == g.ALERT_URGENT
    assert notify is True


def test_dark_escalates_at_the_first_threshold_not_before():
    assert g.alarm_decision(g.OPEN, 14, False, True)[0] == g.ALERT_NONE
    assert g.alarm_decision(g.OPEN, 15, False, True)[0] == g.ALERT_URGENT


def test_long_enough_is_urgent_on_its_own():
    assert g.alarm_decision(g.OPEN, 44, False, False)[0] == g.ALERT_OPEN
    assert g.alarm_decision(g.OPEN, 45, False, False)[0] == g.ALERT_URGENT


def test_it_does_not_nag_every_tick():
    """Having said it at 15 minutes, it stays quiet until the repeat interval."""
    _, notify = g.alarm_decision(g.OPEN, 16, False, False,
                                 last_level=g.ALERT_OPEN, last_notified_minutes=15)
    assert notify is False
    _, notify = g.alarm_decision(g.OPEN, 30, False, False,
                                 last_level=g.ALERT_OPEN, last_notified_minutes=15)
    assert notify is True


def test_getting_worse_always_speaks_up():
    """Escalation must not be swallowed by the repeat interval."""
    level, notify = g.alarm_decision(g.OPEN, 46, False, False,
                                     last_level=g.ALERT_OPEN, last_notified_minutes=45)
    assert level == g.ALERT_URGENT
    assert notify is True


def test_a_door_that_is_merely_moving_still_counts_as_not_shut():
    """Fifteen minutes of 'moving' is a real problem, whatever the label."""
    assert g.alarm_decision(g.MOVING, 15, False, False)[0] == g.ALERT_OPEN


# ══════════════════════════════════════════════════════════════════════
# Config handling — every install starts blank
# ══════════════════════════════════════════════════════════════════════

def test_blank_config_falls_back_to_the_shipped_defaults():
    for cfg in ({}, None, {"firstAlertMinutes": ""}, {"firstAlertMinutes": None}):
        assert g.cfg_get(cfg, "firstAlertMinutes") == 15


def test_junk_in_a_numeric_field_does_not_raise():
    assert g.cfg_get({"firstAlertMinutes": "abc"}, "firstAlertMinutes") == 15
    assert g.cfg_get({"travelTimeoutSeconds": "  "}, "travelTimeoutSeconds") == 30


def test_numbers_stored_as_strings_are_honoured():
    """Indigo re-serialises a saved dialog value as a string."""
    assert g.cfg_get({"firstAlertMinutes": "5"}, "firstAlertMinutes") == 5
    assert g.alarm_decision(g.OPEN, 5, False, False,
                            cfg={"firstAlertMinutes": "5"})[0] == g.ALERT_OPEN


def test_the_string_false_is_false_not_true():
    assert g.as_bool("false") is False
    assert g.as_bool("False") is False
    assert g.as_bool("true") is True


def test_an_unrecognised_string_returns_the_default():
    """Unknown is not False — that silently flipped default-on settings off."""
    assert g.as_bool("wibble", default=True) is True
    assert g.as_bool("wibble", default=False) is False


def test_away_urgency_can_be_turned_off():
    cfg = {"urgentWhenAway": False}
    assert g.alarm_decision(g.OPEN, 0, away=True, night=False, cfg=cfg)[0] == g.ALERT_NONE


# ══════════════════════════════════════════════════════════════════════
# The garage light
# ══════════════════════════════════════════════════════════════════════

def test_light_comes_on_when_someone_is_there_and_it_is_dark():
    assert g.light_decision(g.OPEN, present=True, lux=5) is True


def test_light_stays_off_in_daylight():
    assert g.light_decision(g.OPEN, present=True, lux=500) is False


def test_by_default_the_light_does_not_wait_for_a_person():
    """A garage light that waits until it is sure somebody is in there leaves
    you standing in the doorway in the dark. On when the door opens and it is
    dark enough, off when it shuts."""
    assert g.light_decision(g.OPEN, present=False, lux=5) is True
    assert g.light_decision(g.OPEN, present=None,  lux=5) is True
    assert g.light_decision(g.CLOSED, present=True, lux=5) is False


def test_presence_gating_still_works_when_asked_for():
    cfg = {"lightOnlyIfPresent": True}
    assert g.light_decision(g.OPEN, present=False, lux=5, cfg=cfg) is False
    assert g.light_decision(g.OPEN, present=True,  lux=5, cfg=cfg) is True
    assert g.light_decision(g.OPEN, present=None,  lux=5, cfg=cfg) is None


def test_light_goes_off_when_the_door_shuts():
    assert g.light_decision(g.CLOSED, present=True, lux=5) is False


def test_no_opinion_without_a_light_reading():
    """A missing lux reading means leave the light alone, not guess at it."""
    assert g.light_decision(g.OPEN, present=True, lux=None) is None
    assert g.light_decision(g.OPEN, present=True, lux="dim") is None


def test_gates_can_be_turned_off_individually():
    cfg = {"lightOnlyIfPresent": False, "lightOnlyIfDark": False}
    assert g.light_decision(g.OPEN, present=None, lux=None, cfg=cfg) is True


def test_the_lux_threshold_is_honoured_at_the_boundary():
    cfg = {"luxThreshold": 400}
    assert g.light_decision(g.OPEN, None, 399, cfg) is True
    assert g.light_decision(g.OPEN, None, 400, cfg) is True    # not brighter than
    assert g.light_decision(g.OPEN, None, 401, cfg) is False


# ══════════════════════════════════════════════════════════════════════
# The HomeKit mirror
# ══════════════════════════════════════════════════════════════════════

def test_homekit_variable_is_inverted():
    """HomeKitLink maps ON to Closed, so "on" means shut. Easy to get backwards."""
    assert g.homekit_value(g.CLOSED) == "on"
    assert g.homekit_value(g.OPEN) == "off"


def test_homekit_inversion_is_optional():
    assert g.homekit_value(g.CLOSED, invert=False) == "off"
    assert g.homekit_value(g.OPEN, invert=False) == "on"


def test_a_moving_door_publishes_nothing():
    """A transient: the door reaching an end, or going stuck, settles it."""
    assert g.homekit_value(g.MOVING) is None


@pytest.mark.parametrize("state", [g.STUCK, g.UNKNOWN])
@pytest.mark.parametrize("invert", [True, False])
def test_an_uncertain_door_shows_open_never_closed(state, invert):
    """Never tell HomeKit the garage is shut when we do not know that — and
    since v1.12, do not leave it on a stale "closed" either: HomeKit has no
    "unknown", so the safe answer is open. (Until v1.12 this published None
    and the variable kept its last value.)"""
    assert g.homekit_value(state, invert) == g.homekit_value(g.OPEN, invert)


# ══════════════════════════════════════════════════════════════════════
# Wording
# ══════════════════════════════════════════════════════════════════════

def test_the_message_says_what_is_wrong():
    assert g.describe(g.CLOSED) == "Garage door is closed."
    assert "stuck part-way" in g.describe(g.STUCK)
    assert "for 20 minutes" in g.describe(g.OPEN, open_minutes=20)
    msg = g.describe(g.OPEN, open_minutes=20, away=True, night=True)
    assert "Nobody is home." in msg and "It is dark." in msg


def test_a_freshly_opened_door_does_not_claim_zero_minutes():
    assert "minutes" not in g.describe(g.OPEN, open_minutes=0)


# ══════════════════════════════════════════════════════════════════════
# Lamp signalling — ported from the retired controller script
# ══════════════════════════════════════════════════════════════════════

def test_moving_signals_on_the_hall_lamp_only():
    """The conservatory must not flicker on every pass of the door."""
    assert g.lamp_plan(g.MOVING) == {"hall": g.HALL_MOVING, "conservatory": None}


def test_open_lights_both():
    assert g.lamp_plan(g.OPEN) == {"hall": g.HALL_OPEN, "conservatory": True}


def test_closing_restores_to_the_reference_lamp():
    assert g.lamp_plan(g.CLOSED, restore_reference_on=True) == \
        {"hall": g.HALL_RESTORE, "conservatory": True}
    assert g.lamp_plan(g.CLOSED, restore_reference_on=False) == \
        {"hall": g.HALL_OFF, "conservatory": False}


def test_closing_with_no_reference_turns_things_off():
    """A shut door with nothing to restore to means off, not 'leave it on'."""
    assert g.lamp_plan(g.CLOSED, restore_reference_on=None) == \
        {"hall": g.HALL_OFF, "conservatory": False}


def test_a_stuck_door_keeps_signalling():
    """It should not look tidy while it is jammed part-way."""
    assert g.lamp_plan(g.STUCK)["hall"] == g.HALL_MOVING


def test_lamps_can_be_switched_off_entirely():
    assert g.lamp_plan(g.OPEN, cfg={"lampsFollowDoor": False}) == \
        {"hall": None, "conservatory": None}


@pytest.mark.parametrize("text, want", [
    ("100,0,0",    (100, 0, 0)),
    (" 0 , 0 ,100", (0, 0, 100)),
    ("0;0;100",    (0, 0, 100)),
])
def test_colour_fields_are_read_forgivingly(text, want):
    assert g.parse_rgb(text) == want


@pytest.mark.parametrize("junk", ["", None, "red", "1,2", "a,b,c"])
def test_a_junk_colour_field_falls_back_rather_than_raising(junk):
    """Config fields are free text. Nothing here may throw at 3am."""
    assert g.parse_rgb(junk, default=(1, 2, 3)) == (1, 2, 3)


def test_colour_values_are_clamped_to_range():
    assert g.parse_rgb("999,-5,50") == (100, 0, 50)


def test_a_configured_but_unreadable_reference_is_not_off():
    """The live fault, 31-Aug-2026: the reference still pointed at the Gold Lamp,
    retired 11-Aug. _state_of returned None, None was falsy, and every close
    switched the hall and conservatory lamps off — the restore branch had never
    run once. Unreadable is its own answer: touch nothing."""
    assert g.lamp_plan(g.CLOSED, restore_reference_on=g.REF_UNKNOWN) == \
        {"hall": None, "conservatory": None}


def test_unknown_reference_only_changes_the_closed_answer():
    """It must not leak into the other states — an open door still signals."""
    assert g.lamp_plan(g.OPEN, restore_reference_on=g.REF_UNKNOWN) == \
        {"hall": g.HALL_OPEN, "conservatory": True}
    assert g.lamp_plan(g.MOVING, restore_reference_on=g.REF_UNKNOWN)["hall"] == g.HALL_MOVING
    assert g.lamp_plan(g.STUCK, restore_reference_on=g.REF_UNKNOWN)["hall"] == g.HALL_MOVING


def test_the_unknown_sentinel_is_falsy():
    """A safety net, not decoration. Any path not taught about this value keeps
    the OLD behaviour (lamps off) rather than wrongly restoring."""
    assert not g.REF_UNKNOWN
    assert g.REF_UNKNOWN is not None and g.REF_UNKNOWN is not False


def test_the_three_reference_answers_stay_distinct():
    """None, False and REF_UNKNOWN must not collapse into each other — that
    collapse IS the bug."""
    outcomes = {
        "none":    tuple(g.lamp_plan(g.CLOSED, restore_reference_on=None).items()),
        "off":     tuple(g.lamp_plan(g.CLOSED, restore_reference_on=False).items()),
        "on":      tuple(g.lamp_plan(g.CLOSED, restore_reference_on=True).items()),
        "unknown": tuple(g.lamp_plan(g.CLOSED, restore_reference_on=g.REF_UNKNOWN).items()),
    }
    # none and off deliberately AGREE (nothing to restore to = a dark shut door).
    assert outcomes["none"] == outcomes["off"]
    assert outcomes["unknown"] != outcomes["off"]
    assert outcomes["unknown"] != outcomes["on"]


# ══════════════════════════════════════════════════════════════════════
# v1.8 — settings that were stored and never read
# ══════════════════════════════════════════════════════════════════════

def test_the_pulse_length_setting_is_read():
    """cfg_get had no default for it, returned None, and every press was 1 s."""
    assert g.pulse_seconds({"pulseMilliseconds": "1500"}) == 1.5
    assert g.pulse_seconds({"pulseMilliseconds": 250}) == 0.25
    assert g.pulse_seconds({}) == 1.0


@pytest.mark.parametrize("junk", ["", None, "abc", "0", "-200"])
def test_a_useless_pulse_length_falls_back_to_one_second(junk):
    assert g.pulse_seconds({"pulseMilliseconds": junk}) == 1.0


def test_a_huge_pulse_length_is_capped():
    assert g.pulse_seconds({"pulseMilliseconds": "600000"}) == g.PULSE_MAX_MS / 1000.0


def test_the_repeat_press_window_is_read():
    """Same fault: always 5 s, whatever was typed."""
    assert g.debounce_seconds({"operationDebounceSeconds": "2"}) == 2
    assert g.debounce_seconds({"operationDebounceSeconds": "0"}) == 0
    assert g.debounce_seconds({"operationDebounceSeconds": "-3"}) == 0
    assert g.debounce_seconds({}) == 5
    assert g.debounce_seconds({"operationDebounceSeconds": "soon"}) == 5


def test_a_decimal_lux_threshold_is_honoured():
    """"12.5" went through int() and fell back to 30."""
    assert g.cfg_get({"luxThreshold": "12.5"}, "luxThreshold") == 12.5
    cfg = {"luxThreshold": "12.5"}
    assert g.light_decision(g.OPEN, None, 12, cfg) is True
    assert g.light_decision(g.OPEN, None, 13, cfg) is False


@pytest.mark.parametrize("junk", ["nan", "inf", "abc"])
def test_a_lux_threshold_that_is_not_a_number_falls_back(junk):
    assert g.cfg_get({"luxThreshold": junk}, "luxThreshold") == 30


@pytest.mark.parametrize("value, want", [
    ("DEBUG", 10), ("INFO", 20), ("WARNING", 30), ("debug", 10),
    ("", 20), (None, 20), ("wibble", 20), ("ERROR", 20), (40, 30), ("10", 10),
])
def test_the_logging_level_maps_and_never_hides_warnings(value, want):
    assert g.log_level(value) == want


def test_no_lux_sensor_uses_the_dark_variable():
    """With no light-level sensor and "only when dark" ticked (the default),
    the light used to go off on every close and never come on."""
    assert g.light_decision(g.OPEN, None, None, dark=True, lux_configured=False) is True
    assert g.light_decision(g.OPEN, None, None, dark="true", lux_configured=False) is True
    assert g.light_decision(g.OPEN, None, None, dark=False, lux_configured=False) is False
    assert g.light_decision(g.CLOSED, None, None, dark=True, lux_configured=False) is False


def test_no_lux_sensor_and_no_dark_reading_lights_it_whenever_it_opens():
    assert g.light_decision(g.OPEN, None, None, dark=None, lux_configured=False) is True


def test_a_configured_but_silent_lux_sensor_still_leaves_the_light_alone():
    """The fallback is for NO sensor. A sensor that has gone quiet is a gap."""
    assert g.light_decision(g.OPEN, None, None, dark=True, lux_configured=True) is None


def test_presence_gating_still_applies_without_a_lux_sensor():
    cfg = {"lightOnlyIfPresent": True}
    assert g.light_decision(g.OPEN, False, None, cfg, dark=True, lux_configured=False) is False


# ── direction of travel ─────────────────────────────────────────

def test_a_door_last_seen_closed_is_opening_and_one_last_seen_open_is_closing():
    assert g.door_direction(g.MOVING, g.CLOSED) == "opening"
    assert g.door_direction(g.MOVING, g.OPEN) == "closing"
    assert g.door_direction(g.STUCK, g.OPEN) == "closing"


def test_a_door_that_is_not_between_the_ends_has_no_direction():
    for state in (g.CLOSED, g.OPEN, g.UNKNOWN):
        assert g.door_direction(state, g.CLOSED) == "none"
        assert g.door_direction(state, g.OPEN) == "none"


def test_a_door_never_seen_settle_is_not_guessed_at():
    assert g.door_direction(g.MOVING, None) == "none"
    assert g.door_direction(g.MOVING, g.MOVING) == "none"


def test_the_log_line_says_which_way_when_it_knows():
    assert g.describe(g.MOVING, direction="opening") == "Garage door is opening."
    assert g.describe(g.MOVING, direction="closing") == "Garage door is closing."
    assert g.describe(g.MOVING) == "Garage door is moving."


def test_published_state_names_the_direction():
    assert g.published_state(g.MOVING, g.OPENING) == "opening"
    assert g.published_state(g.MOVING, g.CLOSING) == "closing"
    # Direction unknown (plugin started mid-travel): honestly "moving".
    assert g.published_state(g.MOVING, g.NO_DIRECTION) == "moving"
    # Settled and stuck states pass through untouched.
    for state in (g.CLOSED, g.OPEN, g.STUCK, g.UNKNOWN):
        assert g.published_state(state, g.OPENING) == state


def test_devices_xml_offers_opening_and_closing():
    import pathlib
    xml = next(pathlib.Path(__file__).resolve().parents[1].glob(
        "*.indigoPlugin/Contents/Server Plugin/Devices.xml")).read_text()
    for opt in ("closed", "opening", "open", "closing", "moving", "stuck", "unknown"):
        assert f'<Option value="{opt}">' in xml


def test_events_xml_has_opening_and_closing_events():
    import pathlib
    xml = next(pathlib.Path(__file__).resolve().parents[1].glob(
        "*.indigoPlugin/Contents/Server Plugin/Events.xml")).read_text()
    assert 'id="doorStartedOpening"' in xml and 'id="doorStartedClosing"' in xml


# ── v1.3: unusable contacts, and seeding the left-open clock ─────────────

def test_contact_problem_names_each_way_a_reading_is_unusable():
    assert g.contact_problem() is None
    assert g.contact_problem(enabled=False) == "is disabled"
    assert g.contact_problem(error_state="offline") == "is offline"
    assert g.contact_problem(error_state="timeout") == "is in error (timeout)"
    assert g.contact_problem(availability="Offline") == "is offline"
    assert g.contact_problem(availability="online") is None
    assert g.contact_problem(error_state=None) is None


def test_an_unusable_contact_makes_the_door_unknown_whatever_it_last_said():
    state, healthy, problem = g.assess_door(True, False, bottom_problem="the bottom is offline")
    assert (state, healthy) == (g.UNKNOWN, False)
    assert problem == "the bottom is offline"


def test_assess_door_keeps_the_old_answers_when_the_sensors_are_usable():
    assert g.assess_door(True, False) == (g.CLOSED, True, "")
    assert g.assess_door(None, False) == (g.UNKNOWN, True, "")
    assert g.assess_door(True, True) == (g.UNKNOWN, False, g.CONTRADICTION)


def test_seed_prefers_a_stored_time_only_while_the_heartbeat_is_fresh():
    now = 1_000_000.0
    assert g.seed_left_closed_at(now, stored=now - 600, heartbeat=now - 30) == (now - 600, "stored")
    assert g.seed_left_closed_at(now, stored=now - 600, heartbeat=now - 7200,
                                 contact_changed=now - 300) == (now - 300, "contact")


def test_seed_refuses_times_in_the_future_or_absurdly_old():
    now = 1_000_000_000.0
    assert g.seed_left_closed_at(now, contact_changed=now + 3600) == (now, "now")
    assert g.seed_left_closed_at(now, contact_changed=now - 40 * 86400) == (now, "now")
    assert g.seed_left_closed_at(now, contact_changed=now - 300,
                                 contact_usable=False) == (now, "now")


def test_parse_stamp_round_trips_and_rejects_rubbish():
    assert g.parse_stamp("") is None
    assert g.parse_stamp("not a time") is None
    assert g.parse_stamp("2026-10-05 14:02:00") is not None
