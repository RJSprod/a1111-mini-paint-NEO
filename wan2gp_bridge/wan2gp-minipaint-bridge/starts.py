"""Saying a run is about to take the card, before it does (bridge 1.25.0).

SD-Neo-ModelSwitchRefiner runs a language model on the card WanGP renders on.
Until this file it could only learn that WanGP had started generating by
reading the card every two seconds, after WanGP had already begun to load its
model into whatever room was left; a generation that met a language model
holding the card ran with too little memory, and was slow for the whole run.
The user's word: "as soon as wan2gp needs vram that's not available, LLM
should jump into shared mode, so wan2gp only generates with vram".

Every way into a WanGP run ends in one place: its queue worker calls
``acquire_main_GPU_ressources`` once, before the first task of a run, and only
then loads anything (``_process_tasks`` in wgp.py). WanGP's own Generate, its
queue, a task loaded from a file, the bridge's submissions and WanGP's API all
come through it. So this module puts a wrapper in front of that one global of
wgp's module, and the wrapper does two things before calling WanGP's own:

*   it counts a start (``starts``) and wakes every ``watch`` waiting on the
    control surface, which is how Forge hears of it within milliseconds;
*   while a watcher has been heard lately (``WATCHER_SECONDS``), it waits for
    Forge to say the card is clear (``started``), for at most ``ACK_SECONDS``.
    That is the time it takes to stop a server, not to finish a reply: Forge
    stops the language model at once, reply or not, and says so.

The wait is a deadline and nothing else: a Forge that does not answer, a
watcher that went away, a wrapper that raised - each of them leaves WanGP's
run exactly as it would have been without this file, a moment later at most.
Nothing here starts, stops or reorders a task, and nothing here may raise into
WanGP.

``watch`` also wakes when what WanGP has to do changes - a worker came or
went, the queue grew or emptied - so Forge knows the moment WanGP has nothing
pending, which is when the language model may have the whole card again.
"""

from __future__ import annotations

import threading
import time
import typing

#: The global of wgp's module the wrapper stands in front of.
ACQUIRE = "acquire_main_GPU_ressources"
#: Marks a function as this wrapper, so a second install wraps nothing twice.
MARK = "_minipaint_starts_wrapper"
#: How long WanGP waits for Forge to say the card is clear. A server's stop is
#: about a second; the rest is room for a busy Forge.
ACK_SECONDS = 8.0
#: How recently Forge must have been heard watching for the wrapper to wait at
#: all. Forge's watch asks again within a second of every answer and times out
#: at ``WATCH_LONGEST``, so a live Forge is never quieter than that.
WATCHER_SECONDS = 40.0
#: The longest one ``watch`` is held open, and how often it looks at WanGP's
#: activity while it is.
WATCH_LONGEST = 25.0
LOOK_SECONDS = 0.25


class Starts:
    """The count of runs announced, what Forge has acknowledged, and who is watching."""

    def __init__(self, clock: typing.Callable[[], float] = time.monotonic,
                 note: typing.Optional[typing.Callable[[str], None]] = None) -> None:
        self._clock = clock
        self._note = note or (lambda _text: None)
        self._changed = threading.Condition(threading.Lock())
        self.starts = 0
        self.acked = 0
        self.model = ""
        self._watched = -1e18
        self.installed = False

    # -- WanGP's side -------------------------------------------------------

    def install(self, module: typing.Any) -> bool:
        """Wrap ``module``'s ``acquire_main_GPU_ressources``. True when it is wrapped."""
        if module is None:
            return False
        try:
            original = getattr(module, ACQUIRE, None)
            if not callable(original):
                return False
            if getattr(original, MARK, False):
                self.installed = True
                return True
            starts = self

            def acquire_main_GPU_ressources(*args: typing.Any, **kwargs: typing.Any) -> typing.Any:
                try:
                    starts.announce(_model_of(args, kwargs))
                except Exception:
                    pass
                return original(*args, **kwargs)

            setattr(acquire_main_GPU_ressources, MARK, True)
            setattr(acquire_main_GPU_ressources, "__wrapped__", original)
            setattr(module, ACQUIRE, acquire_main_GPU_ressources)
            self.installed = True
            self._note("starts: WanGP's runs are announced to Forge before they take the card")
            return True
        except Exception:
            return False

    def announce(self, model: str = "") -> bool:
        """A run is about to take the card. True when Forge said it was clear in time."""
        with self._changed:
            self.starts += 1
            number = self.starts
            self.model = str(model or "")[:120]
            self._changed.notify_all()
            if self._clock() - self._watched > WATCHER_SECONDS:
                return False
            deadline = self._clock() + ACK_SECONDS
            while self.acked < number:
                left = deadline - self._clock()
                if left <= 0:
                    self._note(f"starts: run {number} went ahead after {ACK_SECONDS:.0f}s "
                               f"without Forge's word that the card was clear")
                    return False
                self._changed.wait(min(left, LOOK_SECONDS))
        return True

    # -- Forge's side -------------------------------------------------------

    def acknowledge(self, number: int) -> int:
        """Forge has made room for run ``number`` (and every one before it)."""
        with self._changed:
            self.acked = max(self.acked, min(int(number), self.starts))
            self._changed.notify_all()
            return self.acked

    def watch(self, since: int, known: typing.Mapping[str, typing.Any],
              activity: typing.Callable[[], dict], timeout: float) -> dict:
        """Wait until a run is announced after ``since``, WanGP's activity differs from
        ``known``, or ``timeout`` passes. Answers the count and the activity."""
        timeout = max(0.0, min(float(timeout), WATCH_LONGEST))
        deadline = self._clock() + timeout
        with self._changed:
            self._watched = self._clock()
        while True:
            now_activity = _safe(activity)
            with self._changed:
                self._watched = self._clock()
                fresh = self.starts > since
                moved = any(now_activity.get(key) != known.get(key) for key in ACTIVITY_KEYS)
                left = deadline - self._clock()
                if fresh or moved or left <= 0:
                    return {"starts": self.starts, "acked": self.acked,
                            "waiting": self.starts > self.acked and self.starts > since,
                            "model": self.model, **{key: now_activity.get(key) for key in ACTIVITY_KEYS}}
                self._changed.wait(min(left, LOOK_SECONDS))


#: What ``watch`` compares to say WanGP's activity moved.
ACTIVITY_KEYS = ("worker", "task_running", "queue_length")


def _safe(activity: typing.Callable[[], dict]) -> dict:
    try:
        found = activity()
        return found if isinstance(found, dict) else {}
    except Exception:
        return {}


def _model_of(args: tuple, kwargs: dict) -> str:
    """The model the run's first task asks for, read off WanGP's state, or ""."""
    state = args[0] if args else kwargs.get("state")
    try:
        gen = state.get("gen") if isinstance(state, dict) else None
        queue = gen.get("queue") if isinstance(gen, dict) else None
        task = queue[0] if isinstance(queue, list) and queue else None
        params = task.get("params") if isinstance(task, dict) else None
        found = params.get("model_type") if isinstance(params, dict) else None
        return str(found or "")
    except Exception:
        return ""


__all__ = ["ACK_SECONDS", "ACQUIRE", "ACTIVITY_KEYS", "MARK", "Starts", "WATCHER_SECONDS", "WATCH_LONGEST"]
