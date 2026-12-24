"""The whole flow of a guided scene: what is out of date, and one page to look at the result."""

from __future__ import annotations

import base64
import hashlib
import html
import io
import json
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from pixelwright import __version__
from pixelwright.guided import GuidedError

PHASES = ("maps", "pixels", "finish", "export")
RECORD = "build.json"
PAGE = "review.html"
PAINTING = 4  # the painting is shown this many times the size of the scene

_MAPS = ("maps/maps.npz", "maps/objects.json")
_PIXELS = (*_MAPS, "painting.png", "paintings/*")
_FINISH = (*_PIXELS, "plan/plan.npz", "plan/pixels.png", "plan/*/*.npz", "plan/*/pixels.png")
_READS = {  # files of the scene's folder
    "maps": (),  # all that is beside the model
    "pixels": _PIXELS,
    "finish": _FINISH,
    "export": (
        *_FINISH,
        "plan/plan.png",
        "scene.glb",
        "finish/still.png",
        "finish/finish.npz",
        "finish/palette.gpl",
        "finish/ramps.json",
    ),
}
_SETTINGS = {"maps": (), "pixels": ("pixels",), "finish": ("finish",),
             "export": ("finish", "preview")}  # fmt: skip
_WRITES = {
    "maps": (*_MAPS, "scene.glb"),
    "pixels": ("plan/*", "plan/*/*"),
    "finish": ("finish/*",),
    "export": ("export/*", "export/flames/*"),
}


def _matches(folder: Path, pattern: str) -> list[Path]:
    return list(folder.glob(pattern)) if "*" in pattern else [folder / pattern]


def _digests(folder: Path, patterns: tuple[str, ...]) -> dict[str, str]:
    files = {path for name in patterns for path in _matches(folder, name) if path.is_file()}
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(files)
    }


@dataclass
class Record:
    """`build.json`: what each phase read and wrote the last time it ran."""

    folder: Path
    settings: Mapping[str, Any]  # the [guided] table
    size: tuple[int, int]
    phases: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, folder: Path, settings: Mapping[str, Any], size: tuple[int, int]) -> Record:
        try:
            raw = json.loads((folder / RECORD).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}  # no record, or one nobody can read: everything counts as new
        known = raw if isinstance(raw, dict) else {}
        good = {
            name: known[name]
            for name in PHASES
            if isinstance(known.get(name), dict)
            and isinstance(known[name].get("wrote"), dict)
            and isinstance(known[name].get("warnings"), list)
        }
        return cls(folder, settings, size, good)

    def reads(self, phase: str) -> str:
        """One digest of all that decides what a phase writes."""
        what = {
            "pw": __version__,
            "size": self.size,
            "settings": {name: self.settings.get(name) for name in _SETTINGS[phase]},
            "files": _digests(self.folder, _READS[phase] or _beside_the_model(self.folder)),
        }
        text = json.dumps(what, sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()

    @contextmanager
    def running(self, phase: str) -> Iterator[Callable[[list[str], list[str]], None]]:
        """Around a phase, which says at the end what files it wrote and what it warned of.

        Until then the record says that it runs, so a phase that was cut short is not taken for
        finished. One that only refused its input leaves things as they were.
        """
        before, read = self.phases.get(phase), self.reads(phase)
        files = _digests(self.folder, _WRITES[phase])
        self.phases[phase] = {"read": "", "wrote": {}, "warnings": [], "running": True}
        self._save()
        done = False

        def finished(outputs: list[str], warnings: list[str]) -> None:
            nonlocal done
            self._note(phase, read, [Path(p) for p in outputs], warnings)
            done = True

        try:
            yield finished
        except BaseException:  # Ctrl+C too
            if not done and _digests(self.folder, _WRITES[phase]) == files:
                del self.phases[phase]
                if before is not None:
                    self.phases[phase] = before
                self._save()
            raise

    def adopt(self, phase: str) -> None:
        """Take files that nobody recorded as the result of a phase."""
        names = _digests(self.folder, _WRITES[phase])
        if phase not in self.phases and names:
            self._note(phase, self.reads(phase), [self.folder / name for name in names], [])

    def _note(self, phase: str, read: str, files: list[Path], warnings: list[str]) -> None:
        names = tuple(path.relative_to(self.folder).as_posix() for path in files)
        wrote = _digests(self.folder, names)
        self.phases[phase] = {"read": read, "wrote": wrote, "warnings": warnings}
        self._save()

    def _save(self) -> None:
        path = self.folder / RECORD
        if not self.folder.is_dir():
            return  # the phase itself says what is missing
        new = path.with_suffix(".tmp")
        new.write_text(json.dumps(self.phases, indent=1) + "\n", encoding="utf-8")
        new.replace(path)

    def due(self, phase: str) -> tuple[bool, list[str]]:
        """Whether a phase has to run, and what to tell the person.

        A file changed by hand is kept, and the later phases use it. It is never overwritten
        unasked: when its phase has to run again, this refuses.
        """
        last = self.phases.get(phase)
        maps_there = phase == "maps" and all((self.folder / name).is_file() for name in _MAPS)
        if maps_there and not any(self.folder.glob("*.py")):
            return False, []  # maps from another program
        if last is None:
            if maps_there:
                self.adopt(phase)
                return False, ["maps/ was there before the first build and is taken as it is; "
                               "--from maps renders it again"]  # fmt: skip
            if there := _digests(self.folder, _WRITES[phase]):
                raise GuidedError(
                    f"{', '.join(list(there)[:3])}: {RECORD} does not say who made this, so it may "
                    f"be work of yours. Save a copy, then --from {phase} writes over it"
                )
            return True, []
        if last.get("running"):
            return True, []
        wrote = last["wrote"]
        now = _digests(self.folder, tuple(wrote))
        edited = [name for name, digest in now.items() if digest != wrote[name]]
        if last.get("read") == self.reads(phase) and len(now) == len(wrote):
            return False, [f"{name} was changed by hand and is used as it is" for name in edited]
        if edited:
            raise GuidedError(
                f"{', '.join(edited)}: changed by hand, and {phase} has to run again. "
                f"Save a copy, then --from {phase} writes over it"
            )
        return True, []


def _beside_the_model(folder: Path) -> tuple[str, ...]:
    """What `model.py` may use: code, pictures and data in its folder, but not our own files."""
    ours = {
        "maps",
        "to-paint",
        "paintings",
        "look.json",
        "plan",
        "finish",
        "export",
        "__pycache__",
        RECORD,
        "review.json",
        "scene.glb",
    }
    names = [
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.suffix.lower() not in (".md", ".txt", ".html", ".tmp", ".pyc")
        and not path.name.startswith(("painting", "."))
        and path.relative_to(folder).parts[0] not in ours
    ]
    return tuple(names)


def _uri(data: bytes, kind: str) -> str:
    return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"


def _png(picture: Any) -> str:
    out = io.BytesIO()
    Image.fromarray(picture).save(out, "PNG")
    return _uri(out.getvalue(), "png")


def _pictures(folder: Path, numbers: Any, manifest: Mapping[str, Any]) -> dict[str, str]:
    from pixelwright.guided.export import NOTHING  # needs [scene3d]

    export = folder / "export"
    h, w = numbers.shape
    out = {
        "Still": _uri((folder / "finish/still.png").read_bytes(), "png"),
        "Moving": _uri((export / "preview.gif").read_bytes(), "gif"),
    }
    with Image.open(folder / "painting.png") as image:
        small = image.convert("RGB").resize((w * PAINTING, h * PAINTING), Image.Resampling.LANCZOS)
    jpeg = io.BytesIO()
    small.save(jpeg, "JPEG", quality=88)
    out["Painting"] = _uri(jpeg.getvalue(), "jpeg")
    out["Before light"] = _uri((folder / "plan/pixels.png").read_bytes(), "png")
    if (export / "plan.png").is_file():
        out["Pixel plan"] = _uri((export / "plan.png").read_bytes(), "png")
    colours = np.random.default_rng(3).integers(50, 230, (int(numbers.max()) + 1, 3), np.uint8)
    colours[0] = 0
    out["Objects"] = _png(colours[numbers])
    with Image.open(export / "distance.png") as image:
        far = np.array(image, float)
    far[far == NOTHING] = 0
    near = far[far > 0].min() if far.any() else 1
    out["Distance"] = _png(np.where(far > 0, 255 * near / np.maximum(far, 1), 0).astype(np.uint8))
    others = {"normal": "Direction", "floor": "Floor", "contact": "Corners"}
    masks = [mask["file"].removesuffix(".png") for v in manifest["lights"] for mask in v["masks"]]
    lights = {name: f"Light: {name.removeprefix('light_')}" for name in masks}
    for name, title in {**others, **lights}.items():
        path = export / f"{name}.png"
        if path.is_file():
            with Image.open(path) as image:
                shown = np.asarray(image.convert("RGB"))
            out[title] = _png(shown * 255 if 0 < shown.max() <= 1 else shown)
    return out


def _coherence(folder: Path) -> str:
    """The items of `review.json` as a table, whatever columns they have."""
    try:
        raw = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "<p>This scene has no coherence review yet.</p>"
    except (OSError, ValueError) as exc:
        return f"<p>review.json cannot be read: {html.escape(str(exc))}</p>"
    items = raw.get("items") if isinstance(raw, dict) else raw
    rows = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    if not rows:
        return "<p>review.json lists no items.</p>"
    columns = list(dict.fromkeys(key for row in rows for key in row))
    head = "".join(f"<th>{html.escape(str(key))}</th>" for key in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(row.get(key, '')))}</td>" for key in columns)
        + "</tr>" for row in rows
    )  # fmt: skip
    return f"<table><tr>{head}</tr>{body}</table>"


def write_page(folder: Path, warnings: list[str]) -> Path:
    """One file that opens in any browser, with nothing beside it."""
    manifest = json.loads((folder / "export/manifest.json").read_text(encoding="utf-8"))
    with Image.open(folder / "export/object.png") as image:
        numbers = np.asarray(image).astype("<u2")
    names = {str(thing["id"]): thing["name"] for thing in manifest["objects"]}
    data = {
        "size": numbers.shape[::-1],
        "pictures": _pictures(folder, numbers, manifest),
        "names": names,
        "numbers": base64.b64encode(numbers.tobytes()).decode(),
    }
    notes = "".join(f"<li>{html.escape(text)}</li>" for text in warnings)
    template = Path(__file__).with_name(PAGE).read_text(encoding="utf-8")
    parts = {
        "TITLE": html.escape(folder.name),
        "WARNINGS": f"<ul>{notes}</ul>" if notes else "<p>None.</p>",
        "COHERENCE": _coherence(folder),
        "DATA": json.dumps(data).replace("<", "\\u003c"),
    }
    page = re.sub("@@([A-Z]+)@@", lambda found: parts[found[1]], template)
    path = folder / PAGE
    path.write_text(page, encoding="utf-8", errors="replace")
    return path
