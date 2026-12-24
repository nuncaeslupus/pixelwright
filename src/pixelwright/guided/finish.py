"""Phase 5: small props as icons, light by groups, and a palette that keeps rare colours."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt
from PIL import Image
from scipy import ndimage as nd

from pixelwright.core.color import srgb8_to_cielab
from pixelwright.core.image import IndexedImage, RGBImage
from pixelwright.core.palette import Palette
from pixelwright.core.quantize import discover_palette
from pixelwright.core.ramps import ramps_in_use
from pixelwright.guided import GuidedError
from pixelwright.guided.icons import draw_icons
from pixelwright.guided.maps import Maps, SceneLight
from pixelwright.guided.raster import GLOWING, Floats, Mask, Raster, luma
from pixelwright.io.palette_io import write_palette

TINT = 0.215  # share of a lamp's own colour that its light leaves on what it touches
IN_PATCH = 0.25  # share of that tint where the painter already laid sun or moon


@dataclass(frozen=True)
class GroupLight:
    weight: float = 1.0
    tint: float = 1.0  # 0: it lights without colouring


@dataclass(frozen=True)
class FinishSettings:
    """Phase 5, `[guided.finish]`. The defaults are the look approved on the first scene."""

    dark: float = 0.017  # light under which the picture is almost gone...
    bright: float = 0.25  # ...and over which it is as light as it gets
    floor: float = 0.42  # how much of the painting is left in the dark
    gain: float = 1.12  # how much lighter than painted beside a lamp
    tint: float = 0.4  # how much light and darkness change the colours
    props: float = 0.33  # what the player looks for is never darker than this (0-1)
    colours: int = 256
    lights: Mapping[str, GroupLight] = field(default_factory=dict)  # by light group
    hide: tuple[str, ...] = ()  # groups of icons to paint out


@dataclass
class Finish:
    still: IndexedImage
    picture: Floats  # lit, before its colours were reduced
    background: Floats  # lit, before the small candles, for the animation
    ramps: list[tuple[int, ...]]  # palette numbers, dark to light
    settings: FinishSettings


def settings_from(raw: Mapping[str, object], groups: set[str]) -> FinishSettings:
    """`[guided.finish]` over the defaults; `groups` are the light groups of the scene."""
    values: dict[str, object] = {}
    plain = {f.name for f in fields(FinishSettings)} - {"lights", "hide", "colours"}
    for key, value in raw.items():
        where = f"[guided.finish] {key}"
        if key == "lights":
            if not isinstance(value, Mapping):
                raise GuidedError(f"{where} must be a table of light groups")
            values[key] = {name: _light(name, table, groups) for name, table in value.items()}
        elif key == "hide":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise GuidedError(f"{where} must be a list of groups")
            values[key] = tuple(value)
        elif key == "colours":
            if isinstance(value, bool) or not isinstance(value, int) or not 2 <= value <= 256:
                raise GuidedError(f"{where} must be a whole number from 2 to 256, got {value!r}")
            values[key] = value
        elif key in plain:
            values[key] = _number(value, where)
        else:
            known = ", ".join(sorted(plain | {"lights", "hide", "colours"}))
            raise GuidedError(f"[guided.finish] has no setting {key!r} ({known})")
    settings = replace(FinishSettings(), **values)  # type: ignore[arg-type]
    if not 0 < settings.dark < settings.bright:
        raise GuidedError("[guided.finish] dark must be above 0 and below bright")
    return settings


def _light(name: str, table: object, groups: set[str]) -> GroupLight:
    where = f"[guided.finish.lights.{name}]"
    if name not in groups:
        raise GuidedError(f"{where}: the scene has no such light ({', '.join(sorted(groups))})")
    if not isinstance(table, Mapping) or set(table) - {"weight", "tint"}:
        raise GuidedError(f"{where} takes weight and tint")
    return GroupLight(**{key: _number(value, f"{where} {key}") for key, value in table.items()})


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 1e6:
        raise GuidedError(f"{where} must be a number, 0 or more, got {value!r}")
    return float(value)


def finish(
    maps: Maps,
    painting: Image.Image,
    picture: Floats,
    background: Floats,
    settings: FinishSettings | None = None,
) -> Finish:
    """`picture` and `background` come from phase 4."""
    settings = settings or FinishSettings()
    lit, below = (finish_light(maps, painting, p, settings) for p in (picture, background))
    still = _in_colours(lit, settings.colours)
    return Finish(still, lit, below, ramps_in_use(still), settings)


def finish_light(
    maps: Maps, painting: Image.Image, picture: Floats, settings: FinishSettings
) -> Floats:
    """The picture with its icons and in its light, in as many colours as that takes."""
    groups = {t.group for t in maps.things.values() if t.icon}
    if unknown := set(settings.hide) - groups:
        raise GuidedError(f"[guided.finish] hide: no icon in group {', '.join(sorted(unknown))}")
    raster = Raster.build(maps, painting)
    out = picture.astype(float).copy()
    draw_icons(raster, out, list(settings.hide))
    return Relight(raster, settings).on(out)


# --- light ------------------------------------------------------------------------------


class Relight:
    """How much light each pixel gets from each group, and the picture seen in it."""

    def __init__(self, raster: Raster, settings: FinishSettings) -> None:
        self.raster, self.settings = raster, settings
        owner = raster.most(raster.ids)
        # open sky (no object) stays as painted too
        self.glow: Mask = np.isin(owner, raster.role(*GLOWING)) | (owner == 0)
        self.flat: Mask = np.isin(owner, raster.role("paving", "board"))
        self.props: Mask = np.isin(owner, raster.select(lambda t: t.role == "prop" or bool(t.icon)))
        lamps = {lamp.group: lamp for lamp in reversed(raster.maps.lights)}
        self.suns = [_colour(lamp) for lamp in lamps.values() if lamp.kind == "sun"]
        self.strengths: dict[str, Floats] = {}
        self.total = np.full(raster.shape, 1e-4)
        self.tint = np.zeros((*raster.shape, 2))  # what each lamp adds to Lab a and b
        for group, names in raster.maps.light_groups().items():
            chosen = settings.lights.get(group, GroupLight())
            strength = self.strengths[group] = chosen.weight * light_at_scene_size(
                raster.maps, names[0]
            )
            self.total += strength
            self.tint += strength[..., None] * _colour(lamps[group]) * chosen.tint
        self.tint /= self.total[..., None]

    def on(self, picture: Floats) -> Floats:
        """Lighter or darker along what was painted; its colours move little."""
        s = self.settings
        lab = _lab(picture)
        t, patch = self.level(picture)
        gain = np.where(self.glow, 1, s.floor + (s.gain - s.floor) * t)
        light = np.minimum(lab[..., 0] * gain, 97)
        chroma = np.where(self.glow, 1, 1 - 0.35 * (1 - t) ** 2 + 0.08 * t)
        amount = np.where(self.glow, 0, 0.5 + 0.5 * t) * s.tint * np.minimum(1, light / 30)
        tint = self.tint * (1 - patch)[..., None]
        if self.suns:
            tint = tint + IN_PATCH * patch[..., None] * self.suns[0]
        lab[..., 0] = light
        lab[..., 1:] = lab[..., 1:] * chroma[..., None] + amount[..., None] * tint
        out: Floats = np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB) * 255, 0, 255).astype(float)
        return out

    def level(self, picture: Floats) -> tuple[Floats, Floats]:
        """From 0 (dark) to 1 (beside a lamp), and where the painter already laid sun or moon."""
        s = self.settings
        t = _smooth(np.log(self.total / s.dark) / np.log(s.bright / s.dark))
        t = np.maximum(t, np.where(self.props, s.props, 0))
        patch = self._painted_patch(_lab(picture))
        return np.maximum(t, 0.85 * patch), patch

    def _painted_patch(self, lab: npt.NDArray[Any]) -> Floats:
        """Sun or moon that the painter laid on the ground: it is already lit."""
        if not self.suns:
            return np.zeros(lab.shape[:2])
        cold = (lab[..., 2] < -8) & (lab[..., 0] > 50) & self.flat
        out: Floats = np.clip(1.6 * nd.gaussian_filter(cold.astype(float), 1.2), 0, 1)
        return out


def light_at_scene_size(maps: Maps, name: str) -> Floats:
    """How light a group makes each pixel of the scene."""
    m, (w, h) = maps.multiple(name), maps.scene_size
    light = nd.gaussian_filter(luma(maps[name].astype(float)), 0.4 * m)
    out: Floats = light.reshape(h, m, w, m).mean((1, 3))
    return out


def _colour(lamp: SceneLight) -> Floats:
    rgb = np.array([[[int(lamp.colour[c : c + 2], 16) / 255 for c in (0, 2, 4)]]], np.float32)
    out: Floats = TINT * cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[0, 0, 1:].astype(float)
    return out


def _lab(rgb: Floats) -> npt.NDArray[Any]:
    out = cv2.cvtColor((np.clip(rgb, 0, 255) / 255).astype(np.float32), cv2.COLOR_RGB2LAB)
    return np.asarray(out)


def _smooth(t: Floats) -> Floats:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


# --- colours ----------------------------------------------------------------------------


def _in_colours(picture: Floats, n: int) -> IndexedImage:
    rgb = np.clip(picture.round(), 0, 255).astype(np.uint8)
    opaque = np.full(rgb.shape[:2], 255, np.uint8)
    palette = discover_palette(RGBImage(np.dstack([rgb, opaque])), n, method="rare")
    lab = srgb8_to_cielab(rgb)
    away = np.stack([((lab - c) ** 2).sum(-1) for c in srgb8_to_cielab(palette.rgb_array())], -1)
    return IndexedImage(away.argmin(-1).astype(np.uint16), palette)


def settings_text(settings: FinishSettings) -> str:
    """To tell whether a finish was made with the settings of today."""
    return json.dumps(asdict(settings), sort_keys=True)


def save_finish(result: Finish, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    palette: Palette = result.still.palette
    paths = [folder / name for name in ("still.png", "palette.gpl", "ramps.json", "finish.npz")]
    Image.fromarray(palette.rgb_array()[result.still.indices]).save(paths[0])
    write_palette(paths[1], palette)
    paths[2].write_text(
        json.dumps({"palette": "palette.gpl", "ramps": [list(r) for r in result.ramps]}) + "\n",
        encoding="utf-8",
    )
    np.savez_compressed(
        paths[3],
        background=result.background.astype(np.float32),
        settings=np.array(settings_text(result.settings)),
    )
    return paths
