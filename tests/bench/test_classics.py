"""The classics measurer: numbers of a drawn image are known, and pictures stay outside."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from pixelwright.core.color import oklab_to_srgb8

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("classics", ROOT / "benchmarks/classics.py")
assert SPEC and SPEC.loader
classics = importlib.util.module_from_spec(SPEC)
sys.modules["classics"] = classics  # so that its worker processes find it by name
SPEC.loader.exec_module(classics)


def bands(steps: int, low: float, high: float, a: float, b: float) -> np.ndarray:
    """One ramp as vertical bands, dark to light, 8 px each."""
    lab = np.array([(x, a, b) for x in np.linspace(low, high, steps)])
    return np.repeat(np.tile(oklab_to_srgb8(lab), (40, 1, 1)), 8, axis=1)


def test_measure_known_image_gives_known_numbers() -> None:
    warm, cool = bands(6, 0.3, 0.8, 0.06, 0.06), bands(6, 0.25, 0.75, -0.04, -0.08)
    numbers = classics.measure(np.concatenate([warm, cool]))
    assert numbers["colours"] == 12
    assert numbers["ramps"] == 2
    assert numbers["ramp_length"] == 6
    assert numbers["ramp_step_l"] == pytest.approx(0.1, abs=0.01)
    assert numbers["contrast"] == pytest.approx(0.55, abs=0.01)
    assert numbers["ramp_hue_shift_deg"] < 8  # drawn with one hue; dark steps round to 8 bits
    assert numbers["lone_pixel_pct"] == 0


def test_thin_dark_line_and_lone_pixel_are_measured() -> None:
    flat = np.full((40, 40, 3), 160, np.uint8)
    flat[:, 20] = 100
    flat[5, 5] = 250
    numbers = classics.measure(flat)
    assert numbers["line_pct"] == pytest.approx(100 / 40, abs=0.01)
    assert numbers["line_drop"] > 0.1
    assert numbers["lone_pixel_pct"] == pytest.approx(100 / 1600)


def test_altered_screen_is_left_out(tmp_path: Path) -> None:
    noise = np.random.default_rng(1).integers(0, 256, (120, 240, 3), np.uint8)
    Image.fromarray(noise).save(tmp_path / "Game-a.png")
    assert classics.measure_file(tmp_path / "Game-a.png") == "altered"


def test_repeated_room_counts_once_per_game(tmp_path: Path) -> None:
    room = np.concatenate([bands(6, 0.3, 0.8, 0.06, 0.06)] * 4)
    other = room[:, ::-1]
    names = ["A-1.png", "A-2.png", "A-3.png", "B-1.png"]
    for name, picture in zip(names, [room, room, other, room], strict=True):
        Image.fromarray(picture).save(tmp_path / name)
    paths = [tmp_path / n for n in names]
    again = classics.repeated(paths, [classics.thumbnail(p) for p in paths])
    assert again == {tmp_path / "A-2.png"}


def test_altered_copy_does_not_push_out_the_intact_one(tmp_path: Path) -> None:
    lab = np.stack(np.meshgrid(np.linspace(0.2, 0.9, 16), np.linspace(-0.05, 0.05, 6)), -1)
    colours = oklab_to_srgb8(np.concatenate([lab, np.zeros((6, 16, 1))], axis=2))
    intact = np.repeat(np.repeat(colours, 20, axis=0), 20, axis=1)
    altered = intact.copy()
    altered[:20, :20] = np.arange(400).reshape(20, 20, 1) % 251 // np.array([1, 2, 3])
    altered[20:40, :20] = np.arange(400).reshape(20, 20, 1) % 241 // np.array([3, 1, 2])
    Image.fromarray(altered).save(tmp_path / "Game-1.png")
    Image.fromarray(intact).save(tmp_path / "Game-2.png")
    assert classics.measure_file(tmp_path / "Game-1.png") == "altered"
    paths = [tmp_path / "Game-1.png", tmp_path / "Game-2.png"]
    _, kept = classics.report(paths)
    assert kept == paths[1:]


def test_black_frame_is_trimmed() -> None:
    framed = np.zeros((60, 80, 3), np.uint8)
    framed[10:50, 20:70] = 120
    assert classics.trim(framed).shape == (40, 50, 3)


def test_sheet_inside_the_repository_is_refused() -> None:
    target = ROOT / "tests" / "sheet.png"
    with pytest.raises(ValueError, match="outside the repository"):
        classics.contact_sheet([], target)
    assert not target.exists()


def test_classics_report_covers_enough() -> None:
    text = (ROOT / "docs/benchmarks/classics-2026-12.json").read_text(encoding="utf-8")
    report = json.loads(text)
    assert report["screens_measured"] >= 200
    assert sum(g["screens"] for g in report["games"].values()) == report["screens_measured"]
