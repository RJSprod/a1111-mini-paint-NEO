"""Run every check in this folder.

    python tests/run.py                    # every suite
    python tests/run.py --affected         # only the suites a change reaches
    python tests/run.py --affected --list  # which ones, and why, without running

``--affected`` compares the working tree (committed, staged, unstaged and new
files) with where the branch left ``origin/main`` (``--base`` to name another)
and runs the suites that can reach a changed file: the suite itself, any suite
whose imports reach a changed module, and any suite that names a changed file
- or, for the three browser suites, whose imports reach a module that names it,
because those serve the page the bundles and the stylesheet make. A changed
file of code that no suite reaches runs everything; a changed note runs
nothing. It cannot see one suite's state reaching another, so it is what a
pull request's CI runs and every suite runs again on main after each merge
(.github/workflows/tests.yml).
``MINIPAINT_BROWSER_ONLY=archive,scrubber`` narrows the Clipboard's browser
suite to the checks whose names hold one of those words (see
tests/browser_clipboard.py).

Nothing here needs the WebUI running. The image maths needs only Pillow; the
frontend suite needs Gradio, and says so rather than failing if it is not
installed in the interpreter being used. The browser smoke test is separate:
see tests/browser_smoke.py.
"""

from __future__ import annotations

import os
import pathlib
import sys
import typing

os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

from harness import setup_path

setup_path()

SUITES = [
    "test_imaging",
    # The picture the canvas draws, as bytes behind an opaque id: the store,
    # the fixed grammar, the route in front of it and the lifetime rules.
    "test_canvas_display",
    "test_frontends",
    "test_workflow",
    # What every writer in the extension is allowed to put on a screen or in a
    # file. Ahead of the WanGP suites because it is the rule they all obey.
    "test_logging_privacy",
    # Forge's settings through an update that asks for them to be deleted: the
    # copy, when it goes back by itself and when it must not, and the old
    # format carried into Forge 2.34's.
    "test_forge_backup",
    # The event spine the integrations below are moving onto: the cursor, the
    # bounded replay, the targeted advisory event, and the presence grace that
    # keeps a remote browser's turn across a dropped connection.
    "test_events",
    # The WanGP integration, in the order it is built: what survives a restart,
    # the files on their way out, the vocabulary all three sides share, the
    # child process, the route in front of it, and finally the gate that
    # decides whether an image may be sent at all.
    "test_wangp_config",
    "test_wangp_handoff",
    "test_wangp_protocol",
    "test_wangp_runtime",
    "test_wangp_proxy",
    "test_wangp_receiver_contract",
    # Protocol 3: the queue operation inside the plugin - overlay, admit,
    # confirm, restore - then the public API that carries it and the
    # Clipboard tab that is its first client.
    "test_wangp_queue",
    "test_wangp_start",
    # Protocol 6: the control plane between Forge and the WanGP child, and
    # the one worker both submission paths funnel through - which is where
    # "at most one generation, whoever started it" is actually established.
    "test_wangp_control",
    # Bridge 1.12.0: holding WanGP between tasks at Forge's request - the
    # pause flag, the idle GPU claim, resume, flush - against a working model
    # of WanGP's worker loop, its GPU lock and its unloaders.
    "test_wangp_hold",
    # What another extension in the process may ask about the managed WanGP:
    # one dict, held to its documented shape, read by ModelSwitchRefiner to
    # keep its llama-server out of WanGP's VRAM and off WanGP's cores.
    "test_wangp_presence",
    # And a WanGP run announced before it takes the card (bridge 1.25.0): the
    # wrapper in front of WanGP's GPU lock, the watch and Forge's subscribers.
    "test_wangp_starts",
    # And the video WanGP's gallery shows, as a file in WanGP's outputs and
    # nowhere else, for the same extension's studio conversation (bridge
    # 1.21.0's studioVideo()).
    "test_wangp_studio",
    # And ModelSwitchRefiner's Conversation+ macros: a snapshot of WanGP's model
    # and settings, and a job at them, checked by WanGP before it is stored.
    "test_wangp_macros",
    # WanGP's GGUF kernels older than it asks for, said before a run does.
    "test_wangp_kernels",
    "test_interop",
    # The browser half of walking away: a page that is told rather than
    # asking, and that can be closed without the job noticing.
    "test_interop_browser",
    # The gallery's Send to WanGP popup in Node: the rules it keeps with no
    # page - what it asks, what it sends, what Cancel leaves.
    "test_intercept_browser",
    "test_clipboard_store",
    # Archives: read-only folders the grid shows in place of the storage
    # folder - listed whole without opening a picture, named by reference,
    # thumbnailed once into a cache of their own, never written to.
    "test_clipboard_archives",
    "test_clipboard_outbox",
    "test_clipboard_enhance",
    # Which WanGP models the Clipboard sends to, and when it may: the bridge's
    # model check (1.13.0), the readiness that blocks the WanGP section, the
    # press's own fresh gate, and the LTX writer the enhancement reaches, for
    # LTX 2.3 and 2.5 alike.
    "test_clipboard_targets",
    # The composer's History - the last ten prompts sent from here, as typed,
    # and Load - and the recipe every output keeps, so View Outputs' Load
    # works for any video, LTX 2.3 and 2.5 included.
    "test_clipboard_prompts",
    # The server executor: press, walk away, come back to a generated file.
    # Ahead of the tab, because the tab is one of its screens.
    "test_clipboard_executor",
    # The card lease another extension borrows WanGP's card through: the
    # record, its phases, the executor's gate and the page path's, driven
    # against a fake bridge 1.12.0 (and 1.11.0). After the executor, because
    # the gate is the executor's.
    "test_wangp_turns",
    # What WanGP made, kept where a restart can find it. After the executor,
    # because the exact half of it is the executor's own record.
    "test_clipboard_outputs",
    "test_clipboard_ui",
    # The gallery's send button pointed at WanGP: the destination setting
    # and its migration, the frozen picture, Clipboard's capabilities and
    # request building, the popup's history. After the tab, because the
    # receive it intercepts is the Canvas's and the request it builds is the
    # composer's.
    "test_clipboard_intercept",
    "test_queue_e2e",
    # The Canvas startup contract, in a real browser, over the real asset
    # route. Last because it is the slowest, and listed HERE rather than left
    # to be run by hand because the regression it exists to catch lived
    # entirely in the gap between "the unit tests pass" and "the page works".
    "browser_loading",
    # The Clipboard tab in a browser: sending a picture out, and the
    # thumbnail grid. Both failed in the page while its 181 unit checks
    # passed, because both failures live where the graph cannot see.
    "browser_clipboard",
    # The Send to WanGP popup on a real page: the gallery's own button opens
    # it on the frozen picture, it is compact and sits under that button,
    # Generate queues and closes it, Escape queues nothing, and the direct
    # route opens it when Gradio's queue is dead.
    "browser_intercept",
]

#: Suites that drive a browser. They need Playwright and a Chromium, and they
#: are the only ones that do; a checkout without them still runs everything
#: else rather than reporting a failure it cannot act on.
BROWSER = {"browser_loading", "browser_clipboard", "browser_intercept"}


#: Third-party names a suite is allowed to be missing. Gradio is the reason
#: this list exists - the image maths runs on a bare interpreter and should
#: not need it - and everything else here is the same kind of optional host
#: dependency.
OPTIONAL = ("gradio", "PIL", "httpx", "fastapi", "starlette", "numpy", "playwright")


def _is_optional(error: ImportError) -> bool:
    """Whether an import failure is a missing dependency or a broken suite.

    The difference decides the exit code, so it cannot be a guess. A suite that
    cannot find Gradio is skipped, as it always was; a suite that cannot import
    one of *our* modules is a suite that would otherwise vanish from the run
    while the run still reported success - which is exactly how a broken module
    stays broken.
    """
    missing = (getattr(error, "name", "") or "").split(".")[0]
    return bool(missing) and missing in OPTIONAL


def _run_isolated(name: str) -> str:
    """Run a browser suite in its own interpreter.

    They build a whole Forge-shaped page, and building one is not a pure
    function of this process: Gradio keeps a render context, the host keeps
    the components it captured, the WebUI stubs keep their callback lists,
    and twenty-two suites have already had their way with all three. Run in
    the shared interpreter after them, the page comes out unbuildable - and
    the suite fails for a reason that has nothing to do with what it tests.

    A subprocess is also the honest boundary in the other direction: a suite
    that drives a browser cannot leave anything behind for the next one.

    Returns "ok", "failed" or "skipped".
    """
    import subprocess

    started = subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / f"{name}.py")],
                             capture_output=True, text=True)
    output = (started.stdout or "") + (started.stderr or "")
    if "No module named 'playwright'" in output or "no chromium" in output.lower():
        print(f"{name}: skipped (needs Playwright with a Chromium)")
        return "skipped"
    for line in output.splitlines():
        if line.startswith("  FAIL") or ": " in line and ("passed" in line or "failed" in line):
            print(line)
    if started.returncode != 0:
        tail = [x for x in output.splitlines() if x.strip()][-4:]
        print(f"{name}: FAILED (exit {started.returncode})")
        for line in tail:
            print("   " + line[:200])
        return "failed"
    return "ok"


# ------------------------------------------------------------- --affected --

#: What a changed file reaches, decided from the files themselves. Everything
#: is read from the checkout; nothing is imported.
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
#: Changing one of these changes how every suite runs - the workflow among
#: them, since a pull request that changes how CI runs is checked by running
#: everything under it.
EVERYTHING = {"tests/run.py", "tests/requirements.txt", ".github/workflows/tests.yml"}
#: A changed file with one of these suffixes is code: if no suite reaches it,
#: everything runs rather than nothing.
CODE = {".py", ".js", ".mjs", ".css", ".html", ".json"}
#: Folders that are not the extension's.
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".clipboard-library"}


def _git(*args: str) -> typing.List[str]:
    import subprocess

    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return [line for line in done.stdout.splitlines() if line.strip()]


def changed_files(base: str) -> typing.Optional[typing.List[str]]:
    """Every file that differs from where this branch left ``base``, or None
    when git cannot say (then everything runs)."""
    import subprocess

    try:
        fork = _git("merge-base", base, "HEAD")[0]
        files = set(_git("diff", "--name-only", fork, "HEAD"))
        files |= set(_git("diff", "--name-only", "HEAD"))
        files |= set(_git("ls-files", "--others", "--exclude-standard"))
    except (OSError, IndexError, subprocess.CalledProcessError):
        return None
    return sorted(files)


def _python_files() -> typing.Dict[str, pathlib.Path]:
    """Module name -> file, for every Python file an import here could reach:
    the extension's (from the root), the suites and their helpers (from
    tests/) and the WebUI stubs (from tests/stubs/)."""
    found: typing.Dict[str, pathlib.Path] = {}
    for base in (ROOT, HERE, HERE / "stubs"):
        for path in base.rglob("*.py"):
            relative = path.relative_to(base)
            if any(part in SKIP_DIRS for part in relative.parts):
                continue
            parts = list(relative.with_suffix("").parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if parts:
                found.setdefault(".".join(parts), path)
    return found


def _imports_of(path: pathlib.Path, name: str, modules: typing.Dict[str, pathlib.Path]) -> typing.Set[str]:
    """The modules this file imports, as names in ``modules``: every form of
    import statement, relative ones resolved, and names handed to
    ``__import__`` or ``import_module`` as text.

    A suite's or a test helper's imports are all followed, wherever they are
    written: a check that imports inside itself runs that import. An
    extension module's are followed only where importing the module runs
    them - at its top level, in a class body - and not inside a function.
    The extension imports lazily where a module is needed only sometimes,
    and following those made a picture-maths suite depend on the archives'
    thumbnail cache (canvas.ui -> wangp -> handoff -> clipboard -> ui ->
    archives, every link but the first inside a function): every change
    reached every suite, which is no selection at all. What a lazy import
    hides, the full run in CI catches.
    """
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return set()
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    everywhere = path.resolve().is_relative_to(HERE)

    def walk(node):
        yield node
        for child in ast.iter_child_nodes(node):
            if not everywhere and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            yield from walk(child)

    wanted: typing.Set[str] = set()
    for node in walk(tree):
        if isinstance(node, ast.Import):
            wanted.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                anchor = package.split(".") if package else []
                anchor = anchor[:len(anchor) - (node.level - 1)] if node.level > 1 else anchor
                stem = ".".join(anchor + ([node.module] if node.module else []))
            else:
                stem = node.module or ""
            if stem:
                wanted.add(stem)
            wanted.update(f"{stem}.{alias.name}" if stem else alias.name for alias in node.names)
        elif isinstance(node, ast.Call):
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if callee in ("__import__", "import_module") and node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                wanted.add(node.args[0].value)
    reached: typing.Set[str] = set()
    for item in wanted:
        # Importing a.b.c runs a and a.b first.
        parts = item.split(".")
        for end in range(1, len(parts) + 1):
            candidate = ".".join(parts[:end])
            if candidate in modules:
                reached.add(candidate)
    return reached


def _closures(modules: typing.Dict[str, pathlib.Path]) -> typing.Dict[str, typing.Set[str]]:
    """Every suite's modules: what it imports, and what those import."""
    graph = {name: _imports_of(path, name, modules) for name, path in modules.items()}
    closures = {}
    for suite in SUITES:
        seen = {suite}
        todo = [suite]
        while todo:
            for item in graph.get(todo.pop(), ()):
                if item not in seen:
                    seen.add(item)
                    todo.append(item)
        closures[suite] = seen
    return closures


def affected(files: typing.Iterable[str]) -> typing.Tuple[typing.Dict[str, str], typing.List[str]]:
    """The suites the changed files reach, each with the first reason, and
    the changed code files nothing reached."""
    modules = _python_files()
    by_path = {path.resolve(): name for name, path in modules.items()}
    closures = _closures(modules)
    texts: typing.Dict[str, str] = {}

    def text(name: str) -> str:
        if name not in texts:
            try:
                texts[name] = modules[name].read_text(encoding="utf-8", errors="replace")
            except (KeyError, OSError):
                texts[name] = ""
        return texts[name]

    chosen: typing.Dict[str, str] = {}
    unreached: typing.List[str] = []
    # File names more than one file of the checkout has: ui.py, config.py,
    # routes.py, README.md. A suite naming one of those names some file.
    counts: typing.Dict[str, int] = {}
    for item in _all_files():
        counts[item.name] = counts.get(item.name, 0) + 1
    shared = {name for name, count in counts.items() if count > 1}

    for changed in files:
        path = (ROOT / changed).resolve()
        reasons: typing.Dict[str, str] = {}
        if changed in EVERYTHING:
            reasons = {suite: f"{changed} changes how every suite runs" for suite in SUITES}
        module = by_path.get(path)
        if module in SUITES:
            reasons.setdefault(module, "the suite itself changed")
        if module:
            for suite in SUITES:
                if module in closures[suite] and suite != module:
                    reasons.setdefault(suite, f"imports reach {changed}")
        names = _names_of(changed, shared)
        folders = list(pathlib.PurePosixPath(changed).parts[:-1])
        for suite in SUITES:
            if suite in reasons:
                continue
            own = text(suite)
            named = next((name for name in names if name in own), "")
            if named:
                reasons[suite] = f"names {named}"
                continue
            # A suite that lists a folder reaches every file in it: every one
            # of the folder's path parts quoted in it, and a listing call.
            if folders and all(f'"{folder}"' in own for folder in folders) and ("iterdir(" in own or "glob(" in own):
                reasons[suite] = f"lists the folder {changed.rsplit('/', 1)[0]}"
                continue
            # A test helper that names the file is the suite's own reach. A
            # module of the extension that names it is the suite's reach only
            # for a browser suite, which runs the page that module serves.
            for item in sorted(closures[suite]):
                if item == suite:
                    continue
                named = next((name for name in names if name in text(item)), "")
                if named and (modules[item].resolve().is_relative_to(HERE) or suite in BROWSER):
                    reasons[suite] = f"{item} names {named}"
                    break
        if not reasons and pathlib.PurePosixPath(changed).suffix in CODE:
            unreached.append(changed)
        for suite, why in reasons.items():
            chosen.setdefault(suite, why)
    return chosen, unreached


def _all_files() -> typing.List[pathlib.Path]:
    found = []
    for path in ROOT.rglob("*"):
        if path.is_file() and not any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            found.append(path)
    return found


def _names_of(changed: str, shared: typing.Set[str]) -> typing.List[str]:
    """How a suite would name this file: its file name when no other file
    has it; otherwise with its folder, as a path (``clipboard/ui.py``) or as
    a path built from parts (``"clipboard" / "ui.py"``), or as a dotted
    module (``clipboard.ui``)."""
    path = pathlib.PurePosixPath(changed)
    if path.name not in shared:
        return [path.name]
    if len(path.parts) < 2:
        # A shared name at the top of the checkout (README.md): only its own
        # path names it.
        return [f"ROOT / \"{path.name}\"", f'"{path.name}"'] if path.suffix in CODE else [f"ROOT / \"{path.name}\""]
    folder = path.parts[-2]
    names = [f"{folder}/{path.name}", f'"{folder}" / "{path.name}"']
    if path.suffix == ".py":
        names.append(f"{folder}.{path.stem}")
    return names


def _affected_plan(argv: typing.List[str]) -> typing.Optional[typing.List[str]]:
    """The suites ``--affected`` runs, printed with why; None for all."""
    base = "origin/main"
    if "--base" in argv:
        at = argv.index("--base")
        if at + 1 < len(argv):
            base = argv[at + 1]
    files = changed_files(base)
    if files is None:
        print(f"--affected: git cannot compare with {base}; running every suite.")
        return None
    if not files:
        print(f"--affected: nothing differs from {base}; nothing to run.")
        return []
    chosen, unreached = affected(files)
    print(f"--affected: {len(files)} changed file(s) against {base}.")
    if unreached:
        print("   reached by no suite, so every suite runs: " + ", ".join(unreached))
        return None
    for suite in SUITES:
        if suite in chosen:
            print(f"   {suite}: {chosen[suite]}")
    print(f"   {len(chosen)} of {len(SUITES)} suites.")
    return [suite for suite in SUITES if suite in chosen]


def main(argv: typing.Optional[typing.List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    suites = SUITES
    if "--affected" in argv:
        plan = _affected_plan(argv)
        if plan is not None:
            suites = plan
        if "--list" in argv:
            return 0
    import time

    started = time.monotonic()
    ok = True
    skipped = []
    for name in suites:
        if name in BROWSER:
            outcome = _run_isolated(name)
            if outcome == "skipped":
                skipped.append(name)
            elif outcome == "failed":
                ok = False
            continue
        try:
            module = __import__(name)
        except ImportError as error:
            if _is_optional(error):
                print(f"{name}: skipped ({error})")
                skipped.append(name)
                continue
            print(f"{name}: FAILED TO IMPORT ({error})")
            ok = False
            continue
        try:
            report = module.run()
        except ImportError as error:
            # A suite that imports an optional dependency *inside* a check
            # rather than at the top of the file. The skip above cannot see
            # one of those, and before this branch existed the exception
            # escaped the whole loop: one suite reaching for Gradio at line
            # 1606 aborted the run and silently took eleven later suites with
            # it, which is worse than either skipping or failing, because the
            # output still looked like a finished run.
            if _is_optional(error):
                print(f"{name}: skipped ({error})")
                skipped.append(name)
                continue
            print(f"{name}: FAILED ({error})")
            ok = False
            continue
        ok = report.report() and ok

    # A run that skipped most of itself and still said nothing is how a green
    # suite comes to mean very little. Say how much of it actually ran, and
    # let a caller that cares - CI - insist that all of it did.
    print(f"\n{round(time.monotonic() - started)} s.")
    if suites is not SUITES:
        print(f"{len(suites) - len(skipped)} of the {len(suites)} affected suites ran (of {len(SUITES)}); "
              "every suite runs on main after a merge.")
        # A skip is a broken environment here too: CI's pull request run is
        # this one.
        if skipped and os.environ.get("MINIPAINT_REQUIRE_ALL_SUITES"):
            missing = [name for name in skipped if name not in BROWSER or _browser_expected()]
            if missing:
                print(f"FAILED: MINIPAINT_REQUIRE_ALL_SUITES is set and these did not run: {', '.join(missing)}")
                ok = False
        return 0 if ok else 1
    if skipped:
        print(f"\n{len(skipped)} of {len(SUITES)} suites skipped: {', '.join(skipped)}")
        print("   install tests/requirements.txt to run them.")
        if os.environ.get("MINIPAINT_REQUIRE_ALL_SUITES"):
            missing = [name for name in skipped if name not in BROWSER or _browser_expected()]
            if missing:
                print(f"FAILED: MINIPAINT_REQUIRE_ALL_SUITES is set and these did not run: {', '.join(missing)}")
                ok = False
    else:
        print(f"\nall {len(SUITES)} suites ran.")
    return 0 if ok else 1


def _browser_expected() -> bool:
    """Whether a skipped browser suite should count as a failure.

    It should when something has gone to the trouble of installing a browser,
    which is the case in CI and generally not the case on a laptop.
    """
    import importlib.util

    return importlib.util.find_spec("playwright") is not None


if __name__ == "__main__":
    sys.exit(main())
