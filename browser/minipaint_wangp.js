/**
 * The WanGP side of the browser: one iframe, one channel, one bounded question.
 *
 * WanGP runs in its own process behind /wan2gp/ on this same origin, and what
 * it can accept right now is a fact about one browser page, not about the
 * server: Gradio keeps a session per page, so the model and the reference list
 * this Forge tab is looking at belong to the iframe in *this* document and
 * nowhere else. That is the whole reason this file exists. It talks to that one
 * iframe, by postMessage, and it refuses to answer from anything else - not
 * from a remembered list, not from a server-side default, not from a second
 * page's session. When there is no live iframe here there is no receiver, and
 * the Send menu says so instead of guessing.
 *
 * Every message is checked in both directions before it counts: the exact
 * origin of this page, the exact window the iframe owns, our protocol version,
 * a type that is legal for that direction, our channel id, a request id we are
 * waiting on, and a size under the shared ceiling. Anything else is dropped
 * without a reply and without a trace, because a message that fails any of
 * those is either a bug or somebody else's, and there is no third case. The
 * target origin is always this origin; "*" is never written here.
 *
 * The channel id is correlation, not authentication - code already running on
 * the Forge origin can read it like anything else on the page. What it buys is
 * that a message from a previous iframe load, a different page or the wrong
 * frame is recognised and ignored rather than acted on. When the iframe
 * reloads, the old channel is dead: a fresh handshake mints a new one, and any
 * request still waiting on the old one is failed rather than quietly re-aimed
 * at a session that never agreed to receive it.
 *
 * Nothing here polls. The handshake retries a bounded number of times after an
 * iframe load and then stops; a receiver query is one question with one
 * deadline; a send is one request with one acknowledgement. Two things do
 * outlive a call, and both are as narrow as they can be: the window's message
 * listener, which is how a bridge answers at all, and one observer on the
 * tab's own iframe container, because the moment WanGP's page appears in this
 * document is a moment nothing else announces. The document itself is never
 * watched and no tab is ever clicked to make any of this happen.
 */
window.minipaintWanGP = (function () {
    "use strict";

    /* -------------------------------------------------------------------- */
    /* The shared vocabulary. Mirrors minipaint_neo/wangp/protocol.py; the    */
    /* names, the ids and the ceilings are that file's, not this one's.       */
    /* -------------------------------------------------------------------- */

    const PROTOCOL = 5;

    const HELLO = "WANGP_BRIDGE_HELLO";
    const READY = "WANGP_BRIDGE_READY";
    const GET_RECEIVERS = "WANGP_GET_RECEIVERS";
    const RECEIVERS = "WANGP_RECEIVERS";
    const RECEIVE_IMAGE = "WANGP_RECEIVE_IMAGE";
    const RECEIVE_RESULT = "WANGP_RECEIVE_RESULT";
    const FOCUS_RECEIVER = "WANGP_FOCUS_RECEIVER";
    const THEME_STATE = "WANGP_THEME_STATE";
    const RUNTIME_STATE = "WANGP_RUNTIME_STATE";
    // Protocol 3: the queue. A request overlays a prompt and images on the
    // live page and asks it to add itself to WanGP's own queue; a
    // confirmation asks whether it landed. See minipaint.wangp.queue/v1.
    const QUEUE_REQUEST = "WANGP_QUEUE_REQUEST";
    const QUEUE_RESULT = "WANGP_QUEUE_RESULT";
    const QUEUE_CONFIRM = "WANGP_QUEUE_CONFIRM";
    const QUEUE_STATUS = "WANGP_QUEUE_STATUS";
    // Protocol 5: where the tasks this page admitted are in WanGP's queue.
    const QUEUE_TRACK = "WANGP_QUEUE_TRACK";
    const QUEUE_TRACKED = "WANGP_QUEUE_TRACKED";
    // Protocol 6: commit the live form so a server-composed job runs at it.
    const FORM_FLUSH = "WANGP_FORM_FLUSH";
    const FORM_FLUSHED = "WANGP_FORM_FLUSHED";
    // The heartbeat, and the WanGP page saying its form was touched. Both are
    // the script in the WanGP document speaking for itself; see protocol.py.
    const PING = "WANGP_PING";
    const PONG = "WANGP_PONG";
    const FORM_CHANGED = "WANGP_FORM_CHANGED";
    // Bridge 1.11.0: how much of WanGP's own page to show. Compact while the
    // assistant's focus mode gives this tab the whole window, a studio (bridge
    // 1.15.0) under its super focus; the page says what it settled on in a
    // LAYOUT_RESULT. See layout().
    const LAYOUT_STATE = "WANGP_LAYOUT_STATE";
    const LAYOUT_RESULT = "WANGP_LAYOUT_RESULT";
    // Bridge 1.14.0: the page's prompt, read or written from outside it, for
    // the assistant panel's prompt box on this tab. See prompt().
    const PROMPT_REQUEST = "WANGP_PROMPT_REQUEST";
    const PROMPT_RESULT = "WANGP_PROMPT_RESULT";
    // Bridge 1.17.0: a file's settings loaded into the page, for the
    // Clipboard's View Outputs. See loadSettings().
    const SETTINGS_REQUEST = "WANGP_SETTINGS_REQUEST";
    const SETTINGS_RESULT = "WANGP_SETTINGS_RESULT";
    // Bridge 1.18.0: the same request for a file's prompt and LoRAs alone.
    // See loadPromptAndLoras().
    const SETTINGS_ONLY_PROMPT_LORAS = "prompt_loras";
    const SETTINGS_LORAS_MAX = 999;

    const TO_BRIDGE = [HELLO, GET_RECEIVERS, RECEIVE_IMAGE, FOCUS_RECEIVER, THEME_STATE, QUEUE_REQUEST, QUEUE_CONFIRM, QUEUE_TRACK, FORM_FLUSH, PING, LAYOUT_STATE,
                       PROMPT_REQUEST, SETTINGS_REQUEST];

    //: THEME_STATE's vocabulary, as protocol.py spells it. `mode` is which of
    //: the bridge's built-in palettes is in force; `skin` is where the colours
    //: come from - this page's own, sampled here (SKIN_HOST), the bridge's
    //: built-in ones (SKIN_BRIDGE), or none, WanGP untouched (SKIN_OFF); and a
    //: palette is one solid colour per slot, sent only for the host skin.
    const THEME_DARK = "dark";
    const THEME_LIGHT = "light";
    const SKIN_HOST = "host";
    const SKIN_BRIDGE = "bridge";
    const SKIN_OFF = "off";
    const THEME_SKINS = [SKIN_HOST, SKIN_BRIDGE, SKIN_OFF];
    const PALETTE_SLOTS = ["ink", "ink-dim", "page", "panel", "raised", "line", "line-soft", "accent", "accent-ink"];
    const COLOUR_RE = /^(#[0-9a-fA-F]{3,8}|(rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch|color)\([-0-9a-zA-Z.%,/ ]{1,80}\))$/;
    //: What is read off this page: the text, the page colour and the accent,
    //: from Gradio's own theme variables, first choice first, so a Forge
    //: theme that sets them - Lobe does - is what the WanGP page ends up
    //: wearing. A slot that resolves to nothing solid (a gradient, a variable
    //: nobody set) is left out, and the bridge keeps its own default for it.
    //:
    //: The SURFACES are not read; they are derived (SURFACE_STEPS). Gradio's
    //: variables for them say what the theme's base declares, not what the
    //: page shows: Lobe paints its blocks and inputs with rules of its own and
    //: leaves --block-background-fill and --input-background-fill at Gradio's
    //: defaults, which put slate inputs and no group boxes on a black WanGP
    //: page. What the page shows is its colour and its ink, and the surfaces
    //: between them are steps of the one towards the other.
    const PALETTE_SOURCES = {
        "ink": ["--body-text-color"],
        "ink-dim": ["--body-text-color-subdued", "--body-text-color"],
        "page": ["--body-background-fill", "--background-fill-primary"],
        "accent": ["--color-accent", "--button-primary-background-fill"],
        "accent-ink": ["--button-primary-text-color"]
    };
    //: The surfaces, each a step of luminance from its base towards the ink:
    //: a group's box on the page, an input or a button on the box, a hovered
    //: or selected one, and a border. The steps are Lobe's night mode as
    //: measured - #141414 boxes on black, #222 inputs, #3c3c3c borders - and
    //: read the same way from a light page, towards its dark ink.
    const SURFACE_STEPS = [["panel", "page", 0.08], ["raised", "panel", 0.05],
                           ["line-soft", "raised", 0.04], ["line", "raised", 0.10]];
    //: What a browser computes for "no colour at all".
    const TRANSPARENT_RE = /^rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*0\s*\)$/;
    //: The page's typeface, as protocol.py spells it: a font-family list, and
    //: one plain @font-face block whose url() is http(s) or root-relative.
    const FONT_LIST_RE = /^[-A-Za-z0-9'"][-A-Za-z0-9 _'",.]{0,999}$/;
    const FONT_FACE_RE = /^@font-face\s*\{[-A-Za-z0-9 _'",.:;/()%+#?=&@~\n\t]{1,4000}\}$/;
    const FONT_URL_RE = /url\(\s*['"]?([^'")]*)/g;
    const MAX_FONT_FACES = 48;
    const MAX_FONT_BYTES = 48 * 1024;
    //: A stylesheet another origin serves - a CDN's webfont CSS, which is
    //: where the Lobe theme's HarmonyOS Sans and Hack come from - cannot be
    //: read through this page's CSSOM. It is read once more over CORS, with a
    //: deadline, at most MAX_FONT_SHEETS of them, and remembered for the life
    //: of the page; one that could not be read is tried again after
    //: FONT_SHEET_RETRY_MS, at the next time the theme is sent.
    const FONT_SHEET_TIMEOUT_MS = 4000;
    const FONT_SHEET_RETRY_MS = 120000;
    const MAX_FONT_SHEETS = 12;
    //: What was read, per sheet address: {state: pending|read|failed, faces:
    //: [{family, face}], why, at}. Page-lifetime, like the sheets themselves.
    const FONT_SHEETS = new Map();
    const TO_PARENT = [READY, RECEIVERS, RECEIVE_RESULT, RUNTIME_STATE, QUEUE_RESULT, QUEUE_STATUS, QUEUE_TRACKED, FORM_FLUSHED, PONG, FORM_CHANGED,
                       PROMPT_RESULT, LAYOUT_RESULT, SETTINGS_RESULT];
    //: LAYOUT_RESULT's vocabulary, as protocol.py spells it.
    const LAYOUTS = ["whole", "compact", "studio"];
    const LAYOUT_MISSING = ["", "form", "prompt", "actions", "progress", "error"];
    const MAX_LAYOUT_PARTS = 4096;

    // The flush outcomes, as protocol.py names them.
    const FLUSH_REQUESTED = "requested";
    const FLUSH_COMMITTED = "committed";
    const FLUSH_UNCHANGED = "unchanged";
    const FLUSH_UNAVAILABLE = "unavailable";
    const FLUSH_SUPPRESSED = "suppressed";
    // Long enough for a Gradio round trip on a loaded page, short enough that
    // a press never feels like it hung.
    //
    // It is deliberately not generous, because the case that spends the whole
    // budget is the ORDINARY one: a user who changed nothing since the last
    // commit produces an identical form, so the recorded fingerprint never
    // moves however long anyone waits. That answer is ``unchanged``, and
    // ``unchanged`` is a success - the record already matches the live form,
    // which is all the job needed. Waiting longer only taxes the common press
    // to shorten a race that is already bounded and already harmless.
    const FLUSH_BUDGET_MS = 900;
    const FLUSH_POLL_MS = 75;
    const FLUSH_CALL_TIMEOUT_MS = 8000;
    // Saving as the form changes. The form is committed this long after the
    // last change notice, and one look is taken this long after that press at
    // whether the record moved: one press and one look, because a save nobody
    // is waiting on has no business polling.
    const SAVE_QUIET_MS = 1000;
    const SAVE_SETTLE_MS = 400;
    // A send waits at most this long, in all, for WanGP to save what is on
    // its screen, and past it goes with WanGP's last saved settings and says
    // so. The poll inside stops a little sooner, so that "nothing moved" is
    // told apart from "nobody answered".
    const SEND_SAVE_BUDGET_MS = 2000;
    const SEND_POLL_BUDGET_MS = 1700;
    // The outcomes after which WanGP's record holds what the press covered.
    const SAVED = [FLUSH_COMMITTED, FLUSH_UNCHANGED, FLUSH_REQUESTED];

    const RECEIVER_IDS = ["start_frame", "end_frame", "reference", "control_image", "positioned_ref", "style_ref"];
    const ROLES = ["start", "end", "reference", "control", "positioned", "style"];
    const OPERATIONS = ["replace", "append"];
    const DEFAULT_MENU_LABELS = {
        start_frame: "Send Image to WanGP Start Frame",
        end_frame: "Send Image to WanGP End Frame",
        reference: "Send Image to WanGP Reference",
        control_image: "Send Image to WanGP Control Image",
        positioned_ref: "Send Image to WanGP Positioned Reference",
        style_ref: "Send Image to WanGP Style Reference"
    };
    const VERIFICATION_LEVELS = ["byte-identical", "pixel-equivalent", "structurally verified"];

    const MAX_ENVELOPE_BYTES = 256 * 1024;
    const RECEIVER_QUERY_TIMEOUT_MS = 10000;
    // How long an answer is still taken after its query timed out. The menu
    // has already said "did not answer in time"; an answer inside this window
    // corrects it in place rather than being thrown away.
    const LATE_ANSWER_GRACE_MS = 60000;
    const RECEIVE_TIMEOUT_MS = 30000;
    // The queue's two round trips, and the bounded confirmation schedule:
    // once at once, then a short sequence, then never again. No timer
    // outlives the call that started it.
    const QUEUE_REQUEST_TIMEOUT_MS = 30000;
    const QUEUE_CONFIRM_TIMEOUT_MS = 10000;
    const QUEUE_TRACK_TIMEOUT_MS = 10000;
    // A prompt read or write is one Gradio round trip on the WanGP page, like
    // a confirmation: no file, no task, nothing to wait out but the queue.
    const PROMPT_TIMEOUT_MS = 10000;
    //: How long a settings load may take to be answered. WanGP reads the file's
    //: settings and, for a video, the source pictures it embeds - a read of a
    //: few megabytes of metadata at most - before it answers.
    const SETTINGS_TIMEOUT_MS = 20000;
    const QUEUE_CONFIRM_DELAYS_MS = [0, 100, 300, 700, 1500, 3000];
    const PROMPT_MAX_CHARS = 12000;
    const MAX_QUEUE_REFERENCES = 16;
    const QUEUE_FIELDS = ["prompt", "start", "end", "references"];
    const ADMISSIONS = ["requested", "duplicate", "refused"];
    const QUEUE_STATUSES = ["pending", "queued", "started", "refused", "expired"];
    // Protocol 4: whether a request may start a generation. Omitted means
    // "auto"; the bridge decides inside WanGP from WanGP's own flag.
    const START_MODES = ["auto", "never"];
    const START_ANSWERS = ["auto", "never", "unknown"];
    const ROUTES = ["generate", "queue"];
    // Protocol 5: what a track answer says of one request's task.
    const TRACK_STATES = ["waiting", "generating", "finished", "unknown"];
    const MAX_TRACKED_REQUESTS = 32;
    const MODEL_TYPE_RE = /^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,119}$/;

    // A handoff id and a channel id have one shape each, and a value that is
    // not exactly that shape is refused rather than repaired. See handoff.py.
    const HEX32 = /^[0-9a-f]{32}$/;
    const REVISION_RE = /^[0-9a-f]{8,64}$/;
    // What may pass for a failure code coming back from the bridge: the shape
    // errors.py uses, so a bridge cannot hand the menu a sentence to display.
    const CODE_RE = /^[A-Z][A-Z0-9_]{2,59}$/;
    const OPAQUE_RE = /^[A-Za-z0-9._:-]{1,128}$/;

    /* The failure codes this file can produce. errors.py owns the sentences;
     * these are the codes the menu and the send log agree on. */
    const IFRAME_NOT_READY = "IFRAME_NOT_READY";
    const BRIDGE_SESSION_MISMATCH = "BRIDGE_SESSION_MISMATCH";
    const RECEIVER_QUERY_TIMEOUT = "RECEIVER_QUERY_TIMEOUT";
    const NO_ACTIVE_RECEIVER = "NO_ACTIVE_RECEIVER";
    const UNKNOWN_RECEIVER = "UNKNOWN_RECEIVER";
    const STALE_RECEIVER_STATE = "STALE_RECEIVER_STATE";
    const RECEIVER_DISABLED = "RECEIVER_DISABLED";
    const RECEIVER_LIMIT_REACHED = "RECEIVER_LIMIT_REACHED";
    const RECEIVER_VERIFY_FAILED = "RECEIVER_VERIFY_FAILED";
    const HANDOFF_INVALID_ID = "HANDOFF_INVALID_ID";
    const WANGP_RESTARTED = "WANGP_RESTARTED";
    const INTERNAL_ERROR = "INTERNAL_ERROR";
    const BRIDGE_COMPONENT_INCOMPATIBLE = "BRIDGE_COMPONENT_INCOMPATIBLE";
    const REQUEST_INVALID = "REQUEST_INVALID";
    const REQUEST_ID_CONFLICT = "REQUEST_ID_CONFLICT";
    const PROMPT_TOO_LONG = "PROMPT_TOO_LONG";
    const QUEUE_BUSY = "QUEUE_BUSY";
    const QUEUE_REQUEST_REFUSED = "QUEUE_REQUEST_REFUSED";
    const ADMISSION_UNCONFIRMED = "ADMISSION_UNCONFIRMED";
    const WANGP_VALIDATION_REFUSED = "WANGP_VALIDATION_REFUSED";
    const MODEL_CHANGED = "MODEL_CHANGED";

    // The few sentences this side needs before the server can supply one. The
    // wording is errors.py's, kept short enough for a menu line.
    const MESSAGES = {
        IFRAME_NOT_READY: "Open the WanGP tab and choose an input.",
        BRIDGE_SESSION_MISMATCH: "That WanGP page is no longer the one this send was prepared for.",
        RECEIVER_QUERY_TIMEOUT: "WanGP did not answer in time.",
        NO_ACTIVE_RECEIVER: "This WanGP model takes no image.",
        UNKNOWN_RECEIVER: "WanGP does not have that input.",
        STALE_RECEIVER_STATE: "The WanGP input changed; reopen Send to.",
        RECEIVER_DISABLED: "That WanGP input is not active right now.",
        RECEIVER_LIMIT_REACHED: "That WanGP input is full.",
        RECEIVER_VERIFY_FAILED: "WanGP took an image, but it could not be confirmed as the one that was sent.",
        HANDOFF_INVALID_ID: "That is not a handoff this extension made.",
        WANGP_RESTARTED: "WanGP restarted while the image was on its way.",
        INTERNAL_ERROR: "The WanGP integration hit an unexpected problem.",
        BRIDGE_COMPONENT_INCOMPATIBLE: "This WanGP bridge needs to be reinstalled or updated.",
        REQUEST_INVALID: "That queue request is not one this extension can carry.",
        REQUEST_ID_CONFLICT: "That request id was already used for a different request.",
        PROMPT_TOO_LONG: "The prompt is longer than WanGP queue requests allow (12000 characters).",
        QUEUE_BUSY: "WanGP is still taking the previous queue request; try again in a moment.",
        QUEUE_REQUEST_REFUSED: "WanGP did not take the queue request.",
        ADMISSION_UNCONFIRMED: "WanGP did not confirm that the request was added to the queue.",
        WANGP_VALIDATION_REFUSED: "WanGP declined the queue request; check the WanGP page for details.",
        MODEL_CHANGED: "The WanGP page moved to another model after the prompt was enhanced for it; retry to enhance it for the current model."
    };

    /* The tab's own elements. The tab builds these once and only changes what
     * is visible, so finding them is a lookup, never a watch. */
    const IFRAME_ROOT_ID = "wangp_iframe_root";
    const IFRAME_ID = "wangp_iframe";
    //: The tab's panel - Forge's `#tab_wangp` - is found from the root, never
    //: by id, and marked with this so the stylesheet parks it whatever a
    //: host named it. See watchTabPanel.
    const TAB_PANEL_CLASS = "minipaint-wangp-tab";
    //: The class SD-Neo-ModelSwitchRefiner's assistant puts on the tab's panel
    //: while its focus mode has given that panel the whole window. The
    //: stylesheet's rule of the same name makes the frame all of it; the
    //: sizer below reads it to leave nothing under the frame. The name is the
    //: contract with that extension (docs/wangp/CONTRACTS.md).
    const FOCUS_ROOT_CLASS = "forge-assistant-focus-root";
    //: The class the same assistant adds beside it under its super focus: the
    //: WanGP page is then a studio - its prompt in one column, its Generate,
    //: its progress and its gallery in the other, and nothing else (bridge
    //: 1.15.0, laid out again in 1.15.1). The same contract.
    const STUDIO_CLASS = "forge-assistant-wangp-studio";
    //: The panel's width in its place, kept across a park so the WanGP
    //: page's layout never changes with the tab. See keepPanelWidth.
    const PARKED_WIDTH_PROPERTY = "--minipaint-wangp-parked-width";
    // The tab mints the channel id per iframe load and puts it in a hidden
    // textbox rather than in the iframe's URL, so that "which session is this"
    // and "where do the bytes go" stay two separate facts. The attributes are
    // the fallback for a page that hands it over some other way.
    const CHANNEL_ELEM_ID = "wangp_channel";
    // The tab's own opinion of which of its four views is showing, as JSON.
    // The tab writes it on every repaint, so it is how this side learns what
    // the server decided without asking over a second channel.
    const STATE_ELEM_ID = "wangp_state";
    // The tab's hidden Refresh, wired to ui.py show(): repaint from what is
    // true now, and start nothing. Never Open, which starts a process.
    const REFRESH_ELEM_ID = "wangp_refresh_request";
    const BROWSER_CHECK_ELEM_ID = "wangp_browser_check";
    const SESSION_ELEM_ID = "wangp_session";
    const CHANNEL_ATTRIBUTE = "data-minipaint-channel";
    const INSTANCE_ATTRIBUTE = "data-minipaint-instance";

    /* What the tab's state box says about whether an iframe belongs on the
     * page at all. Three answers and not two: the tab clears the iframe on
     * purpose whenever it paints setup, starting or error, so a missing
     * iframe is only a fault when the tab still says it wants one - and a
     * state this side cannot read is not permission to guess either way. */
    const WAN_VIEW_IFRAME = "iframe";
    const WAN_VIEW_NON_IFRAME = "non_iframe";
    const WAN_VIEW_UNKNOWN = "unknown";
    //: The views ui.py can paint. Anything else is a build newer than this
    //: file, and is read as UNKNOWN rather than forced into one of these.
    const NON_IFRAME_VIEWS = ["setup", "starting", "error"];

    // The element the browser writes its one recovery notice into, and the
    // class the stylesheet dresses it with. One id, so clearing it is exact.
    const RECOVERY_NOTICE_ID = "minipaint-wangp-recovery-notice";
    const RECOVERY_NOTICE_CLASS = "minipaint-wangp-recovery";
    //: The only text that notice ever carries. Never a server string, never a
    //: message payload, never an error detail - see section 23.
    const RECOVERY_NOTICE_TEXT =
        "The WanGP controls in this page could not be reconnected automatically. "
        + "Any job already accepted by the server may still be running. Avoid restarting "
        + "WanGP or Forge while it is working. If the controls remain unavailable, "
        + "refresh this browser page only as a last resort.";

    /* Which replies belong to a request that may have CHANGED something on
     * the WanGP side by the time this page stopped waiting for the answer.
     *
     * The distinction is not which error code comes back, it is who answered.
     * WanGP declining is an answer and a refusal; this page giving up is not
     * an answer at all, and reporting it as a refusal invites the user to
     * press again on work that may already be queued. So a give-up settles
     * these two with an explicit unconfirmed marker instead. See section 14.
     *
     * FORM_FLUSHED is deliberately not here: it writes the live form, but it
     * admits no task, starts no generation, and nothing downstream turns its
     * result into a terminal outbox state. If that ever changes it joins this
     * list. */
    const MUTATING_REPLIES = [QUEUE_RESULT, RECEIVE_RESULT];

    /* What an abandoned one of those says to a person. The code is
     * ADMISSION_UNCONFIRMED either way - it is the word the server already
     * knows and the one the outbox spends on its safe branch - but the
     * sentence is the operation's own, because "added to the queue" describes
     * nothing that an image send was doing. */
    const UNCONFIRMED_SENTENCES = {};
    UNCONFIRMED_SENTENCES[QUEUE_RESULT] = MESSAGES.ADMISSION_UNCONFIRMED;
    UNCONFIRMED_SENTENCES[RECEIVE_RESULT] =
        "WanGP did not confirm the image, and it may still have arrived. Check the WanGP page before sending it again.";

    // How often the container is looked for before this file gives up on the
    // page having a WanGP tab at all, in milliseconds. Six lookups and then
    // nothing, ever - the container is built with the page, so not finding it
    // by now means this build has no tab to find.
    const ROOT_LOOKUPS = [0, 200, 800, 2000, 5000, 9000];

    // How long the parent keeps offering a handshake after an iframe load, in
    // milliseconds between attempts. WanGP's own Gradio app can take a while
    // to run its scripts, so the last attempts are far apart - and then it
    // stops. A menu that finds no session re-arms one round; nothing repeats
    // on its own.
    const HELLO_DELAYS = [200, 500, 1200, 2500, 5000, 7000, 9000];

    const S = {
        frame: null,
        channelId: "",
        instanceId: "",
        bridgeSession: "",
        bridgeVersion: "",
        ready: false,
        model: null,
        receivers: [],
        revision: "",
        pending: new Map(),
        authProbe: null,
        query: null,
        helloTimer: null,
        helloStep: 0,
        listening: false,
        watcher: null,
        //: The node S.watcher is bound to. Kept so that a root Forge REPLACED
        //: rather than emptied can be noticed: an observer on a detached node
        //: never fires again and never says so. See rebindRoot().
        watcherRoot: null,
        //: One repair cycle's worth of bookkeeping, and nothing that outlives
        //: the page. No storage, no coordinator, no state machine: while the
        //: tab is healthy every one of these stays at its resting value and
        //: nothing reads them.
        recovery: {
            active: false,      //: single-flight: one cycle, never two
            reason: "",         //: why this one started, for the log line
            startedAt: 0,       //: for duration_ms
            pressed: false,     //: whether this cycle pressed Refresh
            warningShown: false,//: one notice per unresolved episode
            graceTimer: 0,      //: the one-shot absence grace
            deadline: null      //: the visibility-aware arrival budget
        },
        //: Whether the one boot-time press of the tab's Refresh has happened.
        //: See watchRoot.
        bootRepainted: false,
        //: The runtime-frame press: when the last one happened, the timer for
        //: the next, and what the server said last. See onRuntimeFrame.
        runtimePress: { at: 0, timer: 0, running: null },
        lastCode: "",
        theme: "",
        // Whether the bridge hides WanGP's title, tab strip and model row on
        // request (its READY said `layout_compact`), whether it lays the page
        // out as a studio (`layout_studio`, bridge 1.15.0), what it was last
        // told ("whole", "compact" or "studio") and under which request, what
        // it answered it shows and did not find, and what the journal last
        // said about it. See layout().
        layout: false,
        layoutStudio: false,
        layoutSent: null,
        layoutRequest: "",
        layoutShown: null,
        layoutMissing: "",
        layoutSaid: "",
        studioRefusedSaid: false,
        // Bridge 1.20.0: whether the studio has a room for the Forge
        // Assistant's conversation (`studio_chat`), and the room the page
        // last said it shows - an element of the WanGP page's own document -
        // or null. See announceStudio().
        studioChat: false,
        studioSlot: null,
        // Bridge 1.21.0: whether the page says which video its gallery shows
        // (`studio_video`), for the conversation to cut a clip of. See
        // studioVideo().
        studioVideo: false,
        // Whether the bridge in this page can take a queue request at all: the
        // handshake says, and a build that lacks a queue-critical component
        // says no while still taking an image send.
        queue: false,
        // Protocol 4: whether it can start a generation (its generate trigger
        // resolved), and whether WanGP was generating at the last answer -
        // true, false, or null for a build that cannot say.
        start: false,
        generationRunning: null,
        // Protocol 5: whether it can say where admitted tasks are in the queue.
        track: false,
        // Whether it answers the heartbeat, and whether it says when its form
        // is touched. A bridge that never said either is never pinged, and a
        // form it never reports on is never taken to be saved already.
        ping: false,
        formWatch: false,
        // Bridge 1.8.0: whether the bridge reports the page's Gradio session
        // with every answer, and guards it. See noteSession.
        session: false,
        // Bridge 1.14.0: whether it reads and writes the page's prompt for
        // the assistant panel. See prompt().
        promptEdit: false
    };

    //: The proactive flush's own state, declared here rather than beside the
    //: functions that use it because those run from events - a ready
    //: acknowledgement, a visibility change - and nothing guarantees this
    //: file has finished loading when one arrives. See flushProactively.
    const PROACTIVE_GAP_MS = 1500;

    const P = {
        //: null until the server says. Never assumed: committing a form that
        //: nothing reads is work done on the user's card for nobody.
        wanted: null,
        running: false,
        lastAt: 0,
        //: On screen is the tab selected AND the frame intersecting the
        //: viewport; a parked frame does the second without the first. See
        //: syncOnScreen.
        onScreen: null,
        intersecting: null,
        observer: null,
        //: Change notices from the WanGP page, counted. A save remembers the
        //: count it covered, so a notice that lands while it runs is not lost.
        changes: 0,
        //: Whether WanGP's record holds everything this page has been told
        //: changed: true after a save that covered every notice, false after
        //: a notice, and false for a bridge session nothing was saved from.
        current: false,
        //: The quiet second after the last notice. See onFormChanged.
        changeTimer: 0,
        //: How many saves the form's changes have made, for a bug report.
        saves: 0,
        //: Whether the last save's bridge counts WanGP's saves (1.16.0), so a
        //: save is seen to land: from such a bridge every send saves first,
        //: because a save then costs a moment and no notice can be missed.
        counted: false,
        //: The WanGP page's own change notices alone - a person's hand on its
        //: form - without the prompt writes this page made. What the assistant
        //: panel's prompt box reads to know the page's prompt may have moved
        //: under it. See prompt().
        touched: 0
    };

    //: The tab's panel: whether Forge has the WanGP tab selected, and how
    //: long its page has been parked. See watchTabPanel.
    const T = {
        panel: null,
        observer: null,
        //: null until a panel has been found and read. A page without one -
        //: an unusual host, a harness - is treated as always selected.
        selected: null,
        parkedAt: 0,
        parks: 0,
        //: The WanGP page's frame counts when it was parked, so the return
        //: can say what the page did meanwhile.
        framesAtPark: null
    };

    /* ------------------------------------------------------------------ */
    /* Shapes                                                                */
    /* ------------------------------------------------------------------ */

    function hex32() {
        const bytes = new Uint8Array(16);
        if (window.crypto && typeof window.crypto.getRandomValues === "function") {
            window.crypto.getRandomValues(bytes);
        } else {
            // Not a secret (section 13.3), only an id two frames must agree on.
            for (let k = 0; k < bytes.length; k++) { bytes[k] = Math.floor(Math.random() * 256); }
        }
        let text = "";
        for (const byte of bytes) { text += byte.toString(16).padStart(2, "0"); }
        return text;
    }

    function text(value, limit) {
        return typeof value === "string" ? value.slice(0, limit || 200) : "";
    }

    function code(value) {
        const word = text(value, 60);
        return CODE_RE.test(word) ? word : "";
    }

    function sentence(failure) {
        return MESSAGES[failure] || MESSAGES.INTERNAL_ERROR;
    }

    function failure(failureCode, detail) {
        S.lastCode = failureCode;
        return { ok: false, code: failureCode, message: sentence(failureCode), detail: text(detail, 200) };
    }

    /** The size of an envelope as the shared ceiling counts it. A value that
     * cannot even be stringified is over every limit there is. */
    function envelopeBytes(value) {
        let serialised;
        try {
            serialised = JSON.stringify(value);
        } catch (e) {
            return Infinity;
        }
        if (typeof serialised !== "string") { return Infinity; }
        if (typeof TextEncoder === "function") {
            try { return new TextEncoder().encode(serialised).length; } catch (e) { /* fall through */ }
        }
        return serialised.length * 2;
    }

    /**
     * One receiver descriptor as the menu will use it, or null. The bridge
     * has already normalised this with its own copy of protocol.py; it is
     * done again here because a descriptor the parent cannot fully account
     * for must not become a clickable destination. An unknown id, an unknown
     * operation or an unknown role means "do not offer this".
     */
    function normaliseReceiver(raw) {
        if (!raw || typeof raw !== "object") { return null; }
        const id = raw.id;
        if (RECEIVER_IDS.indexOf(id) === -1) { return null; }
        if (OPERATIONS.indexOf(raw.operation) === -1) { return null; }
        if (ROLES.indexOf(raw.role) === -1) { return null; }

        const count = Number.isFinite(raw.count) ? Math.trunc(raw.count) : 0;
        const maxCount = Number.isFinite(raw.max_count) ? Math.trunc(raw.max_count) : null;
        const full = maxCount !== null && count >= maxCount;
        const label = text(raw.label, 80) || id.replace(/_/g, " ");
        const enabled = raw.enabled !== false && raw.visible !== false && !full;
        // Switched on right now, as opposed to offered because the model
        // allows it; a bridge that predates the distinction only ever offered
        // what was switched on, so its silence means "selected".
        const selected = raw.selected === undefined ? enabled : raw.selected === true;
        const switchToken = (typeof raw.switch === "string" && /^[a-z_]{1,40}$/.test(raw.switch)) ? raw.switch : "";
        return {
            id: id,
            role: raw.role,
            label: label,
            menu_label: text(raw.menu_label, 120) || DEFAULT_MENU_LABELS[id] || ("Send Image to WanGP " + label),
            operation: raw.operation,
            enabled: enabled,
            count: count,
            max_count: maxCount,
            full: full,
            focus_hint: text(raw.focus_hint, 120),
            reason_code: code(raw.reason_code),
            selected: selected,
            switch: enabled && !selected ? switchToken : ""
        };
    }

    /** The list in the order the ids are declared, so two openings that
     * describe the same state cannot reshuffle the menu. */
    function normaliseReceivers(raw) {
        if (!Array.isArray(raw)) { return []; }
        const seen = {};
        for (const item of raw) {
            const descriptor = normaliseReceiver(item);
            if (descriptor && !seen[descriptor.id]) { seen[descriptor.id] = descriptor; }
        }
        return RECEIVER_IDS.filter(function (id) { return !!seen[id]; }).map(function (id) { return seen[id]; });
    }

    function normaliseModel(raw) {
        if (!raw || typeof raw !== "object") { return null; }
        return { label: text(raw.label, 120), type: text(raw.type, 120), family: text(raw.family, 60), architecture: text(raw.architecture, 120) };
    }

    /* ------------------------------------------------------------------ */
    /* The iframe                                                            */
    /* ------------------------------------------------------------------ */

    function app() {
        try {
            if (typeof gradioApp === "function") { return gradioApp() || document; }
        } catch (e) { /* fall through */ }
        return document;
    }

    /** The tab's iframe, if this build has the tab and the tab has built it. */
    function frameElement() {
        const scope = app();
        const direct = scope.getElementById ? scope.getElementById(IFRAME_ID) : null;
        if (direct && direct.tagName === "IFRAME") { return direct; }
        const root = rootElement();
        return root ? root.querySelector("iframe") : null;
    }

    /**
     * What the bridge's frame timer is doing inside the iframe, as one line.
     *
     * Why this is worth reporting at all: Gradio schedules every event trigger
     * inside requestAnimationFrame and gates it on a component-update flush
     * that is itself scheduled the same way. A document the browser is not
     * rendering - this iframe, whenever the WanGP tab is not the one on screen
     * - is given no frames, so the flush never runs and every bridge request
     * queues up behind it until somebody opens the tab. The bridge puts a
     * timer behind each frame to keep that moving, but it only covers Gradio's
     * own flush when it was installed in the page head, before Gradio captured
     * requestAnimationFrame. When it lands late instead, the queue stalls
     * exactly as described and nothing anywhere says why.
     *
     * The iframe is same-origin - it is served through this Forge's own
     * /wan2gp/ - so the handle the timer leaves on its window can simply be
     * read. A build where that is not true says so and costs nothing.
     */
    function frameTimerNote() {
        try {
            const frame = frameElement();
            const view = frame && frame.contentWindow;
            const handle = view && view.__minipaintFrames;
            if (!handle) {
                return "frames: no timer handle on the WanGP page - a hidden tab's requests may wait for the tab to be opened";
            }
            const where = handle.installed === "head"
                ? "in the page head (Gradio's own flush is covered)"
                : "installed late - Gradio's own flush is NOT covered, so a hidden tab's requests wait for the tab to be opened";
            return "frames: timer " + where
                + "; " + (handle.timedFrames || 0) + " run by timer, " + (handle.nativeFrames || 0) + " by the browser";
        } catch (e) {
            return "frames: the WanGP page's frame state could not be read (" + String(e && e.name || e).slice(0, 40) + ")";
        }
    }

    /** A hidden textbox of the WanGP tab, by id. Values, never URLs. */
    function box(elementId) {
        const scope = app();
        return scope.querySelector ? scope.querySelector("#" + elementId + " textarea") : null;
    }

    /**
     * Which of its four views the tab says it is showing, as one of three
     * answers.
     *
     * Three and not two, because a missing iframe is not by itself a fault.
     * The tab clears the iframe on purpose every time it paints setup,
     * starting or error - that is what those views ARE - so "the iframe is
     * gone" only means something once this side knows whether the tab still
     * wants one. And when the answer cannot be read at all, that is its own
     * third case rather than a guess: pressing Refresh on a page whose state
     * is unreadable reloads whatever WanGP was doing inside a frame that may
     * have been perfectly healthy, and calling it NON_IFRAME instead would
     * claim the server made a decision nobody saw it make.
     *
     * The VIEW field, never the STATE field. They sit side by side in the
     * same JSON and only one of them answers this question: a WanGP that a
     * bridge complaint has degraded is state DEGRADED and view iframe,
     * because the frame is genuinely usable and only the intelligent Send is
     * switched off. Reading STATE would file that tab as unrecognised, refuse
     * to repair its iframe, and warn a user whose tab was working.
     *
     * Pure, cheap, and safe to call as often as the cycle needs to.
     */
    function readWanGpView() {
        const raw = box(STATE_ELEM_ID);
        // Not an empty value: the box is born holding the real view's JSON
        // (ui.py builds it that way), so in practice this is the element
        // being absent from the DOM altogether - which is also the shape that
        // says the whole WanGP subtree went, not just the frame.
        if (!raw || !raw.value) { return WAN_VIEW_UNKNOWN; }
        let view = "";
        try {
            const state = JSON.parse(raw.value);
            view = state && typeof state.view === "string" ? state.view : "";
        } catch (e) {
            return WAN_VIEW_UNKNOWN;
        }
        if (view === WAN_VIEW_IFRAME) { return WAN_VIEW_IFRAME; }
        if (NON_IFRAME_VIEWS.indexOf(view) !== -1) { return WAN_VIEW_NON_IFRAME; }
        // A fifth view from a build newer than this file. Not a case today,
        // and deliberately read as "cannot prove it is safe" rather than as
        // either of the two answers that authorise an action.
        return WAN_VIEW_UNKNOWN;
    }

    /** The tab's iframe container, if the tab is still in the page at all. */
    function rootElement() {
        const scope = app();
        return scope.querySelector ? scope.querySelector("#" + IFRAME_ROOT_ID) : null;
    }

    /** Write one of those the way a user would, so Gradio sees the change. */
    function writeBox(elementId, value) {
        const target = box(elementId);
        if (!target) { return false; }
        // Through the host's own accessor, not a plain assignment: see
        // window.minipaintWriteInput in javascript/main.js. A framework keeps
        // its own record of what an input holds, and an assignment leaves it
        // untouched - the write lands and the event never happens.
        if (typeof window.minipaintWriteInput === "function") {
            return window.minipaintWriteInput(target, value);
        }
        target.value = value;
        target.dispatchEvent(new Event("input", { bubbles: true }));
        target.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
    }

    function attribute(element, name) {
        const own = element && element.getAttribute ? element.getAttribute(name) : null;
        if (own) { return own; }
        const parent = element && element.closest ? element.closest("#" + IFRAME_ROOT_ID) : null;
        return (parent && parent.getAttribute(name)) || "";
    }

    function origin() {
        return window.location.origin;
    }

    /* ------------------------------------------------------------------ */
    /* Messages out                                                          */
    /* ------------------------------------------------------------------ */

    /**
     * Post one envelope into the iframe. The same rules apply on the way out
     * as on the way in - our protocol, a type legal for this direction, our
     * channel, a request id, a size under the ceiling - because a message
     * this side cannot justify is a message the bridge should never have to
     * judge. The target origin is this page's own, always.
     */
    function post(kind, requestId, payload) {
        const frame = S.frame;
        const window_ = frame ? frame.contentWindow : null;
        if (!window_ || TO_BRIDGE.indexOf(kind) === -1) { return false; }
        if (!HEX32.test(S.channelId) || !HEX32.test(requestId)) { return false; }
        const envelope = {
            protocol: PROTOCOL,
            type: kind,
            channel_id: S.channelId,
            request_id: requestId,
            payload: payload && typeof payload === "object" ? payload : {}
        };
        if (envelopeBytes(envelope) >= MAX_ENVELOPE_BYTES) { return false; }
        try {
            window_.postMessage(envelope, origin());
        } catch (e) {
            return false;
        }
        return true;
    }

    /* ------------------------------------------------------------------ */
    /* Deadlines that only spend the time this page was on screen            */
    /* ------------------------------------------------------------------ */

    /**
     * A backgrounded tab is throttled, not stopped. It keeps running - it
     * posts these very lines - but its turn of the event loop comes around
     * seconds apart instead of milliseconds, and a reply that arrives in the
     * message queue sits there until it does.
     *
     * That is fatal to a deadline measured on the wall clock. The bridge
     * answers a receivers query in 0 ms and the page takes 23 seconds to
     * notice; ten-second deadlines expire one after another while nothing is
     * actually wrong, the admission goes unconfirmed, the prepared image is
     * swept, and a queue that was working reports failures for work the user
     * never saw fail. Every one of those is an artefact of measuring a
     * throttled page against a clock that was not.
     *
     * So a deadline spends only the time the page was on screen. It is held
     * when the page goes to the background and resumes with what it had left
     * when the page comes back, plus a moment for the replies that queued up
     * behind it to be delivered first. A request whose page is in somebody's
     * pocket is not late; it is waiting, and it finishes when they look.
     *
     * This is the page's own timeout. Whatever WanGP does with the request is
     * WanGP's business and is bounded on its side.
     */
    const DEADLINES = new Set();
    //: What a resumed page is given to drain the replies that queued up while
    //: it was away, before any deadline starts counting again.
    const RESUME_GRACE_MS = 1500;

    function onScreen() {
        try { return document.visibilityState !== "hidden"; } catch (e) { return true; }
    }

    function startDeadline(entry) {
        entry.startedAt = Date.now();
        entry.timer = setTimeout(function () {
            entry.timer = 0;
            DEADLINES.delete(entry);
            entry.fire();
        }, entry.remaining);
    }

    /** A timeout that pauses with the page. Returns a handle with cancel(). */
    function deadline(ms, fire) {
        const entry = { remaining: Math.max(0, Number(ms) || 0), fire: fire, timer: 0, startedAt: 0 };
        DEADLINES.add(entry);
        if (onScreen()) { startDeadline(entry); }
        return {
            cancel: function () {
                if (entry.timer) { clearTimeout(entry.timer); entry.timer = 0; }
                DEADLINES.delete(entry);
            }
        };
    }

    function holdDeadlines() {
        DEADLINES.forEach(function (entry) {
            if (!entry.timer) { return; }
            clearTimeout(entry.timer);
            entry.timer = 0;
            entry.remaining = Math.max(0, entry.remaining - (Date.now() - entry.startedAt));
        });
    }

    function resumeDeadlines() {
        DEADLINES.forEach(function (entry) {
            if (entry.timer) { return; }
            entry.remaining += RESUME_GRACE_MS;
            startDeadline(entry);
        });
    }

    /** A request that expects one answer, with one deadline and no retry.
     * ``late``, when given, is called with an answer that arrives after the
     * deadline but inside the grace window - the promise has already resolved
     * with the timeout by then, and this is how the answer still lands. */
    function ask(kind, payload, timeout, expects, late) {
        const requestId = hex32();
        const askedAt = Date.now();
        return new Promise(function (resolve) {
            const entry = {
                type: expects,
                channel: S.channelId,
                session: S.bridgeSession,
                askedAt: askedAt,
                resolve: resolve,
                late: typeof late === "function" ? late : null,
                expired: false,
                timer: 0,
                deadline: null
            };
            entry.deadline = deadline(timeout, function () {
                say(kind + ": no answer within " + timeout + " ms on screen (" + requestId.slice(0, 8) + ")");
                if (entry.late) {
                    // Kept, marked, and dropped later: an answer in the
                    // grace window is still this request's answer.
                    entry.expired = true;
                    entry.timer = setTimeout(function () { S.pending.delete(requestId); }, LATE_ANSWER_GRACE_MS);
                } else {
                    S.pending.delete(requestId);
                }
                // The same rule abandon() follows, for the same reason and in
                // the other half of the same window: the envelope crossed into
                // the iframe - post() said so - and then nothing came back.
                // That is this page giving up, not WanGP declining, and for a
                // request that may already have changed something over there
                // the difference is a job left for a person to judge instead
                // of a job offered straight back for a retry.
                if (MUTATING_REPLIES.indexOf(expects) !== -1) {
                    say("recovery: mutating request acknowledgement lost; outcome remains unconfirmed ("
                        + requestId.slice(0, 8) + ", " + expects + ")");
                    resolve(unconfirmed(kind, UNCONFIRMED_SENTENCES[expects]));
                    return;
                }
                resolve(failure(RECEIVER_QUERY_TIMEOUT, kind));
            });
            S.pending.set(requestId, entry);
            if (!post(kind, requestId, payload)) {
                entry.deadline.cancel();
                if (entry.timer) { clearTimeout(entry.timer); }
                S.pending.delete(requestId);
                resolve(failure(IFRAME_NOT_READY, kind));
                return;
            }
            say(kind + ": asked (" + requestId.slice(0, 8) + ")");
        });
    }

    function settle(requestId, result) {
        const entry = S.pending.get(requestId);
        if (!entry) { return false; }
        if (entry.deadline) { entry.deadline.cancel(); }
        if (entry.timer) { clearTimeout(entry.timer); entry.timer = 0; }
        S.pending.delete(requestId);
        const waited = Date.now() - (entry.askedAt || Date.now());
        if (result && result.ok) {
            say(entry.type + ": answered after " + waited + " ms" + (entry.expired ? " (late, taken)" : ""));
        } else {
            // "refused" is a claim about what WanGP did, so it is only said
            // when WanGP is the one who answered. A settlement this side
            // decided says so instead - see unconfirmed().
            say(entry.type + ": " + (result && result.unconfirmed ? "unconfirmed" : "refused")
                + " after " + waited + " ms - " + ((result && result.code) || "?")
                + ((result && result.detail) ? " (" + result.detail + ")" : "") + (entry.expired ? " (late)" : ""));
        }
        if (entry.expired) {
            if (entry.late) { try { entry.late(result); } catch (e) { /* the menu's business */ } }
            return true;
        }
        entry.resolve(result);
        return true;
    }

    /**
     * What a request settles with when this page stopped waiting rather than
     * the bridge answering. Deliberately not failure(): a caller that reads
     * only ``ok`` still sees a non-success, and a caller that has to decide
     * what to tell a person - or what state to write down - can tell the two
     * apart by the marker.
     */
    function unconfirmed(reason, line) {
        S.lastCode = ADMISSION_UNCONFIRMED;
        return {
            ok: false,
            unconfirmed: true,
            code: ADMISSION_UNCONFIRMED,
            message: line || sentence(ADMISSION_UNCONFIRMED),
            detail: text(reason, 200)
        };
    }

    /**
     * Every request still waiting is settled. Called when the page it was
     * prepared for stops being the page that would answer it.
     *
     * ``giveUp`` says this side stopped waiting rather than the bridge
     * answering, and it is the whole of the difference that matters here.
     * No acknowledgement is not the same fact as a refusal: a queue request
     * or an image send may already have crossed into WanGP and been acted on
     * by the time the frame holding the answer went away, and the outbox
     * spends the two on opposite branches - unconfirmed is shown and left for
     * a person to judge, failed is offered straight back for a retry. A retry
     * of a generation that is already running is the one outcome the whole
     * recovery path exists to avoid, so a give-up never produces one.
     *
     * Non-mutating requests - the queries and the probes - are unchanged:
     * nothing downstream turns their answer into a terminal record, and a
     * caller is free to ask again once the bridge is back.
     */
    function abandon(failureCode, giveUp) {
        const waiting = Array.from(S.pending.keys());
        for (const requestId of waiting) {
            const entry = S.pending.get(requestId);
            if (giveUp && entry && MUTATING_REPLIES.indexOf(entry.type) !== -1) {
                // Said here, where the outcome is decided, rather than by
                // whoever reads it later: this is the line that would have
                // made a lost admission visible the first time it happened.
                say("recovery: mutating request acknowledgement lost; outcome remains unconfirmed ("
                    + requestId.slice(0, 8) + ", " + entry.type + ")");
                settle(requestId, unconfirmed(failureCode, UNCONFIRMED_SENTENCES[entry.type]));
                continue;
            }
            settle(requestId, failure(failureCode));
        }
        S.query = null;
    }

    /* ------------------------------------------------------------------ */
    /* The handshake                                                         */
    /* ------------------------------------------------------------------ */

    function stopHandshake() {
        if (S.helloTimer) { clearTimeout(S.helloTimer); S.helloTimer = null; }
    }

    /**
     * Offer a handshake a bounded number of times and then stop. WanGP's own
     * page may still be booting when this iframe fires its load event, so a
     * single HELLO would often be spoken to nobody; a schedule that ends is
     * the difference between that and a page that pings forever.
     */
    function beginHandshake(fresh) {
        stopHandshake();
        if (!S.frame) { return; }
        if (fresh) {
            // A reload is a new session: the old channel cannot be reused,
            // and nothing that was waiting on it may be answered by the page
            // that just replaced it. A give-up, not an answer - the page that
            // could have said yes or no is the one that just went away.
            abandon(BRIDGE_SESSION_MISMATCH, true);
            S.ready = false;
            S.queue = false;
            S.start = false;
            S.track = false;
            S.generationRunning = null;
            S.bridgeSession = "";
            S.receivers = [];
            S.revision = "";
            S.model = null;
            const supplied = box(CHANNEL_ELEM_ID);
            const declared = (supplied && supplied.value) || attribute(S.frame, CHANNEL_ATTRIBUTE);
            // The tab's own id when it gave one - it is the one the Forge side
            // opened - and otherwise one minted here, because a page with no
            // channel has no way to tell its own iframe from anyone else's.
            S.channelId = HEX32.test(String(declared || "")) ? String(declared) : hex32();
            S.instanceId = text(attribute(S.frame, INSTANCE_ATTRIBUTE), 128);
        }
        say("handshake: starting, channel=" + S.channelId.slice(0, 8) + " origin=" + origin());
        S.helloStep = 0;
        step();
    }

    function step() {
        S.helloTimer = null;
        if (S.ready || !S.frame) { return; }
        if (S.helloStep >= HELLO_DELAYS.length) {
            // The offers are over. Say so where the tab's setup checklist
            // reads it, rather than leaving a row that never resolves.
            say(
                "handshake: gave up after " + HELLO_DELAYS.length + " offers with no reply. " +
                "Either the WanGP page has no MiniPaint bridge plugin loaded, or its script " +
                "did not run."
            );
            report(false, "the WanGP page in this browser did not answer the handshake");
            // A frame that arrived and then would not speak is exactly as
            // unusable as one that never arrived, so a repair cycle waiting on
            // this handshake ends here rather than at the arrival budget.
            handshakeSettledUnusable("no reply to " + HELLO_DELAYS.length + " offers");
            return;
        }
        const wait = HELLO_DELAYS[S.helloStep];
        S.helloStep += 1;
        say("handshake: offer " + S.helloStep + "/" + HELLO_DELAYS.length + " sent into the iframe");
        // ``watch_form``: tell this page when somebody touches the form. Asked
        // for by name, because a bridge that did not know the notice would
        // otherwise be sending this page something it drops.
        post(HELLO, hex32(), { instance_id: S.instanceId, protocol: PROTOCOL, watch_form: true });
        S.helloTimer = setTimeout(step, wait);
    }

    /** One more round of offers, for a menu that found no session. Bounded
     * like the first, and a no-op while one is already running. */
    function rearm() {
        if (S.ready || S.helloTimer || !S.frame) { return; }
        S.helloStep = 0;
        step();
    }

    /**
     * Tell the tab's setup checklist whether a message went into the proxied
     * iframe and came back. This side is the only one that can know - the
     * round trip happens entirely in the browser - and it is a report, not a
     * gate: nothing here decides whether an image may be handed over.
     */
    /**
     * Hand this page's session to the Forge side. Bookkeeping only: the
     * receiver list a send is judged against is the one the live iframe
     * answers with at the moment the menu opens, and the gate that refuses a
     * stale or unknown receiver runs inside WanGP. This is what lets the
     * diagnostics report say which model a page is on, and what lets a channel
     * survive a repaint - so it is written to be unable to throw.
     */
    function recordSession(introducing) {
        try {
            if (!S.channelId || !S.bridgeSession) { return; }
            writeBox(SESSION_ELEM_ID, JSON.stringify({
                protocol: PROTOCOL,
                introducing: !!introducing,
                bridge_session: S.bridgeSession,
                instance_id: S.instanceId || "",
                bridge_version: S.bridgeVersion || "",
                state_revision: S.revision || "",
                model: S.model || {},
                receivers: S.receivers || [],
                ready: !!S.ready,
                code: S.lastCode || ""
            }));
        } catch (e) { /* a record is never worth an exception */ }
    }

    // Where the lines go. A plain route, not a Gradio event: a diagnostic
    // line should not ride on the machinery it exists to describe, and the
    // batch below used to be a full round trip through it.
    const CLIENT_LOG_ROUTE = "/minipaint-wangp/client-log";
    // Long enough that a burst of lines is one request, short enough that a
    // person watching the log does not wait for them.
    const LOG_FLUSH_MS = 1500;
    const AUTH_PROBE_PATH = "/wan2gp/__minipaint_auth_probe";
    let logSeq = 0;

    /**
     * Say what just happened, where somebody can read it. The handshake lives
     * entirely in this window and the iframe's, so when it does not happen
     * there is otherwise nothing at all to look at - no request, no console
     * anybody thought to open, and one red row that only says "did not
     * answer". Each line goes to the page's own log through a hidden textbox.
     */
    // The journal box is one Gradio textbox, and Gradio reads it when its
    // change event runs, not when the value is written: two lines written in
    // the same tick reached the server as the second one twice and the first
    // one never. So every line gets a sequence number, the box always holds
    // the last few lines (LOG_WINDOW) rather than the last one, and the
    // server journals each sequence number once - a write that is skipped
    // over is carried by the next, and a write that is read twice is dropped.
    const LOG_WINDOW = 24;
    const LOG_PAGE = hex32().slice(0, 12);
    const logLines = [];
    let logFlush = 0;

    /**
     * When a line was written, on a clock the server can use.
     *
     * Not ``Date.now()``: this page's wall clock is the user's, which may be
     * minutes off the server's and is free to jump while the tab is asleep -
     * and asleep is exactly the case this exists for. ``performance.now()``
     * is monotonic and cares about none of that, so what travels is not a
     * time at all but an age, and the server counts back from its own clock.
     */
    function logClock() {
        try {
            if (window.performance && typeof window.performance.now === "function") {
                return window.performance.now();
            }
        } catch (e) { /* fall through to the wall clock */ }
        return Date.now();
    }

    /**
     * Hand the batch to the server.
     *
     * The window and the sequence numbers are kept exactly as they were: the
     * server still journals each number once per page, so a batch that is
     * lost on the way is carried by the next one and a batch that arrives
     * twice is dropped there. That property is why this can be a fire-and-
     * forget POST with nothing watching the answer.
     *
     * ``keepalive`` so the last batch still leaves a page that is being
     * closed, which is the batch most likely to say why.
     */
    function flushLog() {
        logFlush = 0;
        if (!logLines.length) { return Promise.resolve(); }
        // The age of each line AT THIS MOMENT, which is the moment the server
        // will count back from. A backgrounded tab holds its lines for as
        // long as the browser holds the tab - one stretch in a real report
        // was 208 seconds - and stamping them on arrival put a whole
        // incident's worth of lines in the same second, including a request
        // being asked for and timing out ten seconds later.
        const sending = logClock();
        const batch = logLines.slice(-LOG_WINDOW).map(function (entry) {
            return { s: entry.s, line: entry.line, ms: Math.max(0, Math.round(sending - entry.at)) };
        });
        const body = JSON.stringify({ p: LOG_PAGE, n: logSeq, lines: batch });
        try {
            return fetch(CLIENT_LOG_ROUTE, {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                keepalive: true,
                headers: { "Content-Type": "application/json" },
                body: body
            }).catch(function () { /* the next batch carries these lines */ });
        } catch (e) { /* a log line is never worth an exception */ }
        return Promise.resolve();
    }

    /**
     * Put the frame timer's state in the journal now, and wait until it is
     * there.
     *
     * The handshake reports this too, but a report is collected long after
     * the handshake - often on a page that has had no reason to shake hands
     * since Forge last restarted - and the answer would then be missing from
     * the one document somebody was going to send. The diagnostics button
     * runs this first and waits for it, so the report it builds afterwards
     * carries the line whether or not this page has a live bridge session.
     */
    async function reportFrames() {
        try {
            logSeq += 1;
            logLines.push({ s: logSeq, line: String(frameTimerNote()).slice(0, 300), at: logClock() });
            if (logLines.length > LOG_WINDOW) { logLines.splice(0, logLines.length - LOG_WINDOW); }
            if (logFlush) { clearTimeout(logFlush); logFlush = 0; }
            await flushLog();
        } catch (e) { /* the report will simply not carry the line */ }
    }

    function say(message) {
        try {
            logSeq += 1;
            if (typeof console !== "undefined" && console.debug) {
                console.debug("MiniPaint WanGP:", message);
            }
            logLines.push({ s: logSeq, line: String(message).slice(0, 300), at: logClock() });
            if (logLines.length > LOG_WINDOW) { logLines.splice(0, logLines.length - LOG_WINDOW); }
            if (!logFlush) { logFlush = setTimeout(flushLog, LOG_FLUSH_MS); }
        } catch (e) { /* a log line is never worth an exception */ }
    }

    // Whatever is still waiting when the page goes away. pagehide is the one
    // that fires on a mobile tab being put aside, which plain unload does not.
    try {
        window.addEventListener("pagehide", function () { if (logFlush) { clearTimeout(logFlush); } flushLog(); });
        document.addEventListener("visibilitychange", function () {
            if (document.visibilityState === "hidden") { if (logFlush) { clearTimeout(logFlush); } flushLog(); }
        });
    } catch (e) { /* an old browser keeps the timer and nothing else changes */ }

    /* ------------------------------------------------------------------ */
    /* What the page's own lifecycle did                                     */
    /* ------------------------------------------------------------------ */

    /**
     * Say when this page stopped running and when it started again.
     *
     * Everything this extension does while a request is in flight is done by
     * JavaScript in this page, so a page the browser has stopped running is a
     * queue that has stopped moving - and on a phone that is the ordinary
     * outcome of switching apps, not an edge case. From the outside it looks
     * exactly like a bug in the queue: nothing happens, then everything
     * happens at once when the tab comes back.
     *
     * The two are impossible to tell apart from a log of what the queue did,
     * and identical to a person watching. They are trivial to tell apart from
     * a log that also says when the page was running. So the page says it,
     * and says how long it was away, because the length is the part that
     * matters: a gap in the queue's activity either lines up with one of
     * these or it does not, and that single fact decides where to look next.
     *
     * Transitions only - four listeners and no timer. Nothing is polled to
     * produce this.
     */
    function watchLifecycle() {
        let awaySince = 0;
        // Separately from awaySince, because a page is nearly always hidden
        // first and frozen later: the freeze used to arrive at a page already
        // "away" and be dropped without a word, so no log ever said whether
        // the browser had frozen the page or merely hidden it - the one fact
        // that separates a sleeping page from a broken connection.
        let frozenSince = 0;

        // A page the browser threw away in the background and loaded fresh
        // when it was opened again. Everything it held is gone, and without
        // this line the reload looks like one nobody asked for.
        try {
            if (document.wasDiscarded) {
                say("lifecycle: the browser had discarded this page while it was in the background and loaded it again when it was opened");
            }
        } catch (e) { /* an engine without it cannot tell us */ }

        // "hidden" is throttled, not stopped - the page keeps running and
        // keeps posting these lines, but its turn of the event loop comes
        // around seconds apart. "frozen" is stopped. Saying the first as
        // though it were the second was wrong and sent the last search in the
        // wrong direction, so the two are named for what they are.
        const gone = function (why, stopped) {
            if (awaySince) { return; }
            awaySince = Date.now();
            holdDeadlines();
            say("lifecycle: the page went to the background (" + why + ")"
                + (stopped ? " and is not running at all" : "; it is throttled, so replies queue up")
                + " - deadlines are held until it is back");
            if (logFlush) { clearTimeout(logFlush); logFlush = 0; }
            flushLog();
            // Last chance to carry an uncommitted form across; throttled or
            // frozen it may not land, which is why nothing waits for it.
            flushProactively("the page went to the background");
            heartbeatSync();
        };

        // Coming back is also the moment to find out whether anything went
        // away while nobody was looking. A page that is hidden for an hour can
        // return to a Forge that re-rendered the whole tab underneath it, and
        // until this ran there was nothing anywhere that would notice.
        // Healthy is free: one state read and two lookups, then nothing.
        const check = function (why) {
            try { verifyOnResume(why); } catch (e) { /* never worth breaking the lifecycle over */ }
        };

        const back = function (why) {
            if (!awaySince) { say("lifecycle: " + why); check(why); heartbeatSync(); return; }
            const away = Math.round((Date.now() - awaySince) / 100) / 10;
            awaySince = 0;
            resumeDeadlines();
            say("lifecycle: back on screen after " + away + "s (" + why + ")"
                + "; deadlines resume with what they had left");
            check(why);
            heartbeatSync();
            sessionCheck(why);
        };

        try {
            document.addEventListener("visibilitychange", function () {
                if (document.visibilityState === "hidden") { gone("hidden", false); } else { back("visible"); }
            });
            // The Page Lifecycle events, where the engine has them. A frozen
            // page runs nothing at all - not even a timer - which is the state
            // a throttled one is usually mistaken for.
            // A frozen page cannot post a line, so the freeze is only noted,
            // and said - with how long it lasted - when the page thaws.
            document.addEventListener("freeze", function () {
                if (!frozenSince) { frozenSince = Date.now(); }
                gone("frozen", true);
            });
            document.addEventListener("resume", function () {
                if (frozenSince) {
                    const frozen = Math.round((Date.now() - frozenSince) / 100) / 10;
                    frozenSince = 0;
                    say("lifecycle: the browser had frozen this page for " + frozen + "s - nothing in it ran in that time");
                }
                // Thawed is not the same as on screen: a page can be resumed
                // while still hidden, and saying "back on screen" for that
                // was wrong.
                if (document.visibilityState !== "hidden") { back("resumed"); }
            });
            // A page restored from the back-forward cache was not reloaded and
            // kept its state, so its queue picks up rather than starting over.
            window.addEventListener("pageshow", function (event) {
                if (event && event.persisted) { back("restored from the back-forward cache"); }
            });
            window.addEventListener("offline", function () { say("lifecycle: the browser reports it is offline"); });
            window.addEventListener("online", function () { say("lifecycle: the browser reports it is online again"); });
        } catch (e) { /* an engine without these tells us nothing, and costs nothing */ }
    }

    function report(roundTrip, detail) {
        try {
            writeBox(BROWSER_CHECK_ELEM_ID, JSON.stringify({
                round_trip: !!roundTrip,
                channel: S.channelId,
                origin: origin(),
                detail: text(detail, 200),
                auth_probe: S.authProbe
            }));
        } catch (e) { /* a checklist row is not worth an exception */ }
    }

    /**
     * Ask this Forge, without credentials, for a route under our own prefix
     * that answers nothing. The server cannot do this for itself: it would
     * have to guess its own address, and behind TLS or a reverse proxy the
     * guess is wrong in ways that matter. The page already knows the exact
     * origin a real visitor uses, so it asks from there.
     *
     * 401 or 403 means Forge's sign-in got there first, and /wan2gp/ is
     * behind it. 204 means it did not, and the route is open to anyone who
     * can reach this Forge. Either way it is an answer, which is what the
     * checklist could not get before.
     */
    function probeAuth() {
        if (typeof fetch !== "function") {
            S.authProbe = { ran: false, reason: "this browser has no fetch()" };
            return Promise.resolve(S.authProbe);
        }
        return fetch(AUTH_PROBE_PATH, {
            method: "GET",
            credentials: "omit",
            cache: "no-store",
            redirect: "manual"
        }).then(function (response) {
            S.authProbe = { ran: true, status: response.status, type: response.type };
            say("auth probe: unauthenticated GET " + AUTH_PROBE_PATH + " answered " + response.status);
            return S.authProbe;
        }).catch(function (error) {
            S.authProbe = { ran: false, reason: String(error && error.message ? error.message : error).slice(0, 120) };
            say("auth probe: could not be made (" + S.authProbe.reason + ")");
            return S.authProbe;
        });
    }

    /* ------------------------------------------------------------------ */
    /* Messages in                                                           */
    /* ------------------------------------------------------------------ */

    /**
     * Everything a message must be before any of it is believed. Origin and
     * source window first, because they are the only two facts a page cannot
     * forge from inside another frame; then the envelope, which is only worth
     * reading once those hold.
     */
    function acceptable(event) {
        // Every rejection below is deliberate and stays silent to the sender.
        // Only a message that looks like it was meant for us is worth a line
        // in the log - one that failed a check we care about while claiming
        // our protocol. Anything else on the page's message bus is not ours
        // and is not news.
        const claims = event && event.data && typeof event.data === "object" && event.data.protocol !== undefined;
        if (event.origin !== origin()) {
            if (claims) { dropped("wrong origin, expected " + origin(), event); }
            return null;
        }
        if (!S.frame || event.source !== S.frame.contentWindow) {
            if (claims) { dropped(S.frame ? "not from the WanGP iframe" : "no iframe is attached", event); }
            return null;
        }
        const message = event.data;
        if (!message || typeof message !== "object" || Array.isArray(message)) { return null; }
        if (message.protocol !== PROTOCOL) {
            dropped("protocol " + message.protocol + ", this build speaks " + PROTOCOL, event);
            return null;
        }
        if (TO_PARENT.indexOf(message.type) === -1) {
            dropped("type is not one the iframe may send", event);
            return null;
        }
        if (typeof message.channel_id !== "string" || message.channel_id !== S.channelId) {
            dropped("channel " + String(message.channel_id).slice(0, 8) + ", expected " + S.channelId.slice(0, 8), event);
            return null;
        }
        if (typeof message.request_id !== "string" || !message.request_id) {
            dropped("no request id", event);
            return null;
        }
        const payload = message.payload === undefined ? {} : message.payload;
        if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
            dropped("payload is not an object", event);
            return null;
        }
        if (envelopeBytes(message) >= MAX_ENVELOPE_BYTES) {
            dropped("envelope is too large", event);
            return null;
        }
        return { type: message.type, requestId: message.request_id, payload: payload };
    }

    function onMessage(event) {
        const message = acceptable(event);
        if (!message) { return; }
        // Anything the WanGP page says proves it is there, whatever it says.
        heard();
        // The two that arrive by the dozen write nothing on arrival. What
        // they lead to - a miss, a save that carried something - does.
        if (message.type === PONG) { onPong(message.requestId, message.payload); return; }
        if (message.type === FORM_CHANGED) { P.touched += 1; onFormChanged(message.payload); return; }
        // A prompt box writes as it is typed in: what each write leads to - a
        // refusal, the save after it - is what the journal says.
        if (message.type === PROMPT_RESULT) { onPromptResult(message.requestId, message.payload); return; }
        if (message.type === SETTINGS_RESULT) { onSettingsResult(message.requestId, message.payload); return; }
        // Presentation: what the page settled on is a line of its own.
        if (message.type === LAYOUT_RESULT) { onLayoutResult(message.requestId, message.payload); return; }
        say("received " + message.type + " from the iframe");
        if (message.type === READY) { onReady(message.payload); return; }
        if (message.type === RUNTIME_STATE) { onRuntimeState(message.payload); return; }
        if (message.type === RECEIVERS) { onReceivers(message.requestId, message.payload); return; }
        if (message.type === RECEIVE_RESULT) { onResult(message.requestId, message.payload); return; }
        if (message.type === QUEUE_RESULT) { onQueueResult(message.requestId, message.payload); return; }
        if (message.type === QUEUE_STATUS) { onQueueStatus(message.requestId, message.payload); return; }
        if (message.type === QUEUE_TRACKED) { onQueueTracked(message.requestId, message.payload); return; }
        if (message.type === FORM_FLUSHED) { onFormFlushed(message.requestId, message.payload); }
    }

    /** Why an inbound message was dropped. Every rejection is silent by
     * design - answering an unknown sender is how a bridge gets abused - but
     * silent to the sender is not the same as invisible to the operator. */
    function dropped(why, event) {
        try {
            const from = event && event.origin ? String(event.origin) : "(no origin)";
            const kind = event && event.data && event.data.type ? String(event.data.type) : "(no type)";
            say("dropped a message: " + why + " (from " + from + ", type " + kind + ")");
        } catch (e) { /* nothing */ }
    }

    /**
     * The bridge introducing itself, or introducing a new session in place of
     * the one we had. A different bridge session means the iframe reloaded or
     * WanGP restarted underneath it: whatever was in flight was prepared for a
     * page that no longer exists, and it fails rather than lands.
     */
    function onReady(payload) {
        const session = text(payload.bridge_session, 128);
        if (!OPAQUE_RE.test(session)) {
            // The bridge answered and could not even name a session for this
            // page: the request reached its Gradio event, and that event had
            // nothing to derive one from. That is an answer - a refusal with
            // a code - not silence, and it is reported as one so the checklist
            // row says why rather than "did not answer". Offering again would
            // get the same refusal, so the handshake stops here.
            const refused = text(payload.code || payload.reason_code, 60) || BRIDGE_SESSION_MISMATCH;
            stopHandshake();
            S.ready = false;
            S.lastCode = refused;
            say("handshake: the bridge answered but refused - " + refused + " (it named no session for this page)");
            report(false, "the bridge answered but refused: " + refused);
            handshakeSettledUnusable(refused);
            return;
        }
        const instance = text(payload.instance_id, 128);
        const restarted = !!S.instanceId && !!instance && instance !== S.instanceId;
        if (S.bridgeSession && S.bridgeSession !== session) {
            // The bridge named a different session, which answers "who is
            // speaking now" and not "what became of that request".
            abandon(restarted ? WANGP_RESTARTED : BRIDGE_SESSION_MISMATCH, true);
        }
        stopHandshake();
        S.bridgeSession = session;
        if (instance) { S.instanceId = instance; }
        S.bridgeVersion = text(payload.version, 40);

        // The handshake says whether the bridge can actually work here, and it
        // is allowed to say no: a plugin of the wrong version, or one that
        // could not resolve a component this WanGP build was meant to have,
        // reports ready false and the reason. Taking the word "READY" as the
        // answer instead would leave the menu saying a model takes no image
        // when what is really wrong is the plugin - so believe the flag, keep
        // the code, and let the ordinary failure path explain it.
        const declared = payload.ready !== false;
        const failure = text(payload.code || payload.reason_code, 60);
        S.model = normaliseModel(payload.model);
        S.receivers = declared ? normaliseReceivers(payload.receivers) : [];
        S.revision = declared && REVISION_RE.test(text(payload.state_revision, 64)) ? payload.state_revision : "";
        S.ready = declared;
        S.queue = declared && !!(payload.capabilities && payload.capabilities.queue === true);
        S.start = declared && !!(payload.capabilities && payload.capabilities.start === true);
        S.track = declared && !!(payload.capabilities && payload.capabilities.track === true);
        S.ping = declared && !!(payload.capabilities && payload.capabilities.ping === true);
        S.formWatch = declared && !!(payload.capabilities && payload.capabilities.form_watch === true);
        S.session = declared && !!(payload.capabilities && payload.capabilities.session === true);
        S.layout = declared && !!(payload.capabilities && payload.capabilities.layout_compact === true);
        S.layoutStudio = S.layout && !!(payload.capabilities && payload.capabilities.layout_studio === true);
        S.studioChat = S.layoutStudio && !!(payload.capabilities && payload.capabilities.studio_chat === true);
        S.studioVideo = S.studioChat && !!(payload.capabilities && payload.capabilities.studio_video === true);
        S.promptEdit = declared && !!(payload.capabilities && payload.capabilities.prompt_edit === true);
        S.settingsLoad = declared && !!(payload.capabilities && payload.capabilities.settings_load === true);
        S.promptLoras = declared && !!(payload.capabilities && payload.capabilities.prompt_loras === true);
        noteSession(payload.session, "ready");
        // A session this page has saved nothing from yet: whatever WanGP has
        // recorded may be from before, so no send may take it as current -
        // and whether its saves are counted is for its own first save to say.
        P.current = false;
        P.counted = false;
        S.generationRunning = typeof payload.generation_running === "boolean" ? payload.generation_running : null;
        S.lastCode = declared ? "" : (failure || "BRIDGE_COMPONENT_INCOMPATIBLE");
        report(declared, S.lastCode);
        // Into the page's own log, which the diagnostics report carries, so
        // that "nothing happens until I open the WanGP tab" is a line somebody
        // can read rather than a thing they have to notice.
        say(frameTimerNote());
        recordSession(true);
        // The one that removes "generate once first": a page that has just
        // said it is ready has a live form and no recorded one, and this is
        // the first moment it can be asked to commit it.
        if (declared) { flushProactively("the WanGP page became ready"); }
        heartbeatReady();
        // Presentation only, and never a reason a picture cannot be sent.
        try { theme(); } catch (e) { /* section 27.1 */ }
        // A new page is whole until told otherwise, so it is always told.
        S.layoutSent = null;
        try { layout(); } catch (e) { /* section 27.1 */ }
        // A bridge that introduced itself is the whole definition of the
        // controls being back. The cycle ends silently, and any notice a
        // previous episode left behind is taken away explicitly - a repaint
        // replaces the HTML inside the container, never the container, so
        // nothing else would have removed it.
        if (S.recovery.active) { finishIframeRepair(REPAIR_READY, ""); }
        else { clearRecoveryWarning(); }
    }

    /** The bridge saying the process behind it changed state. Advisory: it can
     * take readiness away, never grant it. */
    function onRuntimeState(payload) {
        const instance = text(payload.instance_id, 128);
        if (instance && S.instanceId && instance !== S.instanceId) {
            S.ready = false;
            S.bridgeSession = "";
            S.receivers = [];
            S.revision = "";
            // An advisory about the process, not a verdict on the requests
            // that were in flight when it restarted.
            abandon(WANGP_RESTARTED, true);
            beginHandshake(true);
            return;
        }
        if (payload.state && payload.state !== "READY") {
            S.ready = false;
            abandon(WANGP_RESTARTED, true);
        }
    }

    function onReceivers(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== RECEIVERS) { return; }
        if (payload.ok === false) {
            // The bridge answered and refused, and its code is the diagnosis.
            // An error acknowledgement carries no state revision, so filing it
            // as a stale revision - which is what happened - reached the menu
            // as "unavailable" with the actual reason lost on the way.
            settle(requestId, failure(code(payload.code) || INTERNAL_ERROR, text(payload.detail, 200)));
            return;
        }
        const session = text(payload.bridge_session, 128) || S.bridgeSession;
        if (entry.session && session !== entry.session) {
            settle(requestId, failure(BRIDGE_SESSION_MISMATCH));
            return;
        }
        const revision = text(payload.state_revision, 64);
        if (!REVISION_RE.test(revision)) {
            settle(requestId, failure(STALE_RECEIVER_STATE, "the bridge sent no usable state revision"));
            return;
        }
        const receivers = normaliseReceivers(payload.receivers);
        S.receivers = receivers;
        S.revision = revision;
        S.bridgeSession = session;
        S.model = normaliseModel(payload.model) || S.model;
        recordSession(false);
        noteSession(payload.session, "receivers");
        settle(requestId, {
            ok: true,
            code: "",
            receivers: receivers,
            state_revision: revision,
            bridge_session: session,
            model: S.model
        });
    }

    /**
     * The acknowledgement, judged rather than trusted. Section 23: an answer
     * that does not name the receiver that was asked for, at a verification
     * level this side recognises, has not proved anything, and an unproved
     * send is a failed send.
     */
    /** A hex digest, or "". Never anything else, whatever the bridge said. */
    function digest(value) {
        const seen = text(value, 128);
        return /^[0-9a-f]{32,128}$/.test(seen) ? seen : "";
    }

    function onResult(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== RECEIVE_RESULT) { return; }
        const failed = code(payload.code);
        if (payload.ok !== true) {
            settle(requestId, failure(failed || RECEIVER_VERIFY_FAILED, text(payload.detail, 200)));
            return;
        }
        if (payload.receiver_id !== entry.receiver) {
            settle(requestId, failure(RECEIVER_VERIFY_FAILED, "the acknowledgement named another input"));
            return;
        }
        const verification = text(payload.verification, 40);
        if (VERIFICATION_LEVELS.indexOf(verification) === -1) {
            settle(requestId, failure(RECEIVER_VERIFY_FAILED, "unrecognised verification level"));
            return;
        }
        const after = text(payload.state_revision_after, 64);
        if (REVISION_RE.test(after)) { S.revision = after; }
        settle(requestId, {
            ok: true,
            code: "",
            receiver_id: payload.receiver_id,
            role: ROLES.indexOf(payload.role) === -1 ? "" : payload.role,
            operation: OPERATIONS.indexOf(payload.operation) === -1 ? "" : payload.operation,
            verification: verification,
            width: Number.isFinite(payload.width) ? Math.trunc(payload.width) : 0,
            height: Number.isFinite(payload.height) ? Math.trunc(payload.height) : 0,
            new_count: Number.isFinite(payload.new_count) ? Math.trunc(payload.new_count) : 0,
            state_revision_after: REVISION_RE.test(after) ? after : "",
            // Carried, not read: the digests mean nothing here, and everything
            // to the side that still holds the manifest of the file it wrote.
            source_digest: digest(payload.source_digest),
            receiver_digest: digest(payload.receiver_digest),
            source_pixel_digest: digest(payload.source_pixel_digest),
            receiver_pixel_digest: digest(payload.receiver_pixel_digest),
            message: ""
        });
    }

    /* ------------------------------------------------------------------ */
    /* The queue: minipaint.wangp.queue/v1 over protocol 5                  */
    /* ------------------------------------------------------------------ */

    /** applied / inherited / ignored as the shared normaliser shapes them: a
     * field is in exactly one of the three, an ignored one carries a code. */
    function normaliseQueueSummary(raw) {
        const applied = raw && typeof raw.applied === "object" && raw.applied ? raw.applied : {};
        const out = { prompt: applied.prompt === true, start: applied.start === true, end: applied.end === true, references: 0 };
        if (Number.isFinite(applied.references) && applied.references > 0) { out.references = Math.trunc(applied.references); }
        else if (applied.references === true) { out.references = 1; }
        const ignored = [];
        const seen = {};
        for (const item of Array.isArray(raw && raw.ignored) ? raw.ignored : []) {
            if (!item || typeof item !== "object" || QUEUE_FIELDS.indexOf(item.field) === -1 || seen[item.field]) { continue; }
            seen[item.field] = true;
            ignored.push({ field: item.field, code: code(item.code) || RECEIVER_DISABLED });
        }
        const named = Array.isArray(raw && raw.inherited) ? raw.inherited : [];
        const inherited = QUEUE_FIELDS.filter(function (field) { return named.indexOf(field) !== -1 && !out[field] && !seen[field]; });
        return { applied: out, inherited: inherited, ignored: ignored };
    }

    function normaliseQueueResult(raw) {
        raw = raw && typeof raw === "object" ? raw : {};
        const admission = ADMISSIONS.indexOf(raw.admission) === -1 ? "refused" : raw.admission;
        const ok = raw.ok === true && admission !== "refused";
        const summary = normaliseQueueSummary(raw);
        return {
            ok: ok,
            request_id: HEX32.test(String(raw.request_id || "")) ? raw.request_id : "",
            bridge_session: text(raw.bridge_session, 128),
            admission: admission,
            applied: summary.applied,
            inherited: summary.inherited,
            ignored: summary.ignored,
            code: ok ? "" : (code(raw.code) || QUEUE_REQUEST_REFUSED),
            detail: text(raw.detail, 200),
            model: normaliseModel(raw.model) || S.model || { type: "", label: "", family: "" },
            route: ROUTES.indexOf(raw.route) === -1 ? "" : raw.route,
            start: START_ANSWERS.indexOf(raw.start) === -1 ? "" : raw.start,
            generation_running: typeof raw.generation_running === "boolean" ? raw.generation_running : null
        };
    }

    function normaliseQueueStatus(raw) {
        raw = raw && typeof raw === "object" ? raw : {};
        const ok = raw.ok === true && QUEUE_STATUSES.indexOf(raw.status) !== -1;
        return {
            ok: ok,
            request_id: HEX32.test(String(raw.request_id || "")) ? raw.request_id : "",
            status: ok ? raw.status : "pending",
            tasks_added: ok && Number.isFinite(raw.tasks_added) && raw.tasks_added > 0 ? Math.trunc(raw.tasks_added) : 0,
            code: code(raw.code) || (ok ? "" : ADMISSION_UNCONFIRMED),
            detail: text(raw.detail, 200),
            queue_depth: ok && Number.isFinite(raw.queue_depth) && raw.queue_depth >= 0 ? Math.trunc(raw.queue_depth) : null,
            route: ROUTES.indexOf(raw.route) === -1 ? "" : raw.route
        };
    }

    function onQueueResult(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== QUEUE_RESULT) { return; }
        const result = normaliseQueueResult(payload);
        const session = result.bridge_session || S.bridgeSession;
        if (entry.session && session !== entry.session) {
            settle(requestId, failure(BRIDGE_SESSION_MISMATCH));
            return;
        }
        if (!result.ok) {
            settle(requestId, Object.assign(failure(result.code, result.detail), { admission: "refused", request_id: result.request_id }));
            return;
        }
        settle(requestId, result);
    }

    function onQueueStatus(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== QUEUE_STATUS) { return; }
        const status = normaliseQueueStatus(payload);
        if (!status.ok) {
            settle(requestId, Object.assign(failure(status.code, status.detail), { status: "pending", request_id: status.request_id }));
            return;
        }
        settle(requestId, status);
    }

    /** One track answer (protocol 5): per request, where its task is. An
     * entry this side cannot read is "unknown", never "finished". */
    function normaliseQueueTrack(raw) {
        raw = raw && typeof raw === "object" ? raw : {};
        const ok = raw.ok === true && raw.tracked && typeof raw.tracked === "object" && !Array.isArray(raw.tracked);
        const tracked = {};
        if (ok) {
            for (const key in raw.tracked) {
                if (!Object.prototype.hasOwnProperty.call(raw.tracked, key) || !HEX32.test(key)) { continue; }
                const item = raw.tracked[key] && typeof raw.tracked[key] === "object" ? raw.tracked[key] : {};
                tracked[key] = {
                    state: TRACK_STATES.indexOf(item.state) === -1 ? "unknown" : item.state,
                    position: Number.isFinite(item.position) && item.position >= 0 ? Math.trunc(item.position) : null,
                    queue_depth: Number.isFinite(item.queue_depth) && item.queue_depth >= 0 ? Math.trunc(item.queue_depth) : null
                };
            }
        }
        return {
            ok: ok,
            tracked: tracked,
            code: ok ? "" : (code(raw.code) || REQUEST_INVALID),
            detail: text(raw.detail, 200),
            generation_running: typeof raw.generation_running === "boolean" ? raw.generation_running : null
        };
    }

    function onQueueTracked(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== QUEUE_TRACKED) { return; }
        const answer = normaliseQueueTrack(payload);
        if (!answer.ok) {
            settle(requestId, Object.assign(failure(answer.code, answer.detail), { tracked: {} }));
            return;
        }
        settle(requestId, answer);
    }

    /**
     * The bridge's answer to a flush: what it did about the request, and the
     * fingerprint of the recorded form as it stood *before* it did it.
     *
     * Without this the answer arrived, passed every check in ``acceptable``
     * and was then dropped on the floor: the request stayed pending until its
     * call timeout, so every flush cost eight seconds and reported that the
     * bridge had not answered - when it had, immediately. A press waited for
     * it and inherited the previous settings anyway, which is exactly the
     * symptom the flush was written to remove.
     */
    function onFormFlushed(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== FORM_FLUSHED) { return; }
        noteSession(payload.session, "flush");
        if (payload.ok === false) {
            settle(requestId, failure(code(payload.code) || INTERNAL_ERROR, text(payload.detail, 200)));
            return;
        }
        const answer = {
            ok: true,
            flush: text(payload.flush, 40),
            fingerprint: text(payload.fingerprint, 128)
        };
        // Bridge 1.16.0: how many times WanGP has saved this model's form.
        // Kept only as a count; anything else is an older bridge's silence.
        if (isCount(payload.commits)) { answer.commits = payload.commits; }
        settle(requestId, answer);
    }

    /** The bridge's answer to a prompt read or write (bridge 1.14.0). */
    function onPromptResult(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== PROMPT_RESULT) { return; }
        noteSession(payload.session, "prompt");
        if (payload.ok === false) {
            settle(requestId, failure(code(payload.code) || INTERNAL_ERROR, text(payload.detail, 200)));
            return;
        }
        settle(requestId, {
            ok: true,
            prompt: text(payload.prompt, PROMPT_MAX_CHARS),
            wizard: payload.wizard === true,
            written: payload.written === true
        });
    }

    /** The bridge's answer to a settings load (bridge 1.17.0). */
    function onSettingsResult(requestId, payload) {
        const entry = S.pending.get(requestId);
        if (!entry || entry.type !== SETTINGS_RESULT) { return; }
        noteSession(payload.session, "settings");
        if (payload.ok === false) {
            settle(requestId, failure(code(payload.code) || INTERNAL_ERROR, text(payload.detail, 200)));
            return;
        }
        const loaded = payload.loaded === true;
        const only = payload.only === SETTINGS_ONLY_PROMPT_LORAS ? SETTINGS_ONLY_PROMPT_LORAS : "";
        const count = function (value) {
            return typeof value === "number" && Number.isInteger(value) ? Math.max(0, Math.min(SETTINGS_LORAS_MAX, value)) : 0;
        };
        const loras = loaded && only ? count(payload.loras) : 0;
        settle(requestId, {
            ok: true,
            loaded: loaded,
            model_type: MODEL_TYPE_RE.test(String(payload.model_type || "")) ? String(payload.model_type) : "",
            switched: loaded && !only && payload.switched === true,
            message: text(payload.message, 200),
            // Bridge 1.18.0, a prompt-and-LoRAs load: what was done, how many
            // LoRAs went in, how many of those this model's folder lacks.
            only: only,
            loras: loras,
            missing_loras: loras ? Math.min(loras, count(payload.missing_loras)) : 0
        });
    }

    /**
     * Where the tasks this page admitted are in WanGP's queue now (protocol
     * 5): one bounded question about up to MAX_TRACKED_REQUESTS request ids,
     * answered from WanGP's own record for this page and never written to.
     */
    function trackQueue(requestIds) {
        const ids = Array.isArray(requestIds) ? requestIds.map(String).filter(function (item) { return HEX32.test(item); }) : [];
        if (!ids.length || ids.length > MAX_TRACKED_REQUESTS) { return Promise.resolve(Object.assign(failure(REQUEST_INVALID, "one to " + MAX_TRACKED_REQUESTS + " request ids"), { tracked: {} })); }
        if (!ensure() || !S.ready || !S.bridgeSession) { return Promise.resolve(Object.assign(failure(IFRAME_NOT_READY, "no bridge session in this page"), { tracked: {} })); }
        if (!S.track) { return Promise.resolve(Object.assign(failure(BRIDGE_COMPONENT_INCOMPATIBLE, "this bridge does not offer tracking"), { tracked: {} })); }
        return ask(QUEUE_TRACK, { request_ids: ids, bridge_session: S.bridgeSession }, QUEUE_TRACK_TIMEOUT_MS, QUEUE_TRACKED);
    }

    /**
     * Protocol 6: make WanGP commit this page's live form, so that a job
     * composed later - on the server, with this page shut - runs at the
     * settings that were on screen when the button was pressed.
     *
     * WHY THIS WAITS INSTEAD OF JUST ASKING.
     *
     * The bridge does not read the form and hand it back. It writes one
     * hidden trigger, and WanGP's own chain commits its own form - which is
     * one component of coupling rather than the ninety a read would need.
     * The cost is that the commit happens *after* the call that asked for it
     * returns, so "it worked" cannot be part of that answer. What comes back
     * is the fingerprint of the recorded form before the write; this polls
     * until it moves.
     *
     * A poll that never moves is not a failure. The ordinary reason for it
     * is that the live form already matched what was recorded - nothing to
     * carry - and the ordinary reason for a timeout is a page that is slow
     * or gone. Both resolve rather than reject, because composing from the
     * recorded form is exactly what happened before any of this existed. A
     * flush is an optimisation and must never become a thing a press needs.
     */
    async function flushForm(options) {
        const settings = options || {};
        const budget = Number(settings.timeoutMs) > 0 ? Number(settings.timeoutMs) : FLUSH_BUDGET_MS;
        // ``settleMs``: press, wait this long, look once, and stop - a save
        // nobody is waiting on. ``callTimeoutMs``: a shorter limit for each
        // question, for a caller whose own limit is shorter than a question's.
        const settle = Number(settings.settleMs) > 0 ? Number(settings.settleMs) : 0;
        const callTimeout = Number(settings.callTimeoutMs) > 0
            ? Math.min(FLUSH_CALL_TIMEOUT_MS, Number(settings.callTimeoutMs)) : FLUSH_CALL_TIMEOUT_MS;
        const started = Date.now();
        const why = settings.reason ? " [" + text(settings.reason, 60) + "]" : "";
        // Whether this bridge counts WanGP's saves (1.16.0): known from its
        // first answer, and what decides whether an outcome can be trusted.
        let counted = false;
        // Whether the save that landed changed WanGP's record. From a bridge
        // that counts, a save lands whatever it saved, so "committed" alone
        // no longer says that anything was carried.
        let moved = false;
        const give = function (outcome, detail) {
            // A press says what it got either way. A flush nobody asked for
            // says so only when it carried something, because a line every
            // time the user changes tab is noise in the one log that has to
            // stay readable.
            if (!settings.quiet || (outcome === FLUSH_COMMITTED && moved)) {
                say("flush: " + outcome + why + (detail ? " (" + text(detail, 120) + ")" : ""));
            }
            return { ok: true, flush: outcome, counted: counted };
        };

        if (!ensure() || !S.ready || !S.bridgeSession) { return give(FLUSH_UNAVAILABLE, "no bridge session in this page"); }

        let first;
        try {
            first = await ask(FORM_FLUSH, {}, callTimeout, FORM_FLUSHED);
        } catch (error) {
            return give(FLUSH_UNAVAILABLE, "the bridge did not answer");
        }
        if (!first || first.ok === false) { return give(FLUSH_UNAVAILABLE, first && first.code); }
        if (first.flush === FLUSH_SUPPRESSED) {
            // WanGP asked for the next commit to be skipped, and consuming
            // that one-shot here would let the model switch behind it clobber
            // settings the user just loaded. Their press is not worth that.
            return give(FLUSH_SUPPRESSED, "WanGP is mid settings-load");
        }
        if (first.flush !== FLUSH_REQUESTED) { return give(FLUSH_UNAVAILABLE, first.flush); }

        const before = String(first.fingerprint || "");
        // Bridge 1.16.0 counts every save WanGP makes of this model's form,
        // so a save is seen to land whatever it saved. An older bridge has
        // only the fingerprint, which moves only when the values do - and a
        // save that found nothing new looked exactly like one that never ran.
        counted = isCount(first.commits);
        const landed = function (look) {
            moved = String(look.fingerprint || "") !== before;
            return counted ? isCount(look.commits) && look.commits > first.commits : moved;
        };
        if (settle) {
            // One look. Landed is a commit; not landed is a commit still on
            // its way (or, from an older bridge, nothing to carry), and both
            // are the press having been taken - which is all a save in the
            // background needs. Only a landing makes the record current.
            await new Promise(function (resume) { window.setTimeout(resume, settle); });
            let look;
            try {
                look = await ask(FORM_FLUSH, { probe: true }, callTimeout, FORM_FLUSHED);
            } catch (error) {
                return give(FLUSH_REQUESTED, "the press was taken; the look after it was not answered");
            }
            if (!look || look.ok === false) { return give(FLUSH_REQUESTED, "the press was taken; the look after it was refused"); }
            return give(landed(look) ? FLUSH_COMMITTED : FLUSH_REQUESTED);
        }
        while (Date.now() - started < budget) {
            await new Promise(function (resume) { window.setTimeout(resume, FLUSH_POLL_MS); });
            let probe;
            try {
                probe = await ask(FORM_FLUSH, { probe: true }, callTimeout, FORM_FLUSHED);
            } catch (error) {
                return give(FLUSH_UNAVAILABLE, "the bridge stopped answering mid-flush");
            }
            if (!probe || probe.ok === false) { return give(FLUSH_UNAVAILABLE, probe && probe.code); }
            if (landed(probe)) { return give(FLUSH_COMMITTED); }
        }
        if (counted) {
            // Counted, and the count never moved: WanGP did not save the form
            // in time. Said as what it is - the job goes with WanGP's last
            // saved settings - and never as "nothing to carry", the guess
            // that put a last run's settings on a job the user had changed.
            return give(FLUSH_UNAVAILABLE, "WanGP did not save its form within " + budget + " ms");
        }
        // Either there was nothing to commit, or the page never got to it.
        // From a bridge that does not count, the two are indistinguishable
        // here and have the same answer.
        return give(FLUSH_UNCHANGED, "the recorded form did not move within " + budget + " ms");
    }

    function isCount(value) {
        return typeof value === "number" && isFinite(value) && value >= 0;
    }

    /**
     * Whether a save's outcome lets the page take WanGP's record as current.
     * From a bridge that counts WanGP's saves, only a save seen to land does:
     * a press that was merely taken is not one, and treating it as one let
     * every later send skip its own save while the record still held the
     * last run. From an older bridge, a press taken or a record that did not
     * move is the best there is, as it always was.
     */
    function savedOutcome(answer) {
        const outcome = answer && answer.flush;
        if (answer && answer.counted) { return outcome === FLUSH_COMMITTED; }
        return SAVED.indexOf(outcome) !== -1;
    }

    /* ------------------------------------------------------------------ */
    /* Proactive inheritance: the recorded form, kept current                */
    /* ------------------------------------------------------------------ */

    /**
     * WHY A FLUSH HAPPENS WHEN NOBODY PRESSED ANYTHING.
     *
     * With inheritance on, a queued job is built from the form Wan2GP
     * recorded for the model - and Wan2GP records that only when the user
     * *commits* it: Generate, its own Add to Queue, applying a LoRA set,
     * switching model. Nothing else writes it. So on a fresh start, with a
     * page the user has set up but not generated from, there is no recorded
     * form at all, and a job composed from the Clipboard tab falls through
     * to the settings Wan2GP loads for that model from disk. Close, often
     * identical, and not what the user is looking at.
     *
     * The fix that suggests itself - flush at the press - cannot be had from
     * the Clipboard tab: its button is a server-side Gradio event, and by
     * the time the server is composing, the moment to ask the browser for
     * anything has passed. Making the press wait on a round trip through a
     * second tab's iframe would put a page in the critical path of a queue
     * whose whole point is that pages are not in it.
     *
     * So the commit happens *before* any press, at the moments when it is
     * both free and certain to be needed:
     *
     *   - when the WanGP page becomes ready and inheritance is on, which is
     *     the one that removes "generate once first" entirely;
     *   - when the WanGP tab stops being the tab on screen, which is the
     *     last instant an uncommitted slider still exists and also, for
     *     anyone about to press Add to Queue in the Clipboard tab, the
     *     instant immediately before they do;
     *   - when the page goes to the background.
     *
     * Every one of them is advisory. A flush that does not happen leaves
     * exactly the behaviour there was before this existed, which is why none
     * of it is allowed to block, retry or report a failure.
     */
    /**
     * The server's answer to "is anything going to read this form". Pushed in
     * by the public API from the snapshot it already takes; see tellBridge.
     * Turning it on with a page already ready flushes once, so that switching
     * the setting on is enough - there is nothing else to do and nothing to
     * generate first.
     */
    function inheritSettings(on) {
        const wanted = on === true;
        const changed = P.wanted !== wanted;
        P.wanted = wanted;
        if (changed) { say("settings inheritance is " + (wanted ? "on; WanGP's live form is committed ahead of a press" : "off; WanGP's form is left alone")); }
        if (wanted && changed) { flushProactively("inheritance turned on"); }
        return wanted;
    }

    /**
     * One commit, at most one at a time. Returns nothing: no caller of this
     * is waiting on it, by design.
     *
     * With a WanGP page that reports its changes (``S.formWatch``) this knows
     * whether there is anything to carry: a record that already holds every
     * change this page was told of is left alone, and one that does not is
     * saved at once, whatever the gap - leaving the tab is the last moment an
     * uncommitted value exists. Without one it cannot know, so it commits
     * and keeps the gap, as it always did.
     */
    function flushProactively(why) {
        if (P.wanted !== true) { return; }
        if (P.running) { return; }
        if (!S.ready || !S.bridgeSession) { return; }
        if (S.formWatch && P.current) { return; }
        const now = Date.now();
        if (!S.formWatch && P.lastAt && now - P.lastAt < PROACTIVE_GAP_MS) { return; }
        startSave(why, false);
    }

    /* ------------------------------------------------------------------ */
    /* Saving as the form changes, and before every send                     */
    /* ------------------------------------------------------------------ */

    /**
     * WHY THE FORM IS SAVED WHILE IT IS BEING CHANGED.
     *
     * The commits above happen at moments that are free, and they leave one
     * hole: a value changed while the WanGP tab stays on screen and the page
     * stays in front is committed by none of them. A LoRA weight changed
     * there and then sent from the gallery composed at the old weight. So the
     * WanGP page says when somebody touches its form (FORM_CHANGED, only
     * people's own events, throttled), and about a second after the last
     * notice the form is committed: one press and one look, never two at
     * once, each question with its own limit. It is the same commit as every
     * other one - WanGP's own chain - so a page mid settings-load refuses it
     * (FLUSH_SUPPRESSED) exactly as it refuses a press.
     *
     * Nothing here is held open and nothing polls: a notice is a message
     * inside this browser, and a save is one short question to WanGP.
     */
    function onFormChanged(payload) {
        P.changes += 1;
        P.current = false;
        if (P.changeTimer) { clearTimeout(P.changeTimer); }
        P.changeTimer = setTimeout(saveOnChange, SAVE_QUIET_MS);
    }

    function saveOnChange() {
        P.changeTimer = 0;
        // Nothing reads the record, or nobody has said yet whether anything
        // does: a notice changes nothing about that.
        if (P.wanted !== true) { return; }
        // The save in flight looks again when it finishes; see afterSave.
        if (P.running) { return; }
        startSave("the WanGP form changed", true);
    }

    /** The one way a save in the background starts. */
    function startSave(why, fromChange) {
        if (!S.ready || !S.bridgeSession) { return false; }
        P.running = true;
        P.lastAt = Date.now();
        const covered = P.changes;
        // Every notice so far is this save's to carry - leaving the tab a
        // moment after a change must not be followed by the same save again.
        if (P.changeTimer) { clearTimeout(P.changeTimer); P.changeTimer = 0; }
        if (fromChange) { P.saves += 1; }
        let done;
        try {
            done = flushForm({ reason: why, quiet: true, settleMs: SAVE_SETTLE_MS });
        } catch (e) {
            P.running = false;
            return false;
        }
        Promise.resolve(done).then(function (answer) { afterSave(answer, covered); },
                                   function () { afterSave(null, covered); });
        return true;
    }

    function afterSave(answer, covered) {
        P.running = false;
        if (answer) { P.counted = !!answer.counted; }
        if (P.changes === covered && savedOutcome(answer)) { P.current = true; }
        // A notice that landed while this save ran has its own quiet second
        // coming, or had it while this one held the flag; either way it gets
        // a save of its own and is never folded into one that began before it.
        if (P.changes !== covered && !P.changeTimer) { P.changeTimer = setTimeout(saveOnChange, SAVE_QUIET_MS); }
    }

    /**
     * Save before a send: what the gallery's Generate and Clipboard's Add to
     * Queue ask for just before they hand a job to the server, which then
     * composes it from WanGP's record.
     *
     * Resolves - never rejects - within SEND_SAVE_BUDGET_MS with
     * ``{flush}``: one of the FLUSH_* outcomes, or "" when nothing will read
     * the record (inheritance off, or a queue this page runs itself). A
     * record that already holds every change the WanGP page reported
     * answers ``unchanged`` at once; otherwise the form is committed and
     * the wait lasts until the record moves, up to the limit. Past it, or
     * with no WanGP page to ask, the answer is ``unavailable`` and the job
     * goes with WanGP's last saved settings - the job says so.
     */
    function saveForSend(reason) {
        const why = text(reason, 60) || "a send";
        if (P.wanted === false) { return Promise.resolve({ ok: true, flush: "" }); }
        if (!ensure() || !S.ready || !S.bridgeSession) {
            say("save before send: " + FLUSH_UNAVAILABLE + " [" + why + "] (no WanGP page in this browser to ask)");
            return Promise.resolve({ ok: true, flush: FLUSH_UNAVAILABLE });
        }
        // "Nothing new since the last save" is only ever as good as the
        // notices behind it, and a WanGP page that changes its own form by
        // script - a settings file loaded, a preset applied - sends none. So
        // a bridge that counts WanGP's saves, where a save is seen to land in
        // a moment whatever it saved, is always asked: what is on its screen
        // is what the job gets. Only an older bridge, whose save of an
        // unchanged form can be told from no save at all only by waiting out
        // the whole limit, keeps the shortcut.
        if (S.formWatch && P.current && !P.counted && !P.running && !P.changeTimer) {
            say("save before send: nothing new since the last save [" + why + "]");
            return Promise.resolve({ ok: true, flush: FLUSH_UNCHANGED, already: true });
        }
        const covered = P.changes;
        // A save that was about to happen is this one now.
        if (P.changeTimer) { clearTimeout(P.changeTimer); P.changeTimer = 0; }
        return new Promise(function (resolve) {
            let settled = false;
            const finish = function (answer) {
                if (settled) { return; }
                settled = true;
                clearTimeout(limit);
                resolve(answer);
            };
            // Wall-clock, not an on-screen deadline: this is a person waiting
            // on a button, and the promise to them is two seconds.
            const limit = setTimeout(function () {
                say("save before send: no answer within " + SEND_SAVE_BUDGET_MS + " ms [" + why
                    + "]; the job goes with WanGP's last saved settings");
                finish({ ok: true, flush: FLUSH_UNAVAILABLE, timed_out: true });
                if (!P.changeTimer) { P.changeTimer = setTimeout(saveOnChange, SAVE_QUIET_MS); }
            }, SEND_SAVE_BUDGET_MS);
            let asked;
            try {
                asked = flushForm({ reason: "before " + why, timeoutMs: SEND_POLL_BUDGET_MS, callTimeoutMs: SEND_SAVE_BUDGET_MS });
            } catch (e) {
                finish({ ok: true, flush: FLUSH_UNAVAILABLE });
                return;
            }
            Promise.resolve(asked).then(function (answer) {
                const outcome = answer && typeof answer.flush === "string" && answer.flush ? answer.flush : FLUSH_UNAVAILABLE;
                if (answer) { P.counted = !!answer.counted; }
                if (!settled && P.changes === covered && savedOutcome(answer)) { P.current = true; }
                // A save the send could not make - WanGP mid settings-load,
                // or one it never made - is tried again in the background a
                // second later, as one past the limit is: what is on WanGP's
                // screen still has to reach its record for the next job.
                if (!settled && !P.current && !savedOutcome(answer) && !P.changeTimer) {
                    P.changeTimer = setTimeout(saveOnChange, SAVE_QUIET_MS);
                }
                finish({ ok: true, flush: outcome });
            }, function () { finish({ ok: true, flush: FLUSH_UNAVAILABLE }); });
        });
    }

    /**
     * Whether jobs are built from this page's settings, from the public
     * API's last snapshot, when that API was here first.
     *
     * The API tells this file after every snapshot it takes - but a snapshot
     * taken before this file had loaded told nobody, and the next one may be
     * an hour away. Reading what it already knows makes the order the two
     * files load in not matter.
     */
    function pullInheritance() {
        try {
            const api = window.minipaintInterop;
            const snapshot = api && api.wangp && typeof api.wangp.snapshotState === "function"
                ? api.wangp.snapshotState() : null;
            if (snapshot && typeof snapshot.inherit === "boolean") {
                inheritSettings(snapshot.inherit && snapshot.unattended !== false);
            }
        } catch (e) { /* the next snapshot will say */ }
    }

    /**
     * The WanGP tab leaving the screen. Forge switches tabs by hiding the
     * panel rather than by navigating, so there is no unload to hang this
     * on - but an iframe in a hidden panel stops intersecting, which is the
     * same fact stated in a way the browser will tell us.
     */
    function watchOnScreen(frame) {
        if (!frame) { return; }
        P.onScreen = null;
        P.intersecting = null;
        if (typeof window.IntersectionObserver !== "function") {
            // An engine without it cannot say where the frame is; the tab's
            // panel still says whether the tab is selected, which is the
            // half that matters.
            P.intersecting = true;
            syncOnScreen("the WanGP tab left the screen");
            return;
        }
        try {
            if (P.observer) { P.observer.disconnect(); }
            P.observer = new window.IntersectionObserver(function (entries) {
                for (const entry of entries) {
                    P.intersecting = !!(entry && entry.isIntersecting);
                    syncOnScreen("the WanGP tab left the screen");
                }
            });
            P.observer.observe(frame);
        } catch (e) { /* an engine without it loses the trigger, nothing else */ }
    }

    /**
     * On screen means both: the WanGP tab is the selected one, and the frame
     * intersects the viewport. A parked frame does the second - it is parked
     * inside the viewport, invisible - so intersection alone stopped meaning
     * anything the moment the panel stopped being hidden. Leaving is the last
     * moment an uncommitted form exists, and the heartbeat only beats for a
     * page somebody can see.
     */
    function syncOnScreen(why) {
        const showing = T.selected === false ? false : P.intersecting;
        const was = P.onScreen;
        if (was === showing) { return; }
        P.onScreen = showing;
        // Only the leaving edge, and only once it has been seen on screen: a
        // panel that was hidden all along has no uncommitted anything to carry.
        if (was === true && showing === false) { flushProactively(why); }
        heartbeatSync();
    }

    /* ------------------------------------------------------------------ */
    /* The tab's panel: parked, never hidden                                 */
    /* ------------------------------------------------------------------ */

    /**
     * WHY THE PANEL IS PARKED RATHER THAN HIDDEN.
     *
     * Gradio switches an unselected tab's panel off with an inline
     * `display: none`. A document inside a box that does not exist is not
     * being rendered, and Firefox gives such a document no animation frames
     * at all - while Gradio 5, inside the WanGP page, runs its event dispatch
     * and its component updates inside animation frames. So the WanGP page
     * stood still whenever another Forge tab was selected (the bridge's
     * fallback timer was running thousands of its frames for it), and every
     * return was a display:none -> block relayout of the whole page. WanGP
     * in a tab of its own has neither, which is why it never froze there.
     *
     * The stylesheet does the parking: keyed on the very inline style Gradio
     * writes, it keeps the panel a laid-out box - fixed in the viewport,
     * invisible, unfocusable, untouchable - from its first paint, with no
     * script in the loop. What this file adds is the part a stylesheet
     * cannot: the panel's real width, kept across the switch so WanGP's
     * layout never changes; the frame fitted for where the panel WILL be
     * rather than where it is parked; "on screen" for the heartbeat and the
     * leaving flush meaning the tab is selected, since a parked frame still
     * intersects the viewport; and a journal line each way, with how many
     * frames the WanGP page got while it was parked.
     *
     * Those counts are the measurement, and they said something the tests
     * could not: Chromium keeps a parked frame's animation frames flowing,
     * the host's Firefox does not (it throttles a document whose embedder is
     * visibility: hidden - 4 frames by the browser in 33 minutes parked,
     * 16119 by the bridge's timer). What the parking gives everywhere is
     * geometry: no relayout on return, the width kept. See
     * docs/wangp/PARKED_PANEL_2026-09-25.txt, section 6.
     *
     * Found from the tab's own root, never by id: Forge names the panel
     * `#tab_wangp` and the stylesheet addresses that; the class this marks it
     * with covers a host that named it otherwise.
     */
    function tabPanel() {
        const holder = rootElement();
        if (!holder || typeof holder.closest !== "function") { return null; }
        try { return holder.closest(".tabitem, [role='tabpanel']"); } catch (e) { return null; }
    }

    /** Whether Gradio has switched this panel off - the inline style it
     * writes on every tab change, which the stylesheet's parking is keyed on. */
    function panelSwitchedOff(panel) {
        try { return !!(panel && panel.style && panel.style.display === "none"); } catch (e) { return false; }
    }

    /** Whether the WanGP tab is not the selected one right now. */
    function parked() {
        return panelSwitchedOff(T.panel || tabPanel());
    }

    /** The tab's panel while the assistant's focus mode has given it the
     * whole window, else null. Read from the class that extension writes,
     * never from the panel's geometry: a panel that happens to fill the
     * window is not one somebody asked to. */
    function focusedPanel() {
        const panel = T.panel || tabPanel();
        try {
            return panel && panel.classList && panel.classList.contains(FOCUS_ROOT_CLASS) ? panel : null;
        } catch (e) { return null; }
    }

    function watchTabPanel() {
        const panel = tabPanel();
        if (!panel) { return false; }
        if (T.panel === panel) { return true; }
        T.panel = panel;
        try { panel.classList.add(TAB_PANEL_CLASS); } catch (e) { /* the id-keyed rule still parks it */ }
        if (T.observer) {
            try { T.observer.disconnect(); } catch (e) { /* gone with its page */ }
            T.observer = null;
        }
        if (typeof MutationObserver === "function") {
            try {
                // One element, two attributes: the inline style Gradio writes
                // on every tab change, and the class the assistant's focus
                // mode puts on and takes off (FOCUS_ROOT_CLASS).
                T.observer = new MutationObserver(function () {
                    panelChanged();
                    try { layout(); } catch (e) { /* section 27.1 */ }
                });
                T.observer.observe(panel, { attributes: true, attributeFilter: ["style", "class"] });
            } catch (e) { T.observer = null; }
        }
        panelChanged();
        return true;
    }

    /** The tab was selected or deselected: say so, keep what a parked panel
     * needs kept, and tell the rest of this file what on screen means now. */
    function panelChanged() {
        const selected = !parked();
        if (selected === T.selected) { return; }
        const first = T.selected === null;
        T.selected = selected;
        if (!selected) {
            T.parks += 1;
            T.parkedAt = Date.now();
            T.framesAtPark = frameCounts();
            keepPanelWidth();
            say("tab: the WanGP tab " + (first ? "is not the one on screen" : "left the screen")
                + "; its page is parked - laid out, invisible");
        } else {
            let meanwhile = "";
            const frames = frameCounts();
            if (frames && T.framesAtPark) {
                meanwhile = "; meanwhile its page ran " + Math.max(0, frames.native - T.framesAtPark.native)
                    + " frames by the browser and " + Math.max(0, frames.timed - T.framesAtPark.timed) + " by the bridge's timer";
            }
            say("tab: the WanGP tab is on screen"
                + (T.parkedAt ? " again after " + seconds(Date.now() - T.parkedAt) + " parked" : "") + meanwhile);
            T.parkedAt = 0;
            T.framesAtPark = null;
            if (!first) {
                sessionCheck("the WanGP tab came on screen");
                // The page's theme may have been switched while the tab was
                // away; presentation only, and silent unless it changed.
                try { theme(); } catch (e) { /* section 27.1 */ }
            }
        }
        syncOnScreen("the WanGP tab left the screen");
    }

    /**
     * The panel's width in its place, written where the stylesheet's parked
     * rule reads it. Measured from the panel itself while it is shown, and
     * from its container - the box it fills when shown - while it is parked,
     * so a page that opened on another tab parks WanGP at its real width from
     * the start. Written only when it changed: the write resizes a box the
     * frame sizer's observer is watching.
     */
    function keepPanelWidth() {
        const panel = T.panel;
        if (!panel || !panel.style || typeof panel.style.setProperty !== "function") { return 0; }
        let width = 0;
        try {
            if (!panelSwitchedOff(panel)) {
                width = panel.getBoundingClientRect().width;
            } else {
                const parent = panel.parentElement;
                width = parent ? (parent.clientWidth || 0) : 0;
                if (width && window.getComputedStyle) {
                    const style = window.getComputedStyle(parent);
                    width -= (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0);
                }
            }
        } catch (e) { return 0; }
        width = Math.round(width);
        if (width <= 0) { return 0; }
        const wanted = width + "px";
        try {
            if (panel.style.getPropertyValue(PARKED_WIDTH_PROPERTY) !== wanted) {
                panel.style.setProperty(PARKED_WIDTH_PROPERTY, wanted);
            }
        } catch (e) { return 0; }
        return width;
    }

    /** The bridge's frame counters in the WanGP page, or null. Same origin,
     * so the handle its head script leaves on its window is simply read. */
    function frameCounts() {
        try {
            const frame = S.frame || frameElement();
            const handle = frame && frame.contentWindow && frame.contentWindow.__minipaintFrames;
            if (!handle) { return null; }
            return { timed: Number(handle.timedFrames) || 0, native: Number(handle.nativeFrames) || 0 };
        } catch (e) { return null; }
    }

    /**
     * Where the column's top will be once the tab is on screen, while the
     * panel is parked at the top of the viewport: just under the tab strip,
     * plus the column's own offset inside the panel - measurable now, since
     * the parked panel is laid out. Null when the strip cannot be found; the
     * real measurement corrects any difference on the first show.
     */
    function shownTop(columnBox) {
        try {
            const panel = T.panel || tabPanel();
            const tabs = panel && panel.parentElement;
            const strip = tabs && tabs.querySelector ? tabs.querySelector(".tab-nav, [role='tablist']") : null;
            if (!panel || !strip) { return null; }
            const offset = columnBox.top - panel.getBoundingClientRect().top;
            return strip.getBoundingClientRect().bottom + offset;
        } catch (e) { return null; }
    }

    /* ------------------------------------------------------------------ */
    /* The heartbeat: is the WanGP page still there to answer               */
    /* ------------------------------------------------------------------ */

    /**
     * WHAT THIS WATCHES, AND WHAT IT CANNOT SEE.
     *
     * The WanGP page lives in an iframe on this page's own origin, so it runs
     * on this page's thread. Every five seconds while the WanGP tab is on
     * screen, this asks the script in that page whether it is there (PING),
     * and the script answers on the spot (PONG) - a message inside this
     * browser, with no request and no Gradio event anywhere in it. Nothing is
     * held open, and nothing runs while the tab is hidden or off screen.
     *
     * Because the two share a thread, an answer that comes late means this
     * page was busy as much as WanGP was, and the journal says which: every
     * miss is written with how late this page's own timer ran. An answer
     * that never comes means there is no WanGP document able to answer - it
     * reloaded and did not come back, landed on an error page, lost its
     * script, or never finished loading. That is what the bar is for.
     *
     * What it cannot see is WanGP's own connection stalling while its page
     * still runs: the page answers, and its Gradio events wait. The answer
     * carries how long the bridge has been waiting on one of those, and the
     * journal says so - but nothing acts on it, because a request can sit
     * behind a generation for minutes without anything being wrong, and a
     * reload in the middle of that would be the fault instead of the cure.
     *
     * After twenty seconds of silence on screen the tab says "WanGP stopped
     * responding" and offers to reload the view; ten seconds later it does,
     * unless dismissed. A reload is this page loading the WanGP page again,
     * in the same frame: WanGP's queue and a generation it is running live in
     * WanGP's process and are not touched. At most one automatic reload
     * every two minutes, and three in the life of this page; after that the
     * bar only offers the button.
     */
    const HEARTBEAT_MS = 5000;
    const STUCK_AFTER_MS = 20000;
    //: A WanGP page that has not finished loading gets longer before it is
    //: called stuck: a slow load reloaded is a slower load, and a load that
    //: has stalled outright is still caught, a little later.
    const LOAD_STUCK_AFTER_MS = 60000;
    const RELOAD_COUNTDOWN_MS = 10000;
    const RELOAD_GAP_MS = 2 * 60 * 1000;
    const RELOADS_MAX = 3;
    //: A timer this late means the whole page was busy, not only WanGP.
    const LATE_TICK_MS = 1000;
    //: A bridge request waiting this long on Gradio is worth one line.
    const BUSY_NOTE_MS = 15000;
    const STUCK_BAR_ID = "minipaint-wangp-stuck";
    const STUCK_BAR_CLASS = "minipaint-wangp-stuck";
    //: The setup warning: WanGP's GGUF kernels older than it asks for, or
    //: missing, as the server found (minipaint_neo/wangp/kernels.py). Laid
    //: over the bottom of the frame, so it never covers the heartbeat's bar.
    const SETUP_BAR_ID = "minipaint-wangp-setup-warning";
    const SETUP_BAR_CLASS = "minipaint-wangp-setup";
    //: What the server may say, and how much of it is shown.
    const SETUP_CODES = ["GGUF_KERNELS_OUTDATED", "GGUF_KERNELS_UNAVAILABLE"];
    const W = { shown: [], dismissed: {}, said: {} };

    const H = {
        //: A bridge that answers pings has been ready in this page. Before
        //: that there is nothing to miss: a page that never came up is the
        //: handshake's to report, not this.
        armed: false,
        //: The frame's document has not finished loading (or has not said so).
        loading: false,
        timer: 0,
        due: 0,
        lastTick: 0,
        heardAt: 0,
        //: On-screen time without a word from the WanGP page. Time away is
        //: never counted: nobody could have seen the page either way.
        silentMs: 0,
        pingId: "",
        missed: 0,
        busyNoted: false,
        stuck: false,
        dismissed: false,
        countdown: null,
        countdownEnds: 0,
        ticker: 0,
        reloads: 0,
        lastReloadAt: 0,
        //: Every reload, by the button or on its own, for a bug report.
        reloadsTotal: 0,
        //: The WanGP page's Gradio session was reset underneath it (the
        //: bridge said so): the page answers and is useless. The bar in its
        //: other wording, and the same bounded reload. See sessionLost.
        lost: false
    };

    //: What the bridge last said about the page's Gradio session, and the
    //: one bounded question asked on a return to the tab. See noteSession.
    const SESSION_CHECK_GAP_MS = 30000;
    const G = {
        closed: null,
        reset: false,
        silentS: null,
        checks: 0,
        lastCheckAt: 0,
        closedNoted: false
    };

    function seconds(ms) { return (Math.round(ms / 100) / 10) + "s"; }

    /** Whether the heartbeat should be beating now. */
    function heartbeatWatching() {
        return H.armed && !!S.frame && S.frame.isConnected !== false && onScreen() && P.onScreen === true;
    }

    /** Start, or stop, according to what is true now. Cheap and idempotent:
     * called on every change that could matter. */
    function heartbeatSync() {
        if (heartbeatWatching()) {
            if (!H.timer) {
                H.lastTick = 0;
                heartbeatSchedule(0);
            }
            return;
        }
        heartbeatPause();
    }

    function heartbeatPause() {
        if (H.timer) { clearTimeout(H.timer); H.timer = 0; }
        // The time away is not silence, and a ping sent before it is not
        // waited on. A countdown does not run for a view nobody is looking at.
        H.lastTick = 0;
        H.pingId = "";
        stopCountdown();
    }

    function heartbeatSchedule(ms) {
        H.due = Date.now() + ms;
        H.timer = setTimeout(heartbeatTick, ms);
    }

    function heartbeatTick() {
        H.timer = 0;
        if (!heartbeatWatching()) { heartbeatPause(); return; }
        const now = Date.now();
        const late = Math.max(0, now - H.due);
        if (H.lastTick && H.heardAt < H.lastTick) {
            H.silentMs += now - H.lastTick;
            if (H.pingId) {
                H.missed += 1;
                say("heartbeat: no answer from the WanGP page for " + seconds(H.silentMs) + " on screen ("
                    + H.missed + " ping" + (H.missed === 1 ? "" : "s") + "); this page's own timer ran " + late + " ms late - "
                    + (late >= LATE_TICK_MS ? "this whole page was busy, not only WanGP"
                                            : "this page was on time, so the silence is the WanGP page's"));
            }
        }
        H.lastTick = now;
        if (H.silentMs >= (H.loading ? LOAD_STUCK_AFTER_MS : STUCK_AFTER_MS)) { stuck(); }
        H.pingId = "";
        if (S.ready && S.bridgeSession && S.ping) {
            const requestId = hex32();
            if (post(PING, requestId, {})) { H.pingId = requestId; }
        }
        heartbeatSchedule(HEARTBEAT_MS);
    }

    /** The WanGP page said something. Whatever it was, it is there. */
    function heard() {
        H.heardAt = Date.now();
        if (!H.silentMs && !H.missed && !H.stuck) { return; }
        say("heartbeat: the WanGP page answered again after " + seconds(H.silentMs) + " on screen without a word"
            + (H.missed ? " (" + H.missed + " ping" + (H.missed === 1 ? "" : "s") + " unanswered)" : ""));
        H.silentMs = 0;
        H.missed = 0;
        // The episode is over, and a dismissal was about that one.
        H.dismissed = false;
        if (H.stuck) { hideStuckBar("the WanGP page answered again"); }
    }

    function onPong(requestId, payload) {
        if (requestId === H.pingId) { H.pingId = ""; }
        const busy = Number(payload && payload.busy_ms) || 0;
        if (busy >= BUSY_NOTE_MS && !H.busyNoted) {
            H.busyNoted = true;
            say("heartbeat: the WanGP page is here, but its bridge has waited " + seconds(busy)
                + " for WanGP to answer '" + text(payload.op, 20) + "' (" + (Number(payload.waiting) || 0)
                + " more behind it) - WanGP's own connection may be stuck, or busy behind a generation; nothing is done about it");
        } else if (busy < BUSY_NOTE_MS && H.busyNoted) {
            H.busyNoted = false;
            say("heartbeat: the WanGP page's bridge is no longer waiting on WanGP");
        }
    }

    /** A bridge that answers pings is ready: from now on, silence counts. */
    function heartbeatReady() {
        if (S.ready) { H.loading = false; }
        if (S.ready && S.ping && !H.armed) {
            H.armed = true;
            say("heartbeat: watching the WanGP page every " + (HEARTBEAT_MS / 1000) + "s while its tab is on screen");
        }
        heartbeatSync();
    }

    /** A new document in the frame gets its own time to come up. */
    function heartbeatNewDocument(loaded) {
        H.loading = !loaded;
        H.silentMs = 0;
        H.missed = 0;
        H.pingId = "";
        H.lastTick = 0;
        H.dismissed = false;
        if (H.stuck) { hideStuckBar("the WanGP view loaded again"); }
        if (H.lost) {
            H.lost = false;
            removeStuckBar();
            say("session: the WanGP view loaded again - a new session, and the old one's loss is over");
        }
        G.reset = false;
        G.closed = null;
        G.closedNoted = false;
    }

    function autoReloadAllowed() {
        if (H.reloads >= RELOADS_MAX) { return false; }
        return !H.lastReloadAt || Date.now() - H.lastReloadAt >= RELOAD_GAP_MS;
    }

    /** Silent for too long on screen: say so, and offer the fix. */
    function stuck() {
        if (!H.stuck) {
            H.stuck = true;
            say("heartbeat: the WanGP page has not answered for " + seconds(H.silentMs)
                + " on screen; showing 'WanGP stopped responding'"
                + (autoReloadAllowed() ? " and reloading the view in " + (RELOAD_COUNTDOWN_MS / 1000) + "s unless dismissed"
                                       : " with the button only (" + (H.reloads >= RELOADS_MAX
                                           ? RELOADS_MAX + " automatic reloads already in this page"
                                           : "an automatic reload was made less than " + (RELOAD_GAP_MS / 60000) + " minutes ago") + ")"));
            // A frame whose handshake ended is offered one more round first:
            // it costs nothing, and a page that was only slow comes back
            // without being reloaded.
            if (!S.ready) { rearm(); }
        }
        if (H.dismissed) { return; }
        showStuckBar();
        if (!H.countdown && autoReloadAllowed()) { startCountdown(); }
    }

    function startCountdown() {
        stopCountdown();
        H.countdownEnds = Date.now() + RELOAD_COUNTDOWN_MS;
        H.countdown = deadline(RELOAD_COUNTDOWN_MS, function () {
            H.countdown = null;
            stopTicker();
            if (!(H.stuck || H.lost) || H.dismissed || !autoReloadAllowed()) { drawStuckBar(); return; }
            H.reloads += 1;
            H.lastReloadAt = Date.now();
            reloadView((H.lost ? "the page's session was reset" : "no answer for " + seconds(H.silentMs) + " on screen")
                + " (automatic reload " + H.reloads + " of " + RELOADS_MAX + ")");
        });
        stopTicker();
        H.ticker = setInterval(drawStuckBar, 1000);
        drawStuckBar();
    }

    function stopCountdown() {
        if (H.countdown) { H.countdown.cancel(); H.countdown = null; }
        H.countdownEnds = 0;
        stopTicker();
        if (H.stuck || H.lost) { drawStuckBar(); }
    }

    function stopTicker() {
        if (H.ticker) { clearInterval(H.ticker); H.ticker = 0; }
    }

    /**
     * Load the WanGP page again, in the same frame.
     *
     * No Gradio event and no request of this page's own: the frame navigates
     * to the address it already had, and its load event starts a fresh
     * handshake the way any reload does. What was in flight on the old page
     * is retired as unconfirmed, never as refused - see abandon().
     */
    function reloadView(why) {
        const frame = S.frame;
        H.reloadsTotal += 1;
        hideStuckBar("");
        heartbeatNewDocument(false);
        if (!frame || frame.isConnected === false) {
            say("heartbeat: no WanGP frame to reload (" + text(why, 120) + "); asking the tab to paint one");
            if (requestIframeRepair("the stuck view had no frame to reload")) { return false; }
            return false;
        }
        const src = frame.getAttribute("src") || "";
        say("heartbeat: reloading the WanGP view (" + text(why, 160) + ")");
        try {
            if (src) { frame.setAttribute("src", src); }
            else if (frame.contentWindow) { frame.contentWindow.location.reload(); }
        } catch (e) {
            say("heartbeat: the WanGP view could not be reloaded (" + text(e && e.message, 80) + ")");
            return false;
        }
        return true;
    }

    /** The frame's document finished loading: a fresh one, with its own
     * twenty seconds, and a leaving worth hearing about. */
    function frameLoaded(frame) {
        heartbeatNewDocument(true);
        watchFrameLeaving(frame);
    }

    /**
     * Know when the WanGP document in the frame goes away - WanGP reloading
     * its own page, say - so the silence until the next one has loaded is
     * judged as a load and not as a page that stopped answering. Same origin,
     * so its window can be listened to; a frame that cannot be is judged the
     * ordinary way.
     */
    function watchFrameLeaving(frame) {
        try {
            const inner = frame && frame.contentWindow;
            if (!inner || inner.__minipaintLeaving) { return; }
            inner.__minipaintLeaving = true;
            inner.addEventListener("pagehide", function () {
                if (frame === S.frame) { H.loading = true; }
            });
        } catch (e) { /* not ours to listen to */ }
    }

    /** The bar, if it is on the page. */
    function stuckBarElement() {
        const scope = app();
        const direct = scope.getElementById ? scope.getElementById(STUCK_BAR_ID) : null;
        if (direct) { return direct; }
        return scope.querySelector ? scope.querySelector("#" + STUCK_BAR_ID) : null;
    }

    /**
     * Put the bar over the top of the frame.
     *
     * Written by the browser, like the recovery notice and for the same
     * reason: the tab's own surfaces are painted through a Gradio event, and
     * this says the page behind that event is not answering. It is laid over
     * the frame rather than in the column's flow, because the frame's height
     * is measured to fill the window and a bar in the flow would push the
     * management panel off its bottom edge. Its geometry is inline, so it is
     * where it should be even with no stylesheet; the stylesheet only dresses
     * it. Every word in it is a constant.
     */
    function showStuckBar() {
        const holder = rootElement();
        if (!holder || typeof holder.appendChild !== "function") { return false; }
        let bar = stuckBarElement();
        if (!bar) {
            try {
                bar = document.createElement("div");
                bar.id = STUCK_BAR_ID;
                bar.className = STUCK_BAR_CLASS;
                bar.setAttribute("role", "alert");
                bar.style.cssText = "position:absolute;top:8px;left:50%;transform:translateX(-50%);z-index:30;"
                    + "display:flex;flex-wrap:wrap;align-items:center;gap:0.6em;max-width:calc(100% - 16px);box-sizing:border-box;";
                const words = document.createElement("span");
                words.className = STUCK_BAR_CLASS + "-text";
                const reload = document.createElement("button");
                reload.type = "button";
                reload.className = STUCK_BAR_CLASS + "-reload";
                reload.textContent = "Reload view";
                reload.addEventListener("click", function () {
                    say("heartbeat: 'Reload view' pressed");
                    reloadView("'Reload view' pressed");
                });
                const dismiss = document.createElement("button");
                dismiss.type = "button";
                dismiss.className = STUCK_BAR_CLASS + "-dismiss";
                dismiss.textContent = "Dismiss";
                dismiss.addEventListener("click", function () {
                    // The bar goes; the episode does not. It ends when the
                    // WanGP page answers or loads again, and only then can
                    // the next silence put the bar back.
                    H.dismissed = true;
                    say("heartbeat: '" + barTitle() + "' dismissed; no automatic reload until the WanGP page "
                        + (H.lost ? "loads again" : "answers or loads again"));
                    removeStuckBar();
                });
                bar.appendChild(words);
                bar.appendChild(reload);
                bar.appendChild(dismiss);
            } catch (e) {
                return false;
            }
            try {
                if (window.getComputedStyle && window.getComputedStyle(holder).position === "static") { holder.style.position = "relative"; }
            } catch (e) { /* the bar still shows, only less precisely placed */ }
            try { holder.appendChild(bar); } catch (e) { return false; }
        }
        bar.hidden = false;
        drawStuckBar();
        return true;
    }

    function drawStuckBar() {
        const bar = stuckBarElement();
        const words = bar && bar.querySelector ? bar.querySelector("." + STUCK_BAR_CLASS + "-text") : null;
        if (!words) { return; }
        let line = barTitle() + ".";
        if (H.countdown && H.countdownEnds) {
            line += " Reloading the view in " + Math.max(0, Math.ceil((H.countdownEnds - Date.now()) / 1000)) + "s.";
        } else if (H.reloads >= RELOADS_MAX) {
            line += " It has been reloaded automatically " + RELOADS_MAX + " times; reload it yourself if it stays stuck.";
        }
        words.textContent = line;
    }

    /**
     * What the server found wrong with WanGP's setup, from the interop
     * snapshot: shown over the bottom of the frame until it is dismissed or
     * the server stops saying it. A warning dismissed once stays dismissed
     * for this page unless its versions change. Every word comes from the
     * server's fixed sentences, written as text.
     */
    function setupWarnings(found) {
        const list = [];
        for (const item of Array.isArray(found) ? found : []) {
            if (!item || SETUP_CODES.indexOf(item.code) === -1) { continue; }
            const key = [item.code, text(item.installed, 40), text(item.wanted, 40)].join("|");
            if (W.dismissed[key]) { continue; }
            list.push({ key: key, message: text(item.message, 400), fix: text(item.fix, 400) });
            if (!W.said[key]) {
                W.said[key] = true;
                say("setup: " + item.code + " shown (installed " + (text(item.installed, 40) || "?")
                    + ", wanted " + (text(item.wanted, 40) || "?") + ")");
            }
        }
        W.shown = list;
        if (!list.length) { removeSetupBar(); return 0; }
        drawSetupBar();
        return list.length;
    }

    function setupBarElement() {
        const scope = app();
        const direct = scope.getElementById ? scope.getElementById(SETUP_BAR_ID) : null;
        if (direct) { return direct; }
        return scope.querySelector ? scope.querySelector("#" + SETUP_BAR_ID) : null;
    }

    function removeSetupBar() {
        const bar = setupBarElement();
        if (bar && bar.parentNode && typeof bar.parentNode.removeChild === "function") {
            try { bar.parentNode.removeChild(bar); } catch (e) { /* already gone */ }
        }
    }

    function drawSetupBar() {
        const holder = rootElement();
        if (!holder || typeof holder.appendChild !== "function") { return false; }
        let bar = setupBarElement();
        if (!bar) {
            try {
                bar = document.createElement("div");
                bar.id = SETUP_BAR_ID;
                bar.className = SETUP_BAR_CLASS;
                bar.setAttribute("role", "status");
                bar.style.cssText = "position:absolute;bottom:8px;left:50%;transform:translateX(-50%);z-index:29;"
                    + "display:flex;flex-wrap:wrap;align-items:center;gap:0.6em;max-width:calc(100% - 16px);box-sizing:border-box;";
                const words = document.createElement("span");
                words.className = SETUP_BAR_CLASS + "-text";
                const dismiss = document.createElement("button");
                dismiss.type = "button";
                dismiss.className = SETUP_BAR_CLASS + "-dismiss";
                dismiss.textContent = "Dismiss";
                dismiss.addEventListener("click", function () {
                    for (const item of W.shown) { W.dismissed[item.key] = true; }
                    say("setup: warning dismissed");
                    W.shown = [];
                    removeSetupBar();
                });
                bar.appendChild(words);
                bar.appendChild(dismiss);
            } catch (e) {
                return false;
            }
            try {
                if (window.getComputedStyle && window.getComputedStyle(holder).position === "static") { holder.style.position = "relative"; }
            } catch (e) { /* the bar still shows, only less precisely placed */ }
            try { holder.appendChild(bar); } catch (e) { return false; }
        }
        const words = bar.querySelector ? bar.querySelector("." + SETUP_BAR_CLASS + "-text") : null;
        if (words) {
            words.textContent = W.shown.map(function (item) { return item.message + " " + item.fix; }).join(" ");
        }
        bar.hidden = false;
        return true;
    }

    /** What the bar is saying: a page that stopped answering, or one that
     * answers and has lost its session. The second wins when both hold. */
    function barTitle() {
        return H.lost ? "WanGP's page lost its session" : "WanGP stopped responding";
    }

    /**
     * The bridge's word on the page's Gradio session, carried on every
     * answer from bridge 1.8.0 on: ``closed`` is Gradio's own flag (its
     * heartbeat stream dropped once, and the bridge's guard is keeping the
     * state), ``reset`` is the bridge's finding that the state was deleted
     * underneath the page. A reset page answers everything and does nothing
     * - WanGP's handlers run on a copy of the build-time state - so it is
     * shown the bar in its other wording and reloaded within the same
     * bounds as a page that stopped answering. See session_guard.py.
     */
    function noteSession(raw, from) {
        if (!raw || typeof raw !== "object") { return; }
        const closed = raw.closed === true;
        const reset = raw.reset === true;
        const silent = Number(raw.silent_s);
        G.closed = closed;
        G.silentS = isFinite(silent) && silent >= 0 ? silent : null;
        if (reset) { G.reset = true; sessionLost(from); return; }
        if (closed && !G.closedNoted) {
            G.closedNoted = true;
            say("session: the WanGP page's heartbeat stream dropped once and Gradio marked its session closed"
                + (G.silentS !== null ? " (last heard " + G.silentS + "s ago)" : "")
                + "; the bridge keeps its state while the page is heard [" + text(from, 20) + "]");
        } else if (!closed && G.closedNoted) {
            G.closedNoted = false;
            say("session: the WanGP page's session is open again (its heartbeat reconnected)");
        }
    }

    /** The page's session is gone: say so once, show the bar, reload within bounds. */
    function sessionLost(from) {
        if (!H.lost) {
            H.lost = true;
            say("session: WanGP's page lost its session - Gradio deleted its state after its heartbeat dropped"
                + (G.silentS !== null ? " (last heard " + G.silentS + "s ago)" : "")
                + "; the page answers and does nothing, so the view is shown 'WanGP's page lost its session'"
                + (autoReloadAllowed() ? " and reloaded in " + (RELOAD_COUNTDOWN_MS / 1000) + "s unless dismissed"
                                       : " with the button only") + " [" + text(from, 20) + "]");
        }
        if (H.dismissed) { return; }
        showStuckBar();
        if (!H.countdown && autoReloadAllowed()) { startCountdown(); }
    }

    /**
     * One bounded question on a return to the tab - the moment a page whose
     * session went while nobody looked is about to be used. A probe flush,
     * which writes nothing; its answer carries the session report and lands
     * in noteSession like any other. At most one every SESSION_CHECK_GAP_MS,
     * and never a timer.
     */
    function sessionCheck(why) {
        if (!S.session || !S.ready || !S.bridgeSession || H.lost) { return false; }
        const now = Date.now();
        if (G.lastCheckAt && now - G.lastCheckAt < SESSION_CHECK_GAP_MS) { return false; }
        G.lastCheckAt = now;
        G.checks += 1;
        try {
            const asked = ask(FORM_FLUSH, { probe: true }, FLUSH_CALL_TIMEOUT_MS, FORM_FLUSHED);
            Promise.resolve(asked).then(null, function () { /* an unanswered probe is not news here */ });
        } catch (e) { return false; }
        return true;
    }

    /** The episode is over: the bar and its countdown go, and the next
     * silence starts a new one. */
    function hideStuckBar(why) {
        H.stuck = false;
        removeStuckBar();
        if (why) { say("heartbeat: 'WanGP stopped responding' taken away (" + text(why, 80) + ")"); }
    }

    function removeStuckBar() {
        stopCountdown();
        const bar = stuckBarElement();
        if (bar && bar.parentNode && typeof bar.parentNode.removeChild === "function") {
            try { bar.parentNode.removeChild(bar); } catch (e) { /* already gone */ }
        }
    }

    function queueRefusal(failureCode, detail, requestId) {
        say("queue: refused before asking - " + failureCode + (detail ? " (" + text(detail, 120) + ")" : ""));
        return Promise.resolve(Object.assign(failure(failureCode, detail), { admission: "refused", request_id: requestId || "" }));
    }

    /**
     * Section 12.1: ask the live page to add itself to WanGP's queue with the
     * given overrides. Every field is optional and an absent one is
     * inherited from the page; the ids are handoff ids of files this
     * extension wrote; the prompt is text and nothing else travels. Resolves
     * with the immediate admission answer, which is never "queued" - that
     * needs a confirmation.
     */
    function queue(request) {
        request = request && typeof request === "object" ? request : {};
        const requestId = HEX32.test(String(request.request_id || "")) ? String(request.request_id) : hex32();
        if (request.request_id !== undefined && request.request_id !== null && request.request_id !== "" && requestId !== request.request_id) {
            return queueRefusal(REQUEST_INVALID, "the request id is not 32 lowercase hex characters", "");
        }
        if (!ensure() || !S.ready || !S.bridgeSession) {
            rearm();
            return queueRefusal(IFRAME_NOT_READY, "no bridge session in this page", requestId);
        }
        if (!S.queue) { return queueRefusal(BRIDGE_COMPONENT_INCOMPATIBLE, "this bridge does not offer the queue", requestId); }
        const payload = { request_id: requestId, bridge_session: S.bridgeSession };
        if (request.prompt !== undefined && request.prompt !== null) {
            if (typeof request.prompt !== "string") { return queueRefusal(REQUEST_INVALID, "the prompt is not text", requestId); }
            if (request.prompt.length > PROMPT_MAX_CHARS) { return queueRefusal(PROMPT_TOO_LONG, "over " + PROMPT_MAX_CHARS + " characters", requestId); }
            if (request.prompt.trim()) { payload.prompt = request.prompt; }
        }
        for (const name of ["start_handoff_id", "end_handoff_id"]) {
            const value = request[name];
            if (value === undefined || value === null || value === "") { continue; }
            if (!HEX32.test(String(value))) { return queueRefusal(REQUEST_INVALID, name + " is not a handoff id", requestId); }
            payload[name] = String(value);
        }
        const refs = request.reference_handoff_ids;
        if (refs !== undefined && refs !== null) {
            if (!Array.isArray(refs)) { return queueRefusal(REQUEST_INVALID, "reference_handoff_ids is not a list", requestId); }
            const kept = refs.filter(function (item) { return item !== undefined && item !== null && item !== ""; });
            if (kept.length > MAX_QUEUE_REFERENCES) { return queueRefusal(REQUEST_INVALID, "more than " + MAX_QUEUE_REFERENCES + " reference images", requestId); }
            for (const item of kept) {
                if (!HEX32.test(String(item))) { return queueRefusal(REQUEST_INVALID, "a reference id is not a handoff id", requestId); }
            }
            if (kept.length) { payload.reference_handoff_ids = kept.map(String); }
        }
        if (request.start !== undefined && request.start !== null && request.start !== "") {
            if (START_MODES.indexOf(request.start) === -1) { return queueRefusal(REQUEST_INVALID, "start is not auto or never", requestId); }
            payload.start = request.start;
        }
        if (request.model_type !== undefined && request.model_type !== null && request.model_type !== "") {
            // Protocol 5: the model this request was composed for; the bridge
            // refuses with MODEL_CHANGED when the page has moved to another.
            if (typeof request.model_type !== "string" || !MODEL_TYPE_RE.test(request.model_type)) { return queueRefusal(REQUEST_INVALID, "model_type is not a model type", requestId); }
            payload.model_type = request.model_type;
        }
        const overrides = QUEUE_FIELDS.filter(function (field) {
            return field === "prompt" ? payload.prompt !== undefined
                : field === "references" ? !!payload.reference_handoff_ids
                : !!payload[field + "_handoff_id"];
        });
        say("queue " + requestId.slice(0, 8) + ": overrides " + (overrides.length ? overrides.join(", ") : "none (the live page as it is)")
            + "; start " + (payload.start || "auto") + (payload.model_type ? "; for model " + payload.model_type : ""));
        return ask(QUEUE_REQUEST, payload, QUEUE_REQUEST_TIMEOUT_MS, QUEUE_RESULT).then(function (answer) {
            if (answer && answer.ok) { return answer; }
            // "refused" is the bridge's word, so it is only supplied for an
            // answer that came from the bridge. A settlement this side decided
            // carries no admission at all - nothing was observed, and the
            // three-value vocabulary has no word for that on purpose.
            const base = answer && answer.unconfirmed
                ? { request_id: requestId }
                : { admission: "refused", request_id: requestId };
            return Object.assign(base, answer);
        });
    }

    /**
     * WanGP's own Generate, pressed from outside its page: the live page, as
     * it is, added to WanGP's queue - generating at once when WanGP is idle
     * (route "generate"), joining the queue when it is busy (route "queue").
     * A queue request with no overrides is exactly that: the bridge writes
     * WanGP's own generate or add-to-queue trigger and WanGP's own chain
     * reads the form, so nothing is composed here or on the server and no
     * saved settings stand in for what is on screen. For the sibling
     * extension's assistant panel, whose button this is; it resolves - never
     * rejects - with queueAndConfirm's answer.
     */
    function generate() {
        say("generate: the page as it is, from outside it");
        return queueAndConfirm({ start: START_MODES[0] });
    }

    /**
     * The prompt WanGP's page shows, read (`prompt()`) or written
     * (`setPrompt(text)`), for the sibling extension's assistant panel, whose
     * prompt box on the WanGP tab these are (bridge 1.14.0). The box is the
     * one generation reads - the wizard's while WanGP's prompt wizard is on -
     * and a write is the page's own value from then on, as if it had been
     * typed there: not a queue request's overlay, so nothing puts it back.
     * Both resolve - never reject - with `{ok, prompt, wizard, written}`,
     * `prompt` being what the box holds afterwards, or a failure's
     * `{ok: false, code, message}`. A bridge that did not offer `prompt_edit`
     * (one older than 1.14.0) is never asked: BRIDGE_COMPONENT_INCOMPATIBLE,
     * whose sentence says to reinstall it.
     *
     * A write is a change to the form, so it is counted as one: WanGP's
     * record is saved a second later and no send takes the old record as
     * current (onFormChanged). It is not a touch - `state().prompt.touched`
     * counts the WanGP page's own notices only, so a box that re-reads when
     * the page was touched is not sent back to read its own writes.
     */
    function prompt() {
        return askPrompt(null);
    }

    function setPrompt(value) {
        if (typeof value !== "string") { return Promise.resolve(failure(REQUEST_INVALID, "the prompt is not text")); }
        if (value.length > PROMPT_MAX_CHARS) { return Promise.resolve(failure(PROMPT_TOO_LONG, "over " + PROMPT_MAX_CHARS + " characters")); }
        return askPrompt(value);
    }

    function askPrompt(value) {
        if (!ensure() || !S.ready || !S.bridgeSession) {
            rearm();
            return Promise.resolve(failure(IFRAME_NOT_READY, "no bridge session in this page"));
        }
        if (!S.promptEdit) {
            return Promise.resolve(failure(BRIDGE_COMPONENT_INCOMPATIBLE, "this bridge does not read or write the prompt (older than 1.14.0)"));
        }
        const writing = value !== null;
        return ask(PROMPT_REQUEST, writing ? { prompt: value } : {}, PROMPT_TIMEOUT_MS, PROMPT_RESULT).then(function (answer) {
            if (answer && answer.ok && answer.written) { onFormChanged({ touches: 1 }); }
            return answer;
        });
    }

    /**
     * A file's settings loaded into WanGP's page (bridge 1.17.0), for the
     * Clipboard's View Outputs: the settings a video or picture WanGP wrote
     * carries - its model, its prompt, every setting, and for a video the
     * source pictures it embeds - put on the page by WanGP's own loader, the
     * way its Load Settings box does. ``handoffId`` names a reference handoff
     * the server wrote for that output; no path ever reaches this page.
     *
     * WanGP's own box saves the form first, so the settings on its screen are
     * kept for the model they belong to, and so does this: one bounded save,
     * the same one a send makes, and then the load whatever it answered - a
     * page whose save could not be confirmed still gets what was asked for.
     * Resolves - never rejects - with `{ok, loaded, model_type, switched,
     * message}` (`switched` when WanGP is changing model to show them), or a
     * failure's `{ok: false, code, message}`. A bridge that did not offer
     * `settings_load` (older than 1.17.0) is never asked:
     * BRIDGE_COMPONENT_INCOMPATIBLE, whose sentence says to reinstall it.
     * Switching Forge to this tab is the caller's, through switchToWanGP().
     */
    async function loadSettings(handoffId) {
        const reference = String(handoffId || "");
        if (!HEX32.test(reference)) { return failure(REQUEST_INVALID, "not a handoff id"); }
        if (!ensure() || !S.ready || !S.bridgeSession) {
            rearm();
            return failure(IFRAME_NOT_READY, "no bridge session in this page");
        }
        if (!S.settingsLoad) {
            return failure(BRIDGE_COMPONENT_INCOMPATIBLE, "this bridge does not load settings (older than 1.17.0)");
        }
        try {
            await flushForm({ reason: "before loading settings", timeoutMs: SEND_POLL_BUDGET_MS, callTimeoutMs: SEND_SAVE_BUDGET_MS });
        } catch (e) { /* the load goes ahead; a page that could not save still gets what was asked for */ }
        const answer = await ask(SETTINGS_REQUEST, { handoff_id: reference }, SETTINGS_TIMEOUT_MS, SETTINGS_RESULT);
        if (answer && answer.ok) {
            say("settings: " + (answer.loaded ? "loaded for " + (answer.model_type || "the page's model")
                + (answer.switched ? " (WanGP is switching to it)" : "") : "nothing WanGP could load in that file"));
        }
        return answer;
    }

    /**
     * A file's prompt and LoRAs alone put on WanGP's page (bridge 1.18.0), for
     * View Outputs' Send prompt & LoRAs: "just the prompt and the LoRa sent to
     * wan2gp ... It should just override it." The prompt and the LoRAs (with
     * their multipliers) replace the page's; the model, every other setting
     * and every picture stay as the page shows them. ``handoffId`` is the
     * same reference handoff Send to WanGP uses, and the page's form is saved
     * first for the same reason: the bridge writes over what WanGP recorded,
     * which must be what is on screen.
     *
     * Resolves - never rejects - with `{ok, loaded, model_type, only, loras,
     * missing_loras, message}`, `missing_loras` counting the LoRAs this
     * model's LoRA folder does not have, or a failure's `{ok: false, code,
     * message}`. A bridge that did not offer `prompt_loras` (older than
     * 1.18.0) is never asked - it reads the handoff id alone and would load
     * everything: BRIDGE_COMPONENT_INCOMPATIBLE, whose sentence says to
     * reinstall it.
     */
    async function loadPromptAndLoras(handoffId) {
        const reference = String(handoffId || "");
        if (!HEX32.test(reference)) { return failure(REQUEST_INVALID, "not a handoff id"); }
        if (!ensure() || !S.ready || !S.bridgeSession) {
            rearm();
            return failure(IFRAME_NOT_READY, "no bridge session in this page");
        }
        if (!S.promptLoras) {
            return failure(BRIDGE_COMPONENT_INCOMPATIBLE, "this bridge does not load a prompt and LoRAs alone (older than 1.18.0)");
        }
        try {
            await flushForm({ reason: "before loading a prompt and LoRAs", timeoutMs: SEND_POLL_BUDGET_MS, callTimeoutMs: SEND_SAVE_BUDGET_MS });
        } catch (e) { /* the load goes ahead, over what WanGP last recorded */ }
        const answer = await ask(SETTINGS_REQUEST, { handoff_id: reference, only: SETTINGS_ONLY_PROMPT_LORAS },
                                 SETTINGS_TIMEOUT_MS, SETTINGS_RESULT);
        if (answer && answer.ok) {
            say("settings: " + (answer.loaded
                ? "a prompt and " + answer.loras + " LoRA(s) put on " + (answer.model_type || "the page's model")
                  + (answer.missing_loras ? ", " + answer.missing_loras + " not in its LoRA folder" : "")
                : "no prompt or LoRAs WanGP could load in that file"));
        }
        return answer;
    }

    /** One bounded admission check for a request this page asked for. */
    function confirmQueue(requestId) {
        if (!HEX32.test(String(requestId || ""))) { return Promise.resolve(failure(REQUEST_INVALID, "not a request id")); }
        if (!ensure() || !S.ready || !S.bridgeSession) { return Promise.resolve(failure(IFRAME_NOT_READY, "no bridge session in this page")); }
        return ask(QUEUE_CONFIRM, { request_id: String(requestId), bridge_session: S.bridgeSession }, QUEUE_CONFIRM_TIMEOUT_MS, QUEUE_STATUS);
    }

    function pause(ms) {
        return new Promise(function (resolve) { setTimeout(resolve, ms); });
    }

    /**
     * The whole of one queue request: ask, then confirm on the bounded
     * schedule of section 12.3, and stop at the first terminal answer.
     * Resolves ``queued`` only on a positive observation; ``refused`` only on
     * the bridge's own refusal or WanGP's correlated one; and ``unconfirmed``
     * when the schedule ends with neither - never a guess either way.
     */
    async function queueAndConfirm(request, options) {
        const asked = await queue(request);
        if (asked && asked.ok && options && typeof options.onAdmitted === "function") {
            // The overlay is on the form from this moment; a caller that keeps
            // a record of its own (the outbox) wants to know before the wait.
            try { await options.onAdmitted(asked); } catch (e) { /* the caller's record, not this call */ }
        }
        const base = {
            request_id: asked.request_id || "",
            applied: asked.applied || normaliseQueueSummary({}).applied,
            inherited: asked.inherited || [],
            ignored: asked.ignored || [],
            model: asked.model || S.model || { type: "", label: "", family: "" },
            tasks_added: 0,
            route: asked.route || "",
            start: asked.start || "",
            generation_running: typeof asked.generation_running === "boolean" ? asked.generation_running : null,
            queue_depth: null
        };
        if (!asked.ok) {
            // The ask did not come back ok, and the two reasons it might not
            // are not interchangeable. The bridge declining is a fact about
            // the request and reports as a refusal; this page giving up while
            // the ask was in flight is a fact about this page, and the request
            // may already be queued inside WanGP. Reporting the second as the
            // first is how a job that was running came back as a failure with
            // a retry button under it. The confirmation loop below already
            // reaches "unconfirmed" correctly; this is the one window it never
            // covered, because it is the window before it starts.
            if (asked.unconfirmed) {
                return Object.assign(base, { ok: false, status: "unconfirmed", code: ADMISSION_UNCONFIRMED,
                                             message: sentence(ADMISSION_UNCONFIRMED), detail: asked.detail || "" });
            }
            return Object.assign(base, { ok: false, status: "refused", code: asked.code || QUEUE_REQUEST_REFUSED,
                                         message: sentence(asked.code || QUEUE_REQUEST_REFUSED), detail: asked.detail || "" });
        }
        let last = null;
        for (const delay of QUEUE_CONFIRM_DELAYS_MS) {
            if (delay) { await pause(delay); }
            const status = await confirmQueue(asked.request_id);
            last = status;
            if (!status.ok) {
                // The confirmation itself was refused or timed out. A refusal
                // naming the request (no record, wrong session) will not
                // change on the next try; a timeout may.
                if (status.code === REQUEST_INVALID || status.code === BRIDGE_SESSION_MISMATCH || status.code === WANGP_RESTARTED) { break; }
                continue;
            }
            if (status.status === "queued" || status.status === "started") {
                return Object.assign(base, { ok: true, status: status.status, tasks_added: status.tasks_added || 1, code: "", message: "", detail: "",
                                             queue_depth: status.queue_depth, route: status.route || base.route });
            }
            if (status.status === "refused") {
                const why = status.code || WANGP_VALIDATION_REFUSED;
                return Object.assign(base, { ok: false, status: "refused", code: why, message: sentence(why), detail: status.detail || "" });
            }
            if (status.status === "expired") { break; }
        }
        say("queue " + String(asked.request_id).slice(0, 8) + ": admission unconfirmed after " + QUEUE_CONFIRM_DELAYS_MS.length + " confirmation(s)"
            + (last && last.code ? " (" + last.code + ")" : ""));
        return Object.assign(base, { ok: false, status: "unconfirmed", code: ADMISSION_UNCONFIRMED, message: sentence(ADMISSION_UNCONFIRMED),
                                     detail: (last && last.detail) || "" });
    }

    /**
     * What the live page can take right now, as the public API describes it:
     * one bounded receiver query, turned into per-input support flags.
     * Advisory - a queue request is judged again, live, when it runs.
     */
    function capabilities() {
        return receivers().then(function (answer) {
            if (!answer || !answer.ok) {
                const why = (answer && answer.code) || IFRAME_NOT_READY;
                return { ok: false, code: why, message: sentence(why) };
            }
            const byId = {};
            for (const receiver of answer.receivers || []) { byId[receiver.id] = receiver; }
            const supported = function (id) { return !!(byId[id] && byId[id].enabled); };
            return {
                ok: true,
                api_version: 1,
                ready: true,
                queue: !!S.queue,
                start: !!S.start,
                track: !!S.track,
                generation_running: S.generationRunning,
                model: S.model ? Object.assign({}, S.model) : { type: "", label: "", family: "", architecture: "" },
                inputs: {
                    start: { supported: supported("start_frame") },
                    end: { supported: supported("end_frame") },
                    references: { supported: supported("reference"), max_count: byId.reference ? byId.reference.max_count : null }
                }
            };
        });
    }

    /* ------------------------------------------------------------------ */
    /* Recovery: an iframe that went away without the tab meaning it to       */
    /* ------------------------------------------------------------------ */

    /**
     * The failure this whole section exists for is narrow and it is not the
     * one it looks like.
     *
     * #wangp_iframe_root is still there, #wangp_iframe is not, and the server
     * is meanwhile carrying on perfectly well - admitting the job, composing
     * it, submitting it, generating. So an absent iframe is not evidence that
     * WanGP died; it is evidence that the browser lost its control surface,
     * and the two call for opposite responses. The iframe is server-rendered
     * into a gr.HTML the tab owns, and the observer below only ever handled
     * its ARRIVAL, so once it was gone nothing in this file would ever ask
     * for another one and the absence lasted for the life of the page. That
     * is what makes a user restart a browser over a working generation.
     *
     * What is added is the smallest thing that repairs it: notice the
     * absence, ask the tab whether it still wants a frame, give an ordinary
     * Gradio re-render a moment to land on its own, and otherwise press the
     * tab's own hidden Refresh - the one wired to show(), which repaints from
     * what is true now and starts nothing. Then attach and shake hands the
     * way this file already does.
     *
     * What is deliberately NOT added: no iframe built in JavaScript, no
     * process restart, no page reload, no polling, no storage, no second
     * bridge protocol, and no retry of a generation whose answer was lost.
     */

    //: One short re-check before anything is pressed, to let an ordinary
    //: Gradio DOM replacement finish. Not polling - it runs once per cycle
    //: and only while something is already wrong.
    const ABSENCE_GRACE_MS = 100;
    //: How long a replacement iframe has to appear after the press, in
    //: ON-SCREEN milliseconds. It rides the same visibility-aware deadline
    //: every bridge request uses, so a page in somebody's pocket is not
    //: reported as a failed repair.
    const REPAINT_ARRIVAL_MS = 12000;
    //: The whole of the handshake's own bounded schedule, plus a moment. Not
    //: a second handshake timer and never expected to fire: it is the backstop
    //: for the one case that schedule cannot settle by itself - a replacement
    //: frame that goes away again mid-offer, which stops the offers and would
    //: otherwise leave a cycle holding the single-flight flag for good.
    const HANDSHAKE_BUDGET_MS = HELLO_DELAYS.reduce(function (total, wait) { return total + wait; }, 0) + 2000;

    //: How one repair cycle ended.
    const REPAIR_READY = "ready";               //: the bridge answered; silent
    const REPAIR_NOT_WANTED = "not-wanted";     //: the tab does not want a frame; silent
    const REPAIR_UNPROVEN = "unproven";         //: state unreadable, nothing pressed
    const REPAIR_FAILED = "failed";             //: pressed, and it did not become usable
    const REPAIR_NO_SURFACE = "no-surface";     //: the whole tab subtree is gone
    const REPAIR_ABANDONED = "abandoned";       //: the frame went again; the next cycle judges

    /** The raw view word the tab wrote, for a log line only. "" when there is
     * nothing readable to quote. */
    function wanGpViewName() {
        const raw = box(STATE_ELEM_ID);
        if (!raw || !raw.value) { return ""; }
        try {
            const state = JSON.parse(raw.value);
            return state && typeof state.view === "string" ? text(state.view, 40) : "";
        } catch (e) { return ""; }
    }

    /** Press a hidden Gradio button by its id. Gradio wraps a Button in a
     * div, so the element the id names is usually not the clickable one -
     * which is the part of this that is easy to get wrong. */
    function pressHidden(elementId) {
        const scope = app();
        const element = scope.getElementById ? scope.getElementById(elementId)
            : (scope.querySelector ? scope.querySelector("#" + elementId) : null);
        if (!element) { return false; }
        const button = element.tagName === "BUTTON" ? element
            : (element.querySelector ? element.querySelector("button") : null);
        if (!button || typeof button.click !== "function") { return false; }
        button.click();
        return true;
    }

    /** The one notice this file ever renders, if it is on the page. */
    function noticeElement() {
        const scope = app();
        const direct = scope.getElementById ? scope.getElementById(RECOVERY_NOTICE_ID) : null;
        if (direct) { return direct; }
        return scope.querySelector ? scope.querySelector("#" + RECOVERY_NOTICE_ID) : null;
    }

    /**
     * Say, once, that the controls could not be brought back.
     *
     * Written by the browser rather than painted by the tab, and that is not
     * a preference: the tab's own error surface is only reachable through a
     * Gradio event, and both paths that end here exist precisely because that
     * channel either did not produce a usable result or could not safely be
     * asked. A notice that needs the machinery it is reporting on is a notice
     * that never appears.
     *
     * It goes inside #wangp_iframe_root, as a sibling of the gr.HTML the tab
     * owns - a repaint replaces that child and leaves this alone, which is
     * exactly why clearing it has to be explicit. Returns false when there is
     * no container to render into, and the caller must then NOT record that a
     * warning was shown: a silent no-op that counted as one would suppress
     * the next real warning.
     */
    function showRecoveryWarning() {
        const root = rootElement();
        if (!root || typeof root.appendChild !== "function") { return false; }
        if (S.recovery.warningShown && noticeElement()) { return true; }
        let notice = noticeElement();
        if (!notice) {
            try {
                notice = document.createElement("div");
            } catch (e) {
                return false;
            }
            notice.id = RECOVERY_NOTICE_ID;
            notice.className = RECOVERY_NOTICE_CLASS;
            try { notice.setAttribute("role", "status"); } catch (e) { /* presentation only */ }
            try { root.appendChild(notice); } catch (e) { return false; }
        }
        // textContent, and a constant: nothing a server said, nothing a
        // message payload carried, nothing from an error detail.
        notice.textContent = RECOVERY_NOTICE_TEXT;
        S.recovery.warningShown = true;
        say("recovery: warning shown");
        return true;
    }

    /**
     * Take it away again, explicitly.
     *
     * A Gradio repaint updates the gr.HTML inside the container; it does not
     * rewrite the container. So a notice appended beside that HTML survives
     * the very repaint that fixed the problem, and without this the user
     * would read "could not be reconnected automatically" next to a working
     * iframe. Correctness must not depend on somebody else's side effect.
     */
    function clearRecoveryWarning() {
        const notice = noticeElement();
        if (notice && notice.parentNode && typeof notice.parentNode.removeChild === "function") {
            try { notice.parentNode.removeChild(notice); } catch (e) { /* already gone */ }
        }
        if (notice || S.recovery.warningShown) { say("recovery: warning cleared"); }
        S.recovery.warningShown = false;
    }

    /**
     * Retire the browser's half of a frame that no longer exists.
     *
     * Browser-local, and that is the whole of it. A detached promise and a
     * running server job are separate facts: nothing here cancels an outbox
     * job, stops a generation, unloads a model or restarts a process, because
     * the job was accepted by the server over a loopback control surface with
     * no browser anywhere in the path and it is still going.
     *
     * S.watcher is deliberately untouched - the root observer outlives any one
     * frame, and it is the thing that will notice the replacement.
     */
    function detachFrame(reason) {
        say("recovery: retiring the browser's side of the old iframe (" + text(reason, 120) + ")");
        stopHandshake();
        S.helloStep = 0;
        if (P.observer) {
            // An IntersectionObserver on a removed element never fires again,
            // so this changes no behaviour - it just leaves no observer bound
            // to a node nobody can reach.
            try { P.observer.disconnect(); } catch (e) { /* nothing to undo */ }
            P.observer = null;
            P.onScreen = null;
        }
        // Section 14: a queue admission or an image send that was in flight is
        // retired UNCONFIRMED, never as a refusal. This is the new and more
        // frequent caller that made that distinction urgent.
        abandon(BRIDGE_SESSION_MISMATCH, true);
        S.frame = null;
        S.ready = false;
        S.ping = false;
        S.formWatch = false;
        P.current = false;
        heartbeatPause();
        if (H.stuck) { hideStuckBar("the WanGP view was taken away"); }
        S.bridgeSession = "";
        S.bridgeVersion = "";
        S.layoutStudio = false;
        S.studioChat = false;
        S.studioVideo = false;
        S.layoutRequest = "";
        S.layoutShown = null;
        S.layoutMissing = "";
        announceStudio();
        S.receivers = [];
        S.revision = "";
        S.query = null;
        S.queue = false;
        S.start = false;
        S.track = false;
        S.generationRunning = null;
        // A cycle past its grace is waiting on this frame - for it to arrive,
        // or for its bridge to speak. Losing the frame is the end of both, so
        // the cycle ends here rather than holding the single-flight flag until
        // its backstop expires. It ends without a verdict: every caller of this
        // follows with either a fresh repair or a clear, and warning on a frame
        // that is about to be repaired again would put a notice on screen for
        // the length of one grace.
        if (S.recovery.active && !S.recovery.graceTimer) {
            say("recovery: the iframe went away again before the bridge answered");
            finishIframeRepair(REPAIR_ABANDONED, "");
        }
        return true;
    }

    /**
     * Section 22. An observer bound to a node that was REPLACED rather than
     * emptied never fires again and never says so, which would silently cost
     * this file every one of the detections above. Three references to
     * S.watcher existed and none of them ever disconnected it, so this is a
     * pre-existing gap that the rest of this section now depends on.
     *
     * The fix is to notice and bind again, re-running the bounded lookup
     * ladder that bound it the first time. Not a document-wide observer.
     */
    function rebindRoot(reason) {
        if (!S.watcherRoot || S.watcherRoot.isConnected) { return false; }
        say("recovery: the WanGP root was replaced; rebinding the observer (" + text(reason, 80) + ")");
        if (S.watcher) {
            try { S.watcher.disconnect(); } catch (e) { /* the node is gone anyway */ }
        }
        S.watcher = null;
        S.watcherRoot = null;
        watchRoot(0);
        return true;
    }

    /** The cycle is over, whatever it ended as. One place, so the grace and
     * the deadline are always cancelled and the single-flight flag is always
     * released. */
    function finishIframeRepair(outcome, detail) {
        if (S.recovery.graceTimer) { clearTimeout(S.recovery.graceTimer); S.recovery.graceTimer = 0; }
        if (S.recovery.deadline) { S.recovery.deadline.cancel(); S.recovery.deadline = null; }
        const took = S.recovery.startedAt ? Date.now() - S.recovery.startedAt : 0;
        const pressed = S.recovery.pressed;
        S.recovery.active = false;
        S.recovery.reason = "";
        S.recovery.pressed = false;
        S.recovery.startedAt = 0;
        if (outcome === REPAIR_READY) {
            say("recovery: bridge ready after repaint in " + took + " ms");
            clearRecoveryWarning();
            return;
        }
        if (outcome === REPAIR_NOT_WANTED) {
            // The repaint LANDED and the answer is a legitimate server view.
            // The tab has already painted the card that explains it, and a
            // recovery warning on top of that card would contradict it.
            say(pressed
                ? "recovery: repaint answered view=" + (detail || "(unreadable)") + "; WanGP is not serving, no warning"
                : "recovery: iframe absent but current WanGP view does not expect one; no action");
            clearRecoveryWarning();
            return;
        }
        if (outcome === REPAIR_NO_SURFACE || outcome === REPAIR_ABANDONED) {
            // Neither of these is a verdict. NO_SURFACE is section 22 - there
            // is no container to render a notice into and the observer is what
            // needs attention. ABANDONED is a frame that went away again while
            // the cycle was waiting on it, and the absence it left behind is
            // about to be classified from the top. Both leave warningShown
            // exactly where they found it, so a later real failure can still
            // say something.
            return;
        }
        showRecoveryWarning();
    }

    /**
     * Press the tab's own Refresh, and only when pressing it is provably the
     * right thing to do.
     *
     * The three checks below are one synchronous block with nothing between
     * them, and the reason is specific: a repaint is a WanGP iframe RELOAD.
     * The tab's hidden Refresh stamps every iframe it paints with a fresh
     * paint token, so the string Gradio is handed is never the one it holds
     * and the element is always re-created - which is what makes this repair
     * work at all (Gradio's frontend applies an identical string as no change
     * and would leave a missing iframe missing), and it is also what makes a
     * press at the wrong moment destructive. A mutation burst can put the
     * frame back in the gap between deciding and pressing, and pressing after
     * that reloads the WanGP page out from under somebody who is using it.
     */
    function requestIframeRepaint(reason) {
        // ---------------- one synchronous block, section 10.1 --------------
        const view = readWanGpView();
        const frame = frameElement();
        const pressed = !frame && view === WAN_VIEW_IFRAME && pressHidden(REFRESH_ELEM_ID);
        // ------------------------- end of the block ------------------------
        if (pressed) {
            S.recovery.pressed = true;
            say("recovery: requesting existing WanGP repaint (reason=" + text(reason, 120) + ")");
            say("recovery: repaint requested");
            return true;
        }
        if (frame) {
            say("recovery: skipped the press; the iframe came back first");
            attachAndSettle();
            return false;
        }
        if (view === WAN_VIEW_NON_IFRAME) {
            finishIframeRepair(REPAIR_NOT_WANTED, wanGpViewName());
            return false;
        }
        if (view === WAN_VIEW_UNKNOWN) {
            if (!rootElement()) {
                say("recovery: state unknown and the root is gone; rebinding the observer");
                finishIframeRepair(REPAIR_NO_SURFACE, "");
                rebindRoot("the state and the root are both missing");
                return false;
            }
            // Not a repaint failure: a safety stop. The extension will not
            // reload a WanGP page that may be perfectly healthy on the
            // strength of a state it could not read.
            say("recovery: state unknown after grace; refresh not pressed");
            finishIframeRepair(REPAIR_UNPROVEN, "");
            return false;
        }
        // The view says iframe, the frame is absent, and the control that
        // would repaint it is not in the page either. Pressing nothing is not
        // a repair, and there is nothing smaller left to try.
        say("recovery: the tab's Refresh control is not in the page; no press");
        finishIframeRepair(rootElement() ? REPAIR_FAILED : REPAIR_NO_SURFACE, "");
        return false;
    }

    /**
     * Bind to a frame the cycle was waiting for, and make sure the cycle ends
     * whatever attach() made of it.
     *
     * A new binding hands the cycle on to the handshake, which settles it. Any
     * other answer - already bound, or a frame that stopped being findable in
     * between - leaves nothing that would ever settle it, and a cycle holding
     * the single-flight flag with nothing left to end it blocks every repair
     * this page would otherwise have made for the rest of its life.
     */
    function attachAndSettle(options) {
        attach(options || null);
        if (S.recovery.active && !S.recovery.graceTimer && !S.recovery.deadline) {
            finishIframeRepair(S.ready ? REPAIR_READY : REPAIR_ABANDONED, "");
        }
    }

    /** The replacement never came. Section 10.2's three outcomes, decided on
     * what the tab says NOW rather than on what it said before the press. */
    function repaintDeadlineExpired() {
        S.recovery.deadline = null;
        if (!S.recovery.active) { return; }
        if (frameElement()) {
            // It landed in the same instant the budget ran out. Take it.
            attachAndSettle();
            return;
        }
        const view = readWanGpView();
        if (view === WAN_VIEW_NON_IFRAME) {
            finishIframeRepair(REPAIR_NOT_WANTED, wanGpViewName());
            return;
        }
        say("recovery: repair failed; iframe did not return within " + REPAINT_ARRIVAL_MS + " ms on screen");
        if (view === WAN_VIEW_UNKNOWN) {
            // Grouped with failure on purpose. An unreadable state AFTER a
            // press is not evidence that the server chose a non-iframe view;
            // it is evidence that the outcome cannot be proved.
            say("recovery: repaint outcome unknown; no further automatic action");
        }
        finishIframeRepair(rootElement() ? REPAIR_FAILED : REPAIR_NO_SURFACE, "");
    }

    /** What happens once the grace has run and the frame is still missing. */
    function afterAbsenceGrace() {
        S.recovery.graceTimer = 0;
        if (!S.recovery.active) { return; }
        if (frameElement()) {
            // An ordinary Gradio replacement, arriving exactly as it should.
            // This is what the grace is for, and no press is issued.
            say("recovery: replacement appeared during grace; attaching");
            attachAndSettle();
            return;
        }
        if (requestIframeRepaint(S.recovery.reason)) {
            S.recovery.deadline = deadline(REPAINT_ARRIVAL_MS, repaintDeadlineExpired);
        }
    }

    /**
     * One repair cycle, start to finish, and never two at once.
     *
     * Single-flight matters more than it sounds: DOM mutation bursts are
     * ordinary, and a cycle per mutation would be a Refresh press per
     * mutation - each one a WanGP reload.
     */
    function requestIframeRepair(reason) {
        if (S.recovery.active) { return false; }
        S.recovery.active = true;
        S.recovery.reason = text(reason, 120);
        S.recovery.startedAt = Date.now();
        S.recovery.pressed = false;
        say("recovery: unexpected iframe disappearance; waiting for replacement grace (reason="
            + S.recovery.reason + ")");
        S.recovery.graceTimer = setTimeout(afterAbsenceGrace, ABSENCE_GRACE_MS);
        return true;
    }

    /** A replacement bound while a cycle was running. The arrival budget is
     * over; the cycle is not, because the handshake decides it. */
    function noteReplacementArrived() {
        if (!S.recovery.active) { return; }
        if (S.recovery.graceTimer) { clearTimeout(S.recovery.graceTimer); S.recovery.graceTimer = 0; }
        if (S.recovery.deadline) { S.recovery.deadline.cancel(); S.recovery.deadline = null; }
        const took = S.recovery.startedAt ? Date.now() - S.recovery.startedAt : 0;
        say("recovery: replacement iframe found after " + took + " ms");
        say("recovery: attached to replacement iframe");
        S.recovery.deadline = deadline(HANDSHAKE_BUDGET_MS, handshakeBackstop);
    }

    /** Nothing settled the handshake. In practice step() always does, and this
     * exists so that "in practice" is not what the single-flight flag rests on. */
    function handshakeBackstop() {
        S.recovery.deadline = null;
        if (!S.recovery.active) { return; }
        if (S.ready) { finishIframeRepair(REPAIR_READY, ""); return; }
        handshakeSettledUnusable("the handshake never settled");
    }

    /** The handshake settled without a usable bridge. The cycle ends here,
     * not at the arrival deadline: a frame that arrived and then would not
     * speak is exactly as unusable as one that never arrived. */
    function handshakeSettledUnusable(why) {
        if (!S.recovery.active) { return; }
        say("recovery: repair failed; bridge did not answer handshake (" + text(why, 80) + ")");
        finishIframeRepair(rootElement() ? REPAIR_FAILED : REPAIR_NO_SURFACE, "");
    }

    /**
     * Section 13. The page came back from hidden or frozen: check that what
     * this side believes is still true, and do nothing whatsoever if it is.
     *
     * Order matters. The observer rebind comes first because a root that was
     * replaced while the page was away makes every question below it
     * meaningless - readWanGpView() would answer UNKNOWN for a reason that
     * has nothing to do with the server.
     *
     * A healthy resume costs one state read and two DOM lookups. No request,
     * no press, no health endpoint, no poll, and no line in the journal
     * beyond the one lifecycle already writes.
     */
    function verifyOnResume(reason) {
        rebindRoot(reason);
        const view = readWanGpView();
        if (view === WAN_VIEW_NON_IFRAME) {
            if (S.frame || S.ready || S.bridgeSession) {
                detachFrame("the WanGP view changed while the page was away");
            }
            clearRecoveryWarning();
            return;
        }
        if (S.frame && !S.frame.isConnected) {
            detachFrame("frame detached while away");
            // Said only when a cycle actually starts. A resume that lands on
            // top of a repair already in flight is not news.
            if (requestIframeRepair(reason)) { say("recovery: page resumed; iframe missing, repairing"); }
            return;
        }
        const frame = frameElement();
        if (!frame) {
            if (S.frame || S.ready || S.bridgeSession) { detachFrame(reason); }
            if (requestIframeRepair(reason)) { say("recovery: page resumed; iframe missing, repairing"); }
            return;
        }
        if (frame !== S.frame) {
            attachAndSettle();
            return;
        }
        // The frame is the one we know and it is still in the page. If the
        // bridge never finished introducing itself, offer once more - the
        // existing bounded schedule, not a new one.
        if (!S.ready) { rearm(); }
    }

    /* ------------------------------------------------------------------ */
    /* What the server says WanGP is doing, from a snapshot                  */
    /* ------------------------------------------------------------------ */

    //: A runtime frame or snapshot that disagrees with the tab presses the
    //: tab's Refresh, at most this often. STARTING and READY arrive seconds
    //: apart, and each would otherwise be a press.
    const RUNTIME_PRESS_GAP_MS = 3000;
    //: And never in the same instant as the frame: the burst is judged once,
    //: at its end, against the last thing the server said.
    const RUNTIME_PRESS_DEBOUNCE_MS = 300;
    //: The one event the interop layer dispatches, whatever it is about.
    const OUTBOX_EVENT = "minipaint:outbox";

    /**
     * The runtime summary of a snapshot:
     * the server saying whether WanGP is serving. The tab was painted from
     * that same fact when Forge built it and never since, so this is where a
     * page finds out the fact changed without it - WanGP started for a job
     * another page queued, or went down under an iframe that still shows it.
     * The tab's own Refresh paints what is true; nothing here decides what
     * that is.
     */
    function onRuntimeFrame(summary) {
        if (!summary || typeof summary !== "object" || typeof summary.running !== "boolean") { return; }
        S.runtimePress.running = summary.running;
        if (S.recovery.active) { return; }
        if (summary.running === !!frameElement()) { return; }
        scheduleRuntimePress(summary.running
            ? "WanGP is serving and the tab shows no iframe"
            : "WanGP is not serving (" + (text(summary.state, 40) || "state unknown") + ") and the tab still shows an iframe");
    }

    /** One press for a burst of frames, and never sooner than the gap after
     * the last. Judged again at the moment of pressing, against the latest
     * frame: a tab that has caught up in the meantime is left alone. */
    function scheduleRuntimePress(why) {
        if (S.runtimePress.timer) { return; }
        const wait = Math.max(RUNTIME_PRESS_DEBOUNCE_MS, RUNTIME_PRESS_GAP_MS - (Date.now() - S.runtimePress.at));
        S.runtimePress.timer = setTimeout(function () {
            S.runtimePress.timer = 0;
            if (S.recovery.active) { return; }
            if (S.runtimePress.running === null || S.runtimePress.running === !!frameElement()) { return; }
            S.runtimePress.at = Date.now();
            if (pressHidden(REFRESH_ELEM_ID)) { say("runtime: " + why + "; asking the tab to paint what is true now"); }
        }, wait);
    }

    function onOutboxEvent(event) {
        const detail = event && event.detail;
        if (!detail || typeof detail !== "object") { return; }
        try {
            if (detail.kind === "synced") { onRuntimeFrame(detail.runtime); }
        } catch (e) { /* never worth breaking the listener chain over */ }
    }

    /** Listen to the interop layer. It dispatches on the document, so this
     * costs nothing when that layer is not loaded and needs no handle on it
     * when it is. */
    function watchTransport() {
        try { document.addEventListener(OUTBOX_EVENT, onOutboxEvent); } catch (e) { /* no document, no transport to watch */ }
    }

    /* ------------------------------------------------------------------ */
    /* The public side                                                       */
    /* ------------------------------------------------------------------ */

    /**
     * Bind to the tab's iframe and start the handshake. Called by the WanGP
     * tab when it shows the iframe, and again by this file itself the first
     * time the Send menu asks anything, so a page whose tab forgot to call it
     * still ends up with a session rather than a permanent "not ready".
     */
    function attach(options) {
        const frame = frameElement();
        if (!frame) {
            say("attach: no iframe found under #" + IFRAME_ROOT_ID + " yet");
            return false;
        }
        say("attach: bound to the iframe, src=" + (frame.getAttribute("src") || "(none)"));
        if (!S.listening) {
            window.addEventListener("message", onMessage);
            S.listening = true;
        }
        if (S.frame === frame) {
            if (options && options.reload) { beginHandshake(true); }
            return true;
        }
        S.frame = frame;
        // If a repair cycle is running, this is the replacement it was waiting
        // for: the arrival budget is over, the cycle is not - the handshake
        // below decides how it ends.
        noteReplacementArrived();
        watchOnScreen(frame);
        if (!frame.dataset.minipaintWangp) {
            frame.dataset.minipaintWangp = "1";
            // The element's own load event, not the document's: a reload of
            // this iframe is exactly the moment the old channel dies.
            frame.addEventListener("load", function () {
                if (frame === S.frame) { frameLoaded(frame); }
                beginHandshake(true);
            });
        }
        // Bound mid-load or after it, nobody knows which: a READY or the
        // load event settles it. See LOAD_STUCK_AFTER_MS.
        H.loading = true;
        watchFrameLeaving(frame);
        if (options && typeof options.channelId === "string" && HEX32.test(options.channelId)) {
            frame.setAttribute(CHANNEL_ATTRIBUTE, options.channelId);
        }
        if (options && typeof options.instanceId === "string") {
            frame.setAttribute(INSTANCE_ATTRIBUTE, text(options.instanceId, 128));
        }
        beginHandshake(true);
        return true;
    }

    function ensure() {
        if (S.frame && S.frame.isConnected) { return true; }
        // Only reached when there is no live frame, so this costs a healthy
        // page nothing: it is the cheapest existing moment to notice that the
        // root was replaced and the observer is watching a node nobody can
        // reach any more.
        rebindRoot("a caller found no live frame");
        return attach(null);
    }

    /**
     * One bounded question: what can the live WanGP page take right now.
     * Resolves either with the normalised list and the state revision it
     * belongs to, or with a failure code the menu can turn into a line. It
     * does not poll, it does not retry, and two overlapping calls share the
     * one question rather than asking twice.
     */
    function receivers(options) {
        if (!ensure()) { return Promise.resolve(failure(IFRAME_NOT_READY, "no WanGP iframe in this page")); }
        if (!S.ready || !S.bridgeSession) {
            rearm();
            return Promise.resolve(failure(IFRAME_NOT_READY, "no bridge session in this page"));
        }
        if (S.query) { return S.query; }
        const late = options && typeof options.late === "function" ? options.late : null;
        const query = ask(GET_RECEIVERS, { bridge_session: S.bridgeSession }, RECEIVER_QUERY_TIMEOUT_MS, RECEIVERS, late)
            .then(function (answer) {
                if (S.query === query) { S.query = null; }
                return answer;
            });
        S.query = query;
        return query;
    }

    /** What this side knows, for the menu and for a bug report. A copy: the
     * caller must not be able to edit the session's own idea of itself. */
    function state() {
        return {
            present: !!(S.frame || frameElement()),
            attached: !!S.frame,
            ready: S.ready,
            bridge_session: S.bridgeSession,
            bridge_version: S.bridgeVersion,
            state_revision: S.revision,
            model: S.model ? Object.assign({}, S.model) : null,
            receivers: S.receivers.map(function (receiver) { return Object.assign({}, receiver); }),
            pending: S.pending.size,
            queue: S.queue,
            start: S.start,
            track: S.track,
            generation_running: S.generationRunning,
            code: S.lastCode,
            // What the repair cycle is doing, if anything. All four are at
            // rest on a healthy page; they are here because "the controls
            // came back on their own" and "nobody noticed they had gone" look
            // identical in a bug report without them.
            recovery: {
                active: S.recovery.active,
                reason: S.recovery.reason,
                pressed: S.recovery.pressed,
                warning_shown: S.recovery.warningShown
            },
            boot_repainted: S.bootRepainted,
            // Whether WanGP's record holds this page's settings, and why not.
            settings: {
                wanted: P.wanted,
                watched: S.formWatch,
                current: P.current,
                counted: P.counted,
                saving: P.running,
                changes: P.changes,
                saves: P.saves
            },
            // The heartbeat, at rest on a healthy page: armed, beating while
            // the tab is on screen, silent for 0 ms, nothing stuck.
            heartbeat: {
                armed: H.armed,
                beating: !!H.timer,
                loading: H.loading,
                silent_ms: H.silentMs,
                missed: H.missed,
                stuck: H.stuck,
                dismissed: H.dismissed,
                counting_down: !!H.countdown,
                automatic_reloads: H.reloads,
                reloads: H.reloadsTotal
            },
            // The page's Gradio session as the bridge last reported it.
            session: {
                guarded: S.session,
                closed: G.closed,
                reset: G.reset,
                lost: H.lost,
                checks: G.checks
            },
            // The tab's panel: parked - rendered, invisible - while another
            // tab is selected, never hidden. See watchTabPanel.
            // What the WanGP page was last told to wear. See theme().
            theme: {
                mode: S.theme || "", skin: S.skin || "",
                font: S.themeFont && S.themeFont.font ? firstFamily(S.themeFont.font) : "",
                faces: S.themeFont && S.themeFont.font_faces ? S.themeFont.font_faces.length : 0,
                sheets: S.themeFont && S.themeFont.sheets ? {
                    read: S.themeFont.sheets.read, pending: S.themeFont.sheets.pending,
                    unreadable: S.themeFont.sheets.unreadable.slice()
                } : null,
                refused: S.themeFont && S.themeFont.refused ? S.themeFont.refused : ""
            },
            // What the WanGP page was last told to show, and what it said it
            // shows. See layout().
            layout: {
                offered: S.layout,
                compact: S.layoutSent === null ? null : S.layoutSent !== "whole",
                studio: S.layoutStudio,
                asked: S.layoutSent,
                shown: S.layoutShown,
                missing: S.layoutMissing,
                // Bridge 1.20.0: the studio's room for the conversation.
                room: !!S.studioSlot
            },
            // Bridge 1.14.0: whether the page's prompt can be read and
            // written from here, and how many times the WanGP page said its
            // form was touched by hand. See prompt().
            prompt: { offered: S.promptEdit, touched: P.touched },
            tab: {
                found: !!T.panel,
                selected: T.selected,
                parked: parked(),
                parks: T.parks,
                parked_ms: T.parkedAt ? Date.now() - T.parkedAt : 0,
                on_screen: P.onScreen
            }
        };
    }

    function known(receiverId) {
        for (const receiver of S.receivers) {
            if (receiver.id === receiverId) { return receiver; }
        }
        return null;
    }

    /**
     * Hand one prepared image to one receiver. The image itself never travels:
     * what crosses is the opaque id of a PNG this extension wrote, and the
     * bridge reads that file itself. The revision is the one the menu was
     * built from, not the one this side happens to hold now - that is the
     * whole point of section 17: if the WanGP page moved since the user read
     * the menu, the bridge refuses rather than redirects.
     */
    /** A send that stops here, before anything is asked: said once, in the
     * journal, because a send that ends without a line anywhere is the one
     * kind of failure nobody can diagnose afterwards. */
    function refuse(failureCode, detail) {
        say("send: refused before asking - " + failureCode + (detail ? " (" + text(detail, 120) + ")" : ""));
        return Promise.resolve(failure(failureCode, detail));
    }

    function send(receiverId, revision, handoffId, expected) {
        if (!ensure() || !S.ready || !S.bridgeSession) {
            return refuse(IFRAME_NOT_READY, "no bridge session in this page");
        }
        if (RECEIVER_IDS.indexOf(receiverId) === -1) { return refuse(UNKNOWN_RECEIVER, receiverId); }
        if (!HEX32.test(String(handoffId || ""))) { return refuse(HANDOFF_INVALID_ID, "the prepared file's id is not one this extension mints"); }
        if (!REVISION_RE.test(String(revision || ""))) { return refuse(STALE_RECEIVER_STATE, "no revision was captured when the menu was built"); }
        const session = expected && expected.bridge_session ? String(expected.bridge_session) : S.bridgeSession;
        if (session !== S.bridgeSession) { return refuse(BRIDGE_SESSION_MISMATCH, "the menu was built for another bridge session"); }
        const receiver = known(receiverId);
        if (receiver && receiver.full) { return refuse(RECEIVER_LIMIT_REACHED, receiverId); }
        if (receiver && !receiver.enabled) { return refuse(RECEIVER_DISABLED, receiverId); }

        const requestId = hex32();
        const payload = {
            handoff_id: handoffId,
            receiver_id: receiverId,
            bridge_session: session,
            state_revision: revision
        };
        return new Promise(function (resolve) {
            const entry = {
                type: RECEIVE_RESULT,
                receiver: receiverId,
                channel: S.channelId,
                session: session,
                resolve: resolve,
                timer: setTimeout(function () {
                    S.pending.delete(requestId);
                    // Nothing came back, so nothing is proved: the send is a
                    // failure even though the image may in fact have landed.
                    say(RECEIVE_IMAGE + ": no acknowledgement within " + RECEIVE_TIMEOUT_MS + " ms on screen (" + requestId.slice(0, 8) + ")");
                    resolve(failure(RECEIVER_QUERY_TIMEOUT, "no acknowledgement"));
                }, RECEIVE_TIMEOUT_MS)
            };
            S.pending.set(requestId, entry);
            if (!post(RECEIVE_IMAGE, requestId, payload)) {
                clearTimeout(entry.timer);
                S.pending.delete(requestId);
                say(RECEIVE_IMAGE + ": the iframe would not take the message");
                resolve(failure(IFRAME_NOT_READY, "the iframe would not take the message"));
                return;
            }
            say(RECEIVE_IMAGE + ": asked (" + requestId.slice(0, 8) + ") for " + receiverId);
        });
    }

    /**
     * Ask the bridge to bring a receiver into view. Only for a receiver the
     * bridge itself offered a focus hint for - this side never reaches into
     * the iframe's document, and a hint it did not give is not one to act on.
     * Cosmetic: a send is complete whether or not this arrives.
     */
    function focus(receiverId) {
        if (!S.ready || !S.frame) { return false; }
        const receiver = known(receiverId);
        if (!receiver || !receiver.focus_hint) { return false; }
        return post(FOCUS_RECEIVER, hex32(), {
            receiver_id: receiver.id,
            focus_hint: receiver.focus_hint,
            bridge_session: S.bridgeSession
        });
    }

    /** What the parent page looks like, as the host says it. */
    function detectTheme() {
        try {
            const body = document.body;
            if (body && body.classList.contains("dark")) { return "dark"; }
            if (app().querySelector && app().querySelector(".dark")) { return "dark"; }
            if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) { return "light"; }
        } catch (e) { /* fall through */ }
        return "dark";
    }

    /** The WanGP look from Settings, as the tab's view JSON carries it: the
     * skin word, or the host skin when the tab has not said. */
    function look() {
        const raw = box(STATE_ELEM_ID);
        if (!raw || !raw.value) { return SKIN_HOST; }
        try {
            const state = JSON.parse(raw.value);
            const word = state && typeof state.look === "string" ? state.look : "";
            return THEME_SKINS.indexOf(word) !== -1 ? word : SKIN_HOST;
        } catch (e) { return SKIN_HOST; }
    }

    /**
     * This page's own colours, one solid colour per palette slot.
     *
     * Read by resolving, not by reading: a theme's variable may hold another
     * variable, a colour-mix, a gradient or nothing at all, and the one
     * thing all of those have in common is what a browser computes for a
     * background painted from it. So a probe element is painted from each
     * of a slot's variables in turn, and what the browser computed for the
     * first that paints - `rgb(...)` - is what is sent. A gradient and an
     * unset variable both compute to transparent, and a variable that holds
     * a gradient is not unset, so its fallback would never be reached: that
     * is why the variables are tried one at a time rather than as one chain
     * of fallbacks. A slot none of them paints is left out, and the bridge
     * keeps its own default for it. The probe sits inside Gradio's container
     * so it inherits whatever the theme declared there, and is taken away
     * again before this returns.
     */
    function samplePalette() {
        const out = {};
        let probe = null;
        try {
            const scope = app();
            const host = (scope.querySelector ? scope.querySelector(".gradio-container") : null) || document.body;
            if (!host || typeof host.appendChild !== "function" || typeof window.getComputedStyle !== "function") { return out; }
            probe = document.createElement("span");
            probe.setAttribute("aria-hidden", "true");
            probe.style.cssText = "position:absolute;width:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none;";
            host.appendChild(probe);
            for (const slot of PALETTE_SLOTS) {
                for (const source of PALETTE_SOURCES[slot] || []) {
                    probe.style.setProperty("background-color", "var(" + source + ", transparent)");
                    const seen = window.getComputedStyle(probe).backgroundColor;
                    if (typeof seen === "string" && COLOUR_RE.test(seen) && !TRANSPARENT_RE.test(seen)) {
                        out[slot] = seen;
                        break;
                    }
                }
            }
        } catch (e) { /* no palette, then: the bridge keeps its own */ }
        try { if (probe && probe.parentNode) { probe.parentNode.removeChild(probe); } } catch (e) { /* already gone */ }
        return settlePalette(out);
    }

    /** The three channels of a colour a browser computed - rgb() or rgba() -
     * or null for anything else. */
    function channels(colour) {
        const parts = typeof colour === "string" ? /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(colour) : null;
        return parts ? [Number(parts[1]), Number(parts[2]), Number(parts[3])] : null;
    }

    /** How light a colour is, 0 to 1: the weighted mean of its channels.
     * Not the photometric luminance; the same measure the steps are set in. */
    function luminance(rgb) {
        return (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
    }

    function rgbText(rgb) {
        return "rgb(" + rgb.map(function (v) { return Math.max(0, Math.min(255, Math.round(v))); }).join(", ") + ")";
    }

    /** The colour `delta` of luminance from `base` in the direction of `ink`:
     * the least mixture of the two that is that far from the base, or the
     * most that will be tried when the ink is too close to give it. */
    function stepFrom(base, ink, delta) {
        const from = luminance(base);
        let mixed = base;
        for (let t = 0.02; t <= 0.6; t += 0.02) {
            mixed = base.map(function (v, i) { return v + (ink[i] - v) * t; });
            if (Math.abs(luminance(mixed) - from) >= delta) { break; }
        }
        return mixed;
    }

    /** The surfaces a palette wears between its page and its ink, derived
     * as SURFACE_STEPS says. A palette with no page colour keeps whatever the
     * bridge's own defaults are for them; one with no ink is stepped towards
     * white on a dark page and towards black on a light one. */
    function settlePalette(palette) {
        const page = channels(palette.page);
        if (!page) { return palette; }
        const ink = channels(palette.ink) || (luminance(page) < 0.5 ? [255, 255, 255] : [0, 0, 0]);
        const bases = { page: page };
        SURFACE_STEPS.forEach(function (step) {
            const base = bases[step[1]];
            if (!base) { return; }
            const made = stepFrom(base, ink, step[2]);
            bases[step[0]] = made;
            palette[step[0]] = rgbText(made);
        });
        return palette;
    }

    /**
     * What the page's text is set in, for the WanGP page to be set in too.
     *
     * `--font` and `--font-mono` as the page's stylesheet states them (Lobe
     * writes its own stacks into both), and for every family they name, the
     * @font-face rules of this page's own stylesheets - a face the page
     * loaded is then loaded in the WanGP document as well, from the same
     * place, since its url() is made absolute against the sheet it came from.
     * A stylesheet from another origin cannot be read and is skipped; a
     * Google Fonts sheet is one of those, and its family then falls through
     * to the next in the list, which is what a page without it does too.
     * Nothing here fails a theme: no font is a WanGP in its own typeface.
     */
    function sampleFont() {
        const out = { font: "", font_mono: "", font_faces: [], sheets: { read: 0, pending: 0, unreadable: [] } };
        try {
            const scope = app();
            const host = (scope.querySelector ? scope.querySelector(".gradio-container") : null) || document.body;
            if (!host || typeof window.getComputedStyle !== "function") { return out; }
            const style = window.getComputedStyle(host);
            const font = text(style.getPropertyValue("--font"), 1000).trim() || text(style.fontFamily, 1000).trim();
            if (!FONT_LIST_RE.test(font)) {
                if (font) { out.refused = "a font list of " + font.length + " characters this bundle cannot carry"; }
                return out;
            }
            out.font = font;
            const mono = text(style.getPropertyValue("--font-mono"), 1000).trim();
            if (FONT_LIST_RE.test(mono)) { out.font_mono = mono; }
            out.font_faces = sampleFontFaces(families(font).concat(out.font_mono ? families(out.font_mono) : []), out.sheets);
        } catch (e) { /* the WanGP page keeps its own typeface */ }
        return out;
    }

    /** The family names a font-family list names, lower-cased, unquoted. */
    function families(list) {
        return String(list).split(",").map(familyName)
            .filter(function (one) { return one && one.indexOf("-") !== 0; });
    }

    function familyName(value) {
        return String(value || "").trim().replace(/^['"]|['"]$/g, "").toLowerCase();
    }

    /** The first family a list names, as it is written: for the journal. */
    function firstFamily(list) {
        return text(String(list || "").split(",")[0].trim().replace(/^['"]|['"]$/g, ""), 60);
    }

    /** A face with every url() in it made absolute against `base`, the
     * address of the sheet it came from - the address after redirects, which
     * is what the browser resolved it against when the page loaded it. */
    function absoluteFace(face, base) {
        return String(face || "").replace(/\s+/g, " ").replace(FONT_URL_RE, function (whole, target) {
            let absolute = target;
            try { absolute = new URL(target, base).href; } catch (e) { /* left as written */ }
            return whole.slice(0, whole.length - target.length) + absolute;
        });
    }

    /**
     * The @font-face rules, from every stylesheet on the page, that name a
     * family in `wanted`. A sheet this page can read is walked through its
     * rules, into @media, @supports and @layer blocks and into an @import it
     * can read; a sheet another origin serves is looked up in FONT_SHEETS,
     * and read over CORS when it is not there yet (readFontSheet). `tally`
     * says how many were read that way, how many are still being read, and
     * which could not be.
     */
    function sampleFontFaces(wanted, tally) {
        const faces = [];
        let bytes = 0;
        const add = function (face) {
            if (faces.length >= MAX_FONT_FACES || faces.indexOf(face) !== -1) { return; }
            if (!FONT_FACE_RE.test(face) || bytes + face.length > MAX_FONT_BYTES) { return; }
            bytes += face.length;
            faces.push(face);
        };
        const foreign = [];
        const walk = function (rules, base, depth) {
            for (let j = 0; j < rules.length; j += 1) {
                const rule = rules[j];
                if (!rule) { continue; }
                if (rule.type === 5 && rule.style) {   // CSSFontFaceRule
                    if (wanted.indexOf(familyName(rule.style.getPropertyValue("font-family"))) !== -1) {
                        add(absoluteFace(rule.cssText, base));
                    }
                } else if (rule.type === 3) {          // CSSImportRule
                    let href = "";
                    try { href = new URL(rule.href, base).href; } catch (e) { href = ""; }
                    visit(rule.styleSheet, href, depth + 1);
                } else if (rule.cssRules && depth < 4) {
                    walk(rule.cssRules, base, depth + 1);
                }
            }
        };
        const visit = function (sheet, href, depth) {
            let rules = null;
            try { rules = sheet ? sheet.cssRules : null; } catch (e) { rules = null; }
            const address = (sheet && sheet.href) || href || "";
            if (rules) { walk(rules, address || (window.location && window.location.href) || "", depth); return; }
            if (/^https?:\/\//i.test(address) && foreign.indexOf(address) === -1) { foreign.push(address); }
        };
        const sheets = document.styleSheets;
        if (!wanted.length || !sheets) { return faces; }
        for (let i = 0; i < sheets.length; i += 1) { visit(sheets[i], "", 0); }

        const now = Date.now();
        let started = 0;
        foreign.slice(0, MAX_FONT_SHEETS).forEach(function (href) {
            let entry = FONT_SHEETS.get(href);
            if (!entry || (entry.state === "failed" && now - entry.at > FONT_SHEET_RETRY_MS)) {
                entry = readFontSheet(href);
                started += 1;
            }
            if (entry.state === "read") {
                tally.read += 1;
                entry.faces.forEach(function (one) { if (wanted.indexOf(one.family) !== -1) { add(one.face); } });
            } else if (entry.state === "pending") {
                tally.pending += 1;
            } else {
                tally.unreadable.push(hostOf(href) + " (" + entry.why + ")");
            }
        });
        return faces;
    }

    function hostOf(href) {
        try { return new URL(href).host; } catch (e) { return "a stylesheet"; }
    }

    /**
     * One stylesheet another origin serves, read over CORS: its @font-face
     * blocks, each with its family and made absolute against the address
     * the response came from. Bounded - FONT_SHEET_TIMEOUT_MS, then the
     * request is aborted - because a request without a deadline is a page
     * waiting on nothing. When it brings faces the page's lists name, the
     * theme is sent again with them; that re-send finds this sheet read and
     * starts nothing, so it cannot loop.
     */
    function readFontSheet(href) {
        const entry = { state: "pending", faces: [], why: "", at: Date.now() };
        FONT_SHEETS.set(href, entry);
        const Abort = typeof AbortController === "function" ? AbortController : null;
        if (!Abort || typeof fetch !== "function") {
            entry.state = "failed";
            entry.why = "this browser cannot read it";
            return entry;
        }
        const controller = new Abort();
        const timer = setTimeout(function () { try { controller.abort(); } catch (e) { /* settled */ } }, FONT_SHEET_TIMEOUT_MS);
        Promise.resolve().then(function () {
            return fetch(href, { mode: "cors", credentials: "omit", cache: "force-cache", signal: controller.signal });
        }).then(function (response) {
            if (!response || !response.ok) { throw new Error("HTTP " + (response ? response.status : "no answer")); }
            const base = response.url || href;
            return response.text().then(function (css) { return { css: css, base: base }; });
        }).then(function (got) {
            entry.faces = facesIn(got.css, got.base);
            entry.state = "read";
        }).catch(function (error) {
            entry.state = "failed";
            entry.why = error && error.name === "AbortError" ? "no answer in " + seconds(FONT_SHEET_TIMEOUT_MS)
                : "not readable across origins: " + text(String((error && error.message) || error), 60);
        }).then(function () {
            clearTimeout(timer);
            entry.at = Date.now();
            if (entry.state === "read" && entry.faces.length) { resendTheme(); }
        });
        return entry;
    }

    /** The @font-face blocks of a stylesheet's text, as {family, face}. */
    function facesIn(css, base) {
        const plain = String(css || "").slice(0, 512 * 1024).replace(/\/\*[\s\S]*?\*\//g, "");
        const blocks = plain.match(/@font-face\s*\{[^{}]*\}/g) || [];
        const found = [];
        for (let i = 0; i < blocks.length && found.length < 200; i += 1) {
            const family = /font-family\s*:\s*([^;}]+)/i.exec(blocks[i]);
            if (family) { found.push({ family: familyName(family[1]), face: absoluteFace(blocks[i], base) }); }
        }
        return found;
    }

    /** The typeface's part of the journal line: the list's first family,
     * how many faces went with it and where the rest are. */
    function fontSummary(type) {
        if (!type || !type.font) { return type && type.refused ? "; no font: " + type.refused : ""; }
        const first = firstFamily(type.font);
        const sheets = type.sheets || { read: 0, pending: 0, unreadable: [] };
        return "; font " + first + " (" + type.font_faces.length + " faces"
            + (sheets.read ? ", " + sheets.read + " sheets read across origins" : "")
            + (sheets.pending ? ", " + sheets.pending + " being read" : "")
            + (sheets.unreadable.length ? "; unreadable: " + sheets.unreadable.join(", ") : "") + ")";
    }

    /** Send the theme again once, soon: a font sheet has just been read. */
    function resendTheme() {
        if (S.themeResend) { return; }
        S.themeResend = setTimeout(function () {
            S.themeResend = 0;
            try { theme(); } catch (e) { /* section 27.1 */ }
        }, 0);
    }

    /** Dark or light, from the page colour a palette carries - a browser
     * computes it as rgb() - or "" when it carries none it can read. */
    function paletteMode(palette) {
        const page = channels(palette && palette.page);
        if (!page) { return ""; }
        return luminance(page) < 0.5 ? THEME_DARK : THEME_LIGHT;
    }

    /**
     * Presentation, and nothing else. Section 27.1: a theme that does not
     * arrive must never be a reason an image cannot be handed over.
     *
     * What the WanGP page wears is decided here and sent to the bridge as
     * THEME_STATE: the skin from Settings, this page's colours when the skin
     * is the host's, and the mode - given by the caller, else read off the
     * page colour sampled, else guessed from the page's classes. `mode` is
     * also all a bridge older than 1.9.0 reads, and "light" leaves WanGP
     * alone there, so that is what such a bridge is told for the off skin.
     * Said in the journal once per change, not once per send: the tab
     * re-sends whenever it comes back on screen, because the page's theme
     * may have been switched meanwhile.
     */
    function theme(mode, accent) {
        const skin = look();
        const palette = skin === SKIN_HOST ? samplePalette() : {};
        // The typeface rides with any skin but off: it is not a colour.
        const type = skin === SKIN_OFF ? { font: "", font_mono: "", font_faces: [], sheets: null } : sampleFont();
        S.themeFont = type;
        let wanted = mode === THEME_LIGHT || mode === THEME_DARK ? mode : "";
        if (!wanted) { wanted = paletteMode(palette) || detectTheme(); }
        S.theme = wanted;
        S.skin = skin;
        if (!S.ready) { return false; }
        const payload = {
            mode: skin === SKIN_OFF ? THEME_LIGHT : wanted,
            accent: text(accent, 40) || (typeof palette.accent === "string" ? palette.accent : ""),
            skin: skin,
            palette: palette,
            font: type.font,
            font_mono: type.font_mono,
            font_faces: type.font_faces
        };
        const sent = post(THEME_STATE, hex32(), payload);
        if (sent) {
            // The colours themselves, because "it looks wrong" is answered by
            // what was sent and not by how many things were.
            const summary = "theme: " + skin + ", " + wanted + (skin === SKIN_HOST
                ? "; " + PALETTE_SLOTS.filter(function (slot) { return palette[slot]; })
                    .map(function (slot) { return slot + " " + palette[slot]; }).join(", ")
                : "") + fontSummary(type);
            if (summary !== S.themeSaid) {
                S.themeSaid = summary;
                say(summary);
            }
        }
        return sent;
    }

    /**
     * How much of WanGP's own page to show, sent to the bridge as
     * LAYOUT_STATE: compact while the assistant's focus mode has given this
     * tab the whole window (the class that extension puts on the panel, read
     * by focusedPanel), a studio while its super focus is on as well (the
     * second class, read by studioPanel), whole otherwise. Compact is the
     * WanGP page without its title, its tab strip, its model row and the
     * model's description - under focus somebody is creating, not choosing a
     * model - and a studio is the compact page cut down to WanGP's prompt in
     * one column and its Generate, its progress and its gallery in the other
     * (bridge 1.15.1; 1.15.0 put Generate and the progress under the prompt).
     * The bridge puts it all back when told whole.
     *
     * Presentation, like theme(): never a reason a picture cannot be sent.
     * Sent when the page becomes ready - a new page is whole until told - and
     * whenever focus or super focus starts or ends; the same answer twice is
     * not sent twice. A bridge older than 1.11.0 never said `layout_compact`
     * and is not sent it, and one older than 1.15.0 never said
     * `layout_studio` and is told compact, never `studio`: the journal says
     * once, the first time either would have been asked, that the page keeps
     * its header or shows its form. The page answers (1.15.0) with what it
     * settled on; see onLayoutResult.
     */
    function wantedLayout() {
        if (!focusedPanel()) { return "whole"; }
        return studioPanel() ? "studio" : "compact";
    }

    function layout() {
        const wanted = wantedLayout();
        if (!S.ready) { return false; }
        if (!S.layout) {
            if (wanted !== "whole" && !S.layoutSaid) {
                S.layoutSaid = "layout: this WanGP bridge (" + (S.bridgeVersion || "unknown")
                    + ") is older than 1.11.0; the WanGP page keeps its header under focus";
                say(S.layoutSaid);
            }
            return false;
        }
        let asked = wanted;
        if (wanted === "studio" && !S.layoutStudio) {
            asked = "compact";
            if (!S.studioRefusedSaid) {
                S.studioRefusedSaid = true;
                say("layout: this WanGP bridge (" + (S.bridgeVersion || "unknown")
                    + ") is older than 1.15.0; super focus shows WanGP's page compact until the bridge is reinstalled from the WanGP tab");
            }
        }
        if (S.layoutSent === asked) { return false; }
        // A studio is sent only to a bridge that offered one, so an older
        // bridge hears exactly what it always heard.
        const payload = S.layoutStudio ? { compact: asked !== "whole", studio: asked === "studio" } : { compact: asked !== "whole" };
        const request = hex32();
        const sent = post(LAYOUT_STATE, request, payload);
        if (!sent) { return false; }
        S.layoutSent = asked;
        S.layoutRequest = request;
        S.layoutShown = null;
        S.layoutMissing = "";
        announceStudio();
        const summary = asked === "studio"
            ? "layout: studio under super focus - WanGP's prompt beside its Generate, progress and gallery"
            : asked === "compact"
                ? "layout: compact under focus - WanGP's title, tab strip, model row and description hidden"
                : "layout: whole - WanGP's title, tab strip, model row and description shown";
        if (summary !== S.layoutSaid) {
            S.layoutSaid = summary;
            say(summary);
        }
        return true;
    }

    /** The tab's panel while the assistant's super focus is on (the panel
     * focused, and marked a studio as well), else null. */
    function studioPanel() {
        const panel = focusedPanel();
        try {
            return panel && panel.classList.contains(STUDIO_CLASS) ? panel : null;
        } catch (e) { return null; }
    }

    /** A LAYOUT_RESULT as protocol.normalize_layout_result reads it. */
    function normaliseLayoutResult(payload) {
        const source = payload && typeof payload === "object" ? payload : {};
        const shown = LAYOUTS.indexOf(source.layout) !== -1 ? source.layout : "whole";
        const missing = LAYOUT_MISSING.indexOf(source.missing) !== -1 ? source.missing : "";
        let hidden = source.hidden;
        if (typeof hidden !== "number" || !Number.isInteger(hidden) || hidden < 0 || hidden > MAX_LAYOUT_PARTS) { hidden = 0; }
        return { layout: shown, hidden: shown === "whole" ? 0 : hidden, missing: missing };
    }

    /**
     * What the WanGP page says it shows after the last LAYOUT_STATE (bridge
     * 1.15.0). Kept for state().layout, and a line in the journal only when
     * it is less than was asked: no form (the page stayed whole), no prompt
     * box (a studio asked for, the page compact), or a studio without
     * WanGP's Generate bar or its progress. An answer to an earlier request
     * is not this one's.
     */
    function onLayoutResult(requestId, payload) {
        if (!requestId || requestId !== S.layoutRequest) { return; }
        const answer = normaliseLayoutResult(payload);
        S.layoutRequest = "";
        S.layoutShown = answer.layout;
        S.layoutMissing = answer.missing;
        announceStudio();
        const asked = S.layoutSent;
        const why = {
            form: "no generator form on the page", prompt: "no prompt box in the form",
            actions: "WanGP's Generate bar", progress: "WanGP's progress", error: "a failure in the page"
        }[answer.missing] || "";
        if (answer.layout !== asked) {
            say("layout: the WanGP page could not show the " + asked + " layout (" + (why || "no reason given")
                + "); it shows " + answer.layout);
        } else if (answer.layout === "studio" && answer.missing) {
            say("layout: studio without " + why);
        }
    }

    /** The bridge's own object on the WanGP page, or null. The page is on
     * Forge's origin (the proxy), so it is reached directly; nothing on it is
     * trusted beyond the shapes read here. */
    function pageBridge() {
        try {
            const view = S.frame && S.frame.contentWindow;
            const bridge = view ? view.__minipaintBridge : null;
            return bridge && typeof bridge === "object" ? bridge : null;
        } catch (e) { return null; }
    }

    /** The studio's room for the conversation while the WanGP page says it
     * shows a studio with one (bridge 1.20.0), else null. */
    function studioRoom() {
        if (!S.ready || !S.studioChat || S.layoutShown !== "studio") { return null; }
        const bridge = pageBridge();
        try {
            const room = bridge && typeof bridge.studioChat === "function" ? bridge.studioChat() : null;
            return room && room.nodeType === 1 && room.isConnected ? room : null;
        } catch (e) { return null; }
    }

    /**
     * The studio's room for the Forge Assistant's conversation (bridge
     * 1.20.0), told to this page as `minipaint:wangp-studio` on document -
     * `{open: true, room}` when the WanGP page shows a studio with a room in
     * it, `{open: false, room: null}` when it stops (the layout changed, the
     * page went, a bridge without the room). The room is an element of the
     * WanGP page's own document; the assistant draws its conversation into it
     * and reads the frames with studioImages(). Fire and forget, once a
     * change: nothing waits for a listener, and a page with none behaves as
     * it always did. docs/wangp/CONTRACTS.md has it.
     */
    function announceStudio() {
        const room = studioRoom();
        if (room === S.studioSlot) { return; }
        S.studioSlot = room;
        try {
            document.dispatchEvent(new CustomEvent("minipaint:wangp-studio", { detail: { open: !!room, room: room } }));
        } catch (e) { /* no listener is owed anything */ }
        say(room ? "studio: the WanGP page shows a room for the conversation" : "studio: the conversation's room is put away");
    }

    /** The studio as the assistant reads it: whether its room is open, and
     * the room. */
    function studio() {
        if (S.studioSlot && !S.studioSlot.isConnected) { announceStudio(); }
        return { open: !!S.studioSlot, room: S.studioSlot, offered: S.studioChat };
    }

    /**
     * The pictures the studio's first and last frames and references hold
     * now, in the order the WanGP page shows them: `{kind: "first" | "last" |
     * "reference", index, label, src}`, `src` an address on Forge's origin.
     * Read off the page by the bridge (bridge 1.20.0); empty without a
     * studio. Nothing is fetched here.
     */
    function studioImages() {
        if (!S.studioSlot) { return []; }
        const bridge = pageBridge();
        let found = [];
        try { found = bridge && typeof bridge.studioImages === "function" ? bridge.studioImages() : []; } catch (e) { found = []; }
        if (!Array.isArray(found)) { return []; }
        const kinds = ["first", "last", "reference"];
        return found.slice(0, 64).filter(function (item) {
            return item && kinds.indexOf(item.kind) !== -1 && typeof item.src === "string" && item.src.length > 0;
        }).map(function (item) {
            return {
                kind: item.kind,
                index: Number.isInteger(item.index) && item.index >= 0 ? item.index : 0,
                label: text(item.label, 60) || item.kind,
                src: item.src.slice(0, 4096)
            };
        });
    }

    /**
     * The video WanGP's gallery shows while the studio is open - the one it
     * plays, else the one chosen in its strip, else the newest - as `{src,
     * name, seconds}`, `src` an address on Forge's origin and `name` the
     * file's own name, for the Forge Assistant's conversation to cut a clip
     * of (bridge 1.21.0). null without a studio, without a video, or behind a
     * bridge that does not say (`studio_video`). Nothing is fetched here; the
     * assistant asks its own server for the file, which asks this
     * extension's (minipaint_neo.wangp.studio), which answers only with a
     * video in WanGP's outputs.
     */
    function studioVideo() {
        if (!S.studioSlot || !S.studioVideo) { return null; }
        const bridge = pageBridge();
        let found = null;
        try { found = bridge && typeof bridge.studioVideo === "function" ? bridge.studioVideo() : null; } catch (e) { found = null; }
        if (!found || typeof found !== "object" || typeof found.src !== "string" || !found.src) { return null; }
        const seconds = Number(found.seconds);
        return {
            src: found.src.slice(0, 4096),
            name: videoName(found.src),
            seconds: isFinite(seconds) && seconds > 0 ? seconds : 0
        };
    }

    /** A video address's file name, for a label: the last part of the path
     * it names (`.../file=<path>`), decoded, at most 120 characters. */
    function videoName(src) {
        let path = String(src || "").split(/[?#]/)[0];
        const named = path.indexOf("file=");
        if (named !== -1) { path = path.slice(named + 5); }
        try { path = decodeURIComponent(path); } catch (e) { /* as it is */ }
        const last = path.slice(Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\")) + 1);
        return text(last, 120) || "WanGP's video";
    }

    /** The WanGP top-level tab, through the Canvas's one tab switcher. There
     * is deliberately no second one in this file. */
    function switchToWanGP() {
        const canvas = window.minipaintCanvas;
        if (!canvas || typeof canvas.switchTo !== "function") { return false; }
        canvas.switchTo("wangp");
        return true;
    }

    //: Settings -> WanGP: the section minipaint_neo/wangp/settings.py
    //: registers (its id, as Forge's settings page names a section's panel),
    //: and the Reinitialize button on it.
    const SETTINGS_SECTION_ID = "settings_minipaint_wangp";
    const SETTINGS_SECTION_LABEL = "WanGP";
    const SETTINGS_REINITIALIZE_ID = "wangp_reinitialize";

    /**
     * Forge's Settings tab at Settings -> WanGP, where integration management
     * lives since 2026-11-06 ("the integration managements should be a webui
     * settings menu options"). Through the Canvas's one tab switcher, then
     * the section's own button in Forge's list of sections (found by the
     * panel it controls, else by its name), then - for ``reinitialize``, the
     * error surface's button - the section's Reinitialize, whose own event
     * shows the confirmation. Nothing is pressed that would act: the
     * confirmation is still the user's.
     */
    function openSettings(part) {
        const canvas = window.minipaintCanvas;
        if (!canvas || typeof canvas.switchTo !== "function") { return false; }
        const shown = canvas.switchTo("settings");
        if (shown && shown.ok === false) { return false; }
        const scope = app();
        if (!scope.querySelector) { return false; }
        let section = scope.querySelector('#settings > .tab-nav > button[aria-controls="' + SETTINGS_SECTION_ID + '"]');
        if (!section) {
            const all = scope.querySelectorAll("#settings > .tab-nav > button, #settings > div > button");
            for (let i = 0; i < all.length; i += 1) {
                if ((all[i].textContent || "").trim() === SETTINGS_SECTION_LABEL) { section = all[i]; break; }
            }
        }
        if (section && !(section.classList && section.classList.contains("selected"))) { section.click(); }
        if (part === "reinitialize") { pressHidden(SETTINGS_REINITIALIZE_ID); }
        const panel = scope.querySelector("#" + SETTINGS_SECTION_ID);
        if (panel && typeof panel.scrollIntoView === "function") {
            try { panel.scrollIntoView({ block: "start" }); } catch (error) { /* a scroll is a courtesy */ }
        }
        say("settings: opened Settings -> WanGP" + (part ? " (" + part + ")" : ""));
        return true;
    }

    /**
     * The WanGP tab paints what is true now - its own hidden Refresh, which
     * loads the frame afresh. Settings -> WanGP presses it after a restart or
     * a reinitialisation, which end the process the frame was showing: that
     * page's events may not name the tab's components (CLAUDE.md), so the
     * tab is asked, through the browser, the way its boot and its runtime
     * frames already ask it.
     */
    function repaintTab(why) {
        const pressed = pressHidden(REFRESH_ELEM_ID);
        if (pressed) { say("repaint: " + (why || "asked") + "; the tab paints what is true now"); }
        return pressed;
    }

    /**
     * Bind to the tab's iframe as soon as there is one, and not before.
     *
     * The container is built with the page and the iframe appears inside it
     * only once WanGP is serving, which is a moment nothing in this document
     * announces. So: a handful of lookups for the container - it either exists
     * by then or this build has no WanGP tab - and then one observer on that
     * single element. Not the document, not a subtree of the app, and nothing
     * that keeps running when the answer is "no tab here".
     */
    function watchRoot(step_) {
        if (S.watcher) { return; }
        const root = rootElement();
        if (!root) {
            const next = ROOT_LOOKUPS[step_ + 1];
            if (next !== undefined) { setTimeout(function () { watchRoot(step_ + 1); }, next); }
            else { say("watchRoot: gave up looking for #" + IFRAME_ROOT_ID + "; the WanGP tab never drew it"); }
            return;
        }
        say("watchRoot: found #" + IFRAME_ROOT_ID + " after " + step_ + " attempt(s)");
        // The panel above the root is Forge's and is never re-rendered, so it
        // is watched once, here, where the root has just been found.
        watchTabPanel();
        attach(null);
        // The card under this root was painted when Forge STARTED, not when
        // this page loaded, and nothing repaints it until something presses
        // a button on it. A page loaded an hour later therefore shows "Start
        // WanGP" over a WanGP that has been serving since. One press of the
        // tab's own Refresh at boot paints what is true now, and starts
        // nothing. Pressed only when there is no iframe to disturb: a frame
        // that is present speaks for itself through the handshake, and a
        // runtime frame corrects a wrong one.
        if (!S.bootRepainted) {
            S.bootRepainted = true;
            if (!frameElement() && pressHidden(REFRESH_ELEM_ID)) {
                say("boot: the tab was painted when Forge started; asking it to paint what is true now");
            }
        }
        if (typeof MutationObserver !== "function") { return; }
        // Kept rather than disconnected after the first iframe: the tab
        // re-renders that element whenever it mints a new channel, and each
        // new element is a new session to shake hands with.
        S.watcher = new MutationObserver(function (records) {
            // The notice this file writes lives inside the node being watched,
            // so putting it there or taking it away is itself a mutation here.
            // Acting on that would press Refresh because of a message saying
            // Refresh did not work.
            if (onlyTheNotice(records)) { return; }
            const frame = frameElement();
            if (frame) {
                if (frame !== S.frame) { attachAndSettle(); }
                return;
            }
            // The iframe is gone, and whether that is a fault is not a DOM
            // question. The tab clears it on purpose every time it paints
            // setup, starting or error - that is what those views are - so
            // ask the tab before touching anything.
            const view = readWanGpView();
            if (view === WAN_VIEW_NON_IFRAME) {
                if (S.frame || S.ready || S.bridgeSession) {
                    // Said only when there was something to retire. A tab
                    // sitting on its setup card re-renders like any other, and
                    // a line per render would be chatter on a healthy page.
                    say("recovery: iframe absent but current WanGP view does not expect one; no action");
                    detachFrame("the iframe no longer belongs to the current WanGP view");
                }
                if (S.recovery.active) { finishIframeRepair(REPAIR_NOT_WANTED, wanGpViewName()); }
                clearRecoveryWarning();
                return;
            }
            if (S.frame || S.ready || S.bridgeSession) { detachFrame("iframe removed"); }
            // IFRAME and UNKNOWN both enter the cycle; only IFRAME is ever
            // allowed to press, and that is decided after the grace.
            requestIframeRepair("root mutation");
        });
        S.watcher.observe(root, { childList: true, subtree: true });
        S.watcherRoot = root;
    }

    /** Whether a mutation batch is nothing but this file's own notice being
     * added or removed. Anything else - including a batch with no added or
     * removed nodes at all - is the page's business and is acted on. */
    function onlyTheNotice(records) {
        if (!records || !records.length) { return false; }
        for (const record of records) {
            const added = (record && record.addedNodes) || [];
            const removed = (record && record.removedNodes) || [];
            if (!added.length && !removed.length) { return false; }
            for (const node of Array.prototype.slice.call(added).concat(Array.prototype.slice.call(removed))) {
                // The heartbeat's bar lives in the same node, for the same
                // reason, and so does the setup warning.
                if (!node || (node.id !== RECOVERY_NOTICE_ID && node.id !== STUCK_BAR_ID
                              && node.id !== SETUP_BAR_ID)) { return false; }
            }
        }
        return true;
    }

    /**
     * The sign-in probe needs nothing but this page. It must not wait for the
     * iframe, because the iframe is precisely what cannot load until the probe
     * has answered - the proxy refuses every request while the boundary is
     * unproven, and the frame's own request is one of those. Hanging it off
     * the handshake made the deadlock it was written to break.
     */
    /* -------------------------------------------------------------------- */
    /* The tab's height: the one measurement a stylesheet cannot make          */
    /* -------------------------------------------------------------------- */
    //
    // This is layout, not protocol, and it sits in this file because it is the
    // WanGP tab's only browser bundle and a second one for this would be
    // worse. It reads; it never talks to the iframe and never touches the
    // bridge's state.
    //
    // What it is for: the frame used to be `height: 80vh` with the Integration
    // management panel in the page below it, so the tab was four fifths of a
    // window of WanGP and then a scroll to reach anything else. What the frame
    // should have is the room from the top of the column to the bottom of the
    // window, less whatever the panel needs - and the offset above the column
    // is a theme's header plus Forge's tab bar plus whether the assistant's
    // focus mode has taken both out of the layout. No stylesheet can know it.
    //
    // The panel ends up on the bottom edge by arithmetic: the column is
    // auto-height, so it is the frame plus the panel, and the frame is sized
    // so the two of them reach the bottom. Nothing is positioned.
    //
    // Without this the frame keeps its 80vh and the tab behaves exactly as it
    // did before, which is what every failure here lands on: the bundle not
    // loading, the tab not on screen, a browser with no ResizeObserver.

    //: Left under the column, so a one-pixel rounding error is not a scrollbar.
    const FRAME_BOTTOM_ROOM = 4;
    //: Never smaller than this, however little room the measurement finds: a
    //: frame squeezed to nothing is worse than one that overflows a little.
    //: The same number the markup carries as the frame's inline `min-height`,
    //: deliberately - a smaller one here would be computed, written, and then
    //: overridden by the markup, which is a measurement that quietly does not
    //: mean what it says.
    const FRAME_MIN_HEIGHT = 480;
    const FRAME_PROPERTY = "--minipaint-wangp-frame";

    /** Give the frame the room between the top of the tab and the bottom of
     * the window. Nothing is under the frame: the management panel that was
     * (Integration management) is Settings -> WanGP since 2026-11-06, and the
     * tab is the frame alone - "the whole tab should now be the frame".
     *
     * Writes only when the answer has changed. That is not an optimisation:
     * what this writes changes the size of the boxes an observer below is
     * watching, and an observer that writes on every notification is a loop
     * that never settles.
     */
    function fitFrame() {
        const holder = rootElement();
        if (!holder) { return 0; }
        const column = holder.closest ? holder.closest("#wangp_root") : null;
        const frame = holder.querySelector ? holder.querySelector(".minipaint-wangp-frame") : null;
        if (!column || !frame) { return 0; }
        let box;
        try {
            box = column.getBoundingClientRect();
        } catch (error) {
            return 0;
        }
        // A tab that is not on screen measures zero, and sizing against that
        // would write a floor-height frame the next real measurement has to
        // undo. Left alone; measured again when it shows.
        if (!box.width) { return 0; }
        // A parked panel is laid out at the top of the viewport, not where its
        // tab will show it: fitted for that place instead, so the WanGP page
        // is the right size before the tab is ever opened. See shownTop.
        let top = box.top;
        if (parked()) {
            top = shownTop(box);
            if (top === null) { return 0; }
        } else {
            keepPanelWidth();
        }

        // Under the assistant's focus mode (the stylesheet's rule of the
        // same name) the tab's panel is the window and the frame is all of
        // it, nothing left under it. The bottom is the panel's own rather
        // than the window's: on a phone the two disagree while the browser's
        // bar is showing, and the panel is the box the frame has to fill.
        const focused = parked() ? null : focusedPanel();
        let room;
        if (focused) {
            let bottom = window.innerHeight;
            try { bottom = focused.getBoundingClientRect().bottom || bottom; } catch (error) { /* the window's, then */ }
            room = Math.max(FRAME_MIN_HEIGHT, Math.floor(bottom - top));
        } else {
            // The window's bottom, and nothing measured under the frame: the
            // management panel on Settings -> WanGP has the same id as the
            // accordion that was here, and measuring it would take a Settings
            // page's height off a frame on another tab.
            room = Math.max(FRAME_MIN_HEIGHT,
                            Math.round(window.innerHeight - top - FRAME_BOTTOM_ROOM));
        }
        const wanted = room + "px";
        try {
            if (column.style.getPropertyValue(FRAME_PROPERTY) === wanted) { return room; }
            column.style.setProperty(FRAME_PROPERTY, wanted);
        } catch (error) {
            return 0;
        }
        return room;
    }

    function watchFrameSize() {
        let scheduled = 0;
        const later = function () {
            if (scheduled) { return; }
            scheduled = window.requestAnimationFrame(function () {
                scheduled = 0;
                try { fitFrame(); } catch (error) { /* a layout is not worth an exception */ }
            });
        };
        try {
            window.addEventListener("resize", later);
            // One box, and NOT one this sizes. Watching the column would be
            // watching the element whose custom property this writes, which
            // is how a resize observer becomes a loop. Its parent, because
            // focus mode moves the whole column without a resize event and
            // without changing anything this wrote. (The management panel
            // was watched too while it sat under the frame; it is Settings ->
            // WanGP now, and nothing it does changes the frame's room.)
            if (typeof ResizeObserver === "function") {
                const holder = rootElement();
                const column = holder && holder.closest ? holder.closest("#wangp_root") : null;
                const observer = new ResizeObserver(later);
                if (column && column.parentElement) { observer.observe(column.parentElement); }
            }
        } catch (error) { /* the stylesheet's fallback is the whole degradation */ }
        later();
    }

    function startAuthProbe() {
        probeAuth().then(function () { report(S.ready, ""); });
    }

    try {
        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", function () { startAuthProbe(); watchRoot(0); watchLifecycle(); watchTransport(); watchFrameSize(); }, { once: true });
        } else {
            startAuthProbe();
            watchRoot(0);
            watchLifecycle();
            watchTransport();
            watchFrameSize();
        }
        // The public API may have loaded first and taken its snapshot already.
        pullInheritance();
    } catch (e) {
        // A page this file cannot bind to is a Send menu without WanGP lines,
        // and nothing worse than that.
    }

    return {
        attach: attach,
        probeAuth: probeAuth,
        receivers: receivers,
        send: send,
        focus: focus,
        state: state,
        frameTimer: frameTimerNote,
        reportFrames: reportFrames,
        switchToWanGP: switchToWanGP,
        openSettings: openSettings,
        repaintTab: repaintTab,
        theme: theme,
        layout: layout,
        samplePalette: samplePalette,
        sampleFont: sampleFont,
        message: sentence,
        // Protocol 3, the queue. window.minipaintInterop is the public face
        // of these; they are the mechanics, and their shapes may change.
        queue: queue,
        confirmQueue: confirmQueue,
        queueAndConfirm: queueAndConfirm,
        // The live page as it is, generated or queued: WanGP's own Generate
        // pressed from outside it. A contract with the sibling extension's
        // assistant panel; see docs/wangp/CONTRACTS.md.
        generate: generate,
        // The page's prompt, read and written for the same panel's prompt
        // box on this tab (bridge 1.14.0); the same contract.
        prompt: prompt,
        setPrompt: setPrompt,
        // The studio's room for the same panel's conversation and the frames
        // it may show the model (bridge 1.20.0); the same contract.
        studio: studio,
        studioImages: studioImages,
        // And the video WanGP's gallery shows, to cut a clip of (bridge
        // 1.21.0); the same contract.
        studioVideo: studioVideo,
        loadSettings: loadSettings,
        loadPromptAndLoras: loadPromptAndLoras,
        trackQueue: trackQueue,
        flushForm: flushForm,
        // Save WanGP's form just before a send; see saveForSend. What the
        // gallery's Generate, Clipboard's Add to Queue and the public API's
        // enqueue all wait on, for two seconds at most.
        saveForSend: saveForSend,
        inheritSettings: inheritSettings,
        // What the server found wrong with WanGP's setup, from the interop
        // snapshot; see setupWarnings.
        setupWarnings: setupWarnings,
        capabilities: capabilities,
        // One line into the same journal the handshake and the queries write
        // to, for the Canvas's half of a send. Text only; nothing is parsed.
        note: function (message) { say(text(message, 300)); },
        // The tab's own layout, exposed for the same reason the rest is: so a
        // test can drive it, and so a page can re-fit after doing something
        // this file did not hear about.
        fitFrame: fitFrame
    };
})();
