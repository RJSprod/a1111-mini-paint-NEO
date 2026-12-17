"""The vocabulary the three sides agree on: Forge, the browser, and the
plugin running inside WanGP.

Nothing here knows a WanGP component id, a model name or a DOM selector. It
knows *logical* receivers - "the start frame", "a reference image" - and the
shape of the messages that ask about them and fill them. That is the whole
point of the layer: when WanGP moves an input, only the WanGP-side adapter
changes, and this file does not.

Protocol 3 adds the queue operation: a request that overlays a prompt and up
to three kinds of image on the live WanGP page and asks that page to add
itself to WanGP's own queue. The rule that defines it is written once, in
``normalize_queue_request``: a field the caller leaves out is inherited from
the page, a field the caller supplies overrides the page for that one queued
request, and nothing else - no path, no model, no setting - may travel.

The WanGP plugin ships its own copy of this module, because it is installed
into someone else's Python environment and cannot import anything of ours.
``tests/test_wangp_protocol.py`` holds the two copies to each other.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import typing
import unicodedata

# ---------------------------------------------------------------- SHARED --
# Everything between this marker and END SHARED is duplicated verbatim in
# wan2gp_bridge/wan2gp-minipaint-bridge/protocol.py. Change one, change both;
# the test fails otherwise.

PROTOCOL = 5

#: postMessage types. Anything not in here is dropped without a reply.
HELLO = "WANGP_BRIDGE_HELLO"
READY = "WANGP_BRIDGE_READY"
GET_RECEIVERS = "WANGP_GET_RECEIVERS"
RECEIVERS = "WANGP_RECEIVERS"
RECEIVE_IMAGE = "WANGP_RECEIVE_IMAGE"
RECEIVE_RESULT = "WANGP_RECEIVE_RESULT"
FOCUS_RECEIVER = "WANGP_FOCUS_RECEIVER"
THEME_STATE = "WANGP_THEME_STATE"
RUNTIME_STATE = "WANGP_RUNTIME_STATE"
#: Protocol 3: add the live page to WanGP's queue, and ask whether it landed.
QUEUE_REQUEST = "WANGP_QUEUE_REQUEST"
QUEUE_RESULT = "WANGP_QUEUE_RESULT"
QUEUE_CONFIRM = "WANGP_QUEUE_CONFIRM"
QUEUE_STATUS = "WANGP_QUEUE_STATUS"
#: Protocol 5: where the tasks this page admitted are in WanGP's queue now.
QUEUE_TRACK = "WANGP_QUEUE_TRACK"
QUEUE_TRACKED = "WANGP_QUEUE_TRACKED"
#: Protocol 6: commit this page's live form so a job composed later - on the
#: server, with this page closed - runs at the settings that were on screen
#: when the button was pressed. See the FLUSH_* outcomes below.
FORM_FLUSH = "WANGP_FORM_FLUSH"
FORM_FLUSHED = "WANGP_FORM_FLUSHED"
#: The heartbeat. Answered by the script in the WanGP document on the spot -
#: no Gradio round trip, no request, nothing on the network - so an unanswered
#: one means there is no WanGP document there able to answer: it went away,
#: was replaced, never came up, or is not running at all. Additive like the
#: flush: the parent only sends it to a bridge whose READY said ``ping``, and
#: an older peer drops a type it does not know.
PING = "WANGP_PING"
PONG = "WANGP_PONG"
#: Somebody touched WanGP's form. Sent by the script in the WanGP document,
#: throttled, and only to a parent whose hello asked for it (``watch_form``);
#: the parent commits the form about a second after the last one. It says
#: that something changed and nothing about what: no value crosses.
FORM_CHANGED = "WANGP_FORM_CHANGED"
#: How much of WanGP's own page to show (bridge 1.11.0). ``compact`` is true
#: while the Forge Assistant's focus mode has given the WanGP tab the whole
#: window, and the page then hides what sits above its generator form: the
#: title, the main tab strip, the model row and the model's description.
#: ``studio`` (bridge 1.15.0) is true under the assistant's super focus, and
#: the compact page is then cut down to WanGP's prompt, its Generate and its
#: progress beside its gallery. Presentation, like THEME_STATE: never a reason
#: a picture cannot be handed over, and sent only to a bridge whose READY said
#: ``layout_compact`` (``studio`` only to one that said ``layout_studio``) - an
#: older one drops a type it does not know, or a key.
LAYOUT_STATE = "WANGP_LAYOUT_STATE"
#: What the page shows after a LAYOUT_STATE (bridge 1.15.0), once, under the
#: request's id: the layout it settled on, how many parts it took out, and
#: what it did not find when that is less than was asked. Nothing waits for
#: it; the parent writes it down.
LAYOUT_RESULT = "WANGP_LAYOUT_RESULT"
#: The page's prompt, read or written from outside it (bridge 1.14.0), for the
#: Forge Assistant's prompt box on the WanGP tab. A request with no ``prompt``
#: reads the box WanGP shows - the wizard's while its wizard is on - and one
#: with a ``prompt`` writes it there, as the page's own value and not as a
#: queue request's overlay: nothing puts it back. Answered with what the box
#: holds afterwards. Sent only to a bridge whose READY said ``prompt_edit``;
#: an older one drops a type it does not know.
PROMPT_REQUEST = "WANGP_PROMPT_REQUEST"
PROMPT_RESULT = "WANGP_PROMPT_RESULT"
#: A file's settings, loaded into the page the way WanGP's own "Load Settings
#: From Media File" loads them (bridge 1.17.0), for View Outputs' Send to
#: WanGP. The payload names a reference handoff - a note Forge wrote naming
#: one output (``HANDOFF_REFERENCE_SUFFIX``) - and never a path. Answered with
#: whether the settings were loaded, the model they are for and whether WanGP
#: is switching to it. Sent only to a bridge whose READY said
#: ``settings_load``; an older one drops a type it does not know.
SETTINGS_REQUEST = "WANGP_SETTINGS_REQUEST"
SETTINGS_RESULT = "WANGP_SETTINGS_RESULT"
#: Bridge 1.18.0: the same request with ``only`` set to this loads the file's
#: prompt and its LoRAs (with their multipliers) and nothing else, over the
#: rest of the form as the page shows it - the model is not switched and no
#: picture is loaded - for View Outputs' Send prompt & LoRAs. Sent only to a
#: bridge whose READY said ``prompt_loras``: an older one reads ``handoff_id``
#: alone and would load everything.
SETTINGS_ONLY_PROMPT_LORAS = "prompt_loras"
SETTINGS_ONLY = ("", SETTINGS_ONLY_PROMPT_LORAS)
#: The most LoRAs a prompt-and-LoRAs answer counts.
SETTINGS_LORAS_MAX = 999

#: What the parent page may send into the iframe.
TO_BRIDGE = frozenset({HELLO, GET_RECEIVERS, RECEIVE_IMAGE, FOCUS_RECEIVER, THEME_STATE, QUEUE_REQUEST, QUEUE_CONFIRM, QUEUE_TRACK, FORM_FLUSH,
                       PING, LAYOUT_STATE, PROMPT_REQUEST, SETTINGS_REQUEST})
#: What the iframe may send out to the parent page.
TO_PARENT = frozenset({READY, RECEIVERS, RECEIVE_RESULT, RUNTIME_STATE, QUEUE_RESULT, QUEUE_STATUS, QUEUE_TRACKED, FORM_FLUSHED,
                       PONG, FORM_CHANGED, PROMPT_RESULT, LAYOUT_RESULT, SETTINGS_RESULT})

#: Stable logical receiver ids. The bridge maps these onto whatever the
#: installed WanGP calls them; MiniPaint only ever sees these.
START_FRAME = "start_frame"
END_FRAME = "end_frame"
REFERENCE = "reference"
CONTROL_IMAGE = "control_image"
POSITIONED_REF = "positioned_ref"
STYLE_REF = "style_ref"

RECEIVER_IDS = (START_FRAME, END_FRAME, REFERENCE, CONTROL_IMAGE, POSITIONED_REF, STYLE_REF)

#: The roles a receiver can play. Roles group receivers for the menu; ids
#: identify them.
ROLES = ("start", "end", "reference", "control", "positioned", "style")

#: How an image joins what is already in a receiver. The bridge decides this
#: per receiver, per state - MiniPaint never infers it from the role.
REPLACE = "replace"
APPEND = "append"
OPERATIONS = (REPLACE, APPEND)

#: The menu label for each receiver, when the bridge does not supply one.
DEFAULT_MENU_LABELS = {
    START_FRAME: "Send Image to WanGP Start Frame",
    END_FRAME: "Send Image to WanGP End Frame",
    REFERENCE: "Send Image to WanGP Reference",
    CONTROL_IMAGE: "Send Image to WanGP Control Image",
    POSITIONED_REF: "Send Image to WanGP Positioned Reference",
    STYLE_REF: "Send Image to WanGP Style Reference",
}

#: A handoff id is 32 lowercase hex characters and nothing else. No dot, no
#: separator, no traversal - the id is not sanitised, it is required to be
#: exactly this and rejected otherwise.
HANDOFF_ID_RE = re.compile(r"\A[0-9a-f]{32}\Z")
HANDOFF_SUFFIX = ".png"
#: A reference handoff (bridge 1.17.0): a short note Forge writes in the same
#: root, under an id of the same grammar, naming one file WanGP wrote - for
#: the bridge to open where it is, because a video is hundreds of megabytes
#: and is not copied to be read. Its own suffix, so a picture's id never
#: opens one, and a ceiling on its size, so reading one is never a large read.
HANDOFF_REFERENCE_SUFFIX = ".ref.json"
MAX_REFERENCE_BYTES = 4096
#: The files WanGP's settings loader reads (``get_settings_from_file``): the
#: three video containers it writes its settings into, and pictures.
SETTINGS_FILE_SUFFIXES = (".mp4", ".mkv", ".mov", ".png", ".jpg", ".jpeg", ".webp")

#: What a send will switch on in WanGP for a receiver the model allows but
#: the page has not selected: a short token from the bridge, or nothing.
SWITCH_RE = re.compile(r"\A[a-z_]{1,40}\Z")

#: Ceilings for one handoff. Generous for a high-resolution edit, finite.
MAX_HANDOFF_BYTES = 64 * 1024 * 1024
MAX_HANDOFF_PIXELS = 64 * 1024 * 1024
MAX_HANDOFF_SIDE = 16384

#: A postMessage envelope this size or larger is dropped unread. A queue
#: request is a prompt of at most PROMPT_MAX_CHARS characters - under 72 KiB
#: of JSON however it is escaped - plus a handful of 32-character ids, so the
#: ceiling that was already here holds it three times over and is not raised.
#: Image bytes never cross postMessage.
MAX_ENVELOPE_BYTES = 256 * 1024

#: How long the parent waits, in milliseconds. The receiver query is one
#: Gradio round trip inside WanGP; on a machine that is loading a model or
#: pinning LoRAs at that moment, four seconds was not enough and read as
#: "unavailable".
RECEIVER_QUERY_TIMEOUT_MS = 10000
RECEIVE_TIMEOUT_MS = 30000

#: How the state fingerprint is shortened for transport.
REVISION_LENGTH = 32

# -- the queue: minipaint.wangp.queue/v1 -----------------------------------

#: The public contract the queue operation carries, by name, so a caller can
#: ask for it and a log can say which one answered.
QUEUE_CONTRACT = "minipaint.wangp.queue/v1"
PUBLIC_API_VERSION = 1

#: A queue request id is the same shape as a handoff id, for the same
#: reason: a fixed grammar cannot be talked into meaning something else. It
#: is also the client_id WanGP's own queue tasks carry, which is how an
#: admission is proved.
REQUEST_ID_RE = HANDOFF_ID_RE

#: The four things a queue request may override. Anything else on the live
#: page - model, resolution, length, steps, seed, guidance, LoRAs - is always
#: the page's own.
QUEUE_FIELD_PROMPT = "prompt"
QUEUE_FIELD_START = "start"
QUEUE_FIELD_END = "end"
QUEUE_FIELD_REFERENCES = "references"
QUEUE_FIELDS = (QUEUE_FIELD_PROMPT, QUEUE_FIELD_START, QUEUE_FIELD_END, QUEUE_FIELD_REFERENCES)

#: Which logical receiver each image field of a request addresses.
QUEUE_FIELD_RECEIVERS = {
    QUEUE_FIELD_START: START_FRAME,
    QUEUE_FIELD_END: END_FRAME,
    QUEUE_FIELD_REFERENCES: REFERENCE,
}

#: Prompt ceiling, in characters. Longer is refused, never truncated: a
#: prompt cut short is a different prompt, and nobody asked for that one.
#: Protocol 5 raised it from 4000: a MiniMax H3 prompt written by an
#: enhancer is several sections long, and a Ref2VA one runs to two thousand
#: tokens. The postMessage ceiling below still holds it many times over.
PROMPT_MAX_CHARS = 12000

#: How many reference images one request may supply. A bound rather than a
#: model fact; the live page decides what the model takes.
MAX_QUEUE_REFERENCES = 16

#: What the bridge answers the moment the request event ran. "requested" and
#: "duplicate" mean the admission attempt was made (or had already been made
#: for this id); neither means WanGP's queue holds it yet - only a confirmed
#: status says that.
ADMISSION_REQUESTED = "requested"
ADMISSION_DUPLICATE = "duplicate"
ADMISSION_REFUSED = "refused"
ADMISSIONS = (ADMISSION_REQUESTED, ADMISSION_DUPLICATE, ADMISSION_REFUSED)

#: What a confirmation answers. "expired" is a pending admission that ran out
#: of time without proof either way; it is never reported as a refusal.
QUEUE_PENDING = "pending"
QUEUE_QUEUED = "queued"
#: Protocol 4: the request's task is the one WanGP is generating now. A
#: positive observation, like "queued", and as sticky.
QUEUE_STARTED = "started"
QUEUE_REFUSED = "refused"
QUEUE_EXPIRED = "expired"
QUEUE_STATUSES = (QUEUE_PENDING, QUEUE_QUEUED, QUEUE_STARTED, QUEUE_REFUSED, QUEUE_EXPIRED)
QUEUE_POSITIVE = (QUEUE_QUEUED, QUEUE_STARTED)

#: Protocol 4: whether a request may start a generation. "auto" (the default
#: when a caller says nothing) means "generating as soon as WanGP can" -
#: starting a run when WanGP is idle, joining the running one otherwise;
#: "never" stages the task only. The decision is the bridge's, made inside
#: WanGP's process from WanGP's own process-wide flag, never the caller's
#: and never a page's guess.
START_AUTO = "auto"
START_NEVER = "never"
START_MODES = (START_AUTO, START_NEVER)
#: What the answer says the bridge did about starting: the mode it honoured,
#: or "unknown" when WanGP's flag could not be read and the request was
#: staged rather than started - the fail-safe direction.
START_UNKNOWN = "unknown"
START_ANSWERS = (START_AUTO, START_NEVER, START_UNKNOWN)
#: Which of WanGP's own triggers the bridge wrote to commit the task.
ROUTE_GENERATE = "generate"
ROUTE_QUEUE = "queue"
ROUTES = (ROUTE_GENERATE, ROUTE_QUEUE)

#: Protocol 5: what a track answer says about one request's task. "waiting"
#: and "generating" are read from WanGP's own queue for this page; "finished"
#: means a task this page once saw queued is no longer there - finished, or
#: removed in WanGP, which the bridge cannot tell apart; "unknown" means
#: this page never admitted it (a reloaded page is a new session and cannot
#: vouch for the old one's tasks). "finished" is never said of a request the
#: page has no admission record for.
TRACK_WAITING = "waiting"
TRACK_GENERATING = "generating"
TRACK_FINISHED = "finished"
TRACK_UNKNOWN = "unknown"
TRACK_STATES = (TRACK_WAITING, TRACK_GENERATING, TRACK_FINISHED, TRACK_UNKNOWN)
#: How many requests one track message may ask about.
MAX_TRACKED_REQUESTS = 32
#: A WanGP model type, when a request insists on the one it was composed
#: for: an enhanced prompt is written for one H3 model, and the bridge
#: refuses with MODEL_CHANGED rather than send it to another.
MODEL_TYPE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_.:+-]{0,119}\Z")

#: Timeouts for the two queue round trips, and the bounded confirmation
#: schedule: one confirmation at once, then a short sequence, then nothing.
#: The parent never installs a permanent timer and never confirms past the
#: end of the sequence.
QUEUE_REQUEST_TIMEOUT_MS = 30000
QUEUE_CONFIRM_TIMEOUT_MS = 10000
QUEUE_TRACK_TIMEOUT_MS = 10000
QUEUE_CONFIRM_DELAYS_MS = (0, 100, 300, 700, 1500, 3000)

#: How long the bridge keeps an unconfirmed admission as the owner of the
#: live form before it is expired and the overrides put back. Long enough
#: for a busy WanGP to run its own queue chain; short enough that a request
#: nobody could confirm does not lock the page for a coffee break.
PENDING_ADMISSION_SECONDS = 20.0
#: How long a terminal record is kept, so a retried request id is recognised.
ADMISSION_RECORD_SECONDS = 600.0
MAX_ADMISSION_RECORDS = 512

#: The failure codes the queue contract can name from either side. Spelled
#: here as well as in errors.py / compatibility.py so the normalisers, which
#: both copies share, can refuse with them.
QUEUE_CODE_REQUEST_INVALID = "REQUEST_INVALID"
QUEUE_CODE_PROMPT_TOO_LONG = "PROMPT_TOO_LONG"
QUEUE_CODE_REQUEST_ID_CONFLICT = "REQUEST_ID_CONFLICT"
QUEUE_CODE_BUSY = "QUEUE_BUSY"
QUEUE_CODE_REFUSED = "QUEUE_REQUEST_REFUSED"
QUEUE_CODE_UNCONFIRMED = "ADMISSION_UNCONFIRMED"
QUEUE_CODE_VALIDATION_REFUSED = "WANGP_VALIDATION_REFUSED"
QUEUE_CODE_MODEL_CHANGED = "MODEL_CHANGED"

#: The shape of a failure code, so a bridge cannot hand the menu a sentence.
CODE_RE = re.compile(r"\A[A-Z][A-Z0-9_]{2,59}\Z")

#: THEME_STATE, parent to bridge: presentation, and nothing else (section
#: 27.1 - a theme that never arrives is never a reason a picture cannot be
#: handed over). ``mode`` is which of the bridge's built-in palettes is in
#: force and what the page's colour scheme says; ``skin`` is where the
#: colours come from; ``palette`` is the Forge page's own colours, one solid
#: colour per slot, sent only for SKIN_HOST. A bridge older than 1.9.0 reads
#: ``mode`` alone, and "light" leaves WanGP untouched there, which is the
#: nearest such a bridge has to SKIN_OFF - so a parent sends "light" for it.
THEME_DARK = "dark"
THEME_LIGHT = "light"
THEME_MODES = (THEME_DARK, THEME_LIGHT)
SKIN_HOST = "host"        #: the Forge page's own colours, sampled there
SKIN_BRIDGE = "bridge"    #: the bridge's built-in palette for the mode
SKIN_OFF = "off"          #: WanGP's own theme, untouched
THEME_SKINS = (SKIN_HOST, SKIN_BRIDGE, SKIN_OFF)
#: The slots of the bridge's palette (``--mp-<slot>`` in its stylesheet).
PALETTE_SLOTS = ("ink", "ink-dim", "page", "panel", "raised", "line", "line-soft", "accent", "accent-ink")
#: One solid colour as a browser computes one: a hex triplet or one colour
#: function holding nothing but numbers, percentages, slashes, commas,
#: spaces and keywords. Never a url(), a gradient or a var(): the value is
#: written into a custom property the stylesheet paints backgrounds from.
COLOUR_RE = re.compile(r"\A(#[0-9a-fA-F]{3,8}|(rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\([-0-9a-zA-Z.%,/ ]{1,80}\))\Z")
#: The page's typeface, carried with the palette (bridge 1.10.0). ``font``
#: and ``font_mono`` are font-family lists as the page's stylesheet states
#: them: family names, quotes, commas, spaces. ``font_faces`` are the
#: @font-face rules that name a family in those lists, absolute-URL'd, so a
#: face the page loaded loads in the WanGP page too: from the page's own
#: stylesheets, and from the ones another origin serves (a CDN's webfont
#: CSS), read once more over CORS. A face is one @font-face block of plain
#: declarations - no nested braces, no backslashes, no angle brackets, and a
#: url() that is http(s) or root-relative, never data: or javascript:.
#:
#: The sizes are the Lobe theme's, measured, with room (bridge 1.10.1). Its
#: list joins an English, a Chinese and an emoji stack and is 380
#: characters; its mono list is 313. 1.10.0 allowed 300, so the tab sent no
#: font at all on the one page this was built for. Its webfont stylesheets
#: come from registry.npmmirror.com or unpkg.com, whose paths carry the
#: package's version after an "@", which a face's url() has to be allowed.
FONT_LIST_RE = re.compile(r"""\A[-A-Za-z0-9'"][-A-Za-z0-9 _'",.]{0,999}\Z""")
FONT_FACE_RE = re.compile(r"""\A@font-face\s*\{[-A-Za-z0-9 _'",.:;/()%+#?=&@~\n\t]{1,4000}\}\Z""")
FONT_URL_RE = re.compile(r"""url\(\s*['"]?([^'")]*)""")
MAX_FONT_FACES = 48
#: Every face together, so a page with a font split into many subsets
#: cannot push THEME_STATE past MAX_ENVELOPE_BYTES - a message that size is
#: dropped whole, colours included.
MAX_FONT_BYTES = 48 * 1024


def valid_handoff_id(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(HANDOFF_ID_RE.match(value))


def valid_request_id(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(REQUEST_ID_RE.match(value))


def valid_colour(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(COLOUR_RE.match(value))


def valid_font_list(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(FONT_LIST_RE.match(value))


def valid_font_face(value: typing.Any) -> bool:
    """One @font-face block a page may hand the WanGP document.

    The shape first, then every url() in it: a face is loaded from where the
    page loaded it, over http(s) or from this origin's root, and nothing
    else - a data: URL is a font nobody can size, and anything stranger is
    not a font at all.
    """
    if not isinstance(value, str) or not FONT_FACE_RE.match(value):
        return False
    for target in FONT_URL_RE.findall(value):
        lowered = target.strip().lower()
        if not (lowered.startswith("https://") or lowered.startswith("http://") or lowered.startswith("/")):
            return False
        if lowered.startswith("//"):
            return False
    return True


def normalize_theme(payload: typing.Any) -> dict:
    """A THEME_STATE payload as the bridge's script applies it, on either side.

    Everything unknown falls to what a bridge did before there was a skin:
    an unknown or missing mode is dark, an unknown or missing skin is the
    bridge's own palette (so a parent older than this vocabulary gets what it
    always got), and a palette is kept only for the host skin and only slot
    by slot, dropping every value that is not one solid colour. The typeface
    rides with any skin but off - it is not a colour, and a page that says
    what its text is set in says it for the built-in palette as well - and
    is dropped word by word: a list that is not a list of families, a face
    that is not one plain @font-face block, every face past the 48th, and
    any face that would take them all past MAX_FONT_BYTES.
    """
    source = payload if isinstance(payload, dict) else {}
    mode = source.get("mode")
    mode = mode if mode in THEME_MODES else THEME_DARK
    skin = source.get("skin")
    skin = skin if skin in THEME_SKINS else SKIN_BRIDGE
    palette: typing.Dict[str, str] = {}
    raw = source.get("palette")
    if skin == SKIN_HOST and isinstance(raw, dict):
        for slot in PALETTE_SLOTS:
            value = raw.get(slot)
            if valid_colour(value):
                palette[slot] = value
    font = source.get("font") if skin != SKIN_OFF and valid_font_list(source.get("font")) else ""
    font_mono = source.get("font_mono") if font and valid_font_list(source.get("font_mono")) else ""
    faces: typing.List[str] = []
    raw_faces = source.get("font_faces")
    if font and isinstance(raw_faces, list):
        spent = 0
        for face in raw_faces:
            if len(faces) >= MAX_FONT_FACES:
                break
            if not valid_font_face(face) or spent + len(face) > MAX_FONT_BYTES:
                continue
            spent += len(face)
            faces.append(face)
    return {"mode": mode, "skin": skin, "palette": palette,
            "font": font, "font_mono": font_mono, "font_faces": faces}


def normalize_layout(payload: typing.Any) -> dict:
    """A LAYOUT_STATE payload as the bridge's script applies it, on either side.

    Compact only when the parent said so with a real ``true``: anything else -
    no payload, a string, a number - is WanGP's page whole, which is what it
    was before there was a layout to ask for. A studio likewise, and a studio
    is compact as well: it is the compact page with less in it.
    """
    source = payload if isinstance(payload, dict) else {}
    studio = source.get("studio") is True
    return {"compact": studio or source.get("compact") is True, "studio": studio}


#: What a LAYOUT_RESULT may say the page shows, and what it may say it did not
#: find: no generator form (the page stays whole), no prompt box (it stays
#: compact), no Generate bar or no progress (a studio without it), or a
#: failure that put the page back whole.
LAYOUTS = ("whole", "compact", "studio")
LAYOUT_MISSING = ("", "form", "prompt", "actions", "progress", "error")
#: More parts than any page has; a count past it is not a count.
MAX_LAYOUT_PARTS = 4096


def normalize_layout_result(payload: typing.Any) -> dict:
    """A LAYOUT_RESULT payload as the parent reads it.

    An unknown layout is ``whole`` - the page the parent cannot vouch for - an
    unknown ``missing`` is nothing said, and the count is a whole number of
    parts or 0.
    """
    source = payload if isinstance(payload, dict) else {}
    shown = source.get("layout") if source.get("layout") in LAYOUTS else "whole"
    missing = source.get("missing") if source.get("missing") in LAYOUT_MISSING else ""
    hidden = source.get("hidden")
    if isinstance(hidden, bool) or not isinstance(hidden, int) or not 0 <= hidden <= MAX_LAYOUT_PARTS:
        hidden = 0
    return {"layout": shown, "hidden": hidden if shown != "whole" else 0, "missing": missing}


def normalize_prompt_edit(payload: typing.Any) -> typing.Tuple[dict, str]:
    """A PROMPT_REQUEST payload as the bridge takes it: ``(edit, code)``.

    No ``prompt`` (or a null one) is a read, ``{"write": False}``. A string is
    a write of that text, ``{"write": True, "prompt": text}``, with line
    endings made ``\n`` and the control characters ``clean_prompt`` removes
    removed - and nothing else touched. Unlike a queue request's prompt it is
    not stripped and may be empty: this is somebody typing in a box, a
    trailing newline is the line they are about to write and an empty box is
    a prompt they cleared. Anything else is ``REQUEST_INVALID``, a text over
    PROMPT_MAX_CHARS is ``PROMPT_TOO_LONG``; neither is cut to fit.
    """
    source = payload if isinstance(payload, dict) else {}
    value = source.get("prompt")
    if value is None:
        return {"write": False}, ""
    if not isinstance(value, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(
        character for character in text
        if character in "\n\t" or unicodedata.category(character) != "Cc"
    )
    if len(text) > PROMPT_MAX_CHARS:
        return {}, QUEUE_CODE_PROMPT_TOO_LONG
    return {"write": True, "prompt": text}, ""


def normalize_settings_request(payload: typing.Any) -> typing.Tuple[dict, str]:
    """A SETTINGS_REQUEST payload as the bridge takes it: ``(request, code)``.

    ``handoff_id``, a reference handoff's id - 32 lowercase hex - or
    ``REQUEST_INVALID``; and ``only`` (bridge 1.18.0), absent or empty for the
    whole of the file's settings or ``SETTINGS_ONLY_PROMPT_LORAS`` for its
    prompt and LoRAs, anything else ``REQUEST_INVALID``. Nothing else is
    read: a path, a name or a model in the payload is not a way to choose
    what is loaded. ``only`` is in the answer only when it was asked for.
    """
    source = payload if isinstance(payload, dict) else {}
    handoff_id = source.get("handoff_id")
    if not valid_handoff_id(handoff_id):
        return {}, QUEUE_CODE_REQUEST_INVALID
    only = source.get("only")
    if only is None:
        only = ""
    if not isinstance(only, str) or only not in SETTINGS_ONLY:
        return {}, QUEUE_CODE_REQUEST_INVALID
    return ({"handoff_id": handoff_id, "only": only} if only else {"handoff_id": handoff_id}), ""


def normalize_settings_result(payload: typing.Any) -> dict:
    """A SETTINGS_RESULT payload as the parent reads it.

    ``loaded`` only when the bridge said so in as many words; ``model_type``
    only in the model grammar; ``switched`` - WanGP is changing model to show
    them - only beside ``loaded``; a refusal's ``code`` only in the code
    grammar, and ``message`` cut to a line.
    """
    source = payload if isinstance(payload, dict) else {}
    loaded = source.get("loaded") is True
    model = source.get("model_type")
    code = source.get("code")
    only = source.get("only")
    only = only if isinstance(only, str) and only in SETTINGS_ONLY else ""

    def count(value: typing.Any) -> int:
        # A whole number of LoRAs, 0 for anything else (a bool is not one).
        if isinstance(value, bool) or not isinstance(value, int):
            return 0
        return max(0, min(SETTINGS_LORAS_MAX, value))

    loras = count(source.get("loras")) if loaded and only else 0
    return {
        "ok": source.get("ok") is True,
        "loaded": loaded,
        "model_type": model if isinstance(model, str) and MODEL_TYPE_RE.match(model) else "",
        "switched": loaded and not only and source.get("switched") is True,
        "code": code if isinstance(code, str) and CODE_RE.match(code) else "",
        "message": str(source.get("message") or "")[:200],
        # Bridge 1.18.0, a prompt-and-LoRAs load only: what was asked for,
        # how many LoRAs went in, and how many of them this model's LoRA
        # folder does not have (never more than went in).
        "only": only,
        "loras": loras,
        "missing_loras": min(loras, count(source.get("missing_loras"))) if loras else 0,
    }


def canonical_json(value: typing.Any) -> str:
    """One byte-for-byte answer for one state, on either side of the bridge."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=True)


def state_revision(state: typing.Any) -> str:
    """A fingerprint of the receiver-affecting live state.

    A counter would miss a control nobody registered a callback for; a
    digest of the state itself cannot. The bridge sends this with every
    receiver list and recomputes it before it applies an image: if a single
    normalised value moved, the send is refused rather than redirected.
    """
    digest = hashlib.sha256(canonical_json(state).encode("utf-8")).hexdigest()
    return digest[:REVISION_LENGTH]


def envelope(kind: str, channel_id: str, request_id: str, payload: typing.Any = None) -> dict:
    return {
        "protocol": PROTOCOL,
        "type": kind,
        "channel_id": str(channel_id or ""),
        "request_id": str(request_id or ""),
        "payload": payload if payload is not None else {},
    }


def valid_envelope(message: typing.Any, allowed: typing.Iterable[str]) -> bool:
    """A message is worth reading only if all of this holds.

    Origin and source window are checked by the caller - they are browser
    facts, not message facts - and this is everything else: our protocol,
    a type from the whitelist for this direction, string ids, and a payload
    that is an object.
    """
    if not isinstance(message, dict):
        return False
    if message.get("protocol") != PROTOCOL:
        return False
    if message.get("type") not in set(allowed):
        return False
    if not isinstance(message.get("channel_id"), str) or not message["channel_id"]:
        return False
    if not isinstance(message.get("request_id"), str) or not message["request_id"]:
        return False
    return isinstance(message.get("payload", {}), dict)


def normalize_receiver(raw: typing.Any) -> typing.Optional[dict]:
    """One receiver descriptor as MiniPaint will use it, or None.

    A descriptor the bridge cannot fully describe is dropped rather than
    guessed at: an unknown id, an unknown operation or a missing label all
    mean "do not offer this", because offering it would mean sending into a
    slot nobody proved exists.
    """
    if not isinstance(raw, dict):
        return None
    receiver_id = raw.get("id")
    if receiver_id not in RECEIVER_IDS:
        return None
    operation = raw.get("operation")
    if operation not in OPERATIONS:
        return None
    role = raw.get("role")
    if role not in ROLES:
        return None

    count = raw.get("count")
    max_count = raw.get("max_count")
    count = int(count) if isinstance(count, (int, float)) and not isinstance(count, bool) else 0
    if isinstance(max_count, (int, float)) and not isinstance(max_count, bool):
        max_count = int(max_count)
    else:
        max_count = None

    # Fullness is an append-only idea. A receiver that replaces what it holds
    # can always take another picture - that is what replacing means - so a
    # start frame with an image in it must not come back disabled, which is
    # what a naive "count >= max_count" does to a single-image slot.
    full = operation == APPEND and max_count is not None and count >= max_count
    enabled = bool(raw.get("enabled", True)) and bool(raw.get("visible", True)) and not full
    # Switched on right now, as opposed to offered because the model allows
    # it. A bridge that predates the distinction only ever offered what was
    # switched on, so its silence means "selected".
    selected = raw.get("selected")
    selected = bool(selected) if isinstance(selected, bool) else enabled
    switch = raw.get("switch")
    switch = switch if isinstance(switch, str) and SWITCH_RE.match(switch) else ""

    label = str(raw.get("label") or receiver_id.replace("_", " ").title())
    menu_label = str(raw.get("menu_label") or DEFAULT_MENU_LABELS.get(receiver_id) or f"Send Image to WanGP {label}")
    focus_hint = raw.get("focus_hint")

    return {
        "id": receiver_id,
        "role": role,
        "label": label,
        "menu_label": menu_label,
        "operation": operation,
        "enabled": enabled,
        "count": count,
        "max_count": max_count,
        "full": full,
        "focus_hint": str(focus_hint) if isinstance(focus_hint, str) else "",
        "reason_code": str(raw.get("reason_code") or ""),
        "selected": selected,
        "switch": switch if enabled and not selected else "",
    }


def normalize_receivers(raw: typing.Any) -> list:
    """The receiver list, in the order the ids are declared above.

    A stable order matters more than the bridge's order: the menu must not
    reshuffle itself between two openings that describe the same state.
    """
    if not isinstance(raw, list):
        return []
    seen: dict[str, dict] = {}
    for item in raw:
        descriptor = normalize_receiver(item)
        if descriptor and descriptor["id"] not in seen:
            seen[descriptor["id"]] = descriptor
    return [seen[key] for key in RECEIVER_IDS if key in seen]


# -- the queue: normalisation -------------------------------------------------


def clean_prompt(value: typing.Any) -> typing.Optional[str]:
    """The prompt as it may cross, or None for "inherit the page's".

    Absent, None, not a string, empty or whitespace-only all mean inherit:
    for v1 there is no way to say "clear the prompt", and an empty box in a
    UI means "use WanGP's". Control characters are removed - the ones in
    the Unicode ``Cc`` class - except ordinary newlines and tabs, since a
    prompt is lines and WanGP's own semantics apply to those. Nothing else is
    touched: joiners, marks and emoji are the user's text.
    """
    if not isinstance(value, str):
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(
        character for character in text
        if character in "\n\t" or unicodedata.category(character) != "Cc"
    )
    kept = kept.strip()
    return kept or None


def normalize_queue_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """``(request, code)``: the request with exactly the whitelisted fields,
    or a code saying why it cannot be one.

    The semantics of section 0 are written here and nowhere else: a field
    that is absent, null or UI-empty is *inherited* from the live page, and a
    field that is supplied overrides the page for this one queued request.
    An empty reference list is absence. Nothing unlisted survives - not a
    path, not a filename, not a model, not a setting - and an id that is not
    exactly the handoff shape is refused rather than repaired.
    """
    if not isinstance(raw, dict):
        return {}, QUEUE_CODE_REQUEST_INVALID

    request_id = raw.get("request_id")
    if not valid_request_id(request_id):
        return {}, QUEUE_CODE_REQUEST_INVALID

    session = raw.get("bridge_session")
    request: dict = {
        "request_id": request_id,
        "bridge_session": session if isinstance(session, str) and re.match(r"\A[A-Za-z0-9._:-]{1,128}\Z", session) else "",
    }

    prompt = raw.get("prompt")
    if prompt is not None and not isinstance(prompt, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    cleaned = clean_prompt(prompt)
    if cleaned is not None:
        if len(cleaned) > PROMPT_MAX_CHARS:
            return {}, QUEUE_CODE_PROMPT_TOO_LONG
        request["prompt"] = cleaned

    for key in ("start_handoff_id", "end_handoff_id"):
        value = raw.get(key)
        if value is None or value == "":
            continue
        if not valid_handoff_id(value):
            return {}, QUEUE_CODE_REQUEST_INVALID
        request[key] = value

    references = raw.get("reference_handoff_ids")
    if references is not None:
        if not isinstance(references, (list, tuple)):
            return {}, QUEUE_CODE_REQUEST_INVALID
        if len(references) > MAX_QUEUE_REFERENCES:
            return {}, QUEUE_CODE_REQUEST_INVALID
        kept = []
        for value in references:
            if value is None or value == "":
                continue
            if not valid_handoff_id(value):
                return {}, QUEUE_CODE_REQUEST_INVALID
            kept.append(value)
        if kept:
            request["reference_handoff_ids"] = kept

    start = raw.get("start")
    if start is None or start == "":
        start = START_AUTO
    if start not in START_MODES:
        return {}, QUEUE_CODE_REQUEST_INVALID
    request["start"] = start

    # Protocol 5: the model the request was composed for, when it insists.
    wanted = raw.get("model_type")
    if wanted is not None and wanted != "":
        if not isinstance(wanted, str) or not MODEL_TYPE_RE.match(wanted):
            return {}, QUEUE_CODE_REQUEST_INVALID
        request["model_type"] = wanted

    return request, ""


def queue_overrides(request: typing.Mapping[str, typing.Any]) -> typing.List[str]:
    """Which of the four fields a normalised request supplies, in order."""
    supplied = []
    if request.get("prompt") is not None:
        supplied.append(QUEUE_FIELD_PROMPT)
    if request.get("start_handoff_id"):
        supplied.append(QUEUE_FIELD_START)
    if request.get("end_handoff_id"):
        supplied.append(QUEUE_FIELD_END)
    if request.get("reference_handoff_ids"):
        supplied.append(QUEUE_FIELD_REFERENCES)
    return supplied


def queue_payload_hash(request: typing.Mapping[str, typing.Any]) -> str:
    """One digest of what a request overrides, for idempotency.

    The same request id with the same digest is a retry and is answered from
    the record; the same id with a different digest is a conflict. The prompt
    text goes into the hash and never into the record, so a dedupe table
    holds no words.
    """
    canonical = {
        "prompt": request.get("prompt"),
        "start": request.get("start_handoff_id") or "",
        "end": request.get("end_handoff_id") or "",
        "references": list(request.get("reference_handoff_ids") or []),
        "start_mode": request.get("start") or START_AUTO,
        "model_type": request.get("model_type") or "",
    }
    return hashlib.sha256(canonical_json(canonical).encode("utf-8")).hexdigest()


def queue_summary(
    applied: typing.Any = None,
    inherited: typing.Any = None,
    ignored: typing.Any = None,
) -> dict:
    """The applied / inherited / ignored triple, in one shape on both sides.

    ``applied`` says per field whether the request's value went in (a count
    for references); ``inherited`` lists the fields the page kept its own
    value for; ``ignored`` lists a field the request supplied that the live
    model could not use, with the code that says why. A field is in exactly
    one of the three.
    """
    applied = applied if isinstance(applied, dict) else {}
    out_applied = {
        QUEUE_FIELD_PROMPT: bool(applied.get(QUEUE_FIELD_PROMPT)),
        QUEUE_FIELD_START: bool(applied.get(QUEUE_FIELD_START)),
        QUEUE_FIELD_END: bool(applied.get(QUEUE_FIELD_END)),
        QUEUE_FIELD_REFERENCES: 0,
    }
    count = applied.get(QUEUE_FIELD_REFERENCES)
    if isinstance(count, bool):
        count = 1 if count else 0
    if isinstance(count, (int, float)) and count > 0:
        out_applied[QUEUE_FIELD_REFERENCES] = int(count)

    out_ignored = []
    seen = set()
    for item in ignored if isinstance(ignored, (list, tuple)) else []:
        if not isinstance(item, dict):
            continue
        field = item.get("field")
        code = item.get("code")
        if field not in QUEUE_FIELDS or field in seen:
            continue
        seen.add(field)
        out_ignored.append({"field": field, "code": code if isinstance(code, str) and CODE_RE.match(code) else "RECEIVER_DISABLED"})

    named = set(inherited) if isinstance(inherited, (list, tuple, set)) else set()
    out_inherited = [
        field for field in QUEUE_FIELDS
        if field in named and not out_applied[field] and field not in seen
    ]
    return {"applied": out_applied, "inherited": out_inherited, "ignored": out_ignored}


def _code_or(value: typing.Any, fallback: str = "") -> str:
    return value if isinstance(value, str) and CODE_RE.match(value) else fallback


def _whole(value: typing.Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value) if value > 0 else 0


def _tristate(value: typing.Any) -> typing.Optional[bool]:
    """True, False, or "not known" - never a guess from a stray value."""
    return value if isinstance(value, bool) else None


def _depth(value: typing.Any) -> typing.Optional[int]:
    """How many tasks sit ahead, when the bridge could count; else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if value >= 0 else None


def model_block(raw: typing.Any) -> dict:
    """The model a bridge answer names: four short strings, never more.
    ``architecture`` (protocol 5) is the base model a finetune stands on."""
    raw = raw if isinstance(raw, dict) else {}
    return {key: str(raw.get(key) or "")[:120] for key in ("type", "label", "family", "architecture")}


def normalize_queue_result(raw: typing.Any) -> dict:
    """The immediate answer to a queue request, as the parent will use it.

    A result that does not say a valid admission is a refusal: the parent
    must never show "added to queue" from this message, and it must not show
    it from a message it cannot read either.
    """
    raw = raw if isinstance(raw, dict) else {}
    admission = raw.get("admission")
    ok = raw.get("ok") is True and admission in (ADMISSION_REQUESTED, ADMISSION_DUPLICATE)
    summary = queue_summary(raw.get("applied"), raw.get("inherited"), raw.get("ignored"))
    model = raw.get("model")
    return {
        "ok": ok,
        "request_id": raw.get("request_id") if valid_request_id(raw.get("request_id")) else "",
        "bridge_session": raw.get("bridge_session") if isinstance(raw.get("bridge_session"), str) else "",
        "admission": admission if admission in ADMISSIONS else ADMISSION_REFUSED,
        "applied": summary["applied"],
        "inherited": summary["inherited"],
        "ignored": summary["ignored"],
        "code": "" if ok else _code_or(raw.get("code"), QUEUE_CODE_REFUSED),
        "model": model_block(model),
        # Protocol 4: which trigger was written, what the request asked about
        # starting, and whether WanGP was generating when the bridge decided.
        "route": raw.get("route") if raw.get("route") in ROUTES else "",
        "start": raw.get("start") if raw.get("start") in START_ANSWERS else "",
        "generation_running": _tristate(raw.get("generation_running")),
    }


def normalize_queue_status(raw: typing.Any) -> dict:
    """One confirmation answer. An unreadable status is "pending", never
    "queued": only a positive, well-formed observation counts."""
    raw = raw if isinstance(raw, dict) else {}
    status = raw.get("status")
    ok = raw.get("ok") is True and status in QUEUE_STATUSES
    return {
        "ok": ok,
        "request_id": raw.get("request_id") if valid_request_id(raw.get("request_id")) else "",
        "status": status if ok else QUEUE_PENDING,
        "tasks_added": _whole(raw.get("tasks_added")) if ok else 0,
        "code": _code_or(raw.get("code"), "" if ok else QUEUE_CODE_UNCONFIRMED),
        # Protocol 4: best-effort, and absent rather than estimated.
        "queue_depth": _depth(raw.get("queue_depth")) if ok else None,
        "route": raw.get("route") if raw.get("route") in ROUTES else "",
    }


def normalize_queue_track(raw: typing.Any) -> dict:
    """One track answer (protocol 5): per request, where its task is now.

    An entry the bridge could not describe is "unknown", never "finished",
    and an answer that is not one is empty with a code: a page must not
    show "finished" from a message it cannot read.
    """
    raw = raw if isinstance(raw, dict) else {}
    ok = raw.get("ok") is True and isinstance(raw.get("tracked"), dict)
    tracked: dict = {}
    if ok:
        for key, value in raw["tracked"].items():
            if not valid_request_id(key) or not isinstance(value, dict):
                continue
            state = value.get("state") if value.get("state") in TRACK_STATES else TRACK_UNKNOWN
            tracked[key] = {"state": state, "position": _depth(value.get("position")), "queue_depth": _depth(value.get("queue_depth"))}
    return {
        "ok": ok,
        "tracked": tracked,
        "code": "" if ok else _code_or(raw.get("code"), QUEUE_CODE_REQUEST_INVALID),
        "generation_running": _tristate(raw.get("generation_running")),
    }




# -- protocol 6: the control plane -----------------------------------------
#
# Everything above this line is a browser talking to an iframe. This part is
# not: it is Forge talking to the WanGP child directly, over loopback, with
# no page in between and frequently with no page in existence. That is the
# whole point of it - a job the user walked away from has nobody to relay for
# it - and it is why the vocabulary is separate rather than folded into the
# postMessage types above. Nothing here ever crosses to a browser.
#
# The transport is an ordinary JSON POST to the child's own Gradio app, under
# a prefix of ours, carrying the per-launch secret Forge minted for the child
# and exported into its environment. Loopback alone is not the boundary: the
# moment a route on that socket can start a generation with no session, port
# plus loopback stops being sufficient, so the secret is compared on every
# request and a mismatch is refused before the body is read.

#: Where the child answers. Under the child's own root, so the Forge-side
#: proxy's ``/wan2gp/`` prefix is not involved and a browser that reached the
#: proxy cannot reach this by removing a path segment: the proxy only ever
#: forwards ``/wan2gp/``-prefixed paths, and this is not one.
CONTROL_PREFIX = "/minipaint-bridge"
#: Bumped when the shape of a control request or answer changes in a way an
#: older Forge could misread. Reported by ``hello`` and checked there.
#:
#: Versioned separately from ``PROTOCOL`` on purpose, and that is why the
#: number above did not move when this whole section was added. ``PROTOCOL``
#: is the postMessage envelope a browser and an iframe filter on: bumping it
#: makes every already-loaded page stop answering, which is a real cost, and
#: nothing about what those two say to each other changed here. This plane
#: has different participants, a different transport and a different
#: lifetime, so it carries its own number.
CONTROL_VERSION = 1
#: The header the per-launch secret travels in. Never logged, never in an
#: answer, never in a diagnostics report.
CONTROL_SECRET_HEADER = "x-minipaint-bridge-secret"

#: What the control plane can be asked. Anything else is a 404 rather than a
#: refusal, so a probe cannot enumerate operations that exist but are off.
CONTROL_HELLO = "hello"
CONTROL_COMPOSE = "compose"
CONTROL_SUBMIT = "submit"
CONTROL_STATUS = "status"
CONTROL_CANCEL = "cancel"
CONTROL_FORGET = "forget"
#: Bridge 1.12.0, the card lease: hold WanGP between tasks at Forge's request,
#: let it go again, and move its weights off the card while it is held. See
#: the card lease section at the end of this block. Additive, so
#: CONTROL_VERSION does not move: an older bridge keeps doing everything else
#: it did, and says it cannot hold by leaving ``capabilities.hold`` out of its
#: hello - which is how Forge knows not to ask rather than learning it from a
#: 404.
CONTROL_HOLD = "hold"
CONTROL_RESUME = "resume"
CONTROL_FLUSH = "flush"
#: Bridge 1.13.0: is one model set up in this WanGP - its definition known,
#: and every file WanGP would fetch before generating with it already on
#: disk? Asked by the Clipboard tab before it lets a request be made for the
#: model the WanGP page is on, so that a model that would start a forty
#: gigabyte download, or one this WanGP does not define, is said before the
#: press rather than discovered by the job. Read-only and quick: nothing is
#: downloaded and nothing is loaded. Additive, so CONTROL_VERSION does not
#: move; an older bridge answers 404, which Forge reads as "cannot say".
CONTROL_MODEL = "model"
#: Bridge 1.16.0: would WanGP take this job? WanGP's own check of a task - the
#: one its queue loader runs before it queues one - over the job exactly as a
#: submission would hand it over, with nothing queued. Asked at the press, so
#: settings WanGP would not generate with are said to the person pressing
#: rather than found by the job a minute later. Additive, so CONTROL_VERSION
#: does not move; an older bridge leaves ``capabilities.validate`` out of its
#: hello and is not asked.
CONTROL_VALIDATE = "validate"
#: Bridge 1.25.0, a run's start announced before it takes the card
#: (``starts.py``): ``watch`` is held open until WanGP's queue worker is about
#: to take the card for a run, or what WanGP has to do changes, and
#: ``started`` is Forge's word that the card is clear for that run. Additive,
#: so CONTROL_VERSION does not move; an older bridge leaves
#: ``capabilities.starts`` out of its hello and is not asked.
CONTROL_WATCH = "watch"
CONTROL_STARTED = "started"
CONTROL_OPERATIONS = (CONTROL_HELLO, CONTROL_COMPOSE, CONTROL_SUBMIT, CONTROL_STATUS, CONTROL_CANCEL, CONTROL_FORGET,
                      CONTROL_HOLD, CONTROL_RESUME, CONTROL_FLUSH, CONTROL_MODEL, CONTROL_VALIDATE,
                      CONTROL_WATCH, CONTROL_STARTED)

#: An execution id is the same grammar as a request id, for the same reason.
#: It is the ledger key, and the bridge writes it into WanGP's own
#: ``client_id`` so that the artifacts a generation returns identify
#: themselves - the task's settings carry the composing page's client_id
#: otherwise, and an adapter that did not overwrite it would misattribute
#: every file it got back.
EXECUTION_ID_RE = HANDOFF_ID_RE

#: Where one execution is, as the child reports it. These are the child's
#: words; the Forge job states in ``clipboard/outbox.py`` are derived from
#: them and are not the same vocabulary.
EXEC_ACCEPTED = "accepted"
EXEC_QUEUED = "queued"
EXEC_RUNNING = "running"
EXEC_DONE = "done"
EXEC_FAILED = "failed"
EXEC_CANCELLED = "cancelled"
#: A submission was recorded and its outcome never was. The ledger answers
#: this rather than guessing, and it is what produces EXECUTION_UNKNOWN on
#: the Forge side instead of a second generation.
EXEC_UNKNOWN = "unknown"
EXEC_STATES = (EXEC_ACCEPTED, EXEC_QUEUED, EXEC_RUNNING, EXEC_DONE, EXEC_FAILED, EXEC_CANCELLED, EXEC_UNKNOWN)
EXEC_TERMINAL = (EXEC_DONE, EXEC_FAILED, EXEC_CANCELLED, EXEC_UNKNOWN)
EXEC_OPEN = (EXEC_ACCEPTED, EXEC_QUEUED, EXEC_RUNNING)

#: Where a composed settings base came from. Recorded on the job and shown,
#: because a job that silently ran at settings nobody chose when the user had
#: configured something else is the failure the whole compose exists to
#: prevent.
BASE_RECORDED = "recorded_form"
BASE_SESSION = "session"
BASE_FACTORY = "factory_defaults"
#: Protocol 6: a recorded form the composing page committed on purpose, at the
#: moment of the press, rather than whenever it last happened to commit one.
#: Same seam as BASE_RECORDED - it is still ``load_model_form`` that is read -
#: and a separate source only because the job can then say which it got, and a
#: reader of the queue can tell "the settings you were looking at" from "the
#: settings WanGP had lying around".
BASE_FLUSHED = "flushed_form"
#: Bridge 1.23.0: the settings a file WanGP made carries - a video or a picture of
#: the user's, read by WanGP's own ``get_settings_from_file`` over that model's saved
#: defaults - for ModelSwitchRefiner's ``@object.info`` (``macros.snapshot_of_file``).
#: Asked for by a reference handoff (``settings_ref``), never a path.
BASE_FILE = "settings_file"
BASE_SOURCES = (BASE_RECORDED, BASE_FLUSHED, BASE_SESSION, BASE_FACTORY, BASE_FILE)

#: Flushing: how a page hands its live, uncommitted settings to a job that
#: will run with no page at all.
#:
#: Wan2GP records a per-model snapshot of the committed form process-wide, and
#: that is what a server-side compose reads. It is only written when the user
#: does something that commits the form - pressing Generate, adding to the
#: queue in WanGP itself, applying a LoRA set, switching model. A slider moved
#: and then left alone is in the browser and nowhere else, so a job composed
#: from the record would quietly run at the previous value.
#:
#: A flush closes that gap from the only place the live values exist: the page.
#: It asks WanGP to commit its own form - WanGP's own chain, WanGP's own full
#: input list - and then waits for the recorded form to settle. It is an
#: optimisation and never a rule: no page, no WanGP, or a flush that times out
#: all fall through to the recorded form exactly as before.
FLUSH_REQUESTED = "requested"
#: The record moved: the page had uncommitted values and now the job will get
#: them.
FLUSH_COMMITTED = "committed"
#: The record did not move within the wait, which is the ordinary answer when
#: the live form already matched it. Composing proceeds; there was nothing to
#: carry.
FLUSH_UNCHANGED = "unchanged"
#: No page, no trigger on this build, or WanGP is not up. Composing proceeds
#: from the recorded form, which is what it did before flushing existed.
FLUSH_UNAVAILABLE = "unavailable"
#: The page declined to flush because WanGP had asked for the next commit to
#: be skipped. See ``ignore_save_form``: it is a one-shot suppression that a
#: settings load sets so the model switch behind it cannot clobber what was
#: just loaded, and a flush that consumed it would hand that clobber to the
#: user as their own press.
FLUSH_SUPPRESSED = "suppressed"
FLUSH_OUTCOMES = (FLUSH_REQUESTED, FLUSH_COMMITTED, FLUSH_UNCHANGED,
                  FLUSH_UNAVAILABLE, FLUSH_SUPPRESSED)
#: The outcomes that mean the recorded form is the page's current one.
FLUSH_FRESH = (FLUSH_COMMITTED, FLUSH_UNCHANGED)

#: The media slots a submission may fill, and the settings keys each one
#: lands in. The keys are WanGP's; they are named in compatibility.py on the
#: child side and never anywhere else, so this table carries only the logical
#: names and the order they are applied in.
EXEC_SLOT_START = "start"
EXEC_SLOT_END = "end"
EXEC_SLOT_REFERENCES = "references"
EXEC_SLOTS = (EXEC_SLOT_START, EXEC_SLOT_END, EXEC_SLOT_REFERENCES)

#: Control-plane refusals. Spelled here so both sides match exactly; the
#: Forge copy in ``errors.py`` carries the sentences.
CONTROL_UNAUTHORISED = "CONTROL_UNAUTHORISED"
CONTROL_UNAVAILABLE = "CONTROL_UNAVAILABLE"
CONTROL_VERSION_MISMATCH = "CONTROL_VERSION_MISMATCH"
EXECUTION_ID_CONFLICT = "EXECUTION_ID_CONFLICT"
EXECUTION_REFUSED = "EXECUTION_REFUSED"
EXECUTION_UNKNOWN = "EXECUTION_UNKNOWN"
SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
COMPOSE_UNAVAILABLE = "COMPOSE_UNAVAILABLE"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"


def valid_execution_id(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(EXECUTION_ID_RE.match(value))


def normalize_compose_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """What ``compose`` takes: a model to compose for, and nothing else.

    ``model_type`` empty means "whatever the child is on", which is the
    honest answer when no page has ever chosen one. A session hash may be
    supplied to prefer that page's own live settings over the process-wide
    recorded form; it is an optimisation and its absence is not an error.
    """
    if not isinstance(raw, dict):
        return {}, QUEUE_CODE_REQUEST_INVALID
    model_type = raw.get("model_type")
    if model_type is not None and not isinstance(model_type, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    session = raw.get("session_hash")
    if session is not None and not isinstance(session, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    # Bridge 1.23.0: ``settings_ref``, a reference handoff naming a file whose
    # own settings are the base (BASE_FILE). An id, never a path.
    reference = raw.get("settings_ref")
    if reference not in (None, "") and not valid_handoff_id(reference):
        return {}, QUEUE_CODE_REQUEST_INVALID
    # ``inherit`` absent means yes, because every caller that predates the
    # setting expects the recorded form. A caller that wants WanGP's own
    # defaults says so explicitly.
    return {
        "model_type": str(model_type or "")[:200],
        "session_hash": str(session or "")[:200],
        "inherit": raw.get("inherit") is not False,
        "settings_ref": str(reference or ""),
    }, ""


def normalize_media_map(raw: typing.Any) -> typing.Tuple[dict, str]:
    """The handoff ids a submission fills its media slots from.

    Ids only. A path never crosses this boundary in either direction: Forge
    writes the pixels into the handoff root both processes already share and
    names them, and the child resolves them under its own root or refuses.
    """
    if raw is None:
        return {}, ""
    if not isinstance(raw, dict):
        return {}, QUEUE_CODE_REQUEST_INVALID
    out: typing.Dict[str, typing.Any] = {}
    for slot in (EXEC_SLOT_START, EXEC_SLOT_END):
        value = raw.get(slot)
        if value is None or value == "":
            continue
        if not valid_handoff_id(value):
            return {}, QUEUE_CODE_REQUEST_INVALID
        out[slot] = value
    references = raw.get(EXEC_SLOT_REFERENCES)
    if references is not None:
        if not isinstance(references, (list, tuple)):
            return {}, QUEUE_CODE_REQUEST_INVALID
        kept = []
        for item in references:
            if item is None or item == "":
                continue
            if not valid_handoff_id(item):
                return {}, QUEUE_CODE_REQUEST_INVALID
            kept.append(item)
        if len(kept) > MAX_QUEUE_REFERENCES:
            return {}, QUEUE_CODE_REQUEST_INVALID
        if kept:
            out[EXEC_SLOT_REFERENCES] = kept
    return out, ""


def normalize_execution_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """One server-executed submission, as the child will take it.

    The settings dict is passed through rather than validated field by field:
    it is WanGP's own shape, composed by the child from the user's own
    configuration, and this side of the wire has no business knowing what is
    in it. What is checked is everything that is *ours* - the execution id
    that keys the ledger, the prompt, the media ids, the model the snapshot
    was composed for - because those are the parts a mistake here would
    silently corrupt.
    """
    if not isinstance(raw, dict):
        return {}, QUEUE_CODE_REQUEST_INVALID
    execution_id = raw.get("execution_id")
    if not valid_execution_id(execution_id):
        return {}, QUEUE_CODE_REQUEST_INVALID
    settings = raw.get("settings")
    if not isinstance(settings, dict) or not settings:
        return {}, QUEUE_CODE_REQUEST_INVALID
    prompt = raw.get("prompt")
    if prompt is not None and not isinstance(prompt, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    cleaned = clean_prompt(prompt)
    if cleaned is not None and len(cleaned) > PROMPT_MAX_CHARS:
        return {}, QUEUE_CODE_PROMPT_TOO_LONG
    media, code = normalize_media_map(raw.get("media"))
    if code:
        return {}, code
    model_type = raw.get("model_type")
    if model_type is not None and not isinstance(model_type, str):
        return {}, QUEUE_CODE_REQUEST_INVALID
    request = {
        "execution_id": execution_id,
        "settings": dict(settings),
        "media": media,
        "model_type": str(model_type or "")[:200],
        # Unattended work never jumps the user's own queue. ``priority`` is
        # for a job somebody is sitting in front of waiting for, and it is
        # off unless a caller says otherwise.
        "priority": raw.get("priority") is True,
    }
    if cleaned is not None:
        request["prompt"] = cleaned
    return request, ""


#: Bridge 1.22.0: how far WanGP has got with the task it is running, read off
#: WanGP's shared state by the bridge - the step it is on and how many there
#: are (both or neither: a step with no count draws no bar), the share done,
#: WanGP's own status line, and how long the task has been running. Any of it
#: may be missing, because WanGP says what it says: a task WanGP reports no
#: steps for still has an elapsed time. These keys and no others travel, and
#: only on a record that says ``running``; any other record carries None.
PROGRESS_KEYS = ("step", "steps", "fraction", "text", "elapsed")
PROGRESS_STEPS_MAX = 100_000
PROGRESS_TEXT_MAX = 120
#: A week. A task said to have run longer is a clock that jumped, not a run.
PROGRESS_ELAPSED_MAX = 7 * 24 * 3600.0


def _finite(value: typing.Any) -> typing.Optional[float]:
    """A real number that is one - never a bool, NaN or an infinity - else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _count(value: typing.Any) -> typing.Optional[int]:
    """A whole number of steps WanGP could mean, else None. Never a bool."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if 0 <= value <= PROGRESS_STEPS_MAX else None


def normalize_progress(raw: typing.Any) -> typing.Optional[dict]:
    """A running task's progress as Forge will read it, or None for none.

    ``step`` and ``steps`` travel together, the count at least one and the
    step never past it; ``fraction`` is the share done in [0, 1], and the
    step over the count whenever both are known, so the two can never
    disagree; ``text`` is one printable line; ``elapsed`` is seconds, never
    negative. A value that is not one of these is dropped rather than
    guessed at, and a value that is not a dict is no progress at all.
    """
    if not isinstance(raw, dict):
        return None
    step, steps = _count(raw.get("step")), _count(raw.get("steps"))
    if step is None or not steps:
        step = steps = None
    else:
        step = min(step, steps)
    if steps:
        fraction: typing.Optional[float] = round(step / steps, 4)
    else:
        fraction = _finite(raw.get("fraction"))
        fraction = None if fraction is None else round(min(max(fraction, 0.0), 1.0), 4)
    text = raw.get("text")
    if isinstance(text, str):
        text = "".join(character for character in text if character.isprintable() or character.isspace())
        text = " ".join(text.split())[:PROGRESS_TEXT_MAX].strip()
    else:
        text = ""
    elapsed = _finite(raw.get("elapsed"))
    elapsed = 0.0 if elapsed is None else round(min(max(elapsed, 0.0), PROGRESS_ELAPSED_MAX), 1)
    return {"step": step, "steps": steps, "fraction": fraction, "text": text, "elapsed": elapsed}


def normalize_execution_record(raw: typing.Any) -> dict:
    """One ledger record, as Forge will read it.

    An unreadable record is ``unknown``, never ``done``: the whole reason the
    ledger exists is that "I cannot prove what happened" and "it finished"
    must not be the same answer.
    """
    raw = raw if isinstance(raw, dict) else {}
    state = raw.get("state") if raw.get("state") in EXEC_STATES else EXEC_UNKNOWN
    files = raw.get("generated_files")
    kept = [str(item)[:400] for item in files if isinstance(item, str) and item][:64] if isinstance(files, (list, tuple)) else []
    return {
        "execution_id": raw.get("execution_id") if valid_execution_id(raw.get("execution_id")) else "",
        "state": state,
        "stage": str(raw.get("stage") or "")[:160],
        "position": _depth(raw.get("position")),
        "queue_depth": _depth(raw.get("queue_depth")),
        "submitted_at": float(raw.get("submitted_at") or 0.0),
        "finished_at": float(raw.get("finished_at") or 0.0),
        "generated_files": kept,
        "file_count": len(kept),
        "code": _code_or(raw.get("code")),
        "message": str(raw.get("message") or "")[:200],
        # Which residency key this task ran under, and whether it forced a
        # model load. A job that took three minutes longer deserves the
        # reason, and it is the only way to catch a setting that is quietly
        # defeating residency.
        "residency_key": str(raw.get("residency_key") or "")[:200],
        "reload_reason": str(raw.get("reload_reason") or "")[:120],
        # Which run of the child this record belongs to. A record whose
        # instance is not the child now running is a record about a process
        # that is gone, which is the whole of the restart reconciliation.
        "instance": str(raw.get("instance") or "")[:64],
        # Bridge 1.22.0: how far the running task has got (``normalize_progress``).
        # None on every record that is not running - a task that waits has no
        # progress, and one that is over has none left to report - and from an
        # older bridge, which never sends it.
        "progress": normalize_progress(raw.get("progress")) if state == EXEC_RUNNING else None,
    }


def normalize_control_hello(raw: typing.Any) -> dict:
    """The child's answer to "are you there, and can you take a job".

    READY on the Forge side is a liveness and transport fact. It does not say
    the bridge is on the page, that the service arbiter resolved, or that a
    settings base can be composed - so the child answers those itself and the
    executor does not treat a running process as an admission.
    """
    raw = raw if isinstance(raw, dict) else {}
    return {
        "ok": raw.get("ok") is True,
        "control_version": _whole(raw.get("control_version")),
        "protocol": _whole(raw.get("protocol")),
        "bridge_version": str(raw.get("bridge_version") or "")[:40],
        "wan2gp_version": str(raw.get("wan2gp_version") or "")[:40],
        "instance": str(raw.get("instance") or "")[:64],
        #: Whether a job can actually be submitted right now, and if not, why.
        "can_execute": raw.get("can_execute") is True,
        #: What the child looked at when it could not execute, in its own
        #: words. Diagnostic only - nothing branches on it - and carried so
        #: that "SERVICE_UNAVAILABLE" in a Forge log is a sentence rather than
        #: the start of a guessing game. Names of things in another process,
        #: never anything of the user's.
        "diagnosis": str(raw.get("diagnosis") or "")[:400],
        "can_compose": raw.get("can_compose") is True,
        #: The one process-wide generation arbiter. False means the shared
        #: queue cannot be reached and server execution is off for this run -
        #: never a reason to fall back to a path that runs beside it.
        "service": raw.get("service") is True,
        #: Whether this build could ever have one. False is a permanent fact
        #: about the installed Wan2GP, not a stage of its startup, and it is
        #: the difference between a job worth waiting for and one that will
        #: wait forever. Absent from an older bridge, which is why it defaults
        #: to True: waiting costs seconds, refusing costs the feature.
        "service_possible": raw.get("service_possible") is not False,
        "generation_running": _tristate(raw.get("generation_running")),
        "queue_depth": _depth(raw.get("queue_depth")),
        "model_type": str(raw.get("model_type") or "")[:200],
        "code": _code_or(raw.get("code")),
        "message": str(raw.get("message") or "")[:200],
        # Bridge 1.12.0, the card lease. ``capabilities.hold`` is the flag that
        # says this bridge understands hold, resume and flush at all; an older
        # one leaves it out, which reads as False here, and ``hold`` reads as
        # "" - "this bridge does not say", never "none". The rest is WanGP's
        # activity as the hold sees it, each None when it cannot be read.
        # Bridge 1.13.0, the model check: ``capabilities.model`` says the bridge
        # answers CONTROL_MODEL; an older one leaves it out, which reads False.
        # Bridge 1.16.0, the check at the press: ``capabilities.validate``.
        # Bridge 1.19.0: ``capabilities.queue_many`` - a finished task is
        # credited with the files WanGP made while it ran, so Forge may leave
        # every job of its own in WanGP's queue at once; an older bridge
        # credits everything made since the task was sent, and Forge hands it
        # one job at a time.
        # Bridge 1.22.0: ``capabilities.progress`` - a running task's record
        # carries ``progress`` (``normalize_progress``); an older bridge sends
        # none, and every record of its reads None.
        # Bridge 1.23.0: ``capabilities.settings_file`` - a compose may name a
        # file whose own settings are the base (``settings_ref``, BASE_FILE).
        # Bridge 1.24.0: ``capabilities.resolutions`` - a compose answer carries
        # WanGP's own table of resolutions for its model (``normalize_resolutions``).
        "capabilities": {"hold": isinstance(raw.get("capabilities"), dict) and raw["capabilities"].get("hold") is True,
                         "model": isinstance(raw.get("capabilities"), dict) and raw["capabilities"].get("model") is True,
                         "validate": isinstance(raw.get("capabilities"), dict) and raw["capabilities"].get("validate") is True,
                         "queue_many": isinstance(raw.get("capabilities"), dict) and raw["capabilities"].get("queue_many") is True,
                         "progress": isinstance(raw.get("capabilities"), dict) and raw["capabilities"].get("progress") is True,
                         "settings_file": isinstance(raw.get("capabilities"), dict)
                         and raw["capabilities"].get("settings_file") is True,
                         "resolutions": isinstance(raw.get("capabilities"), dict)
                         and raw["capabilities"].get("resolutions") is True,
                         # Bridge 1.25.0: ``capabilities.starts`` - CONTROL_WATCH and
                         # CONTROL_STARTED, a run announced before it takes the card.
                         "starts": isinstance(raw.get("capabilities"), dict)
                         and raw["capabilities"].get("starts") is True},
        **_activity(raw),
        "hold": raw.get("hold") if raw.get("hold") in HOLD_STATES else "",
    }


def normalize_compose_answer(raw: typing.Any) -> dict:
    """A composed settings base and where it came from."""
    raw = raw if isinstance(raw, dict) else {}
    settings = raw.get("settings")
    ok = raw.get("ok") is True and isinstance(settings, dict) and bool(settings)
    source = raw.get("source") if raw.get("source") in BASE_SOURCES else BASE_FACTORY
    return {
        "ok": ok,
        "settings": dict(settings) if ok else {},
        "source": source if ok else "",
        "model_type": str(raw.get("model_type") or "")[:200],
        "wan2gp_version": str(raw.get("wan2gp_version") or "")[:40],
        "residency_key": str(raw.get("residency_key") or "")[:200],
        "model": model_block(raw.get("model")),
        # Bridge 1.23.0: a file's LoRAs this WanGP's folder for the model does not
        # hold (BASE_FILE), by name; none for every other base.
        "missing_loras": [str(name)[:MAX_MISSING_LORA_NAME] for name in raw.get("missing_loras")
                          if isinstance(name, str) and name][:MAX_MISSING_LORAS]
        if isinstance(raw.get("missing_loras"), list) else [],
        # Bridge 1.24.0: WanGP's own table of resolutions for the model
        # (``normalize_resolutions``). None from an older bridge, from a WanGP
        # that could not say, and on a refusal.
        "resolutions": normalize_resolutions(raw.get("resolutions")) if ok else None,
        "code": "" if ok else _code_or(raw.get("code"), COMPOSE_UNAVAILABLE),
        "message": str(raw.get("message") or "")[:200],
    }


#: How many missing LoRAs a compose answer names, and how long a name may be.
MAX_MISSING_LORAS = 32
MAX_MISSING_LORA_NAME = 200


# -- WanGP's table of resolutions for a model (bridge 1.24.0) -----------------
#
# The sizes WanGP's Resolution list offers for one model - its presets cut to
# the model's pixel budget and its largest sides and aligned to its VAE's
# block, or the model's own list alone where it locks them - each marked where
# WanGP recommends it, beside the rules the list was cut by. Every compose
# answer carries it for SD-Neo-ModelSwitchRefiner's Conversation+ macros
# (``macros.snapshot``): "for video, has to be one of wan2gp allowable
# resolution", and that extension's model chooses a size from the recommended
# rows alone. A closed shape: whatever cannot be read is dropped, and a table
# with no preset that can be read is no table at all.

#: How many presets a table carries, how long a label may be, and the sides a
#: preset's value may have.
MAX_RESOLUTION_PRESETS = 80
RESOLUTION_LABEL_MAX = 40
RESOLUTION_SIDE_MIN = 64
RESOLUTION_SIDE_MAX = 8192
#: A preset's value, ``WIDTHxHEIGHT`` as WanGP writes it.
RESOLUTION_VALUE_RE = re.compile(r"\A([0-9]{2,5})x([0-9]{2,5})\Z")
#: The keys of a table, and of each of its presets, closed.
RESOLUTION_KEYS = ("block", "locked", "max_width", "max_height", "min_pixels", "budget", "presets")
RESOLUTION_PRESET_KEYS = ("value", "label", "recommended")
#: The block WanGP aligns a size to when a model names none (``vae_block_size``).
RESOLUTION_BLOCK_DEFAULT = 16
#: The largest block, side limit and pixel count a table may say. Past them a
#: number is no number: no limit, for a side; none said, for the rest.
RESOLUTION_BLOCK_MAX = 1024
RESOLUTION_LIMIT_MAX = 65536
RESOLUTION_PIXELS_MAX = RESOLUTION_SIDE_MAX * RESOLUTION_SIDE_MAX


def _bounded_whole(value: typing.Any, low: int, high: int) -> typing.Optional[int]:
    """A whole number in [low, high], else None. Never a bool, never a float."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def resolution_size(value: typing.Any) -> typing.Optional[typing.Tuple[int, int]]:
    """A preset's ``WIDTHxHEIGHT`` as its two sides, each within bounds, else None."""
    found = RESOLUTION_VALUE_RE.match(value) if isinstance(value, str) else None
    if not found:
        return None
    width, height = int(found.group(1)), int(found.group(2))
    if not (RESOLUTION_SIDE_MIN <= width <= RESOLUTION_SIDE_MAX and RESOLUTION_SIDE_MIN <= height <= RESOLUTION_SIDE_MAX):
        return None
    return width, height


def normalize_resolutions(raw: typing.Any) -> typing.Optional[dict]:
    """A model's table of resolutions as Forge will read it, or None for none.

    ``presets`` are WanGP's, in WanGP's order: ``value`` a size (written again
    from its two sides, and each size once, the first place kept), ``label``
    one printable line of at most 40 characters (the value where WanGP gave
    none), ``recommended`` true only when said so exactly. At most 80. ``block``
    is the VAE block sizes are aligned to (16 when none is said), ``locked``
    whether the model allows its own list alone, ``max_width`` and
    ``max_height`` its largest sides (None for no limit), ``min_pixels`` and
    ``budget`` its least and its recommended greatest size in pixels in
    WanGP's default mode (0 when none is said). Whatever is not one of these
    is dropped rather than guessed at, and a table with no preset left is None.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("presets"), list):
        return None
    presets: typing.List[dict] = []
    seen: typing.Set[str] = set()
    for item in raw["presets"]:
        if len(presets) >= MAX_RESOLUTION_PRESETS:
            break
        size = resolution_size(item.get("value")) if isinstance(item, dict) else None
        if size is None:
            continue
        value = f"{size[0]}x{size[1]}"
        if value in seen:
            continue
        seen.add(value)
        label = item.get("label") if isinstance(item.get("label"), str) else ""
        label = "".join(character for character in label if character.isprintable() or character.isspace())
        label = " ".join(label.split())[:RESOLUTION_LABEL_MAX].strip()
        presets.append({"value": value, "label": label or value, "recommended": item.get("recommended") is True})
    if not presets:
        return None
    block = _bounded_whole(raw.get("block"), 1, RESOLUTION_BLOCK_MAX)
    return {
        "block": RESOLUTION_BLOCK_DEFAULT if block is None else block,
        "locked": raw.get("locked") is True,
        "max_width": _bounded_whole(raw.get("max_width"), 1, RESOLUTION_LIMIT_MAX),
        "max_height": _bounded_whole(raw.get("max_height"), 1, RESOLUTION_LIMIT_MAX),
        "min_pixels": _bounded_whole(raw.get("min_pixels"), 0, RESOLUTION_PIXELS_MAX) or 0,
        "budget": _bounded_whole(raw.get("budget"), 0, RESOLUTION_PIXELS_MAX) or 0,
        "presets": presets,
    }


# -- the card lease: holding WanGP between tasks (bridge 1.12.0) -------------
#
# Another extension in Forge's process - SD-Neo-ModelSwitchRefiner, for a
# text-to-speech model of eighteen to twenty gigabytes - may borrow the card
# WanGP runs on, between WanGP's jobs and by WanGP's leave. Forge closes its
# own gate first (no Clipboard job is started or submitted while the card is
# lent) and then asks the bridge to HOLD WanGP: WanGP's own between-task pause
# flag, re-asserted while held, and - when no WanGP worker is running - the
# idle claim on WanGP's GPU lock, so a run started in the WanGP tab waits for
# the card instead of starting under the guest. A task that is running is
# never cut off: the hold says ``holding`` until it has finished, and ``held``
# only when nothing is running on the card for WanGP and nothing will start.
#
# The bridge lets go by itself when a hold is not renewed within its
# ``ttl_s``, so a Forge that died cannot leave WanGP held. Nothing here starts
# a run, aborts one, or presses Generate.

#: Where a hold stands, as the bridge reports it. ``unsupported`` is a bridge
#: that speaks the operation on a WanGP build that lacks what a hold needs
#: (the shared queue record cannot be reached), which is a different answer
#: from an older bridge that does not speak it at all.
HOLD_NONE = "none"
HOLD_HOLDING = "holding"
HOLD_HELD = "held"
HOLD_UNSUPPORTED = "unsupported"
HOLD_STATES = (HOLD_NONE, HOLD_HOLDING, HOLD_HELD, HOLD_UNSUPPORTED)
#: How the claim on WanGP's GPU lock stands, for the log: taken; not taken
#: because a flag somebody left set makes WanGP refuse it for ever (the pause
#: flag holds on its own then); refused because another of WanGP's own GPU
#: processes has the card; or not available on this build.
CLAIM_NONE = "none"
CLAIM_TAKEN = "taken"
CLAIM_FLAG_ONLY = "flag_only"
CLAIM_BUSY = "busy"
CLAIM_ABSENT = "absent"
HOLD_CLAIMS = (CLAIM_NONE, CLAIM_TAKEN, CLAIM_FLAG_ONLY, CLAIM_BUSY, CLAIM_ABSENT)
#: What a flush may do while WanGP is held. ``soft`` moves WanGP's weights off
#: the card into RAM and empties the allocator's cache, so its next task starts
#: without a disk read; ``hard`` releases the model, pinned RAM copy and all,
#: so its next task reloads it from disk.
FLUSH_SOFT = "soft"
FLUSH_HARD = "hard"
FLUSH_LEVELS = (FLUSH_SOFT, FLUSH_HARD)
#: A lease id is the handoff grammar again, for the same reason as every other
#: id on this plane.
LEASE_ID_RE = HANDOFF_ID_RE
#: The bridge's own timer, bounded both ways: long enough that a Forge busy
#: for a few seconds does not lose the hold, short enough that a Forge that
#: died gives WanGP back within minutes.
HOLD_TTL_MIN_SECONDS = 5.0
HOLD_TTL_MAX_SECONDS = 300.0
#: What WanGP's own status line may call the holder ("Media generation is
#: waiting for <label> to release GPU resources"). A short name, never text a
#: user typed.
HOLD_LABEL_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9 ._:()/+-]{0,47}\Z")
#: One thing a flush did, for the log: "model", "residents", "cache"...
FLUSH_PART_RE = re.compile(r"\A[a-z_]{1,24}\Z")
#: The refusals the three operations can name. Spelled here as well as in
#: errors.py for the reason every other code on this plane is.
HOLD_CODE_NOT_HELD = "HOLD_NOT_HELD"
HOLD_CODE_TASK_RUNNING = "HOLD_TASK_RUNNING"
HOLD_CODE_UNSUPPORTED = "HOLD_UNSUPPORTED"
HOLD_CODE_FLUSH_REFUSED = "FLUSH_HARD_REFUSED"


def valid_lease_id(value: typing.Any) -> bool:
    return isinstance(value, str) and bool(LEASE_ID_RE.match(value))


def clean_hold_label(value: typing.Any) -> str:
    """A holder's name as WanGP may show it, or "" for none.

    Characters outside the grammar are dropped rather than the whole name
    refused, because the name comes from another extension's own words and a
    parenthesis or an accent in them is not worth losing the label over.
    """
    if not isinstance(value, str):
        return ""
    kept = re.sub(r"[^A-Za-z0-9 ._:()/+-]", "", value)
    kept = re.sub(r"\s+", " ", kept).strip()[:48].strip()
    return kept if HOLD_LABEL_RE.match(kept) else ""


def normalize_hold_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """``hold {lease, ttl_s, label}``: the lease, a clamped timer, a name."""
    if not isinstance(raw, dict) or not valid_lease_id(raw.get("lease")):
        return {}, QUEUE_CODE_REQUEST_INVALID
    ttl = raw.get("ttl_s")
    if isinstance(ttl, bool) or not isinstance(ttl, (int, float)):
        return {}, QUEUE_CODE_REQUEST_INVALID
    ttl = min(HOLD_TTL_MAX_SECONDS, max(HOLD_TTL_MIN_SECONDS, float(ttl)))
    return {"lease": raw["lease"], "ttl_s": ttl, "label": clean_hold_label(raw.get("label"))}, ""


def normalize_lease_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """``resume {lease}``: the lease and nothing else."""
    if not isinstance(raw, dict) or not valid_lease_id(raw.get("lease")):
        return {}, QUEUE_CODE_REQUEST_INVALID
    return {"lease": raw["lease"]}, ""


def normalize_flush_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """``flush {lease, level}``: which lease, and soft or hard."""
    if not isinstance(raw, dict) or not valid_lease_id(raw.get("lease")):
        return {}, QUEUE_CODE_REQUEST_INVALID
    if raw.get("level") not in FLUSH_LEVELS:
        return {}, QUEUE_CODE_REQUEST_INVALID
    return {"lease": raw["lease"], "level": raw["level"]}, ""


def _activity(raw: typing.Mapping[str, typing.Any]) -> dict:
    """WanGP's activity as a hold sees it: the same seven fields in hello and
    in every hold, resume and flush answer, each None when it cannot be read.

    ``active_client_id`` is kept only when it is the grammar Mini Paint's own
    execution ids use, because the one question Forge asks of it is "is the
    task on the card ours" - a page's own client id answers that as well by
    being absent, and carries nothing anybody here needs.
    """
    active = raw.get("active_client_id")
    return {
        "worker": _tristate(raw.get("worker")),
        "task_running": _tristate(raw.get("task_running")),
        "active_client_id": active if valid_execution_id(active) else "",
        "queue_length": _depth(raw.get("queue_length")),
        "waiter": _tristate(raw.get("waiter")),
        "vram_free": _depth(raw.get("vram_free")),
        "vram_total": _depth(raw.get("vram_total")),
    }


def normalize_hold_answer(raw: typing.Any) -> dict:
    """One answer to hold, resume or flush, as Forge will read it.

    An answer that does not name a hold state is not an answer about a hold:
    it is "", never ``held``, because ``held`` is the one word that lets
    another extension put eighteen gigabytes on the card.
    """
    raw = raw if isinstance(raw, dict) else {}
    ok = raw.get("ok") is True and raw.get("hold") in HOLD_STATES
    expires = raw.get("expires_in_s")
    parts = raw.get("parts") if isinstance(raw.get("parts"), (list, tuple)) else []
    return {
        "ok": ok,
        "lease": raw.get("lease") if valid_lease_id(raw.get("lease")) else "",
        "hold": raw.get("hold") if ok else "",
        **_activity(raw),
        "claim": raw.get("claim") if raw.get("claim") in HOLD_CLAIMS else "",
        "busy_with": re.sub(r"[^A-Za-z0-9 ._:()/+-]", "", str(raw.get("busy_with") or ""))[:60],
        "expires_in_s": (round(float(expires), 1)
                         if isinstance(expires, (int, float)) and not isinstance(expires, bool) and expires >= 0 else None),
        "resumed": raw.get("resumed") is True,
        "flushed": raw.get("flushed") if raw.get("flushed") in FLUSH_LEVELS else "",
        "parts": [part for part in parts if isinstance(part, str) and FLUSH_PART_RE.match(part)][:8],
        "code": "" if ok else _code_or(raw.get("code"), CONTROL_UNAVAILABLE),
        "message": str(raw.get("message") or "")[:200],
        "detail": str(raw.get("detail") or "")[:200],
    }


# -- is a model set up: the model check (bridge 1.13.0) ----------------------
#
# The answer to CONTROL_MODEL is facts, never a verdict: whether WanGP defines
# the model, the two keys of its definition that say what it is (architecture,
# and the LTX-2 pipeline a distilled checkpoint declares), and which of the
# files WanGP would fetch before generating are not on disk - found the way
# WanGP's own download path finds them, without fetching anything. Which
# models a caller supports, and what it does about a missing file, is the
# caller's business: the Clipboard tab blocks its WanGP section.

#: How many missing file names one answer carries. The count is always exact;
#: the names are for the journal and a bug report, and a model with more
#: missing than this is "not downloaded" whatever the rest are called.
MODEL_MISSING_NAMES_MAX = 32
#: What a file name in an answer may look like: a base name, never a path.
MODEL_FILE_NAME_RE = re.compile(r"\A[^/\\\x00-\x1f]{1,160}\Z")


def normalize_model_request(raw: typing.Any) -> typing.Tuple[dict, str]:
    """What the model check takes: one WanGP model type, and nothing else."""
    if not isinstance(raw, dict):
        return {}, QUEUE_CODE_REQUEST_INVALID
    model_type = raw.get("model_type")
    if not isinstance(model_type, str) or not MODEL_TYPE_RE.match(model_type):
        return {}, QUEUE_CODE_REQUEST_INVALID
    return {"model_type": model_type}, ""


def normalize_model_facts(raw: typing.Any) -> dict:
    """The child's facts about one model, as Forge will read them.

    ``checked`` is the one that matters most: True only when the file check
    ran to its end, so ``missing_count`` 0 with ``checked`` False is "could
    not tell", never "everything is there".
    """
    raw = raw if isinstance(raw, dict) else {}
    ok = raw.get("ok") is True
    names = raw.get("missing") if isinstance(raw.get("missing"), (list, tuple)) else []
    kept = [name for name in names if isinstance(name, str) and MODEL_FILE_NAME_RE.match(name)][:MODEL_MISSING_NAMES_MAX]
    checked = ok and raw.get("checked") is True
    count = _whole(raw.get("missing_count")) if checked else 0
    return {
        "ok": ok,
        "model_type": str(raw.get("model_type") or "")[:200],
        "defined": ok and raw.get("defined") is True,
        "label": str(raw.get("label") or "")[:120],
        "architecture": str(raw.get("architecture") or "")[:120],
        "pipeline": str(raw.get("pipeline") or "")[:40],
        "checked": checked,
        "files": _whole(raw.get("files")) if checked else 0,
        "missing_count": max(count, len(kept)) if checked else 0,
        "missing": kept if checked else [],
        "diagnosis": str(raw.get("diagnosis") or "")[:200],
        "code": "" if ok else _code_or(raw.get("code"), CONTROL_UNAVAILABLE),
        "message": str(raw.get("message") or "")[:200],
    }


# -- would WanGP take it: the check at the press (bridge 1.16.0) --------------
#
# The answer to CONTROL_VALIDATE is WanGP's own verdict on one job, in WanGP's
# own words: ``validate_task`` over the job as a submission would queue it,
# after the same two steps WanGP's queue loader takes first (the model type,
# and the pictures opened as images). ``checked`` False is "could not ask" -
# a WanGP without the check, or a loader step this one lacks - never "valid":
# the press then goes ahead as it always did, and the job meets WanGP's check
# when WanGP queues it. The request is a submission's (``normalize_execution_
# request``), so the job checked is the job that would be sent.

#: How long WanGP's sentence may be in an answer. WanGP's own are a line.
VALIDATION_ERROR_MAX = 400


def normalize_validate_answer(raw: typing.Any) -> dict:
    """WanGP's verdict on one job, as Forge will read it.

    ``valid`` is True only when the check ran (``checked``) and passed, and
    ``error`` is WanGP's reason only when it ran and failed - so a missing or
    malformed answer can never read as either verdict.
    """
    raw = raw if isinstance(raw, dict) else {}
    ok = raw.get("ok") is True
    checked = ok and raw.get("checked") is True
    valid = checked and raw.get("valid") is True
    error = str(raw.get("error") or "").strip()[:VALIDATION_ERROR_MAX] if checked and not valid else ""
    return {
        "ok": ok,
        "checked": checked,
        "valid": valid,
        "error": error or ("WanGP's check refused the task" if checked and not valid else ""),
        "diagnosis": str(raw.get("diagnosis") or "")[:200],
        "code": "" if ok else _code_or(raw.get("code"), CONTROL_UNAVAILABLE),
        "message": str(raw.get("message") or "")[:200],
    }

# ------------------------------------------------------------ END SHARED --
