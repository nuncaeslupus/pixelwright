"""The maps contract: good folders load, broken ones are refused by naming the fault."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pixelwright.guided.maps import MapsError, load_maps
from pixelwright.scene import SceneError, parse_scene

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern/maps"
Arrays = dict[str, Any]


def good() -> tuple[dict[str, Any], Arrays]:
    """A 16x9 scene: one bench leg, one lamp."""
    objects = {
        "version": 1,
        "size": [64, 36],
        "scene_size": [16, 9],
        "camera": {"eye": [0, 0, 1.6], "tilt": 0, "focal_px": 12, "horizon": 4},
        "lights": [{"group": "fire", "kind": "point", "position": [0, 5, 1], "colour": "ff8636"}],
        "objects": [{"id": 7, "name": "bench leg", "role": "thin", "material": "oak"}],
    }
    arrays: Arrays = {
        "object": np.full((36, 64), 7, np.uint16),
        "distance": np.ones((36, 64), np.float32),
        "normal": np.zeros((36, 64, 3), np.int8),
        "light_fire": np.ones((18, 32, 3), np.float16),
    }
    return objects, arrays


def write(folder: Path, objects: dict[str, Any], arrays: Arrays) -> Path:
    (folder / "objects.json").write_text(json.dumps(objects), encoding="utf-8")
    np.savez_compressed(folder / "maps.npz", **arrays)
    return folder


def no_distance(objects: dict[str, Any], arrays: Arrays) -> None:
    del arrays["distance"]


def future_version(objects: dict[str, Any], arrays: Arrays) -> None:
    objects["version"] = 2


def uneven_size(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["normal"] = np.zeros((40, 64, 3), np.int8)


def wrong_type(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["distance"] = arrays["distance"].astype(np.float64)


def unlisted_object(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["object"][0, 0] = 9


def pickled(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["distance"] = np.array([{"not": "an array"}], dtype=object)


def flat(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["distance"] = np.float32(1)


def no_number(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["distance"][3, 3] = np.nan


def at_the_camera(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["distance"][3, 3] = 0


def endless_light(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["light_fire"][0, 0] = np.inf


def light_without_lamp(objects: dict[str, Any], arrays: Arrays) -> None:
    arrays["light_moon"] = arrays["light_fire"]


BROKEN: list[tuple[Callable[[dict[str, Any], Arrays], None], str]] = [
    (no_distance, "map 'distance' is missing"),
    (future_version, "version 2"),
    (uneven_size, "normal is 64x40, not a whole multiple"),
    (wrong_type, "distance must be float32"),
    (unlisted_object, "object 9 is not listed"),
    (pickled, "cannot be read as plain arrays"),
    (flat, "distance must be float32"),
    (no_number, "distance must be finite"),
    (at_the_camera, "distance must be above 0"),
    (endless_light, "light_fire must be finite"),
    (light_without_lamp, "light_moon has no light"),
]


def test_maps_missing_array_names_it(tmp_path: Path) -> None:
    refused = 0
    for i, (damage, message) in enumerate(BROKEN):
        objects, arrays = good()
        damage(objects, arrays)
        folder = tmp_path / str(i)
        folder.mkdir()
        with pytest.raises(MapsError, match=re.escape(message)):
            load_maps(write(folder, objects, arrays))
        refused += 1
    assert refused == len(BROKEN)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"objects": [{"id": 7}, {"id": 7}]}, "id 7 is used twice"),
        ({"objects": [{"id": 7, "importance": 2}]}, "importance must be from 0 to 1"),
        ({"objects": [{"id": 7, "box": [[0, 0, 0]]}]}, "box must be two points"),
        ({"lights": [{"group": "moon", "kind": "sun"}]}, "needs a direction"),
        ({"scene_size": [0, 9]}, "scene_size must be"),
        ({"camera": None}, "camera must be an object"),
        ({"version": True}, "version"),
        ({"objects": [{"id": True}]}, "id"),
        ({"objects": [{"id": 7, "round": "no"}]}, "round must be true or false"),
        ({"objects": [{"id": 7, "box": [[0, 0, 0], [10**400, 1, 1]]}]}, "box must be 3 numbers"),
        ({"lights": [{"kind": "point", "position": [0, 5, 1], "colour": "red"}]}, "rrggbb"),
        ({"lights": [{"kind": "point", "position": [0, 5, 1], "power": -1}]}, "power must be 0"),
    ],
)
def test_bad_description_is_refused(tmp_path: Path, change: dict[str, Any], message: str) -> None:
    objects, arrays = good()
    with pytest.raises(MapsError, match=message):
        load_maps(write(tmp_path, objects | change, arrays))


def test_damaged_file_is_refused(tmp_path: Path) -> None:
    folder = write(tmp_path, *good())
    whole = (folder / "maps.npz").read_bytes()
    refused = 0
    for at in range(60, len(whole) - 200, 97):  # one byte flipped, all along the arrays
        (folder / "maps.npz").write_bytes(whole[:at] + bytes([whole[at] ^ 255]) + whole[at + 1 :])
        try:
            load_maps(folder)
        except MapsError:  # any other error would reach the user as a traceback
            refused += 1
    assert refused > 5
    with zipfile.ZipFile(folder / "maps.npz", "w") as packed:
        packed.writestr("object", b"no array")
    with pytest.raises(MapsError, match="is not an array"):
        load_maps(folder)


def test_missing_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(MapsError, match="not found"):
        load_maps(tmp_path)


def test_optional_map_is_named_only_when_a_step_needs_it(tmp_path: Path) -> None:
    objects, arrays = good()
    arrays["light_fire_2"] = arrays["light_fire"]
    maps = load_maps(write(tmp_path, objects, arrays))
    assert (maps.multiple("object"), maps.multiple("light_fire")) == (4, 2)
    assert maps.light_groups() == {"fire": ["light_fire", "light_fire_2"]}
    with pytest.raises(MapsError, match="needs the map 'contact'"):
        maps["contact"]


def test_frozen_tavern_follows_the_contract() -> None:
    maps = load_maps(TAVERN)
    assert maps.scene_size == (320, 180)
    assert maps.light_groups().keys() == {"fire", "candles", "moon"}
    assert {light.group for light in maps.lights} == {"fire", "candles", "moon"}
    # a rail's box, seen through the camera, covers the pixels that carry its number
    rail = next(t for t in maps.things.values() if t.name.startswith("handrail"))
    assert rail.axis is not None
    camera, times = maps.camera, maps.multiple("object")
    rows, columns = np.nonzero(maps["object"] == rail.id)
    x = [160 + camera.focal_px * p[0] / p[1] for p in rail.axis]
    y = [camera.horizon - camera.focal_px * (p[2] - camera.eye[2]) / p[1] for p in rail.axis]
    assert min(x) - 4 <= columns.min() / times and columns.max() / times <= max(x) + 4
    assert min(y) - 4 <= rows.min() / times and rows.max() / times <= max(y) + 4


GUIDED = """
[scene]
horizon = 80
scale = { person = { y = 170, height = 100 } }
"""


def test_guided_scene_without_background_loads() -> None:
    raw = tomllib.loads(GUIDED + "[guided]\n")
    scene = parse_scene(raw, "tavern", Path("tavern.toml"), (320, 180))
    assert (scene.guided, scene.backgrounds) == ({}, [])
    with pytest.raises(SceneError, match=r"add a \[\[background\]\]"):
        parse_scene(tomllib.loads(GUIDED), "tavern", Path("tavern.toml"), (320, 180))


def test_pw_works_without_scene3d_extra() -> None:
    code = """
import sys
sys.modules["scipy"] = sys.modules["cv2"] = None  # as if they were not installed
from pixelwright.cli import main
from pixelwright.guided import GuidedError, maps, require_extra
try:
    require_extra()
except GuidedError as error:
    print(error)
try:
    main(["--help"])
except SystemExit as stop:
    sys.exit(stop.code)
"""
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "pixelwright[scene3d]" in run.stdout
    assert "usage" in run.stdout.lower()
