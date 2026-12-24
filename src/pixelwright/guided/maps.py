"""The maps of a scene (`maps/maps.npz` and `maps/objects.json`), read and checked.

Any 3D program may write them; the contract is in `status/m8/spec.md`, section 5. Files are
read as data only, and a fault is refused by a message that names it.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt

from pixelwright.guided import GuidedError

VERSION = 1
MAX_BYTES = 2 * 10**9  # unpacked; about three times a 1920x1080 scene with six lights
ARRAYS: dict[str, tuple[type[np.generic], int]] = {  # name -> type, channels
    "object": (np.uint16, 1),
    "distance": (np.float32, 1),
    "normal": (np.int8, 3),
    "contact": (np.uint8, 1),
    "floor": (np.uint8, 1),
}
OPTIONAL = {"contact", "floor"}
LIGHT = "light_"
AIR = "air_"  # metres of air lit by a sun along each line of sight; optional
SHARP, SMOOTH = 4, 2  # smallest multiple of the scene's size: maps with edges, and light
KINDS = ("point", "sun")
USES = ("", "door", "place")
Point = tuple[float, float, float]


class MapsError(GuidedError):
    pass


@dataclass(frozen=True)
class Camera:
    """Looks along +y; `horizon` is the row of the scene where eye level falls."""

    eye: Point
    tilt: float
    focal_px: float
    horizon: float


@dataclass(frozen=True)
class SceneLight:
    group: str
    kind: str
    colour: str  # rrggbb
    position: Point | None = None
    direction: Point | None = None
    power: float = 10.0  # how strong it is beside the others


@dataclass(frozen=True)
class Thing:
    """One object of the model. Rules read its role, material and group, never its name."""

    id: int
    name: str
    role: str = "plain"
    material: str = ""
    group: str = ""
    importance: float = 0.0
    box: tuple[Point, Point] | None = None  # metres, two opposite corners
    axis: tuple[Point, Point] | None = None  # metres, for long things
    width: tuple[float, float] | None = None  # metres: across the axis, and up
    round: bool = False
    icon: str = ""  # "mug.body": this part of the thing is drawn as an icon
    use: str = ""  # a door, or a place where a person has something to do


@dataclass(frozen=True)
class Maps:
    scene_size: tuple[int, int]  # width, height
    camera: Camera
    things: dict[int, Thing]
    lights: list[SceneLight]
    arrays: Mapping[str, npt.NDArray[Any]] = field(repr=False)

    def __getitem__(self, name: str) -> npt.NDArray[Any]:
        try:
            return self.arrays[name]
        except KeyError:
            raise MapsError(f"this step needs the map {name!r}, and maps.npz lacks it") from None

    def multiple(self, name: str) -> int:
        """Samples of a map per pixel of the scene, along each side."""
        return int(self[name].shape[1]) // self.scene_size[0]

    def light_groups(self) -> dict[str, list[str]]:
        """Arrays of each light group: `light_fire`, `light_fire_2` are two masks of `fire`."""
        groups: dict[str, list[str]] = {}
        for name in sorted(n for n in self.arrays if n.startswith(LIGHT)):
            group, _, number = name.removeprefix(LIGHT).rpartition("_")
            key = group if group and number.isdigit() else name.removeprefix(LIGHT)
            groups.setdefault(key, []).append(name)
        return groups


def load_maps(folder: Path) -> Maps:
    raw = _json(folder / "objects.json")
    if isinstance(raw.get("version"), bool) or raw.get("version") != VERSION:
        raise MapsError(f"objects.json: version {raw.get('version')!r}, this pw reads {VERSION}")
    size, scene = (_size(raw.get(k), k) for k in ("size", "scene_size"))
    camera = _camera(_table(raw.get("camera"), "camera"))
    lights = [_light(_table(v, f"lights[{i}]"), i) for i, v in enumerate(_list(raw, "lights"))]
    things: dict[int, Thing] = {}
    for i, item in enumerate(_list(raw, "objects")):
        thing = _thing(_table(item, f"objects[{i}]"), f"objects[{i}]")
        if thing.id in things:
            raise MapsError(f"objects.json: objects[{i}]: id {thing.id} is used twice")
        things[thing.id] = thing
    arrays = _arrays(folder / "maps.npz", scene)
    if arrays["object"].shape != size[::-1]:
        raise MapsError(f"maps.npz: object is not {size[0]}x{size[1]}, the size in objects.json")
    unknown = sorted(set(np.unique(arrays["object"]).tolist()) - things.keys() - {0})
    if unknown:
        raise MapsError(f"maps.npz: object {unknown[0]} is not listed in objects.json")
    distance = arrays["distance"]
    if not np.isfinite(distance).all():
        raise MapsError("maps.npz: distance must be finite")
    if distance.shape == arrays["object"].shape and (distance[arrays["object"] > 0] <= 0).any():
        raise MapsError("maps.npz: distance must be above 0 wherever there is an object")
    groups = {light.group for light in lights}
    maps = Maps(scene, camera, things, lights, arrays)
    for group in maps.light_groups():
        if group not in groups:
            raise MapsError(f"maps.npz: light_{group} has no light of that group in objects.json")
    for name in arrays:
        if name.startswith(AIR) and f"{LIGHT}{name.removeprefix(AIR)}" not in arrays:
            raise MapsError(f"maps.npz: {name} has no light map of that group")
    return maps


def _arrays(path: Path, scene: tuple[int, int]) -> dict[str, npt.NDArray[Any]]:
    try:
        with zipfile.ZipFile(path) as packed:
            for member in packed.infolist():
                if not member.filename.endswith(".npy"):
                    raise MapsError(f"{path.name}: {member.filename!r} is not an array")
            if sum(member.file_size for member in packed.infolist()) > MAX_BYTES:
                raise MapsError(f"{path.name}: larger than {MAX_BYTES // 10**9} GB when unpacked")
        with np.load(path, allow_pickle=False) as npz:
            arrays = {name: npz[name] for name in npz.files}
    except FileNotFoundError as exc:
        raise MapsError(f"{path} not found") from exc
    except MapsError:
        raise
    except (ValueError, OSError, EOFError, MemoryError, zipfile.BadZipFile, zlib.error) as exc:
        raise MapsError(f"{path.name}: cannot be read as plain arrays ({exc})") from exc
    for name in ARRAYS.keys() - OPTIONAL - arrays.keys():
        raise MapsError(f"{path.name}: the map {name!r} is missing")
    if not any(name.startswith(LIGHT) for name in arrays):
        raise MapsError(f"{path.name}: no light_<group> map")
    for name, array in arrays.items():
        light, air = name.startswith(LIGHT), name.startswith(AIR)
        if not light and not air and name not in ARRAYS:
            raise MapsError(f"{path.name}: unknown map {name!r}")
        dtype, channels = (np.float16, 3) if light else (np.float32, 1) if air else ARRAYS[name]
        shape = array.shape[2:]
        plain = () if channels == 1 else (channels,)
        if array.dtype != dtype or array.ndim < 2 or shape != plain:
            raise MapsError(
                f"{path.name}: {name} must be {np.dtype(dtype)} x {channels}, "
                f"got {array.dtype} {array.shape}"
            )
        times, least = array.shape[1] // scene[0], SMOOTH if light or air else SHARP
        if array.shape[:2] != (times * scene[1], times * scene[0]) or times < least:
            raise MapsError(
                f"{path.name}: {name} is {array.shape[1]}x{array.shape[0]}, not a whole "
                f"multiple ({least} or more) of {scene[0]}x{scene[1]}"
            )
        if (light or air) and not (np.isfinite(array).all() and array.min() >= 0):
            raise MapsError(f"{path.name}: {name} must be finite and not negative")
    return arrays


# --- objects.json -----------------------------------------------------------------------


def _json(path: Path) -> dict[str, Any]:
    try:
        return _table(json.loads(path.read_text(encoding="utf-8")), "the file")
    except FileNotFoundError as exc:
        raise MapsError(f"{path} not found") from exc
    except ValueError as exc:
        if isinstance(exc, MapsError):
            raise
        raise MapsError(f"{path.name}: not valid JSON ({exc})") from exc


def _table(raw: object, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise MapsError(f"objects.json: {where} must be an object, got {raw!r}")
    return raw


def _list(raw: dict[str, Any], key: str) -> list[Any]:
    value = raw.get(key)
    if not isinstance(value, list):
        raise MapsError(f"objects.json: {key} must be a list")
    return value


def _finite(v: object) -> bool:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return False
    return abs(v) < 1e12 if isinstance(v, int) else math.isfinite(v)


def _numbers(raw: object, count: int, where: str) -> tuple[float, ...]:
    if not isinstance(raw, list) or len(raw) != count or not all(_finite(v) for v in raw):
        raise MapsError(f"objects.json: {where} must be {count} numbers, got {raw!r}")
    return tuple(float(v) for v in raw)


def _number(raw: object, where: str) -> float:
    return _numbers([raw], 1, where)[0]


def _point(raw: object, where: str) -> Point:
    return cast(Point, _numbers(raw, 3, where))


def _pair(raw: object, where: str) -> tuple[Point, Point]:
    if not isinstance(raw, list) or len(raw) != 2:
        raise MapsError(f"objects.json: {where} must be two points, got {raw!r}")
    return _point(raw[0], where), _point(raw[1], where)


def _size(raw: object, where: str) -> tuple[int, int]:
    width, height = _numbers(raw, 2, where)
    if min(width, height) < 1 or width % 1 or height % 1:
        raise MapsError(f"objects.json: {where} must be [width, height] in pixels, got {raw!r}")
    return int(width), int(height)


def _camera(raw: dict[str, Any]) -> Camera:
    focal = _number(raw.get("focal_px"), "camera.focal_px")
    if focal <= 0:
        raise MapsError("objects.json: camera.focal_px must be above 0")
    return Camera(
        _point(raw.get("eye"), "camera.eye"),
        _number(raw.get("tilt", 0), "camera.tilt"),
        focal,
        _number(raw.get("horizon"), "camera.horizon"),
    )


def _light(raw: dict[str, Any], i: int) -> SceneLight:
    where, kind = f"lights[{i}]", raw.get("kind")
    if kind not in KINDS:
        raise MapsError(f"objects.json: {where}.kind must be one of {', '.join(KINDS)}")
    needed = "position" if kind == "point" else "direction"
    if needed not in raw:
        raise MapsError(f"objects.json: {where} needs a {needed}")
    place = {k: _point(raw[k], f"{where}.{k}") for k in ("position", "direction") if k in raw}
    colour = raw.get("colour", "ffffff")
    if not isinstance(colour, str) or not re.fullmatch("[0-9a-fA-F]{6}", colour):
        raise MapsError(f"objects.json: {where}.colour must be rrggbb, got {colour!r}")
    power = _number(raw.get("power", 10), f"{where}.power")
    if power < 0:
        raise MapsError(f"objects.json: {where}.power must be 0 or more")
    return SceneLight(str(raw.get("group", "")), kind, colour, **place, power=power)


def _thing(raw: dict[str, Any], where: str) -> Thing:
    number = _number(raw.get("id"), f"{where}.id")
    if not 0 < number < 2**16 or number % 1:
        raise MapsError(f"objects.json: {where}.id must be from 1 to 65535")
    importance = _number(raw.get("importance", 0), f"{where}.importance")
    if not 0 <= importance <= 1:
        raise MapsError(f"objects.json: {where}.importance must be from 0 to 1")
    turned = raw.get("round", False)
    if not isinstance(turned, bool):
        raise MapsError(f"objects.json: {where}.round must be true or false")
    use = str(raw.get("use", ""))
    if use not in USES:
        raise MapsError(f"objects.json: {where}.use must be door or place, got {use!r}")
    width = _numbers(raw["width"], 2, f"{where}.width") if "width" in raw else None
    return Thing(
        int(number),
        str(raw.get("name", "")),
        str(raw.get("role", "plain")),
        str(raw.get("material", "")),
        str(raw.get("group", "")),
        importance,
        _pair(raw["box"], f"{where}.box") if "box" in raw else None,
        _pair(raw["axis"], f"{where}.axis") if "axis" in raw else None,
        cast("tuple[float, float] | None", width),
        turned,
        str(raw.get("icon", "")),
        use,
    )
