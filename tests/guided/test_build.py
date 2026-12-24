"""`pw scene build`: what runs again, what is kept, and the page it leaves."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import re
import shutil
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main
from pixelwright.project import init_project

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"
SCENE = """[scene]
horizon = 80
scale = { person = { y = 150, height = 70 } }
[guided.finish]
hide = ["mug.4"]
[guided.finish.lights]
fire = { weight = 3.6 }
candles = { weight = 0.65, tint = 0 }
moon = { weight = 0.45 }
"""
Run = Callable[..., dict[str, Any]]


def scene_command(root: Path, *words: str) -> dict[str, Any]:
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        main(["scene", *words, "--workspace", str(root), "--json"])
    answer: dict[str, Any] = json.loads(said.getvalue())
    return answer


@pytest.fixture
def run(tmp_path: Path) -> Run:
    return partial(scene_command, tmp_path)


def files(folder: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(p.relative_to(folder)): (p.stat().st_mtime_ns, p.read_bytes())
        for name in ("maps", "plan")
        for p in sorted((folder / name).iterdir())
    }


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, Any], float]:
    """The whole tavern from its maps and its painting, and the seconds it took."""
    root = tmp_path_factory.mktemp("tavern")
    init_project(root)
    folder = root / "scenes/tavern"
    shutil.copytree(TAVERN / "maps", folder / "maps")
    folder.with_suffix(".toml").write_text(SCENE, encoding="utf-8")
    Image.open(TAVERN / "painting.jpg").save(folder / "painting.png", compress_level=1)
    began = time.monotonic()
    answer = scene_command(root, "build", "tavern")
    return root, answer, time.monotonic() - began


def test_build_tavern_in_a_minute(built: tuple[Path, dict[str, Any], float]) -> None:
    root, answer, seconds = built
    assert answer["ok"], answer
    assert answer["data"]["ran"] == ["pixels", "finish", "export"]
    assert (root / "scenes/tavern/review.html").is_file()
    assert seconds <= 60


def test_build_light_change_keeps_plan(built: tuple[Path, dict[str, Any], float]) -> None:
    root = built[0]
    folder = root / "scenes/tavern"
    before, still = files(folder), (folder / "finish/still.png").read_bytes()
    folder.with_suffix(".toml").write_text(SCENE.replace("3.6", "2.6"), encoding="utf-8")
    began = time.monotonic()
    answer = scene_command(root, "build", "tavern")
    assert time.monotonic() - began <= 15
    assert answer["data"]["ran"] == ["finish", "export"]
    assert files(folder) == before
    assert (folder / "finish/still.png").read_bytes() != still


def test_build_runs_only_what_changed_and_never_writes_over_hand_work(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run
) -> None:
    folder = small_scene(tmp_path) / "shed"
    scene = folder.with_suffix(".toml")
    assert run("build", "shed")["data"]["ran"] == ["pixels", "finish", "export"]
    assert run("build", "shed")["data"]["ran"] == []
    assert run("build", "shed", "--from", "finish")["data"]["ran"] == ["finish", "export"]
    # each phase as a command of its own leaves the same record
    assert (
        run("pixels", "shed")["ok"] and run("finish", "shed")["ok"] and run("export", "shed")["ok"]
    )
    assert run("build", "shed")["data"]["ran"] == []
    # a retouched picture is used by the later phases, not drawn again
    retouched = folder / "plan/pixels.png"
    picture = Image.open(retouched).convert("RGB")
    picture.paste((200, 40, 40), (12, 18, 20, 24))
    picture.save(retouched)
    answer = run("build", "shed")
    assert answer["data"]["ran"] == ["finish", "export"]
    assert any("plan/pixels.png was changed by hand" in text for text in answer["warnings"])
    scene.write_text(scene.read_text() + "[guided.pixels]\nnope = 1\n", encoding="utf-8")
    assert "--from pixels" in run("build", "shed")["error"]["message"]
    assert Image.open(retouched).getpixel((14, 20)) == (200, 40, 40)
    (folder / "export/manifest.json").unlink()
    scene.write_text(scene.read_text().replace("nope = 1\n", ""), encoding="utf-8")
    assert "export" in run("build", "shed", "--from", "pixels")["data"]["ran"]


@pytest.mark.parametrize("record", [None, b'{"pixels": {"re', b"\xff\xfe\x00"])
def test_build_without_its_record_keeps_hand_work(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run, record: bytes | None
) -> None:
    folder = small_scene(tmp_path) / "shed"
    assert run("build", "shed")["ok"]
    retouched = folder / "plan/pixels.png"
    Image.new("RGB", (64, 36), (200, 40, 40)).save(retouched)
    (folder / "build.json").unlink()
    if record is not None:
        (folder / "build.json").write_bytes(record)
    assert "--from pixels" in run("build", "shed")["error"]["message"]
    assert Image.open(retouched).getpixel((5, 5)) == (200, 40, 40)
    assert run("build", "shed", "--from", "finish")["ok"]
    assert run("build", "shed")["data"]["ran"] == []
    assert Image.open(retouched).getpixel((5, 5)) == (200, 40, 40)


def test_interrupted_phase_and_lost_file_are_made_again(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = small_scene(tmp_path) / "shed"
    assert run("build", "shed")["ok"]
    whole = (folder / "export/normal.png").read_bytes()

    def cut_short(result: Any, scene: Path) -> list[Path]:
        (scene / "export/normal.png").write_bytes(whole[:40])
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr("pixelwright.guided.export.save_export", cut_short)
        with contextlib.suppress(KeyboardInterrupt, SystemExit, ValueError):
            run("build", "shed", "--from", "export")
    assert (folder / "export/normal.png").read_bytes() != whole
    assert run("build", "shed")["data"]["ran"] == ["export"]
    assert (folder / "export/normal.png").read_bytes() == whole
    (folder / "export/background.png").unlink()
    assert run("build", "shed")["data"]["ran"] == ["export"]
    assert (folder / "export/background.png").is_file()


def test_refused_or_stopped_phase_does_not_forget_hand_work(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped(folder: Path) -> None:
        raise KeyboardInterrupt

    folder = small_scene(tmp_path) / "shed"
    scene = folder.with_suffix(".toml")
    assert run("build", "shed")["ok"]
    retouched = folder / "plan/pixels.png"
    Image.new("RGB", (64, 36), (200, 40, 40)).save(retouched)
    text = scene.read_text("utf-8")
    scene.write_text(text + "[guided.pixels]\nnope = 1\n", encoding="utf-8")
    assert not run("pixels", "shed")["ok"]
    with monkeypatch.context() as patched:
        patched.setattr("pixelwright.guided.maps.load_maps", stopped)
        with contextlib.suppress(KeyboardInterrupt, SystemExit, ValueError):
            run("pixels", "shed")
    assert "--from pixels" in run("build", "shed")["error"]["message"]
    scene.write_text(text, encoding="utf-8")
    assert run("build", "shed")["data"]["ran"] == ["finish", "export"]


def test_export_keeps_files_that_a_person_added(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run
) -> None:
    folder = small_scene(tmp_path) / "shed"
    assert run("build", "shed")["ok"]
    mine = [folder / "export/flames/mine.png", folder / "export/light_mine.png"]
    for path in mine:
        path.write_bytes(b"mine")
    assert run("build", "shed")["data"]["ran"] == []
    assert run("build", "shed", "--from", "export")["ok"]
    assert all(path.read_bytes() == b"mine" for path in mine)


def test_model_is_rendered_again_when_its_files_change(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = small_scene(tmp_path) / "shed"
    monkeypatch.setenv("PW_BLENDER", str(tmp_path / "no-blender"))
    (folder / "model.py").write_text("import bpy\n", encoding="utf-8")
    (folder / "textures").mkdir()
    (folder / "textures/oak.png").write_bytes(b"1")
    assert run("build", "shed")["ok"]
    (folder / "notes.md").write_text("later", encoding="utf-8")
    (folder / "painting-old.png").write_bytes(b"1")
    assert run("build", "shed")["data"]["ran"] == []
    (folder / "textures/oak.png").write_bytes(b"2")
    assert "PW_BLENDER" in run("build", "shed")["error"]["message"]


def test_build_takes_maps_that_were_there_until_the_model_changes(
    small_scene: Callable[..., Path],
    tmp_path: Path,
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = small_scene(tmp_path) / "shed"
    monkeypatch.setenv("PW_BLENDER", str(tmp_path / "no-blender"))
    model = folder / "model.py"
    model.write_text("import bpy\n", encoding="utf-8")
    answer = run("build", "shed")
    assert answer["data"]["ran"] == ["pixels", "finish", "export"]
    assert any("--from maps" in text for text in answer["warnings"])
    model.write_text("import bpy  # changed\n", encoding="utf-8")
    assert "PW_BLENDER" in run("build", "shed")["error"]["message"]
    assert run("build", "shed", "--from", "export")["ok"]


def test_build_warns_of_open_items_and_of_an_old_review(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run
) -> None:
    folder = small_scene(tmp_path) / "shed"
    assert run("check3d", "shed")["ok"]

    def warned() -> list[bool]:
        said = " ".join(run("build", "shed")["warnings"])
        return ["open items" in said, "an earlier model" in said]

    assert warned() == [True, False]
    objects = folder / "maps/objects.json"
    objects.write_text(objects.read_text("utf-8") + "\n", encoding="utf-8")
    assert warned() == [True, True]


def test_review_page_stands_alone_and_shows_the_review(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run
) -> None:
    folder = small_scene(tmp_path) / "shed"
    items = [{"item": "door", "says": "</script><b>& opens"}, {"item": "stairs", "open": True}]
    (folder / "review.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    assert run("build", "shed")["outputs"][0] == str(folder / "review.html")
    page = (folder / "review.html").read_text(encoding="utf-8")
    assert not re.search(r"@@|(src|href)=|https?:", page)
    assert "&lt;/script&gt;&lt;b&gt;&amp; opens" in page and "<b>" not in page
    found = re.search(r'type="application/json">(.*?)</script>', page, re.S)
    assert found
    data = json.loads(found[1])
    assert data["size"] == [64, 36] and data["names"]["3"] == "crate"
    assert {"Still", "Moving", "Painting", "Pixel plan", "Distance", "Light: lamp"} <= set(
        data["pictures"]
    )
    with Image.open(
        io.BytesIO(base64.b64decode(data["pictures"]["Distance"].split(",")[1]))
    ) as far:
        shown = np.asarray(far)
    assert shown.min() < 200 < shown.max()
    (folder / "review.json").unlink()
    run("build", "shed")
    assert "no coherence review yet" in (folder / "review.html").read_text(encoding="utf-8")


def test_scene_without_guided_table_is_refused(
    small_scene: Callable[..., Path], tmp_path: Path, run: Run
) -> None:
    scene = small_scene(tmp_path) / "shed.toml"
    scene.write_text(
        scene.read_text().replace("[guided]\n", '[[background]]\nasset = "scenes/bg"\n'),
        encoding="utf-8",
    )
    assert "[guided]" in run("build", "shed")["error"]["message"]
