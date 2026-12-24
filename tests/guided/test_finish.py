"""Phase 5: the finished still against the approved one, its palette, and what it refuses."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.guided import GuidedError
from pixelwright.guided.blend import MAIN, blended, open_painting
from pixelwright.guided.finish import (
    Finish,
    FinishSettings,
    finish,
    finish_light,
    save_finish,
    settings_from,
)
from pixelwright.guided.look import LOOK, with_look
from pixelwright.guided.maps import Maps, load_maps
from pixelwright.guided.pixels import make_plan
from pixelwright.io.palette_io import read_palette
from pixelwright.project import init_project

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"
GROUPS = {"fire", "candles", "moon"}
APPROVED = {  # as in the scene file
    "lights": {
        "fire": {"weight": 3.6},
        "candles": {"weight": 0.65, "tint": 0},
        "moon": {"weight": 0.45},
    },
    "hide": ["mug.4"],  # no beer over the fireplace
}


def rgb(path: Path) -> Any:
    return np.asarray(Image.open(path).convert("RGB"))


def lab(a: Any) -> Any:
    return cv2.cvtColor(np.clip(a, 0, 255).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)


def away(a: Any, b: Any) -> Any:
    return np.linalg.norm(lab(a) - lab(b), axis=-1)


@pytest.fixture(scope="module")
def tavern() -> Maps:
    return load_maps(TAVERN / "maps")


@pytest.fixture(scope="module")
def inputs(tavern: Maps) -> tuple[Maps, Image.Image, Any, Any]:
    with np.load(TAVERN / "plan/plan.npz") as saved:
        background = saved["bg"].astype(float)
    picture = rgb(TAVERN / "plan/pixels.png").astype(float)
    return tavern, Image.open(TAVERN / "painting.jpg").convert("RGB"), picture, background


@pytest.fixture(scope="module")
def done(inputs: tuple[Maps, Image.Image, Any, Any]) -> Finish:
    return finish(*inputs, settings_from(APPROVED, GROUPS))


def picture_of(done: Finish) -> Any:
    return done.still.palette.rgb_array()[done.still.indices]


def test_finish_tavern_matches_approved(
    done: Finish, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    lit = away(done.picture, rgb(TAVERN / "finish/lit.png"))
    assert lit.mean() <= 1.0
    assert (lit > 5).mean() <= 0.001  # measured 0.0004; a lost rule of the light shows here
    # The approved still has 256 colours of its own. Another palette, as good, moves every pixel
    # by the error of both, so the still is compared in the approved colours.
    approved = rgb(TAVERN / "finish/still.png")
    colours = np.unique(approved.reshape(-1, 3), axis=0)
    seen = lab(done.picture)
    nearest = np.stack([((seen - c) ** 2).sum(-1) for c in lab(colours[None])[0]], -1).argmin(-1)
    assert away(colours[nearest], approved).mean() <= 1.0
    # ...and ours has to be as close to the picture as the approved one.
    assert len(done.still.palette) <= 256
    ours, theirs = away(picture_of(done), done.picture), away(colours[nearest], done.picture)
    assert ours.mean() <= 1.03 * theirs.mean()
    assert ours.max() <= 15  # no rare colour is lost
    # `pw check` flags nothing
    init_project(tmp_path)
    save_finish(done, tmp_path / "out")
    still = str(tmp_path / "out" / "still.png")
    add = ["add", "scenes/tavern", "--from", still, "--as-version"]
    assert main([*add, "--workspace", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["check", "scenes/tavern", "--workspace", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["raised"] == []


def test_ramps_step_along_the_palette(done: Finish, tmp_path: Path) -> None:
    paths = save_finish(done, tmp_path)
    saved = json.loads(next(p for p in paths if p.suffix == ".json").read_text("utf-8"))
    light = read_palette(tmp_path / saved["palette"]).oklab()[:, 0]
    assert sum(len(ramp) for ramp in saved["ramps"]) > 128  # most colours can step up or down
    for ramp in saved["ramps"]:
        assert (np.diff(light[ramp]) > 0).all()


def test_hidden_mug_is_painted_out(inputs: tuple[Maps, Image.Image, Any, Any]) -> None:
    """The one over the fireplace leaves wall behind; the others are drawn either way."""
    maps, painting, picture, _ = inputs
    kept = finish_light(maps, painting, picture, FinishSettings())
    gone = finish_light(maps, painting, picture, FinishSettings(hide=("mug.4",)))
    ys, xs = np.nonzero(away(kept, gone) > 5)
    assert 40 < len(ys) < 150
    assert abs(np.median(xs) - 102) < 4 and abs(np.median(ys) - 69) < 5


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        ({"drama": 3}, "no setting 'drama'"),
        ({"gain": True}, "gain must be a number"),
        ({"colours": 300}, "from 2 to 256"),
        ({"dark": 0.5}, "below bright"),
        ({"hide": "mug.4"}, "list of groups"),
        ({"lights": {"sun": {"weight": 1}}}, "no such light"),
        ({"lights": {"fire": {"power": 1}}}, "takes weight, tint and mist"),
        ({"lights": {"fire": {"weight": -1}}}, "0 or more"),
    ],
)
def test_wrong_settings_are_refused(raw: dict[str, Any], says: str) -> None:
    with pytest.raises(GuidedError, match=says):
        settings_from(raw, GROUPS)


@pytest.mark.parametrize(
    ("wrong", "says"),
    [({"icon": "mug.bdy"}, "no icon part 'mug.bdy'"), ({"group": ""}, "needs the group")],
)
def test_wrong_icon_in_the_maps_is_refused(
    inputs: tuple[Maps, Image.Image, Any, Any], wrong: dict[str, Any], says: str
) -> None:
    maps, painting, picture, _ = inputs
    number, mug = next((n, t) for n, t in maps.things.items() if t.icon == "mug.body")
    broken = replace(maps, things={**maps.things, number: replace(mug, **wrong)})
    with pytest.raises(GuidedError, match=says):
        finish_light(broken, painting, picture, FinishSettings())


def test_unknown_icon_is_refused(inputs: tuple[Maps, Image.Image, Any, Any]) -> None:
    with pytest.raises(GuidedError, match=r"no icon in group mug\.99"):
        finish(*inputs, FinishSettings(hide=("mug.99",)))


def test_look_of_the_light_desk_gives_its_approved_still(
    inputs: tuple[Maps, Image.Image, Any, Any],
) -> None:
    maps, painting, picture, background = inputs
    folder = TAVERN / "look"
    look = json.loads((folder / LOOK).read_text(encoding="utf-8"))
    settings = settings_from(with_look({"finish": APPROVED}, look)["finish"], GROUPS)
    second = make_plan(maps, open_painting(folder / "paintings/lit.jpg"))
    plans = {MAIN: (picture, background), "lit": (second.picture, second.background)}
    mixed, (picture, background) = blended(folder, maps, painting, settings.paint, plans)
    ours = finish(maps, mixed, picture, background, settings)
    approved = rgb(folder / "still.png")
    colours = np.unique(approved.reshape(-1, 3), axis=0)
    seen = lab(ours.picture)
    nearest = np.stack([((seen - c) ** 2).sum(-1) for c in lab(colours[None])[0]], -1).argmin(-1)
    off = away(colours[nearest], approved)
    assert off.mean() <= 0.6  # measured 0.43: the second painting is stored smaller
    assert (off > 5).mean() <= 0.03
    # the moon on the floor is small in the whole picture, so it has a limit of its own
    moonlit = (lab(approved)[..., 2] < -8) & (lab(approved)[..., 0] > 50)
    moonlit[:120] = False
    assert moonlit.sum() > 300
    assert off[moonlit].mean() <= 0.3  # measured 0.18; the patch 10 % stronger gives 0.49
    lighter = (seen - lab(approved))[..., 0][moonlit].mean()
    assert abs(lighter) <= 0.11  # measured 0.09; the moon 10 % stronger gives 0.13
    assert away(rgb(TAVERN / "finish/still.png"), approved).mean() > 2, (
        "another look, not the first"
    )
