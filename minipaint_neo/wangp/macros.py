"""Conversation+ on WanGP: what SD-Neo-ModelSwitchRefiner's macros ask of this extension.

That extension's Conversation+ (its ``docs/28-conversation-plus.md``) lets its local
language model make videos in WanGP from **macros**: a snapshot of the model the WanGP
page is on and the settings WanGP has recorded for it, taken once from the assistant's
⋯ menu on the WanGP tab and kept by that extension, then run later from a conversation
with a prompt the model writes (or a fixed one), a size, LoRAs, and a first or last frame
taken from the conversation. It reads this module by name, as it reads
``presence.report()`` and ``studio.video_file()``, and only when this package is loaded:

``snapshot(model=None)``
    The model the WanGP page is on (``targets.readiness``: running, answering, one of the
    four the Clipboard sends to, defined and downloaded) and the settings WanGP records
    for it now (``control.compose``, inheriting the committed form). ``model`` is the
    page's, in the four strings its tab hears it in; without one, WanGP is asked which
    model it chose last (:func:`_model_to_snapshot`). Answers
    ``{ok, code, message}`` and, when ok, ``target``, ``label``, ``family``, ``model``,
    ``fields``, ``snapshot`` (the frozen base, the shape a job stores), and what is
    editable in it: ``prompt``, ``size`` and ``loras``. Refused in a sentence otherwise.

``submit(macro, prompt, images=None, size=None, loras=None)``
    One server-executed job (``origin`` ``api``, never gated by the Clipboard's screens)
    at the macro's frozen settings, with the prompt, the size (``resolution``) and the
    LoRAs (``activated_loras``, ``loras_multipliers``) put in, its pictures staged and
    owned by the job, WanGP's own check of the job asked BEFORE it is stored - the trap
    "Check before you store": storing wakes the executor, which would compose and send a
    lone job at once - and then stored with its settings frozen, so its turn composes
    nothing. ``images`` is ``{"start": picture, "end": picture, "references": [...]}``,
    each a PIL image or a path; a field the macro's model is not sent is left out
    (``targets.narrow``). Answers ``{ok, job_id, state}`` or ``{ok: False, code, message}``.

``status(job_id)``
    ``{ok, found, state, phase, stage, error, generated}``: ``phase`` is one of
    :data:`PHASES`, closed words a page can draw; ``generated`` a count.

``output_files(job_id)``
    The files the job made, as paths in WanGP's outputs folder and nowhere else, newest
    last - read from the outputs ledger, which outlives the job's two minutes in the queue.

``cancel(job_id)``
    The queue's own cancel. A job WanGP has already taken runs on: WanGP's queue is the
    user's too (``outbox.cancel``).

Nothing here logs a prompt, a path or a picture: the journal sees job ids, model types,
codes and counts.
"""

from __future__ import annotations

import pathlib
import re
import typing

from . import errors
from .errors import IntegrationError

#: The shape of what this module answers. Read by ModelSwitchRefiner beside each answer;
#: a change that removes or renames a key moves it.
VERSION = 1

#: Closed words for where a job stands, from the queue's many states.
PHASE_WAITING = "waiting"
PHASE_RUNNING = "running"
PHASE_DONE = "done"
PHASE_FAILED = "failed"
PHASE_CANCELLED = "cancelled"
PHASES = (PHASE_WAITING, PHASE_RUNNING, PHASE_DONE, PHASE_FAILED, PHASE_CANCELLED)

#: The page a macro's job is pressed from: none - the queue asks every job for one, and
#: a job of a conversation's has no page; this names the door instead ("macros01").
PAGE = "6d6163726f733031"

#: ModelSwitchRefiner's word for each target's model family.
FAMILIES = {
    "fl2va": "minimax_h3",
    "ref2va": "minimax_h3",
    "ltx23": "ltx23",
    "ltx25": "ltx25",
}

#: How many LoRAs a macro may carry into a job, and how long a name may be.
MAX_LORAS = 12
MAX_LORA_NAME = 200
#: The sizes a job may be given, a side each.
MIN_SIDE = 64
MAX_SIDE = 4096

_RESOLUTION = re.compile(r"^\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*$")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def _journal(message: str) -> None:
    try:
        from ..clipboard import outbox

        outbox._journal(f"macros: {message}")  # noqa: SLF001 - the queue's own journal
    except Exception:  # noqa: BLE001 - a journal line is never worth a call
        pass


def _refusal(code: str, message: str = "") -> dict:
    return {"ok": False, "version": VERSION, "code": str(code or errors.INTERNAL_ERROR),
            "message": str(message or errors.message(code))[:400]}


# ---------------------------------------------------------------- snapshot --


def size_of(settings: typing.Mapping[str, typing.Any]) -> typing.Optional[dict]:
    """``{"width", "height"}`` from WanGP's ``resolution``, or None."""
    found = _RESOLUTION.match(str((settings or {}).get("resolution") or ""))
    if not found:
        return None
    width, height = int(found.group(1)), int(found.group(2))
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        return None
    return {"width": width, "height": height}


def loras_of(settings: typing.Mapping[str, typing.Any]) -> typing.List[dict]:
    """The LoRAs WanGP's settings activate, each with its first multiplier.

    WanGP keeps them as a list of file names and one string of multipliers, a word
    each, where a word may hold a value per phase (``1.0;0.6``); the first is the
    one a macro edits, and a missing one is 1.
    """
    names = (settings or {}).get("activated_loras")
    names = [str(item) for item in names if isinstance(item, str) and item] if isinstance(names, (list, tuple)) else []
    words = str((settings or {}).get("loras_multipliers") or "").split()
    found = []
    for index, name in enumerate(names[:MAX_LORAS]):
        weight = 1.0
        if index < len(words):
            number = _NUMBER.search(words[index])
            if number:
                weight = float(number.group(0))
        found.append({"name": name[:MAX_LORA_NAME], "weight": weight})
    return found


def _model_to_snapshot(model: typing.Any) -> dict:
    """The model a snapshot is of: the page's, when the caller names it, else the one
    WanGP chose last, asked of WanGP now.

    The page's model is what the Clipboard asks about too, and it wins: it is the
    model on the screen the snapshot was pressed from. Without one, WanGP is asked
    here, fresh - its hello's ``model_type``, WanGP's own record of the model last
    chosen in any page (``server_config``'s ``last_model_type``, bridge 1.17.0). The
    readiness gate's own fallback reads only a hello the queue's thread took in the
    last fifteen seconds, which an idle WanGP has none of: until 2026-12-09 every
    snapshot asked without a model was refused as "WanGP has not said which model it
    is on yet" while WanGP's page sat on LTX 2.3 Distilled. This runs on a caller's
    worker thread, never on the event loop (``control.last_hello``), so it may ask.
    """
    from ..clipboard import enhance
    from . import control

    block = enhance.model_block(model)
    if block.get("type"):
        return block
    try:
        hello = control.hello(timeout=control.MODEL_TIMEOUT)
    except IntegrationError as error:
        _journal(f"snapshot: WanGP did not say which model it is on ({error.code})")
        return block
    except Exception as error:  # noqa: BLE001 - the gate says what is wrong, in its own words
        _journal(f"snapshot: WanGP did not say which model it is on ({type(error).__name__})")
        return block
    # A name that is no model type is refused by the gate in its own words.
    return dict(block, type=str(hello.get("model_type") or "")[:120])


def snapshot(model: typing.Any = None) -> dict:
    """The model the WanGP page is on and its settings now, as a macro keeps them."""
    from ..clipboard import executor, targets
    from . import control, protocol

    asked = _model_to_snapshot(model)
    view = targets.readiness(asked, fresh=True)
    if not view.get("ready"):
        code = view.get("code") or errors.TARGET_UNKNOWN
        name = str(asked.get("type") or "")
        said = name[:40] if protocol.MODEL_TYPE_RE.match(name) else "not a model type" if name else "no model"
        _journal(f"snapshot refused: {code} ({said})")
        return _refusal(code, view.get("message") or "")
    block = dict(view.get("model") or {})
    model_type = str(block.get("type") or "")
    try:
        answer = control.compose(model_type, inherit=True)
    except IntegrationError as error:
        return _refusal(error.code, f"WanGP's settings could not be read ({error.code}).")
    if not answer.get("ok"):
        return _refusal(answer.get("code") or errors.COMPOSE_UNAVAILABLE,
                        answer.get("message") or "WanGP's settings could not be read.")
    frozen = executor._snapshot_from(answer, {})  # noqa: SLF001 - the one shape a job stores
    settings = frozen["settings"]
    target = view.get("target") or ""
    _journal(f"snapshot of {model_type[:40]} ({len(settings)} settings)")
    return {
        "ok": True,
        "version": VERSION,
        "code": "",
        "message": "",
        "target": target,
        "label": view.get("target_label") or block.get("label") or model_type,
        "family": FAMILIES.get(target, ""),
        "model": block,
        "fields": list(view.get("fields") or []),
        "snapshot": frozen,
        "prompt": str(settings.get("prompt") or ""),
        "size": size_of(settings),
        "loras": loras_of(settings),
    }


# ------------------------------------------------------------------ submit --


def _clean_loras(loras: typing.Any) -> typing.Optional[typing.List[dict]]:
    if loras is None:
        return None
    if not isinstance(loras, (list, tuple)):
        raise IntegrationError(errors.REQUEST_INVALID, "loras is a list")
    kept = []
    for item in list(loras)[:MAX_LORAS]:
        if not isinstance(item, dict):
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA is an object")
        name = str(item.get("name") or "").strip()
        if not name or len(name) > MAX_LORA_NAME or "\n" in name:
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA needs a name")
        try:
            weight = float(item.get("weight", 1.0))
        except (TypeError, ValueError):
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's weight is a number")
        if not -10.0 <= weight <= 10.0:
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's weight is between -10 and 10")
        kept.append({"name": name, "weight": weight})
    return kept


def _clean_size(size: typing.Any) -> typing.Optional[dict]:
    if size is None:
        return None
    if not isinstance(size, dict):
        raise IntegrationError(errors.REQUEST_INVALID, "size is an object")
    try:
        width, height = int(size.get("width")), int(size.get("height"))
    except (TypeError, ValueError):
        raise IntegrationError(errors.REQUEST_INVALID, "a size is two whole numbers")
    if not (MIN_SIDE <= width <= MAX_SIDE and MIN_SIDE <= height <= MAX_SIDE):
        raise IntegrationError(errors.REQUEST_INVALID, f"a side is between {MIN_SIDE} and {MAX_SIDE}")
    return {"width": width, "height": height}


def settings_for(base: typing.Mapping[str, typing.Any], size: typing.Optional[dict] = None,
                 loras: typing.Optional[typing.List[dict]] = None) -> dict:
    """The macro's settings with its size and LoRAs put in; the base untouched."""
    settings = dict(base or {})
    if size is not None:
        settings["resolution"] = f"{size['width']}x{size['height']}"
    if loras is not None:
        settings["activated_loras"] = [item["name"] for item in loras]
        settings["loras_multipliers"] = " ".join(f"{item['weight']:g}" for item in loras)
    return settings


def _picture(value: typing.Any):
    """A PIL image from a picture handed over as an image or a path."""
    try:
        from PIL import Image
    except Exception:
        raise IntegrationError(errors.IMAGE_STAGE_INVALID, "no image library")
    if isinstance(value, Image.Image):
        return value
    if isinstance(value, (str, pathlib.Path)) and str(value):
        try:
            with Image.open(str(value)) as opened:
                opened.load()
                return opened.copy()
        except Exception as error:
            raise IntegrationError(errors.IMAGE_STAGE_INVALID, f"a picture could not be read ({type(error).__name__})")
    raise IntegrationError(errors.IMAGE_STAGE_INVALID, "a picture is an image or a path")


def _staged(images: typing.Any) -> typing.Tuple[dict, typing.List[str]]:
    """The request's ``images`` from the pictures handed over, and the tokens staged."""
    from .. import interop
    from . import protocol

    if not images:
        return {}, []
    if not isinstance(images, dict):
        raise IntegrationError(errors.REQUEST_INVALID, "images is an object")
    staged: typing.Dict[str, typing.Any] = {}
    tokens: typing.List[str] = []
    try:
        for field in (protocol.QUEUE_FIELD_START, protocol.QUEUE_FIELD_END):
            if images.get(field) is not None:
                handle = interop.stage_image(_picture(images[field]))["image"]
                tokens.append(handle["id"])
                staged[field] = handle
        references = images.get(protocol.QUEUE_FIELD_REFERENCES) or []
        if references:
            if not isinstance(references, (list, tuple)):
                raise IntegrationError(errors.REQUEST_INVALID, "references is a list")
            handles = []
            for value in list(references)[:4]:
                handle = interop.stage_image(_picture(value))["image"]
                tokens.append(handle["id"])
                handles.append(handle)
            staged[protocol.QUEUE_FIELD_REFERENCES] = handles
    except Exception:
        _discard(tokens)
        raise
    return staged, tokens


def _discard(tokens: typing.Sequence[str]) -> None:
    try:
        from .. import interop

        for token in tokens:
            interop.discard_staged(token)
    except Exception:  # noqa: BLE001 - a staged picture nobody owns is swept
        pass


def submit(macro: typing.Mapping[str, typing.Any], prompt: str, images: typing.Any = None,
           size: typing.Any = None, loras: typing.Any = None) -> dict:
    """One job at the macro's frozen settings. See the module docstring."""
    from ..clipboard import outbox, targets

    try:
        if not isinstance(macro, dict) or not isinstance(macro.get("snapshot"), dict):
            raise IntegrationError(errors.REQUEST_INVALID, "a macro carries the snapshot it was taken with")
        frozen = dict(macro["snapshot"])
        if not isinstance(frozen.get("settings"), dict) or not frozen["settings"]:
            raise IntegrationError(errors.REQUEST_INVALID, "the macro's snapshot holds no settings")
        if not isinstance(prompt, str) or not prompt.strip():
            raise IntegrationError(errors.REQUEST_INVALID, "a job needs a prompt")
        cleaned_size = _clean_size(size)
        cleaned_loras = _clean_loras(loras)
        frozen["settings"] = settings_for(frozen["settings"], cleaned_size, cleaned_loras)
        request: typing.Dict[str, typing.Any] = {"prompt": prompt}
        staged, tokens = _staged(images)
        if staged:
            request["images"] = staged
        target = str(macro.get("target") or "")
        if target:
            targets.narrow(request, target)
        try:
            answer = outbox.submit(request, PAGE, origin=outbox.ORIGIN_API, enhance=False,
                                   model=macro.get("model"), executor=outbox.EXECUTOR_SERVER,
                                   require_ready=False, settings=frozen)
        finally:
            # The job owns copies of what it was given (``job_inputs``); the staged
            # files were only the way in.
            _discard(tokens)
    except IntegrationError as error:
        _journal(f"a job was refused ({error.code})")
        return _refusal(error.code, errors.message(error.code, error.detail))
    _journal(f"job {answer['job_id'][:8]}: stored for {str(frozen.get('model_type') or '')[:40]}")
    return {"ok": True, "version": VERSION, "job_id": answer["job_id"], "state": answer["state"],
            "phase": phase_of(answer["state"]), "code": "", "message": ""}


# ------------------------------------------------------------------ status --


def phase_of(state: str) -> str:
    """Which of :data:`PHASES` a queue state is."""
    from ..clipboard import outbox

    if state == outbox.COMPLETED:
        return PHASE_DONE
    if state == outbox.CANCELLED:
        return PHASE_CANCELLED
    if state in (outbox.FAILED, outbox.EXECUTION_UNKNOWN, outbox.UNCONFIRMED):
        return PHASE_FAILED
    if state in (outbox.GENERATION_RUNNING,):
        return PHASE_RUNNING
    return PHASE_WAITING


def status(job_id: typing.Any) -> dict:
    """Where the job stands, in closed words; a job the queue has swept is read from
    the outputs ledger, which keeps what it made."""
    from ..clipboard import outbox

    job = outbox.get(job_id) if isinstance(job_id, str) and job_id else None
    if job is None:
        made = output_files(job_id)
        if made:
            return {"ok": True, "version": VERSION, "found": True, "state": outbox.COMPLETED,
                    "phase": PHASE_DONE, "stage": "", "error": None, "generated": len(made)}
        return {"ok": True, "version": VERSION, "found": False, "state": "", "phase": "",
                "stage": "", "error": None, "generated": 0}
    error = job.get("error") or None
    return {
        "ok": True,
        "version": VERSION,
        "found": True,
        "state": job["state"],
        "phase": phase_of(job["state"]),
        "stage": str(job.get("stage") or "")[:200],
        "error": {"code": str(error.get("code") or ""), "message": str(error.get("message") or "")[:300]} if error else None,
        "generated": int(job.get("generated_count") or 0),
    }


def output_files(job_id: typing.Any) -> typing.List[pathlib.Path]:
    """The files a job made, in WanGP's outputs folder only."""
    from ..clipboard import outputs

    if not isinstance(job_id, str) or not job_id:
        return []
    try:
        return list(outputs.paths_for_job(job_id))
    except Exception:  # noqa: BLE001 - a ledger that cannot be read made nothing we can name
        return []


def cancel(job_id: typing.Any) -> dict:
    """The queue's own cancel; see the module docstring."""
    from ..clipboard import outbox

    try:
        job = outbox.cancel(job_id)
    except IntegrationError as error:
        return _refusal(error.code, errors.message(error.code, error.detail))
    return {"ok": True, "version": VERSION, "state": job["state"], "phase": phase_of(job["state"]),
            "code": "", "message": ""}
