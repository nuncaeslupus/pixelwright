import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import lupa
import numpy as np
import pytest
from PIL import Image

from pixelwright.asset import Asset, open_asset
from pixelwright.io.aseprite_cli import ENV_BINARY, find_aseprite
from pixelwright.project import init_project, load_project

SCRIPTS = Path(__file__).resolve().parents[2] / "plugin" / "aseprite" / "scripts"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    project = init_project(tmp_path / "art")
    Asset.create(project, "sprites/hero")
    rgba = np.zeros((8, 8, 4), np.uint8)
    rgba[2:6, 2:6] = (200, 40, 40, 255)
    Image.fromarray(rgba, "RGBA").save(tmp_path / "hero.png")
    return project.root


def _run_script(
    script: str, params: dict[str, str], sprite: Path | None = None
) -> subprocess.CompletedProcess[str]:
    args = [str(sprite)] if sprite else []
    for key, value in params.items():
        args += ["--script-param", f"{key}={value}"]
    cmd = [str(find_aseprite()), "--batch", *args, "--script", str(SCRIPTS / script)]
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)


def _helpers(separator: str) -> Any:
    """`pixelwright.lua` in a plain Lua, with only what it reads from Aseprite at load."""
    lua = lupa.LuaRuntime()
    lua.globals().app = lua.table_from({"fs": lua.table_from({"pathSeparator": separator})})
    return lua, lua.execute((SCRIPTS / "pixelwright.lua").read_text(encoding="utf-8"))


def _command(separator: str, args: list[str], **params: str) -> str:
    lua, helpers = _helpers(separator)
    return str(helpers.command(lua.table_from(args), lua.table_from(params)))


@pytest.mark.skipif(sys.platform == "win32", reason="runs sh")
def test_lua_command_reaches_the_program_whole_in_sh() -> None:
    show = "import json, sys; print(json.dumps(sys.argv[1:]))"
    args = ["-c", show, "it's $HOME `x`", 'a "b" %PATH% \\']
    line = _command("/", args, pw=sys.executable, workspace="/my art")
    out = subprocess.run(["sh", "-c", line], check=True, capture_output=True, text=True).stdout
    assert json.loads(out) == [*args[2:], "--workspace", "/my art", "--json"]


def test_lua_command_expands_the_home_folder() -> None:
    assert _command("/", ["show"], pw="~/my bin/pw") == "~/'my bin/pw' 'show' --json"


def test_lua_command_is_quoted_for_cmd_on_windows() -> None:
    line = _command("\\", ["add", "a & b's", "C:\\my art\\"], pw="", workspace="D:\\x")
    assert line == ('""pw" "add" "a & b\'s" "C:\\my art\\\\" --workspace "D:\\x" --json"')
    for bad in ("100%", 'say "hi"', "two\nlines"):
        with pytest.raises(lupa.LuaError, match="cannot pass"):
            _command("\\", ["add", bad])


def test_missing_binary_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_BINARY, "/nonexistent/aseprite")
    assert find_aseprite() is None


def _pw_path() -> str:
    """The `pw` the Lua helpers shell out to; under `uv run` it is the venv one."""
    pw = shutil.which("pw")
    assert pw is not None
    return pw


needs_aseprite = pytest.mark.skipif(find_aseprite() is None, reason="no Aseprite binary")


def _params(project: Path, asset: str = "sprites/hero") -> dict[str, str]:
    return {"asset": asset, "workspace": str(project), "pw": _pw_path()}


@needs_aseprite
def test_send_to_pixelwright_adds_a_version(project: Path) -> None:
    done = _run_script("send_to_pixelwright.lua", _params(project),
                                   project.parent / "hero.png")  # fmt: skip
    # Aseprite exits 0 on a swallowed script error, so check what the script printed too.
    assert "pixelwright: sprites/hero v001" in done.stdout
    asset = open_asset(load_project(project), project / "assets" / "sprites" / "hero")
    assert asset.versions() == ["v001"]


@needs_aseprite
def test_load_version_opens_the_latest_version(project: Path) -> None:
    asset = open_asset(load_project(project), project / "assets" / "sprites" / "hero")
    with Image.open(project.parent / "hero.png") as im:
        asset.add_version(im.convert("RGBA"))
    done = _run_script("load_version.lua", _params(project))
    assert "pixelwright: opened sprites/hero v001" in done.stdout


@needs_aseprite
def test_a_failing_script_exits_non_zero(project: Path) -> None:
    with pytest.raises(subprocess.CalledProcessError) as exc:
        _run_script("load_version.lua", _params(project, "nosuch/asset"))
    assert "no_asset" in exc.value.stdout
