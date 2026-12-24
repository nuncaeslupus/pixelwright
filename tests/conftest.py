"""Shared fixtures. One conftest for the whole suite (mypy needs unique module names).

`browser`, `app_project`, `open_app`: the app end-to-end tests (Playwright, Chromium;
skipped when no browser is available)."""

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.app.api import AppApi
from pixelwright.app.window import STATIC
from pixelwright.asset import Asset
from pixelwright.project import PROJECT_FILE, Project, init_project


@pytest.fixture(scope="session")
def browser() -> Iterator[Any]:
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # no browser installed on this machine
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


# --- desktop app (pywebview page driven in Chromium with the real AppApi) ---

APP_BRIDGE = """
window.pywebview = { api: new Proxy({}, { get: (_, m) => (...args) =>
  window.__pw_call(String(m), JSON.stringify(args)).then(JSON.parse) }) };
window.addEventListener("load", () => window.dispatchEvent(new Event("pywebviewready")));
"""


@pytest.fixture
def config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))


@pytest.fixture
def app_project(tmp_path: Path, config_home: None) -> Project:
    project = init_project(tmp_path / "art")
    for rel, n in (("scenes/harbour", 1), ("scenes/pier", 0), ("props/crate", 1)):
        asset = Asset.create(project, rel)
        for i in range(n):
            asset.add_version(Image.new("RGBA", (32, 18), (40 * i, 60, 90, 255)))
        if n:
            asset.set_state("review")
    return project


@pytest.fixture
def open_app(browser: Any, config_home: None) -> Iterator[Callable[[AppApi], Any]]:
    contexts: list[Any] = []
    errors: list[str] = []

    def opener(api: AppApi) -> Any:
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        contexts.append(context)

        def call(method: str, args: str) -> str:
            return json.dumps(getattr(api, method)(*json.loads(args)))

        context.expose_function("__pw_call", call)
        context.add_init_script(APP_BRIDGE)
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto((STATIC / "index.html").as_uri())
        return page

    yield opener
    for c in contexts:
        c.close()
    assert errors == [], errors


@pytest.fixture(autouse=True)
def _no_provider_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never see real API keys from the environment (PW_<NAME>_KEY)."""
    for name in list(os.environ):
        if name.startswith("PW_") and name.endswith("_KEY"):
            monkeypatch.delenv(name)


# --- a small guided scene, for the tests of its phases ---


@pytest.fixture
def small_scene() -> Callable[..., Path]:
    return _small_scene


def _small_scene(root: Path, k: int = 4) -> Path:
    """64x36: a wall, a floor, a crate, and a rail in front of the wall."""
    init_project(root)
    project = root / PROJECT_FILE
    text = project.read_text(encoding="utf-8").replace("width = 320", "width = 64")
    project.write_text(text.replace("height = 180", "height = 36"), encoding="utf-8")
    scenes = root / "scenes"
    scenes.mkdir(exist_ok=True)
    (scenes / "shed.toml").write_text(
        "[scene]\nhorizon = 14\nscale = { person = { y = 30, height = 16 } }\n[guided]\n",
        encoding="utf-8",
    )
    folder = scenes / "shed" / "maps"
    folder.mkdir(parents=True)
    h, w = 36 * k, 64 * k
    ids = np.full((h, w), 1, np.uint16)
    distance = np.full((h, w), 8.0, np.float32)
    normal = np.zeros((h, w, 3), np.int8)
    normal[..., 1] = -127
    floor = np.s_[24 * k :, :]
    ids[floor], normal[floor] = 2, (0, 0, 127)
    distance[floor] = (1.6 * 50 * k / (np.arange(24 * k, h) - 14 * k))[:, None]
    crate = np.s_[16 * k : 28 * k, 10 * k : 24 * k]
    ids[crate], distance[crate], normal[crate] = 3, 5.5, (0, -127, 0)
    rail = np.s_[10 * k : 12 * k, 30 * k : 60 * k]
    ids[rail], distance[rail], normal[rail] = 4, 6.0, (0, -127, 0)
    light = np.ones((h // 2, w // 2, 3), np.float16)
    np.savez_compressed(
        folder / "maps.npz", object=ids, distance=distance, normal=normal, light_lamp=light
    )
    z = 1.6 - (11 - 14) / 50 * 6
    objects = {
        "version": 1,
        "size": [w, h],
        "scene_size": [64, 36],
        "camera": {"eye": [0, 0, 1.6], "tilt": 0, "focal_px": 50, "horizon": 14},
        "lights": [{"group": "lamp", "kind": "point", "position": [0, 5, 2], "colour": "ffd0a0"}],
        "objects": [
            {"id": 1, "name": "wall", "role": "wall", "material": "plaster"},
            {"id": 2, "name": "floor", "role": "board", "material": "floor_wood"},
            {"id": 3, "name": "crate", "role": "prop", "material": "oak", "importance": 0.7},
            {"id": 4, "name": "bar", "role": "rail", "material": "oak", "width": [0.2, 0.2],
             "axis": [[(30 - 32) / 50 * 6, 6, z], [(60 - 32) / 50 * 6, 6, z]]},
        ],
    }  # fmt: skip
    (folder / "objects.json").write_text(json.dumps(objects), encoding="utf-8")
    colours = np.array([[0, 0, 0], [150, 140, 120], [90, 70, 50], [170, 120, 60], [120, 60, 30]])
    picture = colours[ids].astype(np.uint8)
    Image.fromarray(picture).resize((960, 540)).save(scenes / "shed" / "painting.png")
    return scenes
