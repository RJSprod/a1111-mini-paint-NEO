"""Server-executed generation: into WanGP's own queue, not beside it.

THE ONE DECISION THIS FILE EXISTS TO MAKE, AND WHY IT IS NOT THE OBVIOUS ONE.

Wan2GP publishes a Python API whose session can be constructed with no Gradio
object at all. It is the obvious adapter for unattended work, it is the one a
first reading of the problem arrives at, and it is wrong - not slightly, and
not for a reason visible from its own documentation.

A session constructed that way allocates a private ``gen`` dict. Every
per-state guard in Wan2GP keys on the *shared* one: the generation arbiter,
the GPU-resource acquire, and - reachably, from a button a user can press -
the guard on Force Unload Models from RAM. A run in a private dict is
invisible to all of them. So a headless submission arriving during a WebUI
generation proceeds concurrently, against one card, one set of module
globals and one model cache that either side may free mid-inference; and a
user pressing Force Unload during an unattended run is not refused, because
the guard looks at a dict that says nothing is happening.

That hazard cannot be closed from the plugin. Checking a flag before
submitting closes exactly one of the two arrival orders, and the flag it
would check has four unconditional writers, no owner and no nesting count -
its headless clear runs outside the lock that guards the run, so it
under-reports even for two runs of the same kind. Nothing between a user's
Generate press and ``generate_media`` consults anything a plugin can own.

So this file does not build an exclusion. It submits the way Wan2GP's own
Deepy integration submits: leave the task in the shared queue and ask the one
process-wide service to look. The service holds a mutation lock, starts at
most one worker, and returns the existing worker rather than a second one -
and the worker drains the same list. Both arrival orders are then covered by
a gate that was already there and is already correct:

    user first, MiniPaint second  - no second worker starts; the running one
                                    drains our task from the same list
    MiniPaint first, user second  - the user's own chain reaches the same
                                    ``start_generation`` and observes the
                                    existing worker

There is no new lock, no new flag, nothing to release on cancel, and nothing
upstream to change. The dividend is larger than the exclusion: because the
task runs on the shared ``gen`` dict, an unattended job is visible in the
WanGP tab's queue, shows in its progress display, is cancellable there, and
every guard keyed on that dict - Force Unload included - starts protecting it
for free.

Three things this file is careful about, each of which is a real defect in
the path it uses rather than a precaution:

*   **The stranded-task window.** The worker clears itself only after its
    finally block has finalised, synced and unloaded - which can take
    seconds - and during that window ``start_generation`` returns a dying
    worker whose drain loop has already exited. A task landing there is
    merged and never run. So a submission that sits in the queue with no
    worker and no generation in progress is re-triggered, boundedly and
    idempotently, and a task that cannot be got moving is reported rather
    than left pending forever.

*   **Append, never splice.** The wrapper Wan2GP offers plugins forces
    priority and splices at index 1, ahead of everything the user has
    queued. That satisfies the letter of "never pre-empt the user" while
    inverting it. Unattended work goes on the end.

*   **Only signals that cannot go stale.** Queue membership, the service's
    worker handle, and ``gen["in_progress"]``. Never
    ``main_process_running`` - it is set one line before a call that can
    raise and cleared two branches later, so one exception leaks it True for
    the life of the process and anything gated on it waits forever.

Nothing here blocks a caller: ``service.command`` starts a detached worker
and returns, the ledger write is a rename, and the tracking is one daemon
thread shared by every open execution.
"""

from __future__ import annotations

import math
import numbers
import os
import threading
import time
import typing

try:
    from . import admission, compatibility, handoff, protocol, scrub
except ImportError:  # pragma: no cover - depends on how WanGP imports plugins
    import admission  # type: ignore[no-redef]
    import compatibility  # type: ignore[no-redef]
    import handoff  # type: ignore[no-redef]
    import protocol  # type: ignore[no-redef]
    import scrub  # type: ignore[no-redef]


#: How often the tracker looks at the shared queue. Seconds, never
#: sub-second: this is somebody else's data structure and reading it in a
#: tight loop buys nothing but contention.
TICK_SECONDS = 0.5

#: How long a submission may sit in the queue with no worker and no
#: generation before it counts as stranded rather than as merely queued.
#: Longer than the finally block's unload takes on any install seen so far,
#: and short enough that a user is not left looking at a job that will never
#: move.
STRANDED_GRACE_SECONDS = 4.0
#: How many times the service is asked again before the task is reported
#: stranded. Each re-trigger is idempotent - it sets no inline queue, so a
#: non-empty queue is left exactly as it is and only the worker is started.
STRANDED_RETRIES = 5

#: How long a submission may fail to appear in the queue at all before it is
#: treated as refused. The merge happens on the service's own thread, so a
#: moment's absence is normal and a minute's absence is not.
MERGE_GRACE_SECONDS = 60.0

#: What a completed task's outputs are looked for under, in the shared
#: record. The first that is a list of strings wins.
OUTPUT_KEYS: typing.Tuple[str, ...] = ("file_list", "files", "output_files", "generated_files")


#: What WanGP's console says before its own lines for a check at the press, so
#: they are never read as a task being loaded.
CHECK_LOG_PREFIX = "[minipaint check]"


def _steps(value: typing.Any) -> typing.Optional[int]:
    """A whole number WanGP could mean as a step or a count of them, else None."""
    if isinstance(value, bool) or not isinstance(value, numbers.Integral):
        return None
    value = int(value)
    return value if value >= 0 else None


def _status_line(value: typing.Any) -> str:
    """WanGP's status words as one short line, with nothing of the user's in it."""
    if not isinstance(value, str) or not value.strip():
        return ""
    return " ".join(scrub.line(value, 0).split())[: protocol.PROGRESS_TEXT_MAX].strip()


def read_progress_args(args: typing.Any) -> typing.Tuple[
        typing.Optional[int], typing.Optional[int], typing.Optional[float], str]:
    """WanGP's ``progress_args`` as ``(step, steps, fraction, text)``. Never raises.

    The shape is remembered, not checked (``compatibility.PROGRESS_KEYS``):
    ``[(step, total), status text, ...]``, where a share done may stand in the
    pair's place. A pair is two whole numbers, neither negative and the total
    above zero; a share is a number with a fraction part, in [0, 1]. Anything
    else in that place is no steps, and anything but a string after it is no
    text: what WanGP did not say in a shape this knows is not guessed at.
    """
    try:
        if not isinstance(args, (list, tuple)) or not args:
            return None, None, None, ""
        head = args[0]
        step = steps = fraction = None
        if isinstance(head, (list, tuple)) and len(head) == 2 and _steps(head[0]) is not None and _steps(head[1]):
            step, steps = _steps(head[0]), _steps(head[1])
            fraction = min(step / steps, 1.0)
        elif (isinstance(head, numbers.Real) and not isinstance(head, numbers.Integral)
              and math.isfinite(float(head)) and 0.0 <= float(head) <= 1.0):
            fraction = float(head)
        return step, steps, fraction, _status_line(args[1]) if len(args) > 1 else ""
    except Exception:
        return None, None, None, ""


#: The picture slots a task's settings carry, for a WanGP whose loader cannot
#: say which settings hold paths (its own ``ATTACHMENT_KEYS``' image half).
PICTURE_KEYS: typing.Tuple[str, ...] = ("image_start", "image_end", "image_refs", "image_guide", "image_mask")


class ExecutionError(Exception):
    """A refusal with a control-plane code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = str(detail or "")
        super().__init__(f"{code}: {self.detail}" if self.detail else code)


class Executor:
    """One per child. Owns the tracker thread and nothing else.

    Deliberately holds no session, no model and no queue of its own: the
    queue is WanGP's, the model is WanGP's, and the only state here is what
    has been seen about each open execution since it was submitted.
    """

    def __init__(
        self,
        compat: "compatibility.Compatibility",
        book: typing.Any,
        environ: typing.Optional[typing.Mapping[str, str]] = None,
        clock: typing.Callable[[], float] = time.time,
        note: typing.Optional[typing.Callable[[str], None]] = None,
    ) -> None:
        self.compat = compat
        self.ledger = book
        self.environ = environ
        self._clock = clock
        self._note = note or (lambda _text: None)
        self._lock = threading.RLock()
        #: What has been observed about each open execution, keyed by id:
        #: when it was submitted, whether it has ever been seen in the queue,
        #: and how many times it has been re-triggered.
        self._watched: typing.Dict[str, dict] = {}
        self._thread: typing.Optional[threading.Thread] = None
        self._wake = threading.Event()
        self._stopping = False

    # -- readiness -----------------------------------------------------------

    def service(self) -> typing.Any:
        return self.compat.service()

    def available(self) -> typing.Tuple[bool, str]:
        """Whether a job can be submitted right now, and why not.

        READY on the Forge side is a liveness and transport fact. It says the
        process answered an HTTP request; it does not say the bridge is on
        the page, that the arbiter resolved, or that a settings base can be
        composed. Those are this process's to answer, and the executor
        answers them here so that nothing upstream treats a running process
        as an admission.
        """
        if self.ledger is None:
            return False, protocol.CONTROL_UNAVAILABLE
        if self.service() is None:
            return False, protocol.SERVICE_UNAVAILABLE
        if self.compat.shared_gen() is None:
            return False, protocol.SERVICE_UNAVAILABLE
        return True, ""

    # -- submission ----------------------------------------------------------

    def submit(self, request: typing.Mapping[str, typing.Any]) -> dict:
        """One server-executed generation. Returns the ledger record.

        Idempotent by execution id, which is the whole of B8: a repeated
        submission is answered from the record, whatever state that record is
        in, and never by asking WanGP again. WanGP itself offers no
        deduplication - the same ``client_id`` twice starts two generations -
        so this is the only place the guarantee can live.
        """
        execution_id = request["execution_id"]
        existing = self.ledger.get(execution_id) if self.ledger is not None else None
        if existing is not None:
            self._note(f"execute {execution_id[:8]}: already submitted; answering from the ledger ({existing['state']})")
            return existing

        ok, code = self.available()
        if not ok:
            raise ExecutionError(code, "server execution is not available in this WanGP")

        service = self.service()
        gen = self.compat.shared_gen(service)
        settings = self._prepare(request)
        residency = self.compat.residency_key(settings, request.get("model_type", ""))
        if not isinstance(gen, dict):
            raise ExecutionError(protocol.SERVICE_UNAVAILABLE, "the shared generation record could not be read")
        admit = self.compat.service_entry(service, compatibility.SERVICE_ADMIT)

        # WanGP's inline slot holds one submission until WanGP loads it, so it
        # is used the way WanGP's own API sessions use it: under their lock,
        # and only once it is empty (``compatibility.INLINE_QUEUE_LOCK_NAME``).
        with self.compat.inline_queue_lock():
            # THE SLOT BEFORE THE RECORD. A slot still holding a submission
            # WanGP has not loaded is refused as busy, and refused before
            # anything is written here: a record is what answers a repeated
            # submission, so a refusal that left one would turn Forge's retry
            # into a reading of "failed". With the admitter the slot empties
            # as each submission is admitted, so a full one is somebody else
            # in the middle of theirs and is waited for, as WanGP waits for
            # it; behind the old command it can stay full for a whole
            # generation, and is not waited on at all.
            wait = compatibility.INLINE_SLOT_TIMEOUT_SECONDS if admit is not None else 0.0
            if not self._slot_free(gen, wait):
                self._note(f"execute {execution_id[:8]}: WanGP's inline queue slot is still full; refused as busy")
                raise ExecutionError(compatibility.QUEUE_BUSY,
                                     "WanGP has not yet taken the previous submission from its inline queue")

            # BEFORE the submission, and flushed. A record with no outcome is
            # an honest "we asked and cannot prove what happened"; no record
            # at all is a submission that looks new and generates a second
            # time.
            record = self.ledger.reserve(execution_id, model_type=request.get("model_type", ""), residency_key=residency)

            try:
                self._enqueue(service, gen, settings, execution_id, admit)
            except ExecutionError:
                self.ledger.update(execution_id, state=protocol.EXEC_FAILED, code=protocol.EXECUTION_REFUSED,
                                   message="WanGP would not take the task", stage="")
                raise
            except Exception as error:
                self.ledger.update(execution_id, state=protocol.EXEC_FAILED, code=protocol.EXECUTION_REFUSED,
                                   message=f"{type(error).__name__}", stage="")
                raise ExecutionError(protocol.EXECUTION_REFUSED, f"{type(error).__name__}: {error}")

        submitted_at = float(self._clock())
        with self._lock:
            self._watched[execution_id] = {
                "submitted_at": submitted_at,
                "seen_queued": False,
                "retries": 0,
                "idle_since": 0.0,
                "priority": bool(request.get("priority")),
                # Bridge 1.19.0: what this task's files are told apart from.
                # Everything WanGP's gallery lists now is somebody else's, and
                # once the task is seen at the head of a running loop only
                # what appears from then on is its own (see ``_tick``).
                "since": submitted_at,
                "before": self._listed(gen),
                "started": False,
            }
        self._ensure_tracker()
        self._note(
            f"execute {execution_id[:8]}: {len(settings)} setting(s) into WanGP's own queue "
            f"(appended); residency {residency or 'unknown'}"
        )
        return self.ledger.get(execution_id) or record

    # -- the check at the press (bridge 1.16.0) --------------------------------

    def validate(self, request: typing.Mapping[str, typing.Any]) -> dict:
        """Would WanGP take this job? Its own check, over the job exactly as
        ``submit`` would queue it - with nothing queued and nothing recorded.

        WHY THIS EXISTS.

        WanGP checks a task only when its queue loader unpacks it
        (``load_queue_action`` -> ``_parse_task_manifest`` ->
        ``validate_task``), on an event of its own after ``submit`` has
        returned, and a task that fails is skipped: the reason goes into
        ``gen["queue_errors"]`` under the task's client id and into a toast on
        whatever page ran the load. So a job whose settings WanGP would not
        generate with was submitted, never reached the queue, and was called
        refused a minute later in none of WanGP's words. Asked for: "if the
        settings are invalid, and prevents generation, I would like those to
        get an error when adding to queue or press auto."

        So the loader's steps for one task are taken here, on a copy of the
        task ``submit`` would build: the model type (``_extract_model_type``),
        the pictures opened as images (``_load_task_attachments`` - the check
        reads images, never paths), then ``validate_task``. What ``submit``
        would refuse before WanGP saw it - a picture gone, a model this WanGP
        does not have - is refused here too. A WanGP without the check, or
        without the loader step a picture needs, is ``checked: False``, and
        the press goes ahead as it always did. An exception WanGP raises in
        those steps is the loader's own failure ("Inline queue validation
        failed"), so it is a verdict, not a reason to give up.
        """
        host = self.compat.host
        validator = host.read_global("validate_task")
        if not callable(validator):
            return {"ok": True, "checked": False, "valid": False, "error": "",
                    "diagnosis": "this WanGP has no validate_task to ask"}
        try:
            settings = self._prepare(request, quiet=True)
        except ExecutionError as error:
            return {"ok": True, "checked": True, "valid": False,
                    "error": scrub.line(error.detail or error.code, protocol.VALIDATION_ERROR_MAX)}
        params = dict(settings)
        params.pop(compatibility.PLUGIN_DATA_KEY, None)
        task: typing.Dict[str, typing.Any] = {"id": 0, "params": params, compatibility.PLUGIN_DATA_KEY: {}}
        extract = host.read_global("_extract_model_type")
        has_paths = host.read_global("_task_has_path_attachments")
        loader = host.read_global("_load_task_attachments")
        try:
            state = self.compat.shared_state(self.service())
            pictures = bool(has_paths(params)) if callable(has_paths) else any(
                isinstance(params.get(key), (str, list)) and params.get(key) for key in PICTURE_KEYS)
        except Exception as error:
            return {"ok": True, "checked": False, "valid": False, "error": "",
                    "diagnosis": f"the check could not be set up ({type(error).__name__})"}
        if pictures and not callable(loader):
            return {"ok": True, "checked": False, "valid": False, "error": "",
                    "diagnosis": "this WanGP has no _load_task_attachments to open the pictures with"}
        try:
            if callable(extract):
                _model_type, error = extract(params, state, CHECK_LOG_PREFIX)
                if error:
                    return self._refused(error)
            params["state"] = state
            if pictures:
                loader(params, "", None, CHECK_LOG_PREFIX)
            validated, error = validator(task, state)
        except Exception as error:
            return self._refused(f"WanGP's own check of these settings failed: {type(error).__name__}: {error}")
        if validated is None:
            return self._refused(error or "")
        return {"ok": True, "checked": True, "valid": True, "error": ""}

    @staticmethod
    def _refused(error: typing.Any) -> dict:
        said = scrub.line(str(error or "").strip() or "WanGP's check refused the task", protocol.VALIDATION_ERROR_MAX)
        return {"ok": True, "checked": True, "valid": False, "error": said}

    def _prepare(self, request: typing.Mapping[str, typing.Any], quiet: bool = False) -> typing.Dict[str, typing.Any]:
        """The composed base, with this job's own prompt, media and id on it.

        Everything the request does not own is the user's configuration and
        is carried through untouched. What the request owns is exactly three
        things, and the third is the one nobody thinks of: the settings a
        compose returns carry the *composing page's* ``client_id``, and an
        adapter that did not overwrite it would have WanGP route this job's
        artifacts to somebody else's request.
        """
        settings = dict(request["settings"])
        prompt = request.get("prompt")
        if prompt is not None:
            key = self.compat.settings_key(compatibility.PROMPT) or "prompt"
            settings[key] = prompt
        media = self._resolve_media(request.get("media") or {})
        switched = self.compat.apply_media_to_settings(settings, media)
        if switched and not quiet:
            self._note(f"execute {request['execution_id'][:8]}: switched on {', '.join(switched)}")
        client_key = self.compat.settings_key(compatibility.CLIENT_ID) or "client_id"
        settings[client_key] = request["execution_id"]
        model_type = request.get("model_type") or ""
        if model_type:
            self._require_model(model_type)
            settings["model_type"] = model_type
        if not settings.get("model_type"):
            # Refused here rather than handed over. Wan2GP's queue unpacker
            # requires it and SKIPS a task without it - printing a line and
            # carrying on - so a task that reached the queue this way was
            # never a task at all, and the job that owned it waited forever
            # for a generation nobody was ever going to run. A refusal with a
            # code is the difference between a bug you can see and a hang.
            raise ExecutionError(
                protocol.MODEL_UNAVAILABLE,
                "the composed settings name no model, and WanGP's queue would skip the task",
            )
        return settings

    def _resolve_media(self, media: typing.Mapping[str, typing.Any]) -> typing.Dict[str, typing.List[str]]:
        """Handoff ids into paths this child may read. Ids in, paths out.

        The resolution happens here and nowhere else, which is what keeps the
        promise that no browser ever supplies a filesystem path: Forge writes
        the pixels into the handoff root both processes share and names them,
        and this proves each name is a plain file under that root before it
        becomes a string WanGP will open.
        """
        out: typing.Dict[str, typing.List[str]] = {}
        for slot in protocol.EXEC_SLOTS:
            supplied = media.get(slot)
            if not supplied:
                continue
            ids = list(supplied) if isinstance(supplied, (list, tuple)) else [supplied]
            paths: typing.List[str] = []
            for handoff_id in ids:
                try:
                    paths.append(str(handoff.resolve(handoff_id, self.environ)))
                except Exception as error:
                    raise ExecutionError(compatibility.HANDOFF_NOT_FOUND, f"{str(handoff_id)[:8]}: {error}")
            out[slot] = paths
        return out

    def _require_model(self, model_type: str) -> None:
        """Refuse a snapshot whose model this WanGP no longer has.

        The job names the model it was composed for and runs against that one
        or none. It is never quietly run against whatever model a user
        selected in the WanGP tab afterwards - that is a different
        generation, and the person who pressed the button would have no way
        of knowing it happened.
        """
        getter = self.compat.host.read_global("get_model_def")
        if not callable(getter):
            return
        try:
            definition = getter(model_type)
        except Exception:
            return
        if definition is None or definition is False:
            raise ExecutionError(protocol.MODEL_UNAVAILABLE, f"{model_type[:60]} is not a model this WanGP has")

    def _slot_free(self, gen: typing.Mapping[str, typing.Any], wait: float) -> bool:
        """Whether WanGP's inline slot is empty, waiting up to ``wait`` seconds
        for it to empty - the caller holds the inline lock, so nothing of the
        bridge's can fill it meanwhile, and only WanGP's loader empties it."""
        deadline = time.monotonic() + max(0.0, float(wait))
        while gen.get(compatibility.INLINE_QUEUE_KEY) is not None:
            if time.monotonic() >= deadline:
                return False
            time.sleep(compatibility.INLINE_SLOT_POLL_SECONDS)
        return True

    def _enqueue(
        self,
        service: typing.Any,
        gen: typing.Any,
        settings: typing.Mapping[str, typing.Any],
        execution_id: str,
        admit: typing.Optional[typing.Callable[[], typing.Any]] = None,
    ) -> None:
        """Leave the task where the one worker will find it, and have it taken.

        Two statements, and they are Wan2GP's own: the inline slot the queue
        loader reads, and the call that takes it. Where the service has its
        admitter (Wan2GP from 2026-10-26) that is the call: the loader runs
        there and then, the task is in WanGP's queue when this returns -
        behind a generation already running, if there is one, exactly as a
        Deepy or MCP submission joins it - and a worker is started if none is
        running. Otherwise it is the command, which returns at once and
        spawns a worker of the service's own; behind a run that command
        itself started, its loader waits for that run to end. Either way no
        handler thread here waits on a generation. The caller holds the
        inline lock and has made sure the slot is empty.
        """
        if not isinstance(gen, dict):
            raise ExecutionError(protocol.SERVICE_UNAVAILABLE, "the shared generation record could not be read")
        # A LIST, and that is the whole of it.
        #
        # Wan2GP's loader wraps the inline slot itself when it finds a dict:
        # ``newly_loaded_queue = [{"id": 0, "params": newly_loaded_queue}]``.
        # Handing it a dict that was already ``{"id": …, "params": …}`` got
        # that wrapped a second time, so the manifest's ``params`` was
        # ``{"id": 0, "params": {…}}`` - a mapping with no ``model_type`` in
        # it, one level above the settings. Wan2GP then said exactly that
        # ("Settings must contain 'model_type'"), skipped the task, and the
        # job sat in WanGP's queue forever having never been a task at all.
        #
        # A list is passed through as the manifest verbatim, so this is the
        # shape the parser actually reads: one entry, its params the settings.
        #
        # ``plugin_data`` is a SIBLING OF params, never a member of it, and
        # the difference is a crash rather than a stray value. Wan2GP's
        # worker filters params down to the arguments ``generate_media``
        # names and splats them - and ``plugin_data`` is one of those names,
        # so a copy left inside params survives the filter and is passed a
        # second time beside the one the worker pops off the task:
        #
        #     plugin_data = task.pop('plugin_data', {})
        #     generate_media(task, send_cmd, plugin_data=plugin_data, **filtered_params)
        #     TypeError: generate_media() got multiple values for keyword argument 'plugin_data'
        #
        # Nothing here puts it there. The composed base is whatever the user
        # last committed for the model, and Wan2GP's own recorder pops the
        # key before it stores that - but another plugin capturing the form
        # for its own purposes may record it with the key still on, and then
        # every bridge job on that install dies before its first frame. So
        # the entry is built the way Wan2GP builds its own (``add_video_task``
        # pops it out of the inputs and writes it beside them), which both
        # removes the collision and carries the plugin's data through to the
        # generation instead of dropping it on the floor.
        params = dict(settings)
        plugin_data = params.pop(compatibility.PLUGIN_DATA_KEY, None)
        entry: typing.Dict[str, typing.Any] = {
            "id": 0,
            "params": params,
            compatibility.PLUGIN_DATA_KEY: plugin_data if isinstance(plugin_data, dict) else {},
        }
        slot = [entry]
        gen[compatibility.INLINE_QUEUE_KEY] = slot
        try:
            if admit is not None:
                admit()
            else:
                service.command(compatibility.LOAD_QUEUE_COMMAND, {"client_id": execution_id})
        except Exception as error:
            # Only our own entry is taken back out: by the time a call
            # raises, the loader may have taken it, and the slot may hold
            # somebody else's.
            if gen.get(compatibility.INLINE_QUEUE_KEY) is slot:
                gen.pop(compatibility.INLINE_QUEUE_KEY, None)
            raise ExecutionError(protocol.EXECUTION_REFUSED, f"{type(error).__name__}: {error}")

    def _retrigger(self, service: typing.Any, execution_id: str) -> bool:
        """Ask the service to look again, without offering it anything new.

        WITHOUT the inline slot, which is what makes it idempotent: a worker
        is started if none is running and the queue holds something, and a
        non-empty queue is left exactly as it is. Setting the slot again
        would merge a second copy of the task. ``start_generation`` where the
        service has it, which is all the command's way in did besides
        running the loader over an empty slot - and that loader, given no
        slot and no file, writes a warning to WanGP's console every time.
        """
        start = self.compat.service_entry(service, compatibility.SERVICE_START)
        try:
            if start is not None:
                start()
            else:
                service.command(compatibility.LOAD_QUEUE_COMMAND, {"client_id": execution_id})
            return True
        except Exception as error:
            self._note(f"execute {execution_id[:8]}: re-trigger refused ({type(error).__name__})")
            return False

    # -- cancellation --------------------------------------------------------

    def cancel(self, execution_id: str) -> dict:
        """Stop one of ours, and never disturb anything that is not.

        A task still waiting is removed from the shared queue, which is the
        same thing removing it in the WanGP tab would do. A task that is
        already generating is aborted through WanGP's own abort, which is
        cooperative and is the control a user would press - and only when the
        task at the head is *ours*, because aborting somebody else's run to
        cancel our own queued job is the pre-emption this whole design
        refuses.
        """
        record = self.ledger.get(execution_id) if self.ledger is not None else None
        if record is None:
            raise ExecutionError(protocol.QUEUE_CODE_REQUEST_INVALID, f"no record for {str(execution_id)[:8]}")
        if record["state"] in protocol.EXEC_TERMINAL:
            return record
        service = self.service()
        gen = self.compat.shared_gen(service)
        position = admission.task_position(gen, execution_id)
        running = position == 0 and admission.generating(gen)
        if position is not None and not running and isinstance(gen, dict):
            queue = gen.get(compatibility.GEN_QUEUE_KEY)
            if isinstance(queue, list):
                for index in range(len(queue) - 1, -1, -1):
                    task = queue[index]
                    params = task.get("params") if isinstance(task, dict) else None
                    client = params.get("client_id") if isinstance(params, dict) else (task.get("client_id") if isinstance(task, dict) else None)
                    if client == execution_id and index > 0:
                        del queue[index]
        elif running:
            self._abort(service)
        with self._lock:
            seen = self._watched.pop(execution_id, None)
        if seen:
            self._progress_unsaid(execution_id, seen)
        updated = self.ledger.update(
            execution_id,
            state=protocol.EXEC_CANCELLED,
            stage="cancelled from MiniPaint",
            code="",
            message="",
        )
        self._note(f"execute {execution_id[:8]}: cancelled ({'while generating' if running else 'while waiting'})")
        return updated or record

    def _abort(self, service: typing.Any) -> None:
        """WanGP's own abort, through whichever name this build has for it."""
        for name in ("abort", "abort_generation", "request_abort"):
            method = getattr(service, name, None)
            if callable(method):
                try:
                    method()
                    return
                except Exception:
                    continue
        aborter = self.compat.host.read_global("abort_generation")
        if callable(aborter):
            try:
                aborter()
            except Exception:
                pass

    # -- tracking ------------------------------------------------------------

    def status(self, execution_ids: typing.Sequence[str]) -> typing.Dict[str, dict]:
        """Where each of these is, from the ledger, refreshed against the queue."""
        self._tick()
        out: typing.Dict[str, dict] = {}
        for execution_id in execution_ids:
            found = self.ledger.get(execution_id) if self.ledger is not None else None
            out[execution_id] = found or protocol.normalize_execution_record(
                {"execution_id": execution_id, "state": protocol.EXEC_UNKNOWN, "code": protocol.EXECUTION_UNKNOWN,
                 "message": "no record of that submission"}
            )
        return out

    def _ensure_tracker(self) -> None:
        with self._lock:
            thread = self._thread
            if thread is not None and thread.is_alive():
                self._wake.set()
                return
            self._stopping = False
            thread = threading.Thread(target=self._track_loop, name="minipaint-bridge-executions", daemon=True)
            self._thread = thread
        thread.start()

    def stop(self) -> None:
        """Let the tracker end. The child is going away; nothing is aborted."""
        with self._lock:
            self._stopping = True
        self._wake.set()

    def _track_loop(self) -> None:
        try:
            while True:
                self._wake.wait(TICK_SECONDS)
                self._wake.clear()
                with self._lock:
                    if self._stopping:
                        return
                    if not self._watched:
                        self._thread = None
                        return
                try:
                    self._tick()
                except Exception as error:  # pragma: no cover - a tracker that dies is a note
                    self._note(f"the execution tracker stumbled ({type(error).__name__}); it keeps going")
        finally:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._thread = None

    def _tick(self) -> None:
        """One pass over every open execution. The whole of the tracking."""
        with self._lock:
            watching = dict(self._watched)
        if not watching:
            return
        service = self.service()
        gen = self.compat.shared_gen(service)
        worker = self.compat.service_generation_running(service)
        in_progress = admission.generating(gen)
        depth = admission.queue_length(gen)
        now = float(self._clock())
        # What WanGP's gallery lists right now, read once a pass for every
        # task watched: see "which files are this task's" below.
        listed = self._listed(gen)

        for execution_id, seen in watching.items():
            record = self.ledger.get(execution_id) if self.ledger is not None else None
            if record is None or record["state"] in protocol.EXEC_TERMINAL:
                self._progress_unsaid(execution_id, seen)
                with self._lock:
                    self._watched.pop(execution_id, None)
                continue
            position = admission.task_position(gen, execution_id)

            if position is not None:
                seen["seen_queued"] = True
                running = position == 0 and bool(in_progress)
                # WHICH FILES ARE THIS TASK'S (bridge 1.19.0). WanGP runs one
                # task at a time, so what its gallery gains between the moment
                # a task is at the head of a running loop and the moment it
                # leaves the queue is that task's. Counted from the submission
                # instead, as before 1.19.0, a task queued behind others
                # claimed every video they made while it waited - right only
                # while Forge kept one of its jobs in WanGP's queue at a time,
                # which it no longer does. So while the task waits, the gallery
                # as it stands is "not this task's" and the clock moves with
                # it; the first pass that sees it running fixes both, and
                # nothing after that moves them.
                if not seen.get("started"):
                    seen["since"] = now
                    seen["before"] = listed
                    seen["started"] = running
                    if running:
                        # What WanGP's progress keys hold as the task starts is
                        # the task before's last word, or nothing: see
                        # ``_progress``, which counts none of it until it moves.
                        seen["progress_held"] = self._progress_values(gen)
                self.ledger.update(
                    execution_id,
                    state=protocol.EXEC_RUNNING if running else protocol.EXEC_QUEUED,
                    stage="generating" if running else "waiting in WanGP's queue",
                    position=position,
                    queue_depth=depth,
                    # Bridge 1.22.0: how far it has got, while it runs and only
                    # then. A task waiting in WanGP's queue has no progress.
                    progress=self._progress(execution_id, seen, gen, now) if running else None,
                )
                if running or worker:
                    seen["idle_since"] = 0.0
                else:
                    # The stranded window: our task is in the queue, no
                    # worker exists and nothing is generating. It is normal
                    # for a fraction of a second and is a lost job after
                    # that, so it is given a grace and then re-triggered.
                    if not seen["idle_since"]:
                        seen["idle_since"] = now
                    elif now - seen["idle_since"] > STRANDED_GRACE_SECONDS:
                        seen["idle_since"] = now
                        seen["retries"] += 1
                        if seen["retries"] > STRANDED_RETRIES:
                            self._progress_unsaid(execution_id, seen)
                            self.ledger.update(
                                execution_id,
                                state=protocol.EXEC_FAILED,
                                code=protocol.EXECUTION_REFUSED,
                                message="the task reached WanGP's queue but nothing started it",
                                stage="",
                            )
                            self._note(f"execute {execution_id[:8]}: stranded in the queue after {STRANDED_RETRIES} attempts")
                            with self._lock:
                                self._watched.pop(execution_id, None)
                            continue
                        self._note(f"execute {execution_id[:8]}: queued with no worker; asking the service again ({seen['retries']})")
                        self._retrigger(service, execution_id)
            elif seen["seen_queued"]:
                # It was in the queue and is not now: the worker drained it.
                # WanGP removes a finished task, so absence after presence is
                # completion - unless it recorded a refusal against the id,
                # which is the one piece of correlated evidence there is.
                self._progress_unsaid(execution_id, seen)
                if admission.refusal_evidence(gen, execution_id):
                    self._declined(execution_id, gen)
                else:
                    files = self._outputs(gen, float(seen.get("since") or seen["submitted_at"]),
                                          seen.get("before") or ())
                    self.ledger.update(execution_id, state=protocol.EXEC_DONE, stage="",
                                       generated_files=files, position=None, queue_depth=depth)
                    self._note(f"execute {execution_id[:8]}: finished with {len(files)} file(s)")
                with self._lock:
                    self._watched.pop(execution_id, None)
            elif admission.refusal_evidence(gen, execution_id):
                # Never queued, and WanGP said why: its loader checked the task
                # and skipped it, recording the reason under the client id.
                # Said now and in its words, rather than as a task that never
                # arrived once the grace below had run out.
                self._declined(execution_id, gen)
                with self._lock:
                    self._watched.pop(execution_id, None)
            elif now - float(seen["submitted_at"]) > MERGE_GRACE_SECONDS:
                # Never seen in the queue at all. The merge runs on the
                # service's own thread, so a moment's absence is ordinary and
                # a minute's absence means it was refused before it got there.
                self.ledger.update(execution_id, state=protocol.EXEC_FAILED,
                                   code=protocol.EXECUTION_REFUSED,
                                   message="the task never reached WanGP's queue", stage="")
                self._note(f"execute {execution_id[:8]}: never appeared in the queue; refused")
                with self._lock:
                    self._watched.pop(execution_id, None)

        with self._lock:
            for execution_id, seen in watching.items():
                if execution_id in self._watched:
                    self._watched[execution_id] = seen

    # -- a running task's progress (bridge 1.22.0) ---------------------------

    @staticmethod
    def _progress_values(gen: typing.Any) -> dict:
        """What each of WanGP's progress keys holds now, as the very objects."""
        if not isinstance(gen, dict):
            return {}
        return {key: gen.get(key) for key in compatibility.PROGRESS_KEYS}

    def _progress(self, execution_id: str, seen: dict, gen: typing.Any, now: float) -> dict:
        """How far the running task has got, as its ledger record carries it.

        Read off WanGP's shared state once a pass (``compatibility.PROGRESS_KEYS``,
        remembered from WanGP, never checked against its source). A key still
        holding the very object it held when this task was first seen running
        is the task before's last word - or nothing - and counts once it has
        moved. What was last read is kept: WanGP's own page may take a value
        away once it has drawn it, and the bar should not fall back to nothing
        between two steps. ``elapsed`` runs from the first pass that saw the
        task running (``seen["since"]``).

        WanGP's console hears once, the first time WanGP reports steps (or only
        a share), which keys it wrote: names, never a value, because a status
        line is WanGP's words and may quote what it was given.
        """
        try:
            held = seen.setdefault("progress_held", {})
            values = {}
            for key, value in self._progress_values(gen).items():
                if key in held:
                    if value is held[key]:
                        continue
                    del held[key]
                values[key] = value
            wrote = seen.setdefault("progress_keys", set())
            wrote.update(key for key, value in values.items()
                         if value is not None and not (isinstance(value, str) and not value.strip()))
            step, steps, fraction, text = read_progress_args(values.get(compatibility.PROGRESS_ARGS_KEY))
            if step is not None or fraction is not None:
                seen["progress_last"] = (step, steps, fraction)
                if not seen.get("progress_said"):
                    seen["progress_said"] = True
                    said = "steps" if steps else "a share done, no steps"
                    keys = ", ".join(key for key in compatibility.PROGRESS_KEYS if key in wrote)
                    self._note(f"progress: {execution_id[:8]} WanGP reports {said} ({keys})")
            text = (text or _status_line(values.get(compatibility.PROGRESS_STATUS_KEY))
                    or _status_line(values.get(compatibility.GEN_STATUS_KEY)))
            if text:
                seen["progress_text"] = text
        except Exception:
            # WanGP's state is somebody else's: a reading that fails is a pass
            # with nothing new, never a tick that stops.
            pass
        step, steps, fraction = seen.get("progress_last") or (None, None, None)
        return {"step": step, "steps": steps, "fraction": fraction, "text": seen.get("progress_text", ""),
                "elapsed": max(0.0, now - float(seen.get("since") or now))}

    def _progress_unsaid(self, execution_id: str, seen: dict) -> None:
        """A task stopped running before WanGP said how far it had got: once."""
        if not seen.get("started") or seen.get("progress_said"):
            return
        seen["progress_said"] = True
        wrote = seen.get("progress_keys") or set()
        keys = ", ".join(key for key in compatibility.PROGRESS_KEYS if key in wrote)
        self._note(f"progress: {execution_id[:8]} WanGP reported no steps "
                   f"({keys or 'none of ' + ', '.join(compatibility.PROGRESS_KEYS)}); elapsed time only")

    def _declined(self, execution_id: str, gen: typing.Any) -> None:
        """WanGP refused this task: the job fails with WanGP's own reason."""
        reason = scrub.line(admission.refusal_reason(gen, execution_id), protocol.VALIDATION_ERROR_MAX)
        self.ledger.update(execution_id, state=protocol.EXEC_FAILED,
                           code=compatibility.WANGP_VALIDATION_REFUSED,
                           message=f"WanGP declined the task: {reason}" if reason else "WanGP declined the task", stage="")
        # WanGP's reason goes to the job, not to this line: a sentence about a
        # prompt template can quote the prompt.
        self._note(f"execute {execution_id[:8]}: WanGP declined it")

    @staticmethod
    def _gallery(gen: typing.Any) -> typing.Iterator[typing.Tuple[str, typing.List[str]]]:
        """Each output list WanGP's record holds, by key, as the paths in it."""
        if not isinstance(gen, dict):
            return
        for key in OUTPUT_KEYS:
            listed = gen.get(key)
            if not isinstance(listed, (list, tuple)):
                continue
            paths = []
            for item in listed:
                path = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
                if isinstance(path, str) and path:
                    paths.append(path)
            yield key, paths

    def _listed(self, gen: typing.Any) -> typing.FrozenSet[str]:
        """Every file WanGP's gallery lists right now, absolute: none of them
        is a task's own that has not started yet. Never fatal."""
        try:
            return frozenset(os.path.abspath(path) for _key, paths in self._gallery(gen) for path in paths)
        except Exception:
            return frozenset()

    def _outputs(self, gen: typing.Any, since: float,
                 before: typing.Iterable[str] = ()) -> typing.List[str]:
        """The files this generation produced, as far as the record will say.

        Filtered by modification time rather than trusted wholesale: the
        shared list is WanGP's gallery and holds everything the session has
        ever made, so a job's own output is the part of it that appeared
        after the job started (``since``, see ``_tick``) - and that WanGP's
        gallery did not already list then (``before``): WanGP writes the
        task ahead's video moments before it starts the next one, closer than
        any clock tolerance. A build whose record cannot be read
        returns nothing, and the job is still a success - an empty list with
        the reason beside it is honest, and inventing paths is not.

        ABSOLUTE, BECAUSE THESE PATHS LEAVE THE PROCESS THAT CAN READ THEM.

        Wan2GP's ``save_path`` is a setting, and an install that has not
        repointed it holds the relative string ``outputs`` - so the paths it
        records are relative to the directory Wan2GP runs in. That works
        perfectly here, inside that process, and not at all in Forge, which
        is a different process with a different working directory: the path
        arrives, stats as missing, and the gallery drops the file as one the
        user deleted. Forge can guess at the directory when it started the
        child itself, and does, for the records written before this - but a
        Wan2GP somebody launched independently leaves it nothing to guess
        with, and a guess is not what a path should be.

        This process is the one that knows for certain, so this is where it
        is settled. The same working directory resolved the ``getmtime``
        above, so the absolute form names the file that was just checked.
        """
        if not isinstance(gen, dict):
            return []
        earlier = frozenset(before or ())
        found: typing.List[str] = []
        for _key, paths in self._gallery(gen):
            for path in paths:
                try:
                    if os.path.getmtime(path) + 1.0 < since:
                        continue
                except OSError:
                    continue
                # Deduplicated on the absolute form, not the recorded one,
                # so two spellings of one file collapse instead of both
                # being reported.
                resolved = os.path.abspath(path)
                if resolved in earlier:
                    continue
                if resolved not in found:
                    found.append(resolved)
            if found:
                break
        return found[:64]


__all__ = [
    "MERGE_GRACE_SECONDS", "OUTPUT_KEYS", "STRANDED_GRACE_SECONDS", "STRANDED_RETRIES", "TICK_SECONDS",
    "ExecutionError", "Executor", "read_progress_args",
]
