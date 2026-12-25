from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pixelwright.app.api import AppApi
from pixelwright.asset import Asset
from pixelwright.bridge import hook_message, pending_requests
from pixelwright.cli import main
from pixelwright.core.checks import CheckResult
from pixelwright.flow import next_step
from pixelwright.issues import IssueError, IssueLog
from pixelwright.mcp.server import call_tool
from pixelwright.project import init_project
from pixelwright.rules import raise_check_issues

BG = (0, 0, 0, 255)
RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)


def _img(px: dict[tuple[int, int], tuple[int, int, int, int]] | None = None) -> Image.Image:
    im = Image.new("RGBA", (4, 4), BG)
    for xy, c in (px or {}).items():
        im.putpixel(xy, c)
    return im


def _pixels(asset: Asset, version: str) -> list[Any]:
    with Image.open(asset.version_path(version)) as im:
        return list(im.convert("RGBA").get_flattened_data())


@pytest.fixture
def asset(tmp_path: Path) -> Asset:
    a = Asset.create(init_project(tmp_path / "art"), "scenes/harbour")
    a.add_version(_img())
    return a


def test_fix_accept_writes_new_version(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("Orphan pixel", author="script", kind="rule", rule="R-PIX-4")
    fix = log.propose_fix(issue.id, _img({(1, 1): RED}), by="script")
    before = asset.versions()
    version = log.accept([fix.id])
    assert asset.versions() == [*before, version]
    st = log.state()
    assert st.fixes[fix.id].state == "accepted"
    assert st.fixes[fix.id].result_version == version
    assert st.issues[issue.id].state == "fixed"
    assert _pixels(asset, version)[5] == RED


def test_several_fixes_accepted_together_make_one_version(asset: Asset) -> None:
    log = IssueLog(asset)
    a = log.raise_issue("left", author="ai", kind="critique")
    b = log.raise_issue("right", author="ai", kind="critique")
    fa = log.propose_fix(a.id, _img({(0, 0): RED}), by="ai")
    fb = log.propose_fix(b.id, _img({(3, 3): BLUE}), by="ai")
    version = log.accept([fa.id, fb.id])
    assert asset.versions() == ["v001", version]
    px = _pixels(asset, version)
    assert (px[0], px[15], px[5]) == (RED, BLUE, BG)


def test_undo_and_redo(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="script")
    fix = log.propose_fix(issue.id, _img({(1, 1): RED}), by="script")
    v2 = log.accept([fix.id])
    v3 = log.undo()
    assert _pixels(asset, v3) == _pixels(asset, "v001")
    st = log.state()
    assert (st.fixes[fix.id].state, st.issues[issue.id].state) == ("proposed", "open")
    v4 = log.redo()
    assert _pixels(asset, v4) == _pixels(asset, v2)
    assert log.state().issues[issue.id].state == "fixed"
    with pytest.raises(IssueError, match="nothing to redo"):
        log.redo()


def test_undo_twice_redo_in_reverse_order(asset: Asset) -> None:
    log = IssueLog(asset)
    i1, i2 = log.raise_issue("a", author="ai"), log.raise_issue("b", author="ai")
    f1 = log.propose_fix(i1.id, _img({(0, 0): RED}), by="ai")
    v2 = log.accept([f1.id])
    f2 = log.propose_fix(i2.id, _img({(0, 0): RED, (3, 3): BLUE}), by="ai")
    log.accept([f2.id])
    log.undo()
    log.undo()
    first = log.redo()
    assert _pixels(asset, first) == _pixels(asset, v2)
    assert log.state().fixes[f1.id].state == "accepted"
    assert log.state().fixes[f2.id].state == "proposed"


def test_nothing_to_undo(asset: Asset) -> None:
    with pytest.raises(IssueError, match="nothing to undo"):
        IssueLog(asset).undo()


def test_reject_needs_reason_and_can_promote(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("too dark", author="script", kind="rule", rule="R-VAL-1")
    with pytest.raises(IssueError, match="reason"):
        log.reject_issue(issue.id, " ")
    log.reject_issue(issue.id, "night scene, dark on purpose", promote=True)
    got = log.issue(issue.id)
    assert (got.state, got.reason, got.promote) == (
        "rejected",
        "night scene, dark on purpose",
        True,
    )


def test_reject_fix_keeps_issue_open(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="ai")
    fix = log.propose_fix(issue.id, _img({(1, 1): RED}), by="ai")
    log.reject_fix(fix.id, "too bright")
    assert log.state().fixes[fix.id].state == "rejected"
    assert log.issue(issue.id).state == "open"
    with pytest.raises(IssueError, match="rejected"):
        log.accept([fix.id])


def test_request_and_reply_wait_on_ai(asset: Asset) -> None:
    log = IssueLog(asset)
    req = log.raise_issue(
        "Outline too thick", author="person", kind="request", target="ai",
        areas=[{"box": [0, 0, 2, 2]}],
    )  # fmt: skip
    assert [i.id for i in log.pending_for_ai()] == [req.id]
    log.propose_fix(req.id, _img({(0, 0): RED}), by="ai")
    assert log.pending_for_ai() == []
    log.reply(req.id, "Keep 5 strokes, just uneven", by="person")
    assert [i.id for i in log.pending_for_ai()] == [req.id]
    assert log.issue(req.id).replies[-1]["message"] == "Keep 5 strokes, just uneven"


def test_mark_fixed_for_outside_fix(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("hand-fix the sail", author="person")
    log.mark_fixed(issue.id)
    assert log.issue(issue.id).state == "fixed"
    with pytest.raises(IssueError, match="not open"):
        log.mark_fixed(issue.id)


def test_log_is_plain_jsonl_and_fix_images_png(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="script", kind="rule")
    fix = log.propose_fix(issue.id, _img({(1, 1): RED}), by="script")
    lines = (asset.path / "issues.jsonl").read_text().splitlines()
    assert [json.loads(line).get("event") for line in lines] == [None, "fix"]
    assert (asset.path / fix.image).is_file()


def test_validation(asset: Asset) -> None:
    log = IssueLog(asset)
    with pytest.raises(IssueError, match="author"):
        log.raise_issue("x", author="robot")
    with pytest.raises(IssueError, match="target"):
        log.raise_issue("x", author="person", target="human")
    issue = log.raise_issue("x", author="person")
    with pytest.raises(IssueError, match="size"):
        log.propose_fix(issue.id, Image.new("RGBA", (2, 2)), by="ai")
    with pytest.raises(IssueError, match="no fix"):
        log.accept(["f-missing"])
    with pytest.raises(IssueError, match="no issue"):
        log.reply("i-missing", "hi", by="person")


def _flag(rule: str) -> CheckResult:
    return CheckResult(check="orphans", rule=rule, status="fail", value=3, regions=((1, 1, 1, 1),))


def test_check_promoted_rejection_not_raised_again(asset: Asset) -> None:
    log = IssueLog(asset)
    [first] = raise_check_issues(log, "v001", [_flag("R-PIX-4")])
    assert raise_check_issues(log, "v001", [_flag("R-PIX-4")]) == []  # already open
    log.reject_issue(first.id, "dithered on purpose", promote=True, scope="category")
    assert raise_check_issues(log, "v001", [_flag("R-PIX-4")]) == []
    sibling = Asset.create(asset.project, "scenes/pier")
    sibling.add_version(_img())
    assert raise_check_issues(IssueLog(sibling), "v001", [_flag("R-PIX-4")]) == []
    other = Asset.create(asset.project, "props/crate")
    other.add_version(_img())
    assert len(raise_check_issues(IssueLog(other), "v001", [_flag("R-PIX-4")])) == 1
    rules = tomllib.loads((asset.project.root / "style" / "rules.toml").read_text())
    assert rules["promoted"] == [
        {"rule": "R-PIX-4", "scope": "category:scenes", "reason": "dithered on purpose"}
    ]


def test_rule_off_in_category_not_raised(asset: Asset) -> None:
    (asset.project.assets_dir / "scenes" / "category.toml").write_text('[checks]\n"R-X" = "off"\n')
    assert raise_check_issues(IssueLog(asset), "v001", [_flag("R-X")]) == []


def test_promote_needs_a_rule(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("too dark", author="ai", kind="critique")
    with pytest.raises(IssueError, match="rule"):
        log.reject_issue(issue.id, "no", promote=True)


def test_accept_many_keeps_alpha_and_small_changes(asset: Asset) -> None:
    log = IssueLog(asset)
    clear = log.raise_issue("hole", author="ai", kind="critique")
    tint = log.raise_issue("tint", author="ai", kind="critique")
    fa = log.propose_fix(clear.id, _img({(0, 0): (0, 0, 0, 0)}), by="ai")
    fb = log.propose_fix(tint.id, _img({(3, 3): (0, 0, 4, 255)}), by="ai")
    got = _pixels(asset, log.accept([fa.id, fb.id]))
    assert got[0] == (0, 0, 0, 0) and got[15] == (0, 0, 4, 255)
    assert got[1:15] == [BG] * 14


def test_pending_for_ai_follows_last_speaker(asset: Asset) -> None:
    log = IssueLog(asset)

    def pending() -> list[str]:
        return [i.id for i in log.pending_for_ai()]

    ask = log.raise_issue("x", author="person", kind="request", target="ai")
    assert pending() == [ask.id]
    log.reply(ask.id, "It is on purpose", by="ai")
    assert pending() == []  # answered without a fix: a listener must not spin on it
    log.reply(ask.id, "No, thinner", by="person")
    assert pending() == [ask.id]
    fix = log.propose_fix(ask.id, _img({(1, 1): RED}), by="ai")
    assert pending() == []
    log.reject_fix(fix.id, "too bright")
    assert pending() == [ask.id]
    (request,) = pending_requests(asset.project)
    assert request["rejected"] == [{"fix": fix.id, "reason": "too bright"}]
    assert next_step(asset).actor == "ai"
    log.accept([log.propose_fix(ask.id, _img({(1, 1): BLUE}), by="ai").id])
    log.undo()
    assert pending() == [] and next_step(asset).step == "decide"

    note = log.raise_issue("mine to fix", author="person")
    assert pending() == []
    log.reply(note.id, "please help", by="person")
    assert pending() == [note.id]
    log.mark_fixed(note.id)
    assert pending() == []


BAD_LINES = [
    "not json",
    "[]",
    '{"at": "x"}',
    '{"id": "i-1"}',
    '{"id": 7, "version": "v001", "author": "ai", "kind": "note", "message": "m"}',
    '{"id": "i-2", "version": "v001", "author": "x", "kind": "note", "message": "m"}',
    '{"id": "i-3", "version": "v001", "author": "ai", "kind": "note", "message": "m",'
    ' "areas": [{"box": "x"}]}',
    '{"id": "f-9", "event": "fix", "issue": "i-gone", "by": "ai", "image": "a", "base": "v001"}',
    '{"id": "i-gone", "event": "reply", "by": "ai", "message": "m"}',
    '{"id": "i-gone", "event": "fixed"}',
    '{"id": "gone", "event": "rejected"}',
    '{"id": "v009", "event": "accepted", "fixes": ["f-x"], "result_version": "v9", "before": "v"}',
    '{"id": "v009", "event": "undone", "result_version": "v010"}',
    '{"id": "v009", "event": "redone", "result_version": "v010"}',
    '{"id": "v009", "event": "dance"}',
]


def test_bad_issue_record(asset: Asset, monkeypatch: pytest.MonkeyPatch) -> None:
    log = IssueLog(asset)
    good = log.raise_issue("ok", author="person")
    clean = log.state()
    with log.file.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(BAD_LINES) + "\n")
    st = log.state()
    assert len(st.problems) == len(BAD_LINES)
    assert st.problems[0].startswith("scenes/harbour/issues.jsonl:2: line skipped")
    st.problems = []
    assert st == clean  # nothing half-applied
    log.reply(good.id, "still works", by="person")

    api = AppApi()
    api._project = asset.project
    assert api.list_assets()["ok"] and len(api.asset_detail(asset.rel)["problems"]) == 15

    root = asset.project.root
    listed = call_tool("issues", {"asset": asset.rel}, root)
    assert not listed["isError"] and len(listed["structuredContent"]["warnings"]) == 15
    for exc, code in ((PermissionError("no"), "io_error"), (KeyError("x"), "internal")):

        def broken(*_: Any, exc: Exception = exc) -> None:
            raise exc

        monkeypatch.setattr("pixelwright.mcp.server.run", broken)
        res = call_tool("issues", {"asset": asset.rel}, root)
        assert res["isError"] and res["structuredContent"]["error"]["code"] == code


def test_redo_after_new_accept(asset: Asset) -> None:
    log = IssueLog(asset)
    fixes = []
    for n in range(3):
        issue = log.raise_issue(str(n), author="ai")
        fixes.append(log.propose_fix(issue.id, _img({(n, 0): RED}), by="ai").id)
    log.accept([fixes[0]])
    log.accept([fixes[1]])
    log.undo()
    log.accept([fixes[2]])  # this empties what could be redone
    with pytest.raises(IssueError, match="nothing to redo"):
        log.redo()
    log.undo()
    version = log.redo()
    states = [log.state().fixes[f].state for f in fixes]
    assert states == ["accepted", "proposed", "accepted"]
    assert _pixels(asset, version)[:3] == [RED, BG, RED]
    log.undo()
    log.undo()
    assert _pixels(asset, asset.latest() or "") == _pixels(asset, "v001")


def test_undo_and_redo_refuse_to_drop_a_later_change(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="ai")
    log.accept([log.propose_fix(issue.id, _img({(0, 0): RED}), by="ai").id])
    v3 = asset.add_version(_img({(0, 0): RED, (3, 3): BLUE}))
    with pytest.raises(IssueError, match=f"cannot undo: {v3}"):
        log.undo()
    assert asset.latest() == v3 and log.issue(issue.id).state == "fixed"


def test_redo_refuses_to_drop_a_later_change(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="ai")
    log.accept([log.propose_fix(issue.id, _img({(0, 0): RED}), by="ai").id])
    log.undo()
    asset.add_version(_img({(3, 3): BLUE}))
    with pytest.raises(IssueError, match="cannot redo"):
        log.redo()


def test_prune_keeps_what_undo_and_open_fixes_need(asset: Asset) -> None:
    log = IssueLog(asset)
    for _ in range(3):
        asset.add_version(_img())
    a, b = (log.raise_issue(m, author="ai", version="v003") for m in "ab")
    fa = log.propose_fix(a.id, _img({(0, 0): RED}), by="ai", base="v003")
    fb = log.propose_fix(b.id, _img({(1, 0): RED}), by="ai", base="v003")
    v5 = log.accept([fa.id])
    asset.finish(v5)
    assert asset.prune() == ["v002"]
    log.undo()
    assert "v005" not in asset.prune()
    log.redo()
    assert _pixels(asset, log.accept([fb.id]))[:2] == [RED, RED]


def test_a_cut_last_line_does_not_swallow_the_next_record(asset: Asset) -> None:
    log = IssueLog(asset)
    issue = log.raise_issue("x", author="ai")
    fix = log.propose_fix(issue.id, _img({(0, 0): RED}), by="ai")
    with log.file.open("a", encoding="utf-8") as fh:
        fh.write('{"id": "i-cut", "vers')
    log.accept([fix.id])
    st = log.state()
    assert st.fixes[fix.id].state == "accepted" and len(st.done) == 1 and len(st.problems) == 1


def test_a_box_that_cannot_be_read_back_is_never_written(asset: Asset) -> None:
    log = IssueLog(asset)
    with pytest.raises(IssueError, match="4 numbers"):
        log.raise_issue("x", author="ai", areas=[{"box": [1, 2, 3]}])
    assert not log.file.exists()


def test_rejecting_one_fix_keeps_an_unanswered_reply(asset: Asset) -> None:
    log = IssueLog(asset)
    ask = log.raise_issue("x", author="person", kind="request", target="ai")
    a = log.propose_fix(ask.id, _img({(0, 0): RED}), by="ai")
    log.propose_fix(ask.id, _img({(0, 0): BLUE}), by="ai")
    log.reply(ask.id, "thinner", by="person")
    log.reject_fix(a.id, "too red")
    assert [i.id for i in log.pending_for_ai()] == [ask.id]


def test_a_second_fix_stays_with_the_person(asset: Asset) -> None:
    log = IssueLog(asset)
    ask = log.raise_issue("x", author="person", kind="request", target="ai")
    a, b = (log.propose_fix(ask.id, _img({(0, 0): c}), by="ai") for c in (RED, BLUE))
    log.reject_fix(a.id, "too red")
    assert log.pending_for_ai() == [] and next_step(asset).step == "decide"
    log.reject_fix(b.id, "too blue")
    assert [i.id for i in log.pending_for_ai()] == [ask.id]


def test_prune_keeps_the_other_fixes_of_a_reopened_issue(asset: Asset) -> None:
    log = IssueLog(asset)
    asset.add_version(_img())
    issue = log.raise_issue("x", author="ai", version="v002")
    a, b = (log.propose_fix(issue.id, _img({(n, 0): RED}), by="ai", base="v002") for n in range(2))
    asset.add_version(_img())
    log.accept([a.id])
    asset.prune()
    log.undo()
    assert _pixels(asset, log.accept([b.id]))[:2] == [BG, RED]


def test_bad_lines_stop_pruning_and_reach_the_listening_ai(
    asset: Asset, capsys: pytest.CaptureFixture[str]
) -> None:
    asset.add_version(_img())
    asset.add_version(_img())
    IssueLog(asset).file.write_text("[" * 100_000 + "\n", encoding="utf-8")
    assert asset.prune() == []
    root = ["--workspace", str(asset.project.root), "--json"]
    assert main(["requests", *root]) == 0
    assert len(json.loads(capsys.readouterr().out)["warnings"]) == 1
    assert "cannot be read" in hook_message(asset.project)
    assert main(["wait", "--timeout", "0", *root]) == 0
    assert "line skipped" in capsys.readouterr().err


_WRITER = """
import sys
from pathlib import Path
from pixelwright.asset import Asset
from pixelwright.issues import IssueLog
from pixelwright.project import load_project
asset = Asset(load_project(Path(sys.argv[1])), Path(sys.argv[2]))
print("ready", flush=True)
sys.stdin.readline()
for _ in range(20):
    IssueLog(asset).raise_issue("m" * 9000, author="ai")
for _ in range(100):
    asset.star(sys.argv[3])
    assert sys.argv[3] in asset.meta().starred
    asset.star(sys.argv[3], on=False)
    assert sys.argv[3] not in asset.meta().starred
asset.star(sys.argv[3])
"""


def test_several_programs_write_at_once_and_nothing_is_lost(asset: Asset) -> None:
    names = [asset.add_version(_img()) for _ in range(3)]
    args = [sys.executable, "-c", _WRITER, str(asset.project.root), str(asset.path)]
    writers = [
        subprocess.Popen([*args, n], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for n in names
    ]
    for w in writers:
        assert w.stdout is not None and w.stdout.readline() == "ready\n"
    for w in writers:  # all of them start before anybody is waited for
        assert w.stdin is not None
        w.stdin.write("go\n")
        w.stdin.flush()
    for w in writers:
        w.communicate(timeout=60)
        assert w.returncode == 0
    state = IssueLog(asset).state()
    assert len(state.issues) == 60 and not state.problems
    assert set(asset.meta().starred) == set(names)


def test_only_one_of_many_accepts_of_a_fix_wins(asset: Asset) -> None:
    log = IssueLog(asset)
    fix = log.propose_fix(log.raise_issue("x", author="ai").id, _img({(0, 0): RED}), by="ai").id
    before = len(asset.versions())

    def accept(_: int) -> bool:
        try:
            IssueLog(asset).accept([fix])
        except IssueError:
            return False
        return True

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(accept, range(8))) == 1
    assert len(asset.versions()) == before + 1


def test_the_log_is_folded_again_only_when_it_changes(
    asset: Asset, monkeypatch: pytest.MonkeyPatch
) -> None:
    IssueLog(asset).raise_issue("one", author="ai")
    first = IssueLog(asset).state()
    with monkeypatch.context() as m:
        m.setattr("pixelwright.issues._apply_record", None)  # a new fold would fail
        assert IssueLog(asset).state() is first
    IssueLog(asset).raise_issue("two", author="ai")
    assert len(IssueLog(asset).state().issues) == 2 and len(first.issues) == 1


def test_inputs_with_one_name_added_at_once_are_all_kept(asset: Asset, tmp_path: Path) -> None:
    sources = [tmp_path / str(n) / "a.png" for n in range(8)]
    for n, source in enumerate(sources):
        source.parent.mkdir()
        source.write_bytes(bytes([n]) * 100_000)
    with ThreadPoolExecutor(8) as pool:
        added = list(pool.map(asset.add_input, sources))
    assert {p.read_bytes() for p in added} == {s.read_bytes() for s in sources}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows allows 260 characters in all")
def test_an_asset_with_a_very_long_path_can_be_written(asset: Asset) -> None:
    deep = Asset.create(asset.project, "/".join("abc"[n] * 100 for n in range(3)))
    assert deep.add_version(_img()) == "v001"


@pytest.mark.skipif(sys.platform != "linux", reason="other systems have no such names")
def test_a_folder_name_that_is_not_text_can_be_written(asset: Asset) -> None:
    folder = asset.path.rename(asset.path.with_name(os.fsdecode(b"caf\xe9")))
    assert Asset(asset.project, folder).add_version(_img())
