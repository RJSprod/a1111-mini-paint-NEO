# Working on this extension

Mini Paint NEO is a Forge Neo extension: a touch Canvas, a Clipboard tab, and a
WanGP tab that runs WanGP as a child process behind a reverse proxy on Forge's
own origin. `docs/` holds the design intent for each part and `tests/README.md`
holds the whole testing contract - read those two before changing anything;
this file is only what a session has to know that is written nowhere else,
because it was learned the hard way.

## Run the checks

```
pip install -r tests/requirements.txt
python -m playwright install chromium
python tests/run.py                    # 40 suites; every one must run
python tests/run.py --affected         # while working: only the suites a change reaches
```

The whole run is about eight and a half minutes, more than half of it
`browser_clipboard.py`; the user asked for only what changed to be tested
while working. `--affected` (and `--list` for why) picks suites from the
changed files, and `tests/browser_clipboard.py --only <words>` runs that
suite's matching checks; `tests/README.md` says how both decide. A pull
request's CI runs `--affected` too, at the user's word, and every suite runs on
`main` after each merge: a red `main` after a merge is the cross-suite case
`--affected` cannot see, and is fixed at once.

Gradio is pinned to 4.40.0 because that is what the target Forge ships, and the
event graph differs across majors. `tests/README.md` says why the whole Gradio
ecosystem is pinned rather than Gradio alone.

## The traps

Each of these cost a day or broke something on a user's machine. None of them
is visible from the code that depends on it.

**Six connections to one origin.** A browser allows six persistent HTTP/1.1
connections per origin, and this extension's page spends them on streams that
never close: Forge's heartbeat and queue, the interop event spine, and the
WanGP iframe's own heartbeat and queue through our proxy. On 2026-09-17 a
wedged WanGP held two of them for ever and the whole WebUI froze in the
browser while the server was fine. Never add another always-open stream on
Forge's origin without counting what is already there. The structural cure
now lives in the auto-TLS extension (HTTP/2, see below). The transport breaker
that shed the iframe when the event spine went silent was removed with the
spine in PR #102; what notices a WanGP page that stopped answering now is the
heartbeat (below), which uses no connection at all. The whole incident is
`docs/wangp/BROWSER_CONNECTION_STARVATION_2026-09-17.txt`.

**Under HTTP/2 a stalled request stalls the page, and a press adds another.**
With the auto-TLS extension's HTTP/2, a page has ONE connection to Forge
(Hypercorn), and every request, stream and reload rides it. On 2026-09-23,
after the tab had been in the background for an hour, that connection
stalled: eleven presses of the gallery's Send to WanGP made eleven
unbounded requests that never reached the server, no popup opened, the page
would not reload, and the only message was eleven NetworkErrors when the
reload cancelled them - after which Forge answered at once. So every request
on the direct route (`stageAndOpen`) has a deadline and is aborted when it
misses it, a second press waits for the first instead of adding a request,
one retry follows a stall, and a request cancelled by a reload is not a
failure. The server writes `stage: received N bytes` on arrival, so a send
that never reached Forge shows as that line's absence, and the page logs the
protocol it arrived over (`page over h2`). A request without a deadline is a
bug here even when "it always answers".

**Gradio applies an equal string as no change.** Its frontend updates a
component through Svelte's `safe_not_equal`, so handing an HTML component the
string it already holds leaves the DOM exactly as it was. A repaint whose
purpose is a *new* iframe element must therefore differ from the last one:
`minipaint_neo/wangp/ui.py` stamps those with `paint_token()`. Every other
paint deliberately does not stamp, because a stamped paint reloads the WanGP
page out from under whoever is using it.

**A component of another tab in an outputs list is a silent, total
failure.** Gradio 4.40 postprocesses `gr.skip()` as a property update, and a
property update is resolved against the session's copy of the component -
`SessionState.__getitem__`, which is `blocks[id]`. A component the running
page does not contain raises `KeyError` there, *after the function has run*.
So the work happens, the send log says "sent 1024x832", and the answer never
reaches the page - and every browser step chained behind that event is
chained behind an event that failed, so the tab switch, the host canvas, the
ImageStitch box and the WanGP handover do not happen either. One stale
component from another tab stopped the Canvas sending anywhere at all, for
weeks, with a send log full of successful sends. The Clipboard tab was cured
of it first (`ClipboardTab.send_backend`) and the Canvas on 2026-09-18
(`canvas/ui.py`'s `DELIVER_SEND_JS`): a send now names only its own tab's
boxes and hands the browser a plan, and the one event that may name another
tab's components is a hidden button pressed only when the page has just
found out it cannot place the picture itself. `docs/CANVAS_SEND_2026-09-18.txt`
is the whole story. Do not put another tab's component in an outputs list.

**A chained browser step runs after a failed step, with the box's stale
value.** Gradio 4.40 runs a `.then` step whether or not the step before it
succeeded, and a js-only step reads its inputs off the page, so when the
Canvas's receive event fails (the queue cut, a refused picture) the step that
opens the Send to WanGP popup is handed the hidden box's *previous* handoff -
the last picture's token - and would open the popup on a picture nobody just
pressed. `browser/minipaint_intercept.js` therefore refuses a handoff it has
already opened once, and the direct route (`stageAndOpen`) always freezes a
new one. A test that opens the popup twice must use two handoffs; the Node
harness's `keys` scenario is where that was learned.

**Forge Neo's `extract_image_from_gallery` returns the inputs array.** It
answers a Gradio js function, so it returns `[[item]]` - a one-item gallery
inside a one-element array - where older builds returned `[item]`. The Canvas
wrapped that once more, and Gradio 4.40 refused the nested gallery payload
*before* `receive()` ran: nothing on the server saw the press, nothing was
logged anywhere, and the only visible thing was the chained tab switch (the
trap above). `pickGalleryImage` now unwraps either shape, and the browser
suites carry the Neo-shaped helper in their page head
(`browser_clipboard.FORGE_GALLERY_HELPERS`); a page without it exercises a
helper no real Forge has. The WanGP destination no longer rides that event
at all: `browser/minipaint_clipboard.js` takes the button over in the page
(`onGalleryButton`) and finishes the press over plain HTTP, the way the
Clipboard tab's own sends work, and the server's WanGP branch in `receive()`
is only the fallback for a page without that bundle.

**A Gradio gallery that is holding a picture has no upload input.** Gradio 4
swaps a gallery's drop zone for its thumbnails as soon as it has one, so a
component the browser wrote perfectly well a moment ago classifies as
`unsupported` on the next send. Its Clear button puts the drop zone back,
which is what `set_image_file`'s `replace` option does in
`miniPaint/src/js/libs/webui-host.js`. A gallery also keeps its pictures
*inside buttons* where an ordinary `gr.Image` keeps its one outside them, so
"has it taken the picture yet" is a different question for each - that is
what `accept_more` is for, and why the plan says which kind a destination is.

**A theme's rule about `button` reaches the Clipboard tiles.** Every tile in
the thumbnail grid is a `<button>`, and the Lobe theme says
`button { min-width: fit-content !important }` about every button on the
page. That beat the stylesheet's `min-width: 0`, made each tile as wide as
its own one-line caption, and ran it out of its cell under the next tile:
pictures centred in boxes two columns wide, a selection border the width of
two tiles. Three earlier fixes centred the picture inside the tile and none
could reach the tile's own box, because no stylesheet rule beats a theme's
`!important` on the element. The bundle now writes every geometric
declaration of the grid, the tile, its box, its picture and its caption
inline and marked `!important` (`pin` in `browser/minipaint_clipboard.js`),
which nothing in the cascade can override; `style.css` keeps the colours and
the readable copy of the same geometry, and `tests/browser_clipboard.py`
puts the theme's rule on its page to prove the tiles hold. Do not fix this
grid with a stylesheet rule again; if it is ever reported once more,
`reportTiles` puts the winning declaration in the journal.

**A cyclic `gr.State` in an outputs list is a RecursionError.** Gradio 4.40
walks state components among a dependency's outputs and hashes them *before*
calling the function, and that walk has no cycle detection and no depth limit.
WanGP's own per-page state refers back to itself. The WanGP tab's `painted`
list has no stateful component in it for exactly this reason, and the browser's
iframe repair leans on that immunity. The comment above `painted` says so; do
not treat it as decoration.

**The WanGP tab is painted once, when Forge builds the UI.** Nothing repaints
it until something presses one of its buttons, so a page loaded an hour later
showed "Start WanGP" over a WanGP that had been serving all along. The browser
now presses the hidden Refresh once at boot when it finds the root with no
iframe, and again whenever a runtime frame on the event spine disagrees with
what the tab shows. `Runtime._announce()` is what publishes those frames.

**A frame in a hidden tab is a document the browser does not render.** Gradio
switches an unselected tab's panel off with `display: none`; a document inside
a box that does not exist gets no animation frames in Firefox, and Gradio 5
inside the WanGP page dispatches its events and applies its updates inside
animation frames. On 2026-09-25 the WanGP view "froze" - clicks did nothing,
progress and results stopped arriving - while the server, the proxy and the
bridge's own requests through that very page all kept working: the page had
spent hours in a hidden Forge tab between uses, and every return was a
`display:none -> block` relayout of the whole WanGP page. The bridge's frame
timer keeps the *bridge's* requests moving through that; it never kept all of
WanGP moving. So the WanGP panel is never `display: none`: `style.css` parks it
instead - keyed on the very inline style Gradio writes, a laid-out box, fixed in
the viewport, `visibility: hidden`, untouchable - and `browser/minipaint_wangp.js`
keeps the panel's width across the switch, fits the frame for where the panel
will be, and takes "on screen" to mean the tab is selected. What that bought was
less than claimed: Chromium keeps a parked frame's animation frames flowing
(`tests/browser_intercept.py` measures it), but the host's Firefox throttles a
document whose embedder is `visibility: hidden` - the journal's `tab:` lines
counted 4 frames by the browser in 33 minutes parked, 16119 by the bridge's
timer - and the freeze came back after 17 seconds away. What the parking gives
everywhere is geometry (no relayout on return, the width kept) and those frame
counts, which are the measurement that settled it. Do not move the iframe in
the DOM (a moved iframe reloads its document), and if `opacity: 0` is ever
tried in place of the hidden visibility, the sibling assistant's `visible()`
must be taught about opacity first, or its focus mode takes the parked panel
for the workspace on screen. `docs/wangp/PARKED_PANEL_2026-09-25.txt` has the
log evidence and what the freeze turned out to need instead.

**Gradio deletes a page's state after its heartbeat drops, and never reopens it.**
Gradio 5 (WanGP pins 5.29.0) keeps one `/heartbeat/<session>` stream per page, marks the
session closed the moment that stream ends for any reason, never marks it open again when
the browser's EventSource reconnects a second later, and a task running every second
deletes a closed session's `gr.State` once it is more than an hour old
(`STATE_TTL_WHEN_CLOSED`). WanGP writes its `state` at page load (`main.load → fill_inputs`
returns it), so a page older than an hour loses it at the first blip: every WanGP handler
then runs on a fresh copy of the build-time state whose `gen` is not the shared record -
queue and progress blind, presses doing nothing - while the bridge's own events, which
never touch that state, keep answering, and only a reload (a new session) brings it back.
That is what "the WanGP frame froze" was on 2026-09-25: both logs showed the bridge's saves
answered in 60 ms and no heartbeat miss, and both pages were hours old. Standalone WanGP's
heartbeat is a localhost connection that never blips; embedded, it rides Forge's HTTP/2
connection through Hypercorn and this proxy - the connection that stalled on 09-23. Bridge
1.8.0's `session_guard.py` wraps Gradio's heartbeat route (a reconnect reopens the session,
every beat is remembered) and `state_holder.delete_state` (a session heard within
`GRACE_SECONDS` is never expired), marks the page's state on every hello, and reports
`session: {closed, reset, silent_s}` on every answer; the parent shows *WanGP's page lost its
session* and reloads within the heartbeat's bounds, and asks once with a probe on every
return to the tab. The reopen alone would not be enough: the expiry runs every second and
the reconnect takes three, so the guard on the expiry is the part that matters. Do not read
`is_closed` as "the tab is gone", and never write a session hash to the console.

**A silent stream is the only free signal a page gets.** Forge heartbeats every
fifteen seconds on both of its streams, so silence never means "nothing to
say". `minipaint_neo/wangp/proxy.py` therefore bounds a proxied stream's idle
time (`STREAM_IDLE_TIMEOUT`), and `browser/minipaint_interop.js` says `silent`,
then `answered` if one plain request comes back. A request that never comes
back says nothing at all, and that absence is what the WanGP tab acts on. An
unanswered request is not a failed one; do not collapse the two.

**Windows needs its own kill.** The emergency restart's escalation was a
POSIX-only branch that silently did nothing on Windows, so a child that
survived the job object was reported and left running. `runtime._force_exit()`
now ends a pid the platform's way on both. A process that survives that is
stuck inside a driver call and nothing in this extension can end it - the
report says so rather than blaming itself.

**Playwright route handlers only run while the test thread is inside a
Playwright call.** A `time.sleep()` while waiting for a held request waits for
ever, because nothing pumps the connection; use `page.wait_for_timeout()`.
Answer every held route before `page.unroute()`, or the handler dies as a
cancelled future. The same goes for `page.on("request")` and its kin: a loop
that waits on server state with `time.sleep()` reads a request list the
listener has not been given yet (the Auto check's first draft saw no press at
all for a job the server had stored).

**The Node DOM harness has two sharp edges.** A bare `new MutationObserver`
resolves to the *global*, not to the stub window's, so `load()` sets both. And
journal lines are captured through a `console.debug` hook rather than the log
route, because that route only ever carries the last two dozen lines and a long
scenario pushes out the line being asserted.

**A pinned control ignores `hidden`.** The Clipboard pins its geometry inline and
`!important` (`pin`), `display` included, and an inline declaration marked important
outranks every stylesheet rule - the `[hidden] { display: none !important }` rules
too. So a control given `hidden` stayed drawn and pressable: View Outputs' Send to
WanGP showed on every WebM from 1.17.0 until 2026-11-19, and its check passed because
it read the attribute. A pinned control is shown or not through `showControl`, which
pins `display` as well, and a check of "not there" asks the computed display and the
client rects, never the attribute.

**`loading="lazy"` does nothing for a `<video>`, and `#t=1` is not metadata.**
The outputs strip built one `<video preload="metadata" src="...#t=1">` per item
for a page of sixty: to paint that frame the browser fetches the header,
range-requests the keyframe and starts a decoder, sixty times, against the six
connections this origin has. That is what made the stage player choppy - the
video was not slow to decode, it was slow to arrive. Tiles keep their address
in `data-src` and an IntersectionObserver attaches it near the strip's window
and removes it well past, with a `load()` after the removal because a `<video>`
holds its decoder until told to look again.
`docs/OUTPUTS_PLAYBACK_2026-09-22.txt` has the measurements.

**A blocking read in an `async def` route blocks every other request.** Both
file routes of the Clipboard tab were coroutines reading files - 4 MB video
chunks, Pillow thumbnail encodes - on the event loop, which on this server is
the rest of the gallery, Forge's streams and the interop spine. Starlette runs
a plain `def` endpoint in a threadpool, so the signature is the fix; the test
asserts the signature because here it is the behaviour.

**A steady-state assertion cannot see a transient cost.** The check for the
lazy strip counted tiles holding a `src` shortly after the strip was drawn, and
passed with the defect put back, because the far observer strips the address
off either way. What differs is the burst of requests made getting there, so
the check counts requests on the wire: forty of forty with the defect, twelve
with the fix.

**Loading a source puts a video's rate back.** The media load algorithm sets
`playbackRate` to `defaultPlaybackRate`, so a rate set before `src` lasts until the
file arrives - and the `ratechange` that reset fires is not a preference. The
View Outputs player sets both and saves its three preferences only from a press.
`tests/browser_clipboard.py` caught it on the second video, which is the only
place it shows.

**Chromium has no `fastSeek`.** Firefox (LibreWolf, the host's browser) and Safari
have it, and the player uses it while the timeline is held and an exact seek
where it is let go. In Chromium the two paths are the same seek, so the check
gives the page a stand-in `fastSeek` that lands on whole seconds; without it the
check passed with the exact seek removed.

**`document.fullscreenElement` is not necessarily yours.** The Forge Assistant's
focus mode makes the whole document full screen, and anything else on the page
can stack an element on top of that. A player that asked "is anything full
screen?" took the page's full screen for its own: its button called
`exitFullscreen()` instead of entering, and closing the view ended the page's -
and the assistant's focus mode with it. Ask whether *your* element is the full
screen one (`inFullscreen()` in the Clipboard's player); only Escape's "leave
full screen first" wants any full screen, because the browser spends that key
on whichever it is. Headless Chromium and its headless shell both grant full
screen to a real press, stacking included, so this is checked for real.

**Playwright's ffmpeg is a build of its own.** It reads piped JPEG frames and
writes VP8 WebM and nothing else, and it wants `-i pipe:0` - `-` is "Protocol
not found". Playwright's Chromium has no H.264, so a WanGP-shaped MP4 does not
play in the browser suites at all; `_real_clip` makes the WebM the player's
checks watch. And it is a different build with each Playwright release: 1.63.0's
ffmpeg v1011 does what `_real_clip` asks, 1.64.0's v1013 exits with status 8
on the same command, and an unpinned `playwright` turned CI red on a pull
request that touched none of it. `tests/requirements.txt` pins 1.63.0; move
it only with `_real_clip` checked against the new build.

**A percentage height inside a Gradio container resolves to auto.** The WanGP
frame was given `height: 100%` of a container the stylesheet had correctly
sized to the window; Gradio wraps raw markup in containers of its own, those
have auto height, and the frame sat at its inline `min-height` floor with the
difference showing as a void. Heights that have to be exact are measured and
written as pixels on the element itself, with nothing styled in between - see
`docs/OVERLAY_AND_TAB_HEIGHT_2026-09-22.txt` §5. Layout like this is settled in
a real browser; a Node stub has no layout and every source check passed while
the page was wrong.

**A Gradio column given a height wraps instead of scrolling.** Gradio 4.40's
row says `flex-wrap: wrap` about every one of its children, so each column
inside a row is a wrapping flex column. Given a height and `overflow: auto`,
it does not scroll what it cannot hold: it starts a second column of blocks
beside the first, out of sight, and its scroll height is only as tall as the
tallest block. The Clipboard's request column, held to the window since
2026-10-03, pins `flex-wrap: nowrap` with its height (`COMPOSER_WINDOW` in
`browser/minipaint_clipboard.js`); any other column given a window needs the
same, and a check that reads only "is it scrollable" passes without it.

**A Gradio block is `width: 100%`, and a fixed box with a width drops `right`.**
The Clipboard's full-window views are Gradio blocks made `position: fixed` with
`inset` from what the page pins at its edges. Gradio's own rule gives every block
`width: 100%`, and a fixed box with a width keeps it and ignores `right`; its
height likewise: beside the Forge Assistant's side tab bar (Transpose View) View
Outputs ran off the window's right edge by the bar's width, and under a bar along
the top it had always run off the bottom by the bar's height - which "reaches the
bottom" (`>= vh - 2`) passed. The four views say `width: auto; height: auto` with
their insets, and their checks ask for the far edges exactly.

**Never observe the box you resize.** The same sizer watched the column and
wrote a custom property on the column, which is a ResizeObserver loop waiting
for a layout that oscillates. It watches only boxes it never sizes, and writes
only when the value changed.

**A source-text check cannot tell a function that is written from one that is
called.** The WanGP tab's height checks were written against the bundle's text
and passed with the observer replaced by `if (false)` (the word was still in the
comment above it) and again with the call removed from the boot sequence (the
line was still in the file). `_fit()` in `tests/test_wangp_receiver_contract.py`
runs the bundle against a page whose column can be moved and asserts the numbers
it computes; five mutations that survived the text checks fail against it. While
writing it: the bundle's auth probe writes a journal line after an async turn, so
the scenario's JSON was not the last line of stdout and the entire check block
was skipped in silence - the harness silences every console method and ends the
process on the write.

**Every check has a mutation that must break it.** `_RECOVERY_MUTATIONS` in
`tests/test_wangp_protocol.py` reverts one decision per entry and names the
check that must then fail; an anchor that no longer matches the live source is
itself a failure. Moving a line means updating its anchor in the same commit.

**Nothing of ours is held open.** Every incident that locked the page up came
back to connections that were open as far as the page could tell and silent.
The page holds no live connection to Forge at all: the event spine is not
opened (the `/events` route stays, unused, for pages loaded before), the
Clipboard grid and history are read when opened, after the page changes them
and on Refresh, and `enqueue()` answers a server job the moment the server has
it. A job the server cannot run unattended is failed with a sentence, not
handed back to a page nothing would tell. `sync` is bounded
(`SYNC_TIMEOUT_MS`): an unbounded one stayed "in flight" for the life of the
page and every later snapshot queued behind it. A live connection is for a
known boundary - something is coming and will finish - and nothing in this
extension has one; the WanGP iframe is the one exception, and it is WanGP's.

**A snapshot nobody takes tells nobody.** PR #102 made every snapshot one a
page asks for, and the only thing that asked was a return from the background
- through a listener that only a snapshot installed. So no page ever took one:
the WanGP tab was never told that jobs are built from its settings, never kept
WanGP's record current, and for two days a LoRA weight changed in the WanGP tab
never reached a job sent from anywhere else. The interop bundle now takes one
bounded snapshot when it loads, and the Canvas surface loads it at startup
right after the WanGP bundle; a WanGP bundle that loads second reads the flag
from `snapshotState()`. A behaviour that only happens "on return" needs
something that makes the first one happen.

**WanGP saves only what is committed, and a send cannot wait on a poll.** A job
composes from the form WanGP last *recorded*, and WanGP records it only when
the form is committed. So the WanGP page reports touches (`FORM_CHANGED`, only
`isTrusted` events - the bridge writes its own request box with synthetic
input events, and WanGP's model loads change the form by script, and either
would otherwise be a save loop or a save of a half-loaded form) and the parent
saves about a second after the last one. The count of notices a save covered
is what decides whether the record is current: a save that began before the
last touch is not the save of it. A bridge without `form_watch` is never taken
at its word.

**A save that changed nothing looked like no save at all.** Until bridge
1.16.0 the only thing a page could watch was a fingerprint of WanGP's record,
which moves only when the values do; a save of an unchanged form spent the
whole two seconds and was then reported `unchanged` - and so was a save WanGP
never made, which marked the record current and let every later send skip its
save while the record still held the last run's settings. That, with the
inheritance setting off by default, is what "the video ... is not the settings
that are visible in wan2gp, but the last run settings" was (2026-10-31). (The
choice itself came back the same day, where the presses are - the Clipboard's
Menu -> WanGP Settings, `clipboard.json`'s `wangp_settings`, what the WanGP tab
shows by default - because the Forge setting it had been, under *Settings ->
miniPaint / Canvas*, was never found.) The
bridge now counts every `record_model_form` call (`commits` on every
`FORM_FLUSHED`), the page trusts only a count that moved (`savedOutcome`), and
from such a bridge every send saves, because a WanGP page that changes its own
form by script - a settings file, a preset - sends no `FORM_CHANGED`. An older
bridge keeps the old shortcut. And the press reads the job's settings there
and then, asks WanGP's own check of the job, and only then stores it
(`executor.settings_at_press`) - a job WanGP would not generate is refused at
the press in WanGP's words, and one whose settings are not the ones on screen
says so (`outbox.settings_warning`); `docs/wangp/SERVER_EXECUTION.md` §4 has all
of it.

**A test that plants what the code reads proves only the code.** In every bridge
before 1.17.0 (the flush arrived in 1.6.4), each save of WanGP's form keyed on
`current_model_type()`, which read `gen["model_type"]` - a key WanGP has never
written - and then a module global that only a non-default install ever bound,
until WanGP stopped binding it on 2026-10-25; so on a real WanGP every flush
answered `unavailable` and saved nothing, and every Clipboard and gallery send
ran at the form WanGP had last saved by itself: the "last run settings" the user
reported. The checks passed throughout because each fixture planted
`gen["model_type"]` itself. Bridge 1.17.0 keys the save on the page's own model,
the key WanGP's `save_inputs` records under (`get_state_model_type`); the
fixtures no longer plant the key. Before a fixture hands the bridge a value,
find the line in WanGP that writes it (`docs/wangp/SERVER_EXECUTION.md` §8 cites
them); a value no WanGP line writes is a test of the fixture.

**WanGP's queue command waits out the run it starts.** The `load_queue_trigger`
command holds the service's generation lock for the whole run it starts
(`shared/deepy/service.py`, `_run_generation_command`), so a second job written
into the inline slot while a bridge-started job generated sat there - reported
as never having reached WanGP's queue - and a third written into the same slot
replaced it. Since 1.17.0 the bridge does what WanGP's own API does (since Wan2GP
`9905f0d`): under `shared.api_webui._INLINE_QUEUE_LOCK`, only into an empty slot,
`QUEUE_BUSY` before the ledger records anything when it stays full, admitted
with the service's `load_inline_queue`, which joins a running generation. Cancel
is deliberately not part of this: it ends Forge's jobs and never touches WanGP's
queue, because the user queues there by hand too.

**The Clipboard's queue is not a second WanGP queue (2026-11-20).** The executor
used to keep "one job at a time": each job followed until WanGP had *finished*
it before the next was taken on, plus a minute's wait whenever WanGP was busy.
So WanGP's queue never held more than one of Forge's jobs, the rest sat in the
outbox listed as *Queued*, and the page drew that list once at the press and
never again - the user's log had thirty Auto presses reaching WanGP over an
hour and two *Cancel everything* presses on a queue that was empty on the
server, reported as requests "stuck in queue ... they dont get reinvoked, and
there is no retry button". At their word ("The clipboard queue was not intended
to replace that, only give me a visual if we somehow failed to add to wan2gp
queue"), every job now goes into WanGP's queue as soon as it is ready, in press
order (`next_to_hand_over`; one still being prepared holds those pressed after
it), the queue lists only what has not reached WanGP's queue (`reached_wangp`,
`ui.job_is_over`), and the page reads it again on the tab's and the page's
return and twice after a press (`followPress`). **What one-at-a-time was really
holding up was the bridge's attribution of files**: before 1.19.0 a finished
task was credited with every file made since it was *sent*, so a task queued
behind others of Forge's would claim their videos. 1.19.0 credits what WanGP
made while the task *ran* and says `capabilities.queue_many`; Forge asks once per
WanGP process (`_takes_many`) and keeps one at a time behind an older bridge.
Anything else that reads which files a task made has to measure from the task's
run, never from its submission. `docs/wangp/SERVER_EXECUTION.md` §3 is the whole
of it.

**Check before you store.** Storing a server job wakes the executor's thread,
which takes a lone job on at once - composed and handed to WanGP within the
same moment. Anything that must decide whether a job may exist (the check at
the press) has to happen before `outbox._store`, never after it on the stored
job: the first build froze the settings onto a job already stored, and the
executor could compose it at its turn while the press was still asking.

**WanGP checks the names of a task's settings, and its own form carries one it refuses.**
Since Wan2GP v21.10 (`shared/utils/setting_names.py`, `settings_error`) every task's setting
names are checked against WanGP's catalog and the keys that travel with settings, at the press
(`validate_task`) and when its queue loads the task, and a name it does not know refuses the
task. The form WanGP records for a model - what every compose that inherits the form reads -
carries its LoRA-preset box's memory beside the settings (`prepare_inputs_dict` for the target
`state`: `lset_name`, `lset_filter`, `lset_picks`), and the check refuses `lset_picks`: on
2026-12-13 a Conversation+ macro of the user's LTX 2.5 was refused at its press with *Unknown
setting: lset_picks. Model-specific options belong in custom_settings.*, and so was every job
composed from WanGP's recorded form. WanGP's own Generate takes the three out before it queues
anything (`process_prompt_and_add_tasks`); Forge's control plane does now, from every compose's
answer and every task it validates or submits (`control.FORM_STATE_KEYS`, `task_settings`), so
a macro frozen before is sent clean with no bridge to reinstall. A key WanGP's form gains later
that the check refuses will read the same way, named in the check's sentence; the tuple is where
it goes. `form_state_checks` in `tests/test_clipboard_executor.py` stands in for v21.10's check.

**Forge's version gate runs before any extension does.** `launch_utils.verify_version` compares
`config.json`'s `VERSION_UID` with Forge's own and exits, asking for `config.json` and
`ui-config.json` to be deleted; it did so between 2.29 and 2.34 (2026-12-11). No extension code
has run by then, so nothing can be saved *after* an update: `minipaint_neo/forge_backup.py` copies
the files at every start and as they change, and `preload.py` - the one hook after the gate and
before Forge reads its options and presets - puts the newest copy back. 2.34 also dropped every
per-architecture option (`krea_t2i_step`, `forge_checkpoint_krea`) for `presets/overrides.json` and
`forge_preset_models`, and `opts.forge_preset` is now a preset's *name* ("Krea-2-Turbo"), not its
architecture: the restore files each preset's models under the new name, and ModelSwitchRefiner
looks the architecture up itself (`architecture_of`). **Only what the user changed goes back**
(2026-12-22, "I only want the settings i configured to be brought back, not the defaults"): Forge
writes every default into both files, so each copy also records the running Forge's own defaults -
the options' from `data_labels`, the page's by running `UiLoadsave.add_component` once on an empty
file as each control registers - and `convert` drops what equals them. A copy without them goes
back whole. A checking config must hold values Forge really writes: a checkpoint is its file name
with no hash, and a precision is one of `forge_unet_storage_dtype_options`. `KNOWN_UIDS` lists the versions a restore was checked with; a new one is
added only after checking the conversion against it.

**The heartbeat cannot see WanGP's own connection.** `PING` is answered by the
script in the WanGP document itself, on the spot and never through Gradio, and
that document shares this page's thread: silence means no document there able
to answer (reloaded and not back, an error page, a lost script), and a late
answer means this whole page was busy, which the miss line says. A stall in
WanGP's own Gradio channel leaves the page answering; the `PONG` carries how
long a bridge request has waited and the journal says so once, but nothing acts
on it, because a generation can hold a request for minutes. Time away (tab off
screen, page hidden) is never silence, a loading document gets a minute, and
Dismiss ends the bar, not the episode - the journal claimed a bar was showing
when the first version let the next beat start a new episode behind it.

**A freeze usually arrives at a page that is already hidden.** The lifecycle
journal records hidden and frozen separately; the first version dropped the
freeze because the page was already "away", so no log could say whether the
browser had frozen it. A thaw is not a return to the screen either.

**`admission` is three-valued.** An unconfirmed queue request omits the field
rather than adding a fourth value, because the protocol test holds that
vocabulary closed.

**WanGP's studio classes do not exist in its DOM.** `shared/gradio/ui_studio.py`
rewrites every `.wangp-studio-*` selector to `#component-N` ids when it builds
the page's CSS, and declares the eleven `--studio-*` variables its themes are
painted from on that id. No class selector can outrank an id, so the bridge's
theme hijack (`theme.css`, bridge 1.9.0) declares its remaps `!important` on
`[id^="component-"]` - importance beats specificity - and the elements WanGP
gave ids of its own inherit from the nearest of those. A remap without the
`!important`, or keyed on the class name, applies to nothing and looks fine
in a test that reads the file; `tests/test_wangp_protocol.py` checks both the
selector and the importance, variable by variable. The look is keyed on one
attribute of `<html>` (`data-minipaint-theme`, the mode); no attribute is
WanGP untouched, and the "off" skin removes it rather than writing a value.

**Gradio's surface variables say what the theme's base declares, not what
the page shows.** Lobe paints its blocks and inputs with rules of its own and
leaves `--block-background-fill` and `--input-background-fill` at Gradio's
dark defaults - slate - so a palette sampled from them put slate inputs and
no group boxes on a black WanGP page (the first screenshot of the hijack).
The tab now reads only the text, the page colour and the accent, and derives
the four surfaces as fixed luminance steps from the page towards the ink
(`SURFACE_STEPS`); the numbers are Lobe's night mode measured. Read a page's
variables for its *colours*, never for its *layout of tones*.

**Gradio quotes a theme's font and puts nothing behind it.** WanGP's studio
themes say `gr.themes.Soft(font=['Verdana'])`, and Gradio writes that as
`--font: 'Verdana'` - a quoted family with no generic fallback (only the five
generic names go unquoted). A browser that will not use Verdana - LibreWolf
under its fingerprinting defence, a phone without it - falls to its default,
a serif, and that is the Times-like WanGP of the first screenshot. The hijack
sets the page in the Forge page's own lists (bridge 1.10.1), which always end
in a generic family; if the WanGP page is ever a serif again, the mark
`data-minipaint-font` on its `<html>` is the first thing to look for, and the
page journal's `theme:` line says what was sent or why nothing was.

**Test a theme feature against the theme's real values.** Bridge 1.10.0 passed
every check and did nothing on the user's page. The checks used a short font
list and a same-origin face; the Lobe theme's list joins three stacks into 380
characters (the vocabulary allowed 300, so no font was sent at all) and its
faces live in CDN stylesheets on another origin (skipped as unreadable). The
tests now carry Lobe's own lists (`LOBE_FONT`, `LOBE_MONO` in
`tests/test_wangp_protocol.py`, from `@lobehub/ui`'s tokens) and its webfont
sheet, and `tests/browser_intercept.py` serves a sheet from a second origin
with CORS; the fix was also checked once against real Gradio 5.29 with
WanGP's own theme and stylesheet (`THEME_HIJACK_2026-09-28.txt` §10). A
length cap on something a theme writes is a guess about every theme there is:
measure the one that matters and leave room.

**A variable holding a gradient is not unset.** `var(--a, var(--b, transparent))`
never reaches `--b` when `--a` holds a gradient: the variable is defined, so it
is substituted, and a gradient in `background-color` makes the declaration
invalid at computed-value time - transparent, the same as nothing. The tab's
palette sampler (`samplePalette` in `browser/minipaint_wangp.js`) therefore
paints its probe from each of a slot's variables one at a time and takes the
first that computes to a colour; a chain of fallbacks was the first version
and dropped the page colour under any theme whose background is a gradient.

**WanGP's GGUF kernels are not in its requirements.txt.** They are a
compiled wheel, `llamacpp_gguf_cuda`, installed by hand from the version
WanGP's `docs/INSTALLATION.md` names, so a WanGP updated the ordinary way (a
pull, then the requirements) keeps the kernels it had. On 2026-10-02 that left
WanGP's newer GGUF path on 1.0.11 kernels where it asked for 1.0.13 or newer:
every GGUF step of LTX 2.3 took about 100 s on an RTX 5090 that runs the same
model in int8 at 3, standalone as much as embedded, and the only sign was one
line from WanGP's prompt enhancer - the one feature WanGP checks the version
for. A day went on pinned RAM, text encoders and VRAM contention before the
wheel was found. `minipaint_neo/wangp/kernels.py` now reads the installed
version against the guide at every launch and recognises WanGP's own
"do not meet the ... requirement" and "kernels unavailable" lines; the
warning is a `kernels:` journal line, a line in Forge's console, and a bar
over the bottom of the WanGP frame (`wangp_warnings` in the interop
snapshot). It is advice, never a gate: nothing is installed for the user,
and a file it cannot read is no warning.

**mmgp pins 40% of RAM on Windows unless told otherwise, and the knob is an
environment variable.** WanGP's offload library page-locks ("Reserved RAM")
the models it streams through the card, up to `perc_reserved_mem_max` ×
physical RAM: WanGP's `--perc-reserved-mem-max` argument when above zero
(WanGP's default is 0), else the environment variable of that name, else 0.40
on Windows and 0.5 elsewhere (`mmgp/offload.py`, `_get_perc_reserved_mem_max`,
read from the 3.8.2 wheel). Pinned pages are never paged out, so on the user's
96 GB machine that was 39 GB nothing else could have while LTX 2.3 was loaded,
and a week's four "CUDA out of memory" failures on a 5090 with 17 GB free were
RAM running out: a pinned allocation that fails raises as a CUDA error. The
child is now started with the variable set from one Settings slider
(`runtime.RESERVED_RAM_VARIABLE`, 25 by default, read at every launch). It
travels in the environment and not on the command line because
`command_line()` is the network surface and nothing else, and its tests say
so; zero sets nothing and drops nothing, which is what a WanGP started by hand
sees. Memory profiles do not change this: 1-4 pin (every model, or the
transformer alone), 3+ and 5 pin nothing, and none of them makes the total
smaller - a model that is not pinned is still in RAM, pageable.

**Every editor over the page is one sheet, and it is ModelSwitchRefiner's.** The prompt editor
of the Send to WanGP popup and the system prompt editor are `window.mcSheet` (that extension's
`javascript/mc_sheet.js`, loaded by Forge on every page) since 2026-11-24, at the user's word:
"you put the gear and system promot editor in minipaint, but those are related LLM studio IMO".
This extension drew them the day before (2026-11-23: "these should look the same ...
consistent and modularized") in `browser/minipaint_sheet.js`, which is gone, with the gear on
Forge's prompt boxes - ModelSwitchRefiner's now. What is left here is this extension's half:
the popup hands `mcSheet.prompt` its text and Enhance callbacks (the intercept route's
`enhance_*`), both doors hand `mcSheet.systemPrompt` a `choose()` (which set a press here would
use, from `routes.editor_answer`) and a `toggle` (the Enhance switch), and without `mcSheet` the
popup types its prompt in place (`typeInPlace`). The instructions are ModelSwitchRefiner's too:
a press sends no `system_prompt` to one whose `capabilities()` says `keeps_instructions`, and
this extension's old overrides are handed over once (`enhance.hand_over`). Do not move the
system prompt editor back into Gradio - a panel of a tab Gradio has set `display: none` cannot
be drawn over another tab, which stacking it over the popup's editor on txt2img needs - nor
into this repository: a second sheet could not stack with the first. The contract is in
`docs/clipboard/CONTRACTS.md`; this repository's browser checks carry a stand-in of it
(`SHEET_STAND_IN_JS` in `tests/browser_clipboard.py`), and the real sheet's checks are that
repository's (`tests/test_sheet_layout.py`), with Enhance callbacks in this extension's shape.
**Ctrl+Enter over Forge is Forge's Generate** (its `script.js` listens on the document): the
sheet stops it on the window's capture phase, and anything else drawn over the page with a text
box in it has to do the same, or a Done presses Generate behind the dialog.

## The sibling repositories

`RJSprod/NEO-webui-auto-tls-https` gives Forge its certificate and, since
2026-09-17, serves it over **HTTP/2 through Hypercorn**, which is what removes
the six-connection limit for everything on Forge's origin. Two things to know
about it: only Hypercorn's public `serve()`/`Config` API is safe across
releases (0.13, which the old `certipie` dependency pinned into venvs, has
none of the internals), and its installer upgrades anything below 0.17.

`RJSprod/SD-Neo-ModelSwitchRefiner` also draws a floating assistant panel over
every workspace and has a focus mode that gives one workspace the whole window.
Two things are shared with it, and both are written down in
`docs/OVERLAY_AND_TAB_HEIGHT_2026-09-22.txt`:

**A dialog layer, `--minipaint-dialog-layer: 2000`.** Everything that extension
draws is below it (1100 for a focused workspace, 1200 for the panel) and it has
a check saying so. The Send to WanGP popup used to draw at 60, which put it
under both of them *and* under this extension's own canvas focus mode - the
report was "I cannot open this menu in focus mode", and it had been opening all
along. Moving either number means moving the check in the other repository.

**An event, `minipaint:overlay`.** The popup dispatches it on `document` with
`{name, open, modal}` when it takes the page and when it gives it back, and the
assistant puts its panel away for it. Fire and forget: nothing waits for a
listener, and a page with none behaves as it always did. A replacement picture
is the same overlay and is announced once.

A third thing is shared since 2026-09-25, and it is a reading rather than a
contract: the assistant's `visible()` (its `forge_assistant_host.js`) takes a
panel whose computed visibility is hidden as not showing, and that is what
keeps a parked WanGP panel - a rendered box, `visibility: hidden` - from being
mistaken for the workspace on screen. The parked rule in `style.css` says so;
a change to either side has to keep the other true.

A fourth is shared since 2026-09-28: **a class, `forge-assistant-focus-root`.**
The assistant's focus mode puts it on the workspace's tab panel (with
`forge-assistant-focused` on the body and `forge-assistant-focus-path` on the
panel's ancestors) and its stylesheet makes that panel fixed over the whole
window with eight pixels of padding, `!important` throughout. The WanGP tab
reads the same class: `style.css` takes the panel's padding and border off
and lays the recovery notice over the frame, and `fitFrame()` gives the frame
the panel's whole height. (The Integration management accordion that rule
also hid is Settings -> WanGP since 2026-11-06 - built by
`minipaint_neo.wangp.settings` through `ui.build_settings_panel`, where Forge
calls an option's component inside its section - so the tab is the frame
alone in or out of focus, and `fitFrame()` measures nothing under the frame:
the Settings panel keeps the accordion's id, and measuring it would take a
Settings page's height off a frame on another tab.) So under
focus the WanGP tab is the frame alone. Since 2026-09-29 (bridge 1.11.0) the
class also reaches *into* the frame: the tab's panel observer hears it and
sends `LAYOUT_STATE {compact}`, and the bridge hides WanGP's own title, tab
strip, model row and model description, so the WanGP page is its generator
form alone. Renaming that class on either side
breaks the other silently - the tab would simply keep its accordion and its
padding - and `tests/browser_intercept.py` carries a copy of the assistant's
rule for that reason (`FOCUS_STAND_IN_CSS`): a change to the rule there has
to be made here too, or the measurement stops measuring the real thing.
Since 2026-10-22 the assistant keeps the workspace's own tab bar along the
window's top under focus by default, and the panel starts at the bar's
bottom edge (`--forge-assistant-focus-top` on the body) instead of the
window's top; `fitFrame()` measures from the column's top to the panel's
bottom, so the frame fills what is left with nothing changed here, and the
stand-in carries the new rule and measures the frame under the kept bar.

`RJSprod/SD-Neo-ModelSwitchRefiner` runs a local LLM. Its logs showed
`llama-server` taking every CPU core for nine minutes with its model on the
CPU, and its GPU placement pointing at the card WanGP owns. That starves WanGP
while it generates. Since 2026-09-26 that repository reads
`minipaint_neo.wangp.presence.report()` — one dict: the card's UUID, whether
the child is READY, and the bridge's last word on whether it is generating —
and on WanGP's card sizes its server to what WanGP has not needed, stops it
when WanGP grows into a reserve it keeps, and caps its processor threads while
WanGP is up. The contract is in `docs/wangp/CONTRACTS.md` and its keys are held
closed by `tests/test_wangp_presence.py`: a key that goes missing, or a pid
that creeps in, breaks that extension and not this one. `generating` is
three-valued on purpose; `None` is "nobody has said", never `False`.

A fifth is shared since 2026-09-29: **the card lease, `minipaint_neo.wangp.turns`**
(bridge 1.12.0). That extension's Voice Box borrows WanGP's card between WanGP's
jobs - `request`, `state` (which renews), `flush`, `release`, `report`, read by
name like `presence`. What it promises: the gate closes the moment a lease is
live (no Clipboard job starts WanGP, is composed or is submitted, and the
executor's 60-second "submit anyway" does not reach a held job), the WanGP task
that is running is never cut off, the bridge holds WanGP between tasks (its own
pause flag, re-asserted, plus the idle claim on its GPU lock while no worker
exists) and says `held` only when nothing is running and nothing will start,
one lease at a time, and a lease not renewed for 20 seconds expires while an
unrenewed bridge hold lets go by itself after 45. Two things that are easy to
break from this side: the functions only record and read - the executor thread
drives the bridge, because it is the one thread allowed to use the control
plane - and `flush` is asynchronous (the lease says `holding` until it is done,
`held` again after), which that extension's code must wait out before it
measures the card. The record's keys are held closed by `tests/test_wangp_turns.py`,
the bridge's behaviour against a working model of WanGP's worker loop and GPU
lock by `tests/test_wangp_hold.py`; that extension's `docs/23-voice-box.md`
section 6 is the other half, and `mc_wangp.py` there checks every one of the
record's keys before it trusts an answer.

A sixth is shared since 2026-10-02: **`minipaintWanGP.generate()`**. The
assistant panel shows a ▶ button on the WanGP tab and calls it: the live WanGP
page added to WanGP's queue with nothing overridden - WanGP's own Generate when
idle, its Add to Queue when busy. It is the queue request with no fields, not
`enqueue()`, because the outbox composes from WanGP's recorded form and that is
not what is on screen. `docs/wangp/CONTRACTS.md` has it; renaming it breaks the
button with nothing said. It is deliberately outside the Clipboard's readiness
gate (below): the user wants it to press WanGP's Generate on whatever model the
page is on.

A seventh is shared since 2026-10-03, and it is that extension's rather than
this one's: **its external LLM API, `mc_llm_api`** (`docs/21-external-llm-api.md`
there), which `clipboard/enhance.py` imports from its folder. MiniMax H3 presses
call `submit_minimax`; LTX 2.3 and 2.5 Distilled presses call `submit_ltx` (the
first frame only, shown to the model) once `capabilities()["kinds"]` lists
`"ltx"`, and an older ModelSwitchRefiner without it is refused with
`ENHANCE_LTX_UNSUPPORTED` rather than sent to the MiniMax writer. Since
2026-10-04 an LTX 2.5 press also passes `model="ltx25"` - only when
`capabilities()["ltx_models"]` lists it, because a writer from before 2.5 has no
such keyword and writes the same prompt without it. LTX 2.5 runs under LTX 2.3's
system prompt by the user's choice: the enhancement view edits
`system_prompts()["ltx23"]` beside MiniMax's two, for both models, and an
override is kept once under `ltx23` (`enhance.PROMPT_SET_OF`).

An eighth is shared since 2026-10-26: **`minipaintWanGP.prompt()` and
`setPrompt(text)`** (bridge 1.14.0, `PROMPT_REQUEST`). The assistant panel shows a
prompt box on the WanGP tab that reads WanGP's prompt and writes what is typed into
it - the box generation reads, the wizard's while WanGP's prompt wizard is on - as
the page's own value, not as a queue overlay, so ▶ afterwards generates with it. A
write counts as a change to the form (the record is saved a second later) but not as
a touch: `state().prompt.touched` counts the WanGP page's own notices, which is what
the box reads again on. Renaming either function, the answer's keys or
`state().prompt` breaks that box with nothing said; `docs/wangp/CONTRACTS.md` has
them and `tests/test_wangp_protocol.py` (`prompt_checks`) holds them. It holds
nothing open, at the user's word ("No live connections!"): a message into the
frame and one back, no request or stream of this page's, and in the WanGP page one
Gradio event whose result stream Gradio closes on the answer (checked on a Gradio
5.29 page carrying the real bridge, `CONTRACTS.md`). A box that polled, or a
stream opened for it, would be the trap above again.

A ninth is shared since 2026-10-26: **a second class, `forge-assistant-wangp-studio`,**
beside `forge-assistant-focus-root` on the WanGP tab's panel - the assistant's Super
Focused mode (its docs/22 §3.39 and §3.40; three presses on its launcher toggle focus and
four, on this tab, Super Focused, which a switch to another tab puts away - both classes
off this panel - until focus comes back to this tab). The tab's panel observer already
hears class changes, and
`layout()` sends `LAYOUT_STATE {compact, studio}` to a bridge that says
`layout_studio` (bridge 1.15.0): `bridge_js.py` lays WanGP's page out as a studio - since
1.15.1 the prompt boxes (by wgp.py's ids) alone in the form's settings column, across every
row, and WanGP's action bar, its progress (by its classes) and the gallery tabs in the
other, the form's row made a grid with its actions column `display: contents` so nothing
moves, every declaration inline `!important` and put back exactly, a divider of its own,
the columns stacked only under 520 px (a Fold 7 at 120% is about 690) - and answers with
`LAYOUT_RESULT {layout, hidden, missing}`. The prompt's box is as tall as its column by a
rule in the studio's stylesheet keyed on a custom property the studio writes on the row,
never by an inline height: Gradio's textbox writes its own height inline on every input
(its autosize), so an inline height of the studio's would be overwritten at the first key
and one recorded to put back would put back a stale one. Renaming the class on either
side leaves super focus showing the compact page with nothing said; `docs/wangp/CONTRACTS.md`
(*Bridge 1.15.0: the studio*) has it, `layout_checks` in `tests/test_wangp_protocol.py` and
`check_super_focus_makes_the_wangp_page_a_studio` in `tests/browser_intercept.py` hold it.
The studio hides the image prompt column WanGP put the bridge's controls in, so
`surroundingsDisplayed` reads an element the layout took out (`data-minipaint-chrome`) as
displayed: a live set behind the layout is still the live set. And a captured Gradio page
for a browser check must hold no picture in a gallery: a gallery holding pictures draws a
button inside a button, the HTML parser closes the outer one early when the file is read
back, and the tree it builds is not Gradio's (`tests/wangp_studio_gradio_5_29.html` says
so); such a page also needs Gradio's own row, column, tab and text-box rules and its
border-box sizing to lay out as Gradio's does (`STUDIO_GRADIO_CSS`; without the text box's
`width: 100%` a textarea is its default 20 columns wide and no drag of the divider widens
it), and a blob address rather than
`srcdoc` for any check that messages it, because an about:srcdoc document's
`location.origin` is "null" and the bridge checks every message against its own origin.
Since 2026-12-08 (bridge 1.20.0, `capabilities.studio_chat`) the studio is that extension's
conversation beside WanGP's own controls: the prompt, a room for the conversation, WanGP's
first and last frames and references, the sizes and the LoRAs on the left (the LoRAs lifted
out of Advanced Mode's tabs - pinned shown, and re-asserted by a `MutationObserver`, because
Gradio writes a tab panel's `display` inline whenever a tab is chosen, overwriting an inline
`!important`), and the gallery, the queue and its history (WanGP's own accordions, so they
fold) and a sticky Generate on the right; both columns sticky and the row sized by
Txt2Img's one-scroller plan (`scrollPlan`), so the left column scrolls to its end first and
then the right, never both - the page's bottom padding comes off the room, or both columns
move together over its last pixels; and under 520 px three pages, Chat, Prompt and Watch.
And that extension's assistant no longer hides Forge's tab bar in Super Focused: focus
mode's Tab Bar in Focus decides it, at the user's word ("i want it to now just work like the
current focus mode").

A tenth and an eleventh are shared since 2026-11-24, and both are that extension's: **the
pop-over, `window.mcSheet`**, which draws this extension's prompt editor and system prompt
editor (above), and **the writers' saved instructions** - `mc_llm_api.instructions`,
`save_instructions`, `restore_instructions`, `adopt_instructions` and
`capabilities()["keeps_instructions"]` (its docs/21 §6.1). Every MiniMax and LTX request that
brings no `system_prompt` runs under what is saved there, so this extension sends none to a
ModelSwitchRefiner that keeps them, and hands its own over once. Renaming `mcSheet`, the options
this extension passes it, or `keeps_instructions` breaks the editors or the hand-over here with
nothing said; `docs/clipboard/CONTRACTS.md` has the shape, and a change is made on both sides.

A twelfth is shared since 2026-12-08, and it is this extension's: **the studio's room**.
The bridge keeps one element of its own in the studio's left column (`data-minipaint-studio=
"chat"`), the same element from one studio to the next, and the tab announces it on the Forge
document as **`minipaint:wangp-studio`** `{open, room}` once a change (`announceStudio`), and
answers **`minipaintWanGP.studio()`** `{open, room, offered}` and **`studioImages()`**
`[{kind, index, label, src}]` - the first frame, last frame and reference pictures WanGP's page
shows, shown meaning shown by WanGP, never by the studio's phone pages (a phone's Chat page
hides them and they are still what the model can be shown). ModelSwitchRefiner draws its
conversation in a shadow root of the room (its `javascript/forge_assistant_studio.js`, docs/22
§3.68), with a choice of at most one of those pictures to go with a message. Renaming the
event, a function or a key of their answers leaves its studio without the conversation, or
without the pictures, with nothing said; `docs/wangp/CONTRACTS.md` (*Bridge 1.20.0: the
studio's conversation*) has it, `check_super_focus_makes_the_wangp_page_a_studio` and
`layout_checks` hold it. Since 2026-12-09 (bridge 1.21.0, `capabilities.studio_video`) the
studio's conversation can be shown a clip of **the video WanGP's gallery shows**:
**`minipaintWanGP.studioVideo()`** `{src, name, seconds}` - the one it plays, else the one
chosen in its strip, else the newest, by its address - and
**`minipaint_neo.wangp.studio.video_file(src)`**, which ModelSwitchRefiner reads by name as it
reads `presence.report()`: the file in WanGP's outputs folder that address plays, or `None`. An
address names a file at most and never chooses one - a path outside WanGP's outputs is never
answered, whatever the address says - and the module logs nothing. Renaming either, the
module, or a key of the answer leaves that extension's studio without its Video…, or its
trimmer without WanGP's file, with nothing said; `docs/wangp/CONTRACTS.md` (*Bridge 1.21.0:
the gallery's video*) has it, `tests/test_wangp_studio.py`, the `studioVideo` scenario and
`check_super_focus_makes_the_wangp_page_a_studio` hold it.

A thirteenth is shared since 2026-12-09, and it is this extension's: **Conversation+'s
macros**, `minipaint_neo/wangp/macros.py`. That extension's Conversation+ (its docs/28) is a
conversation in which its model makes pictures in Forge and videos in WanGP with macros:
snapshots kept under a name. A WanGP macro is the model this page is on and the settings
WanGP records for it, taken from the assistant's ⋯ menu on this tab. That extension reads
the module by name (`mc_wangp.macros_module()`), and only when its `VERSION` is 1 and it has
all five functions:
- `snapshot(model)`, behind the Clipboard's readiness gate, of the model WanGP's page says
  it is on (the sibling's page sends `minipaintWanGP.capabilities().model`), else of the one
  WanGP says it chose last, asked fresh. Never of `control.last_hello()`'s: that is a hello
  the queue's thread took in the last fifteen seconds, which an idle WanGP has none of, and
  until 2026-12-09 it was the only answer - every snapshot of the user's LTX 2.3 Distilled
  was refused as "WanGP has not said which model it is on yet". Its answer carries
  `resolutions` (since 2026-12-12, bridge 1.24.0, `capabilities.resolutions`): WanGP's own
  table of sizes for the model - what its Resolution list offers, each marked where WanGP
  recommends it - from which that extension's model chooses a video's size ("for video, has
  to be one of wan2gp allowable resolution"), `None` from an older bridge;
- `submit()`, one server-executed `api` job at the macro's frozen settings. WanGP's own check
  is asked before it is stored (*Check before you store*), through `outbox.submit`'s
  `settings`, the one way a caller's own base goes in, and only for the server executor.
  Those settings are taken as given: the sibling writes into them, by WanGP's keys, what a
  call changed at the user's asking, and draws a macro's settings from them. Its `loras`
  (since 2026-12-10) are `{name, multiplier}`, each LoRA's word of WanGP's
  `loras_multipliers` - a value a step, a phase, both, or a `:` branch - as `snapshot`
  reads them back (`loras_of`), and `loras=None` leaves the snapshot's two LoRA settings
  byte for byte, which is what the sibling hands while a macro's LoRAs are the snapshot's
  own; `[]` is no LoRAs. Until then a schedule ran as its first number: "the macro are not
  supporting phases that have different values for each step";
- `status()`, in closed `phase` words, with `progress` `{step, steps, fraction, text,
  elapsed}` while WanGP generates the job (bridge 1.22.0) and `None` otherwise, which the
  sibling's card draws;
- `output_files()`, from the outputs ledger (`outputs.paths_for_job`): only files inside
  WanGP's outputs folder, no link;
- `cancel()`, the queue's own.

A sixth since 2026-12-11, read by name apart from the five (that extension says in a
sentence to update this one where it is missing): **`snapshot_of_file(path)`**, a snapshot's
answer, key for key, of the settings a video or picture WanGP made carries, for that
extension's `@object.info` - a file of the user's objects folder made a macro for one
conversation. The bridge is handed a reference note to the file, never the path, and
(bridge 1.23.0, `capabilities.settings_file`) reads it with WanGP's own
`get_settings_from_file` over the file's model's defaults (`compose.Composer.compose_file`,
source `settings_file`); a LoRA the file was made with that the model's folder lacks is
refused with `SETTINGS_LORA_MISSING`, at the user's word ("If a macro from an object tries
to recall a LoRa or a model checkpoint that doesn't exist, I should get an error").

`family` is that extension's word for the target: `minimax_h3` for FL2VA and Ref2VA,
`ltx23`, `ltx25`. Renaming the module, a function, a key of an answer or a family's word
leaves every WanGP macro refused, or its video unshown, with nothing said here.
`docs/wangp/CONTRACTS.md` (*Conversation+'s macros*) has it, and `tests/test_wangp_macros.py`
holds it. It holds nothing open: the sibling follows a job by asking `status()` every two
seconds in its own process, and no page of this extension's is involved.

A fourteenth is shared since 2026-12-13, and it is that extension's: **`window.mcPlus`**,
Conversation+'s way in for another page script (its `javascript/forge_assistant_plus.js`,
its docs/28 §63). The Clipboard's Send selection to lists **Conversation+** last
(`ui.PAGE_DESTINATIONS`), only while `mcPlus.available()` says the room is on the page, and
its press hands `mcPlus.attach([file], {from: "the Clipboard"})` the picture's own bytes as a
`File` - the send plan's, as PNG Info's are, so the settings a picture carries go with it and
that extension's `@object.info.attach` reads them. `attach` opens LLM Studio on Conversation+,
finds or starts the thread and puts the file in the message being written, as its paperclip
does: a chip its ✕ takes off ("as if I attached it manually. So I could also delete it from
the Conversation+ ui"). It answers `{ok, code, message}`; a refusal's sentence is toasted
here and noted in the journal (`send plus: not attached - ...`), and the queued event records
the send as it records PNG Info's, writing nothing. Renaming `mcPlus`, `available`, `attach`
or a key of its answer leaves the entry unlisted or the press unanswered, with nothing said;
`docs/clipboard/CONTRACTS.md` has the shape, `PLUS_STAND_IN_JS` in `tests/browser_clipboard.py`
stands in for it, and that repository's `tests/test_plus_from_page_page.py` drives the real one.

A fifteenth is shared since 2026-12-17, and it is this extension's: **`minipaint_neo.wangp.starts`**
(bridge 1.25.0, `capabilities.starts`). ModelSwitchRefiner's language model has two sizes on
WanGP's card - the whole card while WanGP has nothing to do, a share under WanGP's peak for the
model it runs while it has work - and the user wants the switch the moment a run needs the card
and back the moment nothing is pending. The bridge wraps wgp's `acquire_main_GPU_ressources`, the
one call every run makes before it loads anything, and holds the run there until Forge says the
card is clear (`started`), for `ACK_SECONDS` at most and only while Forge is watching; Forge's
module keeps one `watch` open on the control surface and hands `subscribe`'s listeners each
`start` (with the run's model) and each change between `busy` and `idle`; `pending()` counts
WanGP's worker, task and queue and Forge's own jobs still being prepared. Renaming the module, a
function, `STARTS_VERSION`, an event's or `pending`'s key, or the two operations leaves that
extension sizing its server to WanGP's session peak, as before, with nothing said;
`docs/wangp/CONTRACTS.md` (*Bridge 1.25.0*) has it and `tests/test_wangp_starts.py` holds it.
The wrapper was read against WanGP's `wgp.py` (it imports `acquire_main_GPU_ressources` into
its own globals, which is where the wrapper goes) and run only against stand-ins: if a run is
not announced, WanGP's console's `starts:` line says whether the wrapper went in, and
`minipaintWanGP` has nothing to do with it - it is all server side.

The Clipboard's own presses - the tab's Add to Queue and the gallery popup's
Generate - are gated since 2026-10-03 by `clipboard/targets.py`: WanGP running,
the bridge answering the model check (bridge 1.13.0, `control.model`), the page
on MiniMax H3 FL2VA, Ref2VA, LTX 2.3 Distilled or (since 2026-10-04) LTX 2.5
Distilled, and that model defined and downloaded. Both screens draw their block
from the same answer the press is refused with. The public queue API (`origin`
`api`) and the ▶ button are not gated. LTX 2.5 needed no bridge change: WanGP's
LTX handler gives 2.5 the image inputs it gives 2.3, and the model check walks
WanGP's own functions. The composer hides its Reference card from the
readiness answer's `fields` (`data-wangp-references`), not from a model's name.

Since 2026-10-04 the composer has **History** (`clipboard/prompts.py`): the last
ten prompts its own two doors stored, as typed, recorded in `outbox.submit` and
loaded over `/minipaint-clipboard/prompts`. And every View Outputs entry keeps
the **recipe** of its request (`history.recipe_of_job`, set by `outputs.sync`
while the job is still in the queue and by the executor's `outputs.remember`),
because a finished job is swept two minutes after it ends and Queue Send
History is written only for the composer's jobs and only when a page next asks:
a long unattended run used to leave a video with nothing to Load.

## The host

Windows, Python 3.13, Forge Neo 2.29, one NVIDIA card, ~96 GB of RAM, launched
with `--listen` on a non-default port behind the auto-TLS certificate. The
browsers that matter are LibreWolf on the host and Via on Android; Via cannot
be configured, which is why per-browser connection limits were never an answer
and HTTP/2 was.

## What is still open

Nothing from the 2026-09-17 incident is unbuilt, but some things have never
been exercised on the user's own machine rather than in tests: the HTTP/2 path
on Windows, and the heartbeat's automatic reload of a WanGP view in anger. If
HTTP/2 misbehaves, `--autotls-http1` puts the old server back with one flag.
The heartbeat's whole state is in `minipaintWanGP.state().heartbeat`, and the
settings save's in `minipaintWanGP.state().settings`; every miss, bar, dismissal
and reload is a `heartbeat:` line in the page journal. Saving as the form
changes and the heartbeat need bridge 1.7.0 installed in WanGP, the session guard
bridge 1.8.0, the theme hijack - the page's colours on the WanGP page, over
WanGP's own themes - bridge 1.9.0, the page's typeface bridge 1.10.1, the
compact WanGP page under focus bridge 1.11.0, the card lease's hold bridge
1.12.0, the assistant's prompt box on the WanGP tab bridge 1.14.0, the assistant's
Super Focused studio bridge 1.15.0 (its second layout, the prompt alone beside Generate,
the progress and the gallery, 1.15.1; its third, with the room for that assistant's
conversation, the frames, sizes, LoRAs and queues, 1.20.0), and a send knowing its save of WanGP's form landed
bridge 1.16.0, which also checks a job at the press with WanGP's own `validate_task` (read
against Wan2GP 3a8ced9's `wgp.py`, run only against a stand-in: if a press is refused that
WanGP itself would take, WanGP's console's `check:` line and its `[minipaint check]` lines are
the first thing to look at, and an older WanGP without `validate_task` is simply not checked).
That count wraps WanGP's own `record_model_form` on its one service
instance and has been checked against a fake service, never against the user's WanGP: if
a press says *Not the settings on WanGP's screen* and the page journal's `flush:` line says
"WanGP did not save its form within", WanGP's console's `flush:` lines - each with the count
- are the first thing to look at (a count that never moves is a WanGP whose save never
reaches the service the bridge wrapped). Bridge 1.17.0 is the first whose saves can land
at all (the trap above), joins a job to WanGP's running generation through
`load_inline_queue`, and loads a video's settings into the page for View Outputs' Send to
WanGP through WanGP's own `load_settings_from_file`; all three were read against Wan2GP v19
(ee20770) and run only against stand-ins, never the user's WanGP. If a send still says *Not
the settings on WanGP's screen*, WanGP's console's `flush:` lines say whether the save ran;
if a second job is reported as never reaching WanGP's queue, its `queue` lines and a
`QUEUE_BUSY` in Forge's journal are the first things to look at; and if Send to WanGP opens
the WanGP tab without the video's settings, WanGP's console's `settings:` line says what the
bridge loaded and for which model. Bridge 1.18.0 adds the prompt and LoRAs alone (View
Outputs' Send prompt & LoRAs: WanGP's `get_settings_from_file`, the page model's saved
settings with `prompt`, `activated_loras` and `loras_multipliers` replaced, and
`refresh_form_trigger`), read against Wan2GP's `wgp.py` on its main branch on 2026-11-19 and
run only against a stand-in: if the prompt arrives without its LoRAs, or WanGP's form shows the
old ones, WanGP's console's `settings: prompt and N LoRA(s) put on ...` line (or its absence)
is the first thing to look at, then whether WanGP's own Load Settings shows that video's LoRAs.
Bridge 1.19.0 credits a finished task with the files WanGP made while it ran (2026-11-20), so the
Clipboard hands WanGP every job at once; it has been checked against a stand-in of WanGP's queue
and gallery, never the user's WanGP. If a video lands on the wrong recipe in View Outputs, or a
job says it made more than one file, WanGP's console's `execute <id>: finished with N file(s)`
lines are the first thing to look at (a WanGP that rebuilds its gallery list rather than
appending to it would break the rule); if jobs still reach WanGP one at a time, the journal's
`executor` lines and the hello's `capabilities.queue_many` say whether the bridge was reinstalled.
The
prompt box has been checked against a fake of the bridge's event and a stand-in
of WanGP's page, never against the user's own WanGP: if a typed prompt does not
reach WanGP's box, the WanGP console's `prompt: written` line (or its absence)
is the first thing to look at. The studio has been checked against Gradio 5.29's own
markup of WanGP's Media Generator form (`tests/wangp_studio_gradio_5_29.html`) and watched
on a live 5.29 page with WanGP's own stylesheet and page script through a fake generation
(1.15.1 at 1400, 680 and 400 px), never against the user's own WanGP: if super focus shows the whole form or the
compact page, the journal's `layout:` line (it says what the page did not find) and the
WanGP page's `<html data-minipaint-layout>` are the first things to look at. Its 1.20.0
layout - the room, the frames, the sizes, the LoRAs and the queues - has been checked against
that capture regenerated with those parts (against Wan2GP 9905f0d and 58c475d), never a live
WanGP: if super focus shows no conversation, the journal's `studio:` line (the room announced
or put away) and `minipaintWanGP.studio()` are the first things to look at, then whether the
hello said `studio_chat` (a bridge to reinstall); if a part is missing from the studio, the
WanGP page's `data-minipaint-studio` marks say which it found. Its 1.21.0 gallery video has
been checked against that capture's gallery with videos drawn in it, and `video_file` against
folders made for the test, never a live WanGP: if the studio offers no Video… while WanGP's
gallery plays one, the hello's `studio_video` (a bridge to reinstall) and
`minipaintWanGP.studioVideo()` are the first things to look at; if the trimmer says the video
is not one of WanGP's outputs, where `clipboard.outputs.folder()` says WanGP's outputs are is
the next. The compact page has been checked against
Gradio 5.29's own markup of WanGP 13.14's structure (`tests/wangp_page_gradio_5_29.html`), never against the
user's own WanGP: if the header is still there under focus, the WanGP page's
console line `compact layout: no #wangp-gallery-tabs` and
`<html data-minipaint-layout>` are the first things to look at. The hold has been
checked against a working model of WanGP's worker loop and GPU lock and read
against Wan2GP 91301f0 and cd832e9, never against a real WanGP generating on the
user's card: a hold asked for while a task runs (the task must finish and the
next must not start), a Generate pressed while held (WanGP must say it is
waiting), and a hard flush (the next task must load the model again) are the
first things to watch. The hijack has been checked against WanGP's
stylesheets as read from its repository on 2026-09-28 (`ui_studio.css` and the
four theme files, `ui_styles.css`), never on the user's own install: what the
eleven `--studio-*` remaps and the fixed-colour overrides look like in a real
WanGP page, and whether a theme of Lobe's samples nine solid colours, is the
first thing to look at when it is reported. The page journal's `theme:` line
says how many of the nine the page gave. The model check (bridge 1.13.0,
`wan2gp_bridge/.../model_check.py`) walks WanGP's download path as read from
Wan2GP b8b18f8 and has been run against a fake of it, never against the user's
WanGP: if the Clipboard calls a downloaded model incomplete, the process log's
`clipboard` line `press refused: TARGET_NOT_DOWNLOADED` and the `missing` names
in `control.model(<type>)`'s answer are the first things to look at, and an LTX
2.3 GGUF build is the likeliest to differ (WanGP picks its transformer file by
the quantization setting).
The reserved-RAM cap has been checked against mmgp 3.8.2's resolution order as
read from the wheel, never on the user's machine: if WanGP still pins too much,
WanGP's own console line *Switching to partial pinning* (or its absence) and the
`reserved RAM:` line in the `runtime` column of `logs/wangp-log.txt` are the
first things to look at.
View Outputs' gallery (2026-11-03) draws every output as a tile whose poster is
its video's first frame (since 2026-11-04; the frame at one second before), read
on the server only - the user's word: "It should not require the video to be sent
to the browser to get the first frame. I need this to be fast. On a remote
connection to my host." - by `minipaint_neo/clipboard/posters.py` with PyAV
(Forge Neo's own `av`, 17.1.0 in its requirements, the version
`tests/requirements.txt` pins), else ffmpeg - WanGP's `imageio-ffmpeg` binary in
its environment (`runtime.prefix`), Forge's, or the PATH's - else OpenCV, file by
file. The user's first run (2026-11-04) showed no thumbnails while playback
worked; why the server made none there was never seen. One cause was found on 2026-12-14: WanGP's
*Embed Source Images* (on by default) writes the source pictures into an MP4's tags as
their own bytes, PyAV decodes every tag as UTF-8 when it opens a file, and so it refused
every such output; `_frame_pyav` now opens with `metadata_errors="replace"`
(`tests/wangp_embedded_source_images.mp4`, embedded the way WanGP embeds, is the check's
file). ffmpeg was the next reader, so a tile still marked ▶ needs the lines below. If tiles still show ▶,
Forge's console line *an output's first frame could not be read by ...* (once per
reader and reason) and the page journal's `outputs:` lines (which readers the
server has, why a tile is marked) are the first things to look at, then a
poster's own answer (`/minipaint-clipboard/output/<id>/poster?r=first`, its code)
and the folder `clipboard-output-first-frames/` in the extension's data. Checked
with PyAV 17.1.0 and the system ffmpeg on VP8 WebM, MPEG-4 Part 2 and H.264 MP4 and
on 5,000 outputs in Chromium, never against the user's own WanGP folder, WanGP's
own ffmpeg or in LibreWolf. View Outputs' **Delete from disk** (2026-11-08,
`outputs.delete`, the bar's bin and its dialog) has been checked in Chromium on Linux against
the real route, never on Windows, where a file still open cannot be removed: if a delete says
*That file is still open in another program*, the page has already let go of its video and
asked once more, so WanGP (writing or reading it) or another player is what holds it, and
Forge's console has the line `output … deleted from disk.` only for a delete that happened. The views' place beside a side tab bar has been checked
against a copy of the Model Chain theme's rail rules (`RAIL_STAND_IN_CSS` in
`tests/browser_clipboard.py`), never the theme itself: if a view sits under the
rail, the root's `--minipaint-clip-left` / `-right` say what was measured. The
order, the shuffle and the search are the page's own, over the one listing;
nothing about them is ever written on the host or in WanGP's folder. It holds
nothing open (the user's "no live connection", again): the listing and each poster
are one request with a deadline, and away - another tab on screen, the page hidden
- both of its videos let go of their files rather than pause, because a paused
<video> can keep its download half read and open for as long as the page lives.
Conversation+'s macros (2026-12-09, `wangp/macros.py`) have been checked against stand-ins of
WanGP's control plane, never against the user's own WanGP. If a WanGP macro is refused,
look first at the journal's `macros:` lines: `a job was refused (<code>)` names the
refusal, and the sibling's card shows the sentence. If a snapshot is refused,
`snapshot refused: <code> (<model type>)` says which model it was asked about - `no model`
means neither the sibling's page nor WanGP named one, and a line before it says why WanGP
did not. If a macro's video is made but never
shown, look next at whether `outputs.folder()` is where WanGP writes: a file outside it is
never answered. Bridge 1.22.0's progress for a running task (`status()`'s `progress`) was read
from WanGP's shared state as its keys were remembered (`progress_args`, `progress_status`,
`status`), never checked against WanGP's source: if no bar appears, WanGP's console's
`progress:` line for the task - which says once whether WanGP reported steps, and in which
keys - is the first thing to look at. Bridge 1.23.0's file settings (`snapshot_of_file`,
2026-12-11) were read against Wan2GP's main and run only against a stand-in of its reader:
if `@object.info` on a WanGP video says the file holds no settings or names the wrong model,
WanGP's console's `compose from a file:` line (or its absence) and the journal's `macros:
snapshot of a file` line are the first things to look at, then whether the hello said
`settings_file` (a bridge to reinstall). Bridge 1.24.0's table of sizes (`snapshot()`'s
`resolutions`, 2026-12-12) was read against Wan2GP's main (`get_resolution_choices` and
`shared/resolutions.py`) and run only against a stand-in of them: if WanGP macros offer no
sizes, whether the hello said `resolutions` (a bridge to reinstall) is the first thing to look
at, then WanGP's console's `resolutions:` line, which says once a model why WanGP's table could
not be read. The form state taken out of every task (2026-12-13, `control.FORM_STATE_KEYS`) was
read against Wan2GP's main at v21.21 and run only against a stand-in of its check of setting
names, never the user's WanGP: if a press or a macro is still refused with *Unknown setting:
...*, the name in WanGP's sentence is the first thing to look at - more of WanGP's form state is
added to that tuple; a setting WanGP renamed is not.
