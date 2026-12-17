"""Server-owned execution inside WanGP: the control surface, and the one worker.

THE PROPERTY THIS FILE EXISTS TO ASSERT IS IDENTITY, NOT TRUTHFULNESS.

The hazard server execution introduces is two generations against one card.
The obvious way to test for it - read a flag, check it says the right thing -
cannot observe the failure at all: the flag has four unconditional writers,
no owner and no nesting count, and every assertion about what it says is
fully compatible with two generations running. So what is asserted here is
that there is exactly **one worker object** and exactly **one entry into the
queue loop**, across both submission paths, in both arrival orders.

Wan2GP is not vendored into this repository and cannot be imported here - it
reaches torch transitively - so the arbiter is stood in for by a stub with
the same structure and the same guarantees: one mutation lock, one worker
thread started only when none exists, ``start_generation`` returning the
existing worker rather than a second one, a queue every state shares by
reference, and a finally block that finalises, syncs and unloads *before* it
clears the worker handle. That last detail is not decoration - it is the
stranded-task window, and one of the tests below drives a submission into it
deliberately.

The rest is the control plane: that it refuses without the credential before
it reads a body, that a repeated submission is answered from the ledger
rather than by asking WanGP twice, that a ledger record is written before the
submission and not after, that compose reads the process-wide committed form
rather than a session's, that media flags are recomputed from the job's own
pictures rather than inherited from whoever composed the base, and that the
execution id reaches WanGP as the task's own client id so the artifacts come
back identifiable.
"""

from harness import Results, ROOT, setup_path

setup_path()

import copy  # noqa: E402
import importlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import pathlib  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import types  # noqa: E402
import time  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

BRIDGE_DIR = ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge"


def _modules():
    added = str(BRIDGE_DIR) not in sys.path
    if added:
        sys.path.insert(0, str(BRIDGE_DIR))
    try:
        import compatibility
        import compose
        import control
        import execution
        import ledger
        import protocol
    finally:
        if added and str(BRIDGE_DIR) in sys.path:
            sys.path.remove(str(BRIDGE_DIR))
    return compatibility, compose, control, execution, ledger, protocol


def _bridge_class():
    """``plugin.MiniPaintBridge``, imported the way ``_modules`` imports the rest.

    Separate because ``plugin`` reaches the receiver modules on import and
    only the flush checks need it; everything else here works against the
    control surface and the executor directly.
    """
    added = str(BRIDGE_DIR) not in sys.path
    if added:
        sys.path.insert(0, str(BRIDGE_DIR))
    try:
        import plugin

        return plugin.MiniPaintBridge
    finally:
        if added and str(BRIDGE_DIR) in sys.path:
            sys.path.remove(str(BRIDGE_DIR))


# --------------------------------------------------------------- the stub --


class FakeService:
    """Wan2GP's one generation service, with the parts that matter kept.

    The parts that matter are: a mutation lock; a worker started only when
    none is running; ``start_generation`` handing back the existing worker
    instead of starting a second; one queue every caller shares by reference;
    and a finally that does its unload *before* it clears the worker handle.
    """

    def __init__(self, gen):
        self._state = {"gen": gen}
        self._mutation_lock = threading.RLock()
        self._queue_worker = None
        #: Every distinct worker object ever started, and every entry into
        #: the drain loop. The two counts are what the identity tests read.
        self.workers = []
        self.loop_entries = 0
        self.commands = []
        #: Tasks Wan2GP's unpacker would have thrown away. Never empty by
        #: accident: a skipped task is a job that will wait forever.
        self.skipped = []
        #: Tasks that reached the worker and were refused by Python before
        #: a frame was generated. Same rule: never empty by accident.
        self.dispatch_errors = []
        self.gate = threading.Event()
        self.gate.set()
        self.unload_gate = threading.Event()
        self.unload_gate.set()
        self.aborted = 0
        self.forms = {}

    # -- the arbiter
    def start_generation(self):
        with self._mutation_lock:
            if self._queue_worker is None and self._state["gen"]["queue"]:
                worker = threading.Thread(target=self._run_generation, name="WanGP generation service", daemon=True)
                self._queue_worker = worker
                self.workers.append(worker)
                worker.start()
            return self._queue_worker

    @property
    def generation_running(self):
        return self._queue_worker is not None

    def command(self, name, payload=None):
        """``load_queue_trigger``, unpacked the way Wan2GP actually unpacks it.

        THIS STUB USED TO BE TOO KIND, AND IT COST A RELEASE.

        It read ``inline["params"]`` straight off the slot, which accepted a
        shape Wan2GP does not. Wan2GP wraps a *dict* itself -
        ``if isinstance(newly_loaded_queue, dict): newly_loaded_queue =
        [{"id": 0, "params": newly_loaded_queue}]`` - so a slot that was
        already ``{"id": …, "params": …}`` got wrapped twice and the
        manifest's params became ``{"id": 0, "params": {…}}``, one level
        above the settings and carrying no ``model_type``. Wan2GP said so and
        skipped the task; the job sat in the queue having never been one.

        So this mirrors the real rule, including the requirement that makes
        the failure visible: a task whose params have no ``model_type`` is
        skipped rather than quietly queued, and ``plugin_data`` is read off
        the *entry* rather than out of params, because that is the only
        place ``_parse_task_manifest`` looks for it.
        """
        self.commands.append((name, dict(payload or {})))
        self._load()
        return self.start_generation()

    def _load(self):
        """Wan2GP's queue loader over the inline slot: the entry taken out of
        the slot and merged into the one queue, or skipped as WanGP skips it."""
        gen = self._state["gen"]
        inline = gen.pop("inline_queue", None)
        if inline is not None:
            manifest = [{"id": 0, "params": inline}] if isinstance(inline, dict) else list(inline)
            for entry in manifest:
                params = dict((entry or {}).get("params") or {})
                if getattr(self, "loader_refuses", ""):
                    # Wan2GP's loader: validate_task said no, so the task is
                    # skipped and record_queue_error keeps the reason under
                    # its client id, as (error, abort, ...).
                    gen.setdefault("queue_errors", {})[params.get("client_id", "")] = (self.loader_refuses, False, False)
                    continue
                if not params.get("model_type"):
                    # Wan2GP: "Settings must contain 'model_type'. Skipping."
                    self.skipped.append(params)
                    continue
                plugin_data = (entry or {}).get("plugin_data") or {}
                gen["queue"].append({"id": len(gen["queue"]) + 1, "params": params, "plugin_data": plugin_data})

    def abort(self):
        self.aborted += 1

    # -- what the worker does
    @staticmethod
    def _generate_media(task, send_cmd, plugin_data=None, **settings):
        """Wan2GP's generation entry point, in the one respect that matters.

        It takes ``plugin_data`` as a named parameter and the settings as
        the rest. That is the whole reason params and plugin_data cannot be
        the same dict, and it is a property of the *call*, so modelling the
        signature is enough to make Python enforce it here exactly as it
        does there.
        """
        return True

    def _dispatch(self, task):
        """The two lines of ``queue_worker_func`` that decide it runs.

        Wan2GP filters params down to the arguments ``generate_media`` names
        and splats them beside an explicit ``plugin_data=`` popped off the
        task. ``plugin_data`` is one of those names, so a copy of it left
        inside params is not filtered out and not ignored - it arrives
        twice, and Python refuses the call before anything is generated.
        """
        params = dict(task.get("params") or {})
        plugin_data = dict(task).pop("plugin_data", {})
        return self._generate_media(task, None, plugin_data=plugin_data, **params)

    def _run_generation(self):
        self.loop_entries += 1
        gen = self._state["gen"]
        try:
            gen["in_progress"] = True
            while gen["queue"]:
                self.gate.wait()
                task = gen["queue"][0]
                try:
                    self._dispatch(task)
                except TypeError as error:
                    # Wan2GP reports this one and abandons the task. Kept
                    # here instead so the rest of the queue still drains and
                    # the refusal is something a check can read.
                    self.dispatch_errors.append(str(error))
                else:
                    gen.setdefault("file_list", []).append(f"/out/{task['params'].get('client_id', 'x')}.mp4")
                gen["queue"].pop(0)
        finally:
            gen["in_progress"] = False
            # The window: finalise, sync, unload - all before the handle is
            # cleared. A task landing here is merged into a queue whose
            # worker has already left its loop.
            self.unload_gate.wait()
            with self._mutation_lock:
                self._queue_worker = None

    # -- the compose seam
    def load_model_form(self, model_type):
        return self.forms.get(model_type)

    def record_model_form(self, model_type, values):
        self.forms[model_type] = dict(values)


class WanGPService(FakeService):
    """The service's two ways in as Wan2GP really has them.

    ``command("load_queue_trigger")`` is what ``shared/deepy/service.py``
    does: a thread of its own that holds the service's generation lock across
    the loader, the worker's start and ``worker.join()``. So behind a run that
    a command started, a second command's loader waits for the whole run,
    and its submission sits in the inline slot unloaded until then -
    ``FakeService.command`` loads at once, which is kinder than WanGP and is
    why no check ever saw it. ``admitter=True`` adds what Wan2GP has had since
    2026-10-26, ``load_inline_queue``: the loader there and then, and a
    worker started if none is running.
    """

    def __init__(self, gen, admitter=False):
        super().__init__(gen)
        self._generation_lock = threading.Lock()
        self.admits = 0
        self.starts = 0
        if admitter:
            self.load_inline_queue = self._load_inline_queue

    def command(self, name, payload=None):
        self.commands.append((name, dict(payload or {})))

        def run():
            with self._generation_lock:
                self._load()
                worker = FakeService.start_generation(self)
                if worker is not None:
                    worker.join()

        threading.Thread(target=run, name="WanGP command", daemon=True).start()

    def _load_inline_queue(self):
        self.admits += 1
        self._load()
        FakeService.start_generation(self)

    def start_generation(self):
        self.starts += 1
        return super().start_generation()


def _wangp_executor(admitter):
    """An executor on ``WanGPService``, with a real ledger."""
    _compatibility, _compose, _control, execution, ledger, _protocol = _modules()
    gen = {"queue": [], "in_progress": False}
    service = WanGPService(gen, admitter=admitter)
    compat = _compat({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"]})
    book = ledger.Ledger(root=tempfile.mkdtemp(prefix="minipaint-inline-"), instance="i" * 32)
    return execution.Executor(compat, book, environ={}), service, gen, book


def _queued(gen):
    return [(task.get("params") or {}).get("client_id") for task in gen["queue"]]


def _wait(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


class _Component:
    """As much of a Gradio component as ``Host.is_component`` looks at.

    It checks for ``_id`` and ``get_config`` and nothing else, on purpose: a
    value that is merely *named* like a component takes WanGP's whole UI
    build into safe mode when it reaches an event.
    """

    _id = 4242

    def get_config(self):
        return {}


class FakeHost:
    """The plugin API surface ``compatibility.Host`` reads through."""

    def __init__(self, globals_map=None):
        self._globals = dict(globals_map or {})
        self.requested = []

    def request_component(self, elem_id):
        return None

    def request_global(self, name):
        self.requested.append(name)
        return self._globals.get(name)

    def get_global(self, name):
        return self._globals.get(name)


def _state_model_type(state):
    """WanGP's ``get_state_model_type``, as wgp.py writes it: a page's model is
    in its own state, the edited task's while the Edit form is the one in use."""
    key = "model_type" if state.get("active_form", "add") == "add" else "edit_model_type"
    return state[key]


def _compat(globals_map=None, environ=None):
    compatibility, _compose, _control, _execution, _ledger, _protocol = _modules()
    found = compatibility.Compatibility(host=compatibility.Host(FakeHost(globals_map)), environ=environ or {})
    found.declare_globals()
    return found


def _environ(root, port=0, secret="s3cr3t"):
    compatibility = _modules()[0]
    return {
        compatibility.ENV_INSTANCE_ID: "i" * 32,
        compatibility.ENV_HANDOFF_ROOT: root,
        compatibility.ENV_BRIDGE_SECRET: secret,
        compatibility.ENV_CONTROL_PORT: str(port),
        compatibility.ENV_LEDGER_ROOT: root,
    }


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _executor(gen=None, root=None, forms=None, clock=None):
    """An executor wired to a fake service, with a real durable ledger."""
    _compatibility, _compose, _control, execution, ledger, _protocol = _modules()
    gen = gen if gen is not None else {"queue": [], "in_progress": False}
    service = FakeService(gen)
    service.forms.update(forms or {})
    scratch = root or tempfile.mkdtemp(prefix="minipaint-control-")
    compat = _compat({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"]})
    book = ledger.Ledger(root=scratch, instance="i" * 32)
    if clock is not None:
        return execution.Executor(compat, book, environ={}, clock=clock), service, gen, book
    return execution.Executor(compat, book, environ={}), service, gen, book


def _settings(**extra):
    # ``model_type`` is in here because a real compose always puts it there,
    # and because Wan2GP's queue unpacker skips a task without it. A fixture
    # that left it out was submitting tasks the real WanGP would throw away.
    base = {"image_start": None, "image_end": None, "image_refs": [], "image_prompt_type": "",
            "video_prompt_type": "", "steps": 30, "model_type": "t2v"}
    base.update(extra)
    return base


def _submit(runner, execution_id, **extra):
    request = {"execution_id": execution_id, "settings": _settings(), "media": {}, "model_type": "", "priority": False}
    request.update(extra)
    return runner.submit(request)


def _drain(service, gen, timeout=3.0):
    """Let the worker finish and settle, the way a real generation would."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not gen["queue"] and not service.generation_running:
            return True
        time.sleep(0.01)
    return False


# ------------------------------------------------------ the identity tests --


def identity_checks(r: Results) -> None:
    """Section 7.7's six, which are the release gate for the whole design."""
    _compatibility, _compose, _control, _execution, _ledger, protocol = _modules()

    # (1) Worker identity, the user first. A generation is already running
    #     when MiniPaint submits: no second worker starts, and the running
    #     one drains our task from the same list.
    runner, service, gen, _book = _executor()
    service.gate.clear()
    gen["queue"].append({"id": 0, "params": {"client_id": "user"}})
    first = service.start_generation()
    _submit(runner, "a" * 32)
    second = service.start_generation()
    r.check("user first: no second worker is started", first is second and len(service.workers) == 1,
            f"{len(service.workers)} worker(s)")
    r.check("user first: the queue loop is entered exactly once", service.loop_entries == 1, str(service.loop_entries))
    r.check("user first: our task is in the one shared queue",
            any((task.get("params") or {}).get("client_id") == "a" * 32 for task in gen["queue"]), str(gen["queue"]))
    service.gate.set()
    _drain(service, gen)

    # (2) Worker identity, MiniPaint first. THE DIRECTION A FLAG CHECK
    #     STRUCTURALLY CANNOT COVER: nothing between a user's Generate press
    #     and generate_media consults anything a plugin can own, so this one
    #     is only safe because both paths funnel through one gate.
    runner, service, gen, _book = _executor()
    service.gate.clear()
    _submit(runner, "b" * 32)
    ours = service._queue_worker
    gen["queue"].append({"id": 9, "params": {"client_id": "user"}})
    theirs = service.start_generation()
    r.check("MiniPaint first: the user's press observes our worker rather than starting one",
            ours is theirs and len(service.workers) == 1, f"{len(service.workers)} worker(s)")
    r.check("MiniPaint first: the queue loop is still entered exactly once", service.loop_entries == 1, str(service.loop_entries))
    service.gate.set()
    _drain(service, gen)

    # (3) No flag on the execution path. The submission never reads
    #     is_generation_in_progress, and never writes it.
    reads = {"count": 0}

    def counting_flag():
        reads["count"] += 1
        return False

    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    compat = _compat({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"],
                      "is_generation_in_progress": counting_flag})
    _c, _co, _ct, execution_module, ledger_module, _p = _modules()
    book = ledger_module.Ledger(root=tempfile.mkdtemp(prefix="minipaint-flag-"), instance="i" * 32)
    runner = execution_module.Executor(compat, book, environ={})
    service.gate.clear()
    _submit(runner, "c" * 32)
    r.check("the submission path never reads WanGP's generation flag", reads["count"] == 0, str(reads["count"]))
    r.check("the execution id is in the shared queue as the task's client id",
            any((task.get("params") or {}).get("client_id") == "c" * 32 for task in gen["queue"]), str(gen["queue"]))
    service.gate.set()
    _drain(service, gen)
    source = (BRIDGE_DIR.parent.parent / "wan2gp_bridge").rglob("*.py")
    assigns = [path.name for path in source if "gen_in_progress =" in path.read_text(encoding="utf-8")]
    r.check("no code in the bridge assigns wgp.gen_in_progress", not assigns, ", ".join(assigns))

    # (4) The stranded-task window, deterministically. The worker is held
    #     inside its finally - after the drain loop has exited and before the
    #     handle is cleared - and a submission lands there.
    runner, service, gen, _book = _executor()
    service.unload_gate.clear()
    gen["queue"].append({"id": 0, "params": {"client_id": "user"}})
    service.start_generation()
    deadline = time.monotonic() + 2.0
    while gen["queue"] and time.monotonic() < deadline:
        time.sleep(0.01)
    _submit(runner, "d" * 32)  # lands in the window
    service.unload_gate.set()
    runner._tick()
    time.sleep(0.05)
    for _ in range(40):
        runner._watched.get("d" * 32, {})["idle_since"] = 1.0
        runner._tick()
        if not gen["queue"]:
            break
        time.sleep(0.02)
    r.check("a task stranded in the unload window is re-triggered and runs",
            _drain(service, gen) and service.loop_entries >= 2, f"entries {service.loop_entries}, queue {gen['queue']}")

    # (5) Stuck-flag immunity. ``main_process_running`` left True by an
    #     exception two branches earlier must not wedge the queue forever.
    runner, service, gen, _book = _executor()
    gen["main_process_running"] = True
    gen["process_status"] = "process:main"
    record = _submit(runner, "e" * 32)
    r.check("a stuck main_process_running does not stop a submission",
            record["state"] in (_modules()[5].EXEC_ACCEPTED, _modules()[5].EXEC_QUEUED, _modules()[5].EXEC_RUNNING), record["state"])
    r.check("and the job completes", _drain(service, gen), str(gen["queue"]))

    # (6) Ordering. Unattended work goes on the end of whatever the user has
    #     queued, and stays there: nothing this path submits reorders the
    #     queue in front of somebody.
    runner, service, gen, _book = _executor()
    service.gate.clear()
    gen["queue"].extend([{"id": 1, "params": {"client_id": "user1"}}, {"id": 2, "params": {"client_id": "user2"}}])
    service.start_generation()
    _submit(runner, "f" * 32)
    r.check("an unattended job is appended behind the user's own tasks",
            (gen["queue"][-1].get("params") or {}).get("client_id") == "f" * 32,
            str([(task.get("params") or {}).get("client_id") for task in gen["queue"]]))
    # Even asked for, priority does not splice. Wan2GP's queue manifest has
    # no such key - an entry is {id, params, plugin_data} and nothing else -
    # so a priority flag written into it was read by nobody, and the only way
    # to honour one would be to reorder the queue a user is looking at. This
    # used to pass because the stub invented a priority the real loader has
    # not, which is how a stub stops being a model of anything.
    _submit(runner, "0" * 32, priority=True)
    r.check("even a job somebody is waiting for goes on the end: the user's queue is never reordered",
            [(task.get("params") or {}).get("client_id") for task in gen["queue"]]
            == ["user1", "user2", "f" * 32, "0" * 32],
            str([(task.get("params") or {}).get("client_id") for task in gen["queue"]]))
    service.gate.set()
    _drain(service, gen)


# ------------------------------------------------------------- the ledger --


def inheritance_checks(r: Results) -> None:
    """Off does not read the user's form. It is not read-then-discard.

    "Build the job from what the WanGP page is set to" and "let WanGP fill it
    in from that model's saved defaults" are two answers somebody chooses
    between, not a preference and a fallback. So with it off the recorded
    form is never asked for - a base that was read and then thrown away is
    still a base that was read, and the job would say ``recorded_form`` about
    settings it did not use.
    """
    compatibility, compose, _control, _execution, _ledger, protocol = _modules()
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    service.forms["t2v"] = {"steps": 42, "loras_multipliers": "0.9"}
    asked = []

    class Watched(type(service)):  # type: ignore[misc]
        pass

    host = compatibility.Host(FakeHost({
        "service_for": lambda *_a: service,
        "get_gen_info": lambda state: state["gen"],
        "get_default_settings": lambda model_type: {"steps": 30, "from": "defaults"},
        "get_model_def": lambda model_type: {"name": "T2V"},
    }))
    compat = compatibility.Compatibility(host=host, environ={})
    compat.declare_globals()
    original = compat.recorded_form

    def watched(service_object, model_type):
        asked.append(model_type)
        return original(service_object, model_type)

    compat.recorded_form = watched  # type: ignore[assignment]
    composer = compose.Composer(compat, note=lambda _text: None)

    answer = composer.compose("t2v", "", True)
    r.check("with inheritance on the user's committed form is what the job runs at",
            answer["source"] == protocol.BASE_RECORDED and answer["settings"]["steps"] == 42, str(answer["source"]))
    r.check("and reading it is what was done", asked == ["t2v"], str(asked))

    asked.clear()
    answer = composer.compose("t2v", "", False)
    r.check("with it off the job runs at the model's own defaults",
            answer["source"] == protocol.BASE_FACTORY and answer["settings"].get("from") == "defaults", str(answer["source"]))
    r.check("and the user's form was never read at all, not read and discarded", asked == [], str(asked))
    r.check("the model still travels, because a task without one is a task WanGP skips",
            answer["settings"]["model_type"] == "t2v", str(answer["settings"].get("model_type")))


class _FileWgp:
    """WanGP's reader of a file's settings as wgp.py has it, read on 2026-12-11 against
    Wan2GP's main (``get_settings_from_file``): the settings the file carries, refused
    unless they say WanGP made them (``has_wangp_settings``: a ``type`` naming WanGP)
    when nothing is merged; a record of Deepy's display handed back as it is; the model
    they name if this WanGP has it, else the state's - the page's, ``get_state_model_type``;
    merged over that model's saved defaults when asked (a state with no ``all_settings``
    gets ``get_default_settings``, a fresh copy); the LoRAs placed in that model's folder
    (``get_lora_dir``, which refuses a model it cannot place with "loras unknown"); and the
    model written into what it hands back. ``check_loras_exist`` answers an error sentence
    for a LoRA the model's folder lacks, as WanGP's does with nothing downloaded, and none
    for one it knows where to fetch."""

    def __init__(self, files, models, present=(), fetchable=(), defaults=None):
        self.files = files
        self.models = models
        self.present, self.fetchable = set(present), set(fetchable)
        self.defaults = defaults or {}
        self.reads = []
        self.checked = []
        self.fail = None

    @staticmethod
    def _lora_dir(model_type, models):
        if model_type not in models:
            raise Exception("loras unknown")
        return f"loras/{model_type}"

    def get_settings_from_file(self, state, file_path, allow_json, merge_with_defaults, switch_type_if_compatible,
                               min_settings_version=0, merge_loras=None, skip_validate_settings=False,
                               merge_factory_defaults=False):
        self.reads.append({"path": str(file_path), "model": state.get("model_type"), "merge": merge_with_defaults,
                           "json": allow_json, "switch": switch_type_if_compatible, "skip": skip_validate_settings,
                           "factory": merge_factory_defaults, "loras": merge_loras})
        if self.fail is not None:
            raise self.fail
        state["_last_settings_file_error"] = None
        carried = self.files.get(pathlib.Path(str(file_path)).name)
        configs = copy.deepcopy(carried) if isinstance(carried, dict) else None
        if not isinstance(configs, dict) or (not merge_with_defaults and "WanGP" not in str(configs.get("type") or "")):
            return None, False, False
        if str(configs.get("model_type", "") or "").strip() == "Deepy":
            return configs, True, False
        current = state["model_type" if state.get("active_form", "add") == "add" else "edit_model_type"]
        model_type = configs.get("model_type")
        if model_type not in self.models:
            model_type = current
        if merge_with_defaults:
            defaults = copy.deepcopy(self.defaults.get(model_type, {}))
            defaults.update(configs)
            configs = defaults
        loras = configs.get("activated_loras", [])
        if loras:
            self._lora_dir(model_type, self.models)
        configs["activated_loras"] = loras or []
        configs["loras_multipliers"] = configs.get("loras_multipliers", "")
        configs["model_type"] = model_type
        return configs, True, False

    def check_loras_exist(self, model_type, loras, download=False, send_cmd=None, gen=None):
        self.checked.append((model_type, list(loras), download))
        self._lora_dir(model_type, self.models)
        missing = [lora for lora in loras if lora not in self.present and lora not in self.fetchable]
        return f"The following Loras files are missing or invalid: {missing}." if missing else ""

    def get_model_def(self, model_type):
        return self.models.get(model_type)

    def globals_map(self, **extra):
        found = {"get_settings_from_file": self.get_settings_from_file, "check_loras_exist": self.check_loras_exist,
                 "get_model_def": self.get_model_def}
        found.update(extra)
        return found


#: What WanGP writes into a video it made: its settings, its ``type`` naming WanGP, the
#: pictures it was given as paths on the machine that made it, and the run's own id.
FILE_CARRIED = {
    "type": "WanGP v19 by DeepBeepMeep - LTX-2 2.3 Distilled GGUF",
    "model_type": "ltx2_22B_gguf",
    "prompt": "a harbour at dusk, gulls overhead",
    "resolution": "832x480",
    "num_inference_steps": 8,
    "activated_loras": ["motion.safetensors", "gone.safetensors", "hub.safetensors"],
    "loras_multipliers": "1.0,0.8 0.6 1",
    "image_start": ["C:/Users/someone/Pictures/start.png"],
    "video_guide": "C:/Users/someone/Videos/guide.mp4",
    "client_id": "f" * 32,
}


def file_checks(r: Results) -> None:
    """Bridge 1.23.0: the settings a file WanGP made carries, as a job's base.

    For ModelSwitchRefiner's ``@object.info``: a video of the user's objects folder made a
    macro for one conversation - "My goal is not to recreate the exact image or video, but
    to get something like it". Read by WanGP's own reader twice - first with nothing
    merged and no model of the page's to fall back on, which is what says which model made
    the file, then over that model's saved defaults - with the file's pictures left out
    and the LoRAs this WanGP does not have named, for Forge to refuse in a sentence
    (2026-12-11: "If a macro from an object tries to recall a LoRa or a model checkpoint
    that doesn't exist, I should get an error").
    """
    compatibility, compose, control, _execution, _ledger, protocol = _modules()
    models = {"ltx2_22B_gguf": {"name": "LTX-2 2.3 Distilled GGUF", "architecture": "ltx2_22B"},
              "t2v": {"name": "T2V", "architecture": "t2v"}}
    defaults = {"ltx2_22B_gguf": {"prompt": "the model's default prompt", "num_inference_steps": 30, "seed": -1,
                                  "video_length": 121, "resolution": "1280x720", "loras_multipliers": ""}}
    files = {
        "harbour.mp4": FILE_CARRIED,
        "plain.png": {"prompt": "a picture something else wrote"},
        "elsewhere.mp4": dict(FILE_CARRIED, model_type="a_model_this_wangp_never_had"),
        "elsewhere quiet.mp4": dict(FILE_CARRIED, model_type="a_model_this_wangp_never_had", activated_loras=[]),
        "deepy.png": {"type": "WanGP v19 - Deepy", "model_type": "Deepy", "text": "a display record"},
    }
    notes = []
    wangp = _FileWgp(files, models, present={"motion.safetensors"}, fetchable={"hub.safetensors"}, defaults=defaults)
    compat = _compat(wangp.globals_map())
    composer = compose.Composer(compat, note=notes.append)

    answer = composer.compose_file("/outputs/harbour.mp4")
    r.check("a file's settings are its base, and the base says it came from a file",
            answer.get("ok") is True and answer.get("source") == protocol.BASE_FILE
            and answer.get("model_type") == "ltx2_22B_gguf"
            and answer["settings"].get("model_type") == "ltx2_22B_gguf", str({k: answer.get(k) for k in ("ok", "source", "model_type")}))
    r.check("the file's own values win over the model's defaults, and what it did not say is the model's",
            answer["settings"].get("prompt") == FILE_CARRIED["prompt"] and answer["settings"].get("num_inference_steps") == 8
            and answer["settings"].get("video_length") == 121 and answer["settings"].get("seed") == -1,
            str(answer["settings"]))
    r.check("its LoRAs are kept as the file says them, schedules and all",
            answer["settings"].get("activated_loras") == FILE_CARRIED["activated_loras"]
            and answer["settings"].get("loras_multipliers") == FILE_CARRIED["loras_multipliers"], str(answer["settings"]))
    r.check("the pictures and videos the file was given, by paths on the machine that made it, are left out",
            not any(key in answer["settings"] for key in compose.ATTACHMENT_KEYS), str(sorted(answer["settings"])))
    r.check("and so are the run's own id and any session",
            "client_id" not in answer["settings"] and "state" not in answer["settings"], str(sorted(answer["settings"])))
    r.check("a LoRA the model's folder lacks is named; one WanGP knows where to fetch is not",
            answer.get("missing_loras") == ["gone.safetensors"], str(answer.get("missing_loras")))
    r.check("each LoRA is asked of WanGP's own check for the file's model, with nothing downloaded",
            wangp.checked == [("ltx2_22B_gguf", [name], False) for name in FILE_CARRIED["activated_loras"]], str(wangp.checked))
    r.check("the file was read twice: first with no model to fall back on and nothing merged, then over its model's defaults",
            [(read["model"], read["merge"]) for read in wangp.reads] == [(None, False), ("ltx2_22B_gguf", True)]
            and all(read["path"] == "/outputs/harbour.mp4" for read in wangp.reads), str(wangp.reads))
    r.check("as a media file, never a JSON or a zip, with no type switching, no LoRA merging and no validation",
            all(read["json"] is False and read["switch"] is False and read["loras"] is None and read["skip"] is True
                and read["factory"] is False for read in wangp.reads), str(wangp.reads))
    r.check("the model block names the file's model", answer.get("model", {}).get("type") == "ltx2_22B_gguf"
            and answer["model"].get("label") == "LTX-2 2.3 Distilled GGUF", str(answer.get("model")))
    r.check("the answer survives Forge's reading of it whole",
            protocol.normalize_compose_answer(answer)["missing_loras"] == ["gone.safetensors"]
            and protocol.normalize_compose_answer(answer)["source"] == protocol.BASE_FILE)
    read = [note for note in notes if note.startswith("compose from a file:")]
    r.check("WanGP's console hears what was read, with no path and no prompt",
            len(read) == 1 and "ltx2_22B_gguf" in read[0] and "1 LoRA(s) not here" in read[0]
            and not any("harbour" in note or "outputs" in note or "gulls" in note for note in notes), str(notes))

    def refused(path, composer_=None):
        try:
            (composer_ or composer).compose_file(path)
        except compose.ComposeError as error:
            return error.code
        return ""

    r.check("a file whose settings WanGP did not write is no file to read",
            refused("/outputs/plain.png") == compose.NO_SETTINGS == "OUTPUT_NO_SETTINGS")
    r.check("nor is a file the reader finds nothing in at all", refused("/outputs/nothing.mp4") == compose.NO_SETTINGS)
    r.check("nor a record of Deepy's display, which holds no generation's settings",
            refused("/outputs/deepy.png") == compose.NO_SETTINGS)
    wangp.reads.clear()
    r.check("a file made with a model this WanGP does not have is said so, never read as another model's",
            refused("/outputs/elsewhere quiet.mp4") == protocol.MODEL_UNAVAILABLE
            and [read["merge"] for read in wangp.reads] == [False], str(wangp.reads))
    r.check("and so when its LoRAs cannot be placed for want of a model",
            refused("/outputs/elsewhere.mp4") == protocol.MODEL_UNAVAILABLE)
    wangp.fail = ValueError("the file could not be parsed")
    r.check("a reader that fails is said as WanGP's reader failing", refused("/outputs/harbour.mp4") == protocol.COMPOSE_UNAVAILABLE)
    wangp.fail = None
    r.check("as is a WanGP that hands over no reader",
            refused("/outputs/harbour.mp4", compose.Composer(_compat({"get_model_def": wangp.get_model_def}))) == protocol.COMPOSE_UNAVAILABLE)
    gone = dict(models)
    gone.pop("ltx2_22B_gguf")
    narrow = _FileWgp(files, models, present={"motion.safetensors"}, defaults=defaults)
    r.check("a model WanGP's reader knows but whose definition is gone is refused as a model it does not have",
            refused("/outputs/harbour.mp4", compose.Composer(_compat(narrow.globals_map(get_model_def=gone.get))))
            == protocol.MODEL_UNAVAILABLE)

    # WanGP's own list of attachment settings, when it hands it over, is the one used.
    own = _FileWgp(files, models, present={"motion.safetensors", "gone.safetensors", "hub.safetensors"}, defaults=defaults)
    answer = compose.Composer(_compat(own.globals_map(ATTACHMENT_KEYS=["image_start"]))).compose_file("/outputs/harbour.mp4")
    r.check("WanGP's own list of attachment settings is the one left out when it hands it over",
            "image_start" not in answer["settings"] and answer["settings"].get("video_guide") == FILE_CARRIED["video_guide"],
            str(sorted(answer["settings"])))
    r.check("and a file whose LoRAs are all here names none", answer.get("missing_loras") == [], str(answer.get("missing_loras")))
    r.check("the bridge asks WanGP for its list of attachment settings",
            "ATTACHMENT_KEYS" in compatibility.GLOBALS and "check_loras_exist" in compatibility.GLOBALS)

    def failing_check(*_args, **_kwargs):
        raise RuntimeError("the folder could not be listed")

    answer = compose.Composer(_compat(own.globals_map(check_loras_exist=failing_check))).compose_file("/outputs/harbour.mp4")
    r.check("a check that cannot be made is no reason to doubt a LoRA",
            answer.get("ok") is True and answer.get("missing_loras") == [], str(answer.get("missing_loras")))

    # Over the control plane: the file named by a reference Forge wrote, never a path.
    scratch = tempfile.mkdtemp(prefix="minipaint-file-")
    try:
        outputs = pathlib.Path(scratch) / "objects"
        outputs.mkdir()
        video = outputs / "harbour.mp4"
        video.write_bytes(b"\x00" * 16)
        environ = _environ(scratch, _free_port())
        wangp.reads.clear()
        surface = control.ControlSurface(
            _compat(wangp.globals_map(get_default_settings=lambda _model_type: {"steps": 30}), environ=environ),
            environ=environ, note=lambda _text: None)
        r.check("the surface opens for a file's settings", surface.start() is True)
        try:
            r.check("its hello says it reads a file's settings, so Forge asks it",
                    surface.hello().get("capabilities", {}).get("settings_file") is True
                    and protocol.normalize_control_hello(surface.hello())["capabilities"]["settings_file"] is True,
                    str(surface.hello().get("capabilities")))
            reference = "c" * 32
            (pathlib.Path(scratch) / (reference + protocol.HANDOFF_REFERENCE_SUFFIX)).write_text(
                json.dumps({"path": str(video), "written": "2026-12-11T00:00:00Z"}), encoding="utf-8")
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"settings_ref": reference})
            r.check("a compose that names a reference reads the file the note names",
                    status == 200 and body.get("source") == protocol.BASE_FILE
                    and [read["path"] for read in wangp.reads] == [str(video), str(video)], str((status, wangp.reads)))
            r.check("its model the file's, whatever a model_type beside it says",
                    surface.dispatch(protocol.CONTROL_COMPOSE, {"settings_ref": reference, "model_type": "t2v"})[1].get("model_type")
                    == "ltx2_22B_gguf")
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"settings_ref": "d" * 32})
            r.check("a reference that is not there is refused by its code, its detail kept here",
                    status == 409 and body.get("code") == compatibility.HANDOFF_NOT_FOUND
                    and body.get("message") == "the file the reference names could not be read"
                    and scratch not in json.dumps(body), str(body))
            video.unlink()
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"settings_ref": reference})
            r.check("as is one whose file has gone since",
                    status == 409 and body.get("code") == compatibility.HANDOFF_NOT_FOUND and str(video) not in json.dumps(body),
                    str(body))
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"settings_ref": "../../etc/passwd"})
            r.check("and a reference that is not one is refused before anything is read",
                    status == 400 and body.get("code") == protocol.QUEUE_CODE_REQUEST_INVALID, str(body))
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"model_type": "t2v", "inherit": False})
            r.check("a compose with no reference is the model's, as before",
                    status == 200 and body.get("source") == protocol.BASE_FACTORY and body.get("model_type") == "t2v",
                    str((status, body))[:160])
        finally:
            surface.stop()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


class _SizesWgp:
    """WanGP's table of resolutions as Wan2GP's main has it (``wgp.py``'s
    ``get_resolution_choices`` and ``shared/resolutions.py``, read on 2026-12-12), in
    small stand-ins written here, nothing of WanGP's copied.

    ``get_resolution_choices(current, model_def)`` is the Resolution list: the model's own
    list alone when it locks them; else WanGP's presets up to the model's largest budget
    (every one of them, unfiltered by budget, while the user's WanGP turns its 4K presets
    on), within its largest sides and at or above its least size (unless 4K is on and the
    model is not locked), each aligned down to its block, label and all; then a
    "(Current)" row for a size handed in that the list does not hold. ``resolution_utils``
    says the model's default-mode budget, block and limits (``resolution_metadata``) and
    whether a size is recommended (``assess_resolution``: not under the model's least, and
    within any budget of its own - the tiled one too, which a model that tiles its second
    phase may set above the default). Each writes a mark into the definition it is
    handed, as code that wrote into it would, so a check sees whether WanGP's own
    definition was handed over or a copy of it.
    """

    PRESETS = (("2560x1440 (16:9)", "2560x1440"), ("1920x1088 (16:9)", "1920x1088"),
               ("1280x720 (16:9)", "1280x720"), ("720x1280 (9:16)", "720x1280"),
               ("832x480 (16:9)", "832x480"), ("512x512 (1:1)", "512x512"))

    def __init__(self, models, four_k=False, assess=True):
        self.models, self.four_k = models, four_k
        self.currents = []
        self.resolution_utils = types.SimpleNamespace(resolution_metadata=self.resolution_metadata)
        if assess:
            self.resolution_utils.assess_resolution = self.assess_resolution

    @staticmethod
    def _sides(value):
        width, height = value.split("x")
        return int(width), int(height)

    @staticmethod
    def _budgets(model_def):
        budgets = {"default": model_def.get("resolution_budget") or 1920 * 1088}
        if model_def.get("resolution_budget_tiled"):
            budgets["two_phases_tiled"] = model_def["resolution_budget_tiled"]
        return budgets

    def get_model_def(self, model_type):
        return self.models.get(model_type)

    def get_resolution_choices(self, current_resolution_choice, model_def=None):
        self.currents.append(current_resolution_choice)
        model_def["_written_by_wangp"] = True
        block = model_def.get("vae_block_size", 16)
        locked = bool(model_def.get("lock_resolutions"))
        least = (model_def.get("resolution_min") or 0) if locked or not self.four_k else 0
        ceiling = max(self._budgets(model_def).values())
        choices = []
        for label, value in ([tuple(pair) for pair in model_def.get("resolutions") or []] if locked else self.PRESETS):
            width, height = self._sides(value)
            if not locked and not self.four_k and width * height > ceiling:
                continue
            aligned = f"{max(block, width // block * block)}x{max(block, height // block * block)}"
            width, height = self._sides(aligned)
            if (width * height < least or width > (model_def.get("max_width") or width)
                    or height > (model_def.get("max_height") or height)):
                continue
            choices.append((label.replace(value, aligned), aligned))
        if current_resolution_choice and current_resolution_choice not in [value for _label, value in choices]:
            choices.append((f"{current_resolution_choice} (Current)", current_resolution_choice))
        return choices, current_resolution_choice or (choices[0][1] if choices else None)

    def resolution_metadata(self, model_def):
        model_def["_written_by_wangp"] = True
        found = {"resolution_budget": self._budgets(model_def)["default"], "vae_block_size": model_def.get("vae_block_size", 16)}
        found.update({key: model_def[key] for key in ("max_width", "max_height") if model_def.get(key) is not None})
        if model_def.get("resolution_min") is not None:
            found["resolution_min"] = model_def["resolution_min"]
        if model_def.get("lock_resolutions"):
            found.update(lock_resolutions=True, allowed_resolutions=[value for _label, value in model_def["resolutions"]])
        return found

    def assess_resolution(self, model_def, resolution, guidance_phases=1, video_prompt_type=""):
        model_def["_written_by_wangp"] = True
        width, height = self._sides(resolution)
        if width * height < (model_def.get("resolution_min") or 0):
            return {"requested": resolution, "status": "below_recommendation"}
        within = any(width * height <= budget for budget in self._budgets(model_def).values())
        return {"requested": resolution, "status": "recommended" if within else "above_recommendation"}

    def globals_map(self, **extra):
        found = {"get_model_def": self.get_model_def, "get_resolution_choices": self.get_resolution_choices,
                 "resolution_utils": self.resolution_utils,
                 "get_default_settings": lambda _model_type: {"resolution": "1000x1000", "num_inference_steps": 8}}
        found.update(extra)
        return found


class _InjectedPlugin:
    """A plugin as WanGP's plugin manager treats one (``shared/utils/plugins.py`` on
    Wan2GP's main, read 2026-12-12): ``request_global`` records a name, and
    ``inject_globals`` - run from ``create_ui`` with wgp.py's whole namespace, once every
    function in it is defined - sets each requested name that namespace holds as an
    attribute of the plugin. Nothing else is handed over, and there is no ``get_global``
    to ask: a global the bridge did not request is a global it never sees."""

    def __init__(self):
        self.global_requests = []

    def request_global(self, name):
        if name not in self.global_requests:
            self.global_requests.append(name)

    def request_component(self, elem_id):
        return None

    def inject_globals(self, namespace):
        for name in self.global_requests:
            if name in namespace:
                setattr(self, name, namespace[name])


#: The user's LTX 2.3 Distilled, as a model whose second phase tiles: a block of 32, a
#: default budget of 1280x720 and a tiled one of 1920x1088, sides up to 1920.
SIZES_MODEL = "ltx2_22B_gguf"


def _sizes_models():
    return {
        SIZES_MODEL: {"name": "LTX-2 2.3 Distilled GGUF", "architecture": "ltx2_22B", "vae_block_size": 32,
                      "resolution_budget": 1280 * 720, "resolution_budget_tiled": 1920 * 1088,
                      "max_width": 1920, "max_height": 1920},
        "ltx_free": {"name": "A model with no limit on its sides", "vae_block_size": 32, "resolution_budget": 1280 * 720},
        "ltx_least": {"name": "A model with a least size", "vae_block_size": 32, "resolution_budget": 1280 * 720,
                      "resolution_min": 400_000},
        "locked": {"name": "A model with its own sizes", "lock_resolutions": True, "resolution_min": 400_000,
                   "resolutions": [["1024x576 (16:9)", "1024x576"], ["576x1024 (9:16)", "576x1024"],
                                   ["640x360 (16:9)", "640x360"]]},
    }


def resolutions_checks(r: Results) -> None:
    """Bridge 1.24.0: WanGP's own table of resolutions for a model, on every compose.

    For SD-Neo-ModelSwitchRefiner's Conversation+ macros - "for video, has to be one of
    wan2gp allowable resolution ... from that list of allowable, our LLM should be left to
    decide from what is recommended". The bridge asks WanGP's Resolution list for the
    model as the page asks it, with no current choice, and WanGP's rules whether each size
    is recommended; it writes nothing of WanGP's, and a WanGP that cannot say gives no
    table and never a failed compose.
    """
    compatibility, compose, control, _execution, _ledger, protocol = _modules()

    # Through WanGP's own route for globals: only what the bridge requested is handed over.
    models = _sizes_models()
    wangp = _SizesWgp(models)
    plugin = _InjectedPlugin()
    compat = compatibility.Compatibility(host=compatibility.Host(plugin), environ={})
    compat.declare_globals()
    plugin.inject_globals(wangp.globals_map())
    notes = []
    composer = compose.Composer(compat, note=notes.append)
    answer = composer.compose(SIZES_MODEL, "", False)
    table = answer.get("resolutions")
    r.check("a compose carries WanGP's table of resolutions for its model, handed over by WanGP's own route",
            answer.get("ok") is True and isinstance(table, dict), str(table)[:200])
    r.check("because the bridge asks WanGP for its list and its rules by name",
            "get_resolution_choices" in plugin.global_requests and "resolution_utils" in plugin.global_requests
            and "get_model_def" in plugin.global_requests
            and {"get_resolution_choices", "resolution_utils"} <= set(compatibility.GLOBALS), str(plugin.global_requests))
    r.check("the table is the model's rules and WanGP's list, in WanGP's order, its values and labels as WanGP aligned them",
            table == {"block": 32, "locked": False, "max_width": 1920, "max_height": 1920, "min_pixels": 0,
                      "budget": 1280 * 720,
                      "presets": [{"value": "1920x1088", "label": "1920x1088 (16:9)", "recommended": True},
                                  {"value": "1280x704", "label": "1280x704 (16:9)", "recommended": True},
                                  {"value": "704x1280", "label": "704x1280 (9:16)", "recommended": True},
                                  {"value": "832x480", "label": "832x480 (16:9)", "recommended": True},
                                  {"value": "512x512", "label": "512x512 (1:1)", "recommended": True}]},
            json.dumps(table))
    r.check("a size above the default budget is recommended where WanGP's own rules recommend it (the tiled phase)",
            (table or {}).get("presets", [{}])[0].get("recommended") is True)
    r.check("WanGP's list was asked with no current choice, so no size the job's settings hold was added as (Current)",
            wangp.currents == [""] and not any("Current" in preset["label"] for preset in (table or {}).get("presets", [])),
            str(wangp.currents))
    r.check("and nothing of WanGP's own definition was written: each rule was handed a copy",
            all("_written_by_wangp" not in definition for definition in models.values()), str(models[SIZES_MODEL]))
    r.check("a table read whole says nothing to WanGP's console", notes == [], str(notes))

    four_k = _SizesWgp(_sizes_models(), four_k=True)
    table = compose.Composer(_compat(four_k.globals_map())).compose("ltx_free", "", False).get("resolutions") or {}
    r.check("with WanGP's 4K presets on, the list is what WanGP offers then, and above the model's budget is not recommended",
            [(preset["value"], preset["recommended"]) for preset in table.get("presets", [])]
            == [("2560x1440", False), ("1920x1088", False), ("1280x704", True), ("704x1280", True), ("832x480", True),
                ("512x512", True)] and table.get("max_width") is None and table.get("max_height") is None,
            json.dumps(table))
    least = _SizesWgp(_sizes_models(), four_k=True)
    table = compose.Composer(_compat(least.globals_map())).compose("ltx_least", "", False).get("resolutions") or {}
    r.check("and under the model's least size is not recommended either, by WanGP's own word",
            [(preset["value"], preset["recommended"]) for preset in table.get("presets", [])]
            == [("2560x1440", False), ("1920x1088", False), ("1280x704", True), ("704x1280", True), ("832x480", False),
                ("512x512", False)] and table.get("min_pixels") == 400_000, json.dumps(table))

    # A WanGP whose rules say no word on a single size: recommended is within the model's
    # least and its default budget.
    bare = _SizesWgp(_sizes_models(), assess=False)
    table = compose.Composer(_compat(bare.globals_map())).compose(SIZES_MODEL, "", False).get("resolutions") or {}
    r.check("without WanGP's word on a size, recommended is at most the model's default budget",
            [(preset["value"], preset["recommended"]) for preset in table.get("presets", [])]
            == [("1920x1088", False), ("1280x704", True), ("704x1280", True), ("832x480", True), ("512x512", True)],
            json.dumps(table))
    bare = _SizesWgp(_sizes_models(), four_k=True, assess=False)
    table = compose.Composer(_compat(bare.globals_map())).compose("ltx_least", "", False).get("resolutions") or {}
    r.check("and at least the model's least size",
            [(preset["value"], preset["recommended"]) for preset in table.get("presets", [])]
            == [("2560x1440", False), ("1920x1088", False), ("1280x704", True), ("704x1280", True), ("832x480", False),
                ("512x512", False)], json.dumps(table))

    locked = _SizesWgp(_sizes_models())
    table = compose.Composer(_compat(locked.globals_map())).compose("locked", "", False).get("resolutions") or {}
    r.check("a model that locks its sizes offers its own list alone, and says it is locked",
            table == {"block": 16, "locked": True, "max_width": None, "max_height": None, "min_pixels": 400_000,
                      "budget": 1920 * 1088,
                      "presets": [{"value": "1024x576", "label": "1024x576 (16:9)", "recommended": True},
                                  {"value": "576x1024", "label": "576x1024 (9:16)", "recommended": True}]},
            json.dumps(table))

    # What crosses is the closed shape: the bridge reads its own table as Forge will.
    many = _SizesWgp(_sizes_models())
    offered = [(f"{64 + 32 * index}x512 {'w' * 50}", f"{64 + 32 * index}x512") for index in range(100)]
    table = compose.Composer(_compat(many.globals_map(get_resolution_choices=lambda _current, _definition: (offered, None)))
                             ).compose(SIZES_MODEL, "", False).get("resolutions") or {}
    r.check("a list longer than a table carries is cut to its first presets, each label to one short line",
            len(table.get("presets", [])) == protocol.MAX_RESOLUTION_PRESETS == 80
            and table["presets"][0]["value"] == "64x512"
            and all(len(preset["label"]) <= protocol.RESOLUTION_LABEL_MAX for preset in table["presets"]),
            str(len(table.get("presets", []))))

    # A WanGP that cannot say: no table, and never a failed compose.
    def raising(error):
        def call(*_args, **_kwargs):
            raise error
        return call

    for name, globals_map, why in (
        ("hands over no list of sizes", {key: value for key, value in _SizesWgp(_sizes_models()).globals_map().items()
                                         if key != "get_resolution_choices"},
         "WanGP hands over no get_resolution_choices"),
        ("hands over no rules of sizes", {key: value for key, value in _SizesWgp(_sizes_models()).globals_map().items()
                                          if key != "resolution_utils"},
         "WanGP hands over no resolution_utils.resolution_metadata"),
        ("hands over rules with nothing on a model's limits", _SizesWgp(_sizes_models()).globals_map(
            resolution_utils=types.SimpleNamespace(assess_resolution=lambda *_a, **_k: {"status": "recommended"})),
         "WanGP hands over no resolution_utils.resolution_metadata"),
        ("hands over no definitions", {key: value for key, value in _SizesWgp(_sizes_models()).globals_map().items()
                                       if key != "get_model_def"},
         "WanGP hands over no get_model_def"),
        ("fails to list its sizes", _SizesWgp(_sizes_models()).globals_map(
            get_resolution_choices=raising(OSError("/home/someone/Wan2GP/resolutions.json: permission denied"))),
         "OSError"),
        ("fails to say its rules", _SizesWgp(_sizes_models()).globals_map(resolution_utils=types.SimpleNamespace(
            resolution_metadata=raising(KeyError("resolution_budget")))),
         "KeyError"),
        ("fails to judge a size", _SizesWgp(_sizes_models()).globals_map(resolution_utils=types.SimpleNamespace(
            resolution_metadata=_SizesWgp(_sizes_models()).resolution_metadata,
            assess_resolution=raising(ValueError("resolution must be a positive WIDTHxHEIGHT string")))),
         "ValueError"),
        ("lists sizes in another shape", _SizesWgp(_sizes_models()).globals_map(
            get_resolution_choices=lambda _current, _definition: (["1280x720", "832x480"], "1280x720")),
         "ValueError"),
        ("lists no size that reads", _SizesWgp(_sizes_models()).globals_map(
            get_resolution_choices=lambda _current, _definition: ([("huge", "99999x99999"), ("tiny", "8x8")], None)),
         "WanGP offered no size that reads"),
    ):
        said = []
        found = compose.Composer(_compat(globals_map), note=said.append).compose(SIZES_MODEL, "", False)
        r.check(f"a WanGP that {name} gives no table, and the compose still answers",
                found.get("ok") is True and found.get("resolutions") is None and found.get("settings"),
                str({key: found.get(key) for key in ("ok", "resolutions")})[:200])
        r.check(f"and a WanGP that {name} says why to WanGP's console, naming the model and no path",
                said == [f"resolutions: {SIZES_MODEL}: WanGP's table could not be read ({why})"]
                and "/" not in said[0] and "someone" not in said[0], str(said))
    r.check("a model WanGP has no definition of gives no table",
            compose.Composer(_compat(_SizesWgp(_sizes_models()).globals_map()))._resolutions("a_model_never_defined") is None)

    # Rules that name no budget and no block, and no word on a single size: the sizes
    # WanGP offers are still the ones it allows, at WanGP's own default block, and none of
    # them can be called recommended.
    unsure = _SizesWgp(_sizes_models())
    table = compose.Composer(_compat(unsure.globals_map(resolution_utils=types.SimpleNamespace(
        resolution_metadata=lambda _definition: {})))).compose(SIZES_MODEL, "", False).get("resolutions")
    r.check("rules that name no budget still give WanGP's list, at WanGP's default block, with no size recommended",
            table == {"block": 16, "locked": False, "max_width": None, "max_height": None, "min_pixels": 0, "budget": 0,
                      "presets": [{"value": "1920x1088", "label": "1920x1088 (16:9)", "recommended": False},
                                  {"value": "1280x704", "label": "1280x704 (16:9)", "recommended": False},
                                  {"value": "704x1280", "label": "704x1280 (9:16)", "recommended": False},
                                  {"value": "832x480", "label": "832x480 (16:9)", "recommended": False},
                                  {"value": "512x512", "label": "512x512 (1:1)", "recommended": False}]},
            json.dumps(table))

    # Once a model and reason: a model whose table fails another way is said again, and a
    # model whose table reads again is given it.
    flaky = _SizesWgp(_sizes_models())
    failing = {"error": OSError("the list could not be read")}

    def listing(current, definition):
        if failing["error"] is not None:
            raise failing["error"]
        return flaky.get_resolution_choices(current, definition)

    said = []
    changing = compose.Composer(_compat(flaky.globals_map(get_resolution_choices=listing)), note=said.append)
    changing.compose(SIZES_MODEL, "", False)
    failing["error"] = KeyError("resolution_budget")
    changing.compose(SIZES_MODEL, "", False)
    changing.compose(SIZES_MODEL, "", False)
    r.check("a model whose table fails another way is said again, once",
            said == [f"resolutions: {SIZES_MODEL}: WanGP's table could not be read (OSError)",
                     f"resolutions: {SIZES_MODEL}: WanGP's table could not be read (KeyError)"], str(said))
    failing["error"] = None
    r.check("and a model whose table reads again is given it, with nothing more said",
            (changing.compose(SIZES_MODEL, "", False).get("resolutions") or {}).get("block") == 32 and len(said) == 2,
            str(said))

    said = []
    quiet = compose.Composer(_compat({key: value for key, value in _SizesWgp(_sizes_models()).globals_map().items()
                                      if key != "resolution_utils"}), note=said.append)
    for model_type in (SIZES_MODEL, SIZES_MODEL, "locked", SIZES_MODEL):
        quiet.compose(model_type, "", False)
    r.check("WanGP's console hears it once a model, not once a compose",
            said == [f"resolutions: {SIZES_MODEL}: WanGP's table could not be read "
                     "(WanGP hands over no resolution_utils.resolution_metadata)",
                     "resolutions: locked: WanGP's table could not be read "
                     "(WanGP hands over no resolution_utils.resolution_metadata)"], str(said))

    # A file's settings: the table is the file's model's.
    files = {"harbour.mp4": FILE_CARRIED}
    reader = _FileWgp(files, _sizes_models(), present=set(FILE_CARRIED["activated_loras"]),
                      defaults={SIZES_MODEL: {"num_inference_steps": 30}})
    sizes = _SizesWgp(reader.models)
    answer = compose.Composer(_compat(dict(sizes.globals_map(), **reader.globals_map()))).compose_file("/outputs/harbour.mp4")
    r.check("a compose from a file carries the table of the model that made the file",
            answer.get("ok") is True and answer.get("model_type") == SIZES_MODEL
            and (answer.get("resolutions") or {}).get("block") == 32
            and [preset["value"] for preset in (answer.get("resolutions") or {}).get("presets", [])]
            == ["1920x1088", "1280x704", "704x1280", "832x480", "512x512"], str(answer.get("resolutions"))[:200])
    r.check("asked, as a page's, with no current choice", sizes.currents == [""], str(sizes.currents))

    # Over the control plane, as Forge reads it.
    scratch = tempfile.mkdtemp(prefix="minipaint-sizes-")
    try:
        environ = _environ(scratch, _free_port())
        surface = control.ControlSurface(_compat(_SizesWgp(_sizes_models()).globals_map(), environ=environ),
                                         environ=environ, note=lambda _text: None)
        r.check("the surface opens for a model's sizes", surface.start() is True)
        try:
            hello = surface.hello()
            r.check("its hello says a compose carries a model's table of resolutions, and Forge reads it",
                    hello.get("capabilities", {}).get("resolutions") is True
                    and protocol.normalize_control_hello(hello)["capabilities"]["resolutions"] is True,
                    str(hello.get("capabilities")))
            status, body = surface.dispatch(protocol.CONTROL_COMPOSE, {"model_type": SIZES_MODEL, "inherit": False})
            crossed = protocol.normalize_compose_answer(json.loads(json.dumps(body)))
            r.check("a compose over the control plane answers the table, and Forge reads it as it was sent",
                    status == 200 and isinstance(body.get("resolutions"), dict)
                    and crossed["resolutions"] == body["resolutions"]
                    and [preset["value"] for preset in crossed["resolutions"]["presets"]][:2] == ["1920x1088", "1280x704"],
                    str(crossed.get("resolutions"))[:200])
        finally:
            surface.stop()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def manifest_shape_checks(r: Results) -> None:
    """The task reaches WanGP in the shape WanGP's own unpacker reads.

    THE FAILURE THIS CATCHES WAS SILENT AND COMPLETE.

    Wan2GP's loader wraps the inline slot when it finds a dict::

        if isinstance(newly_loaded_queue, dict):
            newly_loaded_queue = [{"id": 0, "params": newly_loaded_queue}]

    Handing it a dict that was already ``{"id": …, "params": …}`` wrapped it
    twice, so the manifest's ``params`` was ``{"id": 0, "params": {…}}`` - a
    mapping one level above the settings with no ``model_type`` in it.
    Wan2GP printed "Settings must contain 'model_type'", skipped the task and
    carried on; the bridge saw a command that returned cleanly and reported
    the job handed over. It then waited forever for a generation that had
    never been queued.

    Nothing in the round trip said no. That is why the shape is asserted
    here, and why the stub now applies Wan2GP's rule rather than being kind.
    """
    _compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    runner, service, gen, _book = _executor()
    service.gate.clear()
    _submit(runner, "a" * 32, model_type="t2v")

    r.check("the slot is a list, so Wan2GP reads it as the manifest instead of wrapping it again",
            gen["queue"] and not service.skipped, f"queued {len(gen['queue'])}, skipped {len(service.skipped)}")
    params = (gen["queue"][-1].get("params") or {}) if gen["queue"] else {}
    r.check("the task's params ARE the settings, not a box with the settings inside",
            params.get("model_type") == "t2v" and "params" not in params, str(sorted(params)[:6]))
    r.check("and they carry the job's own id as WanGP's client id, so the artifacts come back identifiable",
            params.get("client_id") == "a" * 32, str(params.get("client_id")))
    service.gate.set()
    _drain(service, gen)

    # And a snapshot that names no model is refused rather than handed over
    # to be skipped: a visible code beats a job that hangs.
    runner, service, gen, _book = _executor()
    refused = ""
    try:
        _submit(runner, "b" * 32, settings={"steps": 30}, model_type="")
    except _execution.ExecutionError as error:
        refused = error.code
    r.check("settings that name no model are refused here, not skipped silently there",
            refused == protocol.MODEL_UNAVAILABLE, refused)
    r.check("and nothing was left in WanGP's queue for it", not gen["queue"], str(gen["queue"]))

    # ``plugin_data`` is a sibling of params, and a base that carries it
    # inside them is not hypothetical: the composed base is a snapshot of
    # the user's committed form, Wan2GP's own recorder pops the key before
    # storing one, but another plugin that captures the form for itself may
    # record it with the key still on. Every bridge job on that install then
    # died in the worker - "got multiple values for keyword argument
    # 'plugin_data'" - after the bridge had reported the job handed over,
    # which is the same silent-complete failure this function opens with.
    runner, service, gen, _book = _executor()
    service.gate.clear()
    _submit(runner, "c" * 32, settings=_settings(plugin_data={"api": {"return_audio": True}}), model_type="t2v")
    entry = gen["queue"][-1] if gen["queue"] else {}
    r.check("a base that carries plugin_data still queues the task",
            gen["queue"] and not service.skipped, f"queued {len(gen['queue'])}, skipped {len(service.skipped)}")
    r.check("plugin_data is lifted out of params, where Wan2GP would pass it to generate_media twice",
            "plugin_data" not in (entry.get("params") or {}), str(sorted(entry.get("params") or {})[:8]))
    r.check("and put beside them, where Wan2GP's unpacker reads it, so the plugin's data is carried not dropped",
            (entry.get("plugin_data") or {}) == {"api": {"return_audio": True}}, str(entry.get("plugin_data")))
    service.gate.set()
    _drain(service, gen)
    r.check("so the worker generates instead of refusing the call", not service.dispatch_errors,
            "; ".join(service.dispatch_errors))


def ledger_checks(r: Results) -> None:
    _compatibility, _compose, _control, execution, ledger, protocol = _modules()
    scratch = tempfile.mkdtemp(prefix="minipaint-ledger-")

    book = ledger.Ledger(root=scratch, instance="one")
    record = book.reserve("a" * 32, model_type="t2v", residency_key="t2v||")
    r.check("a reservation is accepted and written before anything is submitted",
            record["state"] == protocol.EXEC_ACCEPTED and (book.path).exists())
    r.check("and it names the run that made it", record["instance"] == "one")

    stored = json.loads(book.path.read_text(encoding="utf-8"))
    r.check("the reservation is on disk, not only in memory",
            any(item.get("execution_id") == "a" * 32 for item in stored["records"]), str(stored)[:120])

    book.update("a" * 32, state=protocol.EXEC_DONE, generated_files=["/out/a.mp4"])
    r.check("a terminal record carries its files", book.get("a" * 32)["generated_files"] == ["/out/a.mp4"])
    book.update("a" * 32, state=protocol.EXEC_RUNNING)
    r.check("and never moves again: a stale reading cannot un-finish a job",
            book.get("a" * 32)["state"] == protocol.EXEC_DONE)

    r.check("a terminal record can be let go once Forge has it", book.forget("a" * 32) is True and book.get("a" * 32) is None)
    book.reserve("b" * 32)
    r.check("a live one cannot", book.forget("b" * 32) is False and book.get("b" * 32) is not None)

    # A second run of the child reads what the first left, and every
    # submission it cannot account for becomes unknown rather than absent.
    reopened = ledger.Ledger(root=scratch, instance="two")
    reopened.load()
    r.check("a new run reads the records the old one wrote", reopened.get("b" * 32) is not None)
    changed = reopened.orphan_open_records()
    r.check("and an open submission from a process that is gone becomes unknown, never a resubmission",
            changed == 1 and reopened.get("b" * 32)["state"] == protocol.EXEC_UNKNOWN)
    r.check("with the code that stops an automatic retry upstream",
            reopened.get("b" * 32)["code"] == protocol.EXECUTION_UNKNOWN)


def inline_admission_checks(r: Results) -> None:
    """Bridge 1.17.0: a job joins WanGP's queue when it is submitted, behind
    a running generation if there is one, and never takes another's place.

    Found reading Wan2GP v19 against the bridge: the command the bridge used
    to hand a job over holds the service's generation lock for the whole run
    it started, so a second Clipboard job submitted while the first one
    generated sat in WanGP's inline slot, not in its queue - the executor
    called it "never reached WanGP's queue" a minute later and it generated
    after all - and a third one written into the same slot replaced it.
    """
    compatibility, _compose, _control, execution, _ledger, protocol = _modules()

    # Wan2GP from 2026-10-26: the admitter takes the job there and then.
    runner, service, gen, book = _wangp_executor(admitter=True)
    service.gate.clear()
    _submit(runner, "a" * 32)
    _wait(lambda: service.generation_running)
    _submit(runner, "b" * 32)
    r.check("a job submitted while one generates is in WanGP's queue at once, behind it",
            _queued(gen) == ["a" * 32, "b" * 32] and "inline_queue" not in gen, str((_queued(gen), gen.get("inline_queue"))))
    r.check("taken through WanGP's own admitter, with no command left waiting on the run",
            service.admits == 2 and service.commands == [], str((service.admits, service.commands)))
    r.check("and joined to the run going, not given a worker of its own", len(service.workers) == 1, str(len(service.workers)))
    service.gate.set()
    r.check("both generate, in the order they were sent", _drain(service, gen) and gen.get("file_list") == [
        f"/out/{'a' * 32}.mp4", f"/out/{'b' * 32}.mp4"], str(gen.get("file_list")))

    # Somebody else's submission in the slot - WanGP's own API session, say -
    # is waited for, under WanGP's lock, never written over.
    runner, service, gen, book = _wangp_executor(admitter=True)
    service.gate.clear()
    theirs = [{"id": 0, "params": dict(_settings(), client_id="theirs"), "plugin_data": {}}]
    gen["inline_queue"] = theirs
    threading.Timer(0.3, service.load_inline_queue).start()
    try:
        _submit(runner, "c" * 32)
        waited = ""
    except execution.ExecutionError as error:
        waited = error.code
    r.check("a slot still holding another submission is waited for and never overwritten",
            not waited and _queued(gen)[:2] == ["theirs", "c" * 32], str((waited, _queued(gen))))
    service.gate.set()
    _drain(service, gen)

    import sys as _sys
    import types as _types

    held = threading.Lock()
    fake = _types.ModuleType(compatibility.INLINE_QUEUE_LOCK_MODULE)
    setattr(fake, compatibility.INLINE_QUEUE_LOCK_NAME, held)
    previous = _sys.modules.get(compatibility.INLINE_QUEUE_LOCK_MODULE)
    _sys.modules[compatibility.INLINE_QUEUE_LOCK_MODULE] = fake
    try:
        r.check("the lock is WanGP's own when WanGP has it loaded, so its API sessions and the bridge take turns",
                runner.compat.inline_queue_lock() is held)
        runner, service, gen, book = _wangp_executor(admitter=True)
        service.gate.clear()
        held.acquire()
        done = threading.Event()
        threading.Thread(target=lambda: (_submit(runner, "d" * 32), done.set()), daemon=True).start()
        time.sleep(0.3)
        waiting = "d" * 32 not in _queued(gen) and gen.get("inline_queue") is None and not done.is_set()
        held.release()
        done.wait(3.0)
        r.check("and a submission waits while WanGP holds it, then goes in",
                waiting and _queued(gen) == ["d" * 32], str((waiting, _queued(gen))))
        service.gate.set()
        _drain(service, gen)
    finally:
        if previous is None:
            _sys.modules.pop(compatibility.INLINE_QUEUE_LOCK_MODULE, None)
        else:
            _sys.modules[compatibility.INLINE_QUEUE_LOCK_MODULE] = previous
    r.check("without it, the bridge's own lock, so its submissions at least never collide",
            runner.compat.inline_queue_lock() is not held and hasattr(runner.compat.inline_queue_lock(), "acquire"))

    # A Wan2GP from before the admitter: the command, which loads the slot
    # only once the run it started is over.
    runner, service, gen, book = _wangp_executor(admitter=False)
    service.gate.clear()
    _submit(runner, "e" * 32)
    _wait(lambda: service.generation_running)
    _submit(runner, "f" * 32)
    _wait(lambda: len(service.commands) == 2)
    r.check("on an older WanGP the second job waits in the slot while the first generates (WanGP's own command)",
            gen.get("inline_queue") is not None and _queued(gen) == ["e" * 32], str((_queued(gen), bool(gen.get("inline_queue")))))
    try:
        _submit(runner, "0" * 32)
        refused = ""
    except execution.ExecutionError as error:
        refused = error.code
    r.check("and a third is refused as busy rather than written over it", refused == compatibility.QUEUE_BUSY, refused)
    r.check("refused before anything is recorded, so Forge's retry is a submission and not a reading of 'failed'",
            book.get("0" * 32) is None, str(book.get("0" * 32)))
    r.check("the one waiting in the slot is still the second job", (gen.get("inline_queue") or [{}])[0].get("params", {}).get(
        "client_id") == "f" * 32, str(gen.get("inline_queue")))
    service.gate.set()
    _wait(lambda: "inline_queue" not in gen and "f" * 32 in (gen.get("file_list") or []) or
          f"/out/{'f' * 32}.mp4" in (gen.get("file_list") or []))
    _submit(runner, "0" * 32)
    r.check("once WanGP has loaded it the retry goes in, and nothing was lost",
            _drain(service, gen, timeout=5.0) and gen.get("file_list") == [
                f"/out/{'e' * 32}.mp4", f"/out/{'f' * 32}.mp4", f"/out/{'0' * 32}.mp4"], str(gen.get("file_list")))

    # A queue left holding a task with no worker is started again, through
    # start_generation where WanGP has it: the command's loader, given an
    # empty slot and no file, only writes a warning to WanGP's console.
    runner, service, gen, book = _wangp_executor(admitter=True)
    gen["queue"].append({"id": 1, "params": dict(_settings(), client_id="stranded"), "plugin_data": {}})
    r.check("a stranded queue is restarted by starting a worker, not by running the loader over nothing",
            runner._retrigger(service, "s" * 32) and service.commands == [] and _drain(service, gen), str(service.commands))


def idempotency_checks(r: Results) -> None:
    """The one guarantee WanGP itself cannot make: submit twice, generate once."""
    _compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    runner, service, gen, book = _executor()
    service.gate.clear()

    first = _submit(runner, "a" * 32)
    before = len(gen["queue"])
    second = _submit(runner, "a" * 32)
    r.check("a repeated submission is answered from the ledger",
            second["execution_id"] == first["execution_id"] and len(gen["queue"]) == before, str(gen["queue"]))
    r.check("and never asks WanGP a second time", len(service.commands) == 1, str(service.commands))

    # The order that matters: the record exists before the submission does.
    order = []
    original = book.reserve

    def watched(execution_id, **keywords):
        order.append("reserve")
        return original(execution_id, **keywords)

    book.reserve = watched
    original_command = service.command

    def watched_command(name, payload=None):
        order.append("submit")
        return original_command(name, payload)

    service.command = watched_command
    _submit(runner, "b" * 32)
    r.check("the ledger record is written before the submission, not after", order == ["reserve", "submit"], str(order))
    service.gate.set()
    _drain(service, gen)


# ------------------------------------------------------------- the surface --


def surface_checks(r: Results) -> None:
    """The transport: authenticated, refusing before it reads, and honest."""
    compatibility, _compose, control, _execution, _ledger, protocol = _modules()
    scratch = tempfile.mkdtemp(prefix="minipaint-surface-")
    port = _free_port()
    environ = _environ(scratch, port)
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    compat = compatibility.Compatibility(
        host=compatibility.Host(FakeHost({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"]})),
        environ=environ,
    )
    compat.declare_globals()
    surface = control.ControlSurface(compat, environ=environ, note=lambda _text: None)
    r.check("the surface will not open without everything it needs",
            control.ControlSurface(compat, environ={}, note=lambda _t: None).usable()[0] is False)
    r.check("nor without a credential",
            control.ControlSurface(compat, environ=dict(environ, **{compatibility.ENV_BRIDGE_SECRET: ""}), note=lambda _t: None).usable()[0] is False)
    r.check("it opens when they are all there", surface.start() is True and surface.listening)

    def call(operation, payload=None, secret="s3cr3t", method="POST"):
        url = f"http://127.0.0.1:{port}{protocol.CONTROL_PREFIX}/{operation}"
        data = json.dumps(payload or {}).encode() if method == "POST" else None
        request = urllib.request.Request(url, data=data, method=method)
        if secret:
            request.add_header(protocol.CONTROL_SECRET_HEADER, secret)
        request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    try:
        status, body = call(protocol.CONTROL_HELLO, method="GET")
        r.check("hello answers what this child is and whether it can take a job",
                status == 200 and body["service"] is True and body["control_version"] == protocol.CONTROL_VERSION, str(body)[:160])
        r.check("and names the Wan2GP revision it was proven against",
                body["wan2gp_revision_pinned"] == compatibility.WAN2GP_EXECUTION_REVISION)

        status, body = call(protocol.CONTROL_HELLO, secret="", method="GET")
        r.check("no credential is refused", status == 401 and body["code"] == protocol.CONTROL_UNAUTHORISED, str(body))
        status, body = call(protocol.CONTROL_HELLO, secret="wrong", method="GET")
        r.check("a wrong credential is refused", status == 401 and body["code"] == protocol.CONTROL_UNAUTHORISED, str(body))
        status, body = call("generate")
        r.check("an operation that is not one is not found, so a probe learns nothing",
                status == 404, f"{status} {body}")

        # The credential is compared before the body is read: an unauthorised
        # caller never gets to hand this process a megabyte to parse.
        url = f"http://127.0.0.1:{port}{protocol.CONTROL_PREFIX}/{protocol.CONTROL_SUBMIT}"
        request = urllib.request.Request(url, data=b'{"x":' + b"1" * 4096 + b"}", method="POST")
        request.add_header("Content-Type", "application/json")
        try:
            urllib.request.urlopen(request, timeout=5)
            refused = False
        except urllib.error.HTTPError as error:
            refused = error.code == 401
        r.check("an unauthorised body is refused rather than parsed", refused)

        service.forms["t2v"] = {"steps": 42, "image_prompt_type": "S", "client_id": "somebody-elses-page"}
        status, body = call(protocol.CONTROL_COMPOSE, {"model_type": "t2v"})
        r.check("compose returns the form the user last committed for that model",
                status == 200 and body["settings"]["steps"] == 42 and body["source"] == protocol.BASE_RECORDED, str(body)[:200])
        r.check("and strips the composing page's client id, which is never this job's",
                "client_id" not in body["settings"])
        r.check("and never carries a session handle across the wire", "state" not in body["settings"])

        service.forms.pop("t2v")
        status, body = call(protocol.CONTROL_COMPOSE, {"model_type": "t2v"})
        r.check("a model with no committed form falls back to factory defaults and says which",
                status == 409 or body.get("source") in (protocol.BASE_FACTORY, ""), str(body)[:160])

        status, body = call(protocol.CONTROL_SUBMIT, {"execution_id": "a" * 32, "settings": _settings(), "prompt": "go"})
        r.check("a submission is recorded and answered at once",
                status == 200 and body["record"]["execution_id"] == "a" * 32, str(body)[:160])
        r.check("and the handler did not wait for the generation",
                body["record"]["state"] in (protocol.EXEC_ACCEPTED, protocol.EXEC_QUEUED, protocol.EXEC_RUNNING, protocol.EXEC_DONE))

        status, body = call(protocol.CONTROL_STATUS, {"execution_ids": ["a" * 32, "9" * 32]})
        r.check("status answers for every id asked about", status == 200 and len(body["records"]) == 2, str(body)[:160])
        r.check("and a submission it has no record of is unknown, never 'did not happen'",
                body["records"]["9" * 32]["state"] == protocol.EXEC_UNKNOWN)

        status, body = call(protocol.CONTROL_SUBMIT, {"execution_id": "nope", "settings": _settings()})
        r.check("a malformed submission is refused", status == 400, f"{status} {body}")
        status, body = call(protocol.CONTROL_SUBMIT, {"execution_id": "b" * 32, "settings": {}})
        r.check("and one with no settings too - a job never runs at whatever generate_media defaults to",
                status == 400, f"{status} {body}")
    finally:
        surface.stop()
    r.check("the surface closes cleanly", surface.listening is False)


# -------------------------------------------------------------- the media --


def media_checks(r: Results) -> None:
    """The job's own pictures, and the flags that describe them."""
    compatibility, _compose, _control, _execution, _ledger, _protocol = _modules()
    compat = _compat()

    # A base composed while the user had a start and an end frame selected,
    # and a job that supplies only a start frame. The flags must describe the
    # job's pictures, not the base's: WanGP's own back-fill only ADDS flags
    # implied by media that is present and never removes one whose media is
    # gone, so an inherited "E" would reach generation claiming a last frame
    # this job does not have.
    settings = _settings(image_prompt_type="SE", image_start="/theirs/a.png", image_end="/theirs/b.png")
    switched = compat.apply_media_to_settings(settings, {"start": ["/ours/one.png"]})
    r.check("the job's own picture replaces the base's", settings["image_start"] == "/ours/one.png")
    r.check("a slot this job does not fill is cleared, not inherited", settings["image_end"] is None)
    r.check("and the flags are recomputed from what is actually there",
            settings["image_prompt_type"] == "S", settings["image_prompt_type"])
    r.check("nothing is reported as switched when the base already had that slot on",
            switched == [], str(switched))

    settings = _settings(image_prompt_type="")
    switched = compat.apply_media_to_settings(settings, {"start": ["/ours/one.png"], "end": ["/ours/two.png"]})
    r.check("a slot the base did not have on is switched on, and said so",
            switched == ["start_frame", "end_frame"], str(switched))
    r.check("both frames switch their own flags on",
            set(settings["image_prompt_type"]) == {"S", "E"}, settings["image_prompt_type"])

    settings = _settings()
    compat.apply_media_to_settings(settings, {"references": ["/ours/r1.png", "/ours/r2.png"]})
    r.check("references are a list", settings["image_refs"] == ["/ours/r1.png", "/ours/r2.png"])

    # Only the letter strings belong in a settings dict; the radio and the
    # checkbox are controls a person operates to produce them.
    r.check("no page-only control leaks into the settings",
            not any(key.endswith("_radio") or key.endswith("_endcheckbox") for key in settings), str(sorted(settings)))


def client_id_checks(r: Results) -> None:
    """The execution id reaches WanGP as the task's own client id.

    Not a nicety. A composed base carries the *composing page's* client id,
    WanGP routes a generation's returned artifacts by that key, and an
    adapter that did not overwrite it would hand this job's files to somebody
    else's request.
    """
    runner, service, gen, _book = _executor()
    service.gate.clear()
    request = {"execution_id": "a" * 32, "settings": _settings(client_id="somebody-elses-page"), "media": {}, "model_type": "", "priority": False}
    runner.submit(request)
    task = gen["queue"][0]
    r.check("the task carries this job's execution id as its client id",
            (task.get("params") or {}).get("client_id") == "a" * 32, str(task))
    service.gate.set()
    _drain(service, gen)


def model_checks(r: Results) -> None:
    """A job runs against the model it was composed for, or none."""
    _compatibility, _compose, _control, execution, ledger, protocol = _modules()
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    compat = _compat({
        "service_for": lambda *_a: service,
        "get_gen_info": lambda state: state["gen"],
        "get_model_def": lambda model_type: {"name": "T2V"} if model_type == "t2v" else None,
    })
    runner = execution.Executor(compat, ledger.Ledger(root=tempfile.mkdtemp(prefix="minipaint-model-"), instance="i"), environ={})
    service.gate.clear()
    runner.submit({"execution_id": "a" * 32, "settings": _settings(), "media": {}, "model_type": "t2v", "priority": False})
    r.check("a model this WanGP has is submitted", len(gen["queue"]) == 1, str(gen["queue"]))
    refused = ""
    try:
        runner.submit({"execution_id": "b" * 32, "settings": _settings(), "media": {}, "model_type": "gone", "priority": False})
    except execution.ExecutionError as error:
        refused = error.code
    r.check("a model it no longer has is refused, never quietly swapped for the current one",
            refused == protocol.MODEL_UNAVAILABLE, refused)
    service.gate.set()
    _drain(service, gen)


def cancellation_checks(r: Results) -> None:
    """Ours stops; whatever is not ours is never disturbed."""
    _compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    runner, service, gen, _book = _executor()
    service.gate.clear()
    gen["queue"].append({"id": 0, "params": {"client_id": "user"}})
    service.start_generation()
    _submit(runner, "a" * 32)
    record = runner.cancel("a" * 32)
    r.check("a waiting task of ours is removed from the shared queue",
            record["state"] == protocol.EXEC_CANCELLED
            and not any((task.get("params") or {}).get("client_id") == "a" * 32 for task in gen["queue"]), str(gen["queue"]))
    r.check("and the user's own running task is untouched",
            (gen["queue"][0].get("params") or {}).get("client_id") == "user" and service.aborted == 0, str(gen["queue"]))
    service.gate.set()
    _drain(service, gen)

    # A cancel of a task at the head, while it is generating, is ours to
    # abort - and only because it is ours.
    runner, service, gen, _book = _executor()
    service.gate.clear()
    _submit(runner, "b" * 32)
    time.sleep(0.05)
    gen["in_progress"] = True
    runner.cancel("b" * 32)
    r.check("a generating task of ours is aborted through WanGP's own control", service.aborted == 1, str(service.aborted))
    service.gate.set()
    _drain(service, gen)


def unavailable_checks(r: Results) -> None:
    """A build without the arbiter refuses rather than running beside it."""
    _compatibility, _compose, _control, execution, ledger, protocol = _modules()
    compat = _compat({})  # no service_for, no importable hybrid module here
    runner = execution.Executor(compat, ledger.Ledger(root=tempfile.mkdtemp(prefix="minipaint-none-"), instance="i"), environ={})
    ok, code = runner.available()
    r.check("a build whose generation service cannot be reached says so",
            ok is False and code == protocol.SERVICE_UNAVAILABLE, code)
    refused = ""
    try:
        _submit(runner, "a" * 32)
    except execution.ExecutionError as error:
        refused = error.code
    r.check("and refuses the submission rather than falling back to a path beside the arbiter",
            refused == protocol.SERVICE_UNAVAILABLE, refused)


def flush_checks(r: Results) -> None:
    """Committing the page's live form: a write, and never a silent one.

    A job composes from the form Wan2GP recorded process-wide, and that is
    only written when the user commits one - Generate, Add to Queue in WanGP
    itself, a LoRA set applied, a model switched. A weight dragged and then
    left alone is in the browser and nowhere else, so the flush exists to let
    a page hand those values over before it walks away.

    What is asserted is the two things that make it safe rather than the fact
    that it writes: that a probe does not write (or every poll would restart
    the wait it exists to end), and that a page mid settings-load is refused
    rather than flushed - ``ignore_save_form`` is a one-shot suppression that
    a settings load sets so the model switch behind it cannot clobber what was
    just loaded, and a flush that popped it would hand that clobber to the
    user as their own press.
    """
    compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    scratch = tempfile.mkdtemp(prefix="minipaint-flush-")
    environ = _environ(scratch)
    # WanGP as it is: its generation record carries no model, and no module
    # global names one. Each page's state does, and ``get_state_model_type``
    # - WanGP's own, copied - is how its handlers read it, the edited task's
    # model while the Edit form is the one in use. Until bridge 1.17.0 these
    # checks planted ``gen["model_type"]``, which WanGP has never written,
    # and passed while every real flush answered "unavailable".
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    service.forms["t2v"] = {"steps": 30, "loras_multipliers": "0.5"}
    host = compatibility.Host(FakeHost({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"],
                                        "get_state_model_type": _state_model_type}))
    compat = compatibility.Compatibility(host=host, environ=environ)
    compat.declare_globals()
    # The bridge object itself, with its components resolved the way a real
    # page resolves them: ``save_form_trigger`` is handed over by variable
    # name like every other one, which is the whole reason it needs no elem_id.
    bridge = _bridge_class()(host=host, environ=environ)
    bridge.declare()
    bridge.compat.host.accept_components({"save_form_trigger": _Component()})
    bridge.resolve()

    before = compat.recorded_fingerprint(service, "t2v")
    r.check("a recorded form has a fingerprint, so a flush can be observed rather than assumed", len(before) == 32, before)
    service.forms["t2v"] = {"steps": 30, "loras_multipliers": "0.9"}
    r.check("and the fingerprint moves when the recorded form does",
            compat.recorded_fingerprint(service, "t2v") != before)
    r.check("a model with nothing recorded has no fingerprint rather than a made-up one",
            compat.recorded_fingerprint(service, "nothing-recorded") == "")

    page = {"gen": gen, "model_type": "t2v"}
    answer, writes = bridge.flush({}, {compatibility.SESSION_STATE: page})
    r.check("on a WanGP whose record names no model, a press still asks WanGP to commit the page's form",
            answer["flush"] == protocol.FLUSH_REQUESTED and compatibility.SAVE_FORM_TRIGGER in (writes or {}), str(answer))
    r.check("by writing the trigger WanGP already wires to save_inputs, not by reading ninety components",
            list((writes or {}).keys()) == [compatibility.SAVE_FORM_TRIGGER], str(writes))
    r.check("and it is looked for under the page's own model, the key save_inputs records under",
            answer.get("model_type") == "t2v" and answer.get("fingerprint") == compat.recorded_fingerprint(service, "t2v"),
            str(answer))

    editing = {"gen": gen, "model_type": "t2v", "active_form": "edit", "edit_model_type": "i2v"}
    answer, writes = bridge.flush({}, {compatibility.SESSION_STATE: editing})
    r.check("a page on its Edit form saves under the edited task's model, as WanGP's own save does",
            answer.get("model_type") == "i2v" and writes, str(answer))

    answer, writes = bridge.flush({"probe": True}, {compatibility.SESSION_STATE: page})
    r.check("a probe writes nothing, so polling cannot restart the wait it is ending",
            writes is None, str(writes))

    nowhere, writes = bridge.flush({}, {compatibility.SESSION_STATE: {"gen": gen}})
    r.check("a page that names no model, on a WanGP that never chose one, is unavailable and writes nothing",
            nowhere["flush"] == protocol.FLUSH_UNAVAILABLE and writes is None, str(nowhere))

    # With no page to ask - a server-side compose of a job that named no
    # model, the control surface's hello - the answer is WanGP's own record
    # of the last model chosen, which it writes on every switch.
    config = {"last_model_type": "i2v"}
    remembered = compatibility.Compatibility(host=compatibility.Host(FakeHost({
        "service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"], "server_config": config})),
        environ=environ)
    remembered.declare_globals()
    r.check("with no page to ask, the model is the one WanGP last switched to (server_config's last_model_type)",
            remembered.current_model_type(service) == "i2v" and compat.current_model_type(service) == "",
            str((remembered.current_model_type(service), compat.current_model_type(service))))
    config["last_model_type"] = "t2v"
    r.check("read live, not copied at start: a switch made after the plugin loaded is the answer",
            remembered.current_model_type(service) == "t2v", remembered.current_model_type(service))

    live = {compatibility.SESSION_STATE: {"gen": gen, "model_type": "t2v", "ignore_save_form": True}}
    suppressed, writes = bridge.flush({}, live)
    r.check("a page mid settings-load is refused rather than flushed",
            suppressed["flush"] == protocol.FLUSH_SUPPRESSED and writes is None, str(suppressed))
    r.check("and the suppression is left for WanGP's own save to consume, not eaten by the refusal",
            live[compatibility.SESSION_STATE].get("ignore_save_form") is True,
            str(live[compatibility.SESSION_STATE]))


def commit_count_checks(r: Results) -> None:
    """Bridge 1.16.0: every save WanGP makes of a form is counted.

    The fingerprint moves only when the recorded values do, so a save that
    found the record already current looked exactly like a save that never
    ran, and the page, out of time, took "nothing moved" for "nothing to
    carry" - which is how a job came to run at the last run's settings while
    other settings were on screen. A count moves on every save, whatever it
    saved, so the page can tell a save that landed from one that did not.

    What is asserted beside that: the count is per model, WanGP's own call
    goes through exactly as it was made (its record written, its answer
    returned, its keywords kept, a raise not counted), a reloaded plugin finds
    the counts already there instead of wrapping its own wrapper, and every
    flush answer - press and probe - carries the count.
    """
    compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    scratch = tempfile.mkdtemp(prefix="minipaint-commits-")
    environ = _environ(scratch)
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    service.forms["t2v"] = {"steps": 30, "loras_multipliers": "0.5"}
    original = service.record_model_form
    host = compatibility.Host(FakeHost({"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"],
                                        "get_state_model_type": _state_model_type}))
    compat = compatibility.Compatibility(host=host, environ=environ)
    compat.declare_globals()

    r.check("before anything is saved the count is zero, not missing",
            compat.commit_count(service, "t2v") == 0, str(compat.commit_count(service, "t2v")))
    r.check("and WanGP's method is wrapped on its one instance, carrying the counts",
            service.record_model_form is not original
            and isinstance(getattr(service.record_model_form, compatibility.COMMITS_ATTRIBUTE, None),
                           compatibility.CommitCounts))

    fingerprint = compat.recorded_fingerprint(service, "t2v")
    service.record_model_form("t2v", {"steps": 30, "loras_multipliers": "0.5"})
    r.check("a save of the values already recorded leaves the fingerprint where it was",
            compat.recorded_fingerprint(service, "t2v") == fingerprint)
    r.check("and still moves the count: a save is seen to land whatever it saved",
            compat.commit_count(service, "t2v") == 1, str(compat.commit_count(service, "t2v")))

    service.record_model_form("i2v", {"steps": 8})
    r.check("the count is per model: another model's save moves only its own",
            compat.commit_count(service, "t2v") == 1 and compat.commit_count(service, "i2v") == 1,
            str((compat.commit_count(service, "t2v"), compat.commit_count(service, "i2v"))))

    answer = service.record_model_form(model_type="t2v", values={"steps": 12})
    r.check("WanGP's call goes through as it was made: keywords kept, the record written, its answer returned",
            service.forms["t2v"] == {"steps": 12} and answer is None and compat.commit_count(service, "t2v") == 2,
            str((service.forms.get("t2v"), compat.commit_count(service, "t2v"))))

    wrapper = service.record_model_form
    reloaded = compatibility.Compatibility(host=host, environ=environ)
    reloaded.declare_globals()
    reloaded.commit_count(service, "t2v")
    compat.commit_count(service, "t2v")
    service.record_model_form("t2v", {"steps": 12})
    r.check("a reloaded plugin finds the counts already there rather than wrapping the wrapper",
            service.record_model_form is wrapper and reloaded.commit_count(service, "t2v") == 3,
            str(reloaded.commit_count(service, "t2v")))

    class Failing:
        def record_model_form(self, model_type, values):
            raise RuntimeError("disk full")

    failing = Failing()
    compat.commit_count(failing, "t2v")
    try:
        failing.record_model_form("t2v", {})
    except RuntimeError:
        raised = True
    else:
        raised = False
    r.check("a save that raises is passed on to WanGP and counts nothing",
            raised and compat.commit_count(failing, "t2v") == 0, str(compat.commit_count(failing, "t2v")))

    class Slotted:
        __slots__ = ()

        def record_model_form(self, model_type, values):
            return None

    class Bare:
        pass

    r.check("no count without a service, a model, a method to count or an instance that takes the wrapper - "
            "and the page then reads the fingerprint as it always did",
            compat.commit_count(None, "t2v") is None and compat.commit_count(service, "") is None
            and compat.commit_count(Bare(), "t2v") is None and compat.commit_count(Slotted(), "t2v") is None)

    bridge = _bridge_class()(host=host, environ=environ)
    bridge.declare()
    bridge.compat.host.accept_components({"save_form_trigger": _Component()})
    bridge.resolve()
    pressed, writes = bridge.flush({}, {compatibility.SESSION_STATE: {"gen": gen, "model_type": "t2v"}})
    r.check("a flush's press says how many saves there have been before it writes the trigger",
            pressed["flush"] == protocol.FLUSH_REQUESTED and pressed.get("commits") == 3 and writes, str(pressed))
    service.record_model_form("t2v", {"steps": 12})
    looked, writes = bridge.flush({"probe": True}, {compatibility.SESSION_STATE: {"gen": gen, "model_type": "t2v"}})
    r.check("and the probe after WanGP's save says one more, with the fingerprint unmoved",
            looked.get("commits") == 4 and looked.get("fingerprint") == pressed.get("fingerprint") and writes is None,
            str(looked))

    # WanGP's console: what the flush did and the count, never the digest.
    plugin = sys.modules[type(bridge).__module__]
    line = plugin._summary("flush", dict(looked), 0.003)
    r.check("the console line for a flush says what it did and how many saves were counted, never the fingerprint",
            line.startswith("flush: requested in ") and "4 save(s)" in line
            and str(looked.get("fingerprint")) not in line and "receiver" not in line, line)


def press_check_checks(r: Results) -> None:
    """Bridge 1.16.0: would WanGP take this job? Its own check, nothing queued.

    Asked for: "if the settings are invalid, and prevents generation, I
    would like those to get an error when adding to queue or press auto."
    WanGP checks a task only when its queue loader unpacks it, and skips one
    that fails, so a job at settings it would not generate with used to be
    submitted and called refused a minute later. The check runs the loader's
    steps on a copy of the task ``submit`` would build - the model type, the
    pictures opened, ``validate_task`` - and queues and records nothing.
    """
    compatibility, _compose, control, execution, ledger, protocol = _modules()
    scratch = tempfile.mkdtemp(prefix="minipaint-check-")
    environ = _environ(scratch, _free_port())
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    seen = {"tasks": [], "states": [], "loaded": [], "extracted": []}
    verdict = {"error": "", "raise": None}

    def validate_task(task, state):
        seen["tasks"].append(task)
        seen["states"].append(state)
        if verdict["raise"] is not None:
            raise verdict["raise"]
        if verdict["error"]:
            return None, verdict["error"]
        return dict(task["params"]), ""

    def extract(params, state, prefix):
        seen["extracted"].append(prefix)
        return params.get("model_type"), None

    def has_paths(params):
        return any(isinstance(params.get(key), str) and params[key] for key in ("image_start", "image_end")) \
            or bool(params.get("image_refs"))

    def load(params, base, cache, prefix):
        # WanGP's own: a path becomes the image the check reads.
        seen["loaded"].append(prefix)
        for key in ("image_start", "image_end"):
            if isinstance(params.get(key), str):
                params[key] = ("image", os.path.basename(params[key]))
        if params.get("image_refs"):
            params["image_refs"] = [("image", os.path.basename(item)) for item in params["image_refs"]]

    wangp = {"service_for": lambda *_a: service, "get_gen_info": lambda state: state["gen"],
             "validate_task": validate_task, "_extract_model_type": extract,
             "_task_has_path_attachments": has_paths, "_load_task_attachments": load,
             "get_model_def": lambda model_type: {"name": model_type} if model_type == "t2v" else None}

    def runner_with(globals_map):
        compat = compatibility.Compatibility(host=compatibility.Host(FakeHost(globals_map)), environ=environ)
        compat.declare_globals()
        return execution.Executor(compat, ledger.Ledger(root=scratch, instance="i" * 32), environ=environ)

    runner = runner_with(wangp)
    picture = "c" * 32
    (pathlib.Path(scratch) / (picture + ".png")).write_bytes(b"\x89PNG")

    def job(**extra):
        request = {"execution_id": "a" * 32, "settings": _settings(steps=8), "media": {"start": picture},
                   "model_type": "t2v", "prompt": "a cat on a mat"}
        request.update(extra)
        return request

    answer = runner.validate(job())
    task = seen["tasks"][-1] if seen["tasks"] else {}
    params = task.get("params") or {}
    r.check("a job WanGP would take is checked and passes",
            answer == {"ok": True, "checked": True, "valid": True, "error": ""}, str(answer))
    r.check("checked as submit would queue it: its prompt, its model, its id as the client id, its picture",
            params.get("prompt") == "a cat on a mat" and params.get("model_type") == "t2v" and params.get("client_id") == "a" * 32
            and params.get("steps") == 8 and params.get("image_start") == ("image", picture + ".png"), str(params)[:300])
    r.check("after the loader's own steps, in its order: the model type, the pictures opened, then the check",
            seen["extracted"] == [execution.CHECK_LOG_PREFIX] and seen["loaded"] == [execution.CHECK_LOG_PREFIX]
            and task.get(compatibility.PLUGIN_DATA_KEY) == {}, str((seen["extracted"], seen["loaded"])))
    r.check("handed the state the shared record lives in, as the loader hands its page's",
            seen["states"][-1] is service._state and params.get("state") is service._state)
    r.check("and nothing is queued or recorded: no inline queue, no task, no ledger record, no command",
            "inline_queue" not in gen and gen["queue"] == [] and not runner.ledger.records() and service.commands == [],
            str((gen.keys(), service.commands)))

    verdict["error"] = "Prompt cannot be empty."
    answer = runner.validate(job(prompt=""))
    r.check("a job WanGP would not take is answered with WanGP's own reason",
            answer == {"ok": True, "checked": True, "valid": False, "error": "Prompt cannot be empty."}, str(answer))
    verdict["error"] = ""

    verdict["raise"] = KeyError("resolution")
    answer = runner.validate(job())
    r.check("an error WanGP raises inside its own check is a refusal, as its loader's would be, in its words",
            answer.get("checked") is True and answer.get("valid") is False
            and answer.get("error", "").startswith("WanGP's own check of these settings failed: KeyError"), str(answer))
    verdict["raise"] = None

    asked = len(seen["tasks"])
    answer = runner.validate(job(media={"start": "d" * 32}))
    r.check("a picture that is gone is refused as submit would refuse it, before WanGP is asked",
            answer.get("checked") is True and answer.get("valid") is False and "no longer there" in answer.get("error", "")
            and len(seen["tasks"]) == asked, str(answer))
    answer = runner.validate(job(model_type="nope"))
    r.check("and so is a model this WanGP does not have",
            answer.get("valid") is False and "not a model this WanGP has" in answer.get("error", "")
            and len(seen["tasks"]) == asked, str(answer))

    answer = runner_with({key: value for key, value in wangp.items() if key != "validate_task"}).validate(job())
    r.check("a WanGP with no check of its own cannot be asked: not checked, never valid, and the press goes ahead",
            answer.get("checked") is False and answer.get("valid") is False and "validate_task" in answer.get("diagnosis", ""),
            str(answer))
    answer = runner_with({key: value for key, value in wangp.items() if key != "_load_task_attachments"}).validate(job())
    r.check("nor one that cannot open the job's pictures the way its loader does",
            answer.get("checked") is False and "_load_task_attachments" in answer.get("diagnosis", ""), str(answer))
    answer = runner_with({key: value for key, value in wangp.items() if key != "_load_task_attachments"}).validate(
        job(media={}))
    r.check("while a job with no picture needs no loader to be checked",
            answer.get("checked") is True and answer.get("valid") is True, str(answer))

    surface = control.ControlSurface(runner.compat, environ=environ, note=lambda _text: None)
    r.check("the surface opens for the check", surface.start() is True)
    try:
        r.check("its hello says it answers the check, so Forge asks it",
                surface.hello().get("capabilities", {}).get("validate") is True
                and protocol.normalize_control_hello(surface.hello())["capabilities"]["validate"] is True,
                str(surface.hello().get("capabilities")))
        status, body = surface.dispatch(protocol.CONTROL_VALIDATE, job())
        r.check("and answers it over the control plane, normalised as Forge reads it",
                status == 200 and protocol.normalize_validate_answer(body) == {
                    "ok": True, "checked": True, "valid": True, "error": "", "diagnosis": "", "code": "", "message": ""},
                str((status, body)))
        status, body = surface.dispatch(protocol.CONTROL_VALIDATE, {"settings": {}})
        r.check("a check that does not name a job as a submission would is refused, nothing asked",
                status == 400 and body.get("ok") is False, str((status, body)))
    finally:
        surface.stop()

    r.check("Forge's reading of an answer can never mistake a missing verdict for one",
            protocol.normalize_validate_answer({"ok": True})["valid"] is False
            and protocol.normalize_validate_answer({"ok": True})["checked"] is False
            and protocol.normalize_validate_answer({"ok": True, "checked": True, "valid": False})["error"]
            == "WanGP's check refused the task"
            and protocol.normalize_validate_answer({"ok": True, "checked": False, "valid": True})["valid"] is False)

    # A submission WanGP's loader skipped: failed at once, in WanGP's words,
    # rather than as a task that never arrived once a minute had passed.
    tracked_gen = {"queue": [], "in_progress": False}
    tracker, tracked_service, tracked_gen, book = _executor(tracked_gen)
    tracked_service.loader_refuses = "You must provide a Start Image"
    _submit(tracker, "e" * 32)
    tracker._tick()
    record = book.get("e" * 32) or {}
    r.check("a task WanGP skipped fails at the next look, with WanGP's reason, not after the minute's grace",
            record.get("state") == protocol.EXEC_FAILED and record.get("code") == compatibility.WANGP_VALIDATION_REFUSED
            and "You must provide a Start Image" in str(record.get("message")), str(record))
    tracker.stop()


def session_checks(r: Results) -> None:
    """Bridge 1.8.0: the page's Gradio session, reported and guarded.

    WHAT THIS EXISTS TO CATCH.

    Gradio 5 marks a page's session closed the moment its heartbeat stream
    ends - for any reason - and nothing marks it open when the browser's
    EventSource reconnects a second later; a background task then deletes
    the closed session's state as soon as it is more than an hour old. An
    embedded WanGP page's heartbeat rides Forge's connection through the
    proxy, so a blip that standalone WanGP never sees turns, an hour into a
    session, into a page that answers everything and does nothing. The guard
    wraps two of Gradio's own objects: the heartbeat route, so a reconnect
    reopens the session and every beat is remembered; and the expiry, so a
    session heard within the grace is never expired. And every hello marks
    the page's state, so a state that lost its marker after a drop is
    reported as reset - once on the console, and on every answer.
    """
    import asyncio

    compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    added = str(BRIDGE_DIR) not in sys.path
    if added:
        sys.path.insert(0, str(BRIDGE_DIR))
    try:
        import session_guard
    finally:
        if added and str(BRIDGE_DIR) in sys.path:
            sys.path.remove(str(BRIDGE_DIR))

    notes = []
    clock = {"now": 1000.0}
    guard = session_guard.SessionGuard(notes.append, clock=lambda: clock["now"])

    class Session:
        def __init__(self):
            self.is_closed = False

    class Holder:
        def __init__(self):
            self.session_data = {"abc": Session()}
            self.deleted = []

        def delete_state(self, session_id, expired_only=False):
            self.deleted.append((session_id, expired_only))

    sent = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"data: ALIVE\n\n", "more_body": True})
        await send({"type": "http.response.body", "body": b"data: ALIVE\n\n", "more_body": True})

    class Route:
        path = "/gradio_api/heartbeat/{session_hash}"

    class Other:
        path = "/gradio_api/queue/data"

    route = Route()
    route.app = inner
    other = Other()
    other.app = inner

    class Router:
        routes = [other, route]

    class App:
        state_holder = Holder()
        router = Router()

    app = App()
    r.check("the guard installs on a Gradio-shaped app, wrapping the heartbeat route's app",
            guard.install(app) is True and guard.installed and route.app is not inner and other.app is inner, guard.install_note)
    r.check("and says so once, naming the grace", sum("session guard: Gradio's heartbeat route is wrapped" in n for n in notes) == 1, str(notes))

    scope = {"type": "http", "path_params": {"session_hash": "abc"}}

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    asyncio.run(route.app(scope, receive, send))
    r.check("beats pass through untouched",
            [m.get("type") for m in sent] == ["http.response.start", "http.response.body", "http.response.body"], str(sent))
    r.check("and each beat is remembered as the moment the page was last heard", guard.recently_heard("abc") is True)
    r.check("and the stream's end is remembered too", "abc" in guard._dropped)

    # Gradio marks the session closed when the stream ends, and asks for the
    # expiry every second.
    app.state_holder.session_data["abc"].is_closed = True
    app.state_holder.delete_state("abc", expired_only=True)
    r.check("an expiry of a session heard a moment ago is skipped",
            app.state_holder.deleted == [] and guard.skipped_expiries == 1, str(app.state_holder.deleted))
    app.state_holder.delete_state("abc", expired_only=False)
    r.check("a deliberate deletion is not", app.state_holder.deleted == [("abc", False)], str(app.state_holder.deleted))

    clock["now"] += 3.0
    asyncio.run(route.app(scope, receive, send))
    r.check("a heartbeat reconnecting reopens the session Gradio had closed",
            app.state_holder.session_data["abc"].is_closed is False and guard.reopened == 1)
    r.check("and says so, with how long the stream had been gone, and no hash",
            any("heartbeat reconnected after 3s" in n and "reopened" in n and "abc" not in n for n in notes), str(notes[-1:]))

    clock["now"] += session_guard.GRACE_SECONDS + 1
    app.state_holder.deleted.clear()
    app.state_holder.delete_state("abc", expired_only=True)
    r.check("a session not heard within the grace is left to Gradio's own expiry",
            app.state_holder.deleted == [("abc", True)], str(app.state_holder.deleted))
    r.check("installing twice does nothing", guard.install(app) is True and guard.reopened == 1)

    class Empty:
        pass

    bare = session_guard.SessionGuard(notes.append)
    r.check("an app with no heartbeat route gets no guard and a reason", bare.install(Empty()) is False and bare.install_note != "")

    # -- the marker and the report ------------------------------------------
    holder = app.state_holder
    state = {"gen": {}}
    first = guard.observe("abc", state, "hello", "bsess-1", holder=holder)
    r.check("a hello marks the page's state with the bridge session",
            state.get(session_guard.MARKER_KEY) == "bsess-1" and first["reset"] is False, str(first))
    later = guard.observe("abc", state, "flush", "bsess-1", holder=holder)
    r.check("a later request from the same state is not a reset, and says how long since the page was heard",
            later["reset"] is False and later["closed"] is False and isinstance(later["silent_s"], int), str(later))
    fresh_guard = session_guard.SessionGuard(notes.append, clock=lambda: clock["now"])
    first_state = {}
    fresh_guard.observe("fresh", first_state, "hello", "b2", holder=holder)
    replaced = {}
    verdict = fresh_guard.observe("fresh", replaced, "flush", "b2", holder=holder)
    r.check("a state without the marker whose heartbeat never dropped is re-marked, not called reset",
            verdict["reset"] is False and replaced.get(session_guard.MARKER_KEY) == "b2", str(verdict))
    deleted = {"gen": {}}
    reset = guard.observe("abc", deleted, "flush", "bsess-1", holder=holder)
    r.check("a state without the marker after the heartbeat dropped is a reset", reset["reset"] is True, str(reset))
    r.check("said once, with no hash in it",
            sum("session state was reset by Gradio" in n for n in notes) == 1
            and all("abc" not in n for n in notes if "reset by Gradio" in n), str(notes))
    again = guard.observe("abc", deleted, "flush", "bsess-1", holder=holder)
    hello_again = guard.observe("abc", deleted, "hello", "bsess-1", holder=holder)
    r.check("and reported on every answer after, hellos included, until the page is a new session",
            again["reset"] is True and hello_again["reset"] is True
            and sum("session state was reset by Gradio" in n for n in notes) == 1, str(hello_again))
    holder.session_data["abc"].is_closed = True
    r.check("Gradio's own closed flag is read and reported, never written by the report",
            guard.observe("abc", deleted, "flush", "bsess-1", holder=holder)["closed"] is True
            and holder.session_data["abc"].is_closed is True)
    r.check("a request with no state and no holder is reported as nothing found",
            guard.observe("", None, "flush", "b", holder=None) == {"closed": False, "reset": False, "silent_s": None})

    # -- through the bridge itself --------------------------------------------
    scratch = tempfile.mkdtemp(prefix="minipaint-session-")
    environ = _environ(scratch)
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    host = compatibility.Host(FakeHost({"service_for": lambda *_a: service, "get_gen_info": lambda s_: s_["gen"]}))
    bridge = _bridge_class()(host=host, environ=environ)
    bridge.declare()
    bridge.compat.host.accept_components({"save_form_trigger": _Component()})
    bridge.resolve()
    bridge.state_keys = (compatibility.SESSION_STATE,) + tuple(k for k in bridge.state_keys if k != compatibility.SESSION_STATE)
    handshake = bridge.compat.handshake(bridge_session="s", environ=environ)
    r.check("the handshake offers the session capability, and the bridge is 1.25.0",
            compatibility.BRIDGE_VERSION == "1.25.0"
            and handshake["capabilities"].get("session") is True)
    r.check("and, from 1.11.0, says the page may be made compact under focus (LAYOUT_STATE)",
            handshake["capabilities"].get("layout_compact") is True, str(handshake["capabilities"]))
    r.check("and, from 1.15.0, a studio under super focus, answered with LAYOUT_RESULT",
            handshake["capabilities"].get("layout_studio") is True, str(handshake["capabilities"]))
    r.check("and, from 1.20.0, a room in the studio for the assistant's conversation and the frames read for it",
            handshake["capabilities"].get("studio_chat") is True, str(handshake["capabilities"]))
    r.check("and, from 1.21.0, which video the gallery shows, for that conversation to cut a clip of",
            handshake["capabilities"].get("studio_video") is True, str(handshake["capabilities"]))
    r.check("and, from 1.9.0 and 1.10.0, says THEME_STATE may carry the page's palette and its typeface",
            handshake["capabilities"].get("theme") is True and handshake["capabilities"].get("theme_palette") is True
            and handshake["capabilities"].get("theme_font") is True, str(handshake["capabilities"]))
    info = json.loads((BRIDGE_DIR / "plugin_info.json").read_text(encoding="utf-8"))
    r.check("and plugin_info.json says the same version twice, and lists the palette, the typeface, the compact layout, the studio, the hold, the model check, the prompt edit, the settings load, many queued at once, the studio's room, the gallery's video, a running task's progress, a file's settings, a model's table of resolutions and a run announced before it takes the card among its capabilities",
            info.get("version") == "1.25.0" and info.get("bridge_version") == "1.25.0"
            and "starts" in (info.get("capabilities") or [])
            and "settings_file" in (info.get("capabilities") or []) and "resolutions" in (info.get("capabilities") or [])
            and "queue_many" in (info.get("capabilities") or []) and "studio_chat" in (info.get("capabilities") or [])
            and "progress" in (info.get("capabilities") or [])
            and "studio_video" in (info.get("capabilities") or [])
            and "prompt_edit" in (info.get("capabilities") or []) and "layout_studio" in (info.get("capabilities") or [])
            and "settings_load" in (info.get("capabilities") or [])
            and "theme_palette" in (info.get("capabilities") or []) and "theme_font" in (info.get("capabilities") or [])
            and "layout_compact" in (info.get("capabilities") or []) and "hold" in (info.get("capabilities") or [])
            and "model_check" in (info.get("capabilities") or []), str(info))

    class GradioRequest:
        session_hash = "abc"
        request = types.SimpleNamespace(app=App())

    page_state = {"gen": gen}
    flush = json.dumps({"op": "flush", "request_id": "r1", "channel_id": "c" * 32, "probe": True})
    ack, _result = bridge.handle(flush, [page_state], "abc", GradioRequest())
    r.check("every acknowledgement carries the session report, and the first request marks the state",
            isinstance(ack.get("session"), dict) and ack["session"]["reset"] is False
            and page_state.get(session_guard.MARKER_KEY) == ack["bridge_session"], str(ack.get("session")))
    r.check("and the guard was installed from that request's app, once",
            bridge.sessions.installed is True and GradioRequest.request.app.router.routes[1].app is not inner)
    bridge.sessions.dropped("abc")
    ack2, _result = bridge.handle(flush, [{"gen": gen}], "abc", GradioRequest())
    r.check("a fresh state after a drop is answered as reset", ack2["session"]["reset"] is True, str(ack2.get("session")))
    ack3, _result = bridge.handle(flush, [page_state], "xyz", None)
    r.check("a request with no gr.Request still answers, with nothing found",
            ack3["session"] == {"closed": False, "reset": False, "silent_s": None}, str(ack3.get("session")))
    ack4, _result = bridge.handle(json.dumps({"op": "nonsense", "request_id": "r2", "channel_id": "c" * 32}), [page_state], "abc", None)
    r.check("a refused request carries it too", isinstance(ack4.get("session"), dict) and ack4.get("ok") is False, str(ack4))


def service_lookup_checks(r: Results) -> None:
    """Finding the one service from a thread with no browser session.

    THE REGRESSION THIS EXISTS FOR SHIPPED, AND FAILED EXACTLY HERE.

    Every unattended job went ``enhanced -> ensuring_wangp -> failed``, and the
    child said SERVICE_UNAVAILABLE, because the lookup could not have worked:

    *   ``service_for`` is ``state.service if isinstance(state, SharedState)
        else None``. A control-plane thread has no state by definition, so
        calling it with None - or with nothing - is answered None every time.
        It is the right answer to the question it was asked.
    *   the global cannot be requested either: Wan2GP *copies* each requested
        global onto the plugin object while the plugins load, which is before
        the generator tab is built and therefore before the service exists.
        The snapshot would be None for the life of the process.
    *   and the singleton was looked for under the wrong names in the wrong
        module. It is ``_deepy_hybrid`` in ``wgp`` - and ``wgp`` is
        ``__main__``, because Wan2GP is launched as ``python wgp.py``.

    So what is asserted is the shape of the real thing: a factory that only
    answers for a SharedState, a service that exists only as a module global,
    and a module reachable solely as ``__main__``. And that nothing here
    imports: an ``import wgp`` would not find that module object, it would run
    the whole application again inside its own process.
    """
    compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)

    class SharedState(dict):
        """Wan2GP's own: the service hangs off the state, defaulting to None."""

        service = None

    def service_for(state):
        return state.service if isinstance(state, SharedState) else None

    holder = types.ModuleType("pretend-wgp")
    compat = _compat({"service_for": service_for})
    r.check("with no session state the factory cannot answer, and that is not a bug",
            service_for(None) is None and compat.service() is None)

    imported = []
    real_import = importlib.import_module

    def watched(name, *args, **keywords):
        imported.append(name)
        return real_import(name, *args, **keywords)

    saved = sys.modules.get("__main__")
    try:
        holder._deepy_hybrid = service
        sys.modules["__main__"] = holder
        importlib.import_module = watched
        found = compat.service()
    finally:
        importlib.import_module = real_import
        if saved is not None:
            sys.modules["__main__"] = saved
    r.check("the process-wide service is found where Wan2GP actually keeps it",
            found is service, str(found))
    r.check("and nothing imported wgp to get it, which would run the application twice",
            not any(name in ("wgp", "__main__") for name in imported), str(imported))

    # Read live, not once: the global is assigned while the generator tab is
    # built, so anything that cached an answer from plugin-load time caches
    # None forever.
    holder2 = types.ModuleType("pretend-wgp-2")
    saved = sys.modules.get("__main__")
    try:
        sys.modules["__main__"] = holder2
        empty = compat.service()
        holder2._deepy_hybrid = service
        late = compat.service()
    finally:
        if saved is not None:
            sys.modules["__main__"] = saved
    r.check("a service that does not exist yet reads as absent, and as present once it does",
            empty is None and late is service)

    # A state is still the better answer when a caller has one: that is the
    # browser path, and it must not have been broken by fixing the other.
    state = SharedState()
    state.service = service
    r.check("a caller holding a real session state still gets the service through the factory",
            _compat({"service_for": service_for}).service(state) is service)

    r.check("something merely named like the service is refused",
            compatibility.Compatibility.is_service(types.SimpleNamespace(start_generation=1, command=2)) is False)


def diagnosis_checks(r: Results) -> None:
    """When there is no service, the log says what was looked at.

    SERVICE_UNAVAILABLE is one code for several different worlds - a factory
    that answered None, a module that is not loaded, a global not assigned
    yet, a build that has none of this - and a line carrying only the code
    sends whoever reads it guessing. It sent me guessing twice.
    """
    compatibility, _compose, _control, _execution, _ledger, _protocol = _modules()
    compat = _compat({})
    text = compat.service_diagnosis()
    r.check("with no service the diagnosis names what was looked for rather than repeating the code",
            text and "SERVICE_UNAVAILABLE" not in text and compatibility.SERVICE_FACTORY in text, text[:200])
    r.check("and says which modules were not even loaded, which is the usual answer",
            "not loaded" in text, text[:200])

    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)
    holder = types.ModuleType("pretend-wgp")
    holder._deepy_hybrid = service
    saved = sys.modules.get("__main__")
    try:
        sys.modules["__main__"] = holder
        found = compat.service_diagnosis()
    finally:
        if saved is not None:
            sys.modules["__main__"] = saved
    r.check("and once there is one it says so in a word rather than listing everything again",
            found == "resolved", found)

    # Found by shape, not by name: a rename upstream must not read as "this
    # build has no generation service", which is indistinguishable from the
    # real thing and would send the next reader down the same hole.
    renamed = types.ModuleType("pretend-wgp-renamed")
    renamed._deepy_generation_arbiter = service
    saved = sys.modules.get("__main__")
    try:
        sys.modules["__main__"] = renamed
        by_shape = compat.service()
    finally:
        if saved is not None:
            sys.modules["__main__"] = saved
    r.check("a service under a name this bridge has never heard of is still found",
            by_shape is service, str(by_shape))

    # But the class is not the instance, and the class is importable from the
    # same namespaces - so a sweep by shape has to tell them apart.
    only_class = types.ModuleType("pretend-wgp-class-only")
    only_class.HybridService = FakeService
    saved = sys.modules.get("__main__")
    try:
        sys.modules["__main__"] = only_class
        nothing = compat.service()
    finally:
        if saved is not None:
            sys.modules["__main__"] = saved
    r.check("a class that merely looks like the service is not mistaken for one",
            nothing is None, str(nothing))


def learned_service_checks(r: Results) -> None:
    """The service is taken from a page, because that is where it can be had.

    THIS IS THE ONE THAT MATTERS, AND IT IS THE DOCUMENTED SEAM.

    ``service_for(state)`` is how Wan2GP itself reaches the service, and it
    needs a session state. A control-plane thread has none and never will, so
    every other route this class knows is archaeology around that fact: a
    global injected as a snapshot before the service exists, a module
    attribute whose name and module move between revisions. Two rounds of
    field reports were spent on that archaeology being wrong.

    Every request from a page carries a state. The first one resolves the
    service and the process keeps it, which is safe because it is a
    process-wide singleton - the thing the pages share - rather than anything
    belonging to the tab that happened to hand it over.
    """
    compatibility, _compose, _control, _execution, _ledger, _protocol = _modules()
    gen = {"queue": [], "in_progress": False}
    service = FakeService(gen)

    class SharedState(dict):
        service = None

    def service_for(state):
        return state.service if isinstance(state, SharedState) else None

    state = SharedState()
    state["gen"] = gen
    state.service = service

    compat = _compat({"service_for": service_for, "get_gen_info": lambda s: s["gen"]})
    r.check("a control-plane thread cannot find it on its own, which is the whole problem",
            compat.service() is None)
    compat.remember_service(state)
    r.check("a page hands it over, and the control plane has it from then on",
            compat.service() is service, str(compat.service()))
    r.check("and can reach the shared queue through it, with no state of its own",
            compat.shared_gen() is gen, str(compat.shared_gen()))

    # A build that hands over the state but not the factory: the attribute is
    # the attribute, and service_for is one line that reads it.
    bare = _compat({"get_gen_info": lambda s: s["gen"]})
    bare.remember_service(state)
    r.check("a build that did not hand over service_for still yields the service from the state",
            bare.service() is service)

    # And nothing is learned from a state that has none, rather than a stale
    # or wrong object being kept.
    empty = _compat({"service_for": service_for})
    empty.remember_service(SharedState())
    r.check("a page whose state carries no service teaches nothing", empty.service() is None)


def manifest_checks(r: Results) -> None:
    """The version the operator is shown is the version that is running.

    ``plugin_info.json`` is what the setup panel reports as "bridge status:
    ok - version X", and it is the only thing an operator has to tell them
    whether an update actually landed in the WanGP install. It had drifted a
    release behind the code, so a install carrying the new control surface
    still announced itself as the old one - which is worse than no version at
    all, because it answers the question wrongly.
    """
    compatibility, _compose, _control, _execution, _ledger, protocol = _modules()
    manifest = json.loads((BRIDGE_DIR / "plugin_info.json").read_text(encoding="utf-8"))
    r.check("the manifest's version is the code's version",
            manifest["version"] == compatibility.BRIDGE_VERSION, f"{manifest['version']} vs {compatibility.BRIDGE_VERSION}")
    r.check("and so is the bridge version beside it",
            manifest["bridge_version"] == compatibility.BRIDGE_VERSION, str(manifest["bridge_version"]))
    r.check("the manifest names the postMessage protocol this build actually speaks",
            manifest["bridge_protocol"] == protocol.PROTOCOL, f"{manifest['bridge_protocol']} vs {protocol.PROTOCOL}")
    r.check("and declares the two things this release added",
            {"unattended_execution", "settings_flush"} <= set(manifest["capabilities"]), str(manifest["capabilities"]))


def output_path_checks(r: Results) -> None:
    """What a finished job reports, and the one property it must have.

    Wan2GP's ``save_path`` is a setting. An install that has not repointed
    it holds the relative string ``outputs``, so the paths in the shared
    record are relative to the directory Wan2GP runs in - which is this
    process's directory and nothing else's. Forge reads them from its own
    process, stats them against its own working directory, finds nothing,
    and drops the file from the gallery as one the user deleted. The job
    succeeded, the video is on the disk, and the tab says "Nothing yet".

    So the shape asserted here is not "some paths": it is that every path
    that leaves this process is absolute.
    """
    _compatibility, _compose, _control, execution, ledger, _protocol = _modules()
    runner, _service, _gen, _book = _executor()
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="minipaint-outputs-"))
    (scratch / "outputs").mkdir()
    fresh = scratch / "outputs" / "fresh.mp4"
    fresh.write_bytes(b"video")
    stale = scratch / "outputs" / "stale.mp4"
    stale.write_bytes(b"older")
    os.utime(str(stale), (1_000.0, 1_000.0))
    since = 2_000.0
    os.utime(str(fresh), (since + 10, since + 10))

    was = os.getcwd()
    try:
        # The bridge lives inside Wan2GP, so its working directory IS the
        # one a relative save_path resolves against. That is the whole
        # reason it can settle this and Forge cannot.
        os.chdir(str(scratch))
        found = runner._outputs({"file_list": [os.path.join("outputs", "fresh.mp4")]}, since)
        r.check("a path Wan2GP recorded relative to its own directory comes back absolute",
                found == [str(fresh.resolve())], str(found))
        absolute = runner._outputs({"file_list": [str(fresh)]}, since)
        r.check("one that was already absolute is unchanged", absolute == [str(fresh.resolve())], str(absolute))
        both = runner._outputs({"file_list": [os.path.join("outputs", "fresh.mp4"), str(fresh)]}, since)
        r.check("and two spellings of one file are one file, not two",
                both == [str(fresh.resolve())], str(both))
        old_file = runner._outputs({"file_list": [os.path.join("outputs", "stale.mp4")]}, since)
        r.check("a file that was already there before the job is still not the job's", old_file == [], str(old_file))
    finally:
        os.chdir(was)
        shutil.rmtree(str(scratch), ignore_errors=True)


def many_queued_checks(r: Results) -> None:
    """Several of Forge's tasks in WanGP's queue at once, each credited with
    its own video (bridge 1.19.0, ``capabilities.queue_many``).

    The Clipboard now hands WanGP every request the moment it is ready,
    instead of one at a time, so a task routinely waits in WanGP's queue
    behind others of Forge's. Credited with "every file made since it was
    sent", the third of three would claim all three videos - the first two
    were made after it was sent. What is asserted is the rule that replaced
    it: a task's files are what WanGP's gallery gains while that task is the
    one WanGP is running, and nothing the gallery already listed when it
    started, however close the clock.

    WanGP's run is played by hand here - the queue, ``in_progress``, the
    gallery and each file's time - with no worker thread and no tracker
    thread, so every pass of the tracker is one the check made.
    """
    _compatibility, _compose, control, execution, _ledger, protocol = _modules()
    now = {"t": 10_000.0}
    gen = {"queue": [], "in_progress": False, "file_list": []}
    runner, service, gen, book = _executor(gen=gen, clock=lambda: now["t"])
    runner._ensure_tracker = lambda: None
    worker = object()
    service.start_generation = lambda: worker
    service._queue_worker = worker
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="minipaint-many-"))

    def made(name, at):
        path = scratch / name
        path.write_bytes(b"video")
        os.utime(str(path), (at, at))
        gen["file_list"].append(str(path))
        return os.path.abspath(str(path))

    def finished(execution_id):
        return (book.get(execution_id) or {}).get("generated_files")

    try:
        made("old.mp4", 9_000.0)
        a, b, c = "a" * 32, "b" * 32, "c" * 32
        for execution_id in (a, b, c):
            _submit(runner, execution_id)
        r.check("three tasks of Forge's sent at once are all in WanGP's queue, in the order sent",
                _queued(gen) == [a, b, c], str(_queued(gen)))

        now["t"] = 10_010.0
        gen["in_progress"] = True
        runner._tick()
        now["t"] = 10_100.0
        video_a = made("a.mp4", 10_100.0)
        runner._tick()
        now["t"] = 10_101.0
        gen["queue"].pop(0)
        runner._tick()
        r.check("the first is credited with the video WanGP made while it ran",
                finished(a) == [video_a], str(finished(a)))

        # A file that turns up in the gallery while the second runs, made
        # before it started but after it was sent: not its own either.
        made("loaded.mp4", 10_050.0)
        now["t"] = 10_200.0
        video_b = made("b.mp4", 10_200.0)
        runner._tick()
        now["t"] = 10_201.0
        gen["queue"].pop(0)
        runner._tick()
        r.check("the second only with its own: not the first's, made moments before it started, "
                "and not a file made before it started that turned up while it ran",
                finished(b) == [video_b], str(finished(b)))

        now["t"] = 10_300.0
        video_c = made("c.mp4", 10_300.0)
        runner._tick()
        now["t"] = 10_301.0
        gen["queue"].pop(0)
        gen["in_progress"] = False
        runner._tick()
        r.check("and the third only with its own, though all three were made after it was sent",
                finished(c) == [video_c], str(finished(c)))
        r.check("all three finished, in WanGP's own words",
                all((book.get(one) or {}).get("state") == protocol.EXEC_DONE for one in (a, b, c)),
                str([(book.get(one) or {}).get("state") for one in (a, b, c)]))

        # A task never seen running: WanGP between two tasks when the tracker
        # looked (the one ahead gone, this one at the head, nothing in
        # progress - a hold, a worker starting again), then the whole run
        # between two looks, as a quick picture can be. What it waited
        # behind is still not its own.
        d, e = "d" * 32, "e" * 32
        now["t"] = 10_400.0
        for execution_id in (d, e):
            _submit(runner, execution_id)
        gen["in_progress"] = True
        now["t"] = 10_410.0
        runner._tick()
        now["t"] = 10_420.0
        video_d = made("d.mp4", 10_420.0)
        gen["queue"].pop(0)
        gen["in_progress"] = False
        now["t"] = 10_421.0
        runner._tick()
        now["t"] = 10_430.0
        gen["in_progress"] = True
        video_e = made("e.mp4", 10_430.0)
        gen["queue"].pop(0)
        gen["in_progress"] = False
        now["t"] = 10_431.0
        runner._tick()
        r.check("a task WanGP ran entirely between two looks is credited with its own file, "
                "not the one it waited behind",
                finished(d) == [video_d] and finished(e) == [video_e], str((finished(d), finished(e))))

        surface = control.ControlSurface(runner.compat, environ={}, note=lambda _text: None)
        hello = surface.hello()
        r.check("its hello says so, and Forge reads it, so Forge hands it every job at once",
                hello.get("capabilities", {}).get("queue_many") is True
                and protocol.normalize_control_hello(hello)["capabilities"]["queue_many"] is True,
                str(hello.get("capabilities")))
        r.check("while an older bridge's hello, which leaves it out, reads as one job at a time",
                protocol.normalize_control_hello({"ok": True, "capabilities": {"hold": True, "validate": True}})
                ["capabilities"]["queue_many"] is False)
    finally:
        shutil.rmtree(str(scratch), ignore_errors=True)


def progress_checks(r: Results) -> None:
    """How far a running task has got, read off WanGP's shared state and carried
    on its ledger record (bridge 1.22.0, ``capabilities.progress``).

    WanGP's own shapes - ``progress_args`` as ``[(step, total), status, ...]``, a
    status line in ``progress_status`` or ``status`` - are remembered, not checked
    against its source, so what is held here is the reading's own discipline:
    only two whole numbers with a count above nought are steps and only a share
    in [0, 1] is a share; what WanGP's keys held when a task started is the task
    before's, and counts for nothing until it moves; a value WanGP's page takes
    away once drawn is kept; a record carries progress only while its task runs,
    with the time it has run; and the journal says once a task which keys WanGP
    wrote - names, never a value. WanGP's run is played by hand, every pass of the
    tracker one the check made.
    """
    _compatibility, _compose, control, execution, _ledger, protocol = _modules()
    now = {"t": 20_000.0}
    # What the task before left behind: its last step and its status line.
    gen = {"queue": [], "in_progress": False, "file_list": [],
           "progress_args": [(8, 8), "Saving the video"], "status": "Video generated"}
    runner, service, gen, book = _executor(gen=gen, clock=lambda: now["t"])
    notes = []
    runner._note = notes.append
    runner._ensure_tracker = lambda: None
    worker = object()
    service.start_generation = lambda: worker
    service._queue_worker = worker

    def progress(execution_id):
        return (book.get(execution_id) or {}).get("progress")

    def lines(execution_id):
        return [note for note in notes if note.startswith(f"progress: {execution_id[:8]} ")]

    for shape, wanted in (
        ([(3, 8), "Denoising"], (3, 8, 0.375, "Denoising")),
        (((0, 30),), (0, 30, 0.0, "")),
        ([(9, 8)], (9, 8, 1.0, "")),
        ([0.5, "VAE decoding"], (None, None, 0.5, "VAE decoding")),
        ([(3, 0), "x"], (None, None, None, "x")),
        ([(-1, 8)], (None, None, None, "")),
        ([(True, 8)], (None, None, None, "")),
        ([(3.0, 8.0)], (None, None, None, "")),
        ([(3, 8, 1)], (None, None, None, "")),
        ([1], (None, None, None, "")),
        ([1.5], (None, None, None, "")),
        ([float("nan")], (None, None, None, "")),
        (["3/8", 7], (None, None, None, "")),
        ("3/8", (None, None, None, "")),
        ({"step": 3, "steps": 8}, (None, None, None, "")),
        ([], (None, None, None, "")),
        (None, (None, None, None, "")),
    ):
        got = execution.read_progress_args(shape)
        r.check(f"WanGP's progress_args {shape!r} reads as {wanted!r}", got == wanted, repr(got))

    a, b, c = "a" * 32, "b" * 32, "c" * 32
    try:
        for execution_id in (a, b):
            _submit(runner, execution_id)
        runner._tick()
        r.check("a task waiting in WanGP's queue has no progress",
                book.get(a)["state"] == protocol.EXEC_QUEUED and progress(a) is None and progress(b) is None,
                str((book.get(a)["state"], progress(a))))

        now["t"] = 20_010.0
        gen["in_progress"] = True
        runner._tick()
        r.check("a task seen running has progress, and what WanGP's keys held as it started is the task "
                "before's: no steps, no words, nought seconds",
                book.get(a)["state"] == protocol.EXEC_RUNNING
                and progress(a) == {"step": None, "steps": None, "fraction": None, "text": "", "elapsed": 0.0},
                str(progress(a)))
        r.check("while the one behind it, still waiting, has none", progress(b) is None, str(progress(b)))
        r.check("and the journal says nothing yet: WanGP has not had its say", not lines(a), str(notes))

        now["t"] = 20_014.5
        gen["progress_args"] = [(2, 8), "Saving /home/someone/outputs/lighthouse.mp4"]
        runner._tick()
        r.check("WanGP's step and count, the share they make, its status line and the time run, on the record",
                progress(a) == {"step": 2, "steps": 8, "fraction": 0.25, "text": "Saving <path>/*.mp4", "elapsed": 4.5},
                str(progress(a)))
        r.check("the journal says once which key WanGP wrote it in, and nothing it said",
                lines(a) == [f"progress: {a[:8]} WanGP reports steps (progress_args)"], str(notes))

        now["t"] = 20_016.0
        gen["progress_args"] = None
        runner._tick()
        r.check("a value WanGP's page takes away once drawn is kept: the bar does not fall back to nothing",
                progress(a) == {"step": 2, "steps": 8, "fraction": 0.25, "text": "Saving <path>/*.mp4", "elapsed": 6.0},
                str(progress(a)))

        now["t"] = 20_020.0
        gen["progress_args"] = [(5, 8)]
        gen["progress_status"] = "Denoising, second pass"
        gen["status"] = "Generating"
        runner._tick()
        r.check("the status line comes from progress_status when the step says none, before status",
                progress(a) == {"step": 5, "steps": 8, "fraction": 0.625, "text": "Denoising, second pass", "elapsed": 10.0},
                str(progress(a)))
        gen["progress_status"] = None
        gen["status"] = "Decoding the latents"
        runner._tick()
        r.check("and from status when neither does",
                progress(a)["text"] == "Decoding the latents" and progress(a)["step"] == 5, str(progress(a)))
        gen["status"] = None

        now["t"] = 20_022.0
        gen["progress_args"] = [0.9, "VAE decoding"]
        runner._tick()
        r.check("a share with no steps is a share, and steps are not kept beside it",
                progress(a) == {"step": None, "steps": None, "fraction": 0.9, "text": "VAE decoding", "elapsed": 12.0},
                str(progress(a)))
        gen["progress_args"] = [(3, 0), ""]
        runner._tick()
        r.check("a reading in no shape this knows changes nothing",
                progress(a) == {"step": None, "steps": None, "fraction": 0.9, "text": "VAE decoding", "elapsed": 12.0},
                str(progress(a)))

        gen["in_progress"] = False
        runner._tick()
        r.check("WanGP between two tasks with ours at the head: waiting again, and no progress",
                book.get(a)["state"] == protocol.EXEC_QUEUED and progress(a) is None, str(progress(a)))
        gen["in_progress"] = True
        now["t"] = 20_030.0
        runner._tick()
        r.check("running again, it picks up where it was, the time counted from when it first ran",
                progress(a) == {"step": None, "steps": None, "fraction": 0.9, "text": "VAE decoding", "elapsed": 20.0},
                str(progress(a)))

        now["t"] = 20_031.0
        gen["queue"].pop(0)
        runner._tick()
        r.check("a task that is over carries no progress",
                book.get(a)["state"] == protocol.EXEC_DONE and progress(a) is None, str(progress(a)))
        r.check("and the journal still said it once", len(lines(a)) == 1, str(notes))

        # The second ran with WanGP's progress_args still holding the first's
        # last word, and WanGP never wrote them again; it wrote its status.
        r.check("the next task starts with no steps, though WanGP's keys still hold the last one's",
                book.get(b)["state"] == protocol.EXEC_RUNNING and progress(b)["step"] is None
                and progress(b)["fraction"] is None and progress(b)["text"] == "" and progress(b)["elapsed"] == 0.0,
                str(progress(b)))
        now["t"] = 20_040.0
        gen["status"] = "Loading the model"
        runner._tick()
        r.check("and its own status line once WanGP writes one", progress(b)["text"] == "Loading the model"
                and progress(b)["step"] is None and progress(b)["elapsed"] == 9.0, str(progress(b)))
        r.check("which is no steps, and the journal waits for the end to say so", not lines(b), str(notes))
        now["t"] = 20_050.0
        gen["queue"].pop(0)
        runner._tick()
        r.check("a task that ran with no steps is said to have had none, with the key WanGP did write",
                lines(b) == [f"progress: {b[:8]} WanGP reported no steps (status); elapsed time only"], str(notes))

        # Ended another way: the record turned terminal while it ran.
        _submit(runner, c)
        runner._tick()
        now["t"] = 20_060.0
        book.update(c, state=protocol.EXEC_FAILED, code=protocol.EXECUTION_REFUSED, message="gone")
        runner._tick()
        r.check("a task whose record ended while it ran is said once too, naming no key WanGP never wrote",
                lines(c) == [f"progress: {c[:8]} WanGP reported no steps (none of progress_args, progress_status, "
                             "status); elapsed time only"], str(notes))
        gen["queue"].clear()

        # Cancelled while running: the cancel takes the task off the watch itself.
        d = "d" * 32
        _submit(runner, d)
        runner._tick()
        runner._abort = lambda _service: None
        runner.cancel(d)
        r.check("a task cancelled while it ran is said once, and carries no progress",
                lines(d) == [f"progress: {d[:8]} WanGP reported no steps (none of progress_args, progress_status, "
                             "status); elapsed time only"] and progress(d) is None, str(notes))
        gen["queue"].clear()

        # Stranded after it ran: nothing generating and no worker, asked again
        # and again, then reported.
        e = "e" * 32
        _submit(runner, e)
        runner._tick()
        gen["in_progress"] = False
        service._queue_worker = None
        runner._retrigger = lambda _service, _execution_id: None
        for _ in range(execution.STRANDED_RETRIES + 2):
            now["t"] += execution.STRANDED_GRACE_SECONDS + 1.0
            runner._tick()
        r.check("a task stranded after it ran is said once, and carries no progress",
                book.get(e)["state"] == protocol.EXEC_FAILED and progress(e) is None
                and lines(e) == [f"progress: {e[:8]} WanGP reported no steps (none of progress_args, progress_status, "
                                 "status); elapsed time only"], str((book.get(e)["state"], notes)))
        gen["queue"].clear()
        service._queue_worker = worker
        gen["in_progress"] = True

        # A task that never ran is never said to have had no steps.
        f = "f" * 32
        gen["queue"].append({"id": 0, "params": {"client_id": "user"}})
        _submit(runner, f)
        runner._tick()
        runner.cancel(f)
        r.check("a task cancelled before it ran says nothing of progress", not lines(f), str(notes))
        gen["queue"].clear()

        class Unreadable(dict):
            """A WanGP whose progress keys raise when read: somebody else's state."""

            def get(self, key, default=None):
                if key in ("progress_args", "progress_status", "status"):
                    raise RuntimeError("not ours to read")
                return super().get(key, default)

        g = "9" * 32
        _submit(runner, g)
        runner._tick()
        before = progress(g)
        service._state["gen"] = Unreadable(gen)
        now["t"] += 3.0
        try:
            runner._tick()
            failed = ""
        except Exception as error:  # noqa: BLE001 - the check is that nothing escapes
            failed = type(error).__name__
        finally:
            service._state["gen"] = gen
        r.check("a pass that cannot read WanGP's progress keys is a pass with nothing new, never one that stops",
                not failed and book.get(g)["state"] == protocol.EXEC_RUNNING
                and progress(g) == dict(before, elapsed=before["elapsed"] + 3.0), failed or str(progress(g)))
        gen["queue"].clear()

        r.check("no journal line carries WanGP's words, a path or a file",
                not any(word in note for note in notes
                        for word in ("Saving", "someone", "lighthouse", "Denoising", "Loading", "VAE", "<path>")),
                str(notes))

        surface = control.ControlSurface(runner.compat, environ={}, note=lambda _text: None)
        hello = surface.hello()
        r.check("its hello says so, and Forge reads it",
                hello.get("capabilities", {}).get("progress") is True
                and protocol.normalize_control_hello(hello)["capabilities"]["progress"] is True,
                str(hello.get("capabilities")))
    finally:
        gen["queue"].clear()


def run() -> Results:
    r = Results("wangp control")
    identity_checks(r)
    inheritance_checks(r)
    file_checks(r)
    resolutions_checks(r)
    manifest_shape_checks(r)
    output_path_checks(r)
    many_queued_checks(r)
    progress_checks(r)
    ledger_checks(r)
    idempotency_checks(r)
    inline_admission_checks(r)
    surface_checks(r)
    media_checks(r)
    client_id_checks(r)
    model_checks(r)
    cancellation_checks(r)
    unavailable_checks(r)
    flush_checks(r)
    commit_count_checks(r)
    press_check_checks(r)
    session_checks(r)
    service_lookup_checks(r)
    manifest_checks(r)
    diagnosis_checks(r)
    learned_service_checks(r)
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
