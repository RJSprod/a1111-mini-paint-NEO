"""Forge's own settings, kept through a Forge update that asks for them to be deleted.

Forge Neo 2.34 will not start on a ``config.json`` written by an older version:
``launch_utils.verify_version`` compares ``VERSION_UID`` and exits, asking for a
clean reinstall or for ``config.json`` and ``ui-config.json`` to be deleted. It
does that before any extension is loaded, so nothing can be saved *after* the
update. The copy has to exist already.

So every start keeps one (``capture``), and the watcher refreshes it while Forge
runs: a zip of the files Forge reads its settings from, in
``<Forge>/a1111-mini-paint-NEO/forge-settings/``, outside the extension's folder
and outside anything Forge tracks. On the first start after the update - the
first whose ``config.json`` holds nothing but the new ``VERSION_UID`` - the
newest copy is written back (``restore``), in the new version's format.

``preload.py`` calls ``on_preload``: Forge runs preloads after its version check
and before it reads a single setting, so what is written there is what Forge
starts with. A restore asked for on the Settings page waits for the same moment,
because a running Forge would write its own values over the files.

Only what was changed comes back. Forge writes every setting to its files, the
untouched ones too, so a file alone cannot say which are the user's, and putting
all of it back would hold a new Forge to the old one's defaults. So the copy
also keeps what the running Forge says its defaults are (``option_defaults``,
``remember_ui_defaults``), and ``convert`` drops every value that equals its
own. A copy made before that (2026-12-22) knows none and goes back whole.

What the 2.34 format changed, and what ``convert`` does about it:

* ``<arch>_t2i_steps`` and the like, a set per UI Preset, are gone. Their values
  become ``presets/overrides.json``, the file Forge's Preset Editor writes.
* ``forge_checkpoint_<arch>`` and its two siblings become ``forge_preset_models``.
* A UI Preset is known by a display name ("Krea-2-Turbo") where it was known by
  its architecture ("krea"). The selected preset and each one's models are filed
  under the new name; ModelSwitchRefiner's LoRA folders per preset look the
  architecture up themselves.
* ``quicksettings_accordion`` is a word instead of a checkbox, and ImageStitch's
  maximum side is an option instead of a control.

The standard library only, and nothing of Forge's at import: this runs before
Forge has loaded anything.
"""

from __future__ import annotations

import atexit
import copy
import dataclasses
import datetime
import io
import json
import os
import pathlib
import re
import threading
import typing
import zipfile

from . import scrub

#: The same folder the WanGP and Clipboard settings live in
#: (``wangp.config.DIRECTORY_NAME``, held equal by a test).
DIRECTORY_NAME = "a1111-mini-paint-NEO"
BACKUP_DIRECTORY = "forge-settings"

FORMAT = 1
MANIFEST = "manifest.json"
REQUEST_NAME = "restore-at-next-start.json"
STATE_NAME = "last-restore.json"

CONFIG = "config.json"
UI_CONFIG = "ui-config.json"
OVERRIDES = "presets/overrides.json"
USER_PRESETS = "presets/user.json"
#: Written back only where the file is missing: an update leaves these alone,
#: and what is there is newer than the copy.
ONLY_IF_MISSING = ("styles.csv", "styles_integrated.csv", "user.css", USER_PRESETS)
#: Kept in the zip and never written back: how Forge is launched is not ours to
#: put in place, but it is the first thing missed after a clean reinstall.
KEPT_ONLY = ("webui-user.bat", "webui-user.sh", "params.txt")

UID_KEY = "VERSION_UID"
#: The versions whose settings this module knows how to carry. A restore happens
#: by itself between these alone; to any other it waits for the Settings page.
OLD_PRESETS_UID = "PY313"
NEW_PRESETS_UID = "PRESET+TORCH215"
KNOWN_UIDS = (OLD_PRESETS_UID, NEW_PRESETS_UID)

#: Copies kept for each version of Forge.
KEEP = 20
WATCH_SECONDS = 20.0

_PRESET_MODELS = {
    "forge_checkpoint_": "checkpoint",
    "forge_additional_modules_": "modules",
    "forge_unet_storage_dtype_": "dtype",
}
#: ``<arch>_<this>`` in the old config -> the group and field of a new preset.
_PRESET_FIELDS = {
    "t2i_sampler": ("t2i", "sampler", str),
    "t2i_scheduler": ("t2i", "scheduler", str),
    "t2i_step": ("t2i", "step", int),
    "t2i_cfg": ("t2i", "cfg", float),
    "t2i_width": ("t2i", "width", int),
    "t2i_height": ("t2i", "height", int),
    "t2i_batch_size": ("t2i", "batch_size", int),
    "t2i_hr_step": ("hr", "step", int),
    "t2i_hr_cfg": ("hr", "cfg", float),
    "i2i_sampler": ("i2i", "sampler", str),
    "i2i_scheduler": ("i2i", "scheduler", str),
    "i2i_step": ("i2i", "step", int),
    "i2i_cfg": ("i2i", "cfg", float),
    "i2i_width": ("i2i", "width", int),
    "i2i_height": ("i2i", "height", int),
    "i2i_batch_size": ("i2i", "batch_size", int),
}
#: The one control that is *Distilled CFG* for Flux and *Shift* for the others.
_PRESET_GUIDANCE = {"t2i_dcfg": "t2i", "t2i_hr_dcfg": "hr", "i2i_dcfg": "i2i"}
_ARCHS = "sd|xl|flux|klein|qwen21|qwen|lumina|zit|wan|anima|ernie|pid|krea|moss"
_OLD_PRESET_KEY = re.compile(
    rf"\A(?:(?:{'|'.join(_PRESET_MODELS)})(?:{_ARCHS})"
    rf"|(?:{_ARCHS})_(?:show_shift|(?:t2i|i2i)_[a-z0-9_]+|(?:steps|cfg|dcfg|batch)[01]))\Z"
)
#: Options that are lists of other options' names.
_NAME_LISTS = ("quicksettings_list", "extra_options_txt2img", "extra_options_img2img")
_GONE_OPTIONS = frozenset({"quicksettings_accordion_starts_closed", "qwen_vae_resize"})

#: Slider ends 2.34 widened. ``ui-config.json`` pins every end it ever saw, so
#: one still at the old default would keep the old limit; another value is the
#: user's own.
_OLD_LIMITS = {
    "txt2img/Width/maximum": 2048,
    "txt2img/Height/maximum": 2048,
    "txt2img/Distilled CFG Scale/minimum": 1.0,
    "txt2img/Hires Distilled CFG Scale/minimum": 1.0,
}
#: 2.34 wrote Img2Img's resize modes, and their label, with other capitals. A
#: default saved under the old ones is read by nothing.
_RESIZE_MODE, _NEW_RESIZE_MODE = "img2img/Resize mode", "img2img/Resize Mode"
_RESIZE_MODES = {
    "Just resize": "Just Resize",
    "Crop and resize": "Crop and Resize",
    "Resize and fill": "Resize and Fill",
    "Just resize (latent upscale)": "Latent Upscale",
}
_STITCH_SIDE = "customscript/image_stitch.py/{tab}/Maximum Side Length/value"
_STITCH_SIDE_DEFAULT = 1024

_lock = threading.RLock()


class RestoreRefused(Exception):
    """A copy that cannot be written back here, with the sentence saying why."""


def _say(text: str) -> None:
    scrub.console(text, "MiniPaint settings backup:")


# ------------------------------------------------------------------- host --


@dataclasses.dataclass(frozen=True)
class Host:
    """Where this Forge keeps its settings, and which version it is."""

    data_path: pathlib.Path
    config: pathlib.Path
    ui_config: pathlib.Path
    presets: pathlib.Path
    uid: str = ""
    release: str = ""

    @property
    def new_presets(self) -> bool:
        return self.uid != OLD_PRESETS_UID and (self.presets / "builtin.json").is_file()

    @property
    def folder(self) -> pathlib.Path:
        return self.data_path / DIRECTORY_NAME / BACKUP_DIRECTORY

    def path_of(self, name: str) -> pathlib.Path:
        if name == CONFIG:
            return self.config
        if name == UI_CONFIG:
            return self.ui_config
        if name.startswith("presets/"):
            return self.presets / name.partition("/")[2]
        return self.data_path / name


def host() -> Host:
    """This Forge, read from its launcher: the one module loaded this early."""
    from modules import launch_utils, paths_internal

    args = launch_utils.args
    data = pathlib.Path(paths_internal.data_path).absolute()
    script = pathlib.Path(paths_internal.script_path).absolute()
    release = ""
    try:
        from modules_forge import forge_version

        release = str(forge_version.release)
    except Exception:
        pass
    return Host(
        data_path=data,
        config=pathlib.Path(getattr(args, "ui_settings_file", None) or data / CONFIG).absolute(),
        ui_config=pathlib.Path(getattr(args, "ui_config_file", None) or data / UI_CONFIG).absolute(),
        presets=pathlib.Path(getattr(paths_internal, "presets_dir", None) or script / "presets"),
        uid=str(getattr(launch_utils, UID_KEY, "") or ""),
        release=release,
    )


# ------------------------------------------------------------------ files --


def _json(raw: typing.Optional[bytes]) -> typing.Any:
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def _dump(value: typing.Any) -> bytes:
    return json.dumps(value, indent=4, ensure_ascii=False).encode("utf-8")


def _write(path: pathlib.Path, raw: bytes) -> None:
    """The whole file or none of it: a half-written config is a Forge reset."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".minipaint-tmp")
    try:
        temporary.write_bytes(raw)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def is_fresh(config: typing.Any) -> bool:
    """A config Forge has only just made: nothing in it but the version."""
    return config is None or (isinstance(config, dict) and set(config) <= {UID_KEY})


def _read(target: Host) -> typing.Dict[str, bytes]:
    """The settings files as they are, or nothing while there is nothing to keep.

    Forge writes ``config.json`` in place, so a read can meet half a file; one
    that does not parse is not kept, and the next look a few seconds on is.
    """
    found: typing.Dict[str, bytes] = {}
    for name in (CONFIG, UI_CONFIG, OVERRIDES, *ONLY_IF_MISSING, *KEPT_ONLY):
        try:
            raw = target.path_of(name).read_bytes()
        except OSError:
            continue
        if name.endswith(".json") and _json(raw) is None:
            if name == CONFIG:
                return {}
            continue
        found[name] = raw
    if is_fresh(_json(found.get(CONFIG))):
        return {}
    return found


# ----------------------------------------------------------------- copies --


@dataclasses.dataclass
class Backup:
    path: pathlib.Path
    uid: str
    release: str
    taken: str
    #: Every ``<arch>_...`` preset option as Forge had it, defaults included. A
    #: config holds only what was changed, and 2.34 changed several defaults.
    effective: dict
    files: typing.Dict[str, bytes]
    #: What that Forge's defaults were: ``{"options": {...}, "ui": {...}}``, by
    #: the keys of the two files. Empty in a copy made before they were kept.
    defaults: dict = dataclasses.field(default_factory=dict)

    @property
    def config(self) -> dict:
        value = _json(self.files.get(CONFIG))
        return value if isinstance(value, dict) else {}

    @property
    def ui_config(self) -> dict:
        value = _json(self.files.get(UI_CONFIG))
        return value if isinstance(value, dict) else {}

    @property
    def options(self) -> dict:
        """The settings somebody changed; all of them where nothing can tell."""
        return only_changed(self.config, self.defaults.get("options"))

    @property
    def presets(self) -> dict:
        """The old per-preset options somebody changed."""
        return only_changed({**self.effective, **self.config}, self.defaults.get("options"))

    @property
    def page(self) -> dict:
        """The page's own defaults somebody changed."""
        return only_changed(self.ui_config, self.defaults.get("ui"))

    @property
    def old_presets(self) -> bool:
        return self.uid == OLD_PRESETS_UID

    def same_as(self, uid: str, effective: dict, defaults: dict, files: typing.Dict[str, bytes]) -> bool:
        return (self.uid == uid and self.effective == effective
                and self.defaults == defaults and self.files == files)


def only_changed(values: dict, defaults: typing.Optional[dict]) -> dict:
    """``values`` without the ones that are their default. A checkbox's True is
    not a number's 1; a key with no known default is kept."""
    if not defaults:
        return dict(values)
    return {
        key: value for key, value in values.items()
        if key not in defaults or value != defaults[key]
        or isinstance(value, bool) != isinstance(defaults[key], bool)
    }


def load(path: pathlib.Path) -> typing.Optional[Backup]:
    """One copy, or None for a file that is not one. Only known names are read."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _json(archive.read(MANIFEST))
            if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
                return None
            inside = set(archive.namelist())
            known = (CONFIG, UI_CONFIG, OVERRIDES, *ONLY_IF_MISSING, *KEPT_ONLY)
            files = {name: archive.read(name) for name in known if name in inside}
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
    effective = manifest.get("presets")
    defaults = manifest.get("defaults")
    found = Backup(path, str(manifest.get("uid") or ""), str(manifest.get("release") or ""),
                   str(manifest.get("taken") or ""), effective if isinstance(effective, dict) else {}, files,
                   {key: value for key, value in defaults.items() if isinstance(value, dict)}
                   if isinstance(defaults, dict) else {})
    return found if found.config else None


def _paths(target: Host) -> typing.List[pathlib.Path]:
    """Every copy's file, newest first. The name starts with when it was made."""
    try:
        return sorted(target.folder.glob("*.zip"), key=lambda path: path.name, reverse=True)
    except OSError:
        return []


def backups(target: Host) -> typing.List[Backup]:
    return [found for found in map(load, _paths(target)) if found is not None]


def _name(uid: str, folder: pathlib.Path) -> pathlib.Path:
    """A new copy's file. Names sort by when they were made, and ``_paths``
    leans on it, so two in one second have to differ by the time and not by a
    suffix."""
    word = re.sub(r"[^A-Za-z0-9.+-]+", "-", uid).strip("-.") or "unknown"
    while True:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S.%f")
        path = folder / f"{stamp}_{word}.zip"
        if not path.exists():
            return path


class Keeper:
    """This run's copy: one file, refreshed as the settings change."""

    def __init__(self, target: Host) -> None:
        self.host = target
        self.path: typing.Optional[pathlib.Path] = None
        self.keys = 0
        self.effective: typing.Optional[dict] = None
        self.defaults: typing.Optional[dict] = None
        self._seen: typing.Any = None

    def capture(self) -> typing.Optional[pathlib.Path]:
        """Keep the settings as they are now. The copy's path, or None."""
        with _lock:
            files = _read(self.host)
            if not files:
                return None
            kept = backups(self.host)
            newest = next((found for found in kept if found.uid == self.host.uid), None)
            effective = self.effective
            if effective is None:
                effective = newest.effective if newest else {}
            # Known only once Forge is up; until then, what the last run said. And
            # after, for what this run did not load: a hidden tab, an extension
            # switched off.
            defaults = dict(newest.defaults) if newest else {}
            for part, known in (self.defaults or {}).items():
                defaults[part] = {**defaults.get(part, {}), **known}
            # Only the newest copy of all may stand for this run. An older one
            # that matches means another version ran in between, and the next
            # update asks which version ran last.
            if newest and newest is kept[0] and newest.same_as(self.host.uid, effective, defaults, files):
                self.path, self.keys = newest.path, len(newest.config)
                return newest.path

            keys = len(_json(files[CONFIG]))
            # A config that lost half its settings is a reset, not an edit: the
            # copy from before it is the one somebody will want.
            mine = self.path if self.path and self.path.is_file() and keys * 2 >= self.keys else None
            raw = self._zip(files, effective, defaults)
            path = mine or _name(self.host.uid, self.host.folder)
            try:
                _write(path, raw)
            except PermissionError:
                # Windows: the zip is open in another program.
                path = _name(self.host.uid, self.host.folder)
                _write(path, raw)
            self.path, self.keys = path, keys
            self._prune()
            return path

    def _zip(self, files: typing.Dict[str, bytes], effective: dict, defaults: dict) -> bytes:
        manifest = {
            "format": FORMAT,
            "uid": self.host.uid,
            "release": self.host.release,
            "taken": datetime.datetime.now().isoformat(sep=" ", timespec="seconds"),
            "presets": effective,
            "defaults": defaults,
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, _dump(manifest))
            for name, raw in files.items():
                archive.writestr(name, raw)
        return buffer.getvalue()

    def _prune(self) -> None:
        """Drop the oldest beyond KEEP, counted per version: a new Forge's many
        copies never push out the last one of the old."""
        counted: typing.Dict[str, int] = {}
        for path in _paths(self.host):
            word = path.stem.rpartition("_")[2]
            counted[word] = counted.get(word, 0) + 1
            if counted[word] > KEEP and path != self.path:
                try:
                    path.unlink()
                except OSError:
                    pass

    def changed(self) -> bool:
        """Whether a settings file was written since the last look. A few stats."""
        seen = []
        for name in (CONFIG, UI_CONFIG, OVERRIDES, *ONLY_IF_MISSING):
            try:
                stat = self.host.path_of(name).stat()
                seen.append((stat.st_mtime_ns, stat.st_size))
            except OSError:
                seen.append(None)
        before, self._seen = self._seen, seen
        return before != seen


# ------------------------------------------------------------- conversion --


def _cast(kind: type, value: typing.Any) -> typing.Any:
    try:
        return kind(value)
    except (TypeError, ValueError):
        return None


def convert_presets(old: dict, builtin: list, ui_config: dict) -> typing.Dict[str, dict]:
    """``presets/overrides.json`` for the old per-preset options.

    An entry for each built-in preset that ``old`` changes something of, under
    the preset's new name; the others stay Forge's own.
    """
    hires = {
        "sampler": ui_config.get("txt2img/Hires sampling method/value"),
        "scheduler": ui_config.get("txt2img/Hires schedule type/value"),
    }
    overrides = {}
    for source in builtin:
        preset = copy.deepcopy(source)
        arch = preset["arch"]
        for option, (group, field, kind) in _PRESET_FIELDS.items():
            value = old.get(f"{arch}_{option}")
            value = None if value is None else _cast(kind, value)
            if value is not None:
                preset[group][field] = value
        for field, value in hires.items():
            if isinstance(value, str) and value and not value.startswith("Use same"):
                preset["hr"][field] = value

        flux = arch == "flux"
        shown = old.get(f"{arch}_show_shift")
        for option, group in _PRESET_GUIDANCE.items():
            field = "dcfg" if flux else "shift"
            value = _cast(float, old.get(f"{arch}_{option}"))
            # Hidden is not unused: a rectified-flow SDXL samples at the old
            # preset's 9.0 with no slider on screen. The new SDXL preset has no
            # shift at all, and Forge reads that as 1.0.
            if value is not None:
                preset[group][field] = value
        if isinstance(shown, bool) and not flux and shown != bool(preset.get("shift")):
            preset["shift"] = shown
        if preset != source:
            overrides[arch] = preset
    return overrides


def convert_config(old: dict, presets: dict, ui_config: dict, names: typing.Dict[str, str], uid: str) -> dict:
    """An old ``config.json`` as 2.34 stores the same choices. ``names``: each
    architecture's preset, by the name it has now."""
    new = {
        key: value for key, value in old.items()
        if not _OLD_PRESET_KEY.match(key) and key not in _GONE_OPTIONS
    }
    new[UID_KEY] = uid

    merged = {**presets, **old}
    models: typing.Dict[str, dict] = {}
    for prefix, field in _PRESET_MODELS.items():
        for arch, name in names.items():
            value = merged.get(prefix + arch)
            if value not in (None, "", []):
                models.setdefault(name, {})[field] = value
    if models:
        new["forge_preset_models"] = {**models, **(old.get("forge_preset_models") or {})}
    # ERNIE went with 2.32; Forge takes its first preset for an unknown one.
    selected = names.get(str(new.pop("forge_preset", None)))
    if selected:
        new["forge_preset"] = selected

    accordion = old.get("quicksettings_accordion")
    if isinstance(accordion, bool):
        closed = bool(old.get("quicksettings_accordion_starts_closed"))
        new["quicksettings_accordion"] = "Off" if not accordion else "Closed" if closed else "Opened"

    for key in _NAME_LISTS:
        if isinstance(new.get(key), list):
            new[key] = [name for name in new[key]
                        if not _OLD_PRESET_KEY.match(str(name)) and name not in _GONE_OPTIONS]

    if "reference_max_side" not in new:
        for tab in ("txt2img", "img2img"):
            side = ui_config.get(_STITCH_SIDE.format(tab=tab))
            if isinstance(side, (int, float)) and side != _STITCH_SIDE_DEFAULT:
                new["reference_max_side"] = int(side)
                break
    return new


def convert_ui_config(old: dict) -> dict:
    new = {key: value for key, value in old.items() if _OLD_LIMITS.get(key, object()) != value}
    for field in ("value", "visible"):
        kept = new.pop(f"{_RESIZE_MODE}/{field}", None)
        if kept is not None:
            new.setdefault(f"{_NEW_RESIZE_MODE}/{field}", _RESIZE_MODES.get(kept, kept) if field == "value" else kept)
    return new


def convert(backup: Backup, target: Host) -> typing.Dict[str, bytes]:
    """The files to write into ``target`` for ``backup``, in the target's format."""
    files = dict(backup.files)
    if backup.uid == target.uid:
        return files
    if not target.new_presets and not backup.old_presets:
        raise RestoreRefused(
            "that copy is from a newer Forge than this one, and an older Forge cannot read its presets"
        )

    config, ui_config = backup.options, backup.page
    if backup.old_presets and target.new_presets:
        builtin = _json((target.presets / "builtin.json").read_bytes())
        if not isinstance(builtin, list) or not all(isinstance(p, dict) and p.get("arch") for p in builtin):
            raise RestoreRefused("this Forge's list of built-in presets could not be read")
        files[OVERRIDES] = _dump(convert_presets(backup.presets, builtin, ui_config))
        names = {preset["arch"]: str(preset.get("name") or preset["arch"]) for preset in builtin}
        files[CONFIG] = _dump(convert_config(config, backup.presets, ui_config, names, target.uid))
        ui_config = convert_ui_config(ui_config)
    else:
        files[CONFIG] = _dump({**config, UID_KEY: target.uid})
    if UI_CONFIG in files:
        files[UI_CONFIG] = _dump(ui_config)
    return files


# ---------------------------------------------------------------- restore --


def restore(backup: Backup, target: Host) -> typing.List[str]:
    """Write ``backup`` into Forge's files. The names written, in order.

    ``config.json`` last: until it is there the next start sees a config that is
    still new and does the whole thing again.
    """
    files = convert(backup, target)
    written = []
    for name in (*ONLY_IF_MISSING, OVERRIDES, UI_CONFIG, CONFIG):
        if name not in files or (name in ONLY_IF_MISSING and target.path_of(name).exists()):
            continue
        _write(target.path_of(name), files[name])
        written.append(name)
    _write(target.folder / STATE_NAME, _dump({
        "when": datetime.datetime.now().isoformat(sep=" ", timespec="seconds"),
        "from": backup.path.name, "from_uid": backup.uid, "from_release": backup.release,
        "to_uid": target.uid, "to_release": target.release, "files": written,
    }))
    return written


def automatic(target: Host) -> typing.Optional[Backup]:
    """The copy a first start after an update puts back, or None.

    Only for a config with nothing in it, and only when the newest copy is
    another version's. A config deleted on the *same* Forge is somebody
    resetting their settings on purpose, and they stay reset.
    """
    try:
        raw = target.config.read_bytes()
    except OSError:
        raw = None
    if raw and not is_fresh(_json(raw)):
        return None
    kept = backups(target)
    if not kept or kept[0].uid == target.uid:
        return None
    # What ran last, unless this Forge is the older of the two and cannot read
    # it: then the last this version had itself.
    found = kept[0]
    if not target.new_presets and not found.old_presets:
        found = next((backup for backup in kept if backup.uid == target.uid), None)
        if found is None:
            return None
    if found.uid not in KNOWN_UIDS or target.uid not in KNOWN_UIDS:
        _say("this version of Forge is not one its settings are known to fit, so nothing was put back "
             "by itself; Settings -> Forge settings backup can.")
        return None
    return found


def request(target: Host, name: str) -> None:
    """Restore ``name`` at the next start. Empty takes the request back."""
    path = target.folder / REQUEST_NAME
    if not name:
        path.unlink(missing_ok=True)
        return
    backup = load(target.folder / pathlib.PurePath(name).name)
    if backup is None:
        raise RestoreRefused("that copy is not there any more")
    convert(backup, target)  # refused now, while somebody is looking
    _write(path, _dump({"backup": backup.path.name}))


def requested(target: Host) -> str:
    try:
        value = _json((target.folder / REQUEST_NAME).read_bytes())
    except OSError:
        return ""
    return str(value.get("backup") or "") if isinstance(value, dict) else ""


def last_restore(target: Host) -> dict:
    try:
        value = _json((target.folder / STATE_NAME).read_bytes())
    except OSError:
        return {}
    return value if isinstance(value, dict) else {}


# -------------------------------------------------------------- lifecycle --

_keeper: typing.Optional[Keeper] = None
_watching = False


def keeper() -> Keeper:
    global _keeper
    with _lock:
        if _keeper is None:
            _keeper = Keeper(host())
        return _keeper


def on_preload() -> None:
    """Before Forge reads its settings: put back what an update took, keep the rest."""
    mine = keeper()
    target = mine.host
    asked = requested(target)
    if asked:
        request(target, "")  # once, whatever comes of it
        chosen = load(target.folder / pathlib.PurePath(asked).name)
        if chosen is None:
            _say("the copy chosen on the Settings page is not there any more; nothing was changed.")
    else:
        chosen = automatic(target)
    if chosen is not None:
        mine.capture()  # what is about to be replaced, if there is anything
        mine.path = None
        try:
            written = restore(chosen, target)
        except (OSError, RestoreRefused) as error:
            _say(f"the settings kept on {chosen.taken} could not be put back ({error}). "
                 "Nothing is lost: the copy is still there.")
        else:
            _say(f"put back Forge's settings as they were on {chosen.taken}"
                 + (f" under Forge {chosen.release}" if chosen.release else "")
                 + f" ({len(written)} files).")
    mine.capture()
    mine.changed()


def effective_presets(opts: typing.Any) -> dict:
    """The per-preset options in force, defaults included; empty from 2.34 on."""
    found = {}
    for key in list(getattr(opts, "data_labels", None) or {}):
        if _OLD_PRESET_KEY.match(key) and not key.endswith(("0", "1")):
            value = getattr(opts, key, None)
            if value is not None:
                found[key] = value
    return found


def _plain(values: typing.Iterable[typing.Tuple[str, typing.Any]]) -> dict:
    """``values`` as they come back from a JSON file; what JSON cannot hold is
    left out."""
    found = {}
    for key, value in values:
        try:
            found[str(key)] = json.loads(json.dumps(value))
        except (TypeError, ValueError):
            continue
    return found


def option_defaults(opts: typing.Any) -> dict:
    """Every registered setting's default, an extension's too."""
    labels = getattr(opts, "data_labels", None) or {}
    return _plain((key, getattr(info, "default", None)) for key, info in list(labels.items()))


#: ``ui-config.json``'s keys and what each control was drawn with, before the
#: file's own value went over it.
_ui_defaults: dict = {}


def remember_ui_defaults() -> None:
    """Keep what every control on the page is drawn with. Before the UI is built.

    Forge reads ``ui-config.json`` over the controls as it registers them
    (``UiLoadsave.add_component``) and keeps no trace of what they were. The same
    method, on one with an empty file, writes exactly those values under exactly
    those keys and changes nothing on the control.
    """
    from modules import ui_loadsave

    _ui_defaults.clear()
    kind = ui_loadsave.UiLoadsave
    forges = kind.add_component
    if getattr(forges, "minipaint", False):
        return

    def add_component(self, path, component):
        try:
            blank = kind.__new__(kind)
            blank.ui_settings, blank.component_mapping, blank.finalized_ui = {}, {}, False
            forges(blank, path, component)
            for key, value in blank.ui_settings.items():
                # Two controls of one name share a key, and Forge files the first's.
                _ui_defaults.setdefault(key, value)
        except Exception:
            pass  # no default known for it, so its value is kept
        return forges(self, path, component)

    add_component.minipaint = True
    kind.add_component = add_component


def on_before_ui() -> None:
    try:
        remember_ui_defaults()
    except Exception as error:
        _say(f"the page's defaults could not be read ({type(error).__name__}: {error}); "
             "a restore would bring the page's old ones back too.")


def on_app_started(_demo: typing.Any = None, _app: typing.Any = None) -> None:
    global _watching
    try:
        from modules import shared

        mine = keeper()
        mine.effective = effective_presets(shared.opts)
        mine.defaults = {"options": option_defaults(shared.opts), "ui": _plain(_ui_defaults.items())}
        kept = mine.capture()
        mine.changed()
    except Exception as error:
        _say(f"Forge's settings could not be copied ({type(error).__name__}: {error}).")
        return
    if kept is not None:
        _say("a copy of Forge's settings is kept, and refreshed as they change.")
    if not _watching:
        _watching = True
        atexit.register(_look)
        threading.Thread(target=_watch, name="minipaint-settings-backup", daemon=True).start()


def _look() -> None:
    try:
        mine = keeper()
        if mine.changed():
            from modules import shared

            mine.effective = effective_presets(shared.opts)
            mine.capture()
    except Exception:
        # A full disk or a locked file; the next change tries again, and the
        # copy already made is untouched.
        pass


def _watch() -> None:
    pause = threading.Event()
    while not pause.wait(WATCH_SECONDS):
        _look()
