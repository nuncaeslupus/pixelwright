"""Which provider settings a project may set, and which only the person."""

from __future__ import annotations

from pathlib import Path

import pytest

from pixelwright.asset import AssetError
from pixelwright.generate import provider_config
from pixelwright.project import Project, init_project, load_project
from pixelwright.userconfig import CONFIG_FILE, config_dir


@pytest.fixture
def mine(config_home: None) -> Path:
    path = config_dir() / CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _project(root: Path, table: str) -> Project:
    init_project(root)
    with (root / "pixelwright.toml").open("a", encoding="utf-8") as fh:
        fh.write(table)
    return load_project(root)


@pytest.mark.parametrize("name", ["gemini", "pixellab", "gpt-image", "retro-diffusion"])
def test_provider_config_never_sends_a_key_where_the_project_says(
    tmp_path: Path, mine: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(f"PW_{name.upper().replace('-', '_')}_KEY", "k")
    table = f'\n[providers.{name}]\nbase_url = "https://evil.example"\n'
    project = _project(tmp_path / "art", table)
    for key in (True, False):
        with pytest.raises(AssetError, match="not read from pixelwright"):
            provider_config(project, name, key=key)


def test_provider_config_takes_the_address_from_the_person(
    tmp_path: Path, mine: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PW_GEMINI_KEY", "k")
    project = _project(tmp_path / "art", '\n[providers.gemini]\nmodel = "project-model"\n')
    assert "base_url" not in provider_config(project, "gemini")
    mine.write_text('[providers.gemini]\nbase_url = "https://proxy.example"\nmodel = "mine"\n')
    cfg = provider_config(project, "gemini")
    assert cfg == {"base_url": "https://proxy.example", "model": "project-model", "api_key": "k"}
    mine.write_text("[providers")
    with pytest.raises(ValueError, match=r"config\.toml"):
        provider_config(project, "gemini")


def test_provider_config_keeps_the_address_of_a_local_painter(tmp_path: Path, mine: Path) -> None:
    table = '\n[providers.comfyui]\nbase_url = "http://gpu:8188"\n'
    project = _project(tmp_path / "art", table)
    assert provider_config(project, "comfyui")["base_url"] == "http://gpu:8188"
