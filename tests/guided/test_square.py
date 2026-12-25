"""The square by day: a third scene, two screens wide and outdoors, made with settings only."""

from __future__ import annotations

import json
import math
import tomllib
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from pixelwright.guided.finish import finish, settings_from
from pixelwright.guided.look import with_look
from pixelwright.guided.maps import Maps, load_maps
from pixelwright.guided.pixels import make_plan
from pixelwright.guided.pixels import settings_from as plan_settings
from pixelwright.guided.styles import resolve

SQUARE = Path(__file__).resolve().parents[1] / "fixtures/guided/square"


def lab(a: Any) -> Any:
    return cv2.cvtColor(a.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)


@pytest.fixture(scope="module")
def square() -> Maps:
    return load_maps(SQUARE / "maps")


def test_square_builds_from_settings(square: Maps, tmp_path: Path) -> None:
    scene = tomllib.loads((SQUARE / "scene.toml").read_text("utf-8"))
    raw = resolve(tmp_path, scene["guided"])  # the shared style, for an exterior
    look = json.loads((SQUARE / "look.json").read_text("utf-8"))
    painting = Image.open(SQUARE / "painting.jpg").convert("RGB")
    now = with_look(raw, look)
    plan = make_plan(square, painting, plan_settings(now.get("pixels", {})))
    settings = settings_from(now["finish"], set(square.light_groups()))
    done = finish(square, painting, plan.picture.astype(float), plan.background, settings)
    picture = done.still.palette.rgb_array()[done.still.indices]
    still = np.asarray(Image.open(SQUARE / "still.png").convert("RGB"))
    assert picture.shape == still.shape == (180, 640, 3)
    assert len(done.still.palette) <= 256
    away = np.linalg.norm(lab(picture) - lab(still), axis=-1)
    assert away.mean() <= 1.0 and (away > 5).mean() <= 0.02


def test_lens_does_not_stretch_the_sides(square: Maps) -> None:
    """Two screens through the lens of one see 108 degrees: lanterns and doors came out fat."""
    seen = 2 * math.degrees(math.atan(square.scene_size[0] / 2 / square.camera.focal_px))
    assert seen <= 85
