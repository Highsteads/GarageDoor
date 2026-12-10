#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    plugin.py
# Description: One Indigo device that owns the garage door — its real position,
#              how long it has been open, the alarm when it is left that way,
#              and the light that follows whoever walked in.
# Author:      CliveS & Claude Fable 5.1, Claude Opus 5.5, Claude Sonnet 5.5
# Date:        10-12-2026
# Version:     1.14.0
#
# v1.14.0 (10-12-2026, Claude Sonnet 5.5): sensor choices and a pre-close
# warning. A door may now have one closed-end contact or one tilt sensor
# instead of two contacts (Sensors setting): it reads Closed from the sensor
# and Open from a travel time, and the new Position source state says which.
# A remote Close (and a Toggle that would close) can run an action group and
# wait before it presses the button, and gives way if the door has changed
# in the meantime. Both are off until set, so an existing door behaves as it
# did. Built from the documents, not yet proven on a real door.
# Before release (Claude Fable 5.2, from an independent audit): a press on a
# one-sensor door starts its travel time, so a second Close cannot press a
# door on its way down; the pre-close wait is kept by the tick thread and
# no longer holds up the callback thread; a one-sensor door takes its
# sensor's word at once after an outage; and a delayed press goes only to a
# door that is still open.
# From the re-audit (Claude Opus 5.5): the pre-close wait is timed on the
# monotonic clock; a one-sensor press kept through a sensor outage is settled
# on the sensor's return (Did Not Move or Door Closed), and is kept in the
# plugin's prefs across a restart until its travel time ends; with a warning
# set, a Close on an opening door is refused, and a waiting close is dropped
# if the door was seen shut or moving during the wait.
#
# v1.13.4 (07-12-2026, Claude Sonnet 5.5): Last travel time ignores a run that
# went stuck. The time a jammed door sat stuck is not travel, so a run that
# passed through Stuck no longer sets travelSeconds (st went_stuck).
#
# v1.13.3 (07-12-2026, Claude Sonnet 5.5): the 1.13.2 audit's carries. The
# door state, direction and Is fully open go into the pass's batch before the
# transition stage, so an event fired from the failure path always matches what
# was written. The failed pass's queued events are cleared off the exception
# once fired. Tests check events never fire while the lock is held.
#
# v1.13.2 (07-12-2026, Claude Opus 5.5): the second batch of the December deep
# review. A contact with no `contact` state, or one not heard from for
# "silent too long" hours, is reported. A light-level or presence sensor that
# is disabled, in error, missing its state or whose plugin has stopped is
# warned about and not used, and Test Garage Door Setup checks them. The
# "- none -" device choice carries "0", which Indigo keeps, so an optional
# device can be cleared. Travel time is only a full run from one end to the
# other. A failing tick is logged with its traceback once, not every second.
# The door's states are written together. The signal lamp is put right after
# an outage that outlived a restart, a start mid-travel no longer leaves the
# garage light off, and with "Repeat every" at 0 a stuck door still fires
# Still Open once.
#
# v1.13.1 (07-12-2026, Claude Opus 5.5): fixes from the December deep review.
# A sensor outage on a door that has not moved is no longer handled as the
# door moving: when the sensors come back to the same end there is no Door
# Closed or Opened event, no new time stamp and no lamp change beyond putting
# the signal lamp back, the garage light is left alone while the position is
# unknown, and a door last seen shut waits the first-alert minutes before an
# outage can raise the alarm. A contact whose own plugin has been stopped for
# three minutes is no reading, and Open and Close refuse at once while it is
# stopped. Open and Close refuse a door stuck part-way, and a press still
# waiting to move the door. A stuck door fires Door Stuck only, not Still Open
# as well. Starting the plugin no longer switches the garage light, the first
# look after a start can no longer be taken by the tick thread, and the
# repeat-press window survives a device restart. A press cut short by the
# plugin stopping says so, a relay that reads on at start is warned about
# (nothing is sent to it), and the door's settings are checked when saved.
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
import json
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
PLUGIN_CHECK_SECONDS = 5    # how long one "is that plugin running" answer is reused
# How long a contact's own plugin must stay stopped before its frozen reading
# stops counting. A plugin restart takes seconds, and a server may well start
# Garage Door before the Zigbee bridge; without a grace every restart would flip
# the door to unknown, HomeKit to open and the hall lamp blue. Open and Close do not
# wait for it: they refuse the moment the plugin is seen stopped.
PLUGIN_DOWN_GRACE_SECONDS = 180
# The states read from a presence sensor and a light-level sensor, first found wins.
PRESENCE_STATES = ("onState", "occupancy", "motion")
LUX_STATES      = ("illuminance", "sensorValue")
LIGHT_RETRY_SECONDS = 60    # how soon a light command that raised is tried again
HOMEKIT_RETRY_SECONDS = 60  # how soon a HomeKit variable write that raised is tried again
# How late a close may be pressed after its pre-close wait ended. The warning is
# only a warning if the press follows it: a tick thread held up for longer (the
# Mac asleep, a clock that jumped) drops the close and says so. Above the longest
# press of another door (10 s), which the tick thread may be busy with.
PRE_CLOSE_LATE_SECONDS = 15
# The plugin pref that keeps one-sensor press records across a plugin restart,
# as JSON: door id -> {"at", "from", "reason"}. Not a field in any dialog.
SINGLE_PRESS_PREF = "singlePressRecords"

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


def _or_join(items):
    """a, b or c: a list of names as a person writes it."""
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} or {items[-1]}"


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
        # When each door's relay was last pressed. Kept apart from self.doors,
        # which deviceStopComm clears, so the repeat-press window still holds
        # across a device restart (1.13.1). The single owner of that time.
        self._last_pulse = {}
        # "Is that plugin running" answers: plugin id -> (checked at, True,
        # False or None), and when each plugin was first seen stopped.
        self._plugin_seen = {}
        self._plugin_down_since = {}
        # Failures already logged in full: (where, door id) -> error text.
        # Until 1.13.2 a fault in the one-second tick logged a bare ERROR line
        # every second, with no traceback to diagnose it by.
        self._failing = {}
        # (door id, kind) of the "not yet proven" notes already logged this run.
        self._noted = set()
        # Doors whose relay is being pressed at this moment. A delayed close
        # presses from the tick thread, so two threads can now reach _pulse:
        # this stops both getting past the repeat-press check before either
        # has recorded its press.
        self._pressing = set()
        # One-sensor doors: the press that last set the door travelling,
        # door id -> {"at", "from", "reason"}. Nothing sees such a door leave
        # its open end, so the press itself starts the travel time. Kept apart
        # from self.doors, like _last_pulse, so it outlives a device restart.
        # Kept in the plugin's prefs as well (1.14.0), so a Close a few seconds
        # after a restart mid-travel does not press the door a second time.
        self._single_press = self._load_single_press()
        # Closes waiting for their pre-close wait to end, door id ->
        # {"due", "wait", "reason", "toggle"}. The tick thread presses when due.
        self._pending_close = {}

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
        props = G.clean_pickers(dict(dev.pluginProps))
        # The door's entry and its first look happen in one hold of the lock.
        # Until 1.13.1 the lock was let go between them, and a tick that slipped
        # into the gap took the first look as a real change: a false Door Closed
        # or Opened, the lamps driven, and the open-since time lost. Events from
        # the first look still fire after the lock is let go.
        with self._lock:
            self._start_door(dev, props)
            queued = self._evaluate_held(dev.id, initial=True)
        self._fire_all(queued)
        self._warn_relay_on(dev, props)
        self._note_unproven(dev, props)

    def _note_unproven(self, dev, props):
        """One INFO line, once per run, for a setting nobody has proven yet.

        The one-sensor arrangements and the pre-close warning are built from
        sensor and rival-plugin documents. This house has a two-contact door,
        so nothing here has run on a real one-sensor door.
        """
        if G.is_single(props):
            kind = "a tilt sensor" if G.arrangement(props) == G.ARRANGE_TILT \
                else "one closed-end contact"
            self._note_once(dev, "single",
                            f"this door is set up with {kind}. That arrangement is built "
                            f"from documents and has not been proven on a real door yet. "
                            f"If it works, or does not, please report it at "
                            f"https://github.com/Highsteads/GarageDoor/issues")
        if G.pre_close_active(props):
            self._note_once(dev, "preclose",
                            "the pre-close warning is switched on. It is built from the "
                            "documents and has not been proven with a real sounder yet. "
                            "If it works, or does not, please report it at "
                            "https://github.com/Highsteads/GarageDoor/issues")

    def _note_once(self, dev, kind, message):
        if (dev.id, kind) in self._noted:
            return
        self._noted.add((dev.id, kind))
        self.logger.info(f"{dev.name}: {message}")

    def _warn_relay_on(self, dev, props):
        """Say so if the door relay reads on as the door starts. Send NOTHING.

        A host killed mid-press could leave a relay held on, and an opener
        whose relay has no auto-off of its own would then be held pressed. But
        a command at start is the plugin acting with nobody asking, and on a
        one-button opener that is the one thing it must never do, so this only
        tells the person who can look at it.
        """
        relay_id = props.get("relayId")
        if not relay_id:
            return
        if G.as_reed(self._state_of(relay_id, "onState")) is True:
            self.logger.warning(
                f"{dev.name}: the door relay (device {relay_id}) reads on as the plugin "
                f"starts. It may have been left on when the plugin last stopped. Nothing "
                f"has been sent to it. Check the relay, and switch it off yourself if it "
                f"is still on.")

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
            "operated_by": "",
            "light_want": None,         # last light command that actually went
            "light_mode": None,         # shadow flag when light_want was set
            "moved_since_start": False, # a real door change seen since this start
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
        single = G.is_single(props)
        if not single:
            self._drop_single_press(dev.id)         # left over from a one-sensor setup
        else:
            # A press kept from before the restart (1.14.0). Past its travel
            # time it is finished. Within it the door reads as travelling, with
            # no direction, so Open and Close are refused and Toggle still works.
            press = self._single_press.get(dev.id)
            if (press is not None
                    and abs(time.time() - press["at"]) > G.single_travel_seconds(props)):
                self._drop_single_press(dev.id)
        contact_keys = ("bottomContactId",) if single else ("bottomContactId", "topContactId")
        for key in contact_keys:
            try:
                cid = int(props.get(key) or 0)
            except (TypeError, ValueError):
                cid = 0
            if cid:
                self._watched.setdefault(cid, set()).add(dev.id)

        missing = [k for k in contact_keys if not props.get(k)]
        if missing:
            # Awaiting configuration is not a fault — INFO, not ERROR.
            ask = "the sensor" if single else "the two contact sensors"
            self.logger.info(f"{dev.name}: not configured yet ({', '.join(missing)}) — "
                             f"open its settings and pick {ask}")

    def deviceStopComm(self, dev):
        with self._lock:
            self.doors.pop(dev.id, None)
            for ids in self._watched.values():
                ids.discard(dev.id)
        # A close waiting out its warning does not outlive the door's device:
        # its settings may have just changed, the relay or the warning with them.
        self._cancel_pending_close(dev, "the door's device was stopped or restarted "
                                        "during the wait")

    def deviceUpdated(self, orig_dev, new_dev):
        super().deviceUpdated(orig_dev, new_dev)
        # Loop guard: without it, writing our own state re-enters here forever.
        if new_dev.pluginId == self.pluginId:
            return
        for door_id in list(self._watched.get(new_dev.id, ())):
            try:
                self._evaluate(door_id)
            except Exception as e:
                self._failed(("update", door_id), "Handling a contact change", e)
            else:
                self._recovered(("update", door_id), "Handling a contact change")

    def _failed(self, key, what, e):
        """Log a failure in full once, and again only when its text changes.

        The first sight of a fault is an ERROR with its traceback; the same
        fault again is DEBUG. Until 1.13.2 the tick logged a bare ERROR every
        second, up to 86,400 lines a day with nothing to diagnose it by.
        """
        text = f"{type(e).__name__}: {e}"
        if self._failing.get(key) == text:
            self.logger.debug(f"{what} failed again: {text}")
            return
        self._failing[key] = text
        self.logger.error(f"{what} failed: {text}", exc_info=True)

    def _recovered(self, key, what):
        """One INFO line when something that was failing works again."""
        if self._failing.pop(key, None) is not None:
            self.logger.info(f"{what} is working again")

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

    def _plugin_running(self, plugin_id, fresh=False):
        """Is another plugin running? True, False, or None when it cannot be told.

        None (cannot judge) for no plugin id, our own id, a plugin id the server
        does not know, or a lookup that raised: refusing on those would leave
        the door unknown for good over something that is not an outage. The
        answer is reused for PLUGIN_CHECK_SECONDS unless fresh is asked for.
        Also keeps the time each plugin was first seen stopped.
        """
        if not plugin_id or plugin_id == self.pluginId:
            return None
        now = time.time()
        seen = self._plugin_seen.get(plugin_id)
        if seen and not fresh and (now - seen[0]) < PLUGIN_CHECK_SECONDS:
            running = seen[1]
        else:
            try:
                info = indigo.server.getPlugin(plugin_id)
                running = bool(info.isRunning()) if info.isInstalled() else None
            except Exception as e:
                self.logger.debug(f"Could not tell whether {plugin_id} is running: {e}")
                running = None
            self._plugin_seen[plugin_id] = (now, running)
        if running is False:
            self._plugin_down_since.setdefault(plugin_id, now)
        else:
            self._plugin_down_since.pop(plugin_id, None)
        return running

    def _contact(self, dev_id, label, tilt=False):
        """One position contact: (value, problem, lastChanged epoch).

        problem is None when the reading can be used, otherwise a sentence
        naming the sensor. A contact left blank in the settings is not a
        problem, just not configured yet. Only `contact` is read: it means the
        reed is made, the exact inverse of the device's own onState.

        A contact whose own plugin has been stopped for
        PLUGIN_DOWN_GRACE_SECONDS is no reading: a stopped plugin marks nothing
        in error, so its last value reads exactly like a live one. Until
        1.13.1 a stopped Zigbee bridge left the door on its last position, as
        fact, for as long as the bridge was down.

        tilt: the sensor is a tilt sensor on the door. It is read as `contact`
        (made = closed) when it has one, otherwise from a `tilt` or `tilted`
        state, which is True once the door has swung away from upright (1.14).
        """
        if not G.picked(dev_id):
            return None, None, None
        try:
            d = indigo.devices[int(dev_id)]
        except (KeyError, ValueError, TypeError):
            return None, f"the {label} sensor (device {dev_id}) does not exist", None
        try:
            states = d.states
            owner = getattr(d, "pluginId", "") or ""
            running = self._plugin_running(owner)
            down_since = self._plugin_down_since.get(owner)
            long_down = (running is False and down_since is not None
                         and (time.time() - down_since) >= PLUGIN_DOWN_GRACE_SECONDS)
            why = G.contact_problem(enabled=getattr(d, "enabled", True),
                                    error_state=getattr(d, "errorState", ""),
                                    availability=states.get("availability"),
                                    plugin_running=not long_down)
            changed = Plugin._epoch(getattr(d, "lastChanged", None))
            if why:
                return None, f"the {label} sensor '{d.name}' {why}", changed
            if tilt and "contact" not in states:
                for key in ("tilt", "tilted"):
                    if key in states:
                        return G.tilt_closed(states.get(key)), None, changed
                return None, (f"the {label} sensor '{d.name}' has no 'contact', 'tilt' or "
                              f"'tilted' state and is not a sensor this plugin can read"), changed
            if "contact" not in states:
                # Not a position contact at all, such as a sensor with only an
                # on/off state. Until 1.13.2 the door sat at unknown with
                # healthy sensors and nothing in the log.
                return None, (f"the {label} sensor '{d.name}' has no 'contact' state "
                              f"and is not a position contact this plugin can read"), changed
            return states.get("contact"), None, changed
        except Exception as e:
            return None, f"the {label} sensor (device {dev_id}) cannot be read: {e}", None

    def _contact_silent(self, dev_id, label, props, now):
        """A sentence when a contact has not been heard from for too long, else "".

        Report only: the reading is still used, because a door that has not
        moved sends nothing and its last reading may well be right. A contact
        with no `lastSeen` state is never called silent.
        """
        if not G.picked(dev_id):
            return ""
        try:
            d = indigo.devices[int(dev_id)]
            why = G.contact_silence(d.states.get("lastSeen"), now,
                                    G.cfg_get(props, "silentContactHours"))
        except Exception:
            return ""
        return f"the {label} sensor '{d.name}' {why}" if why else ""

    def _aux_reading(self, dev, props, key, label, state_keys):
        """A light-level or presence reading, or None when it cannot be used.

        Disabled, in error, reported offline, owned by a plugin stopped for
        PLUGIN_DOWN_GRACE_SECONDS, or without any of the states looked for:
        each is no reading, warned about once per plugin run. Until 1.13.2 such
        a sensor silently kept the garage light off, or used a value frozen
        when its plugin stopped.
        """
        dev_id = props.get(key)
        if not G.picked(dev_id):
            return None
        try:
            d = indigo.devices[int(dev_id)]
        except (KeyError, ValueError, TypeError):
            self._warn_once(dev, f"aux_{key}",
                            f"the {label} (device {dev_id}) does not exist, so the garage "
                            f"light is left alone while the door is open.")
            return None
        try:
            why = self._aux_problem(d, state_keys)
        except Exception as e:
            why = f"cannot be read ({e})"
        if why:
            self._warn_once(dev, f"aux_{key}",
                            f"the {label} '{d.name}' {why}, so the garage light is left "
                            f"alone while the door is open.")
            return None
        return self._state_of(dev_id, *state_keys)

    def _aux_problem(self, d, state_keys):
        """Why another sensor cannot be used, or None. Also used by the setup test."""
        owner = getattr(d, "pluginId", "") or ""
        running = self._plugin_running(owner)
        down_since = self._plugin_down_since.get(owner)
        long_down = (running is False and down_since is not None
                     and (time.time() - down_since) >= PLUGIN_DOWN_GRACE_SECONDS)
        states = getattr(d, "states", {}) or {}
        why = G.contact_problem(enabled=getattr(d, "enabled", True),
                                error_state=getattr(d, "errorState", ""),
                                availability=states.get("availability"),
                                plugin_running=not long_down)
        if why:
            return why
        has = any((getattr(d, "onState", None) is not None) if k == "onState"
                  else (k in states) for k in state_keys)
        if not has:
            return f"has none of the states {_or_join(state_keys)}"
        return None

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
        # "0", not "": Indigo drops a list item whose value is "", so with ""
        # an optional device, once picked, could never be cleared (1.13.2).
        # G.clean_pickers turns "0" back into "" where the settings are read.
        return [(G.NONE_PICKED, "- none -")] + items

    def validateDeviceConfigUi(self, valuesDict, typeId, devId):
        """Refuse settings that would make the door misbehave.

        The door relay picked as a light or lamp would press the door whenever
        the light logic switched it, and a travel time of 0 made every journey
        stuck. Nothing was checked until 1.13.1. The rules live in
        garage_logic.validate_door_config, where they are tested.
        """
        errors = G.validate_door_config(valuesDict)
        if not errors:
            return True, valuesDict
        errors_dict = getattr(indigo, "Dict", dict)()
        for key, text in errors.items():
            errors_dict[key] = text
        return False, valuesDict, errors_dict

    @staticmethod
    def getActionGroupList(_filter="", _values_dict=None, _type_id="", _target_id=0):
        """Every action group, for the pre-close warning. "0" means none."""
        items = []
        for g in indigo.actionGroups:
            try:
                items.append((str(g.id), g.name))
            except Exception:
                continue
        items.sort(key=lambda x: x[1].lower())
        return [(G.NONE_PICKED, "- none -")] + items

    def getDoorList(self, _filter="", _values_dict=None, _type_id="", _target_id=0):
        """This plugin's own door devices, for scoping an event to one door."""
        items = [(str(d.id), d.name) for d in indigo.devices.iter("self.garageDoor")]
        items.sort(key=lambda x: x[1].lower())
        # "0" for the same reason as getDeviceList; _fire reads "0" as any door.
        return [(G.NONE_PICKED, "- any door -")] + items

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
            try:
                queued = self._evaluate_held(dev_id, initial)
            except Exception as e:
                # The pass's states went out (see _evaluate_locked), and so must
                # the events it had already raised: the door's state has moved
                # on, so no later pass would raise them (1.13.2). The fault
                # still goes on to the caller.
                failure = e
            else:
                failure = None
        if failure is not None:
            leftover = getattr(failure, "_garage_queued", None) or []
            try:
                failure._garage_queued = None       # never carried by a re-raised fault
            except Exception:
                pass
            self._fire_all(leftover)
            raise failure
        self._fire_all(queued)

    def _evaluate_held(self, dev_id, initial=False):
        """Evaluate one door. The caller holds _lock.

        Returns the events to fire once the caller has let go of the lock, or
        an empty list for a nested call, whose events the outer call fires.
        """
        outer = self._queued is None                # not a nested call
        if outer:
            self._queued = []
        queued = []
        try:
            self._evaluate_locked(dev_id, initial)
        except Exception as e:
            if outer:
                try:
                    e._garage_queued = self._queued
                except Exception:
                    pass
            raise
        finally:
            if outer:
                queued, self._queued = self._queued, None
        return queued

    def _fire_all(self, queued):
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
        # The first look at a door is the first look, whoever takes it. Until
        # 1.13.1 only the caller decided, so a tick that got there before
        # deviceStartComm's own pass handled the start as a real change.
        initial = initial or st["state"] is None

        single = G.is_single(props)
        if single:
            tilt = G.arrangement(props) == G.ARRANGE_TILT
            bottom, b_prob, b_changed = self._contact(
                props.get("bottomContactId"), "tilt" if tilt else "closed-end", tilt=tilt)
            top, t_prob = None, None                # one sensor: no top contact
        else:
            bottom, b_prob, b_changed = self._contact(props.get("bottomContactId"),
                                                      "bottom contact")
            top,    t_prob, _         = self._contact(props.get("topContactId"), "top contact")

        moving_for = (now - st["moving_since"]) if st["moving_since"] else 0.0
        press_over = None                           # a one-sensor press whose travel time is up
        if single:
            moving_for, press_over = self._single_moving_for(dev_id, st, props, now,
                                                             initial, bottom, moving_for)
        state, healthy, problem = G.assess_door(bottom, top, moving_for, props,
                                                bottom_problem=b_prob, top_problem=t_prob)
        if single and state == G.CLOSED:
            self._drop_single_press(dev_id)         # it arrived: that press is finished
        silence_only = False
        if not problem:
            # A contact not heard from for too long is reported but still
            # read (1.13.2): the door's position is not changed by it.
            silent_label = (("tilt" if G.arrangement(props) == G.ARRANGE_TILT else "closed-end")
                            if single else "bottom contact")
            silent = [t for t in (
                self._contact_silent(props.get("bottomContactId"), silent_label, props, now),
                (None if single else
                 self._contact_silent(props.get("topContactId"), "top contact", props, now)))
                if t]
            if silent:
                healthy, problem = False, " and ".join(silent)
                silence_only = True
        batch = {}                                  # this pass's state writes, sent together
        # The writes go out even when a later stage raises (1.13.2): the pass has
        # already moved st["state"] on, so dropping them left doorState a tick
        # behind, or for ever behind when a stage failed every tick. The
        # exception still reaches the tick guard.
        try:
            previous = st["state"]
            st["state"] = state
            # A close waiting out its warning was asked for an open door. Seen
            # shut or travelling in the meantime, it is not that door any more,
            # even if it reads open again by the time the wait ends (1.14.0).
            waiting = self._pending_close.get(dev_id)
            if waiting is not None and state in (G.CLOSED, G.MOVING, G.STUCK):
                waiting["left_open"] = True

            # Did Shadow Mode change since the lamps were last looked at? The lamps
            # are otherwise only set when the door changes state.
            shadow_now = self._shadow_mode()
            lamps_mode_changed = st.get("lamps_mode") is not None and st["lamps_mode"] != shadow_now
            st["lamps_mode"] = shadow_now

            # Which way it is travelling, from the end it was last seen at.
            direction = G.door_direction(state, st.get("last_settled"))
            if state in (G.CLOSED, G.OPEN):
                st["last_settled"] = state

            # The state the pass has decided on goes into the batch before any
            # stage that can queue an event or raise (1.13.3), so an event that
            # goes out from the failure path is never for a state that was not
            # written.
            self._set(dev, "doorState", G.published_state(state, direction), batch=batch)
            self._set(dev, "direction", direction, batch=batch)
            self._set(dev, "isOpen", state == G.OPEN, batch=batch)
            if single:
                # Travelling on the word of a press, not of the sensor, is the timer too.
                timed = state == G.MOVING and dev_id in self._single_press
                self._set(dev, "positionSource", G.position_source(state, props, timed=timed),
                          batch=batch)
            else:
                self._set(dev, "positionSource", G.position_source(state, props), batch=batch)

            # --- transitions -------------------------------------------------
            stuck_announced = False
            # One sensor: a press from the open door set it closing, and the
            # travel time has passed without the sensor seeing it arrive.
            # The same when the sensor was out as the time ran out, and still
            # reads not closed on its return: Did Not Move, not Door Opened.
            close_fell_short = (press_over is not None and press_over.get("from") == G.OPEN
                                and state == G.OPEN
                                and previous in (G.MOVING, G.OPEN, G.UNKNOWN)
                                and not initial)
            if state != previous:
                # Where an unknown spell began. Coming back from one to the same end
                # it started at (or to the first end seen since the plugin started)
                # is not the door moving: nobody saw it move, and until 1.13.1 every
                # Zigbee outage on a shut door ended with a false Door Closed event, a
                # new lastClosed time and the lamps reset.
                if state == G.UNKNOWN:
                    st["unknown_from"] = previous
                back_unchanged = (previous == G.UNKNOWN and state in (G.CLOSED, G.OPEN)
                                  and st.get("unknown_from") in (None, state))
                outage_hall = st.pop("outage_hall", False) if previous == G.UNKNOWN else False
                if previous == G.UNKNOWN:
                    unknown_from = st.pop("unknown_from", None)
                else:
                    unknown_from = None

                # Only real travel starts the travel clock. Until v1.12 Unknown
                # started it too, so after a sensor outage Travel time recorded
                # the length of the outage, and a door seen part-way when the
                # sensors came back went straight to Stuck on the outage's clock.
                if state == G.UNKNOWN:
                    st["moving_since"] = None           # no reading is not travel
                    st["travel_from"] = None
                    st["went_stuck"] = False
                elif state == G.STUCK:
                    # A run that jammed is not a full run: the time it sat stuck
                    # is not travel, so it leaves Last travel time alone (1.13.4).
                    st["went_stuck"] = True
                elif state == G.MOVING and st["moving_since"] is None:
                    st["moving_since"] = now
                    st["went_stuck"] = False
                    # Only travel seen leaving an end can be timed end to end.
                    st["travel_from"] = (previous if previous in (G.CLOSED, G.OPEN)
                                         and not initial else None)
                if state in (G.CLOSED, G.OPEN):
                    # Travel time is a full run, seen leaving one end and reaching
                    # the other. Until 1.13.2 a start mid-travel or a reversal back
                    # to the same end was recorded too.
                    start_end = st.get("travel_from")
                    if (st["moving_since"] and previous in (G.MOVING, G.STUCK)
                            and not single           # one sensor: the far end is the timer
                            and not st.get("went_stuck")
                            and start_end in (G.CLOSED, G.OPEN) and start_end != state):
                        self._set(dev, "travelSeconds", int(now - st["moving_since"]),
                                  batch=batch)
                    st["moving_since"] = None
                    st["travel_from"] = None
                    st["went_stuck"] = False

                if G.is_shut(state):
                    st["left_closed_at"] = None
                    st["last_level"] = G.ALERT_NONE
                    st["last_notified_min"] = None
                elif st["left_closed_at"] is None:
                    if initial:
                        self._seed_opening(dev, st, state, now, b_changed, b_prob)
                    else:
                        st["left_closed_at"] = now

                if back_unchanged and not initial:
                    tail = (", as it was before its position was lost"
                            if unknown_from == state else "")
                    self.logger.info(f"{dev.name}: {G.describe(state, tail=tail)}")
                    # The signal lamp went blue for the outage. Put it to what the
                    # end the door is at calls for, and leave the second lamp alone:
                    # it was never touched for the outage. A restart during the
                    # outage forgets outage_hall, so a lamp still showing the moving
                    # colour is put right too (1.13.2).
                    if outage_hall or self._hall_shows_moving(props):
                        self._apply_lamps(dev, state, props, only_if_different=True,
                                          hall_only=True)
                elif close_fell_short:
                    # Not Door Opened and no new Last opened: as far as anyone
                    # saw, the door never stopped being open. Only the lamps,
                    # which went to the moving colour, are put back.
                    self._apply_lamps(dev, state, props)
                elif not initial:
                    if state != G.UNKNOWN:
                        st["moved_since_start"] = True
                    if state == G.OPEN:
                        self._set(dev, "lastOpened", self._stamp(), batch=batch)
                        self._queue_event(EV_OPENED, dev)
                    elif state == G.CLOSED:
                        self._set(dev, "lastClosed", self._stamp(), batch=batch)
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
                        stuck_announced = True
                    self.logger.info(f"{dev.name}: {G.describe(state, direction=direction)}")

                    # The lamps announce a change of door, and the plugin starting is
                    # not one. Until 1.13 the first look after a start drove them as if
                    # the door had just shut, so every start switched the hall and
                    # conservatory lamps to match a door nobody had touched, and a
                    # start that came before the Zigbee bridge's logged two "device
                    # plugin ... not running" errors.
                    sent = self._apply_lamps(dev, state, props)
                    if state == G.UNKNOWN:
                        st["outage_hall"] = bool(sent)
                elif initial and state in (G.CLOSED, G.OPEN) and self._hall_shows_moving(props):
                    # The first look after a start, at an end, with the signal lamp
                    # still showing the moving colour: it went blue for travel or an
                    # outage the last run did not see the end of (1.13.2). Put the
                    # signal lamp right, and only that lamp.
                    self._apply_lamps(dev, state, props, only_if_different=True,
                                      hall_only=True)
            elif lamps_mode_changed:
                # No door change to ride on, so a change of Shadow Mode would leave
                # the lamps as they were until the door next moved.
                self._apply_lamps(dev, state, props, only_if_different=True)
            if close_fell_short:
                # It may not have moved, or it stopped or came back up; one
                # sensor cannot tell those apart, so the plugin says what it
                # knows, and the next Close is free to press again.
                self.logger.warning(
                    f"{dev.name}: the door button was pressed ({press_over.get('reason')}) "
                    f"{int(abs(now - press_over['at']))} seconds ago to close the door, but it "
                    f"has not reached its closed end, so it is taken to be open. It may "
                    f"not have moved, or it stopped or came back up. Check the door."
                    + (" Its sensor was not answering when that time ran out."
                       if previous == G.UNKNOWN else ""))
                self._queue_event(EV_NO_MOVE, dev)

            # --- sensor problems ---------------------------------------------
            # Said once when it starts or changes, not on every tick.
            if problem and problem != st.get("problem"):
                if problem == G.CONTRADICTION:
                    tail = ""
                elif silence_only:
                    tail = ", so the plugin cannot be sure the reading is current"
                else:
                    tail = ", so the door's position is unknown"
                self.logger.warning(f"{dev.name}: {problem}{tail}")
                if not initial:
                    self._queue_event(EV_SENSOR_FAULT, dev)
            elif not problem and st.get("problem"):
                self.logger.info(f"{dev.name}: the contact sensors are reporting again")
            st["problem"] = problem

            # --- states ------------------------------------------------------
            # Collected, and written in one call at the end of the pass (1.13.2), so
            # a trigger on doorState never reads isOpen or leftClosedAt half done.
            open_min = ((now - st["left_closed_at"]) / 60.0) if st["left_closed_at"] else 0.0
            self._set(dev, "openDurationMinutes", int(open_min), batch=batch)
            self._set(dev, "sensorsHealthy", healthy, batch=batch)
            self._set(dev, "sensorProblem", problem, batch=batch)
            self._set(dev, "leftClosedAt",
                      self._stamp(st["left_closed_at"]) if st["left_closed_at"] else "",
                      batch=batch)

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
                last_level=st["last_level"], last_notified_minutes=st["last_notified_min"],
                unknown_after_closed=(state == G.UNKNOWN and st.get("unknown_from") == G.CLOSED))
            self._set(dev, "alertLevel", level, batch=batch)

            if notify:
                st["last_level"] = level
                st["last_notified_min"] = open_min
                self._set(dev, "lastAlertSent", self._stamp(now), batch=batch)
                if stuck_announced and G.cfg_get(props, "repeatEveryMinutes") > 0:
                    # Door Stuck has just said this. Until 1.13.1 the same tick fired
                    # Still Open as well, so one jam raised two events. The repeat
                    # interval brings Still Open round if it stays stuck. With the
                    # repeat at 0 nothing would bring it round, so a trigger on Still
                    # Open would never hear of the jam: then it fires here, once,
                    # beside Door Stuck, as it did in 1.13 (1.13.2).
                    pass
                else:
                    msg = G.describe(state, open_min, away, night, direction=direction)
                    self.logger.warning(f"{dev.name}: {msg}")
                    self._queue_event(EV_STILL_OPEN if level == G.ALERT_URGENT else EV_LEFT_OPEN,
                                      dev)
            elif level != st["last_level"] and level == G.ALERT_NONE:
                st["last_level"] = level
            if st["last_notified_min"] is None:
                self._set(dev, "lastAlertSent", "", batch=batch)
        finally:
            self._flush(dev, batch)

    def _single_moving_for(self, dev_id, st, props, now, initial, bottom, moving_for):
        """How long a one-sensor door is taken to have been off its closed end.

        Returns (seconds, press): the seconds go to the travel timer, which
        reads the door as travelling up to the travel time and open after it.
        press is the record of a press whose travel time ran out on this pass,
        otherwise None.

        A press from the open door, or from one already travelling, starts the
        travel time from the press (1.14.0): nothing sees a one-sensor door
        leave its open end, so until then a second Close a few seconds after
        the first found the door still "open" and pressed again, which stops
        or reverses a door that is on its way down. While that time runs the
        door reads as travelling, and Open and Close will not press twice.

        With no such press: the first look at a door off its closed end, a
        door already taken to be open, and a door whose sensor has just come
        back from an outage are all taken to have been there a while, so open
        and not travelling. Nothing says when the door left, and after an
        outage a travel time counted from the sensor's return made an open
        door read "closing" and then fire a false Door Opened.
        """
        travel = G.single_travel_seconds(props)
        press = self._single_press.get(dev_id)
        if press is not None:
            since = abs(now - press["at"])          # abs: a clock put back a second is not time up
            if since <= travel:
                return since, None                  # that press's travel time is running
            if bottom is None:
                # Time is up but the sensor cannot be read: keep the press
                # until it can, so its return settles whether the door moved
                # (Did Not Move, or Door Closed) rather than Door Opened.
                return travel + 1.0, None
            self._drop_single_press(dev_id)
            return travel + 1.0, press              # time is up: open, unless the sensor says closed
        if bottom is not None and (initial or st["state"] in (G.OPEN, G.UNKNOWN)):
            return travel + 1.0, None
        return moving_for, None

    def _load_single_press(self):
        """The one-sensor press records kept in the prefs, door id -> record.

        Anything unreadable is dropped: a missing record only means a Close
        right after a restart is judged as it was before 1.14.0.
        """
        try:
            raw = json.loads(self.pluginPrefs.get(SINGLE_PRESS_PREF) or "{}")
        except Exception:
            return {}
        out = {}
        if not isinstance(raw, dict):
            return out
        for key, rec in raw.items():
            try:
                dev_id = int(key)
                at = float(rec["at"])
                came_from = rec["from"]
            except Exception:
                continue
            if came_from in (G.OPEN, G.MOVING) and at == at:     # at == at: not NaN
                out[dev_id] = {"at": at, "from": came_from,
                               "reason": str(rec.get("reason") or "")}
        return out

    def _save_single_press(self):
        """Write the one-sensor press records to the prefs, if they changed."""
        text = json.dumps({str(k): v for k, v in self._single_press.items()}, sort_keys=True)
        if (self.pluginPrefs.get(SINGLE_PRESS_PREF) or "{}") == text:
            return
        try:
            self.pluginPrefs[SINGLE_PRESS_PREF] = text
            indigo.server.savePluginPrefs()
        except Exception as e:
            self.logger.debug(f"Could not save the press record: {e}")

    def _drop_single_press(self, dev_id):
        """Forget a door's one-sensor press, in memory and in the prefs."""
        if self._single_press.pop(dev_id, None) is not None:
            self._save_single_press()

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

    def _set(self, dev, key, value, batch=None):
        """Write one of the door's states if it changed.

        With batch (a dict), the change is only collected, for _flush to send
        with the others in one call.

        A failure is a WARNING the first time for each state in a plugin run,
        then DEBUG. Until v1.12 it was only ever DEBUG, so a state that could
        not be written (for example one missing from an old device) went
        stale with nothing in the Event Log.
        """
        if batch is not None:
            try:
                if dev.states.get(key) != value:
                    batch[key] = value
                return
            except Exception:
                pass                                # fall through to the single write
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

    def _flush(self, dev, batch):
        """Send the states collected by _set in one call.

        If the batch call is refused (a server without it, or one bad state),
        each state is written on its own, so one bad state cannot hold up the
        others, and each failure is warned about by _set as before.
        """
        if not batch:
            return
        try:
            dev.updateStatesOnServer([{"key": k, "value": v} for k, v in batch.items()])
            return
        except Exception as e:
            self.logger.debug(f"Writing the door's states together failed ({e}); "
                              f"writing them one at a time")
        for key, value in batch.items():
            self._set(dev, key, value)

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
        # Each sensor is read only when its tick-box makes it count, so a sensor
        # that plays no part is never warned about as keeping the light off.
        present = (self._aux_reading(dev, props, "presenceSensorId", "presence sensor",
                                     PRESENCE_STATES)
                   if G.cfg_get(props, "lightOnlyIfPresent") else None)
        lux_id  = props.get("luxSensorId")
        lux     = (self._aux_reading(dev, props, "luxSensorId", "light-level sensor",
                                     LUX_STATES)
                   if lux_id and G.cfg_get(props, "lightOnlyIfDark") else None)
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
        if (st.get("light_mode") is None and not st.get("moved_since_start")
                and state in (G.CLOSED, G.OPEN)):
            # The first opinion since the door started, at a settled end, and
            # the door has not moved since: note it, send nothing. The plugin
            # starting is not the door changing, and until 1.13.1 every start
            # (and every save of the door's settings) switched off a garage
            # light somebody had put on by hand with the door shut. A door seen
            # travelling is being used, so that opinion is sent: until 1.13.2 a
            # start mid-travel after dark noted "on" as done and the light
            # stayed off once the door was open.
            st["light_mode"] = shadow
            st["light_want"] = want
            return
        reconcile = False
        if st.get("light_mode") != shadow:
            st["light_mode"] = shadow               # mode changed: reconcile
            st["light_want"] = None
            reconcile = True
        if st.get("light_want") == want:
            return                                  # already done, do not repeat
        word = "on" if want else "off"
        if shadow:
            st["light_want"] = want                 # in shadow, "done" = said so
            self.logger.debug(f"[shadow] would turn the garage light {word}")
            return
        if reconcile and G.as_reed(self._state_of(light_id, "onState")) is want:
            st["light_want"] = want                 # already right: nothing to send
            st["light_fail_at"] = None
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

    def _apply_lamps(self, dev, state, props, only_if_different=False, hall_only=False):
        """Drive the house lamps that announce the door.

        Ported from Garage_Door_Controller.py so the scripts can retire. Every
        device here is optional — a plugin carrying one house's decoration is no
        use to anyone else, so nothing fires unless it has been configured.

        only_if_different is the reconcile after Shadow Mode changes: a lamp
        already showing what it should is left alone, so nothing flashes.
        hall_only puts the signal lamp right and leaves the second lamp alone
        (the end of a sensor outage, 1.13.1).

        Returns True when a signal lamp command went.
        """
        hall_id = props.get("hallLampId")
        cons_id = None if hall_only else props.get("conservatoryId")
        if not hall_id and not cons_id:
            return False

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
            return False

        hall_sent = False
        want = plan.get("hall")
        if hall_id and want:
            try:
                lamp = indigo.devices[int(hall_id)]
                if want == G.HALL_OFF:
                    if not (only_if_different and self._lamp_is_off(lamp)):
                        indigo.device.turnOff(lamp)
                        hall_sent = True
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
                        hall_sent = True
                        indigo.dimmer.setBrightness(lamp, 100)
            except Exception as e:
                self.logger.error(f"Hall lamp: {e}")

        want_c = plan.get("conservatory")
        if cons_id and want_c is not None:
            try:
                if only_if_different and self._state_of(cons_id, "onState") is want_c:
                    return hall_sent
                indigo.device.turnOn(int(cons_id)) if want_c else indigo.device.turnOff(int(cons_id))
            except Exception as e:
                self.logger.error(f"Conservatory lamp: {e}")
        return hall_sent

    def _hall_shows_moving(self, props):
        """True when the signal lamp is showing exactly the moving colour."""
        hall_id = props.get("hallLampId")
        if not G.picked(hall_id) or not G.cfg_get(props, "lampsFollowDoor"):
            return False
        try:
            lamp = indigo.devices[int(hall_id)]
        except (KeyError, ValueError, TypeError):
            return False
        rgb = G.parse_rgb(props.get("hallColourMoving"), _LAMP_FALLBACK["moving"])
        return self._lamp_shows(lamp, rgb)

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
                    except self.StopThread:
                        raise
                    except Exception as e:
                        self._failed(("tick", dev_id), "The door tick", e)
                    else:
                        self._recovered(("tick", dev_id), "The door tick")
                # Closes whose pre-close wait is up. Apart from the pass above,
                # so a door whose tick is failing still has its waiting close
                # looked at (and dropped, with a reason) when it falls due.
                for dev_id in list(self._pending_close.keys()):
                    try:
                        self._close_when_due(dev_id)
                    except self.StopThread:
                        raise
                    except Exception as e:
                        self._failed(("due", dev_id), "A close after its warning", e)
                    else:
                        self._recovered(("due", dev_id), "A close after its warning")
                self.sleep(self._tick_sleep() if self._pending_close else TICK_SECONDS)
        except self.StopThread:
            self._drop_pending_closes("the plugin was stopping")

    def _tick_sleep(self):
        """The tick's sleep, cut short so a waiting close is pressed on time."""
        try:
            soonest = min(p["due"] for p in list(self._pending_close.values()))
        except ValueError:
            return TICK_SECONDS
        return max(0.05, min(TICK_SECONDS, soonest - time.monotonic()))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _pulse(self, dev, reason):
        """Fire the momentary relay. Direction is decided by the opener, not us.

        One press of a door at a time. Every press used to come from Indigo's
        one callback thread; a close delayed by the pre-close wait now presses
        from the tick thread, and without this both could pass the
        repeat-press check before either had recorded its press.
        """
        with self._lock:
            if dev.id in self._pressing:
                busy = True
            else:
                busy = False
                self._pressing.add(dev.id)
        if busy:
            self.logger.warning(f"{dev.name}: ignoring a press ({reason}) while another "
                                f"press of the door button is under way")
            return False
        try:
            return self._pulse_now(dev, reason)
        finally:
            with self._lock:
                self._pressing.discard(dev.id)

    def _pulse_now(self, dev, reason):
        st = self.doors.get(dev.id)
        props = st["props"] if st else G.clean_pickers(dict(dev.pluginProps))
        now = time.time()

        debounce = G.debounce_seconds(props)
        # Checked whatever self.doors holds: until 1.13.1 the window lived on
        # the door's runtime entry, so a press made while the device was
        # restarting (no entry) was never guarded.
        if debounce and (now - self._last_pulse.get(dev.id, 0.0)) < debounce:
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
        with self._lock:
            self._last_pulse[dev.id] = now
        if st:
            with self._lock:                        # the tick reads these
                st["operated_by"] = reason
                # Only a door at one end can prove it moved: its end sensor
                # lets go. A press mid-travel may just stop it, which looks
                # the same.
                # A one-sensor door shown as open is only inferred open: its
                # leaving that end is not seen, so a press from there cannot
                # be checked that way. The press itself starts the door's
                # travel time instead (_single_moving_for), and the same goes
                # for a press on a door already travelling, after which the
                # way it is going is anyone's guess.
                if G.is_single(props) and st.get("state") in (G.OPEN, G.MOVING):
                    self._single_press[dev.id] = {"at": now, "from": st["state"],
                                                  "reason": reason}
                    self._save_single_press()
                    if st["state"] == G.MOVING:
                        st["last_settled"] = None   # stopped or turned back: not known
                elif st.get("state") in (G.CLOSED, G.OPEN):
                    st["press_check"] = {"at": time.time(), "from": st["state"],
                                         "reason": reason}
        self._set(dev, "lastOperatedBy", reason)

        try:
            self.sleep(pulse_s)
            indigo.device.turnOff(int(relay_id))
        except self.StopThread:
            # Indigo is stopping the plugin: sleep() raises at once, so the
            # press was cut short. Until 1.13.1 this fell into the branch below
            # and logged "the first release failed (None)".
            try:
                indigo.device.turnOff(int(relay_id))
                self.logger.warning(f"{dev.name}: pressed the door button ({reason}) as the "
                                    f"plugin was stopping, so the press was cut short and "
                                    f"may not have moved the door")
            except Exception as e2:
                self.logger.error(f"{dev.name}: pressed the door button ({reason}) as the "
                                  f"plugin was stopping, and could not release the relay. "
                                  f"It may still be on. Check it now. ({e2})")
            return True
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

    def _door_now(self, dev):
        """The door's runtime entry, for an action about to decide on a press.

        A one-sensor door is read again first. Its state turns on the clock
        and on the last press as well as on the sensor, and the tick may not
        have run since that press, so without this a second Close arriving
        inside the same second still saw "open". A two-contact door is read
        as it always was, from the last evaluation.
        """
        st = self.doors.get(dev.id, {})
        if st and G.is_single(st.get("props")):
            try:
                self._evaluate(dev.id)
            except Exception as e:
                self._failed(("action", dev.id), "Re-reading the door before a press", e)
            else:
                self._recovered(("action", dev.id), "Re-reading the door before a press")
            st = self.doors.get(dev.id, {})
        return st

    def actionOpenDoor(self, action):
        dev = self._door_for(action)
        if not dev:
            return
        # Open is the last word: a close still waiting out its warning is dropped.
        self._cancel_pending_close(dev, "Open was asked for")
        st = self._door_now(dev)
        if st.get("state") == G.OPEN:
            self.logger.info(f"{dev.name}: already open, nothing to do")
            return                                    # idempotent, per the spec
        if self._refuse_pending(dev, st, "open"):
            return
        if self._refuse_unknown(dev, st, "open"):
            return
        if self._refuse_stale_contacts(dev, st, "open"):
            return
        if self._refuse_moving(dev, st, G.OPENING):
            return
        self._pulse(dev, action.props.get("source") or "action:open")

    def _close_blocked(self, dev, st):
        """True (and logged) when a Close should not press the button.

        The checks Close has always made, in the order it made them. After a
        pre-close wait the stricter _delayed_press_blocked is used instead.
        """
        if st.get("state") == G.CLOSED:
            self.logger.info(f"{dev.name}: already closed, nothing to do")
            return True
        return (self._refuse_pending(dev, st, "close")
                or self._refuse_unknown(dev, st, "close")
                or self._refuse_stale_contacts(dev, st, "close")
                or self._refuse_moving(dev, st, G.CLOSING))

    def actionCloseDoor(self, action):
        dev = self._door_for(action)
        if not dev:
            return
        st = self._door_now(dev)
        if self._close_blocked(dev, st):
            return
        if self._refuse_close_while_opening(dev, st):
            return
        reason = action.props.get("source") or "action:close"
        if not self._pre_close_warning(dev, st, reason):
            return
        self._pulse(dev, reason)

    def _refuse_close_while_opening(self, dev, st):
        """With a pre-close warning set, a Close on an opening door is refused.

        The warning, and the wait after it, are for an open door about to
        close. Until this a Close on an opening door was written down to press
        once the wait ended, when the door had reached the top. Without a
        warning set a Close still presses an opening door, as it always has.
        """
        if not G.pre_close_active(st.get("props") or {}):
            return False
        if st.get("state") != G.MOVING:
            return False
        if G.door_direction(G.MOVING, st.get("last_settled")) != G.OPENING:
            return False
        self.logger.info(f"{dev.name}: not asked to close while the door is opening. "
                         f"Ask again once it is open.")
        return True

    def _pre_close_warning(self, dev, st, reason, toggle=False):
        """Warn, and say whether the button should be pressed at once (1.14).

        Runs the door's pre-close action group (a sounder or a lamp), so that
        anyone under a door closed from a phone has a moment to see or hear
        it. Nothing set means no warning and no wait: True at once. A group
        with no wait is run, and True at once.

        With a wait, the close is written down with the time it falls due and
        this returns False straight away: the tick thread presses the button
        when the time comes (_close_when_due). The wait is not slept here.
        Indigo runs every action and every device update of a plugin on one
        thread, so a sleep of up to 60 seconds on it held up the other doors'
        actions and every contact change for as long. The caller is not kept
        waiting either.

        A warning that cannot run (the group deleted, the call failing) stops
        the close, with an error that says so: the warning is what was asked
        for. A close already waiting is not asked for twice. Shadow Mode runs
        nothing and waits for nothing, as it does not press the button.

        toggle: the press is a Toggle from an open door.
        """
        props = st.get("props") or {}
        if not G.pre_close_active(props):
            return True
        group = G.pre_close_group(props)
        wait = G.pre_close_wait(props)
        if self._shadow_mode():
            self.logger.info(f"[shadow] {dev.name}: would run the pre-close warning "
                             f"and wait {wait} s before closing ({reason})")
            return True

        waiting = self._pending_close.get(dev.id)
        if waiting is not None:
            left = max(0, int(round(waiting["due"] - time.monotonic())))
            self.logger.info(f"{dev.name}: a close is already due in {left} "
                             f"second{'' if left == 1 else 's'}, after its warning. "
                             f"Nothing to do.")
            return False

        name = ""
        if group:
            try:
                name = indigo.actionGroups[int(group)].name
                indigo.actionGroup.execute(int(group))
            except Exception as e:
                self.logger.error(f"{dev.name}: not closing, because the pre-close warning "
                                  f"(action group {group}) could not be run: {e}. Fix or clear "
                                  f"the action group in the door's settings. Pulse Relay still "
                                  f"presses the button.")
                return False
        said = f"ran the warning '{name}'" if name else "no warning group is set"
        self.logger.info(f"{dev.name}: {said}; closing in {wait} "
                         f"second{'' if wait == 1 else 's'} ({reason})")
        if not wait:
            return True
        with self._lock:
            # Timed on the monotonic clock (1.14.0): a change of the Mac's
            # clock can neither cut the wait short nor stretch it.
            self._pending_close[dev.id] = {"due": time.monotonic() + wait, "wait": wait,
                                           "reason": reason, "toggle": bool(toggle)}
        return False

    def _close_when_due(self, dev_id):
        """Press the button for a close whose pre-close wait is up.

        Called from the tick thread. The door is read afresh first, and the
        button is pressed only if the door is still open, as it was when the
        close was asked for (_delayed_press_blocked), and only within
        PRE_CLOSE_LATE_SECONDS of the time it fell due.
        """
        waiting = self._pending_close.get(dev_id)
        if waiting is None:
            return
        left = waiting["due"] - time.monotonic()
        if 0 < left <= waiting["wait"] + PRE_CLOSE_LATE_SECONDS:
            return                                  # still waiting
        with self._lock:
            waiting = self._pending_close.pop(dev_id, None)
        if waiting is None:
            return                                  # cancelled in the meantime
        try:
            dev = indigo.devices[dev_id]
        except KeyError:
            return
        done = "toggled" if waiting["toggle"] else "closed"
        if left > 0 or -left > PRE_CLOSE_LATE_SECONDS:
            # Long past (the tick was held up, the Mac slept). The warning was
            # not just now, so the press it promised is not made. The wait is
            # on the monotonic clock, so a change of the time of day plays no
            # part; left > 0 here could only be a clock fault.
            self.logger.warning(f"{dev.name}: not {done} after the warning, because the "
                                f"wait did not end when it should have (the plugin was "
                                f"held up). Ask again if it is still wanted.")
            return
        try:
            self._evaluate(dev_id)
        except Exception as e:
            self.logger.warning(f"{dev.name}: not {done} after the warning, because the "
                                f"door could not be read again ({e}).")
            return
        st = self.doors.get(dev_id, {})
        if self._delayed_press_blocked(dev, st, waiting["toggle"]):
            return
        if waiting.get("left_open"):
            self.logger.warning(f"{dev.name}: not {done} after the warning, because the "
                                f"door was seen to close or move during the wait, so the "
                                f"warning was for a door that has since changed. Ask again "
                                f"if it is still wanted.")
            return
        self._pulse(dev, waiting["reason"])

    def _delayed_press_blocked(self, dev, st, toggle=False):
        """True (and logged) when a press delayed by the pre-close wait must not go.

        The warning was given for an open door about to close. Only a door
        that is still open is pressed. One that somebody has shut is left
        shut. One that is closing, opening, moving, stuck or unknown is left
        alone: a press on a moving door stops or reverses it, and one that
        was shut and opened again during the wait is on its way up, where
        the plain Close check would have pressed it. On a one-sensor door the
        reading just taken says closed the moment the sensor does.
        """
        state = st.get("state")
        done = "toggled" if toggle else "closed"
        if state == G.CLOSED and not toggle:
            self.logger.info(f"{dev.name}: already closed, nothing to do")
            return True
        if state != G.OPEN:
            reads = G.published_state(state, G.door_direction(state, st.get("last_settled"))) \
                if state else "unknown"
            self.logger.warning(f"{dev.name}: not {done} after the warning, because "
                                f"the door is no longer open (it reads {reads}).")
            return True
        verb = "toggle" if toggle else "close"
        return (self._refuse_pending(dev, st, verb)
                or self._refuse_stale_contacts(dev, st, verb))

    def _cancel_pending_close(self, dev, why):
        """Drop a close that is waiting out its warning, and say so. True if there was one."""
        with self._lock:
            waiting = self._pending_close.pop(dev.id, None)
        if waiting is None:
            return False
        done = "toggled" if waiting["toggle"] else "closed"
        self.logger.warning(f"{dev.name}: {why}, so the door was not {done} after the "
                            f"warning ({waiting['reason']}).")
        return True

    def _drop_pending_closes(self, why):
        """Drop every waiting close, as the plugin stops. Nothing is pressed."""
        for dev_id in list(self._pending_close.keys()):
            try:
                dev = indigo.devices[dev_id]
            except Exception:
                with self._lock:
                    self._pending_close.pop(dev_id, None)
                continue
            self._cancel_pending_close(dev, why)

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

    def _refuse_pending(self, dev, st, verb):
        """Open and Close do not press again while the last press is still due
        to move the door.

        A press from an end is given PRESS_CONFIRM_SECONDS to show the door
        leaving that end. Until 1.13.1 only the 5-second repeat window stood in
        the way, so an Open retried 6 seconds later, with the first press still
        queued behind a slow relay plugin, could press twice and stop the door
        part-way. After the wait, Did Not Move is reported and a retry is free.
        """
        check = st.get("press_check")
        if not check:
            return False
        waited = time.time() - check["at"]
        if waited >= G.PRESS_CONFIRM_SECONDS:
            return False
        self.logger.info(f"{dev.name}: not asked to {verb} again. The button was pressed "
                         f"{int(waited)} seconds ago and the door has not left its end yet.")
        return True

    def _refuse_stale_contacts(self, dev, st, verb):
        """Open and Close do nothing while a contact's own plugin is stopped.

        A stopped plugin leaves its contacts on their last values with no
        error, so "already closed" or "open it" would be judged from a reading
        that may be out of date: a door worked by hand meanwhile would then
        move the opposite way. Checked afresh, with no grace: refusing a press
        costs nothing, and Toggle is still there.
        """
        props = st.get("props") or {}
        contacts = (("bottomContactId", "bottom contact"), ("topContactId", "top contact"))
        if G.is_single(props):
            # One sensor: a top contact left in the settings plays no part.
            contacts = (("bottomContactId", "tilt" if G.arrangement(props) == G.ARRANGE_TILT
                         else "closed-end"),)
        for key, label in contacts:
            try:
                d = indigo.devices[int(props.get(key) or 0)]
            except (KeyError, ValueError, TypeError):
                continue                    # a missing contact makes the door unknown
            if self._plugin_running(getattr(d, "pluginId", "") or "", fresh=True) is False:
                self.logger.warning(f"{dev.name}: not asked to {verb}. The {label} sensor "
                                    f"'{d.name}' belongs to a plugin that is not running, so "
                                    f"the door's last position cannot be trusted. Use Toggle "
                                    f"if you mean to press the button anyway.")
                return True
        return False

    def _refuse_moving(self, dev, st, want):
        """Open and Close do nothing to a door already travelling that way, or
        to one stopped part-way.

        The opener has one button, and a press on a moving door stops or
        reverses it — so "open" sent twice (HomeKit retrying, two triggers)
        used to stop the door it had just started, once the repeat-press
        window had passed. A door moving with no known direction (the plugin
        started mid-travel) is refused too: the press could do either. A
        door heading the OTHER way is still pressed, as before.

        A STUCK door is refused whatever way it was last going (1.13.1). It has
        stopped part-way, so the next press could send it either way, and a
        stop or reversal from the wall button or a safety beam is invisible to
        the plugin. Until 1.13.1 Open and Close always pressed it.
        """
        verb = "open" if want == G.OPENING else "close"
        if st.get("state") == G.STUCK:
            self.logger.warning(f"{dev.name}: not asked to {verb}. The door has stopped "
                                f"part-way, and a press could send it either way. Use Toggle "
                                f"if you mean to press the button anyway.")
            return True
        if st.get("state") != G.MOVING:
            return False
        direction = G.door_direction(G.MOVING, st.get("last_settled"))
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
            reason = action.props.get("source") or "action:toggle"
            st = self._door_now(dev)
            # A Toggle from an open door closes it, so it gets the pre-close
            # warning too. Pulse Relay is the raw press and never does.
            if (st.get("state") == G.OPEN
                    and not self._pre_close_warning(dev, st, reason, toggle=True)):
                return
            self._pulse(dev, reason)

    def actionPulseRelay(self, action):
        dev = self._door_for(action)
        if dev:
            self._door_now(dev)                     # a one-sensor door: press from what it is now
            self._pulse(dev, action.props.get("source") or "action:pulse")

    def actionRefreshState(self, action):
        dev = self._door_for(action)
        if dev:
            self._evaluate(dev.id)
            note = str(action.props.get("source") or "").strip()
            state = self.doors.get(dev.id, {}).get("state")
            self.logger.info(f"{dev.name}: "
                             f"{G.describe(state, tail=f' ({note})' if note else '')}")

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
            single = G.is_single(p)
            tilt = G.arrangement(p) == G.ARRANGE_TILT
            if single:
                self.logger.info(f"  ----  sensors: one {'tilt sensor' if tilt else 'closed-end contact'}, "
                                 f"open is worked out from a {G.single_travel_seconds(p)} s travel time")
            group = G.pre_close_group(p)
            if group:
                try:
                    self.logger.info(f"  PASS  pre-close warning: action group "
                                     f"'{indigo.actionGroups[int(group)].name}', then wait "
                                     f"{G.pre_close_wait(p)} s")
                except (KeyError, ValueError, TypeError):
                    self.logger.error(f"  FAIL  pre-close warning: action group {group} "
                                      f"does not exist, so a remote close is refused")
            elif G.pre_close_wait(p):
                self.logger.info(f"  PASS  pre-close wait of {G.pre_close_wait(p)} s, "
                                 f"no action group")
            for label, key, state_key in (
                    ("closed-end contact" if single and not tilt else
                     "tilt sensor" if tilt else "bottom contact",
                     "bottomContactId", None if tilt else "contact"),
                    (None if single else "top contact", "topContactId", "contact"),
                    ("relay",          "relayId",         None),
                    ("presence",       "presenceSensorId", None),
                    ("lux",            "luxSensorId",     None),
                    ("garage light",   "garageLightId",   None),
                    ("signal lamp",    "hallLampId",      None),
                    ("second lamp",    "conservatoryId",  None),
                    ("restore reference", "restoreReferenceId", "onState")):
                if label is None:
                    continue                    # the top contact, on a one-sensor door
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
                aux = {"presenceSensorId": PRESENCE_STATES,
                       "luxSensorId": LUX_STATES}.get(key)
                if aux:
                    why = self._aux_problem(d, aux)
                    if why:
                        self.logger.error(f"  FAIL  {label}: {d.name} {why}")
                        continue
                    extra = f" ({self._state_of(dev_ref, *aux)!r})"
                if state_key:
                    v = getattr(d, "onState", None) if state_key == "onState" \
                        else d.states.get(state_key)
                    extra = f" ({state_key}={v!r})"
                    if v is None:
                        self.logger.error(f"  FAIL  {label}: {d.name} has no "
                                          f"'{state_key}' state")
                        continue
                if key == "bottomContactId" and tilt:
                    have = [k for k in ("contact", "tilt", "tilted") if k in d.states]
                    if not have:
                        self.logger.error(f"  FAIL  {label}: {d.name} has none of the states "
                                          f"contact, tilt or tilted")
                        continue
                    extra = f" ({have[0]}={d.states.get(have[0])!r})"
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
