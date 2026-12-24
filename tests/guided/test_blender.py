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

from pixelwright.cli import main
from pixelwright.cli.registry import EXIT_VALIDATION
from pixelwright.guided import blender
from pixelwright.guided.maps import load_maps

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
