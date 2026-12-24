"""The coherence review of a 3D model: what a script can measure, and what is left to judge.

Everything is measured on the boxes and axes of `objects.json` and on the object map, in metres
and in pixels of the scene. The result is `review.json`: one item per fault or question.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage as nd

from pixelwright.guided import GuidedError
from pixelwright.guided.maps import Maps, Thing
from pixelwright.guided.raster import GLOWING, Floats, Mask

THIN, AIM = 1.8, 2.0  # px: a part under the first breaks up in the reduction; aim at the second
DRAWN = ("thin", "rail", "frame")  # roles drawn from their axis, at their width
SHORT = 5.0  # px: a part this short may be as thin as it likes
SHOWS = 0.25  # share of a thing that must be in sight...
DOOR_SHOWS = 0.6  # ...and of a door
MATTERS = 0.5  # importance from which a thing must be in sight
PASS = 0.6  # metres a person needs to walk through
HEADROOM = 2.0  # metres over the head's floor
OVER = 1.2  # metres: what starts lower is walked around, not under
STEP = 0.2  # metres: what ends lower is stepped over
REACH = 0.6  # metres: somebody this near can use a thing
TOUCH = 0.02  # metres
CELL = 0.05  # metres of the plan seen from above
ROW = 4  # things in a row before it can look like a machine placed them
EVEN = 0.02  # share of the step that the places in a row may vary

BRIEF = "brief.md"
REVIEW = "review.json"
WORLDS = ("real", "stylised", "fantasy")
RELAXED = ("headroom", "floating", "aligned", "period", "hand")  # what a fantasy may ignore
SECTIONS = {
    "Place": "What is it, how big, in which country or world?",
    "Period": "Which years?",
    "People": "Who lives or works here, and how many at once?",
    "Openings": "What is behind each door and outside each window?",
    "Light": "What gives light, at what time of day, and who lights it?",
    "World": "One word first: real, stylised or fantasy. Then what that changes.",
}
JUDGED = {
    "doors": "Does each door lead somewhere, and is there an outside behind each window?",
    "load": "Does the structure carry its load down to the ground, joint by joint?",
    "fire": "Does each fire have a chimney, and each lamp its power and a way to light it?",
    "period": "Did every object and material exist in that place and period?",
    "hand": "Could a person have put each thing where it is, and taken it down again?",
    "light": "Does each light stand where it helps those who use the place?",
    "people": "Does the furniture fit the number of people in the brief?",
    "covered": "Is what matters in the story free of things in front of it?",
    "camera": "Does the height of the camera suit the scene?",
}
STATES = ("open", "pass", "fixed", "waived")


@dataclass(frozen=True)
class Fault:
    kind: str
    what: str  # the thing or family it is about
    says: str
    at: tuple[int, int] | None = None  # pixel of the scene

    @property
    def id(self) -> str:
        return f"{self.kind}:{self.what}"


def check(maps: Maps) -> list[Fault]:
    """All that can be measured, worst things first within each kind."""
    if maps.camera.tilt:
        raise GuidedError("the camera must not tilt to check the model (camera.tilt)")
    model = _Model(maps)
    walk = _Walk(model)
    return [*_thin(model), *_hidden(model), *walk.passages(), *walk.doors(), *walk.headroom(),
            *_floating(model), *_aligned(model)]  # fmt: skip


# --- the model --------------------------------------------------------------------------


class _Model:
    def __init__(self, maps: Maps) -> None:
        self.maps = maps
        self.things = [t for t in maps.things.values() if t.box or t.axis]
        self.pieces = {t.id: _pieces(t) for t in self.things}
        ids = maps["object"].astype(np.int64)
        self.area = np.bincount(ids.ravel(), minlength=2**16) / maps.multiple("object") ** 2

    def project(self, points: Floats) -> Floats:
        """Pixels of the scene; what is behind the camera comes out as nan."""
        camera = self.maps.camera
        x, y, z = (points[..., i] - camera.eye[i] for i in range(3))
        far = np.where(y > 0.05, y, np.nan)
        across = self.maps.scene_size[0] / 2 + camera.focal_px * x / far
        return np.stack([across, camera.horizon - camera.focal_px * z / far], -1)

    def at(self, some: Iterable[Thing]) -> tuple[int, int] | None:
        boxes = np.concatenate([self.pieces[t.id] for t in some])
        x, y = self.project(boxes.mean((0, 1)))
        return (round(float(x)), round(float(y))) if np.isfinite([x, y]).all() else None

    def units(self) -> dict[str, list[Thing]]:
        """Things that share a group are one thing."""
        out: dict[str, list[Thing]] = {}
        for t in self.things:
            out.setdefault(t.group or t.name or str(t.id), []).append(t)
        return out


def _pieces(t: Thing) -> Floats:
    """Boxes that follow the thing, n x 2 x 3: a slanted beam is many small ones."""
    if t.axis is None:
        return np.array([t.box], float)
    a, b = np.array(t.axis, float)
    along = b - a
    half = np.array(t.width or (0.04, 0.04)) / 2
    n = 1 if np.count_nonzero(np.abs(along) > 0.02) <= 1 else 1 + int(np.linalg.norm(along) / 0.1)
    cuts = np.linspace(0, 1, n + 1)[:, None]
    ends = np.stack([a + along * cuts[:-1], a + along * cuts[1:]], 1)
    upright = abs(along[2]) > np.hypot(along[0], along[1])
    pad = np.array([half[0], half[1], 0] if upright else [half[0], half[0], half[1]])
    out: Floats = np.stack([ends.min(1) - pad, ends.max(1) + pad], 1)
    return out


def _corners(boxes: Floats) -> Floats:
    pick = np.array([[i >> 2 & 1, i >> 1 & 1, i & 1] for i in range(8)])
    out: Floats = np.stack([boxes[:, :, i][:, pick[:, i]] for i in range(3)], -1)
    return out


def _family(name: str) -> str:
    return re.sub(r"[._ ]*\d+$", "", name) or name


def _families(found: list[tuple[Thing, float, str]], kind: str, model: _Model) -> list[Fault]:
    """One item per family of things, with its worst case: forty balusters are one problem."""
    families: dict[str, list[tuple[Thing, float, str]]] = {}
    for item in found:
        families.setdefault(_family(item[0].group or item[0].name), []).append(item)
    out = []
    for name, some in sorted(families.items(), key=lambda f: min(s[1] for s in f[1])):
        thing, _, says = min(some, key=lambda s: s[1])
        more = f" (the worst of {len(some)})" if len(some) > 1 else ""
        out.append(Fault(kind, name, says + more, model.at([thing])))
    return out


# --- in the picture ---------------------------------------------------------------------


def _thin(model: _Model) -> list[Fault]:
    found = []
    focal = model.maps.camera.focal_px
    for t in model.things:
        if t.role not in DRAWN or t.axis is None or not t.width or not model.area[t.id]:
            continue
        ends = model.project(np.array(t.axis))
        if not np.isfinite(ends).all() or np.hypot(*(ends[1] - ends[0])) < SHORT:
            continue
        away = (t.axis[0][1] + t.axis[1][1]) / 2 - model.maps.camera.eye[1]
        px = min(t.width) * focal / away
        if px < THIN:
            needs = AIM * away / focal
            found.append((t, px, f"{px:.1f} px wide; {AIM:g} px there are {needs * 100:.0f} cm"))
    return _families(found, "thin", model)


def _hidden(model: _Model) -> list[Fault]:
    out = []
    w, h = model.maps.scene_size
    for name, some in model.units().items():
        door = any(t.use == "door" for t in some)
        if not (door or any(t.use or t.icon or t.importance >= MATTERS for t in some)):
            continue
        whole = np.zeros((h * 2 + 1, w * 2 + 1), bool)  # room around the frame for what is cut
        size = 0.0
        for t in some:
            px = model.project(_corners(model.pieces[t.id])).reshape(-1, 8, 2)
            if not np.isfinite(px).all():
                continue
            for one in px:
                (x0, y0), (x1, y1) = one.min(0), one.max(0)
                size = max(size, (x1 - x0) * (y1 - y0))
                rows = slice(max(0, round(y0 + h / 2)), max(0, round(y1 + h / 2)))
                whole[rows, max(0, round(x0 + w / 2)) : max(0, round(x1 + w / 2))] = True
        full = max(float(whole.sum()), size if len(some) == 1 else 0.0, 1.0)
        shows = float(sum(model.area[t.id] for t in some)) / full
        if shows < (DOOR_SHOWS if door else SHOWS):
            out.append(Fault("hidden", name, f"{shows:.0%} of it is in sight", model.at(some)))
    return out


# --- seen from above --------------------------------------------------------------------


class _Walk:
    """Where a person can stand and walk, on a plan with cells of 5 cm."""

    def __init__(self, model: _Model) -> None:
        self.model = model
        floors = self._floors()
        self.floors = {t.id for t in floors}
        self.free: Mask
        self.room: Floats  # metres: the widest person who fits around each cell
        if not floors:
            self.free, self.room = np.zeros((1, 1), bool), np.zeros((1, 1))
            return
        boxes = np.concatenate([model.pieces[t.id] for t in floors])
        spread = (boxes[:, 1, :2] - boxes[:, 0, :2]).prod(-1)
        self.level = float(
            np.repeat(boxes[:, 1, 2], np.maximum(1, spread * 100).astype(int)).mean()
        )
        same = boxes[np.abs(boxes[:, 1, 2] - self.level) < STEP]
        self.corner = same[:, 0, :2].min(0)
        size = np.ceil((same[:, 1, :2].max(0) - self.corner) / CELL).astype(int) + 1
        ground = np.zeros(size, bool)
        for box in same:
            ground[self._cells(box)] = True
        ground = nd.binary_closing(np.pad(ground, 2), iterations=2)[2:-2, 2:-2]  # joints
        self.free = ground
        for t in model.things:
            if t.id in self.floors or t.use == "door":
                continue
            for box in model.pieces[t.id]:
                low, high = box[:, 2] - self.level
                if high > STEP and low < OVER:
                    self.free[self._cells(box)] = False
        self.room = 2 * CELL * nd.distance_transform_edt(np.pad(self.free, 1))[1:-1, 1:-1]

    def _floors(self) -> list[Thing]:
        """What a character can stand on: the `floor` map says it, or else paving and boards."""
        maps = self.model.maps
        if "floor" not in maps.arrays:
            flat = [t for t in self.model.things if t.role in ("paving", "board") and t.box
                    and t.box[1][2] - t.box[0][2] < STEP]  # fmt: skip
            level = min((t.box[1][2] for t in flat if t.box), default=0.0)
            return [t for t in flat if t.box and t.box[1][2] - level < STEP]
        k, n = maps.multiple("object"), maps.multiple("floor")
        floor = maps["floor"]
        ids = maps["object"]
        if n != k:
            rows, columns = (np.arange(m) * n // k for m in ids.shape)
            floor = floor[rows[:, None], columns]
        on = set(np.unique(ids[floor > 0]).tolist())
        return [t for t in self.model.things if t.id in on]

    def _cells(self, box: Floats, more: float = 0.0) -> tuple[slice, slice]:
        low = np.floor((box[0, :2] - more - self.corner) / CELL + 1e-6).astype(int)
        high = np.ceil((box[1, :2] + more - self.corner) / CELL - 1e-6).astype(int)
        (x0, y0), (x1, y1) = np.maximum(low, 0), np.maximum(high, 0)
        return slice(int(x0), int(x1)), slice(int(y0), int(y1))

    def _targets(self) -> dict[str, list[Thing]]:
        """Doors, places to use and the foot of the stairs: a person must get there."""
        out = {n: s for n, s in self.model.units().items() if any(t.use for t in s)}
        steps = [t for t in self.model.things if t.role == "step" and t.box]
        low = [t for t in steps if t.box and t.box[0][2] - self.level < 0.3] if self.floors else []
        if low:
            out[_family(low[0].group or low[0].name)] = low
        return out

    def _near(self, some: list[Thing]) -> Mask:
        near = np.zeros_like(self.free)
        for t in some:
            for box in self.model.pieces[t.id]:
                if box[0, 2] - self.level < OVER:
                    near[self._cells(box, REACH)] = True
        return near & self.free

    def passages(self) -> list[Fault]:
        """How wide the best way is from the middle of the room to each place."""
        out: list[Fault] = []
        if not self.free.any():
            return out
        start = np.unravel_index(self.room.argmax(), self.room.shape)
        for name, some in self._targets().items():
            near = self._near(some)
            if not near.any():
                if self._on_this_floor(some):
                    out.append(Fault("passage", name, "nobody can stand beside it",
                                     self.model.at(some)))  # fmt: skip
                continue
            wide = 0.0
            for width in np.arange(PASS, 0, -CELL):
                parts, _ = nd.label(self.room >= width - 1e-6)
                if parts[start] and (parts[near] == parts[start]).any():
                    wide = float(width)
                    break
            if wide < PASS - 1e-6:
                says = f"the way there is {wide * 100:.0f} cm wide; a person needs {PASS * 100:.0f}"
                out.append(Fault("passage", name, says if wide else "there is no way there",
                                 self.model.at(some)))  # fmt: skip
        return out

    def _on_this_floor(self, some: list[Thing]) -> bool:
        low = min(self.model.pieces[t.id][:, 0, 2].min() for t in some)
        return bool(abs(low - self.level) < 2 * STEP)

    def doors(self) -> list[Fault]:
        """A door needs the quarter circle of its leaf free, hinged on one side or the other."""
        out = []
        for name, some in self.model.units().items():
            if not any(t.use == "door" for t in some):
                continue
            boxes = np.concatenate([self.model.pieces[t.id] for t in some])
            low, high = boxes[:, 0].min(0), boxes[:, 1].max(0)
            if not self.floors or not self._on_this_floor(some):
                continue
            across = int(np.argmax((high - low)[:2]))  # the leaf lies along x or along y
            width = float((high - low)[across])
            if not any(
                self._swings(low, high, across, width, side, hinge)
                for side in (-1, 1)
                for hinge in (0, 1)
            ):
                out.append(Fault("door", name, f"no room to open its leaf of {width * 100:.0f} cm",
                                 self.model.at(some)))  # fmt: skip
        return out

    def _swings(
        self, low: Floats, high: Floats, across: int, width: float, side: int, hinge: int
    ) -> bool:
        pivot = np.array([low[0], low[1]])
        pivot[across] = (low, high)[hinge][across]
        pivot[1 - across] = (low, high)[side > 0][1 - across]
        xy = np.moveaxis(np.indices(self.free.shape), 0, -1) * CELL + CELL / 2 + self.corner - pivot
        along = xy[..., across] * (1 - 2 * hinge)
        out = xy[..., 1 - across] * side
        # the wall around the door is not in its way
        leaf = (np.hypot(along, out) < width - CELL) & (along > CELL) & (out > 2 * CELL)
        needed = np.pi / 4 * width**2 / CELL**2
        return bool(leaf.sum() > 0.6 * needed and self.free[leaf].all())

    def headroom(self) -> list[Fault]:
        """What hangs over the places where somebody can walk."""
        found = []
        stands = self.room >= PASS
        for t in self.model.things:
            if t.id in self.floors or not self.free.any():
                continue
            for box in self.model.pieces[t.id]:
                height = float(box[0, 2]) - self.level
                if OVER <= height < HEADROOM - 1e-6 and stands[self._cells(box)].any():
                    says = f"hangs {height:.2f} m over the floor; {HEADROOM:g} m let a person pass"
                    found.append((t, height, says))
        lowest: dict[int, tuple[Thing, float, str]] = {}
        for item in found:
            if item[0].id not in lowest or item[1] < lowest[item[0].id][1]:
                lowest[item[0].id] = item
        return _families(list(lowest.values()), "headroom", self.model)


# --- things among themselves ------------------------------------------------------------


def _floating(model: _Model) -> list[Fault]:
    """Follow what touches what: a thing that never reaches a wall or a floor hangs in the air."""
    owner = np.concatenate([[i] * len(model.pieces[t.id]) for i, t in enumerate(model.things)])
    boxes = np.concatenate([model.pieces[t.id] for t in model.things])
    low, high = boxes[:, 0] - TOUCH, boxes[:, 1] + TOUCH
    links = np.zeros((len(model.things),) * 2, bool)
    for i in range(len(boxes)):
        touch = (low[i] <= high).all(-1) & (high[i] >= low).all(-1)
        links[owner[i], owner[touch]] = True
    _, part = _connected(links)
    ground = {part[i] for i, t in enumerate(model.things) if t.role in ("wall", "paving")}
    if not ground:  # a model without either: the biggest cluster carries the rest
        ground = {int(np.bincount(part).argmax())}
    loose: dict[int, list[Thing]] = {}
    for i, t in enumerate(model.things):
        if part[i] not in ground and t.role not in GLOWING:
            loose.setdefault(part[i], []).append(t)
    out = []
    for some in loose.values():
        if not any(model.area[t.id] for t in some):
            continue  # out of the picture
        biggest = max(some, key=lambda t: float(np.ptp(model.pieces[t.id], axis=1).prod(-1).sum()))
        rest = f", with {len(some) - 1} more on it" if len(some) > 1 else ""
        name = biggest.group or biggest.name
        out.append(Fault("floating", name, f"touches nothing that stands{rest}", model.at(some)))
    return out


def _connected(links: Mask) -> tuple[int, list[int]]:
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    n, part = connected_components(csr_matrix(links), directed=False)
    return int(n), part.tolist()


def _aligned(model: _Model) -> list[Fault]:
    """Rows of loose things, alike and at exactly the same step."""
    units = []
    for name, some in model.units().items():
        if all(t.role == "prop" for t in some):
            boxes = np.concatenate([model.pieces[t.id] for t in some])
            low, high = boxes[:, 0].min(0), boxes[:, 1].max(0)
            units.append((name, some, (low + high) / 2, high - low))
    out, used = [], set()
    for i, (name, some, at, size) in enumerate(units):
        alike = [j for j, u in enumerate(units) if np.allclose(u[3], size, rtol=0.05, atol=0.01)]
        for j in alike:
            step = units[j][2] - at
            far = float(np.linalg.norm(step))
            if j == i or far < 0.02 or i in used:
                continue
            row, slack = [i], max(EVEN * far, 0.002)
            while near := [m for m in alike if m not in row and np.linalg.norm(
                units[m][2] - at - step * len(row)) < slack]:  # fmt: skip
                row.append(near[0])
            if len(row) >= ROW:
                used |= set(row)
                says = f"{len(row)} alike, one every {far * 100:.0f} cm exactly"
                out.append(Fault("aligned", _family(name), says, model.at(some)))
    return out


# --- brief.md and review.json -------------------------------------------------------------


def blank_brief(name: str) -> str:
    parts = [f"# {name}\n"] + [f"## {title}\n\n<!-- {ask} -->\n" for title, ask in SECTIONS.items()]
    return "\n".join(parts)


def read_brief(path: Path) -> dict[str, str]:
    """The answers of `brief.md` by section; an empty one is not answered yet."""
    try:
        text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise GuidedError(f"{path}: cannot be read ({exc})") from exc
    found = re.split(r"^##\s+(.+?)\s*$", text, flags=re.M)[1:]
    return {t.strip().lower(): b.strip() for t, b in zip(found[::2], found[1::2], strict=True)}


def world(brief: Mapping[str, str]) -> str:
    words = re.findall(r"\w+", brief.get("world", "").lower())
    return words[0] if words and words[0] in WORLDS else ""


def review(
    maps: Maps, brief: Mapping[str, str], old: Mapping[str, Any], model: str
) -> dict[str, Any]:
    """`review.json`: what was answered stays, what is measured is measured again.

    `model` tells one version of the model from another.
    """
    known = {str(item["id"]): dict(item) for item in old.get("items", [])}
    items: list[dict[str, Any]] = []

    def add(name: str, by: str, says: str, at: tuple[int, int] | None = None) -> None:
        item = known.pop(name, {})
        state = item.get("state", "open")
        keep = state == "waived" or (by == "agent" and state in ("pass", "fixed"))
        why = str(item.get("why", "")).strip()
        now: dict[str, Any] = {"id": name, "by": by, "says": says}
        if at:
            now["at"] = list(at)
        now["state"] = state if keep and why else "open"
        now["why"] = why
        if by == "agent" and now["state"] != "open":
            now["model"] = item.get("model") or model
        items.append(now)

    for title, ask in SECTIONS.items():
        answer = brief.get(title.lower(), "")
        if not answer or (title == "World" and not world(brief)):
            add(f"brief:{title.lower()}", "script", f"{BRIEF} does not say: {ask}")
    for fault in check(maps):
        add(fault.id, "script", f"{fault.what}: {fault.says}", fault.at)
    for name, ask in JUDGED.items():
        add(name, "agent", ask)
    for item in known.values():
        if item.get("by") == "agent":  # a question somebody added
            items.append(_own(item, model))
        else:  # not there any more
            items.append(item if item.get("state") == "waived" else {**item, "state": "fixed"})
    relaxed = world(brief) == "fantasy"
    for item in items:
        if relaxed and item["id"].split(":")[0] in RELAXED:
            item["optional"] = True
    waiting = [i for i in items if i["state"] == "open" and not i.get("optional")]
    return {"version": 1, "model": model, "open_items": len(waiting), "items": items}


def _own(item: dict[str, Any], model: str) -> dict[str, Any]:
    if item.get("state") not in STATES or not str(item.get("why", "")).strip():
        item["state"] = "open"
    elif item["state"] != "open":
        item.setdefault("model", model)
    return item


def older(result: Mapping[str, Any]) -> int:
    """Answers given for another version of the model."""
    return sum("model" in i and i["model"] != result["model"] for i in result["items"])


def read_review(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise GuidedError(f"{path}: cannot be read ({exc})") from exc
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) and "id" in i for i in items):
        raise GuidedError(f"{path}: must hold a list of items, each with an id")
    return dict(raw)


def version_of(maps_folder: Path) -> str:
    return hashlib.sha256((maps_folder / "objects.json").read_bytes()).hexdigest()[:12]
