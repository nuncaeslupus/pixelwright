"""Styles: the order of the values, a style of one's own, shared colours and ramps."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.core.color import srgb8_to_cielab
from pixelwright.guided import GuidedError, export, finish, pixels, styles
from pixelwright.guided.finish import FinishSettings
from pixelwright.guided.maps import load_maps
from pixelwright.guided.raster import Raster
from pixelwright.project import init_project

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"
GROUPS = {"fire", "candles", "moon"}


def own(root: Path, text: str, name: str = "mine") -> Path:
    folder = root / "styles" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "style.toml").write_text(text, encoding="utf-8")
    return folder


def test_style_order_scene_wins(tmp_path: Path) -> None:
    def dusk(**guided: Any) -> float:
        raw = styles.resolve(tmp_path, guided)["pixels"]
        return pixels.settings_from(raw).dusk

    own(tmp_path, "[pixels]\ndusk = 0.2\n")
    cases = [
        (dusk(), 0.48),  # default
        (dusk(type="exterior"), 0.0),  # the type of scene over it
        (dusk(type="exterior", style="mine"), 0.2),  # the person's style over both
        (dusk(type="exterior", style="mine", pixels={"dusk": 0.3}), 0.3),  # and the scene
    ]
    assert sum(got == expected for got, expected in cases) == 4, cases


def test_default_style_is_the_approved_look() -> None:
    """Without a style nothing changes: the file and the code say the same numbers."""
    raw = styles.resolve(Path("nowhere"), {})
    assert pixels.settings_from(raw["pixels"]) == pixels.settings_from({})
    lit = finish.settings_from(raw["finish"], GROUPS)
    assert replace(lit, ramps={}) == finish.settings_from({}, GROUPS)
    assert export.settings_from(raw["preview"]) == export.settings_from({})
    plain = {k for k, v in asdict(FinishSettings()).items() if isinstance(v, int | float)}
    assert set(raw["finish"]) == plain | {"ramps"}
    assert set(raw["pixels"]) == set(asdict(pixels.settings_from({})))


def test_lights_of_a_style_and_of_a_scene_are_joined(tmp_path: Path) -> None:
    own(tmp_path, "[finish.lights]\nfire = { weight = 2.0, tint = 0.1 }\nmoon = { weight = 0.5 }\n")
    raw = styles.resolve(
        tmp_path, {"style": "mine", "finish": {"lights": {"fire": {"weight": 3.0}}}}
    )
    assert raw["finish"]["lights"] == {
        "fire": {"weight": 3.0, "tint": 0.1},
        "moon": {"weight": 0.5},
    }


@pytest.mark.parametrize(
    ("text", "guided", "says"),
    [
        ("[pixel]\ndusk = 1\n", {}, "unknown 'pixel'"),
        ("pixels = 3\n", {}, "must be a table"),
        ("[pixels]\ndusky = 1\n", {}, "style.toml: .pixels. has no setting 'dusky'"),
        ("[types.cave.finish]\nfloor = 'low'\n", {}, "style.toml: .finish. floor cannot be"),
        ("[types.cave.finnish]\n", {}, "unknown 'finnish'"),
        ("[pixels\n", {}, "style.toml"),
        ("", {"type": "cave"}, "'cave' is not known: exterior, interior"),
        ("", {"style": "../mine"}, "use letters"),
        ("", {"style": "other"}, "pw scene style other"),
        ("", {"style": 3}, "must be a name"),
        ("", {"pixels": 3}, "guided.pixels: expected a table"),
        ("[finish]\nlights.fire = { weigth = 1 }\n", {}, "lights cannot be"),
        ("", {"finish": {"lights": 3}}, "table of light groups"),
    ],
)
def test_wrong_style_is_said(tmp_path: Path, text: str, guided: dict[str, Any], says: str) -> None:
    own(tmp_path, text)
    with pytest.raises(GuidedError, match=says):
        styles.resolve(tmp_path, {"style": "mine", **guided})


def test_new_style_changes_nothing_until_a_line_is_uncommented(tmp_path: Path) -> None:
    made = styles.start(tmp_path, "mine")
    assert [p.name for p in made] == ["style.toml", "prompt.md", "lessons.md"]
    same = styles.resolve(tmp_path, {"style": "mine", "type": "exterior"})
    assert same.pop("style") == "mine"
    assert same == styles.resolve(tmp_path, {"type": "exterior"})
    text = made[0].read_text(encoding="utf-8")
    made[0].write_text(text.replace("# joint = 0.66", "joint = 0.7"), encoding="utf-8")
    assert styles.resolve(tmp_path, {"style": "mine"})["pixels"]["joint"] == 0.7
    with pytest.raises(GuidedError, match="exists already"):
        styles.start(tmp_path, "mine")


def test_prompt_falls_back_to_the_default(tmp_path: Path) -> None:
    folder = own(tmp_path, "")
    assert styles.text(tmp_path, "mine", styles.PROMPT) == styles.text(
        tmp_path, "default", styles.PROMPT
    )
    (folder / "prompt.md").write_text("Watercolour.\n", encoding="utf-8")
    assert styles.text(tmp_path, "mine", styles.PROMPT) == "Watercolour.\n"


# --- colours ----------------------------------------------------------------------------


def picture() -> np.ndarray[Any, Any]:
    """A wide field of browns, light to dark."""
    steps = np.linspace(0.2, 1, 64)[None, :, None] * np.array([160, 100, 60])
    return np.repeat(steps, 20, axis=0).astype(float)


def test_shared_colours_come_first_in_every_scene(tmp_path: Path) -> None:
    folder = own(tmp_path, "")
    (folder / "shared.gpl").write_text(
        "GIMP Palette\n#\n255 0 255 hero\n0 255 0 interface\n", encoding="utf-8"
    )
    raw = styles.resolve(tmp_path, {"style": "mine", "finish": {"colours": 16}})
    image = finish.in_colours(picture(), finish.settings_from(raw["finish"], GROUPS))
    assert [c.hex for c in image.palette.colors[:2]] == ["ff00ff", "00ff00"]
    assert len(image.palette.colors) <= 16


def test_shared_colours_that_the_scene_finds_too_leave_room_for_others() -> None:
    plain = finish.in_colours(picture(), FinishSettings(colours=24)).palette
    shared = tuple(c.hex for c in plain.colors[:12])
    again = finish.in_colours(picture(), FinishSettings(colours=24, shared=shared)).palette
    assert len({c.hex for c in again.colors}) == len(again.colors) >= 23


def test_two_ramps_do_not_take_the_same_colour() -> None:
    mine = finish.in_colours(picture(), FinishSettings(colours=8)).palette.rgb_array().astype(int)
    one, two = (tuple("{:02x}{:02x}{:02x}".format(*(c + more)) for c in mine) for more in (1, 2))
    ramps = {"oak": one, "elm": two}
    both = finish.in_colours(picture(), FinishSettings(colours=8, ramps=ramps))
    assert {c.hex for c in both.palette.colors} == set(one)


def test_style_may_speak_of_groups_that_a_scene_lacks(tmp_path: Path) -> None:
    own(tmp_path, '[finish]\nhide = ["mug.4"]\n[finish.lights]\nneon = { weight = 2.0 }\n')
    raw = styles.resolve(tmp_path, {"style": "mine"})["finish"]
    lit = finish.settings_from(raw, GROUPS)
    assert dict(lit.lights) == {} and "mug.4" in lit.optional
    scene = {"style": "mine", "finish": {"lights": {"neon": {"tint": 1.0}}}}
    with pytest.raises(GuidedError, match="no such light"):
        finish.settings_from(styles.resolve(tmp_path, scene)["finish"], GROUPS)


def test_more_shared_colours_than_colours_is_refused() -> None:
    raw = {"colours": 2, "shared": ["000000", "ffffff"]}
    with pytest.raises(GuidedError, match="leave none free"):
        finish.settings_from(raw, GROUPS)
    with pytest.raises(GuidedError, match="colours like 7a4c2b"):
        finish.settings_from({"shared": ["#fff"]}, GROUPS)


def test_ramp_is_taken_only_when_the_scene_nearly_has_it() -> None:
    plain = finish.in_colours(picture(), FinishSettings(colours=8))
    mine = plain.palette.rgb_array().astype(int)
    near = tuple("{:02x}{:02x}{:02x}".format(*(c + 1)) for c in mine)
    taken = finish.in_colours(picture(), FinishSettings(colours=8, ramps={"oak": near}))
    assert {c.hex for c in taken.palette.colors} == set(near)
    far = ("0000ff", "00ff00", "00ffff")
    kept = finish.in_colours(picture(), FinishSettings(colours=8, ramps={"glass": far}))
    assert kept.palette == plain.palette


def test_library_starts_with_the_tavern_and_grows(tmp_path: Path) -> None:
    ramps = styles.library(tmp_path, "default")
    assert {"beam", "stone", "plaster", "floor_wood"} <= set(ramps)
    for name, ramp in ramps.items():
        rgb = np.array([[int(c[i : i + 2], 16) for i in (0, 2, 4)] for c in ramp], np.uint8)
        light = srgb8_to_cielab(rgb)[:, 0]
        assert (np.diff(light) >= 0).all(), name
    own(tmp_path, "")
    styles.learn(tmp_path, "mine", {"skin": ["402010", "c09070"], "beam": ["000000"]})
    styles.learn(tmp_path, "mine", {"skin": ["ffffff"]})
    both = styles.library(tmp_path, "mine")
    assert both["skin"] == ["402010", "c09070"], "what the style has is kept"
    assert both["beam"] == ["000000"] and both["stone"] == ramps["stone"]
    with pytest.raises(GuidedError, match="style of its own"):
        styles.learn(tmp_path, "default", {})


def test_approved_tavern_keeps_its_picture() -> None:
    """Its own ramps, taken back, change no pixel."""
    maps = load_maps(TAVERN / "maps")
    with Image.open(TAVERN / "painting.jpg") as image:
        painting = image.convert("RGB")
    with Image.open(TAVERN / "plan/pixels.png") as image:
        picture = np.asarray(image.convert("RGB")).astype(float)
    with np.load(TAVERN / "plan/plan.npz") as saved:
        behind = saved["bg"].astype(float)
    lights = {"fire": {"weight": 3.6}, "candles": {"weight": 0.65, "tint": 0},
              "moon": {"weight": 0.45}}  # fmt: skip
    guided = {"finish": {"hide": ["mug.4"], "lights": lights}}
    styled = finish.settings_from(styles.resolve(Path("nowhere"), guided)["finish"], GROUPS)
    assert styled.ramps
    with_ramps, plain = (
        finish.finish(maps, painting, picture, behind, settings).still
        for settings in (styled, replace(styled, ramps={}))
    )
    assert np.array_equal(with_ramps.to_rgba(), plain.to_rgba())
    raster = Raster.build(maps, painting)
    found = finish.ramps_by_material(plain, raster.most(raster.ids), maps)
    assert {k: tuple(v) for k, v in found.items()} == styled.ramps


def test_style_change_runs_its_phases_and_the_scene_teaches_its_ramps(
    small_scene: Callable[..., Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def scene(*words: str) -> dict[str, Any]:
        capsys.readouterr()
        main(["scene", *words, "--workspace", str(tmp_path), "--json"])
        answer: dict[str, Any] = json.loads(capsys.readouterr().out)
        assert answer["ok"], answer
        return answer

    small_scene(tmp_path)
    path = tmp_path / "scenes/shed.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("[guided]\n", "") + '\n[guided]\nstyle = "mine"\n', "utf-8")
    own(tmp_path, "")
    assert scene("build", "shed")["data"]["ran"] == ["pixels", "finish", "export"]
    assert scene("build", "shed")["data"]["ran"] == []
    own(tmp_path, '[finish]\nfloor = 0.5\nhide = ["mug.4"]\n[finish.lights.neon]\nweight = 2\n')
    assert scene("build", "shed")["data"]["ran"] == ["finish", "export"]
    learnt = scene("learn", "shed")
    assert Path(learnt["outputs"][0]) == tmp_path / "styles/mine/ramps.json"
    kept = json.loads((tmp_path / "styles/mine/ramps.json").read_text(encoding="utf-8"))
    assert sorted(kept) == learnt["data"]["materials"] != []
    assert learnt["warnings"] == []
    (tmp_path / "scenes/barn.toml").write_text(path.read_text("utf-8"), encoding="utf-8")
    scene("build", "shed")
    assert "barn: of the same style" in scene("learn", "shed")["warnings"][0]


def test_commands_start_a_style_and_say_a_wrong_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def scene(*words: str) -> dict[str, Any]:
        capsys.readouterr()
        main(["scene", *words, "--workspace", str(tmp_path), "--json"])
        answer: dict[str, Any] = json.loads(capsys.readouterr().out)
        return answer

    init_project(tmp_path)
    assert scene("style", "mine")["ok"] and (tmp_path / "styles/mine/style.toml").is_file()
    path = tmp_path / "scenes/tavern.toml"
    path.parent.mkdir(exist_ok=True)
    for style, ok in (("mine", True), ("none", False)):
        path.write_text(
            "[scene]\nhorizon = 80\nscale = { person = { y = 150, height = 70 } }\n"
            f'[guided]\nstyle = "{style}"\n',
            encoding="utf-8",
        )
        answer = scene("show", "tavern")
        assert answer["ok"] == ok, answer
    assert "pw scene style none" in str(answer)
