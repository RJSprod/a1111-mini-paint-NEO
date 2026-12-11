"""Failure codes, and the one exception that carries them.

Every failure the integration can report has a stable machine-readable code
and a sentence a user can act on. The code is what tests, the send log and a
bug report agree on; the sentence is what the tab shows. Neither ever
contains a secret, and a path only appears where the screen is explicitly a
local setup screen.
"""

from __future__ import annotations

import typing

# -- setup ------------------------------------------------------------------
SETUP_REQUIRED = "SETUP_REQUIRED"
WANGP_ROOT_MISSING = "WANGP_ROOT_MISSING"
RUNTIME_MISSING = "RUNTIME_MISSING"
RUNTIME_PROBE_FAILED = "RUNTIME_PROBE_FAILED"
GPU_UUID_MISSING = "GPU_UUID_MISSING"
CONFIG_UNREADABLE = "CONFIG_UNREADABLE"
CONFIG_SCHEMA_TOO_NEW = "CONFIG_SCHEMA_TOO_NEW"

# -- the companion plugin ---------------------------------------------------
BRIDGE_MISSING = "BRIDGE_MISSING"
BRIDGE_DISABLED = "BRIDGE_DISABLED"
BRIDGE_VERSION_MISMATCH = "BRIDGE_VERSION_MISMATCH"
BRIDGE_COMPONENT_INCOMPATIBLE = "BRIDGE_COMPONENT_INCOMPATIBLE"

# -- the child process ------------------------------------------------------
PROCESS_START_FAILED = "PROCESS_START_FAILED"
WANGP_ALREADY_MANAGED = "WANGP_ALREADY_MANAGED"
WANGP_NOT_RUNNING = "WANGP_NOT_RUNNING"
QUEUE_JOB_PENDING = "QUEUE_JOB_PENDING"
QUEUE_JOB_UNKNOWN = "QUEUE_JOB_UNKNOWN"
PROCESS_EXITED = "PROCESS_EXITED"
PORT_IN_USE = "PORT_IN_USE"
LOOPBACK_BIND_FAILED = "LOOPBACK_BIND_FAILED"

# -- the proxy --------------------------------------------------------------
PROXY_NOT_READY = "PROXY_NOT_READY"
PROXY_ROOT_PATH_FAILED = "PROXY_ROOT_PATH_FAILED"
PROXY_STREAM_FAILED = "PROXY_STREAM_FAILED"
AUTH_BOUNDARY_FAILED = "AUTH_BOUNDARY_FAILED"

# -- the browser session ----------------------------------------------------
IFRAME_NOT_READY = "IFRAME_NOT_READY"
BRIDGE_SESSION_MISMATCH = "BRIDGE_SESSION_MISMATCH"
RECEIVER_QUERY_TIMEOUT = "RECEIVER_QUERY_TIMEOUT"

# -- the receivers ----------------------------------------------------------
NO_ACTIVE_RECEIVER = "NO_ACTIVE_RECEIVER"
UNKNOWN_RECEIVER = "UNKNOWN_RECEIVER"
STALE_RECEIVER_STATE = "STALE_RECEIVER_STATE"
RECEIVER_DISABLED = "RECEIVER_DISABLED"
RECEIVER_LIMIT_REACHED = "RECEIVER_LIMIT_REACHED"
RECEIVER_APPLY_FAILED = "RECEIVER_APPLY_FAILED"
RECEIVER_VERIFY_FAILED = "RECEIVER_VERIFY_FAILED"

# -- the handoff ------------------------------------------------------------
HANDOFF_NOT_FOUND = "HANDOFF_NOT_FOUND"
HANDOFF_INVALID_ID = "HANDOFF_INVALID_ID"
HANDOFF_INVALID_IMAGE = "HANDOFF_INVALID_IMAGE"
HANDOFF_TOO_LARGE = "HANDOFF_TOO_LARGE"
HANDOFF_DIGEST_MISMATCH = "HANDOFF_DIGEST_MISMATCH"

# -- the queue (minipaint.wangp.queue/v1) -----------------------------------
REQUEST_INVALID = "REQUEST_INVALID"
REQUEST_ID_CONFLICT = "REQUEST_ID_CONFLICT"
PROMPT_TOO_LONG = "PROMPT_TOO_LONG"
IMAGE_STAGE_INVALID = "IMAGE_STAGE_INVALID"
IMAGE_STAGE_EXPIRED = "IMAGE_STAGE_EXPIRED"
CLIPBOARD_NOT_CONFIGURED = "CLIPBOARD_NOT_CONFIGURED"
CLIPBOARD_ASSET_UNKNOWN = "CLIPBOARD_ASSET_UNKNOWN"
CLIPBOARD_ASSET_OUTSIDE_ROOT = "CLIPBOARD_ASSET_OUTSIDE_ROOT"
#: View Outputs' Send to WanGP asked of a file WanGP's settings loader does not
#: read (a .webm, an .m4v): there is nothing in it to load.
OUTPUT_NO_SETTINGS = "OUTPUT_NO_SETTINGS"
#: View Outputs' poster for a video asked of a Forge with no video decoder at
#: all (neither PyAV nor OpenCV): the gallery draws its posters in the page.
OUTPUT_POSTER_UNAVAILABLE = "OUTPUT_POSTER_UNAVAILABLE"
#: ... and of a file that gave no frame: one WanGP is still writing, or one
#: that is not the video its name says.
OUTPUT_POSTER_UNREADABLE = "OUTPUT_POSTER_UNREADABLE"
#: View Outputs' Delete of a file another program still holds open -- WanGP
#: writing it, a player reading it: on Windows a file in use cannot be removed.
OUTPUT_IN_USE = "OUTPUT_IN_USE"
#: ... and of a file that is not one of the outputs' videos or pictures, or that
#: the system would not remove for another reason.
OUTPUT_NOT_DELETABLE = "OUTPUT_NOT_DELETABLE"
QUEUE_BUSY = "QUEUE_BUSY"
QUEUE_REQUEST_REFUSED = "QUEUE_REQUEST_REFUSED"
ADMISSION_UNCONFIRMED = "ADMISSION_UNCONFIRMED"
WANGP_VALIDATION_REFUSED = "WANGP_VALIDATION_REFUSED"

# -- prompt enhancement (ModelSwitchRefiner's MiniMax H3 writer) and protocol 5 --
ENHANCE_UNAVAILABLE = "ENHANCE_UNAVAILABLE"
ENHANCE_MODEL_UNSUPPORTED = "ENHANCE_MODEL_UNSUPPORTED"
ENHANCE_PROMPT_REQUIRED = "ENHANCE_PROMPT_REQUIRED"
ENHANCE_NO_VISION = "ENHANCE_NO_VISION"
ENHANCE_IMAGE_UNREADABLE = "ENHANCE_IMAGE_UNREADABLE"
ENHANCE_QUEUE_FULL = "ENHANCE_QUEUE_FULL"
ENHANCE_SYSTEM_PROMPT_EMPTY = "ENHANCE_SYSTEM_PROMPT_EMPTY"
ENHANCE_REFUSED = "ENHANCE_REFUSED"
ENHANCE_FAILED = "ENHANCE_FAILED"
ENHANCE_CANCELLED = "ENHANCE_CANCELLED"
ENHANCE_LOST = "ENHANCE_LOST"
MODEL_CHANGED = "MODEL_CHANGED"

# -- protocol 6: server-owned execution -------------------------------------
# The control plane between Forge and the WanGP child, and the stages a job
# passes through once no browser is required for it. Spelled the same in the
# plugin's own protocol.py copy, because a code invented on one side reaches
# the other as "unknown" and is reported as an internal error.
CONTROL_UNAUTHORISED = "CONTROL_UNAUTHORISED"
CONTROL_UNAVAILABLE = "CONTROL_UNAVAILABLE"
CONTROL_VERSION_MISMATCH = "CONTROL_VERSION_MISMATCH"
EXECUTION_ID_CONFLICT = "EXECUTION_ID_CONFLICT"
EXECUTION_REFUSED = "EXECUTION_REFUSED"
#: The one state that never auto-retries. A submission was recorded and its
#: outcome was not, so nothing in this extension may decide it did not happen.
EXECUTION_UNKNOWN = "EXECUTION_UNKNOWN"
EXECUTION_STRANDED = "EXECUTION_STRANDED"
SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
COMPOSE_UNAVAILABLE = "COMPOSE_UNAVAILABLE"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
#: The enhancement side, read from the shipped mc_llm_api rather than guessed.
ENHANCE_EXTENSION_MISSING = "ENHANCE_EXTENSION_MISSING"
ENHANCE_SWITCHED_OFF = "ENHANCE_SWITCHED_OFF"
ENHANCE_NOT_CONFIGURED = "ENHANCE_NOT_CONFIGURED"
ENHANCE_API_TOO_NEW = "ENHANCE_API_TOO_NEW"
#: An input a job owns went missing before the job reached its stage. It is
#: the failure B12's pin exists to prevent, and it is named so a recurrence
#: is visible rather than read as a generic refusal.
JOB_INPUT_MISSING = "JOB_INPUT_MISSING"

# -- the card lease: holding WanGP between tasks (bridge 1.12.0) ------------
#: What the bridge's hold, resume and flush can refuse with. Spelled in both
#: protocol copies too (``protocol.HOLD_CODE_*``), for the reason above.
HOLD_NOT_HELD = "HOLD_NOT_HELD"
HOLD_TASK_RUNNING = "HOLD_TASK_RUNNING"
HOLD_UNSUPPORTED = "HOLD_UNSUPPORTED"
FLUSH_HARD_REFUSED = "FLUSH_HARD_REFUSED"

# -- the gallery's Send to WanGP popup ---------------------------------------
#: The picture the popup froze is no longer staged - swept by age, or a Forge
#: that restarted in between. Pressing the gallery button again freezes it
#: afresh; nothing was queued.
INTERCEPT_IMAGE_EXPIRED = "INTERCEPT_IMAGE_EXPIRED"
#: The current model takes no image input, so there is no role the picture
#: could fill. Said rather than sending a request the picture is not in.
INTERCEPT_NO_IMAGE_ROLE = "INTERCEPT_NO_IMAGE_ROLE"

# -- the Clipboard's WanGP targets and their readiness (bridge 1.13.0) --------
#: The Clipboard tab and the gallery's Send to WanGP popup send to four
#: models - MiniMax H3 FL2VA, MiniMax H3 Ref2VA, LTX 2.3 Distilled and LTX 2.5
#: Distilled - and block their WanGP section when the one the WanGP page is on
#: is not ready to take a request. These say why. ``clipboard/targets.py``
#: decides.
#: WanGP has not said which model it is on.
TARGET_UNKNOWN = "TARGET_UNKNOWN"
#: The page is on a model the Clipboard does not send to.
TARGET_UNSUPPORTED = "TARGET_UNSUPPORTED"
#: The model is not defined in this WanGP.
TARGET_NOT_DEFINED = "TARGET_NOT_DEFINED"
#: Some of the files WanGP would fetch before generating are not on disk.
TARGET_NOT_DOWNLOADED = "TARGET_NOT_DOWNLOADED"
#: The bridge in WanGP is not answering, or cannot be asked whether a model
#: is set up (a bridge older than 1.13.0).
TARGET_CHECK_UNAVAILABLE = "TARGET_CHECK_UNAVAILABLE"
#: The LTX writer (for LTX 2.3 and 2.5) is not in the installed ModelSwitchRefiner.
ENHANCE_LTX_UNSUPPORTED = "ENHANCE_LTX_UNSUPPORTED"
#: A file's settings name a LoRA this WanGP's folder for that model does not hold
#: (``macros.snapshot_of_file``, ModelSwitchRefiner's ``@object.info``).
SETTINGS_LORA_MISSING = "SETTINGS_LORA_MISSING"

# -- the Clipboard's archives ------------------------------------------------
#: Folders on the Forge host the Clipboard shows in place of its storage
#: folder and never writes to. ``clipboard/archives.py`` decides.
#: An archive id that is not in the list.
ARCHIVE_UNKNOWN = "ARCHIVE_UNKNOWN"
#: The archive's folder is not there, or cannot be listed.
ARCHIVE_UNREADABLE = "ARCHIVE_UNREADABLE"
#: The picture is no longer in the archive.
ARCHIVE_FILE_UNKNOWN = "ARCHIVE_FILE_UNKNOWN"
#: The reference names something that is not a plain picture file directly
#: inside the archive: a separator, a link, a dot file, another kind of file.
ARCHIVE_FILE_OUTSIDE = "ARCHIVE_FILE_OUTSIDE"
#: Rename or Delete asked of an archive picture.
ARCHIVE_READ_ONLY = "ARCHIVE_READ_ONLY"

# -- everything else --------------------------------------------------------
WANGP_RESTARTED = "WANGP_RESTARTED"
INTERNAL_ERROR = "INTERNAL_ERROR"

#: What each code says to a user. The tab and the Send menu read this; they
#: never build a sentence out of an exception's text.
MESSAGES: dict[str, str] = {
    SETUP_REQUIRED: "WanGP has not been set up yet.",
    WANGP_ROOT_MISSING: "The WanGP installation is no longer where it was; set the integration up again.",
    RUNTIME_MISSING: "The Python environment chosen for WanGP is no longer there; set the integration up again.",
    RUNTIME_PROBE_FAILED: "That environment could not start WanGP.",
    GPU_UUID_MISSING: "The GPU chosen for WanGP is not present. Nothing was started, and no other GPU was used.",
    CONFIG_UNREADABLE: "The WanGP integration settings could not be read.",
    CONFIG_SCHEMA_TOO_NEW: "These WanGP integration settings were written by a newer version of the extension.",
    BRIDGE_MISSING: "The MiniPaint bridge plugin is not installed in that WanGP.",
    BRIDGE_DISABLED: "The MiniPaint bridge plugin is installed but switched off in WanGP.",
    BRIDGE_VERSION_MISMATCH: "The MiniPaint bridge plugin in WanGP is a different version; intelligent send is off until it is updated.",
    BRIDGE_COMPONENT_INCOMPATIBLE: "This WanGP build does not expose the inputs the bridge needs.",
    PROCESS_START_FAILED: "WanGP could not be started.",
    PROCESS_EXITED: "WanGP stopped running.",
    PORT_IN_USE: "No free loopback port could be kept for WanGP.",
    LOOPBACK_BIND_FAILED: "WanGP did not open its loopback port.",
    PROXY_NOT_READY: "WanGP is not answering yet.",
    PROXY_ROOT_PATH_FAILED: "WanGP is answering, but not under /wan2gp/.",
    PROXY_STREAM_FAILED: "The connection to WanGP was interrupted.",
    AUTH_BOUNDARY_FAILED: "/wan2gp/ is not covered by this Forge's sign-in; the integration stayed off.",
    IFRAME_NOT_READY: "Open the WanGP tab and choose an input.",
    BRIDGE_SESSION_MISMATCH: "That WanGP page is no longer the one this send was prepared for.",
    RECEIVER_QUERY_TIMEOUT: "WanGP did not answer in time.",
    NO_ACTIVE_RECEIVER: "This WanGP model takes no image.",
    UNKNOWN_RECEIVER: "WanGP does not have that input.",
    STALE_RECEIVER_STATE: "The WanGP input changed; reopen Send to.",
    RECEIVER_DISABLED: "That WanGP input is not active right now.",
    RECEIVER_LIMIT_REACHED: "That WanGP input is full.",
    RECEIVER_APPLY_FAILED: "WanGP would not take the image.",
    RECEIVER_VERIFY_FAILED: "WanGP took an image, but it could not be confirmed as the one that was sent.",
    HANDOFF_NOT_FOUND: "The prepared image was gone before WanGP read it.",
    HANDOFF_INVALID_ID: "That is not a handoff this extension made.",
    HANDOFF_INVALID_IMAGE: "The prepared image was not a readable PNG.",
    HANDOFF_TOO_LARGE: "The image is too large for the WanGP handoff.",
    HANDOFF_DIGEST_MISMATCH: "The prepared image changed on the way to WanGP.",
    WANGP_RESTARTED: "WanGP restarted while the image was on its way.",
    WANGP_ALREADY_MANAGED: "Another Forge on this machine is already running WanGP through this extension; use that one, or stop it first.",
    WANGP_NOT_RUNNING: "WanGP is not running. Open the WanGP tab and start it before adding to its queue.",
    QUEUE_JOB_PENDING: "The request is waiting its turn in the queue outbox.",
    QUEUE_JOB_UNKNOWN: "That queue job is no longer in the outbox.",
    INTERNAL_ERROR: "The WanGP integration hit an unexpected problem.",
    REQUEST_INVALID: "That queue request is not one this extension can carry.",
    REQUEST_ID_CONFLICT: "That request id was already used for a different request.",
    PROMPT_TOO_LONG: "The prompt is longer than WanGP queue requests allow (12000 characters).",
    IMAGE_STAGE_INVALID: "That image could not be staged for WanGP.",
    IMAGE_STAGE_EXPIRED: "The staged image is no longer there; stage it again.",
    CLIPBOARD_NOT_CONFIGURED: "Clipboard has no storage folder yet; choose one in the Clipboard tab.",
    CLIPBOARD_ASSET_UNKNOWN: "That image is no longer in the Clipboard folder; press Refresh.",
    OUTPUT_NO_SETTINGS: "WanGP reads settings only from an MP4, MKV or MOV video or a picture it made; this file has none it can load.",
    OUTPUT_POSTER_UNAVAILABLE: "This Forge has no way to read a video's first frame (PyAV, ffmpeg or OpenCV), so View Outputs shows no posters.",
    OUTPUT_POSTER_UNREADABLE: "No frame could be read from that output; WanGP may still be writing it.",
    OUTPUT_IN_USE: "That file is still open in another program (WanGP, or a player), so it was not deleted; try again in a moment.",
    OUTPUT_NOT_DELETABLE: "That file could not be deleted from disk.",
    CLIPBOARD_ASSET_OUTSIDE_ROOT: "That image is not inside the Clipboard folder, so it was not used.",
    QUEUE_BUSY: "WanGP is still taking the previous queue request; try again in a moment.",
    QUEUE_REQUEST_REFUSED: "WanGP did not take the queue request.",
    ADMISSION_UNCONFIRMED: "WanGP did not confirm that the request was added to the queue.",
    WANGP_VALIDATION_REFUSED: "WanGP declined the queue request; check the WanGP page for details.",
    ENHANCE_UNAVAILABLE: "Prompt enhancement is not available: ModelSwitchRefiner's LLM Studio is not installed, is switched off, or has no model set up.",
    ENHANCE_MODEL_UNSUPPORTED: "Enhanced prompts need MiniMax H3 (FL2VA or Ref2VA), LTX 2.3 Distilled or LTX 2.5 Distilled loaded in WanGP; the WanGP page is on another model.",
    ENHANCE_PROMPT_REQUIRED: "Enhanced mode needs a prompt typed in Clipboard; the WanGP page's own prompt cannot be enhanced from here.",
    ENHANCE_NO_VISION: "The language model running in LLM Studio cannot see pictures, so a request with an image cannot be enhanced.",
    ENHANCE_IMAGE_UNREADABLE: "One of the pictures could not be read for the enhancement.",
    ENHANCE_QUEUE_FULL: "LLM Studio's request queue is full; try again in a moment.",
    ENHANCE_SYSTEM_PROMPT_EMPTY: "A system prompt override cannot be blank; restore the default instead.",
    ENHANCE_REFUSED: "LLM Studio refused the enhancement request.",
    ENHANCE_FAILED: "The prompt enhancement failed.",
    ENHANCE_CANCELLED: "The prompt enhancement was cancelled.",
    ENHANCE_LOST: "The enhancement's record was gone before its result was collected (LLM Studio forgot it, or Forge restarted); retry to enhance again.",
    MODEL_CHANGED: "The WanGP page moved to another model after the prompt was enhanced for it; retry to enhance it for the current model.",
    CONTROL_UNAUTHORISED: "WanGP refused the control request; the integration will restart WanGP to mint a new credential.",
    CONTROL_UNAVAILABLE: "The MiniPaint bridge inside WanGP is not answering its control surface; unattended jobs cannot be run until it is.",
    CONTROL_VERSION_MISMATCH: "The MiniPaint bridge plugin in WanGP speaks a different control version; update it.",
    EXECUTION_ID_CONFLICT: "That execution id was already used for a different submission.",
    EXECUTION_REFUSED: "WanGP would not take the generation.",
    EXECUTION_UNKNOWN: "Whether WanGP ran this generation could not be proved, so it was not sent again. Check WanGP's outputs and retry if it did not run.",
    EXECUTION_STRANDED: "The task reached WanGP's queue but nothing started it; it was not sent again.",
    SERVICE_UNAVAILABLE: "This WanGP build does not expose the generation service the unattended queue submits through.",
    COMPOSE_UNAVAILABLE: "WanGP's settings for that model could not be read, so nothing was queued at settings nobody chose.",
    MODEL_UNAVAILABLE: "The model this job was composed for is not available in WanGP any more.",
    SETTINGS_LORA_MISSING: "That file was made with LoRAs this WanGP does not have.",
    ENHANCE_EXTENSION_MISSING: "Prompt enhancement needs the SD-Neo-ModelSwitchRefiner extension, which is not installed here.",
    ENHANCE_SWITCHED_OFF: "LLM Studio is switched off in this WebUI's settings, so the prompt was not enhanced. Nothing was switched on for you.",
    ENHANCE_NOT_CONFIGURED: "LLM Studio has no enhancement model set up; choose one there first.",
    ENHANCE_API_TOO_NEW: "ModelSwitchRefiner's external LLM API is a newer major version than this extension understands.",
    JOB_INPUT_MISSING: "An image this job owns is no longer on disk, so the job was not run with a picture missing.",
    HOLD_NOT_HELD: "WanGP is not held for that lease, so nothing was done to it.",
    HOLD_TASK_RUNNING: "A WanGP run is still going, so its weights were left where they are; a soft flush can move them once no task is running, a hard one once the run has ended.",
    HOLD_UNSUPPORTED: "This WanGP build does not expose what holding it between tasks, or flushing its memory, needs.",
    FLUSH_HARD_REFUSED: "WanGP is set to load its model at start and would wait for ever for a model a hard flush released, so only a soft flush is possible.",
    INTERCEPT_IMAGE_EXPIRED: "The picture this request froze is no longer there; press the gallery button again. Nothing was queued.",
    INTERCEPT_NO_IMAGE_ROLE: "The current WanGP model takes no image, so the picture has nowhere to go. Nothing was queued.",
    TARGET_UNKNOWN: "WanGP has not said which model it is on yet. Open the WanGP tab and choose MiniMax H3 FL2VA, MiniMax H3 Ref2VA, LTX 2.3 Distilled or LTX 2.5 Distilled.",
    TARGET_UNSUPPORTED: "WanGP is on a model this sends nothing to. Choose MiniMax H3 FL2VA, MiniMax H3 Ref2VA, LTX 2.3 Distilled or LTX 2.5 Distilled in the WanGP tab.",
    TARGET_NOT_DEFINED: "The model the WanGP page is on is not defined in this WanGP.",
    TARGET_NOT_DOWNLOADED: "The model the WanGP page is on is not downloaded yet. Generate with it once in the WanGP tab so WanGP fetches its files.",
    TARGET_CHECK_UNAVAILABLE: "WanGP's bridge cannot say whether its model is set up yet. Wait for WanGP to finish starting, or install the bridge again from the WanGP tab's setup.",
    ENHANCE_LTX_UNSUPPORTED: "The installed ModelSwitchRefiner cannot write LTX prompts yet; update it, or switch enhanced prompts off.",
    ARCHIVE_UNKNOWN: "That archive is no longer in the list; open Menu → Archives to see the ones there are.",
    ARCHIVE_UNREADABLE: "That archive's folder cannot be read on the Forge host right now.",
    ARCHIVE_FILE_UNKNOWN: "That picture is no longer in the archive; press Refresh.",
    ARCHIVE_FILE_OUTSIDE: "That is not a picture inside the archive, so it was not used.",
    ARCHIVE_READ_ONLY: "Archives are read-only: an archive picture cannot be renamed or deleted here.",
}

#: Codes that mean "the setup on disk no longer describes reality". The tab
#: offers Reinitialize for these rather than Restart.
REINIT_CODES = frozenset(
    {
        WANGP_ROOT_MISSING,
        RUNTIME_MISSING,
        RUNTIME_PROBE_FAILED,
        GPU_UUID_MISSING,
        CONFIG_UNREADABLE,
        CONFIG_SCHEMA_TOO_NEW,
        BRIDGE_MISSING,
        BRIDGE_DISABLED,
        BRIDGE_VERSION_MISMATCH,
        BRIDGE_COMPONENT_INCOMPATIBLE,
    }
)


def message(code: str, detail: str = "") -> str:
    """The sentence for a code. An unknown code is still a sentence."""
    text = MESSAGES.get(code, MESSAGES[INTERNAL_ERROR])
    detail = str(detail or "").strip()
    return f"{text} {detail}".strip() if detail else text


class IntegrationError(Exception):
    """A failure with a code. ``detail`` is for the log, not the screen."""

    def __init__(self, code: str, detail: str = "", **extra: typing.Any) -> None:
        self.code = code
        self.detail = str(detail or "")
        self.extra = extra
        super().__init__(f"{code}: {self.detail}" if self.detail else code)

    @property
    def user_message(self) -> str:
        return message(self.code)

    def as_dict(self) -> dict:
        """What crosses a wire: the code and the sentence, never the detail."""
        payload = {"ok": False, "code": self.code, "message": self.user_message}
        payload.update({key: value for key, value in self.extra.items() if key not in payload})
        return payload
