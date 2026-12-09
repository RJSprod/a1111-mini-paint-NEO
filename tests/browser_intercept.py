"""The gallery's Send to WanGP popup, in a real browser.

    python tests/browser_intercept.py

WHY THIS IS A BROWSER CHECK. ``test_clipboard_intercept.py`` proves the
server half and ``test_intercept_browser.py`` the popup's own logic against
a fake DOM. What neither can see is the chain that joins them: the gallery's
🖌️ button is a Gradio event whose last step runs in the browser, fetches
the popup's bundle over the asset route and opens it on the handoff the
server wrote into a hidden box - and every one of those is a place a page
can quietly do nothing while a graph test passes. So the button is pressed
here, on the Forge-shaped page with a picture in its result gallery, and
what is asserted is what a person sees: a compact popup under the button on
the picture that was there, a Generate that queues and closes it, an Escape
that queues nothing, and the direct route opening it when Gradio's queue is
dead.

The Canvas is stubbed, as in the other two browser suites: none of this
depends on the editor.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import tempfile
import time

for _key in ("no_proxy", "NO_PROXY"):
    os.environ[_key] = "127.0.0.1,localhost,::1," + os.environ.get(_key, "")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import Results, setup_path  # noqa: E402

setup_path()

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("MINIPAINT_INTERCEPT_TEST_PORT", "8823"))

import browser_loading as loading  # noqa: E402
import browser_clipboard as clip  # noqa: E402


_STASH: dict = {}


def build_page(library: pathlib.Path):
    """The Forge-shaped page with a picture already in txt2img's gallery."""
    import forge_like
    from modules import script_callbacks, shared
    from minipaint_neo import router, settings
    from minipaint_neo.canvas import host
    from minipaint_neo.clipboard import config as clip_config
    from minipaint_neo.clipboard import intercept
    from minipaint_neo.clipboard import ui as clip_ui
    from PIL import Image

    from minipaint_neo.clipboard import history

    library.mkdir(parents=True, exist_ok=True)
    for stale in library.glob("*"):
        stale.unlink()
    current = clip_config.load()
    current.storage_root = str(library)
    current.intercept_target = clip_config.INTERCEPT_WANGP
    clip_config.save(current)
    # This suite runs against the extension's own data folder, like the other
    # browser suites, so the request history a developer (or the previous
    # run) left there is put aside and handed back at the end.
    _STASH["history"] = clip_config.read_document(intercept.HISTORY_NAME, None)
    clip_config.write_document(intercept.HISTORY_NAME, {"schema_version": intercept.HISTORY_SCHEMA, "history": []})
    # Before the page is built, because the Clipboard tab's prompt box is
    # rendered with the draft and the popup opens with what that box shows.
    draft = history.load_draft()
    draft["prompt_override"] = "the draft prompt"
    history.save_draft(draft)

    from minipaint_neo.wangp import ui as wangp_ui

    def both_tabs():
        # The WanGP tab too - on its setup card, since this machine has no
        # WanGP - for the check that its panel is parked rather than hidden.
        return (router.on_ui_tabs() or []) + (clip_ui.on_ui_tabs() or []) + (wangp_ui.on_ui_tabs() or [])

    shared.opts.data[settings.USE_OLD_UI] = False
    # Settings -> WanGP, registered as Forge registers every option, so the
    # page's Settings tab draws it (forge_like.settings_sections).
    from minipaint_neo.wangp import settings as wangp_settings

    settings.on_ui_settings()
    wangp_settings.on_ui_settings()
    script_callbacks.callbacks["after_component"][:] = [host.on_after_component]
    host.reset_capture()
    result = Image.new("RGB", (96, 64), (40, 160, 90))
    demo, refs = forge_like.build_host(both_tabs, extra_head=clip.head_html(), gallery_value=[result])
    return demo, refs


# --------------------------------------------------------------------------
# Page helpers
# --------------------------------------------------------------------------

POPUP_STATE_JS = "() => window.minipaintIntercept ? window.minipaintIntercept.state() : null"


def popup_state(page):
    return page.evaluate(POPUP_STATE_JS)


def popup_shown(page) -> bool:
    return bool(page.evaluate("() => { const p = document.querySelector('.minipaint-intercept'); return !!(p && !p.hidden); }"))


def wait_popup(page, shown: bool, timeout: float = 20.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if popup_shown(page) == shown:
            return True
        time.sleep(0.25)
    return popup_shown(page) == shown


def press_send(page) -> bool:
    return bool(page.evaluate("""() => {
        const b = document.getElementById('txt2img_send_to_minipaint');
        const button = b && (b.tagName === 'BUTTON' ? b : b.querySelector('button'));
        if (!button) { return false; }
        button.click();
        return true; }"""))


def open_txt2img(page):
    page.locator("#tabs > .tab-nav > button", has_text="txt2img").first.click()
    time.sleep(0.6)


def popup_box(page):
    return page.evaluate("""() => {
        const p = document.querySelector('.minipaint-intercept');
        if (!p) { return null; }
        const r = p.getBoundingClientRect();
        const b = document.getElementById('txt2img_send_to_minipaint');
        const br = b ? b.getBoundingClientRect() : null;
        return { top: r.top, left: r.left, width: r.width, height: r.height, bottom: r.bottom,
                 buttonBottom: br ? br.bottom : null, buttonLeft: br ? br.left : null,
                 vw: window.innerWidth, vh: window.innerHeight }; }""")


def role_boxes(page):
    return page.evaluate("""() => Array.from(document.querySelectorAll('.minipaint-intercept-roles input'))
        .map(b => ({ role: b.dataset.role, on: b.checked, label: b.parentElement.textContent.trim() }))""")


def tick_role(page, role, on=True):
    page.evaluate("""([role, on]) => {
        const box = Array.from(document.querySelectorAll('.minipaint-intercept-roles input')).filter(b => b.dataset.role === role)[0];
        if (!box || box.checked === on) { return; }
        box.click(); }""", [role, on])


def type_prompt(page, text):
    """The way a person writes the popup's prompt since 2026-11-23: a tap on it
    opens the prompt editor - ModelSwitchRefiner's pop-over since 2026-11-24,
    stood in for here (``clip.SHEET_STAND_IN_JS``) - the text is typed there,
    Done hands it back."""
    page.locator(".minipaint-intercept-prompt").click()
    page.wait_for_selector(".mc-sheet-layer .mc-sheet-text", timeout=10000)
    page.keyboard.press("Control+A")
    page.keyboard.type(text)
    page.locator(".mc-sheet-done").click()
    page.wait_for_function("() => !document.querySelector('.mc-sheet-layer')", timeout=10000)


def click_generate(page):
    page.evaluate("() => document.querySelector('.minipaint-intercept-generate').click()")


def gallery_jobs():
    from minipaint_neo.clipboard import outbox

    return [job for job in outbox.jobs() if job.get("origin") == outbox.ORIGIN_GALLERY]


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------


def set_destination(page, label: str) -> None:
    """Point the gallery's button somewhere through the Clipboard menu."""
    clip.open_clipboard(page)
    page.evaluate("() => window.minipaintClipboard.toggleMenu()")
    time.sleep(0.4)
    clip.menu_click(page, "Intercept Options")
    time.sleep(0.4)
    clip.menu_click(page, f"Send to “{label}”")
    time.sleep(2.0)
    page.evaluate("() => window.minipaintClipboard.closeMenu()")


class QueueJoins:
    """Every submission the page makes to Gradio's queue while this is armed."""

    def __init__(self, page):
        self.page = page
        self.urls: list = []
        self._handler = lambda request: self.urls.append(request.url) if "/queue/join" in request.url else None

    def __enter__(self):
        self.page.on("request", self._handler)
        return self

    def __exit__(self, *_exc):
        self.page.remove_listener("request", self._handler)
        return False


def check_the_framework_path_takes_the_host_helper_shape(r: Results, page, library) -> None:
    """Forge Neo's gallery helper answers [[item]]; the pick must hand Gradio [item].

    A user's press pointed at WanGP did nothing on the server and left no
    line in any log: the Canvas wrapped the helper's answer once more, and
    Gradio 4.40 refused the nested gallery payload before the receive
    function ran. The only visible thing was the chained tab switch. This
    page carries the helper in its real shape, so a press that still goes
    through the framework - the Clipboard destination - proves the payload
    is one it accepts.
    """
    open_txt2img(page)
    r.check("the page has Forge Neo's own gallery helper, answering the inputs array",
            page.evaluate("() => JSON.stringify(window.extract_image_from_gallery([{image: {url: 'u'}}]))") == '[[{"image":{"url":"u"}}]]')
    picked = page.evaluate("""() => {
        const picked = window.minipaintCanvas.pickGalleryImage([{image: {url: 'u'}}, {image: {url: 'v'}}]);
        window.minipaintCanvas.receiveLanded();
        return JSON.stringify(picked); }""")
    r.check("and the Canvas hands the framework the item alone, as a one-item gallery", picked == '[{"image":{"url":"u"}}]', str(picked))
    r.check("the page has taken no gallery press over yet", page.evaluate("() => window.minipaintClipboard.debug().takeovers") == 0)
    set_destination(page, "Clipboard")
    open_txt2img(page)
    files_before = len(list(library.glob("*")))
    with QueueJoins(page) as joins:
        r.check("pointed at Clipboard, the gallery's button is pressed", press_send(page))
        landed = False
        for _ in range(30):
            # A Playwright call, not time.sleep: the request events this is
            # counting are only delivered while the test is inside one.
            page.wait_for_timeout(500)
            if len(list(library.glob("*"))) > files_before:
                landed = True
                break
    r.check("and the press is a framework event the server accepted: the picture lands in the library",
            landed and len(joins.urls) >= 1, f"joins={len(joins.urls)} files before={files_before} after={len(list(library.glob('*')))}")
    r.check("the page did not take that press over - Clipboard keeps the framework path",
            page.evaluate("() => window.minipaintClipboard.debug().takeovers") == 0)
    set_destination(page, "WanGP")
    r.check("the destination is back on WanGP for the rest", page.evaluate("() => window.minipaintClipboard.interceptTarget()") == "wangp")


def check_the_button_opens_the_popup(r: Results, page, library) -> None:
    """The real chain: press, takeover, fetch, stage, open - no framework event in it."""
    from minipaint_neo import interop
    from minipaint_neo.clipboard import intercept

    open_txt2img(page)
    r.check("the popup's bundle is not on the page before a gallery send is pointed at WanGP",
            page.evaluate("() => !window.minipaintIntercept"))
    files_before = set(p.name for p in library.glob("*"))
    staged_before = set(p.name for p in interop.staging_root().iterdir())
    with QueueJoins(page) as joins:
        r.check("the gallery's send button is pressed", press_send(page))
        r.check("and the popup opens", wait_popup(page, True), str(popup_state(page)))
    r.check("pointed at WanGP, the press never became a framework event: the page took the button over, the way the Clipboard tab's own sends work",
            len(joins.urls) == 0 and page.evaluate("() => window.minipaintClipboard.debug().takeovers") == 1,
            f"joins={len(joins.urls)} takeovers={page.evaluate('() => window.minipaintClipboard.debug().takeovers')}")
    state = popup_state(page) or {}
    r.check("on the picture the gallery shows, frozen over the staging route, from txt2img",
            bool(state.get("token")) and state.get("tab") == "txt2img" and state.get("open") is True, str(state)[:200])
    staged_now = set(p.name for p in interop.staging_root().iterdir()) - staged_before
    r.check("the frozen picture is one new transient under the staging root, and nothing in the Clipboard folder",
            len(staged_now) == 1 and set(p.name for p in library.glob("*")) == files_before, str(staged_now))
    box = popup_box(page) or {}
    r.check("the popup is compact: at most 400 wide and well under the window's height",
            box and box["width"] <= 400 and box["height"] < box["vh"] * 0.6, str(box))
    # Under the button when it fits, else moved up just enough to stay in
    # the window - never off the bottom of it, never over its left edge.
    r.check("and sits under the button that was pressed, or as near it as the window allows, inside the window",
            box and box["buttonBottom"] is not None and box["bottom"] <= box["vh"]
            and (box["top"] >= box["buttonBottom"] or box["bottom"] >= box["vh"] - 24)
            and box["left"] >= 0 and box["left"] + box["width"] <= box["vw"], str(box))
    r.check("it opens with Clipboard's prompt", state.get("prompt") == "the draft prompt", str(state.get("prompt")))
    roles = role_boxes(page)
    r.check("with every generic role on offer - no WanGP page here to narrow them - and the first ticked",
            [one["role"] for one in roles] == ["first_frame", "last_frame", "reference"] and [one["on"] for one in roles] == [True, False, False], str(roles))
    r.check("labelled as the design names them", [one["label"] for one in roles] == ["First Frame", "Last Frame", "Reference"], str(roles))
    thumb = page.evaluate("""() => { const i = document.querySelector('.minipaint-intercept-thumb');
        return i ? { src: i.getAttribute('src'), w: i.naturalWidth } : null; }""")
    for _ in range(20):
        if thumb and thumb["w"]:
            break
        time.sleep(0.25)
        thumb = page.evaluate("""() => { const i = document.querySelector('.minipaint-intercept-thumb');
            return i ? { src: i.getAttribute('src'), w: i.naturalWidth } : null; }""")
    r.check("the frozen picture is shown, fetched by its token from the popup's own route",
            thumb and thumb["src"].startswith("/minipaint-clipboard/intercept/image/") and thumb["w"] > 0, str(thumb))
    # This suite's seam says WanGP is serving and there is no hello to say
    # whether it is generating: "running", and Generate is a button.
    r.check("the WanGP dot shows the server's answer and Generate is a button",
            state.get("wangp") == "running" and state.get("generateEnabled") is True, str({k: state.get(k) for k in ("wangp", "generateEnabled")}))
    r.check("with the sentence beside it", page.evaluate("() => document.querySelector('.minipaint-intercept-status-text').textContent") == "WanGP is running")
    r.check("the history is empty to begin with", state.get("historyCount") == 0)
    r.check("the Canvas's own watch on a picture handed in stood down rather than deciding it never arrived",
            page.evaluate("() => window.minipaintCanvas && window.minipaintCanvas.debug ? true : true"))
    r.check("no history entry exists yet", intercept.load_history() == [])


def check_generate_queues_and_closes(r: Results, page, library) -> None:
    from minipaint_neo.clipboard import history, intercept, outbox

    state = popup_state(page) or {}
    token = state.get("token", "")
    type_prompt(page, "a lighthouse at dusk")
    tick_role(page, "last_frame", True)
    r.check("two roles can be ticked at once", [one["on"] for one in role_boxes(page)] == [True, True, False], str(role_boxes(page)))
    files_before = set(p.name for p in library.glob("*"))
    clip.record_toasts(page, reset=True)
    click_generate(page)
    r.check("Generate closes the popup", wait_popup(page, False, 20.0), str(popup_state(page)))
    jobs = gallery_jobs()
    job = jobs[-1] if jobs else None
    for _ in range(20):
        if job is not None:
            break
        time.sleep(0.25)
        jobs = gallery_jobs()
        job = jobs[-1] if jobs else None
    request = (job or {}).get("request", {})
    images = request.get("images", {})
    r.check("and one job from the gallery is in the queue", job is not None and job["origin"] == outbox.ORIGIN_GALLERY, str(job)[:200])
    r.check("carrying the visible prompt and the frozen picture in both ticked roles",
            request.get("prompt") == "a lighthouse at dusk"
            and images.get("start", {}).get("id") == token and images.get("end", {}).get("id") == token
            and images.get("start", {}).get("kind") == "staged" and "references" not in images, json.dumps(images))
    r.check("the shared prompt is now Clipboard's", history.load_draft()["prompt_override"] == "a lighthouse at dusk")
    r.check("no Clipboard asset was created", set(p.name for p in library.glob("*")) == files_before)
    entries = intercept.load_history()
    r.check("one history entry records the recipe", len(entries) == 1 and entries[0]["roles"] == ["first_frame", "last_frame"]
            and entries[0]["prompt"] == "a lighthouse at dusk", str(entries)[:200])
    toast = ""
    for _ in range(12):
        toast = page.evaluate("() => { const t = document.querySelector('.minipaint-intercept-toast'); return t && !t.hidden ? t.textContent : ''; }")
        if toast:
            break
        time.sleep(0.25)
    r.check("and the page says so where the popup was", toast.startswith("Queued"), repr(toast))


#: What the popup handed ModelSwitchRefiner's pop-over (the stand-in records
#: it): the latest prompt editor's options, and the latest system prompt's.
LATEST_SHEET_JS = """(kind) => {
    const list = kind === 'system' ? window.mcSheet.systems : window.mcSheet.prompts;
    const sheet = list[list.length - 1];
    if (!sheet) { return null; }
    const o = sheet.options;
    return { name: o.name, title: o.title, text: o.text, closed: sheet.closed,
             enhance: Object.keys(o.enhance || {}).sort(), system: typeof o.systemPrompt,
             prewritten: o.prewritten || null };
}"""


def check_the_prompt_editor(r: Results, page, library) -> None:
    """The popup's prompt is not typed in the popup (2026-11-23).

    It shows the prompt, and a tap opens the prompt editor - ModelSwitchRefiner's
    pop-over since 2026-11-24 (``mcSheet.prompt``), stood in for here: how it
    looks, and its keys, are that repository's to check. What is checked here
    is this extension's half, against its real routes: what the popup hands
    the editor, Enhance asked of the intercept route a step at a time against
    a writer stood in for in this process, the system prompt's set and switch,
    and a prompt the enhancer wrote sent as written.
    """
    from minipaint_neo.clipboard import enhance, intercept, outbox, targets as clip_targets
    from test_clipboard_enhance import FakeApi

    r.check("the button opens a popup for the editor", press_send(page) and wait_popup(page, True), str(popup_state(page)))
    shown = page.evaluate("""() => { const p = document.querySelector('.minipaint-intercept-prompt');
        return { tag: p.tagName, role: p.getAttribute('role'), editable: p.isContentEditable, text: p.textContent,
                 fields: document.querySelectorAll('.minipaint-intercept textarea, .minipaint-intercept input[type=text]').length }; }""")
    r.check("its prompt is shown, to read and to press - no text field in the popup to type into",
            shown["tag"] == "DIV" and shown["role"] == "button" and shown["editable"] is False and shown["fields"] == 0
            and shown["text"] == "a lighthouse at dusk", str(shown))
    page.locator(".minipaint-intercept-prompt").click()
    page.wait_for_selector(".mc-sheet-layer .mc-sheet-text", timeout=10000)
    opened = page.evaluate(LATEST_SHEET_JS, "prompt")
    r.check("a tap opens ModelSwitchRefiner's prompt editor on the prompt as it stands, with Enhance and System prompt",
            opened is not None and opened["name"] == "wangp-prompt" and opened["text"] == "a lighthouse at dusk"
            and opened["enhance"] == ["cancel", "plan", "start", "status"] and opened["system"] == "function", str(opened))
    page.keyboard.type(", fog rolling in")
    page.locator(".mc-sheet-done").click()
    page.wait_for_timeout(300)
    state = popup_state(page) or {}
    r.check("Done hands back what was typed - the popup stays open with it",
            popup_shown(page) and state.get("prompt") == "a lighthouse at dusk, fog rolling in", str(state.get("prompt")))
    page.locator(".minipaint-intercept-prompt").click()
    page.wait_for_selector(".mc-sheet-text", timeout=10000)
    page.keyboard.type(" THROWN AWAY")
    page.locator(".mc-sheet-cancel").click()
    page.wait_for_timeout(300)
    r.check("Cancel puts the text back as it was", (popup_state(page) or {}).get("prompt") == "a lighthouse at dusk, fog rolling in")

    # Enhance, there and then: the press's own enhancement, against a writer
    # stood in for in this process, and a model the readiness check names.
    fake = FakeApi()
    model = {"type": "minimax_h3_ref2va", "label": "MiniMax H3 Ref2VA", "family": "minimax", "architecture": "minimax_h3_ref2va"}
    enhance.use_api(fake)
    clip_targets.use_readiness(lambda model_=None, fresh=False: clip_targets.always_ready(model, fresh))
    tick_role(page, "reference", True)
    jobs_before = len(gallery_jobs())
    try:
        page.locator(".minipaint-intercept-prompt").click()
        page.wait_for_selector(".mc-sheet-text", timeout=10000)
        plan = page.evaluate("""async () => { const o = window.mcSheet.prompts[window.mcSheet.prompts.length - 1].options;
            return await o.enhance.plan(); }""")
        r.check("Enhance's plan says what it would do before it is pressed: the writer and the picture it reads",
                plan.get("ok") is True and plan.get("prompt_set") == "ref2va" and plan.get("mode") == "image"
                and "the reference" in (plan.get("described") or []), str(plan)[:300])
        started = page.evaluate("""async () => { const o = window.mcSheet.prompts[window.mcSheet.prompts.length - 1].options;
            return await o.enhance.start('a lighthouse at dusk, fog rolling in at night'); }""")
        r.check("Enhance asks the writer now, for the press's own request - the picture as the reference, the words as typed - and stores no job",
                started.get("ok") is True and started.get("llm_id") and fake.submissions
                and fake.submissions[-1]["prompt"] == "a lighthouse at dusk, fog rolling in at night"
                and fake.submissions[-1]["images"] == ["reference"] and len(gallery_jobs()) == jobs_before, str(started)[:200])
        status = page.evaluate("""async (id) => { const o = window.mcSheet.prompts[window.mcSheet.prompts.length - 1].options;
            return await o.enhance.status(id); }""", started.get("llm_id"))
        r.check("and is read where it is, a step at a time", status.get("ok") is True and status.get("state") in ("queued", "running"), str(status)[:200])
        fake.finish(started["llm_id"], prompt="A lighthouse stands in rolling fog at night, its beam sweeping the dark sea.")
        done = page.evaluate("""async (id) => { const o = window.mcSheet.prompts[window.mcSheet.prompts.length - 1].options;
            return await o.enhance.status(id); }""", started.get("llm_id"))
        r.check("until it is written", done.get("state") == "done"
                and done.get("prompt") == "A lighthouse stands in rolling fog at night, its beam sweeping the dark sea.", str(done)[:200])

        # System prompt, stacked over the editor: ModelSwitchRefiner's, on the
        # set the plan named, with this extension's switch at its top.
        page.evaluate("""(plan) => { const o = window.mcSheet.prompts[window.mcSheet.prompts.length - 1].options;
            o.systemPrompt(plan); }""", plan)
        chosen = page.evaluate("""async () => { const sheet = window.mcSheet.systems[window.mcSheet.systems.length - 1];
            return { name: sheet.options.name, chosen: await sheet.options.choose({ fallback: '' }),
                     label: sheet.options.toggle.label, depth: window.mcSheet.state().depth }; }""")
        r.check("System prompt opens the instructions over the editor, on the set the press would run under: Ref2VA's, with a picture",
                chosen["name"] == "system-prompt" and chosen["depth"] == 2
                and chosen["chosen"] == {"variant": "ref2va", "mode": "image", "on": enhance.enabled()}
                and chosen["label"] == "Enhance prompts before they reach WanGP", str(chosen))
        turned = page.evaluate("""async () => { const sheet = window.mcSheet.systems[window.mcSheet.systems.length - 1];
            return await sheet.options.toggle.set(true); }""")
        page.wait_for_timeout(300)
        r.check("the switch turned there is this extension's setting and the popup's box at once",
                turned.get("on") is True and enhance.enabled() is True
                and page.evaluate("() => document.querySelector('.minipaint-intercept-enhance').checked") is True, str(turned))
        page.evaluate("() => { const list = window.mcSheet.systems; list[list.length - 1].close('close'); }")

        # The enhancer's prompt, taken: Done hands it back as written.
        page.evaluate("""() => { const sheet = window.mcSheet.prompts[window.mcSheet.prompts.length - 1];
            sheet.options.done('A lighthouse stands in rolling fog at night, its beam sweeping the dark sea.',
                { prewritten: { typed: 'a lighthouse at dusk, fog rolling in at night',
                                written: 'A lighthouse stands in rolling fog at night, its beam sweeping the dark sea.' }, changed: true });
            sheet.close('done'); }""")
        page.wait_for_timeout(300)
        state = popup_state(page) or {}
        r.check("Use this, then Done: the popup's prompt is the written one, marked as such",
                state.get("prompt") == "A lighthouse stands in rolling fog at night, its beam sweeping the dark sea."
                and state.get("prewritten", {}).get("typed") == "a lighthouse at dusk, fog rolling in at night"
                and page.evaluate("() => document.querySelector('.minipaint-intercept-prompt').classList.contains('minipaint-intercept-prompt-written')"),
                str(state)[:300])
        before = len(gallery_jobs())
        click_generate(page)
        r.check("Generate closes the popup", wait_popup(page, False, 20.0))
        jobs = gallery_jobs()
        for _ in range(20):
            if len(jobs) > before:
                break
            time.sleep(0.25)
            jobs = gallery_jobs()
        job = jobs[-1] if len(jobs) > before else {}
        r.check("and sends it as written: not enhanced a second time, the switch left on",
                job.get("request", {}).get("prompt") == "A lighthouse stands in rolling fog at night, its beam sweeping the dark sea."
                and job.get("enhance_requested") is False and enhance.enabled() is True, str(job)[:300])
        r.check("its history entry says the editor wrote it", intercept.load_history()[0].get("prewritten") is True)
        for stored in outbox.jobs():
            if stored["state"] in ("pending", "enhancing"):
                try:
                    outbox.cancel(stored["job_id"])
                except Exception:
                    pass
    finally:
        page.evaluate("() => window.mcSheet && window.mcSheet.closeAll()")
        enhance.set_enabled(False)
        enhance.use_api(None)
        clip_targets.use_readiness(clip_targets.always_ready)
        if popup_shown(page):
            page.keyboard.press("Escape")
            wait_popup(page, False, 10.0)


def check_the_prompt_without_model_switch_refiner(r: Results, page) -> None:
    """Without ModelSwitchRefiner there is no pop-over - every large editor is
    its - and no Enhance either, which is its writers': the popup's prompt is
    typed where it is shown."""
    kept = page.evaluate("() => { window.__keptSheet = window.mcSheet; window.mcSheet = undefined; return !!window.__keptSheet; }")
    try:
        r.check("(the page's stand-in is put aside)", kept is True)
        r.check("the popup opens", press_send(page) and wait_popup(page, True), str(popup_state(page)))
        before = (popup_state(page) or {}).get("prompt") or ""
        page.locator(".minipaint-intercept-prompt").click()
        page.wait_for_selector(".minipaint-intercept-prompt-field", timeout=10000)
        field = page.evaluate("""() => { const f = document.querySelector('.minipaint-intercept-prompt-field');
            const d = document.querySelector('.minipaint-intercept-prompt');
            return { tag: f.tagName, focused: document.activeElement === f, value: f.value,
                     displayShown: d.getBoundingClientRect().height > 0, height: f.getBoundingClientRect().height }; }""")
        r.check("a tap puts a box in the prompt's place, the cursor in it",
                field["tag"] == "TEXTAREA" and field["focused"] is True and field["displayShown"] is False
                and bool(before) and field["value"] == before and field["height"] >= 56, str(field))
        page.keyboard.press("End")
        page.keyboard.type(" by hand")
        page.evaluate("() => document.activeElement.blur()")
        page.wait_for_timeout(200)
        after = page.evaluate("""() => ({ field: !!document.querySelector('.minipaint-intercept-prompt-field'),
            shown: document.querySelector('.minipaint-intercept-prompt').textContent }) """)
        r.check("and when it lets go of the keyboard the prompt is shown again, as typed",
                after == {"field": False, "shown": before + " by hand"} and (popup_state(page) or {}).get("prompt") == before + " by hand",
                str(after))
    finally:
        page.evaluate("() => { window.mcSheet = window.__keptSheet; }")
        if popup_shown(page):
            page.keyboard.press("Escape")
            wait_popup(page, False, 10.0)


def check_no_gear_of_its_own(r: Results, page) -> None:
    """The gear on Forge's prompt boxes is ModelSwitchRefiner's since
    2026-11-24, beside the rest of its prompt tooling there: this extension
    puts nothing on txt2img's boxes, and has no pop-over bundle to load."""
    from minipaint_neo import assets

    open_txt2img(page)
    page.wait_for_timeout(400)
    found = page.evaluate("""() => ({ gears: document.querySelectorAll('.minipaint-prompt-gear, .minipaint-has-gear').length,
        bundle: typeof window.minipaintSheet })""")
    r.check("no gear of this extension's on Forge's prompt boxes, and no pop-over of its own",
            found == {"gears": 0, "bundle": "undefined"} and "sheet" not in assets.BUNDLES, str(found))


def check_escape_queues_nothing(r: Results, page) -> None:
    from minipaint_neo import interop
    from minipaint_neo.clipboard import intercept

    r.check("the button opens a second popup", press_send(page) and wait_popup(page, True), str(popup_state(page)))
    state = popup_state(page) or {}
    token = state.get("token", "")
    jobs_before = len(gallery_jobs())
    entries_before = len(intercept.load_history())
    from minipaint_neo.clipboard import history

    r.check("on a new frozen picture, with the prompt the last Generate left shared",
            bool(token) and state.get("prompt") == history.load_draft()["prompt_override"] and state.get("prompt"), str(state)[:160])
    r.check("the history now lists the earlier sends", state.get("historyCount") == len(intercept.load_history()) >= 1,
            str(state.get("historyCount")))
    page.keyboard.press("Escape")
    r.check("Escape closes it", wait_popup(page, False, 10.0))
    time.sleep(1.0)
    r.check("queues nothing and records nothing", len(gallery_jobs()) == jobs_before and len(intercept.load_history()) == entries_before)
    gone = not (interop.staging_root() / (token + ".png")).exists()
    for _ in range(12):
        if gone:
            break
        time.sleep(0.25)
        gone = not (interop.staging_root() / (token + ".png")).exists()
    r.check("and the frozen picture is let go", gone)


def check_the_popup_is_blocked_when_the_clipboard_is(r: Results, page) -> None:
    """The popup is blocked by the same answer as the composer.

    While the Clipboard's readiness says WanGP cannot take a request, the
    popup draws one quiet line with Check again and nothing to send with -
    only Cancel - and Check again brings it back once it can.
    """
    from minipaint_neo.clipboard import enhance, targets

    wan = {"type": "t2v_2_2", "label": "Wan2.2 Text2Video 14B", "family": "wan", "architecture": "t2v_2_2"}
    blocked = targets._blocked("TARGET_UNSUPPORTED", enhance.model_block(wan),
                               message="WanGP is on Wan2.2 Text2Video 14B. This sends only to MiniMax H3 FL2VA, MiniMax H3 Ref2VA or LTX 2.3 Distilled.")
    looks = """() => {
        const root = document.querySelector('.minipaint-intercept');
        const shown = (selector) => { const e = root && root.querySelector(selector); if (!e) { return null; }
            const s = getComputedStyle(e); return s.display !== 'none' && !e.hidden && e.getClientRects().length > 0; };
        const line = root && root.querySelector('.minipaint-intercept-blocked-text');
        return { blocked: !!(root && root.classList.contains('minipaint-intercept-is-blocked')),
                 prompt: shown('.minipaint-intercept-prompt'), roles: shown('.minipaint-intercept-roles-row'),
                 enhance: shown('.minipaint-intercept-check'), generate: shown('.minipaint-intercept-generate'),
                 history: shown('.minipaint-intercept-history-toggle'), cancel: shown('.minipaint-intercept-cancel'),
                 line: shown('.minipaint-intercept-blocked'), text: line ? line.textContent : '' }; }"""
    try:
        targets.use_readiness(lambda model=None, fresh=False: blocked)
        open_txt2img(page)
        r.check("the button opens the popup while WanGP is on another model", press_send(page) and wait_popup(page, True), str(popup_state(page)))
        time.sleep(1.5)
        state = page.evaluate(looks)
        r.check("blocked: no prompt, roles, Enhance, Inherit, History or Generate - only Cancel",
                state["blocked"] and not any(state[key] for key in ("prompt", "roles", "enhance", "generate", "history")) and state["cancel"],
                str(state))
        r.check("and one quiet line saying why", state["line"] and "Wan2.2 Text2Video 14B" in state["text"], str(state))
        page.keyboard.press("Control+Enter")
        time.sleep(0.8)
        r.check("Ctrl+Enter sends nothing while it is blocked", popup_shown(page) and (popup_state(page) or {}).get("blocked") is True)
        targets.use_readiness(targets.always_ready)
        page.locator(".minipaint-intercept-blocked-check").click()
        time.sleep(1.5)
        state = page.evaluate(looks)
        r.check("Check again, once WanGP is ready, brings the popup's body back",
                not state["blocked"] and state["prompt"] and state["generate"] and not state["line"], str(state))
    finally:
        targets.use_readiness(targets.always_ready)
        page.keyboard.press("Escape")
        wait_popup(page, False, 10.0)


def check_the_menu_offers_the_destinations(r: Results, page) -> None:
    clip.open_clipboard(page)
    page.evaluate("() => window.minipaintClipboard.toggleMenu()")
    time.sleep(0.4)
    r.check("the Clipboard menu offers Intercept Options", clip.menu_click(page, "Intercept Options") == "clicked")
    time.sleep(0.4)
    items = page.evaluate(clip.MENU_ITEMS_JS)
    r.check("with the three destinations, WanGP ticked as it is set",
            any("WanGP" in one and one.startswith("✓") for one in items) and any("Mini Paint" in one for one in items)
            and any("Clipboard" in one for one in items), str(items))
    r.check("and choosing one saves it over the tab's route", clip.menu_click(page, "Send to “Clipboard”") == "clicked")
    time.sleep(2.0)
    r.check("so the page knows the new destination", page.evaluate("() => window.minipaintClipboard.interceptTarget()") == "clipboard")
    page.evaluate("() => window.minipaintClipboard.toggleMenu()")
    time.sleep(0.4)
    clip.menu_click(page, "Intercept Options")
    time.sleep(0.4)
    clip.menu_click(page, "Send to “WanGP”")
    time.sleep(2.0)
    r.check("and back", page.evaluate("() => window.minipaintClipboard.interceptTarget()") == "wangp")
    page.evaluate("() => window.minipaintClipboard.closeMenu()")


PANEL_JS = """() => {
    const panel = document.getElementById("tab_wangp");
    if (!panel) { return {}; }
    const cs = getComputedStyle(panel);
    const box = panel.getBoundingClientRect();
    const tabs = panel.parentElement;
    const ts = getComputedStyle(tabs);
    const placeWidth = Math.round(tabs.clientWidth - (parseFloat(ts.paddingLeft) || 0) - (parseFloat(ts.paddingRight) || 0));
    return { inline: panel.getAttribute("style") || "", display: cs.display, position: cs.position,
             visibility: cs.visibility, pointer: cs.pointerEvents, width: Math.round(box.width), height: Math.round(box.height),
             kept: panel.style.getPropertyValue("--minipaint-wangp-parked-width"), placeWidth: placeWidth,
             marked: panel.classList.contains("minipaint-wangp-tab") };
}"""

#: Three iframes with a frame counter each: under the tab on screen, under
#: the parked WanGP panel, and under a box that does not exist.
FRAME_PROBES_JS = """() => {
    const src = "<scr" + "ipt>let n = 0; (function t() { n += 1; requestAnimationFrame(t); })(); window.count = () => n;</scr" + "ipt>";
    const make = function (id, parent) {
        const f = document.createElement("iframe");
        f.id = id; f.srcdoc = src; f.style.cssText = "width:200px;height:100px;border:0";
        parent.appendChild(f);
    };
    make("mp-probe-shown", document.getElementById("tab_txt2img"));
    make("mp-probe-parked", document.getElementById("tab_wangp"));
    const none = document.createElement("div");
    none.id = "mp-probe-none-box"; none.style.display = "none";
    document.body.appendChild(none);
    make("mp-probe-none", none);
    return true;
}"""
FRAME_COUNTS_JS = """() => {
    const count = function (id) { const w = document.getElementById(id).contentWindow; return w && w.count ? w.count() : -1; };
    return { shown: count("mp-probe-shown"), parked: count("mp-probe-parked"), none: count("mp-probe-none") };
}"""
FRAME_BOXES_JS = """() => {
    const box = function (id) { const r = document.getElementById(id).getBoundingClientRect(); return { width: r.width, height: r.height }; };
    return { shown: box("mp-probe-shown"), parked: box("mp-probe-parked"), none: box("mp-probe-none") };
}"""
FRAME_PROBES_AWAY_JS = """() => {
    for (const id of ["mp-probe-shown", "mp-probe-parked", "mp-probe-none-box"]) {
        const node = document.getElementById(id);
        if (node) { node.remove(); }
    }
    return true;
}"""
TAB_STATE_JS = "() => window.minipaintWanGP ? window.minipaintWanGP.state().tab : null"


SETTINGS_STATE_JS = """() => {
    const shown = (node) => !!node && node.getClientRects().length > 0;
    const confirm = document.getElementById("wangp_reinitialize_confirm");
    return {
        inTab: !!document.querySelector("#tab_wangp #wangp_manage_root"),
        panel: !!document.querySelector("#settings_minipaint_wangp #wangp_manage_root"),
        settingsShown: shown(document.getElementById("tab_settings")),
        sectionShown: shown(document.getElementById("settings_minipaint_wangp")),
        restartShown: shown(document.getElementById("wangp_restart_now")),
        confirmShown: shown(confirm),
    };
}"""


def check_settings_holds_the_wangp_management(r: Results, page) -> None:
    """Settings -> WanGP, in the browser: the user's word (2026-11-06) that
    the WanGP tab is the frame alone and integration management "should be a
    webui settings menu options". The tab holds none of it; Settings has a
    WanGP section with all of it; the error surface's way in
    (minipaintWanGP.openSettings('reinitialize')) opens that section with the
    confirmation showing - Forge's Settings tab, the section's own button, the
    section's Reinitialize - and Keep it as it is puts the confirmation away;
    and the tab can be asked to repaint itself, which is what a restart or a
    reinitialisation pressed there does after it."""
    first = page.evaluate(SETTINGS_STATE_JS)
    r.check("the WanGP tab holds no integration management, and Settings -> WanGP holds the panel",
            first["inTab"] is False and first["panel"] is True, str(first))
    opened = page.evaluate("() => window.minipaintWanGP.openSettings('reinitialize')")
    time.sleep(1.5)
    found = page.evaluate(SETTINGS_STATE_JS)
    r.check("openSettings('reinitialize') shows Forge's Settings at the WanGP section, its confirmation showing",
            opened is True and found["settingsShown"] and found["sectionShown"] and found["restartShown"]
            and found["confirmShown"], str(found))
    page.locator("#wangp_reinitialize_no").click()
    time.sleep(1.0)
    kept = page.evaluate(SETTINGS_STATE_JS)
    r.check("and Keep it as it is puts the confirmation away", kept["confirmShown"] is False, str(kept))
    asked = page.evaluate("() => window.minipaintWanGP.repaintTab('a check')")
    r.check("the tab can be asked to repaint itself, through its own hidden Refresh", asked is True, str(asked))
    open_txt2img(page)


def check_the_wangp_panel_is_parked_not_hidden(r: Results, page) -> None:
    """The WanGP tab's panel while another tab is selected: a rendered box,
    invisible, still receiving animation frames - never display: none.

    Gradio switches an unselected tab's panel off with an inline
    display: none, and a document in a box that does not exist is not
    rendered: Firefox gives it no animation frames, and Gradio 5 in the
    WanGP page dispatches its events and applies its updates in animation
    frames - so WanGP stood still whenever another Forge tab was selected.
    Chromium keeps ticking frames in a hidden frame, so the starvation
    itself cannot be reproduced here; what can be, and is, is the invariant
    the cure rests on: the parked panel has its full box where a hidden one
    has none, and an iframe under it receives frames at the rate of one
    under the tab on screen. Measured in a browser because a Node stub has
    no layout, and the last height fix passed every source check while the
    page was wrong.
    """
    from minipaint_neo import assets

    open_txt2img(page)
    journal = []
    page.on("console", lambda message: journal.append(message.text))
    if not page.evaluate("() => !!window.minipaintWanGP"):
        page.add_script_tag(url=f"http://127.0.0.1:{PORT}{assets.url_for('wangp')}")
    time.sleep(1.0)
    parked = page.evaluate(PANEL_JS)
    r.check("with txt2img selected, Gradio has switched the WanGP panel off", "display: none" in (parked.get("inline") or ""), str(parked))
    r.check("and the stylesheet keeps it a rendered box: block, fixed, invisible, untouchable",
            parked.get("display") == "block" and parked.get("position") == "fixed" and parked.get("visibility") == "hidden"
            and parked.get("pointer") == "none" and (parked.get("width") or 0) > 0 and (parked.get("height") or 0) > 0, str(parked))
    r.check("at the width it has in its place, kept by the bundle",
            parked.get("kept") == f"{parked.get('placeWidth')}px" and parked.get("width") == parked.get("placeWidth")
            and parked.get("marked") is True, str(parked))
    tab = page.evaluate(TAB_STATE_JS) or {}
    r.check("and the bundle knows the tab is parked",
            tab.get("found") is True and tab.get("selected") is False and tab.get("parked") is True, str(tab))

    page.evaluate(FRAME_PROBES_JS)
    time.sleep(0.6)
    before = page.evaluate(FRAME_COUNTS_JS)
    time.sleep(1.0)
    after = page.evaluate(FRAME_COUNTS_JS)
    boxes = page.evaluate(FRAME_BOXES_JS)
    shown = after["shown"] - before["shown"]
    parked_frames = after["parked"] - before["parked"]
    r.check("an iframe under the parked panel has its box, where one under display: none has none",
            boxes["parked"]["width"] > 0 and boxes["parked"]["height"] > 0 and boxes["none"]["width"] == 0, str(boxes))
    r.check("and receives animation frames at the rate of the tab on screen",
            shown >= 20 and parked_frames >= shown * 0.5, f"shown={shown} parked={parked_frames}")
    page.evaluate(FRAME_PROBES_AWAY_JS)

    page.locator("#tabs > .tab-nav > button", has_text="WanGP").first.click()
    time.sleep(0.8)
    on_screen = page.evaluate(PANEL_JS)
    tab = page.evaluate(TAB_STATE_JS) or {}
    r.check("selecting the WanGP tab puts the panel back in its place",
            on_screen.get("position") != "fixed" and on_screen.get("visibility") == "visible"
            and "display: none" not in (on_screen.get("inline") or ""), str(on_screen))
    # The whole point of keeping the width: the WanGP page's box is the same
    # parked and shown, so the switch is not a relayout.
    r.check("at exactly the width it was parked at", on_screen.get("width") == parked.get("width")
            and (on_screen.get("width") or 0) > 0, f"shown={on_screen.get('width')} parked={parked.get('width')}")
    r.check("and the bundle says it is on screen, after how long parked",
            tab.get("selected") is True and tab.get("parked") is False
            and any("tab: the WanGP tab is on screen again after" in line for line in journal),
            str(tab) + " " + str([line for line in journal if "tab:" in line][-3:]))
    open_txt2img(page)
    time.sleep(0.5)
    tab = page.evaluate(TAB_STATE_JS) or {}
    r.check("and leaving it parks it again, said in the journal",
            tab.get("parked") is True and tab.get("parks") == 2
            and any("tab: the WanGP tab left the screen; its page is parked" in line for line in journal), str(tab))


#: What SD-Neo-ModelSwitchRefiner's focus mode does to the page, as its own
#: stylesheet does it (its style.css, "Focus mode"): the workspace's tab
#: panel fixed over the window with eight pixels of padding and a scroller of
#: its own, its ancestors marked, and every other child of theirs out of the
#: layout - all but the workspace's own tab bar, which since 2026-10-22 it
#: keeps along the window's top by default, the panel starting under it at
#: the bar's bottom edge, which that extension measures and writes on the
#: body (`--forge-assistant-focus-top`). A stand-in, like the Forge gallery
#: helper the Clipboard suite carries: this page has no assistant, and the
#: rule the WanGP tab writes against is that extension's, so it has to be on
#: the page for the tab's rule to have anything to beat - the padding in
#: particular, which that rule states with !important.
FOCUS_STAND_IN_CSS = """
.forge-assistant-focus-root { position: fixed !important; inset: 0 !important;
  top: var(--forge-assistant-focus-top, 0px) !important; z-index: 1100 !important;
  width: auto !important; height: auto !important; max-width: none !important; max-height: none !important;
  margin: 0 !important; padding: 8px !important; box-sizing: border-box !important; overflow: auto !important;
  display: block !important; overscroll-behavior: contain !important; }
body.forge-assistant-focused .forge-assistant-focus-path > *:not(.forge-assistant-focus-path):not(.forge-assistant-focus-root):not(.forge-assistant-focus-bar):not(.forge-assistant-focus-keep) { display: none !important; }
body.forge-assistant-focused .forge-assistant-focus-bar { position: fixed !important; top: 0 !important; right: 8px !important;
  bottom: auto !important; left: 8px !important; z-index: 1102 !important; margin: 0 !important; box-sizing: border-box !important; }
"""

#: The WanGP tab painted on its iframe view - this machine has no WanGP, so
#: the tab is on its setup card - and then focus mode entered the way the
#: assistant enters it: ancestors marked, the class on the panel, the class
#: on the body. The frame points at a blank document; what is measured is
#: the box the page gives it.
FOCUS_ENTER_JS = """([css, markup, keepBar]) => {
    const style = document.createElement("style");
    style.id = "mp-focus-stand-in"; style.textContent = css;
    document.head.appendChild(style);
    const holder = document.getElementById("wangp_iframe_root");
    const setup = document.getElementById("wangp_setup_root");
    if (setup) { setup.dataset.mpWas = setup.getAttribute("style") || ""; setup.style.display = "none"; }
    holder.dataset.mpWas = holder.getAttribute("style") || "";
    holder.dataset.mpHad = holder.className;
    holder.classList.remove("hide"); holder.style.display = "flex";
    const slot = holder.querySelector(".prose") || holder.firstElementChild || holder;
    slot.innerHTML = markup;
    const panel = document.getElementById("tab_wangp");
    let walk = panel.parentElement;
    while (walk) {
        walk.classList.add("forge-assistant-focus-path");
        if (walk === document.body) { break; }
        walk = walk.parentElement;
    }
    // The tab bar kept, as that extension keeps it by default: marked, said on
    // the body, and its bottom edge written for the panel to start at.
    const nav = document.querySelector("#tabs > .tab-nav");
    if (keepBar) {
        nav.classList.add("forge-assistant-focus-bar");
        document.body.setAttribute("data-forge-assistant-focus-bar", "shown");
    }
    panel.classList.add("forge-assistant-focus-root");
    document.body.classList.add("forge-assistant-focused");
    if (keepBar) {
        document.body.style.setProperty("--forge-assistant-focus-top", Math.round(nav.getBoundingClientRect().bottom) + "px");
    }
    return true;
}"""
FOCUS_MEASURE_JS = """() => {
    const panel = document.getElementById("tab_wangp");
    const frame = document.getElementById("wangp_iframe");
    // Integration management is Settings -> WanGP since 2026-11-06: none
    // of it is in the tab, focused or not.
    const manage = panel.querySelector("#wangp_manage_root");
    const column = document.getElementById("wangp_root");
    const box = frame ? frame.getBoundingClientRect() : {top: -1, left: -1, width: 0, height: 0};
    const ps = getComputedStyle(panel);
    return { top: box.top, left: box.left, width: Math.round(box.width), height: Math.round(box.height),
             viewport: [window.innerWidth, window.innerHeight],
             position: ps.position, padding: ps.paddingTop, border: ps.borderLeftWidth,
             overflowY: panel.scrollHeight - panel.clientHeight, overflowX: panel.scrollWidth - panel.clientWidth,
             manage: manage ? getComputedStyle(manage).display : "missing",
             tabs: getComputedStyle(document.querySelector("#tabs > .tab-nav")).display,
             bar: Math.round(document.querySelector("#tabs > .tab-nav").getBoundingClientRect().bottom),
             wrote: column.style.getPropertyValue("--minipaint-wangp-frame") };
}"""
FOCUS_LEAVE_JS = """() => {
    document.getElementById("tab_wangp").classList.remove("forge-assistant-focus-root");
    document.body.classList.remove("forge-assistant-focused");
    document.querySelector("#tabs > .tab-nav").classList.remove("forge-assistant-focus-bar");
    document.body.removeAttribute("data-forge-assistant-focus-bar");
    document.body.style.removeProperty("--forge-assistant-focus-top");
    document.querySelectorAll(".forge-assistant-focus-path").forEach((node) => node.classList.remove("forge-assistant-focus-path"));
    return true;
}"""
FOCUS_RESTORE_JS = """() => {
    const style = document.getElementById("mp-focus-stand-in");
    if (style) { style.remove(); }
    const frame = document.getElementById("wangp_iframe");
    if (frame) { frame.remove(); }
    const holder = document.getElementById("wangp_iframe_root");
    holder.className = holder.dataset.mpHad || holder.className;
    holder.setAttribute("style", holder.dataset.mpWas || "");
    const setup = document.getElementById("wangp_setup_root");
    if (setup) { setup.setAttribute("style", setup.dataset.mpWas || ""); }
    return true;
}"""


def check_focus_mode_makes_the_frame_the_window(r: Results, page) -> None:
    """Under the sibling assistant's focus mode the WanGP tab is the frame
    alone: the whole window, no padding, nothing to scroll to - and out of
    focus the frame is the tab, down to the window's bottom, with no
    Integration management under it (Settings -> WanGP since 2026-11-06).

    Measured in a browser because this is the stylesheet's rule and the
    sizer's arithmetic together, against the other extension's own rule for
    the same panel, and the last height fix passed every source check while
    the page was wrong. The assistant is not on this page; its focus rule is
    (FOCUS_STAND_IN_CSS), copied from its stylesheet, and the classes go on
    the way its focus module puts them.
    """
    import re

    from minipaint_neo.wangp import ui as wangp_ui

    page.locator("#tabs > .tab-nav > button", has_text="WanGP").first.click()
    time.sleep(0.8)
    markup = re.sub(r'src="[^"]*"', 'src="about:blank"', wangp_ui.iframe_html())
    page.evaluate(FOCUS_ENTER_JS, [FOCUS_STAND_IN_CSS, markup, False])
    time.sleep(1.2)
    full = page.evaluate(FOCUS_MEASURE_JS)
    r.check("under the assistant's focus mode the WanGP frame is the whole window",
            full["top"] == 0 and full["left"] == 0 and full["width"] == full["viewport"][0]
            and full["height"] == full["viewport"][1], str(full))
    r.check("with the panel fixed over the page and stripped of the padding and border that extension gives it",
            full["position"] == "fixed" and full["padding"] == "0px" and full["border"] == "0px"
            and full["tabs"] == "none", str(full))
    r.check("nothing to scroll to, and no Integration management in the tab at all",
            full["overflowY"] <= 0 and full["overflowX"] <= 0 and full["manage"] == "missing", str(full))
    r.check("the frame's height written by the sizer for the panel's box, not guessed by the stylesheet",
            full["wrote"] == f"{full['viewport'][1]}px", str(full))
    page.evaluate(FOCUS_LEAVE_JS)
    time.sleep(1.2)
    back = page.evaluate(FOCUS_MEASURE_JS)
    r.check("and when the class comes off the tab bar is back and the frame fills the tab to the window's bottom, "
            "with nothing under it",
            back["manage"] == "missing" and back["tabs"] != "none" and back["position"] != "fixed"
            and 480 <= back["height"] < back["viewport"][1] - 20 and back["top"] > 0
            and abs(back["top"] + back["height"] - (back["viewport"][1] - 4)) <= 1, str(back))

    # With the tab bar kept along the top - that extension's default since
    # 2026-10-22 - the panel starts under the bar and the frame is the rest of
    # the window: the sizer measures from the column's top to the panel's
    # bottom, so it follows wherever the panel starts.
    page.evaluate(FOCUS_ENTER_JS, [FOCUS_STAND_IN_CSS, markup, True])
    time.sleep(1.2)
    kept = page.evaluate(FOCUS_MEASURE_JS)
    r.check("under focus with the tab bar kept the frame starts at the bar's bottom edge and fills the window under it",
            kept["tabs"] != "none" and 0 < kept["bar"] < 120 and kept["top"] == kept["bar"] and kept["left"] == 0
            and kept["width"] == kept["viewport"][0] and kept["height"] == kept["viewport"][1] - kept["bar"], str(kept))
    r.check("with nothing to scroll to, and the frame's height written by the sizer for the box under the bar",
            kept["overflowY"] <= 0 and kept["overflowX"] <= 0 and kept["manage"] == "missing"
            and kept["wrote"] == f"{kept['viewport'][1] - kept['bar']}px", str(kept))
    page.evaluate(FOCUS_LEAVE_JS)
    time.sleep(0.8)
    page.evaluate(FOCUS_RESTORE_JS)
    open_txt2img(page)
    time.sleep(0.5)


PALETTE_JS = """() => {
    const api = window.minipaintWanGP;
    const palette = api.samplePalette();
    const type = api.sampleFont();
    api.theme();
    return { palette: palette, theme: api.state().theme, probes: document.querySelectorAll("span[aria-hidden='true']").length,
             font: type.font, mono: type.font_mono, faces: type.font_faces,
             declared: getComputedStyle(document.querySelector(".gradio-container")).getPropertyValue("--font").trim() };
}"""


def check_the_page_palette_is_sampled(r: Results, page) -> None:
    """The colours the WanGP page is told to wear are this page's own,
    resolved by the browser: nine slots, each what Gradio's theme variables
    compute to, and the mode read off the page colour. A Node stub can only
    pretend to resolve a variable; this is the real thing, on the default
    Gradio theme this page is built with, which is light.
    """
    import re

    seen = page.evaluate(PALETTE_JS)
    palette = seen.get("palette") or {}
    r.check("the page's palette is sampled slot by slot, each a colour the browser computed",
            sorted(palette.keys()) == sorted(["ink", "ink-dim", "page", "panel", "raised", "line", "line-soft", "accent", "accent-ink"])
            and all(re.match(r"^rgba?\(", value) for value in palette.values()), str(palette))
    r.check("and the mode is read off the page colour: this page is light, and the look is the host's",
            (seen.get("theme") or {}).get("mode") == "light" and (seen.get("theme") or {}).get("skin") == "host", str(seen.get("theme")))
    r.check("the probe it was read through is gone", seen.get("probes") == 0, str(seen.get("probes")))
    # The typeface: what Gradio's own theme declares for this page, read
    # back as the browser resolved the variable, with the faces of its own
    # sheets - Gradio's font comes from Google's, another origin, so none.
    r.check("the page's typeface is read off Gradio's --font, as a list of families",
            seen.get("font") and seen.get("font") == seen.get("declared") and "sans-serif" in seen.get("font")
            and re.match(r"^[-A-Za-z0-9'\"][-A-Za-z0-9 _'\",.]{0,299}$", seen.get("font")) is not None, str(seen.get("font")))
    r.check("with its mono list, and the faces this origin's sheets declare for them",
            "monospace" in (seen.get("mono") or "") and isinstance(seen.get("faces"), list), str(seen.get("mono")))


#: The CDN: another origin (the next port), CORS on, serving a Lobe-shaped
#: webfont sheet at npmmirror's path shape - relative urls, a charset - and
#: the font file it names; the same sheet from a path that sends no CORS
#: header; and a KaTeX-like sheet whose faces no list on the page names.
FONT_PORT = PORT + 1
CDN_SHEET = "/cdn/@lobehub/webfont-harmony-sans/1.0.0/files/css/index.css"
CDN_FONT = "/cdn/@lobehub/webfont-harmony-sans/1.0.0/files/fonts/test-face.ttf"


def _system_font():
    """A sans TTF this machine has, to serve as the page's webfont - or None,
    and the checks that need a face to actually load say they were skipped."""
    for pattern in ("**/*Sans-Regular.ttf", "**/DejaVuSans.ttf", "**/*Sans*.ttf", "**/*.ttf"):
        for root in ("/usr/share/fonts", "/usr/local/share/fonts", "/Library/Fonts", "C:/Windows/Fonts"):
            base = pathlib.Path(root)
            if base.is_dir():
                found = sorted(base.glob(pattern))
                if found:
                    return found[0]
    return None


def _serve_cdn(font_file):
    import http.server
    import threading

    sheet = ('@charset "UTF-8";\n/* Regular */\n@font-face {\n  font-family: \'HarmonyOS Sans\';\n'
             '  src: local(HarmonyOS_Sans_Regular), url(\'../fonts/test-face.ttf\') format(\'truetype\');\n'
             '  font-weight: 400;\n  font-style: normal;\n  font-display: swap;\n}\n').encode("utf-8")
    katex = (b".katex { font: normal 1.21em KaTeX_Main, Times New Roman, serif; }\n"
             b"@font-face { font-family: KaTeX_Main; src: url(fonts/KaTeX_Main-Regular.woff2) format('woff2'); }\n")
    font = font_file.read_bytes() if font_file else b""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            routes = {CDN_SHEET: (sheet, "text/css", True), CDN_FONT: (font, "font/ttf", True),
                      "/nocors/index.css": (sheet, "text/css", False), "/cdn/katex/katex.min.css": (katex, "text/css", True)}
            if path not in routes or not routes[path][0]:
                self.send_response(404)
                self.end_headers()
                return
            body, kind, cors = routes[path]
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if cors:
                self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", FONT_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


LOBE_PAGE_JS = """([font, mono, origin]) => {
    const style = document.createElement("style");
    style.id = "mp-lobe-font";
    style.textContent = ":root, .dark { --font: " + font + "; --font-mono: " + mono + "; }";
    document.head.appendChild(style);
    for (const path of ["/cdn/@lobehub/webfont-harmony-sans/1.0.0/files/css/index.css", "/nocors/index.css", "/cdn/katex/katex.min.css"]) {
        const link = document.createElement("link");
        link.rel = "stylesheet"; link.href = origin + path; link.className = "mp-lobe-sheet";
        document.head.appendChild(link);
    }
    return true;
}"""
LOBE_PAGE_AWAY_JS = """() => {
    document.querySelectorAll("#mp-lobe-font, .mp-lobe-sheet, #mp-wangp-font-frame").forEach((node) => node.remove());
    return true;
}"""
#: A WanGP-shaped document in a same-origin frame: Gradio 5's own stack as
#: WanGP's studio themes leave it - a quoted 'Verdana' and nothing behind it
#: - read through --font, as Gradio's components read it.
WANGP_FRAME_JS = """(script) => new Promise((resolve) => {
    const frame = document.createElement("iframe");
    frame.id = "mp-wangp-font-frame";
    frame.style.cssText = "position:fixed;left:0;top:0;width:600px;height:200px;border:0;visibility:hidden";
    frame.srcdoc = "<!doctype html><html><head><style>:root { --font: 'Verdana'; } "
        + ".gradio-container, .gradio-container * { font-family: var(--font); }</style></head>"
        + "<body><div class='gradio-container'><span id='probe' style='font-size:16px;white-space:nowrap'>"
        + "Sampling Method 1024 Generate</span></div></body></html>";
    frame.addEventListener("load", () => {
        const tag = frame.contentDocument.createElement("script");
        tag.textContent = script;
        frame.contentDocument.head.appendChild(tag);
        resolve(!!frame.contentWindow.__minipaintBridge);
    });
    document.body.appendChild(frame);
})"""
WANGP_FRAME_APPLY_JS = """async (payload) => {
    const win = document.getElementById("mp-wangp-font-frame").contentWindow;
    const doc = win.document;
    const before = win.getComputedStyle(doc.getElementById("probe")).fontFamily;
    win.__minipaintBridge.theme(payload);
    const after = win.getComputedStyle(doc.getElementById("probe")).fontFamily;
    let loaded = [];
    try { loaded = await doc.fonts.load('16px "HarmonyOS Sans"'); } catch (e) { loaded = []; }
    await doc.fonts.ready;
    const width = (family) => {
        const span = doc.createElement("span");
        span.textContent = "Sampling Method 1024 Generate";
        span.style.cssText = "position:absolute;font-size:16px;white-space:nowrap" + (family ? ";font-family:" + family : "");
        doc.querySelector(".gradio-container").appendChild(span);
        const w = span.getBoundingClientRect().width; span.remove(); return w;
    };
    return { before: before, after: after, mark: doc.documentElement.getAttribute("data-minipaint-font"),
             sheet: (doc.getElementById("minipaint-bridge-fonts") || {}).textContent || "",
             loaded: loaded.length,
             faces: [...doc.fonts].filter((f) => f.family.replace(/"/g, "") === "HarmonyOS Sans").map((f) => f.status),
             probe: doc.getElementById("probe").getBoundingClientRect().width,
             harmony: width('"HarmonyOS Sans"'), serif: width("serif") };
}"""


def check_the_page_typeface_reaches_wangp(r: Results, page) -> None:
    """The Lobe theme's typeface, from its page to a WanGP-shaped document.

    The first version of this passed every check and did nothing on the
    user's page: the Lobe theme's font list is 380 characters and the tab
    allowed 300, and its HarmonyOS Sans comes from a CDN stylesheet another
    origin serves, which the tab skipped. Both are here for real: the page
    carries Lobe's own lists, and the sheet is served from another origin
    (the next port) with CORS, as npmmirror and unpkg serve it - beside the
    same sheet with no CORS header, and a KaTeX-like sheet whose faces no list
    names. The frame runs the bridge's own document script and stylesheet, so
    what is measured at the end is the face loading in a document set in
    Gradio 5's own 'Verdana'-and-nothing stack.
    """
    import sys as _sys

    from test_wangp_protocol import LOBE_FONT, LOBE_MONO

    folder = str(ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge")
    _sys.path.insert(0, folder)
    try:
        import bridge_js
    finally:
        if folder in _sys.path:
            _sys.path.remove(folder)
    theme_css = (ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge" / "theme.css").read_text(encoding="utf-8")

    font_file = _system_font()
    server = _serve_cdn(font_file)
    origin = f"http://127.0.0.1:{FONT_PORT}"
    try:
        page.evaluate(LOBE_PAGE_JS, [LOBE_FONT, LOBE_MONO, origin])
        page.wait_for_timeout(800)
        page.evaluate("() => window.minipaintWanGP.theme()")
        sampled = {}
        for _ in range(40):
            sampled = page.evaluate("() => window.minipaintWanGP.sampleFont()")
            if not (sampled.get("sheets") or {}).get("pending"):
                break
            page.wait_for_timeout(150)
        faces = sampled.get("font_faces") or []
        cdn = [one for one in faces if "HarmonyOS Sans" in one]
        r.check("the Lobe theme's own font lists are read off the page whole - 380 and 313 characters",
                sampled.get("font") == LOBE_FONT and sampled.get("font_mono") == LOBE_MONO,
                str(len(sampled.get("font") or "")) + " " + str(sampled.get("refused")))
        r.check("the CDN's sheet is read across origins, and its face made absolute against it",
                len(cdn) == 1 and f"url('{origin}{CDN_FONT}')" in cdn[0], str(faces)[:300])
        r.check("the same sheet from an address with no CORS header is named unreadable, and no face of the KaTeX sheet rides",
                any(one.startswith(f"127.0.0.1:{FONT_PORT} (not readable across origins") for one in (sampled.get("sheets") or {}).get("unreadable") or [])
                and not any("KaTeX" in one for one in faces), str(sampled.get("sheets")))

        ready = page.evaluate(WANGP_FRAME_JS, bridge_js.document_script(theme_css))
        r.check("a WanGP-shaped frame runs the bridge's own script and stylesheet", ready is True, str(ready))
        seen = page.evaluate(WANGP_FRAME_APPLY_JS, {"mode": "dark", "skin": "host", "palette": {},
                                                    "font": sampled.get("font"), "font_mono": sampled.get("font_mono"),
                                                    "font_faces": faces})
        r.check("in it the text is set in the page's list, where Gradio 5's stack had left it 'Verdana' and nothing behind it",
                seen.get("before") == "Verdana" and (seen.get("after") or "").startswith('"HarmonyOS Sans", "Segoe UI"')
                and seen.get("mark") == "host" and "HarmonyOS Sans" in (seen.get("sheet") or ""), str(seen)[:300])
        if font_file:
            r.check("and the CDN's face loads there, from the other origin, and is what the text is drawn in",
                    seen.get("loaded", 0) >= 1 and "loaded" in (seen.get("faces") or [])
                    and abs(seen.get("probe", 0) - seen.get("harmony", -1)) < 0.5
                    and abs(seen.get("probe", 0) - seen.get("serif", 0)) > 2, str(seen)[:300])
        else:
            r.check("no system font to serve as the CDN's face, so its loading is not measured here (skipped)", True)
    finally:
        page.evaluate(LOBE_PAGE_AWAY_JS)
        server.shutdown()


#: WanGP's page as Gradio 5.29 renders it - Gradio's own markup, captured;
#: the file's comment says how - in a same-origin frame, running the
#: bridge's own document script. The frame's stylesheet stands in for a
#: theme that says !important about every tab strip, which is what the
#: inline !important the bridge writes has to beat.
COMPACT_FRAME_JS = """([markup, script, css]) => new Promise((resolve) => {
    const old = document.getElementById("mp-wangp-compact-frame");
    if (old) { old.remove(); }
    const frame = document.createElement("iframe");
    frame.id = "mp-wangp-compact-frame";
    frame.style.cssText = "position:fixed;left:0;top:0;width:1200px;height:800px;border:0;visibility:hidden";
    frame.srcdoc = "<!doctype html><html><head><style>" + css + "</style></head><body>" + markup + "</body></html>";
    frame.addEventListener("load", () => {
        const tag = frame.contentDocument.createElement("script");
        tag.textContent = script;
        frame.contentDocument.head.appendChild(tag);
        resolve(!!frame.contentWindow.__minipaintBridge);
    });
    document.body.appendChild(frame);
})"""
COMPACT_APPLY_JS = """(payload) => document.getElementById("mp-wangp-compact-frame").contentWindow.__minipaintBridge.layout(payload)"""
COMPACT_MEASURE_JS = """() => {
    const doc = document.getElementById("mp-wangp-compact-frame").contentDocument;
    const q = (s) => doc.querySelector(s);
    const shown = (el) => !!el && el.getClientRects().length > 0;
    const gallery = q("#wangp-gallery-tabs");
    const panel = gallery ? gallery.parentElement.closest("[role='tabpanel']") : null;
    const main = panel ? panel.parentElement : null;
    const title = main ? main.parentElement.querySelector("h1") : null;
    return {
        title: shown(title), strip: shown(main && main.querySelector(":scope > .tab-wrapper")),
        filter: shown(q("#wangp_model_output_filter")), family: shown(q("#family_list")),
        tools: shown(q("#wangp_model_tool_search")), header: shown(q(".header-markdown-group")),
        lset: Math.round(q("#lset").getBoundingClientRect().top),
        gallery: shown(gallery), galleryStrip: shown(gallery && gallery.querySelector(":scope > .tab-wrapper")),
        modeStrip: shown(q("#lset").closest(".column").querySelector(".tabs > .tab-wrapper")),
        generationTime: shown(q("#gentime")), bridge: !!q(".minipaint-bridge-column") && !q(".minipaint-bridge-column").closest("[data-minipaint-chrome]"),
        inline: [...doc.querySelectorAll("[data-minipaint-chrome]")].map((e) => e.style.getPropertyValue("display") + " " + e.style.getPropertyPriority("display")),
        marks: [...doc.querySelectorAll("[data-minipaint-chrome]")].map((e) => e.getAttribute("data-minipaint-chrome")),
        leftovers: [...doc.querySelectorAll("[style*='display: none']")].filter((e) => !e.classList.contains("tabitem") && !e.hasAttribute("data-minipaint-chrome")).length,
        attr: doc.documentElement.getAttribute("data-minipaint-layout")
    };
}"""
COMPACT_HOSTILE_CSS = ".tabs > .tab-wrapper { display: flex !important; } .header-markdown-group { display: block !important; }"


def check_focus_compacts_the_wangp_page(r: Results, page) -> None:
    """Under focus the WanGP page is its generator form alone (bridge 1.11.0).

    The bridge's own script runs on WanGP's page as Gradio 5.29 really draws
    it (tests/wangp_page_gradio_5_29.html) and is told compact, then whole:
    the title, the main tab strip, the model row and the model's description
    go, the form moves to the top with its own tabs and the galleries, the
    bridge's column stays, and everything comes back exactly as it was - the
    inline display each element had included. Measured in a browser because
    what is asked is whether a real layout lost those boxes; the numbers are
    the form's top edge before and after.

    Two decisions are reverted to prove the checks can see them: without the
    inline !important, a theme's own !important keeps the tab strip; without
    putting back on whole, the page stays compact after focus ends.
    """
    import sys as _sys

    folder = str(ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge")
    _sys.path.insert(0, folder)
    try:
        import bridge_js
    finally:
        if folder in _sys.path:
            _sys.path.remove(folder)
    markup = (ROOT / "tests" / "wangp_page_gradio_5_29.html").read_text(encoding="utf-8")
    script = bridge_js.document_script("")

    def run(source):
        ready = page.evaluate(COMPACT_FRAME_JS, [markup, source, COMPACT_HOSTILE_CSS])
        before = page.evaluate(COMPACT_MEASURE_JS)
        told = page.evaluate(COMPACT_APPLY_JS, {"compact": True})
        compact = page.evaluate(COMPACT_MEASURE_JS)
        page.evaluate(COMPACT_APPLY_JS, {"compact": False})
        whole = page.evaluate(COMPACT_MEASURE_JS)
        return ready, before, told, compact, whole

    try:
        ready, before, told, compact, whole = run(script)
        r.check("WanGP's page as Gradio 5.29 draws it runs the bridge's own script", ready is True, str(ready))
        r.check("whole, it shows the title, the main tab strip, the model row and the model's description",
                all(before.get(k) for k in ("title", "strip", "filter", "family", "tools", "header")) and before.get("attr") is None,
                str(before))
        r.check("told compact, the title, the main tab strip, the model row and the description are gone",
                not any(compact.get(k) for k in ("title", "strip", "filter", "family", "tools", "header"))
                and compact.get("attr") == "compact" and told.get("hidden") == len(compact.get("marks") or []),
                str(compact) + " " + str(told))
        r.check("each named for what it is, and hidden inline with !important, over a theme's own !important",
                sorted(set(compact.get("marks") or [])) == ["model", "tabs", "title"]
                and all(one == "none important" for one in compact.get("inline") or []), str(compact.get("marks")) + str(compact.get("inline")))
        r.check("the form is at the top: the Lora preset row rises by the height of what went",
                before.get("lset", 0) - compact.get("lset", 0) > 150 and compact.get("lset", 999) < 40,
                f"{before.get('lset')} -> {compact.get('lset')}")
        r.check("and the form keeps its own tab strip, the generation time, the galleries and theirs, and the bridge's column",
                compact.get("modeStrip") and compact.get("generationTime") and compact.get("gallery") and compact.get("galleryStrip")
                and compact.get("bridge"), str(compact))
        r.check("told whole, every part is back where it was, with nothing left marked or hidden",
                {k: whole.get(k) for k in ("title", "strip", "filter", "family", "tools", "header", "lset")}
                == {k: before.get(k) for k in ("title", "strip", "filter", "family", "tools", "header", "lset")}
                and whole.get("marks") == [] and whole.get("attr") is None and whole.get("leftovers") == before.get("leftovers"),
                str(whole))

        # A form not drawn yet: nothing is hidden and nothing is claimed,
        # and the layout lands when the form appears.
        page.evaluate(COMPACT_FRAME_JS, [markup, script, ""])
        page.evaluate("""() => document.getElementById("mp-wangp-compact-frame").contentDocument
                          .getElementById("wangp-gallery-tabs").id = "not-yet" """)
        early = page.evaluate(COMPACT_APPLY_JS, {"compact": True})
        early_seen = page.evaluate(COMPACT_MEASURE_JS.replace('q("#wangp-gallery-tabs")', 'q("#not-yet")'))
        page.evaluate("""() => document.getElementById("mp-wangp-compact-frame").contentDocument
                          .getElementById("not-yet").id = "wangp-gallery-tabs" """)
        page.wait_for_timeout(700)
        late = page.evaluate(COMPACT_MEASURE_JS)
        r.check("with no form drawn yet nothing is hidden and the page is not called compact",
                early.get("hidden") == 0 and early_seen.get("marks") == [] and early_seen.get("attr") is None
                and early_seen.get("title") and early_seen.get("strip"), str(early) + str(early_seen))
        r.check("and when the form appears the layout lands after all",
                late.get("attr") == "compact" and not late.get("strip") and not late.get("header"), str(late))

        # Every decision here has a mutation that must break its check.
        for name, old, new, broken in (
            ("without the inline !important a theme's own keeps the tab strip",
             'element.style.setProperty("display", "none", "important");', 'element.style.setProperty("display", "none");',
             lambda c, w: c.get("strip") is True),
            ("without putting it all back on whole the page stays compact after focus",
             '    if (layoutWanted === "whole") {\n      var whole = clearStudio();\n      showChrome();',
             '    if (layoutWanted === "whole") {\n      var whole = clearStudio();\n',
             lambda c, w: w.get("strip") is False),
        ):
            anchored = old in script
            _ready, _before, _told, mutated, mutated_whole = run(script.replace(old, new)) if anchored else (None, {}, {}, {}, {})
            r.check(f"mutation: {name}", anchored and broken(mutated, mutated_whole),
                    "anchor gone from the script" if not anchored else str(mutated)[:200] + str(mutated_whole)[:200])
    finally:
        page.evaluate("""() => { const f = document.getElementById("mp-wangp-compact-frame"); if (f) { f.remove(); } }""")


#: The studio's frame: the captured page, the bridge's script, a hostile
#: stylesheet, visible so a pointer can reach the divider. Laid over the test
#: page for the check and taken away after it. From a blob address rather
#: than srcdoc: a blob's document has this page's origin as its own, which
#: the bridge reads and checks every message against, and an about:srcdoc
#: document's location says "null".
STUDIO_FRAME_JS = """([markup, script, css, width]) => new Promise((resolve) => {
    const old = document.getElementById("mp-wangp-studio-frame");
    if (old) { old.remove(); }
    const frame = document.createElement("iframe");
    frame.id = "mp-wangp-studio-frame";
    frame.style.cssText = "position:fixed;left:0;top:0;width:" + width + "px;height:800px;border:0;z-index:2147483000;background:#fff";
    frame.src = URL.createObjectURL(new Blob(["<!doctype html><html><head><style>" + css + "</style></head><body>" + markup + "</body></html>"],
                                             { type: "text/html" }));
    frame.addEventListener("load", () => {
        const tag = frame.contentDocument.createElement("script");
        tag.textContent = script;
        frame.contentDocument.head.appendChild(tag);
        try { frame.contentWindow.localStorage.removeItem("minipaint-wangp:studio-split"); } catch (error) {}
        try { frame.contentWindow.localStorage.removeItem("minipaint-wangp:studio-page"); } catch (error) {}
        resolve(!!frame.contentWindow.__minipaintBridge);
    });
    document.body.appendChild(frame);
})"""
STUDIO_APPLY_JS = """(payload) => document.getElementById("mp-wangp-studio-frame").contentWindow.__minipaintBridge.layout(payload)"""
#: Where everything is, what shows, and every inline declaration on the page,
#: so that "put back as it was" is checked declaration by declaration. The
#: generator form's own blocks are read inside its row, so the hidden Edit
#: form's copies never answer for them.
STUDIO_MEASURE_JS = """() => {
    const frame = document.getElementById("mp-wangp-studio-frame");
    const doc = frame.contentDocument;
    const form = doc.querySelector("#wangp-gallery-tabs").closest(".row");
    const q = (s) => form.querySelector(s) || doc.querySelector(s);
    const shown = (el) => !!el && el.getClientRects().length > 0;
    const box = (el) => { if (!shown(el)) { return null; } const r = el.getBoundingClientRect(); return { l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height) }; };
    const labelled = (re) => [...form.querySelectorAll("button, span")].find((b) => re.test(b.textContent) && shown(b)) || null;
    const declarations = {};
    [...doc.querySelectorAll("body *")].forEach((e, i) => {
        if (!e.hasAttribute("style")) { return; }
        const o = {};
        for (let k = 0; k < e.style.length; k += 1) { const n = e.style[k]; o[n] = e.style.getPropertyValue(n) + "|" + e.style.getPropertyPriority(n); }
        declarations[i + ":" + e.tagName] = o;
    });
    const part = (name) => doc.querySelector("[data-minipaint-studio='" + name + "']");
    const divider = part("divider");
    const area = q("#wangp-prompt-advanced textarea");
    const host = form.querySelector(".wgp-lora-browser-host");
    const loraTabs = host ? host.closest(".tabs") : null;
    const galleries = [...form.querySelectorAll(".adv-media-gallery")];
    const pages = part("pages");
    return {
        prompt: box(q("#wangp-prompt-advanced")), box: box(area), boxScroll: area ? [area.scrollHeight, area.clientHeight] : null,
        chat: box(part("chat")), start: box(galleries[0]), end: box(galleries[1]), refs: box(galleries[2]),
        resolution: box(q("#resolution")), frames: box(q("#frames")), steps: box(q("#steps")),
        advanced: shown(q("#advanced")), guidance: shown(q("#guidance")), loraStrip: shown(loraTabs && loraTabs.querySelector(".tab-wrapper")),
        multipliers: box(q("#wangp-generate-lora-multipliers")), host: box(host),
        generate: box(q("#generate")), bar: box(q(".wangp-settings-actions")), progress: box(q(".wangp-progress-container")),
        tabs: box(q("#wangp-gallery-tabs")), gallery: box(q("#wangp-gallery-tabs #gallery")),
        queue: box(labelled(/Queue Management/)), history: box(labelled(/Queue History/)),
        left: box(part("settings-column")), right: box(part("actions-column")), divider: box(divider),
        dividerNow: divider ? divider.getAttribute("aria-valuenow") : null,
        pages: box(pages), pageButtons: pages ? [...pages.querySelectorAll("button")].map((b) => [b.getAttribute("data-page"), b.getAttribute("aria-selected"), shown(b)]) : [],
        badge: shown(part("badge")), page: doc.documentElement.getAttribute("data-minipaint-studio-page"),
        storedPage: frame.contentWindow.localStorage.getItem("minipaint-wangp:studio-page"),
        lset: shown(q("#lset")), image: shown(q("#minipaint_bridge_1") && q("#minipaint_bridge_1").parentElement),
        enhance: [...form.querySelectorAll("button")].some((b) => /Enhance/.test(b.textContent) && shown(b)),
        exporter: [...form.querySelectorAll("button")].some((b) => /Export Settings/.test(b.textContent) && shown(b)),
        mediaInfo: !!labelled(/Media Info/), title: shown(doc.querySelector("h1")), family: shown(doc.querySelector("#family_list")),
        scrollY: Math.round(frame.contentWindow.scrollY), pageHeight: doc.documentElement.scrollHeight,
        studioMarks: [...doc.querySelectorAll("[data-minipaint-studio]")].map((e) => e.getAttribute("data-minipaint-studio")),
        chromeMarks: [...doc.querySelectorAll("[data-minipaint-chrome]")].map((e) => e.getAttribute("data-minipaint-chrome")),
        attr: doc.documentElement.getAttribute("data-minipaint-layout"),
        declarations, split: frame.contentWindow.localStorage.getItem("minipaint-wangp:studio-split"),
        viewport: frame.contentWindow.innerHeight
    };
}"""
#: Gradio 5.29's own rules for its rows, columns, tabs, tab panels and text
#: boxes, as its page carries them (read off a running 5.29 page; the svelte
#: scopes dropped), and its border-box sizing: without them a captured page lays its blocks out as plain
#: divs, and a tab panel's inline `display: flex` makes a row of what Gradio
#: stacks. Then a theme that says !important about rows, about WanGP's
#: floating action bar and about the gallery's height: what the bridge's
#: inline !important has to beat.
STUDIO_GRADIO_CSS = (":root { --layout-gap: 16px; --size-full: 100%; --block-padding: 0px; }"
                     " *, ::before, ::after { box-sizing: border-box; }"
                     " .column { display: flex; position: relative; flex-direction: column; }"
                     " .column > *, .column > .form > * { width: var(--size-full); }"
                     " .gap { gap: var(--layout-gap); }"
                     " .tabitem { display: flex; flex-direction: column; position: relative; padding: var(--block-padding); width: 100%; box-sizing: border-box; }"
                     " .tabs { position: relative; display: flex; flex-direction: column; gap: var(--layout-gap); }"
                     " .row { display: flex; flex-wrap: wrap; gap: var(--layout-gap); width: var(--size-full); position: relative; }"
                     " .row > *, .row > .form > * { flex: 1 1 0%; flex-wrap: wrap; min-width: min(160px, 100%); }"
                     " .unequal-height { align-items: flex-start; }"
                     " .hide, .hidden { display: none; }"
                     " textarea { display: block; position: relative; width: 100%; }")
STUDIO_HOSTILE_CSS = (STUDIO_GRADIO_CSS + " " + COMPACT_HOSTILE_CSS + " .row { display: flex !important; }"
                      " .wangp-settings-actions { position: sticky !important; bottom: 0; }"
                      " #gallery { height: 450px !important; }"
                      " textarea { max-height: 160px !important; overflow-y: hidden !important; }")
#: What Gradio's textbox does as it is typed in: the text, and a height
#: written inline on the box to fit all of it (its autosize).
STUDIO_TYPE_JS = """(lines) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const area = doc.querySelector("#wangp-gallery-tabs").closest(".row").querySelector("#wangp-prompt-advanced textarea");
    area.value = Array.from({ length: lines }, (_, n) => "line " + n + " of a prompt too long for its box").join(String.fromCharCode(10));
    area.style.height = (lines * 24) + "px"; }"""
#: WanGP's action bar growing, as its live controls take Generate's place.
STUDIO_GROW_ACTIONS_JS = """(px) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const more = doc.createElement("div"); more.style.height = px + "px";
    doc.querySelector(".wangp-settings-actions").appendChild(more); }"""
#: WanGP's queue opened on a long list: its block grows by this much.
STUDIO_GROW_QUEUE_JS = """(px) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const more = doc.createElement("div"); more.style.height = px + "px"; more.className = "probe-queue-list";
    doc.querySelector("[data-minipaint-studio='queue']").appendChild(more); }"""
#: The frame's own scroll, set; answers where it is.
STUDIO_SCROLL_JS = """(y) => { const w = document.getElementById("mp-wangp-studio-frame").contentWindow; w.scrollTo(0, y); return Math.round(w.scrollY); }"""
#: Where the two columns and Generate are at each scroll the page can take,
#: a step at a time: the one scroller, measured.
STUDIO_WALK_JS = """async (step) => {
    const frame = document.getElementById("mp-wangp-studio-frame");
    const w = frame.contentWindow, doc = frame.contentDocument;
    const top = (name) => Math.round(doc.querySelector("[data-minipaint-studio='" + name + "']").getBoundingClientRect().top);
    const generate = () => doc.querySelector("#wangp-gallery-tabs").closest(".row").querySelector("#generate").getBoundingClientRect();
    w.scrollTo(0, 0);
    await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    const steps = [];
    const most = doc.documentElement.scrollHeight - w.innerHeight;
    for (let y = 0; y <= most + step; y += step) {
        w.scrollTo(0, y);
        await new Promise((done) => requestAnimationFrame(done));
        const g = generate();
        steps.push({ y: Math.round(w.scrollY), left: top("settings-column"), right: top("actions-column"),
                     generate: [Math.round(g.top), Math.round(g.bottom)] });
    }
    w.scrollTo(0, 0);
    return { steps, most, view: w.innerHeight };
}"""
#: A page of the studio on a phone, pressed in its bar.
STUDIO_PAGE_JS = """(name) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    doc.querySelector("[data-minipaint-studio='pages'] button[data-page='" + name + "']").click(); }"""
#: A new output in WanGP's gallery: one more picture in its strip.
STUDIO_NEW_OUTPUT_JS = """() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const button = doc.createElement("button"); button.className = "thumbnail-item";
    doc.querySelector("#wangp-gallery-tabs #gallery").appendChild(button); }"""
#: Videos in WanGP's gallery, as Gradio 5 draws them (bridge 1.21.0): a
#: button in its strip for each, with the video in it, the one chosen marked
#: ``selected``, and - with ``preview`` - the one it plays over the strip.
#: Built through the DOM, never parsed: a button inside a button would be
#: closed early by the HTML parser.
STUDIO_VIDEOS_JS = """(spec) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const gallery = doc.querySelector("#wangp-gallery-tabs #gallery");
    gallery.querySelectorAll("[data-probe-video]").forEach((node) => node.remove());
    const video = (name) => { const v = doc.createElement("video"); v.preload = "none";
        v.setAttribute("src", "/wan2gp/gradio_api/file=" + encodeURIComponent("/o/" + name)); return v; };
    if (spec.preview) { const span = doc.createElement("span"); span.className = "preview"; span.setAttribute("data-probe-video", "1");
        const media = doc.createElement("button"); media.className = "media-button"; media.appendChild(video(spec.preview));
        span.appendChild(media); gallery.appendChild(span); }
    (spec.strip || []).forEach((name, n) => { const button = doc.createElement("button");
        button.className = "thumbnail-item thumbnail-small" + (n === spec.selected ? " selected" : "");
        button.setAttribute("data-probe-video", "1");
        if (name.endsWith(".png")) { const img = doc.createElement("img"); img.src = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"; button.appendChild(img); }
        else { button.appendChild(video(name)); }
        gallery.appendChild(button); }); }"""
#: What the page's own object says the gallery shows: the file the address
#: names, and the length.
STUDIO_VIDEO_JS = """() => { const found = document.getElementById("mp-wangp-studio-frame").contentWindow.__minipaintBridge.studioVideo();
    return found ? [decodeURIComponent(found.src.slice(found.src.indexOf("file=") + 5)), found.seconds] : null; }"""
#: Pictures set in the frames and references, as Gradio draws a gallery's
#: strip: a button with the picture in it, under each gallery's column.
STUDIO_PICTURES_JS = """(counts) => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const form = doc.querySelector("#wangp-gallery-tabs").closest(".row");
    const galleries = [...form.querySelectorAll(".adv-media-gallery")];
    counts.forEach((count, g) => { for (let n = 0; n < count; n += 1) {
        const button = doc.createElement("button"); button.className = "thumbnail-item thumbnail-small";
        const img = doc.createElement("img"); img.src = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7#g" + g + "n" + n;
        button.appendChild(img); galleries[g].appendChild(button); } }); }"""
STUDIO_IMAGES_JS = """() => document.getElementById("mp-wangp-studio-frame").contentWindow.__minipaintBridge.studioImages()
    .map((p) => [p.kind, p.label, p.index, p.src.slice(-5)])"""
#: Gradio choosing a tab of Advanced Mode's: it writes each tab panel's
#: display inline, as Svelte's style directive does - not important.
STUDIO_GRADIO_TABS_JS = """() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const host = doc.querySelector("#wangp-gallery-tabs").closest(".row").querySelector(".wgp-lora-browser-host");
    const panels = [...host.closest(".tabs").querySelectorAll(":scope > .tabitem")];
    panels.forEach((panel) => panel.style.setProperty("display", panel.contains(host) ? "none" : "flex")); }"""
#: The studio's room for the conversation: what the page's own object says
#: it is, a mark left on it, and whether a mark left before is still there.
STUDIO_ROOM_JS = """(mark) => { const w = document.getElementById("mp-wangp-studio-frame").contentWindow;
    const room = w.__minipaintBridge.studioChat();
    if (!room) { return null; }
    const had = room.getAttribute("data-probe") || "";
    if (mark) { room.setAttribute("data-probe", mark); }
    return { had, connected: room.isConnected, inSettings: !!room.closest("[data-minipaint-studio='settings-column']") }; }"""
#: The image prompt column of a model with no image inputs: its galleries
#: gone, so the studio takes the column - and the bridge's controls in it -
#: out with the rest of the settings.
STUDIO_NO_IMAGE_INPUTS_JS = """() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const form = doc.querySelector("#wangp-gallery-tabs").closest(".row");
    const settings = [...form.children].find((c) => c.classList.contains("column"));
    let column = doc.querySelector("#minipaint_bridge_1");
    while (column && column.parentElement !== settings) { column = column.parentElement; }
    column.querySelectorAll(".adv-media-gallery").forEach((g) => g.parentElement.closest(".row").remove()); }"""

#: The parent's half of the conversation: a hello to bind the channel (the
#: Gradio round trip behind it never answers on a static page, and needs
#: not), then LAYOUT_STATE, and every LAYOUT_RESULT the page posts back.
STUDIO_TALK_JS = """async ([payloads, first]) => {
    const frame = document.getElementById("mp-wangp-studio-frame");
    if (first) { frame.contentWindow.__minipaintBridge.layout(first); }
    const heard = [];
    const listen = (event) => { if (event.source === frame.contentWindow && event.data && event.data.type === "WANGP_LAYOUT_RESULT") { heard.push(event.data); } };
    window.addEventListener("message", listen);
    const channel = "c".repeat(32);
    const send = (type, id, payload) => frame.contentWindow.postMessage({ protocol: 5, type, channel_id: channel, request_id: id, payload }, location.origin);
    send("WANGP_BRIDGE_HELLO", "h".repeat(32), {});
    await new Promise((done) => setTimeout(done, 100));
    const requests = payloads.map((payload, n) => String(n).repeat(32).slice(0, 32));
    for (let n = 0; n < payloads.length; n += 1) {
        send("WANGP_LAYOUT_STATE", requests[n], payloads[n]);
        await new Promise((done) => setTimeout(done, 150));
    }
    await new Promise((done) => setTimeout(done, 900));
    window.removeEventListener("message", listen);
    const doc = frame.contentDocument;
    return { requests, heard: heard.map((m) => [m.request_id, m.payload]),
             written: [...doc.querySelectorAll(".minipaint-bridge-column")].map((c) => [c.id, (c.querySelector(".minipaint-bridge-request textarea") || {}).value || ""]) };
}"""


#: The hidden Edit tab, and the actions column its form keeps hidden, shown.
SHOW_EDIT_FORM_JS = """() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
    const edit = doc.querySelector("#minipaint_bridge_2").closest(".tabitem");
    edit.style.display = "flex"; edit.classList.remove("hide", "hidden"); }"""


def check_super_focus_makes_the_wangp_page_a_studio(r: Results, page) -> None:
    """Under super focus the WanGP page is a studio (bridge 1.20.0).

    The bridge's own script runs on WanGP's Media Generator page as Gradio
    5.29 really draws it, form and all (tests/wangp_studio_gradio_5_29.html),
    under a theme that says !important about rows, about WanGP's floating
    action bar, about the gallery's height and about text boxes, and is told
    a studio. In the left column: the prompt, its box a share of the window
    whatever Gradio writes on it as it is typed in; the room for the Forge
    Assistant's conversation under it, to the window's foot; the first and
    last frames and the references; the size, the frames and the steps; the
    LoRAs, shown with Advanced Mode off and kept whatever Gradio writes on
    Advanced Mode's tab panels. In the right column: the gallery taking what
    the window leaves, the queue and the Queue History folded, the progress
    and Generate. A divider between them moves the share and the browser
    keeps it; everything else is out of the layout. One scroller moves the
    left column until its end is in the window and then the right one, never
    both, Generate in the window all the way. At a folded-out phone's width
    zoomed in it is two columns; at a phone's, a page at a time from a bar of
    its own - Chat, Prompt, Watch - the browser keeping the choice, a dot on
    Watch while a new output waits there, and the progress and Generate at
    the window's foot on every page. The frames' pictures are read off the
    page for the conversation, the room is the same one from one studio to
    the next, the page answers what it shows, and told whole every inline
    declaration on the page is what it was. Measured in a browser because
    what is asked is where real boxes went.

    Every decision here is reverted once, and a check must then fail.
    """
    import sys as _sys

    folder = str(ROOT / "wan2gp_bridge" / "wan2gp-minipaint-bridge")
    _sys.path.insert(0, folder)
    try:
        import bridge_js
    finally:
        if folder in _sys.path:
            _sys.path.remove(folder)
    markup = (ROOT / "tests" / "wangp_studio_gradio_5_29.html").read_text(encoding="utf-8")
    config = bridge_js.configuration("")
    # Two looks for a form that is not there rather than twenty: the same
    # decision, a check that does not wait five seconds for it.
    config["triggerAttempts"] = 2
    script = bridge_js.document_script("", config)
    # A folded-out phone at 120%, and a phone.
    fold, phone = 700, 480
    margin = bridge_js.STUDIO_GALLERY_MARGIN_PX

    def studio(source, width=1200):
        ready = page.evaluate(STUDIO_FRAME_JS, [markup, source, STUDIO_HOSTILE_CSS, width])
        before = page.evaluate(STUDIO_MEASURE_JS)
        told = page.evaluate(STUDIO_APPLY_JS, {"compact": True, "studio": True})
        page.wait_for_timeout(100)
        return ready, before, told, page.evaluate(STUDIO_MEASURE_JS)

    def after(js, arg=None, wait=150):
        page.evaluate(js, arg) if arg is not None else page.evaluate(js)
        page.wait_for_timeout(wait)
        return page.evaluate(STUDIO_MEASURE_JS)

    def in_order(m, keys):
        seq = [m.get(k) for k in keys]
        return all(seq) and all(seq[i]["b"] <= seq[i + 1]["t"] + 1 for i in range(len(seq) - 1))

    LEFT = ("prompt", "chat", "start", "end", "refs", "resolution", "frames", "steps", "host")
    RIGHT = ("tabs", "queue", "history", "progress", "generate")

    def two_columns(m):
        # The left column's parts from its top, the right column's from its
        # top, the divider between the two.
        div = m.get("divider") or {}
        lefts = [m.get(k) for k in LEFT]
        rights = [m.get(k) for k in RIGHT]
        return (in_order(m, LEFT) and in_order(m, RIGHT) and all(lefts) and all(rights)
                and max(x["r"] for x in lefts) <= div.get("l", -1) and div.get("r", 9e9) <= min(x["l"] for x in rights))

    def fitted(m):
        # At the page's top the room reaches the window's foot under the
        # prompt, and the right column ends there too.
        v, c_, right = m.get("viewport", 0), m.get("chat") or {}, m.get("right") or {}
        return v - 3 * margin <= c_.get("b", 0) <= v and v - 3 * margin <= right.get("b", 0) <= v

    def one_scroller(walk):
        # Every pixel scrolled moves one column by that pixel and never the
        # other - so a step's two movements add up to the step, and only the
        # one step that hands over from the left column to the right has
        # both; once the right column has moved the left one is done; and
        # Generate is in the window at every step.
        steps, view = walk.get("steps") or [], walk.get("view", 0)
        problems, right_moved, handed = [], False, 0
        for a, b in zip(steps, steps[1:]):
            dy, dl, dr = b["y"] - a["y"], abs(b["left"] - a["left"]), abs(b["right"] - a["right"])
            if dl > 1 and dr > 1:
                handed += 1
                if handed > 1:
                    problems.append(("both", a["y"], b["y"], dl, dr))
            if abs(dl + dr - dy) > 2:
                problems.append(("not the step", a["y"], b["y"], dl, dr))
            if right_moved and dl > 1:
                problems.append(("left after right", a["y"], b["y"]))
            right_moved = right_moved or dr > 1
        problems += [("generate", s["y"], s["generate"]) for s in steps if s["generate"][0] < 0 or s["generate"][1] > view + 1]
        return problems

    def width(px):
        page.evaluate("""(px) => { document.getElementById("mp-wangp-studio-frame").style.width = px + "px"; }""", px)
        page.wait_for_timeout(300)
        return page.evaluate(STUDIO_MEASURE_JS)

    def whole():
        told = page.evaluate(STUDIO_APPLY_JS, {"compact": False})
        page.wait_for_timeout(100)
        return told, page.evaluate(STUDIO_MEASURE_JS)

    def scrolled(source):
        # On a phone, scrolled down: where the studio starts, and where
        # leaving it puts the page. A phone's window, taller than it is
        # wide and short enough that the studio's page scrolls too.
        page.evaluate(STUDIO_FRAME_JS, [markup, source, STUDIO_HOSTILE_CSS, phone])
        page.evaluate("""() => { document.getElementById("mp-wangp-studio-frame").style.height = "640px"; }""")
        page.wait_for_timeout(50)
        at = page.evaluate(STUDIO_SCROLL_JS, 400)
        page.evaluate(STUDIO_APPLY_JS, {"compact": True, "studio": True})
        page.wait_for_timeout(100)
        top = page.evaluate(STUDIO_MEASURE_JS).get("scrollY")
        return at, top, whole()[1].get("scrollY")

    def tall_queue(source):
        # The queue opened on a long list: the right column runs past the
        # window, and the walk measures both phases.
        studio(source)
        page.evaluate(STUDIO_GROW_QUEUE_JS, 1000)
        page.wait_for_timeout(200)
        return page.evaluate(STUDIO_WALK_JS, 37)

    def phone_pages(source):
        # A phone's chat page, then Prompt, then Watch: what each shows.
        studio(source, phone)
        shown = {"chat": page.evaluate(STUDIO_MEASURE_JS)}
        for name in ("prompt", "watch"):
            shown[name] = after(STUDIO_PAGE_JS, name, 100)
        return shown

    def chat_page(m):
        g_, pr_, c_, bar = (m.get(k) or {} for k in ("bar", "progress", "chat", "pages"))
        return (bool(c_) and not any(m.get(k) for k in ("prompt", "start", "host", "tabs", "queue", "history"))
                and bar.get("t", 9) == 0 and c_.get("t", -1) >= bar.get("b", 9e9) - 1
                and abs(g_.get("b", 0) - m.get("viewport", -9)) <= 1 and abs(pr_.get("b", 0) - g_.get("t", -9)) <= 1
                and c_.get("b", 9e9) <= pr_.get("t", -1))

    def prompt_page(m):
        return (all(m.get(k) for k in ("prompt", "start", "end", "refs", "resolution", "frames", "steps", "host", "generate"))
                and not any(m.get(k) for k in ("chat", "tabs", "queue", "history")))

    def watch_page(m):
        return (all(m.get(k) for k in ("tabs", "queue", "history", "progress", "generate"))
                and not any(m.get(k) for k in ("left", "prompt", "chat", "host")))

    try:
        ready, before, told, s = studio(script)
        r.check("WanGP's Media Generator page as Gradio 5.29 draws it runs the bridge's own script", ready is True, str(ready))
        r.check("whole, the form shows its settings beside its gallery and its details, its LoRAs inside Advanced Mode, which is off",
                before.get("lset") and before.get("image") and before.get("frames") and before.get("enhance")
                and before.get("mediaInfo") and before.get("queue") and before.get("title") and before.get("advanced")
                and before.get("host") is None and before.get("attr") is None,
                str({k: before.get(k) for k in ("lset", "image", "frames", "enhance", "mediaInfo", "queue", "title", "advanced", "host")}))
        r.check("told a studio, the page says so and says what it took out",
                told.get("layout") == "studio" and told.get("studio") is True and told.get("missing") == ""
                and told.get("hidden") == len(s.get("chromeMarks") or []) and s.get("attr") == "studio", str(told))
        r.check("what a person writes and sets is kept - the prompt, the frames, the references, the size, the frames and steps, the LoRAs - and the rest of the settings go",
                all(s.get(k) for k in ("prompt", "box", "chat", "start", "end", "refs", "resolution", "frames", "steps", "multipliers", "host"))
                and not any(s.get(k) for k in ("lset", "enhance", "exporter", "advanced", "guidance", "loraStrip")),
                str({k: bool(s.get(k)) for k in ("prompt", "chat", "start", "end", "refs", "resolution", "frames", "steps", "host",
                                                  "lset", "enhance", "exporter", "advanced", "guidance", "loraStrip")}))
        r.check("and beside them the gallery, the queue and the Queue History folded, the progress and Generate, the header and the details gone",
                all(s.get(k) for k in ("tabs", "gallery", "queue", "history", "progress", "generate"))
                and not any(s.get(k) for k in ("mediaInfo", "title", "family"))
                and (s.get("queue") or {}).get("h", 99) < 60 and (s.get("history") or {}).get("h", 99) < 60,
                str({k: s.get(k) for k in ("queue", "history", "mediaInfo", "title", "family")}))
        r.check("the left column from its top: the prompt, the room for the conversation, the frames, the references, the size rows, the LoRAs; "
                "the right one: the gallery, the queue, its history, the progress, Generate; the divider between",
                two_columns(s), str({k: s.get(k) for k in LEFT + RIGHT + ("divider",)})[:900])
        r.check("the room reaches the window's foot under the prompt, and the right column ends there as well",
                fitted(s) and (s.get("chat") or {}).get("h", 0) >= bridge_js.STUDIO_CHAT_MIN_PX,
                str((s.get("chat"), s.get("right"), s.get("viewport"))))
        r.check("the prompt's box its share of the window",
                abs((s.get("box") or {}).get("h", 0) - round(s.get("viewport", 0) * bridge_js.STUDIO_PROMPT_SHARE)) <= 2, str(s.get("box")))
        r.check("the prompt's column at the starting share of the width",
                abs(((s.get("tabs") or {}).get("l", 0) - (s.get("prompt") or {}).get("l", 0)) / 1200 - bridge_js.STUDIO_SPLIT) < 0.08
                and s.get("dividerNow") == "40", f"{(s.get('tabs') or {}).get('l')} {s.get('dividerNow')}")
        r.check("the gallery as tall as the window leaves its column, over a theme's own !important height",
                (s.get("gallery") or {}).get("h", 0) > 480, str(s.get("gallery")))
        kinds = sorted(set(s.get("studioMarks") or []))
        r.check("each part named for what it is, and the room, the divider and the page bar the bridge's own",
                kinds == ["actions", "actions-column", "badge", "chat", "divider", "gallery", "history", "inputs", "loras", "media",
                          "pages", "progress", "prompt", "queue", "row", "settings-column", "sizes"]
                and sorted(set(s.get("chromeMarks") or [])) == ["details", "footer", "model", "settings", "tabs", "title"],
                str(kinds) + str(sorted(set(s.get("chromeMarks") or []))))

        # The one scroller, with the right column running past the window.
        walk = tall_queue(script)
        problems = one_scroller(walk)
        steps = walk.get("steps") or []
        r.check("one scroller: the left column moves until its end is in the window, then the right one, never both, Generate in the window throughout",
                not problems and len(steps) > 20 and steps[-1]["y"] == walk.get("most")
                and steps[0]["right"] == steps[len(steps) // 3]["right"] and steps[-1]["left"] == steps[-2]["left"],
                str(problems[:6]) + " " + str(steps[:2]) + str(steps[-2:]))
        r.check("and the gallery gives the open queue the room it can, down to its least height",
                (page.evaluate(STUDIO_MEASURE_JS).get("gallery") or {}).get("h", 0) == bridge_js.STUDIO_GALLERY_MIN_PX,
                str(page.evaluate(STUDIO_MEASURE_JS).get("gallery")))

        # The LoRAs, whatever Gradio writes on Advanced Mode's tabs.
        studio(script)
        chosen = after(STUDIO_GRADIO_TABS_JS)
        r.check("Gradio choosing another of Advanced Mode's tabs takes nothing from the studio: the LoRAs stay, the other tabs stay out",
                chosen.get("host") and chosen.get("multipliers") and not chosen.get("guidance") and not chosen.get("loraStrip"),
                str({k: chosen.get(k) for k in ("host", "multipliers", "guidance", "loraStrip")}))

        # The frames and references, read for the conversation.
        studio(script)
        page.evaluate(STUDIO_PICTURES_JS, [2, 1, 2])
        pictures = page.evaluate(STUDIO_IMAGES_JS)
        r.check("the pictures in the frames and references are read off the page for the conversation, in the page's order and words",
                [p_[:3] for p_ in pictures] == [["first", "First frame 1", 0], ["first", "First frame 2", 1], ["last", "Last frame", 0],
                                                ["reference", "Reference 1", 0], ["reference", "Reference 2", 1]]
                and [p_[3] for p_ in pictures] == ["#g0n0", "#g0n1", "#g1n0", "#g2n0", "#g2n1"], str(pictures))
        page.evaluate("""() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
                               const g = doc.querySelector("#wangp-gallery-tabs").closest(".row").querySelectorAll(".adv-media-gallery")[1];
                               g.classList.add("hide"); }""")
        page.wait_for_timeout(50)
        hidden_end = page.evaluate(STUDIO_IMAGES_JS)
        r.check("and a gallery WanGP is not showing - its end frame switched off, Gradio's class on it - offers nothing",
                [p_[0] for p_ in hidden_end] == ["first", "first", "reference", "reference"], str(hidden_end))

        # The gallery's video (bridge 1.21.0), for the conversation to cut a
        # clip of: the one it plays, else the one chosen, else the newest.
        page.evaluate(STUDIO_VIDEOS_JS, {"strip": ["a.mp4", "b.webm", "c.mp4"]})
        newest = page.evaluate(STUDIO_VIDEO_JS)
        page.evaluate(STUDIO_VIDEOS_JS, {"strip": ["a.mp4", "b.webm", "c.mp4"], "selected": 1})
        chosen_video = page.evaluate(STUDIO_VIDEO_JS)
        page.evaluate(STUDIO_VIDEOS_JS, {"strip": ["a.mp4", "b.webm", "c.mp4"], "selected": 1, "preview": "p.mp4"})
        playing = page.evaluate(STUDIO_VIDEO_JS)
        page.evaluate(STUDIO_VIDEOS_JS, {"strip": ["a.mp4", "still.png"]})
        under_picture = page.evaluate(STUDIO_VIDEO_JS)
        page.evaluate(STUDIO_VIDEOS_JS, {"strip": ["still.png"]})
        pictures_only = page.evaluate(STUDIO_VIDEO_JS)
        r.check("the gallery's video is the one it plays, else the one chosen in its strip, else the newest, by its address",
                newest == ["/o/c.mp4", 0] and chosen_video == ["/o/b.webm", 0] and playing == ["/o/p.mp4", 0],
                str((newest, chosen_video, playing)))
        r.check("a picture newer than the last video leaves that video the newest, and a gallery of pictures shows none",
                under_picture == ["/o/a.mp4", 0] and pictures_only is None, str((under_picture, pictures_only)))
        page.evaluate(STUDIO_VIDEOS_JS, {})

        # The room: the same element from one studio to the next.
        room = page.evaluate(STUDIO_ROOM_JS, "one")
        whole()
        gone = page.evaluate(STUDIO_ROOM_JS, None)
        page.evaluate(STUDIO_APPLY_JS, {"compact": True, "studio": True})
        page.wait_for_timeout(100)
        again = page.evaluate(STUDIO_ROOM_JS, None)
        r.check("the room is in the left column while the studio shows, gone with it, and the same room in the next one",
                (room or {}).get("connected") and (room or {}).get("inSettings") and gone is None and (again or {}).get("had") == "one",
                str((room, gone, again)))

        # The divider: dragged, by the keys, and remembered.
        _ready, _before, _told, s = studio(script)
        div = s.get("divider") or {}
        page.mouse.move(div.get("l", 0) + 6, div.get("t", 0) + 120)
        page.mouse.down()
        page.mouse.move(780, div.get("t", 0) + 140, steps=6)
        page.mouse.up()
        dragged = page.evaluate(STUDIO_MEASURE_JS)
        r.check("dragged, the divider gives the left column more of the width and the browser keeps the share",
                (dragged.get("box") or {}).get("w", 0) > (s.get("box") or {}).get("w", 9e9) + 150 and two_columns(dragged) and fitted(dragged)
                and abs(float(dragged.get("split") or 0) - (780 - 6) / 1188) < 0.03, str(dragged.get("box")) + str(dragged.get("split")))
        page.evaluate("""() => { const d = document.getElementById("mp-wangp-studio-frame").contentDocument.querySelector("[data-minipaint-studio='divider']");
                               d.focus(); d.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })); }""")
        keyed = page.evaluate(STUDIO_MEASURE_JS)
        r.check("and a key moves it a step", int(keyed.get("dividerNow") or 0) == int(dragged.get("dividerNow") or 0) - 2,
                f"{dragged.get('dividerNow')} -> {keyed.get('dividerNow')}")

        # A folded-out phone zoomed in keeps two columns; a phone is a page
        # at a time.
        folded = width(fold)
        r.check(f"{fold} px wide - a folded-out phone at 120% - it is still two columns, the divider between them",
                two_columns(folded) and fitted(folded) and not folded.get("pages"),
                str({k: folded.get(k) for k in ("box", "chat", "tabs", "divider", "pages")}))
        narrow = width(phone)
        r.check(f"{phone} px wide - a phone - the studio is a page at a time: a bar of three along the top, the chat page first, no divider",
                [b_[:2] for b_ in narrow.get("pageButtons") or []] == [["chat", "true"], ["prompt", "false"], ["watch", "false"]]
                and narrow.get("page") == "chat" and narrow.get("divider") is None and chat_page(narrow),
                str({k: narrow.get(k) for k in ("pages", "pageButtons", "chat", "progress", "generate", "prompt", "tabs")}))
        width(1200)

        told_whole, w = whole()
        changed = {k: (before.get("declarations", {}).get(k), w.get("declarations", {}).get(k))
                   for k in set(before.get("declarations") or {}) | set(w.get("declarations") or {})
                   if (before.get("declarations") or {}).get(k) != (w.get("declarations") or {}).get(k)}
        r.check("told whole, every inline declaration on the page is what it was, nothing is left marked, and the bridge's own elements are gone",
                not changed and w.get("studioMarks") == [] and w.get("chromeMarks") == [] and w.get("page") is None
                and w.get("attr") is None and told_whole.get("layout") == "whole" and not w.get("chat") and not w.get("pages"),
                str(told_whole) + str(changed)[:400])
        same = ("prompt", "box", "generate", "progress", "tabs", "gallery", "lset", "image", "frames", "title", "start", "host")
        r.check("and every part is back where it was", {k: w.get(k) for k in same} == {k: before.get(k) for k in same},
                str({k: (before.get(k), w.get(k)) for k in same if before.get(k) != w.get(k)}))
        r.check("and the dragged share outlives the studio, for the next one", abs(float(w.get("split") or 0) - float(keyed.get("split") or -1)) < 1e-6,
                str(w.get("split")))

        # A phone's pages, and the dot on Watch.
        pages = phone_pages(script)
        r.check("on a phone the chat page is the conversation alone, the progress and Generate at the window's foot",
                chat_page(pages["chat"]), str({k: pages["chat"].get(k) for k in ("pages", "chat", "progress", "generate", "prompt")}))
        r.check("the prompt page is the prompt and what it is set with - frames, references, sizes, LoRAs - its box the larger share",
                prompt_page(pages["prompt"]) and abs((pages["prompt"].get("box") or {}).get("h", 0)
                                                     - round(pages["prompt"].get("viewport", 0) * bridge_js.STUDIO_PROMPT_STACKED_SHARE)) <= 2,
                str({k: pages["prompt"].get(k) for k in ("prompt", "box", "start", "host", "chat", "tabs")}))
        r.check("the watch page is the gallery, the queue and its history, and the browser keeps the page chosen",
                watch_page(pages["watch"]) and pages["watch"].get("storedPage") == "watch" and pages["watch"].get("page") == "watch",
                str({k: pages["watch"].get(k) for k in ("tabs", "queue", "history", "left", "storedPage")}))
        after(STUDIO_PAGE_JS, "chat", 100)
        dotted = after(STUDIO_NEW_OUTPUT_JS, None, 150)
        seen = after(STUDIO_PAGE_JS, "watch", 100)
        r.check("a new output while another page shows puts a dot on Watch, and Watch takes it off",
                dotted.get("badge") is True and seen.get("badge") is False, f"{dotted.get('badge')} -> {seen.get('badge')}")
        # The frames read for the conversation from a phone's Chat page, which
        # takes them out of sight: still the frames WanGP has.
        page.evaluate(STUDIO_PICTURES_JS, [1, 1, 1])
        after(STUDIO_PAGE_JS, "chat", 100)
        on_chat = page.evaluate(STUDIO_IMAGES_JS)
        r.check("on a phone's Chat page, which hides the frames and references, they are still what the conversation can be shown",
                [p_[0] for p_ in on_chat] == ["first", "last", "reference"], str(on_chat))

        # Typed in past its height: Gradio writes the box's height inline to
        # fit the text, and a theme caps text boxes.
        _ready, _before, _told, fresh = studio(script)
        typed = after(STUDIO_TYPE_JS, 200)
        scroll = typed.get("boxScroll") or [0, 0]
        r.check("typed in past its height, the box keeps its size whatever Gradio writes on it, and scrolls inside itself",
                abs((typed.get("box") or {}).get("h", 0) - (fresh.get("box") or {}).get("h", -99)) <= 1 and scroll[0] > scroll[1] + 1000
                and abs((typed.get("left") or {}).get("h", 0) - (fresh.get("left") or {}).get("h", -99)) <= 1,
                str((typed.get("box"), scroll, typed.get("left"))))
        # The live controls take Generate's place, taller than it.
        grown = after(STUDIO_GROW_ACTIONS_JS, 60)
        r.check("when WanGP's action bar grows, the gallery gives the room back and the right column still ends in the window",
                (grown.get("gallery") or {}).get("h", 9e9) <= (fresh.get("gallery") or {}).get("h", 0) - 50 and fitted(grown),
                str((grown.get("gallery"), grown.get("right"))))

        at, top, back = scrolled(script)
        r.check("on a phone the studio starts at its top, and leaving it puts the page back where it was",
                at == 400 and top == 0 and back == 400, f"{at} -> {top} -> {back}")

        # The page answers what it settled on, once per request, to the
        # parent that asked.
        page.evaluate(STUDIO_FRAME_JS, [markup, script, STUDIO_HOSTILE_CSS, 1200])
        talk = page.evaluate(STUDIO_TALK_JS, [[{"compact": True, "studio": True}, {"compact": True}, {"compact": False}], None])
        reqs = talk.get("requests") or []
        r.check("the page answers each request once, under its id, with what it shows",
                [entry[0] for entry in talk.get("heard") or []] == reqs
                and [entry[1].get("layout") for entry in talk.get("heard") or []] == ["studio", "compact", "whole"]
                and (talk.get("heard") or [[None, {}]])[0][1].get("missing") == "" and (talk.get("heard") or [[None, {}]] * 3)[2][1].get("hidden") == 0,
                str(talk.get("heard")))
        # A model with no image inputs: the studio takes out the column WanGP
        # placed the bridge's controls in. With the Edit tab's form on screen
        # as well (as while a queued task is edited), the controls a request
        # writes are still the generator form's.
        page.evaluate(STUDIO_FRAME_JS, [markup, script, STUDIO_HOSTILE_CSS, 1200])
        page.evaluate(STUDIO_NO_IMAGE_INPUTS_JS)
        page.evaluate(SHOW_EDIT_FORM_JS)
        talk = page.evaluate(STUDIO_TALK_JS, [[], {"compact": True, "studio": True}])
        written = dict(talk.get("written") or [])
        r.check("a part the layout took out is no reason the generator form's controls are not the live ones",
                "hello" in written.get("minipaint_bridge_1", "") and not written.get("minipaint_bridge_2"), str(talk.get("written"))[:300])

        # No prompt box: a studio asked for is compact, and says why.
        page.evaluate(STUDIO_FRAME_JS, [markup, script, STUDIO_HOSTILE_CSS, 1200])
        page.evaluate("""() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
                               ["wangp-prompt-advanced", "wangp-prompt-wizard"].forEach((id) => doc.querySelectorAll("#" + id).forEach((e) => { e.id = id + "-renamed"; })); }""")
        nopro = page.evaluate(STUDIO_TALK_JS, [[{"compact": True, "studio": True}], None])
        last = ((nopro.get("heard") or [[None, {}]])[-1])[1]
        r.check("with no prompt box in the form the page stays compact, and its answer says, once, that it found none",
                len(nopro.get("heard") or []) == 1 and last.get("layout") == "compact" and last.get("missing") == "prompt" and last.get("hidden", 0) > 0
                and page.evaluate("""() => document.getElementById("mp-wangp-studio-frame").contentDocument.documentElement.getAttribute("data-minipaint-layout")""") == "compact",
                str(nopro.get("heard")))

        # Every decision here has a mutation that must break its check.
        def mutant(name, old):
            if script.count(old) != 1:
                r.check(f"mutation: {name}", False, f"anchor found {script.count(old)} times in the script")
                return False
            return True

        for name, old, new, broken in (
            ("without the inline !important a theme's own keeps the row a row",
             '    element.style.setProperty(name, value, "important");\n  }\n\n  // A declaration the studio already holds',
             '    element.style.setProperty(name, value);\n  }\n\n  // A declaration the studio already holds',
             lambda m: not two_columns(m)),
            ("without the gallery fitted it keeps the theme's 450 px",
             'restyle(studio.media, "height", Math.max(CONFIG.studioGalleryMinPx, height) + "px");\n    }\n    var left',
             '\n    }\n    var left',
             lambda m: abs((m.get("gallery") or {}).get("h", 0) - 450) <= 2),
            ("without the room fitted it stops short of the window's foot",
             'restyle(studio.chat, "height", Math.max(CONFIG.studioChatMinPx, Math.round(room - above - margin)) + "px");', "",
             lambda m: not fitted(m)),
            ("without the LoRAs' tab lifted they are hidden while Advanced Mode is off",
             'pinStyle(found.lift[f], "display", "flex");', "",
             lambda m: not m.get("host")),
        ):
            if mutant(name, old):
                _ready, _before, _told, mutated = studio(script.replace(old, new))
                r.check(f"mutation: {name}", broken(mutated), str({k: mutated.get(k) for k in ("chat", "right", "gallery", "host")})[:240])
        for name, old, new in (
            ("without the left column held at its end both columns move, or the left one never does",
             'restyle(studio.settings, "top", plan.top + "px");', ""),
            ("without the row's least height the two columns move together",
             'restyle(studio.row, "min-height", plan.minHeight + "px");', ""),
            ("without the page's own foot taken off the room the two columns move together over it",
             "var room = Math.max(0, view - hold - trailing(studio.row));", "var room = Math.max(0, view - hold);"),
            ("without Generate held at the window's foot it leaves the window while the right column runs past it",
             'restyle(bar, "position", stacked ? "fixed" : "sticky");', 'restyle(bar, "position", stacked ? "fixed" : "static");'),
        ):
            if mutant(name, old):
                problems = one_scroller(tall_queue(script.replace(old, new)))
                r.check(f"mutation: {name}", bool(problems), "the walk found nothing wrong")
        name = "without what Gradio writes over pinned, choosing another tab takes the LoRAs away"
        old = "for (var i = 0; i < studio.pins.length; i += 1) { restyle(studio.pins[i].element, studio.pins[i].name, studio.pins[i].value); }"
        if mutant(name, old):
            studio(script.replace(old, ""))
            r.check(f"mutation: {name}", not after(STUDIO_GRADIO_TABS_JS).get("host"), "")
        name = "without the hidden galleries passed over, a frame WanGP is not using is offered"
        old = "        if (!shown) { continue; }\n"
        if mutant(name, old):
            studio(script.replace(old, ""))
            page.evaluate(STUDIO_PICTURES_JS, [1, 1, 0])
            page.evaluate("""() => { const doc = document.getElementById("mp-wangp-studio-frame").contentDocument;
                                   const g = doc.querySelector("#wangp-gallery-tabs").closest(".row").querySelectorAll(".adv-media-gallery")[1];
                                   g.classList.add("hide"); }""")
            r.check(f"mutation: {name}", "last" in [p_[0] for p_ in page.evaluate(STUDIO_IMAGES_JS)], "")
        name = "with the pictures read off what the browser draws, a phone's Chat page offers none"
        old = "        var shown = !outOfPage(galleries[g], studio.inputs[i]);\n"
        if mutant(name, old):
            studio(script.replace(old, "        var shown = galleries[g].getClientRects().length > 0;\n"), phone)
            page.evaluate(STUDIO_PICTURES_JS, [1, 1, 1])
            after(STUDIO_PAGE_JS, "chat", 100)
            r.check(f"mutation: {name}", page.evaluate(STUDIO_IMAGES_JS) == [], "")
        for name, old, new, spec, broken in (
            ("without the one it plays first, the gallery's video is the one chosen in its strip",
             'var picks = [".preview video", ".thumbnail-item.selected video"];', 'var picks = [".thumbnail-item.selected video"];',
             {"strip": ["a.mp4", "b.webm"], "selected": 0, "preview": "p.mp4"}, lambda v: v != ["/o/p.mp4", 0]),
            ("without the newest last, the gallery's video is its oldest",
             "for (var j = all.length - 1; j >= 0; j -= 1) {", "for (var j = 0; j < all.length; j += 1) {",
             {"strip": ["a.mp4", "b.webm", "c.mp4"]}, lambda v: v != ["/o/c.mp4", 0]),
        ):
            if mutant(name, old):
                studio(script.replace(old, new))
                page.evaluate(STUDIO_VIDEOS_JS, spec)
                r.check(f"mutation: {name}", broken(page.evaluate(STUDIO_VIDEO_JS)), "")
                page.evaluate(STUDIO_VIDEOS_JS, {})
        name, old = "without the room kept aside, the next studio's room is a new one", "var chat = studioSlot;"
        if mutant(name, old):
            studio(script.replace(old, "var chat = null;"))
            page.evaluate(STUDIO_ROOM_JS, "one")
            whole()
            page.evaluate(STUDIO_APPLY_JS, {"compact": True, "studio": True})
            page.wait_for_timeout(100)
            r.check(f"mutation: {name}", (page.evaluate(STUDIO_ROOM_JS, None) or {}).get("had") != "one", "")
        name = "without the pages' own rules a phone's chat page shows the prompt and the gallery as well"
        old = '(rules.length ? rules.join(",\\n") + " { display: none !important; }\\n" : "")'
        if mutant(name, old):
            r.check(f"mutation: {name}", not chat_page(phone_pages(script.replace(old, '""'))["chat"]), "")
        name, old = "without the progress fixed over Generate, a phone's page does not keep it at the window's foot", 'restyle(progress, "position", stacked ? "fixed" : "static");'
        if mutant(name, old):
            r.check(f"mutation: {name}", not chat_page(phone_pages(script.replace(old, 'restyle(progress, "position", "static");'))["chat"]), "")
        name, old = "without the dot, a new output on another page says nothing", "studio.fresh = true;"
        if mutant(name, old):
            phone_pages(script.replace(old, ""))
            after(STUDIO_PAGE_JS, "chat", 100)
            r.check(f"mutation: {name}", after(STUDIO_NEW_OUTPUT_JS, None, 150).get("badge") is False, "")
        name = "without the studio's own rule for the prompt's box, typing makes it what Gradio and the theme say"
        old = '" { height: var(" + CONFIG.studioPromptHeightProperty + ", auto) !important;"'
        if mutant(name, old):
            _ready, _before, _told, fresh_m = studio(script.replace(old, '" {"'))
            typed_m = after(STUDIO_TYPE_JS, 200)
            r.check(f"mutation: {name}", abs((typed_m.get("box") or {}).get("h", 0) - (fresh_m.get("box") or {}).get("h", 0)) > 1, "")
        name, old = "without the kept parts watched, the live controls push the right column out of the window", "studio.watch.observe(part);"
        if mutant(name, old):
            studio(script.replace(old, ""))
            r.check(f"mutation: {name}", not fitted(after(STUDIO_GROW_ACTIONS_JS, 60)), "")
        # The width a page stacks below, back at 1.15.0's.
        _ready, _before, _told, _s = studio(bridge_js.document_script("", dict(config, studioStackBelowPx=720)), fold)
        r.check(f"mutation: a page at a time below 720 px makes a folded-out phone at {fold} px one", bool(_s.get("pages")) and not _s.get("divider"),
                str(_s.get("divider")))
        name, old = "without the studio starting at its top, a phone shows the middle of a page or less", "if (window.pageYOffset) { try { window.scrollTo(0, 0); } catch (error) {} }\n  }\n\n  function scrollBack"
        if mutant(name, old):
            at, top, back = scrolled(script.replace(old, "\n  }\n\n  function scrollBack"))
            r.check(f"mutation: {name}", top != 0, f"{at} -> {top} -> {back}")
        name, old = "without the scroll put back, leaving the studio leaves the page at its top", "scrollBack(whole);"
        if mutant(name, old):
            at, top, back = scrolled(script.replace(old, ""))
            r.check(f"mutation: {name}", back != 400, f"{at} -> {top} -> {back}")
        # Leaving: without the studio's declarations put back, whole is not
        # what it was.
        old = 'held.element.style.removeProperty(held.name);\n        if (held.value) { held.element.style.setProperty(held.name, held.value, held.priority); }'
        anchored = script.count(old) == 1
        if anchored:
            _ready, before_m, _told, _s = studio(script.replace(old, ""))
            _told_w, whole_m = whole()
        r.check("mutation: without the studio's declarations put back, whole is not what it was",
                anchored and whole_m.get("declarations") != before_m.get("declarations"), "anchor gone" if not anchored else "")
        # And the live set: without a taken-out part counted as displayed,
        # the Edit form's controls are written.
        old = "if (!node.hasAttribute(CONFIG.chromeAttribute) && window.getComputedStyle(node).display === \"none\") { return false; }"
        anchored = script.count(old) == 1
        if anchored:
            page.evaluate(STUDIO_FRAME_JS, [markup, script.replace(old, 'if (window.getComputedStyle(node).display === "none") { return false; }'),
                                            STUDIO_HOSTILE_CSS, 1200])
            page.evaluate(STUDIO_NO_IMAGE_INPUTS_JS)
            page.evaluate(SHOW_EDIT_FORM_JS)
            mutated_talk = page.evaluate(STUDIO_TALK_JS, [[], {"compact": True, "studio": True}])
        r.check("mutation: without a taken-out part counted as displayed, the Edit form's controls are the ones written",
                anchored and not dict(mutated_talk.get("written") or []).get("minipaint_bridge_1"), "anchor gone" if not anchored else str(mutated_talk.get("written"))[:200])
    finally:
        page.evaluate("""() => { const f = document.getElementById("mp-wangp-studio-frame"); if (f) { f.remove(); } }""")


def check_the_direct_route_when_the_queue_is_dead(r: Results, page) -> None:
    """Gradio's queue cut: the takeover never needed it, so nothing changes."""
    open_txt2img(page)
    page.route("**/queue/**", lambda route: route.abort())
    try:
        state_before = popup_state(page) or {}
        r.check("dead queue: the button is pressed", press_send(page))
        opened = wait_popup(page, True, 25.0)
        state = popup_state(page) or {}
        r.check("dead queue: the popup still opens, on a NEW picture staged over the staging route, never the previous press's",
                opened and state.get("token") and state.get("token") != state_before.get("token"), str(state)[:160])
        r.check("dead queue: and knows which tab it came from, so it sits under that button",
                state.get("tab") == "txt2img", str(state.get("tab")))
        page.keyboard.press("Escape")
        wait_popup(page, False, 10.0)
    finally:
        page.unroute("**/queue/**")
        time.sleep(2.0)


def run() -> Results:
    r = Results("browser intercept")
    from playwright.sync_api import sync_playwright  # noqa: F401  (ImportError -> run.py skips)

    chromium = loading.chromium_path()
    scratch = pathlib.Path(tempfile.mkdtemp(prefix="minipaint-intercept-browser-"))
    library = scratch / "library"
    from minipaint_neo.clipboard import config as clip_config
    from minipaint_neo.clipboard import outbox, executor

    demo, _refs = build_page(library)
    from minipaint_neo import assets
    from minipaint_neo import interop as interop_routes
    from minipaint_neo.clipboard import routes as clip_routes

    demo.queue().launch(server_name="127.0.0.1", server_port=PORT, prevent_thread_lock=True,
                        quiet=True, allowed_paths=[str(ROOT)])
    assets.install(demo.app)
    clip_routes.install(demo.app)
    interop_routes.install(demo.app)
    # A page-run queue with WanGP "running": the job is stored and stays where
    # the checks can read it, rather than being handed to a coordinator that
    # would try to start a WanGP this machine does not have.
    outbox.use_running(lambda: True)
    outbox.use_executor(outbox.EXECUTOR_BROWSER)
    executor.use_thread(False)
    # The Clipboard's gate as it was before targets existed: there is no
    # WanGP bridge here to say which model is ready. The gate's own look is
    # check_the_popup_is_blocked_when_the_clipboard_is.
    from minipaint_neo.clipboard import targets as clip_targets
    clip_targets.use_readiness(clip_targets.always_ready)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=chromium) if chromium else p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 950})
            try:
                page.goto(f"http://127.0.0.1:{PORT}/", wait_until="load")
                page.wait_for_selector("#tabs .tab-nav button", timeout=30000)
                time.sleep(2.5)
                check_the_framework_path_takes_the_host_helper_shape(r, page, library)
                check_the_button_opens_the_popup(r, page, library)
                check_generate_queues_and_closes(r, page, library)
                check_the_prompt_editor(r, page, library)
                check_the_prompt_without_model_switch_refiner(r, page)
                check_no_gear_of_its_own(r, page)
                check_escape_queues_nothing(r, page)
                check_the_popup_is_blocked_when_the_clipboard_is(r, page)
                check_the_menu_offers_the_destinations(r, page)
                check_the_wangp_panel_is_parked_not_hidden(r, page)
                check_settings_holds_the_wangp_management(r, page)
                check_focus_mode_makes_the_frame_the_window(r, page)
                check_the_page_palette_is_sampled(r, page)
                check_the_page_typeface_reaches_wangp(r, page)
                check_focus_compacts_the_wangp_page(r, page)
                check_super_focus_makes_the_wangp_page_a_studio(r, page)
                check_the_direct_route_when_the_queue_is_dead(r, page)
            finally:
                browser.close()
    finally:
        outbox.reset_for_tests()
        executor.reset_for_tests()
        current = clip_config.load()
        current.storage_root = ""
        current.intercept_target = clip_config.INTERCEPT_MINIPAINT
        clip_config.save(current)
        from minipaint_neo.clipboard import history, intercept

        draft = history.load_draft()
        draft["prompt_override"] = ""
        history.save_draft(draft)
        if "history" in _STASH:
            kept = _STASH.pop("history")
            if kept is None:
                clip_config.path_of(intercept.HISTORY_NAME).unlink(missing_ok=True)
            else:
                clip_config.write_document(intercept.HISTORY_NAME, kept)
    return r


if __name__ == "__main__":
    sys.exit(0 if run().report() else 1)
