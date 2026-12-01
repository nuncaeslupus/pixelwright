"""The painted-scene recipe: game palette limits, the vignette post effect, floating seeds."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from pixelwright.cli import main
from pixelwright.core.color import srgb8_to_oklab
from pixelwright.core.image import RGBImage
from pixelwright.core.layered import palette_of
from pixelwright.core.palette import Color
from pixelwright.flow import FLOAT_RING, floating_scene, merge_closest, palette_per_image
from pixelwright.io.png import write_png


def _noise(colors: list[tuple[int, int, int]], size: tuple[int, int], seed: int = 0) -> RGBImage:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(colors), size)
    return RGBImage.from_array(np.array(colors, np.uint8)[idx])


def test_merge_closest_cuts_to_the_limit_and_keeps_the_far_colours() -> None:
    colors = [Color(10, 10, 10), Color(11, 10, 10), Color(250, 250, 250), Color(120, 30, 30)]
    out = merge_closest(colors, 3)
    assert len(out) == 3 and Color(10, 10, 10) in out and Color(250, 250, 250) in out
    assert len(merge_closest(colors, 9)) == 4
    with pytest.raises(ValueError):
        merge_closest(colors, 0)


def test_the_game_palette_respects_max_colors() -> None:
    a = _noise([(20 + 12 * i, 80 + 5 * i, 30) for i in range(12)], (30, 30))
    b = _noise([(200, 20 * i, 40 + 10 * i) for i in range(12)], (30, 30), 1)
    assert len(palette_per_image([a, b], 10)) > 12
    assert len(palette_per_image([a, b], 10, max_colors=12)) == 12


def _scene(h: int = 90, w: int = 160) -> np.ndarray:
    rng = np.random.default_rng(3)
    return rng.integers(0, 255, (h, w, 3)).astype(np.uint8)


def test_a_small_scene_on_a_flat_background_is_floating() -> None:
    flat = np.full((90, 160, 3), (12, 12, 14), np.uint8)
    flat[30:60, 55:105] = _scene(30, 50)
    assert floating_scene(RGBImage.from_array(flat))
    assert FLOAT_RING < 0.5


def test_a_full_painting_is_not_floating() -> None:
    assert not floating_scene(RGBImage.from_array(_scene()))
    dark_edge = _scene()
    dark_edge[:, :8] = (5, 5, 5)  # only one side flat: a vignette-like edge, not a diorama
    assert not floating_scene(RGBImage.from_array(dark_edge))


def test_vignette_darkens_the_edges_with_no_new_colours(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ramp = [(40 + 20 * i, 60 + 18 * i, 90 + 10 * i) for i in range(10)]
    img = _noise(ramp, (60, 100))
    src = tmp_path / "scene.png"
    write_png(src, img)
    assert main(["vignette", str(src), "--strength", "0.3", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    out = np.asarray(
        __import__("PIL.Image", fromlist=["Image"])
        .open(tmp_path / "scene-vignette.png")
        .convert("RGBA")
    )
    assert data["data"]["changed"] > 0
    assert set(map(tuple, palette_of(out))) <= set(map(tuple, palette_of(img.rgba)))
    lum = srgb8_to_oklab(out[..., :3])[..., 0]
    assert lum[:6, :6].mean() < lum[27:33, 47:53].mean() - 0.03 or lum[:6, :6].mean() < lum.mean()
    assert main(["vignette", str(src), "--strength", "2", "--json"]) != 0
