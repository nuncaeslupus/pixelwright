"""The light desk: several paintings in one, what a person sets by eye, and the look they keep."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.guided import GuidedError
from pixelwright.guided.blend import Mixer, Paint, others, paint_from
from pixelwright.guided.finish import FinishSettings, Relight, settings_from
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
    assert json.loads((shed / "look.json").read_text(encoding="utf-8")) == look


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


def test_desk_shows_what_the_finish_will_make(shed: Path, browser: Any) -> None:
    """The page works the light out again in the browser; it must not drift from phase 5."""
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
             "lights": {"lamp": {"weight": 0.2, "tint": 2}}},
        ):  # fmt: skip
            drawn = page.evaluate(
                "q => Array.from(desk.render({...desk.D.scene, ...q},"
                " new Uint8ClampedArray(desk.N * 4)))",
                look,
            )
            shown = np.array(drawn, float).reshape(36, 64, 4)[..., :3]
            made = Relight(raster, settings_from(look, {"lamp"})).on(np.asarray(picture, float))
            assert abs(shown - made).max() < 4
    finally:
        page.close()
