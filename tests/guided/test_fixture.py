"""The frozen tavern: everything the later phases are compared against is there and unchanged."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

TAVERN = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern"
SCENE = (180, 320)
CHECKSUMS = {
    "maps/maps.npz": "9be34c228acdac7d7f3165bb02c9cea122d9b2eee889510f1121302b251fddb4",
    "plan/pixels.png": "5f0aed6fad66ec89ec3a10a838cc82139afb83beb3bafe329e43a85a42c5869d",
    "plan/plan.npz": "5e27fc44e3a0c19c5afdb3f1de95b32ac898c066c04003ba26223491b5ddd47e",
    "painting.jpg": "f31d78b34a661b6578040c18c60e6585eef216786597efa772261c0c558b9d76",
    "finish/still.png": "14e5ec85525787b099bb0e1575be3509842f34609b27c15ee0be7ac377c40baf",
    "look/look.json": "ec7058ebe30da6d8018469005984f0407ef644f779f099704f535f5b4ad67bbb",
    "look/paintings/lit.jpg": "e59e23efa73730f5d70c8ac8447fa068fd48348cdb8991b4651791b3633909d0",
    "look/still.png": "417267bc9a0eaa2b1588fc706f068a1bd611b53b73c8774fcfdec7b1e65c4fea",
}


def test_tavern_fixture_complete_loads() -> None:
    with np.load(TAVERN / "maps/maps.npz") as maps:  # refuses pickled arrays by default
        large = tuple(6 * s for s in SCENE)
        assert (maps["object"].dtype, maps["object"].shape) == (np.uint16, large)
        assert (maps["distance"].dtype, maps["distance"].shape) == (np.float32, large)
        assert (maps["normal"].dtype, maps["normal"].shape) == (np.int8, (*large, 3))
        for group in ("fire", "candles", "moon"):
            light = maps[f"light_{group}"]
            assert (light.dtype, light.shape) == (np.float16, (3 * SCENE[0], 3 * SCENE[1], 3))
            assert light.max() > 0
        numbers = set(np.unique(maps["object"]).tolist()) - {0}
    names = json.loads((TAVERN / "prototype/ids.json").read_text(encoding="utf-8"))
    assert numbers <= {int(k) for k in names}

    with np.load(TAVERN / "plan/plan.npz") as plan:
        assert plan["bg"].shape == (*SCENE, 3)
    for name in ("plan/base.png", "plan/pixels.png", "finish/still.png"):
        with Image.open(TAVERN / name) as image:
            assert image.size == SCENE[::-1], name
    with Image.open(TAVERN / "painting.jpg") as painting:
        painting.load()
        assert painting.width * 9 == painting.height * 16
    ast.parse((TAVERN / "model.py").read_text(encoding="utf-8"))
    assert "finish" in json.loads((TAVERN / "settings.json").read_text(encoding="utf-8"))
    assert "## Lessons" in (TAVERN / "README.md").read_text(encoding="utf-8")

    weight = sum(p.stat().st_size for p in TAVERN.rglob("*") if p.is_file())
    assert weight <= 16_000_000


def test_tavern_fixture_is_the_approved_one() -> None:
    for name, expected in CHECKSUMS.items():
        assert hashlib.sha256((TAVERN / name).read_bytes()).hexdigest() == expected, name
