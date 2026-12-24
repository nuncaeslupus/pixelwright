"""Phase 6: the files for an engine, and a preview that stays in the colours of the still."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.guided import GuidedError
from pixelwright.guided.export import (
    NOTHING,
    Export,
    _falls,
    _shade,
    export,
    nearest,
    save_export,
    settings_from,
)
from pixelwright.guided.finish import FinishSettings, GroupLight, finish, finish_light
from pixelwright.guided.maps import Maps, load_maps
from pixelwright.guided.raster import Raster

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"
WEIGHTS = {"fire": 3.6, "candles": 0.65, "moon": 0.45}


def settings(**changed: float) -> FinishSettings:
    lights = {g: GroupLight(w * changed.get(g, 1)) for g, w in WEIGHTS.items()}
    return FinishSettings(lights={**lights, "candles": GroupLight(lights["candles"].weight, 0)})


def rgb(path: Path) -> Any:
    return np.asarray(Image.open(path).convert("RGB"))


@pytest.fixture(scope="module")
def scene() -> tuple[Maps, Image.Image, dict[str, Any]]:
    maps = load_maps(TAVERN / "maps")
    painting = Image.open(TAVERN / "painting.jpg").convert("RGB")
    raster = Raster.build(maps, painting)
    with np.load(TAVERN / "plan/plan.npz") as saved:
        plan = {"fire": saved["fire"], "candles": saved["fl"], "bg": saved["bg"].astype(float)}
    plan["owner"] = raster.most(raster.ids)
    plan["picture"] = rgb(TAVERN / "plan/pixels.png").astype(float)
    return maps, painting, plan


@pytest.fixture(scope="module")
def still_and_export(scene: tuple[Maps, Image.Image, dict[str, Any]]) -> tuple[Any, Export]:
    maps, painting, plan = scene
    done = finish(maps, painting, plan["picture"], plan["bg"], settings())
    still = done.still.palette.rgb_array()[done.still.indices].astype(np.uint8)
    return still, export(maps, painting, plan, still, done.background, settings())


def test_export_frames_use_still_palette(
    still_and_export: tuple[Any, Export], tmp_path: Path
) -> None:
    still, result = still_and_export
    save_export(result, tmp_path)
    allowed = {tuple(c) for c in np.unique(still.reshape(-1, 3), axis=0).tolist()}
    frames = []
    with Image.open(tmp_path / "export/preview.gif") as gif:
        for n in range(getattr(gif, "n_frames", 1)):
            gif.seek(n)
            frames.append(np.asarray(gif.convert("RGB")))
    pictures = [*frames, rgb(tmp_path / "export/background.png")]
    for path in (tmp_path / "export/flames").iterdir():
        strip = np.asarray(Image.open(path))
        pictures.append(strip[strip[..., 3] > 0][None, :, :3])
    new = {tuple(c) for p in pictures for c in np.unique(p.reshape(-1, 3), axis=0).tolist()}
    assert new - allowed == set()
    # it moves a little, most of the room does not, and at rest it is the still
    moved = (np.array(frames) != frames[0]).any((0, 3))
    assert 0.02 < moved.mean() < 0.15
    assert (frames[0] != still).any(-1).mean() < 0.03


def test_export_takes_the_flames_out_and_gives_them_their_light(
    still_and_export: tuple[Any, Export], scene: tuple[Maps, Image.Image, dict[str, Any]]
) -> None:
    still, result = still_and_export
    fire = scene[2]["fire"]
    assert still[fire].mean() > result.background[fire].mean() + 20
    groups = {s.name.split("-")[0]: s.group for s in result.sprites}
    assert groups == {"candle": "candles", "fire": "fire", "lamp": "candles"}
    assert len(result.sprites) == 11  # two lamps on the wall are too small to move
    swing = {g: np.ptp(c) for g, c in result.curves.items()}
    assert set(swing) == {"fire", "candles"}  # the moon does not flicker
    assert swing["fire"] > 3 * swing["candles"]


def test_export_maps_can_be_read_back(
    still_and_export: tuple[Any, Export],
    scene: tuple[Maps, Image.Image, dict[str, Any]],
    tmp_path: Path,
) -> None:
    maps, _, plan = scene
    save_export(still_and_export[1], tmp_path)
    folder = tmp_path / "export"
    told = json.loads((folder / "manifest.json").read_text("utf-8"))
    owner = np.asarray(Image.open(folder / told["object"]))
    assert (owner == plan["owner"]).all()
    assert {o["id"] for o in told["objects"]} == set(np.unique(owner).tolist()) - {0}
    metres = np.asarray(Image.open(folder / "distance.png")) * told["distance"]["metres_per_step"]
    middle = maps["distance"][3::6, 3::6]
    same = maps["object"][3::6, 3::6] == owner
    assert np.median(np.abs(metres - middle)[same]) < 0.02
    fire = next(light for light in told["lights"] if light["group"] == "fire")
    mask = fire["masks"][0]
    light = mask["most"] * (np.asarray(Image.open(folder / mask["file"])) / 255.0) ** 2
    whole = maps["light_fire"].astype(float) @ (0.3, 0.59, 0.11)
    assert light.mean() == pytest.approx(whole.mean(), rel=0.05)
    assert fire["weight"] == 3.6 and fire["flicker"]


def test_export_says_what_a_shadow_in_the_moonlight_needs(
    still_and_export: tuple[Any, Export],
    scene: tuple[Maps, Image.Image, dict[str, Any]],
    tmp_path: Path,
) -> None:
    """The painter moved the moonlight, and drew it into the floor."""
    maps, _, _ = scene
    result = still_and_export[1]
    save_export(result, tmp_path)
    told = json.loads((tmp_path / "export/manifest.json").read_text("utf-8"))
    ways = {light["group"]: light["falls"] for light in told["lights"]}
    assert ways["fire"] is None and ways["candles"] is None
    # from the middle of the window, that way, one lands in the light on the floor
    lamp = next(lamp for lamp in maps.lights if lamp.group == "moon")
    assert lamp.position is not None
    way = np.array(ways["moon"])
    lands = np.array(lamp.position) - way * lamp.position[2] / way[2]
    column, row = (int(v) for v in Raster.build(maps, scene[1]).project(lands))
    assert 30 <= column <= 100 and 125 <= row <= 160
    # the floor without it: neither light nor cold there, the same elsewhere, no new colour
    shade = rgb(tmp_path / "export" / told["shade"])
    before, after = (
        cv2.cvtColor(p.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
        for p in (result.background, shade)
    )
    moonlit = (before[..., 2] < -8) & (before[..., 0] > 50)
    moonlit[:120] = False  # the window and its plants
    assert moonlit.sum() > 300
    assert (after - before)[moonlit][:, 0].mean() < -15
    assert after[moonlit][:, 2].mean() > before[moonlit][:, 2].mean() + 10
    changed = (shade != result.background).any(-1)
    assert not changed[:120].any() and changed.mean() < 0.04
    colours = {tuple(c) for c in result.palette.tolist()}
    assert {tuple(c) for c in np.unique(shade.reshape(-1, 3), axis=0).tolist()} <= colours
    # meshes of scene.glb that give light and stop none
    assert {"night night_glass", "turned wax", "flame fire_red"} <= set(told["no_shadow"])
    assert not {"beam dark_wood", "bench floor_wood"} & set(told["no_shadow"])


def test_moonlight_through_two_windows_has_no_single_way(
    scene: tuple[Maps, Image.Image, dict[str, Any]],
) -> None:
    maps, painting, _ = scene
    patch = np.zeros((180, 320))
    patch[135:145, 40:80] = 1
    moon = next(lamp for lamp in maps.lights if lamp.group == "moon")
    other = replace(moon, position=(5.05, 8.33, 2.05))
    assert set(_falls(Raster.build(maps, painting), patch)) == {"moon"}
    for lights in ([*maps.lights, other], [other, *maps.lights]):
        two = Raster.build(replace(maps, lights=type(maps.lights)(lights)), painting)
        assert _falls(two, patch) == {}
    assert _falls(Raster.build(maps, painting), patch * 0.4) == {}  # too faint to say


def test_floor_without_a_wide_moonlight_is_even() -> None:
    """Also far from any ground out of that light; with none at all, nobody knows how it looks."""
    colours = np.array([[v, v, v] for v in range(256)] + [[170, 200, 255]], np.uint8)
    floor = np.full((180, 320, 3), 90, np.uint8)
    ground = np.ones((180, 320), bool)
    patch = np.zeros((180, 320))
    patch[40:140, 60:260] = 1
    floor[patch > 0] = (170, 200, 255)
    shade = _shade(floor, patch, ground, colours)
    assert shade is not None
    light = cv2.cvtColor(shade.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)[..., 0]
    inside = light[44:136, 64:256]  # its corners fade
    assert np.ptp(inside) < 3 and abs(inside.mean() - light[0, 0]) < 12
    assert _shade(floor, np.ones((180, 320)), ground, colours) is None


@pytest.mark.parametrize("group", ["fire", "candles", "moon"])
def test_still_palette_holds_one_light_moving_alone(
    group: str,
    still_and_export: tuple[Any, Export],
    scene: tuple[Maps, Image.Image, dict[str, Any]],
) -> None:
    maps, painting, plan = scene
    colours = still_and_export[1].palette
    for change in (0.8, 1.25):
        lit = finish_light(maps, painting, plan["picture"], settings(**{group: change}))
        seen = [
            cv2.cvtColor((np.clip(p, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
            for p in (lit, colours[nearest(lit, colours)])
        ]
        assert np.linalg.norm(seen[0] - seen[1], axis=-1).mean() <= 2.5


def test_export_command_and_scene_layers_with_its_masks(
    small_scene: Callable[..., Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scenes = small_scene(tmp_path)

    def run(*words: str) -> tuple[int, dict[str, Any]]:
        capsys.readouterr()
        code = main(["scene", *words, "--workspace", str(tmp_path), "--json"])
        return code, json.loads(capsys.readouterr().out)

    assert "pw scene pixels" in run("export", "shed")[1]["error"]["message"]
    assert run("pixels", "shed")[0] == 0
    assert "pw scene finish" in run("export", "shed")[1]["error"]["message"]
    assert run("finish", "shed")[0] == 0
    code, answer = run("export", "shed")
    assert code == 0, answer
    shed_told = json.loads((scenes / "shed/export/manifest.json").read_text("utf-8"))
    assert "shade" not in shed_told and shed_told["lights"][0]["falls"] is None
    assert answer["data"]["flames"] == 0 and answer["data"]["lights"] == ["lamp"]
    assert all(Path(path).is_file() for path in answer["outputs"])
    assert (scenes / "shed/export/palette.gpl").is_file()
    # a light that changed after the still, and files of an earlier export
    shed = scenes / "shed.toml"
    old = scenes / "shed/export/light_old.png"
    old.write_bytes(b"")
    listed = scenes / "shed/export/manifest.json"
    listed.write_text(listed.read_text("utf-8").replace("light_lamp.png", "light_old.png"), "utf-8")
    before = shed.read_text("utf-8")
    shed.write_text(before + "[guided.finish.lights]\nlamp = { weight = 3 }\n", encoding="utf-8")
    assert "pw scene finish" in run("export", "shed")[1]["error"]["message"]
    assert run("finish", "shed")[0] == 0 and run("export", "shed")[0] == 0
    assert not old.exists()
    told = json.loads((scenes / "shed/export/manifest.json").read_text("utf-8"))
    assert told["lights"][0]["weight"] == 3
    assert set(told["light_curve"]) == {"dark", "bright", "floor", "gain", "tint", "props"}
    # the same masks, for a scene in layers
    still = str(scenes / "shed/finish/still.png")
    add = ["add", "scenes/bg", "--from", still, "--as-version"]
    assert main([*add, "--workspace", str(tmp_path)]) == 0
    layered = scenes / "hut.toml"
    text = (
        "[scene]\nhorizon = 14\n"
        "scale = { person = { y = 30, height = 16 } }\n"
        '[[background]]\nasset = "scenes/bg"\n[[light]]\nat = [32, 10]\nperiod = 4\nmask = "lamp"\n'
    )
    layered.write_text(text, encoding="utf-8")
    assert "pw scene export hut" in run("layers", "hut")[1]["error"]["message"]
    (scenes / "hut/export").mkdir(parents=True)
    mask = Image.fromarray(np.tile(np.arange(64, dtype=np.uint8) * 4, (36, 1)))
    mask.save(scenes / "hut/export/light_lamp.png")
    code, answer = run("layers", "hut")
    assert code == 0, answer
    written = next(p for p in answer["outputs"] if p.endswith("light-0.png"))
    shown = np.asarray(Image.open(written)).astype(int)
    assert shown.max() == 255 and (np.diff(shown, axis=1) >= 0).all()
    assert (shown >= np.asarray(mask)).all()
    layered.write_text(text.replace('"lamp"', '"../lamp"'), encoding="utf-8")
    assert "must be a light group" in run("layers", "hut")[1]["error"]["message"]


@pytest.mark.parametrize(
    ("raw", "says"),
    [({"speed": 3}, "no setting"), ({"fps": 9.5}, "must be a number"), ({"frames": 0}, "range")],
)
def test_wrong_preview_settings_are_refused(raw: dict[str, Any], says: str) -> None:
    with pytest.raises(GuidedError, match=says):
        settings_from(raw)


def test_open_sky_is_the_farthest(small_scene: Callable[..., Path], tmp_path: Path) -> None:
    folder = small_scene(tmp_path) / "shed"
    with np.load(folder / "maps/maps.npz") as saved:
        arrays = dict(saved)
    sky = np.s_[: 6 * 4]
    arrays["object"][sky], arrays["distance"][sky], arrays["normal"][sky] = 0, 0, 0
    np.savez_compressed(folder / "maps/maps.npz", **arrays)
    for phase in ("pixels", "finish", "export"):
        assert main(["scene", phase, "shed", "--workspace", str(tmp_path)]) == 0
    distance = np.asarray(Image.open(folder / "export/distance.png"))
    assert (distance[:5] == NOTHING).all() and distance[8:].max() < NOTHING
