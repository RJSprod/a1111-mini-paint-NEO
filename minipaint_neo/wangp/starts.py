"""Hearing WanGP's runs before they take the card, for another extension in this process.

SD-Neo-ModelSwitchRefiner runs a language model on the card WanGP renders on,
and the user's word for it (2026-12-17) is: "as soon as wan2gp needs vram
that's not available, LLM should jump into shared mode, so wan2gp only
generates with vram", and "for return to full, i want it immediate when there
is no queue pending in wan2gp". So that extension needs two things it could
only guess at from the card's readings: the moment a run is about to take the
card, early enough to make room first, and the moment WanGP has nothing left
to do.

Bridge 1.25.0 announces every run from in front of WanGP's GPU lock and holds
the run there until Forge says the card is clear, for a few seconds at most
(the bridge's ``starts.py``). This module is Forge's half: one thread, alive
while somebody is subscribed and the managed WanGP is up, that keeps one
``watch`` open on the bridge's loopback control surface. A start is handed to
every subscriber, in this thread and in order, and only when each has returned
is the bridge told the card is clear; a change of what WanGP has to do - a run
over, the queue emptied - is handed to them the same way.

Server side only: a loopback request with a deadline, asked again within a
second of each answer. No page of this extension's is involved and nothing is
held open towards a browser.

What a subscriber is handed is a plain dict, closed (``EVENT_KEYS``):

``kind``      "start" - a run is about to take the card; "busy" - WanGP has
              work; "idle" - it has none, and nothing of Forge's is waiting to
              be handed to it.
``model``     the model type the run's first task asks for, or "" (WanGP's own
              word, never a path).
``pending``   what :func:`pending` answers at that moment.

A subscriber must not raise and should not take long: the run is waiting for
it. Anything it raises is swallowed and logged, and the run goes ahead.
"""

from __future__ import annotations

import logging
import threading
import time
import typing

logger = logging.getLogger(__name__)

#: Bumped when an event's keys or a function's answer change meaning.
STARTS_VERSION = 1
EVENT_KEYS = ("kind", "model", "pending")
PENDING_KEYS = ("busy", "worker", "task_running", "queue_length", "forge_waiting", "known")
"""``pending()``'s keys, and the only ones. ``known`` is False while no watch has
answered since WanGP started, and every other value is then a guess."""

#: How long one watch is held open on the bridge, and how long the request waits
#: beyond that before calling the bridge silent.
WATCH_SECONDS = 20.0
WATCH_SLACK = 10.0
#: How long the thread rests after a refusal (WanGP not up, an older bridge).
REST_SECONDS = 2.0

_lock = threading.RLock()
_subscribers: typing.List[typing.Callable[[dict], typing.Any]] = []
_state: typing.Dict[str, typing.Any] = {
    "thread": None, "since": None, "known": {}, "busy": None, "heard": False, "instance": "",
}
_seams: typing.Dict[str, typing.Any] = {"sleep": time.sleep}


def subscribe(listener: typing.Callable[[dict], typing.Any]) -> typing.Callable[[], None]:
    """Hand ``listener`` every start and every change between busy and idle.

    Returns a function that unsubscribes it. Starts the watching thread.
    """
    with _lock:
        if listener not in _subscribers:
            _subscribers.append(listener)
        _ensure_thread()

    def unsubscribe() -> None:
        with _lock:
            if listener in _subscribers:
                _subscribers.remove(listener)

    return unsubscribe


def _forge_waiting() -> int:
    """Jobs of Forge's own that WanGP has not been handed yet: still being prepared."""
    try:
        from ..clipboard import outbox

        return int(outbox.pending_count())
    except Exception:
        return 0


def pending() -> dict:
    """Whether WanGP has anything to do, as the last watch said. Never raises.

    ``busy`` is True while WanGP has a worker, a task on the card or anything in
    its queue, or while a job of Forge's is still being prepared for it; False
    when none of those; None while nothing has been heard (no watch has
    answered since WanGP started, or this bridge cannot be watched).
    """
    with _lock:
        known = dict(_state["known"])
        heard = bool(_state["heard"])
    waiting = _forge_waiting()
    if not heard:
        return {"busy": True if waiting else None, "worker": None, "task_running": None,
                "queue_length": None, "forge_waiting": waiting, "known": False}
    return {"busy": _busy(known) or waiting > 0, "worker": known.get("worker"),
            "task_running": known.get("task_running"), "queue_length": known.get("queue_length"),
            "forge_waiting": waiting, "known": True}


def watching() -> bool:
    """Whether a watch is being kept on the bridge now."""
    with _lock:
        return bool(_state["heard"])


def _busy(activity: typing.Mapping[str, typing.Any]) -> bool:
    queue = activity.get("queue_length")
    return bool(activity.get("worker") or activity.get("task_running")
                or (isinstance(queue, int) and queue > 0))


def _hand(event: dict) -> None:
    with _lock:
        listeners = list(_subscribers)
    for listener in listeners:
        try:
            listener(dict(event))
        except Exception:
            logger.warning("Mini Paint NEO: a listener for WanGP's runs failed", exc_info=True)


def _ensure_thread() -> None:
    thread = _state["thread"]
    if thread is not None and thread.is_alive():
        return
    thread = threading.Thread(target=_run, name="minipaint-wangp-starts", daemon=True)
    _state["thread"] = thread
    thread.start()


def _run() -> None:
    while True:
        with _lock:
            if not _subscribers:
                _state["thread"] = None
                return
        try:
            rested = not step()
        except Exception:
            logger.debug("Mini Paint NEO: the watch on WanGP's runs failed a step", exc_info=True)
            rested = True
        if rested:
            _seams["sleep"](REST_SECONDS)


def step() -> bool:
    """One watch on the bridge, and what it answered handed on. False when no watch
    could be kept (WanGP not up, an older bridge), so the caller rests. Public for tests."""
    from . import control, errors, runtime  # noqa: F401 - errors is the refusal's home

    try:
        current = runtime.current()
        instance = str(getattr(current, "instance_id", "") or "")
    except Exception:
        instance = ""
    hello = control.last_hello()
    if hello is None:
        try:
            hello = control.hello()
        except Exception:
            hello = None
    if not isinstance(hello, dict) or not (hello.get("capabilities") or {}).get("starts"):
        _forget_heard()
        return False
    with _lock:
        if instance != _state["instance"]:
            _state["instance"], _state["since"], _state["known"], _state["busy"] = instance, None, {}, None
        since = _state["since"]
        known = dict(_state["known"])
    try:
        answer = control.call("watch", {"since": -1 if since is None else since, "known": known,
                                        "timeout_s": 0 if since is None else WATCH_SECONDS},
                              timeout=WATCH_SECONDS + WATCH_SLACK)
    except Exception:
        _forget_heard()
        return False
    count = answer.get("starts") if isinstance(answer.get("starts"), int) else 0
    activity = {"worker": answer.get("worker"), "task_running": answer.get("task_running"),
                "queue_length": answer.get("queue_length")}
    with _lock:
        first = since is None
        _state["since"], _state["known"], _state["heard"] = count, activity, True
    if not first and count > since:
        event = {"kind": "start", "model": str(answer.get("model") or "")[:120], "pending": pending()}
        logger.info("Mini Paint NEO: WanGP is about to start a run%s; making room before it does",
                    f" of {event['model']}" if event["model"] else "")
        _hand(event)
        try:
            control.call("started", {"start": count})
        except Exception:
            logger.debug("Mini Paint NEO: could not tell WanGP the card is clear", exc_info=True)
    now = pending()
    with _lock:
        was, _state["busy"] = _state["busy"], now["busy"]
    # The first reading after WanGP came up is where it stands, not a change:
    # a subscriber that wants it asks ``pending()``.
    if was is not None and now["busy"] is not None and now["busy"] != was:
        _hand({"kind": "busy" if now["busy"] else "idle", "model": "", "pending": now})
    return True


def _forget_heard() -> None:
    with _lock:
        _state["heard"], _state["since"], _state["known"], _state["busy"] = False, None, {}, None


def reset_for_tests() -> None:
    with _lock:
        _subscribers.clear()
        _state.update({"thread": None, "since": None, "known": {}, "busy": None, "heard": False, "instance": ""})
        _seams["sleep"] = time.sleep


__all__ = ["EVENT_KEYS", "PENDING_KEYS", "STARTS_VERSION", "pending", "reset_for_tests", "step", "subscribe",
           "watching"]
