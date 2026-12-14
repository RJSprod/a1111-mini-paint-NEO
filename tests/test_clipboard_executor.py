"""Press Add to Queue and walk away: the server executor, with no browser.

Every check here runs with no page, no Gradio session and no browser timer.
That is not a convenience of the test harness - it is the property under
test. The old queue could only be advanced by the page that pressed it, so
closing a tab stopped it and a phone that locked itself stopped it too; this
suite asserts that the same press now reaches a generated file with nothing
on the browser side participating at all.

The WanGP child is stood in for by a fake control plane - the same shapes
``wangp/control.py`` normalises, driven by the test - so a cold start, a
busy card, a crash mid-generation and a restart can each be made to happen
at the exact moment that matters rather than waited for.

What is asserted, in the order it matters:

*   a press with WanGP stopped is *admitted*, not refused. The old rule
    refused it, correctly, because there was nothing for a page to drive;
    keeping that rule would make the cold case - the one the feature exists
    for - the one case that does not work.
*   the pictures a job owns survive a restart, a thirty-minute wait and a
    four-hour one, because a pin is read by the sweeper rather than a timer.
*   a job waits for the card rather than starting on top of somebody else's
    generation, and says why while it waits.
*   a stage that takes minutes does not clobber a cancel that landed during
    it, because a write checks the revision it was prepared against.
*   nothing is ever resubmitted across an ambiguity: a restart reconciles by
    execution id, and where that cannot answer the job says so and stops.
*   no prompt, no path and no enhanced text reaches a log, an event or a
    job's public record.
"""

from harness import Results, setup_path

setup_path()

import io  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402

from PIL import Image  # noqa: E402

from minipaint_neo import events, interop  # noqa: E402
from minipaint_neo.clipboard import config, enhance, executor, job_inputs, outbox, targets  # noqa: E402
from minipaint_neo.clipboard import store as clipboard_store  # noqa: E402
from minipaint_neo.wangp import config as wangp_config  # noqa: E402
from minipaint_neo.wangp import control, errors, handoff, process_log  # noqa: E402
from minipaint_neo.wangp import protocol as wire  # noqa: E402
from minipaint_neo.wangp.errors import IntegrationError  # noqa: E402

PAGE = "a" * 16
PROMPT = "a lighthouse in a storm"


class _Clock:
    def __init__(self):
        self.now = 1_700_000_000.0

    def __call__(self):
        return self.now

    def tick(self, seconds):
        self.now += seconds
        return self.now


SAVED_SETUP = object()  # what the WanGP tab's setup saved, as config.load answers it


class FakeRuntime:
    """The managed WanGP child, as far as the executor can see it."""

    STOPPED = "STOPPED"
    STARTING = "STARTING"
    READY = "READY"
    STOPPING = "STOPPING"
    CRASHED = "CRASHED"
    INCOMPATIBLE = "INCOMPATIBLE"
    REINIT_REQUIRED = "REINIT_REQUIRED"

    def __init__(self):
        self.state = self.STOPPED
        self.instance_id = ""
        self.error_code = ""
        self.starts = 0
        self.started_with = []

    def current(self):
        return self

    def start(self, config):
        # The real runtime's start takes the setup it launches, positionally
        # and required; a stand-in that took anything let the executor call it
        # with none for months, and every job that found WanGP stopped failed
        # on the user's machine with "start() missing 1 required positional
        # argument: 'config'".
        self.starts += 1
        self.started_with.append(config)
        self.state = self.READY
        self.instance_id = "child-one"
        return self

    def bridge_secret(self):
        return "s3cr3t"


class FakeChild:
    """The control plane, answering the way the real child's ledger does."""

    def __init__(self, clock):
        self.clock = clock
        self.records = {}
        self.submissions = []
        self.composes = []
        self.cancels = []
        self.forgotten = []
        self.busy = False
        self.available = True
        self.can_compose = True
        #: Whether this build could EVER run an unattended job. False is a
        #: permanent fact about the install, not a stage of its startup.
        self.can_execute_ever = True
        self.instance = "child-one"
        self.form = {"steps": 30, "image_prompt_type": "", "video_prompt_type": "", "image_start": None, "image_end": None, "image_refs": []}
        self.source = wire.BASE_RECORDED
        self.refuse = ""
        #: Bridge 1.16.0's check at the press: whether this child answers it,
        #: what WanGP would say about a job ("" takes it), and every ask -
        #: with how many jobs were stored when it came, which is how a check
        #: made before the job exists is told from one made after.
        self.can_validate = True
        self.invalid = ""
        self.validations = []
        self.unanswered_validations = 0
        #: Bridge 1.19.0: whether this child credits each task with its own
        #: files, so Forge may hand it every job at once. False is a bridge
        #: from before, which every older check here is written against.
        self.many = False

    def __call__(self, operation, payload):
        if operation == wire.CONTROL_HELLO:
            if not self.available:
                return 409, {"ok": False, "code": wire.SERVICE_UNAVAILABLE, "message": "no service"}
            return 200, {"ok": True, "control_version": wire.CONTROL_VERSION, "protocol": wire.PROTOCOL,
                         "can_execute": self.can_execute_ever, "can_compose": self.can_compose,
                         "service": self.can_execute_ever, "service_possible": self.can_execute_ever,
                         "code": "" if self.can_execute_ever else wire.SERVICE_UNAVAILABLE,
                         "generation_running": self.busy, "queue_depth": 2 if self.busy else 0,
                         "instance": self.instance,
                         "capabilities": {"validate": self.can_validate, "queue_many": self.many}}
        if operation == wire.CONTROL_VALIDATE:
            if not self.can_validate:
                self.unanswered_validations += 1
                return 404, {"ok": False, "code": "REQUEST_INVALID", "message": "no such operation"}
            self.validations.append(dict(payload, jobs_stored=len(outbox.jobs())))
            return 200, {"ok": True, "checked": True, "valid": not self.invalid, "error": self.invalid}
        if operation == wire.CONTROL_COMPOSE:
            self.composes.append(dict(payload))
            if not self.can_compose:
                return 409, {"ok": False, "code": wire.COMPOSE_UNAVAILABLE, "message": "no settings"}
            # As the bridge answers: a compose asked not to inherit reads no
            # recorded form, and its base is the model's saved settings, or
            # its defaults - factory_defaults.
            source = self.source if payload.get("inherit", True) is not False else wire.BASE_FACTORY
            return 200, {"ok": True, "settings": dict(self.form), "source": source,
                         "model_type": payload.get("model_type") or "t2v", "wan2gp_version": "8.4",
                         "residency_key": "t2v||", "model": {"type": payload.get("model_type") or "t2v", "label": "T2V"}}
        if operation == wire.CONTROL_SUBMIT:
            if self.refuse:
                return 409, {"ok": False, "code": self.refuse, "message": "refused"}
            self.submissions.append(dict(payload))
            record = self.records.get(payload["execution_id"])
            if record is None:
                record = {"execution_id": payload["execution_id"], "state": wire.EXEC_ACCEPTED,
                          "submitted_at": self.clock(), "instance": self.instance, "stage": "handed to WanGP's queue"}
                self.records[payload["execution_id"]] = record
            return 200, {"ok": True, "record": record}
        if operation == wire.CONTROL_STATUS:
            return 200, {"ok": True, "instance": self.instance,
                         "records": {key: self.records[key] for key in payload["execution_ids"] if key in self.records}}
        if operation == wire.CONTROL_CANCEL:
            self.cancels.append(payload["execution_id"])
            record = self.records.setdefault(payload["execution_id"], {"execution_id": payload["execution_id"]})
            record.update({"state": wire.EXEC_CANCELLED, "finished_at": self.clock(), "instance": self.instance})
            return 200, {"ok": True, "record": record}
        if operation == wire.CONTROL_FORGET:
            self.forgotten.extend(payload["execution_ids"])
            for key in payload["execution_ids"]:
                self.records.pop(key, None)
            return 200, {"ok": True, "forgotten": len(payload["execution_ids"])}
        return 404, {"ok": False, "code": "REQUEST_INVALID"}

    # -- what a test makes happen
    def finish(self, execution_id, files=("/wangp/outputs/one.mp4",)):
        self.records[execution_id] = {"execution_id": execution_id, "state": wire.EXEC_DONE,
                                      "generated_files": list(files), "finished_at": self.clock(), "instance": self.instance}

    def generating(self, execution_id):
        self.records[execution_id] = {"execution_id": execution_id, "state": wire.EXEC_RUNNING,
                                      "stage": "generating", "instance": self.instance}

    def fail(self, execution_id, code=wire.EXECUTION_REFUSED):
        self.records[execution_id] = {"execution_id": execution_id, "state": wire.EXEC_FAILED, "code": code,
                                      "message": "WanGP declined the task", "instance": self.instance}


def _png(colour=(20, 40, 80, 255), size=(6, 4)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", size, colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _setup(clock):
    """A scratch Forge: its own data root, its own handoff root, no threads."""
    scratch = tempfile.mkdtemp(prefix="minipaint-executor-")
    config.use_config_dir(scratch)
    wangp_config.use_runtime_dir(scratch) if hasattr(wangp_config, "use_runtime_dir") else None
    clipboard_store.reset_for_tests()
    outbox.reset_for_tests()
    outbox.use_clock(clock)
    outbox.use_executor(outbox.EXECUTOR_SERVER)
    outbox.use_running(lambda: False)
    # What happens AFTER admission is this suite's subject, cold start
    # included, and ``outbox.reset_for_tests`` leaves the press gate as it
    # was before the Clipboard's targets existed. Since 2026-10-03 the
    # Clipboard's own presses are refused while WanGP is stopped
    # (``targets``; test_clipboard_targets has the whole of it): a job admitted
    # here cold is a public-API caller's, or one pressed while WanGP was up.
    # ``admission_checks`` states the gate itself.
    job_inputs.use_clock(clock)
    executor.reset_for_tests()
    executor.use_clock(clock)
    executor.use_sleep(lambda _seconds: None)
    executor.use_thread(False)
    events.reset_for_tests()
    return scratch


def _request(prompt=PROMPT, **images):
    request = {"request_id": "0" * 32, "prompt": prompt}
    if images:
        request["images"] = images
    return request


def _asset(colour=(10, 20, 30, 255)):
    """One picture in the Clipboard library, so a press has something to own."""
    library = clipboard_store.store()
    if library.root() is None:
        library.set_root(str(pathlib.Path(config.config_dir()) / "library"), create=True)
    return library.import_bytes(_png(colour), "one.png", "upload").asset_id


def _run(child, runtime, steps=40):
    """Drive the executor to a standstill, the way its own thread would."""
    control.use_transport(child)
    original = control._endpoint
    try:
        for _ in range(steps):
            if not executor.step():
                return True
        return False
    finally:
        control.use_transport(None)
        control._endpoint = original


def _install(monkey, runtime):
    """Point the executor's runtime lookups at the fake child process."""
    from minipaint_neo.wangp import runtime as real

    monkey.append((real, "current", real.current))
    real.current = lambda: runtime
    monkey.append((real, "start", real.start))
    real.start = lambda config, **keywords: runtime.start(config)
    monkey.append((wangp_config, "load", wangp_config.load))
    wangp_config.load = lambda: SAVED_SETUP


def _restore(monkey):
    for module, name, value in monkey:
        setattr(module, name, value)


# --------------------------------------------------------------- the tests --


def admission_checks(r: Results, clock) -> None:
    """A job past the gate with WanGP stopped is admitted. The whole cold case."""
    _setup(clock)
    job = outbox.submit(_request(), PAGE)
    r.check("a job the gate let through while WanGP is stopped is admitted, not refused",
            job["state"] == outbox.ADMITTED and job["executor"] == outbox.EXECUTOR_SERVER, job["state"])
    r.check("and it has an execution id before anything external exists",
            len(job["execution_id"]) == 32, job["execution_id"])
    r.check("the acknowledgement is durable at once: the document holds it",
            len(outbox.jobs()) == 1 and outbox.jobs()[0]["job_id"] == job["job_id"])
    r.check("no page claims it, whichever page asks",
            outbox.claim(PAGE).get("empty") is True, str(outbox.claim(PAGE)))
    r.check("and a press is still refused for the browser path, which has nothing to drive",
            _refused(lambda: outbox.submit(_request(), PAGE, executor=outbox.EXECUTOR_BROWSER,
                                           origin=outbox.ORIGIN_API)) == errors.WANGP_NOT_RUNNING)
    # The Clipboard's own gate, as it stands: its presses and the gallery's
    # are refused while WanGP is stopped, and a public-API caller is not
    # gated - it is admitted cold, and the server starts WanGP for it.
    targets.use_readiness(None)
    r.check("a Clipboard press while WanGP is stopped is refused: its section is blocked",
            _refused(lambda: outbox.submit(_request(), PAGE)) == errors.WANGP_NOT_RUNNING)
    r.check("and so is the gallery popup's",
            _refused(lambda: outbox.submit(_request(), PAGE, origin=outbox.ORIGIN_GALLERY)) == errors.WANGP_NOT_RUNNING)
    cold = outbox.submit(_request("from another extension"), PAGE, origin=outbox.ORIGIN_API)
    r.check("while a public-API request is admitted cold, as it always was",
            cold["state"] == outbox.ADMITTED and cold["executor"] == outbox.EXECUTOR_SERVER, cold["state"])
    targets.use_readiness(targets.always_ready)


def _refused(call) -> str:
    try:
        call()
    except IntegrationError as error:
        return error.code
    return ""


def walkaway_checks(r: Results, clock) -> None:
    """The product test: press, close the browser, find a generated file."""
    _setup(clock)
    asset = _asset()
    job = outbox.submit(_request(start={"kind": "clipboard_asset", "id": asset}), PAGE)
    execution_id = job["execution_id"]
    r.check("the press owns its picture from admission",
            len(outbox.get(job["job_id"])["inputs"]) == 1, str(outbox.get(job["job_id"])["inputs"]))

    runtime = FakeRuntime()
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        executor.step()  # admitted -> ensuring wangp
        r.check("the executor takes the job on with no browser involved",
                outbox.get(job["job_id"])["state"] == outbox.ENSURING_WANGP)
        executor.step()  # start the cold child
        r.check("a cold WanGP is started by the server", runtime.starts == 1 and runtime.state == FakeRuntime.READY)
        r.check("with the setup the WanGP tab saved, as its own Start hands it",
                runtime.started_with == [SAVED_SETUP], str(runtime.started_with))
        executor.step()  # ready -> composing
        r.check("and only then are the settings read", outbox.get(job["job_id"])["state"] == outbox.COMPOSING)
        executor.step()  # compose
        stored = outbox.get(job["job_id"])
        r.check("the snapshot is frozen with where it came from",
                stored["snapshot"]["source"] == wire.BASE_RECORDED and stored["snapshot"]["settings_count"] > 0, str(stored["snapshot"]))
        r.check("and the settings themselves never cross to a screen", "settings" not in stored["snapshot"])
        executor.step()  # card free -> submitting
        executor.step()  # submit
        r.check("the task reaches WanGP once", len(child.submissions) == 1, str(len(child.submissions)))
        r.check("carrying the job's own picture as an id, never a path",
                child.submissions[0]["media"]["start"] == stored["inputs"]["start"], str(child.submissions[0]["media"]))
        r.check("and the prompt that was typed", child.submissions[0]["prompt"] == PROMPT)
        r.check("the job says it is with WanGP now",
                outbox.get(job["job_id"])["state"] in (outbox.SUBMITTING_WANGP, outbox.GENERATION_WAITING))

        child.generating(execution_id)
        executor.step()
        r.check("generation is followed from the server", outbox.get(job["job_id"])["state"] == outbox.GENERATION_RUNNING)

        child.finish(execution_id, ["/wangp/outputs/storm.mp4"])
        executor.step()
        done = outbox.get(job["job_id"])
        r.check("it completes", done["state"] == outbox.COMPLETED, done["state"])
        r.check("with the generated file persisted on the job", done["generated_count"] == 1, str(done))
        r.check("and the child's record let go once ours is durable", child.forgotten == [execution_id], str(child.forgotten))
        r.check("no browser was ever scheduled: nothing claimed, nothing leased",
                done["attempts"] == 0 and not done["sent"] and not done["leased_until"], str(done))
    finally:
        control.use_transport(None)
        _restore(monkey)


def progress_checks(r: Results, clock) -> None:
    """How far WanGP has got (bridge 1.22.0) reaches the job by the follow alone:
    the executor's look at the child carries the record's ``progress`` onto the
    job while it generates, replaces it at every look, and lets it go when the
    job is over. With no browser, as everything here."""
    _setup(clock)
    job = outbox.submit(_request(), PAGE)
    execution_id = job["execution_id"]
    runtime = FakeRuntime()
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        for _ in range(6):  # admitted -> ensuring -> started -> composing -> card -> submitted
            executor.step()
        r.check("the job reached WanGP with no progress of its own", outbox.get(job["job_id"])["progress"] is None
                and len(child.submissions) == 1, str(outbox.get(job["job_id"])["state"]))
        child.generating(execution_id)
        child.records[execution_id]["progress"] = {"step": 3, "steps": 12, "text": "Denoising", "elapsed": 6.0}
        executor.step()
        followed = outbox.get(job["job_id"])
        r.check("a look at a generating task carries its progress onto the job",
                followed["state"] == outbox.GENERATION_RUNNING
                and followed["progress"] == {"step": 3, "steps": 12, "fraction": 0.25, "text": "Denoising", "elapsed": 6.0},
                str(followed["progress"]))
        child.records[execution_id]["progress"] = {"step": 9, "steps": 12, "text": "Denoising", "elapsed": 18.0}
        executor.step()
        r.check("and the next look replaces it", outbox.get(job["job_id"])["progress"]["step"] == 9,
                str(outbox.get(job["job_id"])["progress"]))
        child.generating(execution_id)
        executor.step()
        r.check("a child that says none - a bridge before 1.22.0 - leaves none, never the last word",
                outbox.get(job["job_id"])["state"] == outbox.GENERATION_RUNNING
                and outbox.get(job["job_id"])["progress"] is None)
        child.records[execution_id]["progress"] = {"step": 11, "steps": 12}
        executor.step()
        child.finish(execution_id)
        executor.step()
        done = outbox.get(job["job_id"])
        r.check("a finished job has none", done["state"] == outbox.COMPLETED and done["progress"] is None, str(done["progress"]))
    finally:
        control.use_transport(None)
        _restore(monkey)


def card_checks(r: Results, clock) -> None:
    """The wait that is the feature: never on top of the user's own run."""
    _setup(clock)
    job = outbox.submit(_request(), PAGE)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    child.busy = True
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        for _ in range(4):
            executor.step()
        waiting = outbox.get(job["job_id"])
        r.check("a job arriving while WanGP is generating waits", waiting["state"] == outbox.WAITING_FOR_CARD, waiting["state"])
        r.check("and says why, rather than stalling silently",
                "busy" in waiting["stage"].lower(), waiting["stage"])
        r.check("nothing was submitted on top of the user's run", not child.submissions, str(child.submissions))
        for _ in range(3):
            executor.step()
        r.check("it keeps waiting for as long as the user's work takes",
                outbox.get(job["job_id"])["state"] == outbox.WAITING_FOR_CARD and not child.submissions)

        child.busy = False
        executor.step()
        executor.step()
        r.check("and starts once the card is free", len(child.submissions) == 1, str(child.submissions))
    finally:
        control.use_transport(None)
        _restore(monkey)


def stuck_card_checks(r: Results, clock) -> None:
    """A WanGP that never stops reporting itself busy does not stop the queue.

    THIS HAPPENED, AND IT STOPPED EVERYTHING.

    ``generation_running`` is the service's live worker handle - the best
    signal available, and still not a promise. After a generation was
    cancelled mid-run it stayed true, and every job pressed afterwards sat in
    ``waiting_for_card`` for ever: composed, ready, one step from submission,
    and never taken.

    The gate is a courtesy. Submitting while WanGP is generating appends to
    its queue and pre-empts nothing - it is what pressing Add to Queue in the
    WanGP tab does during a run - so a wait on it may be polite and must not
    be load-bearing.
    """
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    child.busy = True  # and never stops being busy
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        job = outbox.submit(_request(), PAGE)
        for _ in range(6):
            executor.step()
        r.check("while the wait is young the job waits, and says why",
                outbox.get(job["job_id"])["state"] == outbox.WAITING_FOR_CARD
                and "busy" in outbox.get(job["job_id"])["stage"].lower(), outbox.get(job["job_id"])["stage"])
        r.check("and nothing has been submitted on top of what the user can see", not child.submissions)

        # Past the bound, with the card still claiming to be busy, the job
        # goes into WanGP's queue anyway rather than waiting for ever.
        clock.tick(executor.CARD_WAIT_MAX_SECONDS + 1.0)
        for _ in range(4):
            executor.step()
        settled = outbox.get(job["job_id"])
        r.check("past the bound it queues behind WanGP instead of stopping for good",
                len(child.submissions) == 1 and settled["state"] in outbox.SERVER_SUBMITTED,
                f"{settled['state']} {len(child.submissions)}")
        r.check("and the card never stopped reporting itself busy, which is the whole point",
                child.busy is True)
    finally:
        control.use_transport(None)
        _restore(monkey)


def _press(clock, prompt, **keywords):
    """One press, a second after the last: the outbox keeps press order by the
    time each job was stored, so presses at one frozen instant have none."""
    clock.tick(1.0)
    return outbox.submit(_request(prompt), PAGE, **keywords)


def _ready_child(clock, many):
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    child.many = many
    return runtime, child


def many_checks(r: Results, clock) -> None:
    """Into WanGP's queue at once (bridge 1.19.0): the user's word, 2026-11-20.

    "i actually want the generation request to be queued in wan2gp. like,
    how in wan2gp if i request a video while it is generating it goes into
    its queue. The clipboard queue was not intended to replace that." Their
    log showed thirty Auto presses in three minutes, each handed to WanGP
    only once the one before it had finished - the last an hour after it was
    pressed, with WanGP's own queue never holding more than one of them.
    """
    _setup(clock)
    jobs = [_press(clock, f"take {number}") for number in range(3)]
    runtime, child = _ready_child(clock, many=True)
    child.busy = True  # WanGP is generating something of the user's own
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        for _ in range(24):
            executor.step()
        ids = [job["execution_id"] for job in jobs]
        r.check("every job pressed while WanGP generates is handed to WanGP's queue at once, "
                "none waiting for the one ahead of it to finish",
                len(child.submissions) == 3, str(len(child.submissions)))
        r.check("in the order they were pressed",
                [one["execution_id"] for one in child.submissions] == ids,
                str([one["execution_id"][:8] for one in child.submissions]))
        r.check("and none waited out WanGP's own run: each is in WanGP's queue",
                all(outbox.get(job["job_id"])["state"] in outbox.IN_WANGP for job in jobs),
                str([outbox.get(job["job_id"])["state"] for job in jobs]))

        child.finish(ids[0], ["/wangp/outputs/one.mp4"])
        child.generating(ids[1])
        executor.step()
        r.check("one look follows every job WanGP has: the first done while the second generates "
                "and the third waits",
                [outbox.get(job["job_id"])["state"] for job in jobs]
                == [outbox.COMPLETED, outbox.GENERATION_RUNNING, outbox.GENERATION_WAITING],
                str([outbox.get(job["job_id"])["state"] for job in jobs]))
        child.finish(ids[1], ["/wangp/outputs/two.mp4"])
        child.finish(ids[2], ["/wangp/outputs/three.mp4"])
        for _ in range(4):
            executor.step()
        r.check("each completes with its own file, and the child lets every record go",
                all(outbox.get(job["job_id"])["state"] == outbox.COMPLETED
                    and outbox.get(job["job_id"])["generated_count"] == 1 for job in jobs)
                and sorted(child.forgotten) == sorted(ids), str(child.forgotten))
        r.check("and nothing was ever submitted twice", len(child.submissions) == 3, str(len(child.submissions)))
    finally:
        control.use_transport(None)
        _restore(monkey)


def many_order_checks(r: Results, clock) -> None:
    """Handed over in press order: a job whose prompt is still being written
    holds the ones pressed after it, as it would hold its place in any queue."""
    _setup(clock)
    written = {"state": enhance.LLM_QUEUED, "prompt": "", "stage": "waiting for the GPU"}

    class FakeApi:
        API_VERSION = 1

        class Rejected(Exception):
            pass

        def capabilities(self):
            return {"api_version": 1, "enabled": True, "configured": True, "vision": True, "model": "/m/q.gguf", "reason": ""}

        def submit_minimax(self, prompt, **keywords):
            return "c" * 16

        def status(self, llm_id):
            return dict(written, position=0, elapsed=3.0, image_used="", image_ignored=[], system_override=False, cancelling=False)

        def subscribe(self, llm_id):
            return iter([{"event": "status", "stage": written["stage"]}])

    enhance.use_api(FakeApi())
    try:
        first = _press(clock, "first, plain")
        enhance.set_enabled(True)
        middle = _press(clock, "second, enhanced", model={"type": "minimax_h3_fl2va", "architecture": "minimax_h3_fl2va"})
        enhance.set_enabled(False)
        last = _press(clock, "third, plain")
        runtime, child = _ready_child(clock, many=True)
        monkey = []
        _install(monkey, runtime)
        try:
            control.use_transport(child)
            for _ in range(16):
                executor.step()
            r.check("the first is in WanGP's queue, the second still has its prompt written, and the third "
                    "waits behind it rather than overtaking it",
                    [one["execution_id"] for one in child.submissions] == [first["execution_id"]]
                    and outbox.get(middle["job_id"])["state"] == outbox.ENHANCING
                    and outbox.get(last["job_id"])["state"] == outbox.ADMITTED,
                    str([outbox.get(job["job_id"])["state"] for job in (first, middle, last)]))
            written.update({"state": enhance.LLM_DONE, "prompt": "a rewritten prompt"})
            for _ in range(16):
                executor.step()
            r.check("once the prompt is written both go, still in the order they were pressed",
                    [one["execution_id"] for one in child.submissions]
                    == [first["execution_id"], middle["execution_id"], last["execution_id"]],
                    str([one["execution_id"][:8] for one in child.submissions]))
        finally:
            control.use_transport(None)
            _restore(monkey)
    finally:
        enhance.use_api(None)
        enhance.set_enabled(False)


def queue_view_checks(r: Results, clock) -> None:
    """The Clipboard's queue lists what has not reached WanGP's queue, and only that.

    "The clipboard queue was not intended to replace that, only give me a
    visual if we somehow failed to add to wan2gp queue" (2026-11-20). So a
    job WanGP's queue has held leaves the list whatever becomes of it there,
    a job refused on its way stays with Retry and Dismiss, and a job held
    behind another only because the bridge is older says so.
    """
    from minipaint_neo.clipboard import ui as clipboard_ui

    def listed():
        return {card["job_id"]: card for card in clipboard_ui.outbox_view(outbox.jobs(), PAGE)}

    _setup(clock)
    jobs = [_press(clock, f"take {number}") for number in range(3)]
    r.check("a job admitted here is waiting, not 'Queued': it is in no queue yet",
            listed()[jobs[0]["job_id"]]["state_label"] == "Waiting"
            and "WanGP's queue" in listed()[jobs[0]["job_id"]]["outcome"], str(listed()[jobs[0]["job_id"]]))
    runtime, child = _ready_child(clock, many=True)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        for _ in range(24):
            executor.step()
        ids = [job["execution_id"] for job in jobs]
        r.check("handed over but not yet seen in WanGP's queue, each is still listed",
                all(job["job_id"] in listed() for job in jobs) and len(child.submissions) == 3,
                str(sorted(listed())))
        for execution_id in ids[:2]:
            child.records[execution_id] = {"execution_id": execution_id, "state": wire.EXEC_QUEUED,
                                           "position": 1, "instance": child.instance}
        child.fail(ids[2], wire.EXECUTION_REFUSED)
        executor.step()
        now = listed()
        r.check("the moment WanGP's queue holds a job, the Clipboard's lets it go",
                jobs[0]["job_id"] not in now and jobs[1]["job_id"] not in now, str(sorted(now)))
        refused = now.get(jobs[2]["job_id"]) or {}
        r.check("while one that never got there stays, with Retry and Dismiss",
                [action["verb"] for action in refused.get("actions") or []] == ["retry", "dismiss"],
                str(refused.get("actions")))
        child.generating(ids[0])
        child.fail(ids[1], wire.EXECUTION_REFUSED)
        executor.step()
        r.check("and one WanGP's queue held does not come back when it fails there: WanGP shows that",
                outbox.get(jobs[1]["job_id"])["state"] == outbox.FAILED and jobs[1]["job_id"] not in listed(),
                outbox.get(jobs[1]["job_id"])["state"])
    finally:
        control.use_transport(None)
        _restore(monkey)

    _setup(clock)
    older = [_press(clock, f"one at a time {number}") for number in range(2)]
    runtime, child = _ready_child(clock, many=False)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        for _ in range(16):
            executor.step()
        card = listed().get(older[1]["job_id"]) or {}
        r.check("a job held behind another only because the bridge is older says so, and what fixes it",
                card.get("outcome") == clipboard_ui.OLDER_BRIDGE_WAIT and "1.19.0" in card.get("outcome", ""),
                str(card.get("outcome")))
    finally:
        control.use_transport(None)
        _restore(monkey)


def one_at_a_time_checks(r: Results, clock) -> None:
    """Behind a bridge older than 1.19.0, still one job at a time, start to finish.

    That bridge credits a finished task with every file WanGP made since the
    task was sent - right only while one of ours is in WanGP's queue - so the
    queue keeps to what it always did until the bridge is reinstalled.
    """
    _setup(clock)
    process_log.begin("b" * 32, "executor one at a time check")

    def written():
        log = pathlib.Path(str(process_log.path()))
        return (log.read_text(encoding="utf-8") if log.exists() else "").splitlines()

    already = len(written())

    def journal(words):
        """This check's lines alone: the journal is one file for the suite."""
        return [line for line in written()[already:] if words in line]

    jobs = [_press(clock, f"take {number}") for number in range(2)]
    runtime, child = _ready_child(clock, many=False)
    monkey = []
    _install(monkey, runtime)

    try:
        control.use_transport(child)
        for _ in range(16):
            executor.step()
        r.check("behind an older bridge only the first job is handed over",
                [one["execution_id"] for one in child.submissions] == [jobs[0]["execution_id"]]
                and outbox.get(jobs[1]["job_id"])["state"] == outbox.ADMITTED,
                str([outbox.get(job["job_id"])["state"] for job in jobs]))
        child.finish(jobs[0]["execution_id"])
        for _ in range(16):
            executor.step()
        r.check("and the second once the first has finished",
                [one["execution_id"] for one in child.submissions] == [job["execution_id"] for job in jobs],
                str(len(child.submissions)))
        child.finish(jobs[1]["execution_id"])
        for _ in range(4):
            executor.step()

        # The bridge reinstalled, and WanGP started again with it: asked again
        # of the new process, not answered from what the last one said.
        runtime.instance_id = child.instance = "child-two"
        child.many = True
        later = [_press(clock, f"after the reinstall {number}") for number in range(2)]
        for _ in range(16):
            executor.step()
        r.check("a WanGP started again with a bridge that can take many is asked again, and gets both at once",
                [one["execution_id"] for one in child.submissions[2:]] == [job["execution_id"] for job in later]
                and all(outbox.get(job["job_id"])["state"] in outbox.IN_WANGP for job in later),
                str([outbox.get(job["job_id"])["state"] for job in later]))
        r.check("the journal says which, once for each WanGP process: the older bridge and what fixes it, then the new",
                len(journal("older than 1.19.0: jobs go into its queue one at a time")) == 1
                and len(journal("reinstall it from Settings -> WanGP")) == 1
                and len(journal("takes every job at once")) == 1,
                str(journal("bridge")))
    finally:
        control.use_transport(None)
        _restore(monkey)


def input_lifetime_checks(r: Results, clock) -> None:
    """A waiting job's picture outlives every sweep there is."""
    _setup(clock)
    asset = _asset()
    job = outbox.submit(_request(start={"kind": "clipboard_asset", "id": asset}), PAGE)
    held = outbox.get(job["job_id"])["inputs"]["start"]
    r.check("the input is a durable object of the job's own, not the asset",
            held != asset and handoff.resolve(held).exists())

    # The sweeps that run at boot, with a job that has been waiting far
    # longer than either of their ages. This is the restart case, which is
    # the one that could actually happen: nothing deletes an input while
    # Forge keeps running.
    clock.tick(8 * 3600)
    removed = handoff.sweep(max_age_seconds=6 * 3600, now=clock())
    r.check("the boot handoff sweep does not take a waiting job's picture",
            handoff.resolve(held).exists(), f"{removed} removed")
    removed = interop.sweep_staging(max_age_seconds=30 * 60, now=clock())
    r.check("nor does the staging sweep", handoff.resolve(held).exists())

    # And the wait that is now legitimate and can far exceed both: the user
    # is generating in the WanGP tab.
    clock.tick(12 * 3600)
    outbox.transition(job["job_id"], outbox.WAITING_FOR_CARD)
    handoff.sweep(max_age_seconds=6 * 3600, now=clock())
    r.check("a job held for the card past every sweep age keeps its picture",
            handoff.resolve(held).exists())
    r.check("and the pin says so while it is not terminal",
            held in job_inputs.pinned_ids(), str(job_inputs.counts()))

    outbox.transition(job["job_id"], outbox.COMPLETED)
    r.check("a terminal job starts its retention clock rather than deleting at once",
            handoff.resolve(held).exists() and held not in job_inputs.pinned_ids())
    r.check("so a retry or a diagnosis still has what it ran with",
            held in job_inputs.pinned_ids(include_released=True))
    clock.tick(job_inputs.RETENTION_SECONDS + 60)
    dropped = job_inputs.sweep(now=clock())
    r.check("and it is released when the grace runs out", dropped == 1 and held not in job_inputs.pinned_ids(include_released=True))

    job_inputs.use_clock(clock)


def write_discipline_checks(r: Results, clock) -> None:
    """A long stage cannot undo what landed during it."""
    _setup(clock)
    job = outbox.submit(_request(), PAGE)
    stale = outbox.get(job["job_id"])["revision"]

    # Somebody presses Cancel while a stage is four minutes into a model load.
    outbox.cancel(job["job_id"])
    r.check("the cancel lands", outbox.get(job["job_id"])["state"] == outbox.CANCELLED)

    # The stage now finishes and writes what it prepared, against the version
    # it read. A whole-document write would silently un-cancel the job.
    written = outbox.transition(job["job_id"], outbox.ENSURING_WANGP, expect_revision=stale)
    r.check("a write prepared against a version somebody moved past does nothing",
            written is None and outbox.get(job["job_id"])["state"] == outbox.CANCELLED)
    r.check("and the revision counts every durable change",
            outbox.get(job["job_id"])["revision"] > stale)


def recovery_checks(r: Results, clock) -> None:
    """A restart starts empty, and never generates anything twice.

    THIS USED TO RECONCILE, AND RECONCILING WAS THE WRONG PROMISE.

    The queue was durable across restarts, on the reasoning that a job
    somebody walked away from should survive one. In use that was the
    complaint: a restart brought back prompts from hours earlier, ran them
    again, and held up the ones that had just been pressed. A queue that
    resurrects work nobody asked for again is worse than one that forgets
    work they did.

    So what is asserted now is that a session starts empty - every job, every
    state, every pin - and that nothing is resubmitted on the way there,
    which is the one property the old reconciliation existed to protect and
    the one this must not lose.
    """
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        asset = _asset()
        job = outbox.submit(_request(start={"kind": "clipboard_asset", "id": asset}), PAGE)
        for _ in range(6):
            executor.step()
        r.check("the job is submitted before the restart", len(child.submissions) == 1, str(len(child.submissions)))
        held = outbox.get(job["job_id"])["inputs"]["start"]
        r.check("and holds a pinned picture of its own", bool(held), str(held))

        # A second job that never reached WanGP, and a finished one, so the
        # clear is asserted across every kind of record the queue can hold.
        waiting = outbox.submit(_request("never submitted"), PAGE)
        outbox.transition(waiting["job_id"], outbox.COMPOSING)

        counted = executor.recover()
        r.check("a restart starts with an empty queue, whatever was in it",
                outbox.jobs() == [] and counted["cleared"] == 2, f"{len(outbox.jobs())} {counted}")
        r.check("nothing is resubmitted on the way there - that is the whole point of clearing rather than resuming",
                len(child.submissions) == 1, str(len(child.submissions)))
        r.check("and the pictures those jobs owned are let go rather than left as orphans",
                counted["inputs_released"] >= 1, str(counted))

        from minipaint_neo.clipboard import job_inputs

        r.check("the pinned input really is let go, not left held for a job that no longer exists",
                job_inputs.counts()["held"] == 0, str(job_inputs.counts()))

        # An empty queue is an ordinary thing to start with, not a special case.
        counted = executor.recover()
        r.check("a second start finds nothing to clear and says so",
                counted["cleared"] == 0 and outbox.jobs() == [], str(counted))

        # And the queue still works afterwards.
        fresh = outbox.submit(_request("after the restart"), PAGE)
        for _ in range(6):
            executor.step()
        r.check("a job pressed after the restart runs normally",
                outbox.get(fresh["job_id"])["state"] in outbox.SERVER_SUBMITTED
                and len(child.submissions) == 2, outbox.get(fresh["job_id"])["state"])
    finally:
        control.use_transport(None)
        _restore(monkey)


def inheritance_toggle_checks(r: Results, clock) -> None:
    """The choice is the job's, frozen at the press."""
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)

        # Nothing said: the settings in view. There was a setting, off by
        # default, and with it off no job carried what the WanGP tab showed.
        outbox.use_inherit(None)
        job = outbox.submit(_request("as nothing said"), PAGE)
        r.check("with nothing said, a press is built from the WanGP page's settings",
                outbox.inherit_settings() is True and outbox.get(job["job_id"])["inherit_settings"] is True)
        _run(child, runtime)
        r.check("and the child is asked to read the user's form",
                child.composes and child.composes[-1].get("inherit") is True, str(child.composes[-1:]))
        child.finish(outbox.get(job["job_id"])["execution_id"])
        _run(child, runtime)

        outbox.use_inherit(False)
        job = outbox.submit(_request(), PAGE)
        r.check("a press with inheritance off records that it was off",
                outbox.get(job["job_id"])["inherit_settings"] is False)
        _run(child, runtime)
        r.check("and the child was asked not to read the user's form",
                child.composes and child.composes[-1].get("inherit") is False, str(child.composes[-1:]))
        child.finish(outbox.get(job["job_id"])["execution_id"])
        _run(child, runtime)

        outbox.use_inherit(True)
        job = outbox.submit(_request("with settings"), PAGE)
        r.check("a press with it on records that too",
                outbox.get(job["job_id"])["inherit_settings"] is True)
        _run(child, runtime)
        r.check("and the child was asked to",
                child.composes[-1].get("inherit") is True, str(child.composes[-1:]))

        # The setting moving does not reach back into a job already pressed.
        outbox.use_inherit(False)
        r.check("a job already pressed keeps the choice it was pressed with",
                outbox.get(job["job_id"])["inherit_settings"] is True)
    finally:
        outbox.use_inherit(None)
        control.use_transport(None)
        _restore(monkey)


def incapable_build_checks(r: Results, clock) -> None:
    """A WanGP that cannot run unattended jobs still runs them.

    Not every Wan2GP carries the queue worker the unattended path submits
    into, and on one that does not there is nothing to wait for. The design
    refuses to invent a second execution path beside the arbiter - that is
    two generations on one card - so what is left is the path that was always
    there: the page drives the live form and presses WanGP's own button.

    The press must reach that path *by itself*. A job that is admitted as
    unattended, waits, and is handed over a moment later works, but a job
    that is never admitted as unattended in the first place is the one that
    does not show the user a queue changing its mind.
    """
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    child.can_execute_ever = False
    monkey = []
    _install(monkey, runtime)
    outbox.use_executor(None)
    outbox.use_running(lambda: True)
    try:
        control.use_transport(child)

        # Before anything has asked the child, a press is still unattended:
        # cold start is the case the unattended path exists for, and refusing
        # it on silence would give that case away.
        control.reset_for_tests()
        control.use_transport(child)
        r.check("with nothing known about the child a press is still admitted as unattended",
                outbox.chosen_executor() == outbox.EXECUTOR_SERVER)

        # Once the child has said it never can, the press goes straight to the
        # page rather than round the houses.
        control.hello()
        r.check("a child that says it never can sends the next press straight to the page",
                outbox.chosen_executor() == outbox.EXECUTOR_BROWSER)
        job = outbox.submit(_request(), PAGE)
        r.check("and that press is a browser job from the start, not one that changes its mind",
                job["executor"] == outbox.EXECUTOR_BROWSER and job["state"] == outbox.PENDING,
                f"{job['executor']} {job['state']}")
        r.check("which the page can claim at once",
                outbox.claim(PAGE).get("job", {}).get("job_id") == job["job_id"], str(outbox.claim(PAGE))[:120])

        # And a job already in flight when the answer arrives is ended with a
        # sentence that says what to do, rather than left waiting for
        # something that will never come - or handed to a page that nothing
        # would tell, now that no page holds a connection to be told over.
        outbox.reset_for_tests()
        outbox.use_clock(clock)
        outbox.use_executor(outbox.EXECUTOR_SERVER)
        outbox.use_running(lambda: True)
        stranded = outbox.submit(_request("already admitted"), PAGE)
        executor.step()
        executor.step()
        settled = outbox.get(stranded["job_id"])
        r.check("a job already admitted ends rather than waiting for what will never come",
                settled["state"] == outbox.FAILED, f"{settled['executor']} {settled['state']}")
        r.check("saying the next press will run from the page",
                (settled.get("error") or {}).get("message") == executor.NO_SERVICE_MESSAGE, str(settled.get("error")))
        r.check("nothing was submitted to a child that cannot take it", not child.submissions, str(child.submissions))
    finally:
        control.use_transport(None)
        control.reset_for_tests()
        outbox.use_executor(outbox.EXECUTOR_SERVER)
        _restore(monkey)


def session_switch_checks(r: Results, clock) -> None:
    """The enhancement switch is this session's too, and off is the default.

    "Off by default" is what the panel says, and persisting the switch made
    that true only of a fresh install - after that it was "off until you ever
    turn it on, then on in every session forever". A user who turned it on
    days ago, collapsed the panel, and pressed Add to Queue today got an
    enhanced prompt from a switch they could not see and did not set.
    """
    _setup(clock)
    enhance.set_enabled(True)
    r.check("the switch can be on at the end of a session", enhance.enabled() is True)
    executor.recover()
    r.check("and a new session starts with it off, because that is what the panel promises",
            enhance.enabled() is False)
    r.check("a session that starts with it already off leaves it alone rather than writing again",
            executor.recover().get("enhance_reset") is None)


def retention_checks(r: Results, clock) -> None:
    """A finished job leaves the queue. The queue is a queue, not a record."""
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        job = outbox.submit(_request(), PAGE)
        for _ in range(6):
            executor.step()
        child.finish(outbox.get(job["job_id"])["execution_id"])
        executor.step()
        r.check("a job that finished is still there a moment later, so the page that was waiting is told",
                outbox.get(job["job_id"])["state"] == outbox.COMPLETED)

        # The grace exists for the waiter and for nothing else. Past it, the
        # job has left the queue - history is where finished work lives.
        clock.tick(outbox.KEEP_TERMINAL_SECONDS + 1.0)
        outbox.submit(_request("something to sweep on"), PAGE)
        r.check("and gone once the grace is over, rather than sitting in the list for a week",
                all(item["job_id"] != job["job_id"] for item in outbox.jobs()), str([i["state"] for i in outbox.jobs()]))
        r.check("the grace is short enough to be a queue rather than a log",
                outbox.KEEP_TERMINAL_SECONDS <= 600.0, str(outbox.KEEP_TERMINAL_SECONDS))
    finally:
        control.use_transport(None)
        _restore(monkey)


def failure_checks(r: Results, clock) -> None:
    """Every dependency failure is its own sentence, not a timeout."""
    _setup(clock)
    runtime = FakeRuntime()
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)

        runtime.state = FakeRuntime.INCOMPATIBLE
        runtime.error_code = errors.BRIDGE_VERSION_MISMATCH
        job = outbox.submit(_request(), PAGE)
        executor.step()
        executor.step()
        settled = outbox.get(job["job_id"])
        r.check("a WanGP whose setup needs attention fails the job with that code",
                settled["state"] == outbox.FAILED and settled["error"]["code"] == errors.BRIDGE_VERSION_MISMATCH, str(settled["error"]))

        runtime.state = FakeRuntime.STOPPED
        runtime.error_code = ""
        wangp_config.load = lambda: None
        job = outbox.submit(_request(), PAGE)
        executor.step()
        executor.step()
        settled = outbox.get(job["job_id"])
        r.check("a WanGP never set up fails a cold job with a sentence, and starts nothing",
                settled["state"] == outbox.FAILED and settled["error"]["code"] == errors.SETUP_REQUIRED
                and runtime.starts == 0, str(settled["error"]))
        wangp_config.load = lambda: SAVED_SETUP

        runtime.state = FakeRuntime.CRASHED
        job = outbox.submit(_request(), PAGE)
        executor.step()
        executor.step()
        r.check("a crashed WanGP is an honest failure rather than a retry loop",
                outbox.get(job["job_id"])["error"]["code"] == errors.PROCESS_EXITED)

        runtime.state = FakeRuntime.READY
        child.can_compose = False
        job = outbox.submit(_request(), PAGE)
        for _ in range(4):
            executor.step()
        settled = outbox.get(job["job_id"])
        r.check("settings that cannot be read refuse the job rather than running it at defaults nobody chose",
                settled["state"] == outbox.FAILED and settled["error"]["code"] == wire.COMPOSE_UNAVAILABLE, str(settled["error"]))

        child.can_compose = True
        child.refuse = wire.MODEL_UNAVAILABLE
        job = outbox.submit(_request(), PAGE)
        for _ in range(6):
            executor.step()
        settled = outbox.get(job["job_id"])
        r.check("a model WanGP no longer has fails with its own code, never a silent substitution",
                settled["error"]["code"] == wire.MODEL_UNAVAILABLE, str(settled["error"]))

        # A WanGP that is up but cannot take a job yet is WAITED for, not
        # failed. READY means a process is alive and answered HTTP, and
        # Wan2GP builds its UI - and creates the generation service - after
        # that. Failing on the first ask threw away jobs that would have run
        # seconds later, which is the opposite of what walking away is for.
        child.refuse = ""
        child.available = False
        job = outbox.submit(_request(), PAGE)
        for _ in range(4):
            executor.step()
        waiting = outbox.get(job["job_id"])
        r.check("a WanGP that is up but not ready yet holds the job rather than throwing it away",
                waiting["state"] == outbox.ENSURING_WANGP and waiting["error"] is None, str(waiting["state"]))
        r.check("and says so while it waits, rather than looking stalled",
                "not ready" in waiting["stage"].lower() and "again in" in waiting["stage"].lower(), waiting["stage"])
        r.check("nothing was submitted to a child that said it could not execute", not child.submissions, str(child.submissions))

        # Bounded, though - and when it gives up, it says so in words, in the
        # history, rather than handing the job to a page nothing would tell.
        for _ in range(executor.MAX_RETRYABLE_ATTEMPTS + 4):
            executor.step()
        settled = outbox.get(job["job_id"])
        r.check("a WanGP that never becomes able to run one ends the job, saying why",
                settled["state"] == outbox.FAILED and "Press Add to Queue again" in str((settled.get("error") or {}).get("message")),
                f"{settled['state']} {settled.get('error')}")
        r.check("and nothing is left for a page to claim", not outbox.claim(PAGE).get("job"), str(outbox.claim(PAGE))[:120])

        # And the moment it can, the job it was holding goes on.
        child.available = True
        job = outbox.submit(_request(prompt="held then run"), PAGE)
        for _ in range(3):
            executor.step()
        held = outbox.get(job["job_id"])
        r.check("a job held through a slow start runs as soon as the child can take it",
                held["state"] not in (outbox.FAILED, outbox.ENSURING_WANGP), held["state"])
    finally:
        control.use_transport(None)
        _restore(monkey)


def cancellation_checks(r: Results, clock) -> None:
    """Cancel is authoritative for our jobs, at every stage."""
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        asset = _asset()
        job = outbox.submit(_request(start={"kind": "clipboard_asset", "id": asset}), PAGE)
        held = outbox.get(job["job_id"])["inputs"]["start"]
        settled = outbox.cancel(job["job_id"])
        r.check("a job still waiting is cancelled", settled["state"] == outbox.CANCELLED)
        r.check("its picture starts its retention rather than vanishing",
                held in job_inputs.pinned_ids(include_released=True) and held not in job_inputs.pinned_ids())
        r.check("and nothing was asked of WanGP for a job that never reached it", not child.cancels)

        job = outbox.submit(_request("second"), PAGE)
        for _ in range(6):
            executor.step()
        execution_id = outbox.get(job["job_id"])["execution_id"]
        settled = outbox.cancel(job["job_id"])
        r.check("a job WanGP holds is cancelled there too",
                settled["state"] == outbox.CANCELLED and child.cancels == [execution_id], str(child.cancels))

        job = outbox.submit(_request("third"), PAGE)
        outbox.transition(job["job_id"], outbox.WAITING_FOR_CARD)
        child.busy = True
        settled = outbox.cancel(job["job_id"])
        r.check("cancelling a job that was waiting for the card never disturbs what holds it",
                settled["state"] == outbox.CANCELLED and len(child.cancels) == 1, str(child.cancels))

        first = outbox.submit(_request("fourth"), PAGE)
        second = outbox.submit(_request("fifth"), PAGE)
        answer = outbox.cancel_all()
        r.check("cancel everything reaches the server-executed jobs too",
                answer["cancelled"] >= 2
                and outbox.get(first["job_id"])["state"] == outbox.CANCELLED
                and outbox.get(second["job_id"])["state"] == outbox.CANCELLED, str(answer))
    finally:
        control.use_transport(None)
        _restore(monkey)


def event_checks(r: Results, clock) -> None:
    """Every durable transition is published, and nothing private is on it."""
    _setup(clock)
    before = events.revision()
    job = outbox.submit(_request(), PAGE)
    r.check("an admission advances the revision", events.revision() > before)
    outbox.transition(job["job_id"], outbox.ENSURING_WANGP)
    records, reset = events.replay(events.cursor(before))
    r.check("and a page holding an old cursor is given exactly what it missed",
            reset is False and len(records) == 2, f"{len(records)} {reset}")
    payloads = [record["payload"] for record in records]
    r.check("the frames carry the state and the stage",
            payloads[-1]["state"] == outbox.ENSURING_WANGP and payloads[-1]["stage"], str(payloads[-1]))
    blob = json.dumps(payloads)
    r.check("and never the prompt", PROMPT not in blob, blob[:120])
    r.check("nor any path", "/" not in blob.replace("\\/", ""), blob[:120])

    snapshot = interop.snapshot(PAGE)
    r.check("a sync is authoritative: the epoch, the revision and every job",
            snapshot["ok"] and snapshot["server_epoch"] == events.epoch() and len(snapshot["jobs"]) == 1, str(snapshot)[:160])
    r.check("it says whether the server runs the queue at all", snapshot["unattended"] is True)
    blob = json.dumps(snapshot["jobs"])
    r.check("a job on the wire carries the prompt it was composed with and no generated path",
            "generated_files" not in blob and "generated_count" in blob, blob[:160])


def event_loop_checks(r: Results, clock) -> None:
    """The snapshot route asks nobody: it reads what the executor left.

    Every call in ``wangp/control.py`` is a blocking socket read, and the
    sync route is an async handler on Forge's own event loop. One such call
    from there stalls every page on this Forge - every tab, every other
    extension - for as long as the child takes to answer, which is exactly
    the shape B19 forbids on this side of the wire. The rule is therefore
    not "keep it quick", it is "do not ask at all", and that is what is
    asserted: a snapshot makes zero control calls, reports what the last
    hello said, and reports "not known" once that answer is too old rather
    than presenting a stale card state as current.
    """
    _setup(clock)
    control.reset_for_tests()
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    asked = []
    monkey = []
    _install(monkey, runtime)

    def counted(operation, payload):
        asked.append(operation)
        return child(operation, payload)

    try:
        control.use_transport(counted)
        before = len(asked)
        summary = interop.snapshot(PAGE)["runtime"]
        r.check("a snapshot with nothing cached asks the child nothing at all",
                len(asked) == before, str(asked))
        r.check("and says it does not know what the card is doing, rather than guessing",
                summary["card_busy"] is None and summary["queue_depth"] is None, str(summary))
        r.check("while still answering what this process itself knows",
                summary["running"] is True and summary["state"] == FakeRuntime.READY, str(summary))

        # The executor thread is what keeps it fresh. One pass, then the
        # route reads the answer that pass left behind.
        child.busy = True
        control.hello()
        before = len(asked)
        summary = interop.snapshot(PAGE)["runtime"]
        r.check("once the executor has asked, the route reports the answer it left",
                summary["card_busy"] is True and summary["queue_depth"] == 2, str(summary))
        r.check("and still asked nothing itself", len(asked) == before, str(asked[before:]))

        # Age the cached answer rather than the clock: what makes it stale is
        # that the executor has not asked lately, and that is a fact about
        # this module's own state.
        control._last["at"] = control._last["at"] - control.HELLO_TTL - 1.0
        before = len(asked)
        summary = interop.snapshot(PAGE)["runtime"]
        r.check("an answer too old to mean anything reads as not known, not as the old one",
                summary["card_busy"] is None and summary["queue_depth"] is None, str(summary))
        r.check("and even then the route does not go and ask", len(asked) == before, str(asked[before:]))
    finally:
        control.use_transport(None)
        control.reset_for_tests()
        _restore(monkey)


def press_freeze_checks(r: Results, clock) -> None:
    """A job runs at the settings in view at its press, not at its turn.

    Reported: "the video that gets generated is not the setting that are
    visible in wan2gp, but the last run settings ... I want all of my send to
    wan2gp to use the settings that are in view!" A job used to be composed
    when its turn came, from whatever WanGP had recorded by then. A press of
    the Clipboard's or the gallery's own with WanGP up is frozen as it is
    pressed, right after its page has saved WanGP's form.
    """
    _setup(clock)
    process_log.begin("e" * 32, "executor press freeze check")
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)

    def journal(job_id):
        log = pathlib.Path(str(process_log.path()))
        text = log.read_text(encoding="utf-8") if log.exists() else ""
        return [line for line in text.splitlines() if job_id[:8] + ":" in line and "settings" in line]

    try:
        control.use_transport(child)
        child.form["steps"] = 12
        job = outbox.submit(_request(prompt="at the press"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        stored = outbox.get(job["job_id"])
        r.check("a Clipboard press with WanGP up is composed as it is pressed",
                len(child.composes) == 1 and (stored.get("snapshot") or {}).get("settings_count"), str(child.composes))
        r.check("from the form its page saved at send, and says so",
                stored["snapshot"]["source"] == wire.BASE_FLUSHED
                and outbox.settings_sentence(stored) == "saved from the WanGP page at send", str(stored["snapshot"]))
        r.check("without moving it: it still waits its turn, and the press's own answer carries the snapshot",
                stored["state"] == outbox.ADMITTED and (job.get("snapshot") or {}).get("settings_count"), str(stored["state"]))
        r.check("the journal says when, in the one line every job writes about its settings",
                [line for line in journal(job["job_id"]) if "settings - saved from the WanGP page at send, frozen at the press" in line]
                and len([line for line in journal(job["job_id"]) if "settings - " in line]) == 1, str(journal(job["job_id"])))

        # Somebody changes the WanGP tab while the job waits its turn.
        child.form["steps"] = 40
        _run(child, runtime)
        r.check("a change made in WanGP after the press does not reach the job: it runs at the settings of its press",
                child.submissions and child.submissions[-1]["settings"].get("steps") == 12 and len(child.composes) == 1,
                str([item["settings"].get("steps") for item in child.submissions]))
        child.finish(outbox.get(job["job_id"])["execution_id"])
        _run(child, runtime)

        control.use_transport(child)
        later = outbox.submit(_request(prompt="the next one"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        _run(child, runtime)
        r.check("and the next press takes the ones in view now",
                child.submissions[-1]["settings"].get("steps") == 40, str(child.submissions[-1]["settings"]))
        child.finish(outbox.get(later["job_id"])["execution_id"])
        _run(child, runtime)

        # A compose that cannot be had at the press is had at the turn.
        control.use_transport(child)
        child.can_compose = False
        cold = outbox.submit(_request(prompt="not now"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        r.check("a press whose settings cannot be read at once is stored all the same, nothing frozen, and says so",
                cold["state"] == outbox.ADMITTED and not outbox.get(cold["job_id"]).get("snapshot")
                and [line for line in journal(cold["job_id"]) if "not frozen at the press" in line], str(journal(cold["job_id"])))
        child.can_compose = True
        composes = len(child.composes)
        _run(child, runtime)
        r.check("and is composed at its turn, as before",
                len(child.composes) == composes + 1 and (outbox.get(cold["job_id"]).get("snapshot") or {}).get("settings_count"),
                str(len(child.composes)))
        child.finish(outbox.get(cold["job_id"])["execution_id"])
        _run(child, runtime)

        # Another extension's job may have been sent with WanGP stopped.
        control.use_transport(child)
        composes = len(child.composes)
        api = outbox.submit(_request(prompt="from elsewhere"), PAGE, outbox.ORIGIN_API)
        r.check("a public-API job is not frozen at its press: it is composed at its turn",
                len(child.composes) == composes and not outbox.get(api["job_id"]).get("snapshot"), str(child.composes[composes:]))
        _run(child, runtime)
        r.check("where it gets one", len(child.composes) == composes + 1, str(len(child.composes)))
    finally:
        control.use_transport(None)
        _restore(monkey)


def press_check_checks(r: Results, clock) -> None:
    """A job WanGP would not generate is refused at its press, nothing stored.

    Asked for: "if the settings are invalid, and prevents generation, I would
    like those to get an error when adding to queue or press auto." The press
    reads the settings in view and asks WanGP's own check (bridge 1.16.0)
    BEFORE the job exists: a stored job wakes the executor, which could send
    a lone job before a check made afterwards had answered.
    """
    _setup(clock)
    process_log.begin("d" * 32, "executor press check")
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)

    def log():
        path = pathlib.Path(str(process_log.path()))
        return path.read_text(encoding="utf-8") if path.exists() else ""

    # The journal is the checkout's own log file, kept across runs - a line a
    # mutation run left there is still there - so every check below reads
    # only what was written since its own press.
    def since(mark):
        return log()[mark:]

    try:
        control.use_transport(child)
        child.form["steps"] = 9
        before = len(outbox.jobs())
        job = outbox.submit(_request(prompt="a lantern at dusk", start={"kind": "clipboard_asset", "id": _asset()}), PAGE,
                            settings_flush=wire.FLUSH_COMMITTED)
        asked = child.validations[-1] if child.validations else {}
        stored = outbox.get(job["job_id"]) or {}
        r.check("a press asks WanGP's check before its job exists, once",
                len(child.validations) == 1 and asked.get("jobs_stored") == before and len(outbox.jobs()) == before + 1,
                str([item.get("jobs_stored") for item in child.validations]))
        r.check("about the job as it would be sent: the settings frozen, the prompt as typed, its own picture, its model",
                asked.get("settings", {}).get("steps") == 9 and asked.get("prompt") == "a lantern at dusk"
                and asked.get("media", {}).get(wire.EXEC_SLOT_START) == (stored.get("inputs") or {}).get(wire.EXEC_SLOT_START)
                and asked.get("model_type") == (stored.get("snapshot") or {}).get("model_type")
                and wire.valid_execution_id(asked.get("execution_id")) and asked.get("execution_id") != stored.get("execution_id"),
                str({key: asked.get(key) for key in ("prompt", "media", "model_type")}))
        r.check("and a job WanGP would take is stored frozen, and says WanGP would take it",
                (stored.get("snapshot") or {}).get("source") == wire.BASE_FLUSHED and stored["state"] == outbox.ADMITTED
                and f"job {job['job_id'][:8]}: t2v settings - saved from the WanGP page at send, frozen at the press; "
                    "WanGP would take it" in log(), log()[-300:])
        child.finish = getattr(child, "finish")
        _run(child, runtime)
        r.check("and is not composed again at its turn", len(child.composes) == 1, str(len(child.composes)))
        child.finish(outbox.get(job["job_id"])["execution_id"])
        _run(child, runtime)

        control.use_transport(child)
        child.invalid = "You must provide a Start Image"
        before = len(outbox.jobs())
        composes = len(child.composes)
        pinned = job_inputs.pinned_ids()
        mark = len(log())
        refused = None
        try:
            outbox.submit(_request(prompt="a secret prompt", start={"kind": "clipboard_asset", "id": _asset((90, 10, 10, 255))}),
                          PAGE, settings_flush=wire.FLUSH_COMMITTED)
        except IntegrationError as error:
            refused = error
        r.check("a job WanGP would not generate is refused at its press, with WanGP's own reason",
                refused is not None and refused.code == errors.WANGP_VALIDATION_REFUSED
                and refused.detail == "You must provide a Start Image", str(refused and (refused.code, refused.detail)))
        r.check("and nothing is stored: no job, no picture left pinned, nothing composed at a turn that will never come",
                len(outbox.jobs()) == before and job_inputs.pinned_ids() == pinned and len(child.composes) == composes + 1,
                str((len(outbox.jobs()) - before, len(job_inputs.pinned_ids() - pinned))))
        written = since(mark)
        r.check("and the journal says it by its code, never WanGP's sentence or the prompt",
                f"press: refused - WanGP would not generate this job at its settings ({errors.WANGP_VALIDATION_REFUSED})" in written
                and "a secret prompt" not in written and "You must provide a Start Image" not in written, written[-400:])
        r.check("and the sentence the press shows is WanGP's reason after this extension's lead",
                outbox.validation_refusal(refused) == "WanGP would not generate this with the settings on its screen: "
                                                      "You must provide a Start Image", outbox.validation_refusal(refused))
        child.invalid = ""

        # A press whose prompt the enhancer will write is checked with a
        # stand-in, so an empty typed prompt is not refused for being empty.
        control.use_transport(child)
        checked = executor.settings_at_press("t2v", True, wire.FLUSH_COMMITTED, {}, "", True)
        r.check("a job whose prompt is still to be written is checked with a stand-in for it, never the empty box",
                checked is not None and checked["checked"] is True
                and child.validations[-1].get("prompt") == executor.CHECK_STAND_IN_PROMPT, str(child.validations[-1].get("prompt")))
        checked = executor.settings_at_press("t2v", True, wire.FLUSH_COMMITTED, {}, None, False)
        r.check("and one that inherits the page's prompt is checked with that, nothing laid over it",
                checked is not None and "prompt" not in child.validations[-1], str(child.validations[-1]))

        # A bridge that cannot check: the press goes ahead, as it always did.
        control.use_transport(child)
        child.can_validate = False
        asked_before = len(child.validations)
        mark = len(log())
        quiet = outbox.submit(_request(prompt="not checked"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        written = since(mark)
        r.check("a bridge without the check is asked nothing more, and the press is stored frozen all the same",
                quiet["state"] == outbox.ADMITTED and (outbox.get(quiet["job_id"]).get("snapshot") or {}).get("settings_count")
                and len(child.validations) == asked_before
                and [line for line in written.splitlines() if "WanGP's check could not be asked" in line]
                and f"job {quiet['job_id'][:8]}: t2v settings - saved from the WanGP page at send, frozen at the press\n" in written + "\n"
                and "WanGP would take it" not in written,
                written[-300:])
        r.check("one whose last hello still offered the check is asked, finds it gone, and the press goes ahead",
                child.unanswered_validations == 1, str(child.unanswered_validations))
        control.hello()
        r.check("and once its hello says it has none, it is not even asked",
                control.can_validate() is False
                and executor.settings_at_press("t2v", True, wire.FLUSH_COMMITTED, {}, None, False)["checked"] is False
                and len(child.validations) == asked_before and child.unanswered_validations == 1, str(control.can_validate()))
        child.can_validate = True
        _run(child, runtime)

        # WanGP Settings on WanGP's saved settings, or the defaults - the way
        # jobs were built before, chosen again: "I want to bring the setting
        # back so I can have the old style". Read from the Clipboard's own
        # config on every press, no seam.
        outbox.use_inherit(None)
        config.update(wangp_settings=config.WANGP_SETTINGS_SAVED)
        control.use_transport(child)
        control.hello()
        asked = len(child.validations)
        composes = len(child.composes)
        mark = len(log())
        chosen = outbox.submit(_request(prompt="the old way"), PAGE, settings_flush="")
        stored = outbox.get(chosen["job_id"]) or {}
        r.check("with WanGP's saved settings chosen, a press composes without the WanGP tab's form, at the press",
                len(child.composes) == composes + 1 and child.composes[-1].get("inherit") is False
                and stored.get("inherit_settings") is False and (stored.get("snapshot") or {}).get("source") == wire.BASE_FACTORY
                and outbox.settings_source(stored) == outbox.SETTINGS_OFF, str((child.composes[-1:], stored.get("snapshot"))))
        r.check("and WanGP still checks the job before it is stored",
                len(child.validations) == asked + 1 and child.validations[-1].get("jobs_stored") == len(outbox.jobs()) - 1,
                str(child.validations[-1:]))
        r.check("and the press warns of nothing: the settings it runs at are the ones chosen, and its line says which",
                outbox.settings_view(chosen) == {"source": outbox.SETTINGS_OFF, "sentence": outbox.SETTINGS_TEXT[outbox.SETTINGS_OFF],
                                                 "in_view": False, "warning": ""}
                and outbox.SETTINGS_TEXT[outbox.SETTINGS_OFF].startswith("WanGP's saved settings for the model, or its defaults")
                and f"job {chosen['job_id'][:8]}: t2v settings - WanGP's saved settings for the model" in since(mark),
                str(outbox.settings_view(chosen)))
        _run(child, runtime)
        child.finish(outbox.get(chosen["job_id"])["execution_id"])
        _run(child, runtime)
        config.update(wangp_settings=config.WANGP_SETTINGS_IN_VIEW)
        control.use_transport(child)
        back = outbox.submit(_request(prompt="in view again"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        r.check("and choosing what the WanGP tab shows again builds the next press from it",
                outbox.get(back["job_id"]).get("inherit_settings") is True and child.composes[-1].get("inherit") is True
                and (outbox.get(back["job_id"]).get("snapshot") or {}).get("source") == wire.BASE_FLUSHED,
                str(child.composes[-1:]))
        _run(child, runtime)
    finally:
        config.update(wangp_settings=config.WANGP_SETTINGS_IN_VIEW)
        control.use_transport(None)
        _restore(monkey)


#: What WanGP's page saves with its form beside the settings (``prepare_inputs_dict``
#: for the target ``state``, the record a press composes from): its LoRA-preset
#: box's memory, which WanGP's own Generate takes out before it queues anything.
FORM_STATE = {"lset_name": "", "lset_filter": "user", "lset_picks": {"user": "portrait preset"}}
#: What Wan2GP from v21.10 says of a task that carries ``lset_picks``
#: (``shared/utils/setting_names.py``, ``settings_error``).
UNKNOWN_PICKS = "Unknown setting: lset_picks. Model-specific options belong in custom_settings."


class StrictChild(FakeChild):
    """A WanGP from v21.10 on: the form it has recorded carries its preset box's
    memory, and its check of a task's setting names refuses ``lset_picks`` - at the
    press, and again when its queue loads the task (``validate_task`` both times)."""

    def __init__(self, clock):
        super().__init__(clock)
        self.form.update(json.loads(json.dumps(FORM_STATE)))

    def __call__(self, operation, payload):
        if operation in (wire.CONTROL_VALIDATE, wire.CONTROL_SUBMIT) and "lset_picks" in (payload.get("settings") or {}):
            if operation == wire.CONTROL_VALIDATE:
                self.validations.append(dict(payload, jobs_stored=len(outbox.jobs())))
                return 200, {"ok": True, "checked": True, "valid": False, "error": UNKNOWN_PICKS}
            return 409, {"ok": False, "code": wire.EXECUTION_REFUSED, "message": UNKNOWN_PICKS}
        return super().__call__(operation, payload)


def _raw(job_id):
    """A job as the outbox keeps it, its settings included (``outbox.get`` hands a
    screen no settings)."""
    with outbox._lock:  # noqa: SLF001
        return next((job for job in outbox._load() if job["job_id"] == job_id), {})  # noqa: SLF001


def form_state_checks(r: Results, clock) -> None:
    """WanGP's preset box's memory never reaches WanGP in a task.

    Since Wan2GP v21.10 WanGP checks the names of every task's settings, and the
    form it records - what a press composes from - carries ``lset_picks``, which
    that check refuses: the user's LTX 2.5 macro was refused at its press on
    2026-12-13 with "Unknown setting: lset_picks", and so was every Clipboard press
    on such a WanGP. WanGP's own Generate takes the three keys out
    (``process_prompt_and_add_tasks``), and so does Forge's control plane now,
    whatever a task was composed from (``control.FORM_STATE_KEYS``).
    """
    _setup(clock)
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = StrictChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        try:
            job = outbox.submit(_request(prompt="a harbour at dusk"), PAGE, settings_flush=wire.FLUSH_COMMITTED)
        except IntegrationError as error:
            job = {"job_id": "", "refused": (error.code, error.detail)}

        def state():
            return (outbox.get(job["job_id"]) or {}).get("state", "") if job["job_id"] else ""

        asked = (child.validations[-1] if child.validations else {}).get("settings") or {}
        r.check("a press on a WanGP whose recorded form carries its preset box's memory is taken, not refused",
                state() == outbox.ADMITTED and len(child.validations) == 1, str((job, state())))
        r.check("WanGP's check was asked about the form without that memory, and with the rest of it",
                not set(FORM_STATE) & set(asked) and asked.get("steps") == 30, str(sorted(asked)))
        frozen = (_raw(job["job_id"]).get("snapshot") or {}).get("settings") or {}
        r.check("and the settings frozen at the press carry none of it",
                frozen.get("steps") == 30 and not set(FORM_STATE) & set(frozen), str(sorted(frozen)))
        _run(child, runtime)
        sent = (child.submissions[-1] if child.submissions else {}).get("settings") or {}
        r.check("its turn hands WanGP's queue the task without it, and WanGP takes it",
                len(child.submissions) == 1 and sent.get("steps") == 30 and not set(FORM_STATE) & set(sent)
                and state() in (outbox.SUBMITTING_WANGP, outbox.GENERATION_WAITING),
                str((sorted(sent), state())))
        if state():
            child.finish(outbox.get(job["job_id"])["execution_id"])
            _run(child, runtime)

        # A macro frozen before this: its settings still carry the memory, as every
        # snapshot ModelSwitchRefiner kept until now does.
        control.use_transport(child)
        kept = dict(child.form, steps=12)
        snapshot = {"settings": kept, "source": wire.BASE_RECORDED, "model_type": "t2v"}
        try:
            old = outbox.submit({"request_id": "1" * 32, "prompt": "the old macro"}, PAGE, origin=outbox.ORIGIN_API,
                                enhance=False, require_ready=False, executor=outbox.EXECUTOR_SERVER, settings=snapshot)
        except IntegrationError as error:
            old = {"state": "", "refused": (error.code, error.detail)}
        asked = (child.validations[-1] if child.validations else {}).get("settings") or {}
        r.check("a job given settings frozen before this is taken: WanGP's check is asked without the memory",
                old["state"] == outbox.ADMITTED and asked.get("steps") == 12 and not set(FORM_STATE) & set(asked),
                str((old, sorted(asked))))
        r.check("and the settings it was handed are left as they were",
                set(FORM_STATE) <= set(snapshot["settings"]) and snapshot["settings"]["lset_picks"] == FORM_STATE["lset_picks"],
                str(sorted(snapshot["settings"])))
        _run(child, runtime)
        sent = (child.submissions[-1] if child.submissions else {}).get("settings") or {}
        r.check("its turn hands WanGP's queue those settings without the memory, all the rest as frozen",
                len(child.submissions) == 2 and sent.get("steps") == 12 and not set(FORM_STATE) & set(sent)
                and {key: value for key, value in kept.items() if key not in FORM_STATE} == sent,
                str(sorted(sent)))
        given = {"steps": 4, **json.loads(json.dumps(FORM_STATE))}
        left = control.task_settings(given)
        r.check("the control plane's copy leaves the caller's own settings as they were",
                left == {"steps": 4} and given == {"steps": 4, **FORM_STATE} and left is not given, str((left, given)))
    finally:
        control.use_transport(None)
        _restore(monkey)


def flush_attribution_checks(r: Results, clock) -> None:
    """"What you were looking at" and "what WanGP had recorded" are different.

    Both come out of ``load_model_form``, so nothing downstream can tell them
    apart by inspection - the difference is whether the page committed its
    live form on purpose before it pressed. The job carries what the page
    managed, and compose turns that into the source it records, so a reader
    of the queue can tell a job that ran at the settings on screen from one
    that ran at whatever WanGP happened to have kept.
    """
    _setup(clock)
    process_log.begin("f" * 32, "executor settings attribution check")
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    runtime.instance_id = "child-one"
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    said = {}
    def source_for(prompt, flush, inherit=True):
        """One press, driven to a generated file. Returns its recorded base,
        and keeps what the queue and the journal say about it."""
        job = outbox.submit(_request(prompt=prompt), PAGE, settings_flush=flush, inherit=inherit)
        _run(child, runtime)
        child.finish(job["execution_id"])
        _run(child, runtime)
        done = outbox.get(job["job_id"])
        log = pathlib.Path(str(process_log.path()))
        text = log.read_text(encoding="utf-8") if log.exists() else ""
        said[prompt] = {"sentence": outbox.settings_sentence(done),
                        "journal": [line for line in text.splitlines() if job["job_id"][:8] + ":" in line and "settings - " in line]}
        return done["snapshot"]["source"]

    try:
        control.use_transport(child)
        r.check("a job whose page committed its live form composes from a flushed base",
                source_for(PROMPT, wire.FLUSH_COMMITTED) == wire.BASE_FLUSHED)
        r.check("one whose page never got to still composes, from the recorded form, saying so",
                source_for("another", "") == wire.BASE_RECORDED)
        r.check("a flush WanGP refused is not dressed up as one that happened",
                source_for("a third", wire.FLUSH_SUPPRESSED) == wire.BASE_RECORDED)
        r.check("nor is one that ran out of time without the record moving",
                source_for("a fourth", wire.FLUSH_UNAVAILABLE) == wire.BASE_RECORDED)
        r.check("every one of them reached WanGP regardless - a flush is an optimisation, never a gate",
                len(child.submissions) == 4, str(len(child.submissions)))

        # What the queue and the log say about each, in the words promised:
        # the one thing about a job that must never be silent.
        r.check("the flushed one says its settings were saved from the WanGP page at send",
                said[PROMPT]["sentence"] == "saved from the WanGP page at send", str(said[PROMPT]))
        r.check("the one whose page did not answer says it got WanGP's last saved settings, and why",
                said["a fourth"]["sentence"] == "WanGP's last saved settings (its form was not saved at send)", str(said["a fourth"]))
        r.check("the one WanGP refused mid settings-load says that",
                said["a third"]["sentence"] == "WanGP's last saved settings (WanGP was loading a model's settings at send)",
                str(said["a third"]))
        r.check("and one no page tried to save says only where they came from",
                said["another"]["sentence"] == "WanGP's last saved settings", str(said["another"]))
        r.check("every one of them writes exactly one line in the journal saying the same",
                all(len(said[key]["journal"]) == 1 and said[key]["sentence"] in said[key]["journal"][0]
                    for key in (PROMPT, "another", "a third", "a fourth")), str({k: v["journal"] for k, v in said.items()}))

        # Factory is still factory. A press that flushed against a WanGP with
        # nothing recorded has carried nothing, and must not claim otherwise.
        child.source = wire.BASE_FACTORY
        r.check("a flush against a WanGP with nothing recorded is still factory, not a flushed base",
                source_for("a fifth", wire.FLUSH_COMMITTED) == wire.BASE_FACTORY)
        r.check("and it says it ran at the model's defaults because nothing was saved yet",
                said["a fifth"]["sentence"] == "the model's defaults (nothing saved yet)"
                and len(said["a fifth"]["journal"]) == 1 and "the model's defaults (nothing saved yet)" in said["a fifth"]["journal"][0],
                str(said["a fifth"]))
        source_for("a sixth", "", inherit=False)
        r.check("while one that was told not to take the page's settings says that, not 'nothing saved'",
                said["a sixth"]["sentence"] == "WanGP's saved settings for the model, or its defaults (chosen in place of what the WanGP tab shows)",
                str(said["a sixth"]))
    finally:
        control.use_transport(None)
        _restore(monkey)


def privacy_checks(r: Results, clock) -> None:
    """Nothing this path writes down carries a prompt or a path."""
    scratch = _setup(clock)
    process_log.begin("i" * 32, "executor privacy check")
    runtime = FakeRuntime()
    runtime.state = FakeRuntime.READY
    child = FakeChild(clock)
    monkey = []
    _install(monkey, runtime)
    try:
        control.use_transport(child)
        job = outbox.submit(_request("a secret prompt about a lighthouse"), PAGE)
        for _ in range(8):
            executor.step()
        child.finish(outbox.get(job["job_id"])["execution_id"], ["/home/someone/wangp/outputs/secret.mp4"])
        executor.step()
    finally:
        control.use_transport(None)
        _restore(monkey)
    log = pathlib.Path(str(process_log.path()))
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    r.check("the journal has no prompt", "secret prompt" not in text, text[-200:])
    r.check("and no generated path", "secret.mp4" not in text and "/home/someone" not in text, text[-200:])
    r.check("but does say the job finished and with how many files",
            "completed" in text.lower() or "file(s)" in text, text[-200:])
    stored = json.loads((config.path_of(outbox.OUTBOX_NAME)).read_text(encoding="utf-8"))
    r.check("the document keeps the generated path for a later viewer",
            any(item.get("generated_files") for item in stored["jobs"]), str(stored)[:200])
    r.check("at the current schema", stored["schema"] == outbox.SCHEMA)


def migration_checks(r: Results, clock) -> None:
    """A document written before any of this reads as exactly what it was."""
    _setup(clock)
    old = {
        "schema": 2,
        "jobs": [{
            "job_id": "1" * 16,
            "request": {"request_id": "2" * 32, "prompt": "old", "images": {}, "start": "auto"},
            "page": PAGE, "origin": "clipboard", "created_at": clock(), "updated_at": clock(),
            "state": "pending", "attempts": 1, "sent": False, "lease": None,
            "result": {"ok": True, "status": "queued"}, "error": None, "retry_of": "",
            "history_recorded": False, "model": {}, "enhance_requested": False, "enhance": None,
            "wangp": {"state": "waiting", "position": 1, "queue_depth": 1, "seen_at": clock()},
        }],
    }
    config.write_document(outbox.OUTBOX_NAME, old)
    listed = outbox.jobs()
    r.check("an old job keeps its state", len(listed) == 1 and listed[0]["state"] == outbox.PENDING, str(listed)[:160])
    r.check("and is read as browser-executed, because that is all there was",
            listed[0]["executor"] == outbox.EXECUTOR_BROWSER)
    r.check("its WanGP tracking still reads", listed[0]["wangp"]["state"] == outbox.WANGP_WAITING)
    r.check("and a page can still claim it, because its rules did not change",
            outbox.claim(PAGE).get("job", {}).get("job_id") == "1" * 16, str(outbox.claim(PAGE))[:120])
    r.check("and the new fields are present and empty rather than missing",
            listed[0]["execution_id"] == "" and listed[0]["snapshot"] is None and listed[0]["generated_count"] == 0)
    r.check("and the executor does not pick it up: its rules are the old ones",
            outbox.next_executable() is None)
    # Read across a restart, an old job goes the same way a new one does. Its
    # page is gone with the browser that held it, so keeping the record would
    # leave a job in the list that nothing on earth was going to advance.
    r.check("and a new session clears it with everything else",
            executor.recover()["cleared"] == 1 and outbox.jobs() == [], str(outbox.jobs()))


def enhanced_checks(r: Results, clock) -> None:
    """An enhanced job reaches the WanGP stage carrying the written prompt."""
    _setup(clock)

    written = {"state": enhance.LLM_QUEUED, "prompt": "", "stage": "waiting for the GPU"}

    class FakeApi:
        API_VERSION = 1

        class Rejected(Exception):
            pass

        def capabilities(self):
            return {"api_version": 1, "enabled": True, "configured": True, "vision": True, "model": "/m/q.gguf", "reason": ""}

        def submit_minimax(self, prompt, **keywords):
            return "b" * 16

        def status(self, llm_id):
            return dict(written, position=0, elapsed=12.0, image_used="", image_ignored=[], system_override=False, cancelling=False)

        def subscribe(self, llm_id):
            return iter([{"event": "status", "stage": written["stage"]},
                         {"event": "chunk", "text": "the whole enhanced prompt, replayed"},
                         {"event": "done"}])

    enhance.use_api(FakeApi())
    enhance.set_enabled(True)
    try:
        job = outbox.submit(_request(), PAGE, model={"type": "minimax_h3_fl2va", "architecture": "minimax_h3_fl2va"})
        r.check("an enhanced press waits for its prompt", job["state"] == outbox.ENHANCING, job["state"])

        runtime = FakeRuntime()
        runtime.state = FakeRuntime.READY
        child = FakeChild(clock)
        monkey = []
        _install(monkey, runtime)
        try:
            control.use_transport(child)
            executor.step()
            r.check("the feed's stage text reaches the job, in the runtime's own words",
                    "GPU" in outbox.get(job["job_id"])["stage"], outbox.get(job["job_id"])["stage"])
            r.check("and the content-bearing events on it are never read into anything",
                    "enhanced prompt, replayed" not in json.dumps(outbox.get(job["job_id"])))

            written.update({"state": enhance.LLM_DONE, "prompt": "a rewritten prompt for the model"})
            executor.step()
            settled = outbox.get(job["job_id"])
            r.check("a finished enhancement moves the job past the enhancer",
                    settled["state"] in (outbox.ENHANCED, outbox.ENSURING_WANGP), settled["state"])
            r.check("with the written prompt persisted before the WanGP stage begins",
                    settled["request"]["prompt"] == "a rewritten prompt for the model", settled["request"]["prompt"])
            r.check("and the typed prompt is kept beside it", settled["enhance"]["prompt_original"] == PROMPT)

            for _ in range(8):
                executor.step()
            r.check("the WanGP stage runs with the written prompt",
                    child.submissions and child.submissions[0]["prompt"] == "a rewritten prompt for the model",
                    str(child.submissions)[:160])
        finally:
            control.use_transport(None)
            _restore(monkey)
    finally:
        enhance.use_api(None)
        enhance.set_enabled(False)


def preflight_checks(r: Results, clock) -> None:
    """Four refusals, told apart, none of them a cold runtime."""
    _setup(clock)

    class FakeApi:
        API_VERSION = 1

        def __init__(self):
            self.enabled = True
            self.configured = True
            self.vision = True

        def capabilities(self):
            return {"api_version": 1, "enabled": self.enabled, "configured": self.configured,
                    "vision": self.vision, "model": "/m/q.gguf", "reason": "because"}

    fake = FakeApi()
    enhance.use_api(fake)
    try:
        plan = {"slots": {}}
        r.check("a working install is startable", enhance.preflight(plan)[0] == "")
        fake.enabled = False
        r.check("LLM Studio switched off is a policy state with its own code",
                enhance.preflight(plan)[0] == errors.ENHANCE_SWITCHED_OFF)
        fake.enabled = True
        fake.configured = False
        r.check("no configured model is its own code, and nothing is downloaded",
                enhance.preflight(plan)[0] == errors.ENHANCE_NOT_CONFIGURED)
        fake.configured = True
        fake.vision = False
        r.check("a text-only model refuses a plan with a picture",
                enhance.preflight({"slots": {"first_frame": {}}})[0] == errors.ENHANCE_NO_VISION)
        r.check("and takes one without", enhance.preflight(plan)[0] == "")
        enhance.use_api(None)
        r.check("a missing extension is its own code, never 'switched off'",
                enhance.preflight(plan)[0] == errors.ENHANCE_EXTENSION_MISSING)
    finally:
        enhance.use_api(None)


def run() -> Results:
    r = Results("clipboard executor")
    clock = _Clock()
    admission_checks(r, clock)
    walkaway_checks(r, clock)
    progress_checks(r, clock)
    card_checks(r, clock)
    stuck_card_checks(r, clock)
    many_checks(r, clock)
    many_order_checks(r, clock)
    one_at_a_time_checks(r, clock)
    queue_view_checks(r, clock)
    input_lifetime_checks(r, clock)
    write_discipline_checks(r, clock)
    recovery_checks(r, clock)
    retention_checks(r, clock)
    session_switch_checks(r, clock)
    incapable_build_checks(r, clock)
    inheritance_toggle_checks(r, clock)
    failure_checks(r, clock)
    cancellation_checks(r, clock)
    event_checks(r, clock)
    event_loop_checks(r, clock)
    flush_attribution_checks(r, clock)
    press_freeze_checks(r, clock)
    press_check_checks(r, clock)
    form_state_checks(r, clock)
    privacy_checks(r, clock)
    migration_checks(r, clock)
    enhanced_checks(r, clock)
    preflight_checks(r, clock)
    outbox.reset_for_tests()
    executor.reset_for_tests()
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
