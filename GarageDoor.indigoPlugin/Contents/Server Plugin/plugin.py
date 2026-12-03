#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    plugin.py
# Description: One Indigo device that owns the garage door — its real position,
#              how long it has been open, the alarm when it is left that way,
#              and the light that follows whoever walked in.
# Author:      CliveS & Claude Fable 5.1, Claude Opus 5.5, Claude Sonnet 5.5
# Date:        03-12-2026
# Version:     1.13
#
# v1.13 (03-12-2026, Claude Opus 5.5): starting the plugin no longer drives the
# hall and conservatory lamps. The first look after a start counted as the door
# shutting, so each start switched the lamps to match a door nobody had touched,
# and a start before the Zigbee bridge logged two "plugin not running" errors.
#
# v1.12 (01-11-2026, Claude Opus 5.5): Open and Close no longer press the
# button again for a door already heading that way, or one that is moving and
# whose direction is not known — a second press stops or reverses it. The
# HomeKit variable shows an unknown or stuck door as open instead of staying
# on its last value, and a failed write is tried again. A press that does not
# move the door within 15 seconds is logged as a warning and fires the new
# Did Not Move event, instead of only ever being reported as done. A press
# counts for the repeat-press window as soon as the relay switches on, so a
# failed release can no longer let a retry press twice. A missing or
# unreadable Away or Dark variable is warned about once, instead of silently
# turning off that part of the alarm. Door evaluations are serialised by a
# lock, so the tick thread and a contact update can no longer both see one
# change and fire its triggers twice; triggers fire after the lock is let go.
# Travel time no longer counts a sensor outage, and a state that cannot be
# written is a warning, not a debug line.
#
# v1.11.1 (05-10-2026, Claude Sonnet 5.5): saving the settings names the mode
# you just chose, not the one you left, and turning Shadow Mode off sets the
# hall and conservatory lamps for the door's present state straight away,
# leaving any lamp that is already right alone.
#
# v1.11 (05-10-2026, Claude Opus 5.5): a contact sensor that is disabled, in
# error or reported offline is no reading, so the door reads Unknown with
# Sensors healthy false and a Sensor problem naming the sensor, instead of
# "closed" on the stale value Zigbee2MQTTBridge leaves behind; Open and Close
# refuse to guess while the position is unknown. A restart keeps the time the
# door was opened and does not repeat an alert already sent. The garage light
# is only marked done once the command has gone, so a failed command is tried
# again and turning Shadow Mode off brings the light into line.
#
# v1.10 (03-10-2026, Claude Sonnet 5.5): the Door state itself now reads
# opening or closing while the door travels (moving only when the direction is
# unknown), and two new events fire, so every trigger, script and page learns
# the direction from the one state. The Direction of travel state stays.
#
# v1.9 (03-10-2026, Claude Sonnet 5.5): a Direction of travel state (opening,
# closing or none), worked out from the end the door was last seen at, so a
# page opened while the door is moving can say which way instead of guessing.
#
# v1.8 (27-09-2026, Claude Opus 5.5): Pulse length, the repeat-press window and
# Logging level are now read; a decimal lux threshold is honoured; the Pulse
# Relay and Re-read notes are used; with no light-level sensor the light is
# judged by the Dark variable instead of never coming on; and Test Garage Door
# Setup checks the signal lamp, the second lamp and the restore reference.
#
# WHY THIS PLUGIN EXISTS
# Six separate places used to work out "is the garage open" from the two raw
# contact sensors, and they did not agree on how: some read `states.contact`,
# one read `onState`, and those two are exact inverses. Both were right, which
# is worse than one being wrong — a single tidy-up edit would have broken half
# of them silently. One device with one answer ends that.
#
# It also fixes something scripts structurally cannot do. Nothing was
# long-running, so nothing could notice time passing, which is why a
# fifteen-minute open alarm sat dead from May to August: a script runs when
# something fires it, and a timer expiring needs a listener. runConcurrentThread
# is that listener, and it needs no timer device and no trigger.
#
# SHADOW MODE
# v1.0 ships read-only. It watches, reports and alarms, but never touches the
# relay — the old scripts keep operating the door until the state machine has
# proven itself against the real thing. See the README before turning it off.

try:
    import indigo
except ImportError:
    pass

import os as _os
import sys as _sys
import threading
import time
from datetime import datetime

_sys.path.insert(0, _os.getcwd())   # bundled alongside this file
try:
    from plugin_utils import log_startup_banner
except ImportError:
    log_startup_banner = None

import garage_logic as G


PLUGIN_ID = "com.clives.indigoplugin.garagedoor"

TICK_SECONDS = 1.0          # fine enough to time travel, cheap enough to ignore
LIGHT_RETRY_SECONDS = 60    # how soon a light command that raised is tried again
HOMEKIT_RETRY_SECONDS = 60  # how soon a HomeKit variable write that raised is tried again

# Events declared in Events.xml
EV_OPENED       = "doorOpened"
EV_CLOSED       = "doorClosed"
EV_MOVING       = "doorStartedMoving"
EV_OPENING      = "doorStartedOpening"
EV_CLOSING      = "doorStartedClosing"
EV_LEFT_OPEN    = "doorLeftOpen"
EV_STILL_OPEN   = "doorStillOpen"
EV_STUCK        = "doorStuck"
EV_SENSOR_FAULT = "sensorFault"
EV_NO_MOVE      = "doorDidNotMove"

# Fallbacks matching the retired controller's HALL_COLORS, used when a
# colour field is blank or unreadable.
_LAMP_FALLBACK = {"moving": (0, 0, 100), "open": (100, 0, 0),
                  "restore": (100, 100, 100)}


class Plugin(indigo.PluginBase):

    def __init__(self, pluginId, pluginDisplayName, pluginVersion, pluginPrefs):
        super().__init__(pluginId, pluginDisplayName, pluginVersion, pluginPrefs)
        try:
            from plugin_utils import install_timestamp_filter
            install_timestamp_filter(self)
        except Exception:
            pass

        # Runtime state, keyed by device id. The single owner of everything the
        # door "is" — never duplicated into a second store.
        self.doors = {}
        self.event_triggers = {}
        self._watched = {}          # contact device id -> set of door device ids
        # Config warnings already given, for a door with no runtime state yet.
        # Per-door warnings live on the door's own entry in self.doors.
        self._warned_no_state = set()
        # One door evaluation at a time. _evaluate runs on the tick thread
        # (runConcurrentThread) AND on Indigo's callback thread (deviceUpdated,
        # Refresh State, deviceStartComm). Until v1.12 nothing stopped the two
        # overlapping, and both could see the same change and fire Door Opened
        # (or send a light command) twice. Re-entrant, because deviceStartComm
        # takes it and then calls _evaluate.
        self._lock = threading.RLock()
        self._queued = None         # events waiting to fire, while _lock is held

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def startup(self):
        self._apply_log_level(self.pluginPrefs.get("logLevel"))
        indigo.devices.subscribeToChanges()
        if self._shadow_mode():
            self.logger.info("Started in SHADOW MODE — watching and reporting, "
                             "but not operating the door")
        else:
            self.logger.info("Started with door control ENABLED")

    def shutdown(self):
        self.logger.info(f"{self.pluginDisplayName} stopped")

    def closedPrefsConfigUi(self, valuesDict, userCancelled):
        """Apply prefs live rather than making the user restart."""
        if userCancelled:
            return
        self._apply_log_level(valuesDict.get("logLevel"))
        # Indigo may not have copied the saved values into pluginPrefs yet, so
        # the new mode comes from the dialog's own values. Until 1.11.1 this
        # read pluginPrefs and could name the mode that had just been left. A
        # blank or missing field keeps the current mode.
        shadow = G.as_bool(valuesDict.get("shadowMode"), self._shadow_mode())
        mode = "SHADOW MODE (not operating the door)" if shadow \
            else "door control ENABLED"
        self.logger.info(f"Configuration saved — now in {mode}")

    def _shadow_mode(self):
        return G.as_bool(self.pluginPrefs.get("shadowMode"), True)

    def _apply_log_level(self, value):
        """Apply the Logging level pref to the EVENT LOG handler only.

        Not to self.logger: that gates before both handlers, and would throw
        Debug lines away before this plugin's own log file ever saw them.
        Until v1.8 the pref was stored and never read.
        """
        handler = getattr(self, "indigo_log_handler", None)
        if handler is None:
            return
        try:
            handler.setLevel(G.log_level(value))
        except Exception as e:
            self.logger.debug(f"Could not set the logging level: {e}")

    # ------------------------------------------------------------------
    # Device lifecycle
    # ------------------------------------------------------------------

    def deviceStartComm(self, dev):
        # A state added in a later version is hidden from a device made before
        # it until Indigo is told the state list changed (Direction of travel,
        # 1.9). Without this the first writes to it are dropped.
        try:
            dev.stateListOrDisplayStateIdChanged()
        except Exception as e:
            self.logger.debug(f"Could not refresh the state list: {e}")
        props = dict(dev.pluginProps)
        with self._lock:
            self._start_door(dev, props)
        self._evaluate(dev.id, initial=True)

    def _start_door(self, dev, props):
        """Runtime state and contact index for one door. Called under _lock."""
        self.doors[dev.id] = {
            "props": props,
            "state": None,
            "left_closed_at": None,     # when it stopped being shut
            "moving_since": None,       # when it left a known position
            "last_settled": None,       # the end it was last seen at, closed or open
            "last_level": G.ALERT_NONE,
            "last_notified_min": None,
            "last_pulse_at": 0.0,
            "operated_by": "",
            "light_want": None,         # last light command that actually went
            "light_mode": None,         # shadow flag when light_want was set
            "light_fail_at": None,      # when a light command last raised
            "problem": None,            # what is wrong with the sensors, "" = nothing
            "hk_written": None,         # last HomeKit value that actually went
            "hk_fail_at": None,         # when a HomeKit write last raised
            "press_check": None,        # {"at", "from", "reason"} after a press
            # What this door looked like before the plugin stopped, so a
            # restart with the door open does not start its clock again.
            "seed": {
                "stored":      G.parse_stamp(dev.states.get("leftClosedAt")),
                "heartbeat":   self._epoch(getattr(dev, "lastChanged", None)),
                "alert_level": dev.states.get("alertLevel"),
                "alert_sent":  G.parse_stamp(dev.states.get("lastAlertSent")),
            },
        }
        # Index the contacts so deviceUpdated is a dict lookup, not a scan.
        for key in ("bottomContactId", "topContactId"):
            try:
                cid = int(props.get(key) or 0)
            except (TypeError, ValueError):
                cid = 0
            if cid:
                self._watched.setdefault(cid, set()).add(dev.id)

        missing = [k for k in ("bottomContactId", "topContactId") if not props.get(k)]
        if missing:
            # Awaiting configuration is not a fault — INFO, not ERROR.
            self.logger.info(f"{dev.name}: not configured yet ({', '.join(missing)}) — "
                             "open its settings and pick the two contact sensors")

    def deviceStopComm(self, dev):
        with self._lock:
            self.doors.pop(dev.id, None)
            for ids in self._watched.values():
                ids.discard(dev.id)

    def deviceUpdated(self, orig_dev, new_dev):
        super().deviceUpdated(orig_dev, new_dev)
        # Loop guard: without it, writing our own state re-enters here forever.
        if new_dev.pluginId == self.pluginId:
            return
        for door_id in self._watched.get(new_dev.id, ()):
            try:
                self._evaluate(door_id)
            except Exception as e:
                self.logger.error(f"Error handling a contact change: {e}")

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def triggerStartProcessing(self, trigger):
        self.event_triggers[trigger.id] = trigger

    def triggerStopProcessing(self, trigger):
        self.event_triggers.pop(trigger.id, None)

    def _fire(self, event_id, dev):
        """Fire a custom event. One bad trigger must not stop the others."""
        fired = 0
        for trigger in list(self.event_triggers.values()):
            if trigger.pluginTypeId != event_id:
                continue
            # A trigger may be scoped to one door, or left to match any.
            want = str(trigger.pluginProps.get("doorDeviceId", "") or "")
            if want and want not in ("0", "-1", str(dev.id)):
                continue
            try:
                indigo.trigger.execute(trigger)
                fired += 1
            except Exception as e:
                self.logger.error(f"Could not fire trigger {trigger.name}: {e}")
        if fired:
            self.logger.debug(f"{event_id} -> {fired} trigger(s)")

    # ------------------------------------------------------------------
    # Reading the world
    # ------------------------------------------------------------------

    @staticmethod
    def _state_of(dev_id, *keys):
        """Read the first available state from another plugin's device.

        Reading a foreign device's states is fine. WRITING them is private to
        the owning plugin and raises — we never do it.
        """
        try:
            d = indigo.devices[int(dev_id)]
        except (KeyError, ValueError, TypeError):
            return None
        for k in keys:
            if k == "onState":
                v = getattr(d, "onState", None)
                if v is not None:
                    return v
            elif k in d.states:
                return d.states[k]
        return None

    @staticmethod
    def _epoch(value):
        """A device's datetime attribute (e.g. lastChanged) as epoch seconds."""
        try:
            return value.timestamp()
        except (AttributeError, TypeError, ValueError, OverflowError, OSError):
            return None

    @staticmethod
    def _contact(dev_id, label):
        """One position contact: (value, problem, lastChanged epoch).

        problem is None when the reading can be used, otherwise a sentence
        naming the sensor. A contact left blank in the settings is not a
        problem, just not configured yet. Only `contact` is read: it means the
        reed is made, the exact inverse of the device's own onState.
        """
        if not dev_id:
            return None, None, None
        try:
            d = indigo.devices[int(dev_id)]
        except (KeyError, ValueError, TypeError):
            return None, f"the {label} sensor (device {dev_id}) does not exist", None
        try:
            states = d.states
            why = G.contact_problem(enabled=getattr(d, "enabled", True),
                                    error_state=getattr(d, "errorState", ""),
                                    availability=states.get("availability"))
            changed = Plugin._epoch(getattr(d, "lastChanged", None))
            if why:
                return None, f"the {label} sensor '{d.name}' {why}", changed
            return states.get("contact"), None, changed
        except Exception as e:
            return None, f"the {label} sensor (device {dev_id}) cannot be read: {e}", None

    @staticmethod
    def _var_reading(name_or_id):
        """A variable as True, False or None (missing, or not true/false).

        Read BY NAME, falling back to an id: a variable deleted and recreated
        keeps its name but not its id, so a pinned id breaks silently.

        None is kept apart from False on purpose. Until v1.12 the alarm used a
        reader that answered False for a variable it could not find, so a
        renamed or deleted Away variable silently meant "somebody is home"
        and the empty-house alarm never went urgent.
        """
        if not name_or_id:
            return None
        for key in (str(name_or_id), ):
            try:
                return G.as_reed(indigo.variables[key].value)
            except (KeyError, ValueError):
                pass
        try:
            return G.as_reed(indigo.variables[int(name_or_id)].value)
        except (KeyError, ValueError, TypeError):
            return None

    # ------------------------------------------------------------------
    # ConfigUI list callbacks
    # ------------------------------------------------------------------
    # Indigo callbacks have rigid signatures full of parameters you never use.
    # Underscore-prefix the unused ones — documents intent, silences linters.

    @staticmethod
    def getDeviceList(_filter="", _values_dict=None, _type_id="", _target_id=0):
        """Every Indigo device, so a user can pick contacts, relays and lights
        whatever plugin owns them."""
        items = []
        for d in indigo.devices:
            try:
                items.append((str(d.id), d.name))
            except Exception:
                continue
        items.sort(key=lambda x: x[1].lower())
        return [("", "- none -")] + items

    def getDoorList(self, _filter="", _values_dict=None, _type_id="", _target_id=0):
        """This plugin's own door devices, for scoping an event to one door."""
        items = [(str(d.id), d.name) for d in indigo.devices.iter("self.garageDoor")]
        items.sort(key=lambda x: x[1].lower())
        return [("", "- any door -")] + items

    # ------------------------------------------------------------------
    # The state machine
    # ------------------------------------------------------------------

    def _evaluate(self, dev_id, initial=False):
        """Re-read one door and act on any change, one thread at a time.

        Triggers are fired AFTER the lock is released. I am not certain
        whether indigo.trigger.execute ever waits for the trigger's actions,
        and one of those could be this plugin's own Open or Close action on
        the other thread; firing outside the lock means that can never wait
        on this lock.
        """
        with self._lock:
            outer = self._queued is None            # not a nested call
            if outer:
                self._queued = []
            try:
                self._evaluate_locked(dev_id, initial)
            finally:
                if outer:
                    queued, self._queued = self._queued, None
        if outer:
            for event_id, dev in queued:
                self._fire(event_id, dev)

    def _queue_event(self, event_id, dev):
        """Fire an event once the evaluation that raised it has let go of _lock."""
        if self._queued is None:
            self._fire(event_id, dev)               # not inside _evaluate
        else:
            self._queued.append((event_id, dev))

    def _evaluate_locked(self, dev_id, initial=False):
        st = self.doors.get(dev_id)
        if st is None:
            return
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return
        props = st["props"]
        now = time.time()

        bottom, b_prob, b_changed = self._contact(props.get("bottomContactId"), "bottom contact")
        top,    t_prob, _         = self._contact(props.get("topContactId"), "top contact")

        moving_for = (now - st["moving_since"]) if st["moving_since"] else 0.0
        state, healthy, problem = G.assess_door(bottom, top, moving_for, props,
                                                bottom_problem=b_prob, top_problem=t_prob)

        previous = st["state"]
        st["state"] = state

        # Did Shadow Mode change since the lamps were last looked at? The lamps
        # are otherwise only set when the door changes state.
        shadow_now = self._shadow_mode()
        lamps_mode_changed = st.get("lamps_mode") is not None and st["lamps_mode"] != shadow_now
        st["lamps_mode"] = shadow_now

        # Which way it is travelling, from the end it was last seen at.
        direction = G.door_direction(state, st.get("last_settled"))
        if state in (G.CLOSED, G.OPEN):
            st["last_settled"] = state

        # --- transitions -------------------------------------------------
        if state != previous:
            # Only real travel starts the travel clock. Until v1.12 Unknown
            # started it too, so after a sensor outage Travel time recorded
            # the length of the outage, and a door seen part-way when the
            # sensors came back went straight to Stuck on the outage's clock.
            if state == G.UNKNOWN:
                st["moving_since"] = None           # no reading is not travel
            elif state == G.MOVING and st["moving_since"] is None:
                st["moving_since"] = now
            if state in (G.CLOSED, G.OPEN):
                if st["moving_since"] and previous in (G.MOVING, G.STUCK):
                    self._set(dev, "travelSeconds", int(now - st["moving_since"]))
                st["moving_since"] = None

            if G.is_shut(state):
                st["left_closed_at"] = None
                st["last_level"] = G.ALERT_NONE
                st["last_notified_min"] = None
            elif st["left_closed_at"] is None:
                if initial:
                    self._seed_opening(dev, st, state, now, b_changed, b_prob)
                else:
                    st["left_closed_at"] = now

            if not initial:
                if state == G.OPEN:
                    self._set(dev, "lastOpened", self._stamp())
                    self._queue_event(EV_OPENED, dev)
                elif state == G.CLOSED:
                    self._set(dev, "lastClosed", self._stamp())
                    self._queue_event(EV_CLOSED, dev)
                elif state == G.MOVING:
                    self._queue_event(EV_MOVING, dev)
                    if direction == G.OPENING:
                        self._queue_event(EV_OPENING, dev)
                    elif direction == G.CLOSING:
                        self._queue_event(EV_CLOSING, dev)
                elif state == G.STUCK:
                    self.logger.warning(f"{dev.name}: stuck part-way")
                    self._queue_event(EV_STUCK, dev)
                self.logger.info(f"{dev.name}: {G.describe(state, direction=direction)}")

            # The lamps announce a change of door, and the plugin starting is not
            # one. Until 1.13 the first look after a start drove them as if the
            # door had just shut, so every start switched the hall and
            # conservatory lamps to match a door nobody had touched, and a start
            # that came before the Zigbee bridge's logged two "device plugin ...
            # not running" errors.
            if not initial:
                self._apply_lamps(dev, state, props)
        elif lamps_mode_changed:
            # No door change to ride on, so a change of Shadow Mode would leave
            # the lamps as they were until the door next moved.
            self._apply_lamps(dev, state, props, only_if_different=True)

        # --- sensor problems ---------------------------------------------
        # Said once when it starts or changes, not on every tick.
        if problem and problem != st.get("problem"):
            tail = "" if problem == G.CONTRADICTION else ", so the door's position is unknown"
            self.logger.warning(f"{dev.name}: {problem}{tail}")
            if not initial:
                self._queue_event(EV_SENSOR_FAULT, dev)
        elif not problem and st.get("problem"):
            self.logger.info(f"{dev.name}: the contact sensors are reporting again")
        st["problem"] = problem

        # --- states ------------------------------------------------------
        open_min = ((now - st["left_closed_at"]) / 60.0) if st["left_closed_at"] else 0.0
        self._set(dev, "doorState", G.published_state(state, direction))
        self._set(dev, "direction", direction)
        self._set(dev, "isOpen", state == G.OPEN)
        self._set(dev, "openDurationMinutes", int(open_min))
        self._set(dev, "sensorsHealthy", healthy)
        self._set(dev, "sensorProblem", problem)
        self._set(dev, "leftClosedAt",
                  self._stamp(st["left_closed_at"]) if st["left_closed_at"] else "")

        # The light is evaluated EVERY tick, not just on a door transition.
        # Presence changes minutes after the door settles — somebody walks in —
        # and gating this on a state change meant the light never came on for
        # them. _apply_light only sends a command when the answer changes.
        self._apply_light(dev, state, props)

        # HomeKit is checked every tick too, so a write that failed is tried
        # again. _mirror_homekit only writes when the value changes.
        self._mirror_homekit(dev, state, props)

        # --- did the last press move the door? -----------------------------
        self._check_press(dev, st, state, now)

        # --- the alarm ---------------------------------------------------
        away  = self._alarm_flag(dev, props, "awayVariable", "Away", "urgentWhenAway",
                                 "an empty house will not make the alarm urgent")
        night = self._alarm_flag(dev, props, "nightVariable", "Dark", "urgentWhenDark",
                                 "darkness will not make the alarm urgent")
        level, notify = G.alarm_decision(
            state, open_min, away, night, props,
            last_level=st["last_level"], last_notified_minutes=st["last_notified_min"])
        self._set(dev, "alertLevel", level)

        if notify:
            st["last_level"] = level
            st["last_notified_min"] = open_min
            self._set(dev, "lastAlertSent", self._stamp(now))
            msg = G.describe(state, open_min, away, night)
            self.logger.warning(f"{dev.name}: {msg}")
            self._queue_event(EV_STILL_OPEN if level == G.ALERT_URGENT else EV_LEFT_OPEN, dev)
        elif level != st["last_level"] and level == G.ALERT_NONE:
            st["last_level"] = level
        if st["last_notified_min"] is None:
            self._set(dev, "lastAlertSent", "")

    def _alarm_flag(self, dev, props, key, label, urgent_key, effect):
        """One of the alarm's variables (Away, Dark) as True or False.

        A variable that is named but missing, or holds something other than
        true/false, counts as False as before — but is now warned about once
        per plugin run, when its "urgent" option is on, instead of silently
        switching that part of the alarm off. Blank means ignore it, quietly.
        """
        name = props.get(key)
        if not name:
            return False
        reading = self._var_reading(name)
        if reading is None:
            st = self.doors.get(dev.id) or {}
            if key == "nightVariable" and "dark_var" in st.get("warned", ()):
                return False        # the light's warning already named it, and the alarm
            if G.cfg_get(props, urgent_key):
                self._warn_once(dev, f"alarm_{key}",
                                f"the \"{label}\" variable '{name}' is missing or is not "
                                f"true/false, so {effect}. Fix the variable, or clear "
                                f"the name in the door's settings to ignore it.")
            return False
        return reading

    def _check_press(self, dev, st, state, now):
        """Say so when a press from a fully open or closed door did not move it.

        Until v1.12 a press was reported as done the moment the relay command
        went, whether or not the door moved: an opener without power, a relay
        that did not click, or a radio command that never arrived all looked
        like success. The door leaving its end is the only real proof.
        """
        check = st.get("press_check")
        if not check:
            return
        if state != check["from"]:
            st["press_check"] = None                # it moved (or lost its sensors)
            return
        waited = now - check["at"]
        if waited < G.PRESS_CONFIRM_SECONDS:
            return
        st["press_check"] = None                    # say it once per press
        self.logger.warning(
            f"{dev.name}: the door button was pressed ({check['reason']}) "
            f"{int(waited)} seconds ago but the door is still {state} — check the "
            f"opener's power, the relay and its wiring")
        self._queue_event(EV_NO_MOVE, dev)

    def _seed_opening(self, dev, st, state, now, bottom_changed, bottom_problem):
        """Start the left-open clock for a door that was already open at start.

        Until v1.11 this was always "now", so every plugin restart with the
        door open restarted the alarm and re-sent the first alert.
        """
        seed = st.get("seed") or {}
        # The bottom contact's own lastChanged only dates the opening when the
        # door is known to be off the bottom and that sensor is usable.
        usable = state in (G.OPEN, G.MOVING, G.STUCK) and not bottom_problem
        left, source = G.seed_left_closed_at(
            now, stored=seed.get("stored"), heartbeat=seed.get("heartbeat"),
            contact_changed=bottom_changed, contact_usable=usable)
        st["left_closed_at"] = left
        if source == "stored":
            # Same opening as before the restart: carry on where the alarm was.
            try:
                level = max(G.ALERT_NONE, min(G.ALERT_URGENT, int(seed.get("alert_level") or 0)))
            except (TypeError, ValueError):
                level = G.ALERT_NONE
            sent = seed.get("alert_sent")
            if level and sent is not None and left <= sent <= now + G.SEED_SKEW_S:
                st["last_level"] = level
                st["last_notified_min"] = max(0.0, (sent - left) / 60.0)
        if source != "now":
            how = ("the time saved before the restart" if source == "stored"
                   else "when the bottom sensor last changed")
            self.logger.info(f"{dev.name}: open since {self._clock(left)} "
                             f"(from {how})")

    def _set(self, dev, key, value):
        """Write one of the door's states if it changed.

        A failure is a WARNING the first time for each state in a plugin run,
        then DEBUG. Until v1.12 it was only ever DEBUG, so a state that could
        not be written (for example one missing from an old device) went
        stale with nothing in the Event Log.
        """
        try:
            if dev.states.get(key) != value:
                dev.updateStateOnServer(key, value)
        except Exception as e:
            st = self.doors.get(dev.id)
            seen = st.get("warned", set()) if st is not None else self._warned_no_state
            if f"set_{key}" in seen:
                self.logger.debug(f"Could not write {key}: {e}")
            else:
                self._warn_once(dev, f"set_{key}",
                                f"could not write the '{key}' state ({e}). It will "
                                f"go out of date until this is fixed.")

    @staticmethod
    def _stamp(epoch=None):
        when = datetime.now() if epoch is None else datetime.fromtimestamp(epoch)
        return when.strftime(G.STAMP_FORMAT)

    @staticmethod
    def _clock(epoch):
        """A time as a person says it, e.g. 2:05pm."""
        t = datetime.fromtimestamp(epoch)
        hour = t.hour % 12 or 12
        return f"{hour}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"

    # ------------------------------------------------------------------
    # Things that follow the door
    # ------------------------------------------------------------------

    def _warn_once(self, dev, key, message):
        """Say a configuration problem ONCE per plugin run, not on every close.

        Once per run rather than once ever: if it is still broken after a
        restart it is still worth saying, and a warning nobody ever sees again
        is how a silent fault stays silent.
        """
        st = self.doors.get(dev.id)
        seen = st.setdefault("warned", set()) if st is not None else self._warned_no_state
        if key in seen:
            return
        seen.add(key)
        self.logger.warning(f"{dev.name}: {message}")

    def _apply_light(self, dev, state, props):
        light_id = props.get("garageLightId")
        if not light_id:
            return
        present = self._state_of(props.get("presenceSensorId"), "onState", "occupancy", "motion")
        lux_id  = props.get("luxSensorId")
        lux     = self._state_of(lux_id, "illuminance", "sensorValue") if lux_id else None
        dark    = None
        if not lux_id and G.cfg_get(props, "lightOnlyIfDark"):
            # No light-level sensor: judge "dark" by the Dark variable. Without
            # this the light was switched off on every close but never on.
            night_var = props.get("nightVariable")
            dark = self._var_reading(night_var)
            if dark is None and night_var:
                also = (" Darkness will not make the alarm urgent either."
                        if G.cfg_get(props, "urgentWhenDark") else "")
                self._warn_once(dev, "dark_var",
                                f"there is no light-level sensor and the \"Dark\" variable "
                                f"'{night_var}' cannot be read, so the garage light will come "
                                f"on whenever the door opens, day or night.{also}")
        want = G.light_decision(state, present, lux, props,
                                dark=dark, lux_configured=bool(lux_id))
        if want is None:
            return                                  # no reading: leave it alone

        # light_want records a command that actually WENT. Until v1.11 it was
        # recorded before the command, so one that raised was never retried,
        # and in shadow mode it marked the light done — turning shadow mode
        # off then sent nothing until the answer next changed.
        st = self.doors.get(dev.id)
        if st is None:
            st = {}
        shadow = self._shadow_mode()
        if st.get("light_mode") != shadow:
            st["light_mode"] = shadow               # mode changed: reconcile
            st["light_want"] = None
        if st.get("light_want") == want:
            return                                  # already done, do not repeat
        word = "on" if want else "off"
        if shadow:
            st["light_want"] = want                 # in shadow, "done" = said so
            self.logger.debug(f"[shadow] would turn the garage light {word}")
            return
        failed_at = st.get("light_fail_at")
        if failed_at is not None and (time.time() - failed_at) < LIGHT_RETRY_SECONDS:
            return                                  # do not hammer a failing device
        try:
            indigo.device.turnOn(int(light_id)) if want else indigo.device.turnOff(int(light_id))
        except Exception as e:
            if failed_at is None:
                self.logger.error(f"Could not switch the garage light {word}: {e} "
                                  f"(trying again every {LIGHT_RETRY_SECONDS} seconds)")
            else:
                self.logger.debug(f"Garage light still not switching: {e}")
            st["light_fail_at"] = time.time()
            return
        if failed_at is not None:
            self.logger.info(f"{dev.name}: the garage light switched {word} after all")
        st["light_fail_at"] = None
        st["light_want"] = want

    def _apply_lamps(self, dev, state, props, only_if_different=False):
        """Drive the house lamps that announce the door.

        Ported from Garage_Door_Controller.py so the scripts can retire. Every
        device here is optional — a plugin carrying one house's decoration is no
        use to anyone else, so nothing fires unless it has been configured.

        only_if_different is the reconcile after Shadow Mode changes: a lamp
        already showing what it should is left alone, so nothing flashes.
        """
        hall_id = props.get("hallLampId")
        cons_id = props.get("conservatoryId")
        if not hall_id and not cons_id:
            return

        # Three cases, not two. No reference configured is a shut door with
        # nothing to restore to, so lamps off. A reference that reads is its own
        # answer. A reference that is CONFIGURED and cannot be read is neither —
        # and used to fall through to "off", which is how the restore branch
        # here had never once run on the install this was found on: the
        # reference still named a lamp that had been retired months earlier, so
        # every close switched the hall and conservatory lamps off instead.
        # Nothing was logged, because a missing device and a lamp that is off
        # are the same `None` to _state_of.
        ref_id = props.get("restoreReferenceId")
        if not ref_id:
            ref_on = None                       # nothing configured
        else:
            ref_on = G.as_reed(self._state_of(ref_id, "onState"))
            if ref_on is None:
                ref_on = G.REF_UNKNOWN
                self._warn_once(dev, "restore_ref",
                                f"the restore reference (device {ref_id}) cannot be read — "
                                f"it may have been deleted. Leaving the hall and conservatory "
                                f"lamps alone on close until it is fixed or cleared in the "
                                f"door's settings.")
        plan = G.lamp_plan(state, ref_on, props)

        if self._shadow_mode():
            self.logger.debug(f"[shadow] would set lamps: {plan}")
            return

        want = plan.get("hall")
        if hall_id and want:
            try:
                lamp = indigo.devices[int(hall_id)]
                if want == G.HALL_OFF:
                    if not (only_if_different and self._lamp_is_off(lamp)):
                        indigo.device.turnOff(lamp)
                else:
                    key = {G.HALL_MOVING: "hallColourMoving",
                           G.HALL_OPEN:   "hallColourOpen",
                           G.HALL_RESTORE: "hallColourRestore"}[want]
                    r, g, b = G.parse_rgb(props.get(key), _LAMP_FALLBACK[want])
                    if not (only_if_different and self._lamp_shows(lamp, (r, g, b))):
                        kw = {"redLevel": r, "greenLevel": g, "blueLevel": b}
                        if want == G.HALL_RESTORE:
                            try:
                                wt = int(props.get("hallRestoreWhiteTemp") or 3000)
                                kw["whiteTemperature"] = wt
                            except (TypeError, ValueError):
                                pass
                        indigo.dimmer.setColorLevels(lamp, **kw)
                        indigo.dimmer.setBrightness(lamp, 100)
            except Exception as e:
                self.logger.error(f"Hall lamp: {e}")

        want_c = plan.get("conservatory")
        if cons_id and want_c is not None:
            try:
                if only_if_different and self._state_of(cons_id, "onState") is want_c:
                    return
                indigo.device.turnOn(int(cons_id)) if want_c else indigo.device.turnOff(int(cons_id))
            except Exception as e:
                self.logger.error(f"Conservatory lamp: {e}")

    @staticmethod
    def _lamp_is_off(lamp):
        return getattr(lamp, "onState", None) is False

    @staticmethod
    def _lamp_shows(lamp, rgb):
        """True when the lamp is on at full brightness in exactly this colour.

        A level that cannot be read counts as different, so the reconcile
        errs towards putting the lamp right rather than leaving it wrong.
        """
        if getattr(lamp, "onState", None) is not True:
            return False
        if getattr(lamp, "brightness", None) != 100:
            return False
        try:
            have = (int(lamp.redLevel), int(lamp.greenLevel), int(lamp.blueLevel))
        except (AttributeError, TypeError, ValueError):
            return False
        return have == tuple(rgb)

    def _mirror_homekit(self, dev, state, props):
        """Keep the HomeKit variable in line with the door.

        Called every tick. hk_written records a value that actually WENT, so
        a write that raised is tried again (every HOMEKIT_RETRY_SECONDS)
        rather than waiting for the door to move. Until v1.12 it was written
        only on a door change, and a failure was never repeated.
        """
        var = props.get("homekitVariable")
        if not var:
            return
        value = G.homekit_value(state, G.as_bool(props.get("homekitInvert"), True))
        if value is None:
            return                                  # moving: the next end settles it
        st = self.doors.get(dev.id)
        if st is None:
            st = {}
        if st.get("hk_written") == value:
            return
        failed_at = st.get("hk_fail_at")
        if failed_at is not None and (time.time() - failed_at) < HOMEKIT_RETRY_SECONDS:
            return                                  # do not hammer a failing write
        try:
            indigo.variable.updateValue(
                indigo.variables[str(var)].id, str(value))   # variables take STRINGS
        except Exception as e:
            if failed_at is None:
                self.logger.error(f"Could not update the HomeKit variable: {e} "
                                  f"(trying again every {HOMEKIT_RETRY_SECONDS} seconds)")
            else:
                self.logger.debug(f"HomeKit variable still not updating: {e}")
            st["hk_fail_at"] = time.time()
            return
        if failed_at is not None:
            self.logger.info(f"{dev.name}: the HomeKit variable updated after all")
        st["hk_fail_at"] = None
        st["hk_written"] = value

    # ------------------------------------------------------------------
    # runConcurrentThread — the thing scripts could never do
    # ------------------------------------------------------------------

    def runConcurrentThread(self):
        try:
            while True:
                # The WHOLE body is guarded. One bad door must not stop the
                # others, and must not kill the loop that runs the alarm.
                for dev_id in list(self.doors.keys()):
                    try:
                        self._evaluate(dev_id)
                    except Exception as e:
                        self.logger.error(f"Door tick failed: {e}")
                self.sleep(TICK_SECONDS)
        except self.StopThread:
            pass

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _pulse(self, dev, reason):
        """Fire the momentary relay. Direction is decided by the opener, not us."""
        st = self.doors.get(dev.id)
        props = st["props"] if st else dict(dev.pluginProps)
        now = time.time()

        debounce = G.debounce_seconds(props)
        if st and debounce and (now - st["last_pulse_at"]) < debounce:
            self.logger.warning(f"{dev.name}: ignoring a repeat operation within "
                                f"{debounce}s of the last one")
            return False

        relay_id = props.get("relayId")
        if not relay_id:
            self.logger.error(f"{dev.name}: no relay configured, cannot operate the door")
            return False

        if self._shadow_mode():
            self.logger.warning(f"[shadow] {dev.name}: would pulse the relay ({reason}). "
                                "Turn off Shadow Mode in the plugin config to enable control.")
            return False

        pulse_s = G.pulse_seconds(props)
        try:
            indigo.device.turnOn(int(relay_id))
        except Exception as e:
            self.logger.error(f"{dev.name}: could not switch the door relay on, "
                              f"so the door was not pressed — {e}")
            try:
                indigo.device.turnOff(int(relay_id))   # never leave it energised
            except Exception:
                pass
            return False

        # The button IS pressed from here on, whatever happens to the release.
        # Until v1.12 this was recorded only after a clean release, so a press
        # whose turnOff raised was never counted: the repeat-press guard let
        # an immediate retry press again, and a second press reverses the door.
        if st:
            with self._lock:                        # the tick reads these
                st["last_pulse_at"] = now
                st["operated_by"] = reason
                # Only a door at one end can prove it moved: its end sensor
                # lets go. A press mid-travel may just stop it, which looks
                # the same.
                if st.get("state") in (G.CLOSED, G.OPEN):
                    st["press_check"] = {"at": time.time(), "from": st["state"],
                                         "reason": reason}
        self._set(dev, "lastOperatedBy", reason)

        try:
            self.sleep(pulse_s)
            indigo.device.turnOff(int(relay_id))
        except Exception as e:
            try:
                indigo.device.turnOff(int(relay_id))   # never leave it energised
                self.logger.warning(f"{dev.name}: pressed the door button ({reason}); "
                                    f"the first release failed ({e}) but the second worked")
            except Exception as e2:
                self.logger.error(f"{dev.name}: pressed the door button ({reason}) but "
                                  f"could not release the relay — it may still be ON. "
                                  f"Check it now. ({e}; {e2})")
            return True                                # the press itself happened

        self.logger.info(f"{dev.name}: pulsed the door relay ({reason})")
        return True

    def _door_for(self, action):
        try:
            return indigo.devices[action.deviceId]
        except (KeyError, AttributeError):
            self.logger.error("Action was not aimed at a garage door device")
            return None

    def actionOpenDoor(self, action):
        dev = self._door_for(action)
        if not dev:
            return
        st = self.doors.get(dev.id, {})
        if st.get("state") == G.OPEN:
            self.logger.info(f"{dev.name}: already open, nothing to do")
            return                                    # idempotent, per the spec
        if self._refuse_unknown(dev, st, "open"):
            return
        if self._refuse_moving(dev, st, G.OPENING):
            return
        self._pulse(dev, action.props.get("source") or "action:open")

    def actionCloseDoor(self, action):
        dev = self._door_for(action)
        if not dev:
            return
        st = self.doors.get(dev.id, {})
        if st.get("state") == G.CLOSED:
            self.logger.info(f"{dev.name}: already closed, nothing to do")
            return
        if self._refuse_unknown(dev, st, "close"):
            return
        if self._refuse_moving(dev, st, G.CLOSING):
            return
        self._pulse(dev, action.props.get("source") or "action:close")

    def _refuse_unknown(self, dev, st, verb):
        """Open and Close do nothing while the position is unknown.

        The opener has one button: a press on a door we cannot see might do the
        opposite of what was asked. Toggle and Pulse Relay are a deliberate
        press of that button, so they still work.
        """
        if st.get("state") not in (None, G.UNKNOWN):
            return False
        why = st.get("problem") or "the door's position is unknown"
        self.logger.warning(f"{dev.name}: not asked to {verb} — {why}. "
                            "Use Toggle if you mean to press the button anyway.")
        return True

    def _refuse_moving(self, dev, st, want):
        """Open and Close do nothing to a door already travelling that way.

        The opener has one button, and a press on a moving door stops or
        reverses it — so "open" sent twice (HomeKit retrying, two triggers)
        used to stop the door it had just started, once the repeat-press
        window had passed. A door moving with no known direction (the plugin
        started mid-travel) is refused too: the press could do either. A
        door heading the OTHER way is still pressed, as before.
        """
        if st.get("state") != G.MOVING:
            return False
        direction = G.door_direction(G.MOVING, st.get("last_settled"))
        verb = "open" if want == G.OPENING else "close"
        if direction == want:
            self.logger.info(f"{dev.name}: already {want}, nothing to do")
            return True
        if direction == G.NO_DIRECTION:
            self.logger.warning(f"{dev.name}: not asked to {verb} — the door is moving "
                                "and the plugin has not seen which way. "
                                "Use Toggle if you mean to press the button anyway.")
            return True
        return False

    def actionToggleDoor(self, action):
        dev = self._door_for(action)
        if dev:
            self._pulse(dev, action.props.get("source") or "action:toggle")

    def actionPulseRelay(self, action):
        dev = self._door_for(action)
        if dev:
            self._pulse(dev, action.props.get("source") or "action:pulse")

    def actionRefreshState(self, action):
        dev = self._door_for(action)
        if dev:
            self._evaluate(dev.id)
            note = str(action.props.get("source") or "").strip()
            line = f"{dev.name}: {G.describe(self.doors.get(dev.id, {}).get('state'))}"
            self.logger.info(f"{line} ({note})" if note else line)

    # ------------------------------------------------------------------
    # Menus
    # ------------------------------------------------------------------

    def _extras(self):
        mode = "SHADOW (read-only)" if self._shadow_mode() else "control enabled"
        return [("Mode:", mode), ("Doors:", str(len(self.doors)))]

    def showPluginInfo(self, valuesDict=None, typeId=None):
        if log_startup_banner:
            log_startup_banner(self.pluginId, self.pluginDisplayName,
                               self.pluginVersion, extras=self._extras())
        else:
            indigo.server.log(f"{self.pluginDisplayName} v{self.pluginVersion}")

    def menuTestSetup(self, valuesDict=None, typeId=None):
        """Full environment plus a PASS/FAIL sweep — one block to paste into a
        support post when something is not behaving."""
        if log_startup_banner:
            log_startup_banner(self.pluginId, self.pluginDisplayName,
                               self.pluginVersion, extras=self._extras())
        if not self.doors:
            self.logger.error("FAIL  no garage door devices exist yet")
            return
        for dev_id, st in self.doors.items():
            try:
                dev = indigo.devices[dev_id]
            except KeyError:
                continue
            p = st["props"]
            self.logger.info(f"--- {dev.name} ---")
            for label, key, state_key in (
                    ("bottom contact", "bottomContactId", "contact"),
                    ("top contact",    "topContactId",    "contact"),
                    ("relay",          "relayId",         None),
                    ("presence",       "presenceSensorId", None),
                    ("lux",            "luxSensorId",     None),
                    ("garage light",   "garageLightId",   None),
                    ("signal lamp",    "hallLampId",      None),
                    ("second lamp",    "conservatoryId",  None),
                    ("restore reference", "restoreReferenceId", "onState")):
                dev_ref = p.get(key)
                if not dev_ref:
                    self.logger.info(f"  ----  {label}: not set")
                    continue
                try:
                    d = indigo.devices[int(dev_ref)]
                except (KeyError, ValueError, TypeError):
                    self.logger.error(f"  FAIL  {label}: device {dev_ref} does not exist")
                    continue
                extra = ""
                if key == "hallLampId" and getattr(d, "supportsRGB", True) is False:
                    self.logger.error(f"  FAIL  {label}: {d.name} cannot show colours")
                    continue
                if state_key:
                    v = getattr(d, "onState", None) if state_key == "onState" \
                        else d.states.get(state_key)
                    extra = f" ({state_key}={v!r})"
                    if v is None:
                        self.logger.error(f"  FAIL  {label}: {d.name} has no "
                                          f"'{state_key}' state")
                        continue
                self.logger.info(f"  PASS  {label}: {d.name}{extra}")
            for label, key in (("away variable", "awayVariable"),
                               ("night variable", "nightVariable"),
                               ("HomeKit variable", "homekitVariable")):
                ref = p.get(key)
                if not ref:
                    self.logger.info(f"  ----  {label}: not set")
                    continue
                try:
                    v = indigo.variables[str(ref)]
                    self.logger.info(f"  PASS  {label}: {v.name} = {v.value!r}")
                except (KeyError, ValueError):
                    self.logger.error(f"  FAIL  {label}: '{ref}' not found by name")
            self.logger.info(f"  state: {G.describe(st.get('state'))}")
        self.logger.info("SHADOW MODE is ON — the plugin will not operate the door"
                         if self._shadow_mode() else
                         "Shadow mode is OFF — the plugin WILL operate the door")
