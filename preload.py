"""Forge runs this after its version check and before it reads any settings.

The one moment at which settings an update took away can be put back as files
(``minipaint_neo.forge_backup``). Nothing here may stop Forge from starting.
"""

import pathlib
import sys

_root = str(pathlib.Path(__file__).resolve().parent)
if _root not in sys.path:
    sys.path.insert(0, _root)


def preload(_parser):
    try:
        from minipaint_neo import forge_backup

        forge_backup.on_preload()
    except Exception as error:
        print(f"MiniPaint settings backup: not running ({type(error).__name__}).")
