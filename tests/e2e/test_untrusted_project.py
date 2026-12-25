"""A project from someone else must not run anything in the app window."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PIL import Image

from pixelwright.app.api import AppApi
from pixelwright.asset import Asset
from pixelwright.files import append_jsonl
from pixelwright.issues import IssueLog
from pixelwright.project import Project

EVIL = '"\'><img src=x onerror="window.hit=1"><script>window.hit=1</script>'


def test_untrusted_project_runs_no_script(
    app_project: Project, open_app: Callable[[AppApi], Any]
) -> None:
    asset = Asset(app_project, app_project.assets_dir / "scenes" / "harbour")
    log = IssueLog(asset)
    image = log.propose_fix(
        log.raise_issue("x", author="ai").id, Image.new("RGBA", (32, 18)), by="ai"
    ).image
    append_jsonl(log.file, {"id": f"i{EVIL}", "version": f"v001{EVIL}", "author": "ai",
                            "kind": EVIL, "message": EVIL})  # fmt: skip
    append_jsonl(log.file, {"id": f"f{EVIL}", "event": "fix", "issue": f"i{EVIL}", "by": "ai",
                            "image": image, "base": "v001"})  # fmt: skip
    append_jsonl(log.file, {"id": f"i{EVIL}", "event": "reply", "by": "ai", "message": EVIL})
    append_jsonl(log.file, {"id": EVIL, "event": EVIL})
    meta = asset.meta()
    meta.problem = EVIL
    asset.save_meta(meta)
    page = open_app(AppApi(app_project.root))
    page.get_by_role("button", name="Open scenes/harbour").click()
    page.locator(".issue").nth(1).click()
    page.locator(".issue .pick").nth(1).click()  # the odd id still works as an id
    page.wait_for_timeout(200)
    assert page.locator("img[src=x]").count() == 0
    assert page.evaluate("window.hit") is None


def test_untrusted_project_page_blocks_inline_handlers(
    app_project: Project, open_app: Callable[[AppApi], Any]
) -> None:
    # the second wall: were a value ever left unescaped, the page's policy stops its script
    page = open_app(AppApi(app_project.root))
    page.get_by_role("button", name="Open scenes/harbour").wait_for()
    page.evaluate("(html) => { document.getElementById('view').innerHTML = html; }", EVIL)
    page.wait_for_timeout(200)
    assert page.evaluate("window.hit") is None
