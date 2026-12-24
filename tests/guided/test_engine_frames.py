"""T93: four pictures that a real engine made from the export of the tavern, and what must hold in
them. `tests/fixtures/engine/README.md` says how to make them again; no engine is needed here."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy import ndimage as nd

from pixelwright.guided.blend import to_lab

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ENGINE, TAVERN = FIXTURES / "engine", FIXTURES / "guided/tavern"
SIDE = 0.45  # of the width of the drawing: the part that faces the window


def frame(name: str) -> Any:
    return np.asarray(Image.open(ENGINE / f"{name}.png").convert("RGB")).astype(int)


def drawing(name: str) -> tuple[Any, tuple[int, int]]:
    """Where the character is in a frame, and its corner."""
    x, y = json.loads((ENGINE / "where.json").read_text("utf-8"))[name]
    alpha = np.asarray(Image.open(ENGINE / "godot/character.png"))[..., 3] > 127
    out = np.zeros((180, 320), bool)
    out[y : y + alpha.shape[0], x : x + alpha.shape[1]] = alpha
    return out, (x, y)


def moonlight() -> tuple[Any, Any, Any]:
    """Of `moon-on`: the pixels of the character that the moon changes, those of the floor that
    the character takes it from, and the character. Only the moon differs from `moon-off`."""
    changed = (frame("moon-on") != frame("moon-off")).any(-1)
    body, _ = drawing("moon-on")
    return changed & body, changed & ~body, body


def lit_from_the_window() -> bool:
    """The window is on the left: light there, and none on the other side."""
    lit, _, body = moonlight()
    columns = np.nonzero(body.any(0))[0]
    window = 19  # its column in the picture
    assert window < columns[0] + 5
    limit = columns[0] + SIDE * np.ptp(columns)
    colder = to_lab(frame("moon-on"))[..., 2] < to_lab(frame("moon-off"))[..., 2]
    return bool(
        lit.sum() >= 40 and (np.nonzero(lit)[1] <= limit).all() and colder[lit].mean() > 0.9
    )


def bars_are_seen() -> bool:
    """Down the lit side, light and shadow take turns: in several columns of the drawing a bar
    parts the light. The black lines of the drawing stay black in any light, so they are no bar."""
    lit, _, body = moonlight()
    shows = body & (to_lab(frame("moon-off"))[..., 0] > 12)
    parted = 0
    for column in np.unique(np.nonzero(lit)[1]):
        rows = np.nonzero(lit[:, column])[0]
        bars = [
            (a, b)
            for a, b in itertools.pairwise(rows)
            if body[a : b + 1, column].all() and shows[a + 1 : b, column].sum() >= 2
        ]
        parted += bool(bars)
    return parted >= 4


def shadow_stays_in_the_moonlight() -> bool:
    """Whatever the shadow darkens was moonlit floor, and it falls away from the window."""
    _, shadow, body = moonlight()
    empty = to_lab(frame("empty"))
    moonlit = (empty[..., 2] < -8) & (empty[..., 0] > 50)
    around = nd.binary_dilation(moonlit, iterations=6)  # its pale edge
    change = to_lab(frame("moon-on"))[..., 0] - empty[..., 0]
    feet = np.nonzero(body)[0].max()
    rows, columns = np.nonzero(shadow)
    return bool(
        (shadow & moonlit).sum() >= 100
        and (shadow & ~around).sum() == 0
        and change[shadow & moonlit].mean() < -15
        and change[shadow].max() < 6  # the nearest colour of the scene may be a bit lighter
        and rows.min() >= feet - 3
        and columns.mean() > np.nonzero(body)[1].mean()
    )


def bench_hides_the_legs() -> bool:
    """The bench is whole in front of the character, who shows above it and between its legs."""
    ids = np.asarray(np.load(TAVERN / "maps/maps.npz")["object"])[3::6, 3::6]
    things = json.loads((TAVERN / "maps/objects.json").read_text("utf-8"))["objects"]
    bench = np.isin(ids, [t["id"] for t in things if t["name"] == "bench.0944"])
    body, _ = drawing("bench")
    changed = (frame("bench") != frame("empty")).any(-1)
    hidden = bench & body
    top = np.nonzero(bench)[0].min()
    above = np.arange(180)[:, None] < top - 2
    below = np.arange(180)[:, None] > np.nonzero(bench & body)[0].max() + 2
    return bool(
        hidden.sum() >= 30
        and changed[hidden].mean() <= 0.15  # the painter's edge is not quite the model's
        and changed[body & above].mean() > 0.95
        and changed[body & below].sum() >= 20
    )


def test_engine_frames_four_checks() -> None:
    checks = {
        "light only on the side of the window": lit_from_the_window(),
        "bars on the character": bars_are_seen(),
        "shadow inside the moonlight": shadow_stays_in_the_moonlight(),
        "legs behind the bench": bench_hides_the_legs(),
    }
    assert [name for name, passed in checks.items() if not passed] == []


def test_engine_keeps_the_picture() -> None:
    """With nobody in it, the room is the still, and no frame has a colour of its own."""
    empty = frame("empty")
    colours = {tuple(c) for c in np.unique(empty.reshape(-1, 3), axis=0).tolist()}
    assert len(colours) <= 256
    still = np.asarray(Image.open(TAVERN / "look/still.png").convert("RGB"))
    away = np.linalg.norm(to_lab(empty.astype(float)) - to_lab(still.astype(float)), axis=-1)
    assert away.mean() <= 2
    for name in ("moon-off", "moon-on", "bench"):
        assert len(np.unique(frame(name).reshape(-1, 3), axis=0)) <= 256, name
