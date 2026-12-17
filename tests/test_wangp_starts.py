"""A WanGP run announced before it takes the card (bridge 1.25.0), and Forge's half.

The bridge puts a wrapper in front of the one global of wgp's module every run
passes through - ``acquire_main_GPU_ressources`` - which counts the start, wakes
whoever is watching on the control surface, and waits a few seconds at most for
Forge to say the card is clear. Forge's half (``minipaint_neo.wangp.starts``)
keeps one watch open and hands each start, and each change between busy and
idle, to its subscribers - SD-Neo-ModelSwitchRefiner, which stops its language
model the moment a run is coming and gives it the whole card back the moment
WanGP has nothing left to do.

What these hold: the wrapper calls WanGP's own function with what it was given
and returns its answer, whatever Forge does; it waits for Forge only while a
watcher has been heard, and for no longer than ACK_SECONDS; a second install
wraps nothing twice; a watch wakes on a start and on a change of activity and
not otherwise; the event Forge's subscribers get has its keys and no others;
and the subscriber runs before the bridge is told the card is clear.
"""

from harness import Results, ROOT, setup_path

setup_path()

import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402

BRIDGE_DIR = ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge"


def _bridge_starts():
    if str(BRIDGE_DIR) not in sys.path:
        sys.path.insert(0, str(BRIDGE_DIR))
    import starts as bridge_starts  # noqa: E402

    return bridge_starts


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def wrapper_checks(r: Results) -> None:
    bs = _bridge_starts()
    calls = []

    def acquire(state, *rest, **named):
        calls.append((state, rest, named))
        return "granted"

    wgp = types.SimpleNamespace(acquire_main_GPU_ressources=acquire)
    starts = bs.Starts()
    r.check("the wrapper installs in front of wgp's global", starts.install(wgp)
            and wgp.acquire_main_GPU_ressources is not acquire)
    wrapped = wgp.acquire_main_GPU_ressources
    r.check("a second install wraps nothing twice", starts.install(wgp)
            and wgp.acquire_main_GPU_ressources is wrapped)
    state = {"gen": {"queue": [{"params": {"model_type": "ltx2_25"}}]}}
    answer = wgp.acquire_main_GPU_ressources(state, 3, flag=True)
    r.check("WanGP's own function is called with what it was given and its answer returned",
            answer == "granted" and calls == [(state, (3,), {"flag": True})])
    r.check("the run is counted, with the model its first task asks for",
            starts.starts == 1 and starts.model == "ltx2_25")
    r.check("a module without the function is not wrapped",
            bs.Starts().install(types.SimpleNamespace()) is False)

    def boom(*_a, **_k):
        raise RuntimeError("no")

    broken = bs.Starts()
    broken.announce = boom
    wgp2 = types.SimpleNamespace(acquire_main_GPU_ressources=acquire)
    broken.install(wgp2)
    r.check("an announcement that raises never reaches WanGP's run",
            wgp2.acquire_main_GPU_ressources({}) == "granted")


def waiting_checks(r: Results) -> None:
    bs = _bridge_starts()
    clock = Clock()
    starts = bs.Starts(clock=clock)
    began = time.monotonic()
    r.check("with nobody watching, a run does not wait", starts.announce() is False
            and time.monotonic() - began < 0.2)

    starts = bs.Starts()
    starts._watched = time.monotonic()
    done = {}

    def run():
        done["clear"] = starts.announce("m")

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.15)
    r.check("with a watcher, the run waits for Forge's word", thread.is_alive())
    starts.acknowledge(1)
    thread.join(2)
    r.check("Forge's word lets it go at once", not thread.is_alive() and done.get("clear") is True)

    clock = Clock()
    starts = bs.Starts(clock=clock)
    starts._watched = clock.now
    original_wait = starts._changed.wait

    def wait(timeout=None):
        clock.now += bs.ACK_SECONDS + 1
        return original_wait(0)

    starts._changed.wait = wait
    r.check("without Forge's word the run goes ahead at the deadline", starts.announce() is False)
    r.check("an acknowledgement past the count is held to it",
            starts.acknowledge(99) == starts.starts)


def watch_checks(r: Results) -> None:
    bs = _bridge_starts()
    starts = bs.Starts()
    activity = {"worker": False, "task_running": False, "queue_length": 0}
    began = time.monotonic()
    answer = starts.watch(0, dict(activity), lambda: dict(activity), 0.3)
    r.check("a quiet watch times out with the activity",
            time.monotonic() - began >= 0.25 and answer["starts"] == 0 and answer["queue_length"] == 0
            and answer["waiting"] is False)
    threading.Timer(0.1, lambda: starts.announce("m")).start()
    answer = starts.watch(0, dict(activity), lambda: dict(activity), 5)
    r.check("a start wakes a watch at once", answer["starts"] == 1 and answer["model"] == "m"
            and answer["waiting"] is True)
    moved = dict(activity, queue_length=2)
    answer = starts.watch(1, dict(activity), lambda: moved, 5)
    r.check("a change of activity wakes a watch", answer["queue_length"] == 2 and answer["starts"] == 1)
    r.check("a watch is never held past WATCH_LONGEST",
            bs.WATCH_LONGEST <= 30)


def forge_checks(r: Results) -> None:
    from minipaint_neo.wangp import control
    from minipaint_neo.wangp import starts

    starts.reset_for_tests()
    control.reset_for_tests()
    order = []
    answers = []

    def transport(operation, payload):
        if operation == "hello":
            return 200, {"ok": True, "capabilities": {"starts": True}}
        if operation == "watch":
            order.append(("watch", payload["since"]))
            return 200, answers.pop(0)
        if operation == "started":
            order.append(("started", payload["start"]))
            return 200, {"ok": True, "acked": payload["start"]}
        return 404, {}

    control.use_transport(transport)
    events = []
    starts._subscribers.append(lambda event: (events.append(event), order.append(("listener", event["kind"]))))
    try:
        answers.extend([
            {"ok": True, "starts": 4, "worker": False, "task_running": False, "queue_length": 0},
            {"ok": True, "starts": 5, "model": "ltx2_25", "worker": True, "task_running": False,
             "queue_length": 1},
            {"ok": True, "starts": 5, "worker": False, "task_running": False, "queue_length": 0},
        ])
        r.check("the first watch only reads where WanGP stands", starts.step() and not events
                and order[0] == ("watch", -1))
        r.check("pending says idle once heard", starts.pending()["busy"] is False
                and set(starts.pending()) == set(starts.PENDING_KEYS))
        starts.step()
        r.check("a start is handed on with its model, then busy",
                [e["kind"] for e in events] == ["start", "busy"] and events[0]["model"] == "ltx2_25"
                and all(set(e) == set(starts.EVENT_KEYS) for e in events))
        r.check("the listener runs before WanGP is told the card is clear",
                order.index(("listener", "start")) < order.index(("started", 5)))
        starts.step()
        r.check("WanGP with nothing to do is idle", events[-1]["kind"] == "idle"
                and starts.pending()["busy"] is False)

        def no_starts(operation, payload):
            return 200, {"ok": True, "capabilities": {}}

        control.reset_for_tests()
        control.use_transport(no_starts)
        r.check("an older bridge is not watched, and pending says nobody knows",
                starts.step() is False and starts.pending()["busy"] is None
                and starts.pending()["known"] is False)
    finally:
        starts.reset_for_tests()
        control.reset_for_tests()


def run() -> Results:
    r = Results("wangp starts")
    wrapper_checks(r)
    waiting_checks(r)
    watch_checks(r)
    forge_checks(r)
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
