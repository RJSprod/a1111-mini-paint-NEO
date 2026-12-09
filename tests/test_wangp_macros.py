"""Conversation+ macros on WanGP: ``wangp.macros``, ModelSwitchRefiner's half.

That extension keeps macros - a snapshot of the model the WanGP page is on and the
settings WanGP records for it - and runs them from a conversation with a prompt, a size,
LoRAs and a first or last frame. These checks hold what this side promises it:

* a snapshot is refused in the readiness gate's own words, and when taken it carries the
  frozen base a job stores and what is editable in it (prompt, size, LoRAs);
* a job is checked by WanGP BEFORE it is stored ("Check before you store"): a refusal
  stores nothing, and a job WanGP would take is stored with the macro's settings - the
  size and LoRAs put in, the base untouched - so its turn composes nothing;
* its pictures are owned by the job, and a field its model is not sent is left out;
* where it stands is said in closed words, and what it made is read from the outputs
  ledger after the queue has swept it;
* nothing of the user's - the prompt - reaches the journal.
"""

from harness import Results, setup_path

setup_path()

import io  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

from PIL import Image  # noqa: E402

from minipaint_neo import interop  # noqa: E402
from minipaint_neo.clipboard import config, executor, job_inputs, outbox, outputs, targets  # noqa: E402
from minipaint_neo.clipboard import store as clipboard_store  # noqa: E402
from minipaint_neo.wangp import control, errors, macros, protocol  # noqa: E402
from minipaint_neo.wangp.errors import IntegrationError  # noqa: E402

PROMPT = "a lighthouse in fog, slow push in, gulls calling"
SETTINGS = {
    "prompt": "the prompt WanGP last ran",
    "resolution": "1280x720",
    "activated_loras": ["motion.safetensors", "grain.safetensors"],
    "loras_multipliers": "1.0;0.6 0.8",
    "num_inference_steps": 8,
    "video_length": 121,
}
LTX = {"type": "ltx2_22B_distilled", "label": "LTX 2.3 Distilled", "family": "ltx2", "architecture": "ltx2_22B"}


class Child:
    """The WanGP child's control surface: compose and validate."""

    def __init__(self, valid=True, error="", compose_ok=True):
        self.valid, self.error, self.compose_ok = valid, error, compose_ok
        self.asked = []

    def __call__(self, operation, payload):
        self.asked.append((operation, payload))
        if operation == protocol.CONTROL_COMPOSE:
            if not self.compose_ok:
                return 200, {"ok": True, "settings": {}, "code": "COMPOSE_UNAVAILABLE"}
            return 200, {"ok": True, "settings": dict(SETTINGS), "source": protocol.BASE_RECORDED,
                         "model_type": payload.get("model_type") or LTX["type"], "wan2gp_version": "v19",
                         "residency_key": "k", "model": dict(LTX)}
        if operation == protocol.CONTROL_VALIDATE:
            return 200, {"ok": True, "checked": True, "valid": self.valid, "error": self.error}
        return 404, {"ok": False, "code": "REQUEST_INVALID"}

    def operations(self):
        return [operation for operation, _ in self.asked]


#: The user's LTX 2.3 Distilled on 2026-12-09: a GGUF build of the distilled checkpoint,
#: which says what it is only through WanGP's own definition.
GGUF = "ltx2_22B_gguf"


class WanGP(Child):
    """A WanGP with the real readiness decision in front of it: its hello says the model
    WanGP last chose (``server_config``'s ``last_model_type``, bridge 1.17.0) and its
    model check says what a model is, from WanGP's definition - the user's GGUF build is
    LTX 2.3 Distilled only by its architecture and pipeline."""

    def __init__(self, last_model=GGUF, hello_status=200, **kwargs):
        super().__init__(**kwargs)
        self.last_model, self.hello_status = last_model, hello_status

    def __call__(self, operation, payload):
        if operation == protocol.CONTROL_HELLO:
            self.asked.append((operation, payload))
            if self.hello_status == "raises":
                raise RuntimeError("the control socket went away")
            if self.hello_status != 200:
                return self.hello_status, {"ok": False, "code": "CONTROL_UNAVAILABLE"}
            return 200, {"ok": True, "can_execute": True, "can_compose": True, "service": True,
                         "model_type": self.last_model,
                         "capabilities": {"hold": True, "model": True, "validate": True, "queue_many": True}}
        if operation == protocol.CONTROL_MODEL:
            self.asked.append((operation, payload))
            wanted = payload.get("model_type")
            known = wanted in (GGUF, "minimax_h3_fl2va")
            return 200, {"ok": True, "model_type": wanted, "defined": known,
                         "label": "LTX-2 2.3 Distilled GGUF" if wanted == GGUF else "MiniMax H3 FL2VA",
                         "architecture": "ltx2_22B" if wanted == GGUF else "minimax_h3_fl2va",
                         "pipeline": "distilled" if wanted == GGUF else "",
                         "checked": True, "files": 3, "missing_count": 0}
        return super().__call__(operation, payload)

    def composed_for(self):
        return [payload.get("model_type") for operation, payload in self.asked if operation == protocol.CONTROL_COMPOSE]


def ready(model=None, fresh=False):
    return {"ready": True, "code": "", "message": "Ready", "target": targets.TARGET_LTX23,
            "target_label": targets.LABELS[targets.TARGET_LTX23], "model": dict(LTX),
            "fields": list(targets.fields_for(targets.TARGET_LTX23)), "checked": True,
            "missing_count": 0, "supported": targets.SUPPORTED_SENTENCE}


def ready_for(target):
    def answer(model=None, fresh=False):
        found = ready(model, fresh)
        found.update(target=target, target_label=targets.LABELS[target],
                     fields=list(targets.fields_for(target)))
        return found

    return answer


def blocked(model=None, fresh=False):
    return {"ready": False, "code": errors.WANGP_NOT_RUNNING, "message": "WanGP is not running.",
            "target": "", "target_label": "", "model": {}, "fields": [], "checked": False,
            "missing_count": 0, "supported": targets.SUPPORTED_SENTENCE}


def picture(colour=(200, 40, 40, 255)):
    return Image.new("RGBA", (8, 6), colour)


def setup(scratch):
    config.use_config_dir(scratch)
    clipboard_store.reset_for_tests()
    outbox.reset_for_tests()
    outbox.use_executor(outbox.EXECUTOR_SERVER)
    outbox.use_running(lambda: True)
    executor.reset_for_tests()
    executor.use_thread(False)
    executor.use_sleep(lambda _seconds: None)
    targets.use_readiness(ready)


def parsing_checks(r: Results) -> None:
    r.check("WanGP's resolution is a width and a height",
            macros.size_of({"resolution": "832x480"}) == {"width": 832, "height": 480})
    r.check("and anything else is no size", macros.size_of({"resolution": "big"}) is None
            and macros.size_of({}) is None and macros.size_of({"resolution": "8x8"}) is None)
    r.check("nor is a side off the scale a job may be given",
            macros.size_of({"resolution": "16x16"}) is None and macros.size_of({"resolution": "99999x480"}) is None)
    many = {"activated_loras": [f"l{index}.safetensors" for index in range(macros.MAX_LORAS + 3)],
            "loras_multipliers": ""}
    r.check("no more LoRAs are read than a macro may carry", len(macros.loras_of(many)) == macros.MAX_LORAS)
    found = macros.loras_of(SETTINGS)
    r.check("each LoRA keeps its first multiplier, a phased one too",
            found == [{"name": "motion.safetensors", "weight": 1.0}, {"name": "grain.safetensors", "weight": 0.8}],
            str(found))
    r.check("a LoRA with no multiplier is at 1",
            macros.loras_of({"activated_loras": ["a"], "loras_multipliers": ""}) == [{"name": "a", "weight": 1.0}])
    base = dict(SETTINGS)
    put = macros.settings_for(base, {"width": 640, "height": 640}, [{"name": "x", "weight": 0.5}])
    r.check("a size and LoRAs are put into a copy",
            put["resolution"] == "640x640" and put["activated_loras"] == ["x"] and put["loras_multipliers"] == "0.5")
    r.check("and the macro's own settings are untouched", base == SETTINGS)
    r.check("nothing given changes nothing", macros.settings_for(base) == SETTINGS)


def snapshot_checks(r: Results) -> None:
    targets.use_readiness(blocked)
    answer = macros.snapshot()
    r.check("a snapshot while WanGP is not ready is refused in the gate's own words",
            answer["ok"] is False and answer["code"] == errors.WANGP_NOT_RUNNING
            and answer["message"] == "WanGP is not running.", str(answer))
    targets.use_readiness(ready)
    child = Child()
    control.use_transport(child)
    try:
        answer = macros.snapshot()
    finally:
        control.use_transport(None)
    r.check("a snapshot names the target, its family and the fields it is sent",
            answer["ok"] and answer["target"] == targets.TARGET_LTX23 and answer["family"] == "ltx23"
            and answer["fields"] == ["start", "end"], str({k: answer.get(k) for k in ("ok", "target", "family", "fields")}))
    r.check("it carries the frozen base a job stores, from WanGP's recorded form",
            answer["snapshot"]["settings"] == SETTINGS and answer["snapshot"]["source"] == protocol.BASE_RECORDED
            and answer["snapshot"]["model_type"] == LTX["type"])
    r.check("and what is editable in it: the prompt, the size and the LoRAs",
            answer["prompt"] == SETTINGS["prompt"] and answer["size"] == {"width": 1280, "height": 720}
            and len(answer["loras"]) == 2)
    composed = [payload for operation, payload in child.asked if operation == protocol.CONTROL_COMPOSE]
    r.check("the settings were read inheriting the committed form",
            len(composed) == 1 and composed[0].get("inherit") is True, str(child.operations()))
    control.use_transport(Child(compose_ok=False))
    try:
        answer = macros.snapshot()
    finally:
        control.use_transport(None)
    r.check("settings WanGP could not give are refused, not kept empty", answer["ok"] is False, str(answer))
    r.check("every answer says its version", answer["version"] == macros.VERSION)
    words = {}
    for target in (targets.TARGET_FL2VA, targets.TARGET_REF2VA, targets.TARGET_LTX25):
        targets.use_readiness(ready_for(target))
        control.use_transport(Child())
        try:
            words[target] = macros.snapshot()["family"]
        finally:
            control.use_transport(None)
    targets.use_readiness(ready)
    r.check("each target is named in ModelSwitchRefiner's words: both MiniMax H3 variants one family",
            words == {targets.TARGET_FL2VA: "minimax_h3", targets.TARGET_REF2VA: "minimax_h3",
                      targets.TARGET_LTX25: "ltx25"}, str(words))


def page_model_checks(r: Results, scratch) -> None:
    """Which model a snapshot asks about, under the real readiness decision.

    Every other check here stands in for that decision, and so none of them saw this:
    on 2026-12-09 the user's WanGP page was on LTX 2.3 Distilled (``ltx2_22B_gguf``) and
    every snapshot was refused as "WanGP has not said which model it is on yet".
    ModelSwitchRefiner named no model, and the gate's own fallback reads only a hello the
    queue's thread took in the last fifteen seconds - which an idle WanGP has none of.
    """
    setup(scratch)
    targets.use_readiness(None)
    targets.forget()
    control.reset_for_tests()
    wangp = WanGP()
    control.use_transport(wangp)
    try:
        answer = macros.snapshot()
    finally:
        control.use_transport(None)
    r.check("with no model named and no hello taken lately, WanGP is asked which model it last chose",
            answer["ok"] and answer["target"] == targets.TARGET_LTX23 and answer["family"] == "ltx23"
            and answer["model"].get("type") == GGUF,
            str({key: answer.get(key) for key in ("ok", "code", "message", "target")}))
    r.check("and its settings are read for that model", wangp.composed_for() == [GGUF], str(wangp.composed_for()))

    targets.forget()
    control.reset_for_tests()
    wangp = WanGP(last_model="minimax_h3_fl2va")
    control.use_transport(wangp)
    try:
        answer = macros.snapshot({"type": GGUF, "label": "LTX-2 2.3 Distilled GGUF", "family": "ltx2",
                                  "architecture": "ltx2_22B"})
    finally:
        control.use_transport(None)
    r.check("a model the page names is the one a snapshot is of, whatever WanGP chose last",
            answer["ok"] and answer["target"] == targets.TARGET_LTX23 and wangp.composed_for() == [GGUF],
            str({key: answer.get(key) for key in ("ok", "code", "target")}))
    r.check("and WanGP is not asked then", protocol.CONTROL_HELLO not in wangp.operations(), str(wangp.operations()))

    lines = []
    original = outbox._journal  # noqa: SLF001
    outbox._journal = lambda message: lines.append(str(message))  # noqa: SLF001
    try:
        for name, wangp in (("names no model", WanGP(last_model="")), ("names no model type", WanGP(last_model="../x")),
                            ("does not answer", WanGP(hello_status=503)),
                            ("cannot be reached", WanGP(hello_status="raises"))):
            targets.forget()
            control.reset_for_tests()
            control.use_transport(wangp)
            try:
                answer = macros.snapshot()
            finally:
                control.use_transport(None)
            r.check(f"a WanGP that {name} is refused in the gate's own words, with nothing composed",
                    answer["ok"] is False and answer["code"] == errors.TARGET_UNKNOWN and not wangp.composed_for(),
                    str({key: answer.get(key) for key in ("ok", "code")}))
    finally:
        outbox._journal = original  # noqa: SLF001
    r.check("the journal says why WanGP could not say, and what each refusal was",
            lines == ["macros: snapshot refused: TARGET_UNKNOWN (no model)",
                      "macros: snapshot refused: TARGET_UNKNOWN (not a model type)",
                      "macros: snapshot: WanGP did not say which model it is on (CONTROL_UNAVAILABLE)",
                      "macros: snapshot refused: TARGET_UNKNOWN (no model)",
                      "macros: snapshot: WanGP did not say which model it is on (RuntimeError)",
                      "macros: snapshot refused: TARGET_UNKNOWN (no model)"], str(lines))
    outbox.use_running(lambda: False)
    targets.forget()
    control.reset_for_tests()
    wangp = WanGP()
    control.use_transport(wangp)
    try:
        answer = macros.snapshot()
    finally:
        control.use_transport(None)
        outbox.use_running(lambda: True)
    r.check("and a WanGP that is not running is said to be not running",
            answer["ok"] is False and answer["code"] == errors.WANGP_NOT_RUNNING, str(answer.get("code")))
    targets.use_readiness(ready)


def macro():
    control.use_transport(Child())
    try:
        return macros.snapshot()
    finally:
        control.use_transport(None)


def submit_checks(r: Results, scratch) -> None:
    setup(scratch)
    made = macro()
    for name, call in (
        ("a macro with no snapshot", lambda: macros.submit({}, PROMPT)),
        ("an empty prompt", lambda: macros.submit(made, "   ")),
        ("a size off the scale", lambda: macros.submit(made, PROMPT, size={"width": 9, "height": 9})),
        ("a LoRA with no name", lambda: macros.submit(made, PROMPT, loras=[{"name": "", "weight": 1}])),
        ("a LoRA weight that is not a number", lambda: macros.submit(made, PROMPT, loras=[{"name": "a", "weight": "x"}])),
        ("a LoRA weight off the scale", lambda: macros.submit(made, PROMPT, loras=[{"name": "a", "weight": 11}])),
    ):
        answer = call()
        r.check(f"{name} is refused as an invalid request",
                answer["ok"] is False and answer["code"] == errors.REQUEST_INVALID, str(answer))
    r.check("and nothing was stored for any of them", not outbox.list_jobs() if hasattr(outbox, "list_jobs") else outbox.pending_count() == 0)
    hollow = macros.submit(dict(made, snapshot=dict(made["snapshot"], settings={})), PROMPT)
    r.check("a macro whose snapshot holds no settings is refused, and says so",
            hollow["ok"] is False and hollow["code"] == errors.REQUEST_INVALID
            and "snapshot holds no settings" in hollow["message"], str(hollow))

    refusing = Child(valid=False, error="The prompt is too short for this model")
    control.use_transport(refusing)
    try:
        answer = macros.submit(made, PROMPT)
    finally:
        control.use_transport(None)
    r.check("a job WanGP would not run is refused with WanGP's reason",
            answer["ok"] is False and answer["code"] == errors.WANGP_VALIDATION_REFUSED
            and "too short" in answer["message"], str(answer))
    r.check("and it was asked before anything was stored: the queue holds nothing",
            refusing.operations() == [protocol.CONTROL_VALIDATE] and not _jobs(), str(_jobs()))

    staged_before = _staged_count()
    taking = Child()
    control.use_transport(taking)
    try:
        answer = macros.submit(made, PROMPT, images={"start": picture(), "end": picture((20, 20, 200, 255)),
                                                     "references": [picture()]},
                               size={"width": 768, "height": 512},
                               loras=[{"name": "motion.safetensors", "weight": 0.7}])
    finally:
        control.use_transport(None)
    r.check("the staged copies were only the way in: none is left behind",
            _staged_count() == staged_before, str((staged_before, _staged_count())))
    r.check("a job WanGP would take is stored, server-executed",
            answer["ok"] and answer["state"] == outbox.ADMITTED and answer["phase"] == macros.PHASE_WAITING, str(answer))
    stored = _stored(answer["job_id"])
    settings = stored["snapshot"]["settings"]
    r.check("at the macro's settings with its size and LoRAs put in",
            settings["resolution"] == "768x512" and settings["activated_loras"] == ["motion.safetensors"]
            and settings["loras_multipliers"] == "0.7" and settings["num_inference_steps"] == 8, str(settings))
    r.check("and the macro itself is untouched", made["snapshot"]["settings"] == SETTINGS)
    r.check("the prompt is the job's request, never a setting",
            stored["request"]["prompt"] == PROMPT and settings["prompt"] == SETTINGS["prompt"])
    r.check("its first frame is owned by the job", bool((stored.get("inputs") or {}).get("start")), str(stored.get("inputs")))
    r.check("and so is its last", bool((stored.get("inputs") or {}).get("end")), str(stored.get("inputs")))
    r.check("and a reference LTX is not sent is left out",
            not (stored.get("inputs") or {}).get("references") and "references" not in (stored["request"].get("images") or {}))
    r.check("it is never gated by the Clipboard's screens: it is a public-API job", stored["origin"] == outbox.ORIGIN_API)
    r.check("the check asked was the job as it would be sent: the prompt and the macro's settings",
            taking.asked[-1][1].get("prompt") == PROMPT and taking.asked[-1][1]["settings"]["resolution"] == "768x512")

    composer = Child()
    control.use_transport(composer)
    try:
        executor.step()  # admitted -> ensuring wangp (running)
        executor.step()
        executor.step()
    finally:
        control.use_transport(None)
    r.check("its turn composes nothing: the settings it was born with are the ones it runs at",
            protocol.CONTROL_COMPOSE not in composer.operations(), str(composer.operations()))

    # The queue's own rules for a caller's settings, whoever the caller is.
    request = {"prompt": PROMPT}
    for name, kwargs in (
        ("settings given to a job the page would run", {"executor": outbox.EXECUTOR_BROWSER,
                                                        "settings": made["snapshot"]}),
        ("settings that hold nothing", {"executor": outbox.EXECUTOR_SERVER,
                                        "settings": dict(made["snapshot"], settings={})}),
    ):
        before = len(_jobs())
        try:
            outbox.submit(dict(request), macros.PAGE, origin=outbox.ORIGIN_API, enhance=False,
                          require_ready=False, **kwargs)
            code = ""
        except IntegrationError as error:
            code = error.code
        r.check(f"{name} are refused by the queue itself, and nothing is stored",
                code == errors.REQUEST_INVALID and len(_jobs()) == before, code)


def _staged_count():
    return len(list(interop.staging_root().glob("*" + protocol.HANDOFF_SUFFIX)))


def _jobs():
    with outbox._lock:  # noqa: SLF001
        return list(outbox._load())  # noqa: SLF001


def _stored(job_id):
    for job in _jobs():
        if job["job_id"] == job_id:
            return job
    return {}


def status_checks(r: Results, scratch) -> None:
    setup(scratch)
    r.check("a job the queue never held is not found",
            macros.status("0123456789abcdef")["found"] is False and macros.status(None)["found"] is False)
    control.use_transport(Child())
    try:
        made = macros.snapshot()
        answer = macros.submit(made, PROMPT)
    finally:
        control.use_transport(None)
    job_id = answer["job_id"]
    found = macros.status(job_id)
    r.check("a stored job is waiting, in closed words",
            found["found"] and found["phase"] == macros.PHASE_WAITING and found["phase"] in macros.PHASES, str(found))
    r.check("each queue state reads as one phase",
            macros.phase_of(outbox.COMPLETED) == macros.PHASE_DONE
            and macros.phase_of(outbox.GENERATION_RUNNING) == macros.PHASE_RUNNING
            and macros.phase_of(outbox.FAILED) == macros.PHASE_FAILED
            and macros.phase_of(outbox.CANCELLED) == macros.PHASE_CANCELLED
            and macros.phase_of(outbox.COMPOSING) == macros.PHASE_WAITING)
    cancelled = macros.cancel(job_id)
    r.check("a cancel is the queue's own", cancelled["ok"] and cancelled["phase"] == macros.PHASE_CANCELLED, str(cancelled))
    r.check("and a cancel of nothing is refused, not raised", macros.cancel("nope")["ok"] is False)

    folder = pathlib.Path(scratch) / "made"
    folder.mkdir()
    config.update(outputs_folder=str(folder))
    first = folder / "one.mp4"
    first.write_bytes(b"video")
    gone = folder / "gone.mp4"
    elsewhere = pathlib.Path(scratch) / "elsewhere.mp4"
    elsewhere.write_bytes(b"video")
    # Links are never answered: one that leads out of the folder, and one that
    # stays inside it.
    links = []
    for name, to in (("linked.mp4", elsewhere), ("inner.mp4", first)):
        try:
            (folder / name).symlink_to(to)
            links.append(str(folder / name))
        except (OSError, NotImplementedError):
            pass
    named = [str(first), str(gone), str(elsewhere)] + links
    outputs.remember("feedfacefeedface", named, model="LTX 2.3 Distilled")
    r.check("what a job made is read from the outputs ledger: files on disk, inside WanGP's outputs, no link",
            macros.output_files("feedfacefeedface") == [first], str(macros.output_files("feedfacefeedface")))
    config.update(outputs_folder=str(pathlib.Path(scratch) / "not there"))
    r.check("and with no outputs folder to be inside, nothing", macros.output_files("feedfacefeedface") == [])
    config.update(outputs_folder=str(folder))
    swept = macros.status("feedfacefeedface")
    r.check("and a job the queue has swept still reads as done when it made something",
            swept["found"] and swept["phase"] == macros.PHASE_DONE and swept["generated"] == 1, str(swept))
    r.check("a job id that is not text names no files", macros.output_files(None) == [] and macros.output_files(7) == [])


def quiet_checks(r: Results, scratch) -> None:
    setup(scratch)
    lines = []
    original = outbox._journal  # noqa: SLF001
    outbox._journal = lambda message: lines.append(str(message))  # noqa: SLF001
    try:
        control.use_transport(Child())
        try:
            made = macros.snapshot()
            macros.submit(made, PROMPT, size={"width": 640, "height": 640})
            control.use_transport(Child(valid=False, error="no"))
            macros.submit(made, PROMPT)
        finally:
            control.use_transport(None)
    finally:
        outbox._journal = original  # noqa: SLF001
    r.check("the journal heard of the snapshot and the job", any("macros:" in line for line in lines), str(lines))
    r.check("and never the prompt", not any("lighthouse" in line for line in lines), str(lines))


def run() -> Results:
    r = Results("wangp macros")
    with tempfile.TemporaryDirectory() as scratch:
        try:
            setup(scratch)
            parsing_checks(r)
            snapshot_checks(r)
            page_model_checks(r, str(pathlib.Path(scratch) / "model"))
            submit_checks(r, str(pathlib.Path(scratch) / "submit"))
            status_checks(r, str(pathlib.Path(scratch) / "status"))
            quiet_checks(r, str(pathlib.Path(scratch) / "quiet"))
        finally:
            control.use_transport(None)
            targets.use_readiness(None)
            outbox.reset_for_tests()
            executor.reset_for_tests()
            config.use_config_dir(None)
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
