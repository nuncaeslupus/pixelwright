"""Phase 2: the maps that Blender gives, and what happens when it is not there or fails."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.cli.registry import EXIT_VALIDATION
from pixelwright.guided import GuidedError, blender
from pixelwright.guided.finish import beam_steps
from pixelwright.guided.maps import Maps, load_maps

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/guided"


def maps_command(
    capsys: pytest.CaptureFixture[str], root: Path, *more: str
) -> tuple[int, dict[str, Any]]:
    capsys.readouterr()
    code = main(["scene", "maps", "shed", *more, "--workspace", str(root), "--json"])
    return code, json.loads(capsys.readouterr().out)


@pytest.fixture
def shed(small_scene: Callable[..., Path], tmp_path: Path) -> Path:
    folder = small_scene(tmp_path) / "shed"
    (folder / "model.py").write_text("import bpy\n", encoding="utf-8")
    return folder


def fake_blender(monkeypatch: pytest.MonkeyPatch, source: Path, code: int = 0) -> list[list[str]]:
    """A Blender that gives the maps in `source`, or fails."""
    calls: list[list[str]] = []

    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        out = Path(command[-1]).parent
        if not code:
            for name in blender.FILES:
                shutil.copy(source / name, out / name)
            (out / "scene.glb").write_bytes(b"glTF")
        return subprocess.CompletedProcess(command, code, "loading\n", "NameError: legg\n")

    monkeypatch.setenv(blender.ENV_BINARY, sys.executable)
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_maps_without_blender_explains(
    shed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(blender.ENV_BINARY, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    before = (shed / "maps/maps.npz").read_bytes()
    code, answer = maps_command(capsys, tmp_path)
    assert code == EXIT_VALIDATION
    assert answer["error"]["code"] == "missing"
    assert blender.ENV_BINARY in answer["error"]["message"]
    assert (shed / "maps/maps.npz").read_bytes() == before
    monkeypatch.setenv(blender.ENV_BINARY, "no-such-blender")
    assert "no-such-blender" in maps_command(capsys, tmp_path)[1]["error"]["message"]


def test_blender_comparison_recorded() -> None:
    """Written by `pw scene maps tavern --compare`, on the tavern's `scene_model.py`."""
    measured = json.loads((FIXTURES / "blender.json").read_text(encoding="utf-8"))
    assert measured["objects"] == len(load_maps(FIXTURES / "tavern/maps").things)
    assert measured["added"] == measured["removed"] == []
    assert measured["object_pixels_changed_pct"] <= 5
    assert measured["two_renders_identical"] is True
    assert measured["light_moves_at_most"] <= 0.05


def test_failed_model_keeps_the_old_maps(
    shed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (shed / "maps/maps.npz").read_bytes()
    fake_blender(monkeypatch, shed / "maps", code=1)
    code, answer = maps_command(capsys, tmp_path)
    assert code != 0 and "NameError: legg" in answer["error"]["message"]
    assert (shed / "maps/maps.npz").read_bytes() == before
    assert not list(shed.glob(".maps-*"))
    (shed / "model.py").unlink()
    assert "model.py not found" in maps_command(capsys, tmp_path)[1]["error"]["message"]


def test_maps_command_compares_with_older_maps(
    shed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    older = shutil.copytree(shed / "maps", tmp_path / "older")
    with np.load(older / "maps.npz") as saved:
        arrays = {name: saved[name] for name in saved.files}
    arrays["object"][:36] = 3  # a quarter of the rows was crate before
    np.savez_compressed(older / "maps.npz", **arrays)
    raw = json.loads((older / "objects.json").read_text("utf-8"))
    raw["objects"][3]["name"] = "old bar"
    (older / "objects.json").write_text(json.dumps(raw), encoding="utf-8")
    calls = fake_blender(monkeypatch, shutil.copytree(shed / "maps", tmp_path / "made"))
    monkeypatch.setattr(blender, "EDGES", 8)
    code, answer = maps_command(capsys, tmp_path, "--compare", str(older))
    assert "another size" in answer["error"]["message"] and not calls  # before any render
    monkeypatch.setattr(blender, "EDGES", 4)  # the size of this small scene's maps
    code, answer = maps_command(capsys, tmp_path, "--compare", str(older))
    assert code == 0, answer
    assert len(calls) == 2  # rendered twice, to know that a render repeats
    result = json.loads((shed / "maps/compared.json").read_text("utf-8"))
    assert result["added"] == ["bar"] and result["removed"] == ["old bar"]
    assert 25 < result["object_pixels_changed_pct"] < 35  # those rows, and the renamed bar
    assert result["two_renders_identical"] is True
    assert (shed / "scene.glb").is_file()


def test_driver_is_never_imported() -> None:
    """It needs `bpy`, which pixelwright must not depend on."""
    for path in blender.DRIVER.parents[1].rglob("*.py"):
        names = {
            name
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Import | ast.ImportFrom)
            for name in [getattr(node, "module", None) or "", *(a.name for a in node.names)]
        }
        if path != blender.DRIVER:
            assert not {"bpy", "blender_driver"} & {n.split(".")[-1] for n in names}, path


# --- with a real Blender, where there is one ----------------------------------------------

ROOM = """
import bpy

def box(name, at, size, **says):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    o = bpy.context.object
    o.name, o.scale = name, size
    for key, value in says.items():
        o[key] = value
    return o

def instance(o):
    kept_out = bpy.data.collections.new("kept out")
    for home in list(o.users_collection):
        home.objects.unlink(o)
    kept_out.objects.link(o)
    empty = bpy.data.objects.new("empty", None)
    bpy.context.scene.collection.objects.link(empty)
    empty.instance_type, empty.instance_collection = "COLLECTION", kept_out

box("floor", (0, 8, -0.05), (12, 14, 0.1), role="paving")
crate = box("crate", (1, 6, 0.5), (1, 1, 1), role="prop")
bpy.ops.object.light_add(type="POINT", location=(-1, 4, 2.5))
lamp = bpy.context.object
lamp.data.energy, lamp["group"] = 300, "fire"
bpy.ops.object.camera_add(location=(0, 0, 1.6), rotation=(1.5707963, 0, 0))
camera = bpy.context.scene.camera = bpy.context.object
"""


def rendered(folder: Path, change: str) -> Maps:
    try:
        blender.find_blender()
    except blender.BlenderMissing:
        pytest.skip("no Blender here")
    folder.mkdir(exist_ok=True)
    model = folder / "model.py"
    model.write_text(ROOM + change + "\n", encoding="utf-8")
    return blender.render_maps(model, folder, (64, 36))


def test_real_blender_reads_modifiers_and_ignores_hidden_lamps(tmp_path: Path) -> None:
    maps = rendered(
        tmp_path,
        "m = crate.modifiers.new('two', 'ARRAY'); m.count = 2; m.relative_offset_displace[0] = -2\n"
        "bpy.ops.object.light_add(type='POINT', location=(0, 3, 2))\n"
        "bpy.context.object['group'], bpy.context.object.hide_render = 'off', True",
    )
    assert maps.light_groups() == {"fire": ["light_fire"]}
    crate = next(t for t in maps.things.values() if t.name == "crate")
    assert crate.box is not None
    assert np.allclose(crate.box, [[-1.5, 5.5, 0], [1.5, 6.5, 1]], atol=1e-3)
    assert (maps["object"][:, : 32 * blender.EDGES] == crate.id).any()


def test_real_sun_has_a_direction_and_no_place(tmp_path: Path) -> None:
    maps = rendered(
        tmp_path,
        "bpy.ops.object.light_add(type='SUN', location=(0, 3, 9))\n"
        "bpy.context.object['group'] = 'sun'",
    )
    sun = next(lamp for lamp in maps.lights if lamp.group == "sun")
    assert (sun.kind, sun.position) == ("sun", None)
    assert sun.direction is not None and np.allclose(sun.direction, (0, 0, -1))


def test_real_sun_lights_the_air_under_a_gap(tmp_path: Path) -> None:
    maps = rendered(
        tmp_path,
        "box('roof', (-3.5, 8, 3), (6, 14, 0.1)); box('roof', (3.5, 8, 3), (6, 14, 0.1))\n"
        "bpy.ops.object.light_add(type='SUN')\n"
        "bpy.context.object['group'] = 'sun'",
    )
    assert "air_fire" not in maps.arrays
    m, focal = maps.multiple("air_sun"), maps.camera.focal_px
    lit = maps["air_sun"][30 * m].reshape(64, m).mean(1)  # looks at the floor before the crate
    floor = float(maps["distance"][30 * maps.multiple("distance"), 0])
    x = np.abs(np.arange(64) + 0.5 - 32) / focal
    leaves = np.minimum(0.5 / x, floor)  # where each line of sight goes out of the gap
    assert (leaves < floor - 0.5).sum() > 10
    assert np.allclose(lit, leaves, atol=0.3)  # one step of 0.2 m; nothing covers the camera


def test_real_beam_is_the_same_with_the_sky_in_view(tmp_path: Path) -> None:
    room = (
        "box('ceiling', (0, 8, 3), (12, 14, 0.1)); box('right', (4, 8, 1.5), (0.1, 14, 3))\n"
        "box('left', (-4, 3, 1.5), (0.1, 4, 3)); box('left', (-4, 10.5, 1.5), (0.1, 9, 3))\n"
        "bpy.ops.object.light_add(type='SUN', rotation=(0, -1, 0))\n"
        "bpy.context.object['group'] = 'sun'\n"
    )
    closed, open_ = (
        beam_steps(rendered(tmp_path / name, room + back), "sun")
        for name, back in (
            ("closed", "box('back', (0, 14, 1.5), (8, 0.1, 3))"),
            (
                "open",
                "box('back', (0, 14, 0.5), (8, 0.1, 1)); box('back', (-2, 14, 2), (4, 0.1, 2))",
            ),
        )
    )
    assert closed.max() >= 4
    assert abs(closed - open_).max() <= 1  # also where the sky shows


def test_real_blender_makes_the_pictures_to_paint(tmp_path: Path) -> None:
    try:
        blender.find_blender()
    except blender.BlenderMissing:
        pytest.skip("no Blender here")
    model = tmp_path / "model.py"
    red = (
        "m = bpy.data.materials.new('red'); m.diffuse_color = (0.8, 0.05, 0.05, 1)\n"
        "crate.data.materials.append(m)\n"
    )
    model.write_text(ROOM + red, encoding="utf-8")
    blender.render_to_paint(model, tmp_path / "out", (64, 36))
    plain, lit = (
        np.asarray(Image.open(tmp_path / "out" / name)).astype(int) for name in blender.TO_PAINT
    )
    assert plain.shape == lit.shape == (36 * blender.EDGES, 64 * blender.EDGES, 3)
    assert (plain[..., 0] > 2 * plain[..., 1]).mean() > 0.01  # the crate, in its plain colour
    assert np.median(plain) > 1.5 * np.median(lit)  # daylight against one lamp


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ("camera.rotation_euler[1] = 0.3", "roll"),
        ("camera.data.shift_x = 0.2", "shift_x"),
        ("bpy.ops.object.text_add(location=(0, 5, 1))", "Text: only meshes"),
        ("lamp['group'] = 'fire_2'", "light group 'fire_2'"),
        ("instance(box('jar', (-1, 5, 1), (1, 1, 1)))", "no object of the scene"),
    ],
)
def test_real_blender_refuses_what_the_maps_cannot_say(
    tmp_path: Path, change: str, says: str
) -> None:
    with pytest.raises(GuidedError, match=says):
        rendered(tmp_path, change)
