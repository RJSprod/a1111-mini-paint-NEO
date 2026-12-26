# The Clipboard tab and the WanGP queue API — an operator's guide

This describes what the extension does when the **Clipboard** tab is used and when
another extension calls the public queue API: what it shows, what it writes, what it
refuses to write, and what you can check for yourself. It is written against the code in
`minipaint_neo/clipboard/`, `minipaint_neo/interop.py`, `browser/minipaint_clipboard.js`,
`browser/minipaint_interop.js`, the queue half of `wan2gp_bridge/` and the registration
in `scripts/mini_paint.py`. The WanGP tab it builds on has its own guide,
`docs/wangp/README.md`; the two design documents it implements are kept for the record
(the Clipboard design intent, and `docs/wangp/START_AND_OUTBOX.txt`, which is marked
deprecated and says where the implementation departs from it). Where a document and the
code differ, this file follows the code and says so.

## What it is

A third top-level tab, **Clipboard** (id `minipaint_clipboard`), beside Mini Paint and
WanGP. On the left, about two thirds of the width, a small file browser over one folder on
the machine running Forge; on the right, a small **WanGP request** composer: three cards —
*First Frame*, *Last Frame*, *Reference* — a prompt box, one button, **Add to Queue**, and
under it the **Queue**: every request sent from this Forge, newest first.

It is registered as a third, independent integration. If any part of it fails to import
or to build, one line says so in the WebUI console, the tab shows a note under the same
label, and Mini Paint and WanGP load exactly as before — including the gallery's *Send to
Mini Paint* button, which then keeps its old behaviour.

Everything on the page is an ordinary Gradio component, coloured by the host theme's own
variables and by nothing else. No fixed white, no fixed black: a night-mode theme (the Lobe
theme, for one) reaches every corner of the tab, including the thumbnail grid, the cards,
the menu, the toast, the queue and the history list.

The grid, the queue and the history are drawn **by the browser**, from routes
this extension serves over plain HTTP; the composer's three slot cards are still
server-rendered HTML the browser script listens to. What that division buys, what it cost
and what is left of it is
`docs/clipboard/NO_LIVE_CONNECTION_WHAT_WAS_BUILT_AND_V2.md`, beside the design intent it
implements.

## The one rule

A request is an **overlay on the live WanGP page**, never a new form:

* a field you leave empty is the WanGP page's own — the prompt the page has, the picture the
  page has, whatever they are at the moment the request is sent;
* a field you fill overrides the page **for that one task** and is put back afterwards;
* the four fields that can be overridden are the prompt, the start (first) frame, the end
  (last) frame and the reference images. Nothing else on the WanGP page can be touched from
  here: not the model, not a setting, not a slider.

So the composer never has to be complete. An entirely empty composer asks WanGP to run the
page *exactly as it is* — which is a perfectly good thing to ask for. A card put back to
*Use WanGP* with its × changes nothing on the WanGP page; there is no "clear WanGP's field"
here, on purpose.

**A request starts WanGP when WanGP is idle, and joins it when it is not.** That decision
is made inside WanGP, by the bridge, from Wan2GP's own process-wide "is a generation
running" flag — never by the page guessing from a button, and never by the caller. The
first request to find WanGP idle runs WanGP's own generate chain, exactly as its Generate
button would; the requests behind it run WanGP's add-to-queue chain and join that run.
When the flag cannot be read, or the installed bridge cannot start a run, the request is
staged rather than started: a task that waits costs a click, a second concurrent run costs
the loaded model. A caller that wants staging only says `start: "never"`.

Nothing is aborted and no progress is watched. WanGP's own validation decides whether a
task is taken, and WanGP's own queue and status show what it is doing.

## Which WanGP models it sends to, and when it will not

Since 2026-10-03 the composer and the gallery's Send to WanGP popup send to these WanGP
models - **four** since LTX 2.5 Distilled joined them on 2026-10-04 - and only while WanGP
can take what they make:

| WanGP model | sent | not sent |
| --- | --- | --- |
| **MiniMax H3 FL2VA** (`minimax_h3_fl2va`, and its pruned, PDD and VDN builds) | first frame, last frame (a reference card is kept and badged *Not used by current model*, as before) | |
| **MiniMax H3 Ref2VA** (`minimax_h3_ref2va`, and its pruned and PDD builds) | references (frame cards kept and badged, as before) | |
| **LTX 2.3 Distilled** (WanGP's `ltx2_22B` on its distilled pipeline: `ltx2_22B_distilled`, `_distilled_1_1`, the GGUF builds of both, and a finetune that declares the same) | first frame, last frame | **a reference, ever**: no reference card, no +Ref, and an inherited one is taken out of the request |
| **LTX 2.5 Distilled** (WanGP's `ltx2_25_22B` on its distilled pipeline: `ltx2_25_22B_distilled`, its NVFP4 build `_distilled_nvfp4`, and a finetune that declares the same) | first frame, last frame | the same as LTX 2.3: never a reference |

LTX 2.3 Dev, LTX 2.5 Dev, LTX 2.0 and the EditAnything and MSR workflows (`ltx2_22B_msr`,
`ltx2_25_22B_msr`, ...) are other models, and so is everything else in WanGP. WanGP builds
LTX 2.3 and 2.5 from one handler with the same image inputs, so the bridge needed nothing new
for 2.5: its model check and its first and last frames are 2.3's. Which cards the composer
shows follows the fields the readiness answer lists for the model (`targets.FIELDS`), so no
rule anywhere names a model.

**The WanGP section is blocked until WanGP is ready.** Ready means all four of:

1. WanGP is running (the tab no longer starts a stopped WanGP for a press);
2. its bridge answers (bridge **1.13.0**, which can say whether a model is set up);
3. the WanGP page is on one of the four models above;
4. this WanGP defines that model and **has every file it would fetch before generating** - so a
   press can never start a forty-gigabyte download.

Until then the cards, the prompt, History, the ⤢ enhancement button, Add to Queue and the
toolbar's +First / +Last / +Ref and Auto are not there, and one quiet line says why - *WanGP is not
running…*, *WanGP is on Wan2.2 Text2Video 14B. This sends only to MiniMax H3 FL2VA, MiniMax H3
Ref2VA, LTX 2.3 Distilled or LTX 2.5 Distilled…*, *LTX-2 2.3 Distilled 1.0 22B is not downloaded yet (3 files missing).
Generate with it once in the WanGP tab so WanGP fetches them.* - with **Check again** beside it.
The queue, Cancel everything and View Outputs stay: they are the record of what was sent. The
popup is blocked the same way (below).

It is asked when the tab is opened (which is when a model chosen in the WanGP tab shows here),
when the page learns which model WanGP is on, after a job this page ran ends and on Check
again - never on a timer - and every press is checked again on the server,
fresh, whatever the page last drew: a model deleted a moment ago is refused at the press with
the same sentence, and nothing is stored. A check WanGP's bridge could not finish (a WanGP
whose internals moved) is said - *Its files could not be checked.* - and is not read as a
missing file. A request from another extension through the public queue API is not gated: it
chooses its own model.

How the files are found is WanGP's own download path walked without downloading: the
transformer file its quantization setting picks, the modules, preload and VAE files, the
definition's LoRAs, the handler's own files and the text encoder in its folder
(`wan2gp_bridge/.../model_check.py`). `TARGET_*` in `errors.py` are the codes.

## Setting it up

Open the tab. Until a folder is chosen the grid says so and the folder panel is open:
**Menu → Choose storage folder**, type a folder on the machine running Forge (not on the
device you are browsing from), and press *Use folder* — or *Create it* if it does not exist
yet. A folder that does not exist is never created behind your back; a path that is a file,
or nothing at all, is refused with its reason. Changing the folder later moves nothing: the
old folder keeps its files, the new one is read as it is.

Clipboard keeps its pictures **in that folder and nowhere else**. Files dropped into it by
hand appear on the next *Refresh* with a fresh id; a file renamed by hand keeps its id when
its bytes are the same bytes; a file removed by hand is gone from the grid on the next
Refresh, and every card and history entry that used it says so.

## The browser

**☰ Menu** holds everything the grid does not show:

* **Intercept Options ›** — where the 🖌️ button under a txt2img / img2img / Extras result
  sends its picture. Three destinations, one ticked: **Mini Paint** (the Canvas, as the
  button always did), **Clipboard** (the picture is put *here* and the page switches to
  this tab) and **WanGP** (a compact request popup opens over the gallery; see *Send to
  WanGP from the gallery* below). The choice is saved on the Forge host, so a second
  browser and a Reload UI see the same setting; the old on/off switch is read as Mini
  Paint or Clipboard.
* **Auto Options ›** — where the toolbar's **Auto** puts the selected picture (not the
  gallery popup's Auto, which uses the popup's own ticks): **First Frame**, **Last Frame**, **Reference**,
  any of them, several at once, the ones in use ticked. A press flips one and leaves the
  list open for the next; the last one ticked cannot be unticked (*Auto needs at least one
  role, so it is as it was.*). First Frame and Reference until changed. Kept on the Forge host
  (`clipboard.json`'s `auto_roles`), like the intercept. See *Auto* below.
* **WanGP Settings ›** — where every WanGP job's settings come from, for Add to Queue, Auto and
  the gallery's Send to WanGP alike - one of two, the one in use ticked: **What the WanGP tab
  shows** (the default: the page saves WanGP's form as you press, and the job is read there and
  then), or **WanGP's saved settings, or the defaults** (the way jobs were built before
  2026-10-31: WanGP's saved settings for the model - what its own Save Settings button writes,
  and what it loads when you switch to that model - or the model's defaults when none are saved;
  nothing on the WanGP tab is read, and the page stops saving its form). A press closes the
  menu and says what it means; the page is told at once, with no reload. Kept on the Forge host
  (`clipboard.json`'s `wangp_settings`) and read on every press, so a job already queued keeps
  the settings it was pressed with. It replaces the Forge setting *WanGP queue: build queued
  jobs from the WanGP page's settings*, which sat in *Settings → miniPaint / Canvas* where
  nobody looked; the Settings page now says where the choice is.
* **Refresh** — read the folder again. The toolbar has the same thing as a button (below).
* **Sort ›** — by name, newest, oldest, largest, smallest. The same list the toolbar's own
  sort button opens.
* **Paste image** — reads your clipboard when the browser lets the page do that; otherwise
  a small panel opens with an ordinary paste box (Ctrl+V into it, or drop a file on it).
  Ctrl+V anywhere on the tab does the same.
* **Upload image(s)** — the file chooser, several at once.
* **Archives ›** — show the storage folder or one of the archives in the grid, and
  **Manage archives…**, the screen that adds and removes them. See *Archives* below.
* **Choose storage folder**, **Rename selected**, **Delete selected** — the file operations.
  A rename keeps the id and the extension and refuses a name with a separator, a leading
  dot, a reserved name or nothing before the extension; two files that want one name become
  `name` and `name (2)`. A delete asks first, removes the file, and leaves history entries
  that used it saying *Missing image*.
* **Queue Send History** — see below.

Sending is not in this list: it is a button on the toolbar, and there is only the one.

The toolbar has **+First**, **+Last**, **+Ref** (the selected picture into that card),
**Auto** (the selected picture straight to WanGP; see *Auto* below), two flyout buttons and
the **pictures-per-row** slider (see *The grid's size* below). The flyouts
each open a compact list under the button that was pressed, and pressing that button again
closes it:

* **Sort** — the six orders above.
* **Send selection to** — Mini Paint, img2img, Inpaint, Extras, ImageStitch: the same routes
  the Canvas's own *Send to* takes, one picture at a time - and **PNG Info**, which only the
  Clipboard offers. PNG Info reads the generation parameters Forge wrote into a file, so it
  is handed the file's **own bytes** (a PNG's text chunks, a JPEG's or WebP's EXIF comment)
  over the same upload path Extras is filled by - never a decoded picture, which would
  arrive with none. There is no server-side fallback for it: the only thing the server could
  put in a `gr.Image` is pixels. Its tab opens once the picture has landed. Last of all,
  **Conversation+** (2026-12-13), while ModelSwitchRefiner's Conversation+ is on the page:
  the file's own bytes again, attached to the message being written there as its paperclip
  attaches one - a chip its ✕ takes off - and LLM Studio opened on it ("as if I attached it
  manually. So I could also delete it from the Conversation+ ui"). A refusal (nobody chosen
  in LLM Studio, no thread it could write in) is said here and in that room. Greyed with
  *Select an image first* when nothing is chosen. Tap a thumbnail to select it; drop one on a
card to assign it; drop a file from your desktop on a card to import it into the folder and
assign it in one go. Only PNG, JPEG and WebP are library files — an animated file, a text
file, or anything over the handoff ceilings (64 MiB, 16384 px on a side, 64 megapixels) is
refused with a sentence and never copied. A Forge PNG keeps every byte, so its generation
parameters survive; a paste and a *Send to Clipboard* from the Canvas become PNGs.

Nothing in the grid names the folder: every thumbnail is fetched by its opaque 32-character
id (`/minipaint-clipboard/image/<id>?thumb=1`), the file's name is shown as text, and the
route refuses an id that is not in the index, a name that is not a plain filename, a
symlink, and a file that has moved outside the folder (`CLIPBOARD_ASSET_OUTSIDE_ROOT`).

## The whole folder, in view first

The grid is **not paged**. The storage folder was, sixty pictures at a time with a row of
*Back*, the page and *Next* under the grid, while an archive was listed whole and drawn only
where it was looked at; asked for: "the clipboard storage thumbnail gallery still works by
pages, but i prefer the way archive loads, which is not pages, but only rendering thumbnails in
view and cache. Let's make the storage option work like that." So both folders are drawn one
way, by one renderer and one loader in the page, and differ only in where the listing and a
thumbnail are asked for, what a tile is named by, and whether a picture may be renamed and
deleted (an archive's may not; see *Archives*).

**Listed whole.** One answer from `/minipaint-clipboard/library` carries every picture in the
storage folder - `[id, name, bytes, version, width, height]` each, arrays because there may be
thousands, and in an archive's own first four places (`routes.library_listing`) - sorted by
the six orders over the whole folder, and read from the folder again first when the tab is
opened and on Refresh. Past a hundred thousand pictures, an archive's limit too, the answer
stops and the status line says how many it left out. There is no pager, and the scrubber's
handle is where the view is in the whole folder.

**In view first.** Every picture gets a tile, but a tile is an empty place until it is looked
at - no address, no request - and only the rows near the view are in the page at all, in
reading order; the rest are a height the scroll bar knows about, so a grid of ten thousand
pictures is a few hundred nodes. The thumbnails of the tiles **in view** are asked for first,
in reading order, then the screen past the view, a few at a time (three, which leaves the rest
of the six connections a page has on HTTP/1.1 to everything else), over plain requests with a
deadline each (twenty seconds; one more try, then the tile is marked as missing). **When the
view moves the order is decided again**: a request for a tile that has left the view is
dropped, and while a tile in view is still waiting no request outside the view goes on, so
what you are looking at always comes next. New requests wait for a scroll to settle (or start
every fifth of a second during a long one), so a fling across the folder asks for nothing on
its way - the pictures it passed over are never requested. The server finishes a thumbnail it
started even when the page dropped the request, so the next look at that tile is a cache read.

**Kept, three times.** A thumbnail is made once and kept in the server's memory and on its
disk - the storage folder's under its 64 MiB, an archive's under a budget of its own (see
*Archives*). Its address carries the file's size and time (`?thumb=1&v=<mtime>-<size>`), so it
is answered `immutable` for a year and the browser keeps it: a picture seen once is not asked
of the server again until the file changes or the browser's cache is cleared. (A browser that
clears its cache when it closes - LibreWolf does, as it ships - asks again after a restart, and
the server answers from its disk without opening the original.) And the page keeps the last
eight hundred it drew besides, by the tile's id, so scrolling back is instant and so is going
back to the storage folder from an archive.

**What the pages did, the scrolling way.** Page Up and Page Down on the grid move it a screen,
where they turned a page, and Home and End take it to the top and the end, as a scroll box's
keys do. A selection is the page's and not the view's: a picture selected a thousand rows away has no
tile in the document and is still the selection - the Send menu, +First, Auto and Delete act
on it - and **a short line across the scrubber marks where it is** in the folder while it is
out of view; a press on that line brings the picture into the middle of the view (the pager
said *selection on page N* and turned to it). It is given up only when the folder is read
again and no longer has it. A rename changes its tile's caption where it stands - the same
tile, the scroll untouched, and nothing asked for again, since the file's version is the same.
A picture added appears in its place in the order and the place you are at is the place you
keep; a new sort starts from the top, a place in one order meaning nothing in another.
Leaving the full-screen view lands the grid on its picture wherever it is (*Full screen*).

## The grid's size, and the scrubber

**Pictures per row.** The slider counts pictures per row, not pixels. It used to name a tile
size in steps of 8 px with columns of that size that never stretched, so nearly every size
left a strip of empty grid at the right of every row; asked for: "slide based on number of
images that can fit one row without empty space". Now the row is shared out: the script
places every tile itself, at that many equal columns (`--minipaint-clip-cols`), and works the
tile size out of the row - the width less the gaps, divided, less the tile's frame - which it
writes as `--minipaint-clip-thumb`, from which the rows are measured. Every row is filled to
the pixel at every count, and every tile is exactly its cell. The
picture keeps its aspect ratio inside its square (`object-fit: contain`): a wide picture has
space above and below it, a tall one at its sides, and nothing is cropped or stretched; the
browser suite measures that on a wide, a tall and a square picture.

The slider offers the counts whose tiles come out between 72 and 320 px at the grid's width
(`config.THUMBNAIL_MIN`/`MAX`; 320 is the side of the thumbnails the server makes, so a tile
is never drawn larger than its picture), and the limits move with the width: the script
writes them onto the slider's inputs, where Gradio's slider reads them for its filled track.
**Per session**: a new browser tab starts at the count nearest 144 px and follows the width
while it is on that default; a count you choose is that tab's (`sessionStorage`,
`minipaint-clipboard:per-row`), kept through reloads and resizes (within what the width
allows), and nothing about it reaches the host - the slider has no backend function. The
host's old `thumbnail` setting stays in `clipboard.json` for pages loaded before this, which
are the only thing that still writes it. The storage folder and an archive share the row the
same way: the same columns and the same size.

The grid draws **no scroll bar of its own** (`scrollbar-width: none`, and the WebKit
pseudo-element): a bar that came and went with the content would change the width the row was
shared out from, and the tiles would be sized for a width they no longer have.

**The scrubber** is the grid's bar instead: a strip 14 px wide laid over the grid's right-hand
padding (it overlaps nothing but the tiles' own frames), absolutely placed in the grid's
mount, so it takes no room and moves nothing when it comes and goes. Its rail is a hairline;
its handle is where the view is in the whole listing - the storage folder's or an archive's -
as tall as the share in view and never shorter than 32 px, and it widens under the pointer. Dragging the handle moves the grid with it; pressing anywhere else
on the bar jumps the handle's middle to the pointer and drags on from there (pointer capture,
`touch-action: none`, and a non-passive `touchmove` cancelled while it is held). While it is
held a bubble beside the handle says which picture of how many is at the top of the view
(`1,234 of 18,928`) and what the sort orders by: the date for *Newest*/*Oldest* (from the
file's modification time, which every tile's version carries), the size for
*Largest*/*Smallest*, the name otherwise. The grid asks for **no thumbnails while it is
moving**: the rows it passes are drawn as empty places, requests for tiles that left the view
are dropped as always, and **resting** on it - held still for 300 ms without letting go
(`SCRUB_PAUSE_MS`; asked for: "if i pause with out releasing the scrubber, the thumbs in that
view should start loading as if i released the scrubber") - or letting go asks for the screen
it stopped on. Moving again holds new requests back until the next rest. While the selected
picture is out of view, **a line across the bar marks where it is** - where the handle's
middle would be with the picture in the middle of the view - and a press on it brings the
picture there (the box a finger finds is 12 px tall around the line). It is drawn only while
the grid holds more than it shows. The wheel, a finger on the grid, the keys and Page Up/Down
scroll the grid as before, and the bar follows.

## Archives

An **archive** is a folder on the machine running Forge - usually thousands of pictures in
one place - that the grid can show **in place of the storage folder**. Any number can be
listed; one is shown at a time. **Menu → Archives › → Manage archives…** opens the screen
that adds one (type the folder's path on the Forge host and press *Add*; a folder that does
not exist, a file, and the storage folder itself are refused with their reason), shows one
(*Show*) and takes one off the list (*Remove* - the folder and its files are not touched).
*Archives ›* itself is the one way between them: *Storage folder* and each archive, the
one on screen ticked. Once there is an archive, the **Menu button carries the name of the
folder the grid shows** (*☰ Storage folder*, *☰ downloads*; cut short past 24 characters,
because a theme's `min-width: fit-content` beats any max-width, with the whole name in its
tooltip, and its border in the accent colour while an archive is shown), and the status line
says how many pictures the archive holds, that it is read-only and that new pictures go to
the storage folder. No row over the grid is spent on it: the first build had one (the
folder's name as a button, and a note), and it was taken away at the user's word ("I don't
like that the archive switcher button is now a new row, lets make switching between storage
and folder a menu option"). The choice is kept on the host (`clipboard.json`'s `view`), like
the sort.

**Read-only, and enforced by the server.** No route writes into an archive: nothing is
created, renamed, deleted, touched or indexed there, and its thumbnails live in this
extension's data folder (`clipboard-archive-thumbnails/`). Rename and Delete are off for an
archive picture (the menu's two and the toolbar's Delete), and a server asked anyway says
`ARCHIVE_READ_ONLY`. Paste, upload, a drop on a card and the gallery's 🖌️ still save to the
**storage folder** while an archive is on screen - the toast says so.

**Listed whole, opened only when looked at.** One answer from
`/minipaint-clipboard/archive/list` carries every picture in it, sorted by the same six
orders as the storage folder, and the grid draws it exactly as it draws the storage folder
(*The whole folder, in view first*). It is read from the folder's **directory entries alone**
- the name, the size, the time - so listing ten thousand photographs opens none of them (the
storage folder's Refresh hashes every new file, which is what keeps a renamed file's id; done
to an archive it would read the whole archive). What is listed: the PNG, JPEG and WebP files
directly in the folder - not its subfolders, hidden files, links, empty files or anything over
the handoff ceiling. A file that is not the picture its name says is listed, and its tile is
marked once the server has found that out.

**Its thumbnails, kept apart.** An archive's thumbnail is made once (320 px WebP, about
10-12 KiB for a photograph; a JPEG decoded at a fraction of its size; turned upright by its
EXIF) and kept in the server's memory and on its disk under a **budget of its own** - 1 GiB,
about eighty-five thousand thumbnails - least recently used out, so an archive never pushes the
storage folder's thumbnails out of their 64 MiB. Two asks for one thumbnail at the same moment
make it once. The rest of how a thumbnail is kept is the storage folder's (*Kept, three
times*).

**A picture is named by reference, never by path.** `ar-<archive id>-<name in URL-safe
base64>`: the archive's id says which folder and the name which file, and the server proves
it is a regular file directly inside that archive before anything opens it - a separator, a
dot file, a link, another kind of file, a file that has gone and an archive that has left the
list are each refused with their own code (`ARCHIVE_*`). The same picture has the same
reference after a restart, which is what lets the browser's cached thumbnail be used.

**What an archive picture can do.** Everything a library picture can, except be changed:
*Send selection to* any destination (PNG Info gets the file's own bytes, Mini Paint the
picture through the Canvas's own receive), and the full-screen view. Put on a card with
+First, +Last or +Ref it is **copied into the storage folder**, byte for byte, and the card
holds the copy - a card holds library pictures, which is what lets History and Load bring a
request back. The same bytes are copied once: pressing +First again uses the copy already
there. The status line says *copied from the archive into the storage folder*.

## A picture's gestures

Two, on every tile, in the storage folder and in an archive, and neither is a setting:

* **Double tap** (or double click) - **Send to PNG Info**. Asked for: "give pictures a double
  tap action that sends them to PNG info. This should be a permanent shortcut". Two clicks on
  one tile within 350 ms and 32 px; the first has already toggled the selection, so the second
  selects the picture whatever the first did and sends it, the same send as the menu's (its
  own bytes, the tab opened once they have landed). A third tap starts a new pair. Tiles say
  `touch-action: manipulation` (pinned), so a phone's browser neither zooms on the double tap
  nor holds every tap back to wait for one. A WebUI without a PNG Info tab says so.
* **Right click** - **full screen**. Asked for: "make right click on a image open the full
  screen image view". The browser's own menu is not shown for a picture. On a phone a long
  press is the same event, so it opens full screen too.

## Full screen

A right click, or the small button in the upper right corner of **every** tile (drawn, never a
character a theme could swap) - selects the tile and opens its picture over everything: the
browser's **own full screen** where it grants one, the window where it does not (some phone
browsers). Asked for on 2026-11-19: "let's make it always there for all pictures, regardless of
size". Until then it was only on tiles of 120 px and larger; now a tile smaller than that has it
smaller (`expandSize`: a fifth of the square, never under 16 px, its inset and padding coming
down with it), written as three variables on the grid (`--minipaint-clip-expand-size`, `-inset`,
`-pad`) that the button's pinned geometry reads, so a theme cannot resize it either. Only whole
pictures are loaded here: the one on screen, and the one either side of it, ahead; the tile's
thumbnail stands in until each arrives. **A double tap** - or a double click, or Escape -
closes it.

**It zooms.** Asked for on 2026-11-19: "the ability to zoom in, zoom out of the picture once I'm
in full screen gallery using the scroll wheel, or pinch to zoom, whichever one I'm supported on".
The picture keeps its fitted box and is drawn through a transform (translate, then scale, from
its top left corner), up to 8x: the **wheel** zooms about the pointer (a notch about a sixth), a
**touchpad's pinch** - which browsers send as a wheel with Ctrl held - the same way at its own
rate, **two fingers** on a touch screen about their middle and moving it with them, and **+**,
**-** and **0** zoom about the middle and fit again. The wheel is the view's (its listener is
not passive), never the page's scroll or the browser's zoom. Zoomed in, one finger or the mouse
**moves the picture** instead of stepping to the next, and it is held so that it never leaves an
edge of the view uncovered that it could cover (a picture smaller than the view on one axis is
centred on it); a pinch and a drag are never a tap or a swipe, and **a double tap fits the
picture again** - a second closes the view. A step, a close and the whole picture arriving in
its thumbnail's place each fit it again.

**A right click is Auto.** Asked for on 2026-11-19: "when I'm in full screen gallery view of a
picture, I need the ability to tap auto somehow, make it like a hidden setting ... right click,
which is long press on a remote desktop session ... quickly initiate an auto when I'm looking at
a picture that's full screen". A right click on the view - a long press on a phone, a remote
desktop's long press, the menu key - is the toolbar's **Auto** for the picture on screen (not
the one the view opened on, once it has stepped): it becomes the selection and goes to the
queue route as Auto's press (`autoQueue`, given the picture), in Auto Options' roles, with the
composer's prompt and its Enhance switch as they stand, one press at a time behind any other
Auto. The view stays open: an accent ring shows while the press is on its way
(`data-auto="sending"`), and the toast - Auto's own sentence, *Auto: cat.png as First Frame and
Reference.*, or a refusal - is said **inside the view**, because anything outside it is under
the full screen (`toastHost`). A right click within 0.7 s of the view opening is the press that
opened it (a right click on a tile opens the view) and sends nothing, a press on the view's own
arrows or bar is theirs, a finger held still after a pinch or a drag sends nothing, and one
picture is sent once a press however many menu events a platform makes of it.

**It steps through the whole folder.** Asked for: "make full screen image view capable of
browser the folder in either random or date sorted order. Exiting the view should land that
image in view in the gallery as if i scrolled to it." The folder is the one the grid shows,
whole: its listing is already on the page, the storage folder's as an archive's, so the view
asks the server for nothing to step through it. ←/↑/Page Up and
→/↓/Page Down step, as do a swipe (48 px sideways, more sideways than up or down) and the two
drawn arrows at its sides; the view takes every touch (`touch-action: none`), so a swipe is
never the browser's Back and a double tap never a zoom. The bar at its top says *N of TOTAL*
and holds the order: **Date** - newest to oldest by the file's time, the time every picture's
version carries - or **Random**, the folder shuffled with the picture on screen first, so
stepping back retraces the shuffle and pressing Random again reshuffles. The order is the
browser tab's (`sessionStorage`, `minipaint-clipboard:viewer-order`), Date until changed.
**Leaving it lands the grid** on the picture it ended on: selected, and scrolled so it sits in
the middle of the grid where it can - the row the layout puts it on, wherever it is in the
folder - and its thumbnails are asked for as after a scroll. It asks whether *it* is the full
screen element before leaving full screen, so over the Forge Assistant's focus mode, which
makes the whole document full screen, closing it leaves the page's full screen where it was.
It says it has taken the page (`minipaint:overlay`, name `clipboard-viewer`), as the History
and Archives dialogs do (`clipboard-history`, `clipboard-archives`). With a tile focused, `F`
opens it too.

## The composer

The composer ends at the bottom of the window, as the browser column does, and is never
longer than that: its Prompt box takes what the column has spare, gives it back as the queue
grows, and whatever still does not fit scrolls inside the composer rather than taking the
page with it (`fitTab` in `browser/minipaint_clipboard.js` measures it and pins the height).
On a window narrow enough to stack the two columns it is simply the part of the page under
the browser.

Each card is in one of three states: **Use WanGP** (empty — inherit), a picture (override),
or **Missing image** (its file left the folder; press Refresh and it goes back to Use
WanGP). Each card has *Choose a file…* for a file that is not in the library yet, and × to
put it back to Use WanGP.

The prompt box's placeholder says what an empty box means: *Use current WanGP prompt*. Text
in it overrides the page's prompt for that one task — the prompt WanGP's generation
actually reads, so with WanGP's prompt wizard switched on it goes into the wizard's box.
Control characters are dropped, it is trimmed, and 12000 characters is the ceiling
(`PROMPT_TOO_LONG`; protocol 5 raised it from 4000 so that a written H3 prompt fits).

**History**, under the prompt box, is the last ten prompts sent to WanGP from here, **as they
were typed** - never the prompt an enhancement wrote from them (`clipboard/prompts.py`,
`clipboard-prompts.json`). What goes in: every press of the Clipboard's own two doors that
carries a prompt and is stored - Add to Queue here and Generate in the gallery's popup - at
the moment it is stored, whatever becomes of it afterwards; not a press that was refused,
not a request that inherited the WanGP page's prompt, and not another extension's request
over the public API. The same words sent again move to the top rather than taking a second
place, and a retry is its typed words again. The button opens a dialog over the page, on the
same dialog layer as the Send to WanGP popup and announced the same way (`minipaint:overlay`,
name `clipboard-history`), so nothing floated over Forge covers it: newest first, each entry
with when it was sent, the model it was sent to, whether it was enhanced and whether it came
from the gallery, the text with its line breaks clamped to four lines and **More** to read the
rest; the list scrolls inside the dialog. **Load** asks the server to put those words in the
composer's draft and then puts the same words in the Prompt box - the pictures, the
enhancement switch and the queue stay as they are, and nothing is queued. Escape, Close or a
press outside the dialog closes it. It is read when it opens and loads over
`/minipaint-clipboard/prompts`, each request with a deadline, so it works with the
framework's channel gone.

The line above the cards says what the live WanGP page can take right now — the model, the
inputs it takes, whether it is *generating now* (new requests join the run) or *idle* (the
next request starts one) — or why it cannot be asked (no WanGP page open, no model chosen,
the bridge not answering). It is asked when the tab opens, after every job ends and when a
card changes, never on a timer. A card holding a picture the current model cannot use (a
text-only model and a first frame, say) is **kept** and badged *Not used by current model*;
the request is still sent and WanGP is told to ignore that field. That is reported, not
refused.

**Add to Queue** is there while WanGP is ready for the model its page is on (see *Which WanGP
models it sends to* above). While WanGP is not running the whole section is blocked with that
sentence, and a press that reaches the server anyway is refused with `WANGP_NOT_RUNNING`
rather than stored — nothing is queued for a process that may never come. Open the WanGP
tab, let it start, and press Check again.

A press does this, in order:

1. The server turns the composer into a public request: the prompt if any, each filled
   card as a Clipboard asset **id** — never a path — and `start: "auto"`. A card whose file
   is gone stops here with a sentence; nothing has been stored and the rest of the draft
   is kept.
2. The request becomes a **job in the server's queue outbox**, owned by this browser page,
   and the press returns at once. Press again as often as you like; each press is another
   job in order.
3. This page's pump asks the server for its next job when it is its turn (one job is sent
   at a time across every browser page on this Forge, in the order pressed), and runs it
   through `window.minipaintInterop` — the same public API any other extension may call;
   the tab has no private shortcut. The API's server half turns each asset into an ordinary
   WanGP handoff (a lossless PNG under the runtime handoff root, named by a fresh id); the
   page asks the bridge inside WanGP to queue; the bridge writes the overrides *as
   replacements* into the page's own components, WanGP's `client_id` (set to the request
   id), and either WanGP's generate trigger (WanGP idle) or its add-to-queue trigger (WanGP
   busy, or the flag unreadable); WanGP's own chain runs.
4. The page asks the bridge to **confirm**, a few times over ten seconds: *started* when the
   request's task is the one at the head of a running loop, *queued* when a task in WanGP's
   queue carries the request id (with how many sit ahead of it), *refused* only when WanGP
   recorded an error for exactly that request, otherwise *unconfirmed*. The absence of a
   task is never treated as a refusal. Whichever way it ends, the overrides are put back —
   each one only where the page still holds what the bridge wrote, so an edit you made in
   WanGP meanwhile is yours and stays.
5. The page reports the outcome to the server, which re-renders the Queue and, for a
   started or queued job, writes the history record. The status line under the button
   says *WanGP started generating it.* or *Added to WanGP queue.* (with any ignored field
   named), or the sentence for the code; a toast says the same over the browser; the
   handoff files are released.

## Auto

Asked for: "I found that setting the same image as first and reference yields me best results
in wan2gp, but that ends up being a lot of button presses ... i can quickly queue up a bunch
of image to video by tapping to select and tapping auto. Two taps to add to queue." So
**Auto**, on the toolbar beside +First, +Last and +Ref, is those three and Add to Queue in one
press: tap a picture, tap Auto, and the request is in the queue - WanGP starts it when it is
idle and queues it behind the run when it is not, as for every press here. Tap the next
picture, tap Auto, and so on.

* **Where the picture goes** is **Menu → Auto Options ›**: First Frame, Last Frame, Reference,
  several at once, First Frame and Reference until changed. Only the roles **the model on the
  WanGP page reads**: a reference is never sent to LTX 2.3 or 2.5 Distilled, and a role the
  live page says it does not take (a reference on FL2VA, a first frame on Ref2VA) is left out
  and said - *Reference is not read by MiniMax H3 FL2VA 33B, so Auto left it out*. With
  First Frame and Reference, every one of the four models gets the picture somewhere. When
  none of Auto's roles is one the model reads, the press is refused and nothing is stored
  (*Auto sends the picture as Reference, and LTX-2 2.3 Distilled 1.0 22B reads none of them*):
  it never sends the picture in a role nobody chose.
* **Everything else is the composer's**: the prompt as typed, and every card Auto does not
  fill - a Last Frame card, say - each the WanGP page's own where it is empty, exactly as Add
  to Queue reads them. The enhancement switch and the WanGP settings save before a send apply
  as they do to Add to Queue, and the typed prompt goes into History.
* **The cards are left as they were.** Auto sends the picture; it does not put it on a card.
  A card it fills is overridden for that one press (a First Frame card's own picture stays on
  the card), so the composer stays the template a run of Auto presses is sent from, and a role
  taken out of Auto Options later leaves no picture behind on its card to ride along.
* **Off until a picture is selected**, like Delete, and its tooltip says where it puts one
  (*Send the selected picture to WanGP as First Frame and Reference*). The status line under
  Add to Queue and a toast over the grid say what went where: *Auto: cat.png as First Frame
  and Reference. Queued for WanGP.*
* **In the order pressed.** Presses go to the server one after another: the second is sent
  once the first has its answer, so two quick taps can never reach the queue the other way
  round. Each is one bounded request to the queue route (`action: "auto"`), the selected
  picture named by id.
* **An archive picture** is copied into the storage folder first, byte for byte and once for
  the same bytes, as +First copies one - a request names library pictures.
* **What it refuses**, before anything is stored: nothing selected, a picture that has left
  the folder, a card it does not fill whose file has gone (as Add to Queue refuses it - a gone
  file on a card Auto fills stops nothing), no role the model reads, and then every refusal
  Add to Queue meets (WanGP not running, a model the Clipboard does not send to, an
  enhancement that cannot be made).

Queue Send History and View Outputs keep what Auto sent - the picture in its roles, the
composer's other cards - so Load brings that request back like any other. The gallery popup's
Auto is not this one: it sends the picture in the roles ticked in the popup (see *Send to WanGP
from the gallery*).

## Enhanced prompts (ModelSwitchRefiner)

*Two writers since 2026-10-03.* For MiniMax H3 the writer is ModelSwitchRefiner's MiniMax H3
enhancer, as below. For **LTX 2.3 Distilled** and **LTX 2.5 Distilled** it is
ModelSwitchRefiner's **LTX writer** (`mc_llm_api.submit_ltx`): instructions written from Lightricks' own LTX prompt enhancer
without its biases (no style, camera move, mood or look of the writer's own; structured notes
turned into LTX's single chronological paragraph with nothing dropped; the soundtrack woven
in), the **first frame shown to the language model itself** - a vision request, not a caption
first - and nothing else: the last frame goes to WanGP and is left out of the enhancement,
and there is no reference. The written prompt is one line, because WanGP reads an LTX prompt
one line per prompt. ModelSwitchRefiner files it in **LLM Studio → Prompt Studio → Saved
generations** as a **[No settings]** entry. Its two instruction sets (with a first frame,
without one) are in the same view as MiniMax's four, under *LTX 2.3 and 2.5 Distilled (first
frame)*, and are overridden the same way. **LTX 2.5 is written for under the LTX 2.3 system
prompt**, at the user's request: one pair of instructions and one override for both models
(`enhance.PROMPT_SETS`, `PROMPT_SET_OF`), and an override saved from either is the other's.
A 2.5 press is still sent as one (`submit_ltx(..., model="ltx25")`) when the installed
ModelSwitchRefiner lists `ltx25` in `capabilities()["ltx_models"]`, so its progress line and
its Prompt Studio entry say LTX 2.5; one from before LTX 2.5 writes the very same prompt
without that keyword and files it as LTX 2.3's. A ModelSwitchRefiner without the writer
refuses an LTX press with `ENHANCE_LTX_UNSUPPORTED` rather than sending it to MiniMax.

Under the prompt box, one button: **⤢ Prompt enhancement and system prompts**. It opens the
**system prompt editor** - ModelSwitchRefiner's since 2026-11-24 (`mcSheet.systemPrompt`,
its `javascript/mc_sheet.js`): "those are related LLM studio IMO", and the instructions are
its writers', kept there. 90% of the window, the page dimmed round its edge, the composer
left as it was. In it: this tab's switch at the top (handed to the editor as its `toggle`,
drawn there, so no theme's checkbox styling reaches it), the *Writer* and *Instructions
used* selectors, the box with its state line, **Save override**, **Restore default**,
**Reload** and **Close**. Escape, a tap on the dimmed edge and ✕ close it too, and with an
unsaved change in the box each of them - and a move to another set - asks first: **Save**,
**Discard** or **Keep editing**. The gallery's Send to WanGP prompt editor opens the very
same editor, stacked over itself, and so does LLM Studio's MiniMax workspace. Without
ModelSwitchRefiner the button says the system prompts are that extension's to edit. The switch
is off by default and does nothing until three things are true, and the view's first line
says which of them is not: the *SD-Neo-ModelSwitchRefiner* extension is installed in this Forge
(its external LLM API, `mc_llm_api`, is imported straight from that extension's folder -
there is no URL, port or token to configure), its **LLM Studio** is switched on with a
language model set up, and the WanGP page is on a **MiniMax H3** model - `minimax_h3_fl2va`
or `minimax_h3_ref2va`, or a finetune of one - or on **LTX 2.3 or 2.5 Distilled**. The line follows
the WanGP tab: switch the model there and it changes here.

**What a press does with the switch on.** The prompt you typed - it is required; the WanGP
page's own prompt is WanGP's and is not read from here - goes to LLM Studio's MiniMax H3
writer at once, as the same request its own panel would make, for the variant the page is
on. The job waits in the Queue as **Enhancing**, showing the writer's own progress (*waiting
for the LLM (position 2)*, *Describing the image…*, *Writing the prompt…*), and the moment
the prompt is written it becomes *Waiting* carrying it and goes to WanGP in press order.
The card then shows both: the typed prompt struck through, the written one under it.

**The pictures follow the model.** The writer describes one picture and writes the prompt
about it; which one is the model's business, and a picture the model does not read is left
out of the enhancement rather than described in the wrong role. It still goes to WanGP with
the job; the card and the status line say what was left out.

| WanGP model | described | left out of the enhancement |
| --- | --- | --- |
| FL2VA (`minimax_h3_fl2va`) | the **First Frame** (the Last Frame is sent too; the writer says which one it described) | the Reference |
| Ref2VA (`minimax_h3_ref2va`) | the first **Reference** | the First and Last Frame (and any further reference) |
| LTX 2.3 and 2.5 Distilled | the **First Frame**, shown to the model | the Last Frame (still sent to WanGP); a reference is never sent at all |

A picture at all needs a language model that can see; one that cannot refuses the press
(`ENHANCE_NO_VISION`), and the line says so beforehand.

**The system prompt.** The writer runs under one of six instruction sets - FL2VA, Ref2VA and
the one LTX set LTX 2.3 and 2.5 share, each with and without a picture - and the editor shows
them: pick the *Writer* and *Instructions used*, and the box holds the text with its
provenance under it (*Default, as ModelSwitchRefiner ships it* or *Override saved*).
**Opening it picks the pair the next press would use**: the set of whichever model the
WanGP page is on - an H3 variant, or the LTX set for LTX 2.3 or 2.5 - and the picture half
when the draft holds a picture that model reads - a First or Last Frame for FL2VA, a
Reference for Ref2VA, a First Frame for LTX - which are the same two questions a press asks.
A page on none of them opens on the set the editor last showed. (Which set is this tab's
to say - its settings route answers the editor's `choose()` with it, and with where the
switch stands, `routes.editor_answer`; the instructions are read and written over
ModelSwitchRefiner's own route.) Each open re-reads the effective prompt, exactly as
*Reload* would. Edit it and **Save override** to replace that set for every request that
brings none of its own - this tab's presses, the gallery's, LLM Studio's MiniMax workspace's
- from then on, after a restart too; **Restore default** forgets the override and shows the
default again; **Reload** re-reads whichever is current. A blank override is refused, not
saved. WanGP's own `@` and `@@` prompt dialect still applies on top, as the API documents.

**Where the overrides live.** In ModelSwitchRefiner (its docs/21 §6.1), which says so with
`capabilities()["keeps_instructions"]`. Until 2026-11-24 this tab kept them in
`clipboard-enhance.json` and sent the one a press needed with it; what is there is handed
over once (`enhance.hand_over`, at Forge's start and before a press is enhanced) - an edit
made in ModelSwitchRefiner first is kept over it - and is left in the file only as the
record of the move (`handed_over`). From then on a press sends no instructions of its own.
To a ModelSwitchRefiner from before that date, which keeps none, the file's overrides are
still sent, as they always were; they can no longer be edited from here.

**The line is strict.** Requests reach WanGP in the order pressed. A job whose prompt is
still being written holds every job behind it - a plain job pressed later, on any page,
waits - because "in the order requested" is the promise, and the language model works one
request at a time anyway. **Cancel everything** (below the queue heading) cancels every
waiting job at once - the writer's requests by this extension's own origin, then the pending
jobs; a job already being sent finishes, and nothing in WanGP's own queue is touched.

**How it can end.** The writer's own failure ends the job as *Refused* with its sentence
(`ENHANCE_FAILED`); a request cancelled from LLM Studio's own panel - it may be, at any time
- ends it *Cancelled* (`ENHANCE_CANCELLED`); a record the API has forgotten (its retention
ran out, or Forge restarted and its memory with it) is `ENHANCE_LOST`; a written prompt over
the 12000-character ceiling is `PROMPT_TOO_LONG`; and a page that moved to another model
between the press and the send is refused by the bridge with `MODEL_CHANGED`, because the
prompt was written for the model it left. **Retry** on any of these starts again from the
typed prompt and writes it again - except a prompt already written, which is carried over
rather than asked for twice, unless the failure was `MODEL_CHANGED`. Nothing is retried by
the machine.

**For other extensions**, `enqueue(request, { enhance: true })` asks for the same rewrite
(the page's model travels with the request; pass `{ model }` to name it yourself), and
`GET /minipaint-interop/enhance` says whether the switch is on, whether the LLM side can
take a request, and the slot rules.

## The Queue

**Nothing on this tab is live.** The grid and the list below are read when the
tab is opened, after this page changes them (a paste, an import, an upload, a
rename, a delete, a send) and when **Refresh** is pressed - never pushed to the
page over a connection held open for it. A connection held open while it waits
on nothing is the one that came back half-dead in every incident that locked
the page up. So a send is finished, as far as this page is concerned, the
moment the server has the job: *Sent to WanGP. It is in Queue Send History.*
The job runs on the server whether the page is open or not, and what became of
it is what the list says the next time it is read. A picture another page or a
finished WanGP job put in the library shows up the same way. Since 2026-11-20
the list is also read when you come back to this tab or to the page, and twice
in the seconds after a press (one bounded request each, `followPress`): until
then a card drawn at the last press could still say a job was waiting an hour
after WanGP had made it, and the user's log has two *Cancel everything* presses
that found nothing on the server to cancel.

**It is what has not reached WanGP's queue (2026-11-20).** At the user's word:
"i actually want the generation request to be queued in wan2gp. like, how in
wan2gp if i request a video while it is generating it goes into its queue. The
clipboard queue was not intended to replace that, only give me a visual if we
somehow failed to add to wan2gp queue". Every job the server runs goes into
WanGP's own queue as soon as it is ready - while WanGP generates, and while
other jobs from here already wait there - in the order pressed (bridge 1.19.0;
`docs/wangp/SERVER_EXECUTION.md` §3). So a card here is a job on its way, held
on the way (WanGP starting, its card lent to the Voice Box, a prompt still being
written for it or for the job pressed before it), or refused before it got
there, with *Retry* and *Dismiss*. The moment WanGP's queue holds a job's task -
the bridge's own record, never an answer that WanGP merely accepted it - the
card goes, whatever happens to it there: WanGP's queue shows it, cancels it and
reports its errors, as for anything queued in WanGP itself. Behind a bridge
older than 1.19.0 the jobs still go one at a time, and a job held behind
another for that reason says so and that reinstalling the bridge from
Settings → WanGP sends them all at once.

Under the button, every job the server holds that this is still true of,
newest first, as it was when the list was read: its state (*Enhancing*,
*Waiting*, *Sending*, *Generating*, *Queued*, *Refused*, *Unconfirmed*, *Cancelled*), when
it was pressed, the prompt typed for it (or *Prompt: Use WanGP*; both prompts once it has
been enhanced), which fields it supplies, how it ended, and - on two lines of their own -
where its enhancement is (**LLM:**) and, once WanGP has it, where its task is inside WanGP
(**WanGP:** *accepted*, *in WanGP's queue, 2 ahead of it*, *WanGP is generating it*, *left
WanGP's queue (finished, or removed there)*, or *no longer tracked* when the page that
queued it was reloaded - a new WanGP session cannot vouch for the old one's tasks). The
page that queued a job asks the bridge every few seconds while its task is still in
WanGP's queue, and stops when it has left.

**What is finished is not listed.** A queue is a queue and not a record: the moment a job
is done it leaves this list - when WanGP has generated it (an unattended job), or when its
task has left WanGP's queue (a job a page ran, which is as far as a page can see). Nothing
is lost by the card going: the recipe is in *Queue Send History* below and the video is in
*View Outputs*. A job that did **not** go well is the exception and stays until you press
**Dismiss**, because it is the one card here that wants a decision; only a machine left
running for a week clears one by itself.

The record behind a finished card lives a little longer than the card does. A page waiting
on that job, and any extension holding a promise from the public queue API, still has to be
able to ask what happened - so the list stops showing it at once and the record ages out
quietly behind the view.

And what a person may still do:

* **Cancel** — a waiting job, its enhancement with it. A job being sent is not ours to stop.
* **Cancel everything** — every waiting job at once, from every page (above).
* **Retry** — a refused or cancelled job, sent again *as a new request* by the page that
  pressed Retry. The machine never retries anything by itself.
* **Retry anyway** — an unconfirmed job. *Unconfirmed* means the bridge could not prove
  either way whether WanGP took the task, and a retry may queue it twice; look at WanGP's
  queue first. This is a rule, not a default.
* **Run from this page** — a waiting job composed on a browser page that is gone (closed,
  or not asking). A job is normally run only by the page that composed it, so that it
  inherits the WanGP settings its user is looking at; taking it over means it inherits
  *this* page's instead, which is why a person decides.
* **Dismiss** — a refused, unconfirmed or cancelled job, off the list. It touches no file
  and cancels nothing; the job had already ended.

What that buys you with more than one browser: each page has its own identity (kept per
browser tab, so a reload resumes its jobs), all pages share one line at the server, one
job is sent at a time whichever page pressed it, a page that stops asking does not hold the
others up, and no page holds a queue of its own — a refresh, a closed tab or a second
browser cannot lose or duplicate work. A job whose page went away mid-send is marked
unconfirmed when the overlay had already been written and returned to waiting when it had
not; a job in flight when WanGP restarts is marked unconfirmed (`WANGP_RESTARTED`).

## View Outputs

Under the queue, one button opens **every video in WanGP's output folder** - the ones this tab
asked for and the ones made in WanGP itself, each once - over the whole window and below the
tab bar, never under it - or beside it, when the tab bar runs down a side (*Beside a tab bar
on a side*, below) - in one of two views of one list: the **gallery**, a grid of all of
them, and the **slideshow**, one at a time on a large stage with the filmstrip under it. The
bar along the top switches between them and holds the order, Shuffle, a search, and Close;
**Close** or Escape puts it away.

### The gallery

Asked for on 2026-11-03: "In addition to slideshow, I want a gallery view of the videos. The
gallery should work much like the clipboard archives and load as I slide into video. Tap to
select with automatically and silently play that video on loop. Double tap in gallery open to
slide show playback view of that item. Slider controls the same so I can choose how many
gallery thumbs of those videos are in column grid. Only one video play back at a time on loop.
Should be very easy to scroll the gallery and change its sort. Also should have a random
shuffle function for the gallery (which should be only within our app and not impact windows
file system)." It is the view View Outputs opens on until the bar's switch says otherwise.

* **Listed whole, drawn in view first** - an archive's way. One answer carries every output
  (`/minipaint-clipboard/outputs?all=1`); every one gets a tile, only the rows near the view
  are in the document, and each tile's **poster** - the video's first frame (below) - is
  asked for only for the tiles in view, in reading order, and the row just past them each
  way so a scroll lands on drawn tiles, three at a time, each with a twenty-second deadline. A request for a tile that has left the view is dropped, nothing new
  starts until a scroll settles, and nothing is asked for while the gallery is flung past or
  the scrubber is held, so the posters of what you scrolled over are never fetched. Opening
  the view again draws at once what was read last time and asks for nothing until the folder
  has answered; it then lands on the selected video wherever it now is, or at the top.
* **A tap selects a video and plays it in its tile** - muted and on loop, inline, from one
  `<video>` the gallery moves to whichever tile is selected. A tap on the playing tile pauses
  it there; another plays it. Under the grid a line says what it is - its name, the model, the
  date, the size and the length - with **Slideshow**, **Load** and **Send to WanGP** (below)
  beside it, so nothing needs the slideshow to be opened.
* **A double tap opens it in the slideshow** (or a double click, a right click - a long press
  on a phone - or Enter). Escape comes back to the gallery on whatever the slideshow ended on,
  playing in its tile, and Escape from the gallery closes the view. Tiles say
  `touch-action: manipulation`, so a phone neither zooms on the double tap nor holds every tap
  back waiting for one.
* **Videos per row** is a slider on the bar, the Clipboard grid's: it counts videos per row,
  the row is shared out to the pixel, and it offers the counts whose tiles come out between
  96 and 480 px at the gallery's width (480 is the poster's side). A browser starts at the
  count nearest 220 px; a count you choose is kept for that browser, and the video at the top
  of the view stays at the top when it changes. Beside it, **Fit / Fill** puts each whole
  frame in its tile (the default, nothing cropped, as the picture grid does) or fills the tile
  and crops the picture to it.
* **Only one video plays**, ever: the gallery's preview is let go of - its source taken off,
  so it fetches nothing more - when its tile scrolls out of the drawn rows, when another is
  selected, when the slideshow opens (whose own player is let go of the same way when the
  gallery comes back), when the view closes, and **away** - another of Forge's tabs on screen
  with the view left open, or the page hidden. Away, both let go of their file rather than
  pausing: a video in a box nobody can see goes on playing otherwise, with its sound, and a
  paused one can keep its download open, half read, for as long as the page lives. Back on the
  Clipboard tab the tile's video starts again from its first frame and the slideshow's comes
  back at the moment it left, playing if it was.
* **No live connection** - asked for in so many words. The view holds nothing open: no
  stream, no socket and no polling timer. The listing and each poster are one request each,
  with a deadline, answered and done; nothing is asked for again until you scroll, sort or
  press ↻; a video is fetched only while it is the one playing, in its tile or on the stage,
  and let go of as above.
* **Easy to scroll**: the gallery has the picture grid's **scrubber** on its right-hand edge -
  drag it, or press anywhere on it, and while it is held a bubble says which video of how many
  is at the top and its date (its name or size under those orders) - and the wheel, a finger,
  Page Up/Down and Home/End move it as a scroll box's do. The arrow keys move the selection (a
  row at a time up and down), which plays as it goes; K pauses and plays it.
* **The order** is a choice on the bar - Newest, Oldest, Name A-Z, Name Z-A, Largest,
  Smallest, Shuffled - kept for the browser, applied at once in the page (the whole list is
  already there), and a new order starts from the top. The slideshow steps through the same
  list in the same order.
* **Shuffle** (the crossed arrows) puts the list in a new random order and says *shuffled
  here, nothing on disk moved*. It is this page's order and nothing else: no request but reads
  is made for it, and no file in WanGP's folder is renamed, moved or touched. The order is
  kept for the browser tab, so closing and opening the view, or reloading the page, keeps the
  same shuffle until Shuffle is pressed again; another tab shuffles on its own. Each output's
  place in a shuffle comes from the shuffle's number and its own id, so a search narrows a
  shuffled list without reordering it, and a new video takes a place of its own.
* **Search** narrows both views to the outputs whose name, prompt (as typed or as written) or
  model holds every word typed; Escape in the box empties it. **↻** reads the folder again.

**Its posters.** Asked for on 2026-11-04: "I would like each video to use its first frame as
a thumbnail, and those should load only when in view, and from cache when previously view[ed]",
and then: "It should not require the video to be sent to the browser to get the first frame. I
need this to be fast. On a remote connection to my host." A video's poster is its **first
frame** (it was the frame at one second until then), at most 480 px on its longest side, as a
WebP of a few tens of kilobytes, read **on the server, always** - the page never fetches a
video to draw a tile - by the first of these that can, file by file:

* **PyAV**, which Forge Neo installs (`av` in its requirements): one frame decoded, no seek,
  slice threads only so the frame comes out of the first packet - about 20-30 ms for a 720p
  H.264 clip;
* **ffmpeg, the program**: the one WanGP wrote the file with - `imageio-ffmpeg`'s binary in
  WanGP's own environment, found from Mini Paint's WanGP settings (`runtime.prefix`) - else
  Forge's own `imageio-ffmpeg`, else one on the PATH: a file WanGP's ffmpeg wrote is a file it
  reads, whatever codec it was told to use (about 110 ms; one frame out on a pipe as a BMP);
* **OpenCV** (also Forge Neo's).

A picture's poster is the picture made small. It is made once and kept three times, as an
archive's thumbnail is: in the server's memory, on its disk in this extension's data folder
(`clipboard-output-first-frames/`, 512 MiB, least recently used out, never beside a video; the
one-second posters' `clipboard-output-posters/` is removed the first time), and in the browser,
because its address carries the file's version and what it is a frame of
(`/output/<id>/poster?r=first&v=<mtime ms>-<size>`) and is answered `immutable` for a year; the
page also keeps the last six hundred it drew. The clip's length rides along as a header and is
put on the tile. **Over HTTP/2** - the auto-TLS extension's, one connection for every request -
eight posters are asked for together, because on a remote connection a screen of posters
costs round trips; over HTTP/1.1 three, leaving the page's other connections alone.

A video none of the readers can read is answered `OUTPUT_POSTER_UNREADABLE` (one WanGP is
still writing, say) and its tile is marked with ▶; once the file changes it is asked for
again. A Forge with no reader at all answers `OUTPUT_POSTER_UNAVAILABLE`, and every tile is
marked. Forge's console says once, per reader and reason, which could not read a first frame
and how - never which file - and the page journal says which readers the server has
(`outputs: first frames read on the server by pyav+ffmpeg+opencv`) and why a tile is marked.

### Beside a tab bar on a side

Asked for on 2026-11-04: "the gallery is not respecting my latest move tab bar to side of
screen instead of top, I need the entire clipboard views including gallery to resize
responsively to respect the tab bar rather on top or sides. It should not overlap, but appear
below when top, or beside when tab bar on side." The Forge Assistant's *Transpose View* puts the
tab bar on a rail down the left or the right of the window (the Model Chain theme draws it,
48 px, and pads the page beside it, which the Clipboard tab itself sits in). The tab's views
that are fixed to the window - View Outputs, History and Archives -
measure what the page has pinned at its edges, as they always measured a bar along the top:
an element really there, fixed or sticky, starting at the edge, and for a side a **rail's
shape** - thin (160 px at most) and most of the window tall, so the Forge Assistant's
launcher or a panel at a side is not taken for one. They stand below a bar along the top and
beside a rail down a side, and follow it when it moves: the page's own attributes changing
(the rail's side is written on the root), a resize and a scroll each measure again while a
view is open, and the gallery shares its row out again for the width it has. Each view's size
is its insets alone - `width` and `height` auto - because Gradio gives every block
`width: 100%`, and a fixed box with a width keeps it and drops `right`: beside a rail on the
left the view ran off the window's right edge by the rail's width, and under a bar along the
top off its bottom edge by the bar's height. The full-screen picture viewer takes the whole
screen on purpose and is left as it is, and so is Mini Paint's own canvas focus mode.

### The slideshow

A large stage with the video on its own controls, its name, model and prompt under it with
**Load**, and the filmstrip of the list under that. Tap a tile to play it; ‹ and › on the bar,
←/→ or Page Up/Down, and a sideways swipe on the stage step through the list, in the gallery's
order, and the bar says where the stage is (*9 of 150*). The swipe is a finger's or, since
2026-11-19, a drag of the mouse's left button: a remote desktop's touches arrive as a mouse, and
a drag that only a finger could make was no swipe there. A press on the player's controls, the
caption or the delete dialog is never one, and the press a swipe ends with is not the tap that
plays and pauses. The strip holds the sixty round the
stage and is drawn again round it as the stage nears either end, so a list of twenty thousand
is never twenty thousand buttons; its posters are the gallery's, asked for as the strip
scrolls to them. Scrubbing works - the file is served with byte ranges, so the player can ask
for the middle of a video rather than only playing it from the start. Escape leaves full
screen first, then goes back to the gallery.

**Taps, swipes and the keys** (2026-12-01: "i need double tap a video (that is playing) to
exi[t] back to gallery"; "Make dpad on keyboard impact the video playback, left right for
previous and next video, up down for audio volume"). A tap on the video plays and pauses it;
a **double tap** - two taps within 350 ms and 32 px, or a double click - is a step back out,
the way Escape goes: from the slideshow to the gallery on that video, from full screen to the
slideshow. The first tap of the two has already played or paused, so in full screen it is put
back and the video goes on as it was; into the gallery the player is let go of anyway. A swipe
**follows the finger** (or the mouse's drag, for a remote desktop) from 10 px sideways, and is
the next or the previous output when it went a fifth of the stage (48 to 160 px) or was a
flick (0.4 px a millisecond); short of that it slides back and the video on screen stays. Past
either end of the list it follows at a third of the finger's travel and always slides back.
A swipe of any length is not a tap. The keys, while the view is open on the slideshow:

| Key | Does |
|---|---|
| ← → | the previous and the next output |
| Page Up, Page Down | the same |
| ↑ ↓ | the volume a tenth up or down, said beside the time for a moment (*Volume 80%*) and remembered with mute, loop and speed; up from silence is sound again |
| Space, K | play and pause |
| Shift with ← → | a second back or forward |
| , . | a frame back or forward |
| M, L, F | mute, loop, full screen |

Until 2026-12-01 ↑/↓ stepped through the list and ←/→ were a frame each way.

The keys are the view's **while it is on screen**. Left open behind another of Forge's tabs it
takes none, and beside it a key pressed in a text box is that box's, one inside a shadow root
included: the box is read off the event's path (`pressedIn`), because the document's listener
is told only the root's host. Until 2026-12-26 a slideshow left open took Space, F, K, L, M,
comma and full stop out of what was typed in ModelSwitchRefiner's Conversation+, with F going
full screen.

### Full screen, swiped through

Asked for on 2026-11-19: "the ability to make the videos and view output full screen. Right now,
they don't full screen. They just show up within view. But I want to be able to full screen the
video and the view outputs and swipe between them so I can go to the next one, including our
new shuffle function", the order "in order ... from newest to oldest by timestamp, date
created", the oldest first, "and also just a complete shuffle", and "when a video ends, it
should loop".

**Full screen never lasted a step.** The stage has had its own full screen since the player was
built, but every step to another output - a swipe, ‹ ›, the strip, a key - stopped the player
the way Close stops it, and that stop left full screen: the next video always came back in the
view. A step now keeps it (`stopPlayer(true)` from `showOutput`), because the stage is what is
full screen and only what is in it changes; the gallery, Close and a hidden page still leave it.

**Where it starts.** The stage goes full screen from the player's own **Full screen** (F), and
from the **gallery**: every tile has the picture tiles' full-screen button in its corner (a span,
since a button cannot be inside the tile's button; 24 px, pinned), and F with a tile selected
does the same. That opens the slideshow on the video and asks for the stage's full screen inside
the press, so the browser takes it as the user's own (`openOutputFullscreen`); where the browser
grants none the slideshow is what there is.

**The video alone** (2026-12-01: "Right now, the full screen shows more than just the video! I
want the full screen to be the video fit the display in full screen, the controls should show
up for 3 seconds when ever i tap, that way i can still scrub, but it should not take up space
that should be used for the video"). In full screen the video is the whole screen, contained
in it (`object-fit: contain`), the caption under it is not drawn, and the player's bar is laid
over the video's foot rather than under it. The bar, the arrows and the order bar below are
drawn only while the stage is **awake** (`minipaint-clip-output-awake`): for three seconds
after a press anywhere on the stage, a key the player or the view answers, a mouse that moved
8 px, or full screen opening - and for as long as the timeline is held, so it can be scrubbed.
Asleep they are `visibility: hidden` - not drawn and not pressable, so every tap reaches the
video - and the pointer is not drawn either. A tap pauses or plays and wakes it; Space does
the same from the keyboard. They are not kept up while the video is paused: three seconds,
whatever the video is doing, as asked.

**What it draws.** In full screen only (`minipaint-clip-output-fullscreen` on the stage, and
`:fullscreen`), over the video while awake: an arrow at each side, and a bar along the top with *N of TOTAL*
and the order - **Newest**, newest to oldest by when each file was made (the time the listing
dates it by: when WanGP wrote it, or when this tab claimed it for a request, the same moment),
**Oldest**, and **Shuffle**. They are the gallery's own sorts, so choosing one in full screen
reorders the gallery and the slideshow too and is remembered the same way, the stage staying on
what it shows; **Shuffle** pressed again is a new shuffle, as the bar's Shuffle is. A sort chosen
on the bar that is none of the three (name, size) leaves none of them marked. A sideways swipe
or a drag of the mouse, the arrows, and ←/→ or Page Up/Down step through that order; the arrows
stop at either end. A toast said while the stage is full screen is said inside it.

**It loops.** A video loops as the player's Loop says - on until it is turned off, and
remembered - so a clip plays round and round in full screen until it is stepped away from.

**Leaving it.** Escape (the browser's), the player's button or F: opened from a gallery tile, the
view goes back to the gallery on the video it ended on, the way the picture view lands the grid
on its picture; opened in the slideshow, it stays in the slideshow. A **double tap** always lands
in the slideshow, wherever full screen was opened from ("Double tap takes me back to slide
show"), playing if it was; a second double tap there is the gallery.

**It survives a restart.** The gallery is not read out of the queue, which forgets a job
minutes after it finishes; it is its own document (`clipboard-outputs.json`), written as
requests complete and re-read at every start. Close the WebUI, come back next week, and
last week's videos are still listed. Only the list is kept - the videos themselves stay
exactly where WanGP wrote them, and nothing here ever moves, copies or deletes one.

**How a file comes to be in it**, which the gallery is careful to distinguish:

* **Because WanGP said so**, for a job that ran unattended. WanGP's own control surface
  hands back the paths it wrote and they are recorded as they arrive. Nothing is guessed.
* **Because it appeared while the request was running**, for a job a browser page ran.
  That path has no execution record - a page can see WanGP take its task and later let it
  go, and nothing in between - so the files that turned up in WanGP's output folder
  between those two moments, and were not already claimed by another request, are taken as
  that request's. These are marked with a **~** on the tile and *matched to a request by
  when it was written* under the player, because a match is not a fact. A file that was
  already in the folder when the request started is never claimed.

A file is only ever claimed once, so two requests running back to back cannot both show
the same video. A claim that a shut-down left open is finished at the next start, which is
what makes a video written while Forge was not running turn up anyway.

**The rest of the folder.** Asked for on 2026-10-31: "i want the 'view outputs' videos to
actually be all the videos in wan2gp output folder, not just those that we requested through
clipboard". Beside the ledger's files (`outputs.gallery`), every video under the folder is
listed from its directory entries and a stat of each - nothing is opened, and a folder of more
than `FOLDER_SCAN_MAX` (20,000) videos is listed in part rather than walked without end - each
by an id of its own (`wf` and sixteen hex characters, a digest that names
nothing and is the same at every listing and after a restart), and a file the ledger already
holds is listed once, as the ledger's, however its path was spelled. Such a video has no
request, so no recipe and no **~**: its Load is disabled and says to use Send to WanGP. A link
in the folder pointing elsewhere is not WanGP's and is not listed.

**Where it looks.** `<WanGP root>/outputs` and everything under it, unless the
`outputs_folder` setting names somewhere else. Videos (`.mp4`, `.webm`, `.mkv`, `.mov`,
`.m4v`) play; pictures (`.png`, `.jpg`, `.webp`, `.gif`) are shown. A file the user has
since deleted stops being listed rather than becoming a broken tile. The posters are made on
the server, once each, and kept in this extension's data folder (*Its posters*, above); the
videos themselves are never copied, moved or written beside. Until 2026-11-03 the filmstrip
asked the browser for one frame of each file with a media fragment and nothing was
thumbnailed on the server; a grid of the whole folder made that twenty decoders and twenty
multi-megabyte reads on every screen, so it is the fallback for a Forge without a decoder.

Nothing here names a path to the browser: every output is fetched by an opaque id, exactly
as a library thumbnail is.

**What made it, and Load.** Under the picture are its name, the model that made it (*LTX-2
2.5 Distilled 22B*, *MiniMax H3 FL2VA 33B*, ...) and the prompt **as it was typed**, with the
prompt an enhancement wrote from it - what WanGP was given - under it on hover and the entry
marked *enhanced*. **Load**, beside them, puts the request that made the output back into the
composer: the typed prompt, each picture still in the library in its slot, and *Use WanGP*
for a slot that was inherited, whose picture has been deleted since, or whose picture was
never in the folder (the gallery's frozen picture, another extension's upload) - each of those
said in the status line. It queues nothing, and the view closes so the composer can be seen.

Every entry keeps the **recipe** of the request that made it (`history.recipe_of_job`), taken
from its job while the job is still in the queue - when its claim opens, or when the
executor hands over its paths - so Load works for **any** video, whatever model made it and
however long ago: one the server generated while nobody had the tab open (a long LTX 2.3 or
2.5 run finishes, is swept from the queue two minutes later, and no page ever asked for it),
one the gallery's popup asked for, one older than the last 200 Queue Send History records.
An entry from before recipes were kept loads from its Queue Send History record, as Load
always did, and one with neither offers a disabled Load that says why. Load reaches the
server through the hidden box Queue Send History's own Load writes (`output:<id>` to
`history_action`), because the slot cards it changes are still rendered by the framework.

**Send to WanGP.** Asked for on 2026-10-31: "the ability to send a video from this view to
wan2gp to load its settings! Using this option should be a new send button in the playback
controls bar. Sending should open wan2gp tab to the newly loaded settings!" The player's bar
has it beside full screen, and the gallery's line under the grid has it for the selected video,
for an MP4, MKV or MOV - the videos WanGP writes its settings into; a WebM or an M4V has none it
can load and no button. A press:

1. asks the server for a note naming the video (`POST /minipaint-clipboard/output/{id}/settings`):
   a reference handoff in the WanGP handoff folder, `<id>.ref.json` holding the path and a time,
   whose id - 32 hex characters naming nothing - is all the page gets;
2. hands the id to the WanGP tab (`minipaintWanGP.loadSettings`), which saves WanGP's form first,
   as WanGP's own *Load Settings From Media File* box saves it, and asks its page to load;
3. the bridge proves the note and the file again and runs WanGP's own loader: the model, the
   prompt, every setting and a video's source pictures, the form filled again for the page's
   model or WanGP switched to the video's, and WanGP's main tabs put on its generator.

Only once WanGP says it loaded them does the view close and the WanGP tab open, with the
toast saying when WanGP is switching model. A refusal, a video WanGP read nothing from, or a
WanGP page not open in this browser yet stays in the view and says which; a second press while
one is going - on this video or another - is the same press. It needs bridge 1.17.0, and an
older bridge is never asked: the toast says to reinstall it.

Until 2026-11-19 a WebM's or an M4V's button was marked hidden and drawn anyway: the player's
controls have their size pinned inline, `display` included, and an inline declaration marked
important outranks the stylesheet's `[hidden]` rule, so it showed and answered with the
server's refusal. A control is shown or not through `showControl` now, which pins its display
too.

**Send prompt & LoRAs.** Asked for on 2026-11-19: "the ability from the view outputs to be able to
just send the prompt and not the whole video, image, reference, first image. I just want to send
the prompt and the LoRa over, and that would be it ... Make this a separate action than sending
the whole thing", and "I just want the prompt and the LoRAs to override whatever is in wan2GP.
It should just override it." Its own button in the player's bar, between Send to WanGP and full
screen (lines and a pen), and **Prompt & LoRAs** in the gallery's line under the grid, for the
same videos. The same two bounded steps - the note naming the video, then the WanGP tab - with
`minipaintWanGP.loadPromptAndLoras` in place of `loadSettings`: WanGP's form is saved first, and
the bridge (1.18.0) reads the video's settings with WanGP's own reader and writes **only its
prompt, its LoRAs and their multipliers** over the page's own model's saved settings - every
LoRA replaced, so a video with none leaves the page with none - and fills the form again from
them. The model is never switched, no picture is loaded, and every other setting stays as WanGP
shows it. A video made with another model still lands on the model WanGP is on, its LoRAs
resolved for that model where WanGP calls the two compatible.

The view closes on the WanGP tab with *Sent its prompt and 2 LoRAs to WanGP; everything else is
as WanGP had it.* - unless a LoRA the video used is not in WanGP's LoRA folder for the model on
its page (WanGP's own `check_loras_exist`, asked of each, nothing downloaded): then the view
stays and says how many, because WanGP will not generate until it is there or taken off. A
refusal stays and says why, and an older bridge - which reads the note's id alone and would load
everything - is never asked: the toast says to reinstall the bridge from Settings → WanGP.

**Delete from disk.** Asked for on 2026-11-08: "I need the ability to delete from disk in clip
board view output videos. Add a delete button with confirmation dialogue to the video playback
controls". A bin is the player bar's last button (after full screen, so the two sends keep
their places). A press asks first, in a dialog drawn inside the stage - in full screen the
stage is all the browser draws - over the whole window on the dialog layer: *Delete this video
from disk?*, the file's name and that it cannot be undone, Cancel with the focus. The dialog has
the keys while it is up (a listener on the window's capture phase, and the view's own key
handler stands back): Escape and Cancel keep the video, a press beside the dialog is Cancel, Tab
goes between its two buttons, and Space presses the button it is on rather than playing the
video. Delete:

1. lets go of the file: the stage's video paused, its source taken away and loaded again without
   one, which ends the player's reading - on Windows a file a player still holds cannot be
   removed - without leaving full screen;
2. asks `POST /minipaint-clipboard/output/{id}/delete` with `{delete: true}` as JSON, with a
   deadline (15 s). The server deletes only a regular file - no link - that is a video or a
   picture and that View Outputs lists (`outputs.delete`), with its records: the ledger's line
   for the file (the entry stays, for the job's other files and its recipe), the folder listing's
   (reused for three seconds, which would list it again) and its posters. A body that is not JSON,
   or an Origin that is not this Forge's, deletes nothing: a page on another site cannot press it
   with the visitor's cookie. A file another program still has open (`OUTPUT_IN_USE`) is asked
   once more by itself after 0.7 s, since the player has only just let go;
3. on success, takes the video out of the listing on the page (its tile and its poster with it,
   and kept out of a listing read before the delete that lands after it, by its version too) and
   shows the next video in the order on screen in its place, or the one before when it was the
   last, or the gallery when it was the only one. A refusal keeps the dialog open with the
   server's sentence, and Cancel then gives the stage its video back.

Nothing about it reaches a log but the id's first eight characters: `outputs: … deleted from disk`
in the page journal, `output … deleted from disk.` in Forge's console.

## Queue Send History

Every request **confirmed started or queued** from this tab is a record: when, on which
model, how many tasks, the prompt *if you typed one here* (an inherited prompt is recorded
as *Use WanGP*, never as WanGP's text) with the written prompt beside it when the press was
enhanced (*Load* puts the typed one back, so a new press writes it again), and each slot as
Use WanGP, the picture, or *ignored*. The last 200 are kept. **Load** puts a recipe back into the composer — a slot
whose picture is gone becomes Use WanGP and says so — and queues nothing. **Delete**
removes the record and touches no file. Nothing that was refused or unconfirmed is
recorded, and a request from another extension is in the Queue but never in this history.

## Working with Mini Paint

* The Canvas's **Menu → Send to** now lists **Clipboard**: the flattened picture goes into
  the folder as a PNG named after the document (`minipaint.png` when it has no name), the
  status line says as what, and the Canvas keeps its document. It does not switch tabs.
* **Send selected to › Mini Paint** hands the picture to the Canvas through the Canvas's
  own receive chain (Layer 1 over a Background, one Undo away) and switches to it.
* With **Intercept Options** on Clipboard, the gallery's 🖌️ button imports the original
  output file when Forge proves which file it is (its generation parameters survive) and
  the decoded pixels as a PNG otherwise, and switches to the Clipboard tab. If Clipboard
  cannot take the picture — no folder chosen, a refused file — it goes to the Canvas as
  before, with the reason on the Canvas's status line. On WanGP, the same button opens
  the request popup instead, and the picture never enters the library.

## Send to WanGP from the gallery

With **Menu → Intercept Options › Send to "WanGP"** ticked, the 🖌️ button under a result
opens a compact popup over the gallery instead of leaving the tab, so a run of
generations can be queued without going anywhere: pick the roles, keep or retype the
prompt, press Generate, and the popup is gone before WanGP has answered. Nothing in it
knows a model family; it is told which roles the page's model reads and draws those.

What the popup shows, top to bottom:

* **The picture** — the one the button was under, frozen the moment it was pressed. It
  is a transient: the server holds it under an opaque token in the public API's staging
  folder, it is never written to the storage folder, never indexed, and never appears in
  the grid or in Queue Send History. A second press freezes a second copy under a new
  token even while the first popup is open (the popup moves to the new picture and keeps
  what you typed); Cancel and Escape release the token at once; a token nobody used is
  swept with the rest of the staging folder after thirty minutes.
* **The prompt** — the composer's own: the popup opens with what the Clipboard tab's
  prompt box holds, and what you write is what the composer holds afterwards, whether or
  not you generate. It is shown, not typed in: a tap on it (or Enter) opens the **prompt
  editor** (below).
* **Enhance** — the same switch as the composer's *Enhanced prompts*, saved the same way.
  The writer gets the system prompt override saved in the tab; the default is used only
  when no override is saved.
* **Roles** — where the picture goes in the request: *First frame*, *Last frame*,
  *Reference*, several at once. Only the roles the page's current model reads are offered
  (from the page's live inputs, or the enhancer's mapping for the model when the page has
  not said) - and never *Reference* for LTX 2.3 or 2.5 Distilled - and one is ticked by default. What was ticked is checked again at Generate,
  so a request whose picture has nowhere left to go is refused
  (`INTERCEPT_NO_IMAGE_ROLE`) rather than sent without it.
* **Inherit Clipboard inputs** — off by default. On, the composer's own cards fill every
  role the popup does not override; off, only the roles ticked here go with the request.
  The last choice is remembered. It was on by default until 2026-11-23, when a picture sent
  from the Txt2Img gallery as the reference alone reached WanGP with the composer's first
  frame beside it ("make sure that my options are respected and first image is not passed if
  I only want to pass a reference"); a choice stored before then is read as off, once, since
  every Generate had stored the default as if it were chosen. Only a press that says Inherit
  is on brings anything of the Clipboard's along - one that does not say inherits nothing.
* **The WanGP dot** — not running, idle, generating (the request joins WanGP's queue) or
  running when the page has not yet said which. Generate follows the composer's own
  *Add to Queue* rule, so it is a button exactly when a press there would be and greyed
  with the reason otherwise; a refused press stores nothing.
* **Cancel**, **Auto** and **Generate**. Escape cancels; Ctrl+Enter generates. **Auto** is
  the same press as Generate: the picture in the roles ticked in the popup, one or several,
  with the prompt, Enhance and Inherit as they stand, and a tick asked for when none is. Its
  tooltip names the ticked roles; it is a button exactly when Generate is. Until 2026-11-23 it
  sent the picture in the roles **Auto Options** names (the toolbar Auto's setting) in place of
  the ticks, so a picture ticked as the reference alone went as the first frame too; at the
  user's word ("when I choose auto and I select only one of the options or multiple of the
  options, it should just respect whatever I selected within that pop-up") Auto Options are the
  toolbar Auto's alone.

**The prompt editor** (2026-11-23: "a new pop over for editing the prompt in the send to
wan2gp pop up ... I should be able to [roll] an enhance right there and see the results, and
also edit the system prompt used for enhancing using that pop over stacked"). The pop-over
every large editor shares - ModelSwitchRefiner's since 2026-11-24 (`mcSheet.prompt`, its
`javascript/mc_sheet.js`), with this popup's Enhance handed to it as callbacks - over 90% of
the window, the page and the popup dimmed round it, the cursor at the end
of the text - inside the tap, so a phone raises its keyboard - and sized to what the keyboard
leaves of the screen. **Done**, Escape, ✕ and a tap on the dimmed edge keep what is in the
box; **Cancel** puts it back. Ctrl+Enter is Done, never Forge's Generate behind it.

* **Enhance** runs the enhancement Generate would make with Enhance on - the same request (the
  picture in the roles ticked, the composer's cards only with Inherit), the same writer for the
  model the readiness check names, the same instructions - there and then, without storing a
  job (`enhance_plan` says beforehand what it will be, under the box; `enhance_start`,
  `enhance_status`, `enhance_cancel`). The editor reads where it is a second at a time while it
  runs and stops asking the moment it is written or the editor closes; closing it while the
  writer works stops the writer. What it wrote is shown beside your words (under them on a
  narrow screen): **Use this** puts it in the box, **Roll again** asks once more from the same
  words, **Back to what I typed** undoes Use this, **Dismiss** puts the result away.
* **System prompt** opens ModelSwitchRefiner's system prompt editor over the prompt editor - a
  little smaller, so the editor shows round it - on the set this press's enhancement runs
  under, with the Enhance switch at its top as in the Clipboard tab's; Escape closes the top
  one only.
* **A prompt the enhancer wrote and you took goes as it is.** The popup marks it (an accent
  line), says so beside Enhance, and Generate sends it with `prewritten`: never enhanced a
  second time whatever the switch says, the switch left where you put it, and the words you
  typed are what the composer's History keeps. Its history entry says so, and Load brings it
  back the same way.

**Without ModelSwitchRefiner** there is no pop-over - every large editor is its - and no
Enhance either, which is its writers': a tap on the popup's prompt puts a box in its place to
type into (`typeInPlace`), and the prompt is shown again as typed when the box lets go of the
keyboard. The gear on txt2img's and img2img's prompt boxes that opened the same editor until
2026-11-24 is ModelSwitchRefiner's now, beside the rest of its prompt tooling there.

**Blocked when the Clipboard is.** The popup asks the same readiness question as the composer
(WanGP running, its bridge answering, the page on MiniMax H3 FL2VA, Ref2VA, LTX 2.3
Distilled or LTX 2.5 Distilled, defined and downloaded). Until it is ready the popup shows one quiet line with the
reason and **Check again**, and nothing to send with - no prompt, Enhance, roles, Inherit,
History or Generate; Cancel still lets the frozen picture go, and Ctrl+Enter only asks again.
A Generate refused for the same reason redraws the popup that way from the refusal itself.

Generate (and Auto) builds the request through the composer's own path (the draft, the public
request, the outbox), so the job appears in **the Queue** like any other press, marked
*from the gallery*, runs on whichever executor the setting names, is enhanced when
asked, and is confirmed, refused or unconfirmed by the same rules. The popup closes the
moment the outbox has taken the job; the toast and the Queue say the rest.

**History** — the popup's own list, apart from Queue Send History: the recipes sent from
the gallery (prompt, roles, inherit, enhance and a small preview), newest first with the
pinned ones on top. *Load* fills the popup from an entry, reconciling its roles against
what the current model reads and naming the ones it dropped; *Pin* keeps an entry past
the cap; *Delete* removes it. Unpinned entries are capped at 100 and the oldest leave
first; pinned ones stay (up to 500). A Generate's typed prompt also goes to the top of the
composer's own **History** (the last ten prompts sent from the Clipboard, above), marked
*from the gallery*, because the prompt is the composer's.

**No Gradio event in the chain.** While the setting is WanGP the page takes the 🖌️ button
over, the way the Clipboard tab's own sends work: the press is stopped before Forge's
framework handler sees it, the picture the gallery is showing is fetched from the host
(its original file, metadata and all) and frozen over the public API's staging route, and
the popup opens on that token. Nothing waits on the framework's queue, and nothing depends
on how Forge's gallery helper shapes its answer, which is what silently stopped the first
version of this on Forge Neo. The server-side receive for WanGP remains as the fallback
for a page whose Clipboard bundle is not attached. Mini Paint and Clipboard keep the
framework path (the Canvas's document lives on the server, and the library import is that
path's own job), with the page finishing a Clipboard send itself when the queue is cut, as
before. Everything the popup asks the server is a bounded plain request that comes back or
times out, and it holds no stream open, so on a Forge served over HTTP/1.1 the
six-connection budget (`CLAUDE.md`) is untouched, and over HTTP/2 (the auto-TLS extension)
there is nothing to count.

## When the page loses its connection

Sending a picture out used to be two halves: a hidden textbox written by
script, and a Gradio event carrying it over the queue. The first half always
worked; the second could stop delivering - a connection that dropped and did
not come back, a session the server has forgotten - and then the menu item did
nothing at all. No picture, no error, no status. Everything else the tab does
for a running job kept working through exactly that failure, because the
queue, the imports and the thumbnails all ride ordinary HTTP. Only the actions were tied to Gradio.

They are not any more:

* **The page places the picture itself, first.** The send used to be handed
  to Gradio, with the direct route kept back as a fallback the page tried
  after twelve seconds of silence. On a phone that is the wrong way round:
  the logs from one are full of *"the page went to the background"* and
  *"back on screen after 2386s"*, and Gradio's event stream does not survive
  being backgrounded - so the queue there is not an occasional casualty, it
  is down more often than not, and every send was paying twelve seconds to
  rediscover that. The picture now goes over the route and the page's own
  DOM straight away, which takes about as long as one request.

* The queued event still goes, marked as already delivered, so the server
  records the send - the status line, the history, the log - without writing
  the destination a second time. Nothing waits on it.

* Every send is acknowledged. The server echoes back the stamp the browser put
  on its own request, so the page can tell "refused" from "never heard" -
  which it could not before, and which is why the failure was so hard to
  place. That receipt is now diagnostic rather than something the user waits
  on: when it does not arrive, the page says the composer's live channel is
  down, and names which parts of the tab that leaves stale.

* The delivery goes over `POST /minipaint-clipboard/send`, and **every
  destination finishes**.
  **img2img** and **Inpaint** are delivered by writing the host canvas's
  hidden textbox. **Extras** and the two **ImageStitch** galleries hold their
  value in the component, which the server fills by returning a new value -
  a Gradio event, and so the queue - so the browser hands the component its
  file instead, over the upload route. The toast says the page had lost its
  connection, so a picture arriving the long way round is not a mystery.

* The picture being sent is held for the whole round trip. The fallback runs
  twelve seconds after the menu was pressed, and it used to look the
  selection up again when it got there - so a render landing in between left
  it with nothing to send, and it returned without a word.

* A render cannot take the selection away. A selection is made in the browser
  and reaches the server as a Gradio event, so while the queue is not
  delivering, every render carries back a server that still believes nothing
  is selected. Adopting that answer is how a Send menu came to have every
  destination greyed out with a picture plainly selected on the grid. The
  page keeps its own selection now, and gives it up only when the grid is
  listing pictures and the selected one is not among them.

* The line offers to **check again**, never to reload. It offered a reload
  once, and on a Forge behind its own TLS front end reloading took the whole
  WebUI page with it - the session gone, for a line that is only ever
  advisory. Checking asks the server for the library over HTTP and presses
  Refresh, and clears the line if either answers.

* The first send to go unanswered says so and leaves a line standing. It no
  longer says *"This page has lost its live connection to Forge"*, which was
  raised whenever a framework's event stream sulked - constantly, on a
  machine where Forge is running, and meaning almost nothing. There are two
  sentences now and no third: **Forge is not answering**, raised only when an
  HTTP request to this extension's own routes actually fails; and **the
  composer's live channel to Forge is down on this page**, which says that
  browsing, paging, sorting, selecting, sending and the queue list all still
  work - they do not use it - and names the parts that will not update until
  it comes back. Sends after an unanswered one stop waiting twelve seconds
  for an answer that is not coming: they try the direct route after two and a
  half. The first acknowledgement to arrive clears both.

* **A destination never has to be opened first, and a verified send opens it.**
  The picture goes into the destination's own component while its tab is
  hidden - hidden is not absent - the transfer is checked to have actually
  landed, and only then is that tab shown. That is how Forge's own result
  buttons behave. A send that fails leaves you in Clipboard with the reason;
  a picture proved to have landed in a tab that would not open says
  *"Sent x.png to img2img, but could not open that tab."* and is **never sent
  again**, because sending it twice is one picture too many in a gallery that
  appends. Mini Paint keeps the same contract although its delivery is still
  a Gradio event: it does not have to be visited first, a receive that landed
  shows it, and one that did not leaves you here.

* A picture handed **in** from another tab arrives too. The button under a
  txt2img, img2img or Extras result picks its picture in the browser and
  hands it to the server as a Gradio event, so it stopped for the same
  reason sending out did. The page now watches for it to arrive - the tab
  switch at the end of the receive is the acknowledgement - and puts it in
  the library itself when it does not, by fetching the file the host is
  already serving and posting it to the import route. That keeps the
  metadata Forge wrote into a generated PNG, which a re-encode of what is on
  screen would lose. Only with Intercept Options on Clipboard: on Mini Paint
  the picture was going to the Canvas, whose document lives on the server,
  and the page says so rather than putting it somewhere else; on WanGP the
  press never went through the framework in the first place (see *Send to
  WanGP from the gallery*).

Reloading the page still makes sending quick again, and the Reconnect button
is there to do it. The difference is that sending works either way.

### Writing one of the host's inputs

Most of what this tab asks the server to do crosses the same way: the browser
writes a hidden Gradio textbox and the event bound to it fires. That write
goes through the input's own prototype setter, never `element.value = ...`.

The difference is not cosmetic. Gradio's inputs are owned by its framework,
and a framework keeps its own record of what an input holds; an assignment
writes the DOM and leaves that record untouched, so the framework can compare
the two, see no change, and send nothing. The write succeeds and the event
never happens - and from the page's side there is nothing to report, because
the write worked.

**None of that was the fault, and here is what was.** Five builds went on
sending, and the page's own report named the cause in one line the first time
it was asked:

```
request box: 1 element(s), 1 component(s), wired for input
             but naming 1 component(s) NOT ON THIS PAGE,
             which is an event the host cannot run
```

The send event named, among its outputs, a component that no page contained.
Gradio does not complain about that - it simply never runs the event. No
error, no failed request, no console line: the control is there, the write
lands, and nothing answers, on every build, for ever, while every other event
on the same tab works.

Where the component came from: destinations belong to other tabs and are
remembered as the host builds its UI, and the hook that remembers one fires
when a component is CREATED. Creating is not placing. Gradio has
``render=False``, a scratch context is a normal thing to build in, and a
script can build a component for one tab and place only the copy it made for
another. ``host.destinations`` now asks Gradio's own ``is_rendered`` and
drops anything that was never put anywhere.

And the severity was not the missing destination. Every send named every
backend destination in its outputs, so one component nobody rendered stopped
sending to *all* of them - including img2img, a canvas plainly on the page,
which the browser was writing perfectly well on its own. So ``send`` names
nothing but this tab's own boxes now and can always run, and the outputs that
carry that risk moved to ``send_backend``, pressed only when the page has
just found out it cannot place the picture itself. A destination that is not
on the page costs that destination.

A send also writes the box *and* presses a hidden button
(`minipaint_clipboard_send_press`), and posts the request to the tab's own
HTTP route. That was built for a different theory of the fault and is kept,
because none of the three costs anything and no two of them fail together:
the box is the request, the press only says "read it", and the route is where
the request waits when the framework is holding a stale value for that box.
`ClipboardTab.send` remembers the requests it has answered, so whichever
arrives first delivers the picture and any later arrival gets the same
receipt. Remembering more than the last one is deliberate: a press carries
whatever value the framework holds for the box, which on an unlucky page may
be a request from several sends ago - and re-delivering *that* would put a
picture the user has moved on from into their canvas.

The suite checks each against the failure it is for: a destination built but
never rendered must not be offered and must not break the other destinations,
and the send must still arrive with the page made deaf to the write.

### The toolbar's Paste, Delete and Refresh

**Refresh** reads the grid, the composer's cards and the list of jobs again.
Nothing is pushed to this tab, so this is how to see what other pages and
finished jobs did while it was open.

Paste and Delete sit beside the menu button, one press each, because this tab is used as a
clipboard: a picture arrives from somewhere else, gets used, and goes, over
and over. Both actions are also in the menu, which is where they are
discovered; these are for doing them forty times without a flyout in between.

**Paste** reads the system clipboard and imports what is in it. There is no
server half at all — reading the clipboard needs the browser's permission —
so it calls the same `pasteFromClipboard()` the menu item calls, including its
fallback to the paste panel when a browser refuses.

**Delete removes the selected picture immediately.** No confirmation, no
second press, and the store unlinks the file rather than moving it anywhere:
it is gone. That is deliberate — a clipboard is a place things are meant to
leave quickly — and the confirmation panel is still on the menu for anyone who
wants to be asked.

The guard moves from after the press to before it: the button is **disabled
while nothing is selected**, which is the only thing standing between a
toolbar button and a file that is not coming back. The status line says which
picture went.

Both icons are an SVG mask filled with the button's own text colour, the same
technique the Canvas's tool icons use, so they follow the host theme instead
of being a light-mode glyph on somebody's dark one.

### When something crosses to the server and nothing happens

Three different faults look identical from inside the page: the event never
fired, it fired and the request failed, or it fired and the answer never came
back. Nothing in any log separated them, which is how four builds went on
guessing. The page now collects the three facts that do, and writes them into
`logs/wangp-log.txt` when a send goes unanswered and when **Check again** on
the connection line comes back empty:

* **what the page holds** - whether the request box took the write, and
  whether the receipt box is empty or holds some *other* send's stamp. An
  older stamp means the press arrived carrying a value the framework never
  updated, which is a different fault from the press not arriving at all.
* **what left the browser** - every call the host's own framework put on the
  wire in that window, from `PerformanceObserver`, which is read-only and
  cannot become the fault it is diagnosing. "No request left this browser"
  means the event never fired and there is nothing to look for server-side.
* **where the host told the page to call it** - Gradio's frontend does not use
  relative URLs; it reads an absolute root out of the config the server
  inlined. A Forge behind anything that terminates TLS - a front end, a
  tunnel, a browser extension that upgrades the address bar - can serve a
  page over `https` whose config says `http`, and the browser then blocks
  every framework call as mixed content while everything this extension does
  over a relative URL keeps working perfectly. That is reported, not
  repaired: the fix is to tell Forge it is behind TLS (an `x-forwarded-proto`
  header from whatever terminates it, or `--subpath`/`root_path`), and an
  extension that quietly rewrote the host's own config would be one upgrade
  away from breaking an install that was fine.

### How a picture is actually put into a destination

Both directions go through the transfer library the legacy editor has always
used (`miniPaint/src/js/libs/webui-host.js`), served to the page rather than
copied, so there is one implementation of "put this picture there" and not
two that drift.

It does what writing a value cannot: it classifies a destination by what is
inside it rather than assuming; primes a ForgeCanvas so its first re-encode
has a frame to draw; clears a scribble that would otherwise be sent along
with a new picture of the same size; writes through the native value setter,
which is what a framework listens to; clears a Gradio image before handing
its upload input a file, because a component that already holds a picture
has no upload input to hand it to; and then reads back what the WebUI will
actually submit, compares it with what was sent, and tries again when they
differ.

A send to img2img or Inpaint also settles the img2img sub-tab, because
img2img generates from the slot its own hidden mode value names and that
value only moves on a server round trip - the "my image is right there and
it was ignored" case.

## Where things live

| what | where |
| --- | --- |
| the folder, the intercept destination, the sort, the outputs folder, the archives (id, path, name each) and which one is shown, Auto's roles (and `thumbnail`, which only a page from before the per-row slider still writes) | `<Forge data_path>/a1111-mini-paint-NEO/clipboard.json` |
| the index: id, filename, size, dimensions, digest, source per file | `…/clipboard-index.json` (rebuilt from the folder on Refresh) |
| the composer's draft | `…/clipboard-draft.json` |
| the queue outbox: every press as a job, with its request, its state, its enhancement and its place in WanGP | `…/clipboard-outbox.json` (schema 3; a finished job kept two minutes, a failure until it is dismissed, the list capped) |
| the enhanced-prompts switch and the system prompt overrides | `…/clipboard-enhance.json` |
| Queue Send History | `…/clipboard-history.json` |
| History: the last ten prompts sent from here, as typed, with when, the model and whether it was enhanced | `…/clipboard-prompts.json` (ten; the same words sent again move up) |
| the Send to WanGP popup's own history: prompt, roles, inherit, enhance, a small preview per recipe | `…/clipboard-intercept-history.json` (100 unpinned, pinned kept) |
| View Outputs: which files WanGP made for which request, where each one is, and that request's recipe for Load (the typed and the written prompt, library picture ids, the model) | `…/clipboard-outputs.json` (paths only; the videos are never moved or copied, and deleted only by the player's Delete from disk, after its dialog) |
| the pictures | the storage folder you chose, and only there; an archive's stay in the archive, which is never written to |
| thumbnails | in memory, and on disk in `…/clipboard-thumbnails/` (64 MiB, least recently used out) - never in the storage folder |
| an archive's thumbnails | in memory, and on disk in `…/clipboard-archive-thumbnails/` (1 GiB, least recently used out) - never in the archive |
| View Outputs' posters - each video's first frame | in memory, and on disk in `…/clipboard-output-first-frames/` (512 MiB, least recently used out; each named by the output's id, the file's time and size, the side and the clip's length) - never in WanGP's folder |
| View Outputs' view, order, videos per row and fit | the browser (`localStorage`, `minipaint-outputs:v1`); the shuffle's number per browser tab (`sessionStorage`, `minipaint-outputs:shuffle`) - nothing about an order is kept on the host |
| images staged through the public API | `…/runtime/staging/<32 hex>.png`, swept after 30 minutes |
| a gallery picture frozen for the popup | the same staging folder and sweep; released by Cancel, or when a server-run job has adopted it |
| images prepared for one queue request | `…/runtime/handoff/<32 hex>.png`, released when the request ends |
| every step, scrubbed | `extensions/a1111-mini-paint-NEO/logs/wangp-log.txt` (`clipboard`, `outbox`, `enhance`, `interop`, `browser` and `wangp` columns) |

A document that will not parse is moved aside as `<name>.broken-<stamp>.json` and started
afresh, and the console says so; nothing is ever half-written (every write is atomic).

## What is deliberately not stored or logged

* No **path** leaves the server: the browser, the public API and the wire protocol see ids.
* No **prompt text** is logged, anywhere, by any side — the journal says `overrides prompt`,
  never what it was. WanGP's own prompt is never copied into a Clipboard file.
* No **filename** is logged; the journal names an asset by the first eight characters of
  its id, a job by the first eight of its.
* The **request id**, the staged **tokens**, the handoff ids and the outbox **lease tokens**
  are in no config file and never shown to a page other than the one they were issued to.
* The **draft** and the **history** hold a prompt only when you typed one into the tab. The
  **outbox** holds the prompt of a job because the job is a snapshot of the composer at
  press time and must survive the composer changing afterwards; it is shown in the Queue,
  on your own screen, and nowhere else. A **written prompt** joins it there once the
  writer is done, and the history keeps it beside the typed one.
* A **system prompt override** is in `clipboard-enhance.json` and nowhere else; the journal
  says an override was applied or went with a request, never its text. What the writer
  itself keeps (its *Saved prompts*) is that extension's own, filed exactly as a run from
  its panel would be, under the origin `minipaint-clipboard`.
* An **output's path** is in `clipboard-outputs.json` and is resolved on the server alone.
  The gallery is given an opaque id, a filename, a size and a time; the console and the log
  get a count and never a name, which is the same rule the WanGP log is scrubbed under. The
  shared event stream carries neither.

## Reading a failure code

The codes and their sentences are in `minipaint_neo/wangp/errors.py`, beside the WanGP
tab's own; the tab, the toast and the log say the same thing about the same failure.

| code | what it means |
| --- | --- |
| `WANGP_NOT_RUNNING` | the WanGP this extension manages is not serving. The button is off; a press is refused and nothing is stored. Open the WanGP tab and let it start. |
| `CLIPBOARD_NOT_CONFIGURED` | no storage folder yet. Menu → Choose storage folder. |
| `CLIPBOARD_ASSET_UNKNOWN` | that id is not in the index — the file left the folder. Refresh. |
| `CLIPBOARD_ASSET_OUTSIDE_ROOT` | the indexed entry no longer resolves inside the folder (a symlink, a move). Not used. |
| `ARCHIVE_UNKNOWN` | that archive is no longer in the list. Menu → Archives. |
| `ARCHIVE_UNREADABLE` | the archive's folder is not there, or cannot be listed, on the Forge host right now. |
| `ARCHIVE_FILE_UNKNOWN` | that picture is no longer in the archive. Refresh. |
| `ARCHIVE_FILE_OUTSIDE` | the reference names something that is not a picture file directly inside the archive (a separator, a link, a dot file, another kind of file). Not used. |
| `ARCHIVE_READ_ONLY` | Rename or Delete was asked of an archive picture. Archives are never written to. |
| `OUTPUT_IN_USE` | View Outputs' Delete from disk of a file another program still has open - WanGP writing it, a player reading it. Windows cannot remove such a file; nothing was deleted. Asked once more by itself a moment later; try again after that. |
| `OUTPUT_NOT_DELETABLE` | Delete from disk of a file that is not a video or a picture of the outputs, or that the system would not remove for another reason (the reason's type is in Forge's console). Nothing was deleted. |
| `OUTPUT_POSTER_UNREADABLE` | none of the server's readers (PyAV, then ffmpeg, then OpenCV) read a frame from that output - WanGP may still be writing it. Its tile is marked; once the file changes it is asked for again. |
| `OUTPUT_POSTER_UNAVAILABLE` | this Forge has no way to read a video's first frame - no PyAV, no ffmpeg (WanGP's, Forge's or on the PATH) and no OpenCV - so the gallery's tiles are marked; no video is ever sent to the browser instead. |
| `INTERCEPT_IMAGE_EXPIRED` | the picture the popup froze is no longer there - cancelled, swept, or already taken by a server-run job. Press the gallery button again; nothing was queued. |
| `INTERCEPT_NO_IMAGE_ROLE` | the WanGP page's current model reads no role the picture could fill, so the request was refused rather than sent without it. |
| `REQUEST_INVALID` | the request is not one the API carries: a bad id, a wrong kind, a start mode that is not `auto` or `never`, an unreadable shape. |
| `PROMPT_TOO_LONG` | over 12000 characters after cleaning - a typed prompt, or a written one. |
| `IMAGE_STAGE_INVALID` / `IMAGE_STAGE_EXPIRED` | the bytes were not a PNG/JPEG/WebP within the ceilings, or the staged file was swept. |
| `IFRAME_NOT_READY` | no live WanGP page in this Forge tab. The job waits; open the WanGP tab and choose a model. |
| `BRIDGE_COMPONENT_INCOMPATIBLE` | the bridge inside this WanGP build lacks one of the six queue components; image send still works, the queue does not. |
| `QUEUE_BUSY` | the previous request from this page is still being confirmed, or the outbox holds as many waiting jobs as it will take. |
| `QUEUE_JOB_PENDING` | an `enqueue()` wait ran out while its job was still waiting its turn; the job id is in the answer and the job is still in the Queue. |
| `QUEUE_JOB_UNKNOWN` | that job is no longer in the outbox (pruned, or never there). |
| `REQUEST_ID_CONFLICT` | a request id was reused for a different payload. Mint a new id. |
| `QUEUE_REQUEST_REFUSED` | the bridge did not take the request; the code it named is in the log. |
| `WANGP_VALIDATION_REFUSED` | WanGP's own validation declined it; the WanGP page has the detail. |
| `ADMISSION_UNCONFIRMED` | no task carrying the request appeared within the wait and WanGP recorded no error. It may still be queued: look at WanGP's queue before *Retry anyway*. |
| `WANGP_RESTARTED` | WanGP restarted while the job was on its way; it is unconfirmed for the same reason. |
| `BRIDGE_SESSION_MISMATCH` | the request was prepared for another WanGP page. |
| `MODEL_CHANGED` | the request was composed - its prompt written - for a model the WanGP page has since left. Retry writes it again for the model the page is on. |
| `ENHANCE_UNAVAILABLE` | ModelSwitchRefiner is not installed here, or its LLM Studio is switched off or has no model set up. The press is refused and nothing stored. |
| `ENHANCE_MODEL_UNSUPPORTED` | the WanGP page is not on a MiniMax H3 model. Load FL2VA or Ref2VA there, or switch enhancement off. |
| `ENHANCE_PROMPT_REQUIRED` | enhancement needs a prompt typed here; the page's own prompt is not read. |
| `ENHANCE_NO_VISION` | a picture was to be described and the language model running cannot see. |
| `ENHANCE_IMAGE_UNREADABLE` | a picture could not be read for the writer. |
| `ENHANCE_QUEUE_FULL` | LLM Studio's own line is full (32). Try again in a moment. |
| `ENHANCE_SYSTEM_PROMPT_EMPTY` | a blank override; Restore default instead. |
| `ENHANCE_REFUSED` / `ENHANCE_FAILED` / `ENHANCE_CANCELLED` / `ENHANCE_LOST` | the writer refused the request, its run failed, it was cancelled (here, or in LLM Studio's panel), or its record was forgotten before the prompt was collected. Retry starts from the typed prompt. |

## Theming

`style.css` scopes every Clipboard rule to `#minipaint_clipboard_root` and decides layout
and sizes only. Colours come from Gradio's theme variables — `--body-text-color`,
`--background-fill-primary`, `--block-background-fill`, `--border-color-primary`,
`--color-accent`, `--error-text-color` and their kin — with neutral, translucent fallbacks
for a theme that lacks one; `tests/test_clipboard_ui.py` refuses a white, a `#fff`, a
black or a fixed background in that block, the queue list included. The grid's size is two
CSS variables the browser sets from the slider and the grid's width (`--minipaint-clip-cols`
and `--minipaint-clip-thumb`). On a narrow tab the two columns stack.

The grid's *geometry* has a second author. Every tile is a `<button>`, and a theme is free
to say `!important` about every button on the page — the Lobe theme's
`button { min-width: fit-content !important }` once made each tile as wide as its own
caption and ran it out of its cell. So the browser script that builds the grid also writes
each geometric declaration — the tracks, the tile's box, the square, the picture's fit, the
caption's one line — inline on the element and marked `!important`, which no stylesheet on
the page can override. `style.css` keeps the readable copy of the same rules and every
colour; the browser suite puts that theme's rule on its page and measures every tile
against its cell. If a tile is ever not its cell again, the journal line `clipboard: grid: …`
names the size it is, the size it should be, and the declaration that won.

## The public API for other extensions

`window.minipaintInterop` is on every Forge page once the extension has loaded. It is
versioned, contract `minipaint.wangp.queue/v1`, and it is the only way into the queue —
the Clipboard tab uses it too, and its presses and a caller's requests share one line.

```js
const api = window.minipaintInterop;              // { version: 1, contract, wangp: {...}, message(code) }

const caps = await api.wangp.capabilities();      // advisory: { ok, ready, queue, start, track, generation_running, model, inputs: { start, end, references } }
const llm = await api.wangp.enhance();            // { ok, enabled, capabilities: { available, vision, model, reason }, variants, slots, overrides }

const staged = await api.wangp.stageImage(blob);  // a Blob, File, ArrayBuffer, canvas or data: URL
// -> { ok: true, image: { kind: "staged", id: "<32 hex>" }, width, height }  (the bytes never cross postMessage)

const result = await api.wangp.enqueue({
    prompt: "a lighthouse at dusk",               // omit, null or "" -> the page's own prompt
    images: {
        start: staged.image,                      // { kind: "staged", id } or { kind: "clipboard_asset", id }
        references: [staged.image]                // up to 16; omit -> the page's own
        // end omitted -> the page's own
    },
    start: "auto"                                 // the default: start WanGP if idle, join it if not; "never" stages only
}, { enhance: true });                            // write the prompt with MiniMax H3 first (omit: the tab's switch decides); the page's model travels with it
// -> { ok: true,  status: "started" | "queued", request_id, job_id, tasks_added, queue_depth, route, model, applied, inherited, ignored, enhanced, wangp }
// -> { ok: false, status: "refused" | "unconfirmed" | "pending", request_id, job_id, code, message }

const ticket = await api.wangp.enqueue(request, { wait: false });   // -> { ok: false, status: "pending", job_id, code: "QUEUE_JOB_PENDING" } at once
const all = await api.wangp.jobs();                                // { ok, running, jobs: [...] }  each job: state, enhance {state, stage, ...}, wangp {state, position}
await api.wangp.cancel(jobId); await api.wangp.retry(jobId); await api.wangp.adopt(jobId);
await api.wangp.cancelAll();                                       // every waiting job, from every page -> { ok, cancelled, enhancing, in_flight, jobs }
api.wangp.pump();                                                  // run this page's waiting jobs now (idempotent)
document.addEventListener("minipaint:outbox", e => e.detail);      // { kind: submitted|sending|done|changed|stopped|waiting|tracked, job, page }
```

What the contract promises:

* **Sparse.** Omitted, `null` and empty mean *inherit*. Only `prompt`, `images.start`,
  `images.end`, `images.references` and `start` exist; anything else is `REQUEST_INVALID`.
* **Ids, never paths.** A handle is a kind and a 32-lowercase-hex id; `stageImage` is how
  bytes become one. `GET /minipaint-interop/contract` says the version, the ceilings, the
  kinds, the start modes and where the outbox is.
* **One line, server-owned.** `enqueue()` submits a job; the server hands each job to WanGP's
  own queue as soon as it is ready, across every page in submission order (behind a bridge
  older than 1.19.0, one job at a time, the next once the one ahead has finished); this page
  runs only its own jobs, against the WanGP page in this document. `enqueue()` resolves when the job has ended, or after `timeoutMs`
  (five minutes by default) with `pending` and the job id; `{wait: false}` returns the job
  id at once.
* **Idempotent by id.** Pass your own `request_id` (32 lowercase hex) to make a retry safe;
  omit it and one is minted. The same id with another payload — a different start mode
  included — is `REQUEST_ID_CONFLICT`.
* **Honest answers.** `started` and `queued` only on WanGP's own evidence, `refused` only
  on WanGP's correlated refusal or the bridge's own, `unconfirmed` otherwise; never a retry
  the machine decided on.
* **Refused when WanGP is not running.** `WANGP_NOT_RUNNING`, and nothing stored.
* **Enhanced on request, refused when it cannot be.** `{ enhance: true }` is refused - and
  nothing stored - with `ENHANCE_UNAVAILABLE`, `ENHANCE_MODEL_UNSUPPORTED`,
  `ENHANCE_PROMPT_REQUIRED` or `ENHANCE_NO_VISION` rather than queued as typed. A job
  composed for one model insists on it (`MODEL_CHANGED` otherwise).
* **Tracked by the page that queued it.** After `queued` or `started`, this page asks the
  bridge where the task is every few seconds until it has left WanGP's queue; `jobs()`
  shows it under `wangp`, and a `tracked` event fires on each move.
* **Not a generation API.** No abort, no progress bar, no model or setting; a request
  starts a run only when WanGP is idle and only through WanGP's own generate trigger.

The routes behind it (`/minipaint-interop/stage`, `/prepare`, `/release`, `/contract`,
`/enhance`, `/minipaint-interop/outbox` and its `/submit`, `/claim`, `/report`, `/cancel`,
`/cancel_all`, `/retry`, `/adopt`, `/track`, `/minipaint-clipboard/image/…`,
`/minipaint-clipboard/import`) sit behind the same sign-in gate as the WanGP proxy: when
Forge has a login, a request without it is refused.

From Python, the same halves are `minipaint_neo.interop.stage_image(pil)`,
`stage_bytes(data, content_type)`, `normalize_public_request(raw)`, `prepare(request)` and
`release(ids)`; the outbox is `minipaint_neo.clipboard.outbox` (`submit`, `claim`, `report`,
`track`, `cancel`, `cancel_all`, `retry`, `adopt`, `jobs`); the enhancer is
`minipaint_neo.clipboard.enhance` (`enabled`, `set_enabled`, `capabilities`,
`variant_for_model`, `plan`, `override`, `set_override`, `clear_override`); the Clipboard
library is `minipaint_neo.clipboard.store.store()`.

## Known limits

* **Not yet proven on real hardware.** Like the WanGP tab, the queue was written against
  Wan2GP's source (commit `362c346`: `add_to_queue_trigger.change` runs
  `validate_wizard_prompt → save_inputs → process_prompt_and_add_tasks`,
  `generate_trigger.change` runs the same and then `process_tasks`, `save_inputs` copies
  `client_id` into every task, and `is_generation_in_progress()` is the module function
  `process_tasks` raises). The shape of `queue_errors` is read both ways it has been seen
  and is marked `VERIFY ON A REAL INSTALL`; a build with neither shape answers *unconfirmed*
  for a failed validation rather than the wrong thing. `docs/wangp/PHASE0.md` has the checks.
* **One request at a time.** By design: across every page, one job is sent at a time;
  within one WanGP page, one request owns the form until it is confirmed (`QUEUE_BUSY`).
* **A person and the bridge in the same instant.** The bridge decides from WanGP's flag and
  writes the trigger a round trip later; a person pressing Generate inside that window
  could start a second run. The window is small, it is logged, and WanGP's own page-level
  guard covers the page the request ran in. It is not excluded.
* **A page that is gone keeps its jobs.** Jobs run on the page that composed them; a closed
  tab's waiting jobs wait for *Run from this page*, on purpose.
* **The browser's clipboard.** Reading it directly needs a browser that allows the page to;
  the paste panel is the fallback and always works.
* **Gradio's cache is lossy.** A picture written into a WanGP gallery comes back from Gradio
  as a WebP in its cache, so the bridge compares galleries by a coarse signature with a
  tolerance, not by exact pixels; a picture you swapped meanwhile is still recognised as
  yours.
* **Playwright.** The browser smoke test (`tests/browser_smoke.py`) does not yet cover the
  Clipboard tab, the pump or the tracking loop.
* **ModelSwitchRefiner's API is written to its document, not yet run against it.** The
  enhancer follows `docs/21-external-llm-api.md` of that repository (`submit_minimax`,
  `submit_ltx`, `status`, `cancel`, `cancel_all` by origin, `capabilities` and its `kinds`,
  the six system prompts) and is exercised here against a fake shaped like it; the H3 model types it recognises
  (`minimax_h3_fl2va`, `minimax_h3_ref2va`, or a finetune whose architecture names one) are
  the names that extension itself documents. `docs/wangp/PHASE0.md` Part 6 has the checks.
* **Tracking is the page's.** Only the page that queued a job can ask WanGP where its task
  is, because the task lives in that page's WanGP session; reload the page and the job is
  *no longer tracked*, honestly, rather than reported from a session that never saw it.
  WanGP does not say whether a task that left its queue finished or was removed, so
  neither does the card.
* **An enhancement holds the line.** By design: a plain job pressed after an enhanced one
  waits for it, on every page, so that requests reach WanGP in the order pressed.
