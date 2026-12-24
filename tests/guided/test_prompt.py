"""What the painter gets: the lights in words, and the render in their light."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from pixelwright.cli import main
from pixelwright.guided import blender, prompt
from pixelwright.guided.finish import FinishSettings, GroupLight, settings_from
from pixelwright.guided.maps import Camera, Maps, SceneLight, Thing

W, H, K = 64, 36, 6
FOCAL, HORIZON, EYE = 46.0, 16.0, 1.6
BOXES = {
    1: ("ground", "paving", ((-9, 0.5, -0.1), (9, 9, 0))),
    2: ("back.wall", "wall", ((-9, 9, 0), (9, 9.2, 6))),
    3: ("post.7", "plain", ((-0.4, 6, 0), (0.4, 6.4, 1.6))),
}
Point = tuple[float, float, float]


def first_hit(start: np.ndarray, ray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Which box each ray meets first, and how far, in lengths of the ray."""
    ids, near = np.zeros(ray.shape[:-1], np.uint16), np.full(ray.shape[:-1], np.inf)
    with np.errstate(divide="ignore", invalid="ignore"):
        for i, (_, _, box) in BOXES.items():
            ends = [(np.array(end) - start) / ray for end in box]
            enters, leaves = np.minimum(*ends).max(-1), np.maximum(*ends).min(-1)
            hit = (enters <= leaves) & (enters > 1e-6) & (enters < near)
            ids[hit], near[hit] = i, enters[hit]
    return ids, near


def room(**lamps: tuple[Point, float]) -> Maps:
    """A post in a room, and lamps that throw its shadow, one group for each."""
    x = ((np.arange(W * K) + 0.5) / K - W / 2) / FOCAL
    z = (HORIZON - (np.arange(H * K) + 0.5) / K) / FOCAL
    ray = np.stack([*np.broadcast_arrays(x[None], 1.0, z[:, None])], -1)
    eye = np.array([0, 0, EYE])
    ids, near = first_hit(eye, ray)
    near[ids == 0] = 0
    where = eye + ray * near[..., None]
    normal = np.zeros((*ids.shape, 3))
    normal[ids == 1] = (0, 0, 1)
    normal[ids >= 2] = (0, -1, 0)
    arrays = {"object": ids, "distance": near.astype(np.float32),
              "normal": (normal * 127).astype(np.int8)}  # fmt: skip
    for group, (at, power) in lamps.items():
        way = np.array(at) - where
        far = np.linalg.norm(way, axis=-1)
        blocked = first_hit(where + normal * 1e-3, way)[1] < 1
        light = np.where(blocked, 0.02, 1) * np.maximum((normal * way).sum(-1), 0) / far**3 * power
        arrays[f"light_{group}"] = np.repeat(light[..., None], 3, -1).astype(np.float16)
    things = {i: Thing(id=i, name=n, role=r, box=b) for i, (n, r, b) in BOXES.items()}
    lights = [SceneLight(g, "point", "ff8636", at, None, p) for g, (at, p) in lamps.items()]
    return Maps((W, H), Camera((0, 0, EYE), 0, FOCAL, HORIZON), things, lights, arrays)


LEFT, RIGHT = (-3.0, 6.2, 1.8), (3.0, 6.2, 1.8)


def test_prompt_lists_lights_by_strength() -> None:
    maps = room(candle=(LEFT, 1.0), torch=(RIGHT, 4.0))
    torch, candle = prompt.lights(maps, FinishSettings())
    assert (torch.group, candle.group) == ("torch", "candle")
    assert torch.strength == 1 and candle.strength == pytest.approx(0.25, abs=0.02)
    # each shadow falls on the side away from its lamp, and says what throws it
    assert "shadow of the post falls" in torch.says and "left" in torch.says
    assert "shadow of the post falls" in candle.says and "right" in candle.says
    weights = FinishSettings(lights={"candle": GroupLight(weight=10)})
    assert [f.group for f in prompt.lights(maps, weights)] == ["candle", "torch"]


def test_text_joins_style_brief_and_lights() -> None:
    maps = room(torch=(RIGHT, 4.0))
    maps.things[3] = Thing(id=3, name="post.7", box=BOXES[3][2], importance=0.9)
    said = prompt.text(maps, "# Gouache\n", {"place": "A\n barn", "period": ""}, FinishSettings())
    assert said.startswith("# Gouache\n\n## This scene\n- Place: A barn\n")
    assert "Period" not in said
    assert "- post: middle\n" in said
    assert "1. Torch: the strongest, colour #ff8636. Its main shadow of the post" in said


def test_paint_prompt_command_renders_only_when_the_model_changes(
    small_scene: Callable[..., Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = small_scene(tmp_path) / "shed"
    (folder / "painting.png").unlink()  # it comes after this step
    model = folder / "model.py"
    model.write_text("import bpy\n", encoding="utf-8")
    jobs = []

    def blender_makes(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        jobs.append(json.loads(Path(command[-1]).read_text(encoding="utf-8")))
        for name in blender.TO_PAINT:
            (Path(command[-1]).parent / name).write_bytes(b"png")
        return subprocess.CompletedProcess(command, 0, "", "")

    def run() -> dict[str, object]:
        capsys.readouterr()
        main(["scene", "paint-prompt", "shed", "--workspace", str(tmp_path), "--json"])
        answer: dict[str, object] = json.loads(capsys.readouterr().out)
        assert answer["ok"], answer
        return answer

    monkeypatch.setenv(blender.ENV_BINARY, "no-such-program")
    assert main(["scene", "paint-prompt", "shed", "--workspace", str(tmp_path)]) != 0
    assert "prompt.md is written" in "".join(capsys.readouterr())
    assert (folder / "to-paint/prompt.md").is_file()
    monkeypatch.setenv(blender.ENV_BINARY, sys.executable)
    monkeypatch.setattr(subprocess, "run", blender_makes)
    assert run()["data"] == {"lights": ["lamp"]}
    made = {p.name for p in (folder / "to-paint").iterdir()}
    assert made == {"prompt.md", *blender.TO_PAINT}
    said = (folder / "to-paint/prompt.md").read_text(encoding="utf-8")
    assert "1990s VGA adventure background" in said and "1. Lamp: the strongest" in said
    run()
    assert len(jobs) == 1 and jobs[0]["to_paint"]
    later = (folder / "to-paint/render.png").stat().st_mtime + 5
    os.utime(model, (later, later))
    run()
    assert len(jobs) == 2


def test_approved_weights_put_the_fire_first() -> None:
    from pixelwright.guided.maps import load_maps

    tavern = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern/maps"
    maps = load_maps(tavern)
    lights = {"fire": {"weight": 3.6}, "candles": {"weight": 0.65}, "moon": {"weight": 0.45}}
    found = prompt.lights(maps, settings_from({"lights": lights}, set(maps.light_groups())))
    assert [f.group for f in found] == ["fire", "candles", "moon"]
    assert "only reaches a patch in the middle left" in found[2].says
