#! /usr/bin/env python
# -*- coding: utf-8 -*-
# Filename:    test_deep_review_gd4.py
# Description: Regression tests for the 1.13.2 audit's carries (plugin 1.13.3):
#              an event fired from the failure path matches the state written,
#              events never fire while the lock is held, and a failed pass's
#              queued events are not left on the exception.
# Author:      CliveS & Claude Sonnet 5.5
# Date:        07-12-2026
# Version:     1.0
#
# Uses the stubbed-Indigo `plugin` fixture. No test here presses the relay.

import threading

import pytest

from test_deep_review_gd2 import _listen, _fired, _set_contacts


def _fail_lamps(p):
    def boom(*a, **k):
        raise RuntimeError("lamp stage failed")
    p._apply_lamps = boom


def test_an_event_from_the_failure_path_matches_the_state_written(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    assert door.states["doorState"] == "closed"
    _fail_lamps(p)                      # raises in the transition stage, after the event is queued
    _set_contacts(ind, False, True)
    with pytest.raises(RuntimeError, match="lamp stage failed"):
        p._evaluate(door.id)
    fired = _fired(ind) == ["doorOpened"]
    written = door.states["doorState"] == "open" and door.states["isOpen"] is True
    assert fired == written
    assert written, "the state is written whenever the event goes out"


def _watch_lock(p, seen):
    real = p._fire

    def watching(event_id, dev):
        got = []

        def probe():
            ok = p._lock.acquire(blocking=False)
            got.append(ok)
            if ok:
                p._lock.release()

        t = threading.Thread(target=probe)
        t.start()
        t.join()
        seen.append(got[0])
        return real(event_id, dev)

    p._fire = watching


def test_events_are_not_fired_while_the_lock_is_held(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    seen = []
    _watch_lock(p, seen)
    _set_contacts(ind, False, True)
    p._evaluate(door.id)
    assert seen and all(seen), "the normal path fired with the lock held"


def test_events_from_a_failed_pass_are_not_fired_while_the_lock_is_held(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    seen = []
    _watch_lock(p, seen)
    _fail_lamps(p)
    _set_contacts(ind, False, True)
    with pytest.raises(RuntimeError):
        p._evaluate(door.id)
    assert seen and all(seen), "the failure path fired with the lock held"


def test_the_exception_does_not_carry_the_queued_events(plugin):
    p, ind, door, _ = plugin
    p.startup()
    _listen(p, "doorOpened")
    p.deviceStartComm(door)
    _fail_lamps(p)
    _set_contacts(ind, False, True)
    with pytest.raises(RuntimeError) as info:
        p._evaluate(door.id)
    assert not getattr(info.value, "_garage_queued", None)
