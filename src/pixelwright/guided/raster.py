"""What the 3D says about every pixel of the scene, next to what the painting shows there."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np
import numpy.typing as npt
from PIL import Image

from pixelwright.guided.maps import Maps, MapsError, Thing

Floats = npt.NDArray[np.float64]
Ints = npt.NDArray[np.int64]
Mask = npt.NDArray[np.bool_]
LUMA = np.array([0.3, 0.59, 0.11])
NEAR4 = ((0, 1), (0, -1), (1, 0), (-1, 0))
GLOWING = {"flame", "candle", "glass"}  # roles that give light of their own


def luma(rgb: npt.NDArray[Any]) -> Floats:
    out: Floats = rgb @ LUMA
    return out


def shift(a: npt.NDArray[Any], dy: int, dx: int) -> npt.NDArray[Any]:
    """The value of the neighbour at (dy, dx) of every pixel."""
    return np.roll(a, (-dy, -dx), (0, 1))


@dataclass(frozen=True)
class Raster:
    """`k` samples per pixel along each side; arrays in samples unless they say otherwise."""

    maps: Maps
    k: int
    paint: Floats

    @classmethod
    def build(cls, maps: Maps, painting: Image.Image) -> Raster:
        k = maps.multiple("object")
        for name in ("distance", "normal"):
            if maps.multiple(name) != k:
                raise MapsError(f"maps.npz: {name} and object must have the same size")
        if k % 2:
            raise MapsError(f"maps.npz: object must be an even multiple of the scene, got {k}")
        if maps.camera.tilt:
            raise MapsError(
                f"objects.json: camera.tilt is {maps.camera.tilt:g}, but only level cameras (0) "
                "are supported so far"
            )
        w, h = maps.scene_size
        if abs(painting.width * h / (painting.height * w) - 1) > 0.02:
            raise MapsError(
                f"the painting is {painting.width}x{painting.height}, another shape than "
                f"the scene ({w}x{h})"
            )
        size = (w * k, h * k)
        paint = np.asarray(painting.convert("RGB").resize(size, Image.Resampling.LANCZOS), float)
        return cls(maps, k, paint)

    @property
    def shape(self) -> tuple[int, int]:
        """Rows and columns of the scene."""
        return self.maps.scene_size[1], self.maps.scene_size[0]

    @cached_property
    def ids(self) -> Ints:
        return self.maps["object"].astype(np.int64)

    @cached_property
    def inverse(self) -> Floats:
        """1 / distance, 0 where there is nothing: larger is nearer."""
        d = self.maps["distance"].astype(float)
        out: Floats = np.where(d > 0, 1 / np.maximum(d, 1e-9), 0)
        return out

    @cached_property
    def light(self) -> Floats:
        """How light the painting is."""
        return luma(self.paint)

    def cells(self, a: npt.NDArray[Any]) -> npt.NDArray[Any]:
        """Samples grouped by pixel: rows, columns, k * k, then the channels if there are any."""
        (h, w), k = self.shape, self.k
        rest = a.shape[2:]
        return a.reshape(h, k, w, k, *rest).swapaxes(1, 2).reshape(h, w, k * k, *rest)

    def share(self, mask: npt.NDArray[Any]) -> Floats:
        """How much of each pixel the mask covers."""
        out: Floats = self.cells(mask).mean(2)
        return out

    def most(self, a: Ints) -> Ints:
        """The value that covers most of each pixel (the smallest one if two tie)."""
        cells = np.sort(self.cells(a), axis=2)
        first = np.ones(cells.shape, bool)
        first[..., 1:] = cells[..., 1:] != cells[..., :-1]
        index = np.arange(cells.shape[2])
        length = index - np.maximum.accumulate(np.where(first, index, 0), axis=2) + 1
        out: Ints = np.take_along_axis(cells, length.argmax(2)[..., None], 2)[..., 0]
        return out

    def select(self, rule: Callable[[Thing], bool]) -> list[int]:
        return [i for i, thing in sorted(self.maps.things.items()) if rule(thing)]

    def role(self, *roles: str) -> list[int]:
        return self.select(lambda t: t.role in roles)

    def project(self, point: Iterable[float]) -> Floats:
        """Column and row of a point given in metres."""
        x, y, z = point
        cam = self.maps.camera
        ex, ey, ez = cam.eye
        depth = y - ey
        w = self.maps.scene_size[0]
        return np.array(
            [w / 2 + cam.focal_px * (x - ex) / depth, cam.horizon - cam.focal_px * (z - ez) / depth]
        )
