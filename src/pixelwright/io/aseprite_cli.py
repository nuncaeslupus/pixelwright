"""Where Aseprite is on this computer. The Lua scripts for it are in `plugin/aseprite/`."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ENV_BINARY = "PW_ASEPRITE"


def find_aseprite() -> Path | None:
    """`$PW_ASEPRITE`, else `aseprite` on PATH."""
    configured = os.environ.get(ENV_BINARY)
    found = configured or shutil.which("aseprite")
    return Path(found) if found and Path(found).is_file() else None
