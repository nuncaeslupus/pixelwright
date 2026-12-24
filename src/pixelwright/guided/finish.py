"""Phase 5: small props as icons, light by groups, and a palette that keeps rare colours."""

from __future__ import annotations

import json
import re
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
from pixelwright.core.palette import Color, Palette
from pixelwright.core.quantize import discover_palette
from pixelwright.core.ramps import ramps_in_use
from pixelwright.guided import GuidedError
from pixelwright.guided.blend import Paint, ground_of, paint_from, painted_patch, to_lab, to_rgb
from pixelwright.guided.icons import draw_icons
from pixelwright.guided.maps import AIR, Maps, SceneLight
from pixelwright.guided.raster import GLOWING, Floats, Ints, Mask, Raster, luma
from pixelwright.io.palette_io import write_palette

TINT = 0.215  # share of a lamp's own colour that its light leaves on what it touches
ALIKE = 3.0  # CIELAB: two colours that nobody tells apart in a scene
MOST = 0.6  # share of the steps of a ramp that a scene must nearly have to take it
STEPS = 8  # of a ramp in the library
ENOUGH = 150  # px of a material to learn its ramp
SIGNED = {"brightness": 50.0, "contrast": 1.0, "warmth": 50.0}  # may be below 0, up to this
MIDDLE = 38.0  # lightness that contrast leaves alone: these scenes are dark
BEAM, DAMP = 0.84, 0.41  # how bright mist is in a beam, and haze, of the sun's own colour
BEAM_FULL = 1.7  # metres of lit air that make a beam as thick as it gets
BEAM_STEPS, HAZE_STEPS = 7, 6  # flat bands, as a painter of few colours lays them
GREY = "9aa4b4"  # haze where there is no sun or moon
IN_PATCH = 0.25  # share of that tint where the painter already laid sun or moon


@dataclass(frozen=True)
class GroupLight:
    weight: float = 1.0
    tint: float = 1.0  # 0: it lights without colouring
    mist: float = 0.0  # 0-1: how much the beam of a sun or moon shows in the air


@dataclass(frozen=True)
class FinishSettings:
    """Phase 5, `[guided.finish]`. The defaults are the look approved on the first scene."""

    dark: float = 0.017  # light under which the picture is almost gone...
    bright: float = 0.25  # ...and over which it is as light as it gets
    floor: float = 0.42  # how much of the painting is left in the dark
    gain: float = 1.12  # how much lighter than painted beside a lamp
    tint: float = 0.4  # how much light and darkness change the colours
    props: float = 0.33  # what the player looks for is never darker than this (0-1)
    patch: float = 1  # how strong the sun or moon that the painter laid on the ground stays
    brightness: float = 0  # steps of lightness (0-100) more or less, in the finished picture
    contrast: float = 0  # -1 to 1: 0.1 is 10 % more
    saturation: float = 1
    warmth: float = 0  # above 0 warmer, below 0 cooler
    haze: float = 0  # 0-1: damp air over what is far
    colours: int = 256
    paint: Paint = field(default_factory=Paint)  # from which painting, when there are several
    lights: Mapping[str, GroupLight] = field(default_factory=dict)  # by light group
    hide: tuple[str, ...] = ()  # groups of icons to paint out
    shared: tuple[str, ...] = ()  # rrggbb: first in the palette of every scene of the style
    ramps: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # by material, dark to light
    optional: tuple[str, ...] = ()  # groups that a style speaks of: this scene may lack them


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
    others = {"lights", "hide", "colours", "shared", "ramps", "optional", "paint"}
    plain = {f.name for f in fields(FinishSettings)} - others
    may_lack = raw.get("optional", ())
    may_lack = set(may_lack) if isinstance(may_lack, list | tuple) else set()
    for key, value in raw.items():
        where = f"[guided.finish] {key}"
        if key == "lights":
            if not isinstance(value, Mapping):
                raise GuidedError(f"{where} must be a table of light groups")
            values[key] = {
                name: _light(name, table, groups)
                for name, table in value.items()
                if name in groups or name not in may_lack
            }
        elif key in ("hide", "optional"):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise GuidedError(f"{where} must be a list of groups")
            values[key] = tuple(value)
        elif key == "paint":
            values[key] = paint_from(value)
        elif key == "haze":
            values[key] = _share(value, where)
        elif key in SIGNED:
            values[key] = _number(value, where, SIGNED[key])
        elif key == "shared":
            values[key] = _colours(value, where)
        elif key == "ramps":
            if not isinstance(value, Mapping):
                raise GuidedError(f"{where} must be a table of materials")
            values[key] = {name: _colours(some, f"{where}.{name}") for name, some in value.items()}
        elif key == "colours":
            if isinstance(value, bool) or not isinstance(value, int) or not 2 <= value <= 256:
                raise GuidedError(f"{where} must be a whole number from 2 to 256, got {value!r}")
            values[key] = value
        elif key in plain:
            values[key] = _number(value, where)
        else:
            known = ", ".join(sorted(plain | others))
            raise GuidedError(f"[guided.finish] has no setting {key!r} ({known})")
    settings = replace(FinishSettings(), **values)  # type: ignore[arg-type]
    if not 0 < settings.dark < settings.bright:
        raise GuidedError("[guided.finish] dark must be above 0 and below bright")
    if len(set(settings.shared)) >= settings.colours:
        raise GuidedError(f"[guided.finish] {len(settings.shared)} shared colours leave none free")
    return settings


def _colours(value: object, where: str) -> tuple[str, ...]:
    good = isinstance(value, list) and all(
        isinstance(v, str) and re.fullmatch("[0-9a-fA-F]{6}", v) for v in value
    )
    if not good or not isinstance(value, list):
        raise GuidedError(f"{where} must be a list of colours like 7a4c2b, got {value!r}")
    return tuple(v.lower() for v in value)


def _light(name: str, table: object, groups: set[str]) -> GroupLight:
    where = f"[guided.finish.lights.{name}]"
    if name not in groups:
        raise GuidedError(f"{where}: the scene has no such light ({', '.join(sorted(groups))})")
    if not isinstance(table, Mapping) or set(table) - {"weight", "tint", "mist"}:
        raise GuidedError(f"{where} takes weight, tint and mist")
    return GroupLight(
        **{
            key: (_share if key == "mist" else _number)(value, f"{where} {key}")
            for key, value in table.items()
        }
    )


def _share(value: object, where: str) -> float:
    if (number := _number(value, where)) > 1:
        raise GuidedError(f"{where} must be from 0 to 1, got {value!r}")
    return number


def _number(value: object, where: str, either: float = 0) -> float:
    """0 or more; or, with `either`, up to that far on both sides of 0."""
    if either:
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not abs(value) <= either
        ):
            raise GuidedError(f"{where} must be from {-either:g} to {either:g}, got {value!r}")
        return float(value)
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
    still = in_colours(lit, settings)
    return Finish(still, lit, below, ramps_in_use(still), settings)


def finish_light(
    maps: Maps, painting: Image.Image, picture: Floats, settings: FinishSettings
) -> Floats:
    """The picture with its icons and in its light, in as many colours as that takes."""
    groups = {t.group for t in maps.things.values() if t.icon}
    if unknown := set(settings.hide) - groups - set(settings.optional):
        raise GuidedError(f"[guided.finish] hide: no icon in group {', '.join(sorted(unknown))}")
    raster = Raster.build(maps, painting)
    out = picture.astype(float).copy()
    draw_icons(raster, out, [name for name in settings.hide if name in groups])
    return Relight(raster, settings).on(out)


# --- light ------------------------------------------------------------------------------


class Relight:
    """How much light each pixel gets from each group, and the picture seen in it."""

    def __init__(self, raster: Raster, settings: FinishSettings) -> None:
        self.raster, self.settings = raster, settings
        owner = raster.most(raster.ids)
        # open sky (no object) stays as painted too
        self.glow: Mask = np.isin(owner, raster.role(*GLOWING)) | (owner == 0)
        self.flat: Mask = ground_of(raster)
        self.props: Mask = np.isin(owner, raster.select(lambda t: t.role == "prop" or bool(t.icon)))
        lamps = {lamp.group: lamp for lamp in reversed(raster.maps.lights)}
        self.suns = [lamp_colour(lamp) for lamp in lamps.values() if lamp.kind == "sun"]
        self.strengths: dict[str, Floats] = {}
        self.total = np.full(raster.shape, 1e-4)
        self.tint = np.zeros((*raster.shape, 2))  # what each lamp adds to Lab a and b
        for group, names in raster.maps.light_groups().items():
            chosen = settings.lights.get(group, GroupLight())
            strength = self.strengths[group] = chosen.weight * light_at_scene_size(
                raster.maps, names[0]
            )
            self.total += strength
            self.tint += strength[..., None] * lamp_colour(lamps[group]) * chosen.tint
        self.tint /= self.total[..., None]
        for group, light in settings.lights.items():
            if light.mist and group in self.strengths and f"{AIR}{group}" not in raster.maps.arrays:
                raise GuidedError(
                    f"[guided.finish.lights.{group}] mist: the maps have no beam of it. It takes a "
                    "lamp of type SUN in the model, and `pw scene maps` run by this version of pw"
                )
        self.beams = {
            group: (beam_steps(raster.maps, group), rgb_of(lamps[group].colour) * BEAM)
            for group in self.strengths
            if f"{AIR}{group}" in raster.maps.arrays
        }
        sun = next((lamp.colour for lamp in lamps.values() if lamp.kind == "sun"), GREY)
        self.damp = rgb_of(sun) * DAMP
        self.far = haze_steps(raster.maps) if settings.haze else np.zeros(raster.shape)

    def on(self, picture: Floats) -> Floats:
        """Lighter or darker along what was painted; its colours move little."""
        s = self.settings
        lab = to_lab(picture)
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
        return self._in_air(to_rgb(self._graded(lab, patch)))

    def _in_air(self, picture: Floats) -> Floats:
        """Haze over what is far, then the beams, which only add light."""
        if self.settings.haze:
            warm = np.clip((picture[..., 0] - picture[..., 2]) / 90, 0, 1)
            veil = self.settings.haze * self.far / HAZE_STEPS * (1 - 0.75 * warm)  # fire cuts it
            picture = picture + (self.damp - picture) * veil[..., None]
        for group, (steps, colour) in self.beams.items():
            if mist := self.settings.lights.get(group, GroupLight()).mist:
                veil = mist * steps[..., None] / BEAM_STEPS * colour / 255
                picture = 255 - (255 - picture) * (1 - veil)
        return picture

    def _graded(self, lab: Floats, patch: Floats) -> Floats:
        """What a person set by eye, over the light."""
        s = self.settings
        light, more = lab[..., 0], s.patch - 1
        if more < 0:
            light = light * (1 + 0.4 * more * patch)
            lab[..., 2] -= 14 * more * patch
        elif more > 0:
            light = np.where(patch > 0, np.minimum(97, light + 6 * more * patch), light)
        if s.contrast or s.brightness:
            light = (light - MIDDLE) * (1 + s.contrast) + MIDDLE
            light = light + s.brightness * np.clip(light / 25, 0, 1)
        lab[..., 0] = np.clip(light, 0, 100)
        lab[..., 1:] *= s.saturation
        lab[..., 1:] += (
            np.array([0.35, 1]) * (s.warmth * np.minimum(1, lab[..., 0] / 30))[..., None]
        )
        return lab

    def level(self, picture: Floats) -> tuple[Floats, Floats]:
        """From 0 (dark) to 1 (beside a lamp), and where the painter already laid sun or moon."""
        s = self.settings
        t = _smooth(np.log(self.total / s.dark) / np.log(s.bright / s.dark))
        t = np.maximum(t, np.where(self.props, s.props, 0))
        patch = (
            painted_patch(to_lab(picture), self.flat) if self.suns else np.zeros(self.raster.shape)
        )
        return np.maximum(t, 0.85 * patch), patch


def light_at_scene_size(maps: Maps, name: str) -> Floats:
    """How light a group makes each pixel of the scene."""
    m, (w, h) = maps.multiple(name), maps.scene_size
    light = nd.gaussian_filter(luma(maps[name].astype(float)), 0.4 * m)
    out: Floats = light.reshape(h, m, w, m).mean((1, 3))
    return out


def beam_steps(maps: Maps, group: str) -> Floats:
    """How thick the beam of a sun or moon is before each pixel, from 0 to `BEAM_STEPS`."""
    name, (w, h) = f"{AIR}{group}", maps.scene_size
    m = maps.multiple(name)
    air = nd.gaussian_filter(maps[name].astype(float).reshape(h, m, w, m).mean((1, 3)), 0.8)
    out: Floats = np.rint(np.minimum(air / BEAM_FULL, 1) ** 0.8 * BEAM_STEPS)
    return out


def haze_steps(maps: Maps) -> Floats:
    """From 0 (near) to `HAZE_STEPS`: more where it is far, and low, where damp air stays."""
    m, h = maps.multiple("distance"), maps.scene_size[1]
    far = maps["distance"][m // 2 :: m, m // 2 :: m].astype(float)
    if not far.any():
        return far
    near, end = np.quantile(far[far > 0], (0.05, 0.95))
    t = np.where(far > 0, np.clip((far - near) / max(end - near, 1e-6), 0, 1), 1)
    out: Floats = np.rint(t * (0.55 + 0.45 * np.arange(h)[:, None] / h) * HAZE_STEPS)
    return out


def rgb_of(colour: str) -> Floats:
    return np.array([int(colour[c : c + 2], 16) for c in (0, 2, 4)], float)


def lamp_colour(lamp: SceneLight) -> Floats:
    rgb = np.array([[[int(lamp.colour[c : c + 2], 16) / 255 for c in (0, 2, 4)]]], np.float32)
    out: Floats = TINT * cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[0, 0, 1:].astype(float)
    return out


def _smooth(t: Floats) -> Floats:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


# --- colours ----------------------------------------------------------------------------


def in_colours(picture: Floats, settings: FinishSettings) -> IndexedImage:
    """The colours that every scene has come first, then those of this one. Where a colour is
    nearly that of a ramp in the library, the ramp's is taken, so that oak is one oak."""
    rgb = np.clip(picture.round(), 0, 255).astype(np.uint8)
    opaque = np.full(rgb.shape[:2], 255, np.uint8)
    shared = list(dict.fromkeys(settings.shared))
    pixels = RGBImage(np.dstack([rgb, opaque]))
    own = _found(pixels, settings.colours - len(shared), np.array([_rgb(c) for c in shared]))
    taken = np.zeros(len(own), bool)
    for ramp in settings.ramps.values():
        steps = np.array([_rgb(c) for c in ramp], np.uint8).reshape(-1, 3)
        own, taken = _with_ramp(own, taken, steps)
    every = dict.fromkeys([*map(_rgb, shared), *map(tuple, own.tolist())])
    palette = Palette([Color(*c) for c in every])
    lab = srgb8_to_cielab(rgb)
    away = np.stack([((lab - c) ** 2).sum(-1) for c in srgb8_to_cielab(palette.rgb_array())], -1)
    return IndexedImage(away.argmin(-1).astype(np.uint16), palette)


def _found(picture: RGBImage, free: int, shared: npt.NDArray[Any]) -> npt.NDArray[np.uint8]:
    """`free` colours of the picture that are not among the shared ones."""
    out, ask = np.zeros((0, 3), np.uint8), free
    for _ in range(5):  # a colour that is shared already leaves its place to another
        got = discover_palette(picture, ask, method="rare").rgb_array().astype(np.uint8)
        new = got
        if len(shared):
            new = got[(got[:, None].astype(int) != shared[None]).any(-1).all(-1)]
        if len(new) > free:
            break
        out = new if len(new) >= len(out) else out
        if len(out) == free or len(got) < ask or ask == 256:
            break
        ask = min(256, ask + free - len(new))
    return out


def _with_ramp(
    own: npt.NDArray[np.uint8], taken: Mask, ramp: npt.NDArray[np.uint8]
) -> tuple[npt.NDArray[np.uint8], Mask]:
    """Take a ramp whose steps are nearly all here already, each in place of its nearest.

    A colour of the scene stands for one step of one ramp: the next ones do not move it.
    """
    if not len(ramp) or taken.all():
        return own, taken
    lab, wanted = srgb8_to_cielab(own), srgb8_to_cielab(ramp)
    away = np.sqrt(((lab[:, None] - wanted[None]) ** 2).sum(-1))
    if (away.min(0) <= ALIKE).mean() < MOST:
        return own, taken
    away[taken] = np.inf
    # a step that an earlier ramp has already, to the last digit, needs no other colour
    there = (own[:, None] == ramp[None]).all(-1).any(0)
    out, used = own.copy(), taken.copy()
    for step in np.flatnonzero(~there):
        nearest = int(away[:, step].argmin())
        if away[nearest, step] <= ALIKE:
            out[nearest], used[nearest] = ramp[step], True
            away[nearest] = np.inf
    return out, used | (out[:, None] == ramp[None]).all(-1).any(1)


def _rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[:2], 16), int(colour[2:4], 16), int(colour[4:], 16)


def indexed(picture: npt.NDArray[np.uint8]) -> IndexedImage:
    colours, index = np.unique(picture.reshape(-1, 3), axis=0, return_inverse=True)
    palette = Palette([Color(*c) for c in colours.tolist()])
    return IndexedImage(index.reshape(picture.shape[:2]).astype(np.uint16), palette)


def ramps_by_material(still: IndexedImage, owner: Ints, maps: Maps) -> dict[str, list[str]]:
    """The colours each material has in a finished scene, dark to light, for the library."""
    out = {}
    lab = srgb8_to_cielab(still.palette.rgb_array().astype(np.uint8))
    materials = {t.id: t.material for t in maps.things.values() if t.role not in GLOWING}
    for name in sorted(set(materials.values()) - {""}):
        mine = np.isin(owner, [i for i, m in materials.items() if m == name])
        if mine.sum() < ENOUGH:
            continue
        pixels = still.indices[mine]
        pixels = pixels[np.argsort(lab[pixels, 0], kind="stable")]
        steps = [_middle(part, lab) for part in np.array_split(pixels, STEPS)]
        out[name] = [still.palette.colors[i].hex for i in dict.fromkeys(steps)]
    return out


def _middle(pixels: npt.NDArray[Any], lab: Floats) -> int:
    """The colour that stands best for some pixels: not a stray one."""
    away = np.linalg.norm(lab[pixels] - np.median(lab[pixels], axis=0), axis=1)
    return int(pixels[away.argmin()])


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
