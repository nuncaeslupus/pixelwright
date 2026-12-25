"""`pw generate` from the command line."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, ClassVar

import pytest
from PIL import Image

from pixelwright import generate
from pixelwright.asset import Asset
from pixelwright.budget import Ledger
from pixelwright.cli import main
from pixelwright.core import providers as pv
from pixelwright.core.providers import registry
from pixelwright.issues import IssueError, IssueLog
from pixelwright.project import load_project


def test_dry_run_needs_no_api_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PW_PIXELLAB_KEY", raising=False)
    art = tmp_path / "art"
    assert main(["init", str(art)]) == 0
    Asset.create(load_project(art), "sprites/hero")
    capsys.readouterr()
    argv = [
        "generate",
        "sprites/hero",
        "--provider",
        "pixellab",
        "--prompt",
        "a knight",
        "--size",
        "64x64",
    ]
    code = main([*argv, "--dry-run", "--workspace", str(art), "--json"])
    env = json.loads(capsys.readouterr().out)
    assert code == 0, env
    assert env["data"]["request_hash"] and env["data"]["estimate_usd"] > 0
    assert not (art / ".pixelwright" / "secrets.toml").exists()


class Paid:
    """A painter that costs money and remembers its calls."""

    name = "paid"
    needs_key = False
    capabilities = pv.Capabilities(
        modes=("txt2img", "img2img", "inpaint"), max_n=4, max_size=(4096, 4096)
    )
    calls: ClassVar[list[pv.GenRequest]] = []

    def __init__(self, **_: Any) -> None: ...

    def estimate(self, req: pv.GenRequest) -> pv.Cost:
        return pv.Cost(0.25 * req.n, req.n)

    def generate(self, req: pv.GenRequest) -> pv.GenResult:
        self.calls.append(req)
        buf = io.BytesIO()
        Image.new("RGB", req.size, (200, 10, 10)).save(buf, format="PNG")
        return pv.GenResult([buf.getvalue()], {}, pv.Cost(0.25), "paid-1")


@pytest.fixture
def paid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Asset:
    monkeypatch.setattr(Paid, "calls", [])
    monkeypatch.setitem(registry._FACTORIES, "paid", Paid)
    assert main(["init", str(tmp_path / "art")]) == 0
    asset = Asset.create(load_project(tmp_path / "art"), "sprites/hero")
    asset.add_version(Image.new("RGBA", (16, 16), (0, 0, 0, 255)))
    return asset


def test_repaint_dry_run_sends_nothing(paid: Asset, capsys: pytest.CaptureFixture[str]) -> None:
    issue = IssueLog(paid).raise_issue("redo", author="person")
    argv = ["generate", paid.rel, "--provider", "paid", "--issue", issue.id, "--json",
            "--workspace", str(paid.project.root)]  # fmt: skip
    capsys.readouterr()
    assert main([*argv, "--dry-run"]) == 0
    env = json.loads(capsys.readouterr().out)
    assert env["data"]["estimate_usd"] == 0.25 and env["data"]["fix"] is None
    assert main([*argv[:6], *argv[7:], "--dry-run"]) == 0
    assert "about 0.25 USD" in capsys.readouterr().out
    assert Paid.calls == [] and IssueLog(paid).issue(issue.id).fixes == []

    IssueLog(paid).mark_fixed(issue.id)
    assert main(argv) != 0
    assert "is fixed" in json.loads(capsys.readouterr().out)["error"]["message"]
    assert Paid.calls == []


def test_repaint_of_an_older_version_keeps_later_changes(paid: Asset) -> None:
    log = IssueLog(paid)
    issue = log.raise_issue("redo", author="person", areas=[{"box": [0, 0, 2, 2]}])
    later = Image.new("RGBA", (16, 16), (0, 0, 0, 255))
    later.putpixel((9, 9), (0, 255, 0, 255))
    paid.add_version(later)
    fix = generate.repaint(paid, issue.id, provider="paid").fix
    assert fix and log.state().fixes[fix].base == "v001"
    with Image.open(paid.version_path(log.accept([fix]))) as im:
        assert im.getpixel((9, 9)) == (0, 255, 0, 255) and im.getpixel((1, 1)) == (200, 10, 10, 255)


def test_repaint_refuses_a_version_of_another_size_before_paying(paid: Asset) -> None:
    log = IssueLog(paid)
    issue = log.raise_issue("redo", author="person")
    fix = log.propose_fix(issue.id, Image.new("RGBA", (16, 16), (9, 9, 9, 255)), by="ai")
    paid.add_version(Image.new("RGBA", (8, 8), (0, 0, 0, 255)))
    with pytest.raises(IssueError, match="16x16"):
        generate.repaint(paid, issue.id, provider="paid")
    assert Paid.calls == []
    with pytest.raises(IssueError, match="another size"):
        log.accept([fix.id])
    assert paid.latest() == "v002"


def test_cost_recorded_when_normalise_fails(paid: Asset, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise ValueError("no grid")

    monkeypatch.setattr("pixelwright.flow.normalize", broken)
    with pytest.raises(ValueError, match="no grid"):
        generate.generate(paid, "a knight", provider="paid")
    issue = IssueLog(paid).raise_issue("redo", author="person")
    monkeypatch.setattr(IssueLog, "propose_fix", broken)
    with pytest.raises(ValueError, match="no grid"):
        generate.repaint(paid, issue.id, provider="paid")
    rows = Ledger(paid.project.root).rows()
    assert [(r["asset"], r["cost_usd"]) for r in rows] == [("sprites/hero", 0.25)] * 2


def test_a_full_disk_does_not_lose_paid_images(
    paid: Asset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(pv.Cache, "put", full)
    res = generate.generate(paid, "a knight", provider="paid", normalize=False)
    assert len(res.inputs) == 1 and "disk full" in res.warnings[0]
    assert Ledger(paid.project.root).rows()[0]["cost_usd"] == 0.25
