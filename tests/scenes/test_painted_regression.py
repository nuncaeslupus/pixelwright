"""Real painted scenes must not convert worse than the recorded baseline."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.cli import main

DATA = Path(__file__).parent / "data"
BASELINE = DATA / "baseline.json"
SCENES = sorted(p.stem for p in DATA.glob("*.jpg"))
SLACK = 0.05  # 5 % worse, plus a few counts, still passes: the reduction is not bit-exact
SLACK_MIN = 3
HIGHER_IS_BETTER = {"crispness"}


def _pw(ws: Path, capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, Any]:
    code = main([*args, "--workspace", str(ws), "--json"])
    out: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert code in (0, 1), out
    return out


def _metrics(ws: Path, capsys: pytest.CaptureFixture[str], name: str) -> dict[str, float]:
    asset = f"scenes/{name}"
    _pw(ws, capsys, "add", asset, "--from", str(DATA / f"{name}.jpg"))
    with (ws / "assets" / asset / "asset.toml").open("a") as fh:
        fh.write("colors = 128\n")
    _pw(ws, capsys, "normalize", asset)
    found: dict[str, float] = {}
    for check in _pw(ws, capsys, "check", asset)["data"]["results"]:
        found[check["check"]] = check["value"]
        for key in ("jaggy_segments", "l_corner_pixels"):
            if key in check.get("details", {}):
                found[key] = check["details"][key]
    # mean step between neighbouring pixels: blur and blotches lower it, while the
    # counts above can even improve (a blurred scene has few orphans)
    px = np.asarray(Image.open(ws / "assets" / asset / "versions" / "v001.png"), np.int16)
    px = px[..., :3]
    steps = (np.abs(np.diff(px, axis=0)).mean() + np.abs(np.diff(px, axis=1)).mean()) / 2
    found["crispness"] = round(float(steps), 2)
    return found


@pytest.mark.parametrize("name", SCENES)
def test_scene_converts_no_worse(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "ws"
    _pw(ws, capsys, "init")
    got = _metrics(ws, capsys, name)
    if os.environ.get("PW_UPDATE_SCENE_BASELINE"):
        base = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
        base[name] = got
        BASELINE.write_text(json.dumps(base, indent=2, sort_keys=True) + "\n")
        return
    want = json.loads(BASELINE.read_text())[name]
    worse = {}
    for key, was in want.items():
        now = got.get(key)
        if key in HIGHER_IS_BETTER:
            bad = now is None or now < was * (1 - SLACK)
        else:
            bad = now is None or now > was + max(was * SLACK, SLACK_MIN)
        if bad:
            worse[key] = (was, now)
    assert not worse, f"{name}: (baseline, now) {worse}"
