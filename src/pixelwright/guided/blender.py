"""Phase 2: run the 3D model in Blender, as a separate program, and keep the maps it gives.

A scene's `model.py` is a program: it runs with the permissions of whoever builds the scene,
with nothing around it. That is by design, and docs/guide/scenes.md says so.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from pixelwright.guided import GuidedError
from pixelwright.guided.maps import AIR, Maps, load_maps
from pixelwright.guided.maps import LIGHT as LIGHT_MAP

ENV_BINARY = "PW_BLENDER"
DRIVER = Path(__file__).with_name("blender_driver.py")
EDGES, CONTACT, LIGHT = 6, 4, 3  # samples per pixel of the scene, along each side
LIGHT_SAMPLES = 48
FILES = ("objects.json", "maps.npz")
TO_PAINT = ("render.png", "render-lit.png")  # plain, and in the light of the model
PAINT_SAMPLES = 8
LINES = 12  # of what Blender said, when it fails


class BlenderMissing(GuidedError):
    pass


def find_blender() -> Path:
    """`$PW_BLENDER`, else `blender` on PATH. A Python that has `bpy` serves too."""
    configured = os.environ.get(ENV_BINARY)
    found = shutil.which(configured or "blender")
    if found is None:
        where = (
            f"{ENV_BINARY} is {configured!r}, which is no program" if configured else "not found"
        )
        raise BlenderMissing(
            f"Blender: {where}. Install it (blender.org) or set {ENV_BINARY} to its program; "
            "only `pw scene maps` and the renders of `pw scene paint-prompt` need it"
        )
    return Path(found)


def render_maps(model: Path, folder: Path, scene_size: tuple[int, int]) -> Maps:
    """Run `model` and write `folder/maps/` and `folder/scene.glb`; old ones stay if it fails."""
    program = find_blender()
    if not model.is_file():
        raise GuidedError(f"{model} not found: the 3D model of the scene, a script for Blender")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".maps-") as made:
        out = Path(made)
        job = {
            "model": str(model.resolve()),
            "out": str(out.resolve()),
            "scene_size": list(scene_size),
            "size": [EDGES * n for n in scene_size],
            "contact_size": [CONTACT * n for n in scene_size],
            "light_size": [LIGHT * n for n in scene_size],
            "light_samples": LIGHT_SAMPLES,
        }
        (out / "job.json").write_text(json.dumps(job), encoding="utf-8")
        _run(program, out / "job.json", (*FILES, "scene.glb"))
        maps = load_maps(out)  # refuse what the next phases could not read
        (folder / "maps").mkdir(exist_ok=True)
        for name in FILES:
            (out / name).replace(folder / "maps" / name)
        (out / "scene.glb").replace(folder / "scene.glb")
    return maps


def render_to_paint(model: Path, folder: Path, scene_size: tuple[int, int]) -> None:
    """The pictures that the painter works over, in `folder`; old ones stay if it fails."""
    program = find_blender()
    if not model.is_file():
        raise GuidedError(f"{model} not found: the 3D model of the scene, a script for Blender")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".paint-") as made:
        out = Path(made)
        job = {
            "to_paint": True,
            "model": str(model.resolve()),
            "out": str(out.resolve()),
            "size": [EDGES * n for n in scene_size],
            "samples": PAINT_SAMPLES,
        }
        (out / "job.json").write_text(json.dumps(job), encoding="utf-8")
        _run(program, out / "job.json", TO_PAINT)
        for name in TO_PAINT:
            (out / name).replace(folder / name)


def _run(program: Path, job: Path, makes: tuple[str, ...]) -> None:
    command = [str(program)]
    if not program.name.lower().startswith("python"):
        command += ["--background", "--factory-startup", "--python-exit-code", "1", "--python"]
    command.append(str(DRIVER))
    if len(command) > 2:
        command.append("--")
    done = subprocess.run(
        [*command, str(job)], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    made = all((job.parent / name).is_file() for name in makes)
    if done.returncode or not made:
        said = "\n".join((done.stdout + done.stderr).strip().splitlines()[-LINES:])
        raise GuidedError(f"Blender stopped (exit {done.returncode}) on this model:\n{said}")


def compare(new: Maps, old: Maps) -> dict[str, Any]:
    """What moved from one set of maps to another, by the names of the objects."""
    if new["object"].shape != old["object"].shape:
        raise GuidedError("the maps to compare have different sizes")
    names = sorted({t.name for m in (new, old) for t in m.things.values()})
    number = {name: i for i, name in enumerate(names, 1)}

    def named(maps: Maps) -> Any:
        table = np.zeros(65536, np.int64)
        for i, thing in maps.things.items():
            table[i] = number[thing.name]
        return table[maps["object"]]

    ours, theirs = ({t.name for t in m.things.values()} for m in (new, old))
    return {
        "objects": len(ours),
        "added": sorted(ours - theirs),
        "removed": sorted(theirs - ours),
        "object_pixels_changed_pct": round(100 * float((named(new) != named(old)).mean()), 3),
    }


def between(a: Maps, b: Maps) -> dict[str, Any]:
    """Two renders of one model. Light is a sum over threads, so its last digits may move."""
    sharp = [
        name for name in a.arrays if not name.startswith((LIGHT_MAP, AIR)) and name != "distance"
    ]
    identical = (
        a.things == b.things
        and a.lights == b.lights
        and a.arrays.keys() == b.arrays.keys()
        and all(np.array_equal(a[name], b[name]) for name in sharp)
        and bool(np.allclose(a["distance"], b["distance"], rtol=0, atol=1e-5))
        # a sample at the edge of a shadow may fall on either side of it
        and all(np.abs(a[n] - b[n]).mean() < 0.01 for n in a.arrays if n.startswith(AIR))
    )
    lights = [name for name in a.arrays.keys() & b.arrays.keys() if name.startswith(LIGHT_MAP)]
    apart = [float(np.abs(a[n].astype(float) - b[n].astype(float)).max()) for n in lights]
    return {"two_renders_identical": identical, "light_moves_at_most": round(max(apart), 4)}
