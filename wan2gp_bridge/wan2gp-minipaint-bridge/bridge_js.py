"""The script that runs inside the WanGP document, and its rules of contact.

The iframe and the Forge page are two documents. The only thing that crosses
between them is a postMessage, and the only thing this script will act on is a
message that passes every check at once: it came from exactly this origin -
which is the Forge origin, because WanGP is served through ``/wan2gp/`` on it
- from exactly ``window.parent``, small enough to read, speaking our protocol
version, carrying a type from the inbound whitelist, naming the channel this
page was introduced on, and carrying an object as its payload. Anything else
is dropped without a reply, because replying is itself information.

Nothing that arrives is ever executed, named as a function, or turned into a
path. A message can do exactly six things: ask who this page is, ask what it
can accept, ask for one handoff id to be applied to one named receiver, ask
that a receiver already published in this page's own receiver list be scrolled
into view, ask that the live page - with a prompt or images overridden by
handoff id - be added to WanGP's own queue, or ask whether such a request
landed there. Besides those, the flush and the track ask about WanGP's own
record, and a PING asks only whether this document is here; it is answered on
the spot, never through Gradio. The one thing this script says unasked is that
somebody touched the form - to a parent whose hello asked for it, with a count
and nothing else. The handoff id is 32 hex characters or it is not a handoff id; the
receiver must be one the server just described; the focus target must be an
element id this script published itself.

Everything that changes WanGP's state goes through the hidden Gradio trigger,
never through the DOM. The script fills its own request textbox and clicks its
own button - the request channel is the bridge's, not WanGP's - and every
value that reaches a receiver is returned by the Python callback so that
Gradio applies it the way it applies a human upload. The theme is injected
here too, in its own try/catch, because a stylesheet that fails to apply must
not take image handoff with it; and so is the compact layout (bridge 1.11.0),
which hides WanGP's own header while the parent's focus mode gives the tab the
window, and the studio (bridge 1.15.0, laid out again in 1.15.1 and 1.20.0),
which shows WanGP's prompt, a room for the Forge Assistant's conversation, the
frames and references, the sizes and the LoRAs in one column and the gallery,
the queue and its history, the progress and Generate in the other, scrolled one
column after the other, and nothing else - presentation again, touching no
value and no event.

The script is generated from Python so that the protocol constants have one
definition rather than two: they are interpolated as JSON from ``protocol``.
"""

from __future__ import annotations

import json
import typing

try:
    from . import bridge_ui, protocol
except ImportError:  # pragma: no cover - depends on how WanGP imports plugins
    import bridge_ui  # type: ignore[no-redef]
    import protocol  # type: ignore[no-redef]


#: How many times the script will look for its own trigger before giving up.
#: The components exist by the time the parent says hello in practice; this
#: covers a slow first render. It is bounded on purpose - section 2 forbids
#: permanent polling, and a retry that never stops is polling with a nicer
#: name.
TRIGGER_ATTEMPTS = 20
TRIGGER_RETRY_MS = 250

#: How often the acknowledgement box is read while a request is in flight -
#: the second route for an answer whose chained ``.then(js=...)`` never ran.
ACK_POLL_MS = 300

#: How long an animation frame may wait for the browser before a timer runs
#: it instead - while a bridge request is in flight, and at any other time.
#: Gradio schedules every event trigger inside requestAnimationFrame, and
#: gates that trigger on its pending component-update flush, which is itself
#: scheduled inside requestAnimationFrame; a document that is not rendered -
#: this page, whenever the Forge tab holding it is not the one on screen, in
#: an engine that gives such a document no frames - accumulates a pending
#: flush that never runs, and every click afterwards waits behind it. So the
#: timer stands behind every frame, not only the ones asked for during a
#: request: quickly while one is in flight, more slowly otherwise. A rendered
#: page's own frame arrives in a sixtieth of a second and always wins.
#:
#: The timer has to be in place before Gradio's modules load. Gradio's core
#: captures ``requestAnimationFrame`` once, when its module is evaluated, and
#: schedules the flush through that captured reference - so a wrapper
#: installed by the page script, which runs after the app has mounted, never
#: sees the flush at all. ``head_script`` is the same wrapper for the page
#: head (``page_head`` puts it there); the page script only installs it late
#: when the head copy is missing, and says so in its failure details.
FRAME_FALLBACK_MS = 40
IDLE_FRAME_FALLBACK_MS = 150

#: The shortest gap between two change notices while somebody keeps changing
#: the form - a dragged slider fires an input event per pixel. The first one
#: after a quiet spell goes at once and the last one is never more than this
#: behind the last touch, so the parent's own one-second wait starts from the
#: truth; in between, one message per gap however busy the hand.
FORM_CHANGE_THROTTLE_MS = 500

#: The compact layout (bridge 1.11.0) finds everything it hides from this one
#: element: the gallery tabs of the Media Generator form, an id WanGP gives
#: for bridges and only in that form (``main_bridge_elem_ids`` in wgp.py).
#: From it: the Media Generator panel, the main tabs around that panel and
#: their strip, what stands before the main tabs (the title), and what the
#: panel holds above the form (the model row, the model's description). No
#: English label, no ``component-N`` id: those change with every build.
CHROME_ANCHOR_ID = "wangp-gallery-tabs"
#: On ``<html>`` while the page is compact, so the page says which it is.
LAYOUT_ATTRIBUTE = "data-minipaint-layout"
#: On every element the compact layout took out, naming which part it is.
CHROME_ATTRIBUTE = "data-minipaint-chrome"

#: The studio layout (bridge 1.15.0, laid out again in 1.15.1 and 1.20.0): the
#: compact page cut down to what the Forge Assistant's super focus asks for -
#: WanGP's prompt and what 1.20.0 keeps with it (STUDIO_MEDIA_CLASS) in one
#: column, and its gallery, its queues, its progress and its Generate in the
#: other, a divider between them that the person drags, the page scrolled one
#: column after the other. Found from the same anchor, and inside the generator form by
#: what WanGP itself names: the two prompt boxes by the ids wgp.py gives them
#: (``PROMPT_ADVANCED_ELEM_ID``, ``PROMPT_WIZARD_ELEM_ID``), the progress and
#: the action bar by the classes it gives them. Everything between the two
#: prompt boxes stays with them - the wizard's variables.
STUDIO_PROMPT_IDS = ("wangp-prompt-advanced", "wangp-prompt-wizard")
STUDIO_PROGRESS_CLASS = "wangp-progress-container"
STUDIO_ACTIONS_CLASS = "wangp-settings-actions"
#: On every element the studio kept and arranged, naming which part it is.
STUDIO_ATTRIBUTE = "data-minipaint-studio"
#: The prompt column's share of the row, as a fraction: where it starts, and
#: how far the divider may take it. A dragged share is this browser's, kept
#: under STUDIO_SPLIT_KEY (the WanGP page is on Forge's origin, so it is the
#: same storage the Forge page has) - a convenience, never state.
STUDIO_SPLIT = 0.4
STUDIO_SPLIT_MIN = 0.2
STUDIO_SPLIT_MAX = 0.75
STUDIO_SPLIT_KEY = "minipaint-wangp:studio-split"
#: Narrower than this - a phone's page, not a tablet's or a folded-out
#: phone's at a larger zoom - the two columns stack: the prompt, then
#: Generate, the progress and the gallery. Wider, each column keeps at least
#: its own minimum, the prompt's and the gallery's.
STUDIO_STACK_BELOW_PX = 520
STUDIO_PROMPT_MIN_WIDTH_PX = 200
STUDIO_GALLERY_MIN_WIDTH_PX = 280
#: The prompt box is never drawn shorter than this; stacked, it is this share
#: of the window's height.
STUDIO_PROMPT_MIN_PX = 96
STUDIO_PROMPT_STACKED_SHARE = 0.3
#: The custom property on the form's row that the studio's stylesheet sets the
#: prompt box's height from: a rule, so that Gradio's own sizing of the box as
#: it is typed in (an inline height, not important) cannot undo it.
STUDIO_PROMPT_HEIGHT_PROPERTY = "--minipaint-studio-prompt-height"
#: The smallest the gallery is drawn, and what it leaves under itself.
STUDIO_GALLERY_MIN_PX = 240
STUDIO_GALLERY_MARGIN_PX = 12

#: The studio's own room (bridge 1.20.0): what else of WanGP's form it keeps,
#: each found by what WanGP or a plugin names it. The first and last frames
#: and the references are WanGP's image galleries (``AdvancedMediaGallery``,
#: shared/gradio/gallery.py), in the blocks before the prompt that hold one -
#: the image prompt column's two galleries the first and last frames, in that
#: order, any other the references; the size, the frames and the steps run
#: from the block holding the resolution picker to Advanced Mode's tabs, its
#: switch left out; the LoRAs are the tab that holds the LoRA browser
#: (Wan2GP_lora) or, without it, WanGP's LoRA multipliers box (wgp.py gives it
#: ``wangp-<tab>-lora-multipliers``), shown whether or not Advanced Mode is
#: on; the queue is the block holding WanGP's queue (``queue_html_container``)
#: and the Queue History the block Wan2GP_lora classes for it. Both are
#: collapsible: they are WanGP's and the plugin's own accordions.
STUDIO_MEDIA_CLASS = "adv-media-gallery"
STUDIO_SIZES_CLASS = "resolution-picker-row"
STUDIO_TOOLS_CLASS = "wangp-settings-tools"
STUDIO_LORA_HOST_CLASS = "wgp-lora-browser-host"
STUDIO_LORA_MULTIPLIERS_SUFFIX = "-lora-multipliers"
STUDIO_QUEUE_ID = "queue_html_container"
STUDIO_HISTORY_CLASS = "wgp-queue-history"
#: The room the Forge Assistant's conversation is drawn in, under the prompt:
#: never shorter than this, and as tall as the window leaves under the prompt.
#: The prompt box beside it is this share of the window, inside its bounds.
STUDIO_CHAT_MIN_PX = 320
STUDIO_PROMPT_SHARE = 0.22
STUDIO_PROMPT_MAX_PX = 400
#: Narrower than STUDIO_STACK_BELOW_PX the studio is a page at a time, from a
#: bar of its own: the conversation, the prompt and what it is set with, and
#: the gallery with the queues - the progress and Generate on every page. The
#: page is this browser's, kept under STUDIO_PAGE_KEY; on ``<html>`` as
#: STUDIO_PAGE_ATTRIBUTE while the studio is a page at a time.
STUDIO_PAGES = ("chat", "prompt", "watch")
STUDIO_PAGE_LABELS = ("Chat", "Prompt", "Watch")
STUDIO_PAGE_KEY = "minipaint-wangp:studio-page"
STUDIO_PAGE_ATTRIBUTE = "data-minipaint-studio-page"

#: What ``.then(js=...)`` runs with the acknowledgement textbox's value. It
#: names one method on one object and swallows its own failures, so a bridge
#: that is not present cannot turn into a console error on every event.
DELIVER_JS = "(ack) => { try { if (window.__minipaintBridge) { window.__minipaintBridge.deliver(ack); } } catch (error) {} }"


def configuration(theme_css: str = "") -> dict:
    """Everything the script needs that Python already knows."""
    return {
        "protocol": protocol.PROTOCOL,
        "types": {
            "hello": protocol.HELLO,
            "ready": protocol.READY,
            "getReceivers": protocol.GET_RECEIVERS,
            "receivers": protocol.RECEIVERS,
            "receiveImage": protocol.RECEIVE_IMAGE,
            "receiveResult": protocol.RECEIVE_RESULT,
            "focusReceiver": protocol.FOCUS_RECEIVER,
            "themeState": protocol.THEME_STATE,
            "layoutState": protocol.LAYOUT_STATE,
            "layoutResult": protocol.LAYOUT_RESULT,
            "queueRequest": protocol.QUEUE_REQUEST,
            "queueResult": protocol.QUEUE_RESULT,
            "queueConfirm": protocol.QUEUE_CONFIRM,
            "queueStatus": protocol.QUEUE_STATUS,
            "queueTrack": protocol.QUEUE_TRACK,
            "queueTracked": protocol.QUEUE_TRACKED,
            "formFlush": protocol.FORM_FLUSH,
            "formFlushed": protocol.FORM_FLUSHED,
            "ping": protocol.PING,
            "pong": protocol.PONG,
            "formChanged": protocol.FORM_CHANGED,
            "promptRequest": protocol.PROMPT_REQUEST,
            "promptResult": protocol.PROMPT_RESULT,
            "settingsRequest": protocol.SETTINGS_REQUEST,
            "settingsResult": protocol.SETTINGS_RESULT,
        },
        "inbound": sorted(protocol.TO_BRIDGE),
        "receiverIds": list(protocol.RECEIVER_IDS),
        "maxEnvelopeBytes": protocol.MAX_ENVELOPE_BYTES,
        # The queue request's own bounds, checked before the click so a
        # request the page cannot carry is refused with a code at once.
        "promptMaxChars": protocol.PROMPT_MAX_CHARS,
        "maxQueueReferences": protocol.MAX_QUEUE_REFERENCES,
        "startModes": list(protocol.START_MODES),
        "maxTrackedRequests": protocol.MAX_TRACKED_REQUESTS,
        "modelTypePattern": protocol.MODEL_TYPE_RE.pattern.replace("\\A", "^").replace("\\Z", "$"),
        # Classes, not ids: WanGP builds its form twice and the bridge places
        # one set of controls in each, so the script looks for "the set that
        # is on screen" rather than for one element.
        "columnClass": bridge_ui.COLUMN_CLASS,
        "requestClass": bridge_ui.REQUEST_CLASS,
        "ackClass": bridge_ui.ACK_CLASS,
        "triggerClass": bridge_ui.TRIGGER_CLASS,
        "triggerAttempts": TRIGGER_ATTEMPTS,
        "triggerRetryMs": TRIGGER_RETRY_MS,
        "ackPollMs": ACK_POLL_MS,
        "frameFallbackMs": FRAME_FALLBACK_MS,
        "idleFrameFallbackMs": IDLE_FRAME_FALLBACK_MS,
        "formChangeThrottleMs": FORM_CHANGE_THROTTLE_MS,
        # Longer than the parent will wait, so in the ordinary case the parent
        # reports the timeout and this only ever unwedges the queue behind it.
        "roundTripMs": protocol.RECEIVE_TIMEOUT_MS + 5000,
        "themeCss": str(theme_css or ""),
        # The compact layout (bridge 1.11.0). See CHROME_ANCHOR_ID.
        "chromeAnchorId": CHROME_ANCHOR_ID,
        "layoutAttribute": LAYOUT_ATTRIBUTE,
        "chromeAttribute": CHROME_ATTRIBUTE,
        # The studio layout (bridge 1.15.0). See STUDIO_PROMPT_IDS.
        "studioPromptIds": list(STUDIO_PROMPT_IDS),
        "studioProgressClass": STUDIO_PROGRESS_CLASS,
        "studioActionsClass": STUDIO_ACTIONS_CLASS,
        "studioAttribute": STUDIO_ATTRIBUTE,
        "studioSplit": STUDIO_SPLIT,
        "studioSplitMin": STUDIO_SPLIT_MIN,
        "studioSplitMax": STUDIO_SPLIT_MAX,
        "studioSplitKey": STUDIO_SPLIT_KEY,
        "studioStackBelowPx": STUDIO_STACK_BELOW_PX,
        "studioPromptMinWidthPx": STUDIO_PROMPT_MIN_WIDTH_PX,
        "studioGalleryMinWidthPx": STUDIO_GALLERY_MIN_WIDTH_PX,
        "studioPromptMinPx": STUDIO_PROMPT_MIN_PX,
        "studioPromptStackedShare": STUDIO_PROMPT_STACKED_SHARE,
        "studioPromptHeightProperty": STUDIO_PROMPT_HEIGHT_PROPERTY,
        "studioGalleryMinPx": STUDIO_GALLERY_MIN_PX,
        "studioGalleryMarginPx": STUDIO_GALLERY_MARGIN_PX,
        # The studio's own room (bridge 1.20.0). See STUDIO_MEDIA_CLASS.
        "studioMediaClass": STUDIO_MEDIA_CLASS,
        "studioSizesClass": STUDIO_SIZES_CLASS,
        "studioToolsClass": STUDIO_TOOLS_CLASS,
        "studioLoraHostClass": STUDIO_LORA_HOST_CLASS,
        "studioLoraMultipliersSuffix": STUDIO_LORA_MULTIPLIERS_SUFFIX,
        "studioQueueId": STUDIO_QUEUE_ID,
        "studioHistoryClass": STUDIO_HISTORY_CLASS,
        "studioChatMinPx": STUDIO_CHAT_MIN_PX,
        "studioPromptShare": STUDIO_PROMPT_SHARE,
        "studioPromptMaxPx": STUDIO_PROMPT_MAX_PX,
        "studioPages": list(STUDIO_PAGES),
        "studioPageLabels": list(STUDIO_PAGE_LABELS),
        "studioPageKey": STUDIO_PAGE_KEY,
        "studioPageAttribute": STUDIO_PAGE_ATTRIBUTE,
        # THEME_STATE's vocabulary, so the script applies a theme exactly as
        # protocol.normalize_theme would: the modes, the skins, the palette's
        # slots and the one shape a colour may have.
        "themeModes": list(protocol.THEME_MODES),
        "themeSkins": list(protocol.THEME_SKINS),
        "skinHost": protocol.SKIN_HOST,
        "skinBridge": protocol.SKIN_BRIDGE,
        "skinOff": protocol.SKIN_OFF,
        "paletteSlots": list(protocol.PALETTE_SLOTS),
        "colourPattern": protocol.COLOUR_RE.pattern.replace("\\A", "^").replace("\\Z", "$"),
        # The typeface (bridge 1.10.0): what a font list and a face may be.
        "fontListPattern": protocol.FONT_LIST_RE.pattern.replace("\\A", "^").replace("\\Z", "$"),
        "fontFacePattern": protocol.FONT_FACE_RE.pattern.replace("\\A", "^").replace("\\Z", "$"),
        "fontUrlPattern": protocol.FONT_URL_RE.pattern,
        "maxFontFaces": protocol.MAX_FONT_FACES,
        "maxFontBytes": protocol.MAX_FONT_BYTES,
    }


def document_script(theme_css: str = "", config: typing.Optional[dict] = None) -> str:
    """The whole script, ready for ``add_custom_js``."""
    payload = json.dumps(config if config is not None else configuration(theme_css), sort_keys=True)
    return _SCRIPT.replace("__MINIPAINT_FRAME_WRAPPER__", _FRAME_WRAPPER).replace("__MINIPAINT_BRIDGE_CONFIG__", payload)


def head_options() -> dict:
    """What the head copy of the frame timer needs: the two delays."""
    return {"frameFallbackMs": FRAME_FALLBACK_MS, "idleFrameFallbackMs": IDLE_FRAME_FALLBACK_MS}


def head_script(options: typing.Optional[dict] = None) -> str:
    """The frame timer alone, for the page head - see ``page_head``.

    It runs before Gradio's modules, so it must not need anything the page
    script needs: no protocol, no controls, no parent. It installs the same
    wrapper the page script would, and leaves ``window.__minipaintFrames`` for
    the page script to find, so the timer is installed exactly once.
    """
    payload = json.dumps(options if options is not None else head_options(), sort_keys=True)
    return _HEAD_SCRIPT.replace("__MINIPAINT_FRAME_WRAPPER__", _FRAME_WRAPPER).replace("__MINIPAINT_FRAME_OPTIONS__", payload)


# The wrapper itself, shared by both scripts so that there is one of it.
# Every frame requested through it is also given a timer - a short one while
# a bridge request is in flight, a longer one otherwise - and whichever fires
# first runs the callback and cancels the other. A rendered page's own frame
# arrives in a sixtieth of a second and always wins, so its rendering is
# untouched; a hidden page's timer keeps Gradio's flush and dispatch moving.
# Installed on top of whatever requestAnimationFrame is at that moment -
# WanGP's focus patch wraps the native one in the head too, and either order
# works. The handle it leaves on the window says where it was installed and
# counts the frames that ran by timer, for the failure details.
_FRAME_WRAPPER = r"""
  function installFrames(window, options, where) {
    if (window.__minipaintFrames) { return window.__minipaintFrames; }
    var previousRequestFrame = window.requestAnimationFrame;
    var previousCancelFrame = window.cancelAnimationFrame;
    if (typeof previousRequestFrame !== "function" || typeof previousCancelFrame !== "function") { return null; }
    var FRAME_ID_BASE = 1073741824;
    var frames = Object.create(null);
    var nextFrame = 1;
    var handle = {
      installed: where,
      busy: false,
      timedFrames: 0,
      nativeFrames: 0,
      frameFallbackMs: options.frameFallbackMs,
      idleFrameFallbackMs: options.idleFrameFallbackMs
    };

    function requestFrame(callback) {
      if (typeof callback !== "function") { return previousRequestFrame.call(window, callback); }
      var id = FRAME_ID_BASE + (nextFrame++);
      var entry = { native: 0, timer: 0, done: false };
      frames[id] = entry;
      var run = function (now, byTimer) {
        if (entry.done) { return; }
        entry.done = true;
        delete frames[id];
        if (entry.timer) { window.clearTimeout(entry.timer); entry.timer = 0; }
        if (byTimer) {
          handle.timedFrames += 1;
          if (entry.native) { try { previousCancelFrame.call(window, entry.native); } catch (error) {} }
        } else {
          handle.nativeFrames += 1;
        }
        entry.native = 0;
        callback(typeof now === "number" ? now : (window.performance && window.performance.now ? window.performance.now() : Date.now()));
      };
      try {
        entry.native = previousRequestFrame.call(window, function (now) { entry.native = 0; run(now, false); });
      } catch (error) {
        entry.native = 0;
      }
      entry.timer = window.setTimeout(function () { entry.timer = 0; run(undefined, true); },
        handle.busy ? handle.frameFallbackMs : handle.idleFrameFallbackMs);
      return id;
    }

    function cancelFrame(id) {
      var entry = frames[id];
      if (!entry) { return previousCancelFrame.call(window, id); }
      entry.done = true;
      delete frames[id];
      if (entry.timer) { window.clearTimeout(entry.timer); entry.timer = 0; }
      if (entry.native) { try { previousCancelFrame.call(window, entry.native); } catch (error) {} }
      return undefined;
    }

    try {
      window.requestAnimationFrame = requestFrame;
      window.cancelAnimationFrame = cancelFrame;
    } catch (error) {
      // A page that will not let its frame functions be replaced keeps them;
      // the bridge then works exactly as it did, on a rendered page only.
      return null;
    }
    window.__minipaintFrames = handle;
    return handle;
  }
"""


_HEAD_SCRIPT = r"""
(function () {
  "use strict";
  if (typeof window === "undefined" || window.__minipaintFrames) { return; }
__MINIPAINT_FRAME_WRAPPER__
  try { installFrames(window, __MINIPAINT_FRAME_OPTIONS__, "head"); } catch (error) {}
})();
"""


_SCRIPT = r"""
(function () {
  "use strict";

  if (window.__minipaintBridge) { return; }

  var CONFIG = __MINIPAINT_BRIDGE_CONFIG__;

  // The iframe is served from the Forge origin through /wan2gp/, so this page's
  // own origin *is* the expected peer origin. It is read once and never
  // recomputed, and it is what every outbound postMessage targets: "*" would
  // hand every message to whatever happens to be framing us.
  var ORIGIN = window.location.origin;

  var HEX32 = /^[0-9a-f]{32}$/;
  var TOKEN = /^[A-Za-z0-9._:-]{1,64}$/;
  // One solid colour, as protocol.py spells it: what a palette slot may hold.
  var COLOUR = new RegExp(CONFIG.colourPattern);
  var FONT_LIST = new RegExp(CONFIG.fontListPattern);
  var FONT_FACE = new RegExp(CONFIG.fontFacePattern);
  var FONT_URL = new RegExp(CONFIG.fontUrlPattern, "g");

  var channelId = "";
  var focusable = Object.create(null);
  var pending = [];
  var busy = false;
  var inFlight = null;
  var watchdog = 0;
  var attempts = 0;
  var timer = 0;
  // The request in flight, as the operator would want it described: when it
  // was clicked, in which set of controls, and what the acknowledgement box
  // held before - so a failure can say more than "nothing came back".
  var flight = null;
  var poll = 0;
  // Whether the parent asked, in its hello, to be told when somebody touches
  // the form - and the throttle's own bookkeeping. See formTouched.
  var watchForm = false;
  var changeTimer = 0;
  var changeSent = 0;
  var changeTouches = 0;
  var changeSeq = 0;
  // The compact layout: what the parent last asked for ("whole", "compact" or
  // "studio"), the elements taken out with the inline display each had
  // before, and the bounded retry for a page that has not rendered its form
  // yet. See layout. The request the answer goes back under, and what was
  // last answered, so a retry that changes nothing says nothing.
  var layoutWanted = "whole";
  var layoutHidden = [];
  var layoutAttempts = 0;
  var layoutTimer = 0;
  var layoutRequest = "";
  // The studio (bridge 1.15.0): every inline declaration it wrote, with what
  // was there before, in the order written; the elements it marked; its own
  // divider; and what it listens to while arranged. See arrangeStudio.
  var studio = null;
  var studioHeld = [];
  var studioMarked = [];
  // The conversation's room (bridge 1.20.0): made once, and kept aside while
  // no studio shows it, so that what the Forge Assistant drew in it is there
  // again in the next one.
  var studioSlot = null;

  function log(message) {
    try { if (typeof console !== "undefined" && console.debug) { console.debug("[minipaint bridge] " + message); } }
    catch (error) {}
  }

  // -- animation frames, with a timer behind each ------------------------------
  //
  // Gradio's Blocks schedules every event trigger inside requestAnimationFrame
  // (for each dependency: requestAnimationFrame(() => wait_then_trigger(...))),
  // and that trigger first waits for Gradio's pending component-update flush
  // to finish - a flush that is itself scheduled inside requestAnimationFrame,
  // through a reference Gradio's core captured when its module loaded. Some
  // engines give no animation frames at all to a document that is not being
  // rendered, and this page is not rendered whenever the Forge tab holding
  // its iframe is not the one on screen - which is precisely when Mini
  // Paint's Send menu asks it what it can take. A flush left pending while
  // the page was hidden then never runs, and every click afterwards waits
  // behind it until the WanGP tab is opened again, long after anyone stopped
  // waiting; nothing reaches the server meanwhile, so nothing is logged there
  // either.
  //
  // So every frame requested in this page is also given a timer, and the
  // wrapper that does it is installed in the page head, before Gradio's
  // modules load, so that the captured reference is the wrapper itself. This
  // script only installs it late - after the app has mounted, where the
  // flush is out of reach - when the head copy is missing, and its failure
  // details say which of the two it found.
__MINIPAINT_FRAME_WRAPPER__
  var framesHandle = null;
  try {
    framesHandle = installFrames(window, { frameFallbackMs: CONFIG.frameFallbackMs, idleFrameFallbackMs: CONFIG.idleFrameFallbackMs }, "late");
  } catch (error) {
    framesHandle = null;
  }
  var timerWhere = framesHandle
    ? (framesHandle.installed === "head" ? "frame timer in the page head" : "frame timer installed late - Gradio's own flush is not covered")
    : "no frame timer - the page kept its own frame functions";
  log(timerWhere);

  function setBusy(value) {
    busy = !!value;
    if (framesHandle) { framesHandle.busy = busy; }
  }

  function timedFrames() { return framesHandle ? framesHandle.timedFrames : 0; }

  function framesNote(record) {
    return (timedFrames() - (record ? record.timedFramesBefore : 0)) + " frame(s) run by timer; " + timerWhere;
  }

  var encoder = (typeof TextEncoder !== "undefined") ? new TextEncoder() : null;

  function byteLength(text) {
    try { return encoder ? encoder.encode(text).length : String(text).length; }
    catch (error) { return String(text).length; }
  }

  function isHex32(value) { return typeof value === "string" && HEX32.test(value); }
  function isToken(value) { return typeof value === "string" && TOKEN.test(value); }

  function element(id) {
    try { return document.getElementById(id); } catch (error) { return null; }
  }

  // -- finding our own controls -------------------------------------------------
  //
  // WanGP builds its generator form twice - once for the Media Generator tab
  // and once for the hidden Edit tab - and the bridge places one set of
  // controls in each, so nothing here is looked up by id. The live set is the
  // one whose surroundings are displayed: the Edit tab's copy is wired to the
  // Edit form's values, which are not the ones on screen. The set's own column
  // is hidden by design, so the walk starts above it.

  function columns() {
    try { return Array.prototype.slice.call(document.getElementsByClassName(CONFIG.columnClass)); }
    catch (error) { return []; }
  }

  // An element the layout took out of the page (CHROME_ATTRIBUTE) is not a
  // reason a set is not the live one: the studio hides the column WanGP put
  // the bridge's controls in, and that is still the form on screen.
  function surroundingsDisplayed(column) {
    var node = column.parentElement;
    while (node && node !== document.body) {
      try {
        if (!node.hasAttribute(CONFIG.chromeAttribute) && window.getComputedStyle(node).display === "none") { return false; }
      }
      catch (error) { return true; }
      node = node.parentElement;
    }
    return true;
  }

  function liveColumn() {
    var found = columns();
    for (var index = 0; index < found.length; index += 1) {
      if (surroundingsDisplayed(found[index])) { return found[index]; }
    }
    // Every set is inside something hidden - a form whose image row is folded
    // away for the current model, say. The first one built is the Media
    // Generator's, and that is the form the user is looking at.
    return found.length ? found[0] : null;
  }

  function controlIn(column, className) {
    if (!column) { return null; }
    try { return column.querySelector("." + className); } catch (error) { return null; }
  }

  function fieldIn(column, className) {
    var host = controlIn(column, className);
    if (!host) { return null; }
    if (host.tagName === "TEXTAREA" || host.tagName === "INPUT") { return host; }
    return host.querySelector("textarea, input");
  }

  function buttonIn(column, className) {
    var host = controlIn(column, className);
    if (!host) { return null; }
    if (host.tagName === "BUTTON") { return host; }
    return host.querySelector("button");
  }

  // -- outbound ---------------------------------------------------------------

  function post(kind, requestId, payload) {
    if (!channelId) { return; }
    var envelope = {
      protocol: CONFIG.protocol,
      type: kind,
      channel_id: channelId,
      request_id: String(requestId || ""),
      payload: payload || {}
    };
    try { window.parent.postMessage(envelope, ORIGIN); } catch (error) {}
  }

  // -- the Gradio round trip ---------------------------------------------------

  function submit(request) {
    pending.push(request);
    attempts = 0;
    log(request.op + ": queued (" + pending.length + " waiting, the page is " + (busy ? "busy with a request" : "idle") + ")");
    pump();
  }

  function pump() {
    if (busy || !pending.length) { return; }

    var column = liveColumn();
    var box = fieldIn(column, CONFIG.requestClass);
    var button = buttonIn(column, CONFIG.triggerClass);
    if (!box || !button) {
      // The bridge components have not rendered yet. Bounded retries, then the
      // waiting requests are failed rather than kept forever: a Send that
      // silently never happens is worse than one that says it could not.
      if (attempts >= CONFIG.triggerAttempts) {
        var missing = "the bridge controls were not found on this page after " + attempts + " attempts ("
          + columns().length + " column(s) present)";
        log(missing);
        abandon("IFRAME_NOT_READY", missing);
        return;
      }
      attempts += 1;
      if (!timer) { timer = window.setTimeout(function () { timer = 0; pump(); }, CONFIG.triggerRetryMs); }
      return;
    }

    var next = pending.shift();
    setBusy(true);
    inFlight = next;
    var ackField = fieldIn(column, CONFIG.ackClass);
    flight = {
      request: next,
      clickedAt: Date.now(),
      set: (column && column.id) || "(no id)",
      ackBefore: ackField ? String(ackField.value || "") : "",
      timedFramesBefore: timedFrames()
    };
    // Nothing else clears ``busy``. If the Gradio round trip never lands - the
    // server errored, the queue dropped it, WanGP restarted underneath us -
    // then without this every later request would find the queue busy and
    // return without doing anything, and the bridge in this page would be
    // wedged until somebody reloaded it. The parent has its own, shorter,
    // timeout, so in the ordinary case this only tidies up behind it.
    if (watchdog) { window.clearTimeout(watchdog); }
    watchdog = window.setTimeout(function () {
      watchdog = 0;
      if (!busy) { return; }
      setBusy(false);
      var stranded = inFlight;
      var record = flight;
      inFlight = null;
      flight = null;
      stopPoll();
      if (stranded) {
        var detail = "no acknowledgement " + (record ? (Date.now() - record.clickedAt) : 0) + " ms after the click on "
          + (record ? record.set : "(no set)") + " - the Gradio event never completed, or its result never reached this page"
          + " (" + framesNote(record) + ")";
        log(stranded.op + ": " + detail);
        answer(stranded, { ok: false, code: "RECEIVER_QUERY_TIMEOUT", detail: detail });
      }
      pump();
    }, CONFIG.roundTripMs);
    try {
      box.value = JSON.stringify(next);
      // Gradio binds to the input event; assigning .value alone leaves the
      // server holding the previous string. This is the bridge's own textbox,
      // not a WanGP control - nothing about the receiver is being set here,
      // and the receiver value itself is only ever returned by the callback.
      box.dispatchEvent(new Event("input", { bubbles: true }));
      button.click();
      log(next.op + ": clicked on " + flight.set);
      startPoll(ackField);
    } catch (error) {
      setBusy(false);
      inFlight = null;
      flight = null;
      stopPoll();
      if (watchdog) { window.clearTimeout(watchdog); watchdog = 0; }
      answer(next, { ok: false, code: "INTERNAL_ERROR", detail: "the click could not be dispatched: " + String(error && error.message || error).slice(0, 120) });
    }
  }

  // The acknowledgement arrives through Gradio's own ``.then(js=...)`` on the
  // event, and that is the mechanism that has to be right. This is the second
  // route for the case where the event completed and wrote the box but the
  // chained call never ran: the box is read while a request is in flight, and
  // a value that changed and names this request is delivered the same way.
  // Bounded by the watchdog, never runs while nothing is in flight.

  function startPoll(ackField) {
    stopPoll();
    if (!ackField) { return; }
    poll = window.setInterval(function () {
      if (!busy || !flight) { stopPoll(); return; }
      var now = String(ackField.value || "");
      if (!now || now === flight.ackBefore) { return; }
      var seen = null;
      try { seen = JSON.parse(now); } catch (error) { seen = null; }
      if (!seen || seen.request_id !== flight.request.request_id) { return; }
      log(flight.request.op + ": acknowledgement read from the box (the chained call had not delivered it)");
      deliver(now);
    }, CONFIG.ackPollMs);
  }

  function stopPoll() {
    if (poll) { window.clearInterval(poll); poll = 0; }
  }

  function abandon(code, detail) {
    var waiting = pending.slice();
    pending.length = 0;
    for (var index = 0; index < waiting.length; index += 1) {
      answer(waiting[index], { ok: false, code: code, detail: detail || "" });
    }
  }

  function replyType(operation) {
    if (operation === "hello") { return CONFIG.types.ready; }
    if (operation === "receivers") { return CONFIG.types.receivers; }
    if (operation === "receive") { return CONFIG.types.receiveResult; }
    if (operation === "queue") { return CONFIG.types.queueResult; }
    if (operation === "confirm") { return CONFIG.types.queueStatus; }
    if (operation === "track") { return CONFIG.types.queueTracked; }
    if (operation === "flush") { return CONFIG.types.formFlushed; }
    if (operation === "prompt") { return CONFIG.types.promptResult; }
    if (operation === "settings") { return CONFIG.types.settingsResult; }
    return "";
  }

  // A queue answer names the public request id - which is also WanGP's
  // client id for the task - under ``request_id`` in its payload, as the
  // contract says; the envelope keeps the correlation id of the message
  // that asked. The plugin's acknowledgement carries the public id as
  // ``queue_request_id`` so the two never share a key inside the box.
  function publicPayload(payload) {
    if (!payload || typeof payload !== "object" || typeof payload.queue_request_id !== "string") { return payload; }
    var out = {};
    for (var key in payload) { if (Object.prototype.hasOwnProperty.call(payload, key) && key !== "queue_request_id") { out[key] = payload[key]; } }
    out.request_id = payload.queue_request_id;
    return out;
  }

  function answer(request, payload) {
    var kind = replyType(request && request.op);
    if (!kind) { return; }
    if (request.queue && typeof request.queue.request_id === "string" && payload && typeof payload === "object") {
      payload = Object.assign({ request_id: request.queue.request_id, admission: "refused" }, payload);
      payload.request_id = request.queue.request_id;
    }
    post(kind, request.request_id, payload);
  }

  function remember(payload) {
    focusable = Object.create(null);
    var list = (payload && payload.receivers) || [];
    for (var index = 0; index < list.length; index += 1) {
      var hint = list[index] && list[index].focus_hint;
      if (typeof hint === "string" && hint) { focusable[hint] = true; }
    }
  }

  function deliver(raw) {
    setBusy(false);
    inFlight = null;
    var record = flight;
    flight = null;
    stopPoll();
    if (watchdog) { window.clearTimeout(watchdog); watchdog = 0; }
    if (record) {
      log(record.request.op + ": acknowledged after " + (Date.now() - record.clickedAt) + " ms (" + framesNote(record) + ")");
    }
    var payload = null;
    try { payload = JSON.parse(String(raw || "")); } catch (error) { payload = null; }

    if (payload && typeof payload === "object") {
      if (isHex32(payload.channel_id) && payload.channel_id !== channelId) {
        // An acknowledgement for a channel this page is no longer bound to.
        // The parent reloaded the iframe or bound a new one; the old answer is
        // about a session that no longer exists.
        payload = null;
      }
    }

    if (!payload) {
      pump();
      return;
    }

    if (payload.op === "receivers" || payload.op === "hello") { remember(payload); }

    var kind = replyType(payload.op);
    if (kind) { post(kind, payload.request_id, publicPayload(payload)); }
    pump();
  }

  // -- inbound ----------------------------------------------------------------

  function readable(event) {
    if (event.origin !== ORIGIN) { return null; }
    if (event.source !== window.parent) { return null; }

    var message = event.data;
    if (!message || typeof message !== "object" || Array.isArray(message)) { return null; }

    var raw;
    try { raw = JSON.stringify(message); } catch (error) { return null; }
    if (!raw || byteLength(raw) >= CONFIG.maxEnvelopeBytes) { return null; }

    if (message.protocol !== CONFIG.protocol) { return null; }
    if (CONFIG.inbound.indexOf(message.type) === -1) { return null; }
    if (!isHex32(message.channel_id)) { return null; }
    if (!isToken(message.request_id)) { return null; }

    var payload = message.payload;
    if (payload === undefined || payload === null) { payload = {}; }
    if (typeof payload !== "object" || Array.isArray(payload)) { return null; }
    message.payload = payload;
    return message;
  }

  // Why a queue request cannot be carried, as [code, detail], or null. The
  // same rules the plugin applies again server-side; here they save a round
  // trip and make the refusal arrive at once.
  function queueProblem(asked) {
    if (!asked || typeof asked !== "object") { return ["REQUEST_INVALID", "no payload"]; }
    if (!isHex32(asked.request_id)) { return ["REQUEST_INVALID", "the request id is not 32 lowercase hex characters"]; }
    if (asked.prompt !== undefined && asked.prompt !== null) {
      if (typeof asked.prompt !== "string") { return ["REQUEST_INVALID", "the prompt is not text"]; }
      if (asked.prompt.length > CONFIG.promptMaxChars) { return ["PROMPT_TOO_LONG", "the prompt is over " + CONFIG.promptMaxChars + " characters"]; }
    }
    var names = ["start_handoff_id", "end_handoff_id"];
    for (var index = 0; index < names.length; index += 1) {
      var value = asked[names[index]];
      if (value !== undefined && value !== null && value !== "" && !isHex32(value)) {
        return ["REQUEST_INVALID", names[index] + " is not a handoff id"];
      }
    }
    var refs = asked.reference_handoff_ids;
    if (refs !== undefined && refs !== null) {
      if (!Array.isArray(refs)) { return ["REQUEST_INVALID", "reference_handoff_ids is not a list"]; }
      if (refs.length > CONFIG.maxQueueReferences) { return ["REQUEST_INVALID", "more than " + CONFIG.maxQueueReferences + " reference images"]; }
      for (var at = 0; at < refs.length; at += 1) {
        if (!isHex32(refs[at])) { return ["REQUEST_INVALID", "a reference id is not a handoff id"]; }
      }
    }
    if (asked.start !== undefined && asked.start !== null && asked.start !== "" && CONFIG.startModes.indexOf(asked.start) === -1) {
      return ["REQUEST_INVALID", "start is not auto or never"];
    }
    if (asked.model_type !== undefined && asked.model_type !== null && asked.model_type !== ""
        && !(typeof asked.model_type === "string" && new RegExp(CONFIG.modelTypePattern).test(asked.model_type))) {
      return ["REQUEST_INVALID", "model_type is not a model type"];
    }
    return null;
  }

  function onMessage(event) {
    var message = readable(event);
    if (!message) { return; }

    if (message.type === CONFIG.types.hello) {
      // A hello rebinds the page. Whatever the previous binding believed about
      // receivers belonged to a parent that is no longer talking to us.
      channelId = message.channel_id;
      focusable = Object.create(null);
      pending.length = 0;
      setBusy(false);
      // Asked for by name, so a parent that would not know the notice never
      // gets one and never has to drop it.
      watchForm = !!(message.payload && message.payload.watch_form === true);
      changeTouches = 0;
      if (changeTimer) { window.clearTimeout(changeTimer); changeTimer = 0; }
      submit({ op: "hello", request_id: message.request_id, channel_id: channelId });
      return;
    }

    if (!channelId || message.channel_id !== channelId) {
      // Another page's channel, or a parent that has not said hello yet. Not
      // answered - a reply to a stranger is information - but said in the
      // console, because a send that vanishes here looks exactly like one
      // that was never made.
      log("dropped " + message.type + ": channel " + message.channel_id.slice(0, 8) + ", this page is bound to "
        + (channelId ? channelId.slice(0, 8) : "no channel yet"));
      return;
    }

    if (message.type === CONFIG.types.ping) {
      // On the spot, and never through submit(): the heartbeat asks whether
      // this document is here and running, and a Gradio round trip would
      // answer a different question - one a generation can hold up for
      // minutes without anything being wrong.
      pong(message.request_id);
      return;
    }

    if (message.type === CONFIG.types.getReceivers) {
      submit({ op: "receivers", request_id: message.request_id, channel_id: channelId });
      return;
    }

    if (message.type === CONFIG.types.receiveImage) {
      var wanted = message.payload;
      // A request this page cannot act on is refused with a code, so the
      // parent learns at once rather than after its timeout. The parent is
      // already bound to this channel, so it is not a stranger.
      var refusal = null;
      if (!isHex32(wanted.handoff_id)) {
        refusal = ["HANDOFF_INVALID_ID", "the handoff id is not 32 lowercase hex characters"];
      } else if (CONFIG.receiverIds.indexOf(wanted.receiver_id) === -1) {
        refusal = ["UNKNOWN_RECEIVER", "no receiver named " + String(wanted.receiver_id).slice(0, 40)];
      } else if (typeof wanted.state_revision !== "string" || !wanted.state_revision) {
        refusal = ["STALE_RECEIVER_STATE", "the request carried no state revision"];
      }
      if (refusal) {
        log("receive: refused before the click - " + refusal[0] + " (" + refusal[1] + ")");
        post(CONFIG.types.receiveResult, message.request_id, { ok: false, code: refusal[0], detail: refusal[1] });
        return;
      }
      submit({
        op: "receive",
        request_id: message.request_id,
        channel_id: channelId,
        handoff_id: wanted.handoff_id,
        receiver_id: wanted.receiver_id,
        state_revision: wanted.state_revision,
        bridge_session: isToken(wanted.bridge_session) ? wanted.bridge_session : "",
        source: (wanted.source && typeof wanted.source === "object" && !Array.isArray(wanted.source)) ? wanted.source : {}
      });
      return;
    }

    if (message.type === CONFIG.types.queueRequest) {
      var asked = message.payload;
      // Section 12.1's whitelist, checked before the click. Anything not
      // listed is dropped here; anything malformed is refused with a code.
      var problem = queueProblem(asked);
      if (problem) {
        log("queue: refused before the click - " + problem[0] + " (" + problem[1] + ")");
        post(CONFIG.types.queueResult, message.request_id, {
          ok: false, code: problem[0], detail: problem[1], admission: "refused",
          request_id: isHex32(asked.request_id) ? asked.request_id : ""
        });
        return;
      }
      var queue = { request_id: asked.request_id };
      if (typeof asked.prompt === "string") { queue.prompt = asked.prompt; }
      if (isHex32(asked.start_handoff_id)) { queue.start_handoff_id = asked.start_handoff_id; }
      if (isHex32(asked.end_handoff_id)) { queue.end_handoff_id = asked.end_handoff_id; }
      if (Array.isArray(asked.reference_handoff_ids) && asked.reference_handoff_ids.length) {
        queue.reference_handoff_ids = asked.reference_handoff_ids.slice();
      }
      if (typeof asked.model_type === "string" && asked.model_type) { queue.model_type = asked.model_type; }
      queue.bridge_session = isToken(asked.bridge_session) ? asked.bridge_session : "";
      submit({ op: "queue", request_id: message.request_id, channel_id: channelId, queue: queue });
      return;
    }

    if (message.type === CONFIG.types.queueTrack) {
      // Protocol 5: one to maxTrackedRequests request ids, each a 32-hex id.
      var wantedIds = message.payload && message.payload.request_ids;
      var sound = Array.isArray(wantedIds) && wantedIds.length > 0 && wantedIds.length <= CONFIG.maxTrackedRequests;
      if (sound) {
        for (var atId = 0; atId < wantedIds.length; atId += 1) {
          if (!isHex32(wantedIds[atId])) { sound = false; break; }
        }
      }
      if (!sound) {
        log("track: refused before the click - REQUEST_INVALID");
        post(CONFIG.types.queueTracked, message.request_id, { ok: false, code: "REQUEST_INVALID", tracked: {} });
        return;
      }
      submit({
        op: "track", request_id: message.request_id, channel_id: channelId,
        queue: { request_ids: wantedIds.slice(), bridge_session: isToken(message.payload.bridge_session) ? message.payload.bridge_session : "" }
      });
      return;
    }

    if (message.type === CONFIG.types.queueConfirm) {
      var wantedId = message.payload && message.payload.request_id;
      if (!isHex32(wantedId)) {
        log("confirm: refused before the click - REQUEST_INVALID");
        post(CONFIG.types.queueStatus, message.request_id, { ok: false, code: "REQUEST_INVALID", request_id: "" });
        return;
      }
      submit({
        op: "confirm", request_id: message.request_id, channel_id: channelId,
        queue: { request_id: wantedId, bridge_session: isToken(message.payload.bridge_session) ? message.payload.bridge_session : "" }
      });
      return;
    }

    if (message.type === CONFIG.types.formFlush) {
      // Two shapes, one operation. A press asks WanGP to commit the live
      // form; a probe only asks where the recorded form is now. The probe
      // must not write, or each poll would restart the wait it exists to
      // end - so the flag is passed through rather than inferred.
      submit({
        op: "flush", request_id: message.request_id, channel_id: channelId,
        probe: !!(message.payload && message.payload.probe)
      });
      return;
    }

    if (message.type === CONFIG.types.promptRequest) {
      // Bridge 1.14.0: the page's prompt, read (no prompt) or written. The
      // plugin checks it again; here a write the page cannot carry is
      // refused at once rather than after a round trip.
      var edit = {};
      var text = message.payload.prompt;
      if (text !== undefined && text !== null) {
        var wrong = typeof text !== "string" ? ["REQUEST_INVALID", "the prompt is not text"]
          : (text.length > CONFIG.promptMaxChars ? ["PROMPT_TOO_LONG", "the prompt is over " + CONFIG.promptMaxChars + " characters"] : null);
        if (wrong) {
          log("prompt: refused before the click - " + wrong[0]);
          post(CONFIG.types.promptResult, message.request_id, { ok: false, code: wrong[0], detail: wrong[1] });
          return;
        }
        edit.prompt = text;
      }
      submit({ op: "prompt", request_id: message.request_id, channel_id: channelId, edit: edit });
      return;
    }

    if (message.type === CONFIG.types.settingsRequest) {
      // Bridge 1.17.0: a file's settings loaded into this page, named by a
      // reference handoff Forge wrote. An id of the wrong shape is refused
      // here rather than after a round trip; the plugin checks it again.
      var reference = message.payload.handoff_id;
      if (!isHex32(reference)) {
        log("settings: refused before the click - REQUEST_INVALID");
        post(CONFIG.types.settingsResult, message.request_id, { ok: false, code: "REQUEST_INVALID", detail: "not a handoff id" });
        return;
      }
      // Bridge 1.18.0: ``only`` asks for the file's prompt and LoRAs alone.
      // Passed on as it came - the plugin refuses a value it does not know -
      // and left out when the parent did not ask, so a whole load is the
      // request it always was.
      var settings = { handoff_id: reference };
      if (typeof message.payload.only === "string" && message.payload.only) { settings.only = message.payload.only; }
      submit({ op: "settings", request_id: message.request_id, channel_id: channelId, settings: settings });
      return;
    }

    if (message.type === CONFIG.types.focusReceiver) {
      focus(message.payload && message.payload.focus_hint);
      return;
    }

    if (message.type === CONFIG.types.themeState) {
      theme(message.payload);
      return;
    }

    if (message.type === CONFIG.types.layoutState) {
      layout(message.payload, message.request_id);
      return;
    }
  }

  // -- the heartbeat and the change notices -------------------------------------
  //
  // The answer to a PING says, besides "here", whether a bridge request is
  // stuck in its Gradio round trip and for how long. The parent writes that
  // into its log and never acts on it: a request can wait behind a generation
  // for a long time without anything being wrong.

  function pong(requestId) {
    post(CONFIG.types.pong, requestId, {
      busy_ms: flight ? Math.max(0, Date.now() - flight.clickedAt) : 0,
      op: flight && flight.request ? String(flight.request.op || "").slice(0, 20) : "",
      waiting: pending.length
    });
  }

  // Somebody changed the form, or may have. Only a trusted event counts: one
  // the browser made from a person's hand. This script's own writes to its
  // request box are synthetic, and so is everything WanGP does to its form
  // by itself - a model's settings loading, say - so neither can start a
  // loop or a save of a half-loaded form. Clicks and keys count too, because
  // a dropdown choice is made with a press and fires no input event at all;
  // a click that changed nothing costs one save that finds nothing new.
  function formTouched(event) {
    if (!watchForm || !channelId) { return; }
    if (!event || event.isTrusted !== true) { return; }
    var target = event.target;
    try {
      if (target && target.closest && target.closest("." + CONFIG.columnClass)) { return; }
      // The studio's divider is the bridge's own, and moves no value.
      if (target && target.closest && target.closest("[" + CONFIG.studioAttribute + "='divider']")) { return; }
    } catch (error) {}
    changeTouches += 1;
    if (changeTimer) { return; }
    var wait = Math.max(0, CONFIG.formChangeThrottleMs - (Date.now() - changeSent));
    changeTimer = window.setTimeout(sendChange, wait);
  }

  function sendChange() {
    changeTimer = 0;
    // No second look at watchForm: a hello that stops the notices also
    // clears the touches and this timer, so nothing counted under the old
    // one is ever sent under the new.
    if (!channelId || !changeTouches) { return; }
    var touches = changeTouches;
    changeTouches = 0;
    changeSent = Date.now();
    changeSeq += 1;
    post(CONFIG.types.formChanged, "change-" + changeSeq, { touches: touches });
  }

  function watchTouches() {
    var kinds = ["input", "change", "click", "keyup", "drop", "paste"];
    for (var index = 0; index < kinds.length; index += 1) {
      try { document.addEventListener(kinds[index], formTouched, true); } catch (error) {}
    }
  }

  // -- presentation ------------------------------------------------------------

  function focus(hint) {
    // Only an element id this page published in its own receiver list. Not a
    // selector, not a label, not anything the parent invented.
    if (typeof hint !== "string" || !focusable[hint]) { return; }
    var target = element(hint);
    if (!target || typeof target.scrollIntoView !== "function") { return; }
    try { target.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (error) {}
  }

  // A THEME_STATE payload as protocol.normalize_theme reads it: an unknown
  // mode is dark, an unknown skin is the bridge's own palette (what a parent
  // older than the skins asked for), and a palette is kept only for the host
  // skin and slot by slot, dropping anything that is not one solid colour.
  function normaliseTheme(payload) {
    var source = payload && typeof payload === "object" ? payload : {};
    var mode = CONFIG.themeModes.indexOf(source.mode) !== -1 ? source.mode : CONFIG.themeModes[0];
    var skin = CONFIG.themeSkins.indexOf(source.skin) !== -1 ? source.skin : CONFIG.skinBridge;
    var palette = {};
    if (skin === CONFIG.skinHost && source.palette && typeof source.palette === "object") {
      for (var i = 0; i < CONFIG.paletteSlots.length; i += 1) {
        var slot = CONFIG.paletteSlots[i];
        var value = source.palette[slot];
        if (typeof value === "string" && COLOUR.test(value)) { palette[slot] = value; }
      }
    }
    // The typeface rides with any skin but off, and word by word: a list
    // that is a list of families, faces that are one plain @font-face block
    // each with a url() that is http(s) or root-relative, within the count
    // and the byte budget protocol.py sets.
    var font = skin !== CONFIG.skinOff && typeof source.font === "string" && FONT_LIST.test(source.font) ? source.font : "";
    var fontMono = font && typeof source.font_mono === "string" && FONT_LIST.test(source.font_mono) ? source.font_mono : "";
    var faces = [];
    var spent = 0;
    if (font && Array.isArray(source.font_faces)) {
      for (var j = 0; j < source.font_faces.length && faces.length < CONFIG.maxFontFaces; j += 1) {
        var face = source.font_faces[j];
        if (!validFace(face) || spent + face.length > CONFIG.maxFontBytes) { continue; }
        spent += face.length;
        faces.push(face);
      }
    }
    return { mode: mode, skin: skin, palette: palette, font: font, fontMono: fontMono, fontFaces: faces };
  }

  function validFace(face) {
    if (typeof face !== "string" || !FONT_FACE.test(face)) { return false; }
    var found;
    FONT_URL.lastIndex = 0;
    while ((found = FONT_URL.exec(face)) !== null) {
      var target = String(found[1] || "").trim().toLowerCase();
      if (target.indexOf("//") === 0) { return false; }
      if (!(target.indexOf("https://") === 0 || target.indexOf("http://") === 0 || target.indexOf("/") === 0)) { return false; }
    }
    return true;
  }

  // The stylesheet is keyed on one attribute of <html>: its value is the
  // mode, and no attribute at all is WanGP untouched - the "off" skin. The
  // page's own colours go on the same element as inline custom properties,
  // which outrank the stylesheet's defaults for the mode and come off with
  // the skin; a slot the parent did not send keeps the default.
  function theme(payload) {
    var wanted = normaliseTheme(payload);
    var root = document.documentElement;
    try {
      if (wanted.skin === CONFIG.skinOff) { root.removeAttribute("data-minipaint-theme"); }
      else { root.setAttribute("data-minipaint-theme", wanted.mode); }
    } catch (error) {}
    try {
      for (var i = 0; i < CONFIG.paletteSlots.length; i += 1) {
        var slot = CONFIG.paletteSlots[i];
        if (wanted.palette[slot]) { root.style.setProperty("--mp-" + slot, wanted.palette[slot]); }
        else { root.style.removeProperty("--mp-" + slot); }
      }
    } catch (error) {}
    // The typeface: an attribute the stylesheet's font rule is keyed on,
    // the two lists as inline properties, and the faces in a sheet of
    // their own - all three off again when no font came.
    try {
      if (wanted.font) {
        root.setAttribute("data-minipaint-font", "host");
        root.style.setProperty("--mp-font", wanted.font);
        if (wanted.fontMono) { root.style.setProperty("--mp-font-mono", wanted.fontMono); }
        else { root.style.removeProperty("--mp-font-mono"); }
      } else {
        root.removeAttribute("data-minipaint-font");
        root.style.removeProperty("--mp-font");
        root.style.removeProperty("--mp-font-mono");
      }
      fontSheet(wanted.fontFaces.join("\n"));
    } catch (error) {}
    return wanted;
  }

  function fontSheet(css) {
    var tag = document.getElementById("minipaint-bridge-fonts");
    if (!tag) {
      if (!css) { return; }
      tag = document.createElement("style");
      tag.id = "minipaint-bridge-fonts";
      (document.head || document.documentElement).appendChild(tag);
    }
    if (tag.textContent !== css) { tag.textContent = css; }
  }

  function style() {
    if (!CONFIG.themeCss) { return; }
    try {
      var existing = document.getElementById("minipaint-bridge-theme");
      if (existing) { return; }
      var tag = document.createElement("style");
      tag.id = "minipaint-bridge-theme";
      tag.textContent = CONFIG.themeCss;
      (document.head || document.documentElement).appendChild(tag);
    } catch (error) {
      // Presentation only. Section 27.1: a theme that will not apply must not
      // stop an image from being handed over.
    }
  }

  // -- the compact layout (bridge 1.11.0) ---------------------------------------
  //
  // While the parent's focus mode gives the WanGP tab the whole window, the
  // page shows only what somebody creating needs: the generator form and its
  // galleries. Out go the title, the main tab strip, the model row (the
  // output filter, both model pickers and their tools) and the model's
  // description with its attention line - everything the Media Generator
  // panel holds above its form, and everything above the main tabs.
  //
  // Hidden with an inline `display: none !important`, which no rule in any
  // stylesheet can beat - WanGP's own studio rules key on ids, a theme's may
  // say !important about a tab strip - and taken off again exactly: the
  // inline display each element had before is put back, and nothing is
  // removed from the page, so every control keeps its value and its events.
  function childHolding(parent, node) {
    var walk = node;
    while (walk && walk.parentElement !== parent) { walk = walk.parentElement; }
    return walk || null;
  }

  function chromeParts() {
    var anchor = document.getElementById(CONFIG.chromeAnchorId);
    if (!anchor || !anchor.parentElement || typeof anchor.parentElement.closest !== "function") { return null; }
    // The anchor is itself a set of tabs; the panel wanted is the nearest
    // one *around* it - Media Generator's - and the tabs holding that panel
    // are WanGP's main tabs.
    var panel = anchor.parentElement.closest("[role='tabpanel'], .tabitem");
    var tabs = panel ? panel.parentElement : null;
    if (!tabs || !tabs.classList || !tabs.classList.contains("tabs")) { return null; }
    var parts = [];
    var sibling;
    for (sibling = tabs.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
      parts.push([sibling, "title"]);
    }
    for (var i = 0; i < tabs.children.length; i += 1) {
      if (tabs.children[i].classList && tabs.children[i].classList.contains("tab-wrapper")) { parts.push([tabs.children[i], "tabs"]); }
    }
    // Gradio puts a tab's content in one column; its rows are the panel's
    // blocks, and the form is the one holding the anchor.
    var column = childHolding(panel, anchor);
    var form = column ? childHolding(column, anchor) : null;
    if (form) {
      for (sibling = form.previousElementSibling; sibling; sibling = sibling.previousElementSibling) {
        parts.push([sibling, "model"]);
      }
    }
    // Never the bridge's own controls, wherever a later WanGP puts them.
    return parts.filter(function (part) {
      try { return !(part[0].querySelector && part[0].querySelector("." + CONFIG.columnClass)); } catch (error) { return false; }
    });
  }

  function showChrome() {
    for (var i = 0; i < layoutHidden.length; i += 1) {
      var held = layoutHidden[i];
      try {
        held.element.style.removeProperty("display");
        if (held.display) { held.element.style.setProperty("display", held.display, held.priority); }
        if (held.bare && !held.element.style.length) { held.element.removeAttribute("style"); }
        held.element.removeAttribute(CONFIG.chromeAttribute);
      } catch (error) {}
    }
    layoutHidden = [];
  }

  function hideChrome(parts) {
    showChrome();
    for (var i = 0; i < parts.length; i += 1) {
      var element = parts[i][0];
      try {
        layoutHidden.push({ element: element, display: element.style.getPropertyValue("display"),
                            priority: element.style.getPropertyPriority("display"), bare: !element.hasAttribute("style") });
        element.style.setProperty("display", "none", "important");
        element.setAttribute(CONFIG.chromeAttribute, parts[i][1]);
      } catch (error) {}
    }
  }

  function retryLayout() {
    if (layoutAttempts >= CONFIG.triggerAttempts) { return false; }
    layoutAttempts += 1;
    layoutTimer = window.setTimeout(applyLayout, CONFIG.triggerRetryMs);
    return true;
  }

  // What the page shows now: "whole", "compact" or "studio"; how many parts it
  // took out; and, when it could not do all it was asked, the first thing it
  // did not find - "form" (no generator form: the page stays whole), "prompt"
  // (no prompt box: the page stays compact), "actions" or "progress" (a
  // studio without WanGP's Generate bar or its progress). `pending` while a
  // bounded look for a form not drawn yet is still to come.
  function layoutAnswer(shown, missing, pending) {
    return {
      compact: layoutWanted !== "whole",
      studio: shown === "studio",
      layout: shown,
      hidden: shown === "whole" ? 0 : layoutHidden.length,
      missing: missing || "",
      pending: !!pending
    };
  }

  // Settled: answered once, to the request that asked (bridge 1.15.0's
  // LAYOUT_RESULT), and never again for a retry or a re-fit of the same one.
  function layoutSettled(shown, missing) {
    var answer = layoutAnswer(shown, missing, false);
    if (layoutRequest) {
      post(CONFIG.types.layoutResult, layoutRequest, { layout: answer.layout, hidden: answer.hidden, missing: answer.missing });
      layoutRequest = "";
    }
    return answer;
  }

  function applyLayout() {
    layoutTimer = 0;
    var root = document.documentElement;
    if (layoutWanted === "whole") {
      var whole = clearStudio();
      showChrome();
      try { root.removeAttribute(CONFIG.layoutAttribute); } catch (error) {}
      scrollBack(whole);
      return layoutSettled("whole", "");
    }
    var parts = chromeParts();
    if (!parts) {
      // The form not drawn yet: a few more looks, as for the trigger, and
      // then WanGP's page stays whole - never a half-compact page.
      if (retryLayout()) { return layoutAnswer("whole", "", true); }
      log("compact layout: no #" + CONFIG.chromeAnchorId + " on this page; it stays whole");
      return layoutSettled("whole", "form");
    }
    var found = layoutWanted === "studio" ? studioParts() : null;
    var arranged = !!(found && typeof found === "object");
    // Where the page was, read before anything is taken out of it.
    var at = window.pageYOffset || 0;
    var back = clearStudio();
    hideChrome(arranged ? parts.concat(found.hide) : parts);
    if (arranged) { arrangeStudio(found, back === null ? at : back); }
    try { root.setAttribute(CONFIG.layoutAttribute, arranged ? "studio" : "compact"); } catch (error) {}
    if (!arranged) { scrollBack(back); }
    if (layoutWanted === "studio" && !arranged) {
      // The form is drawn and its prompt is not, yet - or this WanGP names it
      // differently. Compact meanwhile, the same bounded looks, and then
      // compact it stays, with the reason said.
      if (retryLayout()) { return layoutAnswer("compact", found, true); }
      log("studio layout: no " + found + " in the generator form; the page stays compact");
      return layoutSettled("compact", found);
    }
    if (arranged && found.missing) {
      log("studio layout: arranged without WanGP's " + (found.missing === "actions" ? "Generate bar" : "progress"));
    }
    return layoutSettled(arranged ? "studio" : "compact", arranged ? found.missing : "");
  }

  // A LAYOUT_STATE payload as protocol.normalize_layout reads it: a studio
  // only for a real true, which is compact as well; compact only for a real
  // true. Presentation; answered, since 1.15.0, with LAYOUT_RESULT.
  function layout(payload, requestId) {
    var source = payload && typeof payload === "object" ? payload : {};
    layoutWanted = source.studio === true ? "studio" : (source.compact === true ? "compact" : "whole");
    layoutRequest = isToken(requestId) ? requestId : "";
    layoutAttempts = 0;
    if (layoutTimer) { window.clearTimeout(layoutTimer); layoutTimer = 0; }
    try {
      return applyLayout();
    } catch (error) {
      // Never a half-arranged page: whatever went wrong, WanGP's page whole.
      log("layout: " + (error && error.message ? error.message : "failed") + "; the page is put back whole");
      try { clearStudio(); showChrome(); document.documentElement.removeAttribute(CONFIG.layoutAttribute); } catch (again) {}
      return layoutSettled("whole", "error");
    }
  }

  // -- the studio layout (bridge 1.15.0; laid out again in 1.15.1 and 1.20.0) ----
  //
  // The Forge Assistant's super focus: WanGP's page as a studio of two
  // columns, a divider between them that the person drags, and nothing else.
  // The left column is WanGP's settings column with only what a person
  // writes and sets in it - the prompt; a room for the Forge Assistant's
  // conversation (the bridge's own, studioChat); the first and last frames
  // and the references; the size, the frames and the steps; the LoRAs - in
  // that order. The right column is WanGP's actions column with only its
  // gallery (the video playing and the strip under it), its queue and the
  // Queue History under it (WanGP's and the plugin's own accordions, so both
  // fold), its progress and its Generate, in that order, Generate held at the
  // window's foot. One scroller moves the two in turn (bridge 1.20.0): the
  // left column until its end is in the window, then the right one; the two
  // never move together.
  //
  // Nothing of WanGP's moves in the document. The generator form's row
  // becomes a grid with each column placed in it where it is, the blocks each
  // keeps shown in the studio's order by `order`, everything else of the form,
  // what WanGP has around it and Gradio's footer taken out the compact
  // layout's way (an inline `display: none !important`, marked "settings",
  // "details", "around" or "footer"). Every declaration written on a kept
  // element is written inline with !important and recorded with what was
  // there before, so leaving puts each one back as it was. The LoRAs are the
  // one tab of WanGP's Advanced Mode tabs kept, shown whether or not Advanced
  // Mode is on; Gradio writes a tab panel's display inline whenever a tab is
  // chosen, so what the studio holds there is written again whenever Gradio
  // writes over it (pinStyle). The prompt box's height is set from a
  // stylesheet - from a custom property on the row - because Gradio writes
  // the box's height inline as it is typed in. The bridge's own elements -
  // the conversation's room, the divider and, on a phone, its page bar - go
  // with the studio; the room is kept, emptied of nothing, for the next one.
  //
  // Narrower than CONFIG.studioStackBelowPx the studio is a page at a time,
  // chosen from a bar of the bridge's own along the window's top: Chat (the
  // conversation), Prompt (the prompt and what it is set with) and Watch (the
  // gallery and the queues), the progress and Generate fixed at the window's
  // foot on every page, and a dot on Watch while a new output waits there.

  var STUDIO_ORDER = { prompt: 10, chat: 20, inputs: 30, sizes: 40, loras: 50,
                       gallery: 10, queue: 20, history: 30, progress: 40, actions: 50 };

  function holderOf(parent, className) {
    var found = null;
    try { found = parent.querySelector("." + className); } catch (error) { found = null; }
    return found ? childHolding(parent, found) : null;
  }

  function hasClass(element, name) {
    return !!(element && element.classList && element.classList.contains(name));
  }

  // Whether an element is, or holds, what a selector names.
  function holds(element, selector) {
    if (!element) { return false; }
    try {
      return (typeof element.matches === "function" && element.matches(selector)) || !!element.querySelector(selector);
    } catch (error) {
      return false;
    }
  }

  // A block whose only controls are check boxes: Advanced Mode's switch,
  // which the studio has no use for - its LoRAs are shown either way.
  function onlyCheckboxes(element) {
    var controls = [];
    try { controls = element.querySelectorAll("input, textarea, select, button"); } catch (error) { controls = []; }
    if (!controls.length) { return false; }
    for (var i = 0; i < controls.length; i += 1) {
      if (controls[i].tagName !== "INPUT" || String(controls[i].type).toLowerCase() !== "checkbox") { return false; }
    }
    return true;
  }

  // The generator form's row - the nearest row around the gallery tabs whose
  // child holding them has a column before it: WanGP's settings column, then
  // its actions column - and what the studio keeps of it. A string when it
  // cannot be found: what is missing.
  function studioParts() {
    var anchor = document.getElementById(CONFIG.chromeAnchorId);
    if (!anchor) { return "form"; }
    var row = null, settings = null, actions = null;
    for (var node = anchor; node && node.parentElement && node !== document.body; node = node.parentElement) {
      var parent = node.parentElement;
      if (!hasClass(parent, "row")) { continue; }
      var before = node.previousElementSibling;
      while (before && !hasClass(before, "column")) { before = before.previousElementSibling; }
      if (before) { row = parent; settings = before; actions = node; break; }
    }
    if (!row) { return "form"; }

    var kids = Array.prototype.slice.call(settings.children);
    var first = -1, last = -1;
    for (var i = 0; i < CONFIG.studioPromptIds.length; i += 1) {
      var box = null;
      try { box = settings.querySelector("#" + CONFIG.studioPromptIds[i]); } catch (error) { box = null; }
      var at = box ? kids.indexOf(childHolding(settings, box)) : -1;
      if (at === -1) { continue; }
      if (first === -1 || at < first) { first = at; }
      if (at > last) { last = at; }
    }
    if (first === -1) { return "prompt"; }

    var prompts = kids.slice(first, last + 1);
    // The first and last frames and the references: the blocks before the
    // prompt that hold one of WanGP's image galleries.
    var inputs = kids.slice(0, first).filter(function (kid) { return holds(kid, "." + CONFIG.studioMediaClass); });
    // The size, the frames and the steps: from the block holding the
    // resolution picker to Advanced Mode's tabs, its switch left out.
    var sizes = [];
    var opened = false;
    for (var s = last + 1; s < kids.length; s += 1) {
      if (!opened && !holds(kids[s], "." + CONFIG.studioSizesClass)) { continue; }
      if (holds(kids[s], ".tabs") || holds(kids[s], "." + CONFIG.studioToolsClass)) { break; }
      opened = true;
      if (!onlyCheckboxes(kids[s])) { sizes.push(kids[s]); }
    }
    // The LoRAs: the block holding the LoRA browser, or WanGP's multipliers
    // box without it, and inside it the tab that holds them - each element
    // from that tab up shown whatever Gradio or Advanced Mode says, and
    // everything beside each of them (the tab strip, the other tabs) out.
    var host = null;
    try {
      host = settings.querySelector("." + CONFIG.studioLoraHostClass)
        || settings.querySelector("[id$='" + CONFIG.studioLoraMultipliersSuffix + "']");
    } catch (error) { host = null; }
    var loras = host ? childHolding(settings, host) : null;
    if (loras && (prompts.indexOf(loras) !== -1 || inputs.indexOf(loras) !== -1 || sizes.indexOf(loras) !== -1)) { loras = null; }
    var lift = [];
    if (loras) {
      var panel = typeof host.closest === "function" ? host.closest(".tabitem, [role='tabpanel']") : null;
      for (var up = panel && loras.contains(panel) ? panel : null; up && up !== settings; up = up.parentElement) { lift.push(up); }
    }

    var gallery = childHolding(actions, anchor);
    var generate = holderOf(actions, CONFIG.studioActionsClass);
    var progress = holderOf(actions, CONFIG.studioProgressClass);
    var queue = null;
    try {
      var list = actions.querySelector("#" + CONFIG.studioQueueId);
      queue = list ? childHolding(actions, list) : null;
    } catch (error) { queue = null; }
    var history = holderOf(actions, CONFIG.studioHistoryClass);
    var right = [];
    [gallery, queue, history, progress, generate].forEach(function (part) {
      if (part && right.indexOf(part) === -1) { right.push(part); }
    });

    var kept = prompts.concat(inputs, sizes, loras ? [loras] : []);
    var hide = [];
    var taken = [];
    var push = function (element, part) {
      for (var j = 0; j < hide.length; j += 1) { if (hide[j][0] === element) { return; } }
      hide.push([element, part]);
    };
    kids.forEach(function (kid) { if (kept.indexOf(kid) === -1) { push(kid, "settings"); } });
    for (var l = 0; l + 1 < lift.length; l += 1) {
      var level = lift[l];
      Array.prototype.slice.call(level.parentElement.children).forEach(function (sibling) {
        if (sibling !== level) { push(sibling, "settings"); taken.push(sibling); }
      });
    }
    Array.prototype.slice.call(actions.children).forEach(function (kid) {
      if (right.indexOf(kid) === -1) { push(kid, "details"); }
    });
    // Around the form, up to the tab's own column: whatever WanGP puts beside
    // the form or after it there. What sits before it in that column is the
    // compact layout's already.
    var tabpanel = anchor.parentElement && typeof anchor.parentElement.closest === "function"
      ? anchor.parentElement.closest("[role='tabpanel'], .tabitem") : null;
    var column = tabpanel ? childHolding(tabpanel, anchor) : null;
    for (var walk = row; column && walk && walk !== column && walk.parentElement; walk = walk.parentElement) {
      var seen = false;
      var siblings = Array.prototype.slice.call(walk.parentElement.children);
      for (var k = 0; k < siblings.length; k += 1) {
        if (siblings[k] === walk) { seen = true; continue; }
        if (walk.parentElement === column && !seen) { continue; }
        if (siblings[k] !== settings && siblings[k] !== actions) { push(siblings[k], "around"); }
      }
    }
    var footers = [];
    try { footers = Array.prototype.slice.call(document.querySelectorAll(".gradio-container footer")); } catch (error) { footers = []; }
    footers.forEach(function (footer) { if (!footer.contains(row)) { push(footer, "footer"); } });

    var media = null;
    try { media = anchor.querySelector("#gallery"); } catch (error) { media = null; }
    return {
      row: row, settings: settings, actions: actions, prompts: prompts, inputs: inputs, sizes: sizes,
      loras: loras, lift: lift, taken: taken, gallery: gallery, queue: queue, history: history,
      generate: generate, progress: progress, media: media, hide: hide,
      missing: !generate ? "actions" : (!progress ? "progress" : "")
    };
  }

  function holdStyle(element, name, value) {
    if (!element || !element.style) { return; }
    studioHeld.push({ element: element, name: name, value: element.style.getPropertyValue(name),
                      priority: element.style.getPropertyPriority(name), bare: !element.hasAttribute("style") });
    element.style.setProperty(name, value, "important");
  }

  // A declaration the studio already holds, written again: no new record,
  // and nothing written when it is what is there. A null takes the studio's
  // declaration off, for the stylesheet's to apply (its own is put back when
  // the studio ends).
  function restyle(element, name, value) {
    if (!element || !element.style) { return; }
    if (value === null) {
      if (element.style.getPropertyValue(name)) { element.style.removeProperty(name); }
      return;
    }
    if (element.style.getPropertyValue(name) === value && element.style.getPropertyPriority(name) === "important") { return; }
    element.style.setProperty(name, value, "important");
  }

  // A declaration Gradio writes again by itself - a tab panel's display - is
  // pinned: held like any other, and written again whenever Gradio writes
  // over it. Pinned again, it takes the new value.
  function pinStyle(element, name, value) {
    if (!studio || !element || !element.style) { return; }
    for (var i = 0; i < studio.pins.length; i += 1) {
      if (studio.pins[i].element === element && studio.pins[i].name === name) {
        studio.pins[i].value = value;
        restyle(element, name, value);
        return;
      }
    }
    holdStyle(element, name, value);
    studio.pins.push({ element: element, name: name, value: value });
    guardStudioElement(element);
  }

  function guardStudioElement(element) {
    if (!studio || !studio.guard) { return; }
    try { studio.guard.observe(element, { attributes: true, attributeFilter: ["style"] }); } catch (error) {}
  }

  function guardStudio() {
    if (!studio) { return; }
    for (var i = 0; i < studio.pins.length; i += 1) { restyle(studio.pins[i].element, studio.pins[i].name, studio.pins[i].value); }
    for (var j = 0; j < studio.taken.length; j += 1) { restyle(studio.taken[j], "display", "none"); }
  }

  function markStudio(element, part) {
    try { element.setAttribute(CONFIG.studioAttribute, part); studioMarked.push(element); } catch (error) {}
  }

  function storedSplit() {
    var value = NaN;
    try { value = parseFloat(window.localStorage.getItem(CONFIG.studioSplitKey)); } catch (error) { value = NaN; }
    return isFinite(value) ? value : CONFIG.studioSplit;
  }

  function saveSplit() {
    if (!studio) { return; }
    try { window.localStorage.setItem(CONFIG.studioSplitKey, String(Math.round(studio.split * 1000) / 1000)); } catch (error) {}
  }

  function storedPage() {
    var value = "";
    try { value = String(window.localStorage.getItem(CONFIG.studioPageKey) || ""); } catch (error) { value = ""; }
    return CONFIG.studioPages.indexOf(value) === -1 ? CONFIG.studioPages[0] : value;
  }

  function rowWidth() {
    var width = 0;
    try { width = studio.row.getBoundingClientRect().width; } catch (error) { width = 0; }
    return width || window.innerWidth || 0;
  }

  // The share the prompt column may have at this width: inside the bounds,
  // and never so much that either column is narrower than it can be used at.
  function clampSplit(value, width) {
    var low = Math.max(CONFIG.studioSplitMin, width ? CONFIG.studioPromptMinWidthPx / width : 0);
    var high = Math.min(CONFIG.studioSplitMax, width ? 1 - CONFIG.studioGalleryMinWidthPx / width : 1);
    if (!isFinite(value)) { value = CONFIG.studioSplit; }
    if (high < low) { return CONFIG.studioSplit; }
    return Math.min(high, Math.max(low, value));
  }

  function studioStyleSheet() {
    if (document.getElementById("minipaint-bridge-studio")) { return; }
    var at = function (part) { return "[" + CONFIG.studioAttribute + "='" + part + "']"; };
    var studioRoot = "html[" + CONFIG.layoutAttribute + "='studio']";
    var divider = at("divider");
    // A page at a time: what each page leaves out of WanGP's blocks (the
    // bridge's own elements and the two columns are shown and hidden inline).
    var away = { chat: ["prompt", "inputs", "sizes", "gallery", "queue", "history"],
                 prompt: ["gallery", "queue", "history"], watch: [] };
    var rules = [];
    CONFIG.studioPages.forEach(function (page) {
      (away[page] || []).forEach(function (part) {
        rules.push(studioRoot + "[" + CONFIG.studioPageAttribute + "='" + page + "'] " + at(part));
      });
    });
    var tag = document.createElement("style");
    tag.id = "minipaint-bridge-studio";
    tag.textContent = divider + "::before { content: ''; position: absolute; top: 0; bottom: 0; left: 5px; width: 2px;"
      + " border-radius: 1px; background: var(--border-color-primary, rgba(127, 127, 127, 0.4)); }\n"
      + divider + ":hover::before, " + divider + ":focus-visible::before, " + divider + "[data-dragging]::before"
      + " { background: var(--color-accent, #2563eb); }\n"
      + divider + ":focus { outline: none; }\n"
      // The prompt box, as tall as the studio says, whatever Gradio writes on
      // it as it is typed in, scrolling inside itself; its height is the
      // studio's business no more than its width is the person's.
      + CONFIG.studioPromptIds.map(function (id) {
        return studioRoot + " [" + CONFIG.studioAttribute + "='settings-column'] #" + id + " textarea";
      }).join(",\n") + " { height: var(" + CONFIG.studioPromptHeightProperty + ", auto) !important;"
      + " max-height: none !important; min-height: 0 !important; resize: none !important; overflow-y: auto !important; }\n"
      + (rules.length ? rules.join(",\n") + " { display: none !important; }\n" : "")
      // The page bar: three buttons the width of the window, the chosen one
      // in the page's accent.
      + at("pages") + " { gap: 6px; padding: 6px 8px; box-sizing: border-box;"
      + " background: var(--body-background-fill, var(--background-fill-primary, #0b0f19));"
      + " border-bottom: 1px solid var(--border-color-primary, rgba(127, 127, 127, 0.4)); }\n"
      + at("pages") + " button { flex: 1 1 0; min-width: 0; position: relative; padding: 8px 4px; margin: 0;"
      + " border: 1px solid var(--border-color-primary, rgba(127, 127, 127, 0.4)); border-radius: var(--radius-lg, 8px);"
      + " background: transparent; color: inherit; font: inherit; cursor: pointer; }\n"
      + at("pages") + " button[aria-selected='true'] { border-color: var(--color-accent, #2563eb);"
      + " background: var(--color-accent-soft, rgba(37, 99, 235, 0.15)); }\n"
      + at("badge") + " { position: absolute; top: 5px; right: 7px; width: 8px; height: 8px; border-radius: 50%;"
      + " background: var(--color-accent, #2563eb); }\n"
      + at("badge") + "[hidden] { display: none !important; }\n";
    (document.head || document.documentElement).appendChild(tag);
  }

  function arrangeStudio(found, back) {
    studio = {
      row: found.row, settings: found.settings, actions: found.actions, prompts: found.prompts, inputs: found.inputs,
      sizes: found.sizes, loras: found.loras, gallery: found.gallery, queue: found.queue, history: found.history,
      progress: found.progress, generate: found.generate, media: found.media, taken: found.taken,
      divider: null, chat: null, pages: null, badge: null, split: storedSplit(), page: storedPage(), stacked: null,
      frame: 0, drag: null, watch: null, guard: null, news: null, pins: [], seen: 0, fresh: false,
      scrolled: back || 0
    };
    if (typeof MutationObserver === "function") {
      try { studio.guard = new MutationObserver(guardStudio); } catch (error) { studio.guard = null; }
    }

    markStudio(found.row, "row");
    markStudio(found.settings, "settings-column");
    markStudio(found.actions, "actions-column");
    holdStyle(found.row, "display", "grid");
    // The whole width of the tab, whatever the row it sits in makes of it.
    holdStyle(found.row, "width", "100%");
    holdStyle(found.row, "grid-template-columns", "minmax(0, 1fr)");
    holdStyle(found.row, "grid-template-rows", "auto");
    holdStyle(found.row, "align-items", "start");
    holdStyle(found.row, "gap", "0px");
    holdStyle(found.row, "min-height", "0px");
    holdStyle(found.row, "padding-top", "0px");
    holdStyle(found.row, "padding-bottom", "0px");
    holdStyle(found.row, CONFIG.studioPromptHeightProperty, "auto");
    // The two columns: each a column of what it keeps, at their own heights,
    // held in the window by the one scroller (fitColumns).
    [found.settings, found.actions].forEach(function (column) {
      holdStyle(column, "display", "flex");
      holdStyle(column, "flex-direction", "column");
      holdStyle(column, "align-self", "start");
      holdStyle(column, "min-width", "0px");
      holdStyle(column, "position", "sticky");
      holdStyle(column, "top", "0px");
      holdStyle(column, "grid-row", "1");
      holdStyle(column, "grid-column", "1");
    });
    // A column is held against the page only while nothing between it and
    // the page clips or scrolls: such a box lets its content overflow while
    // the studio lasts.
    for (var up = found.row.parentElement; up && up !== document.body && up !== document.documentElement; up = up.parentElement) {
      var look = null;
      try { look = window.getComputedStyle(up); } catch (error) { look = null; }
      if (look && /hidden|auto|scroll/.test(look.overflowX + " " + look.overflowY)) { holdStyle(up, "overflow", "visible"); }
    }

    var place = function (element, part) {
      if (!element) { return; }
      markStudio(element, part);
      holdStyle(element, "order", String(STUDIO_ORDER[part]));
      holdStyle(element, "flex-grow", "0");
      holdStyle(element, "flex-shrink", "0");
      holdStyle(element, "min-width", "0px");
    };
    found.prompts.forEach(function (part) { place(part, "prompt"); });
    found.inputs.forEach(function (part) { place(part, "inputs"); });
    found.sizes.forEach(function (part) { place(part, "sizes"); });
    place(found.loras, "loras");
    place(found.gallery, "gallery");
    place(found.queue, "queue");
    place(found.history, "history");
    place(found.progress, "progress");
    place(found.generate, "actions");
    // The LoRAs' tab and the tabs it is in, shown whatever Gradio writes; the
    // tab strip and the other tabs, out whatever Gradio writes.
    for (var f = 0; f < found.lift.length; f += 1) {
      pinStyle(found.lift[f], "display", "flex");
      holdStyle(found.lift[f], "flex-direction", "column");
    }
    found.taken.forEach(guardStudioElement);
    // WanGP floats its action bar over the bottom of the window until its
    // place comes into view, and dresses it as floating whenever it is above
    // the place its script measures. Here its place is the right column's
    // foot, held at the window's foot while the column runs past it (footer).
    if (found.generate) {
      holdStyle(found.generate, "position", "sticky");
      holdStyle(found.generate, "left", "auto");
      holdStyle(found.generate, "right", "auto");
      holdStyle(found.generate, "bottom", "0px");
      holdStyle(found.generate, "z-index", "2");
      holdStyle(found.generate, "padding-top", "8px");
      holdStyle(found.generate, "padding-bottom", "8px");
      holdStyle(found.generate, "background", "var(--body-background-fill, var(--background-fill-primary, #0b0f19))");
      holdStyle(found.generate, "border-color", "transparent");
      holdStyle(found.generate, "box-shadow", "none");
      holdStyle(found.generate, "backdrop-filter", "none");
    }
    if (found.progress) {
      holdStyle(found.progress, "position", "static");
      holdStyle(found.progress, "left", "auto");
      holdStyle(found.progress, "right", "auto");
      holdStyle(found.progress, "bottom", "auto");
      holdStyle(found.progress, "z-index", "auto");
      holdStyle(found.progress, "background", "var(--body-background-fill, var(--background-fill-primary, #0b0f19))");
    }
    if (found.media) {
      markStudio(found.media, "media");
      holdStyle(found.media, "height", found.media.style.getPropertyValue("height") || "auto");
    }

    studioStyleSheet();
    // The conversation's room: the one the last studio had, if there was
    // one, so that what the Forge Assistant drew in it is there again.
    var chat = studioSlot;
    if (!chat) {
      chat = document.createElement("div");
      chat.setAttribute("role", "region");
      chat.setAttribute("aria-label", "Conversation");
      studioSlot = chat;
    }
    chat.setAttribute(CONFIG.studioAttribute, "chat");
    var room = { "order": String(STUDIO_ORDER.chat), "display": "flex", "flex-direction": "column", "flex": "0 0 auto",
                 "min-width": "0px", "min-height": "0px", "position": "relative", "overflow": "hidden",
                 "height": CONFIG.studioChatMinPx + "px" };
    Object.keys(room).forEach(function (name) { chat.style.setProperty(name, room[name], "important"); });
    found.settings.appendChild(chat);
    studio.chat = chat;

    var divider = document.createElement("div");
    divider.setAttribute(CONFIG.studioAttribute, "divider");
    divider.setAttribute("role", "separator");
    divider.setAttribute("aria-orientation", "vertical");
    divider.setAttribute("aria-label", "Prompt and gallery widths");
    divider.setAttribute("aria-valuemin", String(Math.round(CONFIG.studioSplitMin * 100)));
    divider.setAttribute("aria-valuemax", String(Math.round(CONFIG.studioSplitMax * 100)));
    divider.tabIndex = 0;
    divider.title = "Drag to share the width between the prompt and the gallery; double-click to reset";
    var look2 = { "grid-column": "2", "grid-row": "1", "align-self": "start", "position": "sticky", "top": "0px",
                  "width": "12px", "height": "48px", "cursor": "col-resize", "touch-action": "none", "user-select": "none" };
    Object.keys(look2).forEach(function (name) { divider.style.setProperty(name, look2[name], "important"); });
    divider.addEventListener("pointerdown", startStudioDrag);
    divider.addEventListener("pointermove", moveStudioDrag);
    divider.addEventListener("pointerup", endStudioDrag);
    divider.addEventListener("pointercancel", endStudioDrag);
    divider.addEventListener("lostpointercapture", endStudioDrag);
    divider.addEventListener("keydown", studioKey);
    divider.addEventListener("dblclick", resetSplit);
    found.row.appendChild(divider);
    studio.divider = divider;

    var pages = document.createElement("div");
    pages.setAttribute(CONFIG.studioAttribute, "pages");
    pages.setAttribute("role", "tablist");
    pages.setAttribute("aria-label", "Studio pages");
    var bar = { "display": "none", "position": "fixed", "top": "0px", "left": "0px", "right": "0px", "z-index": "30",
                "flex-direction": "row", "align-items": "stretch" };
    Object.keys(bar).forEach(function (name) { pages.style.setProperty(name, bar[name], "important"); });
    CONFIG.studioPages.forEach(function (name, index) {
      var button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.setAttribute("data-page", name);
      button.appendChild(document.createTextNode(CONFIG.studioPageLabels[index] || name));
      if (name === "watch") {
        var dot = document.createElement("span");
        dot.setAttribute(CONFIG.studioAttribute, "badge");
        dot.setAttribute("aria-hidden", "true");
        dot.hidden = true;
        button.appendChild(dot);
        studio.badge = dot;
      }
      button.addEventListener("click", function () { setStudioPage(name); });
      pages.appendChild(button);
    });
    found.row.appendChild(pages);
    studio.pages = pages;

    window.addEventListener("resize", scheduleStudio, false);
    // Fitted again when a kept block changes height - a picture set, the
    // queue opened, the live controls in Generate's place, WanGP's wizard's
    // box shown for the plain one. Only sizes the studio never writes are
    // watched; what it writes it compares first.
    if (typeof ResizeObserver === "function") {
      try {
        studio.watch = new ResizeObserver(scheduleStudio);
        found.prompts.concat(found.inputs, found.sizes, [found.loras, found.queue, found.history, found.progress, found.generate])
          .forEach(function (part) { if (part) { studio.watch.observe(part); } });
      } catch (error) { studio.watch = null; }
    }
    // A new output in the gallery while a phone shows another page.
    studio.seen = pictureCount();
    if (found.media && typeof MutationObserver === "function") {
      try {
        studio.news = new MutationObserver(noteNews);
        studio.news.observe(found.media, { childList: true, subtree: true });
      } catch (error) { studio.news = null; }
    }
    fitStudio();
    // The studio starts at its top wherever the page had been scrolled to;
    // leaving puts that place back (scrollBack), once what the studio took
    // out is shown again.
    if (window.pageYOffset) { try { window.scrollTo(0, 0); } catch (error) {} }
  }

  function scrollBack(offset) {
    if (typeof offset === "number" && offset > 0) { try { window.scrollTo(0, offset); } catch (error) {} }
  }

  function pictureCount() {
    if (!studio || !studio.media) { return 0; }
    try { return studio.media.querySelectorAll(".thumbnail-item").length; } catch (error) { return 0; }
  }

  function noteNews() {
    if (!studio) { return; }
    var count = pictureCount();
    if (count > studio.seen && studio.stacked && studio.page !== "watch") { studio.fresh = true; }
    studio.seen = count;
    paintPages();
  }

  function paintPages() {
    if (!studio || !studio.pages) { return; }
    if (!studio.stacked || studio.page === "watch") { studio.fresh = false; }
    var buttons = studio.pages.querySelectorAll("button");
    for (var i = 0; i < buttons.length; i += 1) {
      var chosen = String(buttons[i].getAttribute("data-page") === studio.page);
      if (buttons[i].getAttribute("aria-selected") !== chosen) { buttons[i].setAttribute("aria-selected", chosen); }
    }
    if (studio.badge && studio.badge.hidden === studio.fresh) { studio.badge.hidden = !studio.fresh; }
  }

  function setStudioPage(name) {
    if (!studio || CONFIG.studioPages.indexOf(name) === -1) { return; }
    studio.page = name;
    try { window.localStorage.setItem(CONFIG.studioPageKey, name); } catch (error) {}
    fitStudio();
    if (window.pageYOffset) { try { window.scrollTo(0, 0); } catch (error) {} }
  }

  function lastShown(list) {
    var last = null;
    for (var i = 0; i < list.length; i += 1) {
      try { if (list[i].getClientRects().length) { last = list[i]; } } catch (error) {}
    }
    return last;
  }

  // The columns for this width - two with the divider, or a page at a time -
  // and each part's size for it. Written only where it changed.
  function fitStudio() {
    if (!studio) { return; }
    studio.frame = 0;
    var width = rowWidth();
    var stacked = width < CONFIG.studioStackBelowPx;
    var page = stacked ? studio.page : "";
    var view = window.innerHeight || document.documentElement.clientHeight || 0;
    studio.stacked = stacked;
    studio.split = clampSplit(studio.split, width);
    var share = Math.round(studio.split * 1000) / 1000;
    var root = document.documentElement;
    try {
      if (stacked && root.getAttribute(CONFIG.studioPageAttribute) !== page) { root.setAttribute(CONFIG.studioPageAttribute, page); }
      if (!stacked && root.hasAttribute(CONFIG.studioPageAttribute)) { root.removeAttribute(CONFIG.studioPageAttribute); }
    } catch (error) {}
    restyle(studio.row, "grid-template-columns", stacked ? "minmax(0, 1fr)"
      : "minmax(0, " + share + "fr) 12px minmax(0, " + (Math.round((1 - share) * 1000) / 1000) + "fr)");
    restyle(studio.row, "grid-template-rows", stacked ? "auto auto" : "auto");
    restyle(studio.settings, "grid-row", "1");
    restyle(studio.actions, "grid-column", stacked ? "1" : "3");
    restyle(studio.actions, "grid-row", stacked ? "2" : "1");
    restyle(studio.settings, "display", page === "watch" ? "none" : "flex");
    if (studio.loras) { pinStyle(studio.loras, "display", !stacked || page === "prompt" ? "flex" : "none"); }
    if (studio.chat) { restyle(studio.chat, "display", !stacked || page === "chat" ? "flex" : "none"); }
    if (studio.pages) { restyle(studio.pages, "display", stacked ? "flex" : "none"); }
    if (studio.divider) {
      restyle(studio.divider, "display", stacked ? "none" : "block");
      studio.divider.setAttribute("aria-valuenow", String(Math.round(share * 100)));
    }
    paintPages();
    // The prompt box: a share of the window inside its bounds; a page at a
    // time, the larger share 1.15.1 gave it, that page being the prompt's.
    var prompt = stacked ? Math.round(view * CONFIG.studioPromptStackedShare)
      : Math.min(CONFIG.studioPromptMaxPx, Math.round(view * CONFIG.studioPromptShare));
    restyle(studio.row, CONFIG.studioPromptHeightProperty, Math.max(CONFIG.studioPromptMinPx, prompt) + "px");
    footer(stacked);
    if (stacked) { fitPages(view); } else { fitColumns(view); }
  }

  // Generate at the window's foot: held there at its column's foot beside
  // the gallery, fixed there over a page, the progress over it.
  function footer(stacked) {
    var bar = studio.generate, progress = studio.progress;
    if (bar) {
      restyle(bar, "position", stacked ? "fixed" : "sticky");
      restyle(bar, "left", stacked ? "0px" : "auto");
      restyle(bar, "right", stacked ? "0px" : "auto");
      restyle(bar, "z-index", stacked ? "30" : "2");
      restyle(bar, "padding-left", stacked ? "8px" : null);
      restyle(bar, "padding-right", stacked ? "8px" : null);
    }
    if (progress) {
      restyle(progress, "position", stacked ? "fixed" : "static");
      restyle(progress, "left", stacked ? "0px" : "auto");
      restyle(progress, "right", stacked ? "0px" : "auto");
      restyle(progress, "z-index", stacked ? "30" : "auto");
      if (!stacked) { restyle(progress, "bottom", "auto"); }
    }
  }

  // Two columns: the conversation as tall as the window leaves under the
  // prompt, the gallery as tall as the window leaves the right column, and
  // the one scroller's three numbers (scrollPlan).
  function fitColumns(view) {
    var margin = CONFIG.studioGalleryMarginPx;
    restyle(studio.row, "padding-top", "0px");
    restyle(studio.row, "padding-bottom", "0px");
    restyle(studio.settings, "position", "sticky");
    restyle(studio.actions, "position", "sticky");
    var hold = 0;
    try { hold = Math.max(0, Math.round(studio.row.getBoundingClientRect().top + (window.pageYOffset || 0))); } catch (error) { hold = 0; }
    // What the page keeps under the row - its own padding at the foot - is
    // kept under the columns as well, so the page's last pixel is the right
    // column's last and a scroll never moves the two together over it.
    var room = Math.max(0, view - hold - trailing(studio.row));
    if (studio.chat) {
      var above = 0;
      try {
        var last = lastShown(studio.prompts);
        var gap = parseFloat(window.getComputedStyle(studio.settings).rowGap) || 0;
        above = last ? last.getBoundingClientRect().bottom - studio.settings.getBoundingClientRect().top + gap : 0;
      } catch (error) { above = 0; }
      restyle(studio.chat, "height", Math.max(CONFIG.studioChatMinPx, Math.round(room - above - margin)) + "px");
    }
    if (studio.media) {
      var height = Math.round(view * 0.6);
      try {
        var media = studio.media.getBoundingClientRect().height;
        var whole = studio.actions.getBoundingClientRect().height;
        height = Math.round(room - (whole - media) - margin);
      } catch (error) { height = Math.round(view * 0.6); }
      restyle(studio.media, "height", Math.max(CONFIG.studioGalleryMinPx, height) + "px");
    }
    var left = 0, right = 0;
    try {
      left = studio.settings.getBoundingClientRect().height;
      right = studio.actions.getBoundingClientRect().height;
    } catch (error) { left = 0; right = 0; }
    var plan = scrollPlan(left, right, room, hold);
    restyle(studio.settings, "top", plan.top + "px");
    restyle(studio.actions, "top", hold + "px");
    restyle(studio.row, "min-height", plan.minHeight + "px");
    if (studio.divider) {
      restyle(studio.divider, "top", hold + "px");
      restyle(studio.divider, "height", Math.max(48, Math.round(room - margin)) + "px");
    }
  }

  // What the page keeps under an element whose following siblings are all
  // out of the layout: every ancestor's bottom padding, border and margin.
  function trailing(element) {
    var total = 0;
    for (var node = element; node && node !== document.documentElement; node = node.parentElement) {
      try {
        var look = window.getComputedStyle(node);
        total += (parseFloat(look.paddingBottom) || 0) + (parseFloat(look.borderBottomWidth) || 0) + (parseFloat(look.marginBottom) || 0);
      } catch (error) {}
    }
    return total;
  }

  // The one scroller, as the Forge Assistant's split view has it
  // (model_chain_theme.js): `hold` is where both columns rest with the page
  // at its top and `room` the window under it. The left column is held once
  // its end meets the window's, the right one where it rests, and the row is
  // given the least height that lets the right column's part under the
  // window come into it once the left column is done - so a scroll moves one
  // column, never both.
  function scrollPlan(left, right, room, hold) {
    var below = Math.max(0, right - room);
    return { top: Math.round(Math.min(hold, hold + room - left)), minHeight: Math.round(left + below) };
  }

  // A page at a time: the bar along the window's top, the progress and
  // Generate along its foot, and the conversation and the gallery as tall as
  // the window leaves between them.
  function fitPages(view) {
    var margin = CONFIG.studioGalleryMarginPx;
    restyle(studio.settings, "position", "static");
    restyle(studio.actions, "position", "static");
    restyle(studio.settings, "top", "auto");
    restyle(studio.actions, "top", "auto");
    restyle(studio.row, "min-height", "0px");
    var top = 0, foot = 0, bar = 0;
    try { top = studio.pages ? studio.pages.getBoundingClientRect().height : 0; } catch (error) { top = 0; }
    try { bar = studio.generate ? studio.generate.getBoundingClientRect().height : 0; } catch (error) { bar = 0; }
    if (studio.progress) { restyle(studio.progress, "bottom", Math.round(bar) + "px"); }
    try { foot = bar + (studio.progress ? studio.progress.getBoundingClientRect().height : 0); } catch (error) { foot = bar; }
    restyle(studio.row, "padding-top", Math.round(top) + "px");
    restyle(studio.row, "padding-bottom", Math.round(foot + margin) + "px");
    var room = Math.max(0, view - top - foot);
    if (studio.chat) { restyle(studio.chat, "height", Math.max(CONFIG.studioGalleryMinPx, Math.round(room - 2 * margin)) + "px"); }
    if (studio.media) {
      var height = Math.round(room * 0.6);
      try { height = Math.round(room - (studio.gallery.getBoundingClientRect().height - studio.media.getBoundingClientRect().height) - 2 * margin); } catch (error) {}
      restyle(studio.media, "height", Math.max(CONFIG.studioGalleryMinPx, height) + "px");
    }
  }

  function scheduleStudio() {
    if (!studio || studio.frame) { return; }
    studio.frame = window.requestAnimationFrame(fitStudio);
  }

  function setSplit(value, save) {
    if (!studio) { return; }
    studio.split = clampSplit(value, rowWidth());
    fitStudio();
    if (save) { saveSplit(); }
  }

  function startStudioDrag(event) {
    if (!studio || studio.stacked) { return; }
    if (event.pointerType === "mouse" && event.button !== 0) { return; }
    event.preventDefault();
    studio.drag = { pointer: event.pointerId };
    try { studio.divider.setPointerCapture(event.pointerId); } catch (error) {}
    studio.divider.setAttribute("data-dragging", "true");
  }

  function moveStudioDrag(event) {
    if (!studio || !studio.drag || event.pointerId !== studio.drag.pointer) { return; }
    var box = null;
    try { box = studio.row.getBoundingClientRect(); } catch (error) { box = null; }
    if (!box || box.width <= 12) { return; }
    setSplit((event.clientX - box.left - 6) / (box.width - 12), false);
  }

  function endStudioDrag(event) {
    if (!studio || !studio.drag) { return; }
    if (event && event.pointerId !== undefined && event.pointerId !== studio.drag.pointer) { return; }
    var pointer = studio.drag.pointer;
    studio.drag = null;
    try { if (studio.divider.hasPointerCapture(pointer)) { studio.divider.releasePointerCapture(pointer); } } catch (error) {}
    studio.divider.removeAttribute("data-dragging");
    saveSplit();
  }

  function studioKey(event) {
    if (!studio) { return; }
    var step = event.shiftKey ? 0.1 : 0.02;
    var key = event.key;
    var next = key === "ArrowLeft" ? studio.split - step : key === "ArrowRight" ? studio.split + step
      : key === "Home" ? CONFIG.studioSplitMin : key === "End" ? CONFIG.studioSplitMax : null;
    if (next === null) { return; }
    event.preventDefault();
    setSplit(next, true);
  }

  function resetSplit(event) {
    if (event) { event.preventDefault(); }
    setSplit(CONFIG.studioSplit, true);
  }

  // The pictures the studio's frames and references hold now, in the order
  // the page shows them, for the Forge Assistant's conversation to offer one
  // of (bridge 1.20.0): WanGP's image galleries in the blocks before the
  // prompt that WanGP shows - the first block's first two the first and last
  // frames, every other one references. Read off the page; nothing is asked
  // of WanGP, and an address is the page's own, on Forge's origin.
  // Whether WanGP's page has put a node out of sight - an end frame the model
  // does not take, Gradio's class or display on it or on a block round it up
  // to its part - and not the studio, whose phone pages take whole parts out
  // by a rule on the part: a phone's Chat page hides the frames and they are
  // still what the conversation can be shown. A computed display is the
  // element's own, never an ancestor's, so the part's own rule is not read.
  function outOfPage(node, part) {
    for (; node && node !== part; node = node.parentElement) {
      var style = null;
      try { style = window.getComputedStyle(node); } catch (error) { style = null; }
      if (style && style.display === "none") { return true; }
    }
    if (!part) { return false; }
    if (part.classList && (part.classList.contains("hidden") || part.classList.contains("hide"))) { return true; }
    return !!(part.style && part.style.getPropertyValue("display") === "none");
  }

  function studioImages() {
    var found = [];
    if (!studio) { return found; }
    var references = 0;
    var frames = true;
    for (var i = 0; i < studio.inputs.length; i += 1) {
      var galleries = [];
      try { galleries = studio.inputs[i].querySelectorAll("." + CONFIG.studioMediaClass); } catch (error) { galleries = []; }
      if (!galleries.length) { continue; }
      for (var g = 0; g < galleries.length; g += 1) {
        var kind = frames && g === 0 ? "first" : (frames && g === 1 ? "last" : "reference");
        var shown = !outOfPage(galleries[g], studio.inputs[i]);
        if (!shown) { continue; }
        var pictures = [];
        try { pictures = galleries[g].querySelectorAll(".thumbnail-item img"); } catch (error) { pictures = []; }
        var seen = [];
        for (var p = 0; p < pictures.length; p += 1) {
          var src = String(pictures[p].currentSrc || pictures[p].src || "");
          if (!src || seen.indexOf(src) !== -1) { continue; }
          seen.push(src);
        }
        for (var n = 0; n < seen.length; n += 1) {
          var label = kind === "first" ? "First frame" : (kind === "last" ? "Last frame" : "Reference " + (references + 1));
          if (kind !== "reference" && seen.length > 1) { label += " " + (n + 1); }
          if (kind === "reference") { references += 1; }
          found.push({ kind: kind, index: n, label: label, src: seen[n] });
        }
      }
      frames = false;
    }
    return found;
  }

  // The video WanGP's gallery shows (bridge 1.21.0), for the conversation to
  // cut a clip of: {src, seconds}, else null. The one it plays - the gallery's
  // preview - then the one chosen in its strip, then the newest, which WanGP
  // puts last. An address on Forge's origin and nothing else: the parent asks
  // its own server for the file, which looks for it in WanGP's outputs and
  // nowhere else. Nothing is fetched or decoded here.
  function studioVideo() {
    var media = studio && studio.media ? studio.media : null;
    if (!media) { try { media = document.querySelector("#gallery"); } catch (error) { media = null; } }
    if (!media) { return null; }
    var picks = [".preview video", ".thumbnail-item.selected video"];
    for (var i = 0; i < picks.length; i += 1) {
      var found = null;
      try { found = media.querySelector(picks[i]); } catch (error) { found = null; }
      var answer = videoAnswer(found);
      if (answer) { return answer; }
    }
    var all = [];
    try { all = media.querySelectorAll(".thumbnail-item video"); } catch (error) { all = []; }
    for (var j = all.length - 1; j >= 0; j -= 1) {
      var last = videoAnswer(all[j]);
      if (last) { return last; }
    }
    return null;
  }

  function videoAnswer(video) {
    if (!video) { return null; }
    var src = "";
    try {
      src = String(video.currentSrc || video.src || video.getAttribute("src") || "");
      if (!src) {
        var source = video.querySelector("source[src]");
        src = source ? String(source.src || source.getAttribute("src") || "") : "";
      }
    } catch (error) { src = ""; }
    if (!src || src.indexOf("blob:") === 0) { return null; }
    var seconds = Number(video.duration);
    return { src: src, seconds: isFinite(seconds) && seconds > 0 ? seconds : 0 };
  }

  // The conversation's room while the studio is shown, else null.
  function studioChat() {
    return studio && studio.chat && studio.chat.isConnected !== false ? studio.chat : null;
  }

  // Everything the studio wrote, put back in the reverse of the order it was
  // written, and the bridge's own elements gone (the conversation's room is
  // kept aside for the next studio). The compact layout's own parts are
  // showChrome's. Ends the studio, if there is one, and answers where the
  // page had been scrolled to when it began (null without one), for
  // scrollBack.
  function clearStudio() {
    var current = studio;
    studio = null;
    if (current) {
      if (current.frame) { try { window.cancelAnimationFrame(current.frame); } catch (error) {} }
      [current.watch, current.guard, current.news].forEach(function (observer) {
        if (observer) { try { observer.disconnect(); } catch (error) {} }
      });
      window.removeEventListener("resize", scheduleStudio, false);
      [current.divider, current.pages, current.chat].forEach(function (node) {
        if (node && node.parentNode) { node.parentNode.removeChild(node); }
      });
      try { document.documentElement.removeAttribute(CONFIG.studioPageAttribute); } catch (error) {}
    }
    for (var i = studioHeld.length - 1; i >= 0; i -= 1) {
      var held = studioHeld[i];
      try {
        held.element.style.removeProperty(held.name);
        if (held.value) { held.element.style.setProperty(held.name, held.value, held.priority); }
        // An element that had no style attribute is left with none.
        if (held.bare && !held.element.style.length) { held.element.removeAttribute("style"); }
      } catch (error) {}
    }
    studioHeld = [];
    for (var j = 0; j < studioMarked.length; j += 1) {
      try { studioMarked[j].removeAttribute(CONFIG.studioAttribute); } catch (error) {}
    }
    studioMarked = [];
    return current ? current.scrolled : null;
  }

  window.__minipaintBridge = { deliver: deliver, theme: theme, layout: layout, studioImages: studioImages, studioChat: studioChat,
                               studioVideo: studioVideo };

  // The bridge's own dark palette until the parent says what it wears - the
  // same first paint a managed WanGP has always had.
  theme({ mode: CONFIG.themeModes[0], skin: CONFIG.skinBridge });
  style();
  watchTouches();
  window.addEventListener("message", onMessage, false);
})();
"""
