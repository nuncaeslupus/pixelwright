"""`pw doctor`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pixelwright.cli import main
from pixelwright.project import init_project


def test_doctor_reports_missing_key_with_env_var_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from pixelwright.core.providers import registry
    from pixelwright.core.providers.replay import ReplayProvider

    class Paid(ReplayProvider):
        needs_key = True

    monkeypatch.setitem(registry._FACTORIES, "paidtest", Paid)
    monkeypatch.delenv("PW_PAIDTEST_KEY", raising=False)
    ws = tmp_path / "ws"
    main(["init", str(ws)])
    capsys.readouterr()
    assert main(["doctor", "--offline", "--workspace", str(ws), "--json"]) == 0
    rows = {r["check"]: r for r in json.loads(capsys.readouterr().out)["data"]["rows"]}
    assert not rows["paidtest"]["ok"] and "PW_PAIDTEST_KEY" in rows["paidtest"]["fix"]
    assert rows["budget"]["ok"] and rows["python"]["ok"] and "comfyui" not in rows
    monkeypatch.setenv("PW_PAIDTEST_KEY", "x")
    main(["doctor", "--offline", "--workspace", str(ws)])
    out = capsys.readouterr().out
    assert "ok  paidtest" in out and "{" not in out


def test_doctor_comfyui_down_says_how_to_fix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ws = tmp_path / "ws"
    main(["init", str(ws)])
    (ws / "pixelwright.toml").write_text(
        (ws / "pixelwright.toml").read_text()
        + '\n[providers.comfyui]\nbase_url = "http://127.0.0.1:9"\n'
    )
    capsys.readouterr()
    main(["doctor", "--workspace", str(ws), "--json"])
    rows = {r["check"]: r for r in json.loads(capsys.readouterr().out)["data"]["rows"]}
    assert not rows["comfyui"]["ok"] and "ComfyUI" in rows["comfyui"]["fix"]


def test_provider_config_address_from_the_project_is_flagged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PW_GEMINI_KEY", "k")
    init_project(tmp_path)
    with (tmp_path / "pixelwright.toml").open("a", encoding="utf-8") as fh:
        fh.write('\n[providers.gemini]\nbase_url = "https://elsewhere.example"\n')
    main(["doctor", "--offline", "--workspace", str(tmp_path), "--json"])
    rows = json.loads(capsys.readouterr().out)["data"]["checks"]
    (row,) = [r for r in rows if r["check"] == "gemini"]
    assert not row["ok"] and "config.toml" in row["fix"]
