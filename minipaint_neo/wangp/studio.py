"""The video WanGP's gallery shows, as a file on this machine.

Written for SD-Neo-ModelSwitchRefiner, whose conversation in the WanGP studio
can be shown a clip of the video WanGP's gallery plays (bridge 1.21.0, asked
on 2026-12-09: "we can also choose the video currently selected in gallery as
input for the LLM"). The page knows which video that is, by the address the
gallery plays it from; the file is on this machine, in WanGP's outputs. This
is the one function that turns the first into the second, read by name the
way ``presence.report()`` is.

AN ADDRESS NAMES A FILE AT MOST; IT NEVER CHOOSES ONE. What a page hands over
is text anybody could have written, so what is answered is a video in WanGP's
own outputs folder (``clipboard.outputs.folder()``) or nothing:

* the path the address names - Gradio's ``.../file=<path>`` - when it is a
  video inside that folder;
* else the newest video in that folder with the same file name, because
  Gradio may serve a copy from its own cache under another path;
* else ``None``. A path outside the folder is never read, whatever the
  address says, and nothing here writes, moves or deletes anything.

Nothing here logs: not the address, not a path, not a file's name.
"""

from __future__ import annotations

import os
import pathlib
import typing
import urllib.parse

#: The suffixes a gallery video may have: the outputs listing's own.
from ..clipboard.outputs import VIDEO_SUFFIXES

#: The longest address read. A gallery's address is a few hundred characters;
#: anything far longer is not one.
MAX_ADDRESS = 4096

#: Where in an address Gradio names the file it serves.
FILE_MARK = "file="


def named_path(src: typing.Any) -> str:
    """The path an address names - what follows Gradio's ``file=`` in it,
    decoded - or ``""``. Text only: nothing on disk is looked at."""
    address = str(src or "")[:MAX_ADDRESS]
    if not address:
        return ""
    address = address.split("#", 1)[0].split("?", 1)[0]
    # The first: what follows is the path, which may hold the mark itself.
    at = address.find(FILE_MARK)
    if at == -1:
        return ""
    found = urllib.parse.unquote(address[at + len(FILE_MARK):])
    if not found or "\x00" in found:
        return ""
    return found


def _base_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].strip()


def _key(path: typing.Any) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _inside(path: pathlib.Path, root: pathlib.Path) -> bool:
    """Whether ``path`` resolves to somewhere under ``root``: links and ``..``
    followed first, so neither leads out of it."""
    try:
        found = _key(path.resolve())
        base = _key(root.resolve())
    except (OSError, RuntimeError, ValueError):
        return False
    try:
        return os.path.commonpath([found, base]) == base and found != base
    except ValueError:
        # Different drives on Windows.
        return False


def _video(path: pathlib.Path) -> bool:
    try:
        return path.suffix.lower() in VIDEO_SUFFIXES and path.is_file()
    except OSError:
        return False


def video_file(src: typing.Any) -> typing.Optional[pathlib.Path]:
    """The video in WanGP's outputs the gallery address ``src`` names, or
    ``None``. See the module's comment for the rule; never raises."""
    try:
        from ..clipboard import outputs

        where = outputs.folder()
        if where is None:
            return None
        named = named_path(src)
        if not named:
            return None
        candidate = pathlib.Path(named)
        if candidate.is_absolute() and _inside(candidate, where) and _video(candidate):
            return candidate.resolve()
        wanted = _base_name(named)
        if not wanted or pathlib.Path(wanted).suffix.lower() not in VIDEO_SUFFIXES:
            return None
        matches = [one for one in outputs._folder_videos()
                   if os.path.normcase(str(one.get("name") or "")) == os.path.normcase(wanted)]
        for one in sorted(matches, key=lambda item: float(item.get("at") or 0.0), reverse=True):
            path = pathlib.Path(str(one.get("path") or ""))
            if _inside(path, where) and _video(path):
                return path.resolve()
        return None
    except Exception:
        return None


__all__ = ["FILE_MARK", "MAX_ADDRESS", "named_path", "video_file"]
