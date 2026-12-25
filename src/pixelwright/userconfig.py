"""The person's own settings, outside any project: `config.toml` in the config folder.

A project may come from someone else (a download, a cloned repository), so what decides
where an API key goes is read from here and never from the project's `pixelwright.toml`.
"""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path
from typing import Any

CONFIG_FILE = "config.toml"


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "pixelwright"


def provider_settings(name: str) -> dict[str, Any]:
    """`[providers.<name>]` of the person's own `config.toml` ({} when there is none)."""
    path = config_dir() / CONFIG_FILE
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    table = data.get("providers", {})
    table = table.get(name, {}) if isinstance(table, dict) else {}
    if not isinstance(table, dict):
        raise ValueError(f"{path}: [providers.{name}] must be a table")
    return table
