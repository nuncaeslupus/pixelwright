"""Scenes guided by a 3D model: maps in, pixel plan, finish and export (`status/m8/spec.md`)."""

from __future__ import annotations

from importlib import import_module

EXTRA = {"scipy": "scipy", "cv2": "opencv-python-headless"}


class GuidedError(ValueError):
    """Something in a guided scene is missing or wrong; the message says what and where."""


def require_extra() -> None:
    """Refuse with the install command when the libraries of `[scene3d]` are not there."""
    missing = []
    for module, package in EXTRA.items():
        try:
            import_module(module)
        except ImportError:
            missing.append(package)
    if missing:
        raise GuidedError(
            f"guided scenes need {' and '.join(missing)}: pip install 'pixelwright[scene3d]'"
        )
