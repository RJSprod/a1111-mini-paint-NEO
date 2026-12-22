"""Settings -> Forge settings backup: what is kept, and putting one back.

One option that stores nothing, drawn the way ``wangp.settings`` draws its own
(that module says why). Nothing here writes Forge's files: a restore is a note
the next start acts on (``forge_backup.on_preload``).
"""

from __future__ import annotations

import html
import typing

import gradio as gr
from gradio.context import Context

from . import forge_backup, scrub, settings

KEY = "minipaint_forge_backup"
SECTION = ("minipaint_forge_backup", "Forge settings backup")
PANEL_ID = "minipaint_forge_backup_panel"

NOTICE_HTML = (
    "A copy of the files Forge keeps its settings in - config.json, ui-config.json, your UI Presets, "
    "styles and user.css - is made at every start and refreshed as they change. When an update makes "
    "Forge ask for config.json and ui-config.json to be deleted, delete them and start Forge: the "
    "newest copy is put back by itself, in the new version's format, and only what you changed: a "
    "setting you never touched is the new Forge's own. For a new Forge folder instead, "
    f"move the <code>{forge_backup.DIRECTORY_NAME}</code> folder across from the old one first."
)


def _label(found: forge_backup.Backup) -> str:
    release = found.release or found.uid or "unknown version"
    count = f"{len(found.config)} settings"
    if found.defaults.get("options") and found.defaults.get("ui"):
        mine = len(forge_backup.only_changed(found.options, {forge_backup.UID_KEY: found.uid}))
        count = f"{mine + len(found.page)} settings you changed"
    return f"{found.taken} - Forge {release} - {count}"


def _choices(target: forge_backup.Host) -> typing.List[typing.Tuple[str, str]]:
    return [(_label(found), found.path.name) for found in forge_backup.backups(target)]


def _status(target: forge_backup.Host, said: str = "") -> str:
    lines = [html.escape(said)] if said else []
    waiting = forge_backup.requested(target)
    if waiting:
        found = forge_backup.load(target.folder / waiting)
        lines.append(f"<b>At the next start</b> Forge's settings go back to: "
                     f"{html.escape(_label(found) if found else waiting)}.")
    last = forge_backup.last_restore(target)
    if last:
        lines.append(f"Last put back {html.escape(str(last.get('when')))}, "
                     f"from the copy {html.escape(str(last.get('from')))}.")
    lines.append(f"Copies are in <code>{html.escape(str(target.folder))}</code>")
    return "<br>".join(lines)


def _shown(said: str = "") -> tuple:
    target = forge_backup.keeper().host
    choices = _choices(target)
    return _status(target, said), gr.update(choices=choices, value=choices[0][1] if choices else None)


def _back_up() -> tuple:
    try:
        kept = forge_backup.keeper().capture()
        said = "Forge's settings are copied." if kept else "There is nothing to copy yet."
    except Exception as error:
        said = f"The copy could not be made ({type(error).__name__}: {error})."
    return _shown(said)


def _ask(name: typing.Optional[str]) -> str:
    target = forge_backup.keeper().host
    if not name:
        return _status(target, "Choose a copy first.")
    try:
        forge_backup.request(target, name)
        said = "Close Forge and start it again; Reload UI is not enough."
    except (OSError, forge_backup.RestoreRefused) as error:
        said = f"Not put back: {error}."
    return _status(target, said)


def _cancel() -> str:
    target = forge_backup.keeper().host
    forge_backup.request(target, "")
    return _status(target, "Nothing will be put back.")


def build_panel(value: str = "", elem_id: str = "", **_ignored: typing.Any):
    with gr.Column(elem_id=PANEL_ID):
        notice = gr.HTML(value, elem_id=elem_id or None, elem_classes=["settings-info"])
        status = gr.HTML("", elem_id="minipaint_forge_backup_status")
        picker = gr.Dropdown(label="Copy", choices=[], elem_id="minipaint_forge_backup_copy")
        with gr.Row():
            make = gr.Button("Back up now", elem_id="minipaint_forge_backup_make")
            put_back = gr.Button("Put this copy back at the next start", variant="primary",
                                 elem_id="minipaint_forge_backup_restore")
            cancel = gr.Button("Do not put anything back", elem_id="minipaint_forge_backup_cancel")
    for part in (picker, make, put_back, cancel):
        part.do_not_save_to_config = True
    make.click(_back_up, outputs=[status, picker], queue=False)
    put_back.click(_ask, inputs=[picker], outputs=[status], queue=False)
    cancel.click(_cancel, outputs=[status], queue=False)
    if Context.root_block is not None:
        Context.root_block.load(_shown, outputs=[status, picker], queue=False)
    return notice


def panel(**kwargs: typing.Any):
    """The panel, or its notice alone: a Settings page must always draw."""
    try:
        return build_panel(**kwargs)
    except Exception as error:  # pragma: no cover - depends on the host
        scrub.console(f"could not build Settings -> Forge settings backup ({type(error).__name__})")
        return gr.HTML(kwargs.get("value", ""), elem_id=kwargs.get("elem_id"))


def on_ui_settings() -> None:
    from modules import shared

    try:
        info = shared.OptionInfo(NOTICE_HTML, "", panel, section=SECTION, category_id=settings._category("system"))
        info.do_not_save = True
        shared.opts.add_option(KEY, info)
    except Exception as error:  # pragma: no cover - depends on the host
        scrub.console(f"could not register the {KEY} settings entry ({error})")


def register(script_callbacks: typing.Any) -> None:
    script_callbacks.on_before_ui(forge_backup.on_before_ui)
    script_callbacks.on_ui_settings(on_ui_settings)
    script_callbacks.on_app_started(forge_backup.on_app_started)
