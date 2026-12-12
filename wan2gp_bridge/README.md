# wan2gp-minipaint-bridge

The WanGP half of the Mini Paint WanGP integration.

`a1111-mini-paint-NEO` embeds a real WanGP in a Forge tab and adds WanGP
destinations to Mini Paint's **Send to** menu. Those destinations are not a
list this extension keeps: they are the answer WanGP itself gives, for the
model and the mode the user is actually looking at, in the browser tab they
are actually looking at it in. Something has to be inside WanGP to give that
answer and to put the picture where it belongs. That is this plugin.

It is deliberately small. It adds no generation UI, touches no WanGP
setting, never presses Generate and never aborts a run; the one way it
changes what WanGP does is the last item below, and only when Forge asks.
It answers two questions and performs these actions:

* *what image inputs can this exact page accept right now?*
* *here is one PNG; put it in the start frame / the end frame / the reference
  list, and prove that you did.*
* *add this page to your queue as it is, with this prompt and these pictures
  on top for that one task, start it if nothing is generating, and tell me
  whether you did* (protocols 3 and 4). The overrides go into the form's
  own components as replacements and WanGP's `client_id` is written; then,
  when the request allows starting and Wan2GP's own process-wide flag
  (`is_generation_in_progress()`, read live) says nothing is generating,
  WanGP's `generate_trigger` is written, so WanGP's own generate chain runs
  exactly as its Generate button would run it; otherwise
  `add_to_queue_trigger` is written and the task joins the run. The task is
  looked for by its client id (`started` at the head of a running loop,
  `queued` otherwise, with how many are ahead), and the overrides are put
  back afterwards - each only where the page still holds what the bridge
  wrote. When in doubt - a build that cannot say whether it is generating,
  or lacks the trigger - it never starts.
* *hold WanGP between two tasks until I say, or until I stop asking*
  (bridge 1.12.0, the card lease). **This is the one thing the bridge does
  that makes WanGP wait, and it does it only at Forge's request**, over the
  authenticated control plane: Forge lends the card WanGP runs on to another
  extension in its process for a while - a text-to-speech model on the same
  GPU - and asks the bridge to keep WanGP off it meanwhile. The task that is
  running finishes exactly as it would have; the next one does not start
  until Forge lets go, or until Forge has not renewed the hold for its timer
  (45 seconds from Forge), after which WanGP resumes by itself. While held,
  Forge may also ask for WanGP's weights to be moved off the card - into RAM
  (*soft*), or released outright so the next task reloads them (*hard*).
  `hold.py` is the whole of it.
* *load the settings this video carries into this page* (bridge 1.17.0), for
  the Clipboard tab's View Outputs: Forge names the file in a small note in
  the handoff folder, the browser hands the bridge only the note's id, and
  the bridge proves the note and the file and runs WanGP's own
  `load_settings_from_file` - the model, the prompt, every setting and the
  video's source pictures - writing its answer where WanGP's own *Load
  Settings From Media File* writes it (`refresh_form_trigger`, or
  `model_choice_target` to switch model) and putting the main tabs on the
  generator. Forge saves the page's form first, as that box does.

It also carries a dark stylesheet, because the embedded WanGP is a separate
document and nothing the Forge page wears reaches into it.

## Why it exists at all

The alternative would be for Mini Paint to reach into the WanGP page from the
outside: find the upload widget by its position or its label, drop a file on
it, hope. That breaks the first time WanGP rearranges anything, it cannot tell
an input that is switched on from one that merely exists, and it cannot prove
that what WanGP will generate from is the image that was sent. WanGP has a
supported plugin API, so the compatibility problem lives here, on WanGP's side
of the boundary, where it can be version-gated and fixed in one file.

The one file is `compatibility.py`. It is the only place in the whole
integration that knows a WanGP element id, setting name or flag letter. If a
WanGP release moves an input, that is the file to correct, and nothing in
Forge, in the browser or in Mini Paint changes.

## What it will not do

* It will not run without the Mini Paint integration. WanGP launched by hand
  has no `MINIPAINT_WANGP_INSTANCE_ID` in its environment, and the plugin adds
  nothing to the UI at all.
* It will not accept a file path. The browser sends a 32-character hex id and
  nothing else; the path is built here, from a root the launcher supplied, and
  an id of any other shape is rejected rather than repaired.
* It will not guess. If a WanGP build does not expose an input the bridge
  needs, the handshake says `ready=false` with `BRIDGE_COMPONENT_INCOMPATIBLE`
  and the Send menu offers nothing, rather than sending into something that
  looked about right.
* It will not silently replace your reference images. A reference send reads
  the list, checks the capacity, appends, and verifies the count.
* It will not start a second run, abort one, or watch progress. A request
  starts a generation only through WanGP's own generate trigger and only
  when WanGP's own flag says nothing is generating anywhere; `process_tasks`
  is never called directly, a running WanGP is only ever joined, and a
  request nobody confirmed is reported as *unconfirmed*, never as queued
  and never as refused.
* It will not stop WanGP unasked. What it can do since 1.12.0 is **hold WanGP
  between tasks at Forge's request**: WanGP's own between-task pause flag (the
  one its queue editor uses), re-asserted while held, and - only while no
  generation worker exists - WanGP's own idle claim on its GPU lock, so a run
  started in the WanGP tab waits too. It never suspends a run that is going
  (the claim is never asked for then), never cuts a task off, and lets go by
  itself when Forge stops renewing the hold. A hard flush is refused wherever
  it could leave WanGP waiting for ever for a model it will not reload.
* It will not clear a WanGP field on a caller's behalf. A field the caller
  leaves out is the page's own; a field it supplies overrides the page for
  that one task and is restored.

## Installation

The Mini Paint setup wizard does this for you: step 4 of the WanGP tab's setup
copies this folder into your WanGP installation and checks the version. It
only ever writes inside its own folder.

By hand, if you prefer:

```
cp -r wan2gp_bridge/wan2gp-minipaint-bridge <your WanGP>/plugins/
```

Then restart WanGP. Plugins are loaded once at startup, so copying files over
a running WanGP does not activate them - and updating the bridge while WanGP
is running needs a restart for the same reason.

The installed layout:

```
<WanGP>/plugins/wan2gp-minipaint-bridge/
    __init__.py            what a plugin loader imports
    plugin.py              the hooks, and the single event everything runs on
    compatibility.py       the only file that knows WanGP's internals
    receiver_state.py      normalised live state, and its fingerprint
    receiver_adapters.py   how each input is read, filled and verified
    handoff.py             validating the PNG that Forge left behind an id
    admission.py           one pending queue request per page: confirm, refuse, expire, restore
    control.py             the authenticated loopback control surface Forge talks to
    hold.py                holding WanGP between tasks at Forge's request, resume, flush
    bridge_ui.py           three invisible Gradio components, placed by WanGP's insert_after
    bridge_js.py           the script that runs in the WanGP document
    page_head.py           the frame timer, placed in the page head before Gradio's modules
    protocol.py            the shared vocabulary, copied verbatim
    theme.css              the dark theme
    plugin_info.json       name, version, protocol, compatibility range
```

The three controls - a request box, an acknowledgement box and a trigger
button - are not built by the plugin itself. `setup_ui` runs before WanGP's
Blocks exist, and a Gradio component created outside a Blocks context is on
no page: it has an id, an event can name it, and the page config still does
not contain it, so the browser never finds it and the bridge never answers.
Instead `post_ui_setup` asks WanGP to place them with
`insert_after("image_prompt_type", builder)`; WanGP calls the builder inside
the generator form, and the builder creates the controls and wires their
event there. WanGP builds the form twice (the Media Generator tab and the
hidden Edit tab), so there are two sets on a page, each with its own element
ids and each wired to its own form; the browser script finds them by class
and uses the set whose surroundings are displayed.

`protocol.py` is a byte-for-byte copy of the shared block of
`minipaint_neo/wangp/protocol.py`. It is duplicated rather than imported
because this code runs in WanGP's Python environment and may import nothing
from the extension; `tests/test_wangp_protocol.py` holds the two copies to
each other so they cannot drift.

## Compatibility

`plugin_info.json` declares a Wan2GP version range, but that range is only an
early filter. Real compatibility is functional and is decided at startup: the
bridge asks the plugin API for each component it needs, records which ones it
actually got, and reports the result in its handshake. A build that resolves
everything is ready; a build that does not names what is missing.

The queue operation needs six more of the form's variables - `prompt`,
`wizard_prompt`, `wizard_prompt_activated_var`, `client_id`,
`add_to_queue_trigger` and the page `state` - and the globals
`get_unique_id` and `get_gen_info`. A build that lacks one keeps the image
send exactly as it was; the handshake says `capabilities.queue: false` with
the missing names, and a queue request is refused with
`BRIDGE_COMPONENT_INCOMPATIBLE`. Starting a run (bridge 1.3.0, protocol 4)
needs one more variable, `generate_trigger`, and the module function
`is_generation_in_progress`; a build that lacks the trigger says
`capabilities.start: false` and every request is staged rather than
started, and a build whose flag cannot be read answers `start: "unknown"`
the same way. Bridge 1.4.0 (protocol 5) adds `track`: the page that admitted
a request may ask where its task is in WanGP's queue - waiting with a
position, generating at the head of a running loop, finished once a task
this page saw queued is gone, unknown for a request it never admitted - read
from the same `get_gen_info(state)` a confirmation reads and never written.
A request may also name the model it was composed for (`model_type`); a page
on another model refuses it with `MODEL_CHANGED` before anything is written.
The model block gains `architecture`, through `get_base_model_type` when the
definition does not carry one.

The hold (bridge 1.12.0) reads its WanGP internals the way the unattended
path reads the generation service - live, out of `sys.modules`, never
imported - and checks each one before using it: the shared generation
record (without it a hold answers `unsupported`), the pause flag in it, the
running-task marker (newer than the pinned revision; without it the worker's
own "paused" status says when it is between tasks), `try_acquire_GPU_ressources`
and `release_GPU_ressources` in `shared.utils.process_locks` (without them it
holds with the flag alone and says `claim: absent`), and, for a flush, wgp's
`offloadobj`, `enhancer_offloadobj`, `release_model` and
`preload_model_policy`, `model_unload_guard` and WanGP's offload registry.
Hello says the bridge speaks the operations (`capabilities.hold`), so a Forge
talking to an older bridge never sends them.

The settings load (bridge 1.17.0) needs the global `load_settings_from_file`
and two more of the form's variables, `refresh_form_trigger` and
`model_choice_target`; `main_tabs` is used where it is handed over. A build
that lacks one says `capabilities.settings_load: false` and refuses the load
with `BRIDGE_COMPONENT_INCOMPATIBLE`. Its lighter sibling, a file's prompt and
LoRAs alone over the rest of the form (bridge 1.18.0, `only: "prompt_loras"`),
needs the globals `get_settings_from_file`, `get_model_settings` and
`set_model_settings` and the `refresh_form_trigger` variable, uses
`get_default_settings` and `check_loras_exist` where they are handed over, and
says `capabilities.prompt_loras: false` and refuses with the same code where
they are not. The same release keys the form's save on
the page's own model (`get_state_model_type`), because WanGP never writes the
`gen["model_type"]` earlier bridges read and every save they asked for was
`unavailable`; and submits unattended work the way WanGP's own API does
(since Wan2GP `9905f0d`): under `shared.api_webui._INLINE_QUEUE_LOCK`, only
into an empty inline slot (`QUEUE_BUSY` otherwise, before anything is
recorded), admitted with the service's `load_inline_queue`, which joins a
running generation at once; a WanGP without it keeps the queue command.
Bridge 1.19.0 credits a finished unattended task with the files WanGP's
gallery gained while that task ran - from the first look that finds it at the
head of a running loop, and nothing the gallery listed then - rather than with
everything made since it was sent, and says so in its hello
(`capabilities.queue_many`): with it, Forge hands WanGP every Clipboard job the
moment it is ready instead of one at a time, and several of Forge's tasks can
wait in WanGP's queue without taking each other's videos.
Bridge 1.22.0 says how far a running unattended task has got - the step and the
count of them, or the share done, WanGP's status line and the seconds it has run
- on its ledger record (`progress`, and `capabilities.progress` in the hello),
read off WanGP's shared `gen` (`progress_args`, `progress_status`, `status`) as
those keys were remembered from WanGP, not checked against its source: what
they hold when a task starts is the task before's and counts for nothing until
it moves, anything in another shape is no steps, and WanGP's console says once a
task, by key name alone, whether WanGP reported steps (`progress:` lines).
Bridge 1.23.0 composes a job's base from a file WanGP made
(`capabilities.settings_file`): a compose that names a reference handoff
(`settings_ref`, the note View Outputs' Send to WanGP writes, never a path)
reads that file with WanGP's own `get_settings_from_file` twice - first with
nothing merged and no page model to fall back on, which says which model made
the file (one this WanGP does not have reads as none, `MODEL_UNAVAILABLE`), then
over that model's saved defaults - leaves out the pictures the file was given
(WanGP's `ATTACHMENT_KEYS`), and names the LoRAs the model's folder lacks
(`missing_loras`, WanGP's `check_loras_exist` with nothing downloaded; a LoRA
WanGP knows where to fetch is not one). It is for SD-Neo-ModelSwitchRefiner's
`@object.info` (Forge's `macros.snapshot_of_file`), and was read against
Wan2GP's main on 2026-12-11 and run only against a stand-in of that reader.
Bridge 1.24.0 says, with every base it composes, which sizes WanGP allows for
the base's model (`resolutions`, and `capabilities.resolutions` in the hello):
what WanGP's Resolution list offers for it - `get_resolution_choices`, asked
with no current choice, so no "(Current)" row is added - each marked where
WanGP's `resolution_utils.assess_resolution` recommends it, beside the rules
that list was cut by (`resolution_metadata`: the model's block, its largest
sides, its least size and its default-mode budget). Each of WanGP's functions
is handed a copy of the model's definition; a WanGP that hands over none of
them, or cannot answer, gives no table and never a failed compose, and WanGP's
console says why once a model and reason (`resolutions:` lines). It is for
SD-Neo-ModelSwitchRefiner's WanGP macros (Forge's `macros.snapshot`), which
make a video only at one of those sizes, and was read against Wan2GP's main on
2026-12-12 and run only against a stand-in of those functions.

Adding a new receiver - a control image, a positioned reference - is three
declarations and no new machinery: a row in `compatibility.COMPONENTS`, a row
in `RECEIVER_COMPONENTS` and `SELECTION_RULES`, and a small subclass in
`receiver_adapters.py`. Mini Paint already knows every logical receiver id in
the protocol and simply never offers the ones this bridge does not publish.

## Before trusting it against a new WanGP

The element ids and flag letters in `compatibility.py` were written from
WanGP's documented media-input naming, not from a running build, and every one
of them carries a `VERIFY ON A REAL INSTALL` comment. The checks that matter,
once per WanGP revision:

1. The elem_ids at the top of `compatibility.py` resolve through
   `request_component`.
2. The flag letters in `SELECTION_RULES` match what the visible selectors
   actually put in `image_prompt_type` and `video_prompt_type`.
3. For each of start, end and reference: send an image with the bridge, look
   at the UI, then press **Generate** *without touching the field*, and
   confirm the generation used the inserted image. If a dependent control
   needs an official event to fire, it goes in that adapter's
   `downstream_updates`.
4. Queue a request with a prompt override from the Clipboard tab, then read
   the task in WanGP's queue: its `params.client_id` must be the request id
   and its prompt the override, and the form must show its own prompt again
   once the tab says *Added to WanGP queue*. Then queue a prompt WanGP's
   validation rejects and confirm how that build records it: `queue_errors`
   keyed by the client id, or a list of entries naming it, are both read;
   any other shape leaves the answer *unconfirmed* and is the row to fix in
   `admission.refusal_evidence`.
5. With WanGP idle, press Add to Queue once: WanGP must start generating by
   itself and the tab must say *WanGP started generating it*. Press again
   while it runs: the tab must say *Added to WanGP queue* and the task must
   join the run without a second run starting. If a second run ever starts,
   `is_generation_in_progress` on that build is not the flag `process_tasks`
   raises, and `compatibility.GLOBALS` is the row to correct.
6. The hold: queue two tasks in the WanGP tab, start them, and have Forge
   hold WanGP (a card lease) while the first runs. The first must finish, the
   second must not start, and WanGP's status line must say *Queue paused for
   editing...*; releasing the lease must start the second. With WanGP idle,
   hold it and press Generate: WanGP must say *Media generation is waiting for
   <name> to release GPU resources...* until the lease is released. If a task
   starts under a hold, `compatibility.PAUSE_FLAG_KEY` is no longer the flag
   the worker loop checks on that build.
7. The settings load: in the Clipboard tab's View Outputs, play an MP4 WanGP
   made with another model than the one on WanGP's page and press Send to
   WanGP. The WanGP tab must open on the video's model with its prompt and
   settings, and its console must say `settings: loaded for <model>
   (switching WanGP to it)`; one made with the page's own model must fill
   the form without a switch. If nothing changes on the page while the
   console says it loaded, `refresh_form_trigger` or `model_choice_target`
   is no longer the component WanGP's own box writes on that build.

## Licence

MIT, with the rest of `a1111-mini-paint-NEO`.
