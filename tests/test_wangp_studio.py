"""The video WanGP's gallery shows, as a file: ``studio.video_file(src)``.

SD-Neo-ModelSwitchRefiner's conversation in the WanGP studio asks for the
video WanGP's gallery plays, by the address the page plays it from (bridge
1.21.0's ``studioVideo()``), so it can cut a clip of it for the language model.
The address is text a page hands over; what is answered is a video in WanGP's
own outputs folder or nothing. These checks hold that rule: a path the address
names inside the folder, a copy Gradio serves from elsewhere found by its name,
and everything outside the folder - a path, a ``..``, a link, another kind of
file, another drive - answered with nothing.
"""

from harness import Results, setup_path

setup_path()

import os  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import urllib.parse  # noqa: E402

from minipaint_neo.clipboard import config, outputs  # noqa: E402
from minipaint_neo.wangp import config as wangp_config  # noqa: E402
from minipaint_neo.wangp import studio  # noqa: E402


def address(path, proxied=True) -> str:
    """The address a Gradio 5 gallery plays a file from, through the proxy."""
    named = "gradio_api/file=" + urllib.parse.quote(str(path), safe="")
    return ("https://forge.example:7860/wan2gp/" if proxied else "/") + named


def write(path: pathlib.Path, data: bytes = b"video", at: float = 0.0) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if at:
        os.utime(path, (at, at))
    return path


def naming_checks(r: Results) -> None:
    r.check("the path is what follows Gradio's file=, decoded",
            studio.named_path("https://h/x/gradio_api/file=C%3A%5Cout%5Ca%20b.mp4") == "C:\\out\\a b.mp4")
    r.check("a query and a fragment are not part of it",
            studio.named_path("/gradio_api/file=/o/clip.mp4?t=1#x") == "/o/clip.mp4")
    r.check("an address with no file= names nothing", studio.named_path("/o/clip.mp4") == "")
    r.check("a path that holds file= itself is read whole, from Gradio's mark",
            studio.named_path("/gradio_api/file=/o/profile=1/clip.mp4") == "/o/profile=1/clip.mp4")
    r.check("nor does an empty one, or something that is not text",
            studio.named_path("") == "" and studio.named_path(None) == "" and studio.named_path(12) == "")
    r.check("a NUL in the path names nothing", studio.named_path("/gradio_api/file=/o/a%00.mp4") == "")
    r.check("an address past the longest read is cut, never read whole",
            len(studio.named_path("/gradio_api/file=/" + "a" * 10000)) < studio.MAX_ADDRESS)


def folder_checks(r: Results, base: pathlib.Path) -> None:
    folder = base / "outputs"
    inside = write(folder / "2026-12-09-clip.mp4")
    nested = write(folder / "day" / "late.webm")
    outside = write(base / "elsewhere" / "secret.mp4")
    picture = write(folder / "still.png", b"png")
    config.update(outputs_folder=str(folder))
    outputs.forget_listing_for_tests()

    r.check("a video in WanGP's outputs, named by its own path, is that file",
            studio.video_file(address(inside)) == inside.resolve())
    r.check("and one in a folder inside it", studio.video_file(address(nested)) == nested.resolve())
    r.check("an address without the proxy's prefix names it too",
            studio.video_file(address(inside, proxied=False)) == inside.resolve())
    r.check("a video outside WanGP's outputs is never answered, by its path",
            studio.video_file(address(outside)) is None)
    r.check("nor by a path that climbs out with ..",
            studio.video_file(address(str(folder) + os.sep + ".." + os.sep + "elsewhere"
                                      + os.sep + "secret.mp4")) is None)
    r.check("a picture in the outputs is not a video", studio.video_file(address(picture)) is None)
    r.check("nor is the folder itself", studio.video_file(address(folder)) is None)
    r.check("a file that is not there is nothing", studio.video_file(address(folder / "gone.mp4")) is None)

    # Gradio may serve a copy from its cache: the same name, another path.
    copy = write(base / "gradio-cache" / "abc123" / "2026-12-09-clip.mp4")
    r.check("a copy served from elsewhere is found in the outputs by its name",
            studio.video_file(address(copy)) == inside.resolve())
    now = time.time()
    older = write(folder / "a" / "same.mp4", at=now - 100)
    newer = write(folder / "b" / "same.mp4", at=now)
    outputs.forget_listing_for_tests()
    r.check("and of two with that name, the newest",
            studio.video_file(address(base / "cache" / "same.mp4")) == newer.resolve()
            and older.exists())
    r.check("a name the outputs do not hold is nothing",
            studio.video_file(address(base / "cache" / "other.mp4")) is None)
    r.check("a name that is not a video's is nothing, wherever it is",
            studio.video_file(address(base / "cache" / "still.png")) is None)

    if hasattr(os, "symlink"):
        link = folder / "link.mp4"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            link = None
        if link is not None:
            outputs.forget_listing_for_tests()
            r.check("a link inside the outputs that leads out of them is not followed out",
                    studio.video_file(address(link)) is None)
            link.unlink()

    config.update(outputs_folder=str(base / "not there"))
    outputs.forget_listing_for_tests()
    r.check("with no outputs folder, nothing is answered",
            studio.video_file(address(inside)) is None)
    config.update(outputs_folder="")
    outputs.forget_listing_for_tests()


def listing_checks(r: Results, base: pathlib.Path) -> None:
    """The folder's listing is trusted for names, never for where a file is:
    an entry that resolves outside the folder is not answered."""
    folder = base / "listed"
    folder.mkdir(parents=True, exist_ok=True)
    stray = write(base / "beyond" / "named.mp4")
    config.update(outputs_folder=str(folder))
    original = outputs._folder_videos
    outputs._folder_videos = lambda fresh=False: [{"id": "x", "path": str(stray), "name": "named.mp4",
                                                   "size": 5, "at": time.time()}]
    try:
        r.check("an entry of the listing outside WanGP's outputs is not answered",
                studio.video_file(address(base / "cache" / "named.mp4")) is None)
    finally:
        outputs._folder_videos = original
        config.update(outputs_folder="")
        outputs.forget_listing_for_tests()


def failure_checks(r: Results) -> None:
    original = outputs.folder

    def broken():
        raise RuntimeError("the setup cannot be read")

    outputs.folder = broken
    try:
        r.check("a failure inside is no answer, never an exception",
                studio.video_file(address("/o/clip.mp4")) is None)
    finally:
        outputs.folder = original


def quiet_checks(r: Results) -> None:
    import inspect

    source = inspect.getsource(studio)
    r.check("nothing here logs: no logger, no print",
            "logging" not in source and "print(" not in source and "_journal" not in source)
    r.check("and nothing here writes, moves or deletes",
            not any(word in source for word in ("unlink(", "rename(", "os.replace(", "shutil", "write_bytes",
                                                 "write_text", "rmtree", "os.remove(", "open(")))


def run() -> Results:
    r = Results("wangp studio")
    with tempfile.TemporaryDirectory() as scratch:
        base = pathlib.Path(scratch)
        wangp_config.use_config_dir(base / "data")
        config.use_config_dir(base / "data")
        try:
            naming_checks(r)
            folder_checks(r, base)
            listing_checks(r, base)
            failure_checks(r)
            quiet_checks(r)
        finally:
            outputs.forget_listing_for_tests()
            config.use_config_dir(None)
            wangp_config.use_config_dir(None)
    return r


if __name__ == "__main__":
    raise SystemExit(0 if run().report() else 1)
