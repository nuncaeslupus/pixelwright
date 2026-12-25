from __future__ import annotations

import json
import shutil
import threading
import time
import zlib
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pixelwright.app import recent, window
from pixelwright.app.api import AppApi, _take_edit
from pixelwright.asset import Asset, AssetError
from pixelwright.cli import main
from pixelwright.files import append_jsonl
from pixelwright.flow import analyze
from pixelwright.issues import IssueError, IssueLog
from pixelwright.project import Project, init_project, load_project

OPEN_BUDGET_S = 2.0


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))
    monkeypatch.setenv("APPDATA", str(home))
    return home


def _project(root: Path, n: int) -> Project:
    project = init_project(root)
    for i in range(n):
        asset = Asset.create(project, f"{('scenes', 'props')[i % 2]}/a{i:02d}")
        asset.add_version(Image.new("RGBA", (320, 180), (i, 40, 80, 255)))
    return project


def test_project_list_50_assets_under_budget(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 50)
    api = AppApi()
    start = time.perf_counter()
    assert api.open_project(str(project.root))["ok"]
    res = api.list_assets()
    open_50_assets_seconds = time.perf_counter() - start
    assert open_50_assets_seconds <= OPEN_BUDGET_S
    assert res["ok"] and len(res["assets"]) == 50
    assert res["categories"] == ["props", "scenes"]
    row = res["assets"][0]
    assert row["thumb"].startswith("data:image/png;base64,")
    assert row["next"]["actor"] == "you" and row["category"] == "props"


def test_open_from_an_image_inside_and_recent(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 1)
    api = AppApi()
    image = project.assets_dir / "scenes" / "a00" / "versions" / "v001.png"
    assert api.open_project(str(image))["project"]["path"] == str(project.root)
    assert api.recent_projects()["projects"][0]["path"] == str(project.root)


def test_errors_are_returned_not_raised(tmp_path: Path) -> None:
    api = AppApi()
    assert api.list_assets() == {"ok": False, "error": "no project is open"}
    res = api.open_project(str(tmp_path))
    assert not res["ok"] and "pixelwright.toml" in res["error"]
    assert api.pick_and_open()["ok"] is False


def test_folder_picker(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi()
    api.bind_folder_picker(lambda: None)
    assert api.pick_and_open() == {"ok": True, "cancelled": True}
    api.bind_folder_picker(lambda: str(project.root))
    assert api.pick_and_open()["project"]["name"] == "art"


def test_recent_keeps_order_and_limit(tmp_path: Path) -> None:
    roots = []
    for i in range(recent.LIMIT + 2):
        root = tmp_path / f"p{i}"
        root.mkdir()
        roots.append(root)
        recent.remember(root)
    recent.remember(roots[3])
    got = recent.load_recent()
    assert got[0] == str(roots[3].resolve()) and len(got) == recent.LIMIT


def test_dmabuf_default_on_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEBKIT_DISABLE_DMABUF_RENDERER", raising=False)
    monkeypatch.setattr("sys.platform", "linux")
    window.prepare_env()
    import os

    assert os.environ["WEBKIT_DISABLE_DMABUF_RENDERER"] == "1"


def test_pw_open_hands_the_project_to_the_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project(tmp_path / "art", 1)
    seen: dict[str, Any] = {}
    monkeypatch.setattr(window, "launch", lambda p, debug=False: seen.update(project=p))
    image = project.assets_dir / "scenes" / "a00" / "versions" / "v001.png"
    assert main(["open", str(image), "--json"]) == 0
    json.loads(capsys.readouterr().out)
    assert seen["project"] == project.root
    assert main(["open", str(tmp_path / "nowhere"), "--json"]) == 3


def _dot(im: Image.Image, xy: tuple[int, int], color: tuple[int, int, int, int]) -> Image.Image:
    out = im.convert("RGBA")
    out.putpixel(xy, color)
    return out


def _version(asset: Asset, name: str) -> Image.Image:
    with Image.open(asset.version_path(name)) as im:
        return im.convert("RGBA")


def _open_editor(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[AppApi, Asset, Path]:
    monkeypatch.setattr("pixelwright.app.api.find_aseprite", lambda: Path("aseprite"))
    monkeypatch.setattr("pixelwright.app.api.subprocess.Popen", lambda *a, **k: None)
    project = _project(root, 1)
    api = AppApi(project.root)
    res = api.open_in_aseprite("scenes/a00")
    assert res["ok"], res
    return api, Asset(project, project.assets_dir / "scenes/a00"), Path(res["file"])


RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)


def test_scan_keeps_versions_made_after_open_in_aseprite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, asset, edit = _open_editor(tmp_path / "art", monkeypatch)
    v1 = _version(asset, "v001")
    asset.add_version(_dot(v1, (1, 1), RED))
    assert api.scan()["edited"] == [] and asset.latest() == "v002"

    # a save made from the older picture keeps the fix; saving again adds nothing
    _dot(v1, (5, 5), BLUE).save(edit)
    assert api.scan()["edited"] == ["scenes/a00"]
    assert _version(asset, "v003").tobytes() == _dot(_dot(v1, (1, 1), RED), (5, 5), BLUE).tobytes()
    assert api.scan()["edited"] == [] and asset.latest() == "v003"
    # taking the second edit back works too: the change is measured from the last save
    v1.save(edit)
    api.scan()
    assert _version(asset, "v004").tobytes() == _dot(v1, (1, 1), RED).tobytes()


def test_scan_skips_half_written_edit_and_takes_a_resized_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, asset, edit = _open_editor(tmp_path / "art", monkeypatch)
    _dot(_version(asset, "v001"), (5, 5), BLUE).save(edit)
    whole = edit.read_bytes()
    edit.write_bytes(whole[: len(whole) // 2])
    assert api.scan() == {"ok": True, "added": [], "edited": [], "problems": []}
    edit.write_bytes(whole)
    assert api.scan()["edited"] == ["scenes/a00"]
    Image.new("RGBA", (10, 10), RED).save(edit)
    api.scan()
    assert _version(asset, "v003").size == (10, 10)


def test_opening_the_editor_again_keeps_an_unread_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, asset, edit = _open_editor(tmp_path / "art", monkeypatch)
    _dot(_version(asset, "v001"), (5, 5), BLUE).save(edit)
    assert api.open_in_aseprite("scenes/a00")["ok"]
    assert _version(asset, "v002").getpixel((5, 5)) == BLUE
    assert edit.read_bytes() == asset.version_path("v002").read_bytes()


def test_scan_ignores_an_old_edit_file_without_a_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api, asset, edit = _open_editor(tmp_path / "art", monkeypatch)
    (edit.parent / "edit-base.png").unlink()
    asset.add_version(_dot(_version(asset, "v001"), (1, 1), RED))
    assert api.scan()["edited"] == [] and asset.latest() == "v002"


def _painting(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (32, 18), (20, 24, 33))
    im.paste((233, 216, 166), (4, 4, 20, 12))
    im.save(path, format="PNG")
    return path


def test_scan_takes_a_file_only_when_it_stopped_changing(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    whole = _painting(tmp_path / "src.png").read_bytes()
    image = project.assets_dir / "scenes" / "new.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(whole[:60])
    assert api.scan()["added"] == [] and image.exists()  # first look
    image.write_bytes(whole)
    assert api.scan()["added"] == [] and image.exists()  # it grew since
    assert api.scan()["added"] == ["scenes/new"] and not image.exists()
    asset = Asset(project, project.assets_dir / "scenes/new")
    assert asset.inputs()[0].read_bytes() == whole and asset.latest() == "v001"


def test_scan_skips_bad_folders_and_files_with_a_message(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    odd = _painting(project.assets_dir / "My Sprites" / "a.png")
    _painting(project.assets_dir / "scenes" / "good.png")
    cut = project.assets_dir / "scenes" / "bad.png"
    cut.write_bytes(odd.read_bytes()[:60])
    api.scan()
    res = api.scan()
    assert res["added"] == ["scenes/good"]
    assert odd.exists() and cut.exists() and not (cut.parent / "bad").exists()
    assert "rename it to my-sprites" in res["problems"][0] and "bad.png" in res["problems"][1]


def test_scan_keeps_the_reason_when_the_scripts_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    _painting(project.assets_dir / "scenes" / "a.png")

    def broken(*_: Any) -> None:
        raise ValueError("no grid found")

    with monkeypatch.context() as patch:
        patch.setattr("pixelwright.flow.prepare", broken)
        api.scan()
        assert api.scan()["added"] == ["scenes/a"]
        detail = api.asset_detail("scenes/a")
        assert detail["problems"] == ["no grid found"] and detail["next"]["step"] == "retry"
        assert api.retry("scenes/a") == {"ok": False, "error": "no grid found"}
    assert api.retry("scenes/a")["ok"]
    detail = api.asset_detail("scenes/a")
    assert detail["problems"] == [] and detail["latest"] == "v001"


def test_adding_a_broken_image_does_not_stop_the_others(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 0)
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"no")
    res = AppApi(project.root).add_images([str(bad), str(_painting(tmp_path / "ok.png"))], "props")
    assert not res["ok"] and "1 image(s) added; not read: bad.png" in res["error"]
    assert (project.assets_dir / "props/ok/versions/v001.png").is_file()


def test_untrusted_project_files_stay_inside_the_asset(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 1)
    asset = Asset(project, project.assets_dir / "scenes/a00")
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="ai")
    _painting(tmp_path / "secret.png")
    (asset.path / "link.png").symlink_to(tmp_path / "secret.png")
    good = log.propose_fix(issue.id, Image.new("RGBA", (320, 180)), by="ai").id
    for n, image in enumerate((str(tmp_path / "secret.png"), "../../../../secret.png",
                               "link.png", "fixes/gone.png", "a\0b")):  # fmt: skip
        append_jsonl(log.file, {"id": f"f-{n}", "event": "fix", "issue": issue.id, "by": "ai",
                                "image": image, "base": "v001"})  # fmt: skip
    detail = AppApi(project.root).asset_detail(asset.rel)
    assert [f["id"] for f in detail["issues"][0]["fixes"]] == [good]
    assert len(detail["problems"]) == 5 and "outside the asset folder" in detail["problems"][0]
    with pytest.raises(IssueError, match="outside"):
        log.accept(["f-1"])
    out = _painting(tmp_path / "v001.png").with_suffix("")
    (asset.path / "versions/v009.png").symlink_to(tmp_path / "secret.png")
    for name in ("../../../../../v001", str(out), "../inputs/x", "v001\n", "v009"):
        with pytest.raises(AssetError, match="no version"):
            asset.version_path(name)


def test_scan_from_two_threads_never_loses_an_image(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 0)
    painting = _painting(tmp_path / "src.png").read_bytes()
    for n in range(20):
        image = project.assets_dir / "scenes" / "same.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(painting)
        apis = [AppApi(project.root), AppApi(project.root)]  # two windows: no shared lock
        for api in apis:
            api.scan()
        threads = [threading.Thread(target=api.scan) for api in apis]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        kept = [p for p in project.assets_dir.rglob("*.png") if p.parent.name == "inputs"]
        assert len(kept) > n


def test_a_failed_check_can_be_tried_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    with monkeypatch.context() as patch:
        patch.setattr("pixelwright.flow.run_checks", lambda _: 1 / 0)
        api.add_images([str(_painting(tmp_path / "a.png"))], "props")
    detail = api.asset_detail("props/a")
    assert detail["failed"] and detail["latest"] == "v001"
    assert api.retry("props/a")["ok"]
    detail = api.asset_detail("props/a")
    assert not detail["failed"] and detail["latest"] == "v001"


def test_links_in_a_project_do_not_stop_it(tmp_path: Path) -> None:
    project = _project(tmp_path / "art", 1)
    asset = Asset(project, project.assets_dir / "scenes/a00")
    secret = _painting(tmp_path / "secret.png")
    before = secret.read_bytes()
    (asset.path / "versions/v009.png").symlink_to(secret)
    (asset.path / "versions/v002.png").symlink_to("v002.png")
    (asset.path / "versions/v004.png").mkdir()
    (asset.path / "final.png").symlink_to(secret)
    api = AppApi(project.root)
    assert api.list_assets()["ok"] and asset.versions() == ["v001"]
    assert asset.add_version(Image.new("RGBA", (4, 4))) == "v003"
    assert asset.add_version(Image.new("RGBA", (4, 4))) == "v005"
    assert api.finish(asset.rel)["ok"] and secret.read_bytes() == before
    (project.assets_dir / "props").symlink_to(tmp_path / "nowhere")
    assert not api.add_images([str(secret)], "props")["ok"]


def test_linked_folders_are_never_read_or_written(tmp_path: Path) -> None:
    root = tmp_path / "art"
    init_project(root)
    toml = root / "pixelwright.toml"
    toml.write_text(toml.read_text().replace("all_versions = true", "all_versions = false"))
    project = load_project(root)
    outside = tmp_path / "outside"
    for n in range(1, 5):
        _painting(outside / f"v00{n}.png")
    before = {p: p.read_bytes() for p in outside.iterdir()}
    asset = Asset.create(project, "scenes/a")
    for sub in ("versions", "inputs"):
        (asset.path / sub).rmdir()
    for sub in ("versions", "inputs", "fixes"):
        (asset.path / sub).symlink_to(outside)
    (project.assets_dir / "props").symlink_to(outside)
    api = AppApi(project.root)
    assert api.list_assets()["ok"]
    assert api.asset_detail("scenes/a")["versions"] == []
    assert not api.finish("scenes/a")["ok"] and not api.finish("scenes/a", "v002")["ok"]
    (asset.path / "work").symlink_to(outside)
    assert _take_edit(asset) is None
    assert asset.prune() == [] and asset.inputs() == []
    with pytest.raises(AssetError, match="link"):
        asset.add_version(Image.new("RGBA", (4, 4)))
    api.scan()
    assert api.scan()["added"] == []
    assert {p: p.read_bytes() for p in outside.iterdir()} == before


def test_linked_files_are_never_written_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _painting(tmp_path / "secret.png")
    before = secret.read_bytes()
    api, asset, edit = _open_editor(tmp_path / "art", monkeypatch)
    edit.unlink()
    edit.symlink_to(secret)
    assert api.scan()["edited"] == []
    assert api.open_in_aseprite(asset.rel)["ok"] and not edit.is_symlink()
    asset.add_input(secret)
    (asset.path / "inputs/z.png").symlink_to(secret)
    assert [p.name for p in asset.inputs()] == ["secret.png"]
    (asset.path / "analysis").mkdir()
    (asset.path / "analysis/importance.png").symlink_to(secret)
    analyze(asset)
    export = asset.export_path()
    export.parent.mkdir(parents=True, exist_ok=True)
    export.symlink_to(secret)
    assert api.finish(asset.rel)["ok"] and not export.is_symlink()
    (asset.path / "issues.jsonl").symlink_to(secret)
    assert not api.raise_note(asset.rel, "x")["ok"]
    (asset.path / "issues.jsonl").unlink()
    (asset.path / "inputs/secret-2.png").symlink_to(tmp_path / "made.png")
    assert asset.add_input(secret).name == "secret-3.png" and not (tmp_path / "made.png").exists()
    outside = tmp_path / "outside"
    outside.mkdir()
    shutil.rmtree(asset.path / "work")
    (asset.path / "work").symlink_to(outside)
    res = api.open_in_aseprite(asset.rel)
    assert not res["ok"] and "is a link" in res["error"]
    assert secret.read_bytes() == before and list(outside.iterdir()) == []


def test_a_full_disk_leaves_no_empty_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    image = _painting(project.assets_dir / "scenes" / "a.png")

    def full(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pixelwright.asset.write_toml", full)
    api.scan()
    assert "disk full" in api.scan()["problems"][0]
    assert list(image.parent.iterdir()) == [image]


def test_scan_does_nothing_while_the_scripts_are_busy(tmp_path: Path) -> None:
    api = AppApi(_project(tmp_path / "art", 0).root)
    with api._scripts:
        assert api.scan()["busy"]
    assert "busy" not in api.scan()


def test_scan_goes_on_after_an_oversized_or_stuck_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path / "art", 0)
    api = AppApi(project.root)
    huge = _painting(project.assets_dir / "scenes" / "a.png")
    data = bytearray(huge.read_bytes())
    data[16:24] = (20000).to_bytes(4, "big") * 2
    data[29:33] = zlib.crc32(bytes(data[12:29])).to_bytes(4, "big")
    huge.write_bytes(data)
    stuck = _painting(project.assets_dir / "scenes" / "b.png")
    _painting(project.assets_dir / "scenes" / "Été.png")
    unlink = Path.unlink

    def locked(self: Path, missing_ok: bool = False) -> None:
        if self == stuck:
            raise PermissionError("in use")
        unlink(self, missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    api.scan()
    res = api.scan()
    assert res["added"] == ["scenes/ete"] and len(res["problems"]) == 2
    api.scan()
    assert sorted(p.name for p in stuck.parent.iterdir()) == ["a.png", "b.png", "ete"]
