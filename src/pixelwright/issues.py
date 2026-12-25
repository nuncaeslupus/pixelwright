"""Issues and fixes of one asset, kept in an append-only `issues.jsonl`.

An issue says what is wrong and where; a fix is a candidate image that solves it.
Accepting fixes writes the next version. Every change is a new line, so the log is
the whole history; the current state is a fold over it.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from typing import Any, Concatenate

import numpy as np
from PIL import Image

from pixelwright.asset import Asset, AssetError
from pixelwright.files import append_jsonl

ISSUES_FILE = "issues.jsonl"
FIXES_DIR = "fixes"
AUTHORS = ("script", "ai", "person")
KINDS = ("rule", "critique", "note", "request")


class IssueError(ValueError):
    """An issue or fix operation is not valid in the current state."""


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@dataclass
class Fix:
    id: str
    issue: str
    by: str
    image: str
    base: str
    op: dict[str, Any] | None = None
    state: str = "proposed"  # proposed | accepted | rejected
    result_version: str | None = None
    reason: str | None = None


@dataclass
class Issue:
    id: str
    version: str
    author: str
    kind: str
    message: str
    areas: list[dict[str, Any]] = field(default_factory=list)
    target: str | None = None
    rule: str | None = None
    state: str = "open"  # open | fixed | rejected
    reason: str | None = None
    promote: bool = False
    replies: list[dict[str, str]] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)
    # The person spoke last: sent a request, replied, or rejected the last fix. A note the person
    # keeps for themself does not wait on the AI until they reply on it.
    waits_on_ai: bool = False


@dataclass
class Group:
    """Fixes accepted together: `version` is what the accept wrote, over `before`."""

    version: str
    before: str
    fixes: list[str]


@dataclass
class LogState:
    issues: dict[str, Issue] = field(default_factory=dict)
    fixes: dict[str, Fix] = field(default_factory=dict)
    groups: dict[str, Group] = field(default_factory=dict)  # by the version each one wrote
    done: list[Group] = field(default_factory=list)  # undo takes the last one
    undone: list[Group] = field(default_factory=list)  # redo takes the last one
    copies: dict[str, str] = field(default_factory=dict)  # undo/redo version -> its source
    problems: list[str] = field(default_factory=list)  # log lines that could not be read

    def source(self, version: str) -> str:
        """The version whose picture this one holds: undo and redo write copies."""
        return self.copies.get(version, version)

    def pending_for_ai(self) -> list[Issue]:
        """Open issues where the AI owes the next word (see `Issue.waits_on_ai`)."""
        return [i for i in self.issues.values() if i.state == "open" and i.waits_on_ai]


def _text(record: dict[str, Any], name: str) -> str:
    value = record[name]
    if not isinstance(value, str):
        raise IssueError(f"{name} is not text")
    return value


def _optional(record: dict[str, Any], name: str) -> str | None:
    return None if record.get(name) is None else _text(record, name)


def _known[T](items: dict[str, T], key: str, what: str) -> T:
    if key not in items:
        raise IssueError(f"unknown {what} {key!r}")
    return items[key]


def _areas(raw: object) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not all(isinstance(a, dict) for a in raw):
        raise IssueError("areas is not a list of boxes")
    for area in raw:
        box = area.get("box")
        if not (
            isinstance(box, list) and len(box) == 4 and all(isinstance(v, int | float) for v in box)
        ):
            raise IssueError("an area needs a box of 4 numbers")
    return raw


def _apply_record(st: LogState, r: object) -> None:
    """Fold one record into `st`. Everything is looked up before anything is changed, so
    a bad record leaves no half-applied state."""
    if not isinstance(r, dict):
        raise IssueError("not a record")
    event, rid = r.get("event"), _text(r, "id")
    if event is None:
        if rid in st.issues:
            raise IssueError(f"{rid} is already there")
        target = _optional(r, "target")
        st.issues[rid] = Issue(
            id=rid,
            version=_text(r, "version"),
            author=_check(_text(r, "author"), AUTHORS, "author"),
            kind=_text(r, "kind"),
            message=_text(r, "message"),
            areas=_areas(r.get("areas", [])),
            target=target,
            rule=_optional(r, "rule"),
            waits_on_ai=target == "ai",
        )
    elif event == "fix":
        if rid in st.fixes:
            raise IssueError(f"{rid} is already there")
        fix = Fix(
            id=rid,
            issue=_text(r, "issue"),
            by=_check(_text(r, "by"), AUTHORS, "by"),
            image=_text(r, "image"),
            base=_text(r, "base"),
            op=r.get("op"),
        )
        issue = _known(st.issues, fix.issue, "issue")
        st.fixes[rid] = fix
        issue.fixes.append(rid)
        issue.waits_on_ai = False
    elif event == "reply":
        issue = _known(st.issues, rid, "issue")
        by = _check(_text(r, "by"), AUTHORS, "by")
        issue.replies.append({"by": by, "message": _text(r, "message"), "at": str(r.get("at"))})
        issue.waits_on_ai = by == "person"
    elif event == "fixed":
        _known(st.issues, rid, "issue").state = "fixed"
    elif event == "rejected" and rid in st.issues:
        issue, reason = st.issues[rid], _optional(r, "reason")
        issue.state, issue.reason = "rejected", reason
        issue.promote = bool(r.get("promote"))
    elif event == "rejected":
        fix = _known(st.fixes, rid, "issue or fix")
        reason = _optional(r, "reason")
        fix.state, fix.reason = "rejected", reason
        issue = st.issues[fix.issue]
        # with another fix still to decide on, the turn stays with the person
        left = any(st.fixes[f].state == "proposed" for f in issue.fixes)
        if r.get("by") == "person" and not left:
            issue.waits_on_ai = True
    elif event == "accepted":
        ids = r["fixes"]
        if not isinstance(ids, list):
            raise IssueError("fixes is not a list")
        for fid in ids:
            _known(st.fixes, str(fid), "fix")
        group = Group(_text(r, "result_version"), _text(r, "before"), list(ids))
        st.groups[group.version] = group
        st.done.append(group)
        st.undone.clear()
        _accepted(st, group, group.version)
    elif event in ("undone", "redone"):
        group = _known(st.groups, rid, "accepted version")
        version = _text(r, "result_version")
        for stack in (st.done, st.undone):
            if group in stack:
                stack.remove(group)
        if event == "undone":
            st.undone.append(group)
            st.copies[version] = st.source(group.before)
            for fid in group.fixes:
                fix = st.fixes[fid]
                fix.state, fix.result_version = "proposed", None
                st.issues[fix.issue].state = "open"
        else:
            st.done.append(group)
            st.copies[version] = st.source(group.version)
            _accepted(st, group, version)
    else:
        raise IssueError(f"unknown event {event!r}")


def _accepted(st: LogState, group: Group, version: str) -> None:
    for fid in group.fixes:
        fix = st.fixes[fid]
        fix.state, fix.result_version = "accepted", version
        issue = st.issues[fix.issue]
        issue.state, issue.waits_on_ai = "fixed", False


def overlay_changes(target: Image.Image, changed: Image.Image, base: Image.Image) -> None:
    """Copy onto `target` the pixels where `changed` differs from `base`, in any channel."""
    after = np.asarray(changed.convert("RGBA"), dtype=np.uint8)
    before = np.asarray(base.convert("RGBA"), dtype=np.uint8)
    mask = Image.fromarray((after != before).any(axis=-1))
    target.paste(changed.convert("RGBA"), (0, 0), mask)


def _check(value: str, allowed: tuple[str, ...], what: str) -> str:
    if value not in allowed:
        raise IssueError(f"{what} must be one of {', '.join(allowed)}: {value!r}")
    return value


def _writes[**P, T](
    method: Callable[Concatenate[IssueLog, P], T],
) -> Callable[Concatenate[IssueLog, P], T]:
    """Nobody else writes to the asset between what the method checks and what it writes."""

    @wraps(method)
    def alone(self: IssueLog, /, *args: P.args, **kwargs: P.kwargs) -> T:
        with self.asset.locked():
            return method(self, *args, **kwargs)

    return alone


# Folded logs by file, each with the (device, inode, size, mtime) it was read at. A screen of the
# app asks for the state of every asset several times.
_FOLDED: dict[Path, tuple[tuple[int, ...], LogState]] = {}
_FOLDED_MAX = 512


class IssueLog:
    def __init__(self, asset: Asset) -> None:
        self.asset = asset
        self.file = asset.path / ISSUES_FILE

    # --- reading ---------------------------------------------------------------

    def state(self) -> LogState:
        """The folded log, shared by everybody who asks until the file changes: read it, do
        not change it. A line that cannot be read is skipped and named in `problems`, so one
        bad line never hides the asset or its project."""
        if not self.file.is_file():
            return LogState()
        with self.file.open(encoding="utf-8", errors="replace") as fh:
            at = os.fstat(fh.fileno())
            stamp = (at.st_dev, at.st_ino, at.st_size, at.st_mtime_ns)
            known = _FOLDED.get(self.file)
            if known is not None and known[0] == stamp:
                return known[1]
            st = LogState()
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    _apply_record(st, json.loads(line))
                except (ValueError, KeyError, RecursionError) as exc:
                    why = f"no field {exc}" if isinstance(exc, KeyError) else str(exc)
                    st.problems.append(f"{self.asset.rel}/{ISSUES_FILE}:{n}: line skipped, {why}")
        if len(_FOLDED) >= _FOLDED_MAX:
            _FOLDED.clear()
        _FOLDED[self.file] = (stamp, st)
        return st

    def issue(self, issue_id: str) -> Issue:
        st = self.state()
        if issue_id not in st.issues:
            raise IssueError(f"{self.asset.rel}: no issue {issue_id}")
        return st.issues[issue_id]

    def open_issues(self) -> list[Issue]:
        return [i for i in self.state().issues.values() if i.state == "open"]

    def pending_for_ai(self) -> list[Issue]:
        return self.state().pending_for_ai()

    # --- writing ---------------------------------------------------------------

    def _append(self, record: dict[str, Any]) -> dict[str, Any]:
        record = {"id": record.pop("id"), "at": _now(), **record}
        append_jsonl(self.file, record)
        return record

    @_writes
    def raise_issue(
        self,
        message: str,
        *,
        author: str,
        kind: str = "note",
        version: str | None = None,
        areas: list[dict[str, Any]] | None = None,
        target: str | None = None,
        rule: str | None = None,
    ) -> Issue:
        _check(author, AUTHORS, "author")
        _check(kind, KINDS, "kind")
        if target not in (None, "ai"):
            raise IssueError(f"target must be 'ai' or empty: {target!r}")
        version = version or self.asset.latest()
        if version is None:
            raise IssueError(f"{self.asset.rel}: no version to raise an issue on")
        self.asset.version_path(version)
        issue_id = _new_id("i")
        self._append(
            {
                "id": issue_id,
                "version": version,
                "author": author,
                "target": target,
                "kind": kind,
                "rule": rule,
                "areas": _areas(areas or []),
                "message": message,
                "state": "open",
            }
        )
        return self.issue(issue_id)

    @_writes
    def propose_fix(
        self,
        issue_id: str,
        image: Image.Image,
        *,
        by: str,
        base: str | None = None,
        op: dict[str, Any] | None = None,
    ) -> Fix:
        """Store a candidate image for an issue. `base` is the version it was computed on."""
        _check(by, AUTHORS, "by")
        issue = self.issue(issue_id)
        if issue.state != "open":
            raise IssueError(f"issue {issue_id} is {issue.state}")
        base = base or self.asset.latest() or issue.version
        with Image.open(self.asset.version_path(base)) as base_img:
            if base_img.size != image.size:
                raise IssueError(f"fix size {image.size} differs from {base} {base_img.size}")
        fix_id = _new_id("f")
        rel = f"{FIXES_DIR}/{fix_id}.png"
        self.asset.own_folder(FIXES_DIR)
        image.save(self.asset.path / rel, format="PNG")
        self._append(
            {"id": fix_id, "event": "fix", "issue": issue_id, "by": by, "image": rel,
             "base": base, "op": op}
        )  # fmt: skip
        return self.state().fixes[fix_id]

    @_writes
    def reply(self, issue_id: str, message: str, *, by: str) -> None:
        _check(by, AUTHORS, "by")
        self.issue(issue_id)
        self._append({"id": issue_id, "event": "reply", "by": by, "message": message})

    @_writes
    def reject_issue(
        self,
        issue_id: str,
        reason: str,
        *,
        by: str = "person",
        promote: bool = False,
        scope: str = "asset",
    ) -> None:
        """Reject an issue. With `promote`, its rule is written to `style/rules.toml` for
        `scope` (asset, category or project) and checks stop raising it there."""
        if not reason.strip():
            raise IssueError("a rejection needs a reason")
        issue = self.issue(issue_id)
        if issue.state != "open":
            raise IssueError(f"issue {issue_id} is not open")
        if promote:
            if not issue.rule:
                raise IssueError("only an issue raised by a rule can be promoted")
            from pixelwright.rules import promote as promote_rule

            try:
                promote_rule(self.asset, issue.rule, reason, scope)
            except ValueError as exc:
                raise IssueError(str(exc)) from exc
        self._append(
            {"id": issue_id, "event": "rejected", "by": by, "reason": reason, "promote": promote}
        )

    @_writes
    def reject_fix(self, fix_id: str, reason: str, *, by: str = "person") -> None:
        if not reason.strip():
            raise IssueError("a rejection needs a reason")
        fix = self._fix(fix_id)
        if fix.state != "proposed":
            raise IssueError(f"fix {fix_id} is {fix.state}")
        self._append({"id": fix_id, "event": "rejected", "by": by, "reason": reason})

    @_writes
    def mark_fixed(self, issue_id: str, *, by: str = "person") -> None:
        """For a fix made outside the app (e.g. in Aseprite, saved as a new version)."""
        if self.issue(issue_id).state != "open":
            raise IssueError(f"issue {issue_id} is not open")
        self._append({"id": issue_id, "event": "fixed", "by": by})

    def _fix(self, fix_id: str) -> Fix:
        fixes = self.state().fixes
        if fix_id not in fixes:
            raise IssueError(f"{self.asset.rel}: no fix {fix_id}")
        return fixes[fix_id]

    @_writes
    def accept(self, fix_ids: list[str], *, by: str = "person") -> str:
        """Accept one or several fixes together; writes exactly one new version.

        Each fix contributes the pixels where its candidate differs from its base,
        laid over the current version in the order given.
        """
        if not fix_ids or len(set(fix_ids)) != len(fix_ids):
            raise IssueError("accept takes one or more distinct fix ids")
        st = self.state()
        fixes = []
        for fid in fix_ids:
            if fid not in st.fixes:
                raise IssueError(f"{self.asset.rel}: no fix {fid}")
            if st.fixes[fid].state != "proposed":
                raise IssueError(f"fix {fid} is {st.fixes[fid].state}")
            fixes.append(st.fixes[fid])
        before = self.asset.latest()
        if before is None:
            raise AssetError(f"{self.asset.rel}: no version")
        with Image.open(self.asset.version_path(before)) as cur:
            result = cur.convert("RGBA")
        for fix in fixes:
            with (
                Image.open(self.fix_image(fix)) as cand_raw,
                Image.open(self.asset.version_path(fix.base)) as base_raw,
            ):
                cand, base = cand_raw.convert("RGBA"), base_raw.convert("RGBA")
                if len(fixes) == 1 and fix.base == before:
                    result = cand
                    break
                if cand.size != result.size:
                    raise IssueError(
                        f"fix {fix.id} is {cand.size}, but {before} is {result.size}: "
                        "it was made on a version of another size"
                    )
                overlay_changes(result, cand, base)
        version = self.asset.add_version(result)
        self._append(
            {"id": version, "event": "accepted", "by": by, "fixes": fix_ids,
             "result_version": version, "before": before}
        )  # fmt: skip
        return version

    def fix_image(self, fix: Fix) -> Path:
        """The candidate image of a fix; the log may only name files inside the asset."""
        try:
            path = (self.asset.path / fix.image).resolve()
        except (OSError, RuntimeError, ValueError) as exc:  # a link to itself, a NUL
            raise IssueError(f"fix {fix.id}: its image cannot be read: {exc}") from exc
        if not path.is_relative_to(self.asset.path):
            raise IssueError(f"fix {fix.id}: its image is outside the asset folder")
        if not path.is_file():
            raise IssueError(f"fix {fix.id}: its image {fix.image} is missing")
        return path

    def _write_copy(self, name: str) -> str:
        with Image.open(self.asset.version_path(name)) as img:
            img.load()
            return self.asset.add_version(img)

    @_writes
    def undo(self, *, by: str = "person") -> str:
        """Undo the last accept: its fixes and issues reopen, and the version before it
        is current again (written as a new version, so nothing is overwritten). Refused
        when the picture changed after that accept: undo would drop the change."""
        st = self.state()
        if not st.done:
            raise IssueError("nothing to undo")
        group = st.done[-1]
        self._still_at(st, group.version, "undo", group.before)
        version = self._write_copy(group.before)
        self._append({"id": group.version, "event": "undone", "by": by, "result_version": version})
        return version

    @_writes
    def redo(self, *, by: str = "person") -> str:
        """Bring back the group undone last. A new accept empties what can be redone."""
        st = self.state()
        if not st.undone:
            raise IssueError("nothing to redo")
        group = st.undone[-1]
        self._still_at(st, group.before, "redo", group.version)
        version = self._write_copy(group.version)
        self._append({"id": group.version, "event": "redone", "by": by, "result_version": version})
        return version

    def _still_at(self, st: LogState, expected: str, action: str, target: str) -> None:
        latest = self.asset.latest()
        if latest is None or st.source(latest) != st.source(expected):
            raise IssueError(
                f"cannot {action}: {latest} was made after the last accept, and going back "
                f"to {target} would drop its changes"
            )

    def needed_versions(self) -> set[str]:
        """Versions that open issues, proposed fixes, undo and redo still read."""
        st = self.state()
        needed = set()
        live = {i.id for i in st.issues.values() if i.state == "open"}
        latest = self.asset.latest()
        for groups, back in ((st.done, True), (st.undone, False)):
            at = latest
            for group in reversed(groups):
                start, end = (
                    (group.version, group.before) if back else (group.before, group.version)
                )
                if at is None or st.source(at) != st.source(start):
                    break  # the picture changed in between: this step is refused anyway
                needed |= {start, end}
                live |= {st.fixes[f].issue for f in group.fixes}  # undo reopens these
                at = end
        for issue in (st.issues[i] for i in live):
            needed.add(issue.version)
            needed |= {st.fixes[f].base for f in issue.fixes if st.fixes[f].state != "rejected"}
        return needed
