"""What the page can call (pywebview `js_api`): plain methods, JSON in and out.

Every method returns `{"ok": true, ...}` or `{"ok": false, "error": "..."}` so the page
can show errors inline next to the action, never as a transient toast.
"""

from __future__ import annotations

import base64
import io
import subprocess
import threading
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any

from PIL import Image as PILImage

from pixelwright import flow
from pixelwright.app import recent, sample
from pixelwright.asset import Asset, AssetError, list_assets, open_asset
from pixelwright.files import write_bytes_atomic
from pixelwright.io.aseprite_cli import ENV_BINARY, find_aseprite
from pixelwright.issues import IssueError, IssueLog, overlay_changes
from pixelwright.project import Project, ProjectError, find_project, load_project

Result = dict[str, Any]
EDIT_FILE = "work/edit.png"
EDIT_BASE = "work/edit-base.png"  # what `edit.png` held when it was last read or written


def _safe(fn: Callable[..., Result]) -> Callable[..., Result]:
    @wraps(fn)
    def wrapped(*args: Any, **kwargs: Any) -> Result:
        try:
            return {"ok": True, **fn(*args, **kwargs)}
        except Exception as exc:  # the page must always get an answer
            return {"ok": False, "error": str(exc) or type(exc).__name__}

    return wrapped


def _take_edit(asset: Asset) -> str | None:
    """Add what was saved in `work/edit.png` since the last look as a new version.

    Only those changes are laid over the latest version, so a fix accepted while the
    picture was open in the editor stays."""
    edit, base_file = asset.path / EDIT_FILE, asset.path / EDIT_BASE
    latest = asset.latest()
    if latest is None or asset.linked("work") or edit.is_symlink() or not edit.is_file():
        return None
    data = edit.read_bytes()
    if base_file.is_file():
        base = base_file.read_bytes()
        if data == base:
            return None
    else:  # opened by an older pixelwright, which kept no base
        base = asset.version_path(latest).read_bytes()
        if any(data == asset.version_path(v).read_bytes() for v in asset.versions()):
            write_bytes_atomic(base_file, data)
            return None
    try:
        with PILImage.open(io.BytesIO(data)) as im:
            image = im.convert("RGBA")
    except (OSError, SyntaxError):
        return None  # still being written: the next look reads it whole
    with PILImage.open(io.BytesIO(base)) as im:
        before = im.convert("RGBA")
    with PILImage.open(asset.version_path(latest)) as im:
        result = im.convert("RGBA")
    if image.size == before.size == result.size:
        old = result.tobytes()
        overlay_changes(result, image, before)
        changed = result.tobytes() != old
    else:  # resized or cropped in the editor: the picture as saved
        result, changed = image, True
    name = asset.add_version(result) if changed else None
    write_bytes_atomic(base_file, data)
    return name


def _data_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


class AppApi:
    def __init__(self, project: Path | None = None) -> None:
        self._project: Project | None = None
        self._seen: flow.Seen = {}
        self._scripts = threading.Lock()  # each call from the page runs in its own thread
        self._pick_folder: Callable[[], str | None] | None = None
        self._pick_files: Callable[[], list[str]] | None = None
        if project is not None:
            self.open_project(str(project))

    def bind_folder_picker(self, picker: Callable[[], str | None]) -> None:
        self._pick_folder = picker

    @property
    def project(self) -> Project:
        if self._project is None:
            raise ProjectError("no project is open")
        return self._project

    @_safe
    def recent_projects(self) -> Result:
        return {"projects": [{"path": p, "name": Path(p).name} for p in recent.load_recent()]}

    @_safe
    def first_run(self) -> Result:
        """On a first launch (nothing open, no recent project) open the sample project."""
        if self._project is not None or recent.load_recent():
            return {"opened": False}
        project = sample.create_sample()
        self._project = project
        recent.remember(project.root)
        return {"opened": True, "project": {"name": project.name, "path": str(project.root)}}

    @_safe
    def open_project(self, path: str) -> Result:
        """Open a project folder, or the project around a file or folder inside one."""
        root = find_project(Path(path).expanduser())
        self._project = load_project(root)
        recent.remember(root)
        return {"project": {"name": self._project.name, "path": str(root)}}

    @_safe
    def pick_and_open(self) -> Result:
        if self._pick_folder is None:
            raise ProjectError("folder picker not available")
        chosen = self._pick_folder()
        if not chosen:
            return {"cancelled": True}
        result = self.open_project(chosen)
        if not result["ok"]:
            raise ProjectError(result["error"])
        return {"project": result["project"]}

    @_safe
    def list_assets(self) -> Result:
        """Every asset with its state, next step and a thumbnail of its latest version."""
        project = self.project
        assets = list_assets(project)
        rows = flow.status(assets)
        for row, asset in zip(rows, assets, strict=True):
            row["category"] = asset.category
            row["thumb"] = _data_uri(asset.version_path(row["latest"])) if row["latest"] else None
        return {
            "project": {"name": project.name, "path": str(project.root)},
            "categories": project.categories(),
            "assets": rows,
        }

    # --- Project screen --------------------------------------------------------------

    def bind_file_picker(self, picker: Callable[[], list[str]]) -> None:
        self._pick_files = picker

    @_safe
    def add_images(self, paths: list[str], category: str) -> Result:
        """Each image becomes its own asset in `category`; the scripts run right away."""
        project = self.project
        category = category.strip().strip("/")
        if not category or not all(flow.asset_name(p) == p for p in category.split("/")):
            raise ProjectError(f"category must be lowercase words joined by '-': {category!r}")
        made, bad = [], []
        with self._scripts:
            for path in paths:
                try:
                    made.append(flow.ingest(project, Path(path), category).rel)
                except Exception as exc:  # a broken file does not stop the others
                    bad.append(f"{Path(path).name}: {exc}")
        if bad:
            raise ProjectError(f"{len(made)} image(s) added; not read: {'; '.join(bad)}")
        return {"added": made}

    @_safe
    def pick_and_add(self, category: str) -> Result:
        picker = self._pick_files
        if picker is None:
            raise ProjectError("file picker not available")
        paths = picker()
        if not paths:
            return {"cancelled": True}
        res = self.add_images(paths, category)
        if not res["ok"]:
            raise ProjectError(res["error"])
        return {"added": res["added"]}

    @_safe
    def scan(self) -> Result:
        """Images saved into a category folder outside the app become assets. Does nothing
        while the scripts are still busy with an earlier call."""
        if not self._scripts.acquire(blocking=False):
            return {"added": [], "edited": [], "problems": [], "busy": True}
        try:
            return self._scan()
        finally:
            self._scripts.release()

    def _scan(self) -> Result:
        found = flow.scan(self.project, self._seen)
        edited = []
        for asset in list_assets(self.project):
            try:
                if _take_edit(asset):
                    edited.append(asset.rel)
            except Exception as exc:
                found.problems.append(f"{asset.rel}/{EDIT_FILE}: not read, {exc}")
        added = [a.rel for a in found.added]
        return {"added": added, "edited": edited, "problems": found.problems}

    @_safe
    def retry(self, rel: str) -> Result:
        """Run the scripts again on an asset where they failed."""
        asset = self._asset(rel)
        with self._scripts:
            ok = flow.process(asset)
        if not ok:
            raise AssetError(asset.meta().problem or "the scripts failed again")
        return {}

    @_safe
    def review_all_new(self) -> Result:
        """Ask the AI to review every asset in review that it has not looked at yet."""
        asked = []
        for asset in list_assets(self.project):
            if asset.meta().state != "review" or asset.latest() is None:
                continue
            issues = IssueLog(asset).state().issues.values()
            if any(i.author == "ai" or i.target == "ai" for i in issues):
                continue
            IssueLog(asset).raise_issue(
                "Review this asset", author="person", kind="request", target="ai"
            )
            asked.append(asset.rel)
        return {"asked": asked}

    # --- Asset screen ----------------------------------------------------------------

    def _asset(self, rel: str) -> Asset:
        return open_asset(self.project, self.project.assets_dir / rel)

    @_safe
    def asset_detail(self, rel: str) -> Result:
        """Everything the Asset screen shows: versions, issues with their fixes, next step."""
        asset = self._asset(rel)
        meta = asset.meta()
        log = IssueLog(asset)
        st = log.state()
        problems = [*([meta.problem] if meta.problem else []), *st.problems]
        versions = [
            {
                "name": v,
                "image": _data_uri(asset.version_path(v)),
                "starred": v in meta.starred,
                "final": v == meta.final,
            }
            for v in asset.versions()
        ]
        issues = []
        for issue in st.issues.values():
            fixes = []
            for fix in (st.fixes[f] for f in issue.fixes):
                try:
                    image = _data_uri(log.fix_image(fix))
                except (OSError, ValueError) as exc:  # the rest of the asset still opens
                    problems.append(str(exc))
                    continue
                fixes.append(
                    {
                        "id": fix.id,
                        "by": fix.by,
                        "state": fix.state,
                        "base": fix.base,
                        "image": image,
                    }
                )
            issues.append({**issue.__dict__, "fixes": fixes})
        canvas = asset.settings().canvas
        return {
            "asset": asset.rel,
            "brief": meta.brief,
            "state": meta.state,
            "final": meta.final,
            "latest": asset.latest(),
            "canvas": canvas,
            "versions": versions,
            "issues": issues,
            "next": flow.next_step(asset).to_dict(),
            "can_undo": bool(st.done),
            "can_redo": bool(st.undone),
            "problems": problems,
            "failed": bool(meta.problem),
        }

    @_safe
    def ask_ai(self, rel: str, message: str, areas: list[list[int]] | None = None) -> Result:
        if not message.strip():
            raise IssueError("say what the AI should look at")
        issue = IssueLog(self._asset(rel)).raise_issue(
            message.strip(),
            author="person",
            kind="request",
            target="ai",
            areas=[{"box": [int(v) for v in box]} for box in areas or []],
        )
        return {"issue": issue.id}

    @_safe
    def raise_note(self, rel: str, message: str, areas: list[list[int]] | None = None) -> Result:
        """An issue the person raises for themself (to fix outside, e.g. in Aseprite)."""
        if not message.strip():
            raise IssueError("describe the issue")
        issue = IssueLog(self._asset(rel)).raise_issue(
            message.strip(),
            author="person",
            kind="note",
            areas=[{"box": [int(v) for v in box]} for box in areas or []],
        )
        return {"issue": issue.id}

    @_safe
    def accept(self, rel: str, fix_ids: list[str]) -> Result:
        return {"version": IssueLog(self._asset(rel)).accept(fix_ids)}

    @_safe
    def reject_fix(self, rel: str, fix_id: str, reason: str) -> Result:
        IssueLog(self._asset(rel)).reject_fix(fix_id, reason)
        return {}

    @_safe
    def reject_issue(
        self, rel: str, issue_id: str, reason: str, promote: bool = False, scope: str = "asset"
    ) -> Result:
        IssueLog(self._asset(rel)).reject_issue(issue_id, reason, promote=promote, scope=scope)
        return {}

    @_safe
    def reply(self, rel: str, issue_id: str, message: str) -> Result:
        if not message.strip():
            raise IssueError("write a reply")
        IssueLog(self._asset(rel)).reply(issue_id, message.strip(), by="person")
        return {}

    @_safe
    def mark_fixed(self, rel: str, issue_id: str) -> Result:
        IssueLog(self._asset(rel)).mark_fixed(issue_id)
        return {}

    @_safe
    def undo(self, rel: str) -> Result:
        return {"version": IssueLog(self._asset(rel)).undo()}

    @_safe
    def redo(self, rel: str) -> Result:
        return {"version": IssueLog(self._asset(rel)).redo()}

    @_safe
    def star(self, rel: str, version: str, on: bool = True) -> Result:
        self._asset(rel).star(version, on)
        return {}

    @_safe
    def finish(self, rel: str, version: str | None = None) -> Result:
        return {"export": str(self._asset(rel).finish(version))}

    @_safe
    def open_in_aseprite(self, rel: str) -> Result:
        """Copy the current version to `work/edit.png` and open it; saving there adds a
        new version (picked up by `scan`). Close an editor window opened before: a save from
        it is read as a change to the picture opened last."""
        asset = self._asset(rel)
        latest = asset.latest()
        if latest is None:
            raise AssetError(f"{rel}: no version to edit")
        exe = find_aseprite()
        if exe is None:
            raise AssetError(
                "Aseprite was not found on this computer: put `aseprite` on PATH, or set "
                f"{ENV_BINARY} to its program file"
            )
        with self._scripts:
            asset.own_folder("work")
            latest = _take_edit(asset) or latest  # a save not read yet is not overwritten
            edit = asset.path / EDIT_FILE
            data = asset.version_path(latest).read_bytes()
            write_bytes_atomic(edit, data)  # first: an old base with this file changes nothing
            write_bytes_atomic(asset.path / EDIT_BASE, data)
        subprocess.Popen([str(exe), str(edit)], start_new_session=True)
        return {"file": str(edit)}
