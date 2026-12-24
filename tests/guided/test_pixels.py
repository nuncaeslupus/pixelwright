"""Phase 4: the pixel plan against the approved prototype, and what it refuses or warns about."""

from __future__ import annotations

import ast
import json
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image
from scipy import ndimage as nd

from pixelwright import guided
from pixelwright.cli import main
from pixelwright.guided.maps import Maps, Thing, load_maps
from pixelwright.guided.pixels import PixelPlan, drift, make_plan, settings_from
from pixelwright.guided.raster import Raster
from pixelwright.guided.redraw import CandleShape, draw_candle
from pixelwright.project import PROJECT_FILE, init_project

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"


def rgb(path: Path) -> Any:
    return np.asarray(Image.open(path).convert("RGB"))


def difference(a: Any, b: Any) -> Any:
    """Per pixel, in Lab units."""
    lab = [cv2.cvtColor(x.astype(np.float32) / 255, cv2.COLOR_RGB2LAB) for x in (a, b)]
    return np.linalg.norm(lab[0] - lab[1], axis=-1)


@pytest.fixture(scope="module")
def tavern() -> Maps:
    return load_maps(TAVERN / "maps")


@pytest.fixture(scope="module")
def painting() -> Image.Image:
    return Image.open(TAVERN / "painting.jpg").convert("RGB")


@pytest.fixture(scope="module")
def plan(tavern: Maps, painting: Image.Image) -> PixelPlan:
    nameless = {i: replace(thing, name="") for i, thing in tavern.things.items()}
    return make_plan(replace(tavern, things=nameless), painting)


def test_pixels_tavern_matches_frozen(plan: PixelPlan) -> None:
    """Same picture as the approved prototype, without knowing what anything is called."""
    away = difference(plan.picture, rgb(TAVERN / "plan/pixels.png"))
    assert away.mean() <= 1.0  # the gate...
    assert (away > 5).mean() <= 0.01
    assert away.mean() <= 0.15  # ...and where the port stands: a lost rule shows here
    assert (away > 5).mean() <= 0.0035
    assert difference(plan.base, rgb(TAVERN / "plan/base.png")).mean() < 0.05
    assert len(plan.candles) == 8


def test_faithful_painting_gives_no_warning(plan: PixelPlan) -> None:
    assert plan.warnings == []


def test_shifted_painting_names_the_object(tavern: Maps, painting: Image.Image) -> None:
    raster = Raster.build(tavern, painting)
    ids = [i for i, thing in tavern.things.items() if thing.group == "barrel.32"]
    there = nd.binary_dilation(np.isin(raster.ids, ids), iterations=8)
    moved = (0, 3 * raster.k)
    rows, columns = nd.distance_transform_edt(there, return_distances=False, return_indices=True)
    paint = raster.paint[rows, columns]  # what is around it covers its place...
    here = np.roll(there, moved, (0, 1))
    paint[here] = np.roll(raster.paint, moved, (0, 1))[here]  # ...and it stands beside it
    warnings = drift(Raster(tavern, raster.k, paint))
    assert ["barrel.32: painted 3.0 px" in w for w in warnings].count(True) == 1


def test_pixels_no_object_names_in_src(tavern: Maps) -> None:
    things = tavern.things.values()
    allowed = {t.role for t in things} | {t.material for t in things}
    allowed |= {field.name for field in fields(Thing)}  # words of the contract
    kinds = {t.name.split(".")[0] for t in things} - allowed
    texts = [
        node.value
        for path in Path(guided.__file__).parent.glob("*.py")
        if path.name != "icons.py"  # an icon is a shape, and shapes have names
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    assert [text for text in texts if text.split(".")[0] in kinds] == []


# --- the command, on a small scene ------------------------------------------------------


def small_scene(root: Path, k: int = 4) -> Path:
    """64x36: a wall, a floor, a crate, and a rail in front of the wall."""
    init_project(root)
    project = root / PROJECT_FILE
    text = project.read_text(encoding="utf-8").replace("width = 320", "width = 64")
    project.write_text(text.replace("height = 180", "height = 36"), encoding="utf-8")
    scenes = root / "scenes"
    scenes.mkdir(exist_ok=True)
    (scenes / "shed.toml").write_text(
        "[scene]\nhorizon = 14\nscale = { person = { y = 30, height = 16 } }\n[guided]\n",
        encoding="utf-8",
    )
    folder = scenes / "shed" / "maps"
    folder.mkdir(parents=True)
    h, w = 36 * k, 64 * k
    ids = np.full((h, w), 1, np.uint16)
    distance = np.full((h, w), 8.0, np.float32)
    normal = np.zeros((h, w, 3), np.int8)
    normal[..., 1] = -127
    floor = np.s_[24 * k :, :]
    ids[floor], normal[floor] = 2, (0, 0, 127)
    distance[floor] = (1.6 * 50 * k / (np.arange(24 * k, h) - 14 * k))[:, None]
    crate = np.s_[16 * k : 28 * k, 10 * k : 24 * k]
    ids[crate], distance[crate], normal[crate] = 3, 5.5, (0, -127, 0)
    rail = np.s_[10 * k : 12 * k, 30 * k : 60 * k]
    ids[rail], distance[rail], normal[rail] = 4, 6.0, (0, -127, 0)
    light = np.ones((h // 2, w // 2, 3), np.float16)
    np.savez_compressed(
        folder / "maps.npz", object=ids, distance=distance, normal=normal, light_lamp=light
    )
    z = 1.6 - (11 - 14) / 50 * 6
    objects = {
        "version": 1,
        "size": [w, h],
        "scene_size": [64, 36],
        "camera": {"eye": [0, 0, 1.6], "tilt": 0, "focal_px": 50, "horizon": 14},
        "lights": [{"group": "lamp", "kind": "point", "position": [0, 5, 2], "colour": "ffd0a0"}],
        "objects": [
            {"id": 1, "name": "wall", "role": "wall", "material": "plaster"},
            {"id": 2, "name": "floor", "role": "board", "material": "floor_wood"},
            {"id": 3, "name": "crate", "role": "prop", "material": "oak", "importance": 0.7},
            {"id": 4, "name": "bar", "role": "rail", "material": "oak", "width": [0.2, 0.2],
             "axis": [[(30 - 32) / 50 * 6, 6, z], [(60 - 32) / 50 * 6, 6, z]]},
        ],
    }  # fmt: skip
    (folder / "objects.json").write_text(json.dumps(objects), encoding="utf-8")
    colours = np.array([[0, 0, 0], [150, 140, 120], [90, 70, 50], [170, 120, 60], [120, 60, 30]])
    picture = colours[ids].astype(np.uint8)
    Image.fromarray(picture).resize((960, 540)).save(scenes / "shed" / "painting.png")
    return scenes


def pixels(
    capsys: pytest.CaptureFixture[str], root: Path, phase: str = "pixels"
) -> tuple[int, dict[str, Any]]:
    capsys.readouterr()
    code = main(["scene", phase, "shed", "--workspace", str(root), "--json"])
    return code, json.loads(capsys.readouterr().out)


def test_pixels_command_writes_the_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = small_scene(tmp_path) / "shed" / "plan"
    code, answer = pixels(capsys, tmp_path)
    assert code == 0, answer
    assert answer["data"]["things"] == 3  # what the rail covers is behind it
    assert answer["data"]["drawn_from_the_3d"] == 1
    picture = rgb(folder / "pixels.png")
    assert picture.shape == (36, 64, 3)
    with np.load(folder / "plan.npz") as saved:
        rows = np.unique(np.nonzero(saved["drawn"] == 4)[0])
        assert saved["candles"].shape == (0, 8)
    assert rows.tolist() == [10, 11]  # one even width, all along
    assert rgb(folder / "plan.png").shape == picture.shape


def test_finish_command_needs_the_plan(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = small_scene(tmp_path) / "shed"
    code, answer = pixels(capsys, tmp_path, "finish")
    assert code != 0 and "run `pw scene pixels` first" in answer["error"]["message"]
    assert pixels(capsys, tmp_path)[0] == 0
    code, answer = pixels(capsys, tmp_path, "finish")
    assert code == 0, answer
    names = {path.name for path in (folder / "finish").iterdir()}
    assert names == {"still.png", "palette.gpl", "ramps.json", "finish.npz"}
    assert rgb(folder / "finish/still.png").shape == (36, 64, 3)
    (folder / "plan/plan.npz").write_bytes(b"PK\x03\x04 not a plan")
    code, answer = pixels(capsys, tmp_path, "finish")
    assert code != 0 and "not a plan of phase 4" in answer["error"]["message"]


@pytest.mark.parametrize("k", [6, 10, 16])
def test_other_sizes_of_map_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], k: int
) -> None:
    small_scene(tmp_path, k)
    code, answer = pixels(capsys, tmp_path)
    assert code == 0, answer


def test_open_sky_stays_as_painted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shed = small_scene(tmp_path) / "shed"
    with np.load(shed / "maps" / "maps.npz") as saved:
        arrays = {name: saved[name] for name in saved.files}
    sky = np.s_[: 9 * 4, :]
    arrays["object"][sky] = arrays["distance"][sky] = 0
    np.savez_compressed(shed / "maps" / "maps.npz", **arrays)
    picture = np.array(Image.open(shed / "painting.png").convert("RGB"))
    picture[: 9 * 15] = (120, 150, 200)
    Image.fromarray(picture).save(shed / "painting.png")
    code, answer = pixels(capsys, tmp_path)
    assert code == 0, answer
    assert np.abs(rgb(shed / "plan/pixels.png")[:7].astype(int) - (120, 150, 200)).max() <= 2
    code, answer = pixels(capsys, tmp_path, "finish")
    assert code == 0, answer
    assert np.abs(rgb(shed / "finish/still.png")[:7].astype(int) - (120, 150, 200)).max() <= 3


def test_tilted_camera_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = small_scene(tmp_path) / "shed" / "maps" / "objects.json"
    path.write_text(path.read_text("utf-8").replace('"tilt": 0', '"tilt": 40'), "utf-8")
    code, answer = pixels(capsys, tmp_path)
    assert code != 0 and "tilt is 40" in answer["error"]["message"]


def test_candle_at_the_border_stays_inside() -> None:
    out = np.zeros((12, 6, 3))
    draw_candle(out, CandleShape(5, -1, 2, 3, 2, (200.0, 190.0, 160.0)))
    assert out[0, 5].any() and not out[5:].any()


@pytest.mark.parametrize(
    ("table", "says"),
    [
        ("[guided.pixels]\ncontour_px = 1\n", "no setting 'contour_px'"),
        ("[guided.pixels]\ncontour = true\n", "contour must be a number"),
        ("[guided]\npixels = 3\n", "guided.pixels: expected a table"),
    ],
)
def test_pixels_refuses_wrong_settings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], table: str, says: str
) -> None:
    path = small_scene(tmp_path) / "shed.toml"
    path.write_text(path.read_text(encoding="utf-8").replace("[guided]\n", table), "utf-8")
    code, answer = pixels(capsys, tmp_path)
    assert code != 0
    assert says in answer["error"]["message"]


def test_pixels_asks_for_the_painting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    painting = small_scene(tmp_path) / "shed" / "painting.png"
    painting.write_bytes(b"not a picture")
    code, answer = pixels(capsys, tmp_path)
    assert code != 0 and "not a readable picture" in answer["error"]["message"]
    Image.new("RGB", (400, 400)).save(painting)
    code, answer = pixels(capsys, tmp_path)
    assert code != 0 and "another shape" in answer["error"]["message"]
    painting.unlink()
    code, answer = pixels(capsys, tmp_path)
    assert code != 0 and "painting.png" in answer["error"]["message"]


def test_settings_change_one_default() -> None:
    assert settings_from({"contour": 0.2}) == replace(settings_from({}), contour=0.2)
