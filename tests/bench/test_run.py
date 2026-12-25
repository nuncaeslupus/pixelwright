"""`pw bench run`: estimate first, spend only with --yes, resumable."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest

from pixelwright.asset import list_assets
from pixelwright.cli import main
from pixelwright.fixtures import tour
from pixelwright.io.png import encode_png
from pixelwright.project import load_project

MATRIX = """schema: pixelwright/bench-matrix@1
name: try
providers: [{providers}]
chains:
  full: [snap, quantize, clean]
  light: [snap]
samples: 2
briefs:
  - id: dusk
    prompt: a house on a hill at dusk
"""


def _pw(ws: Path, capsys: pytest.CaptureFixture[str], *args: str) -> dict[str, Any]:
    code = main([*args, "--workspace", str(ws), "--json"])
    out: dict[str, Any] = json.loads(capsys.readouterr().out)
    out["exit"] = code
    return out


@pytest.fixture
def ws(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    root = tmp_path / "ws"
    _pw(root, capsys, "init")
    (root / "replay").mkdir()
    (root / "replay" / "a.png").write_bytes(encode_png(tour.painted()))
    return root


def _matrix(tmp_path: Path, providers: str) -> str:
    path = tmp_path / "matrix.yaml"
    path.write_text(MATRIX.format(providers=providers), encoding="utf-8")
    return str(path)


def test_bench_run_refuses_without_yes_and_shows_estimate(
    ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("bench sent a request before --yes")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    matrix = _matrix(tmp_path, "replay, gemini")
    code = main(["bench", "run", "--matrix", matrix, "--workspace", str(ws)])
    text = capsys.readouterr().out
    assert code == 0 and "Nothing sent" in text and "total" in text  # estimate_shown_before_send
    out = _pw(ws, capsys, "bench", "run", "--matrix", matrix)
    rows = {r["provider"]: r for r in out["data"]["rows"]}
    assert out["data"]["sent"] == 0 and rows["gemini"]["usd"] == pytest.approx(0.078)
    assert rows["gemini"]["problem"] and not rows["replay"]["problem"]
    assert list_assets(load_project(ws)) == [] and not (ws / "cost.jsonl").exists()
    refused = _pw(ws, capsys, "bench", "run", "--matrix", matrix, "--yes")
    assert refused["exit"] != 0 and refused["error"]["code"] == "not_ready"


def test_bench_run_on_project(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    matrix = _matrix(tmp_path, "replay")
    out = _pw(ws, capsys, "bench", "run", "--matrix", matrix, "--yes")
    assert out["exit"] == 0, out
    scores = json.loads((ws / "benchmarks" / "try" / "scores.json").read_text())
    assert len(scores) == 4  # 1 brief x 1 provider x 2 samples x 2 chains
    assert {s["chain"] for s in scores} == {"full", "light"} and all("checks" in s for s in scores)
    again = _pw(ws, capsys, "bench", "run", "--matrix", matrix, "--yes")
    assert again["exit"] == 0 and again["data"]["sent"] == 4
    project = load_project(ws)
    assert [a.rel for a in list_assets(project)] == ["bench/dusk/replay"]
    assert all(
        (ws / "assets" / s["asset"] / "versions" / f"{s['version']}.png").is_file() for s in scores
    )


def test_shipped_matrix_loads() -> None:
    from pixelwright.bench.matrix import load_matrix

    m = load_matrix(Path(__file__).parents[2] / "benchmarks" / "matrix.yaml")
    assert len(m.briefs) == 3 and len(m.chains) == 2 and m.samples == 3 and m.max_usd == 20


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("name: try", "name: ../out", "letters, digits"),
        ("name: try", "name: a/b", "letters, digits"),
        ("name: try", 'name: ""', "letters, digits"),
        ("name: try", "name:", "letters, digits"),
        ("    prompt:", "    canvas: wide\n    prompt:", "brief dusk: canvas must be WxH"),
        ("    prompt:", "    canvas: 0x90\n    prompt:", "brief dusk: canvas must be WxH"),
        ("    prompt: a house on a hill at dusk\n", "", "an id and a prompt"),
        ("briefs:\n", "briefs:\n  - {id: Dusk, prompt: x}\n", "two briefs share a folder"),
    ],
)
def test_matrix_fields(
    ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], old: str, new: str, message: str
) -> None:
    path = Path(_matrix(tmp_path, "replay"))
    path.write_text(path.read_text().replace(old, new))
    env = _pw(ws, capsys, "bench", "run", "--matrix", str(path))
    assert not env["ok"] and message in env["error"]["message"]


def test_matrix_fields_name_option_is_a_folder_name(
    ws: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _pw(ws, capsys, "bench", "rank", "--name", "../assets")
    assert not env["ok"] and "letters, digits" in env["error"]["message"]
