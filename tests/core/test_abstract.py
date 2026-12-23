"""Paintings to readable pixels: flatten texture, fold specks, keep accents."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image as PILImage

from pixelwright import flow
from pixelwright.asset import open_asset
from pixelwright.cli import main
from pixelwright.core.abstract import kuwahara, remove_small_clusters, small_cluster_share
from pixelwright.core.image import IndexedImage, RGBImage
from pixelwright.core.palette import Color, Palette
from pixelwright.core.quantize import quantize_fixed
from pixelwright.core.snap import SnapResult
from pixelwright.flow import _even_ink, _selout, reduce_to_canvas
from pixelwright.io.png import write_png
from pixelwright.project import load_project


def _textured_painting() -> np.ndarray:
    """1280x720: dusk sky, a hill of noisy brush texture, a lit window on a dark house."""
    rng = np.random.default_rng(6)
    y, x = np.mgrid[0:720, 0:1280]
    rgb = np.zeros((720, 1280, 3))
    rgb[...] = np.stack([90 + y / 6, 70 + y / 10, 140 - y / 10], -1)  # sky
    hill = y > 360 + 80 * np.sin(x / 300)
    rgb[hill] = (90, 75, 45)
    rgb[hill] += rng.normal(0, 28, (int(hill.sum()), 3))  # brush texture
    rgb[300:420, 700:900] = (45, 35, 40)  # house
    rgb[340:370, 760:800] = (255, 190, 60)  # lit window
    return np.clip(rgb, 0, 255).astype(np.uint8)


def test_kuwahara_flattens_noise_and_keeps_edges() -> None:
    rng = np.random.default_rng(1)
    a = np.zeros((40, 40, 3))
    a[:, 20:] = 200
    a += rng.normal(0, 20, a.shape)
    out = kuwahara(a, 3)
    assert out[:, 3:17].std() < a[:, 3:17].std() / 2
    assert out[:, 18].mean() < 60 and out[:, 21].mean() > 140  # the edge stays sharp


def test_small_clusters_fold_unless_protected() -> None:
    palette = Palette([Color(0, 0, 0), Color(255, 255, 255)])
    idx = np.zeros((10, 10), np.uint16)
    idx[2, 2] = idx[2, 3] = 1  # a 2-px speck
    idx[7, 7] = 1  # a protected star
    image = IndexedImage(idx, palette)
    protect = np.zeros((10, 10), bool)
    protect[7, 7] = True
    out, changed = remove_small_clusters(image, protect=protect)
    assert changed == 2 and out.indices[2, 2] == 0 and out.indices[7, 7] == 1


def test_painting_regions_are_flat(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_png(tmp_path / "paint.png", RGBImage.from_array(_textured_painting()))
    art = ["--workspace", str(tmp_path / "art"), "--json"]
    assert main(["init", *art]) == 0
    assert main(["add", "scenes/hill", "--from", str(tmp_path / "paint.png"), *art]) == 0
    capsys.readouterr()
    asset_toml = tmp_path / "art" / "assets" / "scenes" / "hill" / "asset.toml"
    asset_toml.write_text(asset_toml.read_text() + 'reduce = "flat"\n')
    assert main(["normalize", "scenes/hill", *art]) == 0
    env = json.loads(capsys.readouterr().out)
    assert env["data"]["reduced"]
    version = tmp_path / "art" / "assets" / "scenes" / "hill" / "versions" / "v001.png"
    rgba = np.asarray(PILImage.open(version).convert("RGBA")).copy()
    image = RGBImage(rgba)
    colours = sorted({tuple(c) for c in rgba[..., :3].reshape(-1, 3).tolist()})
    indexed, _ = quantize_fixed(image, Palette([Color(*c) for c in colours]))
    assert small_cluster_share(indexed) <= 0.02
    window = rgba[85:92, 190:200, :3].astype(int)  # 340-370 x 760-800 at a quarter
    assert (window[..., 0] > 200).any() and (window[..., 1] > 140).any()


def test_crisp_reduction_puts_an_edge_on_one_side() -> None:
    """A dark beam on a light wall, its edges off the 4 px cells: area averaging would
    paint in-between colours along both edges; the crisp median keeps only the two."""
    rgb = np.full((720, 1280, 3), 220, np.uint8)
    rgb[:, 401:611] = 40  # 1 px into a cell on the left, 3 px on the right
    image = RGBImage(np.dstack([rgb, np.full((720, 1280), 255, np.uint8)]))
    crisp = reduce_to_canvas(image, (320, 180))
    assert (crisp.width, crisp.height) == (320, 180)
    red = crisp.rgba[..., 0].astype(int)
    assert ((abs(red - 40) <= 5) | (red == 220)).all()  # no in-between colour
    area = reduce_to_canvas(image, (320, 180), mode="flat")
    assert len(np.unique(area.rgba[..., 0])) > 2


def test_reduce_setting_is_checked(tmp_path: Path) -> None:
    from pixelwright.project import ProjectError, load_project, resolve_settings

    art = tmp_path / "art"
    assert main(["init", str(art)]) == 0
    folder = art / "assets" / "scenes"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "category.toml").write_text('reduce = "blurry"\n')
    with pytest.raises(ProjectError, match="reduce must be one of crisp, flat"):
        resolve_settings(load_project(art), folder)


def test_ink_setting_is_read_and_checked(tmp_path: Path) -> None:
    from pixelwright.project import ProjectError, load_project, resolve_settings

    art = tmp_path / "art"
    assert main(["init", str(art)]) == 0
    folder = art / "assets" / "scenes"
    folder.mkdir(parents=True, exist_ok=True)
    assert resolve_settings(load_project(art), folder).ink == 0.85
    (folder / "category.toml").write_text("ink = 0.4\n")
    assert resolve_settings(load_project(art), folder).ink == 0.4
    for bad in ("1.5", "true", "nan", '"no"'):
        (folder / "category.toml").write_text(f"ink = {bad}\n")
        with pytest.raises(ProjectError, match="ink must be a number from 0 to 1"):
            resolve_settings(load_project(art), folder)


def test_normalize_obeys_the_ink_setting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rgb = np.full((720, 1280, 3), 200, np.uint8)
    rgb[:, 640:] = (90, 140, 200)
    rgb[:, 321] = 20  # a 1 px ink line, a quarter of its cell
    write_png(tmp_path / "wall.png", RGBImage.from_array(rgb))
    art = ["--workspace", str(tmp_path / "art"), "--json"]
    assert main(["init", *art]) == 0
    assert main(["add", "scenes/wall", "--from", str(tmp_path / "wall.png"), *art]) == 0
    folder = tmp_path / "art" / "assets" / "scenes" / "wall"
    toml = (folder / "asset.toml").read_text()
    line = []
    for ink in ("", "ink = 0.4\n", "ink = 0\n"):
        (folder / "asset.toml").write_text(toml + ink)
        prep = flow.prepare(open_asset(load_project(tmp_path / "art"), folder))
        assert prep.reduced
        line.append(int(prep.image.rgba[90, 80, 0]))
    assert line[0] < line[1] - 20 < line[2] - 40 and line[2] == 200


def test_low_ink_keeps_an_outline_that_fills_its_cell() -> None:
    """A 3 px dark line in a 4 px cell is already an outline: no strength may erase it."""
    rgb = np.full((720, 1280, 3), 200, np.uint8)
    rgb[:, 320:323] = 20
    image = RGBImage.from_array(rgb)
    plain = reduce_to_canvas(image, (320, 180), ink=0).rgba[90, 80, 0]
    assert plain == 20
    for ink in (0.1, 0.4, 0.85):
        assert reduce_to_canvas(image, (320, 180), ink=ink).rgba[90, 80, 0] < 130


@pytest.mark.parametrize(("confidence", "reduced"), [(0.0, True), (1.0, False)])
def test_a_guessed_grid_is_not_the_scene_size(
    confidence: float, reduced: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 1352x752 painting "snapped" to 169x94 with no confidence is reduced to the
    canvas; pixel art really drawn at 169x94 keeps its size."""
    rgb = np.pad(_textured_painting(), ((0, 32), (0, 72), (0, 0)), mode="edge")
    write_png(tmp_path / "in.png", RGBImage.from_array(rgb))  # no exact canvas multiple
    art = ["--workspace", str(tmp_path / "art"), "--json"]
    assert main(["init", *art]) == 0
    assert main(["add", "scenes/hill", "--from", str(tmp_path / "in.png"), *art]) == 0
    small = RGBImage.from_array(np.zeros((94, 169, 3), np.uint8))
    monkeypatch.setattr(flow, "snap", lambda _: SnapResult(small, 8, (0, 0), confidence, {}))
    monkeypatch.setattr(flow, "finer_canvas_grid", lambda *_: None)
    folder = tmp_path / "art" / "assets" / "scenes" / "hill"
    prep = flow.prepare(open_asset(load_project(tmp_path / "art"), folder))
    assert prep.reduced is reduced
    assert (prep.image.width, prep.image.height) == ((320, 178) if reduced else (169, 94))


def test_crisp_reduction_keeps_thin_ink_lines() -> None:
    """A 1 px ink line (a quarter of a 4 px cell) on a light wall: the median alone
    would drop it; the crisp reduction keeps it as a dark (not black) pixel line."""
    rgb = np.full((720, 1280, 3), 200, np.uint8)
    rgb[401, :] = 120  # a mid-tone line is texture, not ink: it is dropped
    rgb[:, 641] = 20  # inside the cells of column 160
    image = RGBImage(np.dstack([rgb, np.full((720, 1280), 255, np.uint8)]))
    out = reduce_to_canvas(image, (320, 180)).rgba[..., 0]
    assert (out[:, 160] < 160).all() and (out[:, 160] > 20).all()  # dark, not black
    assert (out[:, 159] == 200).all()
    assert (out[100, :150] == 200).all()


def test_ink_lines_step_evenly() -> None:
    """A shallow ink line stepping 2,2,1,3,2,2 is redrawn with even runs; a pixel it
    gains takes the colour of the ink beside it."""
    lines = np.zeros((8, 16), bool)
    for x, y in enumerate([0, 0, 1, 1, 2, 3, 3, 3, 4, 4, 5, 5]):
        lines[y, x + 2] = True
    ink = np.where(lines[..., None], 30.0, 0.0) * np.ones(3)
    even, rgb = _even_ink(lines, ink)
    runs = [int(even[y].sum()) for y in range(6)]
    assert max(runs) - min(runs) <= 1 and even.sum() == lines.sum()
    assert (rgb[even] == 30).all()


def test_outline_is_a_dark_tone_of_the_object() -> None:
    """Black ink around a brown beam becomes a darker brown (selective outline), not black."""
    rgb = np.full((720, 1280, 3), (225, 215, 190), np.uint8)  # plaster
    rgb[:, 600:720] = (140, 90, 50)  # brown beam
    rgb[:, 597:600] = 10  # black ink along its left side
    image = RGBImage(np.dstack([rgb, np.full((720, 1280), 255, np.uint8)]))
    out = reduce_to_canvas(image, (320, 180)).rgba[90, 149, :3].astype(int)
    assert out.sum() > 60, out  # not black
    assert out[0] > out[1] > out[2] and out.sum() < 140 + 90 + 50, out  # darker, still brown


def test_crisp_normalize_keeps_outlines_whole(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through normalize, a 1 px ink outline around a box stays an unbroken line."""
    rng = np.random.default_rng(3)
    ramp = np.linspace(150, 230, 1280)[None, :, None]  # a lit wall, not a flat backdrop
    rgb = np.clip(ramp + rng.normal(0, 6, (720, 1280, 3)), 0, 255).astype(np.uint8)
    rgb[200:520, 400:880] = np.clip(rng.normal((120, 80, 50), 6, (320, 480, 3)), 0, 255)
    rgb[200:202, 400:880] = rgb[518:520, 400:880] = 15
    rgb[200:520, 400:402] = rgb[200:520, 878:880] = 15
    write_png(tmp_path / "box.png", RGBImage(np.dstack([rgb, np.full((720, 1280), 255, np.uint8)])))
    art = ["--workspace", str(tmp_path / "art"), "--json"]
    assert main(["init", *art]) == 0
    assert main(["add", "scenes/box", "--from", str(tmp_path / "box.png"), *art]) == 0
    assert main(["normalize", "scenes/box", *art]) == 0
    capsys.readouterr()
    version = tmp_path / "art" / "assets" / "scenes" / "box" / "versions" / "v001.png"
    luma = np.asarray(PILImage.open(version).convert("L")).astype(int)
    top = luma[50, 102:218]
    assert (top < luma[40, 102:218] - 40).all(), top  # every pixel of the edge is dark


def test_outline_of_a_dark_fill_is_not_vivid() -> None:
    """Fire-lit iron is a dark, reddish fill: its outline stays a dark, muted tone."""
    from pixelwright.core.color import srgb8_to_oklab

    fill = np.full((3, 3, 3), (70.0, 20.0, 10.0))
    lines = np.zeros((3, 3), bool)
    lines[1, 1] = True
    lab = srgb8_to_oklab(_selout(fill, lines)[1, 1].astype(np.uint8))
    assert np.hypot(lab[1], lab[2]) <= 0.065


def test_textured_diagonal_edge_steps_evenly() -> None:
    """A painted beam edge at a 1:3 slope, with brush texture, at 8x the canvas: the
    reduced edge steps 3,3,3 (sampling 8x8 per pixel), rarely 2,4."""
    rng = np.random.default_rng(5)
    y, x = np.mgrid[0:1440, 0:2560]
    rgb = np.where((y * 3 < x + 900)[..., None], 210.0, 70.0) + rng.normal(0, 25, (1440, 2560, 1))
    rgba = np.dstack([np.clip(rgb.repeat(3, 2), 0, 255), np.full((1440, 2560), 255)])
    out = reduce_to_canvas(RGBImage(rgba.astype(np.uint8)), (320, 180)).rgba[..., 0]
    edge = [int((out[:, c] > 140).sum()) for c in range(30, 90)]  # light pixels per column
    runs = np.diff(np.flatnonzero(np.diff(edge)))
    assert (runs != 3).sum() <= 2, runs  # 4x4 sampling breaks the pattern 3 times as often


def test_mid_grey_mortar_joint_is_kept() -> None:
    """A 2 px mid-grey joint (luma ~90) between light stones is not black ink, but it
    stands out strongly: the reduction keeps it as a darker line."""
    rgb = np.full((720, 1280, 3), 170, np.uint8)
    rgb[:, 641:643] = 90
    image = RGBImage(np.dstack([rgb, np.full((720, 1280), 255, np.uint8)]))
    out = reduce_to_canvas(image, (320, 180)).rgba[..., 0].astype(int)
    assert (out[:, 160] < 150).all() and (out[:, 159] == 170).all()
