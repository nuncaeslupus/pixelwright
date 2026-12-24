"""The light desk: a page with sliders over a scene, and the look that comes back from it."""

from __future__ import annotations

import base64
import io
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from pixelwright.guided import GuidedError
from pixelwright.guided.blend import MAIN, MATERIAL, check_paint, kind, open_painting, others
from pixelwright.guided.finish import (
    BEAM,
    BEAM_STEPS,
    HAZE_STEPS,
    MIDDLE,
    FinishSettings,
    GroupLight,
    Relight,
    haze_steps,
    lamp_colour,
    light_at_scene_size,
    rgb_of,
    settings_from,
)
from pixelwright.guided.icons import draw_icons
from pixelwright.guided.maps import Maps
from pixelwright.guided.pixels import load_plan
from pixelwright.guided.raster import Raster

PAGE = "desk.html"
FAINT = 1e-5  # light that counts as none, in the picture that holds the lights
SLIDERS = ("dark", "bright", "floor", "gain", "patch", "haze",
           "brightness", "contrast", "saturation", "warmth")  # fmt: skip


def look_of(settings: FinishSettings, groups: list[str]) -> dict[str, Any]:
    """What the page may change, as it would be in `[guided.finish]`."""
    lights = {name: settings.lights.get(name, GroupLight()) for name in groups}
    paint = settings.paint
    return {
        "lights": {name: asdict(light) for name, light in lights.items()},
        **{name: getattr(settings, name) for name in SLIDERS},
        "paint": {
            "base": paint.base, "with": paint.second, "amount": paint.amount,
            "parts": dict(paint.parts), "ground": paint.ground,
        },
    }  # fmt: skip


def check_look(text: str, maps: Maps, folder: Path) -> dict[str, Any]:
    """A look from the page. Refuses what `[guided.finish]` would refuse."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise GuidedError(f"the look is not JSON ({exc})") from exc
    if not isinstance(raw, dict):
        raise GuidedError("the look must be a table of settings, as the desk copies it")
    if unknown := set(raw) - {"lights", "paint", *SLIDERS}:
        raise GuidedError(f"a look has no {', '.join(sorted(unknown))}")
    check_paint(maps, settings_from(raw, set(maps.light_groups())).paint, [MAIN, *others(folder)])
    return raw


def page(
    folder: Path, maps: Maps, painting: Image.Image, scene: FinishSettings, now: FinishSettings
) -> str:
    """One file with nothing beside it. `scene`: the settings of the scene without its look."""
    names, w, h = [MAIN, *others(folder)], *maps.scene_size
    check_paint(maps, now.paint, names)
    paintings = {name: open_painting(path) for name, path in others(folder).items()}
    paintings[MAIN] = painting
    pictures = {}
    raster = Raster.build(maps, painting)
    for name in names:
        plan = folder / "plan" if name == MAIN else folder / "plan" / name
        picture, _ = load_plan(plan, maps.scene_size)
        groups = {t.group for t in maps.things.values() if t.icon}
        draw_icons(
            Raster.build(maps, paintings[name]), picture, [g for g in now.hide if g in groups]
        )
        pictures[name] = np.clip(picture, 0, 255).round().astype(np.uint8)
    light, groups_of = Relight(raster, scene), maps.light_groups()
    lamps = {lamp.group: lamp for lamp in reversed(maps.lights)}
    raw = np.stack([light_at_scene_size(maps, some[0]) for some in groups_of.values()])
    top = max(float(raw.max()), 2 * FAINT)
    coded = np.log(np.maximum(raw, FAINT) / FAINT) / np.log(top / FAINT) * 65535
    kinds, materials, parts = _parts(raster)
    flags = light.glow * 1 + light.flat * 2 + light.props * 4
    data = {
        "size": [w, h],
        "lamps": [
            {"name": g, "tint": lamp_colour(lamps[g]).tolist(), "colour": lamps[g].colour,
             "sun": lamps[g].kind == "sun",
             "beam": _steps(light.beams[g][0]) if g in light.beams else None,
             "mist": (rgb_of(lamps[g].colour) * BEAM).tolist()}
            for g in groups_of
        ],
        "light": base64.b64encode(coded.round().astype("<u2").tobytes()).decode(),
        "range": [FAINT, top],
        "haze": {"steps": _steps(haze_steps(maps)), "colour": light.damp.tolist(),
                 "of": HAZE_STEPS, "beam": BEAM_STEPS},
        "paintings": {name: _png(picture) for name, picture in pictures.items()},
        "kinds": kinds,
        "materials": materials,
        "parts": _png(np.dstack([parts, flags]).astype(np.uint8)),
        "fixed": {"tint": scene.tint, "props": scene.props, "middle": MIDDLE},
        "scene": look_of(scene, list(groups_of)),
        "now": look_of(now, list(groups_of)),
        "material": MATERIAL,
        "main": MAIN,
    }  # fmt: skip
    template = Path(__file__).with_name(PAGE).read_text(encoding="utf-8")
    text = json.dumps(data).replace("<", "\\u003c")
    return template.replace("@@TITLE@@", folder.name).replace("@@DATA@@", text)


def _parts(raster: Raster) -> tuple[list[str], list[str], Any]:
    """For each pixel the kind of thing and the material, as places in two lists plus one."""
    owner, things = raster.most(raster.ids), raster.maps.things
    out = np.zeros((*owner.shape, 2), np.uint8)
    lists: list[list[str]] = [[], []]
    seen, count = np.unique(owner, return_counts=True)
    for i in seen[np.argsort(-count)]:
        if i not in things:
            continue
        for layer, name in enumerate((kind(things[i]), things[i].material)):
            if name not in lists[layer] and len(lists[layer]) < 255:
                lists[layer].append(name)
            if name in lists[layer]:
                out[owner == i, layer] = lists[layer].index(name) + 1
    return lists[0], lists[1], out


def _steps(some: Any) -> str:
    return base64.b64encode(some.astype(np.uint8).tobytes()).decode()


def _png(picture: Any) -> str:
    out = io.BytesIO()
    Image.fromarray(picture).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()
