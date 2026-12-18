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
    ``fields``, ``snapshot`` (the frozen base, the shape a job stores), what is
    editable in it: ``prompt``, ``size`` and ``loras`` - each LoRA ``{name, weight,
    multiplier}``, ``multiplier`` its word of WanGP's ``loras_multipliers`` as WanGP
    reads it (a value a step, a phase or a branch: ``1,0.5;0.8``) and ``weight`` that
    word's first number (:func:`loras_of`) - and ``resolutions``, the sizes a job of
    the model may be given (bridge 1.24.0): WanGP's own table for the model as its
    Resolution list offers it, ``{block, locked, max_width, max_height, min_pixels,
    budget, presets}``, each preset ``{value, label, recommended}`` in WanGP's order -
    ``value`` ``"WIDTHxHEIGHT"``, ``recommended`` where WanGP recommends that size -
    and ``block`` the VAE block sizes are aligned to, ``locked`` a model that allows
    its own list alone, the two sides the largest it takes (None for no limit),
    ``min_pixels`` and ``budget`` its least and its recommended greatest in pixels
    (``protocol.normalize_resolutions``). None from a bridge older than 1.24.0, or a
    WanGP that could not say. Refused in a sentence otherwise.

``snapshot_of_file(path)``
    Bridge 1.23.0: the same answer, of the settings a video or picture WanGP made
    carries - the file's own model, its settings over that model's saved defaults,
    read by WanGP's own ``get_settings_from_file`` - for ModelSwitchRefiner's
    ``@object.info``. The file goes to the bridge as a reference note, never a path.
    Refused as ``snapshot`` is, and for a file with no settings, made with a model
    this WanGP does not have, or naming LoRAs it does not have (``SETTINGS_LORA_MISSING``).
    Its ``resolutions`` are the file's model's, as a snapshot's are the page's model's.

``submit(macro, prompt, images=None, size=None, loras=None)``
    One server-executed job (``origin`` ``api``, never gated by the Clipboard's screens)
    at the macro's frozen settings, with the prompt, the size (``resolution``) and the
    LoRAs (``activated_loras``, ``loras_multipliers``; each LoRA ``{name, multiplier}``,
    or ``{name, weight}`` as before, :func:`settings_for` - LoRAs the same as the
    snapshot's leave its two settings exactly as they were) put in, its pictures staged and
    owned by the job, WanGP's own check of the job asked BEFORE it is stored - the trap
    "Check before you store": storing wakes the executor, which would compose and send a
    lone job at once - and then stored with its settings frozen, so its turn composes
    nothing. ``images`` is ``{"start": picture, "end": picture, "references": [...]}``,
    each a PIL image or a path; a field the macro's model is not sent is left out
    (``targets.narrow``). Answers ``{ok, job_id, state}`` or ``{ok: False, code, message}``.

``status(job_id)``
    ``{ok, found, state, phase, stage, error, generated, progress}``: ``phase`` is one
    of :data:`PHASES`, closed words a page can draw; ``generated`` a count; ``progress``
    how far WanGP has got while the job generates - ``{step, steps, fraction, text,
    elapsed}`` from bridge 1.22.0 (``protocol.normalize_progress``) - and None at any
    other time, or from an older bridge.

``output_files(job_id)``
    The files the job made, as paths in WanGP's outputs folder and nowhere else, newest
    last - read from the outputs ledger, which outlives the job's two minutes in the queue.

``cancel(job_id)``
    The queue's own cancel (``outbox.cancel``): a job still waiting is cancelled here; one
    in WanGP's queue is taken out of it, and the one WanGP is making is stopped - that task
    alone, by its execution id, since WanGP's queue is the user's too. (Until 2026-12-12
    this said a job WanGP had taken ran on, which ``_cancel_server`` never did.)

Nothing here logs a prompt, a path or a picture: the journal sees job ids, model types,
codes and counts.
"""

from __future__ import annotations

import math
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

#: How long a LoRA's name may be. A macro carries as many LoRAs as it is given
#: (2026-12-18, the user's word: "macro should support whatever i set. No limit!"):
#: twelve until then, past which a WanGP macro's LoRAs were dropped without a word.
MAX_LORA_NAME = 200
#: How long one LoRA's multiplier may be: a value a step for every step of three
#: phases of a long run is well inside it.
MAX_MULTIPLIER = 1000
#: What WanGP reads a LoRA's multiplier as when its string has no word for it.
DEFAULT_MULTIPLIER = "1"
#: The values a multiplier may hold, as a weight always could.
MULTIPLIER_RANGE = (-10.0, 10.0)
#: The sizes a job may be given, a side each.
MIN_SIDE = 64
MAX_SIDE = 4096

_RESOLUTION = re.compile(r"^\s*(\d{2,5})\s*[xX]\s*(\d{2,5})\s*$")
_DECIMAL = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_NUMBER = re.compile(_DECIMAL)
#: A LoRA's multiplier as WanGP writes one (Wan2GP_lora's ``multiplier_codec`` table):
#: numbers joined by ``,`` (a value a step), ``;`` (a guidance phase) and ``:`` (WanGP's
#: multiplier branches, carried as written) - no space, which is what separates LoRAs.
_TOKEN = re.compile(rf"\A{_DECIMAL}(?:[,;:]{_DECIMAL})*\Z")
#: The same without branches: a token whose values can be compared number by number.
_PLAIN = re.compile(rf"\A{_DECIMAL}(?:[,;]{_DECIMAL})*\Z")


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


def multiplier_tokens(value: typing.Any) -> typing.Tuple[typing.List[str], int, typing.List[str]]:
    """WanGP's ``loras_multipliers`` as ``(tokens, bar, comments)``, read as WanGP reads it.

    Lines whose first character that is not a space is ``#`` are comments, which WanGP
    drops before it reads a single word, and are handed back one a line, unindented;
    the other lines are one run of words, a word a LoRA in ``activated_loras``' order.
    A single ``|`` is WanGP's boundary after its accelerator LoRAs: read as a space, and
    ``bar`` says how many words stood before it (-1 for none). The rules are WanGP's
    ``preparse_loras_multipliers`` as Wan2GP_lora's ``multiplier_codec`` mirrors them.
    Anything but a string is no words at all, which WanGP reads as 1 for every LoRA.
    """
    comments: typing.List[str] = []
    kept: typing.List[str] = []
    for line in (value if isinstance(value, str) else "").replace("\r", "").split("\n"):
        line = line.strip()
        if line.startswith("#"):
            comments.append(line)
        elif line:
            kept.append(line)
    flat = " ".join(kept)
    bar = flat.find("|")
    if bar < 0:
        return flat.split(), -1, comments
    left = flat[:bar].split()
    return left + flat[bar + 1:].replace("|", " ").split(), len(left), comments


def _first_number(token: str) -> float:
    """A multiplier's first number - the weight an older caller reads - else 1."""
    found = _NUMBER.search(token or "")
    number = float(found.group(0)) if found else 1.0
    return number if math.isfinite(number) else 1.0


def loras_of(settings: typing.Mapping[str, typing.Any]) -> typing.List[dict]:
    """The LoRAs WanGP's settings activate: ``{name, weight, multiplier}`` each.

    WanGP keeps them as a list of file names and one string of multipliers, a word a
    LoRA by position. ``multiplier`` is that LoRA's word exactly as WanGP reads it
    (:func:`multiplier_tokens`): a value a step (``1,0.5,0.25``), a phase
    (``1.0;0.6``), both (``1,0.8;0.7,0.5``) or WanGP's branches (``0.5:0.9``), and
    ``"1"`` where the string has no word for it, as WanGP reads a missing one.
    ``weight`` is the word's first number, kept for callers that read only that.
    """
    names = (settings or {}).get("activated_loras")
    names = list(names) if isinstance(names, (list, tuple)) else []
    words = multiplier_tokens((settings or {}).get("loras_multipliers"))[0]
    found = []
    for index, name in enumerate(names):
        if not isinstance(name, str) or not name:
            continue
        word = words[index] if index < len(words) else DEFAULT_MULTIPLIER
        found.append({"name": name[:MAX_LORA_NAME], "weight": _first_number(word), "multiplier": word})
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
        # WanGP's own table of sizes for the model (bridge 1.24.0), as Forge's
        # reading of the compose answer left it; None from an older bridge.
        "resolutions": answer.get("resolutions"),
    }


def snapshot_of_file(path: typing.Any) -> dict:
    """Bridge 1.23.0: the settings a video or picture WanGP made carries, as a macro
    keeps them - the same answer as :func:`snapshot`'s, of the file's own model.

    For ModelSwitchRefiner's ``@object.info`` (its ``mc_plus_objects``): a file of the
    user's objects folder named in a conversation, whose settings become a macro for that
    conversation alone - "My goal is not to recreate the exact image or video, but to get
    something like it". ``path`` is a file that extension already found in that folder;
    the bridge is handed a reference note to it (``handoff.write_reference``, as View
    Outputs' Send to WanGP hands one), never the path, and reads it with WanGP's own
    reader of a file's settings over the model's saved defaults
    (``compose.Composer.compose_file``). Refused in a sentence: a kind of file WanGP
    reads no settings from, a WanGP not answering or a bridge older than 1.23.0, a file
    with no settings or made with a model this WanGP does not have, a model the readiness
    gate turns away (not one of the four, not downloaded), and - 2026-12-11: "If a macro
    from an object tries to recall a LoRa or a model checkpoint that doesn't exist, I
    should get an error" - LoRAs this WanGP's folder for the model does not hold.
    """
    from ..clipboard import executor, targets
    from . import control, handoff, protocol

    found = pathlib.Path(str(path or ""))
    if not str(path or "") or not found.is_absolute() or not found.is_file():
        return _refusal(errors.REQUEST_INVALID, "That file is not there.")
    if not found.name.lower().endswith(protocol.SETTINGS_FILE_SUFFIXES):
        return _refusal(errors.OUTPUT_NO_SETTINGS)
    try:
        hello = control.hello(timeout=control.MODEL_TIMEOUT)
    except IntegrationError as error:
        _journal(f"snapshot of a file: WanGP did not answer ({error.code})")
        return _refusal(error.code, "WanGP is not answering, so that file's settings could not be read.")
    except Exception as error:  # noqa: BLE001 - said as a refusal, never raised to the caller
        _journal(f"snapshot of a file: WanGP did not answer ({type(error).__name__})")
        return _refusal(errors.CONTROL_UNAVAILABLE,
                        "WanGP is not answering, so that file's settings could not be read.")
    if not (hello.get("capabilities") or {}).get("settings_file"):
        _journal("snapshot of a file refused: the bridge is older than 1.23.0")
        return _refusal(errors.BRIDGE_COMPONENT_INCOMPATIBLE,
                        "WanGP's bridge is older than 1.23.0 and cannot read a file's settings: "
                        "reinstall it from the WanGP tab.")
    try:
        reference = handoff.write_reference(found)
    except IntegrationError as error:
        return _refusal(error.code, "That file could not be handed to WanGP.")
    try:
        answer = control.compose(settings_ref=reference)
    except IntegrationError as error:
        answer = {"ok": False, "code": error.code, "message": ""}
    finally:
        handoff.discard(reference)
    if not answer.get("ok"):
        code = answer.get("code") or errors.COMPOSE_UNAVAILABLE
        _journal(f"snapshot of a file refused: {code}")
        said = {
            errors.OUTPUT_NO_SETTINGS: "That file holds no settings WanGP can read.",
            errors.MODEL_UNAVAILABLE: "That file was made with a model this WanGP does not have.",
            errors.HANDOFF_NOT_FOUND: "That file is not there any more.",
            errors.HANDOFF_INVALID_ID: errors.message(errors.OUTPUT_NO_SETTINGS),
        }.get(code, "That file's settings could not be read.")
        return _refusal(code, said)
    model_type = str(answer.get("model_type") or "")
    view = targets.readiness({"type": model_type}, fresh=True)
    if not view.get("ready"):
        code = view.get("code") or errors.TARGET_UNKNOWN
        _journal(f"snapshot of a file refused: {code} ({model_type[:40] or 'no model'})")
        return _refusal(code, view.get("message") or "")
    missing = [str(name) for name in answer.get("missing_loras") or []]
    if missing:
        _journal(f"snapshot of a file refused: {len(missing)} LoRA(s) not here ({model_type[:40]})")
        if len(missing) == 1:
            said = f'That file was made with the LoRA "{missing[0][:120]}", which WanGP does not have.'
        else:
            more = f" and {len(missing) - 4} more" if len(missing) > 4 else ""
            said = ("That file was made with LoRAs WanGP does not have: "
                    + ", ".join(f'"{name[:80]}"' for name in missing[:4]) + more + ".")
        return _refusal(errors.SETTINGS_LORA_MISSING, said)
    frozen = executor._snapshot_from(answer, {})  # noqa: SLF001 - the one shape a job stores
    settings = frozen["settings"]
    target = view.get("target") or ""
    block = dict(view.get("model") or answer.get("model") or {})
    _journal(f"snapshot of a file's settings: {model_type[:40]} ({len(settings)} settings)")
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
        # WanGP's own table of sizes for the model (bridge 1.24.0), as Forge's
        # reading of the compose answer left it; None from an older bridge.
        "resolutions": answer.get("resolutions"),
    }


# ------------------------------------------------------------------ submit --


def _same_token(one: str, other: str) -> bool:
    """Whether two multipliers say the same to WanGP: the same words, or - with no
    branch in either - the same numbers in the same places (``1`` and ``1.0``)."""
    if one == other:
        return True
    if not (_PLAIN.match(one or "") and _PLAIN.match(other or "")):
        return False
    return ([[float(value) for value in phase.split(",")] for phase in one.split(";")]
            == [[float(value) for value in phase.split(",")] for phase in other.split(";")])


def _token_of(item: typing.Mapping[str, typing.Any]) -> str:
    """The multiplier one LoRA of a job is written with: its own, else its weight."""
    multiplier = item.get("multiplier")
    return multiplier if isinstance(multiplier, str) and multiplier else f"{float(item.get('weight', 1.0)):g}"


def _clean_multiplier(raw: typing.Any) -> str:
    """One LoRA's multiplier as a caller wrote it, held to WanGP's grammar, or refused."""
    if not isinstance(raw, str):
        raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's multiplier is text, as WanGP writes it")
    token = raw.strip()
    if not token:
        raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's multiplier is empty")
    if len(token) > MAX_MULTIPLIER:
        raise IntegrationError(errors.REQUEST_INVALID, f"a LoRA's multiplier is at most {MAX_MULTIPLIER} characters")
    if not _TOKEN.match(token):
        raise IntegrationError(errors.REQUEST_INVALID,
                               "a LoRA's multiplier is numbers joined by , (a value a step), ; (a phase) "
                               "or : (a branch), with no spaces, as WanGP writes it")
    low, high = MULTIPLIER_RANGE
    if not all(low <= float(value) <= high for value in _NUMBER.findall(token)):
        raise IntegrationError(errors.REQUEST_INVALID,
                               f"a LoRA's multiplier holds values between {low:g} and {high:g}")
    return token


def _clean_loras(loras: typing.Any,
                 known: typing.Sequence[typing.Mapping[str, typing.Any]] = ()) -> typing.Optional[typing.List[dict]]:
    """The job's LoRAs, ``{name, weight, multiplier}`` each, or refused in a sentence.

    A LoRA names its ``multiplier`` - a word of ``loras_multipliers`` as WanGP writes it
    - or, as before, a ``weight``; the multiplier wins when both are given. ``known`` is
    the snapshot's own (:func:`loras_of`): a LoRA in the same place, of the same name,
    with the same multiplier, is WanGP's word and is carried as it stands, whatever it
    holds; any other multiplier is held to WanGP's grammar first.
    """
    if loras is None:
        return None
    if not isinstance(loras, (list, tuple)):
        raise IntegrationError(errors.REQUEST_INVALID, "loras is a list")
    known = list(known or ())
    kept = []
    for index, item in enumerate(list(loras)):
        if not isinstance(item, dict):
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA is an object")
        name = str(item.get("name") or "").strip()
        if not name or len(name) > MAX_LORA_NAME or "\n" in name:
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA needs a name")
        if item.get("multiplier") is not None:
            held = known[index] if index < len(known) else {}
            given = item["multiplier"]
            if (isinstance(given, str) and held.get("name") == name
                    and isinstance(held.get("multiplier"), str) and given.strip() == held["multiplier"]):
                token = held["multiplier"]
            else:
                token = _clean_multiplier(given)
            kept.append({"name": name, "weight": _first_number(token), "multiplier": token})
            continue
        try:
            weight = float(item.get("weight", 1.0))
        except (TypeError, ValueError):
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's weight is a number")
        if not -10.0 <= weight <= 10.0:
            raise IntegrationError(errors.REQUEST_INVALID, "a LoRA's weight is between -10 and 10")
        kept.append({"name": name, "weight": weight, "multiplier": f"{weight:g}"})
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


def _multipliers_for(base: typing.Mapping[str, typing.Any], loras: typing.Sequence[typing.Mapping[str, typing.Any]]) -> str:
    """``loras_multipliers`` for these LoRAs, written as WanGP and Wan2GP_lora write it.

    A word a LoRA, one space between (WanGP splits on single spaces). The base's ``|``
    stays after the first k words when it stood there and the first k LoRAs are the
    base's own, in its order - WanGP's accelerator LoRAs, which it manages - and goes
    otherwise, since it would mark LoRAs that are no longer those. The base's comment
    lines (Wan2GP_lora's ``#lora_off`` and the like, which WanGP drops) follow, one a
    line, as they were.
    """
    tokens = [_token_of(item) for item in loras]
    _words, bar, comments = multiplier_tokens(base.get("loras_multipliers"))
    before = base.get("activated_loras")
    before = list(before) if isinstance(before, (list, tuple)) else []
    line = " ".join(tokens)
    if tokens and 0 <= bar <= len(tokens) and [item["name"] for item in loras[:bar]] == before[:bar]:
        line = " ".join(tokens[:bar]) + "|" + " ".join(tokens[bar:])
    return "\n".join(([line] if line else []) + comments)


def settings_for(base: typing.Mapping[str, typing.Any], size: typing.Optional[dict] = None,
                 loras: typing.Optional[typing.List[dict]] = None) -> dict:
    """The macro's settings with its size and LoRAs put in; the base untouched.

    LoRAs that are the base's own - the same names in the same order, each multiplier
    saying what the base's says (:func:`_same_token`) - leave ``activated_loras`` and
    ``loras_multipliers`` exactly as they were, comments, ``|`` and spelling included:
    a schedule a step or a phase, a branch, a LoRA switched off in Wan2GP_lora's
    panel. Any other LoRAs are written in their place (:func:`_multipliers_for`).
    """
    settings = dict(base or {})
    if size is not None:
        settings["resolution"] = f"{size['width']}x{size['height']}"
    if loras is not None:
        held = loras_of(settings)
        same = len(held) == len(loras) and all(
            item["name"] == were["name"] and _same_token(_token_of(item), were["multiplier"])
            for item, were in zip(loras, held))
        if not same:
            # Written from the base's own two settings, so read before either moves.
            multipliers = _multipliers_for(settings, loras)
            settings["activated_loras"] = [item["name"] for item in loras]
            settings["loras_multipliers"] = multipliers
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
        cleaned_loras = _clean_loras(loras, loras_of(frozen["settings"]))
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
                    "phase": PHASE_DONE, "stage": "", "error": None, "generated": len(made), "progress": None}
        return {"ok": True, "version": VERSION, "found": False, "state": "", "phase": "",
                "stage": "", "error": None, "generated": 0, "progress": None}
    error = job.get("error") or None
    progress = job.get("progress")
    return {
        "ok": True,
        "version": VERSION,
        "found": True,
        "state": job["state"],
        "phase": phase_of(job["state"]),
        "stage": str(job.get("stage") or "")[:200],
        "error": {"code": str(error.get("code") or ""), "message": str(error.get("message") or "")[:300]} if error else None,
        "generated": int(job.get("generated_count") or 0),
        # How far WanGP has got (bridge 1.22.0): the queue keeps the bridge's last
        # word on the job only while it generates (``outbox.record_execution``).
        "progress": dict(progress) if isinstance(progress, dict) else None,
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
