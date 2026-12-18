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
import json  # noqa: E402
import os  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

from PIL import Image  # noqa: E402

from minipaint_neo import interop  # noqa: E402
from minipaint_neo.clipboard import config, executor, job_inputs, outbox, outputs, targets  # noqa: E402
from minipaint_neo.clipboard import store as clipboard_store  # noqa: E402
from minipaint_neo.wangp import control, errors, handoff, macros, protocol  # noqa: E402
from minipaint_neo.wangp import config as wangp_config  # noqa: E402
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
    """The WanGP child's control surface: compose and validate. ``resolutions`` is the
    table of sizes a bridge from 1.24.0 sends with every compose; none, as an older
    bridge sends none, unless one is given."""

    def __init__(self, valid=True, error="", compose_ok=True, resolutions=None, form_state=None):
        self.valid, self.error, self.compose_ok = valid, error, compose_ok
        self.resolutions = resolutions
        #: What WanGP's recorded form carries beside the settings: its LoRA-preset box's
        #: memory (``prepare_inputs_dict`` for the target ``state``).
        self.form_state = dict(form_state or {})
        self.asked = []

    def __call__(self, operation, payload):
        self.asked.append((operation, payload))
        if operation == protocol.CONTROL_COMPOSE:
            if not self.compose_ok:
                return 200, {"ok": True, "settings": {}, "code": "COMPOSE_UNAVAILABLE"}
            answer = {"ok": True, "settings": dict(SETTINGS, **self.form_state), "source": protocol.BASE_RECORDED,
                      "model_type": payload.get("model_type") or LTX["type"], "wan2gp_version": "v19",
                      "residency_key": "k", "model": dict(LTX)}
            if self.resolutions is not None:
                answer["resolutions"] = json.loads(json.dumps(self.resolutions))
            return 200, answer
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


#: What WanGP's reader gives for a video WanGP made, over the model's defaults.
FILE_SETTINGS = {
    "prompt": "a harbour at dusk, gulls overhead",
    "resolution": "832x480",
    "activated_loras": ["motion.safetensors"],
    "loras_multipliers": "1.0,0.8,0.6",
    "num_inference_steps": 8,
    "video_length": 97,
}


class Reader(WanGP):
    """A WanGP whose bridge reads a file's settings (bridge 1.23.0): its hello says
    ``settings_file``, and a compose that names a reference answers what the file
    carries - looking, at that moment, at the note the reference names, as the bridge's
    ``handoff.resolve_reference`` does - or the bridge's refusal of it."""

    def __init__(self, settings_file=True, refusal="", missing=(), **kwargs):
        super().__init__(**kwargs)
        self.settings_file, self.refusal, self.missing = settings_file, refusal, list(missing)
        self.notes = []

    def __call__(self, operation, payload):
        if operation == protocol.CONTROL_HELLO and self.hello_status == 200:
            self.asked.append((operation, payload))
            return 200, {"ok": True, "can_execute": True, "can_compose": True, "service": True,
                         "model_type": self.last_model,
                         "capabilities": {"hold": True, "model": True, "validate": True, "queue_many": True,
                                          "settings_file": self.settings_file}}
        if operation == protocol.CONTROL_COMPOSE and payload.get("settings_ref"):
            self.asked.append((operation, payload))
            note = handoff.handoff_root() / (payload["settings_ref"] + protocol.HANDOFF_REFERENCE_SUFFIX)
            try:
                self.notes.append(json.loads(note.read_text(encoding="utf-8")).get("path"))
            except (OSError, ValueError):
                self.notes.append(None)
            if self.refusal:
                return 409, {"ok": False, "code": self.refusal, "message": "the file the reference names could not be read"}
            answer = {"ok": True, "settings": dict(FILE_SETTINGS), "source": protocol.BASE_FILE,
                      "model_type": GGUF, "wan2gp_version": "v19", "residency_key": "k",
                      "model": dict(LTX, type=GGUF), "missing_loras": list(self.missing)}
            if self.resolutions is not None:
                answer["resolutions"] = json.loads(json.dumps(self.resolutions))
            return 200, answer
        return super().__call__(operation, payload)

    def references(self):
        return [payload.get("settings_ref") for operation, payload in self.asked
                if operation == protocol.CONTROL_COMPOSE and payload.get("settings_ref")]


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
    # No limit on a macro's LoRAs (2026-12-18): twelve were read until then.
    many = {"activated_loras": [f"l{index}.safetensors" for index in range(30)],
            "loras_multipliers": ""}
    r.check("every LoRA the form activates is read, however many", len(macros.loras_of(many)) == 30)
    given = [{"name": f"l{index}.safetensors", "weight": 0.5} for index in range(30)]
    r.check("and a job carries every LoRA it is given", len(macros._clean_loras(given)) == 30)
    found = macros.loras_of(SETTINGS)
    r.check("each LoRA keeps its multiplier as WanGP reads it, and its first number as its weight",
            found == [{"name": "motion.safetensors", "weight": 1.0, "multiplier": "1.0;0.6"},
                      {"name": "grain.safetensors", "weight": 0.8, "multiplier": "0.8"}],
            str(found))
    r.check("a LoRA with no multiplier is at 1, as WanGP reads it",
            macros.loras_of({"activated_loras": ["a"], "loras_multipliers": ""})
            == [{"name": "a", "weight": 1.0, "multiplier": "1"}])
    base = dict(SETTINGS)
    put = macros.settings_for(base, {"width": 640, "height": 640}, [{"name": "x", "weight": 0.5}])
    r.check("a size and LoRAs are put into a copy",
            put["resolution"] == "640x640" and put["activated_loras"] == ["x"] and put["loras_multipliers"] == "0.5")
    r.check("and the macro's own settings are untouched", base == SETTINGS)
    r.check("nothing given changes nothing", macros.settings_for(base) == SETTINGS)


#: Every form of Wan2GP_lora's table of WanGP multipliers (its README, *Multiplier
#: handling*, and ``multiplier_codec``), one LoRA each.
TABLE_FORMS = ("0.8", "0.4;0.9", "1,0.5,0.25", "0,0,0.5,0.5", "1,0.8;0.7,0.5", "1;0.7,0.5,0.2", "0.5:0.9",
               "0.9,0.8;1,1")
#: Two accelerator LoRAs WanGP manages before the bar, two of the user's after it,
#: and two comment lines Wan2GP_lora keeps there: one LoRA switched off in its panel,
#: one group - neither of which WanGP reads.
STACKED = {
    "resolution": "832x480",
    "activated_loras": ["lightx2v.safetensors", "causvid.safetensors", "motion.safetensors", "grain.safetensors"],
    "loras_multipliers": "1 1.0|1,0.8;0.7,0.5 0.5:0.9\n#lora_off 3 0.8 detail.safetensors\n  #lora_group A motion.safetensors",
}


def multiplier_checks(r: Results) -> None:
    """A LoRA's step and phase schedules, its branches and WanGP's ``|`` survive a macro.

    Until this, a snapshot read only each LoRA's first number and a job wrote the
    weights back one a LoRA - so a schedule a step (``1,0.5,0.25``) or a phase
    (``1.0;0.6``) came back as one strength, every run.
    """
    for form in TABLE_FORMS:
        settings = {"activated_loras": ["a.safetensors"], "loras_multipliers": form}
        found = macros.loras_of(settings)
        r.check(f"{form} is read as WanGP's word, its first number the weight",
                found == [{"name": "a.safetensors", "weight": float(form.split(",")[0].split(";")[0].split(":")[0]),
                           "multiplier": form}], str(found))
        back = macros.settings_for(settings, None, found)
        r.check(f"and {form} handed back as read leaves the settings exactly as they were",
                back == settings and back["loras_multipliers"] is form, repr(back.get("loras_multipliers")))
        cleaned = macros._clean_loras([{"name": "b.safetensors", "multiplier": form}])  # noqa: SLF001
        r.check(f"and {form} is a multiplier a caller may give another LoRA",
                cleaned == [{"name": "b.safetensors", "weight": found[0]["weight"], "multiplier": form}]
                and macros.settings_for(settings, None, cleaned)["loras_multipliers"] == form, str(cleaned))

    found = macros.loras_of(STACKED)
    r.check("WanGP's bar is read as a space and its comment lines not at all",
            [item["multiplier"] for item in found] == ["1", "1.0", "1,0.8;0.7,0.5", "0.5:0.9"]
            and [item["name"] for item in found] == STACKED["activated_loras"], str(found))
    r.check("a comment line before the words is no word either, and line endings are WanGP's",
            [item["multiplier"] for item in macros.loras_of(
                {"activated_loras": ["a", "b"], "loras_multipliers": "#lora_skip 1 1 x\r\n0.7\r\n\r\n0.3"})]
            == ["0.7", "0.3"])
    r.check("and a word for a LoRA that is not there is skipped with it, the rest kept in place",
            [(item["name"], item["multiplier"]) for item in macros.loras_of(
                {"activated_loras": ["a", None, "", "b"], "loras_multipliers": "0.5 0.6 0.7 0.9"})]
            == [("a", "0.5"), ("b", "0.9")])
    found_long = macros.loras_of({"activated_loras": ["a"], "loras_multipliers": "9" * 400})
    r.check("a word whose first number is too large to be one still reads, at a weight of 1",
            found_long == [{"name": "a", "weight": 1.0, "multiplier": "9" * 400}], str(found_long)[:120])
    r.check("multipliers that are not text are no words: every LoRA at 1",
            [item["multiplier"] for item in macros.loras_of({"activated_loras": ["a", "b"], "loras_multipliers": [0.5, 2]})]
            == ["1", "1"])
    r.check("the words, the bar and the comments are read apart",
            macros.multiplier_tokens(STACKED["loras_multipliers"])
            == (["1", "1.0", "1,0.8;0.7,0.5", "0.5:0.9"], 2,
                ["#lora_off 3 0.8 detail.safetensors", "#lora_group A motion.safetensors"]))
    r.check("and a second bar is a space, as WanGP reads it",
            macros.multiplier_tokens("1|0.5|0.25") == (["1", "0.5", "0.25"], 1, []))

    untouched = macros.settings_for(STACKED, {"width": 640, "height": 640}, [dict(item) for item in found])
    r.check("LoRAs handed back unchanged leave both settings exactly as they were: the bar, the comment lines, "
            "their indent and every spelling",
            untouched["loras_multipliers"] == STACKED["loras_multipliers"]
            and untouched["activated_loras"] == STACKED["activated_loras"] and untouched["resolution"] == "640x640",
            repr(untouched["loras_multipliers"]))
    weights = [{"name": item["name"], "weight": item["weight"]} for item in found[:2]] + [dict(item) for item in found[2:]]
    r.check("and so do weights that say what the plain words say (1.0 is 1)",
            macros.settings_for(STACKED, None, weights)["loras_multipliers"] == STACKED["loras_multipliers"])

    changed = [dict(item) for item in found]
    changed[3]["multiplier"] = "0.25,0.5"
    put = macros.settings_for(STACKED, None, changed)
    r.check("a changed multiplier is written in its place, a space between words, the bar kept after WanGP's own two "
            "and the comment lines after, one a line",
            put["loras_multipliers"] == "1 1.0|1,0.8;0.7,0.5 0.25,0.5\n#lora_off 3 0.8 detail.safetensors\n"
                                        "#lora_group A motion.safetensors"
            and put["activated_loras"] == STACKED["activated_loras"], repr(put["loras_multipliers"]))
    put = macros.settings_for(STACKED, None, found[:2] + [{"name": "light.safetensors", "multiplier": "0.6;0.2"}])
    r.check("a LoRA of the user's swapped for another keeps the bar too",
            put["loras_multipliers"].split("\n")[0] == "1 1.0|0.6;0.2"
            and put["activated_loras"] == ["lightx2v.safetensors", "causvid.safetensors", "light.safetensors"],
            repr(put["loras_multipliers"]))
    put = macros.settings_for(STACKED, None, found[:2])
    r.check("as does taking the user's away, WanGP's own two left before it",
            put["loras_multipliers"].split("\n")[0] == "1 1.0|", repr(put["loras_multipliers"]))
    for name, loras in (
        ("one of WanGP's own renamed", [dict(found[0], name="other.safetensors")] + found[1:]),
        ("WanGP's own two swapped", [found[1], found[0]] + found[2:]),
        ("fewer LoRAs than stood before the bar", found[:1]),
    ):
        put = macros.settings_for(STACKED, None, [dict(item) for item in loras])
        r.check(f"with {name}, the bar goes: it would mark LoRAs that are not WanGP's",
                "|" not in put["loras_multipliers"] and put["loras_multipliers"].split("\n")[1:] == [
                    "#lora_off 3 0.8 detail.safetensors", "#lora_group A motion.safetensors"],
                repr(put["loras_multipliers"]))
    put = macros.settings_for({"activated_loras": ["a"], "loras_multipliers": "1 1|0.8"}, None,
                              [{"name": "a", "multiplier": "0.5"}])
    r.check("and a bar that stood after more words than there are LoRAs goes too",
            put["loras_multipliers"] == "0.5", repr(put["loras_multipliers"]))
    for held, given in (("0.5:0.9", "0.5;0.9"), ("1,0.5", "1;0.5"), ("0.5:0.9", "0.50:0.9")):
        put = macros.settings_for({"activated_loras": ["a"], "loras_multipliers": held}, None,
                                  [{"name": "a", "multiplier": given}])
        r.check(f"{given} is not taken for {held}: it is written as given",
                put["loras_multipliers"] == given, repr(put["loras_multipliers"]))
    put = macros.settings_for({"activated_loras": ["a"], "loras_multipliers": "#lora_off 1 0.8 x.safetensors"}, None, [])
    r.check("no LoRAs at all leave the comment lines alone, and no empty line before them",
            put["loras_multipliers"] == "#lora_off 1 0.8 x.safetensors" and put["activated_loras"] == [],
            repr(put["loras_multipliers"]))
    put = macros.settings_for(SETTINGS, None, [{"name": "x", "weight": 0.5}, {"name": "y", "weight": -0.25}])
    r.check("weights alone are written as before, one a LoRA",
            put["loras_multipliers"] == "0.5 -0.25" and put["activated_loras"] == ["x", "y"], repr(put["loras_multipliers"]))
    r.check("a multiplier wins over a weight given beside it",
            macros._clean_loras([{"name": "a", "weight": 0.5, "multiplier": "1,0.5"}])  # noqa: SLF001
            == [{"name": "a", "weight": 1.0, "multiplier": "1,0.5"}])

    known = macros.loras_of({"activated_loras": ["a"], "loras_multipliers": "12"})
    r.check("WanGP's own word, handed back for the same LoRA in the same place, is carried as it stands",
            macros._clean_loras([{"name": "a", "multiplier": "12"}], known)  # noqa: SLF001
            == [{"name": "a", "weight": 12.0, "multiplier": "12"}])
    for name, loras in (("the same word for another LoRA", [{"name": "b", "multiplier": "12"}]),
                        ("the same LoRA a place later", [{"name": "z", "multiplier": "1"}, {"name": "a", "multiplier": "12"}])):
        try:
            macros._clean_loras(loras, known)  # noqa: SLF001
            code = ""
        except IntegrationError as error:
            code = error.code
        r.check(f"while {name} is held to WanGP's grammar like any other", code == errors.REQUEST_INVALID, code)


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
    r.check("and what is editable in it: the prompt, the size and the LoRAs, each with its multiplier as WanGP reads it",
            answer["prompt"] == SETTINGS["prompt"] and answer["size"] == {"width": 1280, "height": 720}
            and answer["loras"] == [{"name": "motion.safetensors", "weight": 1.0, "multiplier": "1.0;0.6"},
                                    {"name": "grain.safetensors", "weight": 0.8, "multiplier": "0.8"}],
            str(answer["loras"]))
    composed = [payload for operation, payload in child.asked if operation == protocol.CONTROL_COMPOSE]
    r.check("the settings were read inheriting the committed form",
            len(composed) == 1 and composed[0].get("inherit") is True, str(child.operations()))
    control.use_transport(Child(form_state={"lset_name": "", "lset_filter": "user", "lset_picks": {"user": "a preset"}}))
    try:
        kept = macros.snapshot()
    finally:
        control.use_transport(None)
    r.check("a snapshot keeps none of WanGP's LoRA-preset memory, which WanGP since v21.10 refuses in a task",
            kept["ok"] and kept["snapshot"]["settings"] == SETTINGS, str(sorted(kept["snapshot"]["settings"])))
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
    for given, said in (
        ("", "is empty"),
        ("   ", "is empty"),
        (0.7, "is text, as WanGP writes it"),
        (["1", "0.5"], "is text, as WanGP writes it"),
        ("1 0.5", "with no spaces"),
        ("1|0.5", "with no spaces"),
        ("one", "with no spaces"),
        ("1,,0.5", "with no spaces"),
        (";1", "with no spaces"),
        ("1;", "with no spaces"),
        ("1e-1", "with no spaces"),
        ("#lora_off 1 1 x", "with no spaces"),
        ("11", "between -10 and 10"),
        ("1;-10.5", "between -10 and 10"),
        ("9" * 400, "between -10 and 10"),
        ("1," * 600 + "1", "at most"),
    ):
        answer = macros.submit(made, PROMPT, loras=[{"name": "motion.safetensors", "multiplier": given}])
        r.check(f"a multiplier {str(given)[:24]!r} is refused in a sentence that says why",
                answer["ok"] is False and answer["code"] == errors.REQUEST_INVALID and said in answer["message"]
                and "multiplier" in answer["message"], str(answer))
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

    odd = dict(made, snapshot=dict(made["snapshot"], settings=dict(SETTINGS, loras_multipliers="1.0;0.6 1e-1")))
    control.use_transport(Child())
    try:
        answer = macros.submit(odd, PROMPT, loras=macros.loras_of(odd["snapshot"]["settings"]))
    finally:
        control.use_transport(None)
    r.check("a snapshot's own multiplier, handed back unchanged, is carried even where it is no word this side writes",
            answer["ok"] and _stored(answer["job_id"])["snapshot"]["settings"]["loras_multipliers"] == "1.0;0.6 1e-1",
            str(answer))

    for name, loras, wanted in (
        ("the snapshot's own LoRAs, as the snapshot read them", [dict(item) for item in made["loras"]],
         SETTINGS["loras_multipliers"]),
        ("a schedule a step for one and a schedule a phase for the other",
         [{"name": "motion.safetensors", "multiplier": "1,0.75,0.5;0.6"}, {"name": "grain.safetensors", "multiplier": "0.8;0"}],
         "1,0.75,0.5;0.6 0.8;0"),
    ):
        control.use_transport(Child())
        try:
            answer = macros.submit(made, PROMPT, loras=loras)
        finally:
            control.use_transport(None)
        settings = _stored(answer.get("job_id"))["snapshot"]["settings"] if answer.get("ok") else {}
        r.check(f"a job given {name} runs at exactly those multipliers",
                answer["ok"] and settings.get("loras_multipliers") == wanted
                and settings.get("activated_loras") == SETTINGS["activated_loras"], str(settings.get("loras_multipliers")))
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


def progress_checks(r: Results, scratch) -> None:
    """``status()``'s ``progress`` (bridge 1.22.0): the bridge's last word on how far
    WanGP has got, while the job generates - and None at every other time.

    The record is the bridge's, given to the queue the way the executor gives it
    (``outbox.record_execution``), so what is held is the queue's keeping of it and
    ``status()``'s answer, end to end from a record."""
    setup(scratch)
    control.use_transport(Child())
    try:
        made = macros.snapshot()
        job_id = macros.submit(made, PROMPT)["job_id"]
        other = macros.submit(made, PROMPT)["job_id"]
    finally:
        control.use_transport(None)
    execution_id = _stored(job_id)["execution_id"]
    r.check("a job still waiting has no progress", macros.status(job_id)["progress"] is None
            and "progress" in macros.status(job_id))

    def said(state, progress=None, job=job_id):
        record = {"execution_id": _stored(job)["execution_id"], "state": state, "stage": "generating"}
        if progress is not None:
            record["progress"] = progress
        return outbox.record_execution(job, record)

    said(protocol.EXEC_QUEUED, {"step": 1, "steps": 8})
    r.check("nor one waiting in WanGP's queue, whatever the record was sent",
            macros.status(job_id)["phase"] == macros.PHASE_WAITING and macros.status(job_id)["progress"] is None)
    said(protocol.EXEC_RUNNING, {"step": 2, "steps": 8, "text": "Denoising", "elapsed": 4.25})
    found = macros.status(job_id)
    r.check("a generating job answers the bridge's progress, as the protocol reads it",
            found["phase"] == macros.PHASE_RUNNING
            and found["progress"] == {"step": 2, "steps": 8, "fraction": 0.25, "text": "Denoising", "elapsed": 4.2},
            str(found))
    r.check("in exactly its keys", set(found["progress"]) == {"step", "steps", "fraction", "text", "elapsed"})
    r.check("and the queue's own record of the job says the same",
            outbox.get(job_id)["progress"] == found["progress"] and _stored(job_id)["progress"] == found["progress"])
    said(protocol.EXEC_RUNNING, {"step": 5, "steps": 8, "text": "Denoising", "elapsed": 9.0})
    r.check("each record's word replaces the last", macros.status(job_id)["progress"]["step"] == 5)
    said(protocol.EXEC_RUNNING)
    r.check("a record that says none - an older bridge's - is none, never the word before",
            macros.status(job_id)["phase"] == macros.PHASE_RUNNING and macros.status(job_id)["progress"] is None)
    said(protocol.EXEC_RUNNING, {"fraction": 0.5, "elapsed": 12.0})
    said(protocol.EXEC_QUEUED, {"step": 6, "steps": 8})
    r.check("WanGP back between two tasks with it at the head: waiting, and no progress",
            macros.status(job_id)["phase"] == macros.PHASE_WAITING and macros.status(job_id)["progress"] is None
            and _stored(job_id)["progress"] is None)
    said(protocol.EXEC_RUNNING, {"step": 7, "steps": 8})
    outbox.record_execution(job_id, {"execution_id": execution_id, "state": protocol.EXEC_DONE,
                                     "generated_files": [], "progress": {"step": 8, "steps": 8}})
    done = macros.status(job_id)
    stored = config.read_document(outbox.OUTBOX_NAME, {})
    written = next(job for job in stored["jobs"] if job["job_id"] == job_id)
    r.check("a finished job has none, and none is written for it",
            done["phase"] == macros.PHASE_DONE and done["progress"] is None and written.get("progress") is None,
            str((done["progress"], written.get("progress"))))

    said(protocol.EXEC_RUNNING, {"step": 3, "steps": 8}, job=other)
    r.check("another job generating has its own", macros.status(other)["progress"]["step"] == 3)
    cancelled = macros.cancel(other)
    stored = config.read_document(outbox.OUTBOX_NAME, {})
    written = next(job for job in stored["jobs"] if job["job_id"] == other)
    r.check("and a cancel while it generates leaves none: not answered, not written",
            cancelled["phase"] == macros.PHASE_CANCELLED and macros.status(other)["progress"] is None
            and outbox.get(other)["progress"] is None and written.get("progress") is None, str(written.get("progress")))

    # A queue document that says otherwise - written by an older Forge, or by hand -
    # is read by the same rule.
    document = config.read_document(outbox.OUTBOX_NAME, {})
    for job in document["jobs"]:
        if job["job_id"] == job_id:
            job["progress"] = {"step": 1, "steps": 2}
    config.write_document(outbox.OUTBOX_NAME, document)
    r.check("a stored job that is not generating is read with no progress, whatever its document says",
            _stored(job_id)["progress"] is None and macros.status(job_id)["progress"] is None)
    for job in document["jobs"]:
        if job["job_id"] == job_id:
            job["state"] = outbox.GENERATION_RUNNING
            job["progress"] = {"step": 9, "steps": 2, "text": "x" * 400, "stray": True}
    config.write_document(outbox.OUTBOX_NAME, document)
    r.check("and a generating one's is read as the protocol reads a record's",
            _stored(job_id)["progress"] == {"step": 2, "steps": 2, "fraction": 1.0, "text": "x" * 120, "elapsed": 0.0},
            str(_stored(job_id)["progress"]))

    r.check("a job the queue never held has no progress", macros.status("0123456789abcdef")["progress"] is None)
    folder = pathlib.Path(scratch) / "made"
    folder.mkdir()
    config.update(outputs_folder=str(folder))
    (folder / "one.mp4").write_bytes(b"video")
    outputs.remember("feedfacefeedface", [str(folder / "one.mp4")], model="LTX 2.3 Distilled")
    swept = macros.status("feedfacefeedface")
    r.check("nor a job the queue has swept", swept["found"] and swept["progress"] is None, str(swept))


def file_checks(r: Results, scratch) -> None:
    """Bridge 1.23.0: the settings a video or picture WanGP made carries, as a macro keeps them.

    ModelSwitchRefiner's ``@object.info`` names a file of the user's objects folder; this
    side hands the bridge a reference to it - never the path - and keeps what WanGP reads
    from it as :func:`macros.snapshot` keeps a page's. Every refusal is a sentence, and
    (2026-12-11: "If a macro from an object tries to recall a LoRa or a model checkpoint
    that doesn't exist, I should get an error") a LoRA this WanGP does not hold is one.
    """
    setup(scratch)
    # The handoff folder WanGP is handed references in: this check's own, empty.
    wangp_config.use_config_dir(pathlib.Path(scratch) / "wangp")
    folder = pathlib.Path(scratch) / "objects"
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "harbour at dusk.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    text = folder / "harbour notes.txt"
    text.write_text("a note", encoding="utf-8")
    keys = sorted(macro())
    asked = []

    def watched(model=None, fresh=False):
        asked.append((dict(model or {}), fresh))
        return ready(model, fresh)

    def leftovers():
        return sorted(path.name for path in handoff.handoff_root().iterdir())

    def snapshot_of(path, wangp):
        control.use_transport(wangp)
        try:
            return macros.snapshot_of_file(path)
        finally:
            control.use_transport(None)

    targets.use_readiness(watched)
    reader = Reader()
    answer = snapshot_of(video, reader)
    r.check("a file's settings are asked for by a reference, never by its path",
            len(reader.references()) == 1 and protocol.valid_handoff_id(reader.references()[0])
            and not any(str(video) in json.dumps(payload) or "harbour" in json.dumps(payload)
                        for _operation, payload in reader.asked), str(reader.asked))
    r.check("the note named the file while the bridge read it", reader.notes == [str(video)], str(reader.notes))
    r.check("and is gone once the answer is in", leftovers() == [], str(leftovers()))
    r.check("no model is asked for: the file's own is the one read",
            all(not payload.get("model_type") for operation, payload in reader.asked
                if operation == protocol.CONTROL_COMPOSE), str(reader.asked))
    r.check("the answer is a snapshot's, key for key", sorted(answer) == keys, str(sorted(answer)))
    r.check("of the file's own model, asked of the readiness gate fresh",
            asked == [({"type": GGUF}, True)], str(asked))
    r.check("its settings are the file's, kept whole, under a base that says it was a file",
            answer["ok"] and answer["snapshot"]["settings"] == FILE_SETTINGS
            and answer["snapshot"]["source"] == protocol.BASE_FILE and answer["snapshot"]["model_type"] == GGUF,
            str(answer.get("snapshot")))
    r.check("and what a call may change is read from them: the prompt, the size and the LoRAs with their schedules",
            answer["prompt"] == FILE_SETTINGS["prompt"] and answer["size"] == {"width": 832, "height": 480}
            and answer["loras"] == [{"name": "motion.safetensors", "weight": 1.0, "multiplier": "1.0,0.8,0.6"}],
            str({key: answer.get(key) for key in ("prompt", "size", "loras")}))
    r.check("the target and its family are the gate's, in ModelSwitchRefiner's words",
            answer["target"] == targets.TARGET_LTX23 and answer["family"] == "ltx23"
            and answer["fields"] == ["start", "end"] and answer["version"] == macros.VERSION,
            str({key: answer.get(key) for key in ("target", "family", "fields")}))
    control.use_transport(Child())
    try:
        made = macros.submit(answer, PROMPT)
    finally:
        control.use_transport(None)
    stored = _stored(made.get("job_id")) or {}
    r.check("a macro made from a file runs as any other: checked, then stored at the file's settings",
            made.get("ok") is True and (stored.get("snapshot") or {}).get("source") == protocol.BASE_FILE
            and (stored.get("snapshot") or {}).get("settings", {}).get("num_inference_steps") == 8,
            str({key: made.get(key) for key in ("ok", "code", "message")}))

    for name, path in (("that is not there", folder / "gone.mp4"),
                       ("named by a relative path", pathlib.Path(os.path.relpath(video))),
                       ("named by nothing", ""), ("named by None", None), ("that is a folder", folder)):
        reader = Reader()
        answer = snapshot_of(path, reader)
        r.check(f"a file {name} is refused before WanGP is asked",
                answer["ok"] is False and answer["code"] == errors.REQUEST_INVALID
                and answer["message"] == "That file is not there." and not reader.asked, str(answer))
    for path in (text, folder / "still.gif"):
        if not path.exists():
            path.write_bytes(b"GIF89a")
        reader = Reader()
        answer = snapshot_of(path, reader)
        r.check(f"a {path.suffix} file, which WanGP reads no settings from, is refused before WanGP is asked",
                answer["ok"] is False and answer["code"] == errors.OUTPUT_NO_SETTINGS and answer["message"]
                and not reader.asked, str(answer))

    for name, reader, code, words in (
            ("that does not answer", Reader(hello_status=503), errors.CONTROL_UNAVAILABLE, "not answering"),
            ("that cannot be reached", Reader(hello_status="raises"), errors.CONTROL_UNAVAILABLE, "not answering"),
            ("whose bridge is older than 1.23.0", Reader(settings_file=False), errors.BRIDGE_COMPONENT_INCOMPATIBLE,
             "reinstall it from the WanGP tab")):
        answer = snapshot_of(video, reader)
        r.check(f"a WanGP {name} is refused in a sentence, with no reference written and nothing read",
                answer["ok"] is False and answer["code"] == code and words in answer["message"]
                and not reader.references() and leftovers() == [], str(answer))

    for code, words in ((errors.OUTPUT_NO_SETTINGS, "That file holds no settings WanGP can read."),
                        (errors.MODEL_UNAVAILABLE, "That file was made with a model this WanGP does not have."),
                        (errors.HANDOFF_NOT_FOUND, "That file is not there any more."),
                        (errors.COMPOSE_UNAVAILABLE, "That file's settings could not be read.")):
        reader = Reader(refusal=code)
        answer = snapshot_of(video, reader)
        r.check(f"the bridge's {code} is said in a sentence, and the reference is gone all the same",
                answer["ok"] is False and answer["code"] == code and answer["message"] == words
                and len(reader.references()) == 1 and leftovers() == [], str(answer))

    targets.use_readiness(blocked)
    answer = snapshot_of(video, Reader())
    r.check("a model the readiness gate turns away is refused in the gate's own words",
            answer["ok"] is False and answer["code"] == errors.WANGP_NOT_RUNNING
            and answer["message"] == "WanGP is not running.", str(answer))
    targets.use_readiness(watched)

    answer = snapshot_of(video, Reader(missing=["motion.safetensors"]))
    r.check("a LoRA the file was made with that WanGP does not hold is an error, named in a sentence",
            answer["ok"] is False and answer["code"] == errors.SETTINGS_LORA_MISSING
            and answer["message"] == 'That file was made with the LoRA "motion.safetensors", which WanGP does not have.',
            str(answer))
    many = [f"{letter}.safetensors" for letter in "abcdef"]
    answer = snapshot_of(video, Reader(missing=many))
    r.check("several are named together, four of them and how many more",
            answer["ok"] is False and answer["code"] == errors.SETTINGS_LORA_MISSING
            and answer["message"] == ('That file was made with LoRAs WanGP does not have: "a.safetensors", '
                                      '"b.safetensors", "c.safetensors", "d.safetensors" and 2 more.'), str(answer))
    r.check("the missing LoRA's code has words of its own", bool(errors.message(errors.SETTINGS_LORA_MISSING)))

    # Under the real readiness decision: the file's model, checked as WanGP defines it.
    targets.use_readiness(None)
    targets.forget()
    control.reset_for_tests()
    reader = Reader(last_model="minimax_h3_fl2va")
    answer = snapshot_of(video, reader)
    r.check("under the real gate, a file of the user's LTX 2.3 Distilled GGUF is that model, whatever WanGP last chose",
            answer["ok"] and answer["target"] == targets.TARGET_LTX23 and answer["model"].get("type") == GGUF,
            str({key: answer.get(key) for key in ("ok", "code", "message", "target")}))
    r.check("and the gate checked that model, not the page's",
            [payload.get("model_type") for operation, payload in reader.asked if operation == protocol.CONTROL_MODEL] == [GGUF],
            str(reader.operations()))
    targets.use_readiness(ready)

    lines = []
    original = outbox._journal  # noqa: SLF001
    outbox._journal = lambda message: lines.append(str(message))  # noqa: SLF001
    try:
        snapshot_of(video, Reader())
        snapshot_of(video, Reader(missing=["motion.safetensors"]))
        snapshot_of(video, Reader(settings_file=False))
        snapshot_of(video, Reader(refusal=errors.MODEL_UNAVAILABLE))
    finally:
        outbox._journal = original  # noqa: SLF001
    r.check("the journal says what came of each file's snapshot",
            lines == [f"macros: snapshot of a file's settings: {GGUF} ({len(FILE_SETTINGS)} settings)",
                      f"macros: snapshot of a file refused: 1 LoRA(s) not here ({GGUF})",
                      "macros: snapshot of a file refused: the bridge is older than 1.23.0",
                      "macros: snapshot of a file refused: MODEL_UNAVAILABLE"], str(lines))
    r.check("and never the file's name, its folder, its prompt or a LoRA's name",
            not any("harbour" in line or str(folder) in line or "gulls" in line or "motion" in line for line in lines),
            str(lines))


#: A table of sizes as a bridge from 1.24.0 sends one for LTX 2.3 Distilled: WanGP's
#: presets for the model in WanGP's order, with the model's block, sides and budget - and,
#: as no WanGP writes but a reading must survive, a size twice and a label too long.
SIZES = {
    "block": 32, "locked": False, "max_width": 1920, "max_height": 1920, "min_pixels": 0, "budget": 1280 * 720,
    "presets": [{"value": "1920x1088", "label": "1920x1088 (16:9)", "recommended": True},
                {"value": "1280x704", "label": "1280x704 (16:9), the label of a preset that runs on", "recommended": True},
                {"value": "1920x1088", "label": "1920x1088 again", "recommended": False},
                {"value": "2560x1440", "label": "2560x1440 (16:9)", "recommended": False}],
}
#: Every key a snapshot answers when it is taken, closed: ModelSwitchRefiner reads them
#: by name, and one that goes missing leaves its macros without it with nothing said.
SNAPSHOT_KEYS = {"ok", "version", "code", "message", "target", "label", "family", "model", "fields", "snapshot",
                 "prompt", "size", "loras", "resolutions"}


def resolution_checks(r: Results, scratch) -> None:
    """Bridge 1.24.0: a snapshot carries WanGP's own table of sizes for its model.

    ModelSwitchRefiner keeps it on each WanGP macro and lets its model choose a video's
    size from the recommended rows alone - "for video, has to be one of wan2gp allowable
    resolution ... from that list of allowable, our LLM should be left to decide from what
    is recommended" - and refuses a size that is not in it. This side carries what the
    bridge answered, as Forge's reading of the compose answer left it, and None from an
    older bridge: never a table of its own making.
    """
    setup(scratch)
    wanted = protocol.normalize_resolutions(SIZES)

    def snapshot_with(child):
        control.use_transport(child)
        try:
            return macros.snapshot()
        finally:
            control.use_transport(None)

    answer = snapshot_with(Child(resolutions=SIZES))
    r.check("a snapshot carries WanGP's table of sizes for its model, as Forge's reading of the compose answer left it",
            answer["ok"] and wanted is not None and answer["resolutions"] == wanted
            and [preset["value"] for preset in answer["resolutions"]["presets"]] == ["1920x1088", "1280x704", "2560x1440"]
            and [preset["recommended"] for preset in answer["resolutions"]["presets"]] == [True, True, False]
            and len(answer["resolutions"]["presets"][1]["label"]) == protocol.RESOLUTION_LABEL_MAX,
            json.dumps(answer.get("resolutions")))
    r.check("with the model's rules beside the sizes: its block, its sides, its least and its budget",
            {key: answer["resolutions"][key] for key in ("block", "locked", "max_width", "max_height", "min_pixels", "budget")}
            == {"block": 32, "locked": False, "max_width": 1920, "max_height": 1920, "min_pixels": 0, "budget": 1280 * 720})
    r.check("a snapshot answers exactly its keys, the table among them, and its version is still 1",
            set(answer) == SNAPSHOT_KEYS and answer["version"] == macros.VERSION == 1, str(sorted(answer)))
    older = snapshot_with(Child())
    r.check("a bridge older than 1.24.0 sends no table, and the snapshot says None rather than one of its own",
            older["ok"] and older["resolutions"] is None and set(older) == SNAPSHOT_KEYS, str(older.get("resolutions")))
    unread = snapshot_with(Child(resolutions={"presets": [{"value": "8x8", "label": "too small"}], "budget": 1}))
    r.check("and a table with no size Forge could hand WanGP is no table either",
            unread["ok"] and unread["resolutions"] is None, str(unread.get("resolutions")))
    r.check("the table rides beside the frozen base, never in what a job stores",
            "resolutions" not in answer["snapshot"] and "resolutions" not in answer["snapshot"]["settings"],
            str(sorted(answer["snapshot"])))

    # A file's settings: the table of the model that made the file.
    wangp_config.use_config_dir(pathlib.Path(scratch) / "wangp")
    folder = pathlib.Path(scratch) / "objects"
    folder.mkdir(parents=True, exist_ok=True)
    video = folder / "harbour at dusk.mp4"
    video.write_bytes(b"\x00\x00\x00\x18ftypmp42")

    def file_with(reader):
        control.use_transport(reader)
        try:
            return macros.snapshot_of_file(video)
        finally:
            control.use_transport(None)

    found = file_with(Reader(resolutions=SIZES))
    r.check("a file's snapshot carries the table of the file's model, read the same way",
            found["ok"] and found["resolutions"] == wanted and set(found) == SNAPSHOT_KEYS, str(found.get("resolutions"))[:200])
    found = file_with(Reader())
    r.check("and None from a bridge that sent none", found["ok"] and found["resolutions"] is None, str(found.get("resolutions")))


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
            multiplier_checks(r)
            snapshot_checks(r)
            page_model_checks(r, str(pathlib.Path(scratch) / "model"))
            submit_checks(r, str(pathlib.Path(scratch) / "submit"))
            status_checks(r, str(pathlib.Path(scratch) / "status"))
            progress_checks(r, str(pathlib.Path(scratch) / "progress"))
            file_checks(r, str(pathlib.Path(scratch) / "file"))
            resolution_checks(r, str(pathlib.Path(scratch) / "sizes"))
            quiet_checks(r, str(pathlib.Path(scratch) / "quiet"))
        finally:
            control.use_transport(None)
            targets.use_readiness(None)
            outbox.reset_for_tests()
            executor.reset_for_tests()
            config.use_config_dir(None)
            wangp_config.use_config_dir(None)
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
