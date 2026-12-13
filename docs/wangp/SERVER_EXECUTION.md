# Server-owned execution: press Add to Queue and walk away

What this is, how it is built, which dependency facts it rests on, and — the
part that matters most when somebody comes back to this in a year — which of
those facts were *read* and which are still inferences waiting for a real
install.

The specification is
`PERFORMANCE_DESIGN_INTENT_2026-09-13_WALKAWAY_VERIFIED_1.txt` and its review
response `PERFORMANCE_DESIGN_INTENT_WALKAWAY_VERIFIED_REVIEW_RESPONSE_2026-09-14.txt`.
Where the two disagree, the review response wins and section 3 below says why.

---

## 1. The requirement, and why the browser cannot meet it

> After Forge durably acknowledges a submitted job, the browser that composed
> it may be hidden, frozen, discarded, closed, disconnected, or powered off.
> The job must continue.

A browser cannot be made into a reliable background worker. Timer throttling,
freezing, discard, app switching and network loss are browser policy, outside
this extension's control, and no amount of care changes any of them. So the
only architecture that satisfies the requirement is to move execution onto the
machine that stays running.

The browser keeps exactly one critical job: describe what the user asked for
and obtain a durable admission. After that it is an observer.

---

## 2. What runs where

```
  browser            Forge (minipaint_neo)              WanGP child (the plugin)
  ───────            ─────────────────────              ────────────────────────
  compose a          outbox.submit  ── durable ack ──▶  (nothing yet)
  request,             │
  get an ack           │  executor.step(): the next job WanGP's queue does not have, in press order
  ──────────────▶      ├─ ENHANCING      mc_llm_api feed
                       ├─ ENHANCED       B22 handover
                       ├─ ENSURING_WANGP runtime.start() ──────▶ child starts
                       ├─ COMPOSING      control.compose() ────▶ compose.py
                       ├─ WAITING_FOR_CARD control.hello() ───▶ control.py
                       ├─ SUBMITTING     control.submit() ────▶ execution.py
                       │                                        under WanGP's _INLINE_QUEUE_LOCK:
                       │                                        ledger.reserve()
                       │                                        gen["inline_queue"]
                       │                                        service.load_inline_queue()
                       └─ WANGP_*        control.status() ────▶ ledger + queue
                                         (every job WanGP has,     (each task's files: what
                                          in one question)          WanGP made while it ran)
  ◀── events ─────   events.publish()

                     every step first: turns.drive() ──────▶ hold.py (the card lease)
```

Nothing on the left is required for anything on the right to finish. Since 2026-11-20 (bridge
1.19.0) the left hands WanGP every job the moment it is ready rather than one at a time: §3,
*Every job into WanGP's queue at once*.

---

## 2b. When the card is lent: the gate

Another extension in Forge's process may borrow the card WanGP runs on, between WanGP's
jobs (`minipaint_neo.wangp.turns`, the card lease; `CONTRACTS.md` has the contract). The
moment a lease is live the executor's gate is closed: **no job advances through
`ENSURING_WANGP`, `COMPOSING`, `WAITING_FOR_CARD` or `SUBMITTING_WANGP`.** That is two gates
in one list, and both are needed - `ENSURING_WANGP` is the stage that can *start* WanGP, which
puts a CUDA context and possibly a preloaded model on the lent card, and `WAITING_FOR_CARD` /
`SUBMITTING_WANGP` are where a task is handed over, which the bridge's hold would then only
park in WanGP's queue. `COMPOSING` is held as well, so no settings are frozen during somebody
else's turn and no compose is asked of a WanGP the gate is keeping stopped. A held job says
*Waiting: WanGP's card is lent to <owner>; this job goes on when the card is given back.*
Everything before - admission, its turn, its prompt being written - goes on; everything after
is a job WanGP already has, followed to its end and never aborted.

**The 60-second rule does not apply to a lease.** `CARD_WAIT_MAX_SECONDS` bounds the
*courtesy* wait in `WAITING_FOR_CARD`'s own handler, because the signal it waits on (WanGP's
worker handle) can stay set for ever and submitting behind it pre-empts nothing. A job held
for a lease never reaches that handler, so nothing "submits anyway": a lease ends by being
given back, or expires by itself twenty seconds after its owner stopped renewing it. When the
card comes back the held job gets its own stage text back through a transition, which starts
the courtesy clock afresh - a job that sat out a twenty-minute lease must not come back already
"busy for twenty minutes" and skip the wait it is owed. (From bridge 1.19.0 there is no
courtesy wait at all - a job goes into WanGP's queue whatever is generating, §3 - so this
matters only behind an older bridge. Jobs of Forge's already in WanGP's queue when a lease
starts wait there: the bridge's hold stops WanGP between tasks, exactly as it does for a task
queued in the WanGP tab by hand.)

The executor is also the thread that drives the lease, because it is the one thread allowed to
use the control plane: every step begins with `turns.drive()` - hold asked or renewed, a flush
done, a resume sent - and while a lease is live and there is no job the loop wakes every
second instead of sleeping until pressed. A lease request nudges it (`executor.nudge`), which
also cuts a stage's pause short, so a lease asked for during a two-minute back-off is not left
waiting two minutes. The path a page drives waits at the same gate: `outbox.claim` answers
`{"wait": 3000, "reason": "lent"}` while the card is lent.

---

## 3. The one decision that is not obvious

**Submission goes into WanGP's own queue, not beside it.**

Wan2GP publishes a Python API whose session can be constructed with no Gradio
object. It is the obvious adapter for unattended work; the specification
chose it; and it is wrong.

A session constructed that way allocates a **private `gen` dict**. Every
per-state guard in Wan2GP keys on the *shared* one:

* the generation arbiter, so a headless run and a WebUI run proceed
  concurrently against one card, one set of module globals and one model
  cache that either may free mid-inference;
* the GPU-resource acquire;
* and — reachably, from a button a user can press — the guard on **Force
  Unload Models from RAM**, which reads the browser's dict, sees nothing
  happening, and frees the model out from under an unattended generation.

That hazard cannot be closed from a plugin. Checking a flag before submitting
closes exactly one of the two arrival orders, and the flag it would check has
four unconditional writers, no owner and no nesting count — its headless
clear runs *outside* the lock that guards the run, so it under-reports even
for two runs of the same kind. Nothing between a user's Generate press and
`generate_media` consults anything a plugin can own.

So the bridge does not build an exclusion. It does what Wan2GP's own Deepy
integration does: leaves the task in the shared queue and asks the one
process-wide service to look. The service holds a mutation lock, starts at
most one worker, and returns the existing worker rather than a second one.

| arrival order | what happens |
| --- | --- |
| user first, MiniPaint second | no second worker starts; the running one drains our task from the same list |
| MiniPaint first, user second | the user's own chain reaches the same `start_generation` and observes the existing worker |

No new lock, no new flag, nothing to release on cancel, nothing upstream to
change. And because the task runs on the shared dict, an unattended job is
**visible in the WanGP tab's queue**, shows in its progress display, is
cancellable there, and every guard keyed on that dict starts protecting it.

Three defects in that path are handled explicitly, because they are real:

* **The stranded-task window.** The worker clears its handle only after its
  `finally` has finalised, synced and unloaded — seconds — and during that
  window `start_generation` hands back a dying worker whose drain loop has
  exited. A task landing there is merged and never runs. `execution.py`
  re-triggers boundedly and idempotently, and reports a task it cannot get
  moving rather than leaving it pending forever.
* **Append, never splice.** The wrapper Wan2GP offers plugins forces
  `priority=True` and splices at index 1, ahead of everything the user has
  queued — which satisfies the letter of "never pre-empt the user" while
  inverting it. Unattended work goes on the end.
* **Only signals that cannot go stale.** Queue membership, the service's
  worker handle, `gen["in_progress"]`. Never `main_process_running`: it is
  set one line before a call that can raise and cleared two branches later,
  so one exception leaks it `True` for the life of the process.
* **Into the inline slot by WanGP's own discipline (bridge 1.17.0).** Wan2GP's
  API, since `9905f0d`, puts a task in `gen["inline_queue"]` only while holding
  `shared.api_webui._INLINE_QUEUE_LOCK` and only into an empty slot, and admits
  it with `service.load_inline_queue()`, which merges it into a generation
  that is running at once. The bridge used to write the slot and press
  `load_queue_trigger`, and that command holds the service's generation lock
  across the whole run it starts: a job sent while another bridge-started job
  was generating sat in the slot, the executor reported it as never having
  reached WanGP's queue, it generated later anyway, and a third job written
  into the same slot replaced it. `Executor.submit` now takes the same lock
  (`Compatibility.inline_queue_lock`; one of the bridge's own on a WanGP
  without it), waits up to ten seconds for a slot WanGP has not taken yet,
  and when it is still full refuses `QUEUE_BUSY` **before the ledger records
  anything** - so Forge's retry is a new submission and never a duplicate -
  and admits through `load_inline_queue`, falling back to the command on a
  WanGP that has none. The re-trigger of a stranded queue is
  `service.start_generation` where WanGP has it. Cancel is unchanged: it ends
  Forge's own jobs and never what WanGP holds in its queue, because the
  user also queues there by hand.

### Every job into WanGP's queue at once (bridge 1.19.0, 2026-11-20)

Until 2026-11-20 the executor kept a rule of **one job at a time**: it followed each job until
WanGP had *finished* generating it and only then took the next one on, and a job whose turn
came while anything was generating waited up to a minute more (`CARD_WAIT_MAX_SECONDS`). So
WanGP's own queue never held more than one of Forge's jobs, and the rest sat in the outbox,
listed in the Clipboard's Queue as *Queued*. The user's log of 2026-11-18 to 11-20 shows what
that meant: 145 Auto presses, every one admitted and every one handed to WanGP only when the one
before it had finished - the last of a run of thirty pressed in three minutes reached WanGP 59
minutes after its press, and 71 of the 145 waited more than five. Nothing was lost (144
generated, and WanGP declined one mid-run), but the cards were drawn once at the press and never
again, so twice the user pressed *Cancel everything* on a queue that was empty on the server.
Their word: "i actually want the generation request to be queued in wan2gp. like, how in wan2gp
if i request a video while it is generating it goes into its queue. The clipboard queue was not
intended to replace that, only give me a visual if we somehow failed to add to wan2gp queue".

The rule was called a correctness one - two jobs advancing at once would be two things competing
for one card - and the arrival-order table above is why it is not: a task appended to WanGP's
queue pre-empts nothing, WanGP's one worker runs its queue one task at a time whoever queued it,
and since bridge 1.17.0 a task submitted while a generation runs joins it (`load_inline_queue`)
rather than sitting in the inline slot. What *did* depend on one job at a time was the bridge's
`_outputs`: it credited a finished task with every file WanGP's gallery gained **since the task
was sent**, so a task that waited behind others of Forge's would have claimed their videos too.
Bridge 1.19.0 credits it with what the gallery gains **while the task runs** - from the first
look that finds it at the head of a running loop, and nothing the gallery already listed then,
however close the clock (WanGP writes the task ahead's video moments before it starts the next);
while the task waits, each look moves both. Its hello says so, `capabilities.queue_many`.

So, with that bridge, `executor.step` follows every job WanGP has in one status question
(`_follow`, the oldest 64 at a time; the bridge takes up to 256 ids) and then works on the
**first job in press order that WanGP's queue does not have yet** (`outbox.next_to_hand_over`),
with no busy wait in `WAITING_FOR_CARD`. A job still being prepared - its prompt being written,
WanGP starting, the card lent - holds the ones pressed after it, never one pressed before it,
so WanGP's queue holds Forge's jobs in press order. The capability is asked once per WanGP
process (`_takes_many`, keyed on the runtime's instance, since a bridge is loaded only when WanGP
starts) and read, never asked, by the queue's screen (`bridge_takes_many`). Behind an older
bridge, or with no WanGP to ask, everything is as it was: one job at a time, the minute's
courtesy wait included, and the Queue's card for a job held behind another says that the bridge
is older than 1.19.0 and that reinstalling it sends them all at once.

**The Clipboard's Queue lists what has not reached WanGP's queue.** A job carries
`reached_wangp`, set the first time the bridge's record says *queued*, *running* or *done* -
never *accepted*, which a task WanGP's loader then skips also is - and from then on the queue no
longer lists it, whatever becomes of it in WanGP (`ui.job_is_over`). A job refused on its way,
including a task that never appeared in WanGP's queue (the bridge's minute's grace), stays with
*Retry* and *Dismiss*. The page reads the list again when the tab or the page comes back on
screen and twice after a press (`followPress`, 4 and 15 seconds), each one bounded request.

---

## 4. Where the settings come from

A job runs at *the settings the user configured*, not factory defaults. The
obvious seam — the live Gradio session — cannot be the mechanism:

* a job may be admitted with the WanGP child **stopped**, because cold start
  is a server-side stage that happens after admission, so there may be no
  process, no session and nothing to ask;
* a server-side caller that asks anyway gets a *different* session, whose
  dict has no stored settings for the model, so the canonical getter returns
  `None` and the preferred variant assigns a key on that `None` and **raises**;
* and reading **mutates**: it takes the session's stored dict by reference,
  sets a key on it and hands it to a normaliser that pops keys and rewrites
  the LoRA list, so composing would change what the user's own tab generates
  next.

Wan2GP already keeps what is wanted, process-wide: `save_inputs` records a
snapshot of the committed form per model beside the session copy, shared
across sessions. It is not factory defaults — it is what the user last
committed — and reading it needs no session, mutates nothing, and works when
no page has ever been open.

Order: **recorded form → a named live session (optimisation only) → the
model's defaults**. The third is recorded on the job and shown in the queue
with a "default settings" badge, because a job that silently ran at settings
nobody chose is the failure this whole path exists to prevent.

That third source is *not* factory values in the usual case, and the badge
used to overstate it. `get_default_settings` reads the model's own
`<model_type>_settings.json` — the file WanGP's **Save Settings** button
writes — and only synthesises factory values when no such file exists. So a
job that falls all the way through still runs at the user's saved defaults
for that model, which is also why a genuinely cold child (Forge just started,
the WanGP tab never opened, nothing recorded) is far less bad than it sounds.

### Inheriting, or not: the Clipboard menu's WanGP Settings

There was a Forge setting here until 2026-10-31,
`minipaint_inherit_wangp_settings`, **off by default** and under *Settings ->
miniPaint / Canvas*, where the user never found it. Off, `compose` asked for no
recorded form and WanGP filled the job in from that model's saved settings
file, whatever the WanGP tab showed - which is exactly what the user reported:
"the video that gets generated is not the setting that are visible in wan2gp,
but the last run settings, or default if I haven't generated yet". The first
answer retired it ("I want all of my send to wan2gp to use the settings that
are in view!"); the second brought the choice back, where the presses are
("I want to bring the setting back so I can have the old style ... a setting
that I can enable or disable"): the Clipboard's **Menu -> WanGP Settings**,
kept in `clipboard.json` as `wangp_settings` - `in_view`, what the WanGP tab
shows (the default), or `saved`, WanGP's saved settings for the model, or its
defaults. `outbox.inherit_settings()` reads it on every press; the old Forge
key is read by nothing, and the Settings page's WanGP notice says where the
choice is now.

With `saved`, the interop snapshot says `inherit_settings: false`, so the WanGP
tab saves nothing and a send asks for no save; the press still composes at the
press (with `inherit: false`) and still asks WanGP's check, and the job says
*WanGP's saved settings for the model, or its defaults (chosen in place of what
the WanGP tab shows)* - with no warning at the press, because that is what was
chosen (`settings_warning` is empty for a job not inheriting). A menu choice
takes one bounded snapshot at once (`minipaintInterop.wangp.sync()`), so the
tab starts or stops saving without a reload. A public-API request may still
ask for the same with `inherit: false`. That is not "read it and discard it":
a base that was read and thrown away is still a base that was read, and the
job would then record `recorded_form` about settings it never used, so
`compose` asks for no recorded form at all. The choice is frozen onto the job
at the press.

### Frozen at the press, and checked by WanGP

A job used to be composed when its turn came - after every job ahead of it
had been sent, which behind a long generation is minutes after the press -
from whatever WanGP had recorded by then: a change made in the WanGP tab since,
or nothing newer than the last run. Now a press in the Clipboard (Add to Queue,
Auto) or the gallery's popup (Generate, Auto), whose readiness gate has just
found WanGP up, composes there and then (`executor.settings_at_press`, from
`outbox.submit`), right after the page's save (below), and the job is **stored
with** its snapshot (`_store`'s `frozen`). `_stage_composing` passes a job that
has one straight on, so a job that waits still runs at what was on screen when
it was pressed. It is bounded (`PRESS_COMPOSE_TIMEOUT`, eight seconds) and
never a reason to refuse the press: settings that cannot be read in time leave
the job to be composed at its turn as before, and the press says so. A
public-API job, which may be admitted with WanGP cold, is composed at its turn.

**And WanGP is asked whether it would generate it** (bridge 1.16.0,
`CONTROL_VALIDATE`), at the user's word: "if the settings are invalid, and
prevents generation, I would like those to get an error when adding to queue or
press auto." WanGP checks a task only when its queue loader unpacks it
(`load_queue_action` -> `_parse_task_manifest` -> `validate_task`), on an event
of its own after the submission has returned, and a task that fails is
skipped: the reason goes into `gen["queue_errors"]` under the task's client id
and into a toast on whatever page ran the load. So a job at settings WanGP
would not generate with was stored, submitted, never reached the queue, and
was called refused a minute later in none of WanGP's words. The bridge's
`Executor.validate` now takes the loader's steps on a copy of the task
`submit` would build - the model type (`_extract_model_type`), the pictures
opened as images (`_load_task_attachments`; the check reads images, never
paths), then `validate_task` with the state the shared record lives in - and
queues and records nothing. What `submit` itself would refuse (a picture gone,
a model this WanGP lacks) is refused there too; an exception inside WanGP's
own steps is the loader's failure as well ("Inline queue validation failed"),
so it is a verdict. A WanGP with no `validate_task`, or no loader step a
picture needs, answers `checked: false`, never valid, and the press goes
ahead; so does a bridge whose hello leaves `capabilities.validate` out.

The order is the point: **the check is made before the job is stored.**
Storing a job wakes the executor's thread, which takes a lone job on at once -
a job stored first and checked after could be composed and sent before its
check had answered. A job WanGP would not take raises
`IntegrationError(WANGP_VALIDATION_REFUSED, <WanGP's reason>)` out of
`outbox.submit`, its pinned pictures are released, and the press answers *WanGP
would not generate this with the settings on its screen: <reason>* with the
note *nothing was stored; change the settings in the WanGP tab and press
again*. The journal names the code alone, because a sentence about a prompt
template can quote the prompt. A job whose prompt the enhancer will write is
checked with `CHECK_STAND_IN_PROMPT` in place of it, so the settings are judged
and not the empty box; WanGP checks the written prompt when it queues the job.

And a refusal that still happens later - a public-API job, a bridge without
the check - is no longer a minute's silence: the tracker reads WanGP's
`queue_errors` for a task it has not yet seen queued, and fails the job at its
next look with `WANGP_VALIDATION_REFUSED` and WanGP's own reason
(`admission.refusal_reason`).

**What a task carries of WanGP's form.** The form WanGP records carries, beside
the settings, its LoRA-preset box's memory - `lset_name`, `lset_filter`,
`lset_picks` - which WanGP's own Generate takes out before it queues anything.
Since Wan2GP v21.10 the check above, and the queue's own load, refuse a task
whose setting names WanGP does not know, `lset_picks` among them (*Unknown
setting: lset_picks. Model-specific options belong in custom_settings.*), so
from that WanGP until 2026-12-13 every job composed from a recorded form was
refused at its press. Forge's control plane takes the three out of every
compose's answer and of every task it checks or submits
(`control.FORM_STATE_KEYS`, `task_settings`): a snapshot frozen before - a
Conversation+ macro - is sent without them too, and no bridge is reinstalled
for it.

### Flushing: the settings that were on screen

The recorded form is only written when the user *commits* one. Wan2GP fires
`save_inputs(target="state")` — which ends in
`service.record_model_form(...)` — from pressing Generate, from Add to Queue
inside WanGP, from applying or saving a LoRA set, from switching model, from
switching image-mode tab, from loading a settings file, and from a handful of
other actions. It does **not** fire on an ordinary widget change; the one
blanket auto-save on tab-switch is commented out in `wgp.py`.

So a LoRA weight dragged and then left alone lives in the browser and nowhere
else, and a press from the Clipboard tab would quietly compose at the previous
value. The only place those values exist is the page, so that is where the gap
is closed — but by **writing, not reading**:

```
browser              bridge                     Wan2GP
  │  flush ─────────▶ writes save_form_trigger
  │                                        └─▶ validate_wizard_prompt
  │                                            save_inputs(target="state")
  │                                            service.record_model_form(...)
  │  probe ─────────▶ fingerprint of load_model_form(model_type),
  │                   and how many saves WanGP has made of it (1.16.0)
  │  …until the count moves (the fingerprint, from an older
  │    bridge), or the budget runs out
  │  submit ────────▶ outbox
                       └─▶ compose reads the record, now current
```

The alternative — put the whole form on the bridge event's inputs and read the
values back — works and is the worse trade. It is about ninety components in
`save_inputs`' signature order, this bridge would then own a copy of that
contract, and one insertion upstream would have it reading the reference list
as the prompt type with nothing looking wrong. That is the hazard
`state_components` already warns about at eighteen. Writing one trigger is one
component of coupling, and WanGP commits its own form with its own full input
list.

Three things make it safe rather than merely clever:

* **A probe never writes.** The commit happens after the call that asked for
  it returns, so a flush cannot observe its own result; the caller polls a
  fingerprint of the recorded form instead. A poll that wrote would restart
  the wait it exists to end.
* **`ignore_save_form` is left alone.** It is a one-shot suppression a
  settings load sets so the model switch behind it cannot clobber what was
  just loaded, and `save_inputs` pops it. A flush that popped it first would
  let that clobber happen and make it look like the user's own press did it,
  so a page carrying the flag is refused (`suppressed`) rather than flushed.
* **A save is seen to land (bridge 1.16.0).** The fingerprint moves only when
  the recorded values do, so a save that found the record already current
  looked exactly like a save that never ran, and a page out of time took
  "nothing moved" for "nothing to carry" - and so for a current record, which
  let every later send skip its own save. The bridge now counts every call of
  `record_model_form` (`Compatibility.commit_count`: the service's own method
  wrapped on its one instance the first time it is asked, WanGP's call passed
  through exactly as made, counted only once the record is written; a reloaded
  plugin finds the counts on the wrapper rather than wrapping it again), and
  every flush answer, press and probe, carries `commits`. The page takes a
  save as landed only when the count moved past the press's; a counted save
  that never lands is `unavailable` ("WanGP did not save its form within …"),
  never `unchanged`, and leaves the record not current. From such a bridge
  every send saves, even with nothing touched since the last save, because a
  WanGP page that changes its own form by script - a settings file loaded, a
  preset applied - sends no notice; a save then costs a fraction of a second.
  A send whose save did not land tries once more in the background a second
  later. An older bridge (no `commits`) keeps the fingerprint, the shortcut and
  the two-second wait.
* **Saved under the page's own model (bridge 1.17.0).** Every bridge before
  1.17.0 keyed the save on `current_model_type()`, which read a
  `gen["model_type"]` WanGP has never written and then a module global only a
  non-default install ever bound, until WanGP stopped binding it on
  2026-10-25, so on a real WanGP every flush answered
  `unavailable` and saved nothing - and every press ran at the form WanGP had
  last saved by itself, the "last run settings" the WanGP Settings choice
  exists to prevent. The tests passed because they planted
  `gen["model_type"]` themselves; they no longer do. The flush now keys on the
  page's own model (`page_model`: `get_state_model_type` of the event's state,
  which is the key `save_inputs` records under, and the edited task's on the
  Edit form); `current_model_type` falls back to WanGP's own
  `server_config["last_model_type"]`.

It **never stops a press**. No WanGP tab, a bridge without the trigger, a page
mid settings-load, or a wait that runs out all mean the job composes from the
recorded form — which is exactly what it did before any of this existed — and
the press says so (below). The job records what the page managed
(`settings_flush`) and compose turns that into the base's `source`, so
`flushed_form` and `recorded_form` can be told apart by a reader of the queue
even though both came out of `load_model_form`.

The one thing it cannot do is work with no page at all: a truly cold start has
no Gradio session, so there is no live form to commit and the saved defaults
above are what the job gets.

**When the page commits it (2026-09-25).** A commit happens at five moments,
none of which holds anything open:

* **the page becoming ready**, and the page learning that jobs read the
  record - which is what removes "generate once first";
* **about a second after somebody stops changing the form.** The script in the
  WanGP document reports touches (`FORM_CHANGED`: only `isTrusted` events,
  throttled to one per half second, only to a parent whose hello asked with
  `watch_form`), and the parent then commits once and looks once
  (`settleMs`) - never two at a time, each question with its own limit;
* **the WanGP tab leaving the screen**, and **the page going to the
  background**, when there is anything uncommitted;
* **just before every send** - the gallery's Generate and Auto, Clipboard's
  Add to Queue and Auto, and `enqueue()` all wait on `saveForSend`, which from
  a bridge that counts always commits and answers once WanGP's save has
  landed, and from an older one answers at once when every change the page was
  told of is already committed and otherwise commits and polls; two seconds at
  most either way. The answer travels as `settings_flush`.

None of it happens until the page knows jobs read the record: the interop
bundle takes one bounded snapshot when it loads, and passes `inherit_settings`
(always true now, while the server runs the queue) to the WanGP bundle. Before 2026-09-25 that snapshot was never taken - the only
caller was a return from the background, whose listener the snapshot itself
installed - so the tab was never told and no commit ever happened.

**Every job says which it got.** The snapshot's `source` and the press's
`settings_flush` become one of a closed set of words (`outbox.SETTINGS_*`), on
the Queue card, in Queue Send History, in the popup's history and in one
journal line per job: *saved from the WanGP page at send*, *WanGP's last saved
settings (its form was not saved at send)*, *WanGP's last saved settings (WanGP
was loading a model's settings at send)*, *WanGP's last saved settings*, *the
model's defaults (nothing saved yet)*, *the model's defaults (the request asked
not to take the WanGP page's settings)*, or *the WanGP page's own session*.

**And a press says so when it is not the settings on screen.** Only *saved
from the WanGP page at send* (and a job a page runs itself, which drives the
live form) is what was on screen. For every other word the press's answer
carries `settings` (`outbox.settings_view`: the key, its sentence, `in_view`
and `warning`), the warning - *Not the settings on WanGP's screen: this job
runs at …*, or, for a job its turn will compose, that WanGP could not be read
at the press - goes first among the status line's notes, the Clipboard and the
popup leave it as their notice, marked like a failure, and the journal writes
one line naming the key, never the prompt.

Two things the job owns and the base does not: the prompt, and `client_id`.
The base carries the *composing page's* client id, WanGP routes a
generation's returned artifacts by that key, and an adapter that did not
overwrite it would hand this job's files to somebody else's request.

The media flags are **recomputed**, not inherited. Wan2GP's own back-fill
only adds flags implied by media that is present and never removes one whose
media is gone, so a base that said "start and end frame" and a job supplying
only a start frame would reach generation claiming a last frame it does not
have.

---

## 5. The transport

Forge keeps a second loopback port before it launches the child and exports
it, exactly as it does the Gradio port. The child's plugin binds it and
answers six operations: `hello`, `compose`, `submit`, `status`, `cancel`,
`forget` - and, from bridge 1.12.0, the card lease's `hold`, `resume` and
`flush` (section 2b), which a bridge advertises in hello as
`capabilities.hold` so that an older one is never sent them.

Four rules:

* **Its own port, not WanGP's app.** Wan2GP's plugin API offers no hook at
  which the FastAPI application exists; depending on Gradio internals and on
  when `launch` happens to run would be a worse dependency than a socket.
  The child never picks a number and never announces one, so there is no
  discovery step to get wrong.
* **The credential is compared on every request, before the body is read.**
  Forge has minted a per-launch secret for the child since this integration
  was built and had never used it. Loopback alone was a defensible boundary
  while everything behind it needed a Gradio session hash; the moment a route
  on that socket can start a generation with no session, it stops being one.
* **Nothing blocks on a generation.** `submit` records the ledger entry,
  leaves the task in the queue, asks the service to look, and returns.
* **No credential, no port, no ledger root: no listener.** A control plane
  that listened without a check because the credential was missing would be
  worse than the absence it stands in for.

---

## 6. Never twice

WanGP's submission path has no idempotency key, no deduplication and no
identifier a caller can probe with afterwards. Sending the same `client_id`
twice starts two generations.

So the child keeps a durable ledger keyed by the MiniPaint execution id, and
the order is fixed and is the whole design:

> **write the record, flush it to disk, *then* submit.**

A record that exists with no outcome means "a submission was made and its
result was never seen". That is answered as `unknown` — never as "did not
happen", because the cost of being wrong about that is a second generation on
somebody's card, and never as "finished", because the cost of being wrong
about *that* is a job reported complete that produced nothing.

After a Forge restart:

| the ledger says | what happens |
| --- | --- |
| terminal, written by this child | adopt that outcome |
| still running, same child | re-attach and keep tracking |
| this child never saw it | `EXECUTION_UNKNOWN`, and a person decides |

The last row is the **expected** answer on Windows, where the managed child
is attached to a job object carrying `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and
is killed with Forge by deliberate design. Proving a generation was lost is
the correct result there; resubmitting it is not. On POSIX the child is
started with `start_new_session=True` and outlives Forge, so the first two
rows are the usual ones.

---

## 7. The pictures

A queued job may wait for a cold model, for a language model to write a
prompt, and — because the card is shared with whatever the user is doing in
the WanGP tab — for somebody else's generation, which takes as long as it
takes. It waits across a Forge restart.

So at admission every image handle is resolved once and copied into a
durable, job-owned object under the handoff root, and that object is
**pinned**: a registry on disk that the sweepers read.

The hazard this is written against is narrower than it first looks, and worth
stating accurately. The six-hour handoff sweep already exempts anything live.
What it does not cover is an *admitted* job holding a staging token, and the
staging area is swept by age at start-up — so the reachable failure is a
**restart** with a queued job whose staged input is older than half an hour,
not a long wait. Nothing deletes an image while Forge keeps running.

The start-up order is the protection: **recovery registers pins before any
sweeper runs.** A sweep that ran first has already deleted the thing the pin
was going to protect.

---

## 8. What was read, and what is still inferred

The specification's own section 14.3 asks a reader to verify its claims
before building on them, and warns that an earlier revision got one wrong "by
reasoning from call graphs instead of reading the session". That warning is
the reason this section exists.

**Dependency revisions the design was written and reviewed against:**

| repository | revision | date |
| --- | --- | --- |
| `deepbeepmeep/Wan2GP` | `cd832e9d676907f0c055f3fafba472f2f61a4c91` | 2026-09-13 |
| `RJSprod/SD-Neo-ModelSwitchRefiner` | `c2ed41747d9ee3ba73ec93dfc20d6a52e351295e` | 2026-09-13 |

The Wan2GP revision is pinned in
`wan2gp_bridge/wan2gp-minipaint-bridge/compatibility.py` as
`WAN2GP_EXECUTION_REVISION`, beside the element ids, under the same rule: when
a Wan2GP release moves the service, the queue dict or the compose seams, that
is the one file to correct.

**Read at source and confirmed** (review response section 5): the WebUI path
does not take the headless generation lock and the headless path does not
check the flag before starting; `submit_minimax` brings a cold runtime to
readiness as part of running a submitted job, so no readiness seam is needed
in ModelSwitchRefiner; no idempotency key exists; the WebUI-backed session is
browser-bound by explicit refusal; model residency turns on
`(model_type, profile, config, reload_needed)` and not on holding a session;
`capabilities()` distinguishes `enabled` / `configured` / `vision`; the
managed child's platform lifetime is as `runtime.py` intends.

**Built here and provable without a real install** — asserted in
`tests/test_wangp_control.py` and `tests/test_clipboard_executor.py`: worker
identity in both arrival orders, the stranded-task window, ledger ordering and
idempotency, the credential check, compose's three sources, media-flag
recomputation, `client_id` substitution, restart reconciliation in all three
outcomes, input pinning across every sweep, and the write discipline that
stops a long stage clobbering a cancel.

**Read at source afterwards, against `deepbeepmeep/Wan2GP` at `3bd5e0b7`**,
when the compose path was questioned directly. Each of these had been an
inference and is now a citation:

| claim | where |
| --- | --- |
| `save_inputs(target="state")` ends in `service.record_model_form(model_type, cleaned_inputs)` | `wgp.py:10625-10629` |
| the reader is `load_model_form`, deep-copied under a lock, needing no session | `shared/deepy/hybrid.py:68-76` |
| `prepare_inputs_dict(target="state")` keeps `activated_loras` and `loras_multipliers` | `wgp.py:9673-9693` |
| the session path is dead on this build — `session_states` does not exist | zero occurrences in `wgp.py` |
| plugins are handed components **by Python variable name**, from the generator tab's entire local scope | `wgp.py:13563,13568` → `shared/utils/plugins.py:1620-1631` |
| `save_form_trigger` is in that scope and its `.change` runs the save chain | `wgp.py:12824`, `wgp.py:13166-13176` |
| writing a trigger component as an event *output* fires its `.change` | WanGP does it itself at `wgp.py:13230-13232` |
| `ignore_save_form` is a one-shot flag set only by settings loads that switch model | `wgp.py:9521,10177,10393`, popped at `10601` |
| the third compose source is the model's **saved** settings file, not factory values | `wgp.py:3243-3252` |

**Read at source for bridge 1.17.0, against Wan2GP v19 (`ee20770`), 2026-10-31:**

| claim | where |
| --- | --- |
| nothing writes `gen["model_type"]`; a page's model is `get_state_model_type(state)`, the key `save_inputs` records the form under | `wgp.py`, `save_inputs` and `get_state_model_type` |
| the API's inline slot is filled under `_INLINE_QUEUE_LOCK`, only when empty, and admitted by `load_inline_queue`, which joins a running generation | `shared/api_webui.py` (the lock, `_wait_for_inline_queue_slot`), `shared/deepy/hybrid.py` (`HybridService.load_inline_queue`), since `9905f0d` |
| the `load_queue_trigger` command holds the service's generation lock for the run it starts | `shared/deepy/service.py` (`_run_generation_command`), `shared/deepy/hybrid.py` (`_process_inline_queue` joins the worker) |
| *Load Settings From Media File* runs `validate_wizard_prompt -> save_inputs -> load_settings_from_file`, whose outputs are `refresh_form_trigger` (same model) and `model_choice_target` (`model|time`, another) | `wgp.py`, `settings_file.upload` and `load_settings_from_file` |
| a video's settings are read only from `.mp4`, `.mkv` and `.mov`, a picture's from its own metadata | `wgp.py`, `get_settings_from_file` |

**Read at source for the form's preset memory, against Wan2GP's main at v21.21, 2026-12-13:**

| claim | where |
| --- | --- |
| the record a compose reads carries `lset_filter` and `lset_picks`, and keeps `lset_name` | `wgp.py`, `prepare_inputs_dict` (target `state`) and `save_inputs` |
| WanGP's own Generate takes `lset_name`, `lset_filter` and `lset_picks` out before it queues a task | `wgp.py`, `process_prompt_and_add_tasks` |
| a task's setting names are checked, since v21.10 (`9dd430f`), and `lset_picks` is none of those accepted (`lset_filter` travels with settings, `lset_name` is retired, both accepted) | `shared/utils/setting_names.py` (`settings_error`, `NON_SETTING_KEYS`, `DEPRECATED_SETTING_KEYS`); `wgp.py`, `validate_settings` from `validate_task` |

**Still inferences, and what would settle each:**

| claim | how to settle it |
| --- | --- |
| ~~the process-wide service is reachable from a server-side entry point with no browser session~~ | **Settled in the field, and the answer was no.** `service_for(state)` is `state.service if isinstance(state, SharedState) else None`, so a thread with no session gets `None` — by construction, not by accident. The global cannot be requested (Wan2GP copies globals onto the plugin before the service exists) and module-level archaeology is revision-specific and was wrong twice. The service is now **learned from the first page request** that reaches the bridge, which is the documented seam: every browser request carries a state, the first one resolves it, and the process keeps it because it is a singleton the pages share. |
| a flush lands within its budget on a loaded page (no flush saved anything on a real WanGP before bridge 1.17.0 - see *Saved under the page's own model*) | press with a WanGP tab open and a slider moved; the job should record `settings_flush: committed` (or `unchanged` if the page had already saved it) and a `flushed_form` base, and its Queue card should say *saved from the WanGP page at send*. A send waits at most 2 s and a miss is not a failure — it composes from the record and says so — so this is a tuning question, not a correctness one. |
| alternating between the shared-queue path and ordinary WebUI use leaves `wgp`'s module state good | alternate several times on a real install, not once |
| `preload_model_policy = "U"` does not fire on this path | check it on the target install; if it does, residency is defeated and the setting is the fix |
| the enhancer/WanGP VRAM handover is needed at all | measure a cold enhanced chain with GPU memory sampled at each stage boundary. WanGP-then-enhancer is the protected direction; enhancer-then-WanGP is not, and that is the boundary `enhance.release_runtime()` targets |
| ForgeCanvas accepts a same-origin URL where it accepts a data URL | prototype it; until then `minipaint_display_objects` stays off and the canvas keeps embedding copies |

---

## 8b. What unattended execution requires of Wan2GP

One thing, and it is recent: **`shared/deepy/hybrid.py`**, which carries the
`HybridService` whose worker drains the one queue everything submits into.
Upstream added it on **2026-09-11** (`87d0eeb`). A Wan2GP from before that
date has no such worker, and there is nothing for an unattended job to submit
into.

The bridge answers this in `hello` as `service_possible`, and a press on such
a build goes straight to the browser-driven path instead — the page drives the
live form and presses WanGP's own button, exactly as it did before unattended
jobs existed. The tab has to stay open, so it is not walking away, but it
generates. The Clipboard tab says so on the press rather than leaving it to
the log.

What is **not** done on such a build is the obvious shortcut: running a
generation from the bridge's own thread. That is a second execution path
beside WanGP's arbiter, invisible to every per-state guard in the
application — two generations on one card. It is refused here for the same
reason the review refused B7.

---

## 9. What is deliberately not promised

* **Survival of a Forge restart.** Durability means browser-independent
  execution *while Forge is running*: close the tab, lock the phone, walk
  away, and the job still runs. It does not mean the queue outlives Forge.

  This was the other way round, and the reversal came from use. The queue was
  durable across restarts and reconciled against the child's ledger, and what
  that produced was a restart bringing back prompts from hours earlier,
  running them again, and holding up the ones just pressed. A queue that
  resurrects work nobody asked for again is worse than one that forgets work
  they did, so a run now starts empty and a finished job leaves the list.

  What that gives up, stated rather than discovered: a generation in flight
  when Forge stops is no longer tracked. It is not cancelled — on POSIX the
  child outlives Forge and finishes what it was given, and the output lands
  in WanGP's own gallery — but this extension no longer has a record of it,
  and `recover()` no longer reconciles anything. Press it again if you want
  it queued again, which is what the old `EXECUTION_UNKNOWN` outcome left you
  doing anyway.
* **A viewer.** Success is a `GenerationResult` and persisted generated-file
  paths. The paths are kept on the job for a later viewer; they never cross
  to a browser on the shared event stream, where only the count goes.
* **Parallelism with the user's own WanGP work.** One card, one generation.
  A job waits, visibly, and the wait can be as long as the user's own run.
  The same holds for another extension's turn on the card (section 2b): the
  job waits as long as the card is lent, and the lease is what bounds it.

---

## 10. The test suite

```
pip install -r tests/requirements.txt
python tests/run.py
```

Four packages, no torch, under two minutes. The runner used to hide eleven of
nineteen suites behind one package imported lazily *inside* a check function —
the exception escaped `module.run()` and aborted the whole run, which is worse
than either skipping or failing because the output still looked like a
finished run. Fixed, and the dependency set is written down.
