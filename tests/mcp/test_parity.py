import io
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from pixelwright.asset import Asset
from pixelwright.cli import REGISTRY, build_parser, main
from pixelwright.cli.registry import ANY, Command
from pixelwright.core.image import RGBImage
from pixelwright.io.png import write_png
from pixelwright.issues import IssueLog
from pixelwright.mcp import handle, serve, tools
from pixelwright.project import load_project


def _cli_params(name: str) -> set[str]:
    sub = next(a for a in build_parser()._actions if a.dest == "command")
    parser = sub.choices[name]  # type: ignore[index]
    return {a.dest for a in parser._actions if a.dest not in ("help", "json")}


def _offered() -> dict[str, Command]:
    return {name: cmd for name, cmd in REGISTRY.items() if ANY not in cmd.person}


def test_every_cli_command_has_matching_mcp_tool() -> None:
    listed = {t["name"]: t for t in tools()}
    assert set(REGISTRY) - set(listed) == {"finish", "undo", "redo"}  # for the person only
    assert set(listed) == set(_offered())
    for name, cmd in _offered().items():
        schema = listed[name]["inputSchema"]
        assert set(schema["properties"]) == _cli_params(name)
        assert set(schema["required"]) == {p.name for p in cmd.params if p.required}
        for p in cmd.params:
            prop = schema["properties"][p.name]
            enum = prop.get("items", prop).get("enum")
            choices = [c for c in p.choices if p.name != "action" or c not in cmd.person]
            if p.name == "by" and "person" in choices:
                choices = ["ai"]
            assert enum == (choices or None)


def call(ws: Path, name: str, **arguments: Any) -> dict[str, Any]:
    msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    reply = handle(msg, ws)
    assert reply is not None
    result: dict[str, Any] = reply["result"]
    return result


def test_tools_call_returns_envelope(tmp_path: Path) -> None:
    ws = tmp_path / "art"
    assert call(ws, "init")["structuredContent"]["ok"]
    rgba = np.zeros((12, 16, 4), np.uint8)
    rgba[..., 3] = 255
    write_png(tmp_path / "src.png", RGBImage(rgba))
    added = call(ws, "add", asset="sprites/hero", **{"from": str(tmp_path / "src.png")})
    assert not added["isError"] and added["structuredContent"]["command"] == "add"
    assert added["content"][0]["type"] == "text"
    bad = call(ws, "palette", action="sepia")
    assert bad["isError"] and bad["structuredContent"]["error"]["code"] == "usage"
    missing = call(ws, "check", asset="sprites/ghost")
    assert missing["isError"] and missing["structuredContent"]["error"]["code"] == "no_asset"


def test_stdio_protocol() -> None:
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "x"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "nope"},
    ]
    out = io.StringIO()
    serve(io.StringIO("\n".join(json.dumps(m) for m in lines) + "\nnot json\n"), out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3, None]
    assert replies[0]["result"]["protocolVersion"] == "x"
    assert len(replies[1]["result"]["tools"]) == len(_offered())
    assert replies[2]["error"]["code"] == -32601 and replies[3]["error"]["code"] == -32700


def test_an_ai_signs_as_ai_and_cannot_decide(tmp_path: Path) -> None:
    ws = tmp_path / "art"
    call(ws, "init")
    asset = Asset.create(load_project(ws), "props/crate")
    asset.add_version(Image.new("RGBA", (4, 4), (0, 0, 0, 255)))
    log = IssueLog(asset)
    raised = call(ws, "issues", asset="props/crate", action="raise", message="too dark")
    issue = raised["structuredContent"]["data"]["issue"]
    assert issue["author"] == "ai"
    fix = log.propose_fix(issue["id"], Image.new("RGBA", (4, 4), (9, 9, 9, 255)), by="ai").id
    for name, args in (
        ("fix", {"action": "accept", "ids": [fix]}),
        ("fix", {"action": "reject", "ids": [fix], "reason": "no"}),
        ("issues", {"action": "reject", "id": issue["id"], "message": "no"}),
        ("issues", {"action": "mark-fixed", "id": issue["id"]}),
        ("finish", {}),
        ("undo", {}),
        ("redo", {}),
    ):
        env = call(ws, name, asset="props/crate", **args)["structuredContent"]
        assert env["error"]["code"] == "person_only", (name, args)
    for action in (None, "", "accept"):  # a missing action never decides anything
        call(ws, "issues", asset="props/crate", action=action, id=issue["id"], message="x")
        call(ws, "fix", asset="props/crate", action=action, ids=[fix])
    assert log.issue(issue["id"]).state == "open"
    signed = call(ws, "issues", asset="props/crate", action="raise", message="x", by="person")
    assert signed["structuredContent"]["error"]["code"] == "usage"
    assert asset.latest() == "v001" and log.state().fixes[fix].state == "proposed"


def test_by_ai_cannot_decide_on_the_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = str(tmp_path)
    call(tmp_path, "init")
    for argv in (
        ["fix", "props/crate", "accept", "--ids", "f-1"],
        ["issues", "props/crate", "reject", "--id", "i-1"],
    ):
        assert main([*argv, "--by", "ai", "--workspace", root, "--json"]) != 0
        assert json.loads(capsys.readouterr().out)["error"]["code"] == "person_only"
