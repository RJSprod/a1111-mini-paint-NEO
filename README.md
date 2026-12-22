# miniPaint for Forge Neo — touch-first Canvas, with the original editor kept

A WebUI extension that adds one **Mini Paint** tab with a choice of two frontends:

* **Canvas** (default): a touch-first image preparation workspace built from ordinary
  Gradio components around **the WebUI's own canvas** — the same ForgeCanvas box the
  img2img and Inpaint tabs use, with its zoom, pan, drop, paste and stroke undo. It does
  four things — **Crop**, **Mask**, **Expand**, **Layers** — laid out like an image
  editor (a big canvas, panels in a rail on the right) and hands the result straight to
  img2img, Inpaint, Extras or ImageStitch. No WebGL is involved anywhere.
* **Old UI**: the original [miniPaint](https://github.com/viliusle/miniPaint) editor in an
  iframe, exactly as before, with its send buttons, ControlNet/Extras destinations,
  verification and transfer log.

Settings → **miniPaint / Canvas** → *Use Old UI (legacy miniPaint)* picks between them
(Reload UI after changing it). Only one frontend is ever built, under the same tab name and
id, so tab order, hidden-tab settings and themes see one stable tab.

Works with [Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo) on
Gradio 4.40 and follows the host theme, including Lobe in dark mode, because every control
is a native Gradio component, the canvas is the host's own, and the extension's CSS only
sets geometry.

There is also an optional second tab, **WanGP**, which runs a WanGP install you already
have in its own process, shows its real UI inside Forge, and gives the Canvas exact WanGP
destinations to send to. It stays out of the way until it is set up, and nothing about it
can stop the Mini Paint tab loading — see [The WanGP tab](#the-wangp-tab).

## Installation

Extensions → Install from URL → this repository's URL → Install → Reload UI.

## Forge's settings, kept through an update

Forge Neo 2.34 will not start on the settings of an earlier version: it stops and asks for
`config.json` and `ui-config.json` to be deleted, and it keeps its UI Presets in a new format.
This extension keeps a copy of those files and puts them back in the new version's format.

It has to be installed, and Forge started once with it, **before** the update: Forge stops
before it loads any extension, so a copy cannot be made afterwards.

1. Update this extension and start Forge once on the version you have. The console says
   *a copy of Forge's settings is kept*, and Settings → Forge settings backup lists it, with how many settings you changed.
2. Update Forge.
3. When it stops and asks, delete `config.json` and `ui-config.json`, then start it again. The
   newest copy goes back by itself and the console says so. For a new Forge folder instead,
   install this extension there and move the `a1111-mini-paint-NEO` folder across from the old
   one before the first start.

The copies are zips in `<Forge data path>/a1111-mini-paint-NEO/forge-settings/`: `config.json`,
`ui-config.json`, the UI Presets, `styles.csv` and `user.css`. One is kept for each run, refreshed
as the files change, twenty for each version of Forge. They hold whatever Forge's settings hold,
file paths and any keys included, so treat one as you would `config.json`.

- Only what you changed goes back. Forge writes its own defaults into those files too, so each copy
  also records what they were, and a setting still at its default is left to the new version. A copy
  made before this was added (2026-12-22) cannot tell and goes back whole, which is why step 1 is
  worth doing again after updating this extension.
- A UI Preset you changed takes the new version's name (*krea* is *Krea-2-Turbo*); the others stay as
  the new version ships them.
- A preset, option or slider end the new version no longer has is left out.
- Nothing goes back by itself over settings that are there, after a reset on the same version, or
  into a version of Forge this extension has not been checked with. Settings → Forge settings
  backup puts any copy back at the next start.

## The Canvas

```
 [☰ Menu] [⌗] [◒] [⤢] [◈]  1024 × 1024 · 3 layers — Layer 2 holds the selection.
 +------------------------------------------------------+  +-------------------+
 |                                    ⛶ 📂 ✠ 🔄 ↩️ ↪️     |  | Layers            |
 |                                                      |  | [New from selection]
 |           the WebUI's own canvas (ForgeCanvas),      |  | 👁 Layer 2   ☑ ▲ ▼ |
 |        as tall as the window has room for,           |  | 👁 Layer 1   ☐ ▲ ▼ |
 |        no scrolling, nothing floating over it        |  | 👁 Background ☐ ▲ ▼ |
 |                                                      |  | [Merge] [Delete]  |
 +------------------------------------------------------+  | [Resize / move by hand]
                                                           | [Re-center layer] |
   ☰ Menu:  Open… · Edit › (Undo, Redo, Reset, Save a copy)  | Size ─── ½ 100% ×2 |
            Panels · Focus                                    | Opacity ────────  |
            Send to › (img2img, Inpaint, Extras, ImageStitch…, Cancel)
```

The action row is one **Menu** button, the four tools as icon buttons — **Crop**, **Mask**,
**Expand**, **Layers**, the current one filled — a **Send to** button, and the status
line, truncated to what is left. The menu holds everything that is not a tool's own
control: *Open…*, *Edit* (Undo, Redo, Reset to original, Save a copy), *Panels* and
*Focus* (toggles), and *Send to* with every destination this WebUI has and a Cancel. The
button on the bar opens that same *Send to* list, under itself, one press instead of two
— one list, drawn in one place, so a destination cannot appear in one and not the other.
Each list closes on the choice; a tap outside or Escape closes it too.
Each tool's controls live in the **rail** on the right — the panel for the chosen tool
is the one showing. The canvas takes whatever height the window has left
below the action row; the rail is never taller than that and scrolls inside it, so the
whole tab is always in view and nothing ever floats over the picture. *Panels* puts the
rail away for a canvas the full width of the window and brings it back (choosing a tool
brings it back too). On a phone the rail moves under the canvas with a bounded share of
the height.

**Getting an image in.** Press 🖌️ in the button row under a txt2img, img2img or Extras
result, use *Menu → Open…* or the canvas's own 📂 for a local file, or drop or paste a
picture onto the canvas. The image is fitted into the box, in Crop, as **Layer 1 over a
white Background of the same size**; a thin line on the canvas marks that size. Two
fingers pinch to zoom and pan; the mouse wheel zooms and the right button drags, exactly
as in img2img; the canvas's ✠ refits and ⛶ fills the screen.

**Crop.** Crop opens with **nothing selected** — a frame over the whole picture is never
a crop. Drag over the part to keep and a frame with corner handles appears over what you
dragged, its size in image pixels written on it; one smaller than 128 × 128 is dismissed
with a *Tiny Debounce* notice in the status line, and the next drag draws again. Then
drag a corner to resize the frame, drag the **grip on its top edge** to slide it, and
move the picture under it with one finger (or the left mouse button); pinch or scroll to
zoom. **Reselect** clears the frame so the next drag draws a new one. The **Aspect** menu
(Free, Original, 1:1, 4:3, 3:4, 16:9, 9:16, 3:2, 2:3, or a custom ratio) reshapes the
frame you have in place and shapes the ones you draw next. **Apply Crop** keeps what is
inside and shows the new size; nothing is selected afterwards, so nothing is ever cropped
twice by accident. A frame you drew survives a trip through another tool; the automatic
one Layers starts with never enters Crop. A crop never stretches.

**Mask.** Paint over what should change, with the same brush the Inpaint tab has: same
colour, same opacity, same high-contrast checkerboard if that setting is on. **Paint /
Erase / Move** pick what one finger does; the **Brush size** slider is the one from
Inpaint's toolbar, moved into the panel where a finger can reach it. **Clear Mask** and
**Invert Mask** are one tap. Edge smoothing (Off / Low / Medium / High) is applied to the
mask when it is sent, so painting stays exactly what the canvas does natively. The mask
is coverage: the colour on screen is never part of what is sent.

**Expand.** Tap an amount (64 / 128 / 256) and a side (Left / Right / Top / Bottom), read
the resulting size, press **Apply Expand**. The new area is masked automatically, plus an
overlap band back into the original so the model has room to blend. *Exact amounts* has
per-side numbers, the overlap width, what to fill the new area with (transparent,
edge-stretched, gray, white, black) and snapping to a pixel multiple. After Apply the
Canvas switches to Mask so the automatic mask can be refined.

**Layers.** The picture is *Layer 1*; under it is a white *Background* the size of the
canvas, so a layer can be hidden, moved or deleted and the canvas keeps its edge. More
layers come from selections: in Layers the frame is a rectangle selection, and **New from
selection** copies what the active layer has inside it into a layer of its own, in place,
above the active layer. **Masked area → new layer** does the same for a painted area,
trimmed to it — the mask brush is the freehand selection. The panel's **layer list** is
the one from miniPaint and Photoshop, top layer first: tap a name to select that layer
alone, tap the box (or shift/ctrl-tap the name) to select several, the eye shows or hides
a layer, the arrows move it up or down the stack; the selected rows are highlighted and
the primary one carries a bar. The selected layers are outlined on the canvas with a
dashed line: **a drag that starts inside that outline moves them**, with a live preview,
and nothing else moves; a drag that starts outside pans the picture, as in Crop. The
picture keeps its zoom and position when the server's new composite comes back; two
fingers, the wheel and the right button still pan and zoom. **Reselect** clears the selection frame so the next drag on the canvas draws a new one
(Layers otherwise starts with the whole picture selected). **Add image as layer…** opens
the file chooser and drops the picture in as a layer of its own, fitted to the canvas —
scaled until it touches it on one side and centred, from its own pixels — without
changing the canvas's size, and opens it for placing at once (below); leave it and it
stays fitted. **Resize / move by hand**
puts a box with round corner knobs on the selected layer and hides everything else in the
panel but **Done**: drag a corner to resize it (the shape is kept; the opposite corner
stays put), drag inside the box to move it, as many times as you like, then *Done* applies
it in one step (one Undo away). **Edges snap**: while a layer is dragged or resized, an
edge that comes within about 14 screen pixels of the canvas's edge — whether or not the
Background is shown — or of another visible layer's edge lands exactly on it, so a layer
meant to sit flush against a border or a neighbour does, without pixel-hunting.
**Re-center layer** brings a layer that was dragged out of view back to the middle of the
canvas. **Size** resizes the selected layers — the slider, or ½, 100% and ×2 — about
their centre, always from the pixels the layer started with, so resizing again does not
blur it twice. **Merge** joins
the selected layers into one (or one selected layer into the one below it); **Delete**,
**Duplicate**, the opacity slider and **Flatten all** act on the selection; the name box
renames the primary layer. Crop trims every layer and Expand grows the Background while
the others keep their place. Sending flattens the visible layers. Every layer step is one
Undo away. What does not carry over from miniPaint is rotation, text and filters — the
Old UI stays the place for those.

**Send.** *Send to* on the action row — or *Menu → Send to* — lists every destination:
**img2img**, **img2img Inpaint**
(the mask goes with the image), **Extras**, and **ImageStitch** in txt2img or img2img —
the image replaces whatever reference images the ImageStitch panel of that tab held,
becomes its only one, the panel is switched on, and the WebUI goes to that tab. The one a
plain send would pick is marked *suggested*: Inpaint when there is a mask or an
expansion, img2img otherwise. The WebUI switches to the destination's tab using its own
tab-switch helpers, the same ones its "Send to img2img" buttons use. Pixels that are
see-through — a hidden layer, a smaller layer over a hidden Background, an expansion —
are **sent as they are**: the picture arrives with real transparency, and at generation
time the WebUI fills it with the colour in *Settings → img2img → For img2img, fill the
transparent parts of the input image with this color* (gray unless you change it; white is
a common choice). Extras gets white. The setting *Send: see-through pixels* can fill them
with white, the edge colour or black on the way out instead; gray is not offered.

**Undo / Redo** (*Menu → Edit*) take strokes back first, then the bigger steps — Open,
Apply Crop, Apply Expand, Clear, Invert, every layer step — in the order they happened.
*Menu → Edit → Reset to original* goes back to the image as it arrived. The canvas's own
✠ puts the image and the frame back the way they arrived.

**What keeps it quick.** The canvas is only ever shown a *display copy* of the composite
— a JPEG, or a WebP when the picture is see-through — while the document on the server
keeps the real pixels; so a step uploads the strokes, never the picture, the history keeps
references rather than encodings, and the drag preview is made at screen size and sent
again only when the pixels changed, not for every move. On a 1664 × 1152 photo a dropped
layer is redrawn in well under half a second where it took several before. Sends and
saves still go out as PNG.

**Focus** (*Menu → Focus*) makes the Canvas fill the window; choosing it again, or
Escape, brings the WebUI back. How it is done, for another extension, is in
`docs/focus-mode.txt`. Every control is at least 44 px tall; on a phone the rail sits
under the canvas.

### Settings (Settings → miniPaint / Canvas)

| option | default | |
| --- | --- | --- |
| Use Old UI (legacy miniPaint) | off | Reload UI to switch |
| Canvas height: fit the window | on | the canvas takes the height the window has left |
| Canvas height when not fitting the window (% of the browser window) | 70 | the canvas's ⛶ fills the window |
| Mask brush size when the Canvas opens | 25 | same scale as the Inpaint brush |
| Expand: snap side amounts to a multiple of | 8 | |
| Send: see-through pixels | Keep transparent | or white, edge colour, black; the WebUI fills kept transparency at generation time with its own img2img background colour (gray unless changed) |

The mask's colour, opacity and high-contrast checkerboard are the Inpaint tab's own
settings (Settings → img2img), because that is where the mask is going. The canvas's
background follows Settings → Forge Canvas: a plain colour when that is turned on, and
otherwise the transparency checkerboard - painted here in the theme's own block colour
under a translucent neutral, the way the PNG Info tab's image box is painted, rather than
in the fixed light grey Forge uses. On this tab the pattern fills the window instead of a
thumbnail, and a fixed light grey is a slab of daylight on a night theme.

`MINIPAINT_OLD_UI=1` in the environment forces the legacy editor for that run without
touching any setting — the lever for when the UI itself is the problem.

## Why the earlier redesign broke the tab bar, and what this one does about it

The first Canvas redesign left Forge Neo showing txt2img with **no top-level tab able to
switch**, and it could not be reproduced on the machine it was built on. The cause is
known and covered by a test: Gradio 4.40's `ImageEditor` is built on PixiJS, which needs
WebGL. In a browser without WebGL (hardware acceleration off, a remote desktop, a policy,
some tablets) the editor throws while it is being mounted, inside Svelte's render pass,
and the whole page stops reacting — every tab, every button — while still looking
rendered. Nothing about the tab bar was ever touched; a single component that fails to
mount is enough.

The answer is not to guard that component but not to use it. The Canvas now draws with
**ForgeCanvas**, the WebUI's own canvas: plain Canvas2D, no WebGL, already on every page,
already themed, already the box users know from img2img. The extension takes the host's
markup and its two hidden image textboxes, creates the JavaScript instance for its tab the
way the host creates its own (one `load` event per canvas), and adds only what the tab
needs on top, inside its own container: a crop frame, one-finger panning and two-finger
pinch, and the mode / tool / size / aspect choices made in the Gradio panels. The smoke
test runs the whole flow with WebGL disabled and expects nothing to differ.

Beyond that, the tab-bar rules from the failed attempt are followed to the letter:

* no JavaScript runs at startup except attaching the canvas — the same kind of `load`
  event the host registers for each of its own canvases — and every other function is
  called from a Gradio event on a user action, with every selector starting at the
  extension's own elements;
* no document-wide observers, no polling of the page, no synthetic clicks on host tabs
  while the page is coming up;
* the host's tab system is only touched at the one handoff point, by calling the host's
  own `switch_to_img2img` / `switch_to_inpaint` / `switch_to_extras`, and, to reach the
  Canvas, by clicking its own native tab button exactly as those helpers do;
* the "send to Canvas" buttons are Gradio buttons created by the WebUI's ordinary
  component hook, next to "send to extras", not injected DOM;
* the transfer to img2img / Inpaint is a plain Gradio output into the same hidden
  ForgeCanvas inputs the host's own send buttons write, so there is no second copy of any
  host state;
* CSS is scoped under `#minipaint_canvas_root` and uses Gradio's theme variables;
* a Canvas that fails to build falls back to the legacy editor, restores Gradio's build
  context, and says so on the tab; a WebUI without ForgeCanvas does the same.

The smoke test in `tests/browser_smoke.py` switches every top-level tab — with WebGL and
without — before it touches a single Canvas feature.

## Working with ForgeCanvas

A few behaviours of the host's canvas shaped the wiring; each has a small answer in
`minipaint_neo/canvas/ui.py` and `javascript/minipaint_canvas.js`:

* **An image and its mask layer travel through two textboxes, and the layer can only be
  drawn once the image has loaded** (the drawing canvas takes the image's size at that
  moment). So every step that replaces the image — receive, Open, Apply Crop, Apply
  Expand, Undo, Redo, Reset — is three chained events: write the image, wait in the
  browser until the canvas has taken it, write the mask layer. The same wait guards the
  handoff into the Inpaint tab: its image first, then its mask once its canvas has the
  image's size. Without this a mask arriving a moment early is silently wiped.
* **The canvas echoes every image it loads** back through its textbox, re-encoded. The
  browser knows which of those are echoes of an image the server sent and strips them,
  so an echo costs a tiny request rather than an upload of the whole picture; anything
  else on that textbox is a picture the user opened, dropped or pasted, which becomes the
  document (with the previous one an Undo away) and clears the old strokes.
* **Stroke history is per image.** A new image or a mask layer written from the server
  starts the canvas's own ↩️ history afresh, so an undo never restores strokes from a
  different picture.
* **The mask's look is the Inpaint tab's.** Colour, opacity and the high-contrast
  checkerboard are read from the host's settings for both the on-screen brush and the
  layers written from Python (Invert, Undo, Expand), so a restored mask looks like a
  painted one.
* **Painting, panning and zooming never go to the server.** No events are bound to the
  mask layer; the canvas's pixels are read only when Apply, Clear, Invert, Save or Send
  is pressed, and the crop frame is read only by Apply Crop and New from selection, as a
  box in image pixels. Dragging a layer is browser-side too: in Layers mode the server
  keeps two hidden textboxes filled — the selected layers as one picture and the other
  layers composited without them — and the drag shows the one over the other, hands the
  offset it settled on to the server through a third hidden textbox, and the composite
  comes back with the zoom and position kept. The layer list is HTML the server renders;
  one listener on the tab hands each tap (select, add to the selection, eye, up, down) to
  the server through a fourth hidden textbox, so the list can be replaced wholesale by the
  next reply.
* **A send names nothing of another tab's, and the browser places the picture.** This
  is the one rule the whole send path is shaped around, and it was learnt the hard way:
  an event that names a component the running page does not contain dies *after its
  function has run*, so the work happens, the send log records a successful send, and
  the answer never reaches the page — along with every browser step chained behind it.
  One stale component from another tab therefore stopped the Canvas sending anywhere at
  all. So the server now flattens the picture, says where it goes and hands both to the
  browser as a plan, and the browser places it: into a host canvas's hidden textbox, or
  into a Gradio component through the ordinary upload route, the way a person dropping a
  file does. The one event that names those components is a hidden button the browser
  presses only when it has just found out it cannot place the picture itself, so a
  component that is not on the page costs that destination and nothing else.
  `docs/CANVAS_SEND_2026-09-18.txt` is the incident and the change.
* **ImageStitch is reached the way its own buttons reach it.** Its reference gallery is
  an ordinary Gallery, emptied and then handed the file — a Gradio gallery that is
  holding a picture has no upload input until it is cleared, which is also what makes
  the arriving image its only reference; the box that enables the panel is Forge's own
  InputAccordion checkbox, ticked from the browser so the host's accordion follows it,
  exactly as when a user ticks it.
* **Gradio rebuilds a component after an update output, and under Forge the rebuilt
  copy of a ForgeCanvas textbox reads arrays instead of images.** Any event that answers
  a component with `gr.update()` or `gr.skip()` makes Gradio keep a per-session copy of
  it, reconstructed from the arguments it was created with. Forge switches that
  recording off before its own `LogicalImage` class is defined, so the copy is built from
  the plain Textbox arguments and comes back with `numpy=True`; every read of that
  textbox from then on is a numpy array, and code expecting an image fails. That was the
  "crop, undo, crop again" error. The Canvas's own two textboxes are therefore a subclass
  whose default is `numpy=False`, which survives the rebuild; and the host's img2img and
  Inpaint textboxes are never answered by the backend at all — the image and the mask
  travel as PNG data URLs and a browser-side step writes exactly the chosen textbox,
  leaving the others untouched. Only Extras, an ordinary `gr.Image`, is written from the
  backend.

## The WanGP tab

A second top-level tab, **WanGP**, that runs the [WanGP](https://github.com/deepbeepmeep/Wan2GP)
you already have in its own process and shows **its real UI** inside Forge — not a
Forge-side copy of its controls — and puts WanGP destinations in the Canvas's *Send to*
menu. It is entirely separate from Mini Paint: its own tab, its own settings entry, its own
routes, registered alongside the ones above rather than in place of them. If any part of it
fails to load, one line says so in the console and the Mini Paint tab is exactly as it was.

**Setting it up.** Open the tab and press *Start Setup*. Five steps: the folder that
contains `wgp.py`, the Python environment that runs it (Conda environments are found for
you, and either way the wizard *probes* the one you pick — it runs a harmless command in it
and records whether `<prefix>/python` or `conda run -p <prefix>` is the one that actually
works), the GPU it may use, the bridge plugin, and a checklist of thirteen security and
launch checks. Nothing is written until every mandatory row is green, and the last four
rows need WanGP up and the page loaded, so *Run the checks* is usually pressed twice.
Nothing is moved, copied or downloaded: your WanGP keeps its models, presets, LoRAs and
outputs where they are, and Forge's own Python never imports it. The setup is remembered in
`<Forge data_path>/a1111-mini-paint-NEO/wan2gp.json`, and the setup it replaces is kept as
a backup you can restore. The wizard also remembers the last folder and environment (and
card): after a *Reinitialize* they are already in their boxes, still to be checked and tried,
because nothing is trusted on memory.

**What actually runs.** Nothing starts when Forge boots; opening the tab asks for WanGP and
the tab shows a *starting* card with a *Check again* button rather than holding a Gradio
event open for a cold model load. The child binds `127.0.0.1` on a port the kernel picks,
with `CUDA_VISIBLE_DEVICES` set to the **UUID** of the card you chose — not its index, so a
reboot cannot repoint it, and a card that is missing means nothing starts rather than
something starting on the wrong one. `--listen`, `--share`, `--open-browser` and `0.0.0.0`
are *refused* by the code that builds the command line, not merely left out of it. The
browser never learns that port: the tab's iframe is `src="/wan2gp/"` — a path on the Forge
origin — and a reverse proxy inside Forge streams both directions with nothing buffered, so
a long generation's queue events are not cut short and a large upload is not held in
memory. Its destination comes from the runtime object and from nowhere a request can reach.
A WanGP plugin's own web app, which WanGP mounts at a path of its own (Showrunner's, since
Wan2GP v19), is reached through the same proxy: a page there that is not found without the
`/wan2gp` prefix is asked once more with it, and that path keeps the prefix from then on, its
WebSockets included.
Stopping only ever touches the child this extension started, by its own process group or
Windows job object; nothing is ever killed by name, so a WanGP you started yourself is left
alone.

**Sending a picture.** *Menu → Send to* asks the WanGP page in your browser what image
inputs it can accept *right now* — one bounded question, when the menu opens, and never
again while it stays open — and turns the answer into exact lines: *Send Image to WanGP
Start Frame*, *… End Frame*, *… Reference*. There is no remembered list and no table of
model names, so an input that is switched off or full is a line that says so and does
nothing, and when there is no live WanGP page in that Forge tab the menu says to open it
and choose a model. Choosing a line flattens the canvas to a PNG on the server and hands
the browser nothing but that file's 32-character id — never a path — and a small plugin
inside WanGP reads it, puts the picture in the input you named through an ordinary Gradio
event, and proves that is where it went. Only that acknowledgement switches you to the
WanGP tab; a send that cannot be proved leaves you in the Canvas with one line saying why,
and the detail in `logs/send-log.txt`. References **append**: two already there become
three, in their original order, never one. Nothing is generated for you — you set the rest
up in WanGP and press Generate yourself.

**Sharing the machine with a local LLM.** If the *SD-Neo-ModelSwitchRefiner* extension
is installed, it asks this tab in-process which card WanGP is on and whether it is
running, and keeps its `llama-server` out of the way: on WanGP's card it takes only what
WanGP has not needed and stops when WanGP needs the room, and while WanGP is running it
runs on fewer processor threads. Nothing to set up here; the settings are on that
extension's side (`docs/wangp/README.md`, *Sharing the machine*).

**The bridge plugin.** The piece inside WanGP is `wan2gp-minipaint-bridge`, shipped in
`wan2gp_bridge/` and installed by setup step 4 into `<WanGP root>/plugins/`. It writes
inside its own folder and nowhere else, refuses to replace a folder that is not ours, and
needs WanGP restarted afterwards because plugins load once at startup. It is the only part
of the whole integration that knows a WanGP element id — one file, `compatibility.py` — so
when WanGP moves an input that is the file to correct and nothing in Forge or the browser
changes. A build that does not expose an input the bridge needs fails closed: the tab keeps
working, and *Send to* offers nothing rather than something that looked about right.

**If the WanGP view stops answering.** While the WanGP tab is on screen, the page asks the
WanGP page inside it every five seconds whether it is there — a message inside your browser,
with no request to Forge and nothing held open — and nothing at all while the tab is hidden
or another tab is showing. Every unanswered beat goes in the page's log with whether the
WebUI page itself was running late, which tells a busy browser from a WanGP that stopped.
After twenty seconds without an answer (a minute for a WanGP page that has not finished
loading), the tab says **WanGP stopped responding** with **Reload view** and **Dismiss**, and
reloads the view itself ten seconds later unless dismissed. Reloading the view loads the
WanGP page again in the same frame: WanGP's queue and a generation it is running live in
WanGP's own process and carry on. At most one automatic reload every two minutes and three
in the life of the page; after that the bar only offers the button. What it cannot see is
WanGP's own connection stalling while its page still runs — the log says when a bridge
request has waited on WanGP for a long time, and nothing is reloaded for it, because a
generation can hold a request for minutes without anything being wrong.

**If the WanGP view answers and does nothing.** That is a different failure, and the one
that turned out to be behind "the frame froze": Gradio marks a page's session *closed* the
moment its heartbeat stream drops — for any reason, and the embedded page's heartbeat rides
Forge's own connection — never marks it open again when the browser reconnects a second
later, and deletes the closed session's state as soon as it is more than an hour old. WanGP's
handlers then run on a copy of the build-time state: the queue and the progress go blind,
presses do nothing, while the bridge's own requests keep answering. Bridge 1.8.0 guards that
inside WanGP — a session heard within the last fifteen minutes is never expired, and a
heartbeat that reconnects reopens its session — and says on every answer whether the page's
state is still the one it had. If it is not, the tab shows **WanGP's page lost its session**
with the same *Reload view* and *Dismiss*, reloads the view within the same bounds, and asks
the page once, with a probe that writes nothing, whenever you return to the tab. Every step
is a `session:` line in the page's log.

**Why the WanGP tab is never hidden.** Forge switches an unselected tab's panel off with
`display: none`, and a page inside a box that does not exist is not rendered, so every
return to the WanGP tab was a relayout of the whole WanGP page. The WanGP panel is therefore
*parked* rather than hidden while another tab is selected: still a laid-out box, fixed in the
window, invisible and untouchable, at the width it has in its place, so the page keeps its
layout and comes back without a relayout. The page's log says `tab: the WanGP tab left the
screen; its page is parked` and, on return, how long it was parked and how many of its frames
the browser ran meanwhile — and on Firefox that count stays near zero, because Firefox
throttles a document whose frame is invisible; Chromium keeps the frames flowing. Nothing
reloads and nothing changes on screen; `docs/wangp/PARKED_PANEL_2026-09-25.txt` is the whole
story, including what the freeze it was built for turned out to need instead.

**One WanGP, and an emergency stop.** The extension runs one WanGP per machine, not just
per Forge: a second Forge server started against the same install finds the first one's
lock and refuses to start another (`WANGP_ALREADY_MANAGED`) rather than putting a second
process on the same card. Settings → *WanGP* also has **Restart WanGP now**, the
emergency option: it ends every process of the WanGP this extension started — the whole
process tree, a generation in progress included — waits until each one is gone, reads the
chosen GPU before and after so the report can say how much memory came back, invalidates
every browser session and any queue request in flight, and starts a fresh WanGP. It never
touches a WanGP you started yourself or any other process on the card.

**What the WanGP page wears.** The bridge plugin carries a stylesheet that dresses the
WanGP page over whichever theme WanGP's own settings picked — a hijack, since WanGP's plugin
API can add a script but not a theme — and Settings → *WanGP* → **WanGP tab:
what the WanGP page is dressed in** says where its colours come from: *Match this page's
theme* (the default: this page's text, page colour and accent, read by the tab, with the
surfaces between them derived a shade apart the way Lobe lays a black page out, so Lobe's
night mode is what WanGP wears too), *Mini Paint's own dark and light*, or *WanGP's own
theme*, which leaves WanGP alone. With either of the first two the WanGP page is also set in
this page's typeface, the faces it loaded included - from a CDN too, as Lobe's are (bridge 1.10.1). Needs the bridge installed
from setup step 4 and WanGP restarted, and reaches the page at the next Reload UI. `docs/wangp/README.md` has the
detail, and `docs/wangp/THEME_HIJACK_2026-09-28.txt` the design.

**How much RAM WanGP may pin.** WanGP's offload library page-locks the models it streams
through the card, up to 40% of the machine's RAM on Windows unless told otherwise — RAM nothing
else can have while a model is loaded. The managed WanGP is started with that cap at 25%, and
Settings → *WanGP* → **WanGP: RAM it may pin for its models (% of system RAM)**
moves it (0 leaves WanGP's own cap). Above the cap WanGP pins what fits and streams the rest
from ordinary memory — slower for that part, not a failure. A change takes effect the next
time WanGP starts. `docs/wangp/README.md` says why.

**Focus mode.** With the Forge Assistant's focus mode on (SD-Neo-ModelSwitchRefiner; three
presses on its header or launcher), the WanGP tab is the frame alone — the whole window,
nothing reloaded and nothing moved — and the WanGP page inside it is
its generator form alone: WanGP's title, its tab strip (Media Generator … About), the model row
and the model's description are hidden, so the frame starts at the Lora preset row and the
galleries (bridge 1.11.0). Leaving focus puts it all back. Under focus you are creating, not
choosing a model; to change model or open another WanGP tab, leave focus first.

**Settings → WanGP: integration management.** Once WanGP is loaded the WanGP tab is the
frame and nothing else, down to the window's bottom: the *Integration management* accordion
that sat under it moved to a section of its own on Forge's Settings page, **WanGP**, beside
*miniPaint / Canvas* (2026-11-06, at the user's word: "the whole tab should now be the frame,
and the integration managements should be a webui settings menu options"). It holds
**Reinitialize** with its confirmation, **Restart WanGP now** and its report, **Copy
diagnostic report**, the **Console** with Refresh and Clear, and the two WanGP options that
were under *miniPaint / Canvas* (the look and the RAM cap; their stored values are kept). A
restart or a reinitialisation pressed there has the WanGP tab paint what is true now. Setup
stays in the tab — it is what the tab shows until the integration is set up, with a console
of its own under the checks — and the error card's *Reinitialize the integration* opens
Settings → WanGP with the confirmation showing. Nothing in the section is a switch: the
wizard's fields are not duplicated there, and there is no checkbox that would mean
"reinitialize" forever.

**Reinitialize** (Settings → WanGP). It stops the
WanGP this extension started, forgets which install, environment and GPU it was pointed at,
and brings the tab back to the wizard. It uninstalls nothing and deletes no models, LoRAs,
presets, outputs or other plugins.

**Not yet proven on real hardware.** The integration was written without a WanGP, a Forge
or an NVIDIA driver to hand, so every claim about a WanGP element id, a proxied WebSocket,
Forge's authentication boundary or Windows process ownership is unverified.
`docs/wangp/PHASE0.md` is the checklist for settling them on a real install — what to run
and what result proves it — and it is honest about which boxes nobody has ticked.
`docs/wangp/README.md` is the operator's guide: what is stored where, what is deliberately
never stored, the invariants you can check yourself, and how to read a failure code. The
specification both follow is `docs/WAN2GP_TAB_DESIGN_INTENT_REVISED_2026-09-06.txt`.

## The Clipboard tab

A third top-level tab, **Clipboard**: a small file browser over one folder on the Forge
host (left, two thirds), and a small **WanGP request** composer (right, one third) — three
cards for *First Frame*, *Last Frame* and *Reference*, a prompt box, and one button, **Add
to Queue**. It is the first client of a **public browser API** any extension may call,
`window.minipaintInterop`, contract `minipaint.wangp.queue/v1`.

**The rule.** A request is an overlay on the live WanGP page. A card left at *Use WanGP* and
an empty prompt mean *whatever the WanGP page has right now*; a filled card or a typed
prompt overrides the page for that one queued task and is put back afterwards. So an empty
composer asks WanGP to run the page exactly as it is, a card put back with its × changes
nothing on the WanGP page, and a picture a MiniMax model cannot use is kept, badged *Not
used by current model*, sent, and reported as ignored rather than refused.

**Four models, and only when WanGP is ready for them.** The composer sends to **MiniMax H3
FL2VA**, **MiniMax H3 Ref2VA**, **LTX 2.3 Distilled** (WanGP's `ltx2_22B` on its distilled
pipeline, the GGUF builds included) and **LTX 2.5 Distilled** (`ltx2_25_22B` on its distilled
pipeline, the NVFP4 build included) - to either LTX a first and a last frame and never a
reference: no Reference card, no +Ref, and an inherited one is taken out of the request. Not
LTX 2.3 or 2.5 Dev, not the MSR or EditAnything workflows, nothing else in WanGP. The WanGP
section - the cards, the prompt, History, the enhancement button, Add to Queue and the
toolbar's +First / +Last / +Ref and Auto - is simply not there until WanGP is running, its bridge
answers, its page is on one of the four, and that
WanGP defines the model and already has every file it would fetch before generating (so a
press never starts a download). One quiet line says which of those is missing, with **Check
again** beside it. It is asked when the tab opens (which is when a model chosen in the WanGP
tab shows here), after a job this page ran ends and on Check again - never on a timer - and
every press is asked again on the server, fresh, so a refused press stores nothing. The queue, Cancel everything and View
Outputs stay. A file check WanGP could not finish is said (*Its files could not be
checked.*) rather than read as a missing file. The public API (below) is not gated: another
extension chooses its own model.

**Auto: two taps a request.** Beside +First, +Last and +Ref the toolbar has **Auto**, which is
those and Add to Queue in one press: tap a picture, tap Auto, and it is queued - WanGP starts
it when idle and queues it behind the run when not. The picture goes in every role **☰ Menu →
Auto Options ›** ticks (First Frame and Reference until changed; any of the three, several at
once, never none) that the model on the WanGP page reads: never a reference to LTX 2.3 or 2.5,
and a role the live page says it does not take is left out and said. A model that reads none
of them is refused, never sent the picture somewhere else. Everything else is the composer's -
the prompt as typed and the cards Auto does not fill, each the WanGP page's own where empty -
and Auto changes none of the cards, so the composer is the template a run of pictures is sent
from. Presses reach the server in the order made, an archive picture is copied into the storage
folder first. The gallery popup's Auto, beside its Generate, is not this one: it sends the
picture in the roles ticked in the popup.

**Press as often as you like.** Every press is a job in a queue the **server** owns, kept
beside the draft and the history, so a refresh, a closed tab or a second browser loses
nothing. With the server running jobs (the default, *Press it and walk away* below) each
goes into WanGP's own queue as soon as it is ready. A job a page runs itself is sent one at a
time, in the order pressed across every browser, by the page that composed it — so a job
uses the WanGP settings its user is looking at — and the tab shows them under the button
with *Cancel*, *Retry* and *Run from this page*. The
first job to find WanGP idle **starts the run**, through WanGP's own generate trigger; the
ones behind it join that run. The decision is made inside WanGP from WanGP's own
process-wide "is a generation running" flag, never from a guess in the browser, and when
that flag cannot be read the request is staged rather than started.

**What you get back.** *WanGP started generating it.* when the request's task is the one a
running loop is on; *Added to WanGP queue.* when a task carrying the request appeared in
WanGP's queue, with how many sit ahead of it; a refusal only when WanGP recorded one for
exactly that request; otherwise *WanGP did not confirm…* — never a claim WanGP did not
prove, and never a retry the machine decided on. Each confirmed recipe goes into **Queue
Send History** (the prompt only if you typed one here), where *Load* puts it back into the
composer without queueing anything. Once WanGP has a job, the page that queued it keeps
asking the bridge where its task is and the card says so: *In WanGP's queue, 2 ahead of
it*, *WanGP is generating it*, *Left WanGP's queue*.

**History** (under the prompt). The last ten prompts sent to WanGP from here - from the
composer or the gallery's Send to WanGP popup - **as you typed them**, never the prompt an
enhancement wrote from them. It opens a dialog over the page: newest first, each with when,
the model it was sent to and whether it was enhanced, the text clamped to four lines with
*More* to read the rest, and the list scrolls. **Load** puts those words in the Prompt box -
the pictures, the enhancement switch and the queue stay as they are, and nothing is queued.
The same words sent again move to the top instead of taking a second place. A press that was
refused is not in it; one that was stored is, whatever became of it. Escape, Close or a
press outside the dialog closes it.

**Enhanced prompts** (off by default). With the *SD-Neo-ModelSwitchRefiner* extension
installed and its LLM Studio set up, the enhancement switch sends the typed prompt to one of
its writers first, and WanGP gets the written prompt: the **MiniMax H3** writer, with the
pictures the model reads, for whichever H3 model (FL2VA or Ref2VA) the WanGP page is on; or
the **LTX** writer, for LTX 2.3 and 2.5 alike, which is shown the first frame itself (the
language model's vision, not a caption) and nothing else, and turns whatever was typed - a
line, a list, a shot plan - into one paragraph in the shape Lightricks' prompting guide asks
for, without adding a style, a camera move or a mood nobody asked for. LTX 2.5 is written
for under exactly the LTX 2.3 system prompt: one set of instructions, one override, for
both. ModelSwitchRefiner keeps each LTX prompt it writes in Prompt Studio's history as a
**[No settings]** entry, saying which of the two it was for. The job waits in the Queue as
*Enhancing* with the writer's own progress, and goes to WanGP in press order once its prompt
exists. One button under the prompt opens the **system prompt editor** - ModelSwitchRefiner's,
since the instructions are its writers' and are kept there (below) - with this tab's switch at
its top and the six system prompts the writers run under (FL2VA, Ref2VA and the LTX set 2.3
and 2.5 share, each with and without a picture), opened on the pair the next press would use;
it takes an override that is kept across sessions, restores the default, and asks before an
unsaved change is thrown away. What is saved there is what every request runs under -
LLM Studio's own MiniMax workspace's too. Overrides this tab kept before 2026-11-24 are handed
to ModelSwitchRefiner once, at the first start with it, and none of its own is sent with a
press after that; to an older ModelSwitchRefiner, which keeps none, they are still sent, but
can no longer be edited from here.
**Cancel everything** empties the whole line - the writer's requests and the pending jobs -
in one press; jobs already being sent finish, and nothing in WanGP's own queue is touched.

**View Outputs** (under the queue). Every video in WanGP's output folder - its subfolders
included, the ones this tab asked for and the ones made in WanGP itself, each once - over the
whole window, below the tab bar and never under it, or beside it when the Forge Assistant's
Transpose View runs the tab bar down a side (as do History and Archives), as a **gallery** or
a **slideshow**, one
list in one order between them, switched on the bar along the top. The **gallery** (where it
opens until the bar says otherwise) is the whole folder as a grid, drawn the way an archive
is: every video a tile, only the rows near the view in the page, and each tile's poster - the
video's **first frame**, read once on the server - by Forge Neo's PyAV, else by WanGP's own
ffmpeg, else OpenCV; the page never fetches a video to draw a tile - and kept there and by the
browser for a year, asked for only for the tiles in view (and the row either side), eight at a
time over HTTP/2, so a fling or the scrubber on its edge asks for nothing on the way.
**A tap** selects a video and plays it right there in its tile, muted and on loop (a tap on it
again pauses it); **a double tap** - or a right click, a long press or Enter - opens it in the
slideshow, and Escape comes back. Only one video ever plays: the tile's preview and the
slideshow's player each let go of their file when the other takes over, and both let go while
another of Forge's tabs is on screen or the page is hidden (the slideshow coming back where it
was). No live connection: nothing is held open or polled - the listing and each poster are one
request with a deadline. A slider on the bar
counts **videos per row**, as the Clipboard grid's counts pictures, and Fit / Fill puts the
whole frame in each tile or fills it. The **order** - newest, oldest, name either way, largest,
smallest - is one choice on the bar, and **Shuffle** puts the list in a new random order in
this page only: no file is renamed, moved or touched, the bar says so, and the shuffle is kept
for the browser tab until it is pressed again. A **search** narrows both views by name, prompt
or model, and the order, the view, the count per row and the fit are remembered. Under the
grid a line says what the selected video is, with Slideshow, Load, Send to WanGP and Prompt &
LoRAs beside it. Every tile has a **full-screen button** in its corner (F does the same for the
selected one), which puts that video full screen at once (below).
The **slideshow** is the output in a stage with its own controls under it and a filmstrip of
the sixty round it, stepped through with ‹ ›, ← → or a sideways swipe - a finger's, or a drag
of the mouse, which is what a remote desktop's swipe arrives as - in the gallery's order. The
swipe follows the finger and slides back when it is too short. ↑ ↓ are the volume (remembered),
Space plays and pauses, Shift with ← → is a second and , . a frame. A tap on the video plays
and pauses it, and a **double tap** goes back to the gallery on that video.
**Full screen, swiped through.** The stage goes full screen from a tile's corner button, the
player's own Full screen or F, and **stays full screen from one video to the next**. It is the
video alone, fitted to the screen: no caption, and the controls drawn over the video only for
three seconds after a tap, a key or a moving mouse (and while the timeline is held), so a tap
anywhere pauses or plays and shows them, and a **double tap** goes back to the slideshow. A
sideways swipe or drag, the arrows drawn at its sides, or ← → step through the list, with a bar
along the top saying where you are and choosing the order - **Newest** (newest to oldest by when each
file was made), **Oldest**, or **Shuffle** (pressed again, a new shuffle) - the same order the
gallery and the slideshow use, kept the same way. A video loops, as the player's Loop says (on
until turned off). Leaving full screen opened from a gallery tile comes back to the gallery on
the video it ended on. A video only the
folder knows has no request behind it, so it has no recipe to Load (below) and is never
marked as a match; it is listed by an id that names nothing, and the folder is read from its
directory entries and a stat of each, nothing opened, so a file deleted meanwhile is gone at the
next look. The controls are the page's rather than the browser's, so they are the same on
every browser and phone - play and pause (or press the picture), a timeline to scrub
(the file is served with byte ranges), a frame back and a frame forward, back to the start,
**loop** (on by default; Android's own player has none), **mute**, **speed** from ¼× to 2×
and **full screen**, which keeps these controls - and which is the stage's own, so it stacks on
a page that is already full screen (the Forge Assistant's focus mode makes the whole page full
screen) and comes off again leaving that one where it was. **Send to WanGP** (an icon of
sliders), loads the video's settings in WanGP and opens the WanGP tab on them: the
model, the prompt, every setting and the source pictures the video carries, read by WanGP's own
loader exactly as its *Load Settings From Media File* box reads them - WanGP's form is saved
first, as that box saves it, and a video of another model switches WanGP to that model. The
view closes and the WanGP tab opens only once WanGP says it loaded them; a video WanGP finds
nothing in, a file that has gone, or a WanGP that is not open yet stays here and says why. It
is offered for MP4, MKV and MOV, the videos WanGP writes its settings into, and for any of them,
whoever asked for it. It needs bridge 1.17.0. **Send prompt & LoRAs** (an icon of lines and
a pen, beside it) is the separate, lighter send: only the video's **prompt and its LoRAs** (with
their multipliers) go to WanGP and **replace** whatever its page has - every LoRA, so a video
with none leaves WanGP with none - while the model, every other setting and every picture stay
exactly as WanGP shows them, nothing switched. WanGP's form is saved first, the prompt and LoRAs
put over it and the form filled again, through WanGP's own functions. The view closes on the
WanGP tab, unless a LoRA the video used is not in WanGP's LoRA folder for the model on its page:
then it stays and says how many, because WanGP will not generate until it is there or taken
off. It needs bridge **1.18.0** (reinstall the bridge from Settings → WanGP); an older bridge,
which would load everything, is never asked. **Delete from disk** (a bin, the bar's last
button) deletes the video's file from WanGP's outputs folder - after a dialog that names the
file and says it cannot be undone, Cancel with the focus, Escape or a press beside it to keep
it. The player lets go of the file first (on Windows a file still open cannot be removed), the
next video takes its place, and a file another program still has open is said so, with the
video given back. Loop, mute and speed are remembered. On a
keyboard: Space or K plays, ← and → step a frame (with Shift, a second), ↑ and ↓ (or Page Up
and Page Down) are the previous and the next output, L loops, M mutes, F is full screen, and
Escape leaves full screen, then the slideshow for the gallery, then the view. A button a video
cannot use - Send to WanGP and Send prompt & LoRAs on a WebM - is not drawn at all (until
2026-11-19 it was marked hidden and drawn anyway, its size being pinned inline). Under the picture: its
name, the model that made it (LTX 2.3 or 2.5, MiniMax H3), and the prompt as it was typed,
with the one an enhancement wrote for WanGP under it on hover. **Load**, beside them, puts
the recipe that made the output back into the request - the prompt as it was typed and each
picture still in the library, *Use WanGP* for what was inherited, a deleted picture or one
that was never in the folder - and queues nothing. Every output keeps that recipe itself,
taken from its job while the job was still in the queue, so Load works for any video: one
the server generated while nobody had the tab open (a long LTX run), one the gallery's popup
asked for, one older than the Queue Send History's two hundred. An output from before
recipes were kept loads from its Queue Send History record, and one with neither says so; a
video made in WanGP has no request to load here, and its Load says to use Send to WanGP. It is its own document,
not a view of the queue, so closing the WebUI does not empty it — last week's videos are
still there next week. A job the server ran is tied to its files exactly, by the paths WanGP
handed back; a job a browser page ran is matched to the files that appeared while it was
running, and the gallery marks those as a match rather than a fact. The videos are never
moved, copied or deleted, and Send to WanGP names one to WanGP rather than copying it: a note
in the handoff folder holds where it is, and the browser holds only the note's id.

**The browser.** Menu → *Choose storage folder* first: Clipboard keeps its pictures in that
folder on the machine running Forge and nowhere else, and never names it to the browser —
every thumbnail is fetched by an opaque id. Upload, paste (Ctrl+V, or the paste panel when
the browser will not let the page read its clipboard), drop a file on a card, sort, choose
how many pictures a row holds, rename, delete, refresh (files dropped into the folder by hand appear),
and *Send selected to* Mini Paint, img2img, Inpaint, Extras or ImageStitch by the same
routes the Canvas takes - or to **PNG Info**, which only the Clipboard offers: it is handed
the file's own bytes, the way a file dropped on it would be, so it reads the generation
parameters Forge wrote. And to **Conversation+**, ModelSwitchRefiner's, while it is on the
page: the file is attached to the message being written there, as if attached by hand. A Forge PNG keeps every byte, so its generation parameters survive.

**The whole folder, in view first.** The storage folder is **not paged**: it is listed whole,
in one answer, and drawn the way an archive is (below) - every picture gets a tile, but only
the rows near the view are in the page, the thumbnails **in view load first**, a few at a time
with a deadline each, a fling across the folder asks for nothing on its way, and a thumbnail
seen once is kept by the server, by the browser and by the page. Page Up and Page Down move
the grid a screen, Home and End take it to the top and the end; a selection far from the view
is still the selection, marked by a short line across the scrubber that brings it back when
pressed; a rename changes a caption where it stands; and a new sort starts at the top. Past a
hundred thousand pictures the listing stops and says how many it left out.

**Archives.** Menu → *Archives ›* → *Manage archives…* takes folders on the machine running
Forge - as many as you like - and the grid can show any one of them **in place of the storage
folder**, chosen under Menu → *Archives ›*. Once there is an archive to choose, the Menu button
carries the name of the folder the grid shows, and the status line says how many pictures it
holds and where new ones go; no row over the grid is spent on it. An archive is **read-only**: nothing in this extension writes, renames, deletes or
indexes anything in it, Rename and Delete are off for its pictures, and pasting, uploading,
dropping or the gallery's 🖌️ still save to the storage folder while you look at one. Like
the storage folder it is **not paged**: the whole folder (its PNG, JPEG and WebP files, not its
subfolders) is listed in one answer, from the folder's directory entries alone - no picture is
opened to list it - and every picture gets a tile. A tile is an empty place costing nothing until it is in view; only
the rows near the view are in the page at all. **What is in view loads first**, in reading
order, a few thumbnails at a time over plain requests with a deadline each - nothing held
open - and the order is decided again whenever you scroll: requests for tiles that have left
the view are dropped while what you now see waits, so the pictures you scroll past are never
asked for. A thumbnail is made on the server the first time anyone looks (a JPEG decoded at a
fraction of its size, turned upright by its EXIF), kept in this extension's own data folder -
never in the archive - under a budget of its own (1 GiB, about eighty-five thousand), and
served with the file's size and time in its address so the browser keeps it as immutable: a
picture seen once is not asked of the server again until the file changes or the browser's
cache is cleared. An archive picture can be sent anywhere a library picture can; put on a
card with +First, +Last or +Ref it is **copied** into the storage folder (byte for byte, once
for the same bytes), because a card holds library pictures.

**Pictures per row.** The slider in the toolbar counts pictures per row rather than pixels:
the row is shared out among that many tiles, so it is filled to its right-hand edge at every
setting, and the tiles grow and shrink with the window. Each picture keeps its own shape
inside its square tile - nothing is cut off or stretched. The slider offers the counts whose
tiles come out between 72 and 320 px at the grid's width (320 is the size of the thumbnails
the server makes), and a new browser tab starts at the count nearest 144 px. A count you
choose is kept for that browser tab's session, through reloads, and nothing about it is
saved on the host.

**The scrubber.** A thin bar over the grid's right-hand edge, in place of its scroll bar: it
takes no room and moves nothing. Drag its handle, or press anywhere on it to jump there and
drag on; while it is held a bubble beside it says which picture of how many is at the top of
the view and the date, name or size the sort orders by. The grid asks for no thumbnails
while it is moving, only for where it rests - held still for about a third of a second - or
is let go. A selected picture out of view is a short line across it; a press there brings
the picture back. It is drawn only when the grid holds more than
it shows; the wheel, a finger on the grid and the keys scroll as they always did. Rest on it
without letting go - about a third of a second - and the pictures in view start loading as
though you had let go; move again and new loading waits until you rest or let go.

**A picture's own gestures.** A **double tap** (or double click) on any picture sends it
to **PNG Info**, selected, whether or not it was selected before - in the storage folder and
in an archive alike, always. A **right click** (a long press on a phone) opens it **full
screen**.

**Full screen.** A right click, or the small button in the upper right corner of **every**
tile (smaller on a small tile, a fifth of it at most and never under 16 px), opens its picture
over everything - the browser's own full screen where it grants it, the window where it does
not. **It zooms**: the mouse wheel zooms in and out about the pointer, a touchpad's pinch the
same way, two fingers on a touch screen about their middle, + and - about the middle, and 0
fits it again; zoomed in, a drag (finger or mouse) moves the picture, never past an edge it
could cover, instead of stepping, and a double tap fits it again before a second closes the
view. A step to another picture fits it again. **A right click there is Auto** - a long press on
a phone or a remote desktop, or the menu key: the picture on screen goes to WanGP exactly as the
toolbar's Auto sends the selected one (Menu → Auto Options' roles, the composer's prompt and
Enhance switch as they stand) and becomes the selection; a ring shows while it goes, and what
came of it is said inside the full screen. A right click as the view opens is the one that
opened it and sends nothing. From there it **steps through
the whole folder** the grid shows - every picture in the storage folder, not just its page,
or the whole archive - with ← and →, a swipe, or the arrows at its sides. The bar at its top
says where you are and switches the order: **Date**, newest to oldest, or **Random**, a
shuffle with the picture on screen first, so stepping back retraces it; the choice is kept
for the browser tab. Only whole pictures are loaded here: the one on screen and the one either
side of it, fetched ahead so a step is a swap, with the thumbnail standing in until each
arrives. A double tap (or double click, or Escape) closes it, and it never ends the Forge
Assistant's own full screen under it. **Leaving it lands the grid on the picture it ended
on**: selected, and scrolled into view as if you had scrolled there, the storage folder
turning to the page that holds it.

The tab **fills the window, and fits in it**. The thumbnail grid runs down to the bottom of
it, and so does the request column, whose Prompt box takes whatever the column has left
over, in or out of focus mode - both measured and re-measured when the window, the queue or
the layout changes. When the queue needs more room than there is, the Prompt box goes back to
its own size first, and what still does not fit **scrolls inside the request column**: the
column is a window of its own, and the page - the grid, the toolbar, the tab bar - stays where
it is, even once the column's scroll reaches its end. The system prompt editor (drawn over
the page by ModelSwitchRefiner) and View Outputs still fill the whole window from a scrolled
column. On a narrow window the columns
stack, the grid keeps its old share, and the request column under it is the page's to scroll
to, as it always was.

The grid **pages, sixty pictures at a time**, with Back / Next / go-to under it and the
whole library's count beside them; the selection is yours and survives paging, because a
send names a picture by its id. It is drawn by the browser from an index the server
answers over plain HTTP, and it keeps up by being told rather than by asking: a picture
imported from anywhere adds one tile to the page you are on without moving you, without
disturbing the rest of it, and without re-downloading a thumbnail whose file has not
changed. Thumbnails are cached in the server's memory, on its disk — so a restart does not
re-encode what you look at — and immutably in the browser.

**Send to a destination never needs it opened first.** The picture is placed in the
destination's own component while its tab is hidden, checked to have actually landed, and
only then is that tab shown — which is how Forge's own result buttons behave. A send that
fails leaves you here and says why; a picture that landed in a tab that would not open
says that, and is never sent twice.

**With Mini Paint.** The Canvas's *Send to* menu now offers **Clipboard**; *Send selected
to Mini Paint* lands on the Canvas as Layer 1 over a Background, one Undo away; and the
menu's **Intercept Options** choose what the gallery's 🖌️ button does: put the result on
the Canvas as always, put it *here* — its original file when Forge proves which one it is,
passed through to the Canvas with the reason when Clipboard cannot take it — or open the
**Send to WanGP** popup.

**Send to WanGP from the gallery.** With that third option ticked, the 🖌️ button freezes
the result under an opaque token (never in the library) and opens a compact popup over
the gallery: the composer's prompt and its *Enhanced prompts* switch, the image roles the
WanGP page's model reads (first frame, last frame, reference, several at once - for LTX 2.3
and 2.5 a first and a last frame, never a reference), *Inherit Clipboard inputs* for everything the
popup does not override (off until you turn it on, so only the roles you tick go with the picture),
a dot saying whether WanGP is idle, generating or not running, and
Generate - with **Auto** beside it, the same press: the picture in the roles you tick in the
popup, one or several, never Auto Options' (those are the Clipboard tab's Auto's). It is blocked by the same answer as the Clipboard's section: until WanGP is ready
for its page's model, the popup holds the same quiet line and Check again where the prompt,
the roles, the history and Generate would be. The press itself is finished by the
page, the way the Clipboard tab's own sends are: no Gradio event, no queue, the picture
fetched from the host and frozen over the staging route. The request goes down the
composer's own path into the same server-owned queue, marked *from the gallery*, and the
popup is gone as soon as the outbox has the job, so a run of generations can be queued
without leaving the tab. Its own history keeps the last hundred recipes, plus what you pin, and
loads one back reconciled against the model the page is on. Every request it makes is
bounded and it holds no stream open, so it costs nothing of the six-connection budget on
an HTTP/1.1 Forge and nothing at all over the auto-TLS extension's HTTP/2.
`docs/clipboard/README.md` has the whole of it.

**The prompt is written in a pop-over, not in the popup.** The popup shows its prompt; a tap
on it (or Enter) opens the **prompt editor** - ModelSwitchRefiner's pop-over, the one its own
large editors use - over 90% of the window, the page dimmed round its edge, the cursor in the
text. **Enhance** there runs the enhancement the press would make -
the picture in the roles ticked, Inherit as it stands, the writer for the model WanGP is on -
there and then, and shows what it wrote beside your words (under them on a phone): **Use
this** puts it in the box, **Roll again** asks once more from the same words, **Back to what I
typed** undoes it. **System prompt** opens the instructions that enhancement runs under,
stacked over the editor and a little smaller, on the set the press would use. Done - or
Escape, or a tap on the dimmed edge - keeps what is in the box; Cancel puts the text back. A
prompt the enhancer wrote and you took is marked in the popup and **sent as it is**: never
enhanced a second time at Generate, whatever the switch says, and the switch is left where
you put it. The enhancement is read back a second at a time while the editor is open and
stopped when it closes; nothing is held open. Without ModelSwitchRefiner there is no pop-over
(and no Enhance, which is its writers'): a tap on the popup's prompt puts a box in its place to
type into. The gear on txt2img's and img2img's prompt boxes that opened the same editor is
ModelSwitchRefiner's since 2026-11-24, beside the rest of its prompt tooling.

**Themed.** Every part of the tab is an ordinary Gradio component and every colour is a
theme variable; there is no fixed white or black anywhere in it, so a night-mode theme
reaches the grid, the cards, the menu and the history alike.

**No live connection required.** Browsing, paging, sorting, selecting, sending, queueing
and reading the Queue all ride ordinary HTTP, so they keep working when the framework's
event channel does not — a backgrounded tab, a forgotten session, a Forge that restarted.
What still needs that channel is named in `docs/clipboard/NO_LIVE_CONNECTION_WHAT_WAS_BUILT_AND_V2.md`,
and the page says which parts are stale rather than claiming the whole tab is offline. The
only line that says the server is gone is the one raised when the server actually stops
answering.

**For other extensions.** `await window.minipaintInterop.wangp.enqueue({ prompt, images:
{ start, end, references }, start: "auto" })` with handles from `stageImage(blob)`
(`{ kind: "staged", id }`) or Clipboard assets (`{ kind: "clipboard_asset", id }`); omitted
fields inherit, `start` defaults to `"auto"` (`"never"` stages only), the request joins the
same server-owned queue as the tab's presses, ids are never paths, and the answer is
`started`, `queued`, `refused` (with a code) or `unconfirmed`. `docs/clipboard/README.md`
is the guide, and `docs/clipboard/CONTRACTS.md` the contract, for both the tab and the
API. `enqueue(request, { enhance: true })` asks for the MiniMax H3 or LTX 2.3 / 2.5 rewrite (the page's
model travels with it), `cancelAll()` empties the line, and `jobs()` shows each job's enhancement
and its place in WanGP. Bridge plugin 1.17.0 carries the queue, start and track operations
(protocol 5) and the control plane server-owned execution runs on (protocol 6), answers the
WanGP tab's heartbeat and says when its form is touched, guards the page's Gradio session
(below), dresses the WanGP page in the colours this page sends (above), refuses
a request composed for a model the page has since left (`MODEL_CHANGED`), and holds WanGP
between two tasks when SD-Neo-ModelSwitchRefiner borrows its card (the card lease: the task
running finishes, the next waits, and Clipboard jobs wait with it until the card is given
back - `docs/wangp/README.md`, *Sharing the machine*), and answers whether a model is set up
(defined, and its files on disk) without downloading anything - the check the Clipboard's
WanGP section is blocked on - and, from 1.14.0, reads and writes the page's prompt for
SD-Neo-ModelSwitchRefiner's assistant panel, whose prompt box on the WanGP tab edits the
prompt WanGP shows, and from 1.15.0 lays the WanGP page out as a studio under that
assistant's Super Focused mode (since 1.15.1 its prompt alone beside its Generate, progress
and gallery, stacked only on a phone; since 1.20.0 the prompt, a room for that assistant's
conversation, WanGP's own first frame, last frame and reference pictures, its sizes and its
LoRAs on the left, and the gallery, the queue and its history, the progress and Generate on
the right, the left column scrolled to its end before the right, and on a phone three pages -
Chat, Prompt and Watch; the conversation and its choice of which one picture the model is
shown are the assistant's), and from 1.16.0 counts every save WanGP makes of its
form, so a send knows its save landed, and checks a job as WanGP's own queue would before
anything is stored (below), and from 1.17.0 loads a video's settings into the page for View
Outputs' Send to WanGP, saves the form under the page's own model (every bridge before it
pressed a save WanGP never made, below), and joins a job to the generation WanGP is running
rather than leaving it waiting behind it - so
WanGP's bridge must be updated and WanGP restarted; a
build lacking one of the six queue components keeps the image send and refuses the queue
with `BRIDGE_COMPONENT_INCOMPATIBLE`, and one lacking the generate trigger queues but never
starts.

**Press it and walk away.** With *WanGP queue: run queued jobs on the server* on — which is
the default — Forge runs the job itself. It starts WanGP again if it has stopped since the
press (a press here needs it running; a public-API job may find it cold from the start),
writes the enhanced prompt if you asked for one, and **hands the job to WanGP's own queue as
soon as it is ready** - while WanGP is generating, yours or an earlier job's, and while other
jobs from here already wait in it - the way WanGP's own Add to Queue does during a run. Jobs go
in the order you pressed them (one whose prompt is still being written holds the ones pressed
after it), WanGP's queue runs them one at a time, and Forge follows each to its file. This needs
bridge **1.19.0** (reinstall it from Settings → WanGP), which credits a finished job with the
video WanGP made while that job ran; an older bridge credits it with every video made since it
was sent, so behind one the Clipboard still hands WanGP one job at a time, the next only once
the one ahead has finished, and its card says so. (Until 2026-11-20 that was the rule for every
bridge: thirty Auto presses reached WanGP over an hour, each when the one before had finished.)
The **Queue** under the button is only what has not reached WanGP's queue: a job on its way, one
held (WanGP starting, its card lent to the Voice Box), or one that could not get there, with
*Retry* and *Dismiss*. Once WanGP's queue has a job, its card goes - whatever happens to it
there is WanGP's to show, cancel and report, as for anything queued in WanGP - and it stays in
Queue Send History and View Outputs. The list is read again when you come back to the tab or
to the page, and twice in the seconds after a press, so a job that failed to get there shows
up without Refresh; nothing is held open in between. The browser may be hidden, frozen,
closed or on a phone that has gone to sleep; come back on any device and one sync shows you
where it got to. Two things worth knowing: the job **is** in the WanGP tab's queue and can be
cancelled there; and on Windows a Forge crash loses a generation that was in flight, which is
reported as "could not be proved" rather than retried. `docs/wangp/SERVER_EXECUTION.md` is the
whole of it, including what is still an inference waiting for a real install.

**Settings come from the WanGP page - or, if you choose, from WanGP's saved settings.** Every
job takes its prompt and pictures from where you sent it. Everything else - LoRAs and their
weights, steps, guidance, resolution - comes from where **☰ Menu → WanGP Settings ›** in the
Clipboard tab says, for the Clipboard's presses and the gallery's Send to WanGP alike:

- **What the WanGP tab shows** (the default): the settings on the WanGP tab when you press.
- **WanGP's saved settings, or the defaults**: the way jobs were built before 2026-10-31 -
  WanGP's saved settings for the model (what its own Save Settings button writes, and what it
  loads when you switch to that model), or the model's defaults when none are saved. Nothing on
  the WanGP tab is read, the page stops saving its form, and no press warns that the settings
  are not the ones on screen, because that is what was chosen.

The choice is read on every press, so a job already queued keeps what it was pressed with. It
used to be a Forge setting, *WanGP queue: build queued jobs from the WanGP page's settings*, off
by default and easy to miss under *Settings → miniPaint / Canvas*; that page now says where the
choice is. With what the WanGP tab shows, WanGP builds a job from the settings it last *saved*
for the model, so the page keeps that save current without anything held open, and a press
reads it at the press:

- **As you change them.** About a second after you stop changing something in the WanGP
  form, the page saves it: one short request, never two at once, each with a time limit, and
  skipped while WanGP is loading a model's settings so a half-loaded form is never saved.
- **Before every send.** The gallery's Generate and Auto, Clipboard's Add to Queue and Auto,
  and the public API ask the WanGP page to save just before they submit, and wait until
  WanGP's save is seen to land - bridge 1.16.0 counts every save WanGP makes, whatever it
  saved, so that is a fraction of a second - and two seconds at most. Every send saves, even
  with nothing touched since the last save, because a WanGP page that changes its own form
  (a settings file loaded, a preset applied) says nothing about it. A save a send could not
  make is tried once more a second later.
- **Frozen at the press.** A press in the Clipboard or the popup reads the settings WanGP has
  just saved there and then and keeps them on the job, so a job that waits behind others
  still runs at what was on screen when you pressed, not at what the WanGP tab holds when its
  turn comes. A job from the public API, which may arrive with WanGP not running, reads them
  when its turn comes.
- **Once when the page loads.** One status check, with a fifteen-second limit, tells the
  WanGP tab that jobs use its settings. (Before this it was never told — the check only
  happened on returning from the background, and the listener for that was only installed by
  the check itself.)

**A job WanGP would not generate is refused at the press,** whichever WanGP Settings says. The
press also asks WanGP's own check of the job - the one WanGP's queue makes before it takes a task, made on a copy with nothing
queued (bridge 1.16.0): the job's model, its pictures, its prompt and the settings on screen. If
WanGP would not generate it - no start image for a model that needs one, an empty prompt where one
is required, a resolution or a frame count the model refuses - Add to Queue, Auto and the popup's
Generate and Auto are refused there and then with *WanGP would not generate this with the settings
on its screen:* and WanGP's own reason, nothing is stored, and the popup stays open: change the
setting in the WanGP tab and press again. Before, such a job was stored, handed over, skipped by
WanGP's queue and reported a minute later as never having reached it; a job that still meets
WanGP's refusal later - one from the public API, or one pressed with an older bridge - now fails
at once, with WanGP's reason. A job whose prompt the enhancer will write is checked with a stand-in
for it, so its settings are judged and not its empty box; WanGP checks the written prompt when it
queues the job.

**A press that cannot have them says so.** When a job will not run at the settings on WanGP's
screen — WanGP did not save its form in time, was loading a model's settings, had nothing saved
for the model yet, or could not be asked at the press — the press says *Not the settings on
WanGP's screen: this job runs at …* as the notice it leaves (marked like a failure) and first
in the Queue's status line, and the log says which. Every job then says where its settings
came from — on its card in the Queue, in Queue Send History, in the Send to WanGP popup's
history, and in the log: *saved from the WanGP page at send*, *WanGP's last saved settings
(its form was not saved at send)*, *WanGP's last saved settings (WanGP was loading a model's
settings at send)*, or *the model's defaults (nothing saved yet)*. Saving as you change needs
bridge 1.7.0, the session guard 1.8.0, the page's colours 1.9.0, its typeface 1.10.1, the
compact page under focus 1.11.0, knowing each save landed and the check at the press 1.16.0,
and - for any of it to save anything at all - 1.17.0: every bridge before it keyed the save on
a model WanGP never records, so every save answered *unavailable* and every send ran at the
form WanGP had last saved by itself;
with an older bridge the
save before every send still happens, but nothing changed since the last save is taken on the
page's word, and anything else waits out the two seconds because a save of an unchanged form
cannot be told from no save at all.

## Legacy editor (Old UI)

Everything below is unchanged from the original extension and applies when *Use Old UI* is
on - with one part no longer only the legacy editor's. The transfer library it delivers
pictures with (`miniPaint/src/js/libs/webui-host.js`) is now served to the Canvas and
Clipboard tabs as well, so all three put a picture into a destination the same way, and
the paragraphs below about detecting the destination type, waiting for it to accept the
image, verifying the value the WebUI will submit and settling the img2img sub-tab describe
what every send in this extension does.

![preview](images/img1.png)

It is a simple image editing tool but still satisfies most needs when trying to edit images.
It provides the ability to send images to Img2Img, Controlnet and Extras.![Send button](images/img2.png)
Images can also be sent from txt2img, img2img and extras directly to the extension via the 'Send to miniPaint' Button.![Send to miniPaint](images/img3.png)

Forge Neo mixes component types - img2img, Inpaint and ControlNet inputs are `ForgeCanvas`, while
Extras is an ordinary `gr.Image`. The extension detects the type of each destination it writes to,
so it does not need to know which WebUI or Gradio version it is running under.

Sending an image waits for the destination to actually accept it before switching tabs, so on a
remote or slow connection the target tab does not appear until the image is committed - and a
transfer that fails says so in the console instead of leaving you on a tab that looks ready. For
`ForgeCanvas` the image is written to the hidden textbox that Forge submits, not just to the
canvas you can see, because those are not the same value.

img2img generates from whichever of its sub-tabs (img2img / Inpaint / ...) the WebUI *itself*
has recorded, and it only learns about a sub-tab change through a request to the server. Sending
an image therefore also waits for that to be acknowledged, otherwise pressing Generate straight
after a send can render from a different slot - the classic "my image is right there and it was
ignored".

Every send is checked against the value the WebUI will actually submit: miniPaint decodes it back
and compares it, pixel for pixel, with the image it exported. A send that does not match is
retried, and if it still does not match you get a toast in the editor saying it could not send
and why, rather than a destination that merely looks right. Successful sends say so too, and the
console line records whether the value is byte-identical or was re-encoded by the host.

When a send fails, the editor puts the whole report on screen with a **Copy all** button, so it
can be read and copied on a phone or tablet where there is no developer console. The same report
is available at any time from the editor's menu: **Send -> Send log ...**

If a transfer does not work, open the browser console and run:

```js
a1111minipaint.debugReport()
```

It prints the Gradio version, whether ForgeCanvas is present, which destination IDs were found,
and how many ControlNet units are mounted - please include that output in bug reports.

## The transfer log (both frontends)

Every send is written to a log file inside this extension's folder:

```
extensions/a1111-mini-paint-NEO/logs/send-log.txt
```

The legacy editor writes each transfer step by step with timings; the Canvas writes one
line per receive, per picture opened on the canvas, and per send. A send to WanGP writes
one line too, naming the input it went to, whether it replaced or appended, how the
transfer was verified and the per-step timings — and never a handoff id, a channel or a
port.
The file is created when the extension loads, before any image is sent, and its first line
says which frontend loaded. **If `logs/send-log.txt` does not exist after restarting the
WebUI, this version of the extension is not the one running.** It rotates once it passes
1 MB.

## The WanGP process log

WanGP is started as a child process, so everything it prints — which model it loaded, which
plugins it found, the traceback when it fell over — used to exist only on the console Forge
was launched from, and only until it scrolled. It is now also written to:

```
extensions/a1111-mini-paint-NEO/logs/wangp-log.txt
```

Every line is timestamped and tagged with which half of the integration said it (`wangp`
for the child's own words, plus `runtime`, `proxy`, `browser` and `checks`). It rotates to
`wangp-log.previous.txt` at 2 MB, so there is always at least one full run of history and
never more than two files.

### What to look for when something in a tab does nothing

A control that does nothing looks the same whether the page failed to reach Forge, the
request was refused on the way, or the event was never on the page to begin with — and
until those can be told apart, fixing it is guesswork. The `browser` lines now carry the
facts that separate them. When a send is not acknowledged, or **Check again** on the
*"lost its live connection"* line comes back empty, look for:

```
browser   clipboard: send img2img: why it went unanswered - the request box holds this
          request; the receipt box is empty; the host's framework: no request left this
          browser; request box: 1 element(s), 1 component(s), wired for input
```

* **`no request left this browser`** — the event never fired. Nothing was asked of Forge,
  so there is nothing to find in Forge's console.
* **`NO EVENT IS WIRED TO IT ON THIS PAGE`**, or **`naming N component(s) NOT ON THIS
  PAGE`** — the control exists and the event behind it cannot run. Gradio will not say so:
  it just never answers. This is what was actually wrong with sending, found the first time
  the page was asked.
* **`2 element(s)`** — the page carries that control twice, so a script writing it by id
  may be writing the copy nothing is listening to.
* **`the receipt box holds an older stamp`** — the request arrived, carrying a value from
  an earlier send.
* **`the host tells this page to call it at http://… while the page is on https://…`** —
  see below. This one is reported as soon as the tab opens, not only after something fails.

### Forge behind TLS: why every event fails and nothing else does

Gradio's frontend does not use relative URLs. It reads an absolute root out of the config
Forge inlines into the page and builds every event from it, and Forge works that root out
from the request it saw. So a Forge reached over HTTPS — through a front end, a tunnel, or
a browser extension that upgrades the address bar — can serve a page over `https` whose
config says `http`. The browser blocks every one of those calls as mixed content, silently.
Nothing looks broken: the page loads, the pictures load, this extension's own routes work
perfectly, because all of those are relative URLs. Only Gradio's own events fail, every
time, on every build.

If the log says the host and the page disagree, fix it at the source: have whatever
terminates TLS send `x-forwarded-proto: https`, or give Forge the public address with
`--subpath`/`root_path` — or reach it over plain `http`. The extension reports this rather
than rewriting Forge's config behind your back.

## Nothing in a log identifies you

Prompts and output filenames are the same thing twice — WanGP names a file after the prompt
that produced it — and both used to reach the WebUI console verbatim, because the child's
output was relayed there unchanged. That is fixed at the source: every line the extension
writes anywhere, to the console or to either log file, goes through one redaction pass
first. What it takes out:

* **prompts and captions**, in every syntax they get printed in — `Prompt: …`,
  `--prompt "…"`, `{"prompt": "…"}`;
* **paths**, down to `<path>/*.mp4` — or `<wangp>/outputs/*.mp4` where the directory is one
  the integration knows, since the tree a file sits in is structure and the folders above it
  are your account name;
* **filenames** with a content extension, with or without a directory in front;
* **URLs, e-mail addresses and non-loopback IP addresses**;
* **credentials** — `key=value` secrets, vendor-prefixed tokens, and any opaque run long
  enough to be an id or a digest.

What stays is what a failure is diagnosed from: exception types and messages, error codes,
module filenames and line numbers in a traceback, version numbers, resolutions, frame
counts, timings, and the names of WanGP's own settings. `<wangp>/outputs/*.mp4` still tells
you a video was written and where it went.

Both log files are therefore safe to attach to a bug report without reading them line by
line first, which is the point — a log you have to audit before sharing is a log you will
not share.

One thing the pass cannot remove is a bare personal name typed into free text with nothing
structural around it. In practice that means a **model, LoRA or preset you named yourself**,
which is kept deliberately: "which model failed" is the question these logs exist to answer.
Renaming it is the only fix.

## Layout of the code

```
scripts/mini_paint.py            entry point: registers the callbacks, nothing else
preload.py                       puts Forge's settings back after an update, before Forge reads them
minipaint_neo/forge_backup.py    the copy of Forge's settings, the restore and the 2.34 conversion
minipaint_neo/forge_backup_ui.py Settings → Forge settings backup
minipaint_neo/
    settings.py                  Settings -> miniPaint / Canvas
    router.py                    builds exactly one frontend, with the fallbacks
    legacy_ui.py                 the original iframe tab, unchanged in behaviour
    send_log.py                  logs/send-log.txt and its route
    scrub.py                     the one redaction pass every writer goes through
    canvas/ui.py                 the touch Canvas: components and events
    canvas/surface.py            the host's canvas, built from its pieces for this tab
    canvas/host.py               what the Canvas needs from the WebUI (galleries, inputs, ImageStitch), found without touching its tabs
    canvas/imaging.py            mask, crop and fill maths (Pillow only)
    canvas/outpaint.py           expansion with automatic mask
    canvas/document.py           layers on a canvas (the picture over a white Background), the composite, the mask, and the history of structural steps
    canvas/display.py            display copies as bytes behind an opaque id, and the lifetime rules that keep the live one
    canvas/routes.py             /minipaint-canvas/display/<id>: those bytes, signed in, immutable, no path anywhere in the URL
    assets.py                    the browser bundles, fetched per tab from /minipaint-assets/js/ rather than parsed into every page
    interop.py                   the public queue API's server half: staging, preparing handoffs, the outbox routes, /minipaint-interop/*
    clipboard/                   the Clipboard tab (see docs/clipboard/README.md)
        config.py                the folder, the intercept destination, the sort, the archives and the view
        store.py                 the library: one folder, opaque ids, containment, import, refresh, rename, delete
        archives.py              read-only folders shown in place of the library: listed whole from directory entries,
                                 a picture by reference, thumbnails made once into a cache of their own, a copy for a card
        history.py               the composer's draft, Queue Send History, and the recipe an output keeps for Load
        prompts.py               History: the last ten prompts sent from here, as typed, and Load
        outbox.py                the queue outbox: every press a job the server owns, in press order; what each job is waiting for, said out loud
        executor.py              the coordinator that advances those jobs with nobody watching: cold WanGP, the enhancer, the card, the generation
        job_inputs.py            the pictures a queued job owns, pinned until it is done and no sweeper's to take
        targets.py               the four models the Clipboard sends to, what each is sent, and whether the one in use is ready
        enhance.py               enhanced prompts: ModelSwitchRefiner's MiniMax H3 and LTX writers (mc_llm_api), the switch, the six system prompts and their overrides
        outputs.py               what WanGP made for this tab's requests, and the recipe of each, kept where a restart can find it, beside every other video in WanGP's output folder by an id that names nothing: View Outputs reads this, not the queue
        routes.py                a picture by its id, and bytes in; the archives, an archive's listing, and its pictures; an output, and the note that names one to WanGP for Send to WanGP
        intercept.py             Send to WanGP from the gallery: the frozen picture behind a token, the roles a model reads,
                                 the popup's request path through the outbox, and its pinned history
        ui.py                    the tab: the browser, the composer, the enhancement panel, Add to Queue through the public API
    wangp/                       the WanGP tab, all of it (see docs/wangp/README.md)
        config.py                what survives a restart, and only that
        discovery.py             WanGP root, Conda/venv runtimes, GPUs, the bridge plugin
        runtime.py               the child process: one, ours, loopback, one GPU by UUID; the emergency restart
        lock.py                  one managed WanGP per machine: the lock a second Forge finds
        vram.py                  what the chosen GPU holds, as nvidia-smi reports it, for the restart's report
        proxy.py                 /wan2gp/* on the Forge origin, streamed to that one port
        handoff.py               PNGs on their way out, and notes naming an output for its settings, as opaque ids under a fixed root
        bridge.py                which browser page is talking to which live WanGP session
        protocol.py              the vocabulary all three sides share (protocol 5: the queue, starting, tracking, the model a request insists on;
                                 protocol 6: the control plane between Forge and the child, which no browser is part of)
        control.py               Forge's half of that control plane: compose, submit, status, cancel, over authenticated loopback
        errors.py                the failure codes and their sentences
        journal.py               the tab's console: the last 400 steps, in memory
        process_log.py           logs/wangp-log.txt: the same steps, on disk, bounded
        ui.py / settings.py / diagnostics.py    the tab, the one Settings entry, the report
javascript/main.js               legacy bridge, parent-frame side, and the loader for everything below
browser/minipaint_canvas.js      attaches the canvas; crop frame, touch gestures, tools, the rail's height, the layer list, the held mask, focus mode
browser/minipaint_wangp.js       the WanGP iframe: handshake, receiver query, verified send, queue, confirm and track
browser/minipaint_interop.js     window.minipaintInterop: the public queue API (v1, minipaint.wangp.queue/v1): enqueue (answers when the server has the job), sync (a bounded snapshot), cancelAll - no live connection
browser/minipaint_clipboard.js   the Clipboard tab's browser side: the grid drawn in view, the queue list and the history, History's dialog,
                                 the menu, paste and drop, Add to Queue, the page's model, and the one standing notice;
                                 an archive's grid (tiles only near the view, thumbnails in view first), the Archives screen,
                                 and the full-screen view of one picture
                                 (browser/ is not auto-loaded: each tab fetches its own bundle from /minipaint-assets/js/, cached by content)
browser/minipaint_intercept.js   the Send to WanGP popup: opened by the gallery button on a frozen picture, drawn from
                                 /minipaint-clipboard/intercept, closed the moment the outbox has the job; fetched only when first needed
wan2gp_bridge/                   the companion plugin, installed into your WanGP
style.css                        legacy rules, rules scoped to the Canvas root, then to the Clipboard root (theme variables only)
miniPaint/                       the legacy editor itself
docs/wangp/                      the WanGP operator's guide, the Phase 0 checklist, the module contracts,
                                 and SERVER_EXECUTION.md: press Add to Queue and walk away, what it rests on, what is still inferred
docs/clipboard/                  the Clipboard tab and the public queue API: the guide, the contracts,
                                 the no-live-connection design intent and what of it is built
docs/CANVAS_SEND_2026-09-18.txt  why every destination of the Canvas's Send to menu stopped working while its
                                 send log recorded them all as sent, and the shape that cannot do it again
tests/                           see tests/README.md
```

## Issues, Code ownership and contribution

This extension is mostly code slammed together from other extensions all being free to use. If you want to grab parts of it, go ahead.
If you find a bug, just report it over the issues section on github.

## Modifying the legacy editor

If you want to customize things inside the miniPaint iframe, go into the miniPaint directory and run `npm run dev` or `npm run build` and then reload your ui.
