"""Styles: named folders with the settings of the phases, the prompt, colours and lessons.

`default` is shipped here and is the look approved on the tavern. A person's own are in
`styles/<name>/` of the project and say only what they change. Values apply in this order:
default, type of scene, the person's style, the scene (`status/m8/spec.md`, D-M8-12).
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pixelwright.guided import GuidedError
from pixelwright.io.palette_io import read_palette

SHIPPED = Path(__file__).parent
DEFAULT = "default"
FOLDER = "styles"
PHASES = ("pixels", "finish", "preview")
STYLE, PROMPT, LESSONS, RAMPS, SHARED = (
    "style.toml", "prompt.md", "lessons.md", "ramps.json", "shared.gpl",
)  # fmt: skip


def folder_of(root: Path, name: str) -> Path:
    if name == DEFAULT:
        return SHIPPED / DEFAULT
    if not re.fullmatch(r"[\w-]+", name):
        raise GuidedError(f"style {name!r}: use letters, digits, - and _")
    folder = root / FOLDER / name
    if not (folder / STYLE).is_file():
        raise GuidedError(f"{folder / STYLE} not found: `pw scene style {name}` starts a style")
    return folder


def resolve(root: Path, guided: Mapping[str, Any]) -> dict[str, Any]:
    """The [guided] table of a scene with all that its style and its type give."""
    name, kind = guided.get("style", DEFAULT), guided.get("type", "interior")
    for key, value in (("style", name), ("type", kind)):
        if not isinstance(value, str):
            raise GuidedError(f"[guided] {key} must be a name, got {value!r}")
    default = _read(SHIPPED / DEFAULT)
    own = _read(folder_of(root, name)) if name != DEFAULT else {}
    if own:
        _known(own, default, folder_of(root, name) / STYLE)
    types = [style.get("types", {}) for style in (default, own)]
    if not any(kind in some for some in types):
        known = ", ".join(sorted({k for some in types for k in some}))
        raise GuidedError(f"[guided] type {kind!r} is not known: {known}")
    layers = {
        "default style": default,
        f"default style, {kind}": types[0].get(kind, {}),
        f"style {name}": own,
        f"style {name}, {kind}": types[1].get(kind, {}),
        "guided": guided,
    }
    out = dict(guided)
    for phase in PHASES:
        values: dict[str, Any] = {}
        for where, layer in layers.items():
            values = _over(values, layer.get(phase, {}), f"{where}.{phase}")
        if values:
            out[phase] = values
    finish = out.setdefault("finish", {})
    if not isinstance(finish.get("lights", {}), Mapping):
        raise GuidedError("[guided.finish] lights must be a table of light groups")
    mine = guided.get("finish", {})  # a style may speak of groups that this scene lacks
    spare = set(finish.get("lights", {})) - set(mine.get("lights", {}))
    if "hide" not in mine and isinstance(finish.get("hide"), list):
        spare |= {str(group) for group in finish["hide"]}
    if spare:
        finish["optional"] = sorted(spare)
    if "shared" not in finish and (shared := _shared(root, name)):
        finish["shared"] = shared
    if "ramps" not in finish and (ramps := library(root, name)):
        finish["ramps"] = ramps
    return out


def _over(low: Mapping[str, Any], high: object, where: str) -> dict[str, Any]:
    if not isinstance(high, Mapping):
        raise GuidedError(f"{where}: expected a table")
    out = dict(low)
    for key, value in high.items():
        both = isinstance(value, Mapping) and isinstance(out.get(key), Mapping)
        out[key] = _over(out[key], value, f"{where}.{key}") if both else value
    return out


def _read(folder: Path) -> dict[str, Any]:
    path = folder / STYLE
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise GuidedError(f"{path}: {exc}") from exc
    tables = {"": raw, **{f"types.{k}": v for k, v in _table(raw, "types", path).items()}}
    for where, table in tables.items():
        if not isinstance(table, dict):
            raise GuidedError(f"{path}: [{where}] must be a table")
        for key in table:
            if key not in PHASES and (where or key != "types"):
                raise GuidedError(f"{path}: unknown {key!r} ({', '.join(PHASES)}, types)")
            _table(table, key, path)
    return raw


def _known(own: Mapping[str, Any], default: Mapping[str, Any], path: Path) -> None:
    """Say what is wrong with a style in its own file, and not in the scenes that use it."""
    for table in (own, *own.get("types", {}).values()):
        for phase in PHASES:
            for key, value in table.get(phase, {}).items():
                if phase == "finish" and key in ("lights", "hide"):
                    good = isinstance(value, dict if key == "lights" else list)
                elif key not in default[phase]:
                    raise GuidedError(f"{path}: [{phase}] has no setting {key!r}")
                else:
                    good = isinstance(value, int | float) and not isinstance(value, bool)
                if key == "lights" and good:
                    good = all(
                        isinstance(light, dict) and not set(light) - {"weight", "tint"}
                        for light in value.values()
                    )
                if not good:
                    raise GuidedError(f"{path}: [{phase}] {key} cannot be {value!r}")


def _table(raw: Mapping[str, Any], key: str, path: Path) -> dict[str, Any]:
    value = raw.get(key, {})
    if not isinstance(value, dict):
        raise GuidedError(f"{path}: [{key}] must be a table")
    return value


def _shared(root: Path, name: str) -> list[str]:
    """The colours that every scene of the style has, in the same place of its palette."""
    path = folder_of(root, name) / SHARED
    if not path.is_file():
        return []
    try:
        return [c.hex for c in read_palette(path).colors]
    except (OSError, ValueError) as exc:
        raise GuidedError(f"{path}: not a palette ({exc})") from exc


def library(root: Path, name: str) -> dict[str, list[str]]:
    """Ramps by material, dark to light: the default ones and the style's own over them."""
    out: dict[str, list[str]] = {}
    for folder in dict.fromkeys((SHIPPED / DEFAULT, folder_of(root, name))):
        out |= _ramps(folder / RAMPS)
    return out


def _ramps(path: Path) -> dict[str, list[str]]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GuidedError(f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise GuidedError(f"{path}: must hold a list of colours for each material")
    for name, ramp in raw.items():
        if not isinstance(ramp, list) or not all(
            isinstance(c, str) and re.fullmatch("[0-9a-fA-F]{6}", c) for c in ramp
        ):
            raise GuidedError(f"{path}: {name}: must be a list of colours like 7a4c2b")
    return raw


def text(root: Path, name: str, file: str) -> str:
    """The prompt or the lessons: the style's own, or else the default."""
    path = folder_of(root, name) / file
    return (path if path.is_file() else SHIPPED / DEFAULT / file).read_text(encoding="utf-8")


def start(root: Path, name: str) -> list[Path]:
    """A new style that changes nothing yet, with every value at hand to change."""
    if name == DEFAULT or not re.fullmatch(r"[\w-]+", name):
        raise GuidedError(f"style {name!r}: use a name of its own, with letters, digits, - and _")
    folder = root / FOLDER / name
    if folder.exists():
        raise GuidedError(f"{folder} exists already")
    folder.mkdir(parents=True)
    source = SHIPPED / DEFAULT
    lines = (source / STYLE).read_text(encoding="utf-8").splitlines()
    quiet = [f"# {line}" if re.match(r"\w+ = ", line) else line for line in lines]
    head = f"# Style {name}: take the # off a line to change its value.\n"
    (folder / STYLE).write_text(head + "\n".join(quiet[1:]) + "\n", encoding="utf-8")
    for file in (PROMPT, LESSONS):
        (folder / file).write_text((source / file).read_text(encoding="utf-8"), encoding="utf-8")
    return [folder / file for file in (STYLE, PROMPT, LESSONS)]


def learn(root: Path, name: str, ramps: Mapping[str, list[str]]) -> Path:
    """Add the ramps of an approved scene; a material that the style has keeps its own."""
    if name == DEFAULT:
        raise GuidedError("the default style does not learn: give the scene a style of its own")
    path = folder_of(root, name) / RAMPS
    both = {**ramps, **_ramps(path)}
    path.write_text(json.dumps(dict(sorted(both.items())), indent=1) + "\n", encoding="utf-8")
    return path
