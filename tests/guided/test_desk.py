"""The light desk: several paintings in one, what a person sets by eye, and the look they keep."""

from __future__ import annotations

import json
import re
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
from pixelwright.guided.blend import Mixer, Paint, others, paint_from
from pixelwright.guided.finish import FinishSettings, Relight, beam_steps, settings_from
from pixelwright.guided.look import with_look
from pixelwright.guided.maps import Maps, load_maps
from pixelwright.guided.raster import Raster


@pytest.fixture
def shed(small_scene: Callable[..., Path], tmp_path: Path) -> Path:
    """The small scene with a second painting, all in one blue."""
    folder = small_scene(tmp_path) / "shed"
    (folder / "paintings").mkdir()
    Image.new("RGB", (960, 540), (40, 60, 160)).save(folder / "paintings/blue.png")
    return folder


def pw(folder: Path, *words: str) -> int:
    return main(["scene", *words, "--workspace", str(folder.parents[1])])


def add_beam(folder: Path) -> None:
    """A beam that gets thicker to the right, as maps made from a model with a sun have it."""
    path = folder / "maps/maps.npz"
    with np.load(path) as saved:
        arrays = dict(saved)
    arrays["air_lamp"] = np.tile(np.linspace(0, 3, 128, dtype=np.float32), (72, 1))
    np.savez_compressed(path, **arrays)


def flat(maps: Maps, value: int) -> Any:
    return np.full((*maps.scene_size[::-1], 3), float(value))


def lightness(rgb: Any) -> Any:
    return cv2.cvtColor((rgb / 255).astype(np.float32), cv2.COLOR_RGB2LAB)


def test_parts_and_blend_take_from_the_painting_that_was_named(shed: Path) -> None:
    maps = load_maps(shed / "maps")
    paintings = {"painting": Image.new("RGB", (960, 540), (200, 200, 200)),
                 "dark": Image.new("RGB", (960, 540), (0, 0, 0))}  # fmt: skip
    pictures = {"painting": flat(maps, 200), "dark": flat(maps, 0)}
    owner = Raster.build(maps, paintings["painting"]).most(maps["object"].astype(int))
    mixer = Mixer(maps, Paint(parts={"crate": "dark"}), paintings)
    out = mixer.picture(pictures)
    assert out[owner == 3].max() < 1 and abs(out[owner == 1] - 200).max() < 1
    full = np.asarray(mixer.painting(pictures))
    assert full[20 * 4, 12 * 4].max() == 0 and full[4, 4].min() == 200
    made_of = Mixer(maps, Paint(parts={"material:oak": "dark"}), paintings).picture(pictures)
    assert made_of[owner == 3].max() < 1 and made_of[owner == 4].max() < 1  # crate and rail
    half = Mixer(maps, Paint(second="dark", amount=0.5), paintings).picture(pictures)
    assert lightness(half)[..., 0].mean() == pytest.approx(80.6 / 2, abs=1)


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        ({"parts": {"piano": "blue"}}, "nothing is called 'piano'"),
        ({"base": "red"}, "no painting red"),
        ({"with": "blue", "amount": 2}, "from 0 to 1"),
        ({"amount": 0.5}, "needs `with`"),
        ({"colour": 1}, "takes base"),
    ],
)
def test_a_wrong_choice_of_painting_is_explained(shed: Path, raw: object, says: str) -> None:
    with pytest.raises(GuidedError, match=re.escape(says)):
        paint = paint_from(raw)
        some = {name: Image.new("RGB", (960, 540)) for name in ("painting", "blue")}
        Mixer(load_maps(shed / "maps"), paint, some)


def test_a_thing_goes_over_its_material_in_any_order(shed: Path) -> None:
    """`Mixer` walked a set: the winner changed with the hash seed of the process."""
    maps = load_maps(shed / "maps")
    names = ("painting", *"abcdefgh")
    paintings = {name: Image.new("RGB", (960, 540)) for name in names}
    pictures = {name: flat(maps, 20 * i) for i, name in enumerate(names, 1)}
    owner = Raster.build(maps, paintings["painting"]).most(maps["object"].astype(int))
    for thing, value in zip("abcdefgh", range(40, 181, 20), strict=True):
        for material in set("abcdefgh") - {thing}:
            parts = {"crate": thing, "material:oak": material}
            for order in (parts, dict(reversed(parts.items()))):
                out = Mixer(maps, Paint(parts=order), paintings).picture(pictures)
                assert abs(out[owner == 3] - value).max() < 1


def test_paintings_need_a_plain_name(shed: Path) -> None:
    assert list(others(shed)) == ["blue"]
    (shed / "paintings/My Painting.png").write_bytes(b"")
    with pytest.raises(GuidedError, match="small letters"):
        others(shed)


def test_what_is_set_by_eye_moves_the_picture_the_way_it_says(shed: Path) -> None:
    maps = load_maps(shed / "maps")
    raster = Raster.build(maps, Image.open(shed / "painting.png"))
    picture = flat(maps, 90) * (1.2, 1, 0.8)

    def seen(**eye: float) -> Any:
        return lightness(Relight(raster, settings_from(eye, {"lamp"})).on(picture)).mean((0, 1))

    as_is = seen()
    assert seen(brightness=10)[0] == pytest.approx(as_is[0] + 10, abs=0.5)
    assert seen(brightness=-10)[0] == pytest.approx(as_is[0] - 10, abs=0.5)
    assert abs(seen(saturation=0)[1:]).max() < 0.5
    assert seen(warmth=10)[2] > as_is[2] + 5 > seen(warmth=-10)[2] + 10
    assert abs(seen(contrast=0.5)[0] - 38) > abs(as_is[0] - 38)
    with pytest.raises(GuidedError, match="contrast must be from -1 to 1"):
        settings_from({"contrast": -3}, {"lamp"})


def test_look_goes_over_the_scene_and_keeps_the_rest() -> None:
    scene = {"finish": {"hide": ["mug"], "lights": {"lamp": {"weight": 2, "tint": 0}}}}
    out = with_look(scene, {"gain": 1.3, "lights": {"lamp": {"weight": 3}}})
    assert out["finish"]["lights"]["lamp"] == {"weight": 3, "tint": 0}
    assert out["finish"]["hide"] == ["mug"] and out["finish"]["gain"] == 1.3
    assert scene["finish"]["lights"]["lamp"]["weight"] == 2  # type: ignore[index]


def test_desk_page_and_the_look_that_comes_back(
    shed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert pw(shed, "pixels", "shed") == 0
    assert (shed / "plan/blue/pixels.png").is_file()
    assert pw(shed, "finish", "shed") == 0
    before = np.asarray(Image.open(shed / "finish/still.png").convert("RGB")).astype(int)
    assert pw(shed, "desk", "shed") == 0
    page = (shed / "desk.html").read_text(encoding="utf-8")
    assert "@@" not in page
    data = json.loads(re.search('type="application/json">(.*?)</script>', page, re.S)[1])  # type: ignore[index]
    assert list(data["paintings"]) == ["painting", "blue"]
    assert set(data["kinds"]) == {"wall", "floor", "crate", "bar"}
    assert data["now"] == data["scene"]
    look = {**data["scene"], "paint": {**data["scene"]["paint"], "parts": {"crate": "blue"}}}
    assert pw(shed, "desk", "shed", "--look", json.dumps(look)) == 0
    assert pw(shed, "finish", "shed") == 0
    after = np.asarray(Image.open(shed / "finish/still.png").convert("RGB")).astype(int)
    assert after[22, 16, 2] > after[22, 16, 0] and before[22, 16, 2] < before[22, 16, 0]
    assert abs(after[3, 3] - before[3, 3]).max() < 12  # the wall is still from the first painting
    capsys.readouterr()
    assert pw(shed, "desk", "shed", "--look", '{"gian": 2}') != 0
    assert "a look has no gian" in "".join(capsys.readouterr())
    for no_file in ("", str(shed), "gain = 1.2\n" * 500):
        assert pw(shed, "desk", "shed", "--look", no_file) != 0
        assert "the settings or a file" in "".join(capsys.readouterr())
    for wrong, says in (
        ({"paint": {"base": "nope"}}, "no painting nope"),
        ({"paint": {"parts": {"piano": "blue"}}}, "nothing is called 'piano'"),
    ):
        assert pw(shed, "desk", "shed", "--look", json.dumps(wrong)) != 0
        assert says in "".join(capsys.readouterr())
    assert json.loads((shed / "look.json").read_text(encoding="utf-8")) == look


def test_a_look_that_went_bad_is_told_and_replaced(
    shed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = shed / "look.json"
    assert pw(shed, "pixels", "shed") == 0
    for bad in ('{"paint": {"base": "gone"}}', '{"lights": {"neon": {"weight": 1}}}', "{"):
        for command in ("desk", "finish"):
            kept.write_text(bad, encoding="utf-8")
            capsys.readouterr()
            assert pw(shed, command, "shed") != 0
            assert "look.json" in "".join(capsys.readouterr()), (command, bad)
        assert pw(shed, "desk", "shed", "--look", '{"gain": 1.2}') == 0
        assert json.loads(kept.read_text(encoding="utf-8")) == {"gain": 1.2}


def test_finish_names_the_groups_of_a_style_that_the_scene_lacks(
    shed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = shed.parents[1]
    (root / "styles/mine").mkdir(parents=True)
    (root / "styles/mine/style.toml").write_text("[finish.lights]\nneon = { weight = 2 }\n")
    scene = shed.with_suffix(".toml")
    scene.write_text(scene.read_text("utf-8") + 'style = "mine"\n', encoding="utf-8")
    assert pw(shed, "pixels", "shed") == 0
    capsys.readouterr()
    assert pw(shed, "finish", "shed", "--json") == 0
    assert json.loads(capsys.readouterr().out)["warnings"] == [
        "the style speaks of neon: not in this scene"
    ]


def test_neutral_settings_change_nothing(shed: Path) -> None:
    assert FinishSettings().paint.plain
    assert settings_from({"paint": {"base": "painting"}}, set()).paint.plain
    # the page always writes the second painting, also when nothing of it is used
    assert Paint(second="blue").plain and not Paint(second="blue", amount=0.1).plain


def test_desk_shows_what_the_finish_will_make(shed: Path, browser: Any) -> None:
    """The page works the light out again in the browser; it must not drift from phase 5."""
    add_beam(shed)
    assert pw(shed, "pixels", "shed") == 0
    assert pw(shed, "desk", "shed") == 0
    maps, picture = load_maps(shed / "maps"), Image.open(shed / "plan/pixels.png").convert("RGB")
    raster = Raster.build(maps, Image.open(shed / "painting.png"))
    page = browser.new_page()
    try:
        page.goto((shed / "desk.html").as_uri())
        page.wait_for_function("window.desk")
        for look in (
            {},
            {"dark": 0.03, "bright": 0.6, "floor": 0.3, "gain": 1.3, "brightness": 5,
             "contrast": 0.3, "saturation": 1.4, "warmth": -9,
             "lights": {"lamp": {"weight": 0.2, "tint": 2, "mist": 0}}},
            {"haze": 0.6, "lights": {"lamp": {"weight": 1, "tint": 1, "mist": 0.7}}},
        ):  # fmt: skip
            drawn = page.evaluate(
                "q => Array.from(desk.render({...desk.D.scene, ...q},"
                " new Uint8ClampedArray(desk.N * 4)))",
                look,
            )
            shown = np.array(drawn, float).reshape(36, 64, 4)[..., :3]
            made = Relight(raster, settings_from(look, {"lamp"})).on(np.asarray(picture, float))
            assert abs(shown - made).max() < 4
        # a thing that is out of sight has no pixels: it must not take those of the open sky
        mixed = (
            "p => Array.from(desk.render({...desk.D.scene, paint: p}, new Uint8ClampedArray(9216)))"
        )
        paint = {"base": "painting", "with": "", "amount": 0, "parts": {}, "ground": ""}
        page.evaluate("() => desk.kinds.fill(0, 0, 64)")
        as_is = page.evaluate(mixed, paint)
        assert page.evaluate(mixed, {**paint, "parts": {"cellar": "blue"}}) == as_is
        assert page.evaluate(mixed, {**paint, "parts": {"crate": "blue"}}) != as_is
    finally:
        page.close()


def test_mist_shows_the_beam_and_haze_what_is_far(shed: Path) -> None:
    add_beam(shed)
    maps = load_maps(shed / "maps")
    raster = Raster.build(maps, Image.open(shed / "painting.png"))
    grey = flat(maps, 90)

    def lit(**raw: object) -> Any:
        return Relight(raster, settings_from(raw, {"lamp"})).on(grey).mean(-1)

    plain = lit()
    beam = lit(lights={"lamp": {"mist": 0.5}}) - plain
    assert beam.min() >= 0  # it only adds light
    assert beam[:, 0].max() < 1 < 10 < beam[:, 60].min()
    # a much thicker one beside it, as an opening to the sky may give, takes nothing from it
    air = maps["air_lamp"].copy()
    air[:, -4:] = 40
    more = replace(maps, arrays={**maps.arrays, "air_lamp": air})
    assert (beam_steps(more, "lamp")[:, :56] == beam_steps(maps, "lamp")[:, :56]).all()
    haze = np.abs(lit(haze=0.5) - plain)
    assert haze[35].max() < haze[25, 0]  # the floor at our feet, and the floor by the wall


def test_mist_without_a_beam_in_the_maps_is_explained(shed: Path) -> None:
    raster = Raster.build(load_maps(shed / "maps"), Image.open(shed / "painting.png"))
    with pytest.raises(GuidedError, match="SUN in the model, and `pw scene maps`"):
        Relight(raster, settings_from({"lights": {"lamp": {"mist": 0.2}}}, {"lamp"}))
    for raw in ({"lights": {"lamp": {"mist": 2}}}, {"haze": 1.5}):
        with pytest.raises(GuidedError, match="from 0 to 1"):
            settings_from(raw, {"lamp"})
