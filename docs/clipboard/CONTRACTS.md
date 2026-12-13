# Clipboard and the WanGP queue: module contracts

The one place the modules agree on each other's names, in the same spirit as
`docs/wangp/CONTRACTS.md`, which this extends. Every signature here is
load-bearing: another module, the tab, the browser, a third-party extension
or a test calls it. House style as there: `from __future__ import
annotations`, docstrings that say *why*, `typing.Optional[...]`, nothing the
WebUI does not already ship, nothing that polls forever, nothing that can
raise into WanGP.

---

## Sending a picture out, when the queue is not delivering

`POST /minipaint-clipboard/send` with `{"target": ..., "asset": ...}` answers
with everything the browser needs to finish a send, and nothing about Gradio.

It is how every send is placed. It exists because sending used to be a hidden
textbox written by script plus a Gradio event carrying it over the queue. When that queue stops delivering - a
connection that dropped and did not come back, a session the server has
forgotten - the box is written and nothing else happens, for as long as the
page stays open. Everything else the tab does for a running job rides plain
HTTP and keeps working through exactly that failure: the imports, the
thumbnails. Only the actions were tied to the queue.

The answer:

    {"ok": true, "target": "img2img", "label": "img2img", "filename": "x.png",
     "backend": false, "instruction": "img2img", "box": "uuid_...",
     "payload": "data:image/png;base64,..."}

`payload` is present for every destination but `minipaint`, with one of two
ways to place it:

* `box` - `img2img` and `inpaint`. The browser writes the host canvas's hidden
  textbox, which is browser work however the send was carried. `box` is named
  by the server because only it knows which canvas the host registered for
  that tab, and because ForgeCanvas gives its background and scribble boxes
  the same id and tells them apart by class.

* `elem` - the Extras image and the two ImageStitch galleries, which hold
  their value in the component rather than in a box on the page. The server
  fills those by returning a new value, which is a Gradio event and so the
  queue; the browser fills the same component by handing its file input the
  picture, which is the ordinary upload route and is not. `adds: true` says
  the component keeps what is already in it (the galleries) where the
  server's write replaces the lot, so the page can say which happened.

        {"ok": true, "target": "stitch_txt2img", "elem": "script_txt2img_…_ref_latent",
         "adds": true, "backend": false, "payload": "data:image/png;base64,…"}

Two destinations are handed the file's own bytes rather than pixels, because
what they are for is what the file carries: PNG Info (`elem`, as above) and,
since 2026-12-13, **Conversation+** (`plus`, `ui.PAGE_DESTINATIONS`), which is
ModelSwitchRefiner's and has no component at all - the page hands the bytes to
that extension's own page script (`window.mcPlus.attach`, below), which
attaches them to the message being written there as its paperclip would:

        {"ok": true, "target": "plus", "label": "Conversation+", "filename": "x.png",
         "instruction": "plus", "adds": true, "backend": false,
         "payload": "data:image/png;base64,…"}

`backend: true` is left only when no component can be named - the destination
is not on this page at all. There is no payload for that, and the browser is
told so plainly rather than being handed something it cannot deliver and
reporting a send that did not happen.

Whichever way the plan arrives, the browser places the picture with the
legacy editor's own transfer library (`miniPaint/src/js/libs/webui-host.js`,
served as the `host` bundle): it classifies the destination, clears a Gradio
image before uploading into it, writes a ForgeCanvas through the native value
setter, settles the img2img sub-tab, and then checks what the WebUI will
submit against what was sent. A page that could not import it still writes
the canvas textbox directly, and says the send was not verified.

That library is shared with the Canvas, which since 2026-09-18 sends the
same way (`docs/CANVAS_SEND_2026-09-18.txt`), and it gained one option for
it: `replace` empties a destination first, so that what arrives is the only
thing in it. This tab does not pass it and is unchanged - a Gradio gallery
holding a picture has no upload input at all until it is cleared, so `adds`
into a full gallery still finds no way in and falls back to the server
event, which replaces the lot. The Canvas asks to replace because "it is now
the only reference image there" is what its send has always promised.

The queued event still runs, with `:done` appended to its request
(`<target>:<asset>:<stamp>:done`), which tells `ClipboardTab.send` to record
the send and acknowledge it without writing the destination again - a second
write is harmless for a canvas and one picture too many for a gallery that
appends. An unmarked request still performs the send, which is what happens
when the page could not place it.

**The send names no component from another tab.** `send` writes only this
tab's own boxes (`switch`, `payload`, `to_canvas`, `status`, `send_ack`), so
the event can always run. Extras and the stitch galleries are held in
components belonging to other tabs, and an event naming one that is not on
the page cannot run at all - silently, for ever - so they are wired to
`send_backend.click` on their own, pressed by the browser only when
`send_plan` came back `backend: true`. `host.destinations` also drops any
component whose `is_rendered` is false, so one built but never placed is not
offered in the first place.

**Two events carry that request, not one.** The browser writes
`send_request` and then presses the hidden `send_press` button;
`send_press.click` and `send_request.input` are bound to the same callback,
the same inputs and outputs, and the same follow-up steps. Neither way in is
reliable on every install - on one user's Forge no written box ever produced
an event, across four builds, while presses on the same page worked
throughout - so the tab offers both and the server sorts it out.
`ClipboardTab.send` keeps the last `_ANSWERED_KEPT` requests it has answered
and returns the stored receipt for any of them without delivering again. The
depth matters: a press carries whatever value the framework holds for the
box, so on a page where writes are not heard it can arrive carrying a request
from several sends ago, and delivering that would put the wrong picture in
the destination.

Both this route and the tab's own Gradio path decide what a send means in one
place, `ui.send_plan`, so they cannot drift apart. The route answers from the
built tab's own destinations (`ui.current()`), not from a fresh lookup: asking
the host again rebuilds its answer from whatever was registered last, and a
process that built a page more than once would otherwise name a box nothing on
the page is listening to.

**Conversation+, `window.mcPlus`** (ModelSwitchRefiner's, its
`javascript/forge_assistant_plus.js` and its docs/28 §63, since 2026-12-13: "I
want an option within clipboard to send to Conversation+ ... as if I attached
it manually. So I could also delete it from the Conversation+ ui"), as this
extension uses it:

    mcPlus.version              1
    mcPlus.available() -> bool  Conversation+'s room is on this page
    mcPlus.attach(files, {from: "the Clipboard"}) -> Promise<{ok, code, message}>

The Clipboard's Send selection to lists **Conversation+** last, and only while
`available()` says so (`offeredHere`). Its press asks the send route for the
plan above, makes the payload a `File` named as the picture is, and calls
`attach`, which opens LLM Studio on Conversation+, finds or starts the thread,
and puts the file in the message being written there, beside what it already
carries, as a chip its ✕ takes off. `ok: false` carries a sentence
(`code`: `nothing`, `no_assistant`, `no_tab`, `no_room`, `no_character`,
`no_thread`, `failed`), which this page toasts and notes in its journal
(`send plus: not attached - ...`); `attach` has said it in the room too when
the tab had already opened. The queued event records the send as it records
PNG Info's: placed by the page or not at all, nothing written. Nothing is held
open on either side. This extension's browser check carries a stand-in of
exactly this (`PLUS_STAND_IN_JS`, `tests/browser_clipboard.py`);
ModelSwitchRefiner's `tests/test_plus_from_page_page.py` drives the real one:
a change of either side is made on both.

## The public contract — `minipaint.wangp.queue/v1` (protocol 5)

```
window.minipaintInterop = {
    version: 1,
    contract: "minipaint.wangp.queue/v1",
    wangp: {
        capabilities(): Promise<{ ok, ready, queue, start, track, generation_running: bool|null, model: {type, label, family, architecture}, inputs: {start, end, references: {supported}}, api_version } | { ok: false, code, message }>,
        enhance(): Promise<{ ok, enabled, origin, variants, slots: {fl2va: {start, end}, ref2va: {references}}, overrides, capabilities: {found, available, vision, model, reason, ...} }>,
        stageImage(input: Blob | File | ArrayBuffer | TypedArray | HTMLCanvasElement | dataURL, options?): Promise<{ ok, image: {kind: "staged", id}, width, height } | { ok: false, code, message }>,
        enqueue(request, options?: { wait?: bool = true, timeoutMs?: number = 300000, enhance?: bool, model?: {type, label, family, architecture} }): Promise<Result>,
        jobs(): Promise<{ ok, running, counts, jobs: [Job] }>,
        cancel(jobId), retry(jobId), adopt(jobId): Promise<{ ok, job } | { ok: false, code, message }>,
        cancelAll(): Promise<{ ok, cancelled, enhancing, in_flight, jobs: [Job] }>,   // every waiting job, from every page; a job being sent finishes
        pump(): void,                       // run this page's waiting jobs now; idempotent, bounded in time
        track(job): bool,                   // follow a queued job of this page in WanGP's queue (started by the pump itself)
        resumeTracking(): Promise<int>,     // after a reload: this page's queued jobs whose tasks were last seen in WanGP
        refreshWaiters(): Promise<int>,     // answer callers still waiting on jobs the server has since settled
        pageId(): <32 hex>,                 // this page's identity, kept per browser tab
    },
    message(code): string,
}

request = {
    request_id?: <32 lowercase hex>,          // minted when absent; the same id + the same payload is one request
    prompt?: string,                          // omitted / null / "" -> inherit; 12000 chars after cleaning (protocol 5; was 4000)
    images?: {
        start?: Handle, end?: Handle,         // omitted / null -> inherit
        references?: Handle[],                // omitted / null / [] -> inherit; at most 16
    },
    start?: "auto" | "never",                 // omitted -> "auto"
}
Handle = { kind: "staged" | "clipboard_asset", id: <32 lowercase hex> }

Result (ok)  = { ok: true,  status: "started" | "queued", request_id, job_id, tasks_added, queue_depth: int|null, route: "generate"|"queue"|"",
                 model: {type, label, family, architecture}, applied: {prompt, start, end: bool, references: int}, inherited: [field], ignored: [{field, code}],
                 enhanced?: bool, wangp: {state: accepted|waiting|generating|finished|unknown, position, queue_depth} | null }
Result (not) = { ok: false, status: "refused" | "unconfirmed" | "pending", request_id, job_id, code, message, enhanced?: bool }

Job = { job_id: <16 hex>, request, page, origin: "clipboard"|"api", state: enhancing|pending|sending|queued|started|failed|unconfirmed|cancelled,
        created_at, updated_at, created, updated, attempts, sent, leased_until, result, error: {code, message}|null, retry_of, summary, history_recorded,
        model: {type, label, family, architecture}, enhance_requested: bool,
        enhance: { variant: fl2va|ref2va, llm_id, state: queued|running|done|failed|cancelled|lost, stage, position, elapsed, image_used, image_ignored: [slot],
                   dropped: [field], extra_references, system_override, prompt_original, error, submitted_at, finished_at, reused_from } | null,
        wangp: { state, position, queue_depth, seen_at } | null }
```

Guarantees: sparse (omitted is inherit), ids never paths, one line owned by
the server (one lease at a time across every page, submission order, a page
runs only its own jobs), idempotent by request id (`REQUEST_ID_CONFLICT` for
the same id with another payload, the start mode included), a bounded
answer (`QUEUE_REQUEST_TIMEOUT_MS` + `QUEUE_CONFIRM_TIMEOUT_MS` per job;
`timeoutMs` for the wait in line), `started`/`queued` only on WanGP's own
evidence, `refused` only on correlated evidence, `unconfirmed` otherwise,
never a machine retry, `WANGP_NOT_RUNNING` rather than storage while the
managed WanGP is not serving. A run is started only through WanGP's own
generate trigger, only when WanGP's own process-wide flag says nothing is
generating, and never by the caller's or a page's decision. No abort, no
progress bar, no settings.

Protocol 5 adds: a job may be **enhanced** first (`enhance: true`, or the
tab's switch when the option is absent) - the prompt is rewritten by
ModelSwitchRefiner's MiniMax H3 writer for the H3 variant the page's model
is, or (since 2026-10-03) by its LTX writer for LTX 2.3 Distilled and (since 2026-10-04) LTX 2.5 Distilled, under one system prompt for both, the job waits as `enhancing` and holds the line behind it, and the
request is refused rather than queued as typed when that cannot be done;
the whole line can be cancelled at once; a job composed for one model
(`model_type` on the wire) is refused with `MODEL_CHANGED` when the page
has moved; and the page that queued a job reports where its task is in
WanGP (`wangp`) until it has left the queue.

Codes a caller can meet: `REQUEST_INVALID`, `PROMPT_TOO_LONG`,
`IMAGE_STAGE_INVALID`, `IMAGE_STAGE_EXPIRED`, `CLIPBOARD_NOT_CONFIGURED`,
`CLIPBOARD_ASSET_UNKNOWN`, `CLIPBOARD_ASSET_OUTSIDE_ROOT`, `IFRAME_NOT_READY`,
`BRIDGE_COMPONENT_INCOMPATIBLE`, `BRIDGE_SESSION_MISMATCH`, `WANGP_NOT_RUNNING`,
`WANGP_RESTARTED`, `QUEUE_BUSY`, `QUEUE_JOB_PENDING`, `QUEUE_JOB_UNKNOWN`,
`REQUEST_ID_CONFLICT`, `QUEUE_REQUEST_REFUSED`, `WANGP_VALIDATION_REFUSED`,
`ADMISSION_UNCONFIRMED`, `MODEL_CHANGED`, `ENHANCE_UNAVAILABLE`,
`ENHANCE_MODEL_UNSUPPORTED`, `ENHANCE_PROMPT_REQUIRED`, `ENHANCE_NO_VISION`,
`ENHANCE_IMAGE_UNREADABLE`, `ENHANCE_QUEUE_FULL`, `ENHANCE_SYSTEM_PROMPT_EMPTY`,
`ENHANCE_REFUSED`, `ENHANCE_FAILED`, `ENHANCE_CANCELLED`, `ENHANCE_LOST`,
`ENHANCE_LTX_UNSUPPORTED`, `TARGET_UNKNOWN`, `TARGET_UNSUPPORTED`, `TARGET_NOT_DEFINED`,
`TARGET_NOT_DOWNLOADED`, `TARGET_CHECK_UNAVAILABLE` (the Clipboard's own presses only),
`HANDOFF_*`, `AUTH_BOUNDARY_FAILED`, `INTERNAL_ERROR`. Every one has a
sentence in `minipaint_neo/wangp/errors.py`.

## `javascript/minipaint_interop.js`

Defines `window.minipaintInterop` (above). `normaliseRequest(raw)` applies the
sparse rules, mints an id and defaults `start` to `auto`; `stageImage` posts
bytes to `STAGE_ROUTE` (32 MiB ceiling, `image/*` only). `enqueue` posts
`{request, page, origin: "api"}` to `OUTBOX_SUBMIT_ROUTE`, kicks `pump()`, and
resolves from the job's terminal state (waiters keyed by job id; a timed-out
wait reads `jobs()` once and answers `pending` with the job id). `pump()`
posts `{page}` to `OUTBOX_CLAIM_ROUTE` in a loop: a job is run with
`execute(request, {onAdmitted})` (prepare the images, `queueAndConfirm`,
release the handoffs), reported `sent` the moment the bridge admits it and
`done` with the public result; a `wait` answer (`busy`, `turn`, or protocol
5's `enhancing`) is honoured only while this page has jobs waiting and for
at most `PUMP_MAX_WAIT_MS` (four hours) of one held line, with a `waiting`
event every `WAITING_EVENT_MS`; `empty` or a refusal (`WANGP_NOT_RUNNING`
included) stops it. `enqueue` sends `enhance` when the caller said, and the
page's model (`minipaintWanGP.state().model`, or `options.model`) always;
`execute` puts a job's `model.type` on the wire as `model_type` for an
enhanced job and refuses `MODEL_CHANGED` itself when this side already
knows the page has moved. After a `queued` or `started` report the job is
**tracked**: every `TRACK_MS` this page asks `minipaintWanGP.trackQueue` for
its open jobs' request ids and posts each answer to `OUTBOX_TRACK_ROUTE`,
until the task is `finished` or `unknown` or `TRACK_MAX_MS` has passed;
`resumeTracking()` picks the open ones up after a reload. It dispatches
`minipaint:outbox` CustomEvents on `document` (`submitted`, `sending`,
`done`, `changed`, `stopped`, `waiting`, `tracked`) with the job. `pageId()`
lives in `sessionStorage` under `minipaint.interop.page`. Journal lines go
through `minipaintWanGP.note` under `browser` (`run <id8>: prompt, start;
start auto (N image(s) prepared); for model <type>`, `pump: stopped - CODE`,
`cancel all: N cancelled, M in flight`).

## The event spine — `/minipaint-interop/events` and `/sync`

```
GET /minipaint-interop/events?page=<id>[&cursor=<epoch>:<revision>]    text/event-stream
GET /minipaint-interop/sync?page=<id>                                  the authoritative snapshot
```

**No page opens `/events` any more.** A connection held open while it waits on
nothing is the one that came back half-dead in every incident that locked the
page up, so the page reads instead: `/sync` (bounded to 15 s) when it has a
reason to look, the library when the Clipboard tab is opened, after the page
changes it and on Refresh, and the history when it is opened, after a send and
on Refresh. A job the server has accepted answers `enqueue()` at once; what
became of it is the history's to say. The route stays, unused, for a page
loaded before this change until it is reloaded. What follows describes the
stream as it was built.

Events are **advisory**; the snapshot is authoritative. An event says something about job X
changed and carries enough to update a screen; it is never a second copy of the truth. A
page with any reason to doubt what it holds asks for a snapshot instead, and that is an
ordinary thing to do rather than a failure.

A cursor is `<epoch>:<revision>`. The epoch is minted once per Forge process, so a cursor
from another run is not stale — it is meaningless, and says so. A cursor this process never
issued, or one older than the bounded replay ring, produces one `reset` frame and one sync.
A `hello` and a `heartbeat` carry no id, because resuming from a liveness frame would hand a
page a cursor that names nothing.

The heartbeat is an application-visible frame (≈15 s) because an SSE comment cannot be read
from JavaScript, and a silent connection and a dead one look identical to a remote browser.
A stream is rotated after 30 minutes, because a proxy that quietly drops a long-lived
connection makes a page look connected while it is not.

**Losing the spine makes a screen stale and can never stop a job.** That is what lets the
browser's own timers be removed rather than merely lengthened.

Nothing private crosses: no prompt, no enhanced prompt, no caption, no path — `generated_files`
included, of which only the count goes.

## `minipaint_neo/interop.py` — the API's server half

```python
STAGE_ROUTE   = "/minipaint-interop/stage"      # POST bytes (Content-Type image/png|jpeg|webp|octet-stream) -> {ok, image:{kind:"staged", id}, width, height}
PREPARE_ROUTE = "/minipaint-interop/prepare"    # POST {request} -> {ok, request: wire} | {ok:false, code, message}
RELEASE_ROUTE = "/minipaint-interop/release"    # POST {handoff_ids} -> {ok, released}
CONTRACT_ROUTE = "/minipaint-interop/contract"  # GET -> contract()  (adds start_modes, outbox, enhance, track_states)
ENHANCE_ROUTE = "/minipaint-interop/enhance"    # GET -> {ok, **clipboard.enhance.describe()}
OUTBOX_ROUTE  = "/minipaint-interop/outbox"     # GET -> {ok, jobs, running, counts}
OUTBOX_SUBMIT_ROUTE = OUTBOX_ROUTE + "/submit"  # POST {request, page, origin, enhance?: bool, model?} -> {ok, job}   409 WANGP_NOT_RUNNING / QUEUE_BUSY / ENHANCE_UNAVAILABLE / ENHANCE_QUEUE_FULL / ENHANCE_MODEL_UNSUPPORTED, 400 the rest
OUTBOX_CLAIM_ROUTE  = OUTBOX_ROUTE + "/claim"   # POST {page} -> {ok, job, lease, pending} | {ok, wait, reason: busy|turn|enhancing, pending[, job_id]} | {ok, empty}   409 WANGP_NOT_RUNNING
OUTBOX_REPORT_ROUTE = OUTBOX_ROUTE + "/report"  # POST {job_id, lease, phase: sent|done, result?} -> {ok, job}
OUTBOX_CANCEL_ROUTE / OUTBOX_RETRY_ROUTE / OUTBOX_ADOPT_ROUTE   # POST {job_id[, page]} -> {ok, job}   404 QUEUE_JOB_UNKNOWN
OUTBOX_CANCEL_ALL_ROUTE = OUTBOX_ROUTE + "/cancel_all"  # POST {} -> {ok, cancelled, enhancing, in_flight, jobs}
OUTBOX_TRACK_ROUTE = OUTBOX_ROUTE + "/track"    # POST {job_id, page, state: waiting|generating|finished|unknown, position?, queue_depth?} -> {ok, job}   400 when not the owning page
STAGE_MAX_BYTES = MAX_HANDOFF_BYTES // 2; STAGE_MAX_AGE_SECONDS = 30 * 60
KIND_STAGED = "staged"; KIND_CLIPBOARD = "clipboard_asset"

def contract() -> dict
def staging_root() -> Path                                   # <runtime dir>/staging, 0700
def stage_bytes(data: bytes, content_type: str = "") -> dict # decodes, refuses non-images, writes a lossless PNG behind a token
def stage_image(image) -> dict                               # the Python caller's stageImage
def resolve_staged(token) -> Path                            # IMAGE_STAGE_EXPIRED when gone; containment checked
def discard_staged(token) -> None
def sweep_staging(max_age_seconds=STAGE_MAX_AGE_SECONDS, now=None) -> int
def normalize_handle(raw) -> dict                            # {kind, id} or REQUEST_INVALID
def normalize_public_request(raw) -> dict                    # sparse rules; mints request_id; PROMPT_TOO_LONG; at most 16 references; start auto|never
def open_handle(handle) -> PIL.Image                         # a staged or clipboard_asset handle as a picture; the one resolver (prepare and the enhancer both use it)
def prepare(request) -> dict                                 # -> {request_id, start, prompt?, start_handoff_id?, end_handoff_id?, reference_handoff_ids?, handoff_ids}
def release(handoff_ids) -> int
def install(app) -> None                                     # once; routes ahead of the host's catch-all; behind the sign-in gate
def register(script_callbacks) -> None                       # on_app_started -> install
```

`prepare` opens a `staged` handle from the staging root and a
`clipboard_asset` handle through `clipboard.store.open_image`, writes each as
an ordinary handoff (`wangp.handoff.write`) and, on any failure, releases what
it had already written: a half-prepared request is not queued. The outbox
routes call `clipboard.outbox` (below); `claim` refuses while the managed
WanGP is not running, which is what stops a page's pump.

## `minipaint_neo/clipboard/outbox.py` — the queue outbox

```python
OUTBOX_NAME = "clipboard-outbox.json"           # {"schema": 3, "jobs": [...]}, atomic, quarantined when broken
# The browser-executed vocabulary, kept so an already-loaded page keeps working and an old
# document is read as what it was. A schema-2 document needs no migration: every state it
# can carry is still a state.
ENHANCING, PENDING, SENDING, QUEUED, STARTED, FAILED, UNCONFIRMED, CANCELLED; LEGACY_TERMINAL; WAITING = (ENHANCING, PENDING)
# The server-executed vocabulary: what a job is waiting for, rather than where it is in a
# handshake. A job carries `executor` = "browser" | "server"; a document with neither is a
# legacy one, because that is all there used to be.
ADMITTED, WAITING_TURN, ENHANCED, ENSURING_WANGP, COMPOSING, WAITING_FOR_CARD,
SUBMITTING_WANGP, GENERATION_WAITING, GENERATION_RUNNING, COMPLETED, EXECUTION_UNKNOWN
SERVER_ACTIVE; SERVER_TERMINAL; SERVER_SUBMITTED   # SERVER_SUBMITTED is what a restart may never simply resume
IN_WANGP = (GENERATION_WAITING, GENERATION_RUNNING)  # a job WanGP has; everything else in SERVER_ACTIVE is on its way there
# A job's `reached_wangp` (sticky, from the bridge's record: queued, running or done - never merely accepted) says WanGP's
# own queue has held its task; from then on the Clipboard's queue no longer lists it (`ui.job_is_over`, 2026-11-20).
TERMINAL = LEGACY_TERMINAL + (COMPLETED, EXECUTION_UNKNOWN); POSITIVE = (QUEUED, STARTED, COMPLETED)
STAGE_TEXT                                          # what each stage says to a screen when the job has nothing more specific
WANGP_ACCEPTED, WANGP_WAITING, WANGP_GENERATING, WANGP_FINISHED, WANGP_UNKNOWN; WANGP_STATES      # a queued job's place inside WanGP
ORIGIN_CLIPBOARD = "clipboard"; ORIGIN_API = "api"; ORIGIN_GALLERY = "gallery"   # the popup's presses; the Queue marks them "from the gallery"
LEASE_SECONDS = 90.0; PAGE_ACTIVE_SECONDS = 15.0; WAIT_BUSY_MS = 400; WAIT_TURN_MS = 250; WAIT_ENHANCE_MS = 1000; WATCH_SECONDS = 2.0
MAX_JOBS = 500; MAX_PENDING = 200; KEEP_TERMINAL_SECONDS = 7 days; PAGE_RE = 8..32 lowercase hex
def use_clock(fn); def use_running(fn); def use_watcher(bool); def reset_for_tests()      # seams (tests run without the watcher thread)
def wangp_running() -> bool                                        # runtime.current().snapshot()["running"], contained
def submit(request, page, origin="clipboard", require_running=True, enhance=None, model=None, ..., require_ready=None) -> Job
    # normalises through interop; QUEUE_BUSY past MAX_PENDING; enhance None -> enhance.enabled(); True -> enhance.plan + enhance.submit
    # require_ready None means "a Clipboard or gallery origin": targets.require_ready(model), FRESH, refuses with the
    # readiness view on the IntegrationError (extra["readiness"]) - WANGP_NOT_RUNNING under either executor, TARGET_*;
    # then targets.narrow(request, target) takes out what that model is not sent (a reference, for LTX 2.3 and 2.5 Distilled),
    # and the answer names it as "narrowed". An "api" origin is not gated, and keeps WANGP_NOT_RUNNING for a page-run job.
    # BEFORE the job is stored (a refusal stores nothing); the job is then ENHANCING with an enhance record, else PENDING; the model block is kept.
    # A stored job from the "clipboard" or "gallery" origin puts its prompt AS TYPED at the top of prompts (History); typed_prompt= is that text
    # when the request's own prompt is not it (retry() with a written prompt carried over). A history that will not write never fails the press.
def refresh() -> counts                                            # _sweep: expired leases, then _advance (every ENHANCING job against enhance.status), then pruning
def claim(page) -> {"job", "lease", "pending"} | {"wait", "reason": "busy"|"turn"|"enhancing", "pending"[, "job_id"]} | {"empty": True, ...}
def report(job_id, lease, phase, payload=None) -> Job              # "sent": the overlay was written; "done": sanitize_result(payload) -> queued|started|failed|unconfirmed; sets wangp
def track(job_id, page, payload) -> Job                            # the owning page's report of the task's place: sanitize_track(payload); finished and unknown stick
def cancel(job_id) -> Job                                          # enhancing (enhance.cancel too) or pending; QUEUE_BUSY while sending
def cancel_all() -> {"cancelled", "enhancing", "in_flight", "jobs"}   # enhance.cancel_all() once by origin, every ENHANCING and PENDING job cancelled; SENDING left to finish
def retry(job_id, page) -> Job                                     # failed | unconfirmed | cancelled -> a NEW job for this page: from prompt_original, enhanced again,
                                                                   # unless a written prompt exists and the failure was not MODEL_CHANGED (then carried over, reused_from)
def adopt(job_id, page) -> Job                                     # a pending job re-owned by this page
def on_wangp_restart() -> int                                      # sending -> unconfirmed (WANGP_RESTARTED)
def jobs() -> [Job]; def get(job_id); def counts(); def pending_count(page=None)   # pending_count counts WAITING
def unrecorded(origin="clipboard") -> [Job]; def mark_recorded(job_ids)   # the tab's history bookkeeping, once
def sanitize_result(raw) -> dict; def sanitize_track(raw) -> dict; def summary_of(request) -> dict; def public(job) -> Job

# -- the server executor's half -------------------------------------------------------
def use_executor(name | None); def chosen_executor() -> str; def unattended_enabled() -> bool
def transition(job_id, state, expect_revision=None, stage=None, **fields) -> Job | None
    # re-reads under the lock and writes only this job's fields; a write prepared against a
    # revision somebody has moved past does nothing and answers None. The only persistence
    # primitive is a whole-document overwrite, so a stage that held a job across four
    # minutes of model loading would otherwise undo a cancel that landed during it.
def next_executable(now=None) -> Job | None        # anything in flight before anything new; one at a time behind a bridge older than 1.19.0
def next_to_hand_over() -> Job | None             # the first job, in press order, WanGP's queue does not have (bridge 1.19.0: every job at once)
def in_wangp_jobs() -> [Job]                       # every job in IN_WANGP, oldest first: what one look at the ledger follows
def server_jobs(states=None) -> [Job]; def submitted_jobs() -> [Job]
def record_snapshot(job_id, snapshot, expect_revision=None) -> Job | None   # frozen once; never re-composed
def record_execution(job_id, record, state=None, expect_revision=None, child_instance="") -> Job | None
def fail(job_id, code, message="", expect_revision=None, state=FAILED) -> Job | None
def attempt(job_id) -> Job | None
def recover(child_instance="") -> counts           # before any sweeper; pre-submission resumes, post-submission reconciles
def input_ids(job) -> [str]                        # every durable input a job holds
```

A server-executed job's document also carries: `executor`, `revision` (bumped by every
durable transition), `stage`, `execution_id`, `execution` (the child's last word),
`snapshot` (the frozen settings — `public()` sends the source and the count, never the
settings themselves), `inputs` (slot → pinned id), `generated_files` (kept for a later
viewer; `public()` sends only `generated_count`), `child_instance`, `inputs_released` and
`settings_flush`.

`settings_flush` is what the pressing page managed to do about WanGP's live form before
submitting — one of `committed`, `unchanged`, `suppressed`, `unavailable`, or empty for a
press that never tried. It is provenance, not permission: it changes nothing about how the
job runs, and it crosses to a screen because it is one of five fixed words. Together with
the snapshot's `source` it answers the only question a reader of the queue can otherwise
not ask — whether the base this job ran at is the one its owner was looking at. A base
composed from the record after a successful flush is recorded as `flushed_form` rather than
`recorded_form`; both came out of `load_model_form`, and nothing downstream could tell them
apart otherwise.

Where a job's settings came from is said in one closed vocabulary, worked out from the job
alone by `outbox.settings_source(job)` / `settings_sentence(job)`: `saved_at_send`,
`last_saved_no_answer`, `last_saved_loading`, `last_saved`, `model_defaults`, `not_inherited`,
`page_session`, `live_page` (a job a page ran itself), or empty while a server job has not been
composed. The key is what a record stores - Queue Send History's `settings`, the popup
history's `settings` (learned from the job once it is composed, and kept after the job has
gone) - and anything outside the list is read as empty. The Queue card shows the sentence as
a *Settings* line, and the executor journals it once per job. The gallery's `submit` action and
the queue route's `add` and `auto` actions all take `settings_flush` from the page, filtered
against the five outcomes like `enqueue`'s.

**The settings in view** (2026-10-31). A job is built from the WanGP page's settings unless the
Clipboard menu's WanGP Settings says otherwise: `config.wangp_settings` is
`WANGP_SETTINGS_IN_VIEW` (`"in_view"`, the default) or `WANGP_SETTINGS_SAVED` (`"saved"`:
WanGP's saved settings for the model, or its defaults - the way jobs were built before), read by
`outbox.inherit_settings()` on every press; the settings route takes `{"wangp_settings": ...}`
(anything else changes nothing) with a `WANGP_SETTINGS_SENTENCES` status, and `menu_facts`
carries `wangp_settings` and `wangp_settings_choices`. A public-API request's own
`inherit: false` asks for the same. The Forge setting `minipaint_inherit_wangp_settings` is
read by nothing. A
Clipboard or gallery press, which the readiness gate has just found WanGP up for, composes its
job at the press and asks WanGP's own check of it (bridge 1.16.0, `control.validate`) - both
BEFORE the job is stored (`executor.settings_at_press` from `submit`; the job is stored with its
snapshot, `_store`'s `frozen`) - so a job that waits still runs at what was on screen when it
was pressed, and one WanGP would not generate is refused: `submit` raises
`WANGP_VALIDATION_REFUSED` with WanGP's reason as its detail, nothing is stored and its pinned
pictures are released, and both presses answer `validation_refusal(error)` - *WanGP would not
generate this with the settings on its screen: <reason>* - with `VALIDATION_REFUSED_NOTE`. A
compose that cannot be had leaves the job to its turn; a check that cannot be made (an older
bridge, a WanGP without `validate_task`) leaves it to WanGP's own check when WanGP queues it,
which the child's tracker now reports at once, in WanGP's words. Both
presses' answers carry `settings`, `outbox.settings_view(job)`: `{source, sentence, in_view,
warning}` - `in_view` true only for `saved_at_send` and `live_page` (`SETTINGS_IN_VIEW`), and
`warning`, `settings_warning(job)`, otherwise one unpunctuated sentence: *Not the settings on
WanGP's screen: this job runs at <sentence>*, or `SETTINGS_AT_TURN` for a server job not
composed at its press - and nothing for a job not inheriting (WanGP's saved settings were
chosen), whose `in_view` is false all the same. The warning is also the first of the status line's notes, and the
press journals one line naming the source's key.

**The queue is one Forge session's.** `start_session()` runs before anything sweeps and
empties it: every job, in every state, and every pinned input released. Nothing carries into
the next run, and a finished job leaves the list after a short grace
(`KEEP_TERMINAL_SECONDS`, long enough for a waiting page to be told what happened and no
longer). The enhancement switch is session-scoped the same way — `enhance.start_session()`
turns it off, which is what "off by default" has always claimed. What this gives up is
written down in `docs/wangp/SERVER_EXECUTION.md` §9.

The rules: one lease at a time across every page; the line keeps press
order - its head is the oldest job not yet handed out, and while that head
is `enhancing` nobody is served, whichever page asks (`wait: enhancing`); a
pending head goes to its own page, or, when that page has not claimed within
`PAGE_ACTIVE_SECONDS`, another page may run its own first job - unless that
job is itself enhancing; a lease that expires returns an unsent job to
pending and marks a sent one unconfirmed; an unconfirmed job is never
claimed again by itself. `_advance` moves an enhancing job on every read: a
written prompt (cleaned; `PROMPT_TOO_LONG` over the ceiling) replaces
`request.prompt` and the job is pending; `failed` → `ENHANCE_FAILED`;
`cancelled` (in LLM Studio's own panel) → cancelled with `ENHANCE_CANCELLED`;
a record the API no longer has → `ENHANCE_LOST`. A daemon watcher
(`WATCH_SECONDS`) does the same while any job is enhancing, so a prompt
finished while no page is asking is still collected before the API forgets
it. The document holds the request (prompt included - a snapshot of the
composer at press time; the written prompt once there is one, with the typed
one in `enhance.prompt_original`), never a lease token in what a page is
shown, never a path. `runtime.emergency_restart` calls `on_wangp_restart`
through a contained import.

## `minipaint_neo/clipboard/executor.py` — the coordinator

```python
IDLE_SECONDS = 30.0; POLL_SECONDS = 2.0; CARD_POLL_SECONDS = 3.0; WANGP_READY_TIMEOUT = 20 min
RETRYABLE = {ENHANCE_QUEUE_FULL, QUEUE_BUSY}; BACKOFF_START = 5.0; BACKOFF_MAX = 120.0; MAX_RETRYABLE_ATTEMPTS = 40
def use_clock(fn); def use_sleep(fn); def use_thread(bool); def reset_for_tests()     # seams
def wake(); def ensure_running(); def stop(); def running() -> bool
def step() -> bool                     # one stage. Everything the coordinator does; the thread only decides when
def recover() -> counts; def reconcile() -> {"adopted", "reattached", "unknown"}
def snapshot() -> dict                 # for a status line
```

One coordinator per Forge process, woken by a condition rather than a timer, sleeping for
nothing when the queue is empty. Four rules it does not bend: the outbox lock is never held
for anything slow; no route ever runs a stage; one job advances at a time (two would be two
things competing for one card); and nothing is ever resubmitted across an ambiguity.

## `minipaint_neo/clipboard/job_inputs.py` — the pictures a job owns

```python
PINS_NAME = "clipboard-job-inputs.json"; RETENTION_SECONDS = 24h; ORPHAN_SECONDS = 1h
def adopt(handle, job_id="", slot="") -> record     # resolved once, copied under the handoff root, pinned
def assign(input_ids, job_id) -> int                # the pins exist before the job document does
def release(input_ids, now=None) -> int             # starts the retention clock; does not delete
def resolve(input_id) -> Path                       # JOB_INPUT_MISSING rather than a generic refusal
def pinned_ids(include_released=False) -> {str}     # what handoff.sweep will not touch
def sweep(now=None) -> int; def counts() -> dict; def for_job(job_id) -> [record]; def describe(id)
```

A pin is written **before** the job document and released **after** the job is terminal. An
input pinned for a job that was never stored is an orphan the sweeper takes in an hour; an
input released for a job still waiting is the failure this file exists to prevent, and the
asymmetry is deliberate. Recovery registers pins before any sweeper runs.

## `minipaint_neo/clipboard/enhance.py` — the prompt enhancer

```python
ENHANCE_NAME = "clipboard-enhance.json"        # {"schema": 1, "enabled": bool, "overrides": {set: {text|image: str}}} - keyed by PROMPT_SETS
API_MODULE = "mc_llm_api"; API_VERSION_SUPPORTED = 1; ORIGIN = "minipaint-clipboard"; CANCEL_REASON
FL2VA = "fl2va"; REF2VA = "ref2va"; LTX23 = "ltx23"; LTX25 = "ltx25"; MINIMAX_VARIANTS; LTX_VARIANTS = (ltx23, ltx25); VARIANTS (all four); VARIANT_LABELS
MODEL_KEY = "minimax"; LTX_KIND = "ltx"
PROMPT_SETS = (fl2va, ref2va, ltx23); PROMPT_SET_OF = {ltx25: ltx23}; PROMPT_SET_LABELS   # LTX 2.5 runs under LTX 2.3's instructions, by the user's choice:
def prompt_set(variant) -> str                                                         # one default, one override, for both

MODE_TEXT = "text"; MODE_IMAGE = "image"; MODES; MODE_LABELS
SLOT_FIRST = "first_frame"; SLOT_LAST = "last_frame"; SLOT_REFERENCE = "reference"; SLOTS
SLOTS_FOR = {fl2va: {start: first_frame, end: last_frame}, ref2va: {references: reference}, ltx23: {start: first_frame}, ltx25: {start: first_frame}}
                                                                 # anything not listed is dropped from the enhancement
LLM_QUEUED, LLM_RUNNING, LLM_DONE, LLM_FAILED, LLM_CANCELLED; LLM_STATES; LLM_TERMINAL
REJECTIONS = {disabled: ENHANCE_UNAVAILABLE, empty_prompt: ENHANCE_PROMPT_REQUIRED, empty_system_prompt: ENHANCE_SYSTEM_PROMPT_EMPTY,
              bad_image: ENHANCE_IMAGE_UNREADABLE, no_vision: ENHANCE_NO_VISION, queue_full: ENHANCE_QUEUE_FULL}   # anything else: ENHANCE_REFUSED
def use_api(module); def reset_for_tests()                      # seams
def api() -> module | None            # sys.modules, then the other extension's folder (its imported modules' folders, the host's extension list,
                                      # the host's extension dirs, this extension's parent), imported with the folder APPENDED to sys.path; cached; never raises
def capabilities() -> {found, available, api_version, enabled, configured, vision, model, variants, max_queued, reason, ltx, ltx_models}
                                                                 # available = enabled and configured;
                                                                 # ltx: the API lists kind "ltx" and has submit_ltx, and then variants ends in "ltx23", "ltx25"
                                                                 # (an older writer writes 2.5's prompts too: the same instructions);
                                                                 # ltx_models: the API's capabilities()["ltx_models"], or ["ltx23"] for a writer from before 2.5
def variant_for_model(model) -> "fl2va" | "ref2va" | ""          # from type, architecture, family, label; "minimax" required; neither variant -> ""
def target_for_model(model) -> "fl2va" | "ref2va" | "ltx23" | "ltx25" | ""   # targets.classify: the writer a model is written for
def model_block(raw) -> {type, label, family, architecture}
def plan(request, model, target="") -> {variant, slots: {slot: handle}, dropped: [field], extra_references, has_image, model}   # ENHANCE_MODEL_UNSUPPORTED, ENHANCE_PROMPT_REQUIRED;
                                                                 # target: the press's own fresh reading (targets.require_ready), else target_for_model
def preflight(planned) -> (code, sentence)       # "" is yes. A READ, not a start: the shipped API brings a cold runtime
                                                # to readiness as part of running the job, so there is nothing to pre-warm.
                                                # Four things one "unavailable" used to flatten: ENHANCE_EXTENSION_MISSING,
                                                # ENHANCE_SWITCHED_OFF (a user's own choice; nothing here turns it back on),
                                                # ENHANCE_NOT_CONFIGURED, ENHANCE_NO_VISION. A cold runtime is none of them
                                                # and is not a state at all - it is stage text on a job already running.
                                                # ENHANCE_LTX_UNSUPPORTED for an LTX plan on an API without the LTX writer.
def follow(llm_id, timeout=FEED_WAIT_SECONDS) -> {state, stage, position, terminal} | {}
                                                # the API's own feed. Content-bearing events (FEED_CONTENT_EVENTS) are
                                                # discarded unread: a re-subscribe replays the whole written prompt. A feed
                                                # that expires or raises is a subscription that ended, not a job that failed;
                                                # the caller reconciles against status(). {} means this build has no feed.
def release_runtime() -> bool                   # the public VRAM seam, if the owning extension exports one. Called at the
                                                # ENHANCED -> ENSURING_WANGP boundary: enhancer-then-WanGP is the unprotected
                                                # direction, because WanGP sizes itself against the card with no ladder.
                                                # Never mc_llm_runtime internals; a build without a seam answers False.
def enabled() -> bool; def set_enabled(flag) -> bool               # read from disk on every call; off by default
def override(variant, mode) -> str; def set_override(variant, mode, text) -> str; def clear_override(variant, mode) -> bool   # all three by prompt_set(variant):
def overrides() -> {set: {mode: bool}}                                                                                      # ltx25's override IS ltx23's
def default_prompt(variant, mode) -> str      # asked of the API by the set's name: ltx25's default is mc_llm_api.system_prompt("ltx23", ...)
def effective_prompt(variant, mode) -> (text, "override"|"default"|"unavailable"); def system_prompts() -> {set: {...}}   # the three sets
def submit(prompt, planned) -> {llm_id, system_override, variant}   # interop.open_handle for each slot (pictures, never paths); the override for (variant, image|text) when saved;
                                                                      # mc_llm_api.submit_minimax(prompt, variant=, first_frame=, last_frame=, reference=, system_prompt=, origin=ORIGIN, remember=True);
                                                                      # for ltx23 and ltx25, mc_llm_api.submit_ltx(prompt, first_frame=, system_prompt=, origin=ORIGIN, remember=True) -
                                                                      # the first frame only, shown to the model; ENHANCE_LTX_UNSUPPORTED without it;
                                                                      # for ltx25 also model="ltx25", only when capabilities()["ltx_models"] lists it
def status(llm_id) -> {state, stage, position, elapsed, queued_for, image_used, image_ignored, system_override, cancelling, error, reason, prompt} | None
def cancel(llm_id, reason=CANCEL_REASON) -> dict; def cancel_all(reason=CANCEL_REASON) -> int   # ours only, by origin
def availability(model=None) -> {state: ready|blocked|model|unknown, text, variant, capabilities}   # the tab's line
def describe() -> {enabled, origin, variants, slots, prompt_sets, overrides, capabilities}          # GET /minipaint-interop/enhance
```

Nothing here logs a prompt, an override, a caption or a picture; the journal
(`enhance` column) sees ids, variants, states and seconds.

## `minipaint_neo/wangp/protocol.py` — protocol 6, the control plane

Added to the same SHARED block, and **versioned separately from `PROTOCOL`**: that number is
the postMessage envelope a browser and an iframe filter on, bumping it makes every
already-loaded page stop answering, and nothing about what those two say to each other
changed here.

```python
CONTROL_PREFIX = "/minipaint-bridge"; CONTROL_VERSION = 1; CONTROL_SECRET_HEADER = "x-minipaint-bridge-secret"
CONTROL_HELLO, CONTROL_COMPOSE, CONTROL_SUBMIT, CONTROL_STATUS, CONTROL_CANCEL, CONTROL_FORGET; CONTROL_OPERATIONS
EXECUTION_ID_RE = HANDOFF_ID_RE                 # the ledger key, and what the bridge writes into WanGP's own client_id
EXEC_ACCEPTED, EXEC_QUEUED, EXEC_RUNNING, EXEC_DONE, EXEC_FAILED, EXEC_CANCELLED, EXEC_UNKNOWN
EXEC_STATES; EXEC_TERMINAL; EXEC_OPEN
BASE_RECORDED, BASE_SESSION, BASE_FACTORY; BASE_SOURCES      # where a composed settings base came from
EXEC_SLOT_START, EXEC_SLOT_END, EXEC_SLOT_REFERENCES; EXEC_SLOTS
CONTROL_UNAUTHORISED, CONTROL_UNAVAILABLE, CONTROL_VERSION_MISMATCH, EXECUTION_ID_CONFLICT,
EXECUTION_REFUSED, EXECUTION_UNKNOWN, SERVICE_UNAVAILABLE, COMPOSE_UNAVAILABLE, MODEL_UNAVAILABLE
def valid_execution_id(value) -> bool
def normalize_compose_request(raw) -> (request, code); def normalize_compose_answer(raw) -> dict
def normalize_media_map(raw) -> (map, code)      # handoff ids only; a path never crosses in either direction
def normalize_execution_request(raw) -> (request, code)   # the settings dict passes through: it is WanGP's shape
def normalize_execution_record(raw) -> dict      # an unreadable record is `unknown`, never `done`
def normalize_control_hello(raw) -> dict
```

## `minipaint_neo/wangp/protocol.py` — protocol 5

Added to the SHARED block (mirrored byte-for-byte in the bridge's copy, and in
`javascript/minipaint_wangp.js`), on top of protocol 4:

```python
PROTOCOL = 5
QUEUE_TRACK = "WANGP_QUEUE_TRACK"; QUEUE_TRACKED = "WANGP_QUEUE_TRACKED"      # in TO_BRIDGE / TO_PARENT
PROMPT_MAX_CHARS = 12000                                                      # was 4000; the envelope ceiling holds it three times over
TRACK_WAITING, TRACK_GENERATING, TRACK_FINISHED, TRACK_UNKNOWN; TRACK_STATES; MAX_TRACKED_REQUESTS = 32
MODEL_TYPE_RE = [A-Za-z0-9][A-Za-z0-9_.:+-]{0,119}; QUEUE_TRACK_TIMEOUT_MS = 10000; QUEUE_CODE_MODEL_CHANGED = "MODEL_CHANGED"
normalize_queue_request: + model_type (optional; REQUEST_INVALID when not one); queue_payload_hash includes it
model_block(raw) -> {type, label, family, architecture}; normalize_queue_result's model uses it
normalize_queue_track(raw) -> {ok, tracked: {request_id: {state, position, queue_depth}}, code, generation_running}   # an unreadable entry is unknown, never finished
```

Protocol 4 had added:

```python
PROTOCOL = 4
QUEUE_STARTED = "started"; QUEUE_STATUSES = (pending, queued, started, refused, expired); QUEUE_POSITIVE = (queued, started)
START_AUTO = "auto"; START_NEVER = "never"; START_MODES; START_UNKNOWN = "unknown"; START_ANSWERS
ROUTE_GENERATE = "generate"; ROUTE_QUEUE = "queue"; ROUTES
normalize_queue_request: start defaults to auto, anything else REQUEST_INVALID; queue_payload_hash includes it
normalize_queue_result:  + route, start, generation_running (True | False | None)
normalize_queue_status:  + queue_depth (int >= 0 | None), route
```

Wire messages are unchanged in shape: `WANGP_QUEUE_REQUEST` carries `start`
in its `queue` payload; `WANGP_QUEUE_RESULT` answers with `route`, `start`
and `generation_running`; `WANGP_QUEUE_STATUS` with `status` (now possibly
`started`), `queue_depth` and `route`. A hello / receivers answer carries
`capabilities.start`, `start_missing` and a live `generation_running`.

## `javascript/minipaint_wangp.js` — the parent's queue calls

```
minipaintWanGP.queue(request)                       one WANGP_QUEUE_REQUEST (start and model_type pass through), answered or timed out
minipaintWanGP.confirmQueue(requestId)              one WANGP_QUEUE_CONFIRM
minipaintWanGP.queueAndConfirm(request, {onAdmitted})  -> {ok, status: started|queued|refused|unconfirmed, request_id, tasks_added, queue_depth, route, start,
                                                          generation_running, applied, inherited, ignored, model, code, message, detail}
minipaintWanGP.trackQueue(requestIds)               one WANGP_QUEUE_TRACK (1..32 ids) -> {ok, tracked: {id: {state, position, queue_depth}}, generation_running} | failure with tracked: {}
minipaintWanGP.capabilities()                       -> {ok, ready, queue, start, track, generation_running, model: {type, label, family, architecture}, inputs}
minipaintWanGP.state().queue / .start / .track / .generation_running
```

`onAdmitted` is called once the bridge has admitted the request - the moment
the overlay is on the form - which is when the outbox is told `sent`.

## `wan2gp_bridge/wan2gp-minipaint-bridge/` — bridge 1.5.0

**The control surface (protocol 6).** `control.py` binds a loopback port Forge kept before
it launched the child and exported, compares the per-launch credential on every request
*before reading the body*, and answers the six operations above. No credential, no port, no
ledger root: no listener. `ledger.py` keeps the durable execution record — written and
flushed **before** the submission, never after, because that order is the only thing that
makes a repeated submission safe against an API with no idempotency key.
`compose.py` reads the settings a job runs at from Wan2GP's process-wide record of the last
committed form per model (no session, no mutation, works when no page has ever been open).
`execution.py` submits into WanGP's **own** queue and asks the one process-wide service to
look, which is what makes "at most one generation, whoever started it" true in both arrival
orders without a new lock or a new flag — see `docs/wangp/SERVER_EXECUTION.md` section 3 for
why the obvious adapter is the thing that causes the hazard.
`compatibility.WAN2GP_EXECUTION_REVISION` pins the Wan2GP revision this was proven against,
beside the element ids, under the same rule.

`OPERATIONS = ("hello", "receivers", "receive", "queue", "confirm", "track")`.
The one event's outputs are the acknowledgement, the receivers, the switch
components, then the queue-only components in
`compatibility.queue_components()` order: `prompt`, `wizard_prompt`,
`client_id`, `add_to_queue_trigger`, `generate_trigger`. `QUEUE_CRITICAL =
(client_id, add_to_queue_trigger, prompt, state)`; `START_CRITICAL =
(generate_trigger,)`. Globals asked for: `get_unique_id`, `get_gen_info`,
`is_generation_in_progress`, `get_base_model_type` (plus the model globals).
`Compatibility.generation_running()` calls the injected function and answers
None for anything that is not one; `model_descriptor` adds `architecture`
(the definition's, or `get_base_model_type(model_type)`); the handshake
carries `capabilities.queue`, `capabilities.start`, `capabilities.track`,
`queue_missing`, `start_missing` and `generation_running`.

Bridge 1.4.0 (protocol 5) adds, on top of the 1.3.0 flow below:

```python
MiniPaintBridge.queue(...):   after the duplicate check, a request carrying model_type is refused with MODEL_CHANGED - nothing written -
                              when receiver_state.read(...).model["type"] is known and differs
MiniPaintBridge.confirm(...): a matching task also calls ledger.remember_admitted(session, request_id)
MiniPaintBridge.track(raw, bridge_session, live) -> ({tracked: {id: {state, position, queue_depth}}, queue_length, generation_running}, {})
    1..MAX_TRACKED_REQUESTS valid ids, else REQUEST_INVALID; _require_queue (BRIDGE_SESSION_MISMATCH for another page's session)
    per id: admission.track_state(gen, id) -> generating (head of a running loop) | waiting (with position), and remember_admitted;
            else ledger.was_admitted -> finished; else unknown. Never writes.
admission.Ledger.remember_admitted / was_admitted     # per session, TRACKED_ADMISSION_SECONDS (a day), MAX_TRACKED_ADMISSIONS (1024); outlives the admission records
admission.track_state(gen, id); admission.queue_length(gen)
bridge_js: queueTrack -> {op: "track", queue: {request_ids, bridge_session}}, answered as queueTracked; queueProblem refuses a model_type that is not one
plugin_info.json: 1.4.0, protocol 5, capability "track"
```

```python
MiniPaintBridge.queue(raw, bridge_session, live) -> (ack, writes)    # section 14, then the start decision:
    normalize -> session/components -> duplicate / REQUEST_ID_CONFLICT -> owner busy (QUEUE_BUSY) or expired (restored first)
    -> every handoff loaded -> per image field: not offered -> ignored; else a replacement list + the switch a send makes
    -> prompt into wizard_prompt when the wizard is on, else prompt -> client_id = request_id
    -> _start_route(start): never -> queue; start_missing or flag None -> queue, "unknown"; flag True -> queue; flag False -> generate
    -> writes generate_trigger or add_to_queue_trigger = get_unique_id(); the record keeps route, start_answer, generation_running
MiniPaintBridge.confirm(raw, bridge_session, live) -> (answer, writes)
    a task carrying the request: started when route == generate and admission.task_position(gen, id) == 0 and admission.generating(gen); else queued
    queue_depth = task_position; the positive status is sticky (seen_status)
    refused on admission.refusal_evidence; expired to ADMISSION_UNCONFIRMED; a terminal state runs compare-before-restore
```

`admission.py` adds `route`, `start_mode`, `start_answer`, `generation_running`,
`queue_depth`, `seen_status` to `PendingAdmission`, `task_position(gen, id)`
and `generating(gen)` (`gen["in_progress"]`), beside the loose gallery
signatures of 1.2.0. `bridge_js.py`'s `queueProblem` refuses a `start` that
is not a mode; `plugin_info.json` said 1.3.0, protocol 4, capability `start`.

## The tab's own routes — everything that used to need Gradio

Nine doors, all under `/minipaint-clipboard/`, all gated by the same
`_signed_in` the picture route uses, all answering `Cache-Control: no-store`
and their own `status` sentence for the status line (the two byte-serving
ones answer bytes and a revalidated cache header instead). They exist because every
one of this tab's events was a request with a response and none was ever a
push: what made them fragile was the transport, not the interaction.

    GET  /minipaint-clipboard/library?sort&refresh
      -> {ok, revision: "<epoch>:<n>", configured, sort, total, left_out,
          reason: ""|"empty"|"unconfigured", status,
          items: [[id, name, bytes, v, w, h], ...]}

`routes.library_listing(sort, refresh)` is the whole of it; the route is a
signed-in wrapper, and not `async`, because `refresh=1` reads the folder again
first and hashes what it has not seen. **The whole storage folder in one
answer, not a page of it**, at the user's word ("i prefer the way archive
loads, which is not pages") - the archive listing's shape, its
`[key, name, bytes, version]` in the same first four places, so the browser
draws both with one renderer. The order is `store.assets(sort)`'s, the
complete ordered list the store already keeps, not a second ordering to keep
in step. An unknown sort falls back to the stored one. Past
`archives.LISTING_LIMIT` (100 000) the listing stops and `left_out` and the
status say how many it left out. The paged form (`page`, `size`, `selected`,
`selected_page`) and the full-screen view's `every=1` form are gone: the
browser finds a selection and steps through the folder in the listing it
holds, and nothing outside the tab's own bundle asked for either.

`revision` is the **library's own** generation (`Store.revision()`), not
`events.revision()`: job, enhancement, runtime and WanGP events move that one
constantly while the library sits still. `v` is `<mtime_ns>-<size_bytes>` —
the same identity both thumbnail caches are keyed by.

    POST /minipaint-clipboard/settings   {sort?, thumbnail?, intercept_target?, intercept?, auto_roles?}
      -> {ok, status, sort, thumbnail, intercept_target, intercept, auto_roles, menu: {...}}

`intercept_target` is `minipaint` | `clipboard` | `wangp` (`config.INTERCEPT_*`).
The legacy boolean `intercept` is still taken (true is `clipboard`, false is
`minipaint`) and still answered (true exactly when the target is `clipboard`),
so a page loaded before the destinations existed keeps working. `menu` is
`routes.menu_facts(current)`: the current destination and the labels the
menu's *Intercept Options ›* section draws from, and `auto_roles` with
`autos` (each role and its label), which *Auto Options ›* draws from; the tab's
own `menu_state` adds `intercept_bundle`, the URL the page fetches the popup
bundle from on the first press that needs it.

`auto_roles` is where Auto puts a picture: some of `first_frame`,
`last_frame`, `reference` (`config.AUTO_ROLES`, the popup's role ids), kept in
that order, `["first_frame", "reference"]` until changed
(`config.DEFAULT_AUTO_ROLES`). The menu sends the whole list it means after a
press - never a toggle - so a press that arrives twice lands once. A list that
leaves no role, or names none Auto knows, is refused: the answer says
`routes.AUTO_NONE_SENTENCE` and carries the roles as they were. A document
naming no role reads as the default (`config.auto_roles_of`).

    GET  /minipaint-clipboard/queue?page=<page id>
    POST /minipaint-clipboard/queue      {action: add|auto|cancel|retry|adopt|dismiss|cancel_all, ...}
      -> {ok, jobs: [...], history: [...], status, queue_button: {label, enabled}, instruction?}

`auto` is the toolbar's Auto (`ClipboardTab.auto_queue`): Add to Queue's
`prompt`, `enhance`, `model` and `settings_flush`, plus `picture` - the
selected picture, a library id or an archive reference - and `inputs`, what
the live WanGP page said it reads (the public API's `capabilities().inputs`).
A press refused before anything is stored answers without `jobs`, as `add`'s
does, and with `code` where there is one.

The action list here and the verbs `outbox_view` puts on a card are one thing
in two places, and `tests/test_clipboard_ui.py` holds them together as a
property rather than a second list: a button drawn on a card that this route
answers with "not a queue action" looks, from the tab, exactly like a press
that did nothing.

    GET  /minipaint-clipboard/enhance-settings?variant&mode
    POST /minipaint-clipboard/enhance-settings  {action: describe|toggle, ...}
      describe {model?, variant?, mode?, fallback?, draft?}
        -> {ok, enabled, keeps_instructions, availability: {state, text}, variant, mode}
      toggle {enabled} -> {ok, enabled, status}
      override / restore -> 409 {ok: false, code: REQUEST_INVALID, message: routes.MOVED_MESSAGE}

The system prompt editor is **ModelSwitchRefiner's** since 2026-11-24
(`mcSheet.systemPrompt`, its `javascript/mc_sheet.js`; its docs/21 §6.1): the
instructions are its writers', kept and edited there, and every request that
brings none runs under them. This route's part is what only this extension
knows: `describe` (`routes.editor_answer`) is the answer to the editor's
`choose({fallback})` as it opens from this extension's doors - the Clipboard
tab's button, and the Send to WanGP prompt editor, which stacks it. It chooses
the set: a `variant` the caller names, else the one the `model` is written
under (`enhance.editor_choice`), else the `fallback` (the set the editor last
showed); and the mode: a `mode` named, else - for the Clipboard tab's door,
which says `draft` - whether the composer holds a picture that set's writer
reads (`ui.draft_has_picture_for`), else without one; with `enabled`, where
the switch stands, which the editor draws as the opener's `toggle`. `toggle`
is that switch's write. A page from before 2026-11-24 that asks to `override`
or `restore` is told where the instructions are now.

**The overrides this extension kept** (`clipboard-enhance.json`'s
`overrides`, written by its own editor until 2026-11-24) are handed to
ModelSwitchRefiner once - `enhance.hand_over()`, at Forge's start
(`executor.recover`) and before a press is enhanced - through
`mc_llm_api.adopt_instructions(sets, origin="minipaint-clipboard")`, which
keeps an edit made there first; the file then keeps them only as the record
of the move (`handed_over: {at, adopted, kept, refused, sets}`). A press sends
no `system_prompt` to a ModelSwitchRefiner whose `capabilities()` says
`keeps_instructions` (and has `instructions()`), and reads whether the set it
runs under is the user's from `instructions()` (`system_override` on the job);
to an older one the file's override is sent, as it always was, and can no
longer be edited from here.

**The pop-over, `window.mcSheet`** (ModelSwitchRefiner's, loaded by Forge on
every page of a WebUI with that extension), as this extension uses it:

    mcSheet.prompt({name: "wangp-prompt", title, subtitle, text, placeholder, prewritten,
                    done(text, {prewritten, changed}), cancel(),
                    enhance: {plan(), start(text), status(id), cancel(id)}, systemPrompt(plan)})
    mcSheet.systemPrompt({name: "system-prompt", choose({fallback}) -> {variant, mode, on},
                          toggle: {label, title, on, set(flag) -> {ok, on, status, message}}})
    a sheet: close(reason), spec.closed(reason); mcSheet.top(), isOpen(), closeAll()

The Enhance callbacks post the intercept route's `enhance_*` actions below;
`plan()`'s answer is handed back to `systemPrompt(plan)` (its `prompt_set` and
`mode` are the set). Without `mcSheet` the popup types its prompt in place
(`typeInPlace`) and the Clipboard tab's button says the system prompts are
ModelSwitchRefiner's to edit. This extension's browser checks carry a stand-in
of exactly this (`SHEET_STAND_IN_JS`, `tests/browser_clipboard.py`);
ModelSwitchRefiner's `tests/test_sheet_layout.py` drives the real one with
callbacks in this shape: a change of either side is made on both.

    POST /minipaint-clipboard/intercept  {action: describe|submit|cancel|draft|history|history_load|history_delete|history_pin|
                                                  enhance_plan|enhance_start|enhance_status|enhance_cancel,
                                          handoff?, prompt?, roles?, inherit?, enhance?, page?, model?, inputs?, id?, pinned?, auto?,
                                          prewritten?, typed?, llm_id?}
      -> {ok, ...} per action; a refusal is {ok: false, code, message} with 409 for WANGP_NOT_RUNNING, QUEUE_BUSY
         and INTERCEPT_IMAGE_EXPIRED (the world said no) and 400 for everything else (the caller did)
    GET  /minipaint-clipboard/intercept/image/{token}
      -> the frozen picture, at most PREVIEW_SIDE (160) px a side, no-store; 404 once it is gone

The Send to WanGP popup's one door, `routes.intercept_action(body) ->
(answer, status)` as a function. `describe` is what the popup draws itself
from: the frozen picture's token, tab and size, the shared prompt and enhance
switch, `capabilities` (the roles the page's model reads and the default),
the WanGP status, the Generate button's view and the history. `submit` is
Generate: `intercept.submit()` below, which is the composer's own request
path with the token in the ticked roles. `cancel` lets the picture go;
`draft` keeps a prompt edited in the popup shared with the composer when the
popup closes without generating; the `history_*` verbs are the list's own
buttons. `model` and `inputs` are what the page's WanGP bridge reports, passed
through so the server can reconcile roles without a call into the child.

The `enhance_*` verbs are the popup's prompt editor's Enhance (2026-11-23):
`enhance_plan` says, before anything starts, which writer and which of the six
instruction sets a press with these roles and Inherit would run under and
which picture it would describe (`{variant, variant_label, prompt_set, mode,
described, left_out, roles, model, available, availability}`); `enhance_start`
asks the writer now, for the request Generate would build, and answers with
its `llm_id` - no job is stored; `enhance_status` reads that id back (`{state,
stage, position, elapsed, image_used, prompt (done only), message}`), each
read answered at once; `enhance_cancel` stops it. Only ids started here are
read or stopped. A `submit` with `prewritten: true` is a prompt the editor's
Enhance wrote and the user took: it is never enhanced again whatever `enhance`
says, the switch is left alone, `typed` is what the History keeps, and the
history entry says `prewritten`.

    GET  /minipaint-clipboard/outputs?page&size
      -> {ok, total, page, pages, size, reason: ""|"empty"|"unconfigured", status,
          items: [{id, name, kind: "video"|"image", size, at, exact, source, prompt, written, model, recipe, url, v}]}
         prompt: as typed; written: what an enhancement wrote from it ("" when none); model: the model's label;
         recipe: the output's own id when Load can restore something (its kept recipe, else its Queue Send History
         record), "" when neither; v: "<mtime ms>-<size>", the version the poster's address carries
    GET  /minipaint-clipboard/outputs?all=1      (the gallery's: every output in one answer, off the event loop)
      -> {ok, whole: true, posters: "pyav+ffmpeg+opencv" (the readers here, in order; "" for none), total, truncated,
          reason, status, prefix: "/minipaint-clipboard/output/",
          items: [{id, name, kind, size, at, v, source, exact?, prompt?, written?, model?, recipe?}]}
         newest first; an item leaves out what it does not have (a folder video: no exact, prompt, written, model
         or recipe); an item's file is prefix + id and its poster prefix + id + "/poster?r=first&v=" + v; past
         OUTPUTS_WHOLE_LIMIT (100000) the answer stops and truncated says how many it left out
    GET  /minipaint-clipboard/output/{file_id}/poster?r=first&v=<version>   (a plain def: it may decode a video)
      -> the video's FIRST frame, read on the server by the first of PyAV, ffmpeg (WanGP's imageio-ffmpeg binary in
         its environment, else Forge's, else the PATH's) and OpenCV that can, at most POSTER_SIDE (480) on its
         longest side, as image/webp (image/png where WebP cannot be written); a picture output made small. The
         page never fetches a video to draw a poster. r names what a poster is a frame of, so a
         browser's copy of a poster made to another recipe (the frame at one second, before 2026-11-04) is
         never answered for it; the server reads no r.
         X-Minipaint-Duration: the clip's length in seconds, when known. Cache-Control immutable only when v is
         the file's current version, else REVALIDATED_CACHE. 404 CLIPBOARD_ASSET_UNKNOWN for an id that is no
         output; 422 OUTPUT_POSTER_UNREADABLE for a file that gave no frame (not tried again for 10 minutes at
         that version); 501 OUTPUT_POSTER_UNAVAILABLE when this process has no reader at all. Either marks the
         tile; the page fetches no video instead - the page then offers no Load
    GET  /minipaint-clipboard/prompts
      -> {ok, entries: prompts.view(), max: 10}
    POST /minipaint-clipboard/prompts   {action: "load", id}
      -> {ok, prompt, status}: the draft's prompt is now `prompt`, nothing else in the draft moved, nothing queued;
         404 {ok: false, code: REQUEST_INVALID, message, entries, max} for a prompt no longer in the list; 400 for any other action
    GET  /minipaint-clipboard/output/{file_id}     (also HEAD)
      -> the bytes, or 206 + Content-Range for a Range request
    POST /minipaint-clipboard/output/{file_id}/settings   (a plain def: it writes a file)
      -> {ok, handoff_id}: a reference note naming that output for the bridge's settings load (bridge 1.17.0);
         404 CLIPBOARD_ASSET_UNKNOWN for an id that is no output, 409 OUTPUT_NO_SETTINGS for a file WanGP reads no
         settings from (not in protocol.SETTINGS_FILE_SUFFIXES), 500 INTERNAL_ERROR if the note could not be written
    POST /minipaint-clipboard/output/{file_id}/delete   {delete: true}, as application/json   (the removal in the threadpool)
      -> {ok, id, message}: the file deleted from disk (outputs.delete) - its ledger line, the folder listing's and its
         posters with it; 404 CLIPBOARD_ASSET_UNKNOWN for an id that is no output (or a link), 409 OUTPUT_IN_USE for a
         file another program holds open, 409 OUTPUT_NOT_DELETABLE for one that is not a video or a picture or would not
         go; 415 for a body that is not JSON (a form can send text/plain without a preflight), 400 for one that does not
         say {delete: true}, 403 for an Origin that is not this Forge's (proxy.origin_allowed). No answer names a file.

`Accept-Ranges: bytes` is on every answer and **206 is the point of the
route**: a `<video>` served without ranges plays but cannot seek, so the
scrub bar does nothing. One range per request, up to `RANGE_CHUNK`; a header
asking for anything else is answered whole, which is always a correct answer
to a range request. `exact` says whether WanGP named the file or this tab
matched it to the request by when it was written, and the gallery says so on
screen - a match is never presented as a fact.

    POST /minipaint-clipboard/send       (as before)

`GET /image/<id>?thumb=1&v=<version>` answers
`private, max-age=31536000, immutable` when `v` is the asset's **current
canonical** version — read from the file, not from the index — and
`private, max-age=3600` for anything else. An unversioned or falsely versioned
URL must never be blessed immutable.

## `minipaint_neo/clipboard/targets.py` — which WanGP models it sends to, and when

```python
TARGET_FL2VA = "fl2va"; TARGET_REF2VA = "ref2va"; TARGET_LTX23 = "ltx23"; TARGET_LTX25 = "ltx25"; TARGETS; LABELS; SUPPORTED_SENTENCE
FIELDS = {fl2va: (start, end, references), ref2va: (start, end, references), ltx23: (start, end), ltx25: (start, end)}
                                                                        # what each is SENT; LTX 2.3 and 2.5 never a reference
LTX23_ARCHITECTURE = "ltx2_22B"; LTX25_ARCHITECTURE = "ltx2_25_22B"; LTX_PIPELINE = "distilled" (LTX23_PIPELINE, the same word)
LTX_ARCHITECTURES = {ltx2_22B: ltx23, ltx2_25_22B: ltx25}               # WanGP's own keys: architecture (matched whole), ltx2_pipeline
CHECK_TTL = 10.0; FAILURE_TTL = 3.0                                     # a screen's read is cached; the press never reads the cache
def classify(model, facts=None) -> target | ""      # MiniMax the enhancer's way less a TTS model; LTX 2.3 and 2.5 by architecture and the
                                                    # definition's pipeline (facts), else "distilled" in its names. 2.3 and 2.5 Dev, 2.0,
                                                    # EditAnything, MSR (ltx2_22B_msr, ltx2_25_22B_msr): ""
def fields_for(target) -> (field, ...); def narrow(request, target) -> [field removed]
def readiness(model=None, *, fresh=False) -> {ready, code, message, target, target_label, model, fields, checked, missing_count, supported}
    # never raises. WANGP_NOT_RUNNING (the bridge not asked) -> TARGET_UNKNOWN (no model from the page, none in WanGP's last hello)
    # -> TARGET_CHECK_UNAVAILABLE (control.model refused or silent: a bridge older than 1.13.0, or not answering) -> TARGET_UNSUPPORTED
    # (named, with the four) -> TARGET_NOT_DEFINED -> TARGET_NOT_DOWNLOADED (with the count) -> ready. A check the bridge could not
    # finish ("checked" False) is ready with "Its files could not be checked." - never read as a missing file.
def require_ready(model=None) -> view               # fresh; raises IntegrationError(code, ..., readiness=view)
def use_readiness(fn | None); def always_ready(model, fresh) -> view; def reset_for_tests(); def forget()
    # seams: every suite runs under always_ready - the gate as it was before (a page-run job refused while WanGP is stopped,
    # nothing else) - which outbox.reset_for_tests installs; use_readiness(None) is the real decision.
```

The block is drawn by the browser from this answer: the composer writes
`data-wangp-ready` ("1" only when ready), `data-wangp-target` and
`data-wangp-references` ("1" or "0" from the answer's `fields`, for a known
target; "" otherwise) on `#minipaint_clipboard_root`, and `style.css` hides the
WanGP line, the cards, the prompt, History, `sp_open`, Add to Queue, +First /
+Last / +Ref and Auto until it is "1" (and the reference card and +Ref while
`data-wangp-references` is "0" - LTX 2.3 and 2.5 - so no rule names a model), showing `#minipaint_clipboard_blocked`
(`ui.BLOCKED_HTML`: one quiet line and Check again) instead. The popup puts
`minipaint-intercept-is-blocked` on its root from `describe().readiness`.

## `minipaint_neo/clipboard/` — the tab

```python
# __init__.py / config.py / history.py: as in 1.2.0 (the folder, the intercept, the draft and history), plus the destination:
# config: INTERCEPT_MINIPAINT | INTERCEPT_CLIPBOARD | INTERCEPT_WANGP; INTERCEPT_TARGETS; INTERCEPT_LABELS; DEFAULT_INTERCEPT_TARGET = minipaint
#         DEFAULT_INTERCEPT_INHERIT = False (since 2026-11-23); intercept_target_of(value, legacy=None) -> target
#         INTERCEPT_INHERIT_RULE = 2: clipboard.json's intercept_inherit is read only beside intercept_inherit_rule == 2 (else off, once)
#         Config.intercept_target; Config.intercept_inherit; Config.intercept (bool: == clipboard; setting it maps to a target)
#         clipboard.json carries intercept_target and the legacy intercept bool side by side; a document with only the bool is migrated on read
# __init__: intercept_target() -> target (never raises: minipaint when unreadable); intercept_enabled() -> target == clipboard
# config: AUTO_FIRST | AUTO_LAST | AUTO_REFERENCE = first_frame | last_frame | reference; AUTO_ROLES (== intercept.ROLE_IDS); AUTO_ROLE_LABELS
#         DEFAULT_AUTO_ROLES = (first_frame, reference); Config.auto_roles (never empty); auto_roles_of(value) -> roles (the default for none);
#         auto_roles_text(roles) -> "First Frame and Reference"

# intercept.py: Send to WanGP from the gallery - the popup's server half. No model family is named anywhere in it.
POPUP_PREFIX = "wangp:"; ROLES = ((first_frame, "First frame", "start"), (last_frame, "Last frame", "end"), (reference, "Reference", "references"))
ROLE_IDS; ROLE_LABELS; ROLE_FIELDS; FIELD_ROLES; FIELD_SLOTS               # role id <-> request field <-> composer card; the enhancer's slot ids reused as generic role ids
HISTORY_NAME = "clipboard-intercept-history.json"; HISTORY_SCHEMA = 1; MAX_UNPINNED = 100; MAX_PINNED = 500; PREVIEW_SIDE = 160
STATUS_OFF | STATUS_IDLE | STATUS_BUSY | STATUS_RUNNING | STATUS_UNKNOWN
def handoff_text(token, width, height, tab="") -> "wangp:<token>:<w>x<h>:<tab>"; def parse_handoff(text) -> {token, width, height, tab} | None
def stage(image, tab="") -> handoff                                          # interop.stage_image(): the staging folder, swept by age; never the library, never the index
def staged_exists(token) -> bool; def discard(token) -> bool; def preview(token, side=PREVIEW_SIDE) -> (bytes, mime)
def capabilities(model=None, inputs=None) -> {roles: [{id, label, ...}], default_roles, ...}   # from the page's inputs, else enhance's mapping for the model; one default;
                                                                             # never a role whose field targets.FIELDS does not send the model (no Reference for LTX 2.3)
def reconcile_roles(wanted, caps) -> (kept, dropped)                         # the defaults only when nothing valid remains
def auto_roles(caps, chosen=None) -> (kept, dropped)                         # Auto Options' roles (or chosen) against caps["roles"]; NOTHING stands in for a dropped one
def auto_refusal(dropped, caps) -> str                                       # "Auto sends the picture as Reference, and <model> reads none of them. Nothing was queued."
def wangp_status() -> {state, running, generating, text}                     # outbox.wangp_running() and control.last_hello(): never a fresh call into the child
def generate_button(ready=None) -> {label, enabled, reason}                 # ClipboardTab._queue_button_view(): one rule for the popup's button and the composer's;
                                                                             # never a button while `ready` (targets.readiness) says not ready, its message the reason
def load_history() -> [entry] (pinned first, newest first); add_history(entry); delete_history(id) -> bool; pin_history(id, pinned) -> entry | None
def get_history(id) -> entry | None; trim(entries) -> entries                # MAX_UNPINNED oldest-out, MAX_PINNED likewise; pinned never make room for unpinned
def history_view(model=None, inputs=None) -> [row]; def recipe(entry_id, model=None, inputs=None) -> {prompt, roles, dropped_roles, inherit, enhance, ...}
def build_request(prompt, roles, token, inherit) -> request                  # history.public_request(draft) with the staged token in every ticked role; inherit=False leaves the composer's cards out
def describe(handoff, model=None, inputs=None, fresh=False) -> dict           # + readiness: targets.readiness(model, fresh) - the popup is drawn blocked from it
def save_prompt(prompt) -> dict; def cancel(handoff) -> dict
def submit(handoff, prompt, roles, inherit, enhance_wanted, page, model=None, inputs=None, settings_flush="", auto=False,
           prewritten=False, typed=None)
    -> {ok, instruction, status, notes, settings, roles, dropped_roles, auto, history}
                                                                             # prewritten: the editor's Enhance wrote the prompt - never enhanced again,
                                                                             # the switch left alone, typed into the History (outbox.submit(typed_prompt=))
                                                                             # inherit: the composer's cards fill the roles not ticked only when it is True;
                                                                             # False or absent sends the picture in the ticked roles and nothing else (2026-11-23)
                                                                             # auto: the same press, the picture in the ticked roles (reconcile_roles, as Generate);
                                                                             # auto_roles and auto_refusal are the Clipboard tab's Auto's alone (2026-11-23)
                                                                             # saves the prompt to the draft, repairs the enhance switch, outbox.submit(..., ORIGIN_GALLERY, ...), records the recipe;
                                                                             # a job the server runs adopts the token at admission, so the popup's cancel afterwards is a no-op;
                                                                             # a refusal by the readiness gate answers {ok: false, code, message, notes, readiness}
def enhance_plan(handoff, prompt, roles, inherit, model=None, inputs=None) -> dict     # what Enhance would do; starts nothing
def enhance_start(handoff, prompt, roles, inherit, model=None, inputs=None) -> dict    # enhance.submit() for Generate's request; {llm_id, ...}
def enhance_status(llm_id) -> dict; def enhance_cancel(llm_id) -> dict                # ids started here only (PREVIEW_KEPT 32, PREVIEW_TTL_SECONDS 3600)

# store.py
THUMBNAIL_CACHE_SIZE = 512; THUMBNAIL_DIR_NAME = "clipboard-thumbnails"; THUMBNAIL_DISK_BUDGET = 64 MiB; THUMBNAIL_NAME_RE
def version_of(asset) -> "<mtime_ns>-<size_bytes>"                                  # what a thumbnail URL carries
class Store:
    revision() -> "<epoch>:<n>"; moved(total=None) -> revision                       # publishes events.LIBRARY
    canonical_version(asset_id) -> str                                               # from the file, for the cache header
    thumbnail_dir(); sweep_thumbnails(budget=THUMBNAIL_DISK_BUDGET) -> {ok, kept, removed, bytes}
# import_bytes / import_image / rename / delete / set_root / a refresh that found a difference all call moved()

# routes.py
LIBRARY_ROUTE; SETTINGS_ROUTE; QUEUE_ROUTE; READINESS_ROUTE; ENHANCE_SETTINGS_ROUTE; OUTPUTS_ROUTE; OUTPUT_FILE_ROUTE; PAGE_SIZE = 60; PAGE_SIZE_MIN = 10; PAGE_SIZE_MAX = 250   # the page sizes are View Outputs' now
# READINESS_ROUTE = /minipaint-clipboard/readiness: POST {model, fresh} -> {ok: true, readiness: targets.readiness(...)} - a blocked answer is an answer.
# The queue route's add and auto, the readiness route and every intercept action run on the thread pool: each may ask the WanGP bridge, over a socket.
IMMUTABLE_CACHE; REVALIDATED_CACHE; RANGE_CHUNK = 4 MiB
def library_listing(sort="", refresh=False) -> dict; def apply_settings(changes) -> dict    # the whole storage folder, [id, name, bytes, v, w, h] each
AUTO_NONE_SENTENCE; def auto_sentence(roles) -> "Auto now sends the picture as First Frame and Reference."
def outputs_page(page=0, size=PAGE_SIZE, whole=False) -> dict                         # the gallery; syncs the ledger first; prompt, written and model from each
                                                                                      # entry's recipe, else joined on from its Queue Send History record;
                                                                                      # whole: every output, compact (OUTPUTS_WHOLE_LIMIT)
OUTPUT_POSTER_ROUTE = OUTPUT_FILE_ROUTE + "/poster"                                     # _output_poster, a plain def
def prompts_action(method, body) -> (answer, status)                                  # History's route as a function: GET the list; POST {action: "load", id}
def output_url(file_id) -> str; def _byte_range(header, size) -> (start, end) | None  # single-range only; anything else is answered whole
def clamp_size(value) -> int; def page_of(value, pages) -> int                        # zero-based; the pager shows page + 1
def image_url(asset_id, thumb=True, version="")

# outputs.py: the durable ledger behind View Outputs - one entry per request that reached WanGP
VIDEO_SUFFIXES (.mp4 .webm .mkv .mov .m4v); IMAGE_SUFFIXES (.png .jpg .jpeg .webp .gif)   # a GIF is an image: a <video> renders nothing from one
MAX_ENTRIES = 2000; CLOSE_GRACE_SECONDS = 180; CLAIM_MAX_SECONDS = 24h; MAX_SCANNED = 5000; SCHEMA = 1
def folder() -> Path | None                                                           # the outputs_folder setting, else <wangp root>/outputs; absent is not an error
def remember(job_id, paths, request_id="", model="", recipe=None) -> entry            # the EXACT half: WanGP named these. Called from executor while the job still holds them,
                                                                                      # with the job's recipe; an entry that has a recipe keeps it
def sync()                                                                            # the PULL half: open a claim per admitted request, close the ones whose jobs are done or gone,
                                                                                      # and give every entry without a recipe its job's, while the job is still in the queue
def files(refresh=True) -> [{id, name, kind, size, at, job_id, request_id, exact, model, recipe}]   # newest first; a file that has left the disk is dropped
def entry_for_file(file_id) -> {job_id, request_id, model, recipe} | None             # facts about the request behind an output; never its path
def gallery(refresh=True) -> [files()' items + {source: "request"}, and {id: "wf"+16 hex, ..., source: "folder"}]
                                                                                      # what View Outputs lists: the ledger's files and every other video under the folder,
                                                                                      # each once, newest first; a walk stops at FOLDER_SCAN_MAX files; a link is not listed
def path_of(file_id) -> Path | None                                                   # the only place an id becomes a path
def delete(file_id) -> {id}                                                           # View Outputs' Delete: the file removed from disk, only a regular file
                                                                                      # (no link) that is a video or a picture; its ledger line goes (the entry stays,
                                                                                      # for the job's other files and its recipe), the folder listing's and its posters
                                                                                      # (posters().forget_output) with it. IntegrationError CLIPBOARD_ASSET_UNKNOWN,
                                                                                      # OUTPUT_IN_USE (PermissionError: held open on Windows), OUTPUT_NOT_DELETABLE
# files() and gallery() items also carry mtime, the file's own time, which its version is made of

# posters.py: View Outputs' posters - each video's first frame - made once and kept three times
POSTER_SIDE = 480; POSTER_AT_SECONDS = 0.0 (the first frame); POSTER_DIR_NAME = "clipboard-output-first-frames"
FORMER_DIR_NAMES = ("clipboard-output-posters",)   # the one-second posters' folder, removed the first time; POSTER_DISK_BUDGET = 512 MiB
MAKING_AT_ONCE = 4; FFMPEG_SECONDS = 20; FAILED_SECONDS = 600
def version_of(stat) -> "<mtime ms>-<size>"                                            # the version a poster URL carries
def decoders() -> ["pyav", "ffmpeg", "opencv"]                                        # the readers here, each file tried in this order; asked once
def decoder() -> "pyav+ffmpeg+opencv" | ""                                            # the same, as one word for the listing and the journal
def ffmpeg_program() -> str                                                           # WanGP's imageio-ffmpeg binary (runtime.prefix), Forge's, the PATH's, or ""
posters().poster(file_id, path, stat, side=POSTER_SIDE) -> (bytes, mime, duration_seconds)
                                                                                      # memory, then disk (<id>-<mtime_ns>-<size>-<side>-<duration ms>.webp),
                                                                                      # then a decode; one maker per poster; raises OUTPUT_POSTER_UNAVAILABLE / _UNREADABLE
posters().sweep(budget) -> {ok, kept, removed, bytes}; reset_for_tests(name=None, ffmpeg=None)   # name "" is no reader; "pyav+ffmpeg" those, in order
def forget_all() -> int; def use_clock(clock); def reset_for_tests()
# An entry: {entry_id, job_id, request_id, opened_at, closed_at, floor, exact, model, recipe | None, files: [{file_id, path, name, size, at}]}
# recipe (history.recipe_of_job): {prompt (as typed), written (an enhancement's, or ""), first_asset_id, last_asset_id, reference_asset_ids,
#                                  transient: [fields whose picture was not a library picture], model_type, model_label, origin}
# floor = the newest file already in the folder when the claim opened. A window claims
# what is strictly newer than that, never what it found - which beats "after the request"
# on a folder full of copied, restored or touched files whose times nobody can vouch for.

# history.py: a record also carries enhanced (bool) and enhanced_prompt (the written prompt; the typed one stays the recipe); make_record(draft, result, enhanced_prompt="")
#   recipe_of_job(job) -> recipe | None        # the typed prompt (an enhancement's prompt_original), the written one, library ids, transient fields, the model
#   normalize_recipe(raw) -> recipe | None; draft_from_recipe(recipe, available) -> (draft, missing: ["first"|"last"|"reference"])
#                                              # inherit what was inherited; a deleted picture, or one never in the library, leaves its slot on Use WanGP

# prompts.py: History - the last ten prompts sent from here, as typed (clipboard-prompts.json, {"schema": 1, "prompts": [entry]})
MAX_PROMPTS = 10; SCHEMA = 1; ORIGIN_LABELS = {clipboard: "", gallery: "from the gallery"}
def remember(prompt, *, model=None, target="", enhanced=False, origin="clipboard") -> entry | None   # protocol.clean_prompt'd; no text, no entry;
                                                                                      # the same words already listed move to the top rather than twice
def entries() -> [entry]; def get(id) -> entry | None; def view() -> [{id, at, when, prompt, model, target, target_label, enhanced, origin}]
def load(id) -> str | None                     # the words into the draft's prompt_override and nothing else; None when it has left the list
def reset_for_tests()
# An entry: {id (16 hex), at (ISO, UTC), prompt, model: {type, label, family, architecture}, target (in targets.TARGETS or ""), enhanced, origin}

# ui.py
PREFIX = "minipaint_clipboard"; SLOTS = (("first", "First Frame", "start"), ("last", "Last Frame", "end"), ("ref", "Reference", "references"))
QUEUE_BUTTON_LABEL = "Add to Queue"; QUEUE_BUTTON_BLOCKED = "WanGP is not running"; OUTBOX_LABELS (+ Enhancing); ENHANCE_LABELS; WANGP_LABELS; NO_PAGE = "00000000"; OUTBOX_SHOWN = 40
SP_VARIANT_CHOICES; SP_MODE_CHOICES; QUEUE_JS (prompt, switch -> addToQueue); AUTO_JS (prompt, switch -> autoQueue); CANCEL_ALL_JS; MENU_STATE_JS; OPEN_PROMPT_EDITOR_JS (passes its inputs through); CLOSE_PROMPT_EDITOR_JS
SORT_MENU_JS; SEND_MENU_JS (the toolbar's two flyouts); OPEN_OUTPUTS_JS; OPEN_PROMPT_HISTORY_JS (History, browser-only); GRID_MOUNT = ""; LIST_MOUNT = ""
def card_html(slot, label, field, assets, missing=False)                              # the one server-rendered section left; see the V2 list
def outbox_view(jobs, page) -> [dict]; def history_view(records, asset_of) -> [dict]   # content, not nodes: the browser draws it
def job_sentence(job) -> str; def enhance_sentence(job) -> str; def wangp_sentence(job) -> str; def enhance_line_html(availability, enabled) -> str
def job_is_over(job) -> bool     # what the queue stops LISTING: COMPLETED, a browser job whose task left WanGP's queue, or a dismissed one. Never what it stops storing
class ClipboardTab:
    refresh; sort_request; thumbnail_changed; set_intercept(target); toggle_intercept   # every refresh output ends with the button's state; the menu writes the target into the hidden intercept box
                                                                                      # sort_changed is gone with the dropdown: one verb, one write path
    assign(slot, selected); slot_action("clear:<slot>" | "assign:<slot>:<id>"); slot_upload(slot, file, selected); upload(files, selected); pasted(path, selected)
    prompt_changed(prompt)
    toggle_enhance(flag, model) -> enhance line; model_changed(model) -> enhance line
    system_prompt_selected(variant, mode) -> (box, state); apply_override(variant, mode, text) -> (box, state, status); restore_default(variant, mode) -> (box, state, status)
    open_prompt_editor(model, variant, mode) -> (variant, mode, box, state)            # the full-window editor's one backend half: pick the pair a press would use, then read it
    _draft_has_picture_for(variant) -> bool                                            # a picture that variant's model reads (enhance.SLOTS_FOR), resolved through the library exactly as a press does
    cancel_all(page) -> {ok, cancelled, jobs, status}                                   # outbox.cancel_all()
    add_to_queue(prompt, page, model=None, enhance_wanted=None, settings_flush="") -> {ok, instruction {nonce, job_id, executor, state} | None, status, settings, jobs, queue_button}
                                                                                      # settings: outbox.settings_view(job); its warning is also the status line's first note
    auto_queue(picture, prompt, page, model=None, inputs=None, enhance_wanted=None, settings_flush="") -> the same shape (+ code on a refusal)
                                                                                      # Add to Queue with the picture laid over the draft in intercept.auto_roles(...);
                                                                                      # the draft's cards are not changed; an archive picture is adopted first
    queue_answer(page) -> {ok, page, jobs, history, status, queue_button, running}      # records history for unrecorded positive Clipboard jobs, once
    outbox_action("cancel|retry|adopt|dismiss:<job>:<page>", page) -> {ok, jobs, status, queue_button?}
    show_history() -> gr.update(visible=True); history_action("load:<id>" | "delete:<id>" | "output:<file id>", prompt) -> (prompt, *cards, status)
                                                                                      # output: View Outputs' Load - the output's recipe, else its Queue Send History record
    _queue_button_view(running=None) -> {label, enabled}                                # the same decision as _queue_button, as facts
    send("<target>:<asset id>:<nonce>", selected)          # minipaint | img2img | inpaint | extras | stitch_*
    choose_folder(text, create); open_folder; open_rename; rename; open_delete; delete
    _queue_button(running=None) -> gr.update(interactive, value); _running() -> outbox.wangp_running()
def create_ui() -> ClipboardTab; def on_ui_tabs() -> [(blocks, "Clipboard", "minipaint_clipboard")]   # a failure gives a note under the same id
```

`grid`, `outbox_list` and `history_list` are **mounts, not renders**: they are
built with an empty value and no event names them as an output. The browser
draws into them from the routes above. The hidden `queue_instruction`,
`outbox_action`, `outbox_refresh` and `page_id` that the queue used to need
are gone, and `tests/test_clipboard_ui.py` asserts both the hidden-component
ceiling (26) and their absence, so the tab cannot quietly keep both doors.

`receive_receipt` is new: the Canvas writes `landed` or `failed` into it for
the receive this send caused, and only `landed` shows the Mini Paint tab. It
is the one hidden box this change added, and it buys Mini Paint the same
Send-to contract every other destination keeps.

`menu_state` carries a `nonce`, so a callback that happened to return the same
settings still reaches the browser — the page watches it to know the
framework's channel is alive, which is the one thing an HTTP request cannot
tell it.

The events that remain around the queue: `queue.click(js: addToQueue, [prompt,
enhance_toggle])`, `auto.click(js: autoQueue, [prompt, enhance_toggle])` (the
toolbar's Auto; no backend fn, so no hidden component), `cancel_all.click(js: cancelAll)`,
`menu_state.change(js: menuStateChanged)`,
`enhance_toggle.input(toggle_enhance, [enhance_toggle, model] ->
[enhance_line])`, `model.input(model_changed)`, and `sp_open.click(js:
openPromptEditor)` with no backend fn.

The system prompts have **no Gradio editor at all** since 2026-11-23: `sp_open`
opens ModelSwitchRefiner's pop-over (`mcSheet.systemPrompt`, since 2026-11-24;
it chooses its set over `/minipaint-clipboard/enhance-settings`), which can be
drawn over any tab - the gallery's prompt editor stacks it over txt2img - where
a panel of this tab, inside a tab panel Gradio sets `display: none`, could not.
The panel `minipaint-clip-enhance-panel` still holds the switch and its line,
never drawn (`display: none`): the press reads the switch as an input, and the
popup and the editor's `toggle` mirror into it.

The tab's browser side, `browser/minipaint_clipboard.js`
(`window.minipaintClipboard`): `attach` (mounts the grid, fetches the library
and the queue, listens for `minipaint:outbox`, pumps once so a reloaded page
resumes its jobs), `library(options)` / `setSort` (the grid's listing - the
storage folder whole over the index route, or the archive on screen over its
own - and the sort; only the newest answer draws, nothing moves until it
does, and a change makes the page re-ask rather than apply a delta; the tiles
are placed by the script, only the rows near the view are in the document,
and the thumbnails are asked for in view first, three at a time, each with a
deadline, dropped when the view moves on), `libraryState()` and `gridState()`
(the listing, and what its loader is doing), `addToQueue(prompt, switch)`,
`cancelAll`, `refreshQueue`,
`queue(instruction)` (→ `minipaintInterop.wangp.pump()`), `pump`, `pageId`,
`modelJson`, `afterRender`, `toggleMenu`, `select`, `setThumbnailSize` (sizes
now, remembers shortly, over `/settings`), `pasteFromClipboard`,
drop-on-card import, the menu, `sendTo` (delivers first, says
`Sent <name> to <destination>, but could not open that tab.` when the picture
landed and the tab would not open, and never resends in that case;
`whySilent` puts the three facts that separate "the event never fired", "it
failed" and "the answer never came back" in the log), `reportTiles` (says when
a thumbnail is *drawn* off-centre, measured through `object-fit` rather than
from the `<img>` box, which is centred whatever the picture does),
`refreshCapabilities` (throttled, never on a timer), `pressHidden`,
`menuStateChanged`, `showOffline`, `openToolbarMenu(section)` (the toolbar's
Sort and Send flyouts: the same list the menu's own sections draw, anchored
under the button that asked and standing alone, so no Back row and a second
press closes it), `openOutputs` / `closeOutputs` / `askOutputs(page)` (the
gallery: the stage, the filmstrip, tap-to-hide the controls, and a pager at
60 (`routes.PAGE_SIZE`) - `closeOutputs` clears the player's `src`, because a
`<video>` left with a source keeps downloading the largest file this
extension touches), `openPromptEditor` / `closePromptEditor`
(the full-window system-prompt view: the class, the Escape key, the focus, and
`markEditorChain`, which puts `minipaint-clip-grow` on every wrapper Gradio
built between the panel and the textarea so the box can take the height - the
chain is marked rather than selected because Gradio writes `flex-grow` and
`display` inline), `openPromptHistory` / `closePromptHistory` / `loadPrompt(id)`
(History: a dialog inside the tab root on `--minipaint-dialog-layer`, announced
with `minipaint:overlay` `{name: "clipboard-history", open, modal: true}`, its
list read from `/minipaint-clipboard/prompts` when it opens and each request
bounded at 15 s; Load posts `{action: "load", id}` and writes the answer's own
words into the Prompt box through `minipaintWriteInput`; Escape, Close and a
press outside close it, and a blocked section closes it), `debug()` (its
`editorOpen` says whether the view is up, `promptHistory` whether History is,
with its count). Job buttons call the queue
route; retry and adopt kick the pump. It sets no colour of its own and
journals no prompt and no filename.

The one standing notice has two sentences and no third: **Forge is not
answering**, raised only when an HTTP request to this extension's own routes
fails; and **the composer's live channel to Forge is down on this page**,
raised when the framework's channel is not delivering and the server is fine,
naming the parts that are stale (`STALE_WITHOUT_THE_CHANNEL`). That list
shrinks as rows move, and when it is empty the second notice stops existing.

## The Canvas and the host

`canvas/ui.py`: `CLIPBOARD_TARGET = "clipboard"` in `DESTINATION_LABELS`;
`current()` (the TouchCanvas of the UI being built); `receive()` reads
`clipboard.intercept_target()`: on `clipboard` it imports the picture into the
library, on `wangp` it freezes it through `intercept.stage()` and writes the
`wangp:<token>:<w>x<h>:<tab>` handoff into the tab box for the chained
browser step (`_after_receive_js()`: load the popup bundle, open it, and only
then tell the Canvas's own watch that the picture landed), and either way
passes through to the Canvas on failure. That `wangp` branch is the
fallback: while the setting says WanGP, `browser/minipaint_clipboard.js`
takes the button over in the page first (`onGalleryButton`, a capture-phase
click listener on the document; `galleryPictureUrl(tab)` reads the selected
thumbnail's URL off the page; `openWanGPPopup(url, tab)` loads the popup
bundle and calls its `stageAndOpen`), so the framework never sees the press.
`browser/minipaint_canvas.js`'s `pickGalleryImage(gallery)` unwraps the host
helper's answer - the INPUTS array, `[[item]]` on Forge Neo and `[item]` on
older builds - to the item, because a nested list is refused by Gradio 4.40
before the receive function runs;
`after_receive(state)` → which tab the follow-up step switches to;
`receive_picture(image, state, mode, origin, label)`;
`receive_from(event, provider, inputs, origin="clipboard", label="Clipboard",
receipt=None)` wires an outside trigger into the Canvas's own structural
receive chain; with a `receipt` textbox it writes `RECEIVED` / `NOT_RECEIVED`
for **that** receive (keyed by the exact trigger value, so two pages sending
at once cannot read each other's outcome) and shows the Canvas tab only for
one that landed. `send()` routes `clipboard` to `_send_to_clipboard()`.
`canvas/host.py`: `gallery_file(payload)` — the file a gallery item stands
for, only through the host's own `check_tmp_file`.

`browser/minipaint_canvas.js`: **deliver, prove, then show.**
`switchTo(target)` returns `{ok, reason}` and reads the answer off the page —
a host helper that exists but left a different tab showing is a failed
switch, and `tabShowing(panelId)` is how that is known. `deliverToHost(...)`
answers `{ok, reason, switched, switchReason}`, so delivery and navigation
are separate facts: nothing navigates before `still_holds()` has passed, and
a picture proved to have landed in a tab that will not open is said, not
resent. `deliverTheOldWay` no longer navigates on its own — the caller
decides, through `landed(ok, reason, name)`, and only after a delivery that
actually happened.

## Tests

`tests/test_wangp_queue.py` (the queue inside the plugin: overlay, admit,
confirm, restore — on a stub host with the real component names),
`tests/test_wangp_start.py` (protocol 4's start decision, started versus
queued, the depth, the fail-safe direction), `tests/test_interop.py`
(staging, normalising, preparing, the routes, the start mode),
`tests/test_clipboard_store.py` (the library, containment, the documents),
`tests/test_clipboard_outbox.py` (the outbox's rules and its routes),
`tests/test_clipboard_enhance.py` (the enhancer against a fake `mc_llm_api`
shaped like its document: the loader off a folder, the variant and slot
rules, the overrides on disk, the enhancing stage in the line, how a run
ends, cancel everything, retry, tracking, the routes and the tab's panel),
`tests/test_clipboard_outputs.py` (the ledger and the gallery's two routes:
the exact half against WanGP's own paths, the window half against a folder
whose files appear while a job runs, a claim a shutdown left open finished at
the next sync, exclusive claiming, the 60-page, the whole listing the gallery reads, the
byte route's ranges, and the poster route against a real video PyAV wrote: a frame past the
first at the poster's side, the clip's length, made once through memory, disk and a restart,
immutable only for the current version, a changed file made again, 422 for a file with no
frame and 501 for a process with no decoder),
`tests/test_clipboard_prompts.py` (History: what goes in and what does not, ten
and a resend moving up, the typed words of an enhanced press and of a retry,
Load touching nothing but the prompt, the route, the journal; and the recipe
every output keeps - from the job, through sync and the executor - and the
tab's `output:` Load of an LTX 2.5 video, a gallery picture and an older
output),
`tests/test_clipboard_ui.py` (the tab on a Forge-shaped page, every event,
the outbox flow, the blocked button, the intercept, Send to Clipboard, the
fallback, the theming rules), `tests/test_clipboard_intercept.py` (Send to
WanGP from the gallery: the destination setting and its migration, the frozen
transient, capabilities, describe, submit with and without inheritance, the
roles checked again at press time, the history and its cap, the routes),
`tests/test_intercept_browser.py` (the popup bundle in the Node DOM harness:
open once per handoff, refusals kept open, replace, the shared prompt and
switch, the keys, the history, the direct route), `tests/browser_intercept.py`
(the popup in a real page, with the queue alive and then cut),
`tests/test_queue_e2e.py` (a WanGP-shaped
Gradio app with Wan2GP's variable names and both triggers, the bridge placed
by `insert_after`, driven through Gradio's predict endpoint with the test
playing the browser, the outbox in the middle, an enhanced press on an H3
model through to `track`). `tests/test_wangp_queue.py` also covers `track`
and the `MODEL_CHANGED` guard on the stub host. The lock, the GPU report and
the emergency restart are in `tests/test_wangp_runtime.py`. All in
`tests/run.py`.
