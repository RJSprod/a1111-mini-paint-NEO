/**
 * The Clipboard tab's browser half.
 *
 * The tab is Gradio components the server renders; this file only listens.
 * A tap on a thumbnail selects it and enables the +First / +Last / +Ref
 * buttons; the menu is a flyout drawn here whose every item presses a hidden
 * Gradio button or writes a hidden textbox, so each action is still a Gradio
 * event with the page's own values as inputs; a paste reads the browser's
 * clipboard and posts the bytes to the tab's own import route; a drop on a
 * slot card does the same and then assigns the imported picture.
 *
 * Add to Queue is the one thing that leaves the page, and even that only
 * indirectly: the server builds the public request from the draft -
 * inherited fields omitted - and appends it to its own queue outbox as a
 * job; this file then asks window.minipaintInterop to pump, which is the
 * same public API any extension uses, and the server re-renders the job
 * list as the pump reports. The one fact this file carries to the server
 * is the WanGP model the page is on, as the public API's capabilities
 * answer names it - a press with enhanced prompts on is written for that
 * model - and it goes into a hidden box like everything else. Nothing here
 * talks to the WanGP iframe, knows a bridge session, holds a queue, or
 * sees a file path.
 *
 * The WanGP section exists only while WanGP can take what it makes. The
 * readiness route (``targets.readiness`` on the server) says whether WanGP
 * is running, its bridge answering, and the page on one of the four models
 * this sends to, defined and downloaded; this file writes the answer onto
 * the tab root as ``data-wangp-ready``, ``data-wangp-target`` and
 * ``data-wangp-references`` and the stylesheet does the rest - no cards, no
 * prompt, no enhancement, no Add to Queue and no +First / +Last / +Ref while
 * it is not, one quiet line with Check again in their place, and no
 * reference card for a model that is sent none (LTX 2.3 and 2.5 Distilled,
 * by the server's own list of what each model is sent).
 * It is asked when the tab opens, when the page learns WanGP's model, after
 * a job ends, on Check again and in every refused press's answer; never on
 * a timer. The press is checked again on the server, fresh, whatever this
 * page last drew.
 *
 * The grid shows the storage folder or - from Menu → Archives - an archive
 * in its place, a read-only folder on the Forge host, and both the same way:
 * listed whole, its tiles empty places until they are in view, only the
 * rows near the view in the document, its thumbnails asked for in view
 * first and re-ordered whenever the view moves (see "In view first"). Any
 * tile of either opens its picture full screen from the small button in its
 * corner, the one time a whole picture is loaded.
 *
 * Nothing polls. The one bounded watcher runs for a few seconds after the
 * Add to Queue click, in case the chained change never reaches this page,
 * and stops the moment the instruction is delivered either way; the pump
 * itself stops when this page has nothing left to send, and the public
 * API's own tracking of a queued job ends when its task leaves WanGP.
 */
window.minipaintClipboard = (function () {
    "use strict";

    const ROOT_ID = "minipaint_clipboard_root";
    const BROWSER_ID = "minipaint_clipboard_browser";
    const COMPOSER_ID = "minipaint_clipboard_composer";
    const PROMPT_ID = "minipaint_clipboard_prompt";
    const GRID_ID = "minipaint_clipboard_grid";
    const MENU_ID = "minipaint_clipboard_menu";
    const SORT_BUTTON_ID = "minipaint_clipboard_sort_open";
    const SEND_BUTTON_ID = "minipaint_clipboard_send_open";
    const STATUS_ID = "minipaint_clipboard_status";
    const QUEUE_STATUS_ID = "minipaint_clipboard_queue_status";
    const QUEUE_BUTTON_ID = "minipaint_clipboard_queue";
    const OUTBOX_LIST_ID = "minipaint_clipboard_outbox_list";
    const HISTORY_LIST_ID = "minipaint_clipboard_history_list";
    const WANGP_LINE_ID = "minipaint_clipboard_wangp_line";
    //: What the stylesheet keys View Outputs' full-window shape off. One
    //: class, on the panel that was already there. (The system prompt editor
    //: had this shape too until 2026-11-23; it is the shared pop-over now.)
    const EDITOR_OPEN_CLASS = "minipaint-clip-fullscreen";
    const TAB_PANEL_ID = "tab_minipaint_clipboard";
    //: Matches the stylesheet's own default for --minipaint-clip-thumb, and
    //: is the size a session's first row is counted from: as many pictures
    //: per row as come nearest to it. See applyPerRow.
    const DEFAULT_THUMB = 144;
    //: The smallest and largest tile the per-row slider reaches, as the
    //: host's config names them (THUMBNAIL_MIN and THUMBNAIL_MAX; a check in
    //: test_clipboard_ui.py holds the copies equal): below the first a
    //: picture is a smudge, above the second it is larger than the thumbnail
    //: the server makes, 320 on its longer side.
    const THUMB_MIN = 72;
    const THUMB_MAX = 320;
    //: Where this browser tab keeps its pictures-per-row between reloads. Per
    //: session by the user's word: a new tab starts filled at the default.
    const PER_ROW_KEY = "minipaint-clipboard:per-row";
    //: The tile's frame on one axis - 4px of padding and a 2px border, twice
    //: - and the strip under the square that carries the name. A column is
    //: the thumbnail plus the first, a row is the thumbnail plus the second.
    //: The stylesheet declares the same two numbers, as
    //: --minipaint-clip-frame and --minipaint-clip-caption, for the rules
    //: that document the grid; test_clipboard_ui.py holds the two copies
    //: equal. Why the script states them at all is above pin().
    const TILE_FRAME = 12;
    const TILE_CAPTION = 32;
    //: The full-screen button is on every tile, whatever its size: "make it
    //: always there for all pictures, regardless of size". Below this size
    //: it is drawn smaller (expandSize), so it never covers the picture it
    //: opens: a fifth of the square at most, never below a finger's
    //: smallest target on a phone's densest row.
    const EXPAND_FULL_THUMB = 120;
    const IMPORT_ROUTE = "/minipaint-clipboard/import";
    const SEND_ROUTE = "/minipaint-clipboard/send";
    const BOXES = {
        selected: "minipaint_clipboard_selected",
        sortRequest: "minipaint_clipboard_sort_request",
        //: The intercept destination, written after the route has saved it,
        //: like the sort: the second door, kept so a page whose Gradio is
        //: alive re-renders its menu state. Nothing waits on it.
        intercept: "minipaint_clipboard_intercept",
        slotAction: "minipaint_clipboard_slot_action",
        sendRequest: "minipaint_clipboard_send_request",
        sendAck: "minipaint_clipboard_send_ack",
        historyAction: "minipaint_clipboard_history_action",
        menuState: "minipaint_clipboard_menu_state",
        model: "minipaint_clipboard_model"
    };
    const PRESS = {
        refresh: "minipaint_clipboard_refresh",
        upload: "minipaint_clipboard_upload",
        folder: "minipaint_clipboard_folder_open",
        rename: "minipaint_clipboard_rename_open",
        remove: "minipaint_clipboard_delete_open",
        paste: "minipaint_clipboard_paste_open",
        history: "minipaint_clipboard_history_open",
        send: "minipaint_clipboard_send_press",
        sendBackend: "minipaint_clipboard_send_backend",
        //: The toolbar's own delete, which acts on the press with nothing to
        //: confirm - so the browser keeps it disabled while nothing is
        //: selected. See select().
        deleteNow: "minipaint_clipboard_delete_now"
    };
    const ROLE_IDS = { first: "minipaint_clipboard_to_first", last: "minipaint_clipboard_to_last", ref: "minipaint_clipboard_to_ref" };
    //: The toolbar's Auto: the selected picture to WanGP, in Auto's roles.
    const AUTO_ID = "minipaint_clipboard_auto";
    //: Every control that does something TO the selected picture.
    const NEEDS_SELECTION = function () {
        return Object.keys(ROLE_IDS).map(function (slot) { return ROLE_IDS[slot]; })
            .concat([PRESS.deleteNow, AUTO_ID]);
    };
    const SLOT_UPLOAD_PREFIX = "minipaint_clipboard_slot_upload_";
    const SLOT_FIELDS = { first: "start", last: "end", ref: "references" };
    // THE PRESS ACKNOWLEDGEMENT USED TO BE A HIDDEN BOX, WATCHED.
    //
    // A Gradio chained callback wrote the server's answer into it, and on
    // some installed versions the change event that would have said so never
    // fired - so the page kept an observer, then a delay, then a value poll
    // six times a second, for a value that arrives once. All of that existed
    // because the answer came back through a channel that might not deliver.
    //
    // It comes back in the response to the press now. There is nothing to
    // observe and nothing to poll: a press that was not answered is a failed
    // request, which says so.
    const CAPABILITY_THROTTLE_MS = 2500;
    // Job states the server runs. A page that sees one of these watches the
    // event stream instead of pumping: the job continues whether or not this
    // document exists.
    const SERVER_STATES = ["admitted", "waiting_turn", "enhanced", "ensuring_wangp", "composing",
        "waiting_for_card", "submitting_wangp", "wangp_waiting", "wangp_generating",
        "completed", "execution_unknown"];
    const OUTBOX_REFRESH_THROTTLE_MS = 300;
    //: When the queue is read again after a press (``followPress``): by the
    //: first a job is in WanGP's queue or says why not, and the second is for
    //: one that had a prompt to write or a WanGP to wait for first.
    const PRESS_FOLLOW_MS = [4000, 15000];

    //: What still needs the framework's channel, named so the notice can
    //: say which parts of the tab are stale rather than claiming all of it
    //: is. This list SHRINKS as rows move, and when it is empty the notice
    //: for a dead channel stops being raised at all.
    const STALE_WITHOUT_THE_CHANNEL = [
        "the composer's slot cards", "rename and delete", "the folder chooser",
        "the prompt enhancement panel", "Queue Send History"
    ];

    const S = {
        attached: false,
        selected: "",
        //: The server's last readiness answer for the WanGP section, the
        //: read in flight, and the last line the journal was given about it.
        readiness: null,
        readinessRead: null,
        readinessSaid: "",
        //: Set when a send went unanswered, cleared by the next
        //: acknowledgement: how long the page is willing to wait next time.
        queueDown: false,
        //: The timer and the watcher looking for the server's receipt for a
        //: send. See watchSend.
        sendWatch: null,
        sendPoll: null,
        //: The thumbnail size in pixels, worked out from the pictures per
        //: row and the grid's width (applyPerRow) - fractional, so a row is
        //: filled to the pixel.
        thumb: 0,
        //: Pictures per row: what is drawn, what the slider asked for this
        //: session (0 for the default), and the counts the width allows.
        perRow: 0,
        perRowWanted: 0,
        perRowRange: null,
        //: The grid whose size and scroll are watched (watchGrid), and its
        //: observer.
        gridWatched: null,
        gridObserver: null,
        //: The scrubber: the hold while it is pressed, and its next frame.
        scrub: null,
        scrubFrame: 0,
        menu: null,
        menuSection: null,
        //: The element the flyout is drawn under. The menu button when the
        //: menu opened it, a toolbar button when one of those did.
        menuAnchor: null,
        //: The gallery's own working set: what this page of it holds, which
        //: one is in the stage, and the element playing it.
        outputs: {
            //: The whole listing, by id, and the list both views show: it
            //: narrowed by the search and put in the order (arrangeOutputs).
            all: [], byId: new Map(), items: [], position: new Map(),
            page: 0, pages: 1, drawn: 0, message: "", truncated: 0, reading: null, landing: false,
            //: Which view, the order, the shuffle's seed, the search, the fit.
            view: "gallery", sort: "newest", seed: 0, filter: "", findTimer: 0, fit: "fit",
            //: The one selected - in the gallery's tile and on the stage alike.
            chosen: "",
            dom: null, stage: null, strip: null, stripStart: 0, stripOrder: null,
            player: null, controls: null, sending: false, swiped: 0,
            //: The last tap on the stage's picture, for a double tap; and the
            //: timer that puts full screen's controls away again.
            stageTap: null, awakeTimer: 0, awakeAt: null,
            //: The tab is away (another Forge tab on screen), and whether that
            //: paused the stage, so its return plays it again.
            away: false, stageAway: null,
            //: The server said it has no decoder: posters are the page's.
            posterless: false,
            visibilityWatch: null,
            //: The gallery: its layout, its tiles near the view, its posters
            //: as object URLs, the requests out now, and the one preview.
            gallery: { layout: null, perRowWanted: 0, rendered: new Map(), posters: new Map(), inflight: new Map(),
                       scrolledAt: 0, startedAt: 0, scrollTop: 0, pumpTimer: 0, frame: 0, scrub: null,
                       preview: null, previewId: "", previewPaused: false, lastTap: null,
                       stats: { started: 0, dropped: 0, done: 0, failed: 0, order: [] } }
        },
        outputsKey: null,
        //: The History dialog: its nodes, the one read of its list in flight,
        //: the Load in flight, how many entries it drew, and its Escape.
        prompts: { dom: null, read: null, loading: "", entries: 0, drawn: 0 },
        promptsKey: null,
        //: A flyout a toolbar button opened is the whole list: there is
        //: nothing behind it, so it shows no Back row and Escape closes it
        //: rather than stepping up a level that does not exist.
        menuStandalone: false,
        menuOutside: null,
        menuKey: null,
        queued: {},
        lastInstruction: "",
        capabilitiesAt: 0,
        capabilities: null,
        lastModel: "",
        pasteListener: null,
        outboxListener: null,
        outboxRefreshTimer: null,
        //: The one read of the queue route in flight, if any. Reads are
        //: coalesced: a second ask while one is out gets the same answer,
        //: because two identical questions to a server that is slow to
        //: answer the first are two held connections for one answer - and
        //: the browser has six to this origin in total. See askQueue.
        queueRead: null,
        toastTimer: null,
        //: The Escape listener that belongs to the full-window editor, held
        //: only while it is open.
        editorKey: null,
        //: When the grid was last re-drawn. A page that has just drawn is a
        //: page whose selection and sizes need re-applying.
        renderedAt: 0,
        //: When a Gradio round trip was last seen to land on this page. The
        //: menu state carries a nonce for exactly this, so a callback that
        //: happened to return the same values still proves the channel is
        //: alive. It is the one thing an HTTP request cannot tell us.
        gradioSeenAt: 0,
        //: The last thing reportTiles said, so an unchanged grid says it once.
        tileReport: "",
        //: The self-check that runs only while the connection notice is up.
        retryTimer: 0,
        retryDelay: 0,
        retryPending: false,
        retryVisibility: null,
        //: Whether a retry CYCLE is open, which is not the same as a timer
        //: being pending: an attempt in flight has no timer and must not let
        //: a second cycle start beside it. See retryConnection.
        retrying: false,
        //: What the menu has been told since the page was built, over this
        //: tab's own route rather than through a Gradio render.
        menuOverride: null,
        //: The gallery's 🖌️ button, taken over while the setting says WanGP:
        //: the one capture-phase listener, and how many presses it finished.
        galleryListener: null,
        takeovers: 0,
        //: What is wrong, if anything. Two different faults with two
        //: different sentences; see renderNotice.
        offline: { server: false, queue: false, stale: STALE_WITHOUT_THE_CHANNEL },
        //: The grid: the folder it shows, listed whole, its tiles only near
        //: the view and its thumbnails asked for in view first. One of these
        //: for both folders it can show - see "The grid" and "In view first".
        grid: {
            //: Which folder: "" for the storage folder, or the id of the
            //: archive shown in its place (see "Archives").
            view: "",
            //: Every picture, in the order asked: [key, name, bytes, version]
            //: and, for the storage folder, [..., width, height]. An
            //: archive's key is the second half of its reference; the
            //: storage folder's is the asset id itself. See tileId.
            items: [],
            //: key -> position in items.
            index: new Map(),
            sort: "",
            //: The storage folder's own: the library's generation as the
            //: index route said it (not the event spine's: an unrelated job
            //: must not make this page re-read its pictures), and whether a
            //: folder is chosen at all.
            revision: "",
            configured: true,
            busy: false,
            //: Which listing's answer is still the current one, the read in
            //: flight, and whether the library moved while it was.
            ticket: 0,
            reading: null,
            pending: false,
            //: The worked-out grid (columns, cell, gap, rows, height).
            layout: null,
            //: key -> tile, for the rows the document holds. A tile is kept
            //: for as long as its picture is listed and near the view - a
            //: listing that comes back moves it and tells it what changed,
            //: never builds it again - which is what keeps a decoded
            //: picture, the scroll position and a focused tile.
            rendered: new Map(),
            //: tile id -> { url, state, tries, v }: the thumbnails this page
            //: has drawn. By tile id, so the two folders never mix and going
            //: back to one finds its pictures still here.
            thumbs: new Map(),
            //: key -> { controller, timer, ... }: the requests out now.
            inflight: new Map(),
            scrolledAt: 0,
            //: The reader's place, kept for the grid's return from a hidden tab.
            scrollTop: 0,
            startedAt: 0,
            pumpTimer: 0,
            frame: 0,
            //: What the loader did, for the journal and the checks: how many
            //: thumbnails it asked for, dropped, got and gave up on, and the
            //: order it asked for the last few hundred in.
            stats: { started: 0, dropped: 0, done: 0, failed: 0, order: [] }
        },
        //: The Archives screen, and its Escape.
        archivesDom: null,
        archivesKey: null,
        //: The full-screen view of one picture, and the folder it steps through.
        viewer: null,
        //: The last tap on a tile, for the double tap. See isDoubleTap.
        lastTileTap: null
    };

    /* ------------------------------------------------------------------ */
    /* Small helpers                                                         */
    /* ------------------------------------------------------------------ */

    function app() {
        try {
            if (typeof gradioApp === "function") { return gradioApp() || document; }
        } catch (e) { /* fall through */ }
        return document;
    }

    function byId(id) { return app().getElementById ? app().getElementById(id) : document.getElementById(id); }

    function root() { return byId(ROOT_ID); }

    function textarea(id) {
        const host = byId(id);
        return host ? host.querySelector("textarea, input") : null;
    }

    function boxValue(id) {
        const target = textarea(id);
        return target ? String(target.value || "") : "";
    }

    /** Write a hidden Gradio textbox the way a user would, so the server sees it. */
    function sendInput(id, text) {
        const target = textarea(id);
        if (!target) { return false; }
        // Through the host's own accessor, not a plain assignment: see
        // window.minipaintWriteInput in javascript/main.js. A framework keeps
        // its own record of what an input holds, and an assignment leaves it
        // untouched - the write lands and the event never happens.
        if (typeof window.minipaintWriteInput === "function") {
            return window.minipaintWriteInput(target, text);
        }
        target.value = text;
        target.dispatchEvent(new Event("input", { bubbles: true }));
        target.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
    }

    /** Press a hidden Gradio button by its id. */
    function pressHidden(id) {
        const element = byId(id);
        if (!element) { return false; }
        const button = element.tagName === "BUTTON" ? element : element.querySelector("button");
        if (!button) { return false; }
        button.click();
        return true;
    }

    function menuState() {
        let state = {};
        try { state = JSON.parse(boxValue(BOXES.menuState) || "{}") || {}; } catch (e) { state = {}; }
        // What the tab's own routes have said since the page was built wins
        // over what the page was built with: a setting changed over HTTP is
        // saved whether or not a Gradio render ever comes back to confirm it.
        return S.menuOverride ? Object.assign({}, state, S.menuOverride) : state;
    }

    function note(message) {
        const api = window.minipaintWanGP;
        if (api && typeof api.note === "function") {
            try { api.note("clipboard: " + message); } catch (e) { /* never worth an exception */ }
        }
    }

    /** A short notice over the browser, gone by itself. */
    function toast(text, failure) {
        // Said inside a full-screen view while one is open: anything outside
        // it is under the full screen, where nobody can read it.
        const container = toastHost() || byId(BROWSER_ID) || root();
        if (!container) { return; }
        let element = Array.from(container.querySelectorAll(".minipaint-clip-toast")).find(function (one) {
            return one.parentElement === container;
        });
        if (!element) {
            element = document.createElement("div");
            element.className = "minipaint-clip-toast";
            element.setAttribute("role", "alert");
            container.appendChild(element);
        }
        const host = root();
        if (host) {
            for (const other of Array.from(host.querySelectorAll(".minipaint-clip-toast"))) {
                if (other !== element) { other.hidden = true; }
            }
        }
        if (S.toastTimer) { clearTimeout(S.toastTimer); S.toastTimer = null; }
        if (!text) { element.hidden = true; return; }
        element.textContent = text;
        element.classList.toggle("minipaint-clip-toast-failure", !!failure);
        element.hidden = false;
        S.toastTimer = setTimeout(function () { element.hidden = true; S.toastTimer = null; }, 4500);
    }

    /** The full-screen view a toast is said in, while one is open; else null. */
    function toastHost() {
        if (S.viewer && S.viewer.root && !S.viewer.root.hidden && S.viewer.root.isConnected) { return S.viewer.root; }
        if (S.outputs && S.outputs.stage && inFullscreen()) { return S.outputs.stage; }
        return null;
    }

    /**
     * The one standing line this tab has, and what it is allowed to say.
     *
     * "THIS PAGE HAS LOST ITS LIVE CONNECTION TO FORGE" IS RETIRED. It was
     * raised when a framework's event stream sulked, which on a machine
     * where Forge is running happens constantly and means almost nothing -
     * a tab that was backgrounded, a session the server forgot. A user was
     * being told the server had gone while the server was answering every
     * request the page made.
     *
     * Two things can now be true, and they get different sentences:
     *
     *   the server is not answering - an HTTP request to this extension's
     *   own routes failed. On localhost that means Forge has actually
     *   stopped, which is worth being told and which no design can hide;
     *   over a network it means the network is gone. Either way it is rare,
     *   true and actionable.
     *
     *   the framework's channel is down and the server is fine - everything
     *   that has moved off that channel keeps working, and the line SAYS
     *   WHICH parts have not. A page whose grid is live and whose composer
     *   is stale should say that, rather than claiming the whole tab is off.
     *
     * A toast is the wrong shape for either: it hides itself after a few
     * seconds and what it reports lasts until something changes.
     */
    function noticeText() {
        if (S.offline.server) {
            return "Forge is not answering. Nothing on this tab can be read or changed until it does. "
                + "Trying again by itself; this line goes when the server answers.";
        }
        return "The composer's live channel to Forge is down on this page. Browsing, paging, sorting, "
            + "selecting, sending and the queue list all still work - they do not use it. "
            + (S.offline.stale.length ? S.offline.stale.join(", ") + " will not update until it comes back. " : "")
            + "Trying again by itself; this line goes when the server answers.";
    }

    function renderNotice() {
        const container = byId(BROWSER_ID) || root();
        if (!container) { return; }
        let bar = container.querySelector(".minipaint-clip-offline");
        const show = S.offline.server || S.offline.queue;
        if (!show) {
            stopRetrying();
            if (bar) { bar.hidden = true; }
            return;
        }
        if (!bar) {
            bar = document.createElement("div");
            bar.className = "minipaint-clip-offline";
            bar.setAttribute("role", "status");
            const line = document.createElement("span");
            line.className = "minipaint-clip-offline-text";
            const button = document.createElement("button");
            button.type = "button";
            button.className = "minipaint-clip-offline-reconnect";
            button.textContent = "Check again";
            button.title = "Asks the server again, and clears this line if it answers.";
            // NEVER A RELOAD. This offered one, and on a Forge behind its own
            // TLS front end reloading took the whole WebUI page with it - the
            // session gone, for a line that is only ever advisory. A button
            // that can cost more than the problem it reports is not a repair.
            button.addEventListener("click", function () { checkConnection(); });
            bar.appendChild(line);
            bar.appendChild(button);
            container.insertBefore(bar, container.firstChild);
        }
        bar.dataset.reason = S.offline.server ? "server" : "queue";
        const line = bar.querySelector(".minipaint-clip-offline-text");
        if (line) { line.textContent = noticeText(); }
        bar.hidden = false;
        retryConnection();
    }

    /**
     * Forge itself did not answer an HTTP request to one of our own routes.
     *
     * This is the only failure that deserves to say the server is gone, and
     * it is the one the whole programme is built to make rare: every row
     * moved off the framework's channel is a row that now fails here, where
     * failure means something, instead of there, where it meant "a stream
     * closed".
     */
    function serverSilent(show, what) {
        const on = !!show;
        if (!on && !S.offline.server) { return; }
        const was = S.offline.server;
        S.offline.server = on;
        // Once per transition. A server that is down stays down, and a line
        // per retry is a log nobody reads looking for the one that matters.
        if (on && !was && what) { note("server: " + what + " could not be reached"); }
        renderNotice();
    }

    /**
     * The framework's channel is not delivering, and the server is fine.
     *
     * Kept while anything on this tab still rides it, and honest about
     * which: see ``STALE_WITHOUT_THE_CHANNEL``.
     */
    function connectionNotice(show) {
        S.offline.queue = !!show;
        renderNotice();
    }

    //: How long the page waits before trying the server again, and the
    //: ceiling it backs off to. It starts short because most of what breaks
    //: a round trip is brief, and backs off because a server that is down is
    //: down and a page that asks every five seconds for an hour is a page
    //: nobody should have to have open.
    const RETRY_FIRST_MS = 5000;
    const RETRY_LIMIT_MS = 60000;

    /**
     * Keep asking, so nobody has to press anything.
     *
     * The notice used to sit there until the user pressed Check again, which
     * is the page asking a person to do what it could do itself - and the
     * honest answer to "why can I not just have it back" was that nothing
     * was trying. Now something is: while the line is up, and only while it
     * is up, the page asks for the library again on a backing-off timer and
     * takes the line down the moment an answer arrives. The button is still
     * there for somebody who does not want to wait.
     *
     * Bounded on both sides. It runs only while the notice is showing - a
     * healthy page has no timer at all - and it does not fire while the tab
     * is in the background, where the reply would be throttled and the
     * attempt wasted; coming back on screen tries immediately, which is the
     * moment a person is most likely to be looking at it.
     */
    /** Whether the line is actually up, which is what the retry follows. */
    function noticeShowing() {
        const container = byId(BROWSER_ID) || root();
        const bar = container ? container.querySelector(".minipaint-clip-offline") : null;
        return !!(bar && !bar.hidden);
    }

    function retryConnection() {
        // ONE CYCLE AT A TIME, AND IT IS THE GUARD THAT MATTERS.
        //
        // Everything that notices the server is still silent asks for a
        // retry, and the failure a retry causes is itself one of those
        // things: the fetch fails, says so, the notice is re-rendered, and
        // the re-render asks for a retry. Guarded only by "is a timer
        // pending" - which the attempt has just zeroed - that armed a second
        // timer beside the one the attempt was about to arm, and reset the
        // backoff to five seconds while doing it. A server that stayed down
        // doubled its pending timers every round. A page asking for its
        // library hundreds of times a minute is the exact opposite of what
        // this is for, and "nothing polls" is a rule this was breaking.
        if (S.retrying) { return; }
        S.retrying = true;
        S.retryDelay = RETRY_FIRST_MS;
        armRetry();
        if (!S.retryVisibility) {
            S.retryVisibility = function () {
                if (document.visibilityState !== "visible" || !noticeShowing() || !S.retryPending) { return; }
                S.retryPending = false;
                S.retryDelay = RETRY_FIRST_MS;
                armRetry();
            };
            document.addEventListener("visibilitychange", S.retryVisibility);
        }
    }

    /** The one pending attempt. Replaces any other, never joins it. */
    function armRetry() {
        if (S.retryTimer) { clearTimeout(S.retryTimer); }
        S.retryTimer = setTimeout(retryAttempt, S.retryDelay);
    }

    /** Still nothing: wait longer, and keep waiting longer. */
    function retryAgain() {
        if (!noticeShowing()) { stopRetrying(); return; }
        S.retryDelay = Math.min(S.retryDelay * 2, RETRY_LIMIT_MS);
        armRetry();
    }

    function retryAttempt() {
        S.retryTimer = 0;
        if (!noticeShowing()) { stopRetrying(); return; }
        if (document.visibilityState === "hidden") {
            // Nothing is thrown away: coming back on screen re-arms it, and
            // the deadline was never going to be honoured here. The cycle
            // stays open, so nothing else arms a second one meanwhile.
            S.retryPending = true;
            return;
        }
        // A server that is not answering is asked over the transport this
        // tab actually uses: the listing of the folder on screen. The route
        // takes the line down itself when it answers, so there is nothing to
        // poll for here.
        if (S.offline.server) {
            fetchListing({ quiet: true }).then(function () {
                if (!S.offline.server) {
                    note("server: answered again after " + Math.round(S.retryDelay / 1000) + "s");
                    toast("Forge is answering again.");
                    return;
                }
                retryAgain();
            }, retryAgain);
            return;
        }
        const before = S.gradioSeenAt;
        pressHidden(PRESS.refresh);
        setTimeout(function () {
            if (!noticeShowing()) { stopRetrying(); return; }
            if (S.gradioSeenAt !== before) {
                S.queueDown = false;
                connectionNotice(false);
                toast("The connection is back.");
                note("connection: came back on its own after " + Math.round(S.retryDelay / 1000) + "s");
                return;
            }
            retryAgain();
        }, 3000);
    }

    function stopRetrying() {
        if (S.retryTimer) { clearTimeout(S.retryTimer); S.retryTimer = 0; }
        S.retryPending = false;
        S.retrying = false;
    }

    /**
     * Ask the server for something small, and clear the notice if it answers.
     *
     * A re-render of the grid is a whole Gradio round trip - the press goes
     * over the queue and the answer comes back through the same channel the
     * notice is about - so one arriving is the evidence the line is stale.
     */
    function checkConnection() {
        const before = S.gradioSeenAt;
        const armed = Date.now();
        // Always the plain HTTP question first: it is the one that decides
        // which of the two sentences the line should be showing at all.
        fetchListing({ quiet: true });
        const pressed = pressHidden(PRESS.refresh);
        let waited = 0;
        const timer = setInterval(function () {
            waited += 500;
            if (!noticeShowing()) { clearInterval(timer); return; }
            if (S.gradioSeenAt !== before) {
                clearInterval(timer);
                connectionNotice(false);
                toast("The connection is back.");
                note("connection: the server answered; the notice is cleared");
                return;
            }
            if (waited >= 8000) {
                clearInterval(timer);
                toast("Still no answer from the server. Sending works; the rest needs it back.", true);
                // The same three facts a silent send reports. This button is
                // the one thing a user presses when the notice is up, so it
                // is the cheapest place to collect them.
                const parts = ["the refresh button " + (pressed ? "was pressed" : "is not on this page")];
                try {
                    const journal = window.minipaintNetJournal;
                    parts.push(journal ? "the host's framework: " + journal.sentence(armed)
                                       : "this browser cannot report what left it");
                } catch (e) { /* the line simply does not carry it */ }
                try {
                    const root = window.minipaintHostRoot && window.minipaintHostRoot();
                    if (root && root.known && !root.ok) { parts.push(root.note); }
                } catch (e) { /* nor this one */ }
                note("connection: still nothing after 8s - " + parts.join("; "));
            }
        }, 500);
    }

    function tabVisible() {
        const panel = byId(TAB_PANEL_ID);
        if (!panel) { return false; }
        try { return getComputedStyle(panel).display !== "none"; } catch (e) { return true; }
    }

    /* ------------------------------------------------------------------ */
    /* Selection                                                             */
    /* ------------------------------------------------------------------ */

    function items() {
        const grid = byId(GRID_ID);
        return grid ? Array.from(grid.querySelectorAll(".minipaint-clip-item")) : [];
    }

    function select(assetId, quiet) {
        S.selected = assetId || "";
        for (const item of items()) {
            const on = !!S.selected && item.dataset.asset === S.selected;
            item.classList.toggle("minipaint-clip-selected", on);
            item.setAttribute("aria-selected", on ? "true" : "false");
        }
        // Everything that acts on the selected picture is dead without one.
        // Delete is in this list rather than beside it: it deletes on the
        // press, with nothing to confirm, so "nothing is selected" has to be
        // visible before the press rather than reported after it.
        for (const id of NEEDS_SELECTION()) {
            const host = byId(id);
            const button = host ? (host.tagName === "BUTTON" ? host : host.querySelector("button")) : null;
            // An archive is read-only: its pictures can be sent and put on a
            // card (as a copy in the storage folder), never deleted.
            if (button) { button.disabled = !S.selected || (id === PRESS.deleteNow && isArchiveRef(S.selected)); }
        }
        syncAuto();
        // The scrubber's mark follows the selection (drawMark).
        scheduleScrubber();
        if (!quiet) { sendInput(BOXES.selected, S.selected); }
    }

    /**
     * The grid was re-rendered: keep the selection, re-apply the size.
     *
     * A selection is made here and travels to the server as a Gradio event,
     * so the server only knows the ones the queue delivered. Every render
     * carries the server's own answer back, and this used to adopt it -
     * which means one render while the queue was not delivering took the
     * picture out from under the user. That is how a Send to menu came to
     * have every destination greyed out with a picture plainly selected on
     * the grid, and how a send already in flight lost the asset it was
     * about to fall back with.
     *
     * So the page keeps its own selection. The server's is adopted only
     * when this page has none of its own, and a selection is given up only
     * when the grid is listing pictures and the selected one is not among
     * them - never merely because a render came back empty.
     *
     * "Among them" is the LISTING, not the tiles in the document: only the
     * rows near the view are drawn, so a selected picture a thousand rows
     * away has no tile and is still the selection - the send path names a
     * picture by id, and the listing holds every id in the folder.
     */
    function afterRender() {
        const confirmed = boxValue(BOXES.selected);
        let keep = S.selected;
        if (keep && !listed(keep) && S.grid.items.length) { keep = ""; }
        if (!keep && listed(confirmed)) { keep = confirmed; }
        select(keep, true);
        S.renderedAt = Date.now();
        if (confirmed !== keep) { sendInput(BOXES.selected, keep); }
        applyPerRow();
        refreshBadges();
        // Once the pictures have had a frame to lay out: measured before
        // that, every tile is "off-centre" because nothing has been drawn.
        setTimeout(reportTiles, 400);
        scheduleFit();
        scheduleScrubber();
    }

    /** A Gradio round trip landed on this page, whatever it carried. */
    function menuStateChanged() {
        S.gradioSeenAt = Date.now();
        if (S.offline.queue) { connectionNotice(false); S.queueDown = false; }
    }

    /* -- pictures per row --------------------------------------------- */
    //
    // THE SLIDER COUNTS PICTURES, NOT PIXELS. It used to name a tile size in
    // steps of 8 px, and the columns were that size and never stretched, so
    // almost every size left a strip of empty grid at the right-hand end of
    // every row. Asked for: "slide based on number of images that can fit
    // one row without empty space". So the slider's value is how many
    // pictures a row holds, the columns are that many equal shares of the
    // row, and the tile size is worked out from the row: the width less the
    // gaps, shared out, less the tile's frame. Every row is filled to the
    // pixel at every count, and the picture keeps its shape inside its square
    // (object-fit: contain, PICTURE_GEOMETRY) - nothing is cut off and
    // nothing is stretched.
    //
    // The counts the slider offers are the ones whose tiles come out between
    // THUMB_MIN and THUMB_MAX at this width, and they move with the width. A
    // new session starts at the count nearest DEFAULT_THUMB, and follows the
    // width while it is still on that default; a count the slider chose is
    // this browser tab's (sessionStorage) and is kept through a resize,
    // within the counts the new width allows.
    //
    // The grid's own scroll bar is not drawn (the scrubber is the grid's
    // bar), so the width a row has does not change with what it holds, and
    // sizing the tiles can never take a scroll bar away and change the width
    // it was sized from.

    /** The width a row has, and the gap between its pictures. */
    function rowRoom(grid) {
        const style = getComputedStyle(grid);
        const gap = parseFloat(style.columnGap) || parseFloat(style.rowGap) || 8;
        const room = (grid.clientWidth || 0) - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0);
        return { room: room, gap: gap };
    }

    /** The counts a row of this width may hold: tiles from THUMB_MAX down to THUMB_MIN. */
    function perRowRange(room, gap) {
        const fewest = Math.max(1, Math.ceil((room + gap) / (THUMB_MAX + TILE_FRAME + gap) - 1e-9));
        const most = Math.max(fewest, Math.floor((room + gap) / (THUMB_MIN + TILE_FRAME + gap) + 1e-9));
        return { min: fewest, max: most };
    }

    /** The picture's square when `count` tiles share the row exactly. */
    function thumbFor(room, gap, count) {
        return Math.max(1, (room - (count - 1) * gap) / count - TILE_FRAME);
    }

    function clampCount(count, range) {
        return Math.min(range.max, Math.max(range.min, Math.round(Number(count) || 0)));
    }

    function sessionPerRow() {
        try {
            const kept = Number(window.sessionStorage.getItem(PER_ROW_KEY));
            return kept >= 1 ? Math.round(kept) : 0;
        } catch (e) {
            return 0;
        }
    }

    function keepPerRow(count) {
        try { window.sessionStorage.setItem(PER_ROW_KEY, String(count)); } catch (e) { /* this tab only, then */ }
    }

    function thumbSlider() {
        const host = byId("minipaint_clipboard_thumb");
        return {
            range: host ? host.querySelector("input[type=range]") : null,
            number: host ? host.querySelector("input[type=number]") : null
        };
    }

    /**
     * Show the count and the counts there are on the slider.
     *
     * The framework's slider keeps its value in its own state, which follows
     * the range input's `input` event, and draws its filled track from the
     * input's own min and max - so the limits are written on the inputs and
     * a changed value is handed over as an input event. That event comes
     * back as the slider's change, carrying the count that is already drawn,
     * which setPerRow takes for the echo it is.
     */
    function syncSlider(count, range) {
        const slider = thumbSlider();
        for (const input of [slider.range, slider.number]) {
            if (!input) { continue; }
            if (input.min !== String(range.min)) { input.min = String(range.min); }
            if (input.max !== String(range.max)) { input.max = String(range.max); }
            if (input.step !== "1") { input.step = "1"; }
            input.title = count + " picture" + (count === 1 ? "" : "s") + " per row";
        }
        const input = slider.range;
        if (!input) { return; }
        if (Number(input.value) !== count) {
            const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value");
            if (setter && setter.set) { setter.set.call(input, String(count)); } else { input.value = String(count); }
            input.dispatchEvent(new Event("input", { bubbles: true }));
        }
        // The filled part of the track, as the framework draws it, for limits
        // it did not set itself.
        const span = range.max - range.min;
        input.style.backgroundSize = (span > 0 ? ((count - range.min) / span) * 100 : 100) + "% 100%";
        if (slider.number && Number(slider.number.value) !== count) { slider.number.value = String(count); }
    }

    /**
     * Fill the row: the count asked for (or the session's, or the default),
     * held to what this width allows, and the tile size it makes.
     *
     * On the grid itself, not on the Gradio block around it. Gradio renders
     * an HTML component's elem_classes onto both the outer block and the
     * inner "prose" div, so the stylesheet's default matched twice and the
     * inner match re-declared the variable - which meant a value written to
     * the outer element was shadowed before it ever reached the grid, and
     * the slider moved nothing. The grid is the element that reads the
     * variables, so it is the element that gets written.
     */
    function applyPerRow(wanted) {
        if (wanted) { S.perRowWanted = Math.max(1, Math.round(Number(wanted) || 1)); }
        if (!S.perRowWanted) { S.perRowWanted = sessionPerRow(); }
        const host = byId(GRID_ID);
        const grid = (host && host.querySelector(".minipaint-clip-grid"))
            || app().querySelector(".minipaint-clip-grid");
        if (!grid) { return false; }
        const measured = rowRoom(grid);
        // Hidden with its tab, the grid has no width: it keeps the size it
        // had, and the grid's resize observer sizes it again on its return.
        if (!(measured.room > 0)) {
            if (!S.thumb) { S.thumb = DEFAULT_THUMB; }
            return false;
        }
        const range = perRowRange(measured.room, measured.gap);
        const count = S.perRowWanted
            ? clampCount(S.perRowWanted, range)
            : clampCount((measured.room + measured.gap) / (DEFAULT_THUMB + TILE_FRAME + measured.gap), range);
        const thumb = thumbFor(measured.room, measured.gap, count);
        S.thumb = thumb;
        S.perRow = count;
        S.perRowRange = range;
        // Marked important like the rest of the grid's geometry (see pin),
        // so the two variables every track and ceiling below is measured
        // from cannot be restated by a stylesheet either.
        const size = (Math.round(thumb * 100) / 100) + "px";
        let moved = false;
        if (grid.style.getPropertyValue("--minipaint-clip-thumb") !== size) {
            grid.style.setProperty("--minipaint-clip-thumb", size, "important");
            moved = true;
        }
        if (grid.style.getPropertyValue("--minipaint-clip-cols") !== String(count)) {
            grid.style.setProperty("--minipaint-clip-cols", String(count), "important");
            moved = true;
        }
        grid.dataset.perRow = String(count);
        // The full-screen button, on every tile, sized to the tile.
        const expand = expandSize(thumb);
        for (const name of Object.keys(expand)) {
            const value = expand[name] + "px";
            if (grid.style.getPropertyValue(name) !== value) { grid.style.setProperty(name, value, "important"); }
        }
        syncSlider(count, range);
        // A new share of the row is a new place for every tile.
        if (moved) { onGridResize(); scheduleScrubber(); }
        return moved;
    }

    /**
     * The slider moved: that many pictures per row, now, and for the rest
     * of this browser tab's session. Nothing is saved on the host.
     */
    function setPerRow(count) {
        const wanted = Math.round(Number(count) || 0);
        if (!(wanted >= 1)) { return; }
        // The slider's change for the count just drawn: the echo of
        // syncSlider's own event, or a press that changed nothing.
        if (wanted === S.perRow) { return; }
        S.perRowWanted = wanted;
        keepPerRow(wanted);
        applyPerRow(wanted);
        // Held to the width's counts: what is drawn is what is kept.
        if (S.perRow && S.perRow !== wanted) { S.perRowWanted = S.perRow; keepPerRow(S.perRow); }
    }

    //: The three places the gallery's 🖌️ button can send, in the menu's
    //: order, for a page whose menu state predates the third.
    const INTERCEPTS = [["minipaint", "Mini Paint"], ["clipboard", "Clipboard"], ["wangp", "WanGP"]];

    function interceptTarget() {
        const state = menuState();
        if (typeof state.intercept_target === "string" && state.intercept_target) { return state.intercept_target; }
        return state.intercept ? "clipboard" : "minipaint";
    }

    /**
     * The gallery's 🖌️ button: to Mini Paint, into Clipboard, or a WanGP
     * request. Saved over the tab's own route first, then written to the
     * hidden box so a live Gradio re-renders the menu state; the answer
     * is the status line's, and nothing waits on the box.
     */
    function setIntercept(target) {
        const wanted = String(target || "");
        if (!INTERCEPTS.some(function (pair) { return pair[0] === wanted; })) { return Promise.resolve(false); }
        return postSettings({ intercept_target: wanted }).then(function (answer) {
            setStatus((answer && answer.status) || "");
            sendInput(BOXES.intercept, wanted + ":" + Date.now());
            note("the gallery's send button now goes to " + wanted);
            return true;
        }, function () {
            setStatus("That setting could not be saved.");
            return false;
        });
    }

    /** The older two-way switch, for anything that still calls it. */
    function toggleIntercept() {
        return setIntercept(interceptTarget() === "clipboard" ? "minipaint" : "clipboard");
    }

    //: Where Auto puts a picture: the roles the menu's Auto Options section
    //: offers, in its order, for a page whose menu state predates them, and
    //: the two it starts with (config.DEFAULT_AUTO_ROLES on the server).
    const AUTOS = [["first_frame", "First Frame"], ["last_frame", "Last Frame"], ["reference", "Reference"]];
    const DEFAULT_AUTO = ["first_frame", "reference"];

    function autoChoices() {
        const state = menuState();
        return Array.isArray(state.autos) && state.autos.length ? state.autos : AUTOS;
    }

    /** Auto's roles as the host keeps them, in the menu's order. */
    function autoRoles() {
        const state = menuState();
        const chosen = Array.isArray(state.auto_roles) ? state.auto_roles : [];
        const kept = autoChoices().map(function (pair) { return pair[0]; })
            .filter(function (role) { return chosen.indexOf(role) !== -1; });
        return kept.length ? kept : DEFAULT_AUTO.slice();
    }

    /** Some of those roles as words: "First Frame and Reference". */
    function autoWords(roles) {
        const labels = autoChoices().filter(function (pair) { return roles.indexOf(pair[0]) !== -1; })
            .map(function (pair) { return pair[1]; });
        if (labels.length < 2) { return labels[0] || "no role"; }
        return labels.slice(0, -1).join(", ") + " and " + labels[labels.length - 1];
    }

    /** The toolbar's Auto says, as its tooltip, where it puts the picture. */
    function syncAuto() {
        const host = byId(AUTO_ID);
        const button = host ? (host.tagName === "BUTTON" ? host : host.querySelector("button")) : null;
        if (!button) { return; }
        const title = "Send the selected picture to WanGP as " + autoWords(autoRoles()) + " (Menu → Auto Options)";
        if (button.title !== title) { button.title = title; }
    }

    //: Where every WanGP job's settings come from: the two choices the menu's
    //: WanGP Settings section offers, for a page whose menu state predates
    //: them, and the one it starts with (config.DEFAULT_WANGP_SETTINGS).
    const WANGP_SETTINGS = [["in_view", "What the WanGP tab shows"], ["saved", "WanGP's saved settings, or the defaults"]];
    const DEFAULT_WANGP_SETTINGS = "in_view";

    function wangpChoices() {
        const state = menuState();
        return Array.isArray(state.wangp_settings_choices) && state.wangp_settings_choices.length
            ? state.wangp_settings_choices : WANGP_SETTINGS;
    }

    /** Where WanGP jobs' settings come from, as the host keeps it. */
    function wangpSettings() {
        const chosen = String(menuState().wangp_settings || "");
        return wangpChoices().some(function (pair) { return pair[0] === chosen; }) ? chosen : DEFAULT_WANGP_SETTINGS;
    }

    /**
     * WanGP Settings chosen: saved over the tab's own route, said on the
     * status line and as a notice where the press was, and the page told at
     * once - one bounded snapshot of the public API's, which hands the WanGP
     * tab the server's new answer - so it stops saving WanGP's form when
     * nothing reads it any more, and starts again, with one save at once,
     * when something does.
     */
    function setWangpSettings(mode) {
        const wanted = String(mode || "");
        if (!wangpChoices().some(function (pair) { return pair[0] === wanted; })) { return Promise.resolve(false); }
        return postSettings({ wangp_settings: wanted }).then(function (answer) {
            const said = (answer && answer.status) || "";
            setStatus(said);
            if (said) { toast(said); }
            note("WanGP jobs' settings now come from " + wangpSettings());
            const api = window.minipaintInterop;
            if (api && api.wangp && typeof api.wangp.sync === "function") {
                try { api.wangp.sync(); } catch (e) { /* the next snapshot says */ }
            }
            return true;
        }, function () {
            setStatus("That setting could not be saved.");
            return false;
        });
    }

    /**
     * One of Auto Options' roles pressed: on if it was off, off if it was on.
     * Saved over the tab's own route as the whole list the menu now means,
     * so a press that arrives twice lands once. The section stays open and
     * is drawn again from the answer, so several can be ticked in a row; a
     * list with no role is the server's to refuse, with its sentence.
     */
    function toggleAuto(role) {
        const wanted = String(role || "");
        if (!autoChoices().some(function (pair) { return pair[0] === wanted; })) { return Promise.resolve(false); }
        const current = autoRoles();
        const next = current.indexOf(wanted) !== -1
            ? current.filter(function (one) { return one !== wanted; })
            : current.concat([wanted]);
        return postSettings({ auto_roles: next }).then(function (answer) {
            setStatus((answer && answer.status) || "");
            note("Auto now sends the picture as " + autoRoles().join(", "));
            syncAuto();
            if (S.menu && !S.menu.hidden && S.menuSection === "auto") { renderMenu("auto"); }
            return true;
        }, function () {
            setStatus("That setting could not be saved.");
            return false;
        });
    }

    /**
     * Say so when a thumbnail is not drawn in the middle of its tile.
     *
     * WHAT IS MEASURED, AND WHY IT IS NOT THE OBVIOUS THING. The <img> is
     * the full width of its box, so the element's own middle is the tile's
     * middle whatever the picture inside it does - measuring the element
     * reports zero on a grid that is visibly wrong, which is how this was
     * fixed twice and reported a third time. object-fit decides where the
     * pixels go inside that element, so the drawn rectangle is worked out
     * here the way the browser works it out, and that is what is judged.
     *
     * This grid lives on a page carrying Forge's stylesheet, a theme and
     * every other installed extension, any of which can say !important about
     * an image. The rules here are written to survive that; when they do not,
     * this is the line that says so, with the number and the declaration that
     * won - which is the difference between fixing it and guessing again.
     */
    function reportTiles() {
        const tiles = items();
        if (!tiles.length) { return; }
        // The cell every tile is meant to be: the column and row tracks are
        // measured from the same variable, and a column is narrower only in
        // a panel too narrow for one whole tile.
        const grid = gridElement();
        const gridStyle = grid ? getComputedStyle(grid) : null;
        const thumb = gridStyle ? parseFloat(gridStyle.getPropertyValue("--minipaint-clip-thumb")) : 0;
        const room = grid ? grid.clientWidth - parseFloat(gridStyle.paddingLeft) - parseFloat(gridStyle.paddingRight) : 0;
        const cellWidth = thumb > 0 ? Math.min(thumb + TILE_FRAME, room > 0 ? room : Infinity) : 0;
        const cellHeight = thumb > 0 ? thumb + TILE_CAPTION : 0;
        const misfit = [];
        const adrift = [];
        for (const tile of tiles.slice(0, 24)) {
            const tileBox = tile.getBoundingClientRect();
            const tileStyle = getComputedStyle(tile);
            // A tile that is not the size of its cell. This is the fault the
            // pictures were centred three times for: the tile's own box was
            // wider than its column, and nothing measured the box.
            if (tileBox.width && tileBox.height && cellWidth
                && (Math.abs(tileBox.width - cellWidth) > 1 || Math.abs(tileBox.height - cellHeight) > 1)) {
                misfit.push({ width: Math.round(tileBox.width), height: Math.round(tileBox.height),
                              display: tileStyle.display, minWidth: tileStyle.minWidth, boxWidth: tileStyle.width });
            }
            const picture = tile.querySelector("img");
            if (!picture || !picture.complete || !picture.naturalWidth || !picture.naturalHeight) { continue; }
            const box = picture.getBoundingClientRect();
            if (!box.width || !box.height) { continue; }
            const style = getComputedStyle(picture);
            const left = tileBox.left + parseFloat(tileStyle.borderLeftWidth) + parseFloat(tileStyle.paddingLeft);
            const right = tileBox.right - parseFloat(tileStyle.borderRightWidth) - parseFloat(tileStyle.paddingRight);
            const fits = style.objectFit === "contain" || style.objectFit === "scale-down";
            const scale = fits ? Math.min(box.width / picture.naturalWidth, box.height / picture.naturalHeight) : 0;
            const drawn = scale ? picture.naturalWidth * scale : box.width;
            const position = String(style.objectPosition || "50% 50%").split(/\s+/);
            const fraction = position[0] && position[0].indexOf("%") > 0 ? parseFloat(position[0]) / 100 : 0.5;
            const offset = Math.round(box.left + (box.width - drawn) * (isNaN(fraction) ? 0.5 : fraction)
                                      + drawn / 2 - (left + right) / 2);
            if (Math.abs(offset) > 1) {
                adrift.push({ offset: offset, fit: style.objectFit, at: style.objectPosition,
                              width: style.width, margins: style.marginLeft + "/" + style.marginRight });
            }
        }
        if (!adrift.length && !misfit.length) { S.tileReport = ""; return; }
        const parts = [];
        if (misfit.length) {
            const first = misfit[0];
            parts.push(misfit.length + " of " + tiles.length + " tile(s) not the size of their cell, first "
                + first.width + "x" + first.height + " for " + Math.round(cellWidth) + "x" + Math.round(cellHeight)
                + " (display " + first.display + ", width " + first.boxWidth + ", min-width " + first.minWidth + ")");
        }
        if (adrift.length) {
            const worst = adrift.reduce(function (a, b) { return Math.abs(b.offset) > Math.abs(a.offset) ? b : a; });
            parts.push(adrift.length + " of " + tiles.length + " thumbnail(s) drawn off-centre, worst "
                + worst.offset + "px (object-fit " + worst.fit + ", object-position " + worst.at
                + ", width " + worst.width + ", margins " + worst.margins + ")");
        }
        const line = "grid: " + parts.join("; ");
        // Once per situation. A render that changes nothing must not add a
        // line, or a grid the user scrolls fills the log with one sentence.
        if (line === S.tileReport) { return; }
        S.tileReport = line;
        note(line);
    }

    /* ------------------------------------------------------------------ */
    /* The grid: the folder on screen, listed whole, and the patching        */
    /* ------------------------------------------------------------------ */

    /**
     * WHY THE BROWSER DRAWS THIS NOW.
     *
     * The grid used to be markup the server rendered and a Gradio event
     * delivered: 571 bytes a tile, 279 KiB at five hundred pictures, over a
     * transport that dies when the tab is backgrounded, when a session is
     * forgotten and when Forge restarts. The same index as JSON arrays is a
     * few dozen bytes a picture, and it comes over the plain HTTP that has
     * kept working through every failure this tab has had.
     *
     * The division is the one the whole programme follows: the server owns
     * truth - what exists, in what order - and the browser owns drawing -
     * what a tile looks like and which tiles are on screen. The browser
     * never holds an opinion the server cannot overrule, and an event is
     * advisory: it says the library moved, never what it moved to, so a page
     * that sees one re-asks and patches from the answer. There are no deltas
     * to get wrong and no way for a missed event to leave a page quietly
     * incorrect.
     *
     * NOT PAGES. The storage folder was paged, sixty at a time with a row of
     * Back, the page and Next under it, while an archive was listed whole
     * and drawn only where it was looked at. Asked for: "the clipboard
     * storage thumbnail gallery still works by pages, but i prefer the way
     * archive loads, which is not pages, but only rendering thumbnails in
     * view and cache. Let's make the storage option work like that." So
     * both folders are one listing, read whole in one answer, and one
     * renderer and one loader draw it (see "In view first"); what differs is
     * where the listing and a thumbnail are asked for, what a tile is named
     * by, and whether its pictures may be renamed and deleted.
     */
    const LIBRARY_ROUTE = "/minipaint-clipboard/library";
    const SETTINGS_ROUTE = "/minipaint-clipboard/settings";
    //: One re-fetch when the revision moved between asking and drawing. One,
    //: because the second answer is authoritative and a third would be a
    //: poll wearing a different hat.
    const LIBRARY_RETRY_MS = 250;
    //: One listing of a folder of tens of thousands - an archive on a slow
    //: disk, or a storage folder whose new files are read for the first time.
    const LISTING_TIMEOUT_MS = 60000;

    function imageUrl(id, version) {
        return "/minipaint-clipboard/image/" + encodeURIComponent(id) + "?thumb=1"
            + (version ? "&v=" + encodeURIComponent(version) : "");
    }

    function sizeText(item) {
        const bytes = Number(item.bytes || 0);
        const human = bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + " MB"
            : bytes >= 1024 ? Math.round(bytes / 1024) + " KB" : bytes + " B";
        // An archive's listing has no dimensions: nothing is opened to list it.
        return (item.w && item.h ? item.w + " × " + item.h + " · " : "") + human;
    }

    /**
     * WHY THE GEOMETRY IS WRITTEN INLINE, WITH !important.
     *
     * The stylesheet says everything below already, scoped to the tab's
     * root, and it was not enough. This grid is drawn into somebody else's
     * page - Forge's own stylesheet, its theme and every other extension's
     * - and a theme is free to say !important about an element type. The
     * Lobe theme does: `button { min-width: fit-content !important }`, about
     * every button on the page, and a tile is a button. That one declaration
     * beat the tile's `min-width: 0`, made every tile as wide as its own
     * one-line caption, and each ran out of its cell under the next one:
     * a picture centred in a box two columns wide, a selection border the
     * width of two tiles. Three earlier fixes had centred the picture inside
     * the tile, and none of them could reach the tile's own box.
     *
     * An inline declaration marked important is the strongest thing in the
     * cascade: no stylesheet on the page, whatever its specificity and
     * whatever it says, can override it. So the script that builds the grid
     * and its tiles states their geometry here - sizes, placement, the box
     * model, the fit of the picture, the shape of the caption - and the
     * stylesheet keeps what it has always kept: colours, radii, the hover
     * and selection borders, the missing-picture mark. Nothing here names a
     * colour; test_clipboard_ui.py holds that line.
     *
     * The thumbnail size and the pictures per row stay the two variables
     * the slider writes onto the grid (applyPerRow); every other length
     * below is a number this file owns. reportTiles says so, with the values that won, if a tile is
     * ever not the size of its cell again.
     */
    function pin(element, declarations) {
        for (const property in declarations) {
            if (Object.prototype.hasOwnProperty.call(declarations, property)) {
                element.style.setProperty(property, declarations[property], "important");
            }
        }
    }

    //: The mount: the grid, and what the scrubber is placed against.
    const MOUNT_GEOMETRY = {
        "position": "relative",
        "display": "flex",
        "flex-direction": "column",
        "gap": "var(--minipaint-clip-gap, 8px)",
        "box-sizing": "border-box",
        "width": "auto",
        "min-width": "0",
        "max-width": "100%"
    };

    //: The grid: a scroll box holding one track as tall as every row of the
    //: listing, whose tiles the script places itself (layoutGrid) - as many
    //: equal columns as the slider counts, sharing the row to the pixel, and
    //: rows of the tile size worked out from that share plus the caption
    //: (applyPerRow). So a column is exactly the tile, its square exactly the
    //: picture's box, every cell is identical before any picture has loaded,
    //: and the place of tile ten thousand is a multiplication. Its gap and
    //: padding are the numbers the layout reads back. No scroll bar of its
    //: own: the scrubber is the grid's bar, and a bar that came and went
    //: would change the width the row was shared out from.
    const GRID_GEOMETRY = {
        "display": "block",
        "gap": "var(--minipaint-clip-gap, 8px)",
        "padding": "var(--minipaint-clip-gap, 8px)",
        "margin": "0",
        "box-sizing": "border-box",
        "align-self": "stretch",
        "width": "auto",
        "min-width": "0",
        "max-width": "100%",
        "overflow-x": "hidden",
        "overflow-y": "auto",
        "scrollbar-width": "none"
    };

    //: The track: the whole listing's height, so the scroll box and the
    //: scrubber know how far there is to go while only the rows near the
    //: view are in it. What every tile is placed against.
    const TRACK_GEOMETRY = {
        "display": "block",
        "position": "relative",
        "box-sizing": "border-box",
        "width": "100%",
        "min-width": "0",
        "max-width": "100%",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "overflow": "visible"
    };

    //: The tile is the boundary: exactly its cell (placeTile states the
    //: cell), and nothing it holds is drawn outside it. It centres what it
    //: holds; the two full-width children opt back out below.
    const TILE_GEOMETRY = {
        "display": "flex",
        "flex-direction": "column",
        "flex-wrap": "nowrap",
        "align-items": "center",
        "justify-content": "flex-start",
        "gap": "4px",
        "box-sizing": "border-box",
        "min-width": "0",
        "max-width": "100%",
        "min-height": "0",
        "max-height": "none",
        "margin": "0",
        "padding": "4px",
        "border-width": "2px",
        "border-style": "solid",
        "overflow": "hidden",
        "float": "none",
        "transform": "none",
        "aspect-ratio": "auto",
        //: A double tap is the tile's own (PNG Info), never the browser's zoom.
        "touch-action": "manipulation",
        //: Placed in its row and column by placeTile, which states its left,
        //: top, width and height; it is also what the full-screen button in
        //: its corner is placed against.
        "position": "absolute"
    };

    //: The full-screen button: a small square in the tile's top right corner,
    //: over the picture, on every tile. Its size, inset and padding are the
    //: grid's three variables (expandSize writes them, marked important like
    //: the thumb's), so a slider that makes the tiles small makes it small.
    //: Its display is the stylesheet's, the one thing not here.
    const EXPAND_GEOMETRY = {
        "position": "absolute",
        "top": "var(--minipaint-clip-expand-inset, 6px)",
        "right": "var(--minipaint-clip-expand-inset, 6px)",
        "left": "auto",
        "bottom": "auto",
        "box-sizing": "border-box",
        "width": "var(--minipaint-clip-expand-size, 26px)",
        "height": "var(--minipaint-clip-expand-size, 26px)",
        "min-width": "0",
        "min-height": "0",
        "margin": "0",
        "padding": "var(--minipaint-clip-expand-pad, 4px)",
        "border-width": "1px",
        "border-style": "solid",
        "align-items": "center",
        "justify-content": "center",
        "z-index": "1"
    };

    //: The square takes the room the caption leaves. Its height is what the
    //: picture's height: 100% resolves against, so it has to be definite:
    //: flex, inside a tile whose height the row has fixed.
    const THUMB_GEOMETRY = {
        "display": "flex",
        "align-items": "center",
        "justify-content": "center",
        "flex": "1 1 auto",
        "align-self": "stretch",
        "box-sizing": "border-box",
        "width": "100%",
        "min-width": "0",
        "max-width": "100%",
        "min-height": "0",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "overflow": "hidden",
        "text-align": "center",
        "float": "none",
        "aspect-ratio": "auto"
    };

    //: The picture fills the square and is placed in it by object-fit alone,
    //: with a second ceiling stated in pixels for a square that has no
    //: height to give. A margin from anywhere cannot push it to one side,
    //: because there is no free space for a margin to take.
    const PICTURE_GEOMETRY = {
        "display": "block",
        "box-sizing": "border-box",
        "flex": "0 1 auto",
        "align-self": "center",
        "width": "100%",
        "min-width": "0",
        "max-width": "100%",
        "height": "100%",
        "min-height": "0",
        "max-height": "var(--minipaint-clip-thumb)",
        "object-fit": "contain",
        "object-position": "50% 50%",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "position": "static",
        "float": "none",
        "transform": "none",
        "aspect-ratio": "auto"
    };

    //: The caption is the tile's width, not its own: one line, clipped with
    //: an ellipsis. Its type size is stated because the row's height was
    //: worked out from it; a theme's larger button text would otherwise take
    //: the difference out of the square.
    const NAME_GEOMETRY = {
        "display": "block",
        "flex": "0 0 auto",
        "align-self": "stretch",
        "box-sizing": "border-box",
        "width": "100%",
        "min-width": "0",
        "max-width": "100%",
        "height": "auto",
        "max-height": "none",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "font-size": "12px",
        "line-height": "1.3",
        "white-space": "nowrap",
        "overflow": "hidden",
        "text-overflow": "ellipsis",
        "text-align": "left"
    };

    /** Where the browser draws, inside the block the server used to fill. */
    function gridMount() {
        const host = byId(GRID_ID);
        if (!host) { return null; }
        let mount = host.querySelector(".minipaint-clip-mount");
        if (mount) { return mount; }
        mount = document.createElement("div");
        mount.className = "minipaint-clip-mount";
        pin(mount, MOUNT_GEOMETRY);
        const grid = document.createElement("div");
        grid.className = "minipaint-clip-grid";
        grid.setAttribute("role", "listbox");
        grid.setAttribute("aria-label", "Clipboard images");
        grid.setAttribute("tabindex", "0");
        grid.dataset.count = "0";
        pin(grid, GRID_GEOMETRY);
        const track = document.createElement("div");
        track.className = "minipaint-clip-track";
        pin(track, TRACK_GEOMETRY);
        pin(track, { "height": "0px" });
        grid.appendChild(track);
        mount.appendChild(grid);
        host.appendChild(mount);
        // The row the slider counts, on the grid before its first tile: the
        // tiles are placed from it, and a page whose stylesheet never
        // arrived would otherwise have nothing to place them from.
        applyPerRow();
        watchGrid(grid);
        return mount;
    }

    /**
     * The grid's own size and scroll, watched: a new width is a new share of
     * the row, a new height a new view for the rows and the scrubber, and a
     * scroll the rows drawn and the thumbnails asked for again.
     *
     * Only read here. Nothing this writes can change the grid's own box -
     * its height is the fit's (fitTab) and its width the column's - so the
     * observer cannot feed itself: the tiles inside move, the box does not.
     */
    function watchGrid(grid) {
        if (S.gridWatched === grid) { return; }
        S.gridWatched = grid;
        grid.addEventListener("scroll", onGridScroll, { passive: true });
        if (typeof ResizeObserver !== "function") { return; }
        if (S.gridObserver) { S.gridObserver.disconnect(); }
        S.gridObserver = new ResizeObserver(function () {
            // A row shared out anew places every tile itself; a new height
            // with the same row is a new view to fill.
            if (!applyPerRow()) { onGridResize(); }
            drawScrubber();
        });
        S.gridObserver.observe(grid);
    }

    function gridElement() {
        const mount = gridMount();
        return mount ? mount.querySelector(".minipaint-clip-grid") : null;
    }

    function gridTrack() {
        const grid = gridElement();
        return grid ? grid.querySelector(".minipaint-clip-track") : null;
    }

    /* ------------------------------------------------------------------ */
    /* Filling the window                                                   */
    /* ------------------------------------------------------------------ */
    //
    // The grid used to be capped at 70vh by the stylesheet and the composer
    // was as tall as its content, so on a tall window both columns stopped
    // two thirds of the way down and left the rest of it empty - more so in
    // focus mode, where the window is all the tab has.
    //
    // So both are fitted to the window, by measuring rather than by a
    // percentage: a percentage height inside a Gradio container resolves to
    // auto (see CLAUDE.md), and the one number that is right is "from here
    // to the bottom of the window, less what has to fit under it". The grid
    // gets that as its height; the Prompt box gets whatever the composer
    // leaves over, as a minimum height - its own height is Gradio's, which
    // grows it with what is typed, and a minimum is the one thing Gradio's
    // autosizing never writes.
    //
    // It is measured as though the page were scrolled to the top, so a fit
    // taken half way down the page is the fit the top would get. It observes
    // only boxes it never resizes - the rows above and below the grid, and
    // the composer's other blocks - and writes only when a number changed,
    // which is what keeps it out of the loop the WanGP frame once fell into.
    //
    // THE COMPOSER IS A WINDOW, NOT A PAGE. Its queue grows with every
    // request, and a Prompt box at its floor cannot give back more than it
    // had, so a long enough queue made the column taller than the window and
    // the whole page scrolled to reach the bottom of it - the grid, the
    // toolbar and the tab bar going with it. Asked for: "the entire clipboard
    // tab to fit, and if scrolling happens, the column should be windowed so
    // it scrolls and the entire page does not". So the composer is held to
    // the same bottom as the browser column (a measured max-height, pinned
    // like the grid's) and scrolls inside itself; what it holds beyond that
    // is read as its overflow and taken out of the Prompt box first, down to
    // the box's floor. Its two full-window views are `position: fixed`, so
    // the column's scroll box does not clip them.
    //
    // Stacked on a narrow window, the composer is under the grid rather than
    // beside it, and "to the bottom of the window" would mean a grid that
    // pushed the composer off the screen: the grid keeps the old cap, the
    // Prompt box its own size, and the composer is the page's to scroll to,
    // as it always was - a column under another one has no window of its own
    // to fit, and a scroller inside a page a finger scrolls takes the swipe.

    //: The least the grid is given, whatever the window. Below it the page
    //: scrolls, as it always did. The composer's window has the same floor.
    const FIT_FLOOR = 240;
    //: The Prompt box's own floor, the stylesheet's `min-height`.
    const PROMPT_FLOOR = 96;
    //: Breathing room under both columns.
    const FIT_GAP = 12;
    //: The share of the window the grid keeps when the columns are stacked.
    const STACKED_SHARE = 0.7;
    //: What makes the composer a window, pinned while it is beside the
    //: browser. `contain` keeps a scroll that reaches the column's end from
    //: carrying on into the page; the stable gutter keeps a scrollbar that
    //: comes and goes from narrowing the column under the reader, which
    //: would also rewrap it and move every number the fit just read. And
    //: `nowrap`, because Gradio gives every column in a row `flex-wrap:
    //: wrap` (its rule for a row's children), and a wrapping column given a
    //: height does not scroll what it cannot hold - it starts a second
    //: column of blocks beside the first, out of sight to the right.
    const COMPOSER_WINDOW = {
        "flex-wrap": "nowrap",
        "overflow-y": "auto",
        "overscroll-behavior": "contain",
        "scrollbar-gutter": "stable"
    };
    //: Less than this past the window is a rounding, not a queue.
    const OVERFLOW_SLACK = 1;

    /** How far everything above this node has been scrolled. */
    function scrolledAbove(node) {
        let total = window.scrollY || window.pageYOffset || 0;
        for (let walk = node.parentElement; walk && walk !== document.documentElement; walk = walk.parentElement) {
            total += walk.scrollTop || 0;
        }
        return total;
    }

    function promptBox() {
        const host = byId(PROMPT_ID);
        return host ? host.querySelector("textarea") : null;
    }

    /** Write a pixel size, pinned, only if it is not already that. */
    function writeSize(node, properties, value) {
        const text = value === null ? "" : Math.round(value) + "px";
        let changed = false;
        for (const property of properties) {
            if (node.style.getPropertyValue(property) === text) { continue; }
            changed = true;
            if (text) { node.style.setProperty(property, text, "important"); }
            else { node.style.removeProperty(property); }
        }
        return changed;
    }

    /** Hold the composer to `room` pixels with a scroll of its own, or let it go (null). */
    function windowComposer(composer, room) {
        const on = room !== null;
        let changed = writeSize(composer, ["max-height"], room);
        for (const property in COMPOSER_WINDOW) {
            if (!Object.prototype.hasOwnProperty.call(COMPOSER_WINDOW, property)) { continue; }
            const wanted = on ? COMPOSER_WINDOW[property] : "";
            if (composer.style.getPropertyValue(property) === wanted) { continue; }
            changed = true;
            if (wanted) { composer.style.setProperty(property, wanted, "important"); }
            else { composer.style.removeProperty(property); }
        }
        // The stylesheet's readable copy is keyed on this, and so is a check.
        if (on !== (composer.dataset.minipaintWindowed === "1")) {
            changed = true;
            if (on) { composer.dataset.minipaintWindowed = "1"; }
            else { delete composer.dataset.minipaintWindowed; }
        }
        return changed;
    }

    function fitTab() {
        S.fitFrame = 0;
        if (!tabVisible()) { return null; }
        const grid = gridElement();
        const column = byId(BROWSER_ID);
        const composer = byId(COMPOSER_ID);
        if (!grid || !column) { return null; }
        const view = window.innerHeight || document.documentElement.clientHeight || 0;
        if (!view) { return null; }
        const g = grid.getBoundingClientRect();
        const c = column.getBoundingClientRect();
        const k = composer ? composer.getBoundingClientRect() : null;
        // Beside or under: the composer starts at or below the bottom of the
        // browser column when the row has wrapped.
        const stacked = !!k && k.top >= c.bottom - 1;
        const top = g.top + scrolledAbove(grid);
        const below = Math.max(0, c.bottom - g.bottom);
        let height = view - top - below - FIT_GAP;
        if (stacked) { height = Math.min(height, view * STACKED_SHARE); }
        height = Math.max(FIT_FLOOR, height);
        const result = { grid: Math.round(height), prompt: null, stacked: stacked,
                         composer: null, overflow: 0 };
        writeSize(grid, ["height", "max-height"], height);
        if (!composer || !k) {
            S.fitted = result;
            return result;
        }
        const box = promptBox();
        if (stacked) {
            windowComposer(composer, null);
            if (box) { writeSize(box, ["min-height"], null); }
            S.fitted = result;
            return result;
        }
        // Everything is read before the composer is written, so the two
        // readings describe one layout. Where the composer ends plus what it
        // holds past its window is where its content ends, whatever window
        // it had: so the room this fit gives it does not depend on the room
        // the last one did.
        const composerTop = k.top + scrolledAbove(composer);
        const bottom = k.bottom + scrolledAbove(composer);
        let overflow = composer.scrollHeight - composer.clientHeight;
        if (overflow <= OVERFLOW_SLACK) { overflow = 0; }
        const current = box ? box.getBoundingClientRect().height : 0;
        // Rounded out, and the box's share rounded in, so a column that fits
        // to the pixel is never half a pixel over and given a scrollbar.
        const room = Math.ceil(Math.max(FIT_FLOOR, view - composerTop - FIT_GAP));
        result.composer = room;
        result.overflow = overflow;
        windowComposer(composer, room);
        if (box) {
            const wanted = Math.floor(Math.max(PROMPT_FLOOR, current + (view - bottom - FIT_GAP) - overflow));
            result.prompt = wanted;
            writeSize(box, ["min-height"], wanted);
        }
        S.fitted = result;
        return result;
    }

    function scheduleFit() {
        if (S.fitFrame) { return; }
        S.fitFrame = window.requestAnimationFrame(fitTab);
    }

    /** What moves the room there is, watched - and nothing that is resized. */
    function watchFit() {
        if (S.fitWatch) { return; }
        S.fitWatch = true;
        window.addEventListener("resize", scheduleFit);
        if (window.visualViewport) { window.visualViewport.addEventListener("resize", scheduleFit); }
        // Focus mode, from either extension, is a class on the body.
        if (typeof MutationObserver === "function" && document.body) {
            new MutationObserver(scheduleFit).observe(document.body, { attributes: true, attributeFilter: ["class"] });
        }
        if (typeof ResizeObserver !== "function") { return; }
        const sizes = new ResizeObserver(scheduleFit);
        S.fitObserver = sizes;
        const watchAll = function () {
            sizes.disconnect();
            const column = byId(BROWSER_ID);
            const composer = byId(COMPOSER_ID);
            const promptHost = byId(PROMPT_ID);
            // The browser column's rows other than the grid's own host: the
            // toolbar above it and the status line under it.
            if (column) {
                for (const child of Array.from(column.children)) {
                    if (!child.contains(gridElement())) { sizes.observe(child); }
                }
            }
            // Every block of the composer but the Prompt's own.
            if (composer) {
                for (const child of Array.from(composer.children)) {
                    if (!promptHost || !child.contains(promptHost)) { sizes.observe(child); }
                }
            }
        };
        watchAll();
        S.fitRewatch = watchAll;
    }

    /* ------------------------------------------------------------------ */
    /* The scrubber                                                          */
    /* ------------------------------------------------------------------ */
    //
    // Asked for: "some sort of scrubber / scroll bar mechanism so I can
    // scroll the images. I have thousands of images so scrolling one page at
    // a time is horrible ... a compact solution that does not take up space
    // or change the layout."
    //
    // A thin bar laid over the grid's right-hand edge, on the grid's own
    // padding: it takes no room from the row and moves nothing when it comes
    // and goes. Its handle is where the view is in the whole list, as tall as
    // the share of it in view and never shorter than a fingertip. Drag the
    // handle and the grid follows it; press anywhere else on the bar and the
    // view jumps there and follows the pointer from then on. While it is
    // held a bubble beside the handle says where you are - which picture of
    // how many, and the date, name or size the sort orders by - and the
    // grid asks for no thumbnails until it is let go or rests, so a scrub
    // across ten thousand pictures asks for the screen it stops on and
    // nothing on the way there. The wheel, a finger on the grid and the keys
    // scroll the grid as they always did; the bar follows them.
    //
    // THE SELECTION'S MARK. A short line across the bar says where the
    // selected picture is in the whole list, and a press on it brings that
    // picture into view. It is what the pager's "selection on page N" was
    // while the storage folder was paged: the one thing owed to somebody who
    // has scrolled away from what they chose, which the grid does not take
    // away from them - the selection is the page's, wherever it is.
    //
    // It is shown only while the grid holds more than it shows.

    //: How far the bar sits inside the grid's frame, top and bottom.
    const SCRUB_INSET = 4;
    //: The handle's least height: a target, not a sliver.
    const SCRUB_MIN_HANDLE = 32;
    //: Held still this long, the scrubber asks for the view's thumbnails as
    //: though it had been let go. Asked for: "if i pause with out releasing
    //: the scrubber, the thumbs in that view should start loading".
    const SCRUB_PAUSE_MS = 300;

    //: The bar: a strip the width of a fingertip's edge over the grid's
    //: right-hand padding. Its top, height and right edge are measured
    //: (placeScrubber); this is everything else, pinned like the grid.
    //: Its display is the stylesheet's, like the full-screen button's: an
    //: inline !important display would beat the rule that hides it.
    const SCRUBBER_GEOMETRY = {
        "position": "absolute",
        "box-sizing": "border-box",
        "width": "14px",
        "min-width": "0",
        "max-width": "none",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "overflow": "visible",
        "z-index": "2",
        "touch-action": "none",
        "user-select": "none",
        "-webkit-user-select": "none",
        "cursor": "pointer"
    };
    const SCRUB_RAIL_GEOMETRY = {
        "position": "absolute",
        "top": "0",
        "bottom": "0",
        "right": "4px",
        "width": "2px",
        "margin": "0",
        "padding": "0",
        "pointer-events": "none"
    };
    const SCRUB_HANDLE_GEOMETRY = {
        "position": "absolute",
        "top": "0",
        "right": "2px",
        "box-sizing": "border-box",
        "margin": "0",
        "padding": "0",
        "border-width": "0",
        "pointer-events": "none"
    };
    const SCRUB_BUBBLE_GEOMETRY = {
        "position": "absolute",
        "right": "18px",
        "top": "0",
        "box-sizing": "border-box",
        "margin": "0",
        "padding": "4px 8px",
        "max-width": "260px",
        "white-space": "nowrap",
        "overflow": "hidden",
        "text-overflow": "ellipsis",
        "font-size": "12px",
        "line-height": "1.35",
        "text-align": "right",
        "pointer-events": "none"
    };
    //: The selection's mark: as wide as the bar and taller than the line the
    //: stylesheet draws in its middle (its padding is left unpainted), so a
    //: finger finds it. Its top is measured (drawScrubber).
    const SCRUB_MARK_GEOMETRY = {
        "position": "absolute",
        "top": "0",
        "right": "0",
        "box-sizing": "border-box",
        "width": "14px",
        "height": "12px",
        "margin": "0",
        "padding": "4px 0",
        "border-width": "0",
        "pointer-events": "auto",
        "cursor": "pointer"
    };

    function scrubberElement() {
        const mount = gridMount();
        if (!mount) { return null; }
        let bar = mount.querySelector(".minipaint-clip-scrubber");
        if (bar) { return bar; }
        bar = document.createElement("div");
        bar.className = "minipaint-clip-scrubber";
        bar.hidden = true;
        bar.setAttribute("role", "scrollbar");
        bar.setAttribute("aria-orientation", "vertical");
        bar.setAttribute("aria-label", "Scroll through the pictures");
        bar.setAttribute("aria-valuemin", "0");
        bar.setAttribute("aria-valuemax", "100");
        bar.setAttribute("aria-valuenow", "0");
        bar.title = "Drag, or press anywhere on it, to move through the pictures";
        pin(bar, SCRUBBER_GEOMETRY);
        const rail = document.createElement("span");
        rail.className = "minipaint-clip-scrubber-rail";
        pin(rail, SCRUB_RAIL_GEOMETRY);
        const handle = document.createElement("span");
        handle.className = "minipaint-clip-scrubber-handle";
        pin(handle, SCRUB_HANDLE_GEOMETRY);
        const bubble = document.createElement("span");
        bubble.className = "minipaint-clip-scrubber-bubble";
        bubble.hidden = true;
        bubble.setAttribute("aria-live", "polite");
        pin(bubble, SCRUB_BUBBLE_GEOMETRY);
        const mark = document.createElement("span");
        mark.className = "minipaint-clip-scrubber-mark";
        mark.hidden = true;
        mark.title = "The selected picture: press to bring it into view";
        pin(mark, SCRUB_MARK_GEOMETRY);
        bar.appendChild(rail);
        bar.appendChild(handle);
        bar.appendChild(mark);
        bar.appendChild(bubble);
        bar.addEventListener("pointerdown", onScrubDown);
        bar.addEventListener("pointermove", onScrubMove);
        bar.addEventListener("pointerup", onScrubEnd);
        bar.addEventListener("pointercancel", onScrubEnd);
        bar.addEventListener("lostpointercapture", onScrubEnd);
        // The bar is the drag's: a page that pans under a finger the page
        // has claimed (a Gecko trap the sibling extension met) is told so
        // from a listener that can still say no.
        bar.addEventListener("touchmove", function (event) { if (S.scrub && event.cancelable) { event.preventDefault(); } }, { passive: false });
        mount.appendChild(bar);
        return bar;
    }

    /** Where the grid's scroll stands: how far down, how far it can go. */
    function scrollFacts(grid) {
        const max = Math.max(0, grid.scrollHeight - grid.clientHeight);
        return { top: grid.scrollTop, max: max, view: grid.clientHeight, whole: grid.scrollHeight };
    }

    /** Lay the bar over the grid's right-hand edge, inside its frame. */
    function placeScrubber(bar, grid) {
        const style = getComputedStyle(grid);
        const borderTop = parseFloat(style.borderTopWidth) || 0;
        const borderRight = parseFloat(style.borderRightWidth) || 0;
        const mount = bar.parentNode;
        const top = grid.offsetTop + borderTop + SCRUB_INSET;
        const height = Math.max(0, grid.clientHeight - 2 * SCRUB_INSET);
        const right = Math.max(0, (mount ? mount.clientWidth : 0) - (grid.offsetLeft + grid.offsetWidth) + borderRight);
        const wanted = { "top": top + "px", "height": height + "px", "right": right + "px" };
        for (const property in wanted) {
            if (bar.style.getPropertyValue(property) !== wanted[property]) { bar.style.setProperty(property, wanted[property], "important"); }
        }
        return height;
    }

    /** The handle's height and place on a bar of `height`. */
    function handleBox(height, facts) {
        const size = Math.min(height, Math.max(SCRUB_MIN_HANDLE, facts.whole ? height * facts.view / facts.whole : height));
        const travel = Math.max(0, height - size);
        return { size: size, travel: travel, top: facts.max ? travel * Math.min(1, Math.max(0, facts.top / facts.max)) : 0 };
    }

    function drawScrubber() {
        S.scrubFrame = 0;
        const host = byId(GRID_ID);
        const grid = host ? host.querySelector(".minipaint-clip-grid") : null;
        if (!grid) { return; }
        const bar = scrubberElement();
        if (!bar) { return; }
        const facts = scrollFacts(grid);
        // More than the grid shows, by more than a rounding.
        const shown = grid.clientHeight > 0 && facts.max > 2;
        if (bar.hidden === shown) { bar.hidden = !shown; }
        if (!shown) {
            if (S.scrub) { endScrub(); }
            return;
        }
        const height = placeScrubber(bar, grid);
        const box = handleBox(height, facts);
        const handle = bar.querySelector(".minipaint-clip-scrubber-handle");
        if (handle) {
            const top = Math.round(box.top) + "px";
            const size = Math.round(box.size) + "px";
            if (handle.style.getPropertyValue("top") !== top) { handle.style.setProperty("top", top, "important"); }
            if (handle.style.getPropertyValue("height") !== size) { handle.style.setProperty("height", size, "important"); }
        }
        const now = String(facts.max ? Math.round(100 * facts.top / facts.max) : 0);
        if (bar.getAttribute("aria-valuenow") !== now) { bar.setAttribute("aria-valuenow", now); }
        drawMark(bar, box, facts);
        if (S.scrub) { drawBubble(bar, box); }
    }

    /**
     * The selection's mark: where the handle's middle would be with the
     * selected picture in the middle of the view, so a press on it and the
     * handle arriving there are one place. Shown only while the picture is
     * listed and out of view, as the pager's mark was shown only while the
     * selection was on another page - in view, it would sit under the
     * handle a drag starts from.
     */
    function drawMark(bar, box, facts) {
        const mark = bar.querySelector(".minipaint-clip-scrubber-mark");
        if (!mark) { return; }
        const place = selectionPlace();
        const shown = !!place && !place.inView && facts.max > 0;
        if (mark.hidden === shown) { mark.hidden = !shown; }
        if (!shown) { return; }
        const middle = box.travel * Math.min(1, Math.max(0, place.target / facts.max)) + box.size / 2;
        const top = Math.round(middle - (parseFloat(SCRUB_MARK_GEOMETRY.height) || 12) / 2) + "px";
        if (mark.style.getPropertyValue("top") !== top) { mark.style.setProperty("top", top, "important"); }
    }

    function scheduleScrubber() {
        if (S.scrubFrame) { return; }
        S.scrubFrame = window.requestAnimationFrame(drawScrubber);
    }

    /** The date a version names: ``<mtime_ns>-<size>``. */
    function versionDate(version) {
        const ns = String(version || "").split("-")[0];
        if (!/^\d{7,}$/.test(ns)) { return ""; }
        const when = new Date(Number(ns.slice(0, -6)));
        if (isNaN(when.getTime())) { return ""; }
        try {
            return when.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
        } catch (e) {
            return when.toDateString();
        }
    }

    function bytesText(bytes) {
        const value = Number(bytes || 0);
        return value >= 1048576 ? (value / 1048576).toFixed(1) + " MB"
            : value >= 1024 ? Math.round(value / 1024) + " KB" : value + " B";
    }

    /**
     * Where the view is: the first picture in it, as a position in the
     * whole list, and what the sort orders it by.
     */
    function scrubPlace() {
        const grid = gridElement();
        const layout = S.grid.layout;
        if (!grid || !layout || !layout.rows) { return null; }
        const facts = scrollFacts(grid);
        const step = layout.cellHeight + layout.gap;
        const total = S.grid.items.length;
        // The last screen's first row is the end of the list, whatever row
        // the arithmetic lands on: at the bottom, say the last picture.
        const atEnd = facts.max > 0 && facts.top >= facts.max - 1;
        const row = Math.max(0, Math.floor(Math.max(0, facts.top - layout.padTop) / step + 0.5));
        const at = atEnd ? total - 1 : Math.min(total - 1, row * layout.columns);
        const item = S.grid.items[at];
        if (!item) { return null; }
        const sort = S.grid.sort;
        let detail = "";
        if (sort === "newest" || sort === "oldest") { detail = versionDate(item[3]); }
        else if (sort === "largest" || sort === "smallest") { detail = item[2] ? bytesText(item[2]) : ""; }
        else { detail = item[1]; }
        return { position: at + 1, total: total, detail: detail };
    }

    function drawBubble(bar, box) {
        const bubble = bar.querySelector(".minipaint-clip-scrubber-bubble");
        if (!bubble) { return; }
        const place = scrubPlace();
        if (!place) { bubble.hidden = true; return; }
        const count = function (value) { try { return Number(value).toLocaleString(); } catch (e) { return String(value); } };
        const text = count(place.position) + " of " + count(place.total);
        let first = bubble.firstChild;
        if (!first) {
            first = document.createElement("b");
            bubble.appendChild(first);
            bubble.appendChild(document.createElement("br"));
            bubble.appendChild(document.createElement("span"));
        }
        if (first.textContent !== text) { first.textContent = text; }
        const second = bubble.lastChild;
        if (second.textContent !== place.detail) { second.textContent = place.detail; }
        bubble.hidden = false;
        // Level with the handle's middle, and kept on the bar.
        const height = bubble.offsetHeight || 34;
        const middle = box.top + box.size / 2 - height / 2;
        const room = Math.max(0, (parseFloat(bar.style.getPropertyValue("height")) || 0) - height);
        bubble.style.setProperty("top", Math.round(Math.min(room, Math.max(0, middle))) + "px", "important");
    }

    function onScrubDown(event) {
        if (event.pointerType === "mouse" && event.button !== 0) { return; }
        const grid = gridElement();
        const bar = event.currentTarget;
        if (!grid || !bar || bar.hidden) { return; }
        event.preventDefault();
        event.stopPropagation();
        // The selection's mark is a press that goes somewhere, not a drag.
        if (event.target && event.target.closest && event.target.closest(".minipaint-clip-scrubber-mark")) {
            showSelection();
            return;
        }
        const facts = scrollFacts(grid);
        const height = parseFloat(bar.style.getPropertyValue("height")) || grid.clientHeight;
        const box = handleBox(height, facts);
        const rect = bar.getBoundingClientRect();
        const y = event.clientY - rect.top;
        // On the handle it is held where it was taken; anywhere else the
        // handle's middle comes to the pointer.
        const onHandle = y >= box.top && y <= box.top + box.size;
        S.scrub = { pointer: event.pointerId, grab: onHandle ? y - box.top : box.size / 2, moved: false,
                    paused: false, pauseTimer: 0 };
        armScrubPause();
        try { bar.setPointerCapture(event.pointerId); } catch (e) { /* the moves still come to the bar */ }
        bar.classList.add("minipaint-clip-scrubbing");
        if (!onHandle) { scrubTo(bar, event.clientY); }
        drawScrubber();
    }

    function scrubTo(bar, clientY) {
        const grid = gridElement();
        if (!grid || !S.scrub) { return; }
        const facts = scrollFacts(grid);
        const height = parseFloat(bar.style.getPropertyValue("height")) || grid.clientHeight;
        const box = handleBox(height, facts);
        const rect = bar.getBoundingClientRect();
        const fraction = box.travel > 0 ? (clientY - rect.top - S.scrub.grab) / box.travel : 0;
        const top = Math.round(Math.min(1, Math.max(0, fraction)) * facts.max);
        if (Math.abs(grid.scrollTop - top) >= 1) { grid.scrollTop = top; S.scrub.moved = true; }
    }

    function onScrubMove(event) {
        if (!S.scrub || event.pointerId !== S.scrub.pointer) { return; }
        event.preventDefault();
        const before = gridElement() ? gridElement().scrollTop : 0;
        scrubTo(event.currentTarget, event.clientY);
        // Moving again: nothing new is asked for until it rests or is let go.
        if (gridElement() && gridElement().scrollTop !== before) { S.scrub.paused = false; armScrubPause(); }
        drawScrubber();
    }

    /** Rest on the scrubber and the view fills in, as at a release. */
    function armScrubPause() {
        const held = S.scrub;
        if (!held) { return; }
        if (held.pauseTimer) { clearTimeout(held.pauseTimer); }
        held.pauseTimer = setTimeout(function () {
            held.pauseTimer = 0;
            if (S.scrub !== held) { return; }
            held.paused = true;
            renderGrid();
            pumpThumbs(true);
        }, SCRUB_PAUSE_MS);
    }

    function onScrubEnd(event) {
        if (!S.scrub || (event && event.pointerId !== undefined && event.pointerId !== S.scrub.pointer)) { return; }
        endScrub();
    }

    /** Let go: the bubble put away, and the view's thumbnails asked for. */
    function endScrub() {
        const bar = gridMount() ? gridMount().querySelector(".minipaint-clip-scrubber") : null;
        const held = S.scrub;
        S.scrub = null;
        if (held && held.pauseTimer) { clearTimeout(held.pauseTimer); }
        if (bar) {
            bar.classList.remove("minipaint-clip-scrubbing");
            if (held) { try { bar.releasePointerCapture(held.pointer); } catch (e) { /* released already */ } }
            const bubble = bar.querySelector(".minipaint-clip-scrubber-bubble");
            if (bubble) { bubble.hidden = true; }
        }
        renderGrid();
        pumpThumbs(true);
    }

    /**
     * The full-screen button's size for a square of ``thumb`` px: 26 from
     * EXPAND_FULL_THUMB up, as it always was; below it a fifth of the square,
     * never under 16, its inset and padding coming down with it.
     */
    function expandSize(thumb) {
        const side = Number(thumb) || 0;
        const size = side >= EXPAND_FULL_THUMB ? 26 : Math.max(16, Math.min(26, Math.round(side / 5)));
        const inset = size >= 26 ? 6 : Math.max(2, Math.round(size / 6));
        const pad = size >= 26 ? 4 : size >= 20 ? 3 : 2;
        return { "--minipaint-clip-expand-size": size, "--minipaint-clip-expand-inset": inset,
                 "--minipaint-clip-expand-pad": pad };
    }

    /** The full-screen button's glyph: four corners, drawn, never a character. */
    function expandGlyph() {
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        // The button's whole inside, whatever size the tile has made it.
        svg.setAttribute("width", "100%");
        svg.setAttribute("height", "100%");
        pin(svg, { "display": "block", "width": "100%", "height": "100%", "min-width": "0", "min-height": "0",
                   "flex": "1 1 auto", "margin": "0" });
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");
        const path = document.createElementNS(ns, "path");
        path.setAttribute("d", "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5");
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", "currentColor");
        path.setAttribute("stroke-width", "2.2");
        path.setAttribute("stroke-linecap", "round");
        path.setAttribute("stroke-linejoin", "round");
        svg.appendChild(path);
        return svg;
    }

    /** One tile: a place for a picture, without the picture. Built when its
     *  row comes near the view and kept while it is near - see drawListing -
     *  and given its picture when the thumbnail's turn comes (pumpThumbs). */
    function buildTile(item) {
        const tile = document.createElement("button");
        tile.type = "button";
        tile.className = "minipaint-clip-item";
        tile.setAttribute("role", "option");
        tile.setAttribute("aria-selected", "false");
        tile.dataset.asset = item.id;
        tile.dataset.name = item.name;
        tile.dataset.v = item.v || "";
        tile.dataset.bytes = String(item.bytes || 0);
        tile.title = item.name + " · " + sizeText(item);
        pin(tile, TILE_GEOMETRY);
        const thumb = document.createElement("span");
        thumb.className = "minipaint-clip-thumb";
        pin(thumb, THUMB_GEOMETRY);
        // Not `loading="lazy"`: a tile is in the document only near the view,
        // and its picture is given an address only once its thumbnail is
        // here, so there is nothing left for the browser to put off.
        const picture = document.createElement("img");
        picture.alt = "";
        picture.draggable = false;
        pin(picture, PICTURE_GEOMETRY);
        // A thumbnail that will not draw costs that tile its picture and the
        // page nothing else: the name and a missing mark, where the picture
        // was. The loader marks a tile whose request the server refused
        // (paintThumb); this is for one that arrived and would not decode.
        // The picture is hidden inline, because its display is stated
        // inline and the stylesheet's rule for a missing one would lose.
        picture.addEventListener("error", function () {
            if (!picture.getAttribute("src")) { return; }
            tile.classList.add("minipaint-clip-item-missing");
            pin(picture, { "display": "none" });
        });
        thumb.appendChild(picture);
        const label = document.createElement("span");
        label.className = "minipaint-clip-name";
        label.textContent = item.name;
        pin(label, NAME_GEOMETRY);
        // A span, not a button: a button inside the tile's own button is not
        // a thing a page may have. A press on it is told apart in onRootClick.
        const expand = document.createElement("span");
        expand.className = "minipaint-clip-expand";
        expand.setAttribute("role", "button");
        expand.setAttribute("aria-label", "Full screen");
        expand.title = "Full screen (double-tap to close)";
        pin(expand, EXPAND_GEOMETRY);
        expand.appendChild(expandGlyph());
        tile.appendChild(thumb);
        tile.appendChild(label);
        tile.appendChild(expand);
        return tile;
    }

    /**
     * The same tile, told what changed about its picture.
     *
     * A rename changes the caption and not the file, so the version is
     * unchanged, the thumbnail this page holds for it is still the one, and
     * nothing is asked for again - the asked-for behaviour falling out of
     * the versioned address rather than being special-cased. Only a
     * genuinely new version costs a request: the tile is a place again until
     * the new thumbnail's turn comes.
     */
    function refreshTile(tile, item) {
        if (tile.dataset.name !== item.name) {
            tile.dataset.name = item.name;
            tile.title = item.name + " · " + sizeText(item);
            const label = tile.querySelector(".minipaint-clip-name");
            if (label) { label.textContent = item.name; }
        }
        if (String(tile.dataset.v || "") !== String(item.v || "")) {
            tile.dataset.v = item.v || "";
            tile.dataset.bytes = String(item.bytes || 0);
            tile.title = item.name + " · " + sizeText(item);
            tile.classList.remove("minipaint-clip-item-missing");
            const picture = tile.querySelector("img");
            if (picture) {
                // Shown again, in case the version before was the one that
                // could not be drawn and hid it.
                pin(picture, { "display": PICTURE_GEOMETRY.display });
                picture.removeAttribute("src");
            }
        }
        return tile;
    }

    /**
     * Put a listing on screen, keeping every tile it can.
     *
     * Building and patching are the same operation against the same grid,
     * so there is one code path that puts tiles on screen and no second one
     * to drift. An import adds one picture to the listing and, near the
     * view, one node; a delete takes one out; a rename changes one caption.
     * Every tile already drawn is moved to its new place and told what
     * changed, never built again: the scroll position is untouched, nothing
     * is decoded twice, and a focused tile keeps the focus. A new order
     * alone starts at the top (`top`), because a position in one order means
     * nothing in another - which is what turning to page 0 of a new sort was.
     */
    function drawListing(answer, options) {
        const opts = options || {};
        const grid = gridElement();
        if (!grid) { return; }
        const rows = Array.isArray(answer.items) ? answer.items.filter(Array.isArray) : [];
        S.grid.items = rows;
        S.grid.sort = String(answer.sort || S.grid.sort);
        if (!S.grid.view) {
            S.grid.revision = String(answer.revision || "");
            S.grid.configured = answer.configured !== false;
        }
        const index = new Map();
        for (let i = 0; i < rows.length; i += 1) { index.set(String(rows[i][0]), i); }
        S.grid.index = index;
        forgetStale();
        for (const entry of Array.from(S.grid.rendered)) {
            const at = index.get(entry[0]);
            if (at === undefined) {
                if (entry[1].parentNode) { entry[1].parentNode.removeChild(entry[1]); }
                S.grid.rendered.delete(entry[0]);
                continue;
            }
            refreshTile(entry[1], itemAt(at));
        }
        grid.dataset.count = String(rows.length);
        grid.classList.toggle("minipaint-clip-empty", !rows.length);
        emptyNotice(grid, rows.length ? "" : S.grid.view ? "archive-empty" : String(answer.reason || "empty"));
        if (opts.top) {
            grid.scrollTop = 0;
            S.grid.scrollTop = 0;
        }
        layoutGrid();
        renderGrid();
        drawViewName();
        pumpThumbs(true);
        // The selection is the browser's and does not belong to the rows on
        // screen: it survives a re-draw wherever its picture is in the
        // listing, and gives way to truth only when the listing says the
        // picture is not in the folder at all. That rule, the size and the
        // badges are all one step.
        afterRender();
    }

    /**
     * The empty and unconfigured states, in the words they have always had.
     *
     * They are states of the INDEX, not of the transport: the route answers
     * them with a total of zero and a reason, and the sentence is the
     * browser's because the browser is what draws this now.
     */
    function emptyNotice(grid, reason) {
        const existing = grid.querySelector(".minipaint-clip-nothing");
        if (!reason) {
            if (existing) { grid.removeChild(existing); }
            return;
        }
        const note = existing || document.createElement("p");
        note.className = "minipaint-clip-nothing";
        note.innerHTML = reason === "unconfigured"
            ? "<b>No storage folder yet.</b> Menu → <em>Choose storage folder</em> picks a folder on the machine "
              + "running Forge; Clipboard keeps its pictures there."
            : reason === "archive-empty"
            ? "No PNG, JPEG or WebP pictures in this archive's folder. Subfolders are not shown."
            : "No images yet. Upload or paste one from the menu, send one from Mini Paint, or point "
              + "<em>Intercept Options</em> at Clipboard and press 🖌️ under a result.";
        if (!existing) { grid.appendChild(note); }
    }

    /** Busy is a state of the grid, not a reason to empty it. */
    function setBusy(on) {
        const grid = gridElement();
        if (grid) { grid.setAttribute("aria-busy", on ? "true" : "false"); }
        S.grid.busy = !!on;
    }

    /**
     * Ask for the whole listing of the folder on screen, and draw what it
     * answers: the storage folder from the index route, an archive from its
     * own. The newest ask wins.
     *
     * Nothing on screen moves until the answer arrives. That is the whole of
     * "sorting is separate from drawing": a sort that cannot be fetched
     * leaves the grid exactly as it was AND SAYS SO, where a failed round
     * trip used to leave it stale with nothing to indicate the sort did not
     * take. Every ask has a deadline (LISTING_TIMEOUT_MS), as every request
     * here has: one that never answers is a grid that keeps its tiles and a
     * line saying Forge is not answering, never a request held open.
     */
    function fetchListing(options) {
        const opts = options || {};
        const view = S.grid.view;
        const sort = String(opts.sort || S.grid.sort || menuState().sort || "");
        // Only the newest answer draws. Two asks in flight at once can come
        // back in either order, and the order the user last asked for is the
        // order they get - never whichever request the network finished.
        const ticket = ++S.grid.ticket;
        setBusy(true);
        const url = view
            ? ARCHIVE_LIST_ROUTE + "?id=" + encodeURIComponent(view) + (sort ? "&sort=" + encodeURIComponent(sort) : "")
            : LIBRARY_ROUTE + "?sort=" + encodeURIComponent(sort) + (opts.refresh ? "&refresh=1" : "");
        const reading = askJson(url, null, LISTING_TIMEOUT_MS, view ? "archive listing" : "library").then(function (answer) {
            if (S.grid.reading === reading) { S.grid.reading = null; }
            // A superseded ask's answer is not news: the one that replaced
            // it is the one being waited on, and its own answer will say
            // whether the server answered.
            if (ticket !== S.grid.ticket || view !== S.grid.view) { return answer; }
            setBusy(false);
            if (!answer || answer.ok !== true) {
                // Whatever asked for a re-read while this was in flight is
                // answered by the retry the notice arms, not by a flag held
                // over a read that never landed.
                S.grid.pending = false;
                // The tiles it has are kept: they were right when they were
                // drawn and nothing has said otherwise.
                setStatus((answer && answer.message) || (view ? "The archive could not be read. Press Refresh to try again."
                                                               : "The library could not be re-read. Trying again."));
                drawViewName();
                return null;
            }
            drawListing(answer, opts);
            if (!opts.quiet) { setStatus(answer.status || ""); }
            // The library moved between asking and drawing: draw, then re-ask
            // once. The answer is authoritative - which is cheaper than being
            // wrong.
            if (S.grid.pending) {
                S.grid.pending = false;
                setTimeout(function () { fetchListing({ quiet: true }); }, LIBRARY_RETRY_MS);
            }
            return answer;
        });
        S.grid.reading = reading;
        return reading;
    }

    /**
     * Something on this page changed the library: re-ask for the listing
     * and patch from it.
     *
     * THE GRID IS READ, NOT TOLD. It used to patch itself from events the
     * server pushed down a connection held open for the life of the page;
     * that connection is gone (see CLAUDE.md, "Nothing of ours is held
     * open"). So the grid is read when the tab is opened, after this page
     * pastes, imports, uploads, renames or deletes, and when Refresh is
     * pressed. A picture another page or a finished WanGP job put in the
     * library shows up at the next of those - which is when anybody looks.
     *
     * A new picture does not move you. An import while you are a thousand
     * rows down updates the count and the rows; the place you are at is the
     * place you keep. An archive on screen is not written to, and the
     * storage folder is read again on the way back to it (showFolder).
     */
    function libraryChanged() {
        if (archiveActive()) { return; }
        if (S.grid.reading) { S.grid.pending = true; return; }
        fetchListing({ quiet: true });
    }

    /** The toolbar's Refresh: the grid, the composer's cards and the
     * history, read now. The one way to see what other pages and finished
     * jobs did while this one was open. */
    function refreshAll() {
        pressHidden(PRESS.refresh);
        refreshGrid();
        askQueue(null);
    }

    /** The grid read again: the storage folder, with its folder re-read, or
     *  the archive on screen. */
    function refreshGrid() {
        return fetchListing(archiveActive() ? {} : { refresh: true });
    }

    /** The sort, over HTTP: remembered first, then drawn when it arrives. */
    function setSort(mode) {
        const wanted = String(mode || "");
        if (!wanted || wanted === S.grid.sort) { return Promise.resolve(false); }
        setBusy(true);
        return postSettings({ sort: wanted }).then(function (answer) {
            S.grid.sort = (answer && answer.sort) || wanted;
            return fetchListing({ sort: S.grid.sort, top: true });
        }, function () {
            setBusy(false);
            setStatus("The sort could not be changed; the grid is as it was.");
            return null;
        });
    }

    /** What the menu remembers between sessions, over this tab's own route. */
    function postSettings(changes) {
        return fetch(SETTINGS_ROUTE, {
            method: "POST",
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(changes || {})
        }).then(function (response) {
            if (!response.ok) { throw new Error("HTTP " + response.status); }
            return response.json();
        }).then(function (answer) {
            if (!answer || answer.ok !== true) { throw new Error((answer && answer.message) || "the setting was not saved"); }
            S.menuOverride = answer.menu || null;
            serverSilent(false);
            return answer;
        });
    }

    /**
     * The status line, which is the answer to what you just did.
     *
     * IT LOOKS LIKE A THING THE SERVER TELLS YOU. It is not: it is the
     * response to an action, and nothing else ever writes it. So every
     * answer carries its own sentence and the browser draws the line - and
     * during the move, where some actions still cross the framework and some
     * do not, both write the SAME element, which is why this looks for the
     * exact node the framework renders into rather than the block around it.
     * Writing the block's HTML detaches the node the framework holds, and
     * then its next answer lands somewhere nobody can see - which is the
     * failure this whole tab is named for, reintroduced by the fix for it.
     */
    function statusTarget(host) {
        return host.querySelector("span.md") || host.querySelector(".prose") || host;
    }

    function setStatus(text) {
        const host = byId(STATUS_ID);
        if (!host || !text) { return; }
        statusTarget(host).innerHTML = String(text);
    }

    /* ------------------------------------------------------------------ */
    /* The views over the whole window: where they start                    */
    /* ------------------------------------------------------------------ */

    //: The custom property the stylesheet reads for where a full-window panel
    //: starts. Set on the root element rather than on a panel, because both
    //: panels read it and a theme that moves its header moves both at once.
    const TOP_INSET_PROPERTY = "--minipaint-clip-top";
    //: And for a tab bar pinned down one side of the window instead: the
    //: Forge Assistant's Transpose View puts the tab bar on a rail down the
    //: left or the right (the Model Chain theme draws it, 48 px). Asked for:
    //: "the gallery is not respecting my latest move tab bar to side of screen
    //: instead of top ... It should not overlap, but appear below when top, or
    //: beside when tab bar on side."
    const LEFT_INSET_PROPERTY = "--minipaint-clip-left";
    const RIGHT_INSET_PROPERTY = "--minipaint-clip-right";

    /**
     * How much of the top of the window the WebUI's own header is using.
     *
     * MEASURED, BECAUSE THE HEADER BELONGS TO A THEME THIS DOES NOT SHIP.
     *
     * A full-window panel used to start at the top of the viewport, which is
     * above whatever the theme has pinned there: with the Lobe theme that is
     * the tab bar, so a video played from View Outputs covered the way out of
     * the tab. A selector for one theme's markup would be a selector that is
     * wrong for the next one, and this extension runs under several.
     *
     * What is true of a header whatever draws it is that it is pinned to the
     * top of the window. So that is what is asked: the elements really at the
     * top edge, of which the pinned ones are asked how far down they reach.
     * Nothing pinned there means nothing to avoid, and the answer is 0.
     *
     * Capped at a third of the window, because a full-height fixed sidebar is
     * also pinned and also crosses the top edge, and treating one as a header
     * would leave the panel nowhere to be.
     */
    //: How far below the window's top edge a header may START and still be the
    //: header. "At the top edge" was the first rule, and it found Lobe's bar,
    //: which is fixed at 0 - and missed the Model Chain theme's, which is
    //: sticky inside the page's own 8 px of padding and so starts 8 px down
    //: until the page is scrolled: View Outputs opened over the window's top,
    //: under that bar (it is drawn at a higher layer), with the bar covering
    //: the top of the player. Asked for: "the view outputs gallery is
    //: rendering behind the tab bar when its on ... make sure the gallery
    //: respects the tab bar". A page's padding is a few pixels, a header is
    //: tens, so the band is generous without reaching anything else.
    const HEADER_SLACK_PX = 32;
    //: Where in that band the window is asked what is there, from the edge
    //: down: a bar that starts anywhere in it covers at least one of these.
    const HEADER_PROBES_Y = [1, 8, 16, 24, 32];

    function headerInset() {
        if (typeof document.elementsFromPoint !== "function") { return 0; }
        const limit = Math.round(window.innerHeight / 3);
        const x = Math.round(window.innerWidth / 2);
        const seen = new Set();
        let bottom = 0;
        for (let p = 0; p < HEADER_PROBES_Y.length; p += 1) {
            let found;
            try {
                found = document.elementsFromPoint(x, HEADER_PROBES_Y[p]) || [];
            } catch (e) { return 0; }
            for (let i = 0; i < found.length; i += 1) {
                const node = found[i];
                if (!node || seen.has(node) || node === document.body || node === document.documentElement) { continue; }
                seen.add(node);
                // A panel of ours is pinned to the top as well. Measuring one
                // of those would push the next one that opened further down,
                // and the one after that further still.
                if (ownPinnedBox(node)) { continue; }
                let style;
                try { style = window.getComputedStyle(node); } catch (e) { continue; }
                if (!style || (style.position !== "fixed" && style.position !== "sticky")) { continue; }
                const box = node.getBoundingClientRect();
                // A pinned thing that starts within the band and ends within a
                // third of the window. Not one that ends further down: a
                // full-height pinned sidebar, or a workspace laid over the
                // whole window (the Forge Assistant's focus mode does that),
                // also crosses the band, and taking one of those for a header
                // would leave the panel nowhere to be.
                if (box.top <= HEADER_SLACK_PX && box.bottom > bottom && box.bottom <= limit) { bottom = box.bottom; }
            }
        }
        return Math.max(0, Math.round(bottom));
    }

    /** Publish the inset for the stylesheet. Never fatal: a panel that cannot
     *  be told where the header is still opens, at the top of the window. */
    //: How far in from a side a rail may START and still be the rail, and
    //: where along that band the window is asked what is there. A rail is a
    //: bar, so it is thin - the theme's is 48 px - and as tall as most of the
    //: window: the Forge Assistant's panel, its launcher or a drawer pinned
    //: to a side is none of these, and would only push the view about.
    const RAIL_SLACK_PX = 32;
    const RAIL_PROBES_X = [1, 8, 16, 24, 32];
    const RAIL_PROBES_Y = [0.5, 0.3, 0.7];
    const RAIL_MAX_PX = 160;

    /** Our own full-window boxes, which are pinned too and are never the
     *  page's bars. */
    function ownPinnedBox(node) {
        return !!(node.closest && (node.closest("." + EDITOR_OPEN_CLASS) || node.closest("." + PROMPTS_CLASS)
                                   || node.closest("." + ARCHIVES_CLASS) || node.closest("." + VIEWER_CLASS)
                                   || node.closest(".minipaint-sheet-layer")));
    }

    /**
     * A bar pinned down the left or the right of the window: how far in from
     * that side it reaches, or 0. The header's rule turned on its side - an
     * element really there, fixed or sticky, starting within the band at that
     * edge - with the shape of a rail besides: thin, and most of the window
     * tall.
     */
    function railInset(side) {
        if (typeof document.elementsFromPoint !== "function") { return 0; }
        const wide = document.documentElement.clientWidth || window.innerWidth;
        const tall = window.innerHeight;
        const limit = Math.min(RAIL_MAX_PX, Math.round(wide / 3));
        const seen = new Set();
        let reach = 0;
        for (let i = 0; i < RAIL_PROBES_X.length; i += 1) {
            const x = side === "left" ? RAIL_PROBES_X[i] : wide - RAIL_PROBES_X[i];
            for (let j = 0; j < RAIL_PROBES_Y.length; j += 1) {
                let found;
                try {
                    found = document.elementsFromPoint(x, Math.round(tall * RAIL_PROBES_Y[j])) || [];
                } catch (e) { return 0; }
                for (let k = 0; k < found.length; k += 1) {
                    const node = found[k];
                    if (!node || seen.has(node) || node === document.body || node === document.documentElement) { continue; }
                    seen.add(node);
                    if (ownPinnedBox(node)) { continue; }
                    let style;
                    try { style = window.getComputedStyle(node); } catch (e) { continue; }
                    if (!style || (style.position !== "fixed" && style.position !== "sticky")) { continue; }
                    const box = node.getBoundingClientRect();
                    if (box.width > limit || box.height < tall * 0.5) { continue; }
                    if (side === "left" && box.left <= RAIL_SLACK_PX) { reach = Math.max(reach, box.right); }
                    if (side === "right" && box.right >= wide - RAIL_SLACK_PX) { reach = Math.max(reach, wide - box.left); }
                }
            }
        }
        return Math.max(0, Math.min(limit + RAIL_SLACK_PX, Math.round(reach)));
    }

    /** Publish the insets for the stylesheet: the bar along the top, and a
     *  rail down either side. Never fatal: a panel that cannot be told where
     *  they are still opens, over the whole window. Written only when changed,
     *  because the root's own style is what the watch below ignores. */
    function applyHeaderInset() {
        try {
            const root = document.documentElement.style;
            const wanted = [[TOP_INSET_PROPERTY, headerInset()], [LEFT_INSET_PROPERTY, railInset("left")],
                            [RIGHT_INSET_PROPERTY, railInset("right")]];
            for (const one of wanted) {
                const value = one[1] + "px";
                if (root.getPropertyValue(one[0]) !== value) { root.setProperty(one[0], value); }
            }
        } catch (e) { /* a page that will not take a custom property still opens */ }
    }

    function headerPanelOpen() { return outputsOpen() || promptHistoryOpen() || archivesOpen(); }

    /** Measure again, once a frame at most, while a panel is open. */
    function scheduleHeaderInset() {
        if (S.headerFrame || !headerPanelOpen()) { return; }
        S.headerFrame = window.requestAnimationFrame(function () {
            S.headerFrame = 0;
            if (headerPanelOpen()) { applyHeaderInset(); }
        });
    }

    /**
     * Re-measure while a panel is open, whenever the header can have moved.
     *
     * A resize: a header's height is a function of the window's width on
     * every theme that wraps its tabs. A scroll: a sticky header rests in the
     * page's padding and climbs to the edge as the page scrolls - measured at
     * rest, the panel would leave a strip open under it once stuck. Heard in
     * the capture phase because a scroll does not bubble and the page that
     * scrolls is not always the document (the Forge Assistant's focus mode
     * scrolls the workspace itself). And a change of the page's own state on
     * its root or body - focus mode coming on, the tab bar it keeps along the
     * top being shown or hidden - which says so in attributes there, whoever
     * drew it. All three do nothing while no panel is open.
     */
    function watchHeaderInset() {
        if (S.headerWatch) { return; }
        S.headerWatch = scheduleHeaderInset;
        window.addEventListener("resize", S.headerWatch);
        window.addEventListener("scroll", S.headerWatch, { capture: true, passive: true });
        if (typeof MutationObserver === "function") {
            try {
                // The root's own style is where the inset is written, so a
                // change to it is this code's and not the page's: answering
                // it would measure for ever.
                S.headerObserver = new MutationObserver(function (records) {
                    for (let i = 0; i < records.length; i += 1) {
                        const record = records[i];
                        if (record.target === document.documentElement && record.attributeName === "style") { continue; }
                        scheduleHeaderInset();
                        return;
                    }
                });
                if (document.body) { S.headerObserver.observe(document.body, { attributes: true }); }
                S.headerObserver.observe(document.documentElement, { attributes: true });
            } catch (e) { /* the resize and the scroll still re-measure */ }
        }
    }

    /**
     * The system prompt editor: ModelSwitchRefiner's (``mcSheet.systemPrompt``,
     * its javascript/mc_sheet.js), which keeps the writers' instructions since
     * 2026-11-24 - "those are related LLM studio" - and reads and writes them
     * itself. Opened on the set this tab's next press would use - the model
     * WanGP is on, and whether the composer holds a picture that model's writer
     * reads; the server decides both, from the same draft the press is built
     * from (``routes.editor_answer``) - with this tab's Enhance switch at its
     * top, as the editor always had it.
     */
    const ENHANCE_SETTINGS_ROUTE = "/minipaint-clipboard/enhance-settings";
    const ENHANCE_TOGGLE_ID = "minipaint_clipboard_enhance_toggle";
    const EDITOR_DEADLINE_MS = 20000;

    function editorSheet() {
        const api = window.mcSheet;
        const top = api && typeof api.top === "function" ? api.top() : null;
        return top && top.name === "system-prompt" ? top : null;
    }

    function editorOpen() { return !!editorSheet(); }

    function modelBlock() {
        try {
            const parsed = JSON.parse(modelJson() || "null");
            return parsed && typeof parsed === "object" ? parsed : null;
        } catch (e) { return null; }
    }

    /** The composer's switch, written so Gradio hears it as a press would. */
    function mirrorEnhanceSwitch(flag) {
        const host = byId(ENHANCE_TOGGLE_ID);
        const box = host ? (host.matches && host.matches("input") ? host : host.querySelector("input[type=checkbox]")) : null;
        if (!box || !!box.checked === !!flag) { return; }
        try {
            const descriptor = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "checked");
            if (descriptor && descriptor.set) { descriptor.set.call(box, !!flag); } else { box.checked = !!flag; }
            box.dispatchEvent(new Event("input", { bubbles: true }));
            box.dispatchEvent(new Event("change", { bubbles: true }));
        } catch (e) { /* the setting is written over the route either way */ }
    }

    function openPromptEditor() {
        const api = window.mcSheet;
        if (!api || typeof api.systemPrompt !== "function") {
            toast("The system prompts are ModelSwitchRefiner's to edit: install or update it, then reload the page.", true);
            return false;
        }
        if (editorOpen()) { return true; }
        api.systemPrompt({
            name: "system-prompt",
            choose: function (info) {
                return askJson(ENHANCE_SETTINGS_ROUTE, { action: "describe", model: modelBlock(), draft: true,
                                                         fallback: (info && info.fallback) || "" },
                               EDITOR_DEADLINE_MS, "system prompts").then(function (answer) {
                    if (!answer || !answer.ok) { return null; }
                    return { variant: answer.variant, mode: answer.mode, on: answer.enabled === true };
                });
            },
            toggle: {
                label: "Enhance prompts before they reach WanGP",
                title: "Enhance every press's prompt before it reaches WanGP",
                on: enhanceSwitch() === true,
                set: function (flag) {
                    return askJson(ENHANCE_SETTINGS_ROUTE, { action: "toggle", enabled: !!flag }, EDITOR_DEADLINE_MS,
                                   "enhance switch").then(function (answer) {
                        if (!answer || !answer.ok) {
                            return { ok: false, message: (answer && answer.message) || "The switch could not be changed." };
                        }
                        const on = answer.enabled === true;
                        mirrorEnhanceSwitch(on);
                        note("enhanced prompts switched " + (on ? "on" : "off") + " from the system prompt editor");
                        return { ok: true, on: on, status: answer.status || "" };
                    });
                }
            }
        });
        note("system prompts: opened");
        return true;
    }

    function closePromptEditor() {
        const sheet = editorSheet();
        if (sheet) { sheet.request("close"); }
        return true;
    }


    /* ------------------------------------------------------------------ */
    /* View Outputs: what WanGP made, as a gallery                          */
    /* ------------------------------------------------------------------ */

    const OUTPUTS_PANEL_ID = "minipaint_clipboard_outputs_panel";
    const OUTPUTS_ROUTE = "/minipaint-clipboard/outputs";
    //: One output's own address, by its opaque id; ``/settings`` after it is
    //: the note Send to WanGP asks for (routes.OUTPUT_SETTINGS_ROUTE).
    const OUTPUTS_FILE_PREFIX = "/minipaint-clipboard/output/";

    function outputsPanel() { return byId(OUTPUTS_PANEL_ID); }

    function outputsOpen() {
        const panel = outputsPanel();
        return !!(panel && panel.classList.contains(EDITOR_OPEN_CLASS));
    }

    /** Open, and on the tab that is on screen: another of Forge's tabs hides
     *  the panel, and leaves the view open in it. */
    function outputsOnScreen() {
        const panel = outputsPanel();
        return outputsOpen() && panel.offsetWidth > 0 && panel.offsetHeight > 0;
    }

    /** The element a key was pressed in. A listener on the document is told
     *  only the host of a shadow root as `event.target`, so the box inside
     *  one - Conversation+'s, which is ModelSwitchRefiner's - is read off the
     *  event's path. */
    function pressedIn(event) {
        const path = typeof event.composedPath === "function" ? event.composedPath() : [];
        return path[0] || event.target;
    }

    /** Is that somewhere words are typed? The player's own timeline is not. */
    function typedIn(target) {
        return !!target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName || ""))
            && !(target.classList && target.classList.contains("minipaint-clip-player-scrub"));
    }

    /**
     * Stop the player and let go of the file.
     *
     * Clearing ``src`` is not tidiness: a <video> left with a source goes on
     * downloading it after the view is closed, and these are the largest
     * files this extension ever touches.
     */
    function stopPlayer(keepFullscreen) {
        const video = S.outputs.player;
        stopClock();
        // A step to the next output keeps the stage full screen: the stage
        // is what is full screen, and only its contents change. Everything
        // else that stops the player - the gallery, Close, a hidden page -
        // leaves it.
        if (!keepFullscreen) { leaveFullscreen(); }
        if (!video) { return; }
        try {
            video.pause();
            video.removeAttribute("src");
            video.load();
        } catch (e) { /* a player the page is already tearing down */ }
    }

    /* ------------------------------------------------------------------ */
    /* The player: controls on the page, not the browser's                  */
    /* ------------------------------------------------------------------ */
    //
    // The browser's own controls were the only way to drive a video here,
    // and they are a different set on every browser: Android's have no loop
    // at all, so a clip three seconds long could not be watched twice without
    // pressing play again. These are the page's own, the same everywhere,
    // every one a 44px target: play, a timeline to scrub, a frame back and a
    // frame forward (a generated clip is looked at a frame at a time), loop,
    // mute, speed and full screen.
    //
    // Loop, mute and speed are remembered, because they are preferences about
    // watching, not about one video.
    //
    // WHAT IT COSTS WHILE A VIDEO PLAYS. One callback per presented frame -
    // `requestVideoFrameCallback` where the browser has it, one animation
    // frame otherwise - that writes a number into the timeline and, when the
    // tenth of a second changes, two short strings. Nothing reads layout.
    // It runs only while the video is playing and the view is open, and a
    // paused video costs nothing at all.

    //: Where the three preferences live. Per browser, like the rest of the
    //: tab's view state.
    const PLAYER_PREFS = "minipaint-outputs-player:v1";
    const PLAYER_RATES = [0.25, 0.5, 1, 1.5, 2];
    //: A frame when the video has not said how long its frames are.
    const FRAME_FALLBACK = 1 / 24;

    function playerPrefs() {
        let found = null;
        try { found = JSON.parse(window.localStorage.getItem(PLAYER_PREFS) || "null"); } catch (e) { found = null; }
        found = found && typeof found === "object" ? found : {};
        return {
            // On by default: a generated clip is a few seconds long, and
            // watching it again is the usual thing to want.
            loop: found.loop !== false,
            muted: found.muted === true,
            rate: PLAYER_RATES.indexOf(found.rate) >= 0 ? found.rate : 1,
            volume: typeof found.volume === "number" && found.volume >= 0 && found.volume <= 1 ? found.volume : 1
        };
    }

    function savePlayerPrefs(video) {
        try {
            window.localStorage.setItem(PLAYER_PREFS, JSON.stringify({
                loop: !!video.loop, muted: !!video.muted, rate: video.playbackRate || 1,
                volume: Math.round((isFinite(video.volume) ? video.volume : 1) * 100) / 100
            }));
        } catch (e) { /* memory only; the player still works */ }
    }

    //: A press of up or down on the keyboard moves the volume by this much.
    const VOLUME_STEP = 0.1;
    //: How long the volume's level is shown after it changed.
    const VOLUME_SHOWN_MS = 1500;

    /** Silent: muted, or the volume all the way down. */
    function silent(video) { return !!video.muted || !(video.volume > 0); }

    /**
     * The volume up or down a step, from the keyboard: "up down for audio
     * volume". Up from silence is sound again; down to nothing is silence
     * without the mute, so up brings it back. Remembered, as mute is.
     */
    function stepVolume(controls, direction) {
        const video = controls.video;
        const from = video.muted ? (direction > 0 ? 0 : video.volume) : video.volume;
        const to = Math.round(Math.max(0, Math.min(1, (from || 0) + direction * VOLUME_STEP)) * 100) / 100;
        if (direction > 0) { video.muted = false; }
        video.volume = to;
        savePlayerPrefs(video);
        showVolume(controls);
        return to;
    }

    /** The level said beside the time for a moment, and to a screen reader. */
    function showVolume(controls) {
        const video = controls.video;
        controls.level.textContent = silent(video) ? "Muted" : "Volume " + Math.round(video.volume * 100) + "%";
        controls.level.hidden = false;
        clearTimeout(controls.levelTimer);
        controls.levelTimer = setTimeout(function () { controls.level.hidden = true; }, VOLUME_SHOWN_MS);
    }

    //: The glyphs, as SVG paths filled with the button's own text colour -
    //: which is what lets them follow a night theme, where an emoji would
    //: be the same colourful picture on every theme and every phone.
    const PLAYER_ICONS = {
        play: "M8 5v14l11-7z",
        pause: "M6 5h4v14H6zM14 5h4v14h-4z",
        restart: "M12 5V2L7 6l5 4V7a5 5 0 1 1-5 5H5a7 7 0 1 0 7-7z",
        back: "M6 6h2v12H6zM9.5 12L18 18V6z",
        forward: "M16 6h2v12h-2zM6 18l8.5-6L6 6z",
        loop: "M7 7h10v3l4-4-4-4v3H5v6h2zM17 17H7v-3l-4 4 4 4v-3h12v-6h-2z",
        sound: "M3 9v6h4l5 5V4L7 9zM16.5 12A4.5 4.5 0 0 0 14 8v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z",
        muted: "M3 9v6h4l5 5V4L7 9zM16 9.4l1.4-1.4L19.5 10l2.1-2.1L23 9.4 20.9 11.5 23 13.6l-1.4 1.4-2.1-2.1-2.1 2.1L16 13.6l2.1-2.1z",
        full: "M5 5h5v2H7v3H5zM14 5h5v5h-2V7h-3zM5 14h2v3h3v2H5zM17 14h2v5h-5v-2h3z",
        // Sliders: a video's settings, sent to WanGP to be loaded there.
        settings: "M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z",
        // Lines with a pen: a video's prompt and LoRAs alone, sent to WanGP.
        prompt: "M3 10h11v2H3v-2zm0-2h11V6H3v2zm0 6h7v-2H3v2zm15.01-3.13.71-.71a1 1 0 0 1 1.41 0l.71.71a1 1 0 0 1 0 1.41l-.71.71-2.12-2.12zm-.71.71-5.3 5.3V21h2.12l5.3-5.3-2.12-2.12z",
        // A bin: the video deleted from disk, once confirmed.
        trash: "M6 19a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7H6zM19 4h-3.5l-1-1h-5l-1 1H5v2h14z",
        exit: "M8 5h2v5H5V8h3zM14 5h2v3h3v2h-5zM5 14h5v5H8v-3H5zM14 14h5v2h-3v3h-2z"
    };

    function playerIcon(name) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", PLAYER_ICONS[name] || "");
        path.setAttribute("fill", "currentColor");
        svg.appendChild(path);
        return svg;
    }

    //: The same reason the tiles are pinned (see the theme note in CLAUDE.md):
    //: a theme's rule about `button` reaches these too, and a control that a
    //: theme can squash is a control a finger can miss.
    const CONTROL_GEOMETRY = {
        "display": "inline-flex",
        "align-items": "center",
        "justify-content": "center",
        "box-sizing": "border-box",
        "width": "44px",
        "min-width": "44px",
        "height": "44px",
        "padding": "0",
        "margin": "0",
        "flex": "0 0 auto"
    };

    function playerButton(name, label, onPress) {
        const button = el("button", "minipaint-clip-player-button");
        button.type = "button";
        button.dataset.control = name;
        button.setAttribute("aria-label", label);
        button.title = label;
        button.appendChild(playerIcon(name));
        pin(button, CONTROL_GEOMETRY);
        button.addEventListener("click", function (event) {
            event.stopPropagation();
            onPress(button);
        });
        return button;
    }

    /**
     * A control shown or not. ``hidden`` alone is not enough: the control's
     * display is pinned inline (CONTROL_GEOMETRY), and an inline declaration
     * marked important outranks the stylesheet's ``[hidden]`` rule, so a
     * hidden Send to WanGP still showed - and answered - on a WebM.
     */
    function showControl(button, shown) {
        button.hidden = !shown;
        pin(button, { "display": shown ? CONTROL_GEOMETRY.display : "none" });
    }

    function setIcon(button, name, label) {
        button.replaceChildren(playerIcon(name));
        button.setAttribute("aria-label", label);
        button.title = label;
    }

    /** `m:ss.t` - to the tenth, because the clips are seconds long. */
    function clock(seconds) {
        const value = isFinite(seconds) && seconds > 0 ? seconds : 0;
        const minutes = Math.floor(value / 60);
        const rest = value - minutes * 60;
        return minutes + ":" + (rest < 10 ? "0" : "") + rest.toFixed(1);
    }

    /** Stop the clock only if it is this video's. An event from a video that
     *  has just been replaced arrives after its successor started, and must
     *  not stop the successor's clock. */
    function stopClockFor(video) {
        if (S.outputs.clock && S.outputs.clock.video === video) { stopClock(); }
    }

    function stopClock() {
        const running = S.outputs.clock;
        S.outputs.clock = null;
        if (!running) { return; }
        try {
            if (running.kind === "video" && running.video.cancelVideoFrameCallback) {
                running.video.cancelVideoFrameCallback(running.handle);
            } else if (running.kind === "frame") {
                window.cancelAnimationFrame(running.handle);
            }
        } catch (e) { /* already stopped */ }
    }

    /** Draw where the video is. Writes only; never reads layout. */
    function drawTime(controls) {
        const video = controls.video;
        const duration = isFinite(video.duration) ? video.duration : 0;
        if (!controls.scrubbing) {
            controls.scrub.max = String(duration || 0);
            controls.scrub.value = String(video.currentTime || 0);
            controls.scrub.style.setProperty("--minipaint-clip-played",
                (duration ? (100 * video.currentTime / duration) : 0).toFixed(2) + "%");
        }
        const shown = clock(video.currentTime) + " / " + clock(duration);
        if (shown !== controls.shown) {
            controls.shown = shown;
            controls.time.textContent = shown;
        }
    }

    /** Follow the video frame by frame while it plays, and not otherwise. */
    function startClock(controls) {
        stopClock();
        const video = controls.video;
        const running = { video: video, kind: "", handle: 0 };
        S.outputs.clock = running;
        const useFrames = typeof video.requestVideoFrameCallback === "function";
        const tick = function (now, meta) {
            if (S.outputs.clock !== running || S.outputs.player !== video || video.paused) { return; }
            // The length of a frame, learned from the frames themselves: the
            // smallest step between two presented frames is one frame.
            if (meta && typeof meta.mediaTime === "number") {
                if (controls.lastMedia !== undefined) {
                    const step = meta.mediaTime - controls.lastMedia;
                    if (step > 0.004 && (!controls.frame || step < controls.frame)) { controls.frame = step; }
                }
                controls.lastMedia = meta.mediaTime;
            }
            drawTime(controls);
            running.kind = useFrames ? "video" : "frame";
            running.handle = useFrames ? video.requestVideoFrameCallback(tick)
                                       : window.requestAnimationFrame(tick);
        };
        running.kind = useFrames ? "video" : "frame";
        running.handle = useFrames ? video.requestVideoFrameCallback(tick) : window.requestAnimationFrame(tick);
    }

    function togglePlay(controls) {
        const video = controls.video;
        if (video.paused || video.ended) {
            const started = video.play();
            if (started && typeof started.catch === "function") {
                started.catch(function () { drawPlay(controls); });
            }
        } else {
            video.pause();
        }
    }

    function drawPlay(controls) {
        const playing = !controls.video.paused && !controls.video.ended;
        setIcon(controls.play, playing ? "pause" : "play", playing ? "Pause" : "Play");
        controls.root.classList.toggle("minipaint-clip-player-playing", playing);
    }

    function stepFrame(controls, direction, seconds) {
        const video = controls.video;
        if (!video.paused) { video.pause(); }
        const step = seconds || controls.frame || FRAME_FALLBACK;
        const duration = isFinite(video.duration) ? video.duration : 0;
        const target = Math.max(0, Math.min(duration || Infinity, (video.currentTime || 0) + direction * step));
        video.currentTime = target;
        drawTime(controls);
    }

    /** Whatever is full screen, the player's or not. */
    function fullscreenNow() {
        return document.fullscreenElement || document.webkitFullscreenElement || null;
    }

    /**
     * Is the stage what is full screen? Only that is the player's.
     *
     * The page itself can be full screen too - the Forge Assistant's focus
     * mode asks for the whole document - and a player that took any full
     * screen for its own ended that one: its button "left" the page's full
     * screen instead of entering its own, its icon said Leave, and closing
     * the view or picking another output took the page out of full screen,
     * and focus mode with it. Stacked on the page's, the stage's own full
     * screen comes off by itself and leaves the page's where it was.
     */
    function inFullscreen() {
        const now = fullscreenNow();
        return !!now && now === S.outputs.stage;
    }

    function leaveFullscreen() {
        if (!inFullscreen()) { return; }
        try {
            const leave = document.exitFullscreen || document.webkitExitFullscreen;
            if (leave) { leave.call(document); }
        } catch (e) { /* the browser left it already */ }
    }

    /** The stage, not the video: in full screen the controls are still ours. */
    function toggleFullscreen(controls) {
        if (inFullscreen()) { leaveFullscreen(); return; }
        const stage = S.outputs.stage;
        const enter = stage && (stage.requestFullscreen || stage.webkitRequestFullscreen);
        try {
            if (enter) {
                const done = enter.call(stage);
                if (done && typeof done.catch === "function") { done.catch(function () { /* refused */ }); }
            } else if (controls.video.webkitEnterFullscreen) {
                // iOS: only the video itself can go full screen, with the
                // system's own controls. Better that than nothing.
                controls.video.webkitEnterFullscreen();
            }
        } catch (e) { /* refused; the button stays where it is */ }
    }

    function nextRate(rate) {
        const index = PLAYER_RATES.indexOf(rate);
        return PLAYER_RATES[(index + 1) % PLAYER_RATES.length];
    }

    function rateLabel(rate) {
        return (rate === 0.25 ? "\u00bc" : rate === 0.5 ? "\u00bd" : String(rate)) + "\u00d7";
    }

    /** The control bar for one video. */
    function buildPlayer(video, item) {
        const prefs = playerPrefs();
        video.loop = prefs.loop;
        video.muted = prefs.muted;
        // The default as well as the rate: loading a source puts the rate
        // back to the default, so a rate set on its own lasts only until the
        // file arrives.
        video.defaultPlaybackRate = prefs.rate;
        video.playbackRate = prefs.rate;
        video.volume = prefs.volume;

        const root = el("div", "minipaint-clip-player");
        root.setAttribute("role", "group");
        root.setAttribute("aria-label", "Video controls");
        const controls = { video: video, root: root, scrubbing: false, frame: 0, shown: "" };

        const line = el("div", "minipaint-clip-player-line");
        const scrub = el("input", "minipaint-clip-player-scrub");
        scrub.type = "range";
        scrub.min = "0";
        scrub.max = "0";
        scrub.step = "any";
        scrub.value = "0";
        scrub.setAttribute("aria-label", "Position in the video");
        const time = el("span", "minipaint-clip-player-time", "0:00.0 / 0:00.0");
        const level = el("span", "minipaint-clip-player-volume", "");
        level.hidden = true;
        level.setAttribute("aria-live", "polite");
        line.appendChild(scrub);
        line.appendChild(time);
        line.appendChild(level);
        root.appendChild(line);
        Object.assign(controls, { scrub: scrub, time: time, level: level, levelTimer: 0 });

        // Scrubbing: the thumb belongs to the finger while it is held. A
        // coarse seek while dragging, where the browser offers one, and an
        // exact one where it is let go.
        const seek = function (exact) {
            const target = Number(scrub.value) || 0;
            try {
                if (!exact && typeof video.fastSeek === "function") { video.fastSeek(target); }
                else { video.currentTime = target; }
            } catch (e) { /* not seekable yet */ }
            scrub.style.setProperty("--minipaint-clip-played",
                (Number(scrub.max) ? (100 * target / Number(scrub.max)) : 0).toFixed(2) + "%");
        };
        scrub.addEventListener("pointerdown", function () { controls.scrubbing = true; });
        scrub.addEventListener("input", function () { controls.scrubbing = true; seek(false); });
        scrub.addEventListener("change", function () { seek(true); controls.scrubbing = false; drawTime(controls); });
        scrub.addEventListener("pointerup", function () { controls.scrubbing = false; });
        scrub.addEventListener("click", function (event) { event.stopPropagation(); });

        const row = el("div", "minipaint-clip-player-row");
        const restart = playerButton("restart", "Back to the start", function () {
            video.currentTime = 0;
            drawTime(controls);
        });
        const back = playerButton("back", "One frame back", function () { stepFrame(controls, -1); });
        const play = playerButton("play", "Play", function () { togglePlay(controls); });
        play.classList.add("minipaint-clip-player-main");
        const forward = playerButton("forward", "One frame forward", function () { stepFrame(controls, 1); });
        const loop = playerButton("loop", "Loop", function () {
            video.loop = !video.loop;
            loop.setAttribute("aria-pressed", String(video.loop));
            savePlayerPrefs(video);
        });
        loop.setAttribute("aria-pressed", String(video.loop));
        const sound = playerButton(silent(video) ? "muted" : "sound", silent(video) ? "Unmute" : "Mute", function () {
            // Silent by the volume rather than the mute: Unmute is sound again,
            // at half the volume, rather than a mute put on top of nothing.
            if (silent(video)) {
                video.muted = false;
                if (!(video.volume > 0)) { video.volume = 0.5; }
            } else {
                video.muted = true;
            }
            savePlayerPrefs(video);
        });
        const speed = el("button", "minipaint-clip-player-button minipaint-clip-player-speed", rateLabel(video.playbackRate));
        speed.type = "button";
        speed.dataset.control = "speed";
        speed.setAttribute("aria-label", "Playback speed " + video.playbackRate);
        speed.title = "Playback speed";
        pin(speed, Object.assign({}, CONTROL_GEOMETRY, { "width": "auto", "min-width": "52px", "padding": "0 8px" }));
        speed.addEventListener("click", function (event) {
            event.stopPropagation();
            const rate = nextRate(video.playbackRate);
            video.defaultPlaybackRate = rate;
            video.playbackRate = rate;
            savePlayerPrefs(video);
        });
        const full = playerButton("full", "Full screen", function () { toggleFullscreen(controls); });
        const canFullscreen = !!(document.fullscreenEnabled || document.webkitFullscreenEnabled
                                 || video.webkitEnterFullscreen);
        showControl(full, canFullscreen);
        // Send to WanGP: this video's settings loaded in WanGP, which then
        // shows them. Only where WanGP's loader reads a video's settings; a
        // .webm or an .m4v carries none it can load, and offers no button.
        const send = playerButton("settings", "Send to WanGP: load this video's settings there", function (button) {
            sendSettings(item, button);
        });
        send.classList.add("minipaint-clip-player-send");
        showControl(send, settingsReadable(item));
        // Send prompt & LoRAs: the same video's prompt and LoRAs alone, over
        // the rest of WanGP's form as it stands - "a separate action than
        // sending the whole thing".
        const words = playerButton("prompt", "Send prompt & LoRAs to WanGP: only this video's prompt and LoRAs, "
                                   + "over everything else WanGP shows", function (button) {
            sendPromptAndLoras(item, button);
        });
        words.classList.add("minipaint-clip-player-words");
        showControl(words, settingsReadable(item));
        // Delete from disk, last in the row and asked again in a dialog
        // first: "I need the ability to delete from disk in clip board view
        // output videos. Add a delete button with confirmation dialogue to the
        // video playback controls".
        const remove = playerButton("trash", "Delete from disk", function () { confirmDelete(item); });
        remove.classList.add("minipaint-clip-player-delete");
        for (const button of [restart, back, play, forward, loop, sound, speed, send, words, full, remove]) { row.appendChild(button); }
        root.appendChild(row);
        Object.assign(controls, { play: play, loop: loop, sound: sound, speed: speed, full: full, send: send,
                                  words: words, remove: remove });

        video.addEventListener("play", function () { drawPlay(controls); startClock(controls); });
        video.addEventListener("pause", function () { drawPlay(controls); stopClockFor(video); drawTime(controls); });
        video.addEventListener("ended", function () { drawPlay(controls); stopClockFor(video); drawTime(controls); });
        for (const name of ["loadedmetadata", "durationchange", "seeked", "timeupdate"]) {
            video.addEventListener(name, function () {
                // While playing the frame loop draws; these are for a paused
                // video that is being moved by hand.
                if (video.paused) { drawTime(controls); }
            });
        }
        video.addEventListener("volumechange", function () {
            setIcon(sound, silent(video) ? "muted" : "sound", silent(video) ? "Unmute" : "Mute");
        });
        // Drawn from the event, saved only from the press: the browser changes
        // the rate itself when a source loads, and that is not a preference.
        video.addEventListener("ratechange", function () {
            speed.textContent = rateLabel(video.playbackRate);
            speed.setAttribute("aria-label", "Playback speed " + video.playbackRate);
        });
        const onFullscreen = function () {
            const on = inFullscreen();
            setIcon(full, on ? "exit" : "full", on ? "Leave full screen" : "Full screen");
            if (S.outputs.stage) { S.outputs.stage.classList.toggle("minipaint-clip-output-full", on); }
        };
        document.addEventListener("fullscreenchange", onFullscreen);
        document.addEventListener("webkitfullscreenchange", onFullscreen);
        controls.forget = function () {
            clearTimeout(controls.levelTimer);
            document.removeEventListener("fullscreenchange", onFullscreen);
            document.removeEventListener("webkitfullscreenchange", onFullscreen);
        };
        drawPlay(controls);
        drawTime(controls);
        return controls;
    }

    /** The keys a player answers to while the view is open. */
    function playerKey(event) {
        const controls = S.outputs.controls;
        if (!controls || !outputsOnScreen() || typedIn(pressedIn(event))) { return false; }
        // Left and right are the previous and the next video, the view's
        // (`outputsKey`); with Shift they are a second each way, and a frame
        // each way is , and . - the keys every web player gives it.
        const key = event.key;
        if (key === " " || key === "k" || key === "K") { togglePlay(controls); }
        else if (key === "ArrowUp") { stepVolume(controls, 1); }
        else if (key === "ArrowDown") { stepVolume(controls, -1); }
        else if (key === "ArrowLeft" && event.shiftKey) { stepFrame(controls, -1, 1); }
        else if (key === "ArrowRight" && event.shiftKey) { stepFrame(controls, 1, 1); }
        else if (key === "," || key === "<") { stepFrame(controls, -1); }
        else if (key === "." || key === ">") { stepFrame(controls, 1); }
        else if (key === "l" || key === "L") { controls.loop.click(); }
        else if (key === "m" || key === "M") { controls.sound.click(); }
        else if (key === "f" || key === "F") { toggleFullscreen(controls); }
        else { return false; }
        event.preventDefault();
        event.stopPropagation();
        // In full screen a key shows the controls, as a tap does, so what it
        // changed can be seen.
        wakeStage();
        return true;
    }

    //: How far outside the strip a tile is loaded, and how far past that it
    //: is let go again. Two numbers rather than one so a tile resting near
    //: the edge is not attached and detached on every pixel of scroll.
    const TILE_NEAR = "200px";
    const TILE_FAR = "600px";

    /** Attach a strip tile's media only while it is near the strip's window,
     * and let it go again when it is not.
     *
     * A page of outputs is sixty items (``PAGE_SIZE``), and a video tile is a
     * `<video>`: the browser opens a connection, range-requests the header and
     * enough of the file to paint the frame at ``#t=1``, and spins up a
     * decoder for it. Sixty of those at once is sixty decoders competing for
     * CPU and - worse - for the six HTTP/1.1 connections this origin has,
     * which the page has already spent most of on streams that never close
     * (see the connection-starvation note in CLAUDE.md). The stage player's
     * own range requests queue behind all of it, which is what choppy
     * playback *is* here: the video is not slow to decode, it is slow to
     * arrive.
     *
     * `loading="lazy"` would do this for a picture and does nothing at all for
     * a video, so the videos are what this is for; pictures go through it too
     * so that one rule covers the strip.
     */
    function watchTiles(strip) {
        const tiles = Array.from(strip.querySelectorAll(".minipaint-clip-output-tile"));
        const mediaOf = function (tile) {
            return tile.querySelector(".minipaint-clip-output-thumb");
        };
        if (typeof IntersectionObserver !== "function") {
            // Nothing to be clever with: every tile loads, as it always did.
            for (const tile of tiles) { attachTile(mediaOf(tile)); }
            return;
        }
        // One pair of observers for the whole strip, not a pair per tile:
        // sixty tiles is a hundred and twenty observers for one question.
        //
        // Wired after the strip is in the document, because `rootMargin` is
        // measured against the root's own box and a root that is not laid out
        // has none - which is the difference between loading a tile a little
        // early and never loading it at all.
        const near = new IntersectionObserver(function (entries) {
            for (const entry of entries) {
                if (entry.isIntersecting) { attachTile(mediaOf(entry.target)); }
            }
        }, { root: strip, rootMargin: TILE_NEAR });
        const far = new IntersectionObserver(function (entries) {
            for (const entry of entries) {
                if (!entry.isIntersecting) { detachTile(mediaOf(entry.target)); }
            }
        }, { root: strip, rootMargin: TILE_FAR });
        for (const tile of tiles) { near.observe(tile); far.observe(tile); }
        S.outputs.watchers = [near, far];
    }

    function attachTile(media) {
        if (!media || media.getAttribute("src")) { return; }
        const wanted = media.dataset.src;
        if (wanted) { media.setAttribute("src", wanted); }
    }

    function detachTile(media) {
        if (!media || !media.getAttribute("src")) { return; }
        media.removeAttribute("src");
        // A `<video>` holds its decoder and its buffered bytes until it is
        // told to look again. Without this the element is quiet but the cost
        // of it is still on the page.
        if (media.tagName === "VIDEO" && typeof media.load === "function") {
            try { media.load(); } catch (e) { /* already torn down */ }
        }
    }

    /** Let go of every tile in the strip that is being replaced. */
    function stopTiles() {
        for (const observer of S.outputs.watchers || []) {
            try { observer.disconnect(); } catch (e) { /* already gone */ }
        }
        S.outputs.watchers = [];
        const strip = S.outputs.strip;
        if (!strip) { return; }
        for (const media of Array.from(strip.querySelectorAll(".minipaint-clip-output-thumb"))) {
            detachTile(media);
        }
    }

    /**
     * Load: put the recipe that made this output back into the composer.
     *
     * The recipe is the output's own - the ledger keeps it from the job that
     * made the file (``outputs``) - so a video can be loaded whoever asked
     * for it and however long ago: one the server generated while nobody
     * watched, one the gallery's popup asked for, an LTX 2.3 or 2.5 run that
     * outlasted the queue's two minutes. It goes through the hidden box the
     * server's `history_action` reads, as the Queue Send History's own Load
     * does, because what it changes - the slot cards - is rendered there:
     * the prompt as it was typed, never the enhanced one, each picture that
     * is still in the library, and "Use WanGP" for what was inherited or has
     * gone. It queues nothing. The view closes, because the composer is what
     * it has just changed.
     *
     * An output with no recipe - made before recipes were kept, with no
     * history record either - says so rather than offering a button that
     * would do nothing.
     */
    /** A file matched to one of this tab's requests by when it was written,
     *  rather than named by WanGP. Never a video only the folder knows: it was
     *  not matched to anything, so there is nothing to call a guess. */
    function guessedOutput(item) { return !!item && item.source !== "folder" && !item.exact; }

    function loadButton(item) {
        const button = el("button", "minipaint-clip-output-load", "Load");
        button.type = "button";
        if (!item.recipe) {
            button.disabled = true;
            button.title = item.source === "folder"
                ? "Made in WanGP, not requested from this tab, so there is no request to load here. "
                  + "Send to WanGP, in the player's bar, loads its settings in WanGP."
                : "No recipe was kept for this output, so there is nothing to load.";
            return button;
        }
        button.title = "Put this output's prompt, as it was typed, and its pictures back in the request, to generate again. Nothing is queued.";
        button.addEventListener("click", function (event) {
            event.stopPropagation();
            loadRecipe(item);
        });
        return button;
    }

    //: The videos WanGP's settings loader reads (its get_settings_from_file):
    //: the containers it writes its settings into. A picture has no player.
    const SETTINGS_VIDEO_SUFFIXES = [".mp4", ".mkv", ".mov"];
    //: How long the server may take to write the note that names the video.
    const OUTPUT_SETTINGS_TIMEOUT_MS = 15000;
    //: What a refused load says, by its code, where the WanGP tab's own
    //: sentence is about a picture's send (HANDOFF_NOT_FOUND) or is not
    //: what to do next (IFRAME_NOT_READY). Anything else says the tab's.
    const SETTINGS_REFUSALS = {
        IFRAME_NOT_READY: "WanGP's page is not open in this browser yet. Open the WanGP tab once, then send again.",
        HANDOFF_NOT_FOUND: "the video is no longer where WanGP can read it. Refresh View Outputs and try again.",
        HANDOFF_INVALID_ID: "WanGP would not read that file."
    };

    function settingsReadable(item) {
        const name = String((item && item.name) || "").toLowerCase();
        return SETTINGS_VIDEO_SUFFIXES.some(function (suffix) { return name.endsWith(suffix); });
    }

    /**
     * Send to WanGP: one video's settings loaded in WanGP, and the WanGP tab
     * opened on them.
     *
     * Asked for: "the ability to send a video from this view to wan2gp to
     * load its settings ... a new send button in the playback controls bar.
     * Sending should open wan2gp tab to the newly loaded settings!" Two
     * steps, each bounded. The server writes a note naming the file and
     * answers with the note's id - this page holds the output's id and
     * nothing else, so no path is ever in it - and the WanGP tab hands that
     * id to its page, whose bridge loads the file through WanGP's own loader,
     * the way WanGP's Load Settings box does: the model, the prompt, every
     * setting, and a video's source pictures (``minipaintWanGP.loadSettings``,
     * which saves the form on WanGP's screen first, as WanGP's box does).
     * Only once WanGP has said it loaded them does the view close and the
     * WanGP tab open; a refusal stays here and says why. A second press while
     * one is going is the same press.
     */
    function sendSettings(item, button) {
        return sendOutputToWanGP(item, button, false);
    }

    /**
     * Send prompt & LoRAs: one video's prompt and LoRAs alone, over the rest
     * of WanGP's form as it stands.
     *
     * Asked for: "the ability from the view outputs to be able to just send
     * the prompt and not the whole video, image, reference, first image. I
     * just want to send the prompt and the LoRa over ... Make this a separate
     * action than sending the whole thing", and "I just want the prompt and
     * the LoRAs to override whatever is in wan2GP." The same two bounded
     * steps as Send to WanGP - the note naming the video, then the WanGP
     * tab's page - with ``minipaintWanGP.loadPromptAndLoras`` in place of the
     * whole load: WanGP's model, its other settings and its pictures stay as
     * they are, and the video's prompt and LoRAs replace the page's. The view
     * closes on the WanGP tab as Send to WanGP's does - unless a LoRA the
     * video used is not in WanGP's LoRA folder for the model on its page,
     * which WanGP would refuse to generate with: then the view stays and says
     * how many.
     */
    function sendPromptAndLoras(item, button) {
        return sendOutputToWanGP(item, button, true);
    }

    function sendOutputToWanGP(item, button, wordsOnly) {
        if (!item || S.outputs.sending) { return Promise.resolve(false); }
        const wangp = window.minipaintWanGP;
        const call = wangp && (wordsOnly ? wangp.loadPromptAndLoras : wangp.loadSettings);
        const what = wordsOnly ? "its prompt and LoRAs" : "its settings";
        if (typeof call !== "function") {
            toast("The WanGP tab is not on this page, so there is nowhere to send " + what + ".", true);
            return Promise.resolve(false);
        }
        S.outputs.sending = true;
        if (button) { button.disabled = true; button.setAttribute("aria-busy", "true"); }
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        const limit = setTimeout(function () { if (controller) { controller.abort(); } }, OUTPUT_SETTINGS_TIMEOUT_MS);
        note("outputs: " + (wordsOnly ? "prompt and LoRAs" : "settings") + " of " + String(item.id).slice(0, 8) + " to WanGP");
        return fetch(OUTPUTS_FILE_PREFIX + encodeURIComponent(item.id) + "/settings", {
            method: "POST", credentials: "same-origin", cache: "no-store",
            signal: controller ? controller.signal : undefined
        }).then(function (response) {
            return response.json().catch(function () { return { ok: false, message: "HTTP " + response.status }; });
        }).then(function (answer) {
            clearTimeout(limit);
            if (!answer || answer.ok !== true || typeof answer.handoff_id !== "string") {
                throw new Error((answer && answer.message) || "the server would not name that video");
            }
            return call.call(wangp, answer.handoff_id);
        }).then(function (result) {
            const Its = wordsOnly ? "Its prompt and LoRAs" : "Its settings";
            if (!result || result.ok !== true) {
                const why = (result && wordsOnly && result.code === "BRIDGE_COMPONENT_INCOMPATIBLE"
                    ? "the Mini Paint bridge in WanGP is older than 1.18.0. Reinstall it from Settings → WanGP." : "")
                    || (result && SETTINGS_REFUSALS[result.code]) || (result && result.message) || "WanGP did not answer.";
                toast(Its + " were not sent: " + why, true);
                note("outputs: " + (wordsOnly ? "prompt and LoRAs" : "settings") + " not loaded ("
                     + ((result && result.code) || "no answer") + ")");
                return false;
            }
            if (!result.loaded) {
                toast(result.message || (wordsOnly ? "WanGP found no prompt or LoRAs it could load in that video."
                    : "WanGP found no settings it could load in that video."), true);
                return false;
            }
            if (wordsOnly) {
                const count = result.loras || 0;
                const lead = "Sent its prompt and " + (count ? count + (count === 1 ? " LoRA" : " LoRAs") : "no LoRAs")
                    + " to WanGP";
                if (result.missing_loras) {
                    // Stay, and say it where it was pressed: WanGP will not
                    // generate with a LoRA its folder does not have.
                    toast(lead + ", but " + result.missing_loras + " of them " + (result.missing_loras === 1 ? "is" : "are")
                          + " not in WanGP's LoRA folder for " + (result.model_type || "its model")
                          + ": WanGP will not generate until " + (result.missing_loras === 1 ? "it is" : "they are")
                          + " there or taken off.", true);
                    return true;
                }
                closeOutputs();
                if (typeof wangp.switchToWanGP === "function") { wangp.switchToWanGP(); }
                toast(lead + "; everything else is as WanGP had it.");
                return true;
            }
            closeOutputs();
            if (typeof wangp.switchToWanGP === "function") { wangp.switchToWanGP(); }
            toast("Loaded its settings in WanGP" + (result.switched
                ? ", which is switching to " + (result.model_type || "its model") + "." : "."));
            return true;
        }).catch(function (error) {
            clearTimeout(limit);
            const aborted = error && error.name === "AbortError";
            toast((wordsOnly ? "Its prompt and LoRAs" : "Its settings") + " were not sent: "
                  + (aborted ? "the server did not answer in time." : ((error && error.message) || "something went wrong.")), true);
            note("outputs: " + (wordsOnly ? "prompt and LoRAs" : "settings") + " send failed ("
                 + (aborted ? "timed out" : ((error && error.message) || error)) + ")");
            return false;
        }).finally(function () {
            S.outputs.sending = false;
            if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
        });
    }

    /* -- Delete from disk ------------------------------------------------ */
    //
    // One output's file removed from WanGP's outputs folder, after a dialog
    // that says so (`POST /minipaint-clipboard/output/<id>/delete`, the server's
    // `outputs.delete`). The dialog is drawn inside the stage, because in full
    // screen the stage is all the browser draws; it takes the keys while it is
    // up (`confirmKey`, on the window's capture phase, and `outputsKey` stands
    // back), so Space presses the button it is on rather than playing the
    // video. The player lets go of the file before the request -- on Windows a
    // file a player still has open cannot be removed -- and the request has a
    // deadline, like every other here.

    const OUTPUT_DELETE_TIMEOUT_MS = 15000;
    //: A file the server said is still held, asked once more after this long:
    //: the player has only just let go, and the server's read of it may not have
    //: ended yet.
    const OUTPUT_DELETE_RETRY_MS = 700;

    function confirmDelete(item) {
        const O = S.outputs;
        if (!item || O.confirm || O.deleting || !O.stage) { return false; }
        const video = O.player;
        const layer = el("div", "minipaint-clip-confirm");
        const dialog = el("div", "minipaint-clip-confirm-dialog");
        dialog.setAttribute("role", "alertdialog");
        dialog.setAttribute("aria-modal", "true");
        const title = el("p", "minipaint-clip-confirm-title", "Delete this video from disk?");
        title.id = "minipaint-clip-confirm-title";
        const text = el("p", "minipaint-clip-confirm-text",
                        (item.name || "This video") + " is removed from WanGP's outputs folder. This cannot be undone.");
        text.id = "minipaint-clip-confirm-text";
        dialog.setAttribute("aria-labelledby", title.id);
        dialog.setAttribute("aria-describedby", text.id);
        const message = el("p", "minipaint-clip-confirm-message");
        message.setAttribute("role", "status");
        message.hidden = true;
        const buttons = el("div", "minipaint-clip-confirm-buttons");
        const cancel = el("button", "minipaint-clip-confirm-cancel", "Cancel");
        cancel.type = "button";
        const remove = el("button", "minipaint-clip-confirm-delete", "Delete");
        remove.type = "button";
        buttons.appendChild(cancel);
        buttons.appendChild(remove);
        for (const part of [title, text, message, buttons]) { dialog.appendChild(part); }
        layer.appendChild(dialog);
        const playing = !!(video && !video.paused);
        if (playing) { try { video.pause(); } catch (e) { /* torn down */ } }
        O.confirm = { item: item, layer: layer, cancel: cancel, remove: remove, message: message,
                      playing: playing, restore: false };
        cancel.addEventListener("click", function (event) { event.stopPropagation(); closeConfirm(true); });
        remove.addEventListener("click", function (event) { event.stopPropagation(); deleteOutput(item); });
        // The backdrop is no way to delete; a press on it is Cancel.
        layer.addEventListener("click", function (event) {
            event.stopPropagation();
            if (event.target === layer && !O.deleting) { closeConfirm(true); }
        });
        window.addEventListener("keydown", confirmKey, true);
        O.stage.appendChild(layer);
        // Cancel has the focus: Enter at the dialog keeps the video.
        cancel.focus({ preventScroll: true });
        note("outputs: delete of " + String(item.id).slice(0, 8) + " asked");
        return true;
    }

    function confirmKey(event) {
        const confirm = S.outputs.confirm;
        // Another tab's keys, while the dialog waits behind it.
        if (!confirm || !outputsOnScreen()) { return; }
        if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            if (!S.outputs.deleting) { closeConfirm(true); }
            return;
        }
        if (event.key === "Tab") {
            // Between the dialog's two buttons, and nowhere else.
            event.preventDefault();
            event.stopPropagation();
            (document.activeElement === confirm.cancel ? confirm.remove : confirm.cancel).focus({ preventScroll: true });
        }
    }

    /** The dialog put away. `restore`: back to the video as it was -- after a
     *  Cancel, played again if it was playing, or shown again when a refused
     *  delete had let go of its file. */
    function closeConfirm(restore) {
        const O = S.outputs;
        const confirm = O.confirm;
        if (!confirm) { return; }
        O.confirm = null;
        window.removeEventListener("keydown", confirmKey, true);
        if (confirm.layer.parentNode) { confirm.layer.parentNode.removeChild(confirm.layer); }
        if (!restore) { return; }
        if (confirm.restore && O.chosen === confirm.item.id && O.view === "slideshow") {
            showOutput(confirm.item);
            return;
        }
        const button = O.controls && O.controls.remove;
        if (button) { button.focus({ preventScroll: true }); }
        if (confirm.playing && O.player) { O.player.play().catch(function () { /* not allowed now */ }); }
    }

    /** The press of the dialog's Delete. */
    function deleteOutput(item) {
        const O = S.outputs;
        const confirm = O.confirm;
        if (!item || O.deleting || !confirm) { return Promise.resolve(false); }
        O.deleting = true;
        confirm.cancel.disabled = true;
        confirm.remove.disabled = true;
        confirm.remove.setAttribute("aria-busy", "true");
        confirm.message.hidden = false;
        confirm.message.textContent = "Deleting\u2026";
        // Let go of the file: paused, its source taken away and loaded again
        // without one, which ends the player's reading of it. Not `stopPlayer`,
        // which leaves full screen as well.
        const video = O.player;
        stopClock();
        if (video) {
            try { video.pause(); video.removeAttribute("src"); video.load(); } catch (e) { /* torn down */ }
        }
        confirm.restore = true;
        const id8 = String(item.id).slice(0, 8);
        const ask = function () {
            const controller = typeof AbortController === "function" ? new AbortController() : null;
            const limit = setTimeout(function () { if (controller) { controller.abort(); } }, OUTPUT_DELETE_TIMEOUT_MS);
            return fetch(OUTPUTS_FILE_PREFIX + encodeURIComponent(item.id) + "/delete", {
                method: "POST", credentials: "same-origin", cache: "no-store",
                headers: { "Content-Type": "application/json" }, body: JSON.stringify({ delete: true }),
                signal: controller ? controller.signal : undefined
            }).then(function (response) {
                clearTimeout(limit);
                return response.json().catch(function () { return { ok: false, message: "HTTP " + response.status }; });
            }, function (error) {
                clearTimeout(limit);
                throw error;
            });
        };
        return ask().then(function (answer) {
            if (answer && answer.code === "OUTPUT_IN_USE") {
                return new Promise(function (resolve) { setTimeout(resolve, OUTPUT_DELETE_RETRY_MS); }).then(ask);
            }
            return answer;
        }).then(function (answer) {
            if (!answer || answer.ok !== true) {
                const refusal = new Error((answer && answer.message) || "the server did not delete it.");
                refusal.code = (answer && answer.code) || "";
                throw refusal;
            }
            note("outputs: " + id8 + " deleted from disk");
            O.deleting = false;
            closeConfirm(false);
            const next = forgetOutput(item);
            if (O.view === "slideshow") {
                if (next) { showOutput(next); } else { setOutputsView("gallery", false); }
            }
            return true;
        }).catch(function (error) {
            const aborted = error && error.name === "AbortError";
            note("outputs: delete of " + id8 + " refused (" + (aborted ? "timed out" : ((error && error.code) || "no answer")) + ")");
            O.deleting = false;
            if (O.confirm !== confirm) { return false; }
            confirm.message.textContent = "Not deleted: " + (aborted ? "the server did not answer in time."
                : ((error && error.message) || "something went wrong."));
            confirm.cancel.disabled = false;
            confirm.remove.disabled = false;
            confirm.remove.removeAttribute("aria-busy");
            confirm.cancel.focus({ preventScroll: true });
            return false;
        });
    }

    /** A deleted output taken out of the listing on the page, its poster and
     *  its tile with it, and kept out of a listing read before the delete
     *  that lands after it (by its version too: a new file at the same place
     *  is a new video). Answers the neighbour to show in its place: the next
     *  in the order on screen, or the one before when it was the last. */
    function forgetOutput(item) {
        const O = S.outputs;
        const id = item.id;
        let next = null;
        if (O.position && O.position.has(id)) {
            const at = O.position.get(id);
            next = O.items[at + 1] || O.items[at - 1] || null;
        }
        if (!O.deleted) { O.deleted = new Map(); }
        O.deleted.set(id, item.v);
        O.all = (O.all || []).filter(function (one) { return one.id !== id; });
        if (O.byId) { O.byId.delete(id); }
        const poster = O.gallery.posters.get(id);
        if (poster && poster.url) { try { URL.revokeObjectURL(poster.url); } catch (e) { /* gone already */ } }
        O.gallery.posters.delete(id);
        const cell = O.gallery.rendered.get(id);
        if (cell) {
            releaseOutputCell(cell);
            if (cell.parentNode) { cell.parentNode.removeChild(cell); }
            O.gallery.rendered.delete(id);
        }
        rearrangeOutputs(false);
        return next && next.id !== id ? next : null;
    }

    function loadRecipe(item) {
        if (!item || !item.recipe) { return false; }
        const sent = sendInput(BOXES.historyAction, "output:" + item.recipe + ":" + Date.now());
        note("outputs: load " + String(item.recipe).slice(0, 8) + (sent ? "" : " (the history box is missing)"));
        if (!sent) { return false; }
        closeOutputs();
        // The history list is re-read the way its own Load does it.
        setTimeout(function () { askQueue(null); }, 300);
        return true;
    }

    /* ------------------------------------------------------------------ */
    /* View Outputs: one ordered list, two views of it                      */
    /* ------------------------------------------------------------------ */
    //
    // Asked for: "In addition to slideshow, I want a gallery view of the
    // videos. The gallery should work much like the clipboard archives and
    // load as I slide into video. Tap to select with automatically and
    // silently play that video on loop. Double tap in gallery open to slide
    // show playback view of that item. Slider controls the same so I can
    // choose how many gallery thumbs of those videos are in column grid. Only
    // one video play back at a time on loop. Should be very easy to scroll
    // the gallery and change its sort. Also should have a random shuffle
    // function for the gallery (which should be only within our app and not
    // impact windows file system)."
    //
    // ONE LIST. The server answers every output in one listing (``?all=1``),
    // as an archive is listed, and the page holds it: it is sorted, searched
    // and shuffled HERE, so a new order is instant and nothing about it is
    // ever written anywhere - a shuffle is an order in this page, and no file
    // is renamed, moved or touched. Both views show that one list in that one
    // order: the gallery as a grid, the slideshow (the stage and the strip
    // this view always had) one at a time, stepping through it.
    //
    // THE GALLERY is the picture grid's renderer again, for videos: every
    // output a tile, only the rows near the view in the document, and each
    // tile's poster - one frame, made once on the server (``posters.py``) and
    // kept by the browser for a year - asked for in view first, three at a
    // time, a request for a tile that has left the view dropped, nothing
    // asked for while the view is flung past or the scrubber is held. A tap
    // selects a tile and plays it there, muted and on loop; a double tap (or
    // a right click, or Enter) opens it in the slideshow; a slider counts the
    // tiles per row; the scrubber on its edge moves through the whole list.
    //
    // ONE VIDEO PLAYS. The gallery's preview is one <video> element moved
    // into whichever tile is selected, and let go of - its source taken off,
    // so it fetches nothing more - when its tile leaves the drawn rows, when
    // the slideshow takes over, when the view closes and while the page is
    // hidden. The slideshow's player is let go of the same way when the
    // gallery comes back. There is never a second.

    //: The view, the order, the row and the tiles' fit, kept per browser:
    //: choices about watching, not about one video.
    const OUTPUTS_PREFS_KEY = "minipaint-outputs:v1";
    //: The shuffle's seed, kept per browser TAB: a reload keeps the order it
    //: shuffled, another tab shuffles on its own, and nothing about it leaves
    //: the page.
    const OUTPUTS_SHUFFLE_KEY = "minipaint-outputs:shuffle";
    const OUTPUT_VIEWS = [["gallery", "Gallery"], ["slideshow", "Slideshow"]];
    const OUTPUT_SORTS = [["newest", "Newest"], ["oldest", "Oldest"], ["name", "Name A–Z"],
                          ["name_desc", "Name Z–A"], ["largest", "Largest"], ["smallest", "Smallest"],
                          ["shuffle", "Shuffled"]];
    //: The whole listing is a walk of WanGP's output folder: a second on a
    //: slow disk, never a minute. Every request here has a deadline.
    const OUTPUTS_TIMEOUT_MS = 30000;
    //: A tile's square, in pixels: the slider offers the counts per row whose
    //: tiles come out between these at the gallery's width. The largest is
    //: the poster's own side, so a tile is never drawn larger than its poster.
    const OUTPUT_CELL_MIN = 96;
    const OUTPUT_CELL_MAX = 480;
    //: What a browser starts at, until a count is chosen.
    const OUTPUT_CELL_DEFAULT = 220;
    //: The name under the square, and the space between tiles.
    const OUTPUT_CELL_CAPTION = 24;
    const OUTPUT_CELL_GAP = 8;
    //: Posters: the picture grid's numbers. One is a cache read in
    //: milliseconds and a first decode in a tenth of a second.
    const POSTER_TIMEOUT_MS = 20000;
    const POSTER_TRIES = 2;
    const POSTER_CONCURRENCY = 3;
    //: Posters kept in the page as object URLs, for scrolling back.
    const POSTER_KEEP = 600;
    const OUTPUT_OVERSCAN_ROWS = 2;
    //: The slideshow's strip holds this many of the list around the one on
    //: the stage - the strip of a list of twenty thousand would be twenty
    //: thousand buttons - and is drawn again around it when the stage gets
    //: within this many of either end.
    const STRIP_WINDOW = 60;
    const STRIP_EDGE = 6;
    //: The search waits for the typing to pause.
    const OUTPUT_FIND_MS = 150;

    const OUTPUT_ICONS = {
        shuffle: "M10.59 9.17L5.41 4 4 5.41l5.17 5.17 1.42-1.41zM14.5 4l2.04 2.04L4 18.59 5.41 20 17.96 7.46 20 9.5V4h-5.5zm.33 9.41l-1.41 1.41 3.13 3.13L14.5 20H20v-5.5l-2.04 2.04-3.13-3.13z",
        prev: "M15.41 7.41L14 6l-6 6 6 6 1.41-1.41L10.83 12z",
        next: "M10 6L8.59 7.41 13.17 12l-4.58 4.59L10 18l6-6z",
        refresh: "M17.65 6.35A7.96 7.96 0 0 0 12 4a8 8 0 1 0 7.73 10h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4z",
        // A frame round a smaller one: the whole picture, fitted.
        fit: "M3 5h18v14H3zM5 7v10h14V7zM8 10h8v4H8z",
        // A frame filled: the tile filled, the picture cropped to it.
        fill: "M3 5h18v14H3z",
        slideshow: "M8 5v14l11-7z"
    };

    function outputIcon(name) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", OUTPUT_ICONS[name] || PLAYER_ICONS[name] || "");
        path.setAttribute("fill", "currentColor");
        if (name === "fit") { path.setAttribute("fill-rule", "evenodd"); }
        svg.appendChild(path);
        return svg;
    }

    //: The bar's buttons: a finger's target, pinned like the player's, a
    //: little smaller because the bar is a row of them. Their display is
    //: the stylesheet's, not pinned: an inline !important display would beat
    //: the rule that hides the ones the other view has no use for.
    const OUTPUT_TOOL_GEOMETRY = Object.assign({}, CONTROL_GEOMETRY, { "width": "38px", "min-width": "38px", "height": "38px" });
    delete OUTPUT_TOOL_GEOMETRY.display;

    function outputTool(name, label, onPress) {
        const button = el("button", "minipaint-clip-output-tool");
        button.type = "button";
        button.dataset.control = name;
        button.setAttribute("aria-label", label);
        button.title = label;
        button.appendChild(outputIcon(name));
        pin(button, OUTPUT_TOOL_GEOMETRY);
        button.addEventListener("click", function (event) {
            event.stopPropagation();
            onPress(button);
        });
        return button;
    }

    /* -- what is kept about watching ------------------------------------ */

    function outputPrefs() {
        let found = null;
        try { found = JSON.parse(window.localStorage.getItem(OUTPUTS_PREFS_KEY) || "null"); } catch (e) { found = null; }
        found = found && typeof found === "object" ? found : {};
        const count = Number(found.perRow);
        return {
            view: found.view === "slideshow" ? "slideshow" : "gallery",
            sort: OUTPUT_SORTS.some(function (one) { return one[0] === found.sort; }) ? found.sort : "newest",
            perRow: isFinite(count) && count >= 1 ? Math.round(count) : 0,
            fit: found.fit === "fill" ? "fill" : "fit"
        };
    }

    function saveOutputPrefs(changes) {
        const kept = Object.assign(outputPrefs(), changes || {});
        try { window.localStorage.setItem(OUTPUTS_PREFS_KEY, JSON.stringify(kept)); } catch (e) { /* memory only */ }
    }

    /** The shuffle's seed: the tab's, or a new one. Never 0. */
    function shuffleSeed(fresh) {
        let seed = 0;
        if (!fresh) {
            try { seed = Number(window.sessionStorage.getItem(OUTPUTS_SHUFFLE_KEY)) >>> 0; } catch (e) { seed = 0; }
        }
        if (!seed) {
            seed = (Math.floor(Math.random() * 4294967295) >>> 0) || 1;
            try { window.sessionStorage.setItem(OUTPUTS_SHUFFLE_KEY, String(seed)); } catch (e) { /* memory only */ }
        }
        return seed;
    }

    /**
     * Where an output falls in a shuffle: a number made of the seed and its
     * id, the same pair always the same number. So a shuffled list is the
     * same list after a search narrows it or a re-read adds to it - the
     * outputs keep their places among each other - and a new seed is a new
     * shuffle of everything.
     */
    function shuffleKey(seed, id) {
        let hash = (2166136261 ^ seed) >>> 0;
        for (let i = 0; i < id.length; i += 1) {
            hash ^= id.charCodeAt(i);
            hash = Math.imul(hash, 16777619) >>> 0;
        }
        hash ^= hash >>> 15;
        hash = Math.imul(hash, 2246822507) >>> 0;
        hash ^= hash >>> 13;
        hash = Math.imul(hash, 3266489909) >>> 0;
        hash ^= hash >>> 16;
        return hash >>> 0;
    }

    let outputCollator = null;
    function compareNames(a, b) {
        if (!outputCollator) {
            try { outputCollator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" }); } catch (e) { outputCollator = false; }
        }
        const by = outputCollator ? outputCollator.compare(a.name, b.name) : (a.name < b.name ? -1 : a.name > b.name ? 1 : 0);
        return by || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    }

    /** Newest first, as the server lists them: by time, then by id. */
    function outputNewest(a, b) {
        if (a.at !== b.at) { return b.at - a.at; }
        return a.id < b.id ? 1 : a.id > b.id ? -1 : 0;
    }

    function outputHaystack(item) {
        if (item.find === undefined) {
            item.find = [item.name, item.prompt, item.written, item.model].filter(Boolean).join("\n").toLowerCase();
        }
        return item.find;
    }

    /**
     * The list both views show: the listing, narrowed by the search and put
     * in the chosen order. Every word typed must be in the name, the prompt
     * (as typed or as written) or the model.
     */
    function arrangeOutputs() {
        const O = S.outputs;
        const words = String(O.filter || "").toLowerCase().split(/\s+/).filter(Boolean);
        const list = words.length
            ? O.all.filter(function (item) {
                const hay = outputHaystack(item);
                return words.every(function (word) { return hay.indexOf(word) >= 0; });
            })
            : O.all.slice();
        const sort = O.sort;
        if (sort === "oldest") { list.sort(function (a, b) { return outputNewest(b, a); }); }
        else if (sort === "name") { list.sort(compareNames); }
        else if (sort === "name_desc") { list.sort(function (a, b) { return compareNames(b, a); }); }
        else if (sort === "largest") { list.sort(function (a, b) { return (b.size - a.size) || outputNewest(a, b); }); }
        else if (sort === "smallest") { list.sort(function (a, b) { return (a.size - b.size) || outputNewest(a, b); }); }
        else if (sort === "shuffle") {
            const seed = O.seed || (O.seed = shuffleSeed(false));
            const keys = new Map();
            for (const item of list) { keys.set(item.id, shuffleKey(seed, item.id)); }
            list.sort(function (a, b) { return (keys.get(a.id) - keys.get(b.id)) || (a.id < b.id ? -1 : 1); });
        } else { list.sort(outputNewest); }
        O.items = list;
        O.position = new Map();
        list.forEach(function (item, index) { O.position.set(item.id, index); });
    }

    /** The listing's items as the page holds them: every field there, with
     *  what a folder video leaves out filled in empty. */
    function takeListing(answer) {
        const prefix = answer && typeof answer.prefix === "string" && answer.prefix ? answer.prefix : OUTPUTS_FILE_PREFIX;
        const items = [];
        for (const raw of (answer && answer.items) || []) {
            if (!raw || typeof raw.id !== "string" || !raw.id) { continue; }
            items.push({
                id: raw.id,
                name: String(raw.name || ""),
                kind: raw.kind === "image" ? "image" : "video",
                size: Number(raw.size) || 0,
                at: Number(raw.at) || 0,
                v: String(raw.v || ""),
                source: raw.source === "folder" ? "folder" : "request",
                exact: raw.exact === true,
                prompt: String(raw.prompt || ""),
                written: String(raw.written || ""),
                model: String(raw.model || ""),
                recipe: String(raw.recipe || ""),
                url: typeof raw.url === "string" && raw.url ? raw.url : prefix + encodeURIComponent(raw.id)
            });
        }
        return items;
    }

    function posterUrl(item) {
        return OUTPUTS_FILE_PREFIX + encodeURIComponent(item.id) + "/poster?r=" + POSTER_RECIPE
            + (item.v ? "&v=" + encodeURIComponent(item.v) : "");
    }



    function outputDate(item, withTime) {
        if (!item || !item.at) { return ""; }
        const when = new Date(item.at * 1000);
        if (isNaN(when.getTime())) { return ""; }
        try {
            return withTime
                ? when.toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
                : when.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
        } catch (e) {
            return withTime ? when.toString() : when.toDateString();
        }
    }

    /** A clip's length as a tile says it: `0:05`, `1:12`. */
    function durationText(seconds) {
        const value = isFinite(seconds) && seconds > 0 ? Math.round(seconds) : 0;
        if (!value && !(seconds > 0)) { return ""; }
        const minutes = Math.floor(value / 60);
        const rest = value - minutes * 60;
        return minutes + ":" + (rest < 10 ? "0" : "") + rest;
    }

    function outputTooltip(item) {
        const held = S.outputs.gallery.posters.get(item.id);
        const facts = [outputDate(item, true), item.size ? bytesText(item.size) : "",
                       held && held.duration > 0 ? durationText(held.duration) : ""].filter(Boolean).join(" · ");
        return [item.name, item.model, facts, guessedOutput(item) ? "matched to a request by when it was written" : ""]
            .filter(Boolean).join("\n");
    }

    /* -- the panel -------------------------------------------------------- */

    /**
     * The panel's parts, built once and kept: a bar along the top (the view,
     * the order, the shuffle, the search, the row, the fit, a re-read, what
     * is shown, Close), the gallery, and the slideshow - its stage and its
     * strip. Whichever view is not on screen is hidden and holds no media.
     */
    function outputsDom() {
        const panel = outputsPanel();
        if (!panel) { return null; }
        const O = S.outputs;
        if (O.dom && O.dom.panel === panel && panel.contains(O.dom.bar)) { return O.dom; }
        panel.innerHTML = "";
        const dom = { panel: panel, viewButtons: {} };

        const bar = el("div", "minipaint-clip-output-bar");
        const views = el("div", "minipaint-clip-output-views");
        views.setAttribute("role", "group");
        views.setAttribute("aria-label", "How the outputs are shown");
        for (const one of OUTPUT_VIEWS) {
            const button = el("button", "minipaint-clip-output-view", one[1]);
            button.type = "button";
            button.dataset.view = one[0];
            button.addEventListener("click", function (event) {
                event.stopPropagation();
                setOutputsView(one[0], true);
            });
            views.appendChild(button);
            dom.viewButtons[one[0]] = button;
        }
        bar.appendChild(views);

        const sort = el("select", "minipaint-clip-output-sort");
        sort.setAttribute("aria-label", "Order");
        sort.title = "The order of the gallery and the slideshow";
        for (const one of OUTPUT_SORTS) {
            const option = document.createElement("option");
            option.value = one[0];
            option.textContent = one[1];
            sort.appendChild(option);
        }
        sort.addEventListener("change", function () { setOutputsSort(sort.value); });
        bar.appendChild(sort);
        const shuffle = outputTool("shuffle", "Shuffle: a new random order, in this page only - no file is renamed or moved",
                                   function () { shuffleOutputs(); });
        bar.appendChild(shuffle);

        const find = el("input", "minipaint-clip-output-find");
        find.type = "search";
        find.placeholder = "Search";
        find.setAttribute("aria-label", "Search the outputs by name, prompt or model");
        find.title = "Search by name, prompt or model";
        find.autocomplete = "off";
        find.spellcheck = false;
        find.addEventListener("input", function () { scheduleFind(find.value); });
        bar.appendChild(find);

        const perRow = el("label", "minipaint-clip-output-perrow minipaint-clip-output-gallery-only");
        perRow.title = "Videos per row";
        const slider = el("input", "minipaint-clip-output-perrow-input");
        slider.type = "range";
        slider.min = "1";
        slider.max = "8";
        slider.step = "1";
        slider.setAttribute("aria-label", "Videos per row");
        const count = el("span", "minipaint-clip-output-perrow-count", "");
        slider.addEventListener("input", function () { setOutputsPerRow(Number(slider.value), true); });
        perRow.appendChild(slider);
        perRow.appendChild(count);
        bar.appendChild(perRow);

        const fit = outputTool("fit", "Fit each video in its tile", function () {
            setOutputsFit(S.outputs.fit === "fill" ? "fit" : "fill");
        });
        fit.classList.add("minipaint-clip-output-gallery-only");
        bar.appendChild(fit);

        const steps = el("div", "minipaint-clip-output-steps minipaint-clip-output-show-only");
        const prev = outputTool("prev", "Previous (← or Page Up)", function () { stepOutput(-1); });
        const place = el("span", "minipaint-clip-output-count", "");
        const next = outputTool("next", "Next (→ or Page Down)", function () { stepOutput(1); });
        steps.appendChild(prev);
        steps.appendChild(place);
        steps.appendChild(next);
        bar.appendChild(steps);

        const refresh = outputTool("refresh", "Read WanGP's output folder again", function () { askOutputs(0); });
        bar.appendChild(refresh);
        const status = el("span", "minipaint-clip-output-status", "");
        bar.appendChild(status);
        const close = el("button", "minipaint-clip-output-close", "Close");
        close.type = "button";
        close.addEventListener("click", closeOutputs);
        bar.appendChild(close);
        panel.appendChild(bar);

        const gallery = el("div", "minipaint-clip-output-gallery");
        const mount = el("div", "minipaint-clip-output-mount");
        const scroller = el("div", "minipaint-clip-output-grid");
        scroller.setAttribute("role", "listbox");
        // Focusable by the page, for the keys, and not a stop of its own in
        // the Tab order: the tiles are.
        scroller.tabIndex = -1;
        scroller.setAttribute("aria-label", "WanGP's outputs");
        const track = el("div", "minipaint-clip-output-track");
        scroller.appendChild(track);
        mount.appendChild(scroller);
        gallery.appendChild(mount);
        const detail = el("div", "minipaint-clip-output-detail");
        gallery.appendChild(detail);
        panel.appendChild(gallery);

        const show = el("div", "minipaint-clip-output-show");
        const stage = el("div", "minipaint-clip-output-stage");
        const strip = el("div", "minipaint-clip-output-strip");
        show.appendChild(stage);
        show.appendChild(strip);
        panel.appendChild(show);

        scroller.addEventListener("scroll", onOutputGridScroll, { passive: true });
        track.addEventListener("click", onOutputCellClick);
        track.addEventListener("contextmenu", onOutputCellMenu);
        strip.addEventListener("click", function (event) {
            const tile = event.target && event.target.closest ? event.target.closest("[data-output]") : null;
            if (!tile) { return; }
            const wanted = S.outputs.byId.get(tile.dataset.output);
            if (wanted) { showOutput(wanted); }
        });
        watchStageSwipe(stage);
        if (typeof ResizeObserver === "function") {
            try {
                // The panel too: it has no size while another of Forge's tabs
                // is on screen, and a video playing in a tab nobody can see
                // is still a video playing (see onOutputsShown).
                dom.resizer = new ResizeObserver(function () {
                    onOutputsShown();
                    onOutputGridResize();
                });
                dom.resizer.observe(scroller);
                dom.resizer.observe(panel);
            } catch (e) { dom.resizer = null; }
        }
        Object.assign(dom, { bar: bar, sort: sort, shuffle: shuffle, find: find, perRow: perRow, slider: slider,
                             perRowCount: count, fit: fit, steps: steps, prev: prev, place: place, next: next,
                             refresh: refresh, status: status, close: close, gallery: gallery, mount: mount,
                             scroller: scroller, track: track, detail: detail, show: show, stage: stage,
                             strip: strip, scrubber: null, empty: null });
        O.dom = dom;
        O.stage = stage;
        O.strip = strip;
        // A new panel holds none of the old tiles.
        O.gallery.rendered = new Map();
        O.stripOrder = null;
        return dom;
    }

    /** The bar's controls, said again from the state. */
    function drawOutputsBar() {
        const O = S.outputs;
        const dom = O.dom;
        if (!dom) { return; }
        dom.panel.dataset.view = O.view;
        dom.panel.dataset.fit = O.fit;
        for (const one of OUTPUT_VIEWS) {
            const on = O.view === one[0];
            dom.viewButtons[one[0]].setAttribute("aria-pressed", on ? "true" : "false");
            dom.viewButtons[one[0]].classList.toggle("minipaint-clip-output-view-on", on);
        }
        if (dom.sort.value !== O.sort) { dom.sort.value = O.sort; }
        dom.shuffle.setAttribute("aria-pressed", O.sort === "shuffle" ? "true" : "false");
        if (document.activeElement !== dom.find && dom.find.value !== (O.filter || "")) { dom.find.value = O.filter || ""; }
        const fill = O.fit === "fill";
        dom.fit.replaceChildren(outputIcon(fill ? "fill" : "fit"));
        dom.fit.setAttribute("aria-pressed", fill ? "true" : "false");
        const fitLabel = fill ? "Tiles filled, the picture cropped to them: press to fit the whole frame"
                              : "Whole frames, fitted in the tiles: press to fill the tiles";
        dom.fit.setAttribute("aria-label", fitLabel);
        dom.fit.title = fitLabel;
        dom.gallery.hidden = O.view !== "gallery";
        dom.show.hidden = O.view !== "slideshow";
        for (const node of Array.from(dom.bar.querySelectorAll(".minipaint-clip-output-gallery-only"))) { node.hidden = O.view !== "gallery"; }
        for (const node of Array.from(dom.bar.querySelectorAll(".minipaint-clip-output-show-only"))) { node.hidden = O.view !== "slideshow"; }
        drawOutputsStatus();
    }

    function countText(value) { try { return Number(value).toLocaleString(); } catch (e) { return String(value); } }

    /** What is shown, said once on the bar: how many, of how many, in what
     *  order - and where the stage is in it. */
    function drawOutputsStatus() {
        const O = S.outputs;
        const dom = O.dom;
        if (!dom) { return; }
        let text = O.message || "";
        if (O.all.length) {
            const shown = O.items.length;
            text = (O.filter ? countText(shown) + " of " + countText(O.all.length) + " match"
                             : countText(shown) + " output" + (shown === 1 ? "" : "s"))
                + (O.sort === "shuffle" ? " · shuffled here, nothing on disk moved" : "")
                + (O.truncated ? " · " + countText(O.truncated) + " more not listed" : "");
        }
        if (dom.status.textContent !== text) { dom.status.textContent = text; }
        const at = O.position.has(O.chosen) ? O.position.get(O.chosen) : -1;
        const place = at >= 0 ? countText(at + 1) + " of " + countText(O.items.length) : "";
        if (dom.place.textContent !== place) { dom.place.textContent = place; }
        dom.prev.disabled = at <= 0;
        dom.next.disabled = at < 0 || at >= O.items.length - 1;
    }

    /* -- the two views ----------------------------------------------------- */

    /**
     * Show one view, and only that one's media. ``keep`` saves it as this
     * browser's view: a press on the bar's switch is a choice, a double tap
     * into the slideshow is a visit.
     */
    function setOutputsView(view, keep) {
        const O = S.outputs;
        const wanted = view === "slideshow" ? "slideshow" : "gallery";
        if (keep) { saveOutputPrefs({ view: wanted }); }
        O.view = wanted;
        if (!outputsDom()) { return false; }
        drawOutputsBar();
        if (wanted === "gallery") {
            leaveSlideshow();
            const reveal = O.chosen;
            requestAnimationFrame(function () {
                if (!outputsOpen() || S.outputs.view !== "gallery") { return; }
                layoutOutputGrid();
                if (reveal && O.position.has(reveal)) { centreOutput(O.position.get(reveal)); }
                renderOutputGrid();
                pumpPosters(true);
                drawOutputScrubber();
                startPreview();
                try { O.dom.scroller.focus({ preventScroll: true }); } catch (e) { /* not focusable here */ }
            });
            drawOutputDetail();
        } else {
            releasePreview();
            stopPosters();
            endOutputScrub();
            const item = O.byId.get(O.chosen);
            const shown = item && O.position.has(item.id) ? item : O.items[0];
            if (shown) { showOutput(shown); } else { drawEmptyStage(); }
        }
        return true;
    }

    /** The slideshow let go of: the player stopped and its file released,
     *  the stage emptied, so nothing in a hidden view holds a video. */
    function leaveSlideshow() {
        stopPlayer();
        forgetStageWake();
        S.outputs.stageTap = null;
        if (S.outputs.controls && S.outputs.controls.forget) { S.outputs.controls.forget(); }
        S.outputs.controls = null;
        S.outputs.player = null;
        stopTiles();
        if (S.outputs.stage) { S.outputs.stage.innerHTML = ""; }
        if (S.outputs.strip) { S.outputs.strip.innerHTML = ""; }
        S.outputs.stripOrder = null;
    }

    function drawEmptyStage() {
        const O = S.outputs;
        if (!O.stage) { return; }
        leaveSlideshow();
        O.stage.appendChild(el("div", "minipaint-clip-output-empty", O.filter && O.all.length
            ? "Nothing matches the search." : (O.message || "Nothing here yet.")));
        drawOutputsStatus();
    }

    /** Double tap, a right click or Enter on a tile: that output in the
     *  slideshow. A visit, not a choice of view: Escape comes back. */
    function openSlideshowOn(id) {
        const O = S.outputs;
        if (!O.byId.has(id)) { return false; }
        O.chosen = id;
        note("outputs: the slideshow on " + String(id).slice(0, 8));
        return setOutputsView("slideshow", false);
    }

    /** One step through the list, in either view. */
    function stepOutput(by) {
        const O = S.outputs;
        if (!O.items.length) { return false; }
        const at = O.position.has(O.chosen) ? O.position.get(O.chosen) : (by > 0 ? -1 : O.items.length);
        const to = Math.max(0, Math.min(O.items.length - 1, at + by));
        if (to === at) { return false; }
        const item = O.items[to];
        if (O.view === "slideshow") { showOutput(item); } else { selectOutput(item.id, true); }
        return true;
    }

    /* -- order, search, shuffle, row, fit ----------------------------------- */

    /** The list put in a new order, or narrowed: both views drawn from it. A
     *  new order starts the gallery from the top, as the picture grid does -
     *  a place in one order means nothing in another - and leaves the stage
     *  on what it shows, the strip drawn round it. */
    function rearrangeOutputs(toTop) {
        const O = S.outputs;
        arrangeOutputs();
        if (!O.dom) { return; }
        drawOutputsBar();
        if (O.view === "gallery") {
            const scroller = O.dom.scroller;
            if (toTop && scroller) { scroller.scrollTop = 0; O.gallery.scrollTop = 0; }
            layoutOutputGrid();
            renderOutputGrid();
            pumpPosters(true);
            drawOutputScrubber();
            startPreview();
            drawOutputDetail();
        } else if (O.position.has(O.chosen)) {
            drawStrip();
            drawStageChrome();
            drawOutputsStatus();
        } else if (O.items.length) {
            showOutput(O.items[0]);
        } else {
            drawEmptyStage();
        }
    }

    function setOutputsSort(sort) {
        const O = S.outputs;
        const wanted = OUTPUT_SORTS.some(function (one) { return one[0] === sort; }) ? sort : "newest";
        O.sort = wanted;
        saveOutputPrefs({ sort: wanted });
        note("outputs: sorted " + wanted);
        rearrangeOutputs(true);
        return wanted;
    }

    /** A new shuffle: a new seed, kept for this tab, and the list in it. Only
     *  this page's order changes; nothing is written anywhere else. */
    function shuffleOutputs() {
        S.outputs.seed = shuffleSeed(true);
        return setOutputsSort("shuffle");
    }

    function scheduleFind(text) {
        const O = S.outputs;
        if (O.findTimer) { clearTimeout(O.findTimer); }
        O.findTimer = setTimeout(function () {
            O.findTimer = 0;
            setOutputsFilter(text);
        }, OUTPUT_FIND_MS);
    }

    function setOutputsFilter(text) {
        const O = S.outputs;
        const wanted = String(text || "").trim();
        if (O.findTimer) { clearTimeout(O.findTimer); O.findTimer = 0; }
        if (wanted === O.filter) { return; }
        O.filter = wanted;
        rearrangeOutputs(true);
    }

    function setOutputsFit(mode) {
        const O = S.outputs;
        O.fit = mode === "fill" ? "fill" : "fit";
        saveOutputPrefs({ fit: O.fit });
        drawOutputsBar();
        return O.fit;
    }

    /** The counts per row whose tiles come out between the two sizes at
     *  this width: the slider's limits. */
    function outputPerRowRange(room, gap) {
        const most = Math.max(1, Math.floor((room + gap) / (OUTPUT_CELL_MIN + gap)));
        const least = Math.min(most, Math.max(1, Math.ceil((room + gap) / (OUTPUT_CELL_MAX + gap))));
        return { min: least, max: most };
    }

    /** The count whose tiles are nearest the default size. */
    function outputDefaultPerRow(room, gap, range) {
        const near = Math.round((room + gap) / (OUTPUT_CELL_DEFAULT + gap));
        return Math.max(range.min, Math.min(range.max, near || 1));
    }

    /**
     * A new count per row, kept for this browser when it was chosen. The
     * output at the top of the view stays at the top of the view: a tile
     * three screens down is still three screens down, only larger or smaller.
     */
    function setOutputsPerRow(count, keep) {
        const O = S.outputs;
        const G = O.gallery;
        const wanted = Math.max(1, Math.round(Number(count) || 0));
        const scroller = O.dom ? O.dom.scroller : null;
        let anchor = -1;
        if (scroller && G.layout && G.layout.columns) {
            const step = G.layout.cellHeight + G.layout.gap;
            anchor = Math.floor(Math.max(0, scroller.scrollTop - G.layout.padTop) / step) * G.layout.columns;
        }
        G.perRowWanted = wanted;
        if (keep) { saveOutputPrefs({ perRow: wanted }); }
        const layout = layoutOutputGrid();
        if (layout && scroller && anchor >= 0) {
            scroller.scrollTop = Math.floor(anchor / layout.columns) * (layout.cellHeight + layout.gap);
            G.scrollTop = scroller.scrollTop;
        }
        renderOutputGrid();
        pumpPosters(true);
        drawOutputScrubber();
        startPreview();
        return layout ? layout.columns : 0;
    }

    /* -- the gallery's grid --------------------------------------------- */

    const OUTPUT_CELL_GEOMETRY = {
        "position": "absolute",
        "display": "flex",
        "flex-direction": "column",
        "box-sizing": "border-box",
        "margin": "0",
        "padding": "0",
        "min-width": "0",
        "max-width": "none",
        "min-height": "0",
        "max-height": "none",
        "overflow": "hidden",
        // No double-tap zoom and no wait for one: the double tap is ours.
        "touch-action": "manipulation"
    };
    const OUTPUT_BOX_GEOMETRY = {
        "position": "relative",
        "display": "block",
        "box-sizing": "border-box",
        "width": "100%",
        "flex": "1 1 auto",
        "min-width": "0",
        "min-height": "0",
        "margin": "0",
        "padding": "0",
        "overflow": "hidden"
    };
    //: The full-screen button in a tile's corner: the picture tiles' button,
    //: at the size of their smallest, which a 96 px tile still holds.
    const OUTPUT_EXPAND_GEOMETRY = {
        "position": "absolute",
        "top": "5px",
        "right": "5px",
        "left": "auto",
        "bottom": "auto",
        "box-sizing": "border-box",
        "width": "24px",
        "height": "24px",
        "min-width": "0",
        "min-height": "0",
        "margin": "0",
        "padding": "3px",
        "border-width": "1px",
        "border-style": "solid",
        "display": "flex",
        "align-items": "center",
        "justify-content": "center",
        "z-index": "2"
    };
    const OUTPUT_MEDIA_GEOMETRY = {
        "position": "absolute",
        "left": "0",
        "top": "0",
        "width": "100%",
        "height": "100%",
        "max-width": "none",
        "max-height": "none",
        "margin": "0",
        "padding": "0",
        "border-width": "0"
    };
    const OUTPUT_NAME_GEOMETRY = {
        "display": "block",
        "box-sizing": "border-box",
        "flex": "0 0 auto",
        "width": "100%",
        "height": OUTPUT_CELL_CAPTION + "px",
        "min-width": "0",
        "margin": "0",
        "white-space": "nowrap",
        "overflow": "hidden",
        "text-overflow": "ellipsis"
    };

    /**
     * The gallery worked out rather than laid out, as the picture grid is:
     * as many equal columns as the slider counts, sharing the row to the
     * pixel, a square for the poster and a line for the name - so the place
     * of tile ten thousand is a multiplication and the scroll bar knows the
     * whole height before a tile is drawn.
     */
    function layoutOutputGrid() {
        const O = S.outputs;
        const G = O.gallery;
        const dom = O.dom;
        if (!dom) { return null; }
        const scroller = dom.scroller;
        // Hidden: nothing to measure, and a layout worked out from a width of
        // nothing would be one column ten thousand rows high.
        if (!scroller.clientWidth || dom.gallery.hidden) { return G.layout; }
        const style = getComputedStyle(scroller);
        const gap = OUTPUT_CELL_GAP;
        const room = Math.max(1, scroller.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0));
        const range = outputPerRowRange(room, gap);
        const columns = Math.max(range.min, Math.min(range.max, G.perRowWanted || outputDefaultPerRow(room, gap, range)));
        const cellWidth = Math.max(1, (room - (columns - 1) * gap) / columns);
        const cellHeight = cellWidth + OUTPUT_CELL_CAPTION;
        const rows = Math.ceil(O.items.length / columns);
        const height = rows ? rows * cellHeight + (rows - 1) * gap : 0;
        G.layout = { columns: columns, rows: rows, cellWidth: cellWidth, cellHeight: cellHeight, gap: gap,
                     padTop: parseFloat(style.paddingTop) || 0, room: room, range: range, height: height };
        if (dom.track.style.getPropertyValue("height") !== height + "px") { dom.track.style.setProperty("height", height + "px", "important"); }
        dom.slider.min = String(range.min);
        dom.slider.max = String(range.max);
        dom.slider.disabled = range.min === range.max;
        if (dom.slider.value !== String(columns)) { dom.slider.value = String(columns); }
        const said = columns + " per row";
        if (dom.perRowCount.textContent !== said) { dom.perRowCount.textContent = said; }
        dom.slider.setAttribute("aria-valuetext", said);
        for (const entry of G.rendered) {
            const at = O.position.get(entry[0]);
            if (at !== undefined) { placeOutputCell(entry[1], at); }
        }
        return G.layout;
    }

    function outputGridRows() {
        const O = S.outputs;
        const layout = O.gallery.layout;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !layout || !layout.rows || O.dom.gallery.hidden) { return null; }
        const step = layout.cellHeight + layout.gap;
        const top = Math.max(0, scroller.scrollTop - layout.padTop);
        const bottom = top + Math.max(0, scroller.clientHeight);
        const first = Math.max(0, Math.min(layout.rows - 1, Math.floor(top / step)));
        const last = Math.min(layout.rows - 1, Math.max(first, Math.floor(Math.max(0, bottom - 1) / step)));
        return { first: first, last: last, step: step, screenRows: Math.max(1, last - first + 1) };
    }

    function placeOutputCell(cell, index) {
        const layout = S.outputs.gallery.layout;
        if (!layout) { return; }
        const row = Math.floor(index / layout.columns);
        const column = index % layout.columns;
        const px = function (value) { return (Math.round(value * 100) / 100) + "px"; };
        const wanted = {
            "left": px(column * (layout.cellWidth + layout.gap)),
            "top": px(row * (layout.cellHeight + layout.gap)),
            "width": px(layout.cellWidth),
            "height": px(layout.cellHeight)
        };
        for (const property in wanted) {
            if (cell.style.getPropertyValue(property) !== wanted[property]) { cell.style.setProperty(property, wanted[property], "important"); }
        }
    }

    /** One tile: a place for a poster, without the poster until its turn. */
    function buildOutputCell(item, index) {
        const O = S.outputs;
        const cell = document.createElement("button");
        cell.type = "button";
        cell.className = "minipaint-clip-output-cell";
        cell.dataset.output = item.id;
        cell.dataset.kind = item.kind;
        cell.dataset.v = item.v;
        cell.setAttribute("role", "option");
        cell.setAttribute("aria-label", item.name);
        cell.title = outputTooltip(item);
        pin(cell, OUTPUT_CELL_GEOMETRY);
        const box = el("span", "minipaint-clip-output-cell-box");
        pin(box, OUTPUT_BOX_GEOMETRY);
        // A picture: the poster's, when it arrives.
        const poster = document.createElement("img");
        poster.className = "minipaint-clip-output-cell-poster";
        poster.alt = "";
        poster.decoding = "async";
        poster.draggable = false;
        pin(poster, OUTPUT_MEDIA_GEOMETRY);
        box.appendChild(poster);
        const time = el("span", "minipaint-clip-output-cell-time", "");
        time.hidden = true;
        box.appendChild(time);
        if (guessedOutput(item)) { box.appendChild(el("span", "minipaint-clip-output-guess", "~")); }
        // Full screen, in the corner of every tile, as every picture has: a
        // span, because a button inside the tile's own button is not a thing
        // a page may have. Told apart in onOutputCellClick.
        const expand = el("span", "minipaint-clip-output-expand");
        expand.setAttribute("role", "button");
        expand.setAttribute("aria-label", "Full screen");
        expand.title = "Full screen: swipe or use the arrows for the next video";
        pin(expand, OUTPUT_EXPAND_GEOMETRY);
        expand.appendChild(expandGlyph());
        box.appendChild(expand);
        cell.appendChild(box);
        const name = el("span", "minipaint-clip-output-cell-name", item.name);
        pin(name, OUTPUT_NAME_GEOMETRY);
        cell.appendChild(name);
        placeOutputCell(cell, index);
        const on = O.chosen === item.id;
        cell.classList.toggle("minipaint-clip-output-cell-selected", on);
        cell.setAttribute("aria-selected", on ? "true" : "false");
        paintPoster(cell, item);
        return cell;
    }

    /** Let go of whatever media a tile holds: it is leaving the document. */
    function releaseOutputCell(cell) {
        const poster = cell.querySelector("video.minipaint-clip-output-cell-poster");
        if (poster && poster.getAttribute("src")) {
            poster.removeAttribute("src");
            try { poster.load(); } catch (e) { /* torn down already */ }
        }
        const G = S.outputs.gallery;
        if (G.preview && cell.contains(G.preview)) { releasePreview(); }
    }

    /**
     * Put the rows near the view in the document, and only those, in reading
     * order - the picture grid's renderGrid, for the gallery's tiles.
     */
    function renderOutputGrid() {
        const O = S.outputs;
        const G = O.gallery;
        const dom = O.dom;
        if (!dom) { return; }
        const track = dom.track;
        drawOutputEmpty();
        const rows = outputGridRows();
        if (!rows) {
            if (dom.gallery.hidden) { return; }
            for (const cell of G.rendered.values()) { releaseOutputCell(cell); if (cell.parentNode) { cell.parentNode.removeChild(cell); } }
            G.rendered = new Map();
            return;
        }
        const columns = G.layout.columns;
        const from = Math.max(0, (rows.first - OUTPUT_OVERSCAN_ROWS) * columns);
        const to = Math.min(O.items.length, (rows.last + 1 + OUTPUT_OVERSCAN_ROWS) * columns);
        for (const entry of Array.from(G.rendered)) {
            const at = O.position.get(entry[0]);
            if (at === undefined || at < from || at >= to) {
                releaseOutputCell(entry[1]);
                if (entry[1].parentNode) { entry[1].parentNode.removeChild(entry[1]); }
                G.rendered.delete(entry[0]);
            }
        }
        let cursor = track.firstElementChild;
        for (let index = from; index < to; index += 1) {
            const item = O.items[index];
            let cell = G.rendered.get(item.id);
            if (!cell) {
                cell = buildOutputCell(item, index);
                G.rendered.set(item.id, cell);
            } else {
                placeOutputCell(cell, index);
            }
            if (cursor === cell) { cursor = cell.nextElementSibling; continue; }
            track.insertBefore(cell, cursor);
        }
        while (cursor) {
            const following = cursor.nextElementSibling;
            if (!G.rendered.has(cursor.dataset ? cursor.dataset.output : "")) { track.removeChild(cursor); }
            cursor = following;
        }
        // The selected tile may have just come back into the drawn rows.
        if (O.chosen && G.rendered.has(O.chosen) && G.previewId !== O.chosen) { startPreview(); }
    }

    /** "Nothing here", drawn where the tiles would be. */
    function drawOutputEmpty() {
        const O = S.outputs;
        const dom = O.dom;
        if (!dom) { return; }
        const empty = !O.items.length;
        if (empty && !dom.empty) {
            dom.empty = el("div", "minipaint-clip-output-empty", "");
            dom.mount.appendChild(dom.empty);
        }
        if (dom.empty) {
            dom.empty.hidden = !empty;
            const text = O.filter && O.all.length ? "Nothing matches the search." : (O.message || "Nothing here yet.");
            if (dom.empty.textContent !== text) { dom.empty.textContent = text; }
        }
    }

    /** The scroll that puts the row of position `index` in the middle. */
    function centredOutputTop(index) {
        const O = S.outputs;
        const layout = O.gallery.layout;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !layout || !layout.columns) { return 0; }
        const top = layout.padTop + Math.floor(index / layout.columns) * (layout.cellHeight + layout.gap);
        const max = Math.max(0, layout.height + 2 * layout.padTop - scroller.clientHeight);
        return Math.min(max, Math.max(0, Math.round(top - (scroller.clientHeight - layout.cellHeight) / 2)));
    }

    function centreOutput(index) {
        const O = S.outputs;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !O.gallery.layout) { return false; }
        scroller.scrollTop = centredOutputTop(index);
        O.gallery.scrollTop = scroller.scrollTop;
        return true;
    }

    /** Scroll as little as brings position `index`'s row whole into view. */
    function revealOutput(index) {
        const O = S.outputs;
        const layout = O.gallery.layout;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !layout || !layout.columns) { return; }
        const top = layout.padTop + Math.floor(index / layout.columns) * (layout.cellHeight + layout.gap);
        if (top < scroller.scrollTop) { scroller.scrollTop = Math.max(0, top - layout.padTop); }
        else if (top + layout.cellHeight > scroller.scrollTop + scroller.clientHeight) {
            scroller.scrollTop = top + layout.cellHeight + layout.padTop - scroller.clientHeight;
        }
        O.gallery.scrollTop = scroller.scrollTop;
        renderOutputGrid();
        pumpPosters(true);
        drawOutputScrubber();
    }

    function onOutputGridScroll() {
        const O = S.outputs;
        const G = O.gallery;
        const scroller = O.dom ? O.dom.scroller : null;
        G.scrolledAt = Date.now();
        if (scroller && scroller.clientHeight > 0) { G.scrollTop = scroller.scrollTop; }
        drawOutputScrubber();
        if (G.frame) { return; }
        G.frame = window.requestAnimationFrame(function () {
            G.frame = 0;
            renderOutputGrid();
            pumpPosters(false);
        });
    }

    function onOutputGridResize() {
        const O = S.outputs;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !scroller.clientWidth || !scroller.clientHeight || !outputsOpen()) { return; }
        const before = O.gallery.layout ? O.gallery.layout.columns : 0;
        layoutOutputGrid();
        if (O.gallery.scrollTop && Math.abs(scroller.scrollTop - O.gallery.scrollTop) > 1 && before === O.gallery.layout.columns) {
            scroller.scrollTop = O.gallery.scrollTop;
        }
        renderOutputGrid();
        pumpPosters(true);
        drawOutputScrubber();
    }

    /* -- selection, and the one video that plays ---------------------------- */

    /** Select an output in the gallery: its tile marked, the line under the
     *  grid saying what it is, and it playing in its tile. */
    function selectOutput(id, reveal) {
        const O = S.outputs;
        const G = O.gallery;
        if (!O.byId.has(id)) { return false; }
        if (O.chosen !== id) { G.previewPaused = false; }
        O.chosen = id;
        for (const entry of G.rendered) {
            const on = entry[0] === id;
            entry[1].classList.toggle("minipaint-clip-output-cell-selected", on);
            entry[1].setAttribute("aria-selected", on ? "true" : "false");
        }
        if (reveal && O.position.has(id)) { revealOutput(O.position.get(id)); }
        drawOutputDetail();
        drawOutputsStatus();
        startPreview();
        return true;
    }

    /**
     * Play the selected output in its tile: muted, on loop, inline. One
     * element for the whole gallery, moved to the tile, so only one video
     * ever plays; let go of when there is no tile to play in.
     */
    function startPreview() {
        const O = S.outputs;
        const G = O.gallery;
        const item = O.byId.get(O.chosen);
        if (!outputsOpen() || O.view !== "gallery" || !item || item.kind !== "video"
            || !O.position.has(item.id) || document.hidden || O.away) {
            releasePreview();
            return false;
        }
        const cell = G.rendered.get(item.id);
        if (!cell) { releasePreview(); return false; }
        const box = cell.querySelector(".minipaint-clip-output-cell-box");
        if (!box) { return false; }
        let video = G.preview;
        if (!video) {
            video = document.createElement("video");
            video.className = "minipaint-clip-output-cell-preview";
            // Muted before it has a source, attribute and property both, so
            // every browser's autoplay rule lets it start without a gesture.
            video.muted = true;
            video.defaultMuted = true;
            video.setAttribute("muted", "");
            video.loop = true;
            video.playsInline = true;
            video.setAttribute("playsinline", "");
            video.preload = "auto";
            video.controls = false;
            video.disablePictureInPicture = true;
            pin(video, OUTPUT_MEDIA_GEOMETRY);
            video.addEventListener("playing", function () {
                const at = G.rendered.get(G.previewId);
                if (at) { at.classList.add("minipaint-clip-output-cell-playing"); }
            });
            video.addEventListener("pause", function () {
                const at = G.rendered.get(G.previewId);
                if (at) { at.classList.remove("minipaint-clip-output-cell-playing"); }
            });
            G.preview = video;
        }
        if (G.previewId && G.previewId !== item.id) {
            const was = G.rendered.get(G.previewId);
            if (was) { was.classList.remove("minipaint-clip-output-cell-playing"); }
        }
        if (video.parentNode !== box) {
            const time = box.querySelector(".minipaint-clip-output-cell-time");
            box.insertBefore(video, time || null);
        }
        if (G.previewId !== item.id || !video.getAttribute("src")) {
            const held = G.posters.get(item.id);
            video.poster = held && held.url && held.v === item.v ? held.url : "";
            G.previewId = item.id;
            video.src = item.url;
            note("outputs: playing " + String(item.id).slice(0, 8) + " in the gallery");
        }
        if (G.previewPaused) { return true; }
        const started = video.play();
        if (started && typeof started.catch === "function") { started.catch(function () { /* refused; a tap plays it */ }); }
        return true;
    }

    /** Stop the preview and let go of its file. */
    function releasePreview() {
        const G = S.outputs.gallery;
        const video = G.preview;
        const cell = G.previewId ? G.rendered.get(G.previewId) : null;
        if (cell) { cell.classList.remove("minipaint-clip-output-cell-playing"); }
        G.previewId = "";
        if (!video) { return; }
        try {
            video.pause();
            if (video.getAttribute("src")) {
                video.removeAttribute("src");
                video.load();
            }
        } catch (e) { /* already torn down */ }
        if (video.parentNode) { video.parentNode.removeChild(video); }
    }

    /** A tap on the playing tile: pause it there, or play it again. */
    function togglePreview() {
        const G = S.outputs.gallery;
        const video = G.preview;
        if (!video || !video.getAttribute("src")) { G.previewPaused = false; return startPreview(); }
        if (video.paused) {
            G.previewPaused = false;
            const started = video.play();
            if (started && typeof started.catch === "function") { started.catch(function () { /* refused */ }); }
        } else {
            G.previewPaused = true;
            video.pause();
        }
        return true;
    }

    function onOutputCellClick(event) {
        const cell = event.target && event.target.closest ? event.target.closest(".minipaint-clip-output-cell") : null;
        if (!cell) { return; }
        event.stopPropagation();
        if (event.target.closest(".minipaint-clip-output-expand")) {
            event.preventDefault();
            S.outputs.gallery.lastTap = null;
            openOutputFullscreen(cell.dataset.output, true);
            return;
        }
        const G = S.outputs.gallery;
        const id = cell.dataset.output;
        const now = Date.now();
        const last = G.lastTap;
        const twice = !!last && last.id === id && now - last.at <= DOUBLE_TAP_MS
            && Math.abs(event.clientX - last.x) <= DOUBLE_TAP_PX && Math.abs(event.clientY - last.y) <= DOUBLE_TAP_PX;
        if (twice) {
            G.lastTap = null;
            openSlideshowOn(id);
            return;
        }
        G.lastTap = { id: id, at: now, x: event.clientX, y: event.clientY };
        if (S.outputs.chosen === id) { togglePreview(); } else { selectOutput(id, false); }
    }

    /** A right click - a long press on a phone - opens the slideshow, as a
     *  right click on a picture opens it full screen. */
    function onOutputCellMenu(event) {
        const cell = event.target && event.target.closest ? event.target.closest(".minipaint-clip-output-cell") : null;
        if (!cell) { return; }
        event.preventDefault();
        event.stopPropagation();
        openSlideshowOn(cell.dataset.output);
    }

    /** The line under the grid: what the selected output is, and what can
     *  be done with it without leaving the gallery. */
    function drawOutputDetail() {
        const O = S.outputs;
        const dom = O.dom;
        if (!dom) { return; }
        const detail = dom.detail;
        const item = O.byId.get(O.chosen);
        detail.replaceChildren();
        if (!item || !O.position.has(item.id)) {
            detail.appendChild(el("span", "minipaint-clip-output-hint", O.items.length
                ? "Tap a video to play it here; double tap to open it in the slideshow."
                : ""));
            return;
        }
        detail.appendChild(el("span", "minipaint-clip-output-name", item.name));
        if (item.model) { detail.appendChild(el("span", "minipaint-clip-output-model", item.model)); }
        const held = O.gallery.posters.get(item.id);
        const facts = [outputDate(item, true), item.size ? bytesText(item.size) : "",
                       held && held.duration > 0 ? durationText(held.duration) : ""].filter(Boolean).join(" · ");
        if (facts) { detail.appendChild(el("span", "minipaint-clip-output-facts", facts)); }
        const shown = item.prompt || item.written || "";
        if (shown) {
            const prompt = el("span", "minipaint-clip-output-prompt", shown);
            prompt.title = item.written && item.prompt
                ? "As typed: " + item.prompt + "\n\nWritten for WanGP: " + item.written : shown;
            detail.appendChild(prompt);
        }
        if (guessedOutput(item)) {
            detail.appendChild(el("span", "minipaint-clip-output-guess-note", "matched to a request by when it was written"));
        }
        const actions = el("span", "minipaint-clip-output-actions");
        const play = el("button", "minipaint-clip-output-open", "Slideshow");
        play.type = "button";
        play.title = "Open it in the slideshow (Enter)";
        play.addEventListener("click", function (event) { event.stopPropagation(); openSlideshowOn(item.id); });
        actions.appendChild(play);
        actions.appendChild(loadButton(item));
        if (settingsReadable(item)) {
            const send = el("button", "minipaint-clip-output-send", "Send to WanGP");
            send.type = "button";
            send.title = "Load this video's settings in WanGP, and open the WanGP tab on them";
            send.addEventListener("click", function (event) { event.stopPropagation(); sendSettings(item, send); });
            actions.appendChild(send);
            const words = el("button", "minipaint-clip-output-words", "Prompt & LoRAs");
            words.type = "button";
            words.title = "Send only this video's prompt and LoRAs to WanGP, over everything else it shows, and open the WanGP tab";
            words.addEventListener("click", function (event) { event.stopPropagation(); sendPromptAndLoras(item, words); });
            actions.appendChild(words);
        }
        detail.appendChild(actions);
    }

    /* -- the posters, in view first ------------------------------------------ */
    //
    // Asked for: "I would like each video to use its first frame as a
    // thumbnail, and those should load only when in view, and from cache when
    // previously view[ed]." A tile's poster is its video's FIRST frame, read
    // on the server (posters.py) and kept there, in the browser's cache (its
    // address carries the file's version and is answered immutable) and in
    // this page; it is asked for only for the tiles in view, and the row just
    // past them each way so a scroll lands on drawn tiles.
    //
    // NEVER THE VIDEO. "It should not require the video to be sent to the
    // browser to get the first frame. I need this to be fast. On a remote
    // connection to my host." A poster is one small picture; the page never
    // opens a video to draw a tile, and a poster the server cannot make is a
    // marked tile, never a video fetched instead.
    //
    // HOW MANY AT ONCE. Over HTTP/1.1 a page has six connections to this
    // origin and three posters at a time leave the rest to everything else.
    // Over HTTP/2 - the auto-TLS extension's - every request shares one
    // connection, and on a remote connection what a screen of posters costs
    // is round trips, not connections: more are asked for together there.

    //: The address's mark for what a poster is: a poster made to another
    //: recipe (the frame at one second, before 2026-11-04) is another address,
    //: so the browser's year-long copy of the old one is never shown again.
    const POSTER_RECIPE = "first";
    //: Posters asked for together over HTTP/2.
    const POSTER_CONCURRENCY_H2 = 8;

    /** How many posters may be out at once on this page's connection: what
     *  the page itself arrived over, as the browser reports it. */
    function posterConcurrency() {
        let protocol = "";
        try {
            const entries = performance.getEntriesByType("navigation");
            if (entries && entries[0] && entries[0].nextHopProtocol) { protocol = String(entries[0].nextHopProtocol); }
        } catch (e) { protocol = ""; }
        return /^h[23]/.test(protocol) ? POSTER_CONCURRENCY_H2 : POSTER_CONCURRENCY;
    }

    /** Whether a tile's poster is still to be asked for: not drawn, not out,
     *  not one the server said it cannot make. */
    function needsPoster(id) {
        const O = S.outputs;
        const G = O.gallery;
        if (G.inflight.has(id)) { return false; }
        const item = O.byId.get(id);
        if (!item) { return false; }
        const held = G.posters.get(id);
        return !held || held.v !== item.v || (!held.url && held.state !== "failed");
    }

    /** What to ask for, in order: the tiles in view in reading order, then the
     *  row just below the view and the row just above it. */
    function wantedPosters() {
        const O = S.outputs;
        const rows = outputGridRows();
        const visible = [];
        const ahead = [];
        if (!rows || !tabVisible() || !outputsOpen() || O.view !== "gallery") { return { visible: visible, ahead: ahead }; }
        const columns = O.gallery.layout.columns;
        const take = function (row, into) {
            for (let index = row * columns; index < Math.min(O.items.length, (row + 1) * columns); index += 1) {
                into.push(O.items[index].id);
            }
        };
        for (let row = rows.first; row <= rows.last; row += 1) { take(row, visible); }
        if (rows.last + 1 < O.gallery.layout.rows) { take(rows.last + 1, ahead); }
        if (rows.first - 1 >= 0) { take(rows.first - 1, ahead); }
        return { visible: visible, ahead: ahead };
    }

    /**
     * Decide again what is asked for, and ask: the picture grid's rule. Every
     * request for a tile out of reach is dropped, so is every request outside
     * the view while a tile in it still waits, and nothing new starts until
     * the view settles, or while the scrubber is held and moving.
     */
    function pumpPosters(now) {
        const O = S.outputs;
        const G = O.gallery;
        G.pumpTimer = 0;
        const want = wantedPosters();
        const visible = new Set(want.visible);
        const keep = new Set(want.visible.concat(want.ahead));
        const waiting = want.visible.some(needsPoster);
        for (const entry of Array.from(G.inflight)) {
            if (!keep.has(entry[0]) || (waiting && !visible.has(entry[0]))) { dropPoster(entry[0], entry[1]); }
        }
        if (G.scrub && !G.scrub.paused) { return; }
        // Opening: what is drawn from the last listing shows the posters the
        // page still holds, and asks for none until the folder has answered -
        // the folder may not hold those outputs any more, or not there.
        if (O.landing && O.reading) { return; }
        const moment = Date.now();
        const settled = now || moment - G.scrolledAt >= PUMP_SETTLE_MS || moment - G.startedAt >= PUMP_EVERY_MS;
        if (!settled) {
            const wait = Math.max(0, Math.min(PUMP_SETTLE_MS - (moment - G.scrolledAt), PUMP_EVERY_MS - (moment - G.startedAt)));
            if (!G.pumpTimer) { G.pumpTimer = setTimeout(function () { pumpPosters(false); }, wait + 1); }
            return;
        }
        const order = want.visible.concat(want.ahead).filter(needsPoster);
        const most = posterConcurrency();
        while (G.inflight.size < most && order.length) { startPoster(order.shift()); }
    }

    function paintPoster(cell, item) {
        const G = S.outputs.gallery;
        const held = G.posters.get(item.id);
        const time = cell.querySelector(".minipaint-clip-output-cell-time");
        const poster = cell.querySelector(".minipaint-clip-output-cell-poster");
        if (!poster) { return; }
        if (held && held.v === item.v && held.url) {
            G.posters.delete(item.id);
            G.posters.set(item.id, held);
            cell.classList.remove("minipaint-clip-output-cell-missing");
            if (poster.getAttribute("src") !== held.url) { poster.src = held.url; }
            const said = held.duration > 0 ? durationText(held.duration) : "";
            if (time) {
                if (time.textContent !== said) { time.textContent = said; }
                time.hidden = !said;
            }
            cell.title = outputTooltip(item);
        } else if (held && held.v === item.v && held.state === "failed") {
            cell.classList.add("minipaint-clip-output-cell-missing");
        }
    }

    /** A poster arrived for an output: its tile, its strip tile, its preview's
     *  poster and the line under the grid are told. */
    function posterArrived(id) {
        const O = S.outputs;
        const G = O.gallery;
        const item = O.byId.get(id);
        const held = G.posters.get(id);
        if (!item || !held) { return; }
        const cell = G.rendered.get(id);
        if (cell) { paintPoster(cell, item); }
        if (G.preview && G.previewId === id && !G.preview.poster && held.url) { G.preview.poster = held.url; }
        if (O.strip) {
            const tile = O.strip.querySelector('[data-output="' + id + '"]');
            const thumb = tile ? tile.querySelector(".minipaint-clip-output-thumb") : null;
            if (thumb && held.url && thumb.tagName === "IMG") {
                thumb.dataset.src = held.url;
                if (thumb.getAttribute("src")) { thumb.src = held.url; }
            }
        }
        if (O.chosen === id) { drawOutputDetail(); }
    }

    /** Said once each in the page's journal: why the server made no poster. */
    function saidOnce(key, text) {
        const O = S.outputs;
        if (!O.said) { O.said = new Set(); }
        if (O.said.has(key)) { return; }
        O.said.add(key);
        note(text);
    }

    function startPoster(id) {
        const O = S.outputs;
        const G = O.gallery;
        const item = O.byId.get(id);
        if (!item) { return; }
        let controller = null;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        const job = { controller: controller, timedOut: false, dropped: false, timer: 0, v: item.v };
        job.timer = setTimeout(function () {
            job.timedOut = true;
            if (controller) { try { controller.abort(); } catch (e) { /* settled */ } }
        }, POSTER_TIMEOUT_MS);
        G.inflight.set(id, job);
        G.startedAt = Date.now();
        G.stats.started += 1;
        G.stats.order.push(id);
        if (G.stats.order.length > 400) { G.stats.order.splice(0, 200); }
        const options = { credentials: "same-origin" };
        if (controller) { options.signal = controller.signal; }
        let duration = 0;
        fetch(posterUrl(item), options).then(function (response) {
            if (!response.ok) {
                const error = new Error("HTTP " + response.status);
                error.status = response.status;
                throw error;
            }
            duration = Number(response.headers.get("X-Minipaint-Duration")) || 0;
            return response.blob();
        }).then(function (blob) {
            const current = O.byId.get(id);
            if (!current || current.v !== job.v) { return; }
            const was = G.posters.get(id);
            if (was && was.url) { try { URL.revokeObjectURL(was.url); } catch (e) { /* gone already */ } }
            G.posters.set(id, { url: URL.createObjectURL(blob), state: "done", tries: 0, v: job.v, duration: duration });
            G.stats.done += 1;
            keepPosters();
            posterArrived(id);
        }).catch(function (error) {
            if (job.dropped) { return; }
            const status = error && error.status;
            let held = G.posters.get(id);
            if (!held || held.v !== job.v) { held = { url: "", state: "idle", tries: 0, v: job.v, duration: 0 }; }
            held.tries = (held.tries || 0) + 1;
            // The server will not make this one - it said so, or failed twice:
            // the tile is marked. Never a video fetched to draw it instead.
            const final = (status >= 400 && status < 500) || status === 501 || held.tries >= POSTER_TRIES;
            if (final) {
                held.state = "failed";
                G.stats.failed += 1;
                saidOnce("poster-" + (status || "none"), "outputs: the server made no poster for an output ("
                         + (status ? "HTTP " + status : (job.timedOut ? "no answer in time" : "no answer"))
                         + "); its tile is marked");
            } else {
                held.state = "idle";
            }
            G.posters.set(id, held);
            const cell = G.rendered.get(id);
            if (cell && O.byId.get(id)) { paintPoster(cell, O.byId.get(id)); }
        }).then(function () {
            clearTimeout(job.timer);
            if (G.inflight.get(id) === job) { G.inflight.delete(id); }
            if (!job.dropped) { pumpPosters(true); }
        });
    }

    function dropPoster(id, job) {
        const G = S.outputs.gallery;
        job.dropped = true;
        clearTimeout(job.timer);
        if (job.controller) { try { job.controller.abort(); } catch (e) { /* settled */ } }
        if (G.inflight.get(id) === job) { G.inflight.delete(id); }
        G.stats.dropped += 1;
    }

    function stopPosters() {
        const G = S.outputs.gallery;
        for (const entry of Array.from(G.inflight)) { dropPoster(entry[0], entry[1]); }
        if (G.pumpTimer) { clearTimeout(G.pumpTimer); G.pumpTimer = 0; }
    }

    /** Only so many posters held: the oldest not on screen go first. */
    function keepPosters() {
        const G = S.outputs.gallery;
        if (G.posters.size <= POSTER_KEEP) { return; }
        for (const entry of Array.from(G.posters)) {
            if (G.posters.size <= POSTER_KEEP) { break; }
            if (G.rendered.has(entry[0]) || entry[0] === G.previewId || !entry[1].url) { continue; }
            if (entry[1].url) { try { URL.revokeObjectURL(entry[1].url); } catch (e) { /* gone already */ } }
            G.posters.delete(entry[0]);
        }
    }

    /* -- the gallery's scrubber --------------------------------------------- */
    //
    // The picture grid's scrubber, on the gallery's edge: the same bar, the
    // same handle and bubble (and their geometry), the same rule that a held
    // scrubber asks for nothing until it rests or is let go. A finger on a
    // phone has no scroll bar to drag in a box like this one; this is it.

    function outputScrubber() {
        const O = S.outputs;
        const dom = O.dom;
        if (!dom) { return null; }
        if (dom.scrubber && dom.mount.contains(dom.scrubber)) { return dom.scrubber; }
        const bar = document.createElement("div");
        bar.className = "minipaint-clip-scrubber minipaint-clip-output-scrubber";
        bar.hidden = true;
        bar.setAttribute("role", "scrollbar");
        bar.setAttribute("aria-orientation", "vertical");
        bar.setAttribute("aria-label", "Scroll through the outputs");
        bar.setAttribute("aria-valuemin", "0");
        bar.setAttribute("aria-valuemax", "100");
        bar.setAttribute("aria-valuenow", "0");
        bar.title = "Drag, or press anywhere on it, to move through the outputs";
        pin(bar, SCRUBBER_GEOMETRY);
        const rail = document.createElement("span");
        rail.className = "minipaint-clip-scrubber-rail";
        pin(rail, SCRUB_RAIL_GEOMETRY);
        const handle = document.createElement("span");
        handle.className = "minipaint-clip-scrubber-handle";
        pin(handle, SCRUB_HANDLE_GEOMETRY);
        const bubble = document.createElement("span");
        bubble.className = "minipaint-clip-scrubber-bubble";
        bubble.hidden = true;
        pin(bubble, SCRUB_BUBBLE_GEOMETRY);
        bar.appendChild(rail);
        bar.appendChild(handle);
        bar.appendChild(bubble);
        bar.addEventListener("pointerdown", onOutputScrubDown);
        bar.addEventListener("pointermove", onOutputScrubMove);
        bar.addEventListener("pointerup", onOutputScrubEnd);
        bar.addEventListener("pointercancel", onOutputScrubEnd);
        bar.addEventListener("lostpointercapture", onOutputScrubEnd);
        bar.addEventListener("touchmove", function (event) { if (S.outputs.gallery.scrub && event.cancelable) { event.preventDefault(); } }, { passive: false });
        dom.mount.appendChild(bar);
        dom.scrubber = bar;
        return bar;
    }

    function drawOutputScrubber() {
        const O = S.outputs;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller) { return; }
        const bar = outputScrubber();
        if (!bar) { return; }
        const facts = scrollFacts(scroller);
        const shown = scroller.clientHeight > 0 && facts.max > 2 && !O.dom.gallery.hidden;
        if (bar.hidden === shown) { bar.hidden = !shown; }
        if (!shown) {
            if (O.gallery.scrub) { endOutputScrub(); }
            return;
        }
        const height = placeScrubber(bar, scroller);
        const box = handleBox(height, facts);
        const handle = bar.querySelector(".minipaint-clip-scrubber-handle");
        if (handle) {
            const top = Math.round(box.top) + "px";
            const size = Math.round(box.size) + "px";
            if (handle.style.getPropertyValue("top") !== top) { handle.style.setProperty("top", top, "important"); }
            if (handle.style.getPropertyValue("height") !== size) { handle.style.setProperty("height", size, "important"); }
        }
        const now = String(facts.max ? Math.round(100 * facts.top / facts.max) : 0);
        if (bar.getAttribute("aria-valuenow") !== now) { bar.setAttribute("aria-valuenow", now); }
        if (O.gallery.scrub) { drawOutputBubble(bar, box); }
    }

    /** Where the view is: the first output in it, and what the order is by. */
    function outputScrubPlace() {
        const O = S.outputs;
        const layout = O.gallery.layout;
        const scroller = O.dom ? O.dom.scroller : null;
        if (!scroller || !layout || !layout.rows) { return null; }
        const facts = scrollFacts(scroller);
        const step = layout.cellHeight + layout.gap;
        const total = O.items.length;
        const atEnd = facts.max > 0 && facts.top >= facts.max - 1;
        const row = Math.max(0, Math.floor(Math.max(0, facts.top - layout.padTop) / step + 0.5));
        const at = atEnd ? total - 1 : Math.min(total - 1, row * layout.columns);
        const item = O.items[at];
        if (!item) { return null; }
        let detail = item.name;
        if (O.sort === "newest" || O.sort === "oldest") { detail = outputDate(item, false); }
        else if (O.sort === "largest" || O.sort === "smallest") { detail = item.size ? bytesText(item.size) : ""; }
        else if (O.sort === "shuffle") { detail = "shuffled"; }
        return { position: at + 1, total: total, detail: detail };
    }

    function drawOutputBubble(bar, box) {
        const bubble = bar.querySelector(".minipaint-clip-scrubber-bubble");
        if (!bubble) { return; }
        const place = outputScrubPlace();
        if (!place) { bubble.hidden = true; return; }
        const text = countText(place.position) + " of " + countText(place.total);
        let first = bubble.firstChild;
        if (!first) {
            first = document.createElement("b");
            bubble.appendChild(first);
            bubble.appendChild(document.createElement("br"));
            bubble.appendChild(document.createElement("span"));
        }
        if (first.textContent !== text) { first.textContent = text; }
        const second = bubble.lastChild;
        if (second.textContent !== place.detail) { second.textContent = place.detail; }
        bubble.hidden = false;
        const height = bubble.offsetHeight || 34;
        const middle = box.top + box.size / 2 - height / 2;
        const room = Math.max(0, (parseFloat(bar.style.getPropertyValue("height")) || 0) - height);
        bubble.style.setProperty("top", Math.round(Math.min(room, Math.max(0, middle))) + "px", "important");
    }

    function onOutputScrubDown(event) {
        if (event.pointerType === "mouse" && event.button !== 0) { return; }
        const G = S.outputs.gallery;
        const scroller = S.outputs.dom ? S.outputs.dom.scroller : null;
        const bar = event.currentTarget;
        if (!scroller || !bar || bar.hidden) { return; }
        event.preventDefault();
        event.stopPropagation();
        const facts = scrollFacts(scroller);
        const height = parseFloat(bar.style.getPropertyValue("height")) || scroller.clientHeight;
        const box = handleBox(height, facts);
        const rect = bar.getBoundingClientRect();
        const y = event.clientY - rect.top;
        const onHandle = y >= box.top && y <= box.top + box.size;
        G.scrub = { pointer: event.pointerId, grab: onHandle ? y - box.top : box.size / 2, paused: false, pauseTimer: 0 };
        armOutputScrubPause();
        try { bar.setPointerCapture(event.pointerId); } catch (e) { /* the moves still come to the bar */ }
        bar.classList.add("minipaint-clip-scrubbing");
        if (!onHandle) { outputScrubTo(bar, event.clientY); }
        drawOutputScrubber();
    }

    function outputScrubTo(bar, clientY) {
        const G = S.outputs.gallery;
        const scroller = S.outputs.dom ? S.outputs.dom.scroller : null;
        if (!scroller || !G.scrub) { return; }
        const facts = scrollFacts(scroller);
        const height = parseFloat(bar.style.getPropertyValue("height")) || scroller.clientHeight;
        const box = handleBox(height, facts);
        const rect = bar.getBoundingClientRect();
        const fraction = box.travel > 0 ? (clientY - rect.top - G.scrub.grab) / box.travel : 0;
        const top = Math.round(Math.min(1, Math.max(0, fraction)) * facts.max);
        if (Math.abs(scroller.scrollTop - top) >= 1) { scroller.scrollTop = top; }
    }

    function onOutputScrubMove(event) {
        const G = S.outputs.gallery;
        if (!G.scrub || event.pointerId !== G.scrub.pointer) { return; }
        event.preventDefault();
        const scroller = S.outputs.dom.scroller;
        const before = scroller.scrollTop;
        outputScrubTo(event.currentTarget, event.clientY);
        if (scroller.scrollTop !== before) { G.scrub.paused = false; armOutputScrubPause(); }
        drawOutputScrubber();
    }

    function armOutputScrubPause() {
        const G = S.outputs.gallery;
        const held = G.scrub;
        if (!held) { return; }
        if (held.pauseTimer) { clearTimeout(held.pauseTimer); }
        held.pauseTimer = setTimeout(function () {
            held.pauseTimer = 0;
            if (G.scrub !== held) { return; }
            held.paused = true;
            renderOutputGrid();
            pumpPosters(true);
        }, SCRUB_PAUSE_MS);
    }

    function onOutputScrubEnd(event) {
        const G = S.outputs.gallery;
        if (!G.scrub || (event && event.pointerId !== undefined && event.pointerId !== G.scrub.pointer)) { return; }
        endOutputScrub();
    }

    function endOutputScrub() {
        const G = S.outputs.gallery;
        const held = G.scrub;
        const bar = S.outputs.dom ? S.outputs.dom.scrubber : null;
        G.scrub = null;
        if (held && held.pauseTimer) { clearTimeout(held.pauseTimer); }
        if (bar) {
            bar.classList.remove("minipaint-clip-scrubbing");
            if (held) { try { bar.releasePointerCapture(held.pointer); } catch (e) { /* released already */ } }
            const bubble = bar.querySelector(".minipaint-clip-scrubber-bubble");
            if (bubble) { bubble.hidden = true; }
        }
        if (held) {
            renderOutputGrid();
            pumpPosters(true);
        }
    }

    /* -- the slideshow ----------------------------------------------------- */

    function outputTile(item, chosen) {
        const tile = el("button", "minipaint-clip-output-tile" + (chosen ? " minipaint-clip-output-chosen" : ""));
        tile.type = "button";
        tile.dataset.output = item.id;
        tile.title = item.name + (guessedOutput(item) ? " — matched to a request by when it was written" : "");
        // The poster the gallery shows, from the server's cache or the
        // browser's: one small picture, never the video. The gallery's own
        // copy, when it has one, is used as it is.
        const held = S.outputs.gallery.posters.get(item.id);
        const media = el("img", "minipaint-clip-output-thumb");
        media.alt = "";
        media.draggable = false;
        media.dataset.src = held && held.url && held.v === item.v ? held.url : posterUrl(item);
        // A poster the server could not make is a marked tile, never the
        // browser's broken-picture glyph.
        media.addEventListener("error", function () {
            if (media.getAttribute("src")) { tile.classList.add("minipaint-clip-output-tile-missing"); }
        });
        media.addEventListener("load", function () { tile.classList.remove("minipaint-clip-output-tile-missing"); });
        tile.appendChild(media);
        if (guessedOutput(item)) { tile.appendChild(el("span", "minipaint-clip-output-guess", "~")); }
        return tile;
    }

    /**
     * The strip: the part of the list round the output on the stage, in the
     * list's order. Drawn again when the order changes or the stage comes
     * within ``STRIP_EDGE`` of the end of what it holds.
     */
    function drawStrip() {
        const O = S.outputs;
        const strip = O.strip;
        if (!strip) { return; }
        const total = O.items.length;
        const at = O.position.has(O.chosen) ? O.position.get(O.chosen) : 0;
        const size = Math.min(STRIP_WINDOW, total);
        let start = O.stripStart || 0;
        const end = start + size;
        const fits = O.stripOrder === O.items && strip.childElementCount === size
            && at >= start && at < end
            && (start === 0 || at >= start + STRIP_EDGE)
            && (end >= total || at < end - STRIP_EDGE);
        if (!fits) {
            start = Math.max(0, Math.min(total - size, at - Math.floor(size / 3)));
            stopTiles();
            strip.innerHTML = "";
            for (let index = start; index < start + size; index += 1) { strip.appendChild(outputTile(O.items[index], false)); }
            O.stripStart = start;
            O.stripOrder = O.items;
            watchTiles(strip);
        }
        for (const tile of Array.from(strip.querySelectorAll(".minipaint-clip-output-tile"))) {
            tile.classList.toggle("minipaint-clip-output-chosen", tile.dataset.output === O.chosen);
        }
        const chosen = strip.querySelector(".minipaint-clip-output-chosen");
        if (chosen && chosen.scrollIntoView) { chosen.scrollIntoView({ block: "nearest", inline: "nearest" }); }
    }

    /* -- the stage: taps, swipes, and full screen's controls ----------------- */
    //
    // Asked for on 2026-12-01: "i need double tap a video (that is playing)
    // to exi[t] back to gallery", and of full screen: "the video loops, can
    // be pause toggled by tapping the screen (or space bar), swipe to go to
    // next or stay o[n] current. Double tap takes me back to slide show ...
    // I want the full screen to be the video fit the display in full screen,
    // the controls should show up for 3 seconds when ever i tap, that way i
    // can still scrub, but it should not take up space that should be used
    // for the video."
    //
    // So a tap on the stage's picture plays and pauses, as it did, and two
    // taps are a step back out - from full screen to the slideshow, from the
    // slideshow to the gallery, the way Escape goes - with the first tap's
    // play or pause put back, so a double tap changes the view and nothing
    // else. A swipe follows the finger (or the mouse, for a remote desktop)
    // and on letting go is the next or the previous output when it went far
    // enough or fast enough, and slides back to the one on screen when not.
    // In full screen the controls are drawn over the video, not under it,
    // and only for STAGE_AWAKE_MS after a tap, a key or a mouse that moved
    // (`wakeStage`); asleep they take neither room nor presses, so every tap
    // reaches the video.

    //: Full screen's controls, drawn for this long after the last tap.
    const STAGE_AWAKE_MS = 3000;
    const STAGE_AWAKE = "minipaint-clip-output-awake";
    //: How far a press moves sideways before the picture follows it.
    const SWIPE_FOLLOW_PX = 10;
    //: A swipe let go of steps when it went a fifth of the stage (48 to 160
    //: px), or a flick: at least SWIPE_PX at this many px a millisecond.
    const SWIPE_SHARE = 0.2;
    const SWIPE_MAX_PX = 160;
    const SWIPE_FLICK = 0.4;

    /** Full screen's controls drawn, for STAGE_AWAKE_MS from now. */
    function wakeStage() {
        const O = S.outputs;
        const stage = O.stage;
        if (!stage) { return; }
        stage.classList.add(STAGE_AWAKE);
        clearTimeout(O.awakeTimer);
        O.awakeTimer = setTimeout(sleepStage, STAGE_AWAKE_MS);
    }

    /** Put away again - unless the timeline is held, which keeps them. */
    function sleepStage() {
        const O = S.outputs;
        O.awakeTimer = 0;
        if (O.controls && O.controls.scrubbing) { O.awakeTimer = setTimeout(sleepStage, STAGE_AWAKE_MS); return; }
        if (O.stage) { O.stage.classList.remove(STAGE_AWAKE); }
    }

    function forgetStageWake() {
        const O = S.outputs;
        clearTimeout(O.awakeTimer);
        O.awakeTimer = 0;
        O.awakeAt = null;
        if (O.stage) { O.stage.classList.remove(STAGE_AWAKE); }
    }

    /** Whether the stage's video is playing. */
    function stagePlaying(controls) {
        return !!controls && !controls.video.paused && !controls.video.ended;
    }

    /**
     * A tap on the stage's picture: play or pause (its press has shown the
     * controls, `watchStageSwipe`). Two this close in time and place: back out a step, with the first one's
     * play or pause put back.
     */
    function onStageMediaClick(event) {
        event.stopPropagation();
        const O = S.outputs;
        const media = event.currentTarget;
        const controls = O.controls && O.controls.video === media ? O.controls : null;
        const now = Date.now();
        const last = O.stageTap;
        const twice = !!last && last.media === media && now - last.at <= DOUBLE_TAP_MS
            && Math.abs(event.clientX - last.x) <= DOUBLE_TAP_PX && Math.abs(event.clientY - last.y) <= DOUBLE_TAP_PX;
        if (twice) {
            O.stageTap = null;
            event.preventDefault();
            stageDoubleTap(controls, last.playing);
            return;
        }
        O.stageTap = { media: media, at: now, x: event.clientX, y: event.clientY, playing: stagePlaying(controls) };
        if (controls) { togglePlay(controls); }
    }

    /** Two taps on the stage: full screen to the slideshow, the slideshow to
     *  the gallery - wherever full screen was opened from. */
    function stageDoubleTap(controls, playing) {
        const O = S.outputs;
        if (inFullscreen()) {
            if (controls && stagePlaying(controls) !== playing) { togglePlay(controls); }
            O.fullFrom = "";
            note("outputs: full screen left by a double tap");
            leaveFullscreen();
            return;
        }
        note("outputs: back to the gallery by a double tap");
        setOutputsView("gallery", false);
    }

    /** The picture drawn where a swipe has taken it, held back past an end. */
    function dragStage(swipe, dx) {
        const media = swipe.media;
        if (!media || !media.isConnected) { return; }
        const O = S.outputs;
        const at = O.position.has(O.chosen) ? O.position.get(O.chosen) : -1;
        const beyond = (dx > 0 && at <= 0) || (dx < 0 && (at < 0 || at >= O.items.length - 1));
        swipe.shift = beyond ? dx / 3 : dx;
        media.style.transition = "none";
        media.style.transform = "translateX(" + swipe.shift.toFixed(1) + "px)";
    }

    /** The picture back where it rests, slid there when it moved. */
    function settleStage(media) {
        if (!media || !media.style.transform) { return; }
        media.style.transition = "transform 160ms ease-out";
        media.style.transform = "";
        setTimeout(function () { if (media.style.transform === "") { media.style.transition = ""; } }, 200);
    }

    /** How far a swipe has to go before it steps, on this stage. */
    function swipeReach(stage) {
        const width = stage && stage.clientWidth ? stage.clientWidth : 0;
        return Math.max(SWIPE_PX, Math.min(SWIPE_MAX_PX, width * SWIPE_SHARE));
    }

    /**
     * A sideways swipe on the stage steps through the list: the way through a
     * slideshow on a phone. A press that moved is not the tap that plays and
     * pauses, so its click is not let through.
     */
    function watchStageSwipe(stage) {
        let swipe = null;
        const media = function () { return stage.querySelector(".minipaint-clip-output-stage-media"); };
        // A drag of the mouse too: a remote desktop's touches arrive as one
        // ("swipe between them" from a phone driving the host). Its left
        // button only, and never on the controls drawn over the stage.
        stage.addEventListener("pointerdown", function (event) {
            // Any press shows full screen's controls, on them or not, and is
            // where the mouse rests now: only a move away from it wakes again.
            S.outputs.awakeAt = { x: event.clientX, y: event.clientY };
            wakeStage();
            if (!event.isPrimary || (event.pointerType === "mouse" && event.button !== 0)) { swipe = null; return; }
            if (event.target && event.target.closest
                && event.target.closest(".minipaint-clip-player, .minipaint-clip-output-chrome, .minipaint-clip-output-caption, "
                                        + ".minipaint-clip-confirm")) { swipe = null; return; }
            swipe = { id: event.pointerId, x: event.clientX, y: event.clientY, at: Date.now(),
                      following: false, shift: 0, media: media() };
            // No native drag of the picture or a selection under a mouse drag.
            if (event.pointerType === "mouse") { event.preventDefault(); }
        });
        stage.addEventListener("pointermove", function (event) {
            if (!swipe || event.pointerId !== swipe.id) {
                // A mouse that moved over a full screen shows its controls,
                // as every player does; one resting does not.
                if (event.pointerType === "mouse" && inFullscreen()) {
                    const O = S.outputs;
                    const from = O.awakeAt;
                    if (!from || Math.abs(event.clientX - from.x) + Math.abs(event.clientY - from.y) >= 8) {
                        O.awakeAt = { x: event.clientX, y: event.clientY };
                        wakeStage();
                    }
                }
                return;
            }
            const dx = event.clientX - swipe.x;
            const dy = event.clientY - swipe.y;
            if (!swipe.following) {
                if (Math.abs(dx) < SWIPE_FOLLOW_PX || Math.abs(dx) <= Math.abs(dy) * 1.5) { return; }
                swipe.following = true;
                // Held by the stage from here, so a mouse let go outside it
                // still ends the swipe and the picture is never left astray.
                try { stage.setPointerCapture(event.pointerId); } catch (e) { /* gone already */ }
            }
            dragStage(swipe, dx);
        });
        stage.addEventListener("pointerup", function (event) {
            if (!swipe || event.pointerId !== swipe.id) { return; }
            const done = swipe;
            swipe = null;
            const dx = event.clientX - done.x;
            const dy = event.clientY - done.y;
            const sideways = Math.abs(dx) >= SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5;
            const took = Math.max(1, Date.now() - done.at);
            const far = Math.abs(dx) >= swipeReach(stage) || Math.abs(dx) / took >= SWIPE_FLICK;
            if (done.following || sideways) {
                // Moved: not a tap, whatever it turns out to be.
                S.outputs.swiped = Date.now();
                S.outputs.stageTap = null;
            }
            if (sideways && far && stepOutput(dx < 0 ? 1 : -1)) { return; }
            // Not far enough, or nothing that way: the one on screen stays.
            settleStage(done.media);
        });
        stage.addEventListener("pointercancel", function (event) {
            if (!swipe || event.pointerId !== swipe.id) { return; }
            const done = swipe;
            swipe = null;
            settleStage(done.media);
        });
        if (!stage.dataset.watchFull) {
            stage.dataset.watchFull = "1";
            document.addEventListener("fullscreenchange", onStageFullscreen);
            document.addEventListener("webkitfullscreenchange", onStageFullscreen);
        }
        // The click a swipe ends with is not a tap.
        stage.addEventListener("click", function (event) {
            if (S.outputs.swiped && Date.now() - S.outputs.swiped < 400) {
                event.stopPropagation();
                event.preventDefault();
            }
        }, true);
    }

    /** Put one output in the stage. Videos play; pictures just show. */
    function showOutput(item) {
        const O = S.outputs;
        const stage = O.stage;
        if (!stage || !item) { return; }
        // The delete dialog lives in the stage, which is drawn again here.
        if (O.confirm) { closeConfirm(false); }
        O.chosen = item.id;
        stopPlayer(true);
        stage.innerHTML = "";
        O.player = null;
        let media;
        if (O.controls && O.controls.forget) { O.controls.forget(); }
        O.controls = null;
        let controls = null;
        if (item.kind === "video") {
            media = el("video", "minipaint-clip-output-stage-media");
            media.controls = false;
            media.playsInline = true;
            media.preload = "auto";
            const held = O.gallery.posters.get(item.id);
            if (held && held.url && held.v === item.v) { media.poster = held.url; }
            O.player = media;
            controls = buildPlayer(media, item);
            O.controls = controls;
            media.src = item.url;
        } else {
            media = el("img", "minipaint-clip-output-stage-media");
            media.alt = item.name;
            media.src = item.url;
        }
        // A press on the picture is play and pause, the way every video on a
        // phone works, and two are a step back out (`onStageMediaClick`).
        // Only on the picture: the bar has its own.
        media.addEventListener("click", onStageMediaClick);
        stage.appendChild(media);
        if (controls) {
            stage.appendChild(controls.root);
            const started = media.play();
            if (started && typeof started.catch === "function") {
                // Refused - a browser that wants a gesture first. The play
                // button says so by still being a play button.
                started.catch(function () { drawPlay(controls); });
            }
        }
        const caption = el("div", "minipaint-clip-output-caption");
        caption.appendChild(el("span", "minipaint-clip-output-name", item.name));
        if (item.model) { caption.appendChild(el("span", "minipaint-clip-output-model", item.model)); }
        // The prompt as it was typed, which is what Load puts back; the one an
        // enhancement wrote from it - what WanGP was given - is under it on
        // hover, and marked.
        const shown = item.prompt || item.written || "";
        if (shown) {
            const prompt = el("span", "minipaint-clip-output-prompt", shown);
            prompt.title = item.written && item.prompt
                ? "As typed: " + item.prompt + "\n\nWritten for WanGP: " + item.written
                : shown;
            caption.appendChild(prompt);
            if (item.written && item.prompt) {
                const mark = el("span", "minipaint-clip-badge", "enhanced");
                mark.title = "WanGP was given the prompt the writer made of these words.";
                caption.appendChild(mark);
            }
        }
        if (guessedOutput(item)) {
            const guess = el("span", "minipaint-clip-output-guess-note",
                             "matched to a request by when it was written");
            caption.appendChild(guess);
        }
        caption.appendChild(loadButton(item));
        stage.appendChild(caption);
        stage.appendChild(buildStageChrome());
        drawStageChrome();
        drawStrip();
        drawOutputsStatus();
    }

    /* -- full screen, swiped through ---------------------------------------- */
    //
    // Asked for: "the ability to make the videos and view output full screen.
    // Right now, they don't full screen ... I want to be able to full screen
    // the video and the view outputs and swipe between them so I can go to
    // the next one, including our new shuffle function", with the order
    // "in order ... from newest to oldest by timestamp, date created", the
    // oldest first, or "a complete shuffle", and "when a video ends, it
    // should loop".
    //
    // The stage is what goes full screen - from the player's own button, from
    // the button in every gallery tile's corner, or F - and a step through
    // the list changes what is in it and nothing else, so full screen lasts
    // from one video to the next (it used to end at every step: the player's
    // stop left it). In full screen the stage draws its own way through the
    // list over the video: an arrow at each side, and a bar along the top
    // with where it is and the order - Newest, Oldest, Shuffle, the same
    // order the gallery and the slideshow show, kept the same way; Shuffle
    // pressed again shuffles anew. A sideways swipe steps, with a finger or
    // - for a remote desktop, whose touches arrive as a mouse - a drag of the
    // mouse; the player's controls keep theirs. A video loops as the player's
    // Loop says, which is on until it is turned off. Leaving full screen
    // opened from a gallery tile goes back to the gallery on the video it
    // ended on, as the picture view lands on its picture.

    //: The orders full screen offers, by the gallery's own sort names.
    const STAGE_ORDERS = [["newest", "Newest"], ["oldest", "Oldest"], ["shuffle", "Shuffle"]];

    /** The way through the list, drawn over the video in full screen only. */
    function buildStageChrome() {
        const chrome = el("div", "minipaint-clip-output-chrome");
        const previous = el("button", "minipaint-clip-output-chrome-nav minipaint-clip-output-chrome-prev");
        previous.type = "button";
        previous.dataset.stage = "prev";
        previous.setAttribute("aria-label", "Previous video");
        previous.title = "Previous (← or Page Up, or swipe right)";
        previous.appendChild(chevron(true));
        const next = el("button", "minipaint-clip-output-chrome-nav minipaint-clip-output-chrome-next");
        next.type = "button";
        next.dataset.stage = "next";
        next.setAttribute("aria-label", "Next video");
        next.title = "Next (→ or Page Down, or swipe left)";
        next.appendChild(chevron(false));
        const bar = el("div", "minipaint-clip-output-chrome-bar");
        const where = el("span", "minipaint-clip-output-chrome-where", "");
        where.setAttribute("aria-live", "polite");
        const orders = el("span", "minipaint-clip-output-chrome-orders");
        orders.setAttribute("role", "radiogroup");
        orders.setAttribute("aria-label", "Order");
        for (const pair of STAGE_ORDERS) {
            const choice = el("button", "minipaint-clip-output-chrome-order", pair[1]);
            choice.type = "button";
            choice.dataset.stage = "order";
            choice.dataset.order = pair[0];
            choice.setAttribute("role", "radio");
            choice.title = pair[0] === "shuffle" ? "A random order, in this page only; pressed again, a new one"
                : pair[0] === "newest" ? "Newest first, by when each was made" : "Oldest first, by when each was made";
            orders.appendChild(choice);
        }
        bar.appendChild(where);
        bar.appendChild(orders);
        chrome.appendChild(previous);
        chrome.appendChild(next);
        chrome.appendChild(bar);
        chrome.addEventListener("click", onStageChromeClick);
        return chrome;
    }

    /** Where the stage is in the list, and which order it is in. */
    function drawStageChrome() {
        const O = S.outputs;
        const stage = O.stage;
        const chrome = stage && stage.querySelector(".minipaint-clip-output-chrome");
        if (!chrome) { return; }
        const count = O.items.length;
        const at = O.position.has(O.chosen) ? O.position.get(O.chosen) : -1;
        const words = function (value) { try { return Number(value).toLocaleString(); } catch (e) { return String(value); } };
        chrome.querySelector(".minipaint-clip-output-chrome-where").textContent = count && at >= 0 ? words(at + 1) + " of " + words(count) : "";
        chrome.querySelector(".minipaint-clip-output-chrome-prev").disabled = !(count && at > 0);
        chrome.querySelector(".minipaint-clip-output-chrome-next").disabled = !(count && at >= 0 && at < count - 1);
        for (const choice of Array.from(chrome.querySelectorAll(".minipaint-clip-output-chrome-order"))) {
            const on = choice.dataset.order === O.sort;
            choice.setAttribute("aria-checked", on ? "true" : "false");
            choice.classList.toggle("minipaint-clip-output-chrome-order-on", on);
        }
    }

    function onStageChromeClick(event) {
        const control = event.target && event.target.closest ? event.target.closest("[data-stage]") : null;
        if (!control) { return; }
        event.preventDefault();
        event.stopPropagation();
        const what = control.dataset.stage;
        if (what === "prev") { stepOutput(-1); }
        else if (what === "next") { stepOutput(1); }
        else if (what === "order") { setStageOrder(control.dataset.order); }
    }

    /** An order chosen in full screen: the gallery's own, kept the same way;
     *  Shuffle again is a new shuffle. The stage stays on what it shows. */
    function setStageOrder(order) {
        const O = S.outputs;
        if (order === "shuffle") {
            if (O.sort === "shuffle") { shuffleOutputs(); } else { setOutputsSort("shuffle"); }
        } else if (order === "newest" || order === "oldest") {
            setOutputsSort(order);
        }
        drawStageChrome();
        return O.sort;
    }

    /**
     * A video full screen from wherever it was asked: the slideshow on it and
     * its stage full screen, inside the press so the browser takes the
     * request as the user's own. From the gallery, leaving full screen comes
     * back to the gallery on the video it ended on.
     */
    function openOutputFullscreen(id, fromGallery) {
        const O = S.outputs;
        if (!O.byId.has(id)) { return false; }
        if (!openSlideshowOn(id)) { return false; }
        const stage = O.stage;
        const enter = stage && (stage.requestFullscreen || stage.webkitRequestFullscreen);
        O.fullFrom = fromGallery ? "gallery" : "";
        if (!enter || !(document.fullscreenEnabled || document.webkitFullscreenEnabled)) {
            // No full screen to be had (an iPhone's browser): the slideshow is
            // what there is, and the iOS player's own full screen from its bar.
            O.fullFrom = "";
            return true;
        }
        try {
            const asked = enter.call(stage);
            if (asked && typeof asked.then === "function") {
                asked.then(null, function () { O.fullFrom = ""; note("outputs: full screen refused by the browser"); });
            }
        } catch (e) {
            O.fullFrom = "";
        }
        note("outputs: full screen on " + String(id).slice(0, 8));
        return true;
    }

    /** The stage came out of full screen, or went into it. */
    function onStageFullscreen() {
        const O = S.outputs;
        const stage = O.stage;
        if (!stage) { return; }
        const on = inFullscreen();
        stage.classList.toggle("minipaint-clip-output-fullscreen", on);
        // Shown as it opens, so what is there is seen, and then put away.
        if (on) { drawStageChrome(); wakeStage(); return; }
        forgetStageWake();
        if (O.fullFrom === "gallery" && outputsOpen() && O.view === "slideshow") {
            O.fullFrom = "";
            setOutputsView("gallery", false);
        }
        O.fullFrom = "";
    }

    /* -- reading the listing --------------------------------------------- */

    /** A listing arrived: the page's list replaced, and the view on screen
     *  drawn from it - the selection kept wherever it is still listed. */
    function drawOutputs(answer) {
        const O = S.outputs;
        // Counted, so a caller can tell this draw from the one left on the
        // panel by the last time it was open: closing does not clear it.
        O.drawn = (O.drawn || 0) + 1;
        O.page = 0;
        O.pages = 1;
        O.all = takeListing(answer);
        if (O.deleted && O.deleted.size) {
            O.all = O.all.filter(function (item) { return O.deleted.get(item.id) !== item.v; });
        }
        O.byId = new Map();
        for (const item of O.all) { O.byId.set(item.id, item); }
        O.message = (answer && answer.status) || "";
        O.truncated = Number(answer && answer.truncated) || 0;
        if (answer && typeof answer.posters === "string") {
            O.posterless = !answer.posters;
            saidOnce("decoder-" + answer.posters, "outputs: first frames read on the server by "
                     + (answer.posters || "nothing: it has no PyAV, ffmpeg or OpenCV"));
        }
        // Posters of a version no longer listed are let go: the file changed.
        for (const entry of Array.from(O.gallery.posters)) {
            const item = O.byId.get(entry[0]);
            if (item && item.v === entry[1].v) { continue; }
            if (entry[1].url) { try { URL.revokeObjectURL(entry[1].url); } catch (e) { /* gone already */ } }
            O.gallery.posters.delete(entry[0]);
        }
        arrangeOutputs();
        if (!outputsDom()) { return; }
        // Tiles of outputs that changed are built again.
        for (const entry of Array.from(O.gallery.rendered)) {
            const item = O.byId.get(entry[0]);
            if (item && entry[1].dataset.kind === item.kind && entry[1].dataset.v === item.v) { continue; }
            releaseOutputCell(entry[1]);
            if (entry[1].parentNode) { entry[1].parentNode.removeChild(entry[1]); }
            O.gallery.rendered.delete(entry[0]);
        }
        drawOutputsBar();
        if (!outputsOpen()) { return; }
        if (O.view === "gallery") {
            layoutOutputGrid();
            if (O.landing) {
                // The first listing of an opening: the gallery lands on what
                // was selected, where it is in the folder as it is now, or at
                // the top when it has gone. What was drawn from the last
                // listing while this one was read may have put it elsewhere.
                O.landing = false;
                if (O.chosen && O.position.has(O.chosen)) { centreOutput(O.position.get(O.chosen)); }
                else if (O.dom.scroller) { O.dom.scroller.scrollTop = 0; O.gallery.scrollTop = 0; }
            }
            renderOutputGrid();
            pumpPosters(true);
            drawOutputScrubber();
            drawOutputDetail();
            startPreview();
        } else {
            const playing = O.byId.get(O.chosen);
            const onStage = O.stage && O.stage.querySelector(".minipaint-clip-output-stage-media");
            if (playing && O.position.has(playing.id) && onStage) {
                O.stripOrder = null;
                drawStrip();
                drawOutputsStatus();
            } else if (O.items.length) {
                showOutput(playing && O.position.has(playing.id) ? playing : O.items[0]);
            } else {
                drawEmptyStage();
            }
        }
    }

    /**
     * Read the whole listing, with a deadline. ``page`` is kept for callers
     * from before the gallery listed everything; it is the whole list now.
     */
    function askOutputs(page) {
        const O = S.outputs;
        if (O.reading) { return O.reading; }
        let controller = null;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        const limit = setTimeout(function () { if (controller) { controller.abort(); } }, OUTPUTS_TIMEOUT_MS);
        const options = { credentials: "same-origin", cache: "no-store" };
        if (controller) { options.signal = controller.signal; }
        if (O.dom && O.dom.refresh) { O.dom.refresh.setAttribute("aria-busy", "true"); }
        O.reading = fetch(OUTPUTS_ROUTE + "?all=1", options)
            .then(function (response) { return response.json(); })
            .then(function (answer) {
                if (!answer || answer.ok !== true) { throw new Error((answer && answer.message) || "outputs"); }
                serverSilent(false);
                drawOutputs(answer);
                return answer;
            }, function (error) {
                const aborted = error && error.name === "AbortError";
                note("outputs: could not be read (" + (aborted ? "timed out" : ((error && error.message) || error)) + ")");
                serverSilent(true, "the outputs");
                if (!O.all.length) {
                    drawOutputs({ items: [], status: aborted ? "WanGP's output folder took too long to read. Press ↻ to try again."
                                                             : "The outputs could not be read." });
                }
                return null;
            })
            .then(function (answer) {
                clearTimeout(limit);
                O.reading = null;
                if (O.dom && O.dom.refresh) { O.dom.refresh.removeAttribute("aria-busy"); }
                if (O.landing) {
                    // No answer: what is drawn is all there is to go on.
                    O.landing = false;
                    pumpPosters(true);
                }
                return answer;
            });
        return O.reading;
    }

    /**
     * The keys the view answers to, heard first (captured) while it is open.
     *
     * And on screen: the view stays open behind another of Forge's tabs, and
     * its keys are that tab's then. Until 2026-12-26 they were still the
     * view's, so a slideshow left open took Space, F, K, L, M, comma and full
     * stop out of what was typed in Conversation+, F going full screen.
     */
    function outputsKey(event) {
        const O = S.outputs;
        // The delete dialog has the keys while it is up (`confirmKey`).
        if (O.confirm || !outputsOnScreen()) { return; }
        const target = pressedIn(event);
        const typing = typedIn(target);
        if (event.key === "Escape") {
            // Full screen first, the way every player does it: one Escape
            // leaves full screen, the next leaves the view. Any full screen,
            // not only the stage's: the browser spends this Escape on the
            // page's as well.
            if (fullscreenNow()) { return; }
            event.stopPropagation();
            event.preventDefault();
            if (O.dom && target === O.dom.find && O.dom.find.value) {
                O.dom.find.value = "";
                setOutputsFilter("");
                return;
            }
            // The slideshow is a step into the list: Escape steps back out to
            // the gallery, and from the gallery closes the view.
            if (O.view === "slideshow") { setOutputsView("gallery", false); } else { closeOutputs(); }
            return;
        }
        if (typing || event.ctrlKey || event.metaKey || event.altKey) { return; }
        // The bar's own buttons, and the gallery's under the grid, keep their
        // keys: Enter on Close is Close.
        if (O.dom && target && target.closest && (O.dom.bar.contains(target)
            || (target.tagName === "BUTTON" && !target.classList.contains("minipaint-clip-output-cell")
                && O.view === "gallery"))) { return; }
        const key = event.key;
        if (O.view === "slideshow") {
            // "left right for previous and next video, up down for audio
            // volume" (the player's, `playerKey`). Page Up and Down step too.
            const plain = !event.shiftKey;
            if (key === "PageUp" || (key === "ArrowLeft" && plain)) { stepOutput(-1); }
            else if (key === "PageDown" || (key === "ArrowRight" && plain)) { stepOutput(1); }
            else { playerKey(event); return; }
            event.preventDefault();
            event.stopPropagation();
            wakeStage();
            return;
        }
        const columns = O.gallery.layout ? O.gallery.layout.columns : 1;
        if (key === "ArrowRight") { stepOutput(1); }
        else if (key === "ArrowLeft") { stepOutput(-1); }
        else if (key === "ArrowDown") { stepOutput(columns); }
        else if (key === "ArrowUp") { stepOutput(-columns); }
        else if (key === "Home") { if (O.items.length) { selectOutput(O.items[0].id, true); } }
        else if (key === "End") { if (O.items.length) { selectOutput(O.items[O.items.length - 1].id, true); } }
        else if (key === "Enter") { if (O.chosen && O.position.has(O.chosen)) { openSlideshowOn(O.chosen); } else { return; } }
        else if (key === "k" || key === "K") { togglePreview(); }
        else if (key === "f" || key === "F") {
            if (O.chosen && O.position.has(O.chosen)) { openOutputFullscreen(O.chosen, true); } else { return; }
        }
        else { return; }
        event.preventDefault();
        event.stopPropagation();
    }

    /**
     * Away: another of Forge's tabs on screen with the view still open, or
     * the page hidden. A <video> in a box nobody can see goes on playing -
     * with sound, on the stage - and a paused one can keep its download open,
     * half read, for as long as the page lives: the user's word for this
     * extension is "no live connection". So away, both let go of their file:
     * the tile's preview, which starts again from its first frame on the
     * return, and the stage's player, which comes back at the moment it left,
     * playing if it was.
     */
    function syncOutputsAway() {
        const O = S.outputs;
        const panel = O.dom ? O.dom.panel : null;
        if (!panel || !outputsOpen()) { return; }
        const away = !!document.hidden || !outputsOnScreen();
        if (away === !!O.away) { return; }
        O.away = away;
        const stage = O.player;
        if (away) {
            releasePreview();
            if (stage && stage.getAttribute("src") && !O.stageAway) {
                O.stageAway = { id: O.chosen, time: stage.currentTime || 0, playing: !stage.paused && !stage.ended };
                try {
                    stage.pause();
                    stage.removeAttribute("src");
                    stage.load();
                } catch (e) { /* torn down */ }
            }
            note("outputs: let go of every video while " + (document.hidden ? "the page is hidden" : "another tab is on screen"));
            return;
        }
        startPreview();
        const left = O.stageAway;
        O.stageAway = null;
        const item = left ? O.byId.get(left.id) : null;
        if (left && item && stage && stage.isConnected && O.view === "slideshow" && O.chosen === left.id) {
            stage.addEventListener("loadedmetadata", function () {
                try { stage.currentTime = left.time; } catch (e) { /* not seekable yet */ }
                if (left.playing) {
                    const started = stage.play();
                    if (started && typeof started.catch === "function") { started.catch(function () { /* refused */ }); }
                }
            }, { once: true });
            stage.src = item.url;
        }
    }

    function onOutputsShown() { syncOutputsAway(); }

    function onOutputsVisibility() { syncOutputsAway(); }

    /**
     * Open the view over the whole window.
     *
     * A panel with no shape on the tab until a class puts it over
     * everything: a thing that wants the screen, reached from one button,
     * and closed by Escape or its own Close. ``view`` opens that view for this
     * visit; without it, the view this browser last chose (the gallery until
     * one is chosen). What was read last time is drawn at once, and the
     * folder is read again behind it.
     */
    function openOutputs(view) {
        const panel = outputsPanel();
        if (!panel) { return false; }
        const O = S.outputs;
        const prefs = outputPrefs();
        O.sort = prefs.sort;
        O.fit = prefs.fit;
        O.gallery.perRowWanted = prefs.perRow;
        O.view = view === "slideshow" || view === "gallery" ? view : prefs.view;
        if (O.sort === "shuffle" && !O.seed) { O.seed = shuffleSeed(false); }
        // Before the class, so the measurement does not find this panel.
        applyHeaderInset();
        watchHeaderInset();
        panel.classList.add(EDITOR_OPEN_CLASS);
        outputsDom();
        if (S.outputsKey) { document.removeEventListener("keydown", S.outputsKey, true); }
        S.outputsKey = outputsKey;
        document.addEventListener("keydown", S.outputsKey, true);
        if (!O.visibilityWatch) {
            O.visibilityWatch = onOutputsVisibility;
            document.addEventListener("visibilitychange", O.visibilityWatch);
        }
        if (!O.all.length) { O.message = "Reading WanGP's output folder\u2026"; }
        O.landing = true;
        arrangeOutputs();
        setOutputsView(O.view, false);
        askOutputs(0);
        return true;
    }

    function closeOutputs() {
        const panel = outputsPanel();
        const O = S.outputs;
        if (O.confirm) { closeConfirm(false); }
        O.away = false;
        O.stageAway = null;
        releasePreview();
        stopPosters();
        endOutputScrub();
        stopPlayer();
        if (O.controls && O.controls.forget) { O.controls.forget(); }
        O.controls = null;
        O.player = null;
        stopTiles();
        if (O.stage) {
            const media = O.stage.querySelector(".minipaint-clip-output-stage-media");
            if (media && media.tagName === "VIDEO" && media.getAttribute("src")) {
                media.removeAttribute("src");
                try { media.load(); } catch (e) { /* torn down */ }
            }
        }
        if (panel) { panel.classList.remove(EDITOR_OPEN_CLASS); }
        if (S.outputsKey) { document.removeEventListener("keydown", S.outputsKey, true); S.outputsKey = null; }
        return true;
    }

    /** What the view is doing, for the journal and the checks. */
    function outputsState() {
        const O = S.outputs;
        const G = O.gallery;
        const rows = outputGridRows();
        const preview = G.preview;
        return { open: outputsOpen(), view: O.view, sort: O.sort, filter: O.filter, fit: O.fit,
                 total: O.all.length, shown: O.items.length, chosen: O.chosen,
                 order: O.items.slice(0, 400).map(function (item) { return item.id; }),
                 columns: G.layout ? G.layout.columns : 0,
                 range: G.layout ? { min: G.layout.range.min, max: G.layout.range.max } : null,
                 rows: rows ? { first: rows.first, last: rows.last } : null,
                 rendered: G.rendered.size, posters: Array.from(G.posters.values()).filter(function (one) { return !!one.url; }).length,
                 inflight: Array.from(G.inflight.keys()), visible: wantedPosters().visible,
                 started: G.stats.started, dropped: G.stats.dropped, done: G.stats.done, failed: G.stats.failed,
                 asked: G.stats.order.slice(-200),
                 posterless: !!O.posterless,
                 concurrency: posterConcurrency(),
                 preview: G.previewId, playing: !!(preview && preview.isConnected && !preview.paused),
                 previewMuted: !!(preview && preview.muted), previewLoop: !!(preview && preview.loop),
                 videos: Array.from(document.querySelectorAll("#" + OUTPUTS_PANEL_ID + " video")).filter(function (video) {
                     return !video.paused && !!video.getAttribute("src");
                 }).length,
                 strip: O.strip ? O.strip.childElementCount : 0, stripStart: O.stripStart || 0,
                 scrubbing: !!G.scrub, scrubber: !!(O.dom && O.dom.scrubber && !O.dom.scrubber.hidden) };
    }


    /* ------------------------------------------------------------------ */
    /* History: the last ten prompts sent from here, as typed                */
    /* ------------------------------------------------------------------ */

    /**
     * Asked for: "the history for the last ten prompts submitted from
     * clipboard to wangp. Not the enhanced, but the original raw input ... a
     * new button in the right column 'History' ... a list that i can scroll,
     * view, and choose to load."
     *
     * The list is the server's (``prompts``), read over this tab's own route
     * when the dialog opens and never held open: a page has one connection to
     * Forge under HTTP/2 and six under HTTP/1.1, and both reads here carry a
     * deadline. Load writes the composer's draft over the same route and then
     * puts the very text it answered with in the Prompt box - so it works with
     * the framework's channel gone, and the box and the draft cannot disagree.
     * It touches nothing else: the pictures, the enhancement switch and the
     * queue stay as they are, and nothing is queued.
     *
     * A dialog, on the page's dialog layer, so nothing another extension
     * floats over Forge covers it; and announced as one (``minipaint:overlay``),
     * so the Forge Assistant's panel puts itself away while it is up, exactly
     * as it does for the Send to WanGP popup.
     */
    const PROMPTS_ROUTE = "/minipaint-clipboard/prompts";
    const PROMPTS_CLASS = "minipaint-clip-prompts";
    const PROMPTS_BUTTON_ID = "minipaint_clipboard_prompt_history";
    const PROMPTS_TITLE_ID = "minipaint_clipboard_prompts_title";
    //: One ask of the route: a list of ten from a small document, or one write.
    const PROMPTS_TIMEOUT_MS = 15000;
    //: Said whenever this dialog takes the page and gives it back. See the
    //: popup's own OVERLAY_EVENT in minipaint_intercept.js.
    const OVERLAY_EVENT = "minipaint:overlay";
    const PROMPTS_OVERLAY = "clipboard-history";

    function promptsRoot() { return S.prompts.dom ? S.prompts.dom.root : null; }

    function promptHistoryOpen() {
        const element = promptsRoot();
        return !!(element && !element.hidden);
    }

    function announceOverlay(open) { announceOverlayAs(PROMPTS_OVERLAY, open); }

    function announceOverlayAs(name, open) {
        try {
            document.dispatchEvent(new CustomEvent(OVERLAY_EVENT, {
                detail: { name: name, open: !!open, modal: true }
            }));
        } catch (e) { /* nothing here depends on being heard */ }
    }

    function buildPromptHistory() {
        if (S.prompts.dom && S.prompts.dom.root.isConnected) { return S.prompts.dom; }
        const host = root();
        if (!host) { return null; }
        // The layer: the window below the theme's header, transparent, so a
        // press anywhere outside the dialog is a way out of it.
        const layer = el("div", PROMPTS_CLASS);
        layer.hidden = true;
        const dialog = el("div", PROMPTS_CLASS + "-dialog");
        dialog.setAttribute("role", "dialog");
        dialog.setAttribute("aria-modal", "true");
        dialog.setAttribute("aria-labelledby", PROMPTS_TITLE_ID);
        const head = el("div", PROMPTS_CLASS + "-head");
        const title = el("b", PROMPTS_CLASS + "-title", "Prompt history");
        title.id = PROMPTS_TITLE_ID;
        // A word, not a cross: the host's theme turns a span or a button
        // holding one of its glyphs into an icon of its own.
        const close = el("button", PROMPTS_CLASS + "-close", "Close");
        close.type = "button";
        close.title = "Close (Escape)";
        head.appendChild(title);
        head.appendChild(close);
        dialog.appendChild(head);
        dialog.appendChild(el("div", PROMPTS_CLASS + "-hint",
            "The last ten prompts sent to WanGP from here, as you typed them. Load puts one in the Prompt box; nothing is queued."));
        const message = el("div", PROMPTS_CLASS + "-message");
        message.setAttribute("role", "status");
        message.hidden = true;
        dialog.appendChild(message);
        const list = el("ol", PROMPTS_CLASS + "-list");
        dialog.appendChild(list);
        layer.appendChild(dialog);
        layer.addEventListener("click", onPromptHistoryClick);
        host.appendChild(layer);
        S.prompts.dom = { root: layer, dialog: dialog, list: list, message: message, close: close };
        return S.prompts.dom;
    }

    function promptsMessage(text, failure) {
        const dom = S.prompts.dom;
        if (!dom) { return; }
        dom.message.textContent = text || "";
        dom.message.hidden = !text;
        dom.message.classList.toggle(PROMPTS_CLASS + "-failure", !!failure);
    }

    /** One ask of the route, bounded. ``body`` null is the list; else a POST. */
    function askPrompts(body) {
        if (!body && S.prompts.read) { return S.prompts.read; }
        let controller = null;
        let cutoff = 0;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        if (controller) {
            cutoff = setTimeout(function () { try { controller.abort(); } catch (e) { /* settled */ } }, PROMPTS_TIMEOUT_MS);
        }
        const options = { credentials: "same-origin", cache: "no-store" };
        if (body) {
            options.method = "POST";
            options.headers = { "Content-Type": "application/json" };
            options.body = JSON.stringify(body);
        }
        if (controller) { options.signal = controller.signal; }
        const asked = fetch(PROMPTS_ROUTE, options).then(function (response) {
            return response.json();
        }).then(function (answer) {
            serverSilent(false);
            return answer && typeof answer === "object" ? answer : null;
        }, function (error) {
            note("prompt history: no answer (" + ((error && error.message) || error) + ")");
            serverSilent(true, "the prompt history");
            return null;
        }).then(function (answer) {
            if (cutoff) { clearTimeout(cutoff); }
            if (!body && S.prompts.read === asked) { S.prompts.read = null; }
            return answer;
        });
        if (!body) { S.prompts.read = asked; }
        return asked;
    }

    function promptEntry(entry) {
        const item = el("li", PROMPTS_CLASS + "-entry");
        item.dataset.prompt = entry.id;
        const meta = el("div", PROMPTS_CLASS + "-meta");
        meta.appendChild(el("span", PROMPTS_CLASS + "-when", entry.when || ""));
        if (entry.model) {
            const model = el("span", PROMPTS_CLASS + "-model", entry.model);
            model.title = entry.target_label ? entry.model + " (" + entry.target_label + ")" : entry.model;
            meta.appendChild(model);
        }
        if (entry.enhanced) {
            const enhanced = el("span", "minipaint-clip-badge", "enhanced");
            enhanced.title = "This press was enhanced: WanGP was sent the prompt the writer made of these words. Load puts back the words.";
            meta.appendChild(enhanced);
        }
        if (entry.origin) { meta.appendChild(el("span", "minipaint-clip-badge", entry.origin)); }
        // One line of facts and the two buttons, then the words: ten entries
        // should be mostly words.
        const row = el("div", PROMPTS_CLASS + "-row");
        row.appendChild(meta);
        item.appendChild(row);
        // The whole text, as it was typed - its line breaks too, because to
        // WanGP each line can be a prompt of its own. Clamped until More.
        const text = el("div", PROMPTS_CLASS + "-text", entry.prompt || "");
        text.dataset.expanded = "0";
        item.appendChild(text);
        const actions = el("div", PROMPTS_CLASS + "-actions");
        const more = el("button", PROMPTS_CLASS + "-more", "More");
        more.type = "button";
        more.dataset.promptMore = entry.id;
        more.setAttribute("aria-expanded", "false");
        more.hidden = true;
        const load = el("button", PROMPTS_CLASS + "-load", "Load");
        load.type = "button";
        load.dataset.promptLoad = entry.id;
        load.title = "Put this prompt in the Prompt box. The pictures stay as they are, and nothing is queued.";
        actions.appendChild(more);
        actions.appendChild(load);
        row.appendChild(actions);
        return item;
    }

    /** More is offered only where the clamp is hiding something. */
    function offerMore(list) {
        for (const item of Array.from(list.querySelectorAll("." + PROMPTS_CLASS + "-entry"))) {
            const text = item.querySelector("." + PROMPTS_CLASS + "-text");
            const more = item.querySelector("." + PROMPTS_CLASS + "-more");
            if (!text || !more || text.dataset.expanded === "1") { continue; }
            more.hidden = !(text.scrollHeight > text.clientHeight + 1);
        }
    }

    function drawPromptHistory(answer) {
        const dom = buildPromptHistory();
        if (!dom) { return; }
        const entries = answer && Array.isArray(answer.entries) ? answer.entries : [];
        S.prompts.entries = entries.length;
        dom.list.innerHTML = "";
        dom.list.classList.toggle("minipaint-clip-empty", !entries.length);
        if (!entries.length) {
            dom.list.appendChild(el("li", PROMPTS_CLASS + "-empty", "No prompt has been sent to WanGP from here yet."));
            return;
        }
        for (const entry of entries) { dom.list.appendChild(promptEntry(entry)); }
        const settle = typeof requestAnimationFrame === "function" ? requestAnimationFrame : function (fn) { return setTimeout(fn, 0); };
        settle(function () { offerMore(dom.list); });
    }

    function openPromptHistory() {
        const dom = buildPromptHistory();
        if (!dom) { return false; }
        if (S.menu && !S.menu.hidden) { closeMenu(); }
        const was = promptHistoryOpen();
        applyHeaderInset();
        watchHeaderInset();
        dom.root.hidden = false;
        if (!was) {
            announceOverlay(true);
            if (S.promptsKey) { document.removeEventListener("keydown", S.promptsKey, true); }
            S.promptsKey = function (event) {
                if (event.key !== "Escape" || !promptHistoryOpen()) { return; }
                event.stopPropagation();
                event.preventDefault();
                closePromptHistory();
            };
            document.addEventListener("keydown", S.promptsKey, true);
        }
        promptsMessage("", false);
        if (!dom.list.children.length) { dom.list.appendChild(el("li", PROMPTS_CLASS + "-empty", "Reading…")); }
        try { dom.close.focus(); } catch (e) { /* focus is a courtesy */ }
        S.prompts.drawn = (S.prompts.drawn || 0) + 1;
        const asked = S.prompts.drawn;
        return askPrompts(null).then(function (answer) {
            if (asked !== S.prompts.drawn || !promptHistoryOpen()) { return answer; }
            if (!answer || answer.ok !== true) {
                drawPromptHistory({ entries: [] });
                promptsMessage((answer && answer.message) || "Forge did not answer, so the history could not be read. Close and try again.", true);
                return answer;
            }
            drawPromptHistory(answer);
            note("prompt history: opened (" + (answer.entries || []).length + " of " + (answer.max || 10) + ")");
            return answer;
        });
    }

    function closePromptHistory() {
        const element = promptsRoot();
        if (!element || element.hidden) { return false; }
        element.hidden = true;
        if (S.promptsKey) { document.removeEventListener("keydown", S.promptsKey, true); S.promptsKey = null; }
        announceOverlay(false);
        const host = byId(PROMPTS_BUTTON_ID);
        const button = host ? (host.tagName === "BUTTON" ? host : host.querySelector("button")) : null;
        if (button && typeof button.focus === "function") {
            try { button.focus(); } catch (e) { /* focus is a courtesy */ }
        }
        return true;
    }

    /** Load: the server puts the words in the draft, then this page puts the
     *  same words in the box. Nothing else on the composer moves. */
    function loadPrompt(entryId, button) {
        if (!entryId || S.prompts.loading) { return Promise.resolve(null); }
        S.prompts.loading = entryId;
        if (button) { button.disabled = true; }
        return askPrompts({ action: "load", id: entryId }).then(function (answer) {
            S.prompts.loading = "";
            if (answer && answer.ok === true && typeof answer.prompt === "string") {
                const written = sendInput(PROMPT_ID, answer.prompt);
                note("prompt history: " + String(entryId).slice(0, 8) + " loaded" + (written ? "" : " (the prompt box is missing)"));
                closePromptHistory();
                toast(answer.status || "Prompt loaded from History. Nothing was queued.");
                return answer;
            }
            if (button) { button.disabled = false; }
            if (answer && Array.isArray(answer.entries)) { drawPromptHistory(answer); }
            promptsMessage((answer && answer.message) || "Forge did not answer; nothing was loaded.", true);
            return answer;
        });
    }

    function onPromptHistoryClick(event) {
        const dom = S.prompts.dom;
        const target = event.target;
        if (!dom || !target) { return; }
        if (target === dom.root) { closePromptHistory(); return; }
        if (!target.closest) { return; }
        if (target.closest("." + PROMPTS_CLASS + "-close")) { closePromptHistory(); return; }
        const load = target.closest("[data-prompt-load]");
        if (load) { loadPrompt(load.dataset.promptLoad, load); return; }
        const more = target.closest("[data-prompt-more]");
        if (more) {
            const item = more.closest("." + PROMPTS_CLASS + "-entry");
            const text = item ? item.querySelector("." + PROMPTS_CLASS + "-text") : null;
            if (!text) { return; }
            const open = text.dataset.expanded !== "1";
            text.dataset.expanded = open ? "1" : "0";
            more.textContent = open ? "Less" : "More";
            more.setAttribute("aria-expanded", open ? "true" : "false");
        }
    }

    /* ------------------------------------------------------------------ */
    /* In view first: the grid's tiles and their thumbnails                 */
    /* ------------------------------------------------------------------ */
    //
    // The grid shows one folder at a time - the storage folder, or an
    // archive in its place (below) - and both the same way. Neither is
    // paged: the server answers every picture in one listing, and the grid
    // draws all of them - as tiles that are only places until they are
    // looked at. This was an archive's way first; the storage folder was
    // paged, sixty at a time, until it was asked for: "i prefer the way
    // archive loads, which is not pages, but only rendering thumbnails in
    // view and cache". So what is here is one renderer and one loader for
    // both, told apart by three things only: where a thumbnail is asked for
    // (thumbUrlOf), what a tile is named by (tileId), and whether a picture
    // may be renamed and deleted (an archive's may not; see select).
    //
    // WHAT A TILE COSTS. Nothing, until it is on screen: a tile's picture has
    // no address until its turn comes, so ten thousand tiles are ten
    // thousand empty boxes and no request. And only the rows near the view
    // are in the document at all; the rest are a height the scroll bar
    // knows about. A grid of a whole folder is a few hundred nodes, in
    // reading order, so a Tab from one tile goes to the next.
    //
    // WHAT LOADS, AND IN WHAT ORDER. What is in view, in reading order, and
    // then what is about to be. A thumbnail is asked for over plain HTTP - no
    // stream, nothing held open - a few at a time, each with a deadline, and
    // made on the server the first time anybody looks. The order is decided
    // again whenever the view moves: a request for a tile that has left the
    // view is dropped while what is now in view waits, so what you are
    // looking at is always what comes next - scroll a long way and the
    // pictures you scrolled past are never asked for at all. The server
    // finishes a thumbnail it started, so a dropped request costs it nothing
    // it will not use: the next look at that tile is a cache read.
    //
    // WHAT IS KEPT. Each thumbnail's URL carries the file's size and time, so
    // the server answers it as immutable and the browser keeps it; a picture
    // seen once is not asked of the server again until the file changes or
    // the browser's cache is cleared. The page keeps the last few hundred it
    // drew as object URLs besides, by tile id, so scrolling back - or going
    // back to the folder from an archive - is instant.

    //: One thumbnail: a cache read in milliseconds, a large photograph's
    //: first decode in a second or two. Past this the request is dropped and
    //: tried once more later; a second miss marks the tile.
    const THUMB_TIMEOUT_MS = 20000;
    const THUMB_TRIES = 2;
    //: How many thumbnails are asked for at once. Over HTTP/1.1 a page has six
    //: connections to this origin; this leaves the rest to everything else.
    const THUMB_CONCURRENCY = 3;
    //: Drawn thumbnails kept as object URLs, for scrolling back.
    const THUMB_KEEP = 800;
    //: Rows in the document beyond the view, each way.
    const OVERSCAN_ROWS = 2;
    //: How far past the view is asked for once the view itself is done, in
    //: screens.
    const AHEAD_SCREENS = 1;
    //: New requests wait for the view to settle this long after a scroll -
    //: a fling across a thousand rows starts nothing for the rows it passes -
    //: and are started at least this often during a long slow scroll.
    const PUMP_SETTLE_MS = 80;
    const PUMP_EVERY_MS = 200;

    /* -- what the two folders differ in --------------------------------- */

    /** The id a tile carries for the listing's `key`: an archive picture's
     *  reference, or the storage folder's asset id, which is its key. */
    function tileId(key) { return archiveActive() ? archiveRef(key) : String(key); }

    /** The key in the listing on screen that a tile id names, or "". */
    function keyOf(id) {
        if (typeof id !== "string" || !id) { return ""; }
        if (!archiveActive()) { return isArchiveRef(id) ? "" : id; }
        const prefix = ARCHIVE_REF_PREFIX + S.grid.view + "-";
        return id.indexOf(prefix) === 0 ? id.slice(prefix.length) : "";
    }

    /** Whether the folder on screen lists this picture: on screen or not. */
    function listed(id) {
        const key = keyOf(id);
        return !!key && S.grid.index.has(key);
    }

    /** Where a thumbnail is asked for: the archive's route or the library's. */
    function thumbUrlOf(key, version) {
        return archiveActive() ? archiveThumbUrl(archiveRef(key), version) : imageUrl(key, version);
    }

    /** The listing's row at `index`, as a tile reads it. */
    function itemAt(index) {
        const row = S.grid.items[index] || [];
        const key = String(row[0] || "");
        return { key: key, id: tileId(key), name: String(row[1] || ""), bytes: Number(row[2] || 0),
                 v: String(row[3] || ""), w: Number(row[4] || 0), h: Number(row[5] || 0) };
    }

    /* -- placing tiles ------------------------------------------------- */

    /**
     * The grid, worked out rather than laid out: as many columns as the
     * slider counts, sharing the row (applyPerRow), the same row height and
     * the same gap the grid declares - so every cell is identical, and the
     * place of tile ten thousand is a multiplication. Every tile drawn is
     * put where the layout says it belongs, which only writes the ones that
     * moved: a listing that came back, or a row shared out anew.
     */
    function layoutGrid() {
        const grid = gridElement();
        const track = gridTrack();
        if (!grid || !track) { return null; }
        // Hidden with its tab: nothing to measure, and a layout worked out
        // from a width of nothing would be one column ten thousand rows high.
        // The one it had stands until the tab is back (onGridResize).
        if (!grid.clientWidth) { return S.grid.layout; }
        const style = getComputedStyle(grid);
        const gap = parseFloat(style.rowGap) || parseFloat(style.columnGap) || 8;
        const room = Math.max(1, track.clientWidth || (grid.clientWidth - parseFloat(style.paddingLeft || 0) - parseFloat(style.paddingRight || 0)));
        // The row the slider counts, shared out the same way (applyPerRow).
        const columns = Math.max(1, S.perRow || Math.floor((room + gap) / (DEFAULT_THUMB + TILE_FRAME + gap)) || 1);
        const cellWidth = Math.max(1, (room - (columns - 1) * gap) / columns);
        const thumb = cellWidth - TILE_FRAME;
        const cellHeight = thumb + TILE_CAPTION;
        const rows = Math.ceil(S.grid.items.length / columns);
        const height = rows ? rows * cellHeight + (rows - 1) * gap : 0;
        const layout = { columns: columns, rows: rows, cellWidth: cellWidth, cellHeight: cellHeight, gap: gap,
                         padTop: parseFloat(style.paddingTop || 0), height: height };
        S.grid.layout = layout;
        if (track.style.getPropertyValue("height") !== height + "px") { pin(track, { "height": height + "px" }); }
        for (const entry of S.grid.rendered) {
            const at = S.grid.index.get(entry[0]);
            if (at !== undefined) { placeTile(entry[1], at); }
        }
        return layout;
    }

    /** The rows in view, and the ones the document holds around them. */
    function gridRows() {
        const grid = gridElement();
        const layout = S.grid.layout;
        if (!grid || !layout || !layout.rows) { return null; }
        const step = layout.cellHeight + layout.gap;
        const top = Math.max(0, grid.scrollTop - layout.padTop);
        const bottom = top + Math.max(0, grid.clientHeight);
        const first = Math.max(0, Math.min(layout.rows - 1, Math.floor(top / step)));
        const last = Math.min(layout.rows - 1, Math.max(first, Math.floor(Math.max(0, bottom - 1) / step)));
        return { first: first, last: last, step: step, screenRows: Math.max(1, last - first + 1) };
    }

    /** Put a tile in its row and column, writing only what moved. */
    function placeTile(tile, index) {
        const layout = S.grid.layout;
        if (!layout) { return; }
        const row = Math.floor(index / layout.columns);
        const column = index % layout.columns;
        // Fractions kept: the row is shared to the pixel, and a column
        // rounded on its own would leave the row a pixel short or over.
        const px = function (value) { return (Math.round(value * 100) / 100) + "px"; };
        const wanted = {
            "left": px(column * (layout.cellWidth + layout.gap)),
            "top": px(row * (layout.cellHeight + layout.gap)),
            "width": px(layout.cellWidth),
            "height": px(layout.cellHeight)
        };
        for (const property in wanted) {
            if (tile.style.getPropertyValue(property) !== wanted[property]) {
                tile.style.setProperty(property, wanted[property], "important");
            }
        }
    }

    function buildPlace(index) {
        const item = itemAt(index);
        const tile = buildTile(item);
        tile.dataset.key = item.key;
        placeTile(tile, index);
        const on = !!S.selected && S.selected === item.id;
        tile.classList.toggle("minipaint-clip-selected", on);
        tile.setAttribute("aria-selected", on ? "true" : "false");
        paintThumb(tile, item.key);
        return tile;
    }

    /**
     * Put the rows near the view in the document, and only those - in
     * reading order, so the keyboard walks them as they are seen. A tile
     * already there is left where it is in the document; only one that is
     * out of its order is moved, which is what a new sort asks of nearly
     * all of them and a scroll of none.
     */
    function renderGrid() {
        const track = gridTrack();
        if (!track) { return; }
        const rows = gridRows();
        if (!rows) {
            for (const tile of S.grid.rendered.values()) { if (tile.parentNode) { tile.parentNode.removeChild(tile); } }
            S.grid.rendered = new Map();
            return;
        }
        const columns = S.grid.layout.columns;
        const from = Math.max(0, (rows.first - OVERSCAN_ROWS) * columns);
        const to = Math.min(S.grid.items.length, (rows.last + 1 + OVERSCAN_ROWS) * columns);
        for (const entry of Array.from(S.grid.rendered)) {
            const at = S.grid.index.get(entry[0]);
            if (at === undefined || at < from || at >= to) {
                if (entry[1].parentNode) { entry[1].parentNode.removeChild(entry[1]); }
                S.grid.rendered.delete(entry[0]);
            }
        }
        let cursor = track.firstElementChild;
        for (let index = from; index < to; index += 1) {
            const key = String(S.grid.items[index][0]);
            let tile = S.grid.rendered.get(key);
            if (!tile) {
                tile = buildPlace(index);
                S.grid.rendered.set(key, tile);
            }
            if (cursor === tile) { cursor = tile.nextElementSibling; continue; }
            track.insertBefore(tile, cursor);
        }
        // Anything the track still holds that is not one of these: nothing,
        // unless something other than this file put it there.
        while (cursor) {
            const following = cursor.nextElementSibling;
            if (!S.grid.rendered.has(cursor.dataset ? cursor.dataset.key : "")) { track.removeChild(cursor); }
            cursor = following;
        }
    }

    /* -- where the selection is ---------------------------------------- */

    /** The scroll that puts position `index`'s row in the middle of the
     *  view, where the list lets it be there. */
    function centredTop(index) {
        const grid = gridElement();
        const layout = S.grid.layout;
        if (!grid || !layout || !layout.columns) { return 0; }
        const row = Math.floor(index / layout.columns);
        const top = layout.padTop + row * (layout.cellHeight + layout.gap);
        const max = Math.max(0, grid.scrollHeight - grid.clientHeight);
        return Math.min(max, Math.max(0, Math.round(top - (grid.clientHeight - layout.cellHeight) / 2)));
    }

    /** Bring the picture at `index` into the middle of the view, and fill
     *  the view in as after a scroll. */
    function centreOn(index) {
        const grid = gridElement();
        if (!grid || !S.grid.layout) { return false; }
        grid.scrollTop = centredTop(index);
        S.grid.scrollTop = grid.scrollTop;
        renderGrid();
        pumpThumbs(true);
        scheduleScrubber();
        return true;
    }

    /** Where the selected picture is in the folder on screen - its place in
     *  the listing, the scroll that centres it, and whether any of its tile
     *  is in view - or null when nothing listed here is selected. */
    function selectionPlace() {
        const grid = gridElement();
        const layout = S.grid.layout;
        if (!S.selected || !grid || !layout || !layout.columns) { return null; }
        const index = S.grid.index.get(keyOf(S.selected));
        if (index === undefined) { return null; }
        const top = layout.padTop + Math.floor(index / layout.columns) * (layout.cellHeight + layout.gap);
        const inView = top + layout.cellHeight > grid.scrollTop && top < grid.scrollTop + grid.clientHeight;
        return { index: index, target: centredTop(index), inView: inView };
    }

    /** The scrubber's mark, pressed: the selected picture brought into view
     *  wherever it is in the folder - the virtual "selection on page N". */
    function showSelection() {
        const place = selectionPlace();
        if (!place) { return false; }
        note("grid: brought the selection into view from the scrubber's mark");
        return centreOn(place.index);
    }

    /* -- the thumbnails, in view first ---------------------------------- */

    function paintThumb(tile, key) {
        const id = tileId(key);
        const held = S.grid.thumbs.get(id);
        const picture = tile.querySelector("img");
        if (!picture) { return; }
        if (held && held.url) {
            // Used again: the newest end of the keep list.
            S.grid.thumbs.delete(id);
            S.grid.thumbs.set(id, held);
            pin(picture, { "display": PICTURE_GEOMETRY.display });
            tile.classList.remove("minipaint-clip-item-missing");
            if (picture.getAttribute("src") !== held.url) { picture.src = held.url; }
        } else if (held && held.state === "failed") {
            tile.classList.add("minipaint-clip-item-missing");
            pin(picture, { "display": "none" });
        }
    }

    function needsThumb(key) {
        if (S.grid.inflight.has(key)) { return false; }
        const held = S.grid.thumbs.get(tileId(key));
        return !held || (!held.url && held.state !== "failed");
    }

    /**
     * After a new listing: a thumbnail - or a request for one - of a version
     * the listing no longer names is let go, because a file that changed is
     * a new picture; so is one of a picture this folder no longer lists.
     * Another folder's are left alone, for going back to it.
     */
    function forgetStale() {
        const version = function (key) {
            const at = S.grid.index.get(key);
            return at === undefined ? null : String(S.grid.items[at][3] || "");
        };
        for (const entry of Array.from(S.grid.inflight)) {
            if (version(entry[0]) !== entry[1].v) { dropThumb(entry[0], entry[1]); }
        }
        for (const entry of Array.from(S.grid.thumbs)) {
            const key = keyOf(entry[0]);
            if (!key || version(key) === entry[1].v) { continue; }
            if (entry[1].url) { try { URL.revokeObjectURL(entry[1].url); } catch (e) { /* gone already */ } }
            S.grid.thumbs.delete(entry[0]);
        }
    }

    /**
     * What to ask for, in order: the tiles in view in reading order, then
     * the rows below the view, then the rows above it, nearest first.
     */
    function wantedThumbs() {
        const rows = gridRows();
        const visible = [];
        const ahead = [];
        if (!rows || !tabVisible()) { return { visible: visible, ahead: ahead }; }
        const columns = S.grid.layout.columns;
        const count = S.grid.items.length;
        const take = function (row, into) {
            for (let index = row * columns; index < Math.min(count, (row + 1) * columns); index += 1) {
                into.push(String(S.grid.items[index][0]));
            }
        };
        for (let row = rows.first; row <= rows.last; row += 1) { take(row, visible); }
        const reach = Math.ceil(rows.screenRows * AHEAD_SCREENS);
        for (let step = 1; step <= reach; step += 1) {
            if (rows.last + step < S.grid.layout.rows) { take(rows.last + step, ahead); }
            if (rows.first - step >= 0) { take(rows.first - step, ahead); }
        }
        return { visible: visible, ahead: ahead };
    }

    /**
     * Decide again what is asked for, and ask.
     *
     * Every request for a tile outside the view and what is just past it is
     * dropped; so is every request for a tile outside the view while a tile
     * IN it is still waiting - what you are looking at goes first, always.
     * New requests start only once the view has settled (``PUMP_SETTLE_MS``)
     * or every ``PUMP_EVERY_MS`` while it keeps moving, so a fling across the
     * folder asks for nothing on its way.
     */
    function pumpThumbs(now) {
        S.grid.pumpTimer = 0;
        const want = wantedThumbs();
        const visible = new Set(want.visible);
        const keep = new Set(want.visible.concat(want.ahead));
        const waiting = want.visible.some(needsThumb);
        for (const entry of Array.from(S.grid.inflight)) {
            if (!keep.has(entry[0]) || (waiting && !visible.has(entry[0]))) { dropThumb(entry[0], entry[1]); }
        }
        // Held on the scrubber and moving: nothing new is asked for until it
        // rests (armScrubPause) or is let go (endScrub), and then only for
        // where it stopped.
        if (S.scrub && !S.scrub.paused) { return; }
        const moment = Date.now();
        const settled = now || moment - S.grid.scrolledAt >= PUMP_SETTLE_MS || moment - S.grid.startedAt >= PUMP_EVERY_MS;
        if (!settled) {
            const wait = Math.max(0, Math.min(PUMP_SETTLE_MS - (moment - S.grid.scrolledAt),
                                              PUMP_EVERY_MS - (moment - S.grid.startedAt)));
            schedulePump(wait + 1);
            return;
        }
        const order = want.visible.concat(want.ahead).filter(needsThumb);
        while (S.grid.inflight.size < THUMB_CONCURRENCY && order.length) {
            startThumb(order.shift());
        }
    }

    function schedulePump(delay) {
        if (S.grid.pumpTimer) { return; }
        S.grid.pumpTimer = setTimeout(function () { pumpThumbs(false); }, Math.max(0, delay || 0));
    }

    function startThumb(key) {
        const index = S.grid.index.get(key);
        if (index === undefined) { return; }
        const version = String(S.grid.items[index][3] || "");
        const id = tileId(key);
        let controller = null;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        const job = { controller: controller, timedOut: false, dropped: false, timer: 0, view: S.grid.view, v: version };
        job.timer = setTimeout(function () {
            job.timedOut = true;
            if (controller) { try { controller.abort(); } catch (e) { /* settled */ } }
        }, THUMB_TIMEOUT_MS);
        S.grid.inflight.set(key, job);
        S.grid.startedAt = Date.now();
        S.grid.stats.started += 1;
        S.grid.stats.order.push(key);
        if (S.grid.stats.order.length > 400) { S.grid.stats.order.splice(0, 200); }
        const options = { credentials: "same-origin" };
        if (controller) { options.signal = controller.signal; }
        // What is still this folder's, at this version, when the answer comes.
        const current = function () {
            const at = S.grid.index.get(key);
            return job.view === S.grid.view && at !== undefined && String(S.grid.items[at][3] || "") === job.v;
        };
        fetch(thumbUrlOf(key, version), options).then(function (response) {
            if (!response.ok) {
                const error = new Error("HTTP " + response.status);
                error.status = response.status;
                throw error;
            }
            return response.blob();
        }).then(function (blob) {
            if (!current()) { return; }
            const was = S.grid.thumbs.get(id);
            if (was && was.url) { try { URL.revokeObjectURL(was.url); } catch (e) { /* gone already */ } }
            S.grid.thumbs.set(id, { url: URL.createObjectURL(blob), state: "done", tries: 0, v: job.v });
            S.grid.stats.done += 1;
            keepThumbs();
            const tile = S.grid.rendered.get(key);
            if (tile) { paintThumb(tile, key); }
        }).catch(function (error) {
            if (job.dropped || !current()) { return; }
            let held = S.grid.thumbs.get(id);
            if (!held || held.v !== job.v) { held = { url: "", state: "idle", tries: 0, v: job.v }; }
            held.tries = (held.tries || 0) + 1;
            const status = error && error.status;
            // A picture the server says is not there, or not a picture, will
            // not be one on the next try either. A deadline missed, or the
            // server's own trouble, is tried once more.
            const final = (status >= 400 && status < 500) || held.tries >= THUMB_TRIES;
            held.state = final ? "failed" : "idle";
            S.grid.thumbs.set(id, held);
            if (final) {
                S.grid.stats.failed += 1;
                const tile = S.grid.rendered.get(key);
                if (tile) { paintThumb(tile, key); }
            }
            if (job.timedOut) {
                note((job.view ? "archive" : "library") + ": a thumbnail took longer than " + (THUMB_TIMEOUT_MS / 1000) + "s"
                     + (final ? "; its tile is marked" : "; it will be asked for again"));
            }
        }).then(function () {
            clearTimeout(job.timer);
            if (S.grid.inflight.get(key) === job) { S.grid.inflight.delete(key); }
            // A request this page dropped is not a free slot to fill at once:
            // it was dropped because the view moved, and the view's own pump
            // decides what comes next - otherwise a fling would start and
            // drop three requests a frame all the way down.
            if (!job.dropped && job.view === S.grid.view) { pumpThumbs(true); }
        });
    }

    /** A request for a tile that is no longer wanted first. */
    function dropThumb(key, job) {
        job.dropped = true;
        clearTimeout(job.timer);
        if (job.controller) { try { job.controller.abort(); } catch (e) { /* settled */ } }
        if (S.grid.inflight.get(key) === job) { S.grid.inflight.delete(key); }
        S.grid.stats.dropped += 1;
    }

    /** Only so many object URLs: the oldest not on screen go first. */
    function keepThumbs() {
        if (S.grid.thumbs.size <= THUMB_KEEP) { return; }
        const shown = new Set();
        for (const tile of S.grid.rendered.values()) { shown.add(tile.dataset.asset); }
        for (const entry of Array.from(S.grid.thumbs)) {
            if (S.grid.thumbs.size <= THUMB_KEEP) { break; }
            if (shown.has(entry[0]) || !entry[1].url) { continue; }
            try { URL.revokeObjectURL(entry[1].url); } catch (e) { /* gone already */ }
            S.grid.thumbs.delete(entry[0]);
        }
    }

    /** Every request dropped: another folder. What was drawn is kept, by
     *  tile id, for going back to it. */
    function stopThumbs() {
        for (const entry of Array.from(S.grid.inflight)) { dropThumb(entry[0], entry[1]); }
        if (S.grid.pumpTimer) { clearTimeout(S.grid.pumpTimer); S.grid.pumpTimer = 0; }
    }

    /** The grid moved: the rows are drawn at once, the asking re-decided, and
     *  the scrubber follows. */
    function onGridScroll() {
        scheduleScrubber();
        S.grid.scrolledAt = Date.now();
        // Where the reader is, kept while the grid is on screen: a hidden
        // tab's grid has no layout, and coming back to it is coming back to
        // the top - of five thousand pictures, after a send to PNG Info.
        const grid = gridElement();
        if (grid && grid.clientHeight > 0) { S.grid.scrollTop = grid.scrollTop; }
        if (S.grid.frame) { return; }
        S.grid.frame = window.requestAnimationFrame(function () {
            S.grid.frame = 0;
            renderGrid();
            pumpThumbs(false);
        });
    }

    /** A new size or a new share of the row: everything placed again. */
    function onGridResize() {
        const grid = gridElement();
        // Hidden with its tab: nothing to measure. See layoutGrid.
        if (!grid || !grid.clientWidth || !grid.clientHeight) { return; }
        layoutGrid();
        if (S.grid.scrollTop && Math.abs(grid.scrollTop - S.grid.scrollTop) > 1) {
            grid.scrollTop = S.grid.scrollTop;
        }
        renderGrid();
        pumpThumbs(true);
    }

    /* ------------------------------------------------------------------ */
    /* Archives: other folders, shown in place of the storage folder        */
    /* ------------------------------------------------------------------ */
    //
    // An archive is a folder on the Forge host - usually thousands of
    // pictures in one place - that the grid can show instead of the storage
    // folder, one at a time, and that nothing writes to (``archives.py``).
    // Its listing is read from the folder's directory entries alone, and the
    // grid draws it as it draws the storage folder (see "In view first"):
    // what is particular to an archive is its reference for a picture, its
    // own routes, and that nothing in it may be renamed or deleted.

    const ARCHIVES_ROUTE = "/minipaint-clipboard/archives";
    const ARCHIVE_LIST_ROUTE = "/minipaint-clipboard/archive/list";
    const ARCHIVE_IMAGE_ROUTE = "/minipaint-clipboard/archive/image/";
    const ARCHIVE_REF_PREFIX = "ar-";
    const ARCHIVES_TIMEOUT_MS = 20000;
    const ARCHIVES_CLASS = "minipaint-clip-archives";
    const ARCHIVES_TITLE_ID = "minipaint_clipboard_archives_title";
    const ARCHIVES_OVERLAY = "clipboard-archives";

    function isArchiveRef(id) { return typeof id === "string" && id.indexOf(ARCHIVE_REF_PREFIX) === 0; }

    function archiveActive() { return !!S.grid.view; }

    function archiveThumbUrl(ref, version) {
        return ARCHIVE_IMAGE_ROUTE + encodeURIComponent(ref) + "?thumb=1"
            + (version ? "&v=" + encodeURIComponent(version) : "");
    }

    function archiveFullUrl(ref, version) {
        return ARCHIVE_IMAGE_ROUTE + encodeURIComponent(ref) + (version ? "?v=" + encodeURIComponent(version) : "");
    }

    function archiveRef(key) { return ARCHIVE_REF_PREFIX + S.grid.view + "-" + key; }

    /** One bounded JSON request: an answer, or null with the reason noted. */
    function askJson(url, body, timeoutMs, what) {
        let controller = null;
        let cutoff = 0;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        if (controller) {
            cutoff = setTimeout(function () { try { controller.abort(); } catch (e) { /* settled */ } }, timeoutMs);
        }
        const options = { credentials: "same-origin", cache: "no-store" };
        if (body) {
            options.method = "POST";
            options.headers = { "Content-Type": "application/json" };
            options.body = JSON.stringify(body);
        }
        if (controller) { options.signal = controller.signal; }
        return fetch(url, options).then(function (response) {
            return response.json();
        }).then(function (answer) {
            serverSilent(false);
            return answer && typeof answer === "object" ? answer : null;
        }, function (error) {
            note(what + ": no answer (" + ((error && error.message) || error) + ")");
            serverSilent(true, what);
            return null;
        }).then(function (answer) {
            if (cutoff) { clearTimeout(cutoff); }
            return answer;
        });
    }

    /** The archives and the view, as the menu's facts carry them. */
    function archiveList() {
        const state = menuState();
        return Array.isArray(state.archives) ? state.archives : [];
    }

    function archiveName(id) {
        const found = archiveList().find(function (pair) { return pair[0] === id; });
        return found ? found[1] : "";
    }

    /* -- which folder the grid shows ------------------------------------ */

    //: The Menu button's own word, while there is nothing else to say.
    const MENU_LABEL = "☰ Menu";
    //: A folder's name on the Menu button is cut to this many characters: a
    //: theme can say `button { min-width: fit-content !important }`, which
    //: no max-width beats, so the button is only as wide as what it says.
    const MENU_NAME_CHARS = 24;

    /**
     * Which folder the grid is showing, said where it is changed.
     *
     * There used to be a row over the grid for this - the folder's name as a
     * button, and a note - and it took a row from the pictures. Asked for:
     * "lets make switching between storage and folder a menu option". So the
     * switch is Menu → Archives › and nothing else, and the folder's name is
     * on the Menu button once there is an archive to choose (the storage
     * folder's, or the archive's, cut to MENU_NAME_CHARS); a Clipboard with
     * no archives keeps its plain Menu. The status line says the rest when
     * the view changes: how many pictures, that the archive is read-only,
     * and where new pictures go.
     */
    function drawViewName() {
        const list = archiveList();
        const name = archiveActive() ? (archiveName(S.grid.view) || "Archive") : "Storage folder";
        const button = byId(MENU_ID);
        if (button) {
            const shown = list.length > 0 || archiveActive();
            const cut = name.length > MENU_NAME_CHARS ? name.slice(0, MENU_NAME_CHARS - 1) + "…" : name;
            const label = shown ? "☰ " + cut : MENU_LABEL;
            if (button.textContent !== label) { button.textContent = label; }
            const title = shown ? "Menu · showing " + (archiveActive() ? "the archive " + name : "the storage folder") : "Menu";
            if (button.title !== title) { button.title = title; }
        }
        const element = byId(ROOT_ID);
        const view = archiveActive() ? "archive" : "storage";
        if (element && element.dataset.clipView !== view) { element.dataset.clipView = view; }
    }

    /* -- switching ----------------------------------------------------- */

    /**
     * Show an archive in place of the storage folder, or the storage folder
     * again (""). Kept on the host like the sort, so a reload and a second
     * browser open on the same view.
     */
    function setView(id) {
        const wanted = String(id || "");
        return askJson(ARCHIVES_ROUTE, { action: "view", id: wanted }, ARCHIVES_TIMEOUT_MS, "archives").then(function (answer) {
            if (!answer || answer.ok !== true) {
                setStatus((answer && answer.message) || "Forge did not answer; the grid is as it was.");
                return false;
            }
            if (answer.menu) { S.menuOverride = answer.menu; }
            applyView(String(answer.view || ""));
            setStatus(answer.message || "");
            note("view: " + (answer.view ? "an archive" : "the storage folder"));
            return true;
        });
    }

    /** Draw the view the server holds, from scratch when it changed. */
    function applyView(id) {
        const wanted = String(id || "");
        if (wanted && archiveName(wanted) === "") {
            // An archive that has left the list is the storage folder.
            return applyView("");
        }
        if (wanted === S.grid.view) {
            drawViewName();
            return;
        }
        if (S.selected && (isArchiveRef(S.selected) || wanted)) { select("", false); }
        showFolder(wanted);
        drawViewName();
    }

    /**
     * Put a folder on the grid in place of the one there: the storage folder
     * (""), or an archive. The same grid either way - the tiles of the
     * folder that goes leave the document, the thumbnails this page drew
     * for it stay (by tile id, so going back finds them decoded), and the
     * new folder's listing is asked for: an archive's as it is, the storage
     * folder's with the folder read again first, since coming back to it is
     * when it may have moved underneath the page.
     */
    function showFolder(id) {
        const grid = gridElement();
        if (!grid) { return; }
        stopThumbs();
        // What the loader did is said of the folder on screen.
        S.grid.stats = { started: 0, dropped: 0, done: 0, failed: 0, order: [] };
        S.grid.view = id;
        S.grid.items = [];
        S.grid.index = new Map();
        // Whatever was being read was the other folder's.
        S.grid.ticket += 1;
        S.grid.reading = null;
        S.grid.pending = false;
        for (const tile of S.grid.rendered.values()) { if (tile.parentNode) { tile.parentNode.removeChild(tile); } }
        S.grid.rendered = new Map();
        emptyNotice(grid, "");
        grid.classList.toggle("minipaint-clip-archive-grid", !!id);
        grid.setAttribute("aria-label", id ? "Archive images" : "Clipboard images");
        const track = gridTrack();
        if (track) { pin(track, { "height": "0px" }); }
        grid.scrollTop = 0;
        S.grid.scrollTop = 0;
        if (id) { fetchListing({}); } else { fetchListing({ quiet: true, refresh: true }); }
    }

    /* -- the Archives screen ------------------------------------------- */

    function archivesRoot() { return S.archivesDom ? S.archivesDom.root : null; }

    function archivesOpen() {
        const element = archivesRoot();
        return !!(element && !element.hidden);
    }

    function buildArchives() {
        if (S.archivesDom && S.archivesDom.root.isConnected) { return S.archivesDom; }
        const host = root();
        if (!host) { return null; }
        const layer = el("div", ARCHIVES_CLASS);
        layer.hidden = true;
        const dialog = el("div", ARCHIVES_CLASS + "-dialog");
        dialog.setAttribute("role", "dialog");
        dialog.setAttribute("aria-modal", "true");
        dialog.setAttribute("aria-labelledby", ARCHIVES_TITLE_ID);
        const head = el("div", ARCHIVES_CLASS + "-head");
        const title = el("b", ARCHIVES_CLASS + "-title", "Archives");
        title.id = ARCHIVES_TITLE_ID;
        const close = el("button", ARCHIVES_CLASS + "-close", "Close");
        close.type = "button";
        close.title = "Close (Escape)";
        head.appendChild(title);
        head.appendChild(close);
        dialog.appendChild(head);
        dialog.appendChild(el("div", ARCHIVES_CLASS + "-hint",
            "Folders on the machine running Forge that the Clipboard can show in place of its storage folder. "
            + "Nothing in them is written to; new pictures still go to the storage folder."));
        const form = el("form", ARCHIVES_CLASS + "-add");
        const input = document.createElement("input");
        input.type = "text";
        input.className = ARCHIVES_CLASS + "-path";
        input.placeholder = "/path/on/forge/host";
        input.setAttribute("aria-label", "Folder on the Forge host");
        input.autocomplete = "off";
        input.spellcheck = false;
        const add = el("button", ARCHIVES_CLASS + "-add-button", "Add");
        add.type = "submit";
        form.appendChild(input);
        form.appendChild(add);
        form.addEventListener("submit", function (event) {
            event.preventDefault();
            addArchive(input.value);
        });
        dialog.appendChild(form);
        const message = el("div", ARCHIVES_CLASS + "-message");
        message.setAttribute("role", "status");
        message.hidden = true;
        dialog.appendChild(message);
        const list = el("ul", ARCHIVES_CLASS + "-list");
        dialog.appendChild(list);
        layer.appendChild(dialog);
        layer.addEventListener("click", onArchivesClick);
        host.appendChild(layer);
        S.archivesDom = { root: layer, dialog: dialog, list: list, message: message, close: close, input: input, add: add };
        return S.archivesDom;
    }

    function archivesMessage(text, failure) {
        const dom = S.archivesDom;
        if (!dom) { return; }
        dom.message.textContent = text || "";
        dom.message.hidden = !text;
        dom.message.classList.toggle(ARCHIVES_CLASS + "-failure", !!failure);
    }

    function archiveEntry(archive, current) {
        const item = el("li", ARCHIVES_CLASS + "-entry");
        item.dataset.archive = archive.id;
        const words = el("div", ARCHIVES_CLASS + "-words");
        const name = el("b", ARCHIVES_CLASS + "-name", archive.name);
        words.appendChild(name);
        if (archive.id === current) { words.appendChild(el("span", "minipaint-clip-badge", "showing")); }
        if (!archive.available) { words.appendChild(el("span", "minipaint-clip-badge", "cannot be read now")); }
        words.appendChild(el("div", ARCHIVES_CLASS + "-where", archive.path));
        item.appendChild(words);
        const actions = el("div", ARCHIVES_CLASS + "-actions");
        const show = el("button", ARCHIVES_CLASS + "-show", archive.id === current ? "Showing" : "Show");
        show.type = "button";
        show.dataset.archiveShow = archive.id;
        show.disabled = archive.id === current;
        const remove = el("button", ARCHIVES_CLASS + "-remove", "Remove");
        remove.type = "button";
        remove.dataset.archiveRemove = archive.id;
        remove.title = "Take it off this list. The folder and its pictures are not touched.";
        actions.appendChild(show);
        actions.appendChild(remove);
        item.appendChild(actions);
        return item;
    }

    function drawArchives(answer) {
        const dom = buildArchives();
        if (!dom) { return; }
        const list = answer && Array.isArray(answer.archives) ? answer.archives : [];
        if (answer && answer.menu) { S.menuOverride = answer.menu; }
        dom.list.innerHTML = "";
        if (!list.length) {
            dom.list.appendChild(el("li", ARCHIVES_CLASS + "-empty", "No archives yet. Type a folder above and press Add."));
        }
        for (const archive of list) { dom.list.appendChild(archiveEntry(archive, String(answer.view || ""))); }
        drawViewName();
    }

    function openArchives() {
        const dom = buildArchives();
        if (!dom) { return Promise.resolve(null); }
        if (S.menu && !S.menu.hidden) { closeMenu(); }
        const was = archivesOpen();
        applyHeaderInset();
        watchHeaderInset();
        dom.root.hidden = false;
        if (!was) {
            announceOverlayAs(ARCHIVES_OVERLAY, true);
            if (S.archivesKey) { document.removeEventListener("keydown", S.archivesKey, true); }
            S.archivesKey = function (event) {
                if (event.key !== "Escape" || !archivesOpen()) { return; }
                event.stopPropagation();
                event.preventDefault();
                closeArchives();
            };
            document.addEventListener("keydown", S.archivesKey, true);
        }
        archivesMessage("", false);
        if (!dom.list.children.length) { dom.list.appendChild(el("li", ARCHIVES_CLASS + "-empty", "Reading…")); }
        try { dom.input.focus(); } catch (e) { /* focus is a courtesy */ }
        return askJson(ARCHIVES_ROUTE, null, ARCHIVES_TIMEOUT_MS, "archives").then(function (answer) {
            if (!archivesOpen()) { return answer; }
            if (!answer || answer.ok !== true) {
                drawArchives({ archives: [] });
                archivesMessage((answer && answer.message) || "Forge did not answer, so the archives could not be read. Close and try again.", true);
                return answer;
            }
            drawArchives(answer);
            return answer;
        });
    }

    function closeArchives() {
        const element = archivesRoot();
        if (!element || element.hidden) { return false; }
        element.hidden = true;
        if (S.archivesKey) { document.removeEventListener("keydown", S.archivesKey, true); S.archivesKey = null; }
        announceOverlayAs(ARCHIVES_OVERLAY, false);
        return true;
    }

    function archiveAction(body, done) {
        const dom = S.archivesDom;
        if (dom) { dom.add.disabled = true; }
        return askJson(ARCHIVES_ROUTE, body, ARCHIVES_TIMEOUT_MS, "archives").then(function (answer) {
            if (dom) { dom.add.disabled = false; }
            if (!answer) {
                archivesMessage("Forge did not answer; nothing was changed.", true);
                return null;
            }
            if (Array.isArray(answer.archives)) { drawArchives(answer); }
            archivesMessage(answer.message || "", answer.ok !== true);
            if (answer.ok === true && done) { done(answer); }
            return answer;
        });
    }

    function addArchive(path) {
        const text = String(path || "").trim();
        if (!text) { archivesMessage("Type a folder on the machine running Forge.", true); return Promise.resolve(null); }
        return archiveAction({ action: "add", path: text }, function () {
            if (S.archivesDom) { S.archivesDom.input.value = ""; }
            note("archives: one added");
        });
    }

    function onArchivesClick(event) {
        const dom = S.archivesDom;
        const target = event.target;
        if (!dom || !target) { return; }
        if (target === dom.root) { closeArchives(); return; }
        if (!target.closest) { return; }
        if (target.closest("." + ARCHIVES_CLASS + "-close")) { closeArchives(); return; }
        const show = target.closest("[data-archive-show]");
        if (show) {
            closeArchives();
            setView(show.dataset.archiveShow);
            return;
        }
        const remove = target.closest("[data-archive-remove]");
        if (remove) {
            const id = remove.dataset.archiveRemove;
            archiveAction({ action: "remove", id: id }, function (answer) {
                applyView(String(answer.view || ""));
                note("archives: one removed");
            });
        }
    }

    /* ------------------------------------------------------------------ */
    /* Full screen, from a tile                                              */
    /* ------------------------------------------------------------------ */
    //
    // The one place the grid ever loads a whole picture, and only the one
    // that was asked for. The thumbnail the tile already has is shown at
    // once and the full picture replaces it when it has arrived. Real full
    // screen where the browser grants it; where it does not (some phone
    // browsers), the view fills the window instead. A double tap - or a
    // double click, or Escape - closes it.
    //
    // Its own full screen, never the page's: the Forge Assistant's focus
    // mode makes the whole document full screen, and a view that asked "is
    // anything full screen?" would end the assistant's when it closed. See
    // inFullscreen, which the Outputs player learnt this from.

    //
    // THE WHOLE FOLDER, ONE PICTURE AT A TIME. Asked for: "make full screen
    // image view capable of browsing the folder in either random or date
    // sorted order. Exiting the view should land that image in view in the
    // gallery as if i scrolled to it." So the view steps through every
    // picture in the folder the grid shows - the whole storage folder or
    // the whole archive, whose listing is already on the page - by the arrow
    // keys, a swipe, or the arrows drawn at its sides. **Date** is newest to
    // oldest by the file's time; **Random** shuffles the folder once, with
    // the picture on screen first, so stepping back retraces the way. The
    // choice is the browser tab's (sessionStorage), like the pictures per
    // row. The next and the previous whole pictures are fetched while one is
    // looked at, so a step is a swap. Leaving the view selects the picture
    // it ended on and scrolls the grid to it, wherever it is in the listing.

    const VIEWER_CLASS = "minipaint-clip-viewer";
    const VIEWER_OVERLAY = "clipboard-viewer";
    //: Two taps this close in time and place are a double tap.
    const DOUBLE_TAP_MS = 350;
    const DOUBLE_TAP_PX = 32;
    //: How long the hint says how to leave.
    const VIEWER_HINT_MS = 2200;
    //: A swipe: this far sideways, and more sideways than up or down.
    const SWIPE_PX = 48;
    //: The browser tab's choice of order.
    const VIEWER_ORDER_KEY = "minipaint-clipboard:viewer-order";
    const VIEWER_ORDERS = [["date", "Date"], ["random", "Random"]];

    //
    // ZOOM. Asked for: "the ability to zoom in, zoom out of the picture once
    // I'm in full screen gallery using the scroll wheel, or pinch to zoom,
    // whichever one I'm supported on". The picture keeps its fitted layout
    // box and is drawn through a transform (translate, then scale, from its
    // top left corner): the wheel - and a touchpad's pinch, which browsers
    // send as a wheel with Ctrl held - zooms about the pointer, two fingers
    // zoom about their middle and move it with them, + and - zoom about the
    // middle and 0 fits again. Zoomed in, one finger or the mouse moves the
    // picture instead of stepping to the next, the picture never leaves an
    // edge of the view uncovered that it could cover, and a double tap fits
    // it again rather than closing. A step, a close and the whole picture
    // arriving in place of its thumbnail each fit it again.
    const ZOOM_MIN = 1;
    const ZOOM_MAX = 8;
    //: A wheel's notch (100 px of delta) zooms by about a sixth; a touchpad's
    //: pinch (Ctrl held, a few px a frame) at ten times the rate per pixel.
    const ZOOM_WHEEL_RATE = 0.0018;
    const ZOOM_PINCH_RATE = 0.012;
    const ZOOM_KEY_STEP = 1.25;
    //: A press that moved this far is a drag (a pan or a pinch), never a tap.
    const DRAG_PX = 6;

    //
    // AUTO FROM THE VIEW. Asked for: "the ability to tap auto somehow, make it
    // like a hidden setting ... right click, which is long press on a remote
    // desktop session ... quickly initiate an auto when I'm looking at a
    // picture that's full screen". A right click on the view - a long press
    // on a phone, a remote desktop's long press, the menu key - is the
    // toolbar's Auto for the picture on screen: Auto Options' roles, the
    // composer's prompt and its Enhance switch as they stand, one press to the
    // queue, and what came of it said inside the view (a toast outside it
    // would be under the full screen). A right click within VIEWER_MENU_GRACE_MS
    // of the view opening is the one that opened it, never a second press,
    // and one picture is sent once a press however many menu events it makes.
    const VIEWER_MENU_GRACE_MS = 700;

    function viewerOpen() { return !!(S.viewer && S.viewer.root && !S.viewer.root.hidden); }

    /** An arrow, drawn: a chevron pointing left or right. */
    function chevron(left) {
        const ns = "http://www.w3.org/2000/svg";
        const svg = document.createElementNS(ns, "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("width", "28");
        svg.setAttribute("height", "28");
        svg.setAttribute("aria-hidden", "true");
        svg.setAttribute("focusable", "false");
        const path = document.createElementNS(ns, "path");
        path.setAttribute("d", left ? "M15 5l-7 7 7 7" : "M9 5l7 7-7 7");
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", "currentColor");
        path.setAttribute("stroke-width", "2.4");
        path.setAttribute("stroke-linecap", "round");
        path.setAttribute("stroke-linejoin", "round");
        svg.appendChild(path);
        return svg;
    }

    function buildViewer() {
        if (S.viewer && S.viewer.root.isConnected) { return S.viewer; }
        const host = root();
        if (!host) { return null; }
        const layer = el("div", VIEWER_CLASS);
        layer.hidden = true;
        layer.setAttribute("role", "dialog");
        layer.setAttribute("aria-modal", "true");
        layer.setAttribute("aria-label", "Full screen picture. Arrows step through the folder; the wheel or a pinch zooms; "
                           + "a right click or a long press sends it with Auto; double-tap to close.");
        layer.tabIndex = -1;
        const picture = document.createElement("img");
        picture.className = VIEWER_CLASS + "-picture";
        picture.alt = "";
        picture.draggable = false;
        const hint = el("div", VIEWER_CLASS + "-hint", "Double-tap to close");
        const previous = el("button", VIEWER_CLASS + "-nav " + VIEWER_CLASS + "-prev");
        previous.type = "button";
        previous.dataset.viewer = "prev";
        previous.setAttribute("aria-label", "Previous picture");
        previous.title = "Previous (←)";
        previous.appendChild(chevron(true));
        const next = el("button", VIEWER_CLASS + "-nav " + VIEWER_CLASS + "-next");
        next.type = "button";
        next.dataset.viewer = "next";
        next.setAttribute("aria-label", "Next picture");
        next.title = "Next (→)";
        next.appendChild(chevron(false));
        const bar = el("div", VIEWER_CLASS + "-bar");
        const where = el("span", VIEWER_CLASS + "-where", "");
        where.setAttribute("aria-live", "polite");
        const orders = el("span", VIEWER_CLASS + "-orders");
        orders.setAttribute("role", "radiogroup");
        orders.setAttribute("aria-label", "Order");
        for (const pair of VIEWER_ORDERS) {
            const choice = el("button", VIEWER_CLASS + "-order", pair[1]);
            choice.type = "button";
            choice.dataset.viewer = "order";
            choice.dataset.order = pair[0];
            choice.setAttribute("role", "radio");
            orders.appendChild(choice);
        }
        bar.appendChild(where);
        bar.appendChild(orders);
        layer.appendChild(picture);
        layer.appendChild(previous);
        layer.appendChild(next);
        layer.appendChild(bar);
        layer.appendChild(hint);
        layer.addEventListener("pointerdown", onViewerDown);
        layer.addEventListener("pointermove", onViewerMove);
        layer.addEventListener("pointerup", onViewerTap);
        layer.addEventListener("pointercancel", onViewerCancel);
        layer.addEventListener("click", onViewerClick);
        layer.addEventListener("dblclick", function (event) { event.preventDefault(); });
        // Not passive: the wheel is the view's zoom, never the page's scroll
        // or (with Ctrl, a touchpad's pinch) the browser's own zoom.
        layer.addEventListener("wheel", onViewerWheel, { passive: false });
        // The page's own menu is not this view's: a right click here is Auto.
        layer.addEventListener("contextmenu", onViewerMenu);
        picture.addEventListener("load", function () { refitViewer(S.viewer); });
        host.appendChild(layer);
        S.viewer = { root: layer, picture: picture, hint: hint, lastTap: null, full: null, hintTimer: 0,
                     fullscreen: false, key: null, change: null, url: "",
                     previous: previous, next: next, where: where, orders: orders, down: null,
                     // The folder: its date order, the order in use, where
                     // the view is in it, and what it shows.
                     dated: null, list: null, at: -1, current: null, order: viewerOrder(),
                     reading: null, ahead: [],
                     // The zoom (scale, then the picture's offset in px), the
                     // presses down on the view, a pinch or a pan under way,
                     // when the view opened and the last picture sent by Auto.
                     zoom: { s: 1, x: 0, y: 0 }, pointers: new Map(), pinch: null, pan: null,
                     openedAt: 0, autoSent: null };
        return S.viewer;
    }

    function viewerOrder() {
        try {
            const kept = window.sessionStorage.getItem(VIEWER_ORDER_KEY);
            return kept === "random" ? "random" : "date";
        } catch (e) {
            return "date";
        }
    }

    function viewerInFullscreen() {
        const now = fullscreenNow();
        return !!(now && S.viewer && now === S.viewer.root);
    }

    /** One picture of the folder: its id, its name and its version. */
    function viewerItemOf(tile) {
        return { id: tile.dataset.asset || "", name: tile.dataset.name || "", v: tile.dataset.v || "" };
    }

    function viewerFullUrl(item) {
        return isArchiveRef(item.id) ? archiveFullUrl(item.id, item.v)
            : "/minipaint-clipboard/image/" + encodeURIComponent(item.id) + (item.v ? "?v=" + encodeURIComponent(item.v) : "");
    }

    function viewerThumbUrl(item) {
        return isArchiveRef(item.id) ? archiveThumbUrl(item.id, item.v) : imageUrl(item.id, item.v);
    }

    /** Newest first, by the time in a version (``<mtime_ns>-<size>``); two
     *  pictures of one time by their ids, so the order is the same however
     *  the grid happens to be sorted - the storage folder's own "newest". */
    function newestFirst(a, b) {
        const x = String(a.v || "").split("-")[0];
        const y = String(b.v || "").split("-")[0];
        if (x.length !== y.length) { return y.length - x.length; }
        if (x !== y) { return x < y ? 1 : -1; }
        return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    }

    /**
     * The folder the grid shows, newest first: every picture its listing
     * holds, which is the whole folder - the listing is on the page, so the
     * view asks the server for nothing to step through it.
     */
    function viewerFolder() {
        const items = S.grid.items.map(function (row) {
            return { id: tileId(row[0]), name: String(row[1] || ""), v: String(row[3] || "") };
        });
        items.sort(newestFirst);
        return Promise.resolve(items);
    }

    /** A shuffle of the folder with the picture on screen first. */
    function shuffled(items, first) {
        const rest = items.filter(function (item) { return item.id !== first; });
        for (let i = rest.length - 1; i > 0; i -= 1) {
            const j = Math.floor(Math.random() * (i + 1));
            const swap = rest[i];
            rest[i] = rest[j];
            rest[j] = swap;
        }
        const head = items.find(function (item) { return item.id === first; });
        return head ? [head].concat(rest) : rest;
    }

    /** Put the folder in the chosen order around the picture on screen. */
    function arrangeViewer(view) {
        if (!view.dated) { view.list = null; view.at = -1; drawViewerControls(view); return; }
        const id = view.current ? view.current.id : "";
        view.list = view.order === "random" ? shuffled(view.dated, id) : view.dated.slice();
        view.at = view.list.findIndex(function (item) { return item.id === id; });
        drawViewerControls(view);
        preloadAround(view);
    }

    function drawViewerControls(view) {
        const count = view.list ? view.list.length : 0;
        const at = view.at;
        view.previous.disabled = !(count && at > 0);
        view.next.disabled = !(count && at >= 0 && at < count - 1);
        const words = function (value) { try { return Number(value).toLocaleString(); } catch (e) { return String(value); } };
        view.where.textContent = count && at >= 0 ? words(at + 1) + " of " + words(count)
            : view.reading ? "Reading the folder…" : "";
        for (const choice of Array.from(view.orders.children)) {
            const on = choice.dataset.order === view.order;
            choice.setAttribute("aria-checked", on ? "true" : "false");
            choice.classList.toggle(VIEWER_CLASS + "-order-on", on);
        }
    }

    /** Show one picture: the whole one if it is here, its thumbnail until it is. */
    function showInViewer(view, item, small) {
        view.current = item;
        fitViewer(view);
        const full = viewerFullUrl(item);
        view.url = full;
        const ready = view.ahead.find(function (held) { return held.url === full && held.image.complete && held.image.naturalWidth; });
        const stand = small || viewerThumbUrl(item);
        view.picture.src = ready ? full : stand;
        view.root.dataset.loaded = ready ? "1" : "0";
        view.root.dataset.current = item.id;
        if (ready) { view.full = null; return; }
        const loader = new Image();
        view.full = loader;
        loader.onload = function () {
            if (view.full !== loader || !viewerOpen()) { return; }
            view.picture.src = full;
            view.root.dataset.loaded = "1";
        };
        loader.onerror = function () {
            if (view.full !== loader) { return; }
            view.root.dataset.loaded = "failed";
            note("viewer: the full picture could not be read");
        };
        loader.src = full;
    }

    /** The whole pictures either side, fetched while this one is looked at. */
    function preloadAround(view) {
        if (!view.list || view.at < 0) { return; }
        const wanted = [view.list[view.at + 1], view.list[view.at - 1]].filter(Boolean).map(viewerFullUrl);
        view.ahead = view.ahead.filter(function (held) { return wanted.indexOf(held.url) !== -1; });
        for (const url of wanted) {
            if (view.ahead.some(function (held) { return held.url === url; })) { continue; }
            const image = new Image();
            image.src = url;
            view.ahead.push({ url: url, image: image });
        }
    }

    /** One step through the folder: +1 is the next picture, -1 the one before. */
    function stepViewer(by) {
        const view = S.viewer;
        if (!viewerOpen() || !view.list || view.at < 0) { return false; }
        const at = view.at + by;
        if (at < 0 || at >= view.list.length) { return false; }
        view.at = at;
        showInViewer(view, view.list[at], "");
        drawViewerControls(view);
        preloadAround(view);
        return true;
    }

    function setViewerOrder(order) {
        const view = S.viewer;
        const wanted = order === "random" ? "random" : "date";
        if (!view) { return; }
        try { window.sessionStorage.setItem(VIEWER_ORDER_KEY, wanted); } catch (e) { /* this view only, then */ }
        // Random again reshuffles; Date again changes nothing.
        if (wanted === view.order && wanted === "date") { drawViewerControls(view); return; }
        view.order = wanted;
        arrangeViewer(view);
    }

    /**
     * Open a tile's picture over everything. Called inside the press, so
     * the browser takes the full-screen request as the user's own.
     */
    function openViewer(tile) {
        if (!tile) { return false; }
        const view = buildViewer();
        if (!view) { return false; }
        const item = viewerItemOf(tile);
        const archive = isArchiveRef(item.id);
        const shown = tile.querySelector("img");
        const small = shown && shown.getAttribute("src") ? shown.getAttribute("src") : "";
        view.ahead = [];
        view.order = viewerOrder();
        view.openedAt = Date.now();
        view.autoSent = null;
        view.pointers.clear();
        view.down = null;
        delete view.root.dataset.auto;
        showInViewer(view, item, small);
        const was = viewerOpen();
        view.root.hidden = false;
        if (!was) {
            announceOverlayAs(VIEWER_OVERLAY, true);
            view.key = onViewerKey;
            document.addEventListener("keydown", view.key, true);
            view.change = function () {
                // Left by the browser's own way out (Escape, a gesture):
                // the view goes with it. Only when it was this view's.
                if (view.fullscreen && !viewerInFullscreen()) { view.fullscreen = false; closeViewer(); }
            };
            document.addEventListener("fullscreenchange", view.change);
            document.addEventListener("webkitfullscreenchange", view.change);
        }
        // The folder as the grid lists it, put in order on every open (what
        // the grid has read since is in it) while the first picture is
        // already on screen.
        view.dated = null;
        view.list = null;
        view.at = -1;
        const reading = viewerFolder();
        view.reading = reading;
        reading.then(function (items) {
            if (view.reading !== reading) { return; }
            view.reading = null;
            if (!items) { note("viewer: the folder could not be read; this picture only"); drawViewerControls(view); return; }
            view.dated = items;
            if (viewerOpen()) { arrangeViewer(view); }
        });
        drawViewerControls(view);
        const enter = view.root.requestFullscreen || view.root.webkitRequestFullscreen;
        if (enter && (document.fullscreenEnabled || document.webkitFullscreenEnabled)) {
            try {
                const asked = enter.call(view.root);
                view.fullscreen = true;
                if (asked && typeof asked.then === "function") {
                    asked.then(null, function () { view.fullscreen = false; view.root.dataset.fill = "window"; });
                }
            } catch (e) {
                view.fullscreen = false;
                view.root.dataset.fill = "window";
            }
        } else {
            view.root.dataset.fill = "window";
        }
        view.hint.hidden = false;
        if (view.hintTimer) { clearTimeout(view.hintTimer); }
        view.hintTimer = setTimeout(function () { view.hint.hidden = true; }, VIEWER_HINT_MS);
        try { view.root.focus({ preventScroll: true }); } catch (e) { /* focus is a courtesy */ }
        note("viewer: opened " + (archive ? "an archive picture" : "a library picture"));
        return true;
    }

    function closeViewer() {
        const view = S.viewer;
        if (!view || view.root.hidden) { return false; }
        if (viewerInFullscreen()) {
            const leave = document.exitFullscreen || document.webkitExitFullscreen;
            if (leave) { try { leave.call(document); } catch (e) { /* it was leaving anyway */ } }
        }
        const landed = view.current;
        view.fullscreen = false;
        view.full = null;
        view.ahead = [];
        fitViewer(view);
        view.pointers.clear();
        view.root.hidden = true;
        delete view.root.dataset.fill;
        view.picture.removeAttribute("src");
        if (view.hintTimer) { clearTimeout(view.hintTimer); view.hintTimer = 0; }
        if (view.key) { document.removeEventListener("keydown", view.key, true); view.key = null; }
        if (view.change) {
            document.removeEventListener("fullscreenchange", view.change);
            document.removeEventListener("webkitfullscreenchange", view.change);
            view.change = null;
        }
        announceOverlayAs(VIEWER_OVERLAY, false);
        if (landed && landed.id) { landOn(landed.id); }
        return true;
    }

    /**
     * The grid, at the picture the view ended on: selected, and scrolled to
     * as though you had scrolled there - in the middle of the grid where it
     * can be, its thumbnails asked for as after a scroll. Wherever it is in
     * the folder: the listing holds every picture in it, so this is what
     * turning the storage folder to the page that held it used to be.
     */
    function landOn(id) {
        if (S.selected !== id) { select(id); }
        const index = S.grid.index.get(keyOf(id));
        if (index === undefined) { return Promise.resolve(false); }
        return Promise.resolve(centreOn(index));
    }

    function onViewerKey(event) {
        if (!viewerOpen()) { return; }
        const key = event.key;
        let handled = true;
        const middle = function (scale) {
            const outer = S.viewer.root.getBoundingClientRect();
            zoomAbout(S.viewer, scale, outer.left + outer.width / 2, outer.top + outer.height / 2);
        };
        if (key === "Escape") { closeViewer(); }
        else if (key === "ArrowRight" || key === "ArrowDown" || key === "PageDown") { stepViewer(1); }
        else if (key === "ArrowLeft" || key === "ArrowUp" || key === "PageUp") { stepViewer(-1); }
        else if (key === "+" || key === "=") { middle(S.viewer.zoom.s * ZOOM_KEY_STEP); }
        else if (key === "-" || key === "_") { middle(S.viewer.zoom.s / ZOOM_KEY_STEP); }
        else if (key === "0") { fitViewer(S.viewer); }
        else { handled = false; }
        if (handled) { event.stopPropagation(); event.preventDefault(); }
    }

    function onViewerClick(event) {
        const control = event.target && event.target.closest ? event.target.closest("[data-viewer]") : null;
        if (!control) { return; }
        event.preventDefault();
        event.stopPropagation();
        const what = control.dataset.viewer;
        if (what === "prev") { stepViewer(-1); }
        else if (what === "next") { stepViewer(1); }
        else if (what === "order") { setViewerOrder(control.dataset.order); }
    }

    function onViewerDown(event) {
        const view = S.viewer;
        if (!view) { return; }
        if (event.button !== undefined && event.button > 0) { return; }
        if (event.target && event.target.closest && event.target.closest("[data-viewer]")) { return; }
        view.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
        if (view.pointers.size === 2) {
            // A second finger: a pinch, and neither finger a tap or a swipe.
            view.down = null;
            view.pan = null;
            view.lastTap = null;
            view.pinch = pinchStart(view);
            return;
        }
        if (view.pointers.size > 2) { return; }
        view.down = { x: event.clientX, y: event.clientY, id: event.pointerId, moved: false };
        if (zoomed(view)) {
            view.pan = { id: event.pointerId, x: event.clientX, y: event.clientY, zx: view.zoom.x, zy: view.zoom.y };
            try { view.root.setPointerCapture(event.pointerId); } catch (e) { /* the view is the window anyway */ }
        }
    }

    /** A press moving: a pinch zooms and moves, a drag of a zoomed picture moves it. */
    function onViewerMove(event) {
        const view = S.viewer;
        if (!view || !view.pointers.has(event.pointerId)) { return; }
        view.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
        const down = view.down;
        if (down && down.id === event.pointerId
            && Math.hypot(event.clientX - down.x, event.clientY - down.y) >= DRAG_PX) { down.moved = true; }
        if (view.pinch && view.pointers.size >= 2) {
            pinchMove(view);
            event.preventDefault();
            return;
        }
        const pan = view.pan;
        if (pan && pan.id === event.pointerId) {
            setZoom(view, view.zoom.s, pan.zx + event.clientX - pan.x, pan.zy + event.clientY - pan.y);
            event.preventDefault();
        }
    }

    function onViewerCancel(event) {
        const view = S.viewer;
        if (!view) { return; }
        view.pointers.delete(event.pointerId);
        if (view.pointers.size < 2) { view.pinch = null; }
        if (view.pan && view.pan.id === event.pointerId) { view.pan = null; }
        if (view.down && view.down.id === event.pointerId) { view.down = null; }
    }

    /**
     * A swipe steps; two taps (or clicks) in one place, close together,
     * close - or, zoomed in, fit the picture again. A press on the view's own
     * controls is theirs, never a tap; a pinch, or a drag that moved a
     * zoomed picture, is neither a tap nor a swipe.
     */
    function onViewerTap(event) {
        const view = S.viewer;
        if (!view || (event.button !== undefined && event.button > 0)) { return; }
        const wasPinch = !!view.pinch || view.pointers.size > 1;
        view.pointers.delete(event.pointerId);
        if (view.pointers.size < 2) { view.pinch = null; }
        if (wasPinch) {
            // The fingers lift one at a time: the last one up is no tap either.
            view.down = null;
            view.lastTap = null;
            view.pinchEnded = Date.now();
            return;
        }
        const down = view.down;
        view.down = null;
        const pan = view.pan;
        view.pan = null;
        if (event.target && event.target.closest && event.target.closest("[data-viewer]")) { view.lastTap = null; return; }
        if (view.pinchEnded && Date.now() - view.pinchEnded < DOUBLE_TAP_MS) { return; }
        if (pan && down && down.moved) { view.lastTap = null; return; }
        if (down && down.id === event.pointerId && !pan) {
            const dx = event.clientX - down.x;
            const dy = event.clientY - down.y;
            if (Math.abs(dx) >= SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5) {
                view.lastTap = null;
                event.preventDefault();
                stepViewer(dx < 0 ? 1 : -1);
                return;
            }
        }
        const now = Date.now();
        const last = view.lastTap;
        if (last && now - last.at <= DOUBLE_TAP_MS
            && Math.abs(event.clientX - last.x) <= DOUBLE_TAP_PX && Math.abs(event.clientY - last.y) <= DOUBLE_TAP_PX) {
            view.lastTap = null;
            event.preventDefault();
            if (zoomed(view)) { fitViewer(view); } else { closeViewer(); }
            return;
        }
        view.lastTap = { at: now, x: event.clientX, y: event.clientY };
    }

    /* -- zoom ------------------------------------------------------------ */

    function zoomed(view) { return !!view && view.zoom.s > ZOOM_MIN + 0.001; }

    /** The picture's fitted box, in the view's own coordinates. */
    function pictureBox(view) {
        const picture = view.picture;
        const outer = view.root.getBoundingClientRect();
        return { left: picture.offsetLeft, top: picture.offsetTop,
                 width: picture.offsetWidth, height: picture.offsetHeight,
                 viewLeft: outer.left, viewTop: outer.top,
                 viewWidth: view.root.clientWidth, viewHeight: view.root.clientHeight };
    }

    /**
     * One axis of the picture's offset, held: a picture smaller than the view
     * on that axis is centred, a larger one covers it edge to edge.
     */
    function clampAxis(offset, start, length, room) {
        if (length <= room) { return (room - length) / 2 - start; }
        return Math.min(-start, Math.max(room - length - start, offset));
    }

    /** Draw a zoom: scale ``s`` and offsets ``x``, ``y``, held inside the view. */
    function setZoom(view, s, x, y) {
        const scale = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, Number(s) || 1));
        if (scale <= ZOOM_MIN + 0.001) {
            view.zoom = { s: 1, x: 0, y: 0 };
        } else {
            const box = pictureBox(view);
            view.zoom = { s: scale,
                          x: clampAxis(x, box.left, box.width * scale, box.viewWidth),
                          y: clampAxis(y, box.top, box.height * scale, box.viewHeight) };
        }
        drawZoom(view);
    }

    function drawZoom(view) {
        const z = view.zoom;
        if (z.s <= ZOOM_MIN + 0.001) {
            view.picture.style.removeProperty("transform");
            view.picture.style.removeProperty("transform-origin");
            delete view.root.dataset.zoomed;
            return;
        }
        view.picture.style.setProperty("transform-origin", "0 0", "important");
        view.picture.style.setProperty("transform", "translate(" + z.x + "px, " + z.y + "px) scale(" + z.s + ")", "important");
        view.root.dataset.zoomed = "1";
    }

    /** Zoom to ``s`` keeping the picture's point under (cx, cy) - window px - where it is. */
    function zoomAbout(view, s, cx, cy) {
        const box = pictureBox(view);
        const z = view.zoom;
        const scale = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, s));
        const px = cx - box.viewLeft - box.left;
        const py = cy - box.viewTop - box.top;
        // The picture's own point under the pointer, then where the offset
        // has to be for it to stay there at the new scale.
        const ux = (px - z.x) / z.s;
        const uy = (py - z.y) / z.s;
        setZoom(view, scale, px - ux * scale, py - uy * scale);
    }

    function fitViewer(view) {
        if (!view) { return; }
        view.pan = null;
        view.pinch = null;
        view.zoom = { s: 1, x: 0, y: 0 };
        drawZoom(view);
    }

    /**
     * The picture's box changed under a zoom (the whole picture took its
     * thumbnail's place, the window turned): the same middle, the same scale.
     */
    function refitViewer(view) {
        if (!view || !zoomed(view)) { return; }
        setZoom(view, view.zoom.s, view.zoom.x, view.zoom.y);
    }

    function onViewerWheel(event) {
        const view = S.viewer;
        if (!view || !viewerOpen()) { return; }
        event.preventDefault();
        let delta = Number(event.deltaY) || 0;
        // Lines and pages, as a wheel without pixel deltas reports them.
        if (event.deltaMode === 1) { delta *= 16; } else if (event.deltaMode === 2) { delta *= view.root.clientHeight || 800; }
        if (!delta) { return; }
        const rate = event.ctrlKey ? ZOOM_PINCH_RATE : ZOOM_WHEEL_RATE;
        zoomAbout(view, view.zoom.s * Math.exp(-delta * rate), event.clientX, event.clientY);
    }

    function pinchStart(view) {
        const points = Array.from(view.pointers.values()).slice(0, 2);
        return { distance: Math.max(1, Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y)),
                 mx: (points[0].x + points[1].x) / 2, my: (points[0].y + points[1].y) / 2,
                 s: view.zoom.s, x: view.zoom.x, y: view.zoom.y };
    }

    /** Two fingers: the scale their spread says, about their middle, moved as it moves. */
    function pinchMove(view) {
        const start = view.pinch;
        const points = Array.from(view.pointers.values()).slice(0, 2);
        const distance = Math.max(1, Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y));
        const mx = (points[0].x + points[1].x) / 2;
        const my = (points[0].y + points[1].y) / 2;
        const scale = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, start.s * distance / start.distance));
        const box = pictureBox(view);
        // The picture's point under the fingers' first middle stays under
        // their middle now.
        const ux = (start.mx - box.viewLeft - box.left - start.x) / start.s;
        const uy = (start.my - box.viewTop - box.top - start.y) / start.s;
        setZoom(view, scale, mx - box.viewLeft - box.left - ux * scale, my - box.viewTop - box.top - uy * scale);
    }

    /* -- Auto from the view ---------------------------------------------- */

    /** The composer's Enhance switch as it stands, or undefined without one. */
    function enhanceSwitch() {
        const host = byId("minipaint_clipboard_enhance_toggle");
        const box = host ? (host.matches && host.matches("input") ? host : host.querySelector("input[type=checkbox]")) : null;
        return box ? !!box.checked : undefined;
    }

    /** A right click on the view, however it was made: Auto, for the picture on screen. */
    function onViewerMenu(event) {
        event.preventDefault();
        const view = S.viewer;
        if (!view || !viewerOpen() || !view.current || !view.current.id) { return; }
        if (event.target && event.target.closest && event.target.closest("[data-viewer]")) { return; }
        // The press that opened the view, still being answered.
        if (Date.now() - view.openedAt < VIEWER_MENU_GRACE_MS) { return; }
        // A finger held still after a pinch or a drag is not a deliberate press.
        if (view.pinch || view.pointers.size > 1 || (view.down && view.down.moved)) { return; }
        const id = view.current.id;
        const sent = view.autoSent;
        if (sent && sent.id === id && Date.now() - sent.at < VIEWER_MENU_GRACE_MS) { return; }
        view.autoSent = { id: id, at: Date.now() };
        viewerAuto(view);
    }

    /** Auto for the picture the view shows: selected, then the toolbar's own press. */
    function viewerAuto(view) {
        const item = view.current;
        if (!item || !item.id) { return Promise.resolve(null); }
        if (S.selected !== item.id) { select(item.id); }
        view.root.dataset.auto = "sending";
        toast("Auto: sending " + (item.name || "this picture") + "…", false);
        note("viewer: Auto by a right click");
        return autoQueue(undefined, enhanceSwitch(), item.id).then(function (answer) {
            view.root.dataset.auto = answer && answer.ok !== false ? "sent" : "refused";
            return answer;
        }, function () {
            view.root.dataset.auto = "refused";
            toast("Forge is not answering; nothing was queued.", true);
            return null;
        });
    }

    /** What the view is showing, for the checks. */
    function viewerState() {
        const view = S.viewer;
        if (!view) { return { open: false }; }
        return { open: viewerOpen(), current: view.current ? view.current.id : "", at: view.at,
                 zoom: { s: view.zoom.s, x: view.zoom.x, y: view.zoom.y }, auto: view.root.dataset.auto || "",
                 count: view.list ? view.list.length : 0, order: view.order,
                 list: view.list ? view.list.map(function (item) { return item.id; }) : [],
                 ahead: view.ahead.map(function (held) { return held.url; }), loaded: view.root.dataset.loaded || "" };
    }

    /* ------------------------------------------------------------------ */
    /* The menu                                                              */
    /* ------------------------------------------------------------------ */

    function buildMenu() {
        const column = byId(BROWSER_ID);
        if (!column || S.menu) { return; }
        const panel = document.createElement("div");
        panel.className = "minipaint-clip-menu";
        panel.hidden = true;
        panel.setAttribute("role", "menu");
        panel.addEventListener("click", function (event) {
            const item = event.target && event.target.closest ? event.target.closest("[data-menu]") : null;
            if (!item || !panel.contains(item)) { return; }
            event.preventDefault();
            menuAction(item.dataset.menu, item.dataset.value || "");
        });
        column.appendChild(panel);
        S.menu = panel;
    }

    function menuItems(section) {
        const state = menuState();
        const tick = function (on) { return on ? "✓ " : ""; };
        const back = S.menuStandalone ? [] : [{ menu: "back", label: "‹ Back" }];
        if (section === "sort") {
            const list = back.slice();
            for (const pair of state.sorts || []) {
                list.push({ menu: "sort", value: pair[0], label: tick(state.sort === pair[0]) + pair[1] });
            }
            return list;
        }
        if (section === "send") {
            const list = back.slice();
            if (!S.selected) { list.push({ menu: "status", label: "Select an image first" }); }
            const offered = (state.destinations || []).filter(function (pair) { return offeredHere(pair[0]); });
            for (const pair of offered) {
                list.push({ menu: "send", value: pair[0], label: pair[1], disabled: !S.selected });
            }
            if (!offered.length) { list.push({ menu: "status", label: "No destination is available in this WebUI" }); }
            list.push({ menu: "close", label: "Cancel" });
            return list;
        }
        if (section === "archives") {
            // What the grid shows: the storage folder or one archive, ticked;
            // and the screen that adds and removes archives.
            const list = back.slice();
            const current = archiveActive() ? S.grid.view : "";
            list.push({ menu: "view", value: "", label: tick(!current) + "Storage folder" });
            for (const pair of archiveList()) {
                list.push({ menu: "view", value: pair[0], label: tick(current === pair[0]) + pair[1] });
            }
            if (!archiveList().length) { list.push({ menu: "status", label: "No archives yet" }); }
            list.push({ menu: "archives", label: "Manage archives…" });
            return list;
        }
        if (section === "auto") {
            // Where Auto puts the selected picture: any of the three, several
            // at once and never none, the ones it uses ticked. A press flips
            // one and leaves the list open for the next.
            const list = back.slice();
            const current = autoRoles();
            list.push({ menu: "status", label: "Auto sends the picture as" });
            for (const pair of autoChoices()) {
                const on = current.indexOf(pair[0]) !== -1;
                list.push({ menu: "auto", value: pair[0], label: tick(on) + pair[1], checked: on });
            }
            return list;
        }
        if (section === "wangp") {
            // Where every WanGP job's settings come from - the Clipboard's
            // presses and the gallery's Send to WanGP alike: one of two, the
            // one in use ticked.
            const list = back.slice();
            const current = wangpSettings();
            list.push({ menu: "status", label: "WanGP jobs take" });
            for (const pair of wangpChoices()) {
                list.push({ menu: "wangp", value: pair[0], label: tick(current === pair[0]) + pair[1], radio: current === pair[0] });
            }
            return list;
        }
        if (section === "intercept") {
            // Where the gallery's 🖌️ button sends: three mutually exclusive
            // choices, the current one ticked. The labels come from the
            // server when it has them, so a fourth destination is a change
            // there and not here.
            const list = back.slice();
            const current = interceptTarget();
            const choices = Array.isArray(state.intercepts) && state.intercepts.length ? state.intercepts : INTERCEPTS;
            for (const pair of choices) {
                list.push({ menu: "intercept", value: pair[0], label: tick(current === pair[0]) + "Send to “" + pair[1] + "”" });
            }
            return list;
        }
        return [
            { menu: "section", value: "intercept", label: "Intercept Options ›" },
            { menu: "section", value: "auto", label: "Auto Options ›" },
            { menu: "section", value: "wangp", label: "WanGP Settings ›" },
            { menu: "press", value: PRESS.refresh, label: "Refresh" },
            { menu: "section", value: "sort", label: "Sort ›" },
            { menu: "paste", label: "Paste image" },
            { menu: "press", value: PRESS.upload, label: "Upload image(s)…" },
            { menu: "press", value: PRESS.folder, label: "Choose storage folder…" },
            { menu: "section", value: "archives", label: "Archives ›" },
            { menu: "press", value: PRESS.rename, label: "Rename selected…", disabled: !S.selected || isArchiveRef(S.selected) },
            { menu: "press", value: PRESS.remove, label: "Delete selected…", disabled: !S.selected || isArchiveRef(S.selected) },
            { menu: "press", value: PRESS.history, label: "Queue Send History" }
        ];
    }

    function renderMenu(section) {
        const panel = S.menu;
        if (!panel) { return; }
        S.menuSection = section || null;
        panel.innerHTML = "";
        for (const item of menuItems(S.menuSection)) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "minipaint-clip-menu-item" + (item.menu === "section" ? " minipaint-clip-menu-more" : "")
                + (item.menu === "back" ? " minipaint-clip-menu-back" : "");
            button.dataset.menu = item.menu;
            if (item.value) { button.dataset.value = item.value; }
            if (item.menu === "status" || item.disabled) { button.disabled = true; button.classList.add("minipaint-clip-menu-dim"); }
            button.setAttribute("role", typeof item.checked === "boolean" ? "menuitemcheckbox"
                : typeof item.radio === "boolean" ? "menuitemradio" : "menuitem");
            if (typeof item.checked === "boolean") { button.setAttribute("aria-checked", item.checked ? "true" : "false"); }
            if (typeof item.radio === "boolean") { button.setAttribute("aria-checked", item.radio ? "true" : "false"); }
            button.textContent = item.label;
            panel.appendChild(button);
        }
    }

    function menuAction(kind, value) {
        switch (kind) {
            case "section": renderMenu(value); return;
            case "back": renderMenu(null); return;
            case "close": closeMenu(); return;
            case "press":
                closeMenu();
                pressHidden(value);
                if (value === PRESS.refresh) { refreshGrid(); }
                if (value === PRESS.history) { askQueue(null); }
                return;
            case "intercept": closeMenu(); setIntercept(value); return;
            // Not closed: Auto's roles are several at once, so the list is
            // drawn again ticked and stays for the next one.
            case "auto": toggleAuto(value); return;
            case "wangp": closeMenu(); setWangpSettings(value); return;
            // Over the tab's own route, and the grid re-drawn from the
            // answer. The hidden box still goes so the toolbar dropdown
            // follows on a page whose Gradio is alive; nothing waits on it.
            case "sort": closeMenu(); setSort(value); sendInput(BOXES.sortRequest, value + ":" + Date.now()); return;
            case "paste": closeMenu(); pasteFromClipboard(); return;
            case "send": closeMenu(); sendTo(value); return;
            case "view": closeMenu(); setView(value); return;
            case "archives": closeMenu(); openArchives(); return;
            default: return;
        }
    }

    function positionMenu() {
        const button = S.menuAnchor || byId(MENU_ID);
        const column = byId(BROWSER_ID);
        if (!button || !column || !S.menu) { return; }
        const b = button.getBoundingClientRect();
        const c = column.getBoundingClientRect();
        S.menu.style.top = (b.bottom - c.top + 4) + "px";
        // Kept inside the column: a button near its right edge would
        // otherwise hang the list off the side of the tab.
        const left = Math.min(b.left - c.left, Math.max(0, c.width - S.menu.offsetWidth));
        S.menu.style.left = Math.max(0, left) + "px";
    }

    function openMenu(section) {
        if (!S.menu) { return; }
        renderMenu(section || null);
        S.menu.hidden = false;
        positionMenu();
        S.menuOutside = function (event) {
            const target = event.target;
            if (S.menu.contains(target)) { return; }
            if (target && target.closest && target.closest("#" + MENU_ID)) { return; }
            if (S.menuAnchor && target && S.menuAnchor.contains(target)) { return; }
            closeMenu();
        };
        document.addEventListener("pointerdown", S.menuOutside, true);
        S.menuKey = function (event) {
            if (event.key === "Escape") { event.stopPropagation(); closeMenu(); }
        };
        document.addEventListener("keydown", S.menuKey, true);
    }

    function closeMenu() {
        if (!S.menu) { return; }
        S.menu.hidden = true;
        S.menuSection = null;
        S.menuAnchor = null;
        S.menuStandalone = false;
        if (S.menuOutside) { document.removeEventListener("pointerdown", S.menuOutside, true); S.menuOutside = null; }
        if (S.menuKey) { document.removeEventListener("keydown", S.menuKey, true); S.menuKey = null; }
    }

    function toggleMenu() {
        if (!S.menu) { buildMenu(); }
        if (!S.menu) { return; }
        const was = !S.menu.hidden && !S.menuStandalone;
        if (!S.menu.hidden) { closeMenu(); }
        if (was) { return; }
        S.menuAnchor = byId(MENU_ID);
        S.menuStandalone = false;
        openMenu(null);
    }

    /**
     * One of the toolbar's own flyouts: the same list the menu draws for that
     * section, anchored under the button that asked for it and standing on
     * its own. Pressing the same button again closes it, the way a menu does.
     */
    function openToolbarMenu(section) {
        if (!S.menu) { buildMenu(); }
        if (!S.menu) { return; }
        const anchor = byId(section === "send" ? SEND_BUTTON_ID : SORT_BUTTON_ID);
        const again = !S.menu.hidden && S.menuStandalone && S.menuSection === section;
        if (!S.menu.hidden) { closeMenu(); }
        if (again) { return; }
        S.menuAnchor = anchor;
        S.menuStandalone = true;
        openMenu(section);
    }

    /* ------------------------------------------------------------------ */
    /* Import: paste and drop                                                */
    /* ------------------------------------------------------------------ */

    async function importBlob(blob, name, source) {
        const response = await fetch(IMPORT_ROUTE + "?source=" + encodeURIComponent(source || "paste"), {
            method: "POST",
            credentials: "same-origin",
            cache: "no-store",
            headers: { "Content-Type": blob.type || "application/octet-stream", "X-MiniPaint-Filename": name || "" },
            body: blob
        });
        let answer = null;
        try { answer = await response.json(); } catch (e) { answer = null; }
        if (!answer || !answer.ok) {
            const message = answer && answer.message ? String(answer.message) : "The image could not be imported (" + response.status + ").";
            throw new Error(message);
        }
        return answer.asset;
    }

    /**
     * A picture handed in from another tab, put into the library here.
     *
     * The 🖌️ button under a result picks its picture in the browser and
     * hands it to the server as a Gradio event, so it stopped working for
     * the same reason sending out did. This is the other half of the same
     * repair: the library's import is an ordinary POST, so the page fetches
     * the picture the host is already serving and posts it itself.
     *
     * The host's own file is what is fetched, not a re-encode of what is on
     * screen, so a generated PNG keeps the metadata Forge wrote into it -
     * the same thing the server path is careful about.
     *
     * Only when Clipboard is the destination. With the intercept off the
     * picture was going to the Canvas, whose document lives on the server:
     * putting it in the library instead would be answering a different
     * question from the one the button asked.
     */
    async function receiveOverHttp(picked) {
        const target = interceptTarget();
        if (target === "minipaint") {
            note("receive: the picture never arrived, and the Canvas cannot be filled from here");
            toast("That picture did not reach Mini Paint - this page has lost its live connection "
                  + "to the server, and only the server can fill the Canvas.", true);
            connectionNotice(true);
            return false;
        }
        const url = galleryUrl(picked);
        if (!url) {
            note("receive: the handed-in picture named no file this page can read");
            toast("That picture could not be read from this page.", true);
            return false;
        }
        connectionNotice(true);
        if (target === "wangp") {
            // Only a page whose Clipboard bundle was not attached when the
            // button was pressed gets here: otherwise the press never became
            // a framework event at all (onGalleryButton). The finish is the
            // same one.
            note("receive: freezing the picture over the direct route without the queue");
            return openWanGPPopup(url, "");
        }
        try {
            const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
            if (!response.ok) { throw new Error("the host would not serve it (" + response.status + ")"); }
            const blob = await response.blob();
            const asset = await importBlob(blob, nameFromUrl(url), "forge_gallery");
            note("receive: put into the library over the direct route without the queue");
            toast("Put " + ((asset && asset.filename) || "the picture") + " in Clipboard "
                  + "(the page had lost its connection).");
            // For the composer's cards and the menu, which the server still
            // renders; the grid is read over HTTP, so it is right whether or
            // not this press reaches anything.
            pressHidden(PRESS.refresh);
            libraryChanged();
            return true;
        } catch (error) {
            const why = (error && error.message) || String(error);
            note("receive: could not put the picture into the library: " + why);
            toast("That picture could not be put into Clipboard: " + why, true);
            return false;
        }
    }

    /* ------------------------------------------------------------------ */
    /* The gallery's button, while it is pointed at WanGP                    */
    /* ------------------------------------------------------------------ */

    //: The host's result tabs whose output row carries the 🖌️ button, and
    //: the id that button has under each: the server's receive_button_id.
    const GALLERY_TABS = ["txt2img", "img2img", "extras"];
    const GALLERY_BUTTON_SUFFIX = "_send_to_minipaint";

    /**
     * The picture the gallery under that tab is showing, as a URL this page
     * can fetch: the selected thumbnail, else the first - the choice the
     * host's own send buttons make - read off the page rather than asked of
     * the framework, because no framework event is in this chain.
     */
    function galleryPictureUrl(tab) {
        const gallery = byId(tab + "_gallery");
        if (!gallery) { return ""; }
        const thumbs = Array.from(gallery.querySelectorAll(".thumbnail-item"));
        const chosen = thumbs.filter(function (thumb) { return thumb.classList.contains("selected"); })[0] || thumbs[0] || null;
        let img = chosen ? chosen.querySelector("img") : null;
        if (!img) { img = gallery.querySelector("img"); }
        return img ? String(img.currentSrc || img.getAttribute("src") || "") : "";
    }

    /**
     * Freeze a picture the host serves and open the Send to WanGP popup on
     * it: the finish of a gallery press pointed at WanGP, and of the direct
     * route for a page whose bundle missed the press. The popup's own
     * bundle is fetched the first time, and never before a press needs it.
     */
    function openWanGPPopup(url, tab) {
        const bundle = String(menuState().intercept_bundle || "");
        const loader = window.minipaintAssets;
        const loading = window.minipaintIntercept ? Promise.resolve(true)
            : (loader && typeof loader.load === "function" && bundle ? loader.load([bundle]) : Promise.resolve(false));
        const failed = function () {
            note("gallery: the Send to WanGP popup could not be loaded");
            toast("That picture did not reach WanGP - the request popup could not be loaded.", true);
            return false;
        };
        return Promise.resolve(loading).then(function (ok) {
            const popup = window.minipaintIntercept;
            if (!ok || !popup || typeof popup.stageAndOpen !== "function") { return failed(); }
            return popup.stageAndOpen(url, tab, {});
        }, failed);
    }

    /** The result tab whose 🖌️ button a click landed on, or "". */
    function galleryButtonTab(target) {
        if (!target || typeof target.closest !== "function") { return ""; }
        for (const tab of GALLERY_TABS) {
            if (target.closest("#" + tab + GALLERY_BUTTON_SUFFIX)) { return tab; }
        }
        return "";
    }

    /**
     * The gallery's 🖌️ button, taken over by the page while the setting says
     * WanGP.
     *
     * The button's own handler is a Gradio event: the picked picture goes to
     * the server and a frozen copy comes back for the popup - two trips
     * through a queue that has to be alive, on a payload the framework has
     * to accept first (Forge Neo's own gallery helper answers in a shape
     * this Gradio refused before the function ran, and nothing said so
     * anywhere). The Clipboard tab's own sends never were that: they are
     * plain requests the page makes itself. So while the setting is WanGP a
     * press is finished the same way. The event is stopped here, in the
     * capture phase, before the framework's handler on the button sees it;
     * the picture the gallery is showing is fetched from the host and
     * frozen over the public API's staging route; the popup opens on it.
     * Mini Paint and Clipboard keep the framework path: the Canvas's
     * document lives on the server, and the library import is that path's
     * own job.
     */
    function onGalleryButton(event) {
        const tab = galleryButtonTab(event.target);
        if (!tab || interceptTarget() !== "wangp") { return; }
        event.stopPropagation();
        event.preventDefault();
        S.takeovers += 1;
        const url = galleryPictureUrl(tab);
        if (!url) {
            note("gallery: the " + tab + " gallery shows no picture to send to WanGP");
            toast("Generate or pick an image in the gallery first.", true);
            return;
        }
        note("gallery: the " + tab + " send is finished by the page, for WanGP, without the queue");
        openWanGPPopup(url, tab);
    }

    /** The file a gallery item stands for, as a URL this page can fetch. */
    function galleryUrl(picked) {
        let item = picked;
        if (Array.isArray(item)) { item = item.length ? item[0] : null; }
        if (!item) { return ""; }
        if (typeof item === "string") { return item; }
        const image = (item && typeof item === "object" && item.image) ? item.image : item;
        const direct = image && (image.url || image.data);
        if (direct) { return String(direct); }
        const path = image && (image.path || image.name);
        if (!path) { return ""; }
        // Forge serves a temporary file under its own file route; the page
        // asks for it the same way the gallery's own thumbnail does.
        return "/file=" + String(path).split("/").map(encodeURIComponent).join("/");
    }

    function nameFromUrl(url) {
        const clean = String(url || "").split("?")[0].split("#")[0];
        const last = clean.substring(clean.lastIndexOf("/") + 1);
        try { return decodeURIComponent(last) || "gallery.png"; } catch (e) { return last || "gallery.png"; }
    }

    function extensionFor(type) {
        if (type === "image/jpeg") { return ".jpg"; }
        if (type === "image/webp") { return ".webp"; }
        return ".png";
    }

    function stamp() {
        const now = new Date();
        const pad = function (n) { return String(n).padStart(2, "0"); };
        return now.getFullYear() + pad(now.getMonth() + 1) + pad(now.getDate()) + "-" + pad(now.getHours()) + pad(now.getMinutes()) + pad(now.getSeconds());
    }

    /** The menu's Paste: the browser's clipboard, read on this gesture. */
    async function pasteFromClipboard() {
        let blob = null;
        try {
            if (navigator.clipboard && typeof navigator.clipboard.read === "function") {
                const entries = await navigator.clipboard.read();
                for (const entry of entries) {
                    const type = (entry.types || []).find(function (t) { return t.indexOf("image/") === 0; });
                    if (type) { blob = await entry.getType(type); break; }
                }
            }
        } catch (error) {
            blob = null;
        }
        if (!blob) {
            toast("The browser did not let the page read its clipboard. Paste into the box that just opened instead.", true);
            pressHidden(PRESS.paste);
            return;
        }
        await takeBlob(blob, "paste-" + stamp() + extensionFor(blob.type), "paste");
    }

    async function takeBlob(blob, name, source, slot) {
        try {
            const asset = await importBlob(blob, name, source);
            note("imported one picture from " + source + (slot ? " into the " + slot + " slot" : ""));
            if (slot && asset && asset.asset_id) {
                sendInput(BOXES.slotAction, "assign:" + slot + ":" + asset.asset_id + ":" + Date.now());
            }
            // For the cards and the menu; the grid is read over HTTP.
            pressHidden(PRESS.refresh);
            libraryChanged();
            toast(slot ? "Imported and placed in the slot."
                : archiveActive() ? "Saved to the storage folder. The archive on screen is not written to."
                : "Imported into Clipboard.");
            return asset;
        } catch (error) {
            toast(String(error && error.message || error), true);
            return null;
        }
    }

    /** Ctrl+V anywhere on the tab, while it is showing. */
    function onDocumentPaste(event) {
        if (!tabVisible()) { return; }
        const target = event.target;
        if (target && target.closest && target.closest("textarea, input[type=text]")) { return; }
        const data = event.clipboardData;
        if (!data || !data.items) { return; }
        for (const item of data.items) {
            if (item.kind === "file" && item.type.indexOf("image/") === 0) {
                const blob = item.getAsFile();
                if (blob) {
                    event.preventDefault();
                    takeBlob(blob, "paste-" + stamp() + extensionFor(blob.type), "paste");
                    return;
                }
            }
        }
    }

    function bindDrop(element) {
        if (!element || element.dataset.minipaintDrop) { return; }
        element.dataset.minipaintDrop = "1";
        element.addEventListener("dragover", function (event) {
            const card = event.target && event.target.closest ? event.target.closest(".minipaint-clip-card") : null;
            if (!card) { return; }
            event.preventDefault();
            card.classList.add("minipaint-clip-card-over");
        });
        element.addEventListener("dragleave", function (event) {
            const card = event.target && event.target.closest ? event.target.closest(".minipaint-clip-card") : null;
            if (card) { card.classList.remove("minipaint-clip-card-over"); }
        });
        element.addEventListener("drop", function (event) {
            const card = event.target && event.target.closest ? event.target.closest(".minipaint-clip-card") : null;
            if (!card) { return; }
            event.preventDefault();
            card.classList.remove("minipaint-clip-card-over");
            const files = event.dataTransfer && event.dataTransfer.files;
            if (!files || !files.length) { return; }
            const file = files[0];
            if (file.type.indexOf("image/") !== 0) { toast("Only an image can be dropped on a slot.", true); return; }
            takeBlob(file, file.name || ("dropped-" + stamp() + extensionFor(file.type)), "slot", card.dataset.slot);
        });
    }

    /* ------------------------------------------------------------------ */
    /* Send out                                                              */
    /* ------------------------------------------------------------------ */

    //: How long a send may take to come back before the page says so. The
    //: server answers in well under a second on a working connection; this
    //: is long enough to cover a slow one and short enough to be useful.
    const SEND_TIMEOUT_MS = 12000;
    //: Conversation+, ModelSwitchRefiner's: the one destination another
    //: extension's page script fills (its ``window.mcPlus``), so the menu lists
    //: it only while that script says it can take a picture (`offeredHere`).
    const PLUS_TARGET = "plus";

    /**
     * Send the selected picture to another tab, and never do it silently.
     *
     * Writing the hidden box is only half of a send: the other half is a
     * Gradio event travelling the queue, and that is the half that can go
     * missing - a connection that dropped, a session the server no longer
     * knows, a queue that never drains. When it does, this used to be a
     * button that did nothing at all: no picture, no error, nothing in the
     * status line, and nothing in the log to say what had happened.
     *
     * So the round trip is watched. The server answers every send by
     * writing the status line, so if the status has not changed by the time
     * the watch expires, the send did not arrive - and the page says so
     * rather than leaving the user to guess whether they mis-clicked.
     */
    async function sendTo(target) {
        // Held for the whole round trip. The fallback runs twelve seconds
        // after this point and used to read the selection again when it
        // got there: a render landing in between left it with nothing to
        // send, and it returned without a word.
        const asset = S.selected;
        if (!asset) { toast("Select an image first.", true); return; }
        note("send " + target + " chosen from the menu");
        const stamp = String(Date.now());

        // The picture goes first, from here.
        //
        // This used to hand the send to Gradio and wait twelve seconds for
        // a receipt before trying anything else. On a phone that is the
        // wrong way round: the logs from one are full of "the page went to
        // the background" and "back on screen after 2386s", and Gradio's
        // event stream does not survive being backgrounded - so the queue
        // is not an occasional casualty there, it is down most of the time,
        // and every send was paying twelve seconds to rediscover it.
        //
        // So the delivery happens here, over plain HTTP and the page's own
        // DOM, which is the half that keeps working. The queued event still
        // goes - marked, so the server records the send without writing the
        // destination a second time - and nothing waits on it.
        const outcome = await deliverNow(target, asset);
        if (target === PLUS_TARGET && outcome && !outcome.ok) {
            // Said here as well as in Conversation+'s own line: a refusal
            // before its tab opened is seen nowhere else.
            note("send plus: not attached - " + outcome.reason);
            toast(outcome.reason, true);
        }
        const marked = outcome && outcome.ok ? ":done" : "";
        const request = target + ":" + asset + ":" + stamp + marked;
        // The request, three ways, because the first two are not reliable
        // everywhere and this is what four builds of guessing cost.
        //
        // Writing the box used to be the whole of it. On one install the
        // server never heard a single one - not one send acknowledged across
        // four builds, on a desktop browser that never lost its connection -
        // while a pressed button on the same page worked every time. A
        // scripted write only reaches the host if the host notices it; a
        // press is a DOM event, and the only way to miss one is not to be
        // listening.
        //
        // But a press carries no payload: it makes the server READ the box,
        // and on a page whose writes are not heard the box still holds an
        // older send. So the request goes to the server's own route first,
        // over the transport that keeps working, and the server falls back
        // to it when the box has nothing new. Awaited, not fired off, so it
        // cannot lose the race against the press it is there to complete.
        //
        // The server answers whichever arrives first and hands the rest the
        // same receipt, so the picture is delivered exactly once.
        const recorded = await recordRequest(request);
        const written = sendInput(BOXES.sendRequest, request);
        const pressed = pressHidden(PRESS.send);
        // A destination the server can write gets its own press whenever the
        // page did not place the picture itself - not only when it never
        // could. It used to be the second of those, and the difference is a
        // silent non-delivery: a page whose transfer library did not load
        // can NAME the component for Extras or a stitch gallery and still
        // fail to fill it, and nobody was then asked to. The picture went
        // nowhere while the status said it had been sent.
        //
        // That event is the one whose outputs name another tab's component -
        // the one thing an event can name that may not be on this page - so
        // it is kept off the path every other send takes. If it cannot run,
        // this one destination fails and the rest are untouched.
        if (outcome && !outcome.ok && outcome.server) { pressHidden(PRESS.sendBackend); }
        if (!written || !pressed) {
            // Half-built tab: say which half is missing rather than "it did
            // not work", and only give up if the picture did not go either.
            note("send " + target + ": on this page the request box is "
                 + (written ? "there" : "MISSING") + " and the send button is "
                 + (pressed ? "there" : "MISSING"));
            if (!(outcome && outcome.ok) && !written && !pressed) {
                toast("Mini Paint could not reach its send control. Reload the page.", true);
                return;
            }
        }
        if (outcome && outcome.ok) {
            note("send " + target + ": delivered from the page" + (outcome.reason ? " (" + outcome.reason + ")" : "")
                 + (outcome.switched ? "; the destination is open" : "; the destination did not open"
                    + (outcome.switchReason ? " (" + outcome.switchReason + ")" : "")));
            toast(sentSentence(outcome, target), !outcome.switched);
        }
        watchSend(target, stamp, asset, outcome, recorded);
    }

    /**
     * Watch for the server's receipt for THIS send, in the background.
     *
     * The picture has already gone by the time this is armed, so nothing the
     * user is waiting for happens here. What it is still worth knowing is
     * whether the queued event arrived at all: it is what writes the status
     * line, the history and the log, and when it does not arrive the page
     * should say the live connection is gone rather than leaving that to be
     * inferred from a status line that never changes.
     *
     * The stamp is the whole point. The status line was the obvious thing to
     * watch and it is the wrong thing: it says "Sent ..." and is then
     * rewritten by the next refresh, so a successful send looks unanswered a
     * few seconds later and an unanswered one looks fine if anything else
     * wrote to it meanwhile. The acknowledgement box carries back the stamp
     * this call put on its own request, so there is exactly one value that
     * means "the server handled the thing I just asked for".
     */
    /**
     * Leave the request with the server, so a press is enough on its own.
     *
     * Never fatal: a page that could not reach this route is a page that
     * could not have sent anything either, and the box and the press are
     * still going. Silent, because the caller is about to say what happened
     * to the send as a whole.
     */
    async function recordRequest(request) {
        try {
            const response = await fetch(SEND_ROUTE, {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ request: request })
            });
            return !!(response && response.ok);
        } catch (error) {
            return false;
        }
    }

    /**
     * Why a send went unanswered, in one line somebody can act on.
     *
     * A send that is not acknowledged has three different causes wearing the
     * same face, and four builds of this extension were spent guessing
     * between them. Each line below rules one of them out or in:
     *
     *   what the page holds - whether the request box took the write at all,
     *   and whether the receipt box is empty or holds some OTHER send's
     *   stamp. A stamp that is not this one means the server answered a
     *   request this page had already made: the press arrived and carried a
     *   value the framework never updated, which is a different fault from
     *   the press not arriving;
     *
     *   what left the browser - whether the host's framework put a single
     *   request on the wire in the seconds after the press. Nothing on the
     *   wire means the event never fired and no amount of server-side
     *   looking will show anything;
     *
     *   where the host told this page to call it - the one configuration
     *   that blocks every framework request while leaving everything this
     *   extension does working, which is exactly how this looks.
     *
     * Only on failure, and only for the send that failed.
     */
    function whySilent(target, stamp, armed, recorded) {
        const parts = [];
        const ack = boxValue(BOXES.sendAck);
        const requestBox = textarea(BOXES.sendRequest);
        parts.push("the request box " + (!requestBox ? "is not on this page"
            : (String(requestBox.value || "").indexOf(stamp) !== -1 ? "holds this request" : "did NOT take the write")));
        parts.push("the receipt box " + (!ack ? "is empty" : (ack === stamp ? "holds this stamp" : "holds an older stamp (" + ack + ")")));
        parts.push("the send route " + (recorded ? "took the request" : "did NOT take the request"));
        try {
            const wiring = window.minipaintHostWiringNote;
            if (wiring) {
                parts.push(wiring("request box", BOXES.sendRequest));
                parts.push(wiring("send button", PRESS.send));
            }
        } catch (e) { /* the line simply does not carry it */ }
        try {
            const journal = window.minipaintNetJournal;
            parts.push(journal ? "the host's framework: " + journal.sentence(armed)
                               : "this browser cannot report what left it");
        } catch (e) { /* the line simply does not carry it */ }
        try {
            const root = window.minipaintHostRoot && window.minipaintHostRoot();
            if (root && root.known && !root.ok) { parts.push(root.note); }
        } catch (e) { /* nor this one */ }
        note("send " + target + ": why it went unanswered - " + parts.join("; "));
    }

    function watchSend(target, stamp, asset, outcome, recorded) {
        const delivered = !!(outcome && outcome.ok);
        //: When the request went out, so the journal is asked about the right
        //: window rather than about the whole session.
        const armed = Date.now();
        if (S.sendWatch) { clearTimeout(S.sendWatch); S.sendWatch = null; }
        if (S.sendPoll) { clearInterval(S.sendPoll); S.sendPoll = null; }
        const done = function () {
            if (S.sendPoll) { clearInterval(S.sendPoll); S.sendPoll = null; }
            if (S.sendWatch) { clearTimeout(S.sendWatch); S.sendWatch = null; }
        };
        S.sendPoll = setInterval(function () {
            if (boxValue(BOXES.sendAck) !== stamp) { return; }
            done();
            S.queueDown = false;
            connectionNotice(false);
            note("send " + target + ": recorded by the server");
        }, 250);
        S.sendWatch = setTimeout(async function () {
            done();
            if (boxValue(BOXES.sendAck) === stamp) { return; }
            S.queueDown = true;
            connectionNotice(true);
            whySilent(target, stamp, armed, recorded);
            if (delivered) {
                // The picture went; only the server's record of it did not.
                note("send " + target + ": the server never recorded it; the picture went from the page");
                return;
            }
            // The page could not place it either. One more try, in case the
            // destination has since appeared, and then say so plainly.
            note("send " + target + ": nothing arrived in "
                 + (SEND_TIMEOUT_MS / 1000) + "s; trying once more from the page");
            const again = await deliverNow(target, asset);
            if (again && again.ok) {
                note("send " + target + ": delivered from the page on the second try");
                toast(sentSentence(again, target) + (again.switched ? " (the page had lost its connection)." : ""),
                      !again.switched);
                return;
            }
            const why = (again && again.reason) || (outcome && outcome.reason) || "it did not land";
            toast("That picture did not reach " + ((again && again.label) || target) + ": " + why, true);
        }, SEND_TIMEOUT_MS);
    }

    /**
     * Put the picture in its destination now, from this page.
     *
     * The route answers the same question the queued path answers - what
     * does "send to X" mean - through one ``send_plan``, so the two cannot
     * disagree. What comes back is the picture and either the box to write
     * (a host canvas) or the component to hand it to (Extras, the stitch
     * galleries); the placing itself is the editor's own transfer library,
     * which checks that it landed rather than reporting that it wrote
     * something somewhere.
     *
     * Says nothing on its own. The caller knows whether this was the send
     * itself or a second attempt after the queue went quiet, and those want
     * different words.
     */
    async function deliverNow(target, asset) {
        const picture = asset || S.selected;
        if (!picture) {
            return { ok: false, reason: "nothing is selected any more" };
        }
        let plan;
        try {
            const response = await fetch(SEND_ROUTE, {
                method: "POST",
                credentials: "same-origin",
                cache: "no-store",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ target: target, asset: picture })
            });
            plan = await response.json();
        } catch (error) {
            return { ok: false, reason: "the server could not be reached" };
        }
        if (!plan || !plan.ok) {
            return { ok: false, reason: (plan && plan.message) || "that picture could not be sent",
                     code: (plan && plan.code) || "" };
        }
        const label = plan.label || target;
        if (plan.instruction === PLUS_TARGET) { return deliverToPlus(plan, label); }
        // Whether this destination is one the SERVER can write, which is not
        // the same question as whether the browser just failed to. It is the
        // one the fallback press turns on: see sendTo.
        const server = !!plan.backend || !!plan.elem;
        if (plan.backend || !plan.payload) {
            // Nothing on this page to put it in: the server has to do it,
            // through its own event. See sendTo, which presses it.
            return { ok: false, backend: true, server: server, label: label, filename: plan.filename,
                     reason: label + " can only be filled in by the server" };
        }
        const canvas = window.minipaintCanvas;
        if (!canvas || typeof canvas.deliverToHost !== "function") {
            return { ok: false, server: server, label: label, filename: plan.filename,
                     reason: "the adapter this page delivers through is not loaded" };
        }
        // One delivery for every destination: the hidden box of a host
        // canvas, or the component's own upload.
        const delivered = await canvas.deliverToHost(plan.instruction, plan.payload, plan.box, {
            elem: plan.elem || "",
            adds: !!plan.adds,
            filename: plan.filename || "",
            label: label
        });
        return {
            ok: !!(delivered && delivered.ok),
            server: server,
            reason: (delivered && delivered.reason) || "",
            // Delivery and navigation are separate facts. A picture proved
            // to have landed in a tab that would not open is a send that
            // worked, said differently - never a send to try again.
            switched: !!(delivered && delivered.switched),
            switchReason: (delivered && delivered.switchReason) || "",
            label: label,
            filename: plan.filename,
            adds: !!plan.adds
        };
    }

    /**
     * Whether a destination the server offers can be taken on this page. Every
     * one can but Conversation+, which is ModelSwitchRefiner's page script's to
     * fill: listed only while that script is here and says its room is on the
     * page (``window.mcPlus.available``) - LLM Studio built, Conversation+ in it.
     */
    function offeredHere(key) {
        if (key !== PLUS_TARGET) { return true; }
        const plus = window.mcPlus;
        return !!plus && typeof plus.attach === "function" && typeof plus.available === "function"
            && !!plus.available();
    }

    /**
     * Conversation+'s: the file's own bytes attached to the message being
     * written there, as its paperclip attaches one - beside what it carries,
     * a chip its ✕ takes off again - by ModelSwitchRefiner's own
     * ``window.mcPlus.attach``, which opens LLM Studio on Conversation+ for it.
     * The same answer as a placed send; a refusal carries that script's
     * sentence as its reason.
     */
    async function deliverToPlus(plan, label) {
        const base = { label: label, filename: plan.filename };
        const plus = window.mcPlus;
        if (!plus || typeof plus.attach !== "function") {
            return Object.assign(base, { ok: false, reason: "ModelSwitchRefiner's Conversation+ is not on this page." });
        }
        let file;
        try {
            const blob = await (await fetch(plan.payload)).blob();
            file = new File([blob], plan.filename || "clipboard.png", { type: blob.type || "image/png" });
        } catch (error) {
            return Object.assign(base, { ok: false, reason: "The picture could not be read on this page." });
        }
        let answer = null;
        try {
            answer = await plus.attach([file], { from: "the Clipboard" });
        } catch (error) {
            answer = null;
        }
        if (!answer || !answer.ok) {
            return Object.assign(base, { ok: false,
                                         reason: (answer && answer.message) || "Conversation+ did not take it." });
        }
        return Object.assign(base, { ok: true, switched: true, reason: "" });
    }

    /**
     * What a send that worked is called, once its tab has been dealt with.
     *
     * Forge's own result buttons put the picture in the destination and make
     * that destination visible, and Clipboard keeps that: a target never has
     * to be opened first, and a verified send opens it afterwards. The one
     * case that needs its own sentence is the tab that would not open -
     * because the honest answer there is that the picture is waiting in a
     * tab the user has to find, and the wrong answer is to send it again.
     */
    function sentSentence(outcome, target) {
        const what = (outcome && outcome.filename) || "the picture";
        const where = (outcome && outcome.label) || target;
        if (target === PLUS_TARGET) {
            return "Attached " + what + " to the message you are writing in " + where + ".";
        }
        if (outcome && !outcome.switched) {
            return "Sent " + what + " to " + where + ", but could not open that tab.";
        }
        return "Sent " + what + " to " + where + (outcome && outcome.adds ? " (added to what is already there)" : "");
    }

    /* ------------------------------------------------------------------ */
    /* Add to Queue                                                          */
    /* ------------------------------------------------------------------ */

    function interop() {
        const api = window.minipaintInterop;
        return api && api.wangp && typeof api.wangp.enqueue === "function" ? api : null;
    }

    /** This page's identity for the outbox, the public API's own. */
    function pageId() {
        const api = interop();
        if (api && api.wangp && typeof api.wangp.pageId === "function") { return api.wangp.pageId(); }
        if (!S.fallbackPage) {
            let text = "";
            for (let k = 0; k < 32; k++) { text += Math.floor(Math.random() * 16).toString(16); }
            S.fallbackPage = text;
        }
        return S.fallbackPage;
    }

    /** Ask the public API to run this page's jobs. Idempotent; bounded there. */
    function pump() {
        const api = interop();
        if (!api || !api.wangp || typeof api.wangp.pump !== "function") { return false; }
        try { api.wangp.pump(); } catch (e) { return false; }
        return true;
    }

    /** The instruction box changed: the server appended a job; start the pump. */
    function queue(instruction, fromWatcher) {
        const text = String(instruction || "");
        if (!text || text === S.lastInstruction) { return; }
        let parsed = null;
        try { parsed = JSON.parse(text); } catch (e) { parsed = null; }
        if (!parsed || !parsed.nonce) { return; }
        if (S.queued[parsed.nonce]) { return; }
        S.queued[parsed.nonce] = true;
        S.lastInstruction = text;
        if (!parsed.job_id) { return; }
        const how = fromWatcher ? " (" + fromWatcher + ")" : "";
        // Admitted, durably, and the press is over. A job the server runs
        // needs nothing from this page from here - not a pump, not a watch -
        // and the page may be closed the moment this line is written. It is
        // a history entry now; the history says what became of it.
        if (parsed.executor === "server" || (parsed.state && SERVER_STATES.indexOf(String(parsed.state)) !== -1)) {
            note("queue: job " + String(parsed.job_id).slice(0, 8) + " admitted by the server" + how + "; it is in the history");
            toast("Sent to WanGP. It is in Queue Send History.");
            followPress();
            return "server";
        }
        note("queue: job " + String(parsed.job_id).slice(0, 8) + " appended by the server" + how + "; pumping");
        if (!pump()) {
            toast("WanGP is not available in this page.", true);
            return "unavailable";
        }
        return "pumped";
    }

    function outboxSentence(job) {
        if (!job) { return ""; }
        const enhanced = job.enhance && job.enhance.state === "done" ? " (with the enhanced prompt)" : "";
        if (job.state === "started") { return "WanGP started generating it" + enhanced + "."; }
        if (job.state === "queued") {
            const depth = job.result && Number.isFinite(job.result.queue_depth) ? job.result.queue_depth : null;
            return "Added to WanGP queue" + enhanced + "." + (depth ? " " + depth + " ahead of it." : "");
        }
        if (job.state === "enhancing") { return "The prompt is being enhanced."; }
        if (job.state === "unconfirmed") { return (job.error && job.error.message) || "WanGP did not confirm that the request was added to the queue."; }
        if (job.state === "failed") { return (job.error && job.error.message) || "The request was not queued."; }
        if (job.state === "cancelled") { return (job.error && job.error.message) || "The request was cancelled."; }
        return "";
    }

    /**
     * The queue read again a little after a press, twice and no more.
     *
     * The list is only what has not reached WanGP's queue (2026-11-20, the
     * user's word: "only give me a visual if we somehow failed to add to
     * wan2gp queue"), and it is drawn from the press's own answer, which
     * comes back the moment the server has the job - before WanGP does. So a
     * job that went in leaves the list on the first read, and one that did
     * not says why on one of them, with its Retry. Each read is one bounded
     * request; a burst of presses moves the two reads after its last press,
     * and nothing is held open in between - the way back to the tab and
     * Refresh read it otherwise.
     */
    function followPress() {
        (S.followTimers || []).forEach(clearTimeout);
        S.followTimers = PRESS_FOLLOW_MS.map(function (delay) {
            return setTimeout(function () { askQueue(null); }, delay);
        });
    }

    function refreshOutbox() {
        if (S.outboxRefreshTimer) { return; }
        S.outboxRefreshTimer = setTimeout(function () {
            S.outboxRefreshTimer = null;
            askQueue(null);
        }, OUTBOX_REFRESH_THROTTLE_MS);
    }

    /** This page's own queue work moved - a submission, or a job this page
     * ran itself finishing: show it, and re-read the history once. Nothing
     * here arrives from the server on its own any more. */
    function onOutboxEvent(event) {
        const detail = event && event.detail ? event.detail : {};
        if (detail.kind !== "submitted" && detail.kind !== "done") { return; }
        const job = detail.job || null;
        if (detail.kind === "done" && job) {
            const failed = job.state !== "queued" && job.state !== "started";
            const ignored = (job.result && job.result.ignored || []).map(function (item) { return item.field; });
            toast(outboxSentence(job) + (!failed && ignored.length ? " " + ignored.map(function (f) {
                return f === "references" ? "Reference" : f === "start" ? "First frame" : f === "end" ? "Last frame" : "Prompt";
            }).join(", ") + " was not used by the current model." : ""), failed);
            refreshCapabilities(true);
        }
        refreshOutbox();
    }

    /* ------------------------------------------------------------------ */
    /* The queue list, the history, and the press that fills them            */
    /* ------------------------------------------------------------------ */

    /**
     * THE SCREEN THAT ANSWERS "I CLOSED THE BROWSER AND CAME BACK".
     *
     * The jobs already survived that: the outbox is work Forge owns, and the
     * browser's only job is to describe what the user wants and get a durable
     * acknowledgement before it disappears. What did not survive was the VIEW
     * of it - the list was Gradio-rendered, so a page that came back needed
     * the framework's channel to show a job that had run perfectly well
     * without it.
     *
     * Updates still arrive on the event spine, which is why nothing here
     * polls. Only the drawing moved: fetch instead of press, build nodes
     * instead of receive markup. Every sentence in the answer was composed
     * by ``outbox_view`` on the server, where the rest of this tab's wording
     * lives.
     */
    const QUEUE_ROUTE = "/minipaint-clipboard/queue";
    //: The WanGP page's own save before a press keeps to two seconds; this
    //: is the backstop for one that does not, a little longer on purpose.
    const SAVE_TIMEOUT_MS = 2500;

    function queueHost() { return byId(OUTBOX_LIST_ID); }

    function listMount(host, className) {
        if (!host) { return null; }
        let mount = host.querySelector("." + className);
        if (mount) { return mount; }
        mount = document.createElement("div");
        mount.className = className;
        host.appendChild(mount);
        return mount;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) { node.className = className; }
        if (text !== undefined && text !== null) { node.textContent = String(text); }
        return node;
    }

    function excerptNodes(prompt) {
        const nodes = [];
        if (!prompt || prompt.inherit) {
            nodes.push(el("div", "minipaint-clip-job-prompt minipaint-clip-inherit-text", "Prompt: Use WanGP"));
            return nodes;
        }
        if (prompt.typed !== undefined && prompt.enhanced !== undefined) {
            const typed = el("div", "minipaint-clip-job-prompt minipaint-clip-job-prompt-typed",
                             prompt.typed.slice(0, 90) + (prompt.typed.length > 90 ? "…" : ""));
            typed.title = prompt.typed;
            const written = el("div", "minipaint-clip-job-prompt minipaint-clip-job-prompt-enhanced",
                               prompt.enhanced.slice(0, 120) + (prompt.enhanced.length > 120 ? "…" : ""));
            written.title = prompt.enhanced;
            nodes.push(typed, written);
            return nodes;
        }
        const text = String(prompt.text || "");
        const one = el("div", "minipaint-clip-job-prompt", text.slice(0, 90) + (text.length > 90 ? "…" : ""));
        one.title = text;
        nodes.push(one);
        return nodes;
    }

    function jobNode(job) {
        const card = el("div", "minipaint-clip-job minipaint-clip-job-" + job.state);
        card.dataset.job = job.job_id;
        card.dataset.mine = job.mine ? "1" : "0";
        const head = el("div", "minipaint-clip-job-head");
        head.appendChild(el("span", "minipaint-clip-job-state", job.state_label));
        head.appendChild(el("span", "minipaint-clip-job-when", job.when));
        for (const badge of job.badges || []) {
            const mark = el("span", "minipaint-clip-badge" + (badge.kind === "warn" ? " minipaint-clip-badge-warn" : ""), badge.text);
            if (badge.title) { mark.title = badge.title; }
            head.appendChild(mark);
        }
        card.appendChild(head);
        for (const node of excerptNodes(job.prompt)) { card.appendChild(node); }
        card.appendChild(el("div", "minipaint-clip-job-fields", job.fields));
        card.appendChild(el("div", "minipaint-clip-job-outcome", job.outcome));
        for (const line of job.lines || []) {
            const row = el("div", "minipaint-clip-job-line");
            row.dataset.live = line.live || "";
            if (line.wangp) { row.dataset.wangp = line.wangp; }
            const label = el("b", "", line.label + ":");
            row.appendChild(label);
            row.appendChild(document.createTextNode(" " + line.text));
            card.appendChild(row);
        }
        if ((job.actions || []).length) {
            const row = el("div", "minipaint-clip-job-actions");
            for (const action of job.actions) {
                const button = el("button", "", action.label);
                button.type = "button";
                button.dataset.outboxAction = action.verb + ":" + job.job_id;
                if (action.title) { button.title = action.title; }
                row.appendChild(button);
            }
            card.appendChild(row);
        }
        return card;
    }

    function drawQueue(answer) {
        const mount = listMount(queueHost(), "minipaint-clip-outbox");
        if (!mount) { return; }
        // An answer that carries no list is an answer about something else -
        // a press this tab refused before it stored anything, say. It must
        // leave the list alone: emptying it would tell the user that the
        // queue they can see had gone, which is a different and untrue thing
        // from what just happened.
        if (!Array.isArray(answer.jobs)) {
            if (answer.history !== undefined) { drawHistory(answer.history); }
            if (answer.queue_button) { applyQueueButton(answer.queue_button); }
            if (answer.status) { setQueueStatus(answer.status); }
            return;
        }
        const jobs = answer.jobs;
        // Redrawn wholesale, and that is fine HERE in a way it was not
        // before: this list is short, bounded and rebuilt from one small
        // answer, and it is not the thing whose scroll position and decoded
        // pictures had to survive. The grid is; see drawListing.
        mount.innerHTML = "";
        mount.dataset.count = String(jobs.length);
        mount.classList.toggle("minipaint-clip-empty", !jobs.length);
        if (!jobs.length) {
            mount.appendChild(el("p", "", "No request has been sent from here yet."));
        } else {
            for (const job of jobs) { mount.appendChild(jobNode(job)); }
        }
        if (answer.history !== undefined) { drawHistory(answer.history); }
        if (answer.queue_button) { applyQueueButton(answer.queue_button); }
        if (answer.status) { setQueueStatus(answer.status); }
    }

    function drawHistory(entries) {
        const mount = listMount(byId(HISTORY_LIST_ID), "minipaint-clip-history");
        if (!mount) { return; }
        const list = Array.isArray(entries) ? entries : [];
        mount.innerHTML = "";
        mount.classList.toggle("minipaint-clip-empty", !list.length);
        if (!list.length) {
            mount.appendChild(el("p", "", "No request has been confirmed queued from here yet."));
            return;
        }
        for (const record of list) {
            const entry = el("div", "minipaint-clip-history-entry");
            entry.dataset.history = record.history_id;
            const head = el("div", "minipaint-clip-history-head");
            head.appendChild(el("span", "minipaint-clip-history-when", record.when));
            head.appendChild(el("span", "minipaint-clip-history-model", record.model));
            head.appendChild(el("span", "minipaint-clip-history-tasks",
                                 record.tasks + " task" + (record.tasks === 1 ? "" : "s")));
            entry.appendChild(head);
            const prompt = record.prompt || {};
            if (prompt.inherit) {
                entry.appendChild(el("div", "minipaint-clip-history-prompt minipaint-clip-inherit-text", "Prompt: Use WanGP"));
            } else {
                const typed = el("div", "minipaint-clip-history-prompt", prompt.typed || "");
                typed.title = prompt.typed || "";
                entry.appendChild(typed);
                if (prompt.enhanced) {
                    const written = el("div", "minipaint-clip-history-enhanced",
                                       "enhanced: " + prompt.enhanced.slice(0, 160) + (prompt.enhanced.length > 160 ? "…" : ""));
                    written.title = prompt.enhanced;
                    entry.appendChild(written);
                }
            }
            const thumbs = el("div", "minipaint-clip-history-thumbs");
            for (const slot of record.slots || []) {
                if (slot.state === "picture") {
                    const holder = el("span", "minipaint-clip-history-thumb");
                    holder.title = slot.label + ": " + slot.name;
                    const picture = document.createElement("img");
                    picture.src = slot.url;
                    picture.alt = "";
                    picture.draggable = false;
                    holder.appendChild(picture);
                    holder.appendChild(el("small", "", slot.label));
                    thumbs.appendChild(holder);
                } else if (slot.state === "missing") {
                    thumbs.appendChild(el("span", "minipaint-clip-badge minipaint-clip-badge-missing", slot.label + ": Missing image"));
                } else if (slot.state === "ignored") {
                    thumbs.appendChild(el("span", "minipaint-clip-badge minipaint-clip-badge-unsupported", slot.label + " was ignored"));
                } else {
                    thumbs.appendChild(el("span", "minipaint-clip-badge", slot.label + ": Use WanGP"));
                }
            }
            entry.appendChild(thumbs);
            if (record.settings) {
                entry.appendChild(el("div", "minipaint-clip-history-settings", "Settings: " + record.settings));
            }
            const actions = el("div", "minipaint-clip-history-actions");
            for (const pair of [["load", "Load"], ["delete", "Delete"]]) {
                const button = el("button", "", pair[1]);
                button.type = "button";
                button.dataset.historyAction = pair[0] + ":" + record.history_id;
                actions.appendChild(button);
            }
            entry.appendChild(actions);
            mount.appendChild(entry);
        }
    }

    function applyQueueButton(state) {
        const host = byId(QUEUE_BUTTON_ID);
        const button = host ? (host.tagName === "BUTTON" ? host : host.querySelector("button")) : null;
        if (!button) { return; }
        button.textContent = state.label;
        button.disabled = !state.enabled;
    }

    function setQueueStatus(text) {
        const host = byId(QUEUE_STATUS_ID);
        if (!host || !text) { return; }
        statusTarget(host).innerHTML = String(text);
    }

    //: How long one ask of the queue route may hold a connection before the
    //: page gives up on it. Generous for a server that is merely busy, and a
    //: hard bound for one that is not answering: a request that waits for
    //: ever is a browser connection held for ever, and a page has six.
    const QUEUE_ASK_TIMEOUT_MS = 25000;

    /** One call for every way the queue section changes.

     * Reads coalesce and everything is bounded, and the day that mattered
     * is why: a server that stopped answering left twenty-four reads of this
     * route in flight at once, each holding one of the six connections a
     * browser allows to an origin, and every later request from the page -
     * a generation, a button, this tab's own journal - queued behind them
     * until the browser was restarted. One read at a time, for at most
     * QUEUE_ASK_TIMEOUT_MS, is a page that can still say "the server is not
     * answering" and then ask again when it is. */
    function askQueue(body) {
        if (!body && S.queueRead) { return S.queueRead; }
        let controller = null;
        let cutoff = 0;
        try {
            controller = typeof AbortController === "function" ? new AbortController() : null;
        } catch (e) { controller = null; }
        if (controller) {
            cutoff = setTimeout(function () {
                try { controller.abort(); } catch (e) { /* already settled */ }
            }, QUEUE_ASK_TIMEOUT_MS);
        }
        const signal = controller ? { signal: controller.signal } : {};
        const request = body
            ? fetch(QUEUE_ROUTE, Object.assign({
                method: "POST", credentials: "same-origin", cache: "no-store",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(Object.assign({ page: pageId() }, body))
            }, signal))
            : fetch(QUEUE_ROUTE + "?page=" + encodeURIComponent(pageId()), Object.assign({ credentials: "same-origin", cache: "no-store" }, signal));
        const drawn = request.then(function (response) {
            return response.json().then(function (answer) { return { response: response, answer: answer }; });
        }).then(function (pair) {
            const answer = pair.answer || {};
            if (!pair.response.ok && answer.ok !== true && !answer.status) {
                throw new Error(answer.message || ("HTTP " + pair.response.status));
            }
            serverSilent(false);
            drawQueue(answer);
            return answer;
        }, function (error) {
            const aborted = !!(error && (error.name === "AbortError"));
            note("queue: could not be read (" + (aborted ? "no answer within " + QUEUE_ASK_TIMEOUT_MS + " ms" : ((error && error.message) || error)) + ")");
            serverSilent(true, "the queue");
            return null;
        });
        // Whatever became of it - answered, refused, aborted, or a drawing
        // that threw - the read is over: the timer goes and the slot is
        // free. A slot left set by a rejection would make every later ask
        // return that same dead promise, and the section would never read
        // again for the life of the page.
        const finish = function () {
            if (cutoff) { clearTimeout(cutoff); }
            if (!body && S.queueRead === settled) { S.queueRead = null; }
        };
        const settled = drawn.then(
            function (answer) { finish(); return answer; },
            function (error) { finish(); throw error; }
        );
        if (!body) { S.queueRead = settled; }
        return settled;
    }

    /**
     * Add to Queue, over this tab's own route.
     *
     * The prompt as typed and the switch as it stands travel with the press,
     * because both live in the browser and the stored setting is only ever a
     * copy of one of them - see ``add_to_queue`` for what a checkbox that
     * does not decide cost. The page's identity and the WanGP model go with
     * it too, for the same reason: this page is the only thing that knows
     * either.
     */
    function addToQueue(prompt, enhanceOn) {
        let model = null;
        try { model = JSON.parse(modelJson() || "null"); } catch (e) { model = null; }
        // Read now, before the wait below: the press is what was on screen.
        const typed = String(prompt === undefined || prompt === null ? promptValue() : prompt);
        return saveWanGP().then(function (flushed) {
            return askQueue({
                action: "add",
                prompt: typed,
                enhance: typeof enhanceOn === "boolean" ? enhanceOn : undefined,
                model: model,
                settings_flush: flushed
            });
        }).then(function (answer) {
            if (!answer) { toast("Forge is not answering; nothing was queued.", true); return null; }
            // A refused press carries the server's fresh readiness answer:
            // the section redraws itself blocked from it, with its reason.
            if (answer.readiness) { applyReadiness(answer.readiness); }
            if (answer.ok === false && answer.code === "WANGP_VALIDATION_REFUSED") {
                // WanGP's own check would not take the job at the settings on
                // its screen: said where the press was, not only in the
                // queue's status line a screen away on a phone.
                toast(statusText(answer.status), true);
                return answer;
            }
            const ran = answer.instruction ? queue(JSON.stringify(answer.instruction), "the queue route") : "";
            // Said last, so it is the notice left on screen: a job that will
            // not run at the settings WanGP is showing.
            const warning = settingsWarning(answer);
            if (warning && ran !== "unavailable") { toast(warning + ".", true); }
            return answer;
        });
    }

    /**
     * Auto, over this tab's own route: the selected picture to WanGP in one
     * press, in every role Auto Options ticks that the model on the WanGP
     * page reads, with the composer's prompt and its other cards - which it
     * leaves as they are. See ``auto_queue`` on the server.
     *
     * What only this page knows travels with the press, as Add to Queue's
     * does: the picture as selected when it was pressed, the prompt as typed,
     * the switch as it stands, the model, and what the live page said it
     * reads. A run of pictures is a tap on each and a tap here, so presses go
     * to the server one after another in the order they were made - the
     * second never overtakes the first on the wire - and each is one bounded
     * ask of the route. The answer's sentence is a toast as well as the
     * queue's status line, because on a phone the composer is a screen away
     * from the toolbar.
     */
    function autoQueue(prompt, enhanceOn, asset) {
        // The selected picture, or the one the full-screen view names: a
        // right click there is Auto for the picture on screen.
        const picture = typeof asset === "string" && asset ? asset : S.selected;
        if (!picture) { toast("Select an image first.", true); return Promise.resolve(null); }
        let model = null;
        try { model = JSON.parse(modelJson() || "null"); } catch (e) { model = null; }
        const typed = String(prompt === undefined || prompt === null ? promptValue() : prompt);
        const caps = S.capabilities;
        const inputs = caps && caps.ok && caps.inputs && typeof caps.inputs === "object" ? caps.inputs : undefined;
        const press = function () {
            return saveWanGP("Auto").then(function (flushed) {
                return askQueue({
                    action: "auto",
                    picture: picture,
                    prompt: typed,
                    enhance: typeof enhanceOn === "boolean" ? enhanceOn : undefined,
                    model: model,
                    inputs: inputs,
                    settings_flush: flushed
                });
            }).then(function (answer) {
                if (!answer) { toast("Forge is not answering; nothing was queued.", true); return null; }
                if (answer.readiness) { applyReadiness(answer.readiness); }
                const ran = answer.instruction ? queue(JSON.stringify(answer.instruction), "Auto") : "";
                // The press's own sentence, said last, over queue()'s general
                // one - unless this page could not start the job it has to
                // run, which is the more urgent thing to read.
                const said = statusText(answer.status);
                const warning = settingsWarning(answer);
                if (warning && ran !== "unavailable") {
                    // The press's sentence and the warning together, marked:
                    // the job will not run at the settings WanGP is showing.
                    toast((said ? said + " " : "") + warning + ".", true);
                } else if (said && ran !== "unavailable") { toast(said, answer.ok === false); }
                return answer;
            });
        };
        const run = (S.autoRun || Promise.resolve(null)).then(press, press);
        S.autoRun = run.then(function () { return null; }, function () { return null; });
        return run;
    }

    /**
     * The server's word that a press's job will not run at the settings on
     * WanGP's screen (``outbox.settings_warning``), or "".
     */
    function settingsWarning(answer) {
        const settings = answer && answer.ok !== false && answer.settings;
        return settings && typeof settings.warning === "string" ? settings.warning.trim() : "";
    }

    /** A status line's sentence as plain text, its notes and markup left out. */
    function statusText(html) {
        const entities = { amp: "&", lt: "<", gt: ">", quot: "\"", "#x27": "'", "#39": "'" };
        return String(html || "").replace(/<small>[\s\S]*?<\/small>/g, "").replace(/<[^>]*>/g, "")
            .replace(/&(amp|lt|gt|quot|#x27|#39);/g, function (all, name) { return entities[name]; })
            .replace(/\s+/g, " ").trim();
    }

    /**
     * WanGP's form, saved just before the press goes to the server, which
     * builds the job from what WanGP saved. Two seconds at most, and never a
     * reason not to queue: see the WanGP bundle's saveForSend.
     */
    function saveWanGP(press) {
        const bridge = window.minipaintWanGP;
        if (!bridge || typeof bridge.saveForSend !== "function") { return Promise.resolve("unavailable"); }
        let asked;
        try { asked = bridge.saveForSend("Clipboard's " + (press || "Add to Queue")); } catch (e) { return Promise.resolve("unavailable"); }
        return new Promise(function (resolve) {
            let settled = false;
            const done = function (value) { if (!settled) { settled = true; clearTimeout(backstop); resolve(value); } };
            const backstop = setTimeout(function () { done("unavailable"); }, SAVE_TIMEOUT_MS);
            Promise.resolve(asked).then(function (answer) {
                done(answer && typeof answer.flush === "string" ? answer.flush : "unavailable");
            }, function () { done("unavailable"); });
        });
    }

    function promptValue() {
        const host = byId("minipaint_clipboard_prompt");
        const box = host ? host.querySelector("textarea, input") : null;
        return box ? String(box.value || "") : "";
    }

    function cancelAll() {
        return askQueue({ action: "cancel_all" }).then(function (answer) {
            const api = interop();
            if (api && api.wangp && typeof api.wangp.refreshWaiters === "function") {
                try { api.wangp.refreshWaiters(); } catch (e) { /* the callers' business */ }
            }
            return answer;
        });
    }

    function jobAction(verb, jobId) {
        return askQueue({ action: verb, job: jobId }).then(function (answer) {
            if (verb === "retry" || verb === "adopt") { setTimeout(pump, 400); }
            return answer;
        });
    }

    /* ------------------------------------------------------------------ */
    /* WanGP availability                                                    */
    /* ------------------------------------------------------------------ */

    function setLine(text, state) {
        const host = byId(WANGP_LINE_ID);
        const line = host ? host.querySelector(".minipaint-clip-wangp-line") : null;
        if (!line) { return; }
        line.textContent = text;
        line.dataset.state = state || "unknown";
    }

    function refreshBadges() {
        const caps = S.capabilities;
        for (const slot in SLOT_FIELDS) {
            const host = byId("minipaint_clipboard_card_" + slot);
            const badge = host ? host.querySelector(".minipaint-clip-badge-unsupported") : null;
            const card = host ? host.querySelector(".minipaint-clip-card") : null;
            if (!badge || !card) { continue; }
            const filled = card.classList.contains("minipaint-clip-card-override");
            const known = !!(caps && caps.ok && caps.inputs);
            const supported = known ? !!(caps.inputs[SLOT_FIELDS[slot]] && caps.inputs[SLOT_FIELDS[slot]].supported) : true;
            badge.hidden = !(filled && known && !supported);
        }
    }

    /** The model the page is on, as the capabilities answer named it, into
     * the hidden model box - once per change, so the server's line about
     * enhanced prompts follows the WanGP tab without a timer. */
    function sendModel(answer) {
        const raw = answer && answer.ok && answer.model && typeof answer.model === "object" ? answer.model : null;
        const text = raw ? JSON.stringify({ type: String(raw.type || "").slice(0, 120), label: String(raw.label || "").slice(0, 120),
                                             family: String(raw.family || "").slice(0, 120), architecture: String(raw.architecture || "").slice(0, 120) }) : "";
        if (text === S.lastModel) { return; }
        S.lastModel = text;
        sendInput(BOXES.model, text);
    }

    /** The model JSON a press carries, so the server writes the prompt for it. */
    function modelJson() {
        return S.lastModel || boxValue(BOXES.model) || "";
    }

    /** One bounded question to the public API, throttled, never on a timer. */
    function refreshCapabilities(force) {
        const api = interop();
        if (!api || typeof api.wangp.capabilities !== "function") { setLine("WanGP: not available in this page", "off"); S.capabilities = null; refreshBadges(); refreshReadiness(false); return; }
        if (!force && Date.now() - S.capabilitiesAt < CAPABILITY_THROTTLE_MS) { return; }
        S.capabilitiesAt = Date.now();
        setLine("WanGP: checking…", "checking");
        api.wangp.capabilities().then(function (answer) {
            S.capabilities = answer;
            sendModel(answer);
            // The model is what readiness is about, so it is asked again the
            // moment the page knows which one WanGP is on.
            refreshReadiness(false);
            if (!answer || !answer.ok) {
                setLine("WanGP unavailable" + (answer && answer.code ? " (" + answer.code + ")" : "") + " — Add to Queue will ask anyway", "off");
            } else {
                const inputs = answer.inputs || {};
                const takes = ["start", "end", "references"].filter(function (f) { return inputs[f] && inputs[f].supported; });
                const label = (answer.model && (answer.model.label || answer.model.type)) || "model";
                setLine("WanGP: " + label + " · takes " + (takes.length ? takes.map(function (f) { return f === "start" ? "first" : f === "end" ? "last" : "reference"; }).join(", ") : "no image")
                    + (answer.generation_running === true ? " · generating now, new requests join the run" : answer.start === true ? " · idle, the next request starts a run" : "")
                    + (answer.queue === false ? " · queue not offered by this bridge" : answer.start === false ? " · this bridge queues but cannot start a run" : ""),
                    answer.queue === false ? "off" : "ready");
            }
            refreshBadges();
        }, function () {
            setLine("WanGP unavailable — Add to Queue will ask anyway", "off");
            S.capabilities = null;
            refreshBadges();
            refreshReadiness(false);
        });
    }

    /* ------------------------------------------------------------------ */
    /* WanGP readiness: the section, only while WanGP can take it           */
    /* ------------------------------------------------------------------ */

    const READINESS_ROUTE = "/minipaint-clipboard/readiness";
    const BLOCKED_ID = "minipaint_clipboard_blocked";
    //: One ask of the readiness route. The check behind it is milliseconds
    //: inside WanGP and the server has its own, shorter deadline for a
    //: bridge that is not answering; this one is for a Forge that is not.
    const READINESS_TIMEOUT_MS = 15000;
    const READINESS_CHECKING = "Checking whether WanGP is ready…";
    const READINESS_SILENT = "Forge did not say whether WanGP is ready. Press Check again.";

    /** The answer, onto the page: the root's two attributes, the quiet line. */
    function applyReadiness(view) {
        S.readiness = view && typeof view === "object" ? view : null;
        const ready = !!(S.readiness && S.readiness.ready === true);
        const element = root();
        if (element) {
            element.dataset.wangpReady = ready ? "1" : "0";
            element.dataset.wangpTarget = ready ? String(S.readiness.target || "") : "";
            // Whether the model is sent a reference, from the fields the
            // server says it is sent (``targets.FIELDS``) - so a model added
            // there needs no rule here. Said only for a known target: a ready
            // answer that names none keeps every card, as it always did.
            const fields = ready && S.readiness.target && Array.isArray(S.readiness.fields) ? S.readiness.fields : null;
            element.dataset.wangpReferences = fields ? (fields.indexOf("references") >= 0 ? "1" : "0") : "";
        }
        const host = byId(BLOCKED_ID);
        const box = host ? host.querySelector(".minipaint-clip-blocked") : null;
        const text = box ? box.querySelector(".minipaint-clip-blocked-text") : null;
        if (box) { box.dataset.code = ready ? "" : String((S.readiness && S.readiness.code) || "checking"); }
        if (text) { text.textContent = ready ? "" : String((S.readiness && S.readiness.message) || READINESS_CHECKING); }
        // A blocked section has no prompt box for History to load into, so no
        // History open over it. The system prompt editor stays: it edits the
        // enhancer's instructions, which WanGP's state has nothing to do with,
        // and closing it would throw an unsaved edit away.
        if (!ready && promptHistoryOpen()) { closePromptHistory(); }
        const said = ready ? "ready for " + String(S.readiness.target || "?")
            : "blocked - " + String((S.readiness && S.readiness.code) || "no answer");
        if (said !== S.readinessSaid) {
            S.readinessSaid = said;
            note("readiness: " + said);
        }
        return ready;
    }

    /**
     * Ask whether the section may be used, for the model this page last
     * learned WanGP is on. Reads coalesce; ``fresh`` (Check again) skips the
     * server's few seconds of cache. An answer for a model the page has since
     * moved off is followed by one more ask, for the model it is on now.
     */
    function refreshReadiness(fresh) {
        if (S.readinessRead && !fresh) { return S.readinessRead; }
        const asked = modelJson();
        let model = null;
        try { model = JSON.parse(asked || "null"); } catch (e) { model = null; }
        let controller = null;
        let cutoff = 0;
        try { controller = typeof AbortController === "function" ? new AbortController() : null; } catch (e) { controller = null; }
        if (controller) {
            cutoff = setTimeout(function () { try { controller.abort(); } catch (e) { /* settled */ } }, READINESS_TIMEOUT_MS);
        }
        const read = fetch(READINESS_ROUTE, Object.assign({
            method: "POST", credentials: "same-origin", cache: "no-store",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model: model, fresh: !!fresh, page: pageId() })
        }, controller ? { signal: controller.signal } : {})).then(function (response) {
            return response.json();
        }).then(function (answer) {
            if (answer && answer.ok && answer.readiness) { return answer.readiness; }
            return { ready: false, code: (answer && answer.code) || "UNANSWERED", message: (answer && answer.message) || READINESS_SILENT };
        }, function () {
            return { ready: false, code: "UNANSWERED", message: READINESS_SILENT };
        }).then(function (view) {
            if (cutoff) { clearTimeout(cutoff); }
            if (S.readinessRead === settled) { S.readinessRead = null; }
            applyReadiness(view);
            if (modelJson() !== asked) { refreshReadiness(false); }
            return view;
        });
        const settled = read;
        S.readinessRead = settled;
        return settled;
    }

    /* ------------------------------------------------------------------ */
    /* Attach                                                                */
    /* ------------------------------------------------------------------ */

    function onRootClick(event) {
        const target = event.target;
        if (!target || !target.closest) { return; }
        const expand = target.closest(".minipaint-clip-expand");
        if (expand) {
            const tile = expand.closest(".minipaint-clip-item");
            event.preventDefault();
            event.stopPropagation();
            // Selected as well as shown, so a send after closing it sends
            // the picture that was just looked at.
            if (tile && tile.dataset.asset !== S.selected) { select(tile.dataset.asset); }
            openViewer(tile);
            return;
        }
        const item = target.closest(".minipaint-clip-item");
        if (item) {
            // Two taps (or clicks) on one picture, close together: PNG Info.
            // The first has already selected it, or taken a selection away,
            // so the second leaves it selected whatever the first did.
            if (isDoubleTap(item, event)) {
                event.preventDefault();
                sendToPngInfo(item);
                return;
            }
            select(item.dataset.asset === S.selected ? "" : item.dataset.asset);
            return;
        }
        const recheck = target.closest(".minipaint-clip-blocked-check");
        if (recheck) {
            event.preventDefault();
            refreshCapabilities(true);
            refreshReadiness(true);
            return;
        }
        const clear = target.closest(".minipaint-clip-card-clear");
        if (clear) {
            event.preventDefault();
            sendInput(BOXES.slotAction, "clear:" + clear.dataset.clear + ":" + Date.now());
            return;
        }
        const choose = target.closest(".minipaint-clip-card-choose");
        if (choose) {
            event.preventDefault();
            pressHidden(SLOT_UPLOAD_PREFIX + choose.dataset.choose);
            return;
        }
        const action = target.closest("[data-history-action]");
        if (action) {
            event.preventDefault();
            // Load puts a recipe back into the composer, whose slot cards are
            // still rendered by the framework - so this one still crosses it.
            // See the V2 list. The list itself is re-read over HTTP either way.
            sendInput(BOXES.historyAction, action.dataset.historyAction + ":" + Date.now());
            setTimeout(function () { askQueue(null); }, 300);
            return;
        }
        const outbox = target.closest("[data-outbox-action]");
        if (outbox) {
            event.preventDefault();
            const parts = String(outbox.dataset.outboxAction || "").split(":");
            jobAction(parts[0], parts[1] || "");
        }
    }

    /* -- a picture's own gestures ------------------------------------- */
    //
    // Asked for: "give pictures a double tap action that sends them to PNG
    // info. This should be a permanent shortcut", and "make right click on a
    // image open the full screen image view". Both on every tile, in the
    // storage folder and in an archive; neither is a setting. A tile says
    // `touch-action: manipulation` (TILE_GEOMETRY), so a phone's browser
    // neither zooms on the double tap nor holds each tap back to wait for one.
    // A long press on a phone is the browser's own context menu, so it opens
    // the full-screen view too.

    //: The last tap on a tile: which, when and where.
    function isDoubleTap(item, event) {
        const now = Date.now();
        const last = S.lastTileTap;
        const x = Number(event.clientX) || 0;
        const y = Number(event.clientY) || 0;
        const twice = !!last && last.asset === item.dataset.asset && now - last.at <= DOUBLE_TAP_MS
            && Math.abs(x - last.x) <= DOUBLE_TAP_PX && Math.abs(y - last.y) <= DOUBLE_TAP_PX;
        // A third tap starts a new pair rather than sending twice.
        S.lastTileTap = twice ? null : { asset: item.dataset.asset, at: now, x: x, y: y };
        return twice;
    }

    /** The picture, selected, to PNG Info - the one shortcut that is not a menu's. */
    function sendToPngInfo(item) {
        const asset = item.dataset.asset || "";
        if (!asset) { return; }
        if (S.selected !== asset) { select(asset); }
        const offered = (menuState().destinations || []).some(function (pair) { return pair[0] === "pnginfo"; });
        if (!offered) {
            toast("This WebUI has no PNG Info tab to send to.", true);
            return;
        }
        note("send pnginfo by a double tap");
        sendTo("pnginfo");
    }

    /** A right click (a long press on a phone): the picture full screen. */
    function onRootContextMenu(event) {
        const target = event.target;
        const item = target && target.closest ? target.closest(".minipaint-clip-item") : null;
        if (!item || !root() || !root().contains(item)) { return; }
        event.preventDefault();
        if (item.dataset.asset !== S.selected) { select(item.dataset.asset); }
        openViewer(item);
    }

    function onKeydown(event) {
        const item = event.target && event.target.closest ? event.target.closest(".minipaint-clip-item") : null;
        if (!item) { return; }
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(item.dataset.asset); }
        if (event.key === "f" || event.key === "F") { event.preventDefault(); select(item.dataset.asset); openViewer(item); }
    }

    function watchTab() {
        const nav = app().querySelector ? app().querySelector("#tabs > .tab-nav") : null;
        if (!nav || nav.dataset.minipaintClipboardWatch) { return; }
        nav.dataset.minipaintClipboardWatch = "1";
        nav.addEventListener("click", function (event) {
            const button = event.target && event.target.closest ? event.target.closest("button") : null;
            if (!button) { return; }
            setTimeout(function () {
                if (tabVisible()) {
                    // A tab that was hidden was not measured while it was.
                    if (S.fitRewatch) { S.fitRewatch(); }
                    scheduleFit();
                    // Opening the tab is one of the moments the storage
                    // folder is read - over HTTP, and with a folder re-read,
                    // because coming back to the tab is exactly when the
                    // folder may have moved underneath it. An archive is not
                    // re-listed for a look - an archive is an archive.
                    if (!archiveActive()) { fetchListing({ quiet: true, refresh: true }); }
                    // Either way its view was not measured while hidden.
                    onGridResize();
                    refreshCapabilities(false);
                    // Whatever the throttle above decided: coming back to
                    // the tab is when a model changed in the WanGP tab shows.
                    refreshReadiness(false);
                    // And the queue, which is drawn from answers and from
                    // nothing else: a card left from the last press here
                    // would otherwise still say "waiting" about a job WanGP
                    // finished an hour ago (2026-11-20, two Cancel all
                    // presses on a queue that was empty on the server).
                    askQueue(null);
                }
            }, 50);
        });
    }

    /** The page back on screen with the tab showing: the queue read again,
     * for the same reason a return to the tab reads it. */
    function onQueueVisible() {
        if (document.visibilityState === "visible" && tabVisible()) { askQueue(null); }
    }

    function attach() {
        const element = root();
        if (!element || S.attached) { return; }
        S.attached = true;
        element.addEventListener("click", onRootClick);
        element.addEventListener("contextmenu", onRootContextMenu);
        element.addEventListener("keydown", onKeydown);
        bindDrop(element);
        buildMenu();
        if (!S.queueVisibility) {
            S.queueVisibility = onQueueVisible;
            document.addEventListener("visibilitychange", S.queueVisibility);
        }
        if (!S.pasteListener) {
            S.pasteListener = onDocumentPaste;
            document.addEventListener("paste", S.pasteListener);
        }
        if (!S.outboxListener) {
            S.outboxListener = onOutboxEvent;
            document.addEventListener("minipaint:outbox", S.outboxListener);
        }
        if (!S.galleryListener) {
            // Capture phase, on the document: it runs before the framework's
            // own handler on the button whatever order the two were bound
            // in, and it survives the button being rebuilt by a Reload UI.
            S.galleryListener = onGalleryButton;
            document.addEventListener("click", S.galleryListener, true);
        }
        // A standing fault worth saying before anything is tried, rather than
        // after the first thing fails: a host that tells its own page to call
        // it somewhere the browser will not let the page call. Nothing this
        // tab does can work around it, and nothing else reports it - the page
        // loads, and only the framework's own requests are refused.
        try {
            const hostRoot = window.minipaintHostRoot && window.minipaintHostRoot();
            if (hostRoot && hostRoot.known && !hostRoot.ok) { note("host: " + hostRoot.note); }
        } catch (e) { /* never worth an exception */ }
        // The page's identity, so a press submits under it; and the jobs this
        // page composed before a reload resume without another press - as
        // does the tracking of the ones WanGP already took from this page.
        watchTab();
        // The grid, from the index route, before anything else is asked of
        // the server: it is the thing the user is looking at.
        gridMount();
        watchFit();
        scheduleFit();
        // The view this page was built with first - an archive, when one was
        // on screen - and then the one the host holds now, over HTTP, since a
        // page's built-in state is as old as the page.
        drawViewName();
        applyView(String(menuState().view || ""));
        askJson(ARCHIVES_ROUTE, null, ARCHIVES_TIMEOUT_MS, "archives").then(function (answer) {
            if (!answer || answer.ok !== true) { return; }
            if (answer.menu) { S.menuOverride = Object.assign({}, S.menuOverride || {}, answer.menu); }
            applyView(String(answer.view || ""));
        });
        // The storage folder's listing, unless the view above put an archive
        // in its place, which asked for its own.
        if (!archiveActive()) { fetchListing({ quiet: true, refresh: true }); }
        // And the queue: what ran while this browser was closed, from the
        // route rather than from a framework render that a closed browser
        // could never have received.
        askQueue(null);
        afterRender();
        // Blocked until the first answer: the server rendered the quiet line
        // and nothing else of the section is drawn before this page says so.
        applyReadiness(null);
        refreshReadiness(false);
        if (tabVisible()) { refreshCapabilities(false); }
        setTimeout(pump, 250);
        setTimeout(function () {
            const api = interop();
            if (api && api.wangp && typeof api.wangp.resumeTracking === "function") {
                try { api.wangp.resumeTracking(); } catch (e) { /* bounded there */ }
            }
        }, 1500);
    }

    function debug() {
        return { attached: S.attached, selected: S.selected, menuOpen: !!(S.menu && !S.menu.hidden), menuSection: S.menuSection,
                 menuStandalone: S.menuStandalone,
                 capabilities: S.capabilities, lastInstruction: S.lastInstruction.slice(0, 40), page: pageId(),
                 model: S.lastModel, retrying: S.retrying || !!S.retryTimer || S.retryPending,
                 readiness: S.readiness ? { ready: S.readiness.ready === true, code: S.readiness.code || "",
                                            target: S.readiness.target || "" } : null,
                 retryDelay: S.retryDelay,
                 offline: { server: S.offline.server, queue: S.offline.queue },
                 queueReading: !!S.queueRead,
                 editorOpen: editorOpen(),
                 outputsOpen: outputsOpen(),
                 promptHistory: { open: promptHistoryOpen(), entries: S.prompts.entries, loading: S.prompts.loading },
                 outputs: { page: S.outputs.page, pages: S.outputs.pages,
                            items: S.outputs.items.length, chosen: S.outputs.chosen,
                            drawn: S.outputs.drawn || 0,
                            player: !!S.outputs.controls, clock: !!S.outputs.clock,
                            sending: !!S.outputs.sending,
                            view: S.outputs.view, sort: S.outputs.sort, total: S.outputs.all.length,
                            preview: S.outputs.gallery.previewId },
                 intercept: interceptTarget() === "clipboard",
                 interceptTarget: interceptTarget(),
                 auto: autoRoles(),
                 wangpSettings: wangpSettings(),
                 takeovers: S.takeovers,
                 sort: menuState().sort || S.grid.sort,
                 library: libraryState(),
                 tileReport: S.tileReport,
                 grid: gridState(),
                 archivesOpen: archivesOpen(),
                 viewerOpen: viewerOpen(),
                 fitted: S.fitted || null };
    }

    /** The folder on screen, as a person would ask about it. */
    function libraryState() {
        return { view: S.grid.view, revision: S.grid.revision, sort: S.grid.sort, total: S.grid.items.length,
                 shown: S.grid.rendered.size, busy: S.grid.busy, configured: S.grid.configured };
    }

    /** What the grid's loader is doing, for the journal and the checks. */
    function gridState() {
        const rows = gridRows();
        const mark = gridMount() ? gridMount().querySelector(".minipaint-clip-scrubber-mark") : null;
        return { view: S.grid.view, total: S.grid.items.length, busy: S.grid.busy,
                 rendered: S.grid.rendered.size, inflight: Array.from(S.grid.inflight.keys()),
                 thumbs: S.grid.thumbs.size, columns: S.grid.layout ? S.grid.layout.columns : 0,
                 rows: rows ? { first: rows.first, last: rows.last } : null,
                 started: S.grid.stats.started, dropped: S.grid.stats.dropped,
                 done: S.grid.stats.done, failed: S.grid.stats.failed,
                 order: S.grid.stats.order.slice(-200),
                 visible: wantedThumbs().visible,
                 mark: !!(mark && !mark.hidden),
                 scrubbing: !!S.scrub, paused: !!(S.scrub && S.scrub.paused) };
    }

    /** The row as drawn: for the checks, and for a console. */
    function rowState() {
        return { perRow: S.perRow, wanted: S.perRowWanted, thumb: S.thumb,
                 range: S.perRowRange ? { min: S.perRowRange.min, max: S.perRowRange.max } : null };
    }

    return {
        attach: attach,
        afterRender: afterRender,
        menuStateChanged: menuStateChanged,
        openPromptEditor: openPromptEditor,
        closePromptEditor: closePromptEditor,
        library: fetchListing,
        setSort: setSort,
        libraryState: libraryState,
        toggleMenu: toggleMenu,
        openToolbarMenu: openToolbarMenu,
        openOutputs: openOutputs,
        closeOutputs: closeOutputs,
        openPromptHistory: openPromptHistory,
        closePromptHistory: closePromptHistory,
        loadPrompt: loadPrompt,
        askOutputs: askOutputs,
        loadRecipe: loadRecipe,
        outputsState: outputsState,
        setOutputsView: setOutputsView,
        setOutputsSort: setOutputsSort,
        shuffleOutputs: shuffleOutputs,
        setOutputsFilter: setOutputsFilter,
        setOutputsPerRow: setOutputsPerRow,
        setOutputsFit: setOutputsFit,
        selectOutput: selectOutput,
        stepOutput: stepOutput,
        openSlideshowOn: openSlideshowOn,
        fit: fitTab,
        closeMenu: closeMenu,
        select: select,
        setPerRow: setPerRow,
        rowState: rowState,
        viewerState: viewerState,
        stepViewer: stepViewer,
        setViewerOrder: setViewerOrder,
        reportTiles: reportTiles,
        pasteFromClipboard: pasteFromClipboard,
        setIntercept: setIntercept,
        interceptTarget: interceptTarget,
        queue: queue,
        addToQueue: addToQueue,
        autoQueue: autoQueue,
        autoRoles: autoRoles,
        toggleAuto: toggleAuto,
        wangpSettings: wangpSettings,
        setWangpSettings: setWangpSettings,
        cancelAll: cancelAll,
        refreshQueue: refreshOutbox,
        refreshAll: refreshAll,
        libraryChanged: libraryChanged,
        pump: pump,
        pageId: pageId,
        modelJson: modelJson,
        refreshCapabilities: refreshCapabilities,
        refreshReadiness: refreshReadiness,
        readiness: function () { return S.readiness ? Object.assign({}, S.readiness) : null; },
        pressHidden: pressHidden,
        showOffline: connectionNotice,
        receiveOverHttp: receiveOverHttp,
        galleryPictureUrl: galleryPictureUrl,
        setView: setView,
        openArchives: openArchives,
        closeArchives: closeArchives,
        gridState: gridState,
        openViewer: function (assetId) {
            const grid = gridElement();
            const tile = grid ? Array.from(grid.querySelectorAll(".minipaint-clip-item")).find(function (one) {
                return one.dataset.asset === assetId;
            }) : null;
            return openViewer(tile || null);
        },
        closeViewer: closeViewer,
        debug: debug
    };
})();
