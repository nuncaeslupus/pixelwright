"""The approved crypt: a second scene, with nothing in the code made for it by hand."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image
from scipy import ndimage as nd

from pixelwright.guided.finish import beam_steps, finish, settings_from
from pixelwright.guided.icons import draw_icons
from pixelwright.guided.look import with_look
from pixelwright.guided.maps import Maps, load_maps
from pixelwright.guided.pixels import PixelPlan, make_plan
from pixelwright.guided.raster import Raster, luma

CRYPT = Path(__file__).resolve().parents[1] / "fixtures/guided/crypt"


def rgb(path: Path) -> Any:
    return np.asarray(Image.open(path).convert("RGB"))


def lab(a: Any) -> Any:
    return cv2.cvtColor(np.clip(a, 0, 255).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)


@pytest.fixture(scope="module")
def crypt() -> Maps:
    return load_maps(CRYPT / "maps")


@pytest.fixture(scope="module")
def painting() -> Image.Image:
    return Image.open(CRYPT / "paintings/lit.jpg").convert("RGB")


@pytest.fixture(scope="module")
def plan(crypt: Maps, painting: Image.Image) -> PixelPlan:
    return make_plan(crypt, painting)


@pytest.fixture(scope="module")
def box(crypt: Maps) -> Callable[[str], tuple[slice, slice]]:
    def of(group: str) -> tuple[slice, slice]:
        """Rows and columns of the scene that a thing covers."""
        k = crypt.multiple("object")
        ids = [i for i, t in crypt.things.items() if t.group == group]
        ys, xs = np.nonzero(np.isin(crypt["object"], ids))
        return slice(ys.min() // k, ys.max() // k + 1), slice(xs.min() // k, xs.max() // k + 1)

    return of


def test_crypt_gives_its_approved_still(
    crypt: Maps, painting: Image.Image, plan: PixelPlan
) -> None:
    raw = tomllib.loads((CRYPT / "scene.toml").read_text("utf-8"))["guided"]
    look = json.loads((CRYPT / "look.json").read_text("utf-8"))
    settings = settings_from(with_look(raw, look)["finish"], set(crypt.light_groups()))
    done = finish(crypt, painting, plan.picture.astype(float), plan.background, settings)
    picture = done.still.palette.rgb_array()[done.still.indices]
    away = np.linalg.norm(lab(picture) - lab(rgb(CRYPT / "still.png")), axis=-1)
    assert len(done.still.palette) <= 256
    assert away.mean() <= 1.0 and (away > 5).mean() <= 0.02


def test_no_painted_outline_stays_beside_a_candle(
    plan: PixelPlan, box: Callable[[str], tuple[slice, slice]]
) -> None:
    """The painter's candles are wider than the model's, with a black line around them."""
    rows, columns = box("candle.2")  # the tall one in the middle
    beside = plan.picture[rows.start + 6 : rows.stop - 3, columns.start - 2 : columns.stop + 2]
    assert luma(beside.astype(float)).min() > 45


@pytest.mark.parametrize("group", ["skull.1", "skull.2"])
def test_skull_has_two_eyes(
    crypt: Maps, painting: Image.Image, plan: PixelPlan, group: str,
    box: Callable[[str], tuple[slice, slice]],
) -> None:  # fmt: skip
    out = plan.picture.astype(float)
    draw_icons(Raster.build(crypt, painting), out, [])
    skull = luma(out[box(group)])
    holes = nd.binary_opening(skull < 0.22 * skull.max(), np.ones((2, 2)))
    assert nd.label(holes)[1] == 2


def test_skull_can_be_hidden_and_a_large_one_stays_painted(
    crypt: Maps, painting: Image.Image, plan: PixelPlan
) -> None:
    raster, painted = Raster.build(crypt, painting), plan.picture.astype(float)
    drawn, gone = painted.copy(), painted.copy()
    draw_icons(raster, drawn, [])
    draw_icons(raster, gone, ["skull.1", "skull.2"])
    assert (np.abs(drawn - gone).max(-1) > 20).sum() > 60
    tomb = {
        i: replace(t, icon="skull.bone" if t.group == "stone tomb" else "")
        for i, t in crypt.things.items()
    }
    large = painted.copy()
    draw_icons(Raster.build(replace(crypt, things=tomb), painting), large, [])
    assert (large == painted).all()


def test_beam_of_the_moon_goes_from_the_window_to_the_floor(crypt: Maps) -> None:
    steps, (w, h) = beam_steps(crypt, "moon"), crypt.scene_size
    rows, columns = np.nonzero(steps >= 4)
    assert (
        columns[rows < 30].size and columns[rows < 30].mean() < 0.2 * w
    )  # the window, on the left
    low = columns[rows > 0.68 * h]
    assert low.size and 0.35 * w < low.mean() < 0.6 * w  # the bars on the floor, before the tomb
    assert steps[:, w // 2 + 60 :].max() == 0  # the niche of the candles has none


@pytest.mark.parametrize("group", ["chain.1", "chain.2"])
def test_chain_has_links_with_holes(
    crypt: Maps, painting: Image.Image, plan: PixelPlan, group: str,
    box: Callable[[str], tuple[slice, slice]],
) -> None:  # fmt: skip
    out = plan.picture.astype(float)
    draw_icons(Raster.build(crypt, painting), out, [])
    rows, columns = box(group)
    tone = luma(out[rows])
    middle = (columns.start + columns.stop) // 2
    # down the middle of a chain: a dark hole of 2 px, then 4 px of iron, again and again
    runs = max(
        nd.label(nd.binary_opening(tone[:, x] < 0.3 * tone[:, x].max(), np.ones(2)))[1]
        for x in range(middle - 2, middle + 3)
    )
    assert runs >= 4
    gone = plan.picture.astype(float)
    draw_icons(Raster.build(crypt, painting), gone, [group])
    assert np.abs(gone - out).max(-1)[rows, columns].max() > 40


@pytest.mark.parametrize("low", [3, 5])
def test_covered_skull_keeps_its_place(
    crypt: Maps, painting: Image.Image, plan: PixelPlan, low: int,
    box: Callable[[str], tuple[slice, slice]],
) -> None:  # fmt: skip
    """Something stands in front of its lower part: the rest of it must not climb."""
    rows, columns = box("skull.1")
    k = crypt.multiple("object")
    high = slice((rows.stop - low) * k, (rows.stop + 3) * k)
    front = high, slice((columns.start - 2) * k, (columns.stop + 2) * k)
    ids, distance = crypt["object"].copy(), crypt["distance"].copy()
    ids[front], distance[front] = next(iter(crypt.things)), 1.0
    covered = replace(crypt, arrays={**crypt.arrays, "object": ids, "distance": distance})

    def top(maps: Maps) -> int:
        drawn, gone = plan.picture.astype(float), plan.picture.astype(float)
        draw_icons(Raster.build(maps, painting), drawn, [])
        draw_icons(Raster.build(maps, painting), gone, ["skull.1"])
        return int(np.nonzero(np.abs(drawn - gone).max(-1)[:, columns] > 20)[0].min())

    assert abs(top(covered) - top(crypt)) <= 1


def test_slanted_chain_stays_painted(
    crypt: Maps, painting: Image.Image, plan: PixelPlan, box: Callable[[str], tuple[slice, slice]]
) -> None:
    rows, columns = box("chain.1")
    k = crypt.multiple("object")
    ids = crypt["object"].copy()
    wall = next(i for i, t in crypt.things.items() if t.group == "wall")
    chain = [i for i, t in crypt.things.items() if t.group == "chain.1"]
    for y in range(rows.start * k, rows.stop * k):
        row, x = ids[y], np.nonzero(np.isin(ids[y], chain))[0]
        number = row[x]
        row[x] = wall
        row[x + (y - rows.start * k) // 4] = number
    slanted = replace(crypt, arrays={**crypt.arrays, "object": ids})
    drawn = plan.picture.astype(float)
    draw_icons(Raster.build(slanted, painting), drawn, [])
    assert (drawn[rows, columns] == plan.picture[rows, columns]).all()
