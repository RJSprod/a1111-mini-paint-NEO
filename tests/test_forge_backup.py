"""Forge's settings kept through an update: the copy, the restore, the conversion.

What has to be right, because nobody is watching when it runs:

  - a copy exists before the update, and a reset or a half-written file never
    replaces a good one;
  - it goes back by itself on the first start after an update and at no other
    time - not over settings somebody has, and not after a reset on purpose;
  - the old format becomes 2.34's: the presets, their models, their names, and
    the options whose shape changed;
  - Forge's files are whole or untouched, and only names known here are written.

``forge_2_34_builtin_presets.json`` is Forge Neo 2.34's own ``presets/builtin.json``.
"""

from harness import Results, setup_path

setup_path()

import copy  # noqa: E402
import json  # noqa: E402
import pathlib  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402
import zipfile  # noqa: E402

from minipaint_neo import forge_backup as fb  # noqa: E402
from minipaint_neo.wangp import config as wangp_config  # noqa: E402

BUILTIN = pathlib.Path(__file__).with_name("forge_2_34_builtin_presets.json")
OLD, NEW = fb.OLD_PRESETS_UID, fb.NEW_PRESETS_UID

#: A 2.29 config.json, in the shape Forge saves it.
CONFIG = {
    "VERSION_UID": OLD,
    "sd_model_checkpoint": "krea2.safetensors",
    "forge_additional_modules": ["/m/vae/qwen_vae.safetensors"],
    "forge_preset": "krea",
    "forge_checkpoint_krea": "krea2.safetensors",
    "forge_additional_modules_krea": ["/m/te/qwen.safetensors", "/m/vae/qwen_vae.safetensors"],
    "forge_unet_storage_dtype_krea": "float8-e4m3fn",
    "forge_checkpoint_xl": "illustrious.safetensors",
    "forge_checkpoint_ernie": "ernie.safetensors",
    "krea_t2i_step": 12,
    "krea_i2i_cfg": 2.5,
    "xl_t2i_hr_cfg": 6,
    "xl_t2i_width": 1216,
    "flux_t2i_dcfg": 4.5,
    "zit_show_shift": False,
    "ernie_t2i_step": 9,
    "quicksettings_accordion": True,
    "quicksettings_accordion_starts_closed": True,
    "quicksettings_list": ["CLIP_stop_at_last_layers", "krea_t2i_step", "qwen_vae_resize"],
    "qwen_vae_resize": True,
    "outdir_samples": "D:/pictures",
    "minipaint_brush_size": 40,
    "model_chain_batch_once": True,
    "sd_vae_something": "kept",
}
#: What the running 2.29 answered for its presets, defaults included.
EFFECTIVE = {
    "krea_t2i_scheduler": "Simple", "krea_t2i_step": 8, "krea_t2i_dcfg": 1.15, "krea_show_shift": False,
    "xl_t2i_cfg": 4.5, "xl_t2i_dcfg": 9.0, "xl_show_shift": False, "forge_unet_storage_dtype_xl": "Automatic",
    "zit_show_shift": True,
}
UI_CONFIG = {
    "txt2img/Prompt/value": "",
    "txt2img/Width/maximum": 2048,
    "img2img/Denoising/maximum": 2048,
    "txt2img/Height/maximum": 3072,
    "img2img/Resize mode/value": "Just resize (latent upscale)",
    "img2img/Resize mode/visible": True,
    "txt2img/Hires sampling method/value": "Heun",
    "txt2img/Hires schedule type/value": "Use same scheduler",
    "customscript/image_stitch.py/txt2img/Maximum Side Length/value": 1536,
}


def _forge(root: pathlib.Path, uid: str, release: str = "") -> fb.Host:
    presets = root / "presets"
    if uid != OLD:
        presets.mkdir(parents=True, exist_ok=True)
        (presets / "builtin.json").write_bytes(BUILTIN.read_bytes())
    root.mkdir(parents=True, exist_ok=True)
    return fb.Host(root, root / "config.json", root / "ui-config.json", presets, uid, release)


def _put(path: pathlib.Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _get(path: pathlib.Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _start(target: fb.Host) -> fb.Keeper:
    """What ``preload.py`` does, for this Forge."""
    fb._keeper = fb.Keeper(target)
    fb.on_preload()
    return fb._keeper


def _old_run(root: pathlib.Path) -> fb.Host:
    """One start of 2.29 with settings in it, seen through to a started app."""
    target = _forge(root, OLD, "2.29")
    _put(target.config, CONFIG)
    _put(target.ui_config, UI_CONFIG)
    (root / "styles.csv").write_text("name,prompt\nmine,x\n", encoding="utf-8")
    keeper = _start(target)
    keeper.effective = dict(EFFECTIVE)
    keeper.capture()
    return target


def _update(root: pathlib.Path) -> fb.Host:
    """The update, the two files deleted as Forge asks, and Forge's own new config."""
    (root / "config.json").unlink(missing_ok=True)
    (root / "ui-config.json").unlink(missing_ok=True)
    target = _forge(root, NEW, "2.34")
    _put(target.config, {"VERSION_UID": NEW})
    return target


def copy_checks(r: Results, tmp: pathlib.Path) -> None:
    r.check("the folder is the one the other settings live in", fb.DIRECTORY_NAME == wangp_config.DIRECTORY_NAME)
    root = tmp / "copies"
    target = _old_run(root)
    kept = fb.backups(target)
    r.check("a start leaves one copy", len(kept) == 1, str(len(kept)))
    r.check("the copy holds Forge's files byte for byte",
            kept[0].files["config.json"] == target.config.read_bytes()
            and kept[0].files["ui-config.json"] == target.ui_config.read_bytes()
            and "styles.csv" in kept[0].files)
    r.check("and the presets in force, defaults included", kept[0].effective == EFFECTIVE)

    _start(target)
    r.check("a start that changed nothing adds nothing", len(fb.backups(target)) == 1)
    r.check("and keeps the presets the last run answered", fb.backups(target)[0].effective == EFFECTIVE)

    keeper = _start(target)
    keeper.changed()
    r.check("an unchanged file is not a change", not keeper.changed())
    _put(target.config, {**CONFIG, "minipaint_brush_size": 41})
    r.check("a written file is", keeper.changed())
    keeper.capture()
    newest = fb.backups(target)[0]
    r.check("what changes while Forge runs reaches the copy", newest.config["minipaint_brush_size"] == 41)

    count = len(fb.backups(target))
    target.config.write_text('{"VERSION_UID": "PY3', encoding="utf-8")
    r.check("a config caught half written is not kept", keeper.capture() is None)
    r.check("and replaces nothing", len(fb.backups(target)) == count
            and fb.backups(target)[0].config["minipaint_brush_size"] == 41)
    _put(target.config, {"VERSION_UID": OLD})
    r.check("nor is an empty one", keeper.capture() is None)
    _put(target.config, {"VERSION_UID": OLD, "forge_preset": "sd"})
    keeper.capture()
    r.check("a config that lost its settings gets a copy of its own",
            len(fb.backups(target)) == count + 1 and fb.backups(target)[1].config["minipaint_brush_size"] == 41)

    for number in range(fb.KEEP + 5):
        keeper.path = None
        _put(target.config, {**CONFIG, "n": number})
        keeper.capture()
    r.check("old copies are dropped", len(fb.backups(target)) == fb.KEEP, str(len(fb.backups(target))))
    other = fb.Keeper(_forge(root, NEW))
    _put(target.config, {**CONFIG, "VERSION_UID": NEW})
    other.capture()
    words = [found.uid for found in fb.backups(target)]
    r.check("counted for each version of Forge", words.count(OLD) == fb.KEEP and words.count(NEW) == 1, str(words))
    r.check("the newest is first", fb.backups(target)[0].uid == NEW)
    (target.folder / "9999.zip").write_bytes(b"not a zip")
    r.check("a file that is not a copy is passed over", fb.backups(target)[0].uid == NEW)


def update_checks(r: Results, tmp: pathlib.Path) -> None:
    root = tmp / "update"
    _old_run(root)
    target = _update(root)
    (root / "styles.csv").write_text("newer\n", encoding="utf-8")
    _start(target)
    config = _get(target.config)
    r.check("the first start after the update puts the settings back",
            config["outdir_samples"] == "D:/pictures" and config["minipaint_brush_size"] == 40
            and config["model_chain_batch_once"] is True)
    r.check("under the new version", config["VERSION_UID"] == NEW)
    r.check("with ui-config.json", _get(target.ui_config)["txt2img/Prompt/value"] == "")
    r.check("and a styles file that is there is left alone",
            (root / "styles.csv").read_text(encoding="utf-8") == "newer\n")
    r.check("the new version has its own copy now", fb.backups(target)[0].uid == NEW)
    r.check("nothing temporary is left", not list(root.rglob("*.minipaint-tmp")))

    _put(target.config, {**config, "minipaint_brush_size": 7})
    _start(target)
    r.check("it happens once", _get(target.config)["minipaint_brush_size"] == 7)
    _put(target.config, {"VERSION_UID": NEW})
    _start(target)
    r.check("a reset on the same version stays reset", _get(target.config) == {"VERSION_UID": NEW})

    # Back to the old version, and forward again.
    old = _forge(root, OLD, "2.29")
    _put(old.config, {"VERSION_UID": OLD})
    _start(old)
    r.check("going back to the old version brings back its own files", _get(old.config) == CONFIG)
    _put(old.config, {**CONFIG, "minipaint_brush_size": 99})
    _start(old)
    target = _update(root)
    _start(target)
    r.check("and updating again carries what the old one last had",
            _get(target.config)["minipaint_brush_size"] == 99, str(_get(target.config).get("minipaint_brush_size")))

    root = tmp / "again"
    old = _old_run(root)
    target = _update(root)
    _start(target)
    _put(old.config, CONFIG)
    _start(old)
    target = _update(root)
    _start(target)
    r.check("also when the old one's settings had not changed in between",
            _get(target.config).get("outdir_samples") == "D:/pictures")

    root = tmp / "kept"
    _old_run(root)
    target = _forge(root, NEW)
    _put(target.config, {"VERSION_UID": NEW, "forge_preset": "SD1"})
    _start(target)
    r.check("settings that are there are never replaced by themselves",
            _get(target.config) == {"VERSION_UID": NEW, "forge_preset": "SD1"})

    root = tmp / "later"
    _old_run(root)
    target = _forge(root, "SOMETHING+LATER")
    _put(target.config, {"VERSION_UID": "SOMETHING+LATER"})
    _start(target)
    r.check("a version nobody has checked waits to be asked", _get(target.config) == {"VERSION_UID": "SOMETHING+LATER"})

    root = tmp / "broken"
    _old_run(root)
    target = _update(root)
    (target.presets / "builtin.json").write_text("{}", encoding="utf-8")
    _start(target)
    r.check("a restore that cannot be done changes nothing", _get(target.config) == {"VERSION_UID": NEW}
            and not target.ui_config.exists())
    (target.presets / "builtin.json").write_bytes(BUILTIN.read_bytes())
    _start(target)
    r.check("and is done by the next start that can", _get(target.config)["outdir_samples"] == "D:/pictures")


def convert_checks(r: Results, tmp: pathlib.Path) -> None:
    root = tmp / "convert"
    _old_run(root)
    target = _update(root)
    _start(target)
    config, ui_config = _get(target.config), _get(target.ui_config)
    presets = _get(target.presets / "overrides.json")
    builtin = {preset["arch"]: preset for preset in _get(BUILTIN)}

    r.check("every preset has the new version's name", all(
        arch == p["arch"] and p["name"] == builtin[arch]["name"] for arch, p in presets.items()))
    r.check("and the selected one is still selected, by it", config["forge_preset"] == "Krea-2-Turbo")
    krea, xl = presets["krea"], presets["xl"]
    r.check("a changed value is carried", krea["t2i"]["step"] == 12 and krea["i2i"]["cfg"] == 2.5)
    r.check("over the default the old version had", krea["t2i"]["scheduler"] == "Simple" and xl["t2i"]["cfg"] == 4.5)
    r.check("a whole number of CFG is a float, as Forge's are", isinstance(xl["hr"]["cfg"], float) and xl["hr"]["cfg"] == 6)
    r.check("what neither said is the new version's", krea["i2i"]["scheduler"] == builtin["krea"]["i2i"]["scheduler"])
    r.check("a size is carried", xl["t2i"]["width"] == 1216)
    r.check("Flux's guidance is distilled CFG", presets["flux"]["t2i"]["dcfg"] == 4.5
            and presets["flux"]["distill"] is True and "shift" not in presets["flux"])
    r.check("everyone else's is shift", krea["t2i"]["shift"] == 1.15)
    r.check("a hidden shift is still the one sampled at", xl["t2i"]["shift"] == 9.0 and not xl.get("shift"))
    r.check("a slider hidden stays hidden", presets["zit"]["shift"] is False and krea["shift"] is False)
    r.check("a hires sampler chosen in the page's defaults is in every preset",
            all(p["hr"]["sampler"] == "Heun" and p["hr"]["scheduler"] == "Use same scheduler" for p in presets.values()))
    r.check("an architecture the old version had not heard of is as Forge ships it",
            {**presets["moss"], "name": "", "hr": 0} == {**builtin["moss"], "name": "", "hr": 0})

    models = config["forge_preset_models"]
    r.check("each preset's model, modules and precision", models["Krea-2-Turbo"] == {
        "checkpoint": "krea2.safetensors", "modules": CONFIG["forge_additional_modules_krea"], "dtype": "float8-e4m3fn"})
    r.check("and one that had only a checkpoint", models["SDXL"] == {"checkpoint": "illustrious.safetensors", "dtype": "Automatic"})
    r.check("a preset Forge dropped goes with it", "ernie" not in presets
            and set(models) <= {p["name"] for p in builtin.values()})
    r.check("no old preset option is left behind", not [k for k in config if fb._OLD_PRESET_KEY.match(k)])
    r.check("an option that only looks like one is", config["sd_vae_something"] == "kept"
            and config["sd_model_checkpoint"] == "krea2.safetensors")
    r.check("the accordion's checkbox is a word", config["quicksettings_accordion"] == "Closed"
            and "quicksettings_accordion_starts_closed" not in config)
    r.check("a list of options names only ones that exist", config["quicksettings_list"] == ["CLIP_stop_at_last_layers"])
    r.check("ImageStitch's size is an option now", config["reference_max_side"] == 1536)
    r.check("a slider's old end does not come back", "txt2img/Width/maximum" not in ui_config)
    r.check("one the user moved does", ui_config["txt2img/Height/maximum"] == 3072
            and ui_config["img2img/Denoising/maximum"] == 2048)

    r.check("Img2Img's resize mode, by its new name", ui_config["img2img/Resize Mode/value"] == "Latent Upscale"
            and ui_config["img2img/Resize Mode/visible"] is True
            and not [key for key in ui_config if key.startswith("img2img/Resize mode/")], str(ui_config))
    r.check("a Forge that kept both follows the new one", fb.convert_ui_config({
        "img2img/Resize mode/value": "Just resize", "img2img/Resize Mode/value": "Resize and Fill",
    }) == {"img2img/Resize Mode/value": "Resize and Fill"})

    def carried(**changes) -> dict:
        return fb.convert_config({**CONFIG, **changes}, {}, {}, {arch: p["name"] for arch, p in builtin.items()}, NEW)

    r.check("ERNIE selected falls to Forge's first", "forge_preset" not in carried(forge_preset="ernie"))
    r.check("the accordion off", carried(quicksettings_accordion=False)["quicksettings_accordion"] == "Off")
    r.check("and open", carried(quicksettings_accordion_starts_closed=False)["quicksettings_accordion"] == "Opened")
    r.check("the default size is not made a choice", "reference_max_side" not in carried())
    before = copy.deepcopy(CONFIG)
    carried()
    r.check("converting changes nothing it was given", CONFIG == before)


#: Beside CONFIG: what nobody touched, as Forge writes it to the file anyway.
UNTOUCHED = {"jpeg_quality": 80, "save_it": True, "one": 1, "listed": ["a"], "krea_i2i_step": 8, "zit_t2i_step": 9}
OPTION_DEFAULTS = {
    **UNTOUCHED, **EFFECTIVE, "outdir_samples": "", "minipaint_brush_size": 4, "forge_preset": "sd",
    "krea_t2i_step": 8, "krea_i2i_cfg": 1.0, "xl_t2i_width": 1024, "zit_show_shift": True,
    "forge_unet_storage_dtype_xl": "Automatic", "forge_checkpoint_krea": None,
}
UI_DEFAULTS = {
    "txt2img/Prompt/value": "", "txt2img/Width/maximum": 2048, "img2img/Denoising/maximum": 1,
    "txt2img/Height/maximum": 2048, "img2img/Resize mode/value": "Crop and resize", "img2img/Resize mode/visible": True,
    "txt2img/Hires sampling method/value": "Use same sampler", "txt2img/Hires schedule type/value": "Use same scheduler",
    "customscript/image_stitch.py/txt2img/Maximum Side Length/value": 1024, "txt2img/CFG Scale/step": 0.5,
}


def changed_only_checks(r: Results, tmp: pathlib.Path) -> None:
    """What was never touched stays the new Forge's own."""

    def updated(name: str, config: dict, ui_config: dict) -> tuple:
        root = tmp / name
        old = _forge(root, OLD, "2.29")
        _put(old.config, config)
        _put(old.ui_config, ui_config)
        keeper = _start(old)
        keeper.effective = {**EFFECTIVE, "krea_i2i_step": 8, "zit_t2i_step": 9}
        keeper.defaults = {"options": OPTION_DEFAULTS, "ui": UI_DEFAULTS}
        keeper.capture()
        _start(old)  # the next start, before Forge has said its defaults again
        target = _update(root)
        _start(target)
        return _get(target.config), _get(target.presets / "overrides.json"), _get(target.ui_config), target

    ui = {**UI_DEFAULTS, **UI_CONFIG, "txt2img/Gone Label/value": 3}
    config, presets, page, target = updated("mine", {**CONFIG, **UNTOUCHED}, ui)
    r.check("a setting nobody touched is not written", not set(UNTOUCHED) & set(config), str(config))
    r.check("one somebody changed is", config["outdir_samples"] == "D:/pictures" and config["minipaint_brush_size"] == 40)
    r.check("one with no default known is kept", config["sd_vae_something"] == "kept")
    r.check("a preset's changed values are carried", presets["krea"]["t2i"]["step"] == 12
            and presets["krea"]["i2i"]["cfg"] == 2.5 and presets["xl"]["t2i"]["width"] == 1216)
    builtin = {preset["arch"]: preset for preset in _get(BUILTIN)}
    r.check("beside the new version's own", presets["xl"]["t2i"]["cfg"] == builtin["xl"]["t2i"]["cfg"]
            and presets["xl"]["t2i"].get("shift") == builtin["xl"]["t2i"].get("shift")
            and presets["krea"]["i2i"]["step"] == builtin["krea"]["i2i"]["step"])
    r.check("the page's own likewise", page == {
        "img2img/Denoising/maximum": 2048, "txt2img/Height/maximum": 3072, "txt2img/Hires sampling method/value": "Heun",
        "customscript/image_stitch.py/txt2img/Maximum Side Length/value": 1536, "txt2img/Gone Label/value": 3,
        "img2img/Resize Mode/value": "Latent Upscale"}, str(page))
    r.check("a precision nobody chose is not the preset's", "dtype" not in config["forge_preset_models"]["SDXL"])

    config, presets, page, _ = updated("one", {**UNTOUCHED, "VERSION_UID": OLD, "forge_preset": "sd", "zit_t2i_step": 12}, UI_DEFAULTS)
    r.check("one changed preset is one preset written", list(presets) == ["zit"] and presets["zit"]["t2i"]["step"] == 12
            and {**presets["zit"], "t2i": 0} == {**builtin["zit"], "t2i": 0})
    r.check("and nothing else is", config == {"VERSION_UID": NEW} and page == {}, str((config, page)))

    root = tmp / "hidden"
    old = _forge(root, OLD, "2.29")
    _put(old.config, CONFIG)
    keeper = _start(old)
    for drawn in ({"extras/A/value": 1, "x/B/value": 2}, {"x/B/value": 3}):
        keeper.defaults = {"options": {}, "ui": drawn}
        keeper.capture()
    r.check("a control this run did not draw keeps the default the last one had",
            fb.backups(old)[0].defaults["ui"] == {"extras/A/value": 1, "x/B/value": 3})

    r.check("a checkbox is not a number", fb.only_changed({"a": True, "b": 1, "c": 2.0}, {"a": 1, "b": True, "c": 2})
            == {"a": True, "b": 1})

    class Info:
        def __init__(self, default):
            self.default = default

    opts = types.SimpleNamespace(data_labels={"a": Info((1, 2)), "b": Info(object()), "c": Info(None)})
    r.check("Forge's defaults as its file would hold them", fb.option_defaults(opts) == {"a": [1, 2], "c": None})


def page_default_checks(r: Results) -> None:
    """The page's defaults, from Forge's own way of filing them."""

    class UiLoadsave:
        def __init__(self, filename):
            self.ui_settings = {"txt2img/Steps/value": 33}
            self.component_mapping = {}
            self.finalized_ui = False

        def add_component(self, path, component):
            assert not self.finalized_ui
            if component.value == "broken":
                raise ValueError("broken")
            key = f"{path}/value"
            saved = self.ui_settings.get(key)
            if saved is None:
                self.ui_settings[key] = component.value
            else:
                component.value = saved
            self.component_mapping[key] = component

    fake = types.ModuleType("modules.ui_loadsave")
    fake.UiLoadsave = UiLoadsave
    package = types.ModuleType("modules")
    package.ui_loadsave = fake
    before = {name: sys.modules.get(name) for name in ("modules", "modules.ui_loadsave")}
    sys.modules.update({"modules": package, "modules.ui_loadsave": fake})
    wrapped = None
    try:
        for turn in ("first", "reloaded"):
            fb.on_before_ui()
            r.check(f"Forge's method is wrapped once ({turn})", wrapped in (None, UiLoadsave.add_component))
            wrapped = UiLoadsave.add_component
            page = UiLoadsave("ui-config.json")
            steps, twin, other = (types.SimpleNamespace(value=value) for value in (20, 25, 7))
            page.add_component("txt2img/Steps", steps)
            page.add_component("txt2img/Steps", twin)
            page.add_component("txt2img/Seed", other)
            r.check(f"the page's defaults are what Forge drew ({turn})",
                    fb._ui_defaults == {"txt2img/Steps/value": 20, "txt2img/Seed/value": 7}, str(fb._ui_defaults))
            r.check(f"and Forge's own work is as it was ({turn})", steps.value == twin.value == 33 and other.value == 7
                    and page.ui_settings == {"txt2img/Steps/value": 33, "txt2img/Seed/value": 7}
                    and page.component_mapping["txt2img/Seed/value"] is other)
        try:
            page.add_component("x", types.SimpleNamespace(value="broken"))
            r.check("what Forge raises is still raised", False)
        except ValueError:
            r.check("what Forge raises is still raised", True)
    finally:
        for name, module in before.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module


def request_checks(r: Results, tmp: pathlib.Path) -> None:
    root = tmp / "asked"
    target = _old_run(root)
    first = fb.backups(target)[0]
    _put(target.config, {**CONFIG, "minipaint_brush_size": 1})
    keeper = _start(target)
    fb.request(target, first.path.name)
    r.check("asking changes no file", _get(target.config)["minipaint_brush_size"] == 1 and fb.requested(target))
    keeper.capture()
    _start(target)
    r.check("the next start does it", _get(target.config) == CONFIG)
    r.check("once", not fb.requested(target))
    r.check("and what it replaced is a copy too",
            any(found.config["minipaint_brush_size"] == 1 for found in fb.backups(target)))
    r.check("the page can say when", fb.last_restore(target)["from"] == first.path.name)

    fb.request(target, first.path.name)
    fb.request(target, "")
    r.check("it can be taken back", not fb.requested(target))
    for bad in ("../../config.json", "nothing.zip"):
        try:
            fb.request(target, bad)
            r.check(f"a copy that is not there is refused ({bad})", False)
        except fb.RestoreRefused:
            r.check(f"a copy that is not there is refused ({bad})", True)

    newer = _forge(root, NEW)
    _put(newer.config, {"VERSION_UID": NEW, "forge_preset": "krea", "a": 1})
    fb.Keeper(newer).capture()
    name = fb.backups(newer)[0].path.name
    (root / "presets" / "builtin.json").unlink()
    try:
        fb.request(target, name)
        r.check("a newer Forge's copy is refused by an older one", False)
    except fb.RestoreRefused as error:
        r.check("a newer Forge's copy is refused by an older one", "newer" in str(error))

    strange = target.folder / "2099-01-01_000000.000000_PY313.zip"
    with zipfile.ZipFile(strange, "w") as archive:
        archive.writestr(fb.MANIFEST, json.dumps({"format": fb.FORMAT, "uid": OLD}))
        archive.writestr("config.json", json.dumps(CONFIG))
        archive.writestr("../escaped.txt", "x")
        archive.writestr("webui-user.bat", "x")
    fb.restore(fb.load(strange), target)
    r.check("only files known here are written", not (root.parent / "escaped.txt").exists()
            and not (root / "webui-user.bat").exists())


def preload_checks(r: Results, tmp: pathlib.Path) -> None:
    """The real entry point against a launcher shaped like Forge's."""
    import importlib.util

    root = tmp / "preload"
    _old_run(root)
    target = _update(root)
    launch = types.ModuleType("modules.launch_utils")
    launch.args = types.SimpleNamespace(ui_settings_file=str(target.config), ui_config_file=str(target.ui_config))
    launch.VERSION_UID = NEW
    internal = types.ModuleType("modules.paths_internal")
    internal.data_path = internal.script_path = str(root)
    internal.presets_dir = str(target.presets)
    import modules

    before = {name: sys.modules.get(name) for name in ("modules.launch_utils", "modules.paths_internal")}
    try:
        for name, module in (("launch_utils", launch), ("paths_internal", internal)):
            sys.modules[f"modules.{name}"] = module
            setattr(modules, name, module)
        spec = importlib.util.spec_from_file_location("preload", pathlib.Path(__file__).parents[1] / "preload.py")
        preload = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(preload)
        fb._keeper = None
        preload.preload(None)
        r.check("preload.py restores through Forge's own launcher", _get(target.config)["outdir_samples"] == "D:/pictures")
        fb._keeper = None
        del launch.args
        preload.preload(None)
        r.check("and never stops Forge from starting", True)
    finally:
        fb._keeper = None
        for name, module in before.items():
            if module is None:
                sys.modules.pop(name, None)
                delattr(modules, name.rpartition(".")[2])
            else:
                sys.modules[name] = module

    opts = types.SimpleNamespace(
        data_labels={"krea_t2i_step": 0, "krea_steps1": 0, "forge_checkpoint_xl": 0, "outdir": 0},
        krea_t2i_step=8, krea_steps1=None, forge_checkpoint_xl=None, outdir="x")
    r.check("the presets in force are read off Forge's options", fb.effective_presets(opts) == {"krea_t2i_step": 8})


def panel_checks(r: Results, tmp: pathlib.Path) -> None:
    """Settings -> Forge settings backup: it asks, and never writes Forge's files."""
    try:
        import gradio as gr
    except ImportError:
        print("  (no Gradio here: the Settings panel was not checked)")
        return
    from minipaint_neo import forge_backup_ui as ui

    target = _old_run(tmp / "panel")
    name = fb.backups(target)[0].path.name
    with gr.Blocks() as page:
        drawn = ui.panel(value=ui.NOTICE_HTML, label="", elem_id="setting")
    r.check("the panel draws where Forge asks for the option's component", isinstance(drawn, gr.HTML)
            and any(getattr(block, "elem_id", "") == "minipaint_forge_backup_restore" for block in page.blocks.values()))
    r.check("its list is read when the page loads", any(
        fn.fn is ui._shown and any(event == "load" for _id, event in fn.targets) for fn in page.fns.values()))
    status, picker = ui._shown()
    r.check("every copy is listed", [value for _label, value in picker["choices"]] == [name] and picker["value"] == name)
    before = target.config.read_bytes()
    said = ui._ask(name)
    r.check("choosing one waits for the next start", "At the next start" in said and fb.requested(target) == name
            and target.config.read_bytes() == before)
    r.check("with nothing chosen it says so", "Choose a copy" in ui._ask(None))
    r.check("one that has gone is refused in words", "not there any more" in ui._ask("gone.zip"))
    r.check("and it can be called off", "Nothing will be put back" in ui._cancel() and not fb.requested(target))
    _put(target.config, {**CONFIG, "minipaint_brush_size": 3})
    status, picker = ui._back_up()
    r.check("Back up now copies what is on disk", "copied" in status
            and fb.backups(target)[0].config["minipaint_brush_size"] == 3)


def run() -> Results:
    r = Results("forge settings backup")
    try:
        with tempfile.TemporaryDirectory() as folder:
            tmp = pathlib.Path(folder)
            for checks in (copy_checks, update_checks, convert_checks, changed_only_checks, request_checks, panel_checks, preload_checks):
                checks(r, tmp)
            page_default_checks(r)
    finally:
        fb._keeper = None
    return r


if __name__ == "__main__":
    sys.exit(0 if run().report() else 1)
