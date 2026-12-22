"""Extension entry point.

Everything lives in the ``minipaint_neo`` package next to this file; this
module puts it on the path and registers the WebUI callbacks. The file name
and location are kept so existing installs keep working.
"""

import pathlib
import sys

try:
    _root = pathlib.Path(__file__).resolve().parents[1]
except NameError:  # pragma: no cover - only when exec'd without a __file__
    import inspect

    _root = pathlib.Path(inspect.getfile(lambda: None)).resolve().parents[1]

if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from modules import script_callbacks  # noqa: E402

from minipaint_neo import assets, router, send_log, settings  # noqa: E402

script_callbacks.on_ui_settings(settings.on_ui_settings)
script_callbacks.on_ui_tabs(router.on_ui_tabs)
script_callbacks.on_app_started(send_log.on_app_started)
# The route the tabs fetch their browser halves from. Registered first
# because everything else's page-load hook asks for one.
script_callbacks.on_app_started(lambda _demo, app: assets.install(app))

# Forge's own settings, kept through an update that asks for them to be
# deleted. The half that writes them back is preload.py's; this is the copy
# made while Forge runs, and its section of the Settings page.
try:
    from minipaint_neo import forge_backup_ui  # noqa: E402

    forge_backup_ui.register(script_callbacks)
except Exception as _backup_error:  # pragma: no cover - depends on the host
    from minipaint_neo import scrub  # noqa: E402

    scrub.console(f"the Forge settings backup did not load ({_backup_error}); Mini Paint is unaffected.")

# The Canvas's own route: a display copy by its opaque id. Contained like
# every other registration - the canvas keeps sending embedded copies if it
# cannot be added, which is what it did before the route existed.
try:
    from minipaint_neo.canvas import routes as _canvas_routes  # noqa: E402

    script_callbacks.on_app_started(lambda _demo, app: _canvas_routes.install(app))
except Exception as _canvas_routes_error:  # pragma: no cover - depends on the host
    from minipaint_neo import scrub  # noqa: E402

    scrub.console(f"the canvas display route did not load ({_canvas_routes_error}); display copies stay embedded.")

# The WanGP tab is a second, independent integration: its own tab, its own
# settings entry, its own routes, registered alongside the ones above rather
# than in place of them. Everything it does lives in minipaint_neo.wangp - the
# reverse proxy, the child process and the bridge must not leak into this
# file. If any of it cannot load, Mini Paint loads exactly as it did before
# and one line says why.
try:
    from minipaint_neo import wangp  # noqa: E402

    wangp.register(script_callbacks)
except Exception as _wangp_error:  # pragma: no cover - depends on the host
    from minipaint_neo import scrub  # noqa: E402

    scrub.console(f"the WanGP integration did not load ({_wangp_error}); Mini Paint is unaffected.")

# The public queue API (window.minipaintInterop, minipaint.wangp.queue/v1)
# and the Clipboard tab are two more contained integrations: each registers
# itself, and each failing to load costs exactly itself. Clipboard is the
# first caller of the public API, through the same surface any extension
# uses; it is registered after WanGP so its tab sits beside it.
try:
    from minipaint_neo import interop  # noqa: E402

    interop.register(script_callbacks)
except Exception as _interop_error:  # pragma: no cover - depends on the host
    from minipaint_neo import scrub  # noqa: E402

    scrub.console(f"the public queue API did not load ({_interop_error}); Mini Paint is unaffected.")

try:
    from minipaint_neo import clipboard  # noqa: E402

    clipboard.register(script_callbacks)
except Exception as _clipboard_error:  # pragma: no cover - depends on the host
    from minipaint_neo import scrub  # noqa: E402

    scrub.console(f"the Clipboard tab did not load ({_clipboard_error}); Mini Paint and WanGP are unaffected.")

# The touch Canvas puts a small "send to Canvas" button in each output panel.
# It is created by an ordinary component hook, so it is only registered when
# that frontend is the one being built; the legacy editor adds its own button
# from the browser, as it always has.
if not settings.use_old_ui():
    from minipaint_neo.canvas import host  # noqa: E402

    if hasattr(script_callbacks, "on_before_ui"):
        script_callbacks.on_before_ui(host.reset_capture)
    script_callbacks.on_after_component(host.on_after_component)
