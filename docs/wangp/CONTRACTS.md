# WanGP integration: module contracts

The one place the modules agree on each other's names. Every signature here
is load-bearing: another module, the tab, the browser or a test calls it.
`minipaint_neo/wangp/errors.py` and `minipaint_neo/wangp/protocol.py` are the
shared vocabulary and are already written.

House style, which this integration follows: `from __future__ import
annotations`; module docstrings that say *why*; `typing.Optional[...]` rather
than `X | None`; no third-party dependency the WebUI does not already have
(Gradio, FastAPI/Starlette, Pillow, httpx come with Forge — `pynvml` does
not, so GPU discovery must degrade to `nvidia-smi` and then to nothing);
nothing that watches the whole document or polls forever.

---

## `config.py` — what survives a restart

```python
SCHEMA_VERSION = 2
class Config:                       # a plain dataclass-like holder
    schema_version: int
    initialized: bool
    wangp_root: str
    runtime: dict                   # {"type","prefix","display_name","launch_strategy"}
    gpu: dict                       # {"uuid": "GPU-..."}
    integration: dict               # {"proxy_path": "/wan2gp", "auto_start": "lazy"}
    def as_dict(self) -> dict
    @classmethod
    def from_dict(cls, data: dict) -> "Config"     # raises IntegrationError(CONFIG_SCHEMA_TOO_NEW)
    def validate(self) -> list                     # [] or a list of failure codes

def config_dir() -> pathlib.Path        # <data_path>/a1111-mini-paint-NEO, made if absent
def config_path() -> pathlib.Path       # .../wan2gp.json
def backup_path() -> pathlib.Path       # .../wan2gp.backup.json
def pending_path() -> pathlib.Path      # .../wan2gp.pending.json
def runtime_dir() -> pathlib.Path       # .../runtime  (never in git, never persisted state)

def load() -> Optional[Config]          # None when absent; IntegrationError when unreadable/too new
def write_pending(config: Config) -> None
def promote_pending() -> Config         # active -> backup, pending -> active, atomically
def restore_backup() -> Optional[Config]
def clear() -> None                     # mark uninitialised, keep the backup
def atomic_write(path, text: str) -> None   # temp in the same directory, flush, fsync, os.replace
```

`config_dir()` asks the host for its data root
(`modules.paths_internal.data_path`, then `modules.paths.data_path`, then
`modules.shared.cmd_opts.data_dir`) and falls back to the extension folder
with a printed line saying so. Never persist a PID, a port, a nonce, a
secret, a session hash, a handoff id or a receiver cache.

## `discovery.py` — is this real

```python
class Gpu:  index:int; name:str; uuid:str; total_mb:int; bus_id:str
    @property label -> "NVIDIA GeForce RTX 5090 - 32 GB"

def validate_root(path) -> list           # [] or failure codes; wants wgp.py + shared/
def bridge_dir(root) -> pathlib.Path      # <root>/plugins/wan2gp-minipaint-bridge
def find_conda_environments() -> list     # [{"type","prefix","display_name"}], best effort, never raises
def interpreter_for(runtime: dict) -> Optional[pathlib.Path]
def probe_runtime(runtime: dict, root) -> tuple   # (ok: bool, strategy: str, detail: str)
def list_gpus() -> list                   # [Gpu]; NVML, then nvidia-smi, then []
def find_gpu(uuid: str) -> Optional[Gpu]  # exact UUID match only, never a fallback
```

`probe_runtime` decides `"direct_python"` vs `"conda_run"` by actually
running a harmless command, and returns the one that worked.

## `handoff.py` — PNGs on the way out

```python
class Handoff:  id:str; path:pathlib.Path; manifest:dict
def handoff_root() -> pathlib.Path        # config.runtime_dir()/handoff, created 0o700 where supported
def new_id() -> str                       # secrets.token_hex(16), matches protocol.HANDOFF_ID_RE
def write(image) -> Handoff               # PIL image -> PNG; manifest holds sha256, size, dims
def path_for(handoff_id: str) -> pathlib.Path   # IntegrationError(HANDOFF_INVALID_ID) unless valid
def resolve(handoff_id: str) -> pathlib.Path    # + exists, regular file, inside root after resolve()
def discard(handoff_id: str) -> None      # only under the root, never raises
def sweep(max_age_seconds: int = 6*3600) -> int # stale files under the root only
def manifest_of(handoff_id) -> Optional[dict]   # from memory; forgotten after discard
```

## `runtime.py` — the child process

```python
STOPPED STARTING READY STOPPING CRASHED INCOMPATIBLE REINIT_REQUIRED   # str constants
class Runtime:                              # one module-level instance, `current()`
    state: str
    instance_id: str        # fresh per launch, never persisted
    backend_port: int
    error_code: str
    error_detail: str
    def snapshot(self) -> dict              # safe to show; no secret, no full path
def current() -> Runtime
def build_environment(config, port, instance_id, secret) -> dict
def command_line(config, port) -> list      # --server-name 127.0.0.1 --server-port N; never --listen/--share
def free_port() -> int                      # bind 127.0.0.1:0, read it, close
def start(config) -> Runtime                # under a lock; one child, bounded port retries
def stop(timeout: float = 20.0) -> None     # only the tracked child's group/job
def restart(config) -> Runtime
def health() -> dict
```

`build_environment` starts from a copy of `os.environ` with
`CUDA_VISIBLE_DEVICES` **set to the configured UUID** (never inherited),
`GRADIO_ROOT_PATH=/wan2gp`, `MINIPAINT_WANGP_INSTANCE_ID`,
`MINIPAINT_WANGP_HANDOFF_ROOT`, `MINIPAINT_WANGP_BRIDGE_SECRET`; Forge's
interpreter variables (`PYTHON*`) and allocator variables
(`FORGE_ALLOCATOR_VARIABLES`: `PYTORCH_CUDA_ALLOC_CONF`, `PYTORCH_ALLOC_CONF`)
are removed. Windows:
`CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB` and a Job Object with
kill-on-close when `pywin32`/`ctypes` allow it. POSIX: `start_new_session`
and `killpg` on the tracked pgid only. Never a name-based kill.

## `lock.py` / `vram.py` — one WanGP per machine, and what the card holds

```python
# lock.py  (<runtime dir>/wangp.lock.json: {"schema", "forge_pid", "forge_start", "created_at", "host"} and nothing else)
def claim() -> dict            # raises IntegrationError(WANGP_ALREADY_MANAGED) when another *live* Forge holds it; a stale lock is removed
def release() -> bool          # only when it is this Forge's
def holder() -> Optional[dict] # the other live Forge, or None
def sweep() -> bool            # at app start: drop a lock nobody live holds
def pid_alive(pid) -> bool     # signal 0 / a query handle; never a signal that does anything
def process_start(pid) -> str  # /proc start time where the platform has it: a recycled pid is not the Forge that took the lock
def status() -> dict           # {"state": none|ours|other|stale, "summary"} for diagnostics

# vram.py  (nvidia-smi, best effort, never raising; a process name is its last component only)
def snapshot(uuid, runner=subprocess.run) -> {"available", "memory": {"used_mb", "total_mb"} | None, "processes": [{"pid", "used_mb", "name"}], "detail"}
def parse_memory(text); def parse_compute_apps(text); def mib(value) -> str
```

`runtime.start` claims the lock after validation and before the spawn; `stop`, a
crash and a failed launch release it. `Runtime.tree_pids()` names every pid in the
child's process group (Linux, from `/proc`; the leader elsewhere), and
`Runtime.emergency_restart(config, gpu_uuid, runner, start_async, ...) -> report`
reads the card, stops, waits for the tree to be gone (escalating to exactly the pids
proved ours), reads the card again, invalidates the sessions and the outbox's jobs in
flight, and starts again - synchronously with the keywords, or through
`start_async` (the tab passes `request_start`). The report is `{ok, steps, before,
after, pids, remaining, freed_mb, verified, started}`; `ui.restart_report_markdown`
renders it. A launch in progress is ended first (`_launching`), so the emergency
restart works while a start is stuck.

## `proxy.py` — `/wan2gp/*` on the Forge origin

```python
PROXY_PATH = "/wan2gp"
def install(app) -> None            # from on_app_started; adds the routes + a Starlette WS route
def upstream() -> Optional[str]     # "http://127.0.0.1:<port>" from runtime.current(), or None
async def forward(request) -> Response          # streamed both ways
HOP_BY_HOP = frozenset({...})       # stripped in both directions
def forwarded_headers(request) -> dict          # Host/X-Forwarded-Host/-Proto/-Port/-For
async def probe(client=None) -> dict            # base page + one asset + root-path check
```

The upstream host and port come **only** from `runtime.current()`. No query
parameter, header or path segment may influence them. `/wan2gp` redirects to
`/wan2gp/`. Timeouts are three classes: connect (short), ordinary response
(medium), stream idle (long or none) — a generation must never be cut.

## `bridge.py` — which page is talking to which session

```python
class Session:  channel_id; bridge_session; instance_id; state_revision; receivers; model; updated
class Registry:
    def hello(self, channel_id, instance_id) -> dict
    def ready(self, channel_id, payload) -> Session
    def receivers(self, channel_id, payload) -> Session
    def get(self, channel_id) -> Optional[Session]
    def drop(self, channel_id) -> None
    def invalidate_instance(self, instance_id="") -> None    # on restart/crash
    def snapshot(self) -> dict                               # diagnostics, redacted
def registry() -> Registry
def new_channel_id() -> str
def check_send(channel_id, receiver_id, state_revision) -> dict   # raises IntegrationError
```

Session state is per browser page, keyed by channel id — never one global.
An instance id change invalidates every session bound to the old one.

## `scrub.py` / `journal.py` / `process_log.py` — what may be written down

```python
# minipaint_neo/scrub.py  (not WanGP-specific: every writer in the extension uses it)
def line(text, limit=0) -> str          # PII out; the backend port kept (console)
def private(text, limit=MAX_LINE) -> str  # line(), plus the port (anything the tab renders)
def block(text, limit=MAX_LINE) -> str  # a traceback, scrubbed frame by frame
def console(text, prefix="MiniPaint:") -> None
def traceback_now(prefix="MiniPaint:") -> None
def register_root(label, path) -> None  # "<wangp>/outputs/*.mp4" instead of "<path>"
def forget_roots() -> None
def known_roots() -> list[tuple[str, str]]
# journal.py                            the tab's console: a ring buffer, and a mirror to disk
MAX_LINES = 400
def note(source, message) -> None       # scrubbed, then in-memory, then process_log
def lines() -> list[str]; def text() -> str; def clear() -> None   # clear() leaves the file
# process_log.py                        logs/wangp-log.txt, beside logs/send-log.txt
MAX_BYTES = 2_000_000
def note(source, message) -> None       # never raises; latches off after one refusal
def begin(instance_id="", detail="") -> None; def end(instance_id="", detail="") -> None
def tail(limit=40) -> list[str]; def path() -> str
def use_log_dir(directory) -> None      # test seam; nothing in the extension calls it
```

Every line the extension prints or writes goes through `scrub` first, once, at the point
it enters the process — for the child's output that is `runtime._drain`, which is why the
crash tail, the journal, the log file and the console all hold the same scrubbed text.
`scrub` never raises: its largest caller is the drain thread, and that thread dying fills
the child's pipe and freezes WanGP mid-generation. Scrubbing twice is scrubbing once.

## `ui.py` / `settings.py` / `diagnostics.py`

```python
# ui.py
TAB_LABEL = "WanGP"; TAB_ID = "wangp"
def on_ui_tabs() -> list        # [(blocks, TAB_LABEL, TAB_ID)] — one tab, always built
def create_ui() -> None         # the four roots: setup / starting / error / iframe
# settings.py
def on_ui_settings() -> None    # ONE entry, pointing at the tab's Reinitialize; no fake boolean
# minipaint_neo/settings.py (the extension's own page): the WanGP look
WANGP_LOOK = "minipaint_wangp_look"   # "Match this page's theme" (default) | "Mini Paint's own dark and light" | "WanGP's own theme"
def wangp_look() -> str                # the protocol's skin word: "host" | "bridge" | "off"; anything else stored is "host"
# ui.py: every view dict carries "look": current_look(), read by the browser half (see below)
# diagnostics.py
def report() -> str             # redacted, paste-into-a-bug text
def redact_path(path) -> str
LOG_TAIL_LINES = 40; PROCESS_TAIL_LINES = 25   # the two log tails the report carries
```

The tab is built once and never destroyed; only visibility changes.

## `javascript/minipaint_wangp.js`

`window.minipaintWanGP` with: `attach()`, `receivers({late})` (one bounded
query, returns a promise of the normalised list — or the bridge's own failure
code when it refused, never a stale-revision stand-in; `late` is called with an
answer that arrives inside the minute after the deadline), `send(receiverId,
revision, handoffId)`, `focus(receiverId)`, `state()`, `switchToWanGP()`. Every
query is journalled: asked, answered after N ms, refused with a code, or no
answer within the deadline. It validates
`event.origin === window.location.origin` **and** `event.source ===
iframe.contentWindow` on every message, checks the protocol version, the
channel id and the request id, and drops everything else silently. No `"*"`
target origin. No polling once a menu closes.

Protocol 3 adds `queue(request)`, `confirmQueue(requestId)`, `queueAndConfirm(request)`
and `capabilities()`, and `state().queue` from the handshake's `capabilities.queue`;
the shapes are in `docs/clipboard/CONTRACTS.md`.

`setupWarnings(list)` (2026-10-02) shows what the server found wrong with
WanGP's setup as a bar over the bottom of the frame, with a Dismiss that
holds for the page until the versions in the warning change. The list comes
from the interop snapshot's `wangp_warnings`: entries of
`{code, installed, wanted, source, message, fix}`, `code` one of
`GGUF_KERNELS_OUTDATED` and `GGUF_KERNELS_UNAVAILABLE` (any other is ignored),
written by `minipaint_neo/wangp/kernels.py` from the environment's
`llamacpp_gguf_cuda` `.dist-info` against WanGP's `docs/INSTALLATION.md`, and
from WanGP's own lines saying the kernels are too old or missing. Cleared at
every launch. Every word on the bar is the server's, set as text.

`generate()` (2026-10-02) is WanGP's own Generate pressed from outside its
page, for the sibling extension's assistant panel, whose ▶ button calls it on
the WanGP tab: `queueAndConfirm({start: "auto"})` and nothing else, so the
bridge writes WanGP's own generate trigger when WanGP is idle (route
`generate`, status `started`) and its add-to-queue trigger when it is busy
(route `queue`, status `queued`), and WanGP's own chain reads the live form.
It deliberately does not go through `minipaintInterop.wangp.enqueue`: a job
there is composed from WanGP's *recorded* form - what WanGP last saved, which
the page keeps current but which is a save behind what is on screen, not the
screen itself. Its name and its answer's
`ok`, `status`, `route` and `message` are read by that extension; renaming it
there or here breaks the button silently, and `tests/test_wangp_protocol.py`
holds that it overrides nothing.

`prompt()` and `setPrompt(text)` (bridge 1.14.0) are the prompt WanGP's page
shows, read and written for the same panel's prompt box on the WanGP tab (that
extension's `docs/22-forge-assistant.md` §3.38): one `PROMPT_REQUEST`, `{}` to
read, `{prompt}` to write, answered by `PROMPT_RESULT`. Both resolve - never
reject - with `{ok, prompt, wizard, written}` (`prompt` is what the box holds
afterwards, `wizard` whether it was the prompt wizard's box) or a failure's
`{ok: false, code, message}`. A page with no bridge session answers
`IFRAME_NOT_READY`, and a bridge whose READY did not say
`capabilities.prompt_edit` - one older than 1.14.0, or a build that handed over
no prompt box - is never asked: `BRIDGE_COMPONENT_INCOMPATIBLE`, whose sentence
says to reinstall the bridge. A text that is not a string is `REQUEST_INVALID`
and one over `PROMPT_MAX_CHARS` is `PROMPT_TOO_LONG`, both without asking. A
write is the page's own value from then on, as if typed - not a queue request's
overlay, so nothing puts it back - and is a change to the form: WanGP's record
is no longer current and is saved a second later, as after a touch. It is not a
touch: `state().prompt` is `{offered, touched}`, `touched` counting the WanGP
page's own `FORM_CHANGED` notices alone, so a box that reads again when the page
was touched by hand is never sent back to read its own writes. The names
`prompt`, `setPrompt`, the answer's `ok`, `prompt`, `code` and `message`, and
`state().prompt` are read by that extension; renaming any of them breaks its box
silently.

`loadSettings(handoffId)` (bridge 1.17.0) is the Clipboard's own, for View Outputs'
Send to WanGP: the settings a file WanGP wrote carries, loaded into WanGP's page by
WanGP's own loader, the file named by a reference handoff the server wrote and never
by a path. It saves the form first and then sends one `SETTINGS_REQUEST`, and
resolves - never rejects - with `{ok, loaded, model_type, switched, message}` or a
failure's `{ok: false, code, message}`; a bridge whose READY did not say
`capabilities.settings_load` is never asked. *Bridge 1.17.0* below has all of it.

`loadPromptAndLoras(handoffId)` (bridge 1.18.0) is its lighter sibling, for View Outputs'
Send prompt & LoRAs: the same note and the same save first, then `SETTINGS_REQUEST` with
`only: "prompt_loras"`, and only the file's prompt and LoRAs are put on the page. It resolves
with `{ok, loaded, model_type, switched, message, only, loras, missing_loras}`; a bridge whose
READY did not say `capabilities.prompt_loras` is never asked, because an older one reads the
handoff id alone and would load everything. *Bridge 1.18.0* below has it.

Protocol 6 adds `flushForm({timeoutMs, settleMs, callTimeoutMs})`: ask WanGP to
commit this page's live settings form so a job composed later — on the server,
with this page shut — runs at what was on screen. It writes one hidden trigger
(`save_form_trigger`, which WanGP already wires to
`save_inputs(target="state")`) rather than reading the form back, then polls
until the save lands or the budget (900 ms unless given) runs out; with
`settleMs` it looks once, that long after the press, and stops. From bridge
1.16.0 every `FORM_FLUSHED` answer, press and probe, carries `commits` - how
many times WanGP has saved this model's form since the bridge began counting -
and a save has landed when the count is past the press's, whatever it saved;
from an older bridge (no `commits`) it has landed when the recorded form's
fingerprint moved. Resolves — never rejects — with `{ok, flush, counted}`:
`flush` one of `committed`, `unchanged` (an older bridge only: nothing moved),
`requested` (settle mode, not landed yet), `suppressed`, `unavailable` (from a
bridge that counts, also a save that never landed in time), and `counted`
whether the bridge counts. None of them stops a press, because a job composes
from the recorded form when a flush cannot happen - and the press then says the
job is not at the settings on screen. A probe never writes, and a page carrying
`ignore_save_form` is refused rather than flushed.

`saveForSend(reason)` is the save every send path waits on — the gallery's
Generate and Auto, Clipboard's Add to Queue and Auto, and
`minipaintInterop.enqueue` (pass `{flush: false}` to opt out). It resolves
within 2 s with `{flush}`: `""` when nothing reads the record (a queue this
page runs itself); from a bridge that counts, always the outcome of a flush -
`committed` once WanGP's save has landed - because a WanGP page that changes
its own form by script sends no `FORM_CHANGED`; from an older bridge,
`unchanged` at once when it reports its changes (`form_watch`) and every one
it reported is already committed, otherwise the outcome of a flush; and
`unavailable` when there is no bridge session or it did not answer in time. A
save it could not make is tried once more a second later. The page also
commits about a second after the last `FORM_CHANGED`, one save at a time;
`state().settings` says whether the record is current (`current`) and whether
the bridge counts (`counted`).

**What the WanGP page wears** (bridge 1.9.0): `theme(mode?)` sends `THEME_STATE`
`{mode, accent, skin, palette}` after READY and again whenever the tab comes back on
screen; `samplePalette()` is the page's own colours, one solid colour per slot of
`PALETTE_SLOTS` (`ink, ink-dim, page, panel, raised, line, line-soft, accent,
accent-ink`). Five are read off the page - the text, the page colour and the accent -
by painting a probe from each slot's Gradio variables in turn (`PALETTE_SOURCES`, first
choice first - a gradient or an unset variable computes to transparent and the next is
tried; a slot nothing paints is left out) and reading back what the browser computed.
The four surfaces are DERIVED (`SURFACE_STEPS`, `settlePalette`): steps of luminance
from the page colour towards the ink - a group's box 0.08 above the page, an input
0.05 above the box, a hover 0.04 and a border 0.10 above the input - because Gradio's
variables for them say what the theme's base declares and not what the page shows
(Lobe paints its blocks and inputs with rules of its own). `state().theme` is
`{mode, skin}`, and the journal line lists the colours sent. **The typeface** (bridge
1.10.0, fixed in 1.10.1): `sampleFont()` is the page's `--font` and `--font-mono` as its
stylesheet states them (Lobe writes its own stacks into both - 380 and 313 characters; a
list may be 1000; the container's `font-family` when `--font` is unset) and, for the
families they name, the `@font-face` rules that declare them, their `url()` made absolute
against the sheet: from this origin's own stylesheets through the CSSOM (into `@media`,
`@supports` and `@layer` blocks and a readable `@import`), and from a stylesheet another
origin serves - a CDN's webfont CSS, where Lobe's HarmonyOS Sans and Hack come from - by
reading it once more over CORS (`readFontSheet`: `fetch` with `mode: "cors"`, no
credentials, `force-cache`, aborted after `FONT_SHEET_TIMEOUT_MS` = 4 s; at most
`MAX_FONT_SHEETS` = 12; faces made absolute against the address the response came from,
after redirects). What was read is remembered for the page's life (`FONT_SHEETS`); a sheet
that could not be read is tried again after `FONT_SHEET_RETRY_MS` = 2 min at the next send.
The first send carries what is known at once; when a sheet brings faces the theme is sent
again (`resendTheme`), which finds it read and starts nothing. `font_faces` holds at most
`MAX_FONT_FACES` = 48 faces and `MAX_FONT_BYTES` = 48 KiB, so THEME_STATE never nears
`MAX_ENVELOPE_BYTES` (a message that size is dropped whole). It rides with any skin but
off - it is not a colour - and is validated on both sides (`valid_font_list`,
`valid_font_face`: one plain `@font-face` block, its `url()` http(s) or root-relative -
an `@` allowed, since CDN paths carry the version after one - never `data:`).
`state().theme` adds `font` (the list's first family), `faces`, `sheets` (`read`,
`pending`, `unreadable` as `host (why)`) and `refused` (a list the bundle could not carry). `skin` is the look from
Settings as the tab's view JSON carries it (`look`): `host` sends the palette and the mode
read off the page colour sampled (dark below half luminance), `bridge` sends no palette,
`off` sends none and says `mode: "light"` - the one word that leaves WanGP alone on a
bridge older than the skins, which reads `mode` and nothing else; `font`, `font_mono` and
`font_faces` ride with host and bridge (a bridge older than 1.10.0 ignores them). A look word the bundle
does not know is `host`. The journal says `theme: host, dark; ink rgb(...), ... accent-ink
rgb(...)` once per change, never once per send.

**Focus mode** (SD-Neo-ModelSwitchRefiner's assistant): the class it puts on the tab's
panel, `forge-assistant-focus-root`, is the contract. Under it the stylesheet makes the
frame the whole window (the panel's padding and border off, the browser's recovery notice
laid over the frame) and `fitFrame()` gives the frame the panel's whole height - nothing
under it, the panel's bottom rather than the window's. (No accordion: Integration management
is Settings -> WanGP since 2026-11-06, and the tab is the frame alone in or out of focus.) Nothing is moved in the DOM and nothing is
repainted; leaving focus is the class coming off. Since 2026-10-22 that extension keeps the
workspace's own tab bar along the window's top by default, and the panel starts at the
bar's bottom edge (`--forge-assistant-focus-top` on the body) rather than at the window's
top: the frame is then the window under the bar, because `fitFrame()` measures from the
column's top to the panel's bottom wherever the panel starts. `tests/browser_intercept.py`
carries that extension's rule (`FOCUS_STAND_IN_CSS`) and measures both. Its side of the
contract is that extension's `docs/22-forge-assistant.md` (§3.24, §3.37).

**The compact page** (bridge 1.11.0): `layout()` sends `LAYOUT_STATE` `{compact}` -
`compact` true while `focusedPanel()` finds that class on the tab's panel - at READY
(`layoutSent` reset, so a page reloaded under focus is told again) and whenever the panel's
attribute observer hears the class change (`attributeFilter: ["style", "class"]`); the
same answer is never sent twice. Only to a bridge whose READY said
`capabilities.layout_compact`; otherwise the journal says once, when focus would have
asked, that the page keeps its header. Presentation like `THEME_STATE`: never a reason a
send fails. `state().layout` is `{offered, compact, studio, asked, shown, missing}`
(`studio` whether the bridge offers the studio, `asked` the last layout sent, `shown` and
`missing` what the page answered; see *Bridge 1.15.0: the studio*).

The heartbeat: while the WanGP tab is on screen and the page is visible, a
bridge whose READY said `capabilities.ping` is sent `PING` every 5 s and
answers `PONG` `{busy_ms, op, waiting}` from its page script, never through
Gradio. Twenty seconds of on-screen silence (sixty while the document is still
loading) shows *WanGP stopped responding* with Reload view and Dismiss over the
frame and reloads the frame's `src` ten seconds later unless dismissed — at
most once per two minutes and three times per page. `state().heartbeat` is the
whole of it. `HELLO` carries `watch_form: true`; a bridge that honours it says
`capabilities.form_watch` and sends `FORM_CHANGED` `{touches}` for trusted
events only.

## `wan2gp_bridge/wan2gp-minipaint-bridge/` — the WanGP-side plugin

Standalone; imports nothing of ours. Ships its own `protocol.py` copy whose
SHARED block is byte-identical to `minipaint_neo/wangp/protocol.py`'s.
`compatibility.py` is the only file allowed to know a WanGP component id, and
every id it wants is version-gated and reported in the handshake so a build
that lacks one fails closed with `BRIDGE_COMPONENT_INCOMPATIBLE`.

**The theme hijack** (`theme.css`, injected by the document script as
`<style id="minipaint-bridge-theme">`, bridge 1.9.0). WanGP's plugin API adds a
script, never a theme or a stylesheet, so the look is not a sixth entry in WanGP's
theme dropdown: it is a stylesheet that outranks whichever entry that dropdown
picked. Keyed on one attribute the script sets on `<html>`, `data-minipaint-theme`,
whose value is the mode (`dark` | `light`); no attribute is WanGP untouched, and an
unmanaged WanGP never has one. Nine `--mp-*` slots: the bridge's own defaults per
mode, or - for the `host` skin - the parent page's colours written as inline
properties on `<html>` (`normalize_theme` on both sides keeps only known slots
holding one solid colour, `COLOUR_RE`: a hex triplet or one colour function, never
`url()`, a gradient or `var()`). Everything else in the file reads a slot: Gradio's
theme variables on `.gradio-container` and `body`, and WanGP's eleven `--studio-*`
variables - declared `!important` on `[id^="component-"]`, because `ui_studio.py`
rewrites its `.wangp-studio-*` classes to `#component-N` ids when it builds the page's
CSS and only importance gets past an id - plus the fixed colours of `ui_styles.css`
that no variable reaches (the model selector's slab, the title rules, the editor's
buttons, the queue table, the progress bar). Groups: every `.form` and `.gr-group` is a
box of the panel colour (`!important`, over the transparency the studio look gives
them), a selected tab is the accent on the raised surface, and in dark mode a ticked box
is the accent pulled towards the page so a white check shows on a white accent. The
typeface (1.10.0): the script marks `<html>` `data-minipaint-font` and puts `--mp-font`
and `--mp-font-mono` on it inline, with the faces in `<style id="minipaint-bridge-fonts">`;
under the mark the container reads them as Gradio's `--font` and `--font-mono` and sets
itself in the first, and WanGP's one hand-written stack (the queue table) reads it too.
Without the mark WanGP keeps its own - which, for its studio themes, is `--font: 'Verdana'`
with no generic family behind it, a serif on any browser that will not use Verdana. The
handshake says `capabilities.theme_font`. The compact page (1.11.0): on `LAYOUT_STATE`
the script's `layout()` takes `compact` only for a real `true` (`protocol.normalize_layout`)
and finds the parts from WanGP's `#wangp-gallery-tabs` (`CHROME_ANCHOR_ID`, an id WanGP
gives only the Media Generator form's gallery tabs, for bridges): the tab panel around it,
the main `.tabs` holding that panel and its `.tab-wrapper`, every element before the main
tabs (the title), and every block of the panel's column before the one holding the anchor
(the model row, the hidden search panel, the header group). Each is hidden with an inline
`display: none !important` - nothing in a stylesheet beats it - and marked
`data-minipaint-chrome`; `<html>` gets `data-minipaint-layout="compact"`. Whole puts back
the inline display each had and removes both marks. A part holding the bridge's own column
is never taken. No anchor yet: up to `TRIGGER_ATTEMPTS` looks `TRIGGER_RETRY_MS` apart,
then the page stays whole. `window.__minipaintBridge.layout(payload)` returns
`{compact, studio, layout, hidden, missing, pending}`. Measured on Gradio 5.29's own markup of WanGP's structure
(`tests/wangp_page_gradio_5_29.html`) by `tests/browser_intercept.py`. The handshake says
`capabilities.theme_palette`; a parent that never hears it sends `mode` alone, and
the script's first paint is the bridge's own dark until the parent speaks.

A receiver descriptor carries `enabled` (offered: switched on now, *or* allowed
by this page's model definition and switchable), `selected` (switched on now)
and `switch` (`location`, `end_images`, `reference_images`, or empty — what the
send will set). Allowances come from `get_model_def(get_state_model_type(state))`
— the same two globals Wan2GP's own handlers use, asked for in `__init__`
because Wan2GP injects globals once, right after constructing the plugin. A
send to an allowed-but-unselected receiver updates the selector, the letter
string generation reads and the row's visibility in the same Gradio event that
places the image; the acknowledgement names the switch under `switched` and
the updated components under `chained`. Unknown is never allowed: a build that
hands over no definition, or none of the selector controls, offers exactly what
it offered before.

The frame timer (`bridge_js.head_script`, placed by `page_head`) wraps
`requestAnimationFrame` in the page head, before Gradio's modules load. Gradio
schedules every event trigger inside an animation frame and gates it on its
component-update flush, which Gradio's core schedules through a reference it
captured when its module was evaluated; the iframe used to be a document the
browser was not rendering while the Forge tab holding it was not on screen
(since 2026-09-25 the tab's panel is parked rather than hidden - see
`PARKED_PANEL_2026-09-25.txt` - so this is now the fallback for a page whose
stylesheet did not apply), and a browser that gives such a document no
frames leaves that flush - and every bridge request behind it - waiting
until the WanGP tab is opened again. So every frame requested in the
page is also given a timer, short while a bridge request is in flight
(`FRAME_FALLBACK_MS`) and longer otherwise (`IDLE_FRAME_FALLBACK_MS`), and the
first to fire runs the callback; a rendered page's own frame always wins.
`page_head.install` wraps Gradio's template loader (`gradio.routes.templates`)
for `frontend/index.html` and `frontend/share.html` only, inserting the script
before the `<script type="module">` tag - the way WanGP's own focus patch goes
in - once, and leaves every other template alone. The page script
(`bridge_js.document_script`) finds the head copy through
`window.__minipaintFrames` and installs the wrapper itself only when the copy
is missing; its failure details then say `frame timer installed late`, and the
plugin's log says why the head copy could not be placed. It also reads the
acknowledgement box while a request is in flight (`ACK_POLL_MS`) as a second
route for the chained `.then(js=…)` delivery, and its failure answers carry a
`detail`. A `WANGP_RECEIVE_IMAGE` on the bound channel that the page cannot act
on - a handoff id that is not 32 lowercase hex characters, a receiver id the
protocol does not declare, no state revision - is answered at once with a
`WANGP_RECEIVE_RESULT` carrying `ok: false` and the code
(`HANDOFF_INVALID_ID`, `UNKNOWN_RECEIVER`, `STALE_RECEIVER_STATE`) rather than
dropped; a message on another channel is still dropped without a reply, and
only the console says so.

Every step of a send is one line in the journal (`logs/wangp-log.txt`), so a
send that fails leaves a trace whichever half stopped: the Forge side writes
under `send` (`prepared WxH`, `nothing to send`, `the browser reports: …`),
the page under `browser` (`send: … chosen from the menu`, `deliver: …`,
`send: refused before asking - CODE`, `WANGP_RECEIVE_IMAGE: asked (id)`,
`no acknowledgement within N ms`) through `minipaintWanGP.note`, and the plugin
under `wangp`. `Canvas -> WanGP …` in `logs/send-log.txt` is written twice per
send: `prepared …` when the file is written, then how it ended.

The delivery has two routes. Gradio's chained browser step on the send event
(`.then(js=…)` with the instruction and payload boxes as inputs) is the first;
from the click on, the Canvas also reads those two boxes itself a few times a
second (`WANGP_WATCH_MS`) and delivers the moment they hold this send's
instruction and a fresh 32-hex file id, for at most `WANGP_WATCH_LIMIT_MS`.
Whichever route runs first delivers and the other finds nothing armed; a
chained step that arrives with a stale instruction, or with the file id of the
previous send, leaves the armed send to the watcher. When the boxes are still
empty `WANGP_FETCH_AFTER_MS` after the click, the watcher presses the hidden
fetch button (`minipaint_canvas_wangp_fetch`), whose event (`wangp_fetch`,
inputs `[state]`, outputs `[switch_box, payload_box]`) hands the prepared send
over again from the record kept when the file was written - and nothing when
none is pending or the file has been released; it presses again every
`WANGP_FETCH_EVERY_MS`. A send whose answer never reaches the boxes ends with
`deliver: gave up after N s` in the journal and a notice on the status line.

Bridge 1.2.0 (protocol 3) added the `queue` and `confirm` operations and `admission.py`:
a queue request overlays the prompt and the image inputs on the live form *as
replacements*, writes WanGP's `client_id` and a trigger so WanGP's own chain runs,
keeps a per-session `PendingAdmission`, confirms through `get_gen_info(state)` (a
task whose `params.client_id` is the request id), refuses only on a correlated
`queue_errors` entry, expires to `ADMISSION_UNCONFIRMED`, and puts every override
back where the page still holds what the bridge wrote. Bridge 1.3.0 (protocol 4)
adds the start decision: the request carries `start: auto | never`; the bridge asks
Wan2GP's `is_generation_in_progress()` (requested as a global, read live) and writes
`generate_trigger` only for `auto` on a definite "idle" with the trigger resolved,
`add_to_queue_trigger` otherwise (`start: "unknown"` when the flag or the trigger is
missing); `confirm` answers `started` when the request's task is at the head of a
running loop (`gen["in_progress"]`), `queued` otherwise, with `queue_depth`; the
handshake carries `capabilities.start` and a live `generation_running`. Bridge 1.4.0
(protocol 5) adds the `track` operation - where the tasks this page admitted are in
WanGP's queue now (`waiting` with a position, `generating`, `finished` for a request the
page once saw queued whose task is gone, `unknown` for one it never admitted; the ledger
remembers admitted ids for a day, past its admission records), read from
`get_gen_info(state)` and never written - the `model_type` a request may insist on
(refused with `MODEL_CHANGED`, untouched, when the page's model differs), the model
block's `architecture` (`get_base_model_type`), `capabilities.track`, and a prompt
ceiling of 12000 characters. The full contract is in `docs/clipboard/CONTRACTS.md`.

## `control.py` — Forge's half of the control plane (protocol 6)

```python
LOOPBACK = "127.0.0.1"; CONNECT_TIMEOUT = 5.0; CALL_TIMEOUT = 30.0; COMPOSE_TIMEOUT = 60.0
def use_transport(fn | None); def reset_for_tests()          # seam: answer control calls without a socket
def hello(timeout=CALL_TIMEOUT) -> dict                      # what the child is, and whether it can take a job
def compose(model_type="", session_hash="", timeout=COMPOSE_TIMEOUT) -> dict
def submit(execution_id, settings, prompt=None, media=None, model_type="", priority=False) -> record
def status(execution_ids) -> {id: record}; def cancel(execution_id) -> record; def forget(execution_ids) -> int
def available() -> (bool, code)                              # never raises; for a status line and the executor's gate
# bridge 1.12.0, the card lease (only ``turns.drive`` calls these; see below)
HOLD_TIMEOUT = 10.0; FLUSH_TIMEOUT = 90.0
def hold(lease, ttl_s, label="") -> answer                   # ask, or renew; normalize_hold_answer
def resume(lease) -> answer                                  # idempotent: a lease not held is resumed False
def flush(lease, level) -> answer                            # "soft" | "hard"; a refusal raises with the bridge's code
def can_hold(answer=None) -> bool | None                     # the hello's capabilities.hold; None when nothing recent said
# bridge 1.13.0, the model check (only ``clipboard.targets`` calls this)
MODEL_TIMEOUT = 8.0
def model(model_type) -> facts                               # normalize_model_facts; raises like every call here
def can_check_models(answer=None) -> bool | None             # the hello's capabilities.model
# bridge 1.16.0, the check at the press (only ``clipboard.executor.settings_at_press`` calls this)
VALIDATE_TIMEOUT = 10.0
def validate(execution_id, settings, prompt=None, media=None, model_type="") -> verdict   # normalize_validate_answer
def can_validate(answer=None) -> bool | None                 # the hello's capabilities.validate
```

The destination comes off the runtime object and nowhere else — the host and scheme are
literals here, the port is the one this process kept before it launched that child, and
nothing a caller passes reaches the URL. Both the port and the secret come off that object
*together*: a port from one run and a secret from another would produce a 401 that looked
like a configuration problem rather than the restart it is.

`urllib`, not the proxy's httpx client: this is not an async path and must never borrow a
client that belongs to another event loop. Every caller is the executor thread, except the
model check, which the Clipboard's readiness asks from routes that run it on the thread pool
(never on the event loop) and from the press; no coroutine calls any of this.

READY is **not** an admission fact. It says a process is alive and answered an HTTP request.
Whether the bridge is on the page, the generation service resolved and a settings base can be
read are the child's to answer, and `hello` is where it does.

## `presence.py` — what another extension in the process may ask

```python
PRESENCE_VERSION = 1
KEYS = ("version", "available", "configured", "gpu_uuid", "state", "running", "instance_id", "generating", "source")
def report() -> dict        # never raises; exactly KEYS, nothing else
def forget() -> None        # drop the cached setup; tests only
```

Written for `RJSprod/SD-Neo-ModelSwitchRefiner`, which reads it (by name, and only
once this package is already imported by the host) to keep its llama-server out of
WanGP's VRAM and off WanGP's cores: on the card `gpu_uuid` names it sizes the server to
what WanGP has not needed, stops it when WanGP grows into the reserve it keeps, and caps
the server's processor threads while `running` is true. Its README's *WanGP on the other
card* section is the other half of this contract.

The rules, each of which its suite holds:

* **The keys are closed.** A report carries `KEYS` and nothing else, and no key ever
  names a port, a pid, a secret or a path. The card is its UUID — the identity both
  extensions record and the one that survives every renumbering; the reader resolves it
  against its own picture of the machine.
* **`generating` is three-valued.** `True` and `False` are what the bridge last said,
  through `control.last_hello()` and only while that answer is within `HELLO_TTL`; `None`
  is "nobody has said" — a WanGP without the bridge, or one idle long enough that nothing
  has asked it. A reader that takes `None` for `False` is wrong on the machine this was
  written for.
* **`configured` and `gpu_uuid` are the saved setup**, re-read only when the primary
  config file's size or modification time changed, so a report every two seconds costs no
  JSON parse and a setup that just finished is seen at once. An unreadable or too-new file
  reads as not configured, never as an error.
* **`state`, `running` and `instance_id` are `runtime.snapshot()`**, which is what the tab
  draws: `running` is READY and nothing else.
* **Each part is read on its own.** A runtime that cannot be read leaves the setup in the
  report and the rest truthful; `available` is the one key that is always `True`, because
  a call that reached this function reached the integration.

Suite: `tests/test_wangp_presence.py`.

## `turns.py` — the card lease: another extension borrowing WanGP's card

```python
TURNS_VERSION = 1
LEASE_KEYS = ("version", "lease", "owner", "phase", "reason", "card_uuid", "wanted", "bridge_hold", "expires_in_s", "wangp")
WANGP_KEYS = ("running", "task_running", "queue_length", "jobs_waiting", "vram_free_bytes", "vram_total_bytes")
REPORT_KEYS = ("version", "available", "configured", "card_uuid", "running", "lease", "owner", "phase", "wanted",
               "can_hold", "bridge_hold", "wangp")
PENDING, HOLDING, HELD, RELEASED, EXPIRED, REFUSED   # the phases
LEASE_TTL_SECONDS = 20.0      # unrenewed this long, a lease expires
BRIDGE_TTL_SECONDS = 45.0     # the timer every hold hands the bridge

# for the owner - never raise, return at once, never touch the control plane, never from an ASGI handler
def request(owner, *, purpose="", need_bytes=0) -> record
def state(lease) -> record                  # and renews it
def flush(lease, level) -> record           # "soft" | "hard", only while held
def release(lease, *, reason="") -> record
def report() -> dict                        # exactly REPORT_KEYS, with or without a lease
# for the executor
def gate_closed() -> bool; def gate_owner() -> str | None; def needs_driver() -> bool
def driver_interval() -> float; def drive() -> None           # the one place the lease calls the control plane
```

Written for `RJSprod/SD-Neo-ModelSwitchRefiner`, whose Voice Box can put a text-to-speech
model of eighteen to twenty gigabytes on the card WanGP runs on. Its user's rules are this
module's: the speech request goes NEXT on that card; the WanGP job that is running is never
cut off; the Clipboard's next job waits until the card is given back; the guest may stay warm
while WanGP is idle and gives the card back when WanGP work wants it. It is read like
`presence` - by name, once the host has imported this package - and its side of the contract
is section 6 of that repository's `docs/23-voice-box.md`.

**The phases.** *pending*: a WanGP task of Mini Paint's is still running on the card (the hold
has already been asked for, so WanGP stops after it rather than taking its next task).
*holding*: the bridge has been asked to hold WanGP and has not said the card is clear -
somebody else's task is finishing, WanGP is starting or stopping, another of WanGP's own GPU
processes has the card, the bridge did not answer, or a flush is being done; `reason` says
which. *held*: nothing is running on WanGP's card for WanGP and nothing will start - the
bridge says so, or WanGP is not running at all (and no Clipboard job will start it). The owner
may use the card. *released* / *expired*: the gate is open, and the executor tells the bridge
to resume on its next pass (`bridge_hold` then reads `none`). *refused*: WanGP is not set up,
another Forge on this machine runs it, or it is running and cannot be held - a bridge older
than 1.12.0, or a WanGP build without what a hold needs; `reason` says which.

The rules, each held by a check:

* **The gate closes the moment `request` returns a live lease.** No Clipboard job advances
  through `ENSURING_WANGP`, `COMPOSING`, `WAITING_FOR_CARD` or `SUBMITTING_WANGP`, so none
  starts WanGP and none is handed to it (the executor's `LENT_GATED`), and `outbox.claim`
  hands no page a job (`WAIT_LENT_MS`). The job WanGP is running is followed to its end and
  never aborted. `WAITING_FOR_CARD`'s 60-second "submit anyway" does not reach a held job,
  and a job given back starts that courtesy clock again (behind a bridge older than 1.19.0;
  from 1.19.0 there is no courtesy wait, and jobs of Forge's already in WanGP's queue when the
  lease starts wait there behind the hold, as anything queued in the WanGP tab does).
* **One lease at a time.** A second request by the same owner returns (and renews) the live
  lease; anybody else is refused and told whose the card is.
* **Renew or lose it.** `state` renews; a lease not renewed for twenty seconds expires. The
  owner renews through a render too. The bridge's own timer (`BRIDGE_TTL_SECONDS`, renewed by
  every executor pass) covers a Forge that died.
* **The functions only record and read.** The executor - the one thread allowed to use the
  control plane - drives the lease at the top of every step, and once a second while a lease
  is live and there is no job: hello (can this bridge hold at all), hold (asked, renewed, where
  it stands), flush when one is owed and WanGP is held, resume once the lease has ended. A
  lease change nudges it, cutting a stage's pause short.
* **`flush` is asynchronous.** It returns at once with the lease `holding` ("WanGP's weights
  are being moved off its card"); `held` again means the flush is done - `reason` then says
  what the card has free (`Soft flush done in 1.2 s; 29.8 GB of 31.8 GB is free on WanGP's
  card.`) or why it was refused. An owner measures after `held`, not after `flush` returns.
  With WanGP not running there is nothing to flush and the lease says so at once.
* **Held is never taken back by refusal.** A lease the owner was told was `held` (say with
  WanGP stopped) is not refused if WanGP then comes up unholdable: it says `holding` with
  `bridge_hold: unsupported`, and the gate stays closed until it is released. Phases are not
  monotonic in general - a flush, WanGP started from its tab, a restart (a WanGP run that was
  never asked) and a task that slips past the hold all take `held` back to `holding`.
* **`wanted`** is a Clipboard job waiting for the card (`outbox.card_demand`: a server job in
  `CARD_WAITING`, a page-driven one pending or being sent - not one whose prompt is still being
  written) or WanGP work waiting on the hold (the bridge's `waiter`).
* **`bridge_hold`** is the bridge's own word: `none` (nothing asked, or let go), `holding`,
  `held`, or `unsupported` - WanGP running with a bridge or a build that cannot hold, or,
  with WanGP stopped, an installed bridge older than 1.12.0 (so an owner knows not to stay
  warm on a card WanGP could take back unasked).
* **`wangp`** is the freshest bridge answer: WanGP running, a task on the card, WanGP's queue
  length, the Clipboard jobs waiting, and the card's free and total bytes as the driver
  reports them; any of them `None` when unknown. With WanGP stopped `task_running` is `False`.

The bridge's half is the next section. Suites: `tests/test_wangp_turns.py` (the lease, both
gates, the control client) and `tests/test_wangp_hold.py` (the bridge).

## Bridge 1.12.0: `hold`, `resume`, `flush`

Three operations on the authenticated control plane, additive (`CONTROL_VERSION` stays 1) and
advertised in hello as `capabilities.hold`, so an older bridge is recognised rather than
refused - it answers everything else as before. `hello` gains `worker`, `task_running`,
`active_client_id` (only when it is one of Forge's execution ids), `queue_length`, `hold`,
`waiter`, `vram_free` and `vram_total`; every hold answer carries the same seven activity
fields plus `hold`, `claim`, `busy_with`, `expires_in_s` and, for a flush, `flushed` and
`parts` (`protocol.normalize_hold_answer`). The state machine is `hold.py`; every WanGP
internal it touches is a method of `compatibility.py`, read live out of `sys.modules`, never
imported and checked for before use.

* `hold {lease, ttl_s, label}` sets WanGP's between-task pause flag (`queue_paused_for_edit`,
  which WanGP's worker checks before taking each task) and re-asserts it every 0.1 s (WanGP's
  own edit feature clears it). While no generation worker exists it takes the idle claim on
  WanGP's GPU lock (`try_acquire_GPU_ressources`, named `label` in WanGP's own "waiting for
  <name> to release GPU resources"), so a run started from the WanGP tab waits; it never asks
  for the claim while a worker exists, so it can never suspend a run. A claim refused by the
  run flag a crash leaves set falls back to the flag alone; one refused by another of WanGP's
  GPU processes keeps the hold `holding`, naming it. Answers `holding` while a task is running
  (the task marker `api_active_queue_task` where WanGP has it; the worker's own "paused"
  status and its loop's state where it does not) and `held` otherwise. A hold for a new lease
  takes the old one over without letting go. Not renewed within `ttl_s` (5 to 300 s), it lets
  go by itself.
* `resume {lease}` undoes it in reverse order: the claim, then the flag - and the flag only if
  the hold set it (an edit that had it set before keeps it). A lease not held is `resumed:
  false`, changing nothing.
* `flush {lease, level}`: `soft` moves the video model and the prompt enhancer off the card
  (`unload_all`), releases every GPU resident through its own callback, unloads the extensions'
  offload objects and empties the allocator's cache - weights stay in RAM. `hard` then runs
  `release_model()` inside `model_unload_guard()`, so the next task reloads from disk.
  Refused while a task runs (`HOLD_TASK_RUNNING`); hard also while a run is paused between
  tasks (as WanGP's own Unload is), where WanGP preloads its model at start and would wait for
  ever for a released one (`FLUSH_HARD_REFUSED`), and on a build without the guard
  (`HOLD_UNSUPPORTED`). A flush renews the hold, and the timer cannot run out under it.

The one window: WanGP's edit clearing the flag between two re-assertions (at most 0.1 s) can
let its worker - which looks every half second - take the next task. The hold then says
`holding` again until that task ends, and the lease reports it; WanGP's plugin API has no
hook before a task that could close it.

## Bridge 1.14.0: the prompt

One more page operation, additive (`PROTOCOL` stays 5) and advertised in READY as
`capabilities.prompt_edit`, true when the build handed over WanGP's `prompt` box. The
parent sends `PROMPT_REQUEST` with `{}` (a read) or `{prompt}` (a write);
`protocol.normalize_prompt_edit` is the rule on both sides: a missing or null `prompt` is
a read, a string is a write with its line endings made `\n` and `clean_prompt`'s control
characters removed and **nothing else touched** - not stripped, and an empty string is a
prompt cleared, because this is somebody typing in a box - anything else
`REQUEST_INVALID`, over `PROMPT_MAX_CHARS` `PROMPT_TOO_LONG`, never cut. The page script
refuses those two on the spot (nothing clicked) and otherwise submits `{op: "prompt",
edit}` through the request box and the trigger like every operation; the plugin's
`prompt` reads the box generation reads - `wizard_prompt` while `wizard_prompt_activated_var`
is `on`, `prompt` otherwise, the choice a queue request makes - from the event's own
inputs, and a write is that box's output value. The answer, `PROMPT_RESULT`, carries
`prompt` (what the box holds afterwards), `wizard` and `written`. A write keeps no
admission record, so a queue request right after it is not `QUEUE_BUSY`, and a queue
overlay still pending meanwhile puts back only a box that still holds its own text, so a
written prompt is left alone. A page prompt over the ceiling is not read out
(`PROMPT_TOO_LONG`): it could not be written back. WanGP's console line says `prompt:
read` or `written`, how many characters and which box, never the text.

**It holds nothing open.** Forge's page sends a message into the frame and gets one back;
`prompt()` and `setPrompt()` make no request, open no stream and set no repeating timer
of their own, and each `ask` has its deadline (`PROMPT_TIMEOUT_MS`, 10 s on screen). In
the WanGP page each read or write is one Gradio event like every other bridge operation:
on Gradio 5.29 (WanGP's pin) a `POST /gradio_api/queue/join` and its
`/gradio_api/queue/data` result stream, which Gradio closes as soon as the event has
answered - about 60 ms on a 5.29 page carrying the real bridge controls, event, page
script and plugin handler, driven in Chromium on 2026-10-26 (four reads and writes, the
real prompt box written, an empty box clearing it). At rest the only thing open on that
page was Gradio's own `/gradio_api/heartbeat/<session>`, there from the page's load
before any prompt operation: WanGP's, as it always was (the session guard's subject),
and not this operation's. `prompt_checks` holds the parent's half: no stream, no
request but the journal's own plain POST, nothing pending.

## Bridge 1.15.0: the studio

SD-Neo-ModelSwitchRefiner's assistant has three modes since 2026-10-26 (its
`docs/22-forge-assistant.md`, §3.39 and §3.40): Normal, Focused (three presses) and, on
this tab, **Super Focused** (four) - the focus root (`forge-assistant-focus-root`) with one
more class, **`forge-assistant-wangp-studio`**. A switch to another tab in super focus takes
both classes off this panel, as focus moving away always has, and a switch back while focus
lasts puts both on again: the tab hears whole, then compact and studio, and needs nothing
of its own for it. That class is the contract; renaming it on
either side leaves super focus showing the compact page with nothing said.

The tab (`browser/minipaint_wangp.js`): `wantedLayout()` is `"studio"` while
`studioPanel()` finds both classes on the panel, `"compact"` while only focus's,
`"whole"` otherwise, heard by the same attribute observer. To a bridge whose READY said
`capabilities.layout_studio`, `layout()` sends `LAYOUT_STATE` `{compact, studio}`; to one
that did not (older than 1.15.0) it sends `{compact}` exactly as before - compact for a
studio asked - and the journal says once that super focus shows the page compact until the
bridge is reinstalled. Each request has its id, and the page's answer to the last one is
written into `state().layout` (`shown`, `missing`); an answer to an earlier request is
nobody's. The journal says when the answer is less than was asked.

The vocabulary (`protocol.py`, both copies): `normalize_layout` gives `{compact, studio}`,
`studio` only for a real `true` and a studio compact as well. **`LAYOUT_RESULT`**
(page to parent, once per request, under its id) carries `{layout, hidden, missing}`:
`layout` one of `LAYOUTS` (`whole`, `compact`, `studio`; anything else reads as `whole`),
`hidden` the parts taken out (0 for whole), `missing` one of `LAYOUT_MISSING` - `form` (no
generator form: the page stays whole), `prompt` (no prompt box: the page stays compact),
`actions` or `progress` (a studio without WanGP's Generate bar or its progress), `error`
(a failure put the page back whole) - or nothing. `normalize_layout_result` is the
parent's reading; nothing waits on the answer.

The page (`bridge_js.py`): from the compact layout's anchor, the generator form's row is
the nearest `.row` around `#wangp-gallery-tabs` whose child holding them has a `.column`
before it - WanGP's settings column, then its actions column. Kept, by what WanGP itself
names: the run of the settings column's blocks from the one holding
`#wangp-prompt-advanced` to the one holding `#wangp-prompt-wizard` (`STUDIO_PROMPT_IDS`,
wgp.py's `PROMPT_ADVANCED_ELEM_ID` and `PROMPT_WIZARD_ELEM_ID`; the wizard's variables are
between them), and in the actions column the block of class `wangp-settings-actions`
(WanGP's action bar: Generate, its live controls while it generates, Add to Queue), the
block of class `wangp-progress-container` (its progress) and the gallery tabs. Nothing
moves. Since 1.15.1 (1.15.0 put the action bar and the progress under the prompt, in its
column, and the gallery alone in the other) the row is made a grid (`display: grid`, the
whole width, `grid-template-columns` `<share>fr 12px <1-share>fr`); the settings column is
the first column, across every row (`grid-row: 1 / -1`), a flex column with everything in
it but the prompt's blocks taken out and those at their own height; the actions column is
`display: contents`, so its kept blocks are the grid's items in the third column - the
action bar, then the progress, then the gallery tabs, one to a row, the gallery's against a
last `minmax(0, 1fr)` row. The prompt's box is as tall as its column: the studio writes a
height on the row as `--minipaint-studio-prompt-height` (`STUDIO_PROMPT_HEIGHT_PROPERTY`) -
the room left under the prompt's last block, measured against where the gallery ends - and
a rule of its stylesheet gives every prompt box in the settings column that height,
`!important`, with no `max-height` or resize and `overflow-y: auto`: a stylesheet rule,
because Gradio writes the box's height inline as it is typed in, and that is not the
studio's to overwrite. The box is never less than `STUDIO_PROMPT_MIN_PX`. The studio is
fitted again on a window resize and when anything it does not size changes size - the
action bar (WanGP's live controls in Generate's place), the progress, the prompt's blocks
(the wizard's box shown for the plain one) - through one `ResizeObserver`, one animation
frame later, writing only what changed. The action bar is `position: static` and loses
its floating look (WanGP's script floats it otherwise). `#gallery` under the anchor is given the height the window leaves it once the
page is at its top - what is above it, what its tab holds under it and every ancestor's
bottom padding, border and margin come off - at least `STUDIO_GALLERY_MIN_PX`. Every other
block of the two columns, every sibling around the form up to the tab's own column (those
before it in that column are the compact layout's already) and Gradio's footer are taken
out the compact layout's way, marked `settings`, `details`, `around` and `footer`. Every
declaration on a kept element is inline `!important`, recorded with the value and priority
it replaced and whether the element had a style attribute at all, and put back in reverse
order; the kept elements are marked `data-minipaint-studio` (`row`, `settings-column`,
`actions-column`, `prompt`, `actions`, `progress`, `gallery`, `media`); `<html>` says
`data-minipaint-layout="studio"`. A part the layout took out is not a reason a set of the
bridge's controls is not the live one (`surroundingsDisplayed` skips an element marked
`data-minipaint-chrome`): the studio hides the image prompt column WanGP placed them in.

The divider is the one element of the bridge's own (`data-minipaint-studio="divider"`,
`role="separator"`, its look in `<style id="minipaint-bridge-studio">`): dragged with any
pointer (captured), moved 2% with the arrow keys and 10% with Shift, to its bounds with
Home and End, back to `STUDIO_SPLIT` with a double click; the share is held between
`STUDIO_SPLIT_MIN` and `STUDIO_SPLIT_MAX` and so that neither column is narrower than its
minimum (`STUDIO_PROMPT_MIN_WIDTH_PX` 200, `STUDIO_GALLERY_MIN_WIDTH_PX` 280), and kept in `localStorage["minipaint-wangp:studio-split"]` - the WanGP page
is on Forge's origin - as a convenience. A press on it is not a touch of WanGP's form.
Under `STUDIO_STACK_BELOW_PX` (520 since 1.15.1, a phone's page: a Fold 7's inner screen
at 120% is about 690 px and keeps two columns; 1.15.0 stacked under 720) the columns stack -
the prompt, its box `STUDIO_PROMPT_STACKED_SHARE` (30%) of the window, then the action bar,
the progress and the gallery at 60% of the window - with no divider. A studio starts at the
page's top (stacked, at the prompt), and leaving it scrolls the page back to where it was,
read before anything was taken out and put back once everything is shown again.
No prompt box yet: compact meanwhile, the same bounded looks, then compact with
`missing: "prompt"`. Measured on Gradio 5.29's own markup of WanGP's Media Generator page,
form and all (`tests/wangp_studio_gradio_5_29.html`), by
`check_super_focus_makes_the_wangp_page_a_studio` - the shape, the box ending where the
gallery does, typed past its height under Gradio's inline height and a theme's cap, the
action bar grown, two columns at 700 px and stacked at 480, the scroll - with thirteen
mutations; watched on a live 5.29 page with WanGP's own stylesheet and page script through
a generation, 1.15.0 once and 1.15.1 at 1400, 680 and 400 px.

## Bridge 1.20.0: the studio's conversation

2026-12-08, of Super Focused: "I want a new view" - WanGP's prompt, the conversation with
the language model, the LoRAs, the gallery, the queue and its history and Generate, the
left column scrolled to its end before the right, as Txt2Img's split view - and then "I
would like the ability, from this view, to set the first frame, last frame, or reference
image. Additionally, the prompt should only take one image ... i should have option to
select which (if any) are used in the prompt to LLM"; "Make the queues collapsible as
well." The conversation is SD-Neo-ModelSwitchRefiner's (`javascript/forge_assistant_studio.js`,
its `docs/22-forge-assistant.md` §3.68); this bridge keeps a room for it and lays the rest
out, and this tab says when there is one.

**Offered** as `capabilities.studio_chat` in the hello (`compatibility.py`,
`plugin_info.json`), beside `layout_studio`. A bridge without it (1.15.0 to 1.19.x) lays out
1.15.1's studio, and the tab announces no room.

**The page** (`bridge_js.py`), replacing 1.15.1's arrangement and keeping its rules - nothing
of WanGP's moves, every declaration inline `!important`, recorded and put back in reverse,
the parts marked `data-minipaint-studio`, `<html data-minipaint-layout="studio">`, the
vocabulary of `LAYOUT_RESULT` unchanged. The row is a one-row grid of the settings column,
the divider and the actions column, both columns `position: sticky`, `align-self: start`,
flex columns whose kept blocks are ordered by `order`: on the left the prompt (its box
`STUDIO_PROMPT_SHARE` of the window, no more than `STUDIO_PROMPT_MAX_PX`, no less than
`STUDIO_PROMPT_MIN_PX`), **the room** (`chat`), the blocks before the prompt holding WanGP's
image galleries (`inputs`, `.adv-media-gallery`: the image prompt column's two the first
and last frames, any other the references), the sizes (`sizes`: from the block holding
`.resolution-picker-row` to Advanced Mode's tabs or `.wangp-settings-tools`, Advanced Mode's
switch left out) and the LoRAs (`loras`: the block holding Wan2GP_lora's
`.wgp-lora-browser-host` or, without it, WanGP's `wangp-<tab>-lora-multipliers` box, lifted
out of Advanced Mode's tabs - every level above it shown, its siblings and the tab strip
taken out, and both re-asserted by a `MutationObserver`, because Gradio writes a tab panel's
`display` inline whenever a tab is chosen); on the right the gallery, **the queue** (the block
holding `#queue_html_container`), **the Queue History** (the block holding
`.wgp-queue-history`) - both their own accordions, opened and folded as ever - the progress,
and the action bar, `position: sticky` at the window's foot. The one scroller's plan
(`scrollPlan(left, right, room, hold)`, Txt2Img's): `room` is the window less the row's top
and the page's own bottom padding under it (`trailing`), the left column is held where its
foot meets the view's (`top`) and the row given the least height both phases need
(`min-height`), so a scroll moves the left column until its end, then the right, never both.
The room and the gallery are given the height the window leaves them (`fitColumns`), fitted
again on a resize and whenever a kept part changes size (one `ResizeObserver`).

**The room** is the one element of the bridge's own in the left column: a `div`,
`data-minipaint-studio="chat"`, `role="region"`, `aria-label="Conversation"`, a flex column,
`overflow: hidden`, at least `STUDIO_CHAT_MIN_PX` tall. It is kept aside when the studio
ends (`studioSlot`) and is the same element in the next studio, so what was drawn in it can
be drawn again; it is out of the page while there is no studio. Nothing of WanGP's is in it.

**A phone's pages.** Under `STUDIO_STACK_BELOW_PX` the studio is one page at a time - **Chat**
(the room), **Prompt** (the prompt, the frames and references, the sizes, the LoRAs) and
**Watch** (the gallery, the queue and its history) - from a bar of the bridge's own
(`data-minipaint-studio="pages"`, fixed along the top), the page on `<html>` as
`data-minipaint-studio-page` and kept in `localStorage["minipaint-wangp:studio-page"]`; the
progress and the action bar are fixed at the window's foot on every page, and a dot on Watch
(`data-minipaint-studio="badge"`) says the gallery gained a picture while another page showed
(a `MutationObserver` on the gallery), taken off by Watch.

**The page object** gains two functions: `window.__minipaintBridge.studioChat()`, the room
while a studio shows it, else `null`; and `studioImages()`, `[{kind, index, label, src}]` -
each picture in a gallery of the `inputs` part that WanGP's page shows, `kind` `first` or
`last` for the first part's first and second galleries and `reference` for any other,
`index` its place in its gallery, `label` the page's words ("First frame", "Last frame",
"Reference 2"; a number after a frame's word when its gallery holds more than one), `src`
the thumbnail's address, each once. Shown means shown by WanGP - Gradio's `hidden`/`hide`
classes or a `display: none` on the gallery or a block round it up to its part
(`outOfPage`) - never the studio's phone pages, whose rule is on the part: a phone's Chat
page hides the frames and they are still what the conversation can be shown.

**The tab** (`browser/minipaint_wangp.js`): `S.studioChat` from the hello's `studio_chat`
(with `layout_studio`); after every `LAYOUT_RESULT`, every `layout()` and a detach,
`announceStudio()` asks the page object for its room and, when it is not what was last said,
dispatches **`minipaint:wangp-studio`** on the Forge document with `{open, room}` and writes
a `studio:` line in the journal. Two functions join `window.minipaintWanGP`:
**`studio()`** -> `{open, room, offered}`, and **`studioImages()`**, the page's list kept to
the three kinds, a `src` that is a string (no longer than 4,096 characters) and a label of at
most 60. `state().layout` gains `room`. Nothing here waits on an answer or holds anything
open; the sibling reads the pictures off the page now and then while the studio shows.
Renaming the event, a function or a key of the answers leaves that extension's studio
without its conversation, or without Show the model, with nothing said.

Measured on Gradio 5.29's own markup of WanGP's Media Generator form with its image
galleries, sizes, Advanced Mode's tabs, LoRAs, Queue Management and Queue History
(`tests/wangp_studio_gradio_5_29.html`, regenerated against Wan2GP 9905f0d and 58c475d) by
`check_super_focus_makes_the_wangp_page_a_studio` (57: both columns' shape, the walk of the
two phases a step at a time, a tall queue, Gradio choosing another of Advanced Mode's tabs,
the pictures read and a hidden end frame passed over, the room kept from one studio to the
next, a phone's three pages, the dot, the pictures on the Chat page, a page with no image
inputs, with twenty-two mutations); the tab's half by `layout_checks` in
`tests/test_wangp_protocol.py` (the room announced once a change, only by a bridge that
offers it, the pictures' shape, with four mutations). Not run against the user's WanGP.

## Bridge 1.21.0: the gallery's video

2026-12-09: "I think it would be a nice feature in super focus mode that we can also choose
the video currently selected in gallery as input for the LLM", and, once its cost was known,
"yes to all". The conversation is SD-Neo-ModelSwitchRefiner's: its studio offers **Video…**
while the gallery shows a video, opens its trimmer on it and sends the part chosen as a clip
(its `docs/22-forge-assistant.md` §3.71 and `docs/07-llm-studio.md` §66). This bridge says
which video the gallery shows, and this extension says which file that is.

**Offered** as `capabilities.studio_video` in the hello (`compatibility.py`,
`plugin_info.json`), beside `studio_chat`; the tab reads it only with `studio_chat`. A bridge
without it answers nothing, and the sibling's studio offers no Video….

**The page object** gains `window.__minipaintBridge.studioVideo()`: `{src, seconds}`, or
`null` for a gallery with no video. `src` is the address the gallery plays it from (the
`<video>`'s `currentSrc`, else its `src`, else a `<source>`'s; a `blob:` address is none),
`seconds` its `duration` when it is a positive number, else 0. Which video: the one the
gallery plays over its strip (`.preview video`), else the one chosen in its strip
(`.thumbnail-item.selected video`), else the newest - the strip's last, which is where WanGP
puts a new result; a picture newer than the last video leaves that video the newest. Read off
the gallery the studio marked (`studio.media`), else `#gallery`. Nothing is fetched, decoded
or played here.

**The tab** (`browser/minipaint_wangp.js`): `S.studioVideo` from the hello (with
`studio_chat`), and **`minipaintWanGP.studioVideo()`** -> `{src, name, seconds}` or `null`:
`null` with no studio open (`S.studioSlot`) or behind a bridge that does not say; `src` the
page's address, at most 4,096 characters; `name` the file's own name, read from the path the
address names (`.../file=<path>`, decoded, the last part, at most 120 characters, *WanGP's
video* when there is none); `seconds` as the page gave it, else 0. An answer that is not an
address is `null`.

**The file** is this extension's to name: **`minipaint_neo.wangp.studio.video_file(src)`**,
read by name by the sibling (`mc_wangp.studio_video_file`), as `presence.report()` is. An
address names a file at most and never chooses one: what is answered is a video in WanGP's
own outputs folder (`clipboard.outputs.folder()`) or `None` -
- the path the address names (Gradio's `.../file=<path>`, decoded), when it is a video
  inside that folder, links and `..` followed before it is asked;
- else the newest video in that folder with the same file name, since Gradio may serve a copy
  from its own cache under another path;
- else `None`. A path outside the folder is never read, whatever the address says.

It never raises, never writes, moves or deletes, and logs nothing: not the address, not a
path, not a name. The sibling reads the file where it is, as a source to cut a clip from, and
never copies or removes it.

Renaming `studioVideo`, a key of its answer, `video_file` or the module leaves the sibling's
studio without Video…, or its trimmer without WanGP's file, with nothing said.

Checked by `tests/test_wangp_studio.py` (the address's path, the folder and its links, a copy
found by name, the newest of two, the suffixes, failures, nothing logged); by
`check_super_focus_makes_the_wangp_page_a_studio` in `tests/browser_intercept.py` on Gradio
5.29's markup of WanGP's gallery (the one played, chosen and newest, a picture newer than the
last video, a gallery of pictures, with two mutations); and by the `studioVideo` scenario in
`tests/test_wangp_protocol.py` (no studio, the capability, the name, an answer that is not an
address, after the studio ends, with three mutations). Not run against the user's WanGP: if
the studio offers no Video… while WanGP's gallery plays one, the hello's
`capabilities.studio_video` (a bridge to reinstall) and `minipaintWanGP.studioVideo()` are the
first things to look at; if the trimmer says the video is not one of WanGP's outputs, where
WanGP's outputs folder is (`clipboard.outputs.folder()`) is the next.

## Bridge 1.16.0: a save is seen to land

`FORM_FLUSHED` gains `commits`, on the press's answer and on every probe's: an
integer, how many times WanGP has recorded this model's form
(`service.record_model_form`) since the bridge began counting, process-wide.
The bridge wraps the service's own method on its one instance the first time
it is asked (`Compatibility.commit_count`, `CommitCounts`), passes WanGP's
call through exactly as made and counts only once the record is written; the
wrapper carries its counts (`_minipaint_commits`), so a reloaded plugin reads
them rather than wrapping a wrapper. It is absent - and the parent reads the
fingerprint as before - when there is no service or no such method, or the
instance will not take the wrapper. The page keeps it only as a count
(`onFormFlushed`), and WanGP's console line for a flush says the outcome and
the count, never the fingerprint. The parent's own bundle reads either shape.

And the control plane gains `validate` (`CONTROL_VALIDATE`, offered as
`capabilities.validate` in the hello): would WanGP take this job? The request is
a submission's (`normalize_execution_request`), so the job checked is the job
that would be sent. `Executor.validate` builds the task `submit` would queue
(`_prepare`, quiet) and takes WanGP's queue loader's own steps on a copy of it -
`_extract_model_type`, `_load_task_attachments` (requested as globals beside
`validate_task` and `_task_has_path_attachments`), then `validate_task(task,
state)` with the state the shared record lives in (`Compatibility.shared_state`)
- and queues and records nothing. The answer, `normalize_validate_answer`, is
`{ok, checked, valid, error, diagnosis}`: `checked` False ("could not ask": no
`validate_task`, or a picture with no loader to open it) is never valid; `error`
is WanGP's own sentence when it ran and refused, scrubbed and at most
`VALIDATION_ERROR_MAX` characters; an exception inside WanGP's steps is a refusal
in its words, as the loader's own failure would be. WanGP's console line for a
check names the model, never the prompt. And the tracker fails a task WanGP's
loader skipped at its next look, `WANGP_VALIDATION_REFUSED` with WanGP's reason
(`admission.refusal_reason`, from `gen["queue_errors"]`), rather than after the
minute's grace as a task that never arrived.

## Bridge 1.22.0: a running task's progress

**What it is for.** Conversation+'s card for a WanGP macro (ModelSwitchRefiner's
`mc_plus_jobs`, which asks `macros.status()` every two seconds) shows how far the video has got,
not only that WanGP is generating.

**The contract.**

* The control hello carries `capabilities.progress: true`; a hello without it reads `false`
  (`normalize_control_hello`, in both copies of the shared block).
* A ledger record whose state is `running` carries `progress`
  `{step, steps, fraction, text, elapsed}` (`protocol.normalize_progress`, in both copies);
  every other record carries `None`, and so does every record of an older bridge. `step` and
  `steps` travel together, whole, the count from 1 to 100000 and the step never past it;
  `fraction` is in [0, 1] and is the step over the count whenever both are known; `text` is one
  printable line of at most 120 characters; `elapsed` is seconds, from 0 to a week. A value of
  any other shape is dropped, never guessed at.
* The bridge's tracker (`execution.Executor._progress`, every pass, while the task is at the head
  of a running loop) reads WanGP's shared `gen`: `progress_args` as `[(step, total), status
  text, ...]` - a share done in [0, 1] may stand where the pair is - and a status line in
  `progress_status`, else `status`. **These shapes are remembered from WanGP's wgp.py, not
  checked against its source** (`compatibility.PROGRESS_KEYS`). A key still holding the very
  value it held when the task was first seen running is the task before's last word and counts
  for nothing until it moves; the last value read is kept when WanGP's own page takes it away
  after drawing it; WanGP's words go through the bridge's scrub first, so no path reaches a
  record. `elapsed` runs from the first pass that saw the task running.
* Forge keeps the latest `progress` on the job while it is `wangp_generating` (`record_execution`)
  and writes and reads none on a job in any other state (`outbox._save`, `_normalize`).
* WanGP's console says once a task, with key names only, never a value:
  `progress: <id> WanGP reports steps (progress_args)` the first time it reads steps (or
  `... reports a share done, no steps`), or, for a task that stopped running without any,
  `progress: <id> WanGP reported no steps (<the keys WanGP wrote while it ran, or none of
  them>); elapsed time only`.

**Where to look first if it misbehaves.** That `progress:` line. *Reported no steps (none of
progress_args, progress_status, status)* means WanGP writes its progress somewhere else, or not
into the shared `gen` - the remembered names are wrong for that WanGP; *no steps
(progress_args)* means it writes them in another shape. Checked against a stand-in of WanGP's
`gen` (`tests/test_wangp_control.py`, `progress_checks`), never against the user's WanGP.

## Bridge 1.19.0: every job of Forge's in WanGP's queue at once

**What it is for.** The Clipboard hands WanGP each job the moment it is ready, the way WanGP's own
Add to Queue does during a run, instead of one at a time (the user's word, 2026-11-20: "The
clipboard queue was not intended to replace that, only give me a visual if we somehow failed to
add to wan2gp queue"; `SERVER_EXECUTION.md` §3 has the whole of it). Nothing in how a task is
submitted changed - 1.17.0's inline slot and `load_inline_queue` already join a running
generation. What changed is which files a finished task is credited with.

**The contract.**

* The control hello carries `capabilities.queue_many: true`. Forge reads it once per WanGP
  process (`executor._takes_many`, keyed on the runtime's instance) and hands such a WanGP every
  job at once, in press order; a hello without it - every bridge before 1.19.0 - reads `false`
  (`normalize_control_hello`, in both copies of the shared block), and Forge keeps to one job at
  a time, start to finish, with the minute's courtesy wait in `WAITING_FOR_CARD`.
* A finished task's `generated_files` are the files WanGP's gallery (`OUTPUT_KEYS`) gained while
  **that task ran**: from the first tracker pass that finds it at position 0 of a running loop
  (`gen["in_progress"]`), excluding every path the gallery listed at that pass, and with each
  file's mtime no older than that pass less a second. While the task waits, every pass moves
  both the time and the list, so a task WanGP runs entirely between two passes is still not
  credited with what it waited behind. Before 1.19.0 the floor was the task's submission and
  nothing was excluded: right while one of Forge's tasks is in WanGP's queue at a time, and
  wrong - the third of three claimed all three videos - once several are.
* Forge's `reached_wangp` on a job is set from the record only at `queued`, `running` or `done`;
  the Clipboard's Queue stops listing a job from then on.

**Where to look first if it misbehaves.** Each `execute <id>: finished with N file(s)` line in
WanGP's console: a task credited with more than its own file means the gallery list was
replaced while it ran (a WanGP that rebuilds `file_list` rather than appending to it), and one
with none, that WanGP added its file after it removed the task from the queue. Checked against
a stand-in of WanGP's queue and gallery (`tests/test_wangp_control.py`, `many_queued_checks`),
never against the user's WanGP.

## Bridge 1.18.0: a file's prompt and LoRAs alone

**What it is for.** View Outputs' **Send prompt & LoRAs**: "just the prompt and the LoRa sent to
wan2gp ... It should just override it." The video's prompt and LoRAs, with their multipliers,
replace the page's - every LoRA, so a video with none leaves the page with none - and nothing
else on the page changes: not its model, not a setting, not a picture.

**The request.** The settings load's own (`SETTINGS_REQUEST`, the same reference handoff, the
same `PROTOCOL` 5) with one more key, `only`, set to `SETTINGS_ONLY_PROMPT_LORAS`
(`"prompt_loras"`). `normalize_settings_request` (in both copies of the shared block) reads it:
absent, `None` or empty is the whole load it always was, with nothing added to the request;
`"prompt_loras"` is kept; anything else is `REQUEST_INVALID`, never a whole load. The parent sends
it only to a bridge whose READY said `capabilities.prompt_loras`: a 1.17.0 bridge reads the
handoff id alone and would load everything, so `loadPromptAndLoras` refuses with
`BRIDGE_COMPONENT_INCOMPATIBLE`, its sentence saying to reinstall, without saving the form or
asking. The page script in the frame passes `only` on as it came when it is a non-empty string
and leaves it out otherwise; the plugin decides what it means.

**The capability.** `prompt_loras` is true when the build handed over WanGP's
`get_settings_from_file`, `get_model_settings` and `set_model_settings`, and the
`refresh_form_trigger` component (`Compatibility.prompt_loras_loadable`). `get_default_settings`
and `check_loras_exist` are asked for too and used where they are handed over.

**What the plugin does** (`MiniPaintBridge._prompt_and_loras`), read against Wan2GP's `wgp.py` on
its main branch on 2026-11-19, never run against a real WanGP:

1. the note and its file proved as for the whole load (`handoff.resolve_reference`);
2. `get_settings_from_file(state, path, True, False, True, skip_validate_settings=True)` - the
   first step of WanGP's own Load Settings, with no defaults merged in, the LoRAs resolved for
   the page's model where the file's model is one WanGP calls compatible with it
   (`switch_type_if_compatible`); a file it reads nothing from (or with neither a prompt nor
   LoRAs) answers `loaded: false` with WanGP's reason when it kept one, and writes nothing;
3. the page's own model (`page_model`) and its saved settings (`get_model_settings` - the form on
   screen, which the parent has just asked WanGP to save; `get_default_settings` for a model with
   none yet, or nothing), with `prompt`, `activated_loras` and `loras_multipliers` replaced by the
   file's (`loras_multipliers` emptied when there are no LoRAs), written back with
   `set_model_settings`;
4. `refresh_form_trigger` written with the time, which WanGP's own chain answers with
   `fill_inputs` - the form filled again from the saved settings, with no save first - and, on the
   Media Generator's form, the main tabs put on it, as for the whole load. `model_choice_target`
   is never written: the model is not switched.

**The answer.** `{loaded, model_type, switched: false, only: "prompt_loras", loras,
missing_loras}`: `loras` counts the LoRAs that went in and `missing_loras` the ones WanGP's own
`check_loras_exist(page_model, [lora])` - nothing downloaded - says the model's LoRA folder does
not have (a LoRA with a known address is not missing; WanGP fetches it when it generates).
`normalize_settings_result` reads `only` only in the vocabulary, `loras` and `missing_loras` only
as whole numbers from 0 to `SETTINGS_LORAS_MAX` (999), both 0 for a whole load or nothing loaded,
the missing never more than went in, and `switched` false whenever `only` is set. WanGP's console
line says how many LoRAs went on which model and how many are missing, never the prompt, a LoRA
or the file.

## Bridge 1.17.0: a file's settings loaded into the page; the save keyed to the page; a queue that joins

**The settings load.** One more page operation, additive (`PROTOCOL` stays 5) and advertised
in READY as `capabilities.settings_load`, true when the build handed over WanGP's
`load_settings_from_file` and both components its answer is written to,
`refresh_form_trigger` and `model_choice_target` (`Compatibility.settings_loadable`); the
main tabs (`main_tabs`) are optional. It is View Outputs' **Send to WanGP**, and no path ever
crosses the browser:

1. `POST /minipaint-clipboard/output/{id}/settings` (a plain `def` route, signed in): the
   output's opaque id becomes the file through `outputs.path_of`, and only one WanGP's loader
   reads settings from is taken (`protocol.SETTINGS_FILE_SUFFIXES`: `.mp4`, `.mkv`, `.mov`,
   `.png`, `.jpg`, `.jpeg`, `.webp`; anything else `409 OUTPUT_NO_SETTINGS`, an unknown id
   `404 CLIPBOARD_ASSET_UNKNOWN`). `handoff.write_reference` writes a **reference note** in
   the handoff root - `<id>.ref.json`, `{"path", "written"}` and nothing else, at most
   `MAX_REFERENCE_BYTES` (4096), whole or not at all, under a new id of the picture's grammar -
   and the answer is `{ok, handoff_id}`. `discard` removes a note with the picture of the same
   id, and the sweep takes a stale one at the next start like a picture.
2. `minipaintWanGP.loadSettings(handoffId)` (the WanGP tab's bundle): a 32-hex id or
   `REQUEST_INVALID`, no bridge session `IFRAME_NOT_READY`, no `settings_load`
   `BRIDGE_COMPONENT_INCOMPATIBLE` - nothing asked in any of the three. Then one bounded save
   of WanGP's form, the one a send makes (`flushForm`, `SEND_POLL_BUDGET_MS`), because
   WanGP's own *Load Settings From Media File* runs `validate_wizard_prompt -> save_inputs ->
   load_settings_from_file` and one event cannot save and load (the load's model switch
   carries `ignore_save_form`, which a save chained behind it would consume); the load goes
   ahead whatever the save answered. `SETTINGS_REQUEST {handoff_id}` follows
   (`SETTINGS_TIMEOUT_MS`, 20 s on screen), and `SETTINGS_RESULT` is read by
   `normalize_settings_result`'s rules: `loaded` only in as many words, `model_type` only in
   the model grammar, `switched` only beside `loaded`, a refusal's code kept. Resolves, never
   rejects. Switching Forge to the WanGP tab is the caller's (`switchToWanGP`), and View
   Outputs does it only on `loaded`.
3. The plugin's `settings`: `normalize_settings_request` reads `handoff_id` and nothing else;
   `handoff.resolve_reference` proves the note (a regular file, never a link, no larger than
   the limit, directly in the root, JSON naming an absolute path with no NUL and one of the
   suffixes) and the file it names (a regular file, never a link) - `HANDOFF_NOT_FOUND` for
   what has gone, `HANDOFF_INVALID_ID` for everything else, and the detail an `OSError`'s
   type alone, since its text is the path and the detail is printed in WanGP's console. Then
   WanGP's own `load_settings_from_file(state, path)` on this page's state - the settings,
   and for a video the source pictures it embeds, put in the state by WanGP - and its answer
   written where its own chain writes it: `refresh_form_trigger` (a time string: the page's
   own model, the form filled again), `model_choice_target` (`model|time`: another model,
   whose switch fills the form), and, on the Media Generator's form (`active_form` `add`),
   `main_tabs` `{"selected": "media_gen"}` so a page left on another of WanGP's apps shows
   them; the Edit form, editing a queued task, keeps its tab. A file WanGP reads nothing from
   answers `loaded: false` with WanGP's reason when it kept one (`_last_settings_file_error`)
   and writes nothing. A loader that raises is `INTERNAL_ERROR` with its type; a page whose
   state was not handed over is `BRIDGE_COMPONENT_INCOMPATIBLE`. WanGP's console line names
   the model and whether WanGP is switching, never the file.

**The save keyed to the page.** Every bridge before 1.17.0 keyed its flush's save on
`current_model_type()`, which read a `gen["model_type"]` WanGP has never written and then a
module global only a non-default install ever bound, until WanGP stopped binding it on
2026-10-25, so on a real WanGP every flush answered
`unavailable` and saved nothing: every press and every *as you change* save ran at the form
WanGP had last saved by itself. The tests passed because they planted `gen["model_type"]`
themselves; they no longer do. The flush now saves under the page's own model
(`page_model`: `get_state_model_type` of the event's state, the key `save_inputs` records
under, the edited task's on the Edit form), and `current_model_type` falls back to WanGP's
own `server_config["last_model_type"]`.

**A queue that joins.** Wan2GP's API (since 9905f0d) puts a task in the service's inline slot
under `shared.api_webui._INLINE_QUEUE_LOCK` and admits it with
`service.load_inline_queue()`, which joins a generation that is running at once; the
`load_queue_trigger` command the bridge used holds the service's generation lock across the
whole run it starts, so a second job sat in the slot, was reported as never having reached
WanGP's queue, generated later anyway, and a third written into the same slot replaced it.
`Executor.submit` now takes that lock (`Compatibility.inline_queue_lock`; a lock of the
bridge's own where the module has none), waits up to 10 s for the slot to be empty where there
is an admitter, refuses `QUEUE_BUSY` **before anything is recorded** when it is not - so
Forge's retry is a new submission, never a duplicate - and admits through
`load_inline_queue`, falling back to the command on a WanGP without it; a stranded queue is
restarted with `service.start_generation`. Cancel is unchanged: it ends Forge's own jobs and
never touches what WanGP has in its queue.

## Bridge 1.13.0: `model`

One more read-only operation on the control plane, additive (`CONTROL_VERSION` stays 1) and
advertised in hello as `capabilities.model`. `model {model_type}` answers **facts about one
model**, never a verdict (`protocol.normalize_model_facts`): `defined` (WanGP's
`get_model_def` knows it), `label` and `architecture` from the definition, `pipeline` (the
`ltx2_pipeline` a distilled LTX-2 checkpoint declares), and - when `checked` - how many files
WanGP would fetch before generating with it are not on disk (`missing_count`) and their base
names (`missing`, at most `MODEL_MISSING_NAMES_MAX`, never a path). `model_check.py` walks
WanGP's own download path without downloading: the transformer `get_model_filename` picks for
the user's quantization and dtype, a second one and the definition's modules (skipping what a
`source` builds), `preload_URLs` and `VAE_URLs` through the file locator with the model's LoRA
folder, the definition's own LoRAs in that folder, the handler's `query_model_files` through
WanGP's `download_def_missing_files`, and the text encoder from `text_encoder_URLs` and its
quantization in its own folder - the order `load_models` and `download_models` take them in.
Nothing is downloaded, loaded or written, and no network is touched. A step that raises
answers `checked: false` with its name in `diagnosis`: "could not tell", which Forge reports
as such and never as a missing file. Forge's Clipboard (`clipboard/targets.py`) is the one
caller: it blocks its WanGP section on a model it does not send to, or one not defined or not
downloaded.

## Conversation+'s macros (ModelSwitchRefiner, 2026-12-09)

SD-Neo-ModelSwitchRefiner's **Conversation+** (its `docs/28-conversation-plus.md`) is a
conversation in which its local model makes pictures in Forge and videos in WanGP "by calling
macros I make". A macro is a snapshot of a tab's settings, kept under a name. A WanGP macro
is the model the WanGP page is on, with the settings WanGP records for it. The snapshot is
taken once, from the Forge Assistant's ⋯ menu on the WanGP tab. The macro runs later from a
conversation with:
- a prompt the model writes, or a fixed one;
- a size;
- LoRAs;
- a first or last frame taken from the conversation.

The sibling owns the macro, its name and its guide. This extension answers five questions,
in **`minipaint_neo/wangp/macros.py`**. The sibling reads that module by name (its
`mc_wangp.macros_module()`), as it reads `presence.report()`, and only when this package is
loaded, `VERSION` is 1 and all five are functions. Every answer carries `version`.

- **`snapshot(model=None)`** answers
  `{ok, version, code, message, target, label, family, model, fields, snapshot, prompt, size, loras, resolutions}`.
  - `model` is the model WanGP's page is on, in the four strings the tab hears it in
    (`minipaintWanGP.capabilities().model`: `type`, `label`, `family`, `architecture`), as
    the Clipboard hands its own to the readiness route. The sibling's page sends it with
    every WanGP snapshot since 2026-12-09.
  - Without a model, WanGP is asked which model it chose last, fresh (`control.hello()`'s
    `model_type`, its `server_config`'s `last_model_type`, bridge 1.17.0). Never the readiness
    gate's own fallback, `control.last_hello()`: that reads only a hello the queue's thread
    took in the last fifteen seconds, which an idle WanGP has none of. Until 2026-12-09
    the sibling sent no model and that was the only fallback, so every WanGP snapshot of
    the user's LTX 2.3 Distilled (`ltx2_22B_gguf`) was refused as "WanGP has not said
    which model it is on yet" while WanGP's page sat on it. The ask blocks, so
    `snapshot` is called off the event loop, which the sibling does.
  - The model must pass the Clipboard's readiness (`targets.readiness(fresh=True)`): WanGP
    running, the bridge answering, the page on FL2VA, Ref2VA, LTX 2.3 Distilled or LTX 2.5
    Distilled, and that model defined and downloaded. A refusal writes `macros: snapshot
    refused: <code> (<model type>)` to the journal.
  - The settings are what WanGP records for the page's model now (`control.compose`,
    inheriting the committed form), frozen in the one shape a job stores
    (`executor._snapshot_from`): that is `snapshot`.
  - `family` is the sibling's word for the target: `minimax_h3` for FL2VA and Ref2VA,
    `ltx23`, `ltx25`. `fields` are the readiness answer's fields; with `start` among them the
    sibling offers *first frame to video* first.
  - What a macro may edit is read out of the settings: `prompt`, `size` from `resolution`,
    and `loras` from `activated_loras` and `loras_multipliers` (`loras_of`), each
    `{name, weight, multiplier}`. `multiplier` is that LoRA's word of the multiplier string
    exactly as WanGP reads it - comment lines (`#...`) dropped, a `|` read as a space, a
    missing word `"1"` - so a schedule a step (`1,0.5,0.25`), a phase (`1.0;0.6`), both
    (`1,0.8;0.7,0.5`) or a branch (`0.5:0.9`) comes back whole. `weight` is the word's first
    number, kept for a caller that reads only that. Since 2026-12-10, at the user's word ("the
    macro are not supporting phases that have different values for each step. I need that");
    until then every LoRA came back as its first number.
  - `resolutions` (since 2026-12-12, bridge 1.24.0) is WanGP's own table of sizes for the
    model: the sizes a video of it may be made at, and which of them WanGP recommends. The
    sibling keeps it on each WanGP macro and lets its model choose a video's size from the
    recommended rows alone, at the user's word: "for video, has to be one of wan2gp allowable
    resolution ... from that list of allowable, our LLM should be left to decide from what is
    recommended". It is `{block, locked, max_width, max_height, min_pixels, budget, presets}`,
    each preset `{value, label, recommended}`, in WanGP's order:
    - `presets` are what WanGP's Resolution list offers for the model, asked as WanGP's page
      asks it (`get_resolution_choices`) but with no current choice, so no `(Current)` row is
      added for the size the settings hold. That is WanGP's presets up to the model's largest
      budget and at or above its least size; or every preset, the 4K ones too, where the
      user's WanGP turns its 4K presets on; or the model's own list alone, at or above its
      least size, where it locks its sizes - each within the model's largest sides and aligned
      to its block. `value` is `"WIDTHxHEIGHT"`, `label` WanGP's own on one line of at most
      40 characters, and `recommended` is true where WanGP's `assess_resolution` says
      `recommended`: within one of the model's budgets (its tiled second phase's included)
      and not under its least size. Behind a WanGP without `assess_resolution`, a size from
      `min_pixels` to `budget` is the recommended one. At most 80 presets.
    - `block` is the VAE block sizes are aligned to (16 where WanGP names none), `locked` a
      model that allows its own list alone, `max_width` and `max_height` its largest sides
      (`None` for no limit), and `min_pixels` and `budget` its least size and its recommended
      greatest in WanGP's default mode, in pixels (0 where WanGP names none). They are
      WanGP's `resolution_metadata`.
    - It is `None` from a bridge older than 1.24.0 (its hello has no
      `capabilities.resolutions`) and from a WanGP that hands over none of this or cannot
      answer. A compose never fails for it: WanGP's console says why, once a model and reason
      (`resolutions:` lines, never a path).
    - It rides beside the frozen base, never in what a job stores. `submit` does not check a
      size against it; WanGP's own check of the job judges the size, as it judges any.
    - Its shape is held closed by `protocol.normalize_resolutions`, in both copies: a value
      that is not two whole sides from 64 to 8192 is dropped, each size is kept once, and a
      table with no size left is `None`.
    - It was read against Wan2GP's main on 2026-12-12 (`wgp.py`'s `get_resolution_choices`
      and `get_model_def`, and `shared/resolutions.py`, which wgp.py imports as
      `resolution_utils`) and run only against a stand-in of them, never the user's WanGP.
  - The sibling's page has WanGP save its form first (`minipaintWanGP.saveForSend`).
  - Refused in a sentence, with the readiness answer's own code, otherwise.
- **`submit(macro, prompt, images=None, size=None, loras=None)`** makes one job.
  - `macro` is `{snapshot, target, model}` as the snapshot answered them, but for the
    snapshot's `settings`, which are taken as given: since 2026-12-09 the sibling writes
    into them, by WanGP's own keys, the settings a call changed at the user's asking
    ("use 40 steps"; its `mc_plus_jobs.changed_snapshot`), and shows a macro's settings
    from them (its `mc_plus_macros.wangp_sheet`). WanGP's own check judges the changed
    settings as it judges any; a check here that the snapshot is the one `snapshot()`
    answered would refuse every run the user asked to change.
  - But for WanGP's own form state, which no task carries (2026-12-13): the LoRA-preset box's
    memory WanGP records with its form (`lset_name`, `lset_filter`, `lset_picks`) is taken out
    of every snapshot and of every task Forge's control plane checks or submits
    (`control.FORM_STATE_KEYS`), as WanGP's own Generate takes it out, because Wan2GP from
    v21.10 refuses a task that carries `lset_picks` ("Unknown setting: lset_picks"). A macro
    snapshotted before still holds them, and is sent without them.
  - The size goes in as `resolution`, and the LoRAs as `activated_loras` and
    `loras_multipliers`, on a copy of the frozen base (`settings_for`); the base is never
    changed.
  - Each LoRA of `loras` is `{name, multiplier}` - a word of WanGP's multiplier string: numbers
    joined by `,` (a value a step), `;` (a phase) and `:` (a branch), no space, at most 1000
    characters, every value from -10 to 10 - or, as before, `{name, weight}`; the multiplier
    wins when both are given. A multiplier outside that grammar is refused (`REQUEST_INVALID`,
    a sentence saying why), unless it is the snapshot's own word for the same LoRA in the same
    place, which is WanGP's and is carried as it stands.
  - LoRAs that are the snapshot's own - the same names in the same order, each word saying what
    the snapshot's says (`1` is `1.0`; a branch only as written) - leave `activated_loras` and
    `loras_multipliers` exactly as they were, comment lines, `|` and spelling included. The
    sibling hands `loras=None` in that case anyway (its `wangp_loras_to_send`). Any other
    LoRAs are written in their place: a word a LoRA, one space between (WanGP splits on single
    spaces); the snapshot's `|` kept after its first k words when those k LoRAs are still the
    snapshot's first k, in its order - WanGP's accelerator LoRAs - and dropped otherwise; the
    snapshot's comment lines after, one a line (Wan2GP_lora's `#lora_off` and the like, which
    WanGP never reads).
  - `images` is `{start, end, references}`, each a PIL image or a path. Each picture is
    staged, owned by the job, and the staged copy let go. `targets.narrow` takes out a field
    the target is not sent.
  - The job is server-executed, with `origin` `api`, never gated by the Clipboard's screens.
    It is stored through `outbox.submit(..., settings=frozen)`, the one way a caller's own base
    goes in: WanGP's own check of the job is asked **before** the job is stored (the trap
    "Check before you store"), and the job is stored with its settings, so its turn composes
    nothing. A caller's base needs the server executor.
  - Answers `{ok, version, job_id, state, phase}`, or `{ok: False, code, message}` with
    WanGP's own words when it would not run the job.
- **`status(job_id)`** answers `{ok, version, found, state, phase, stage, error, generated, progress}`.
  - `phase` is one of `waiting`, `running`, `done`, `failed`, `cancelled` (`PHASES`), closed
    words from the queue's many states.
  - `error` is `{code, message}` or `None`, and `generated` is a count.
  - `progress` is how far WanGP has got while the job generates (bridge 1.22.0, below):
    `{step, steps, fraction, text, elapsed}` - `step` and `steps` whole numbers or both `None`,
    `fraction` in [0, 1] or `None` (the step over the count whenever both are known), `text`
    WanGP's status line on one line of at most 120 characters (or `""`), `elapsed` the seconds
    the task has run, one decimal. It is `None` while the job waits, once it is over, for a
    job not found or swept, and always behind a bridge older than 1.22.0. The queue keeps the
    bridge's last word on the job (`outbox.record_execution`), read on the executor's two-second
    follow.
  - A job the queue has swept, two minutes after it ended, is read from the outputs ledger:
    found and done when it made a file, not found otherwise.
- **`output_files(job_id)`** answers the files the job made, oldest first, from the outputs
  ledger (`outputs.paths_for_job`). A file is answered only when it is still on disk, is no
  link, and lies inside WanGP's outputs folder once both are followed (`path_of`'s rule).
  With no outputs folder, nothing is answered.
- **`cancel(job_id)`** is the queue's own cancel (`outbox._cancel_server`): a job still waiting
  is cancelled here; one in WanGP's queue is taken out of it, and the one WanGP is making is
  stopped - that task alone, by its execution id, never another of WanGP's queue, which is the
  user's too. Until 2026-12-12 this said a begun job ran on, which the code never did; the
  sibling's Stop all videos (its docs/28 §46) cancels every one of its jobs this way.
- **`snapshot_of_file(path)`** (since 2026-12-11, bridge 1.23.0) answers what `snapshot()`
  answers, key for key, for the settings a video or picture WanGP made carries. It is for the
  sibling's `@object.info` (its `mc_plus_objects`): a file of the user's objects folder named
  in a conversation becomes a macro for that conversation alone, "My goal is not to recreate
  the exact image or video, but to get something like it". The sibling reads it by name, apart
  from the five above, and says in a sentence to update this extension where it is missing.
  - `path` is an absolute path to a file the sibling has already found in its folder; one that
    is not there, or is named some other way, is refused (`REQUEST_INVALID`) before WanGP is
    asked, and so is a kind WanGP reads no settings from (`OUTPUT_NO_SETTINGS`;
    `protocol.SETTINGS_FILE_SUFFIXES`).
  - WanGP is asked fresh whether its bridge reads a file's settings (`control.hello()`,
    `capabilities.settings_file`); a WanGP not answering is `CONTROL_UNAVAILABLE`, a bridge
    older than 1.23.0 `BRIDGE_COMPONENT_INCOMPATIBLE`, with *reinstall it from the WanGP tab*.
  - The bridge is handed a reference note to the file (`handoff.write_reference`, as View
    Outputs' Send to WanGP hands one), never the path, through `control.compose(settings_ref=)`,
    and the note is removed again whatever the answer (`handoff.discard`).
  - The bridge reads the file with WanGP's own reader over the file's model's saved defaults
    (`compose.Composer.compose_file`, source `settings_file`). A file with no settings, made
    with a model this WanGP does not have, or gone since, is refused in a sentence.
  - The file's model must pass the Clipboard's readiness, fresh, as a snapshot's does.
  - Its `resolutions` are the table of the file's model, read as a snapshot's are
    (bridge 1.24.0; `None` from an older bridge).
  - Every LoRA the file was made with must be in the model's folder: the bridge names those
    that are not (`missing_loras`), and the snapshot is refused with
    `SETTINGS_LORA_MISSING` and a sentence naming them, at the user's word ("If a macro from
    an object tries to recall a LoRa or a model checkpoint that doesn't exist, I should get an
    error"). A LoRA WanGP knows where to fetch is not missing: WanGP downloads it when the job
    runs.
  - The journal hears `macros: snapshot of a file...` lines with the model type and a count,
    never the file's name, its folder, its prompt or a LoRA's name.

The journal hears `macros:` lines with model types, job ids and codes, never a prompt, a path
or a picture. `tests/test_wangp_macros.py` holds the five, and the sibling's
`tests/test_plus_mini_paint.py` holds how it reads them. Renaming the module, a function, a key
of an answer or a family's word leaves every WanGP macro refused, or its video unshown, with
nothing said here.

## Bridge 1.25.0: a run announced before it takes the card (`starts.py`)

The user (2026-12-17), of SD-Neo-ModelSwitchRefiner's language model on WanGP's card: "as soon
as wan2gp needs vram that's not available, LLM should jump into shared mode, so wan2gp only
generates with vram", and "for return to full, i want it immediate when there is no queue pending
in wan2gp".

**In WanGP's process.** Every run passes once through wgp's `acquire_main_GPU_ressources`, before
its first task loads anything (`_process_tasks`, read against WanGP's `wgp.py`). The bridge puts a
wrapper in front of that one global of wgp's module (`starts.Starts.install`, marked so a second
install wraps nothing twice). The wrapper counts the run, wakes every `watch`, and - only while a
watcher was heard in the last `WATCHER_SECONDS` (40) - waits for `started` up to `ACK_SECONDS`
(8). Then it calls WanGP's own function with what it was given and returns its answer. Nothing it
does can raise into the run, and the run is never held past the deadline.

**Two control operations** (additive, `capabilities.starts` in the hello):

| Operation | Request | Answer |
|---|---|---|
| `watch` | `{since, known: {worker, task_running, queue_length}, timeout_s}` (at most 25 s) | held until a run is counted after `since`, the activity differs from `known`, or it times out: `{ok, announcing, starts, acked, waiting, model, worker, task_running, queue_length}` |
| `started` | `{start}` | `{ok, acked}`: the card is clear for every run up to `start` |

`model` is the model type the run's first task asks for (WanGP's word, never a path).

**In Forge's process: `minipaint_neo.wangp.starts`**, read by name, at `STARTS_VERSION` 1:

- `subscribe(listener)` hands each event to `listener` on the module's one thread and returns an
  unsubscribe. An event is `{kind, model, pending}` (`EVENT_KEYS`, closed). `kind` is `start` (a
  run is about to take the card: the bridge is told `started` only after every listener returns),
  `busy` or `idle` (a change of whether WanGP has work; the first reading after WanGP came up is
  where it stands, not a change).
- `pending()` answers `{busy, worker, task_running, queue_length, forge_waiting, known}`
  (`PENDING_KEYS`, closed). `busy` is True while WanGP has a worker, a task or anything queued, or
  a job of Forge's is still being prepared (`outbox.pending_count`); None while nothing has been
  heard (`known` False): an older bridge, a WanGP not yet answered.

The thread keeps one `watch` open on the loopback control surface while anybody is subscribed,
and rests two seconds after a refusal. No page of this extension's is involved. Renaming the
module, a function, `STARTS_VERSION`, an event's or `pending`'s key, or the two operations leaves
ModelSwitchRefiner sizing its server to WanGP's session peak, as before, with nothing said.
`tests/test_wangp_starts.py` holds both halves.

## Tests

`tests/test_wangp_*.py`, in the existing style: a `run()` returning
`harness.Results`, no pytest, nothing that needs WanGP, Forge or a network.
Add the new suites to `tests/run.py`. The queue's own suites are `tests/test_wangp_queue.py`,
`tests/test_wangp_start.py`, `tests/test_interop.py`, `tests/test_clipboard_store.py`,
`tests/test_clipboard_outbox.py`, `tests/test_clipboard_enhance.py`, `tests/test_clipboard_ui.py` and `tests/test_queue_e2e.py`;
the lock, the GPU report and the emergency restart are in `tests/test_wangp_runtime.py`; the card
lease is `tests/test_wangp_turns.py` (Forge's half) and `tests/test_wangp_hold.py` (the bridge's);
Conversation+'s macros are `tests/test_wangp_macros.py`.
