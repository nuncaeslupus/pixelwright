"""Measure 256-colour adventure screens: numbers only, never the pictures.

    uv run python benchmarks/classics.py SCREENS_DIR --json docs/benchmarks/classics-2026-12.json

Files are named `<Game>-<anything>.png`, one room per file. A screen with more colours than
`MAX_COLOURS` was altered after it left the game, one with fewer than `MIN_COLOURS` comes from
an older 16-colour version. Published maps also repeat rooms (the same dune forty times), so a
screen that looks like an earlier one of its game is left out too. All of them are counted.
`--sheet` writes a contact sheet of
what was measured, to check it by eye; it is refused inside this repository, because the
pictures belong to their owners.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import numpy.typing as npt
from PIL import Image

from pixelwright.core.checks.orphans import orphan_mask
from pixelwright.core.color import oklab_to_oklch, srgb8_to_oklab
from pixelwright.core.image import IndexedImage
from pixelwright.core.palette import Color, Palette, analyze_ramp

REPO = Path(__file__).resolve().parents[1]
MIN_COLOURS, MAX_COLOURS = 49, 256
MIN_SIZE = (200, 90)  # smaller crops are corners of a map, not rooms
RAMP_STEP = 0.16  # widest lightness step (OKLab) between two neighbours of one ramp
RAMP_DRIFT = 0.06  # widest change of a, b between them
LINE_DROP = 0.04  # a line pixel is at least this much darker than both its sides
NEAR_BLACK = 0.2  # OKLab lightness; about #161616
BLOCK = 16
MIN_SCREENS = 5  # a game with fewer is listed but does not count in the overall numbers
SAME_ROOM = 0.045  # mean OKLab distance between two thumbnails of one room
THUMB = (32, 18)
Floats = npt.NDArray[np.float64]


def indexed(rgb: npt.NDArray[np.uint8]) -> IndexedImage:
    colours, index = np.unique(rgb.reshape(-1, 3), axis=0, return_inverse=True)
    palette = Palette([Color(int(r), int(g), int(b)) for r, g, b in colours])
    return IndexedImage.from_array(index.reshape(rgb.shape[:2]), palette)


def ramps_in_use(image: IndexedImage) -> list[tuple[int, ...]]:
    """Colours that shade one another in the picture, each chain from dark to light.

    Two colours are linked when each is the other's most frequent neighbour on its side
    (lighter, darker) among the colours close enough to be a step of the same material.
    """
    idx, n = image.indices.astype(np.int64), len(image.palette)
    pairs = [(idx[:, :-1], idx[:, 1:]), (idx[:-1], idx[1:])]
    touch = sum(np.bincount((a * n + b).ravel(), minlength=n * n) for a, b in pairs)
    contacts = np.asarray(touch).reshape(n, n)
    contacts = contacts + contacts.T
    lab = image.palette.oklab()
    step = lab[None, :, 0] - lab[:, None, 0]  # step[a, b] > 0: b is lighter than a
    drift = np.linalg.norm(lab[None, :, 1:] - lab[:, None, 1:], axis=-1)
    lighter = np.where((step > 0) & (step <= RAMP_STEP) & (drift <= RAMP_DRIFT), contacts, 0)
    up, down = lighter.argmax(1), lighter.argmax(0)
    has_up = lighter.max(1) > 0
    follows = {a: int(up[a]) for a in range(n) if has_up[a] and down[up[a]] == a}
    chains = []
    for start in sorted(set(follows) - set(follows.values())):
        chain = [start]
        while chain[-1] in follows:
            chain.append(follows[chain[-1]])
        chains.append(tuple(chain))
    return chains


def run_lengths(index: npt.NDArray[np.int64]) -> npt.NDArray[np.int64]:
    """For every pixel, the length of the horizontal run of its colour."""
    h, w = index.shape
    first = np.ones((h, w), bool)
    first[:, 1:] = index[:, 1:] != index[:, :-1]
    run = np.cumsum(first.ravel()) - 1
    lengths: npt.NDArray[np.int64] = np.bincount(run)[run]
    return lengths


def thin_lines(light: Floats) -> tuple[npt.NDArray[np.bool_], Floats]:
    """Pixels darker than both sides, across or down, and by how much."""
    drop = np.zeros_like(light)
    across = np.minimum(light[:, :-2], light[:, 2:]) - light[:, 1:-1]
    down = np.minimum(light[:-2], light[2:]) - light[1:-1]
    drop[:, 1:-1] = np.maximum(drop[:, 1:-1], across)
    drop[1:-1] = np.maximum(drop[1:-1], down)
    return drop >= LINE_DROP, drop


def measure(rgb: npt.NDArray[np.uint8]) -> dict[str, float]:
    image = indexed(rgb)
    idx = image.indices.astype(np.int64)
    lab = image.palette.oklab()
    light = lab[:, 0][idx]
    count = np.bincount(idx.ravel(), minlength=len(lab))
    chains = ramps_in_use(image)
    weight = np.array([count[list(c)].sum() for c in chains], float)
    reports = [analyze_ramp(image.palette, c) for c in chains]
    coloured = [i for i, r in enumerate(reports) if min(r.chroma) >= 0.03]
    steps = [np.median(np.diff(r.lightness)) for r in reports]
    low, high = np.percentile(light, [5, 95])
    h, w = (s // BLOCK * BLOCK for s in light.shape)
    blocks = light[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK)
    lines, drop = thin_lines(light)
    runs = np.concatenate([run_lengths(idx), run_lengths(idx.T)])

    def mean(values: Sequence[float], of: Iterable[int]) -> float:
        rows = list(of)
        share = weight[rows]
        return float(np.average(np.asarray(values)[rows], weights=share)) if rows else 0.0

    every = range(len(chains))
    return {
        "colours": float(len(lab)),
        "ramps": float(len(chains)),
        "ramp_length": mean([len(c) for c in chains], every),
        "ramp_step_l": mean([float(s) for s in steps], every),
        "ramp_hue_shift_deg": mean([abs(r.hue_shift_deg) for r in reports], coloured),
        "lightness_mean": float(light.mean()),
        "contrast": float(high - low),
        "contrast_in_block": float(np.median(blocks.std(axis=(1, 3)))),
        "chroma_mean": float(oklab_to_oklch(lab)[:, 1][idx].mean()),
        "near_black_pct": float((light < NEAR_BLACK).mean() * 100),
        "run_px": float(np.median(runs)),
        "line_pct": float(lines.mean() * 100),
        "line_drop": float(np.median(drop[lines])) if lines.any() else 0.0,
        "line_near_black_pct": float((light[lines] < NEAR_BLACK).mean() * 100)
        if lines.any()
        else 0.0,
        "lone_pixel_pct": float(orphan_mask(image).mean() * 100),
    }


def trim(rgb: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
    """Without the black frame that a room narrower than the screen leaves around it."""
    lit = rgb.max(axis=2) > 8
    rows, cols = np.flatnonzero(lit.mean(1) > 0.02), np.flatnonzero(lit.mean(0) > 0.02)
    if not len(rows) or not len(cols):
        return rgb[:0, :0]
    return rgb[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1]


def thumbnail(path: Path) -> Floats:
    small = Image.open(path).convert("RGB").resize(THUMB, Image.Resampling.BOX)
    return srgb8_to_oklab(np.asarray(small))


def repeated(paths: list[Path], thumbs: list[Floats]) -> set[Path]:
    """Screens that look like an earlier one of the same game."""
    kept: dict[str, list[Floats]] = {}
    out = set()
    for path, thumb in zip(paths, thumbs, strict=True):
        seen = kept.setdefault(game_of(path), [])
        if any(np.linalg.norm(thumb - t, axis=-1).mean() < SAME_ROOM for t in seen):
            out.add(path)
        else:
            seen.append(thumb)
    return out


def game_of(path: Path) -> str:
    return path.name.split("-", 1)[0]


def measure_file(path: Path) -> dict[str, float] | str:
    """The numbers of one screen, or why it is left out."""
    rgb = trim(np.asarray(Image.open(path).convert("RGB")))
    if rgb.shape[1] < MIN_SIZE[0] or rgb.shape[0] < MIN_SIZE[1]:
        return "too small"
    colours = len(np.unique(rgb.reshape(-1, 3), axis=0))
    if colours > MAX_COLOURS:
        return "altered"
    return measure(rgb) if colours >= MIN_COLOURS else "too few colours"


def spread(rows: list[dict[str, float]]) -> dict[str, list[float]]:
    """Per number: the 10th percentile, the median and the 90th."""
    return {
        key: [round(float(v), 4) for v in np.percentile([r[key] for r in rows], [10, 50, 90])]
        for key in rows[0]
    }


def report(paths: list[Path], source: str = "") -> tuple[dict[str, object], list[Path]]:
    with ProcessPoolExecutor() as pool:
        results = dict(zip(paths, pool.map(measure_file, paths, chunksize=8), strict=True))
        # only among good screens: an altered copy must not push out the intact one after it
        good = [p for p in paths if not isinstance(results[p], str)]
        again = repeated(good, list(pool.map(thumbnail, good, chunksize=8)))
    left_out = {"repeated": len(again)}
    games: dict[str, list[dict[str, float]]] = {}
    kept = []
    for path, result in results.items():
        if isinstance(result, str):
            left_out[result] = left_out.get(result, 0) + 1
        elif path not in again:
            games.setdefault(game_of(path), []).append(result)
            kept.append(path)
    if not kept:
        raise SystemExit("no screen could be measured")
    numbers = {name: spread(rows) for name, rows in sorted(games.items())}
    # each game counts once, however many of its rooms were published
    enough = [numbers[n] for n in numbers if len(games[n]) >= MIN_SCREENS] or list(numbers.values())
    overall = {
        key: [round(float(np.median([g[key][i] for g in enough])), 4) for i in range(3)]
        for key in next(iter(numbers.values()))
    }
    return {
        "source": source,
        "screens_measured": len(kept),
        "screens_left_out": dict(sorted(left_out.items())),
        "values": ["p10", "median", "p90"],
        "overall": overall,
        "games": {n: {"screens": len(games[n]), "numbers": numbers[n]} for n in numbers},
    }, kept


def contact_sheet(paths: list[Path], out: Path) -> None:
    if out.resolve().is_relative_to(REPO):
        raise ValueError("the pictures are not ours: write the sheet outside the repository")
    cell, columns = (160, 100), 10
    sheet = Image.new("RGB", (cell[0] * columns, cell[1] * -(-len(paths) // columns)))
    for i, path in enumerate(paths):
        thumb = Image.open(path).convert("RGB")
        thumb.thumbnail(cell)
        sheet.paste(thumb, (i % columns * cell[0], i // columns * cell[1]))
    sheet.save(out)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("screens", type=Path)
    parser.add_argument("--json", type=Path, help="write the numbers here (default: print them)")
    parser.add_argument("--sheet", type=Path, help="contact sheet, outside the repository")
    parser.add_argument(
        "--source", default="", help="where the screens come from, kept in the report"
    )
    args = parser.parse_args(argv)
    numbers, kept = report(sorted(args.screens.glob("*.png")), args.source)
    text = json.dumps(numbers, indent=1) + "\n"
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if args.sheet:
        try:
            contact_sheet(kept, args.sheet)
        except ValueError as error:
            parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
