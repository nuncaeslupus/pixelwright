"""Image providers on the v2 model: a provider is one more input source.

`generate` asks a provider for images, keeps each as an input of the asset and lets the
scripts normalise it into a version. `repaint` inpaints an issue's areas and proposes the
result as a fix. Settings come from `pixelwright.toml`: `[providers.<name>]` (provider
options), `[presets.<name>]` (preamble, negative, scale, params), `[defaults]` (provider
per kind) and `[budget] monthly_usd`. Every prompt carries the game's style kit
(`pixelwright.style`): palette, canvas, preamble, rules and reference images.
"""

from __future__ import annotations

import io
import secrets
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from pixelwright import flow
from pixelwright.asset import Asset, AssetError
from pixelwright.budget import Ledger, api_key, budget_guard
from pixelwright.core import providers as pv
from pixelwright.core.image import RGBImage
from pixelwright.core.providers.run import Guard
from pixelwright.io.png import encode_png
from pixelwright.issues import IssueError, IssueLog
from pixelwright.project import Project
from pixelwright.style import sentence, style_kit
from pixelwright.userconfig import CONFIG_FILE, config_dir, provider_settings

DEFAULT_SCALE = 4  # painters work at a multiple of the canvas; normalise brings it back


@dataclass
class GenerateResult:
    provider: str
    mode: str
    prompt: str
    request_hash: str
    seed: int | None = None  # what the pictures are cached under: ask with it to get them again
    estimate_usd: float = 0.0
    cost_usd: float = 0.0
    cache_hit: bool = False
    inputs: list[Path] = field(default_factory=list)
    versions: list[str] = field(default_factory=list)
    fix: str | None = None
    warnings: list[str] = field(default_factory=list)


def provider_config(project: Project, name: str, *, key: bool = True) -> dict[str, Any]:
    """The provider's settings; `key=False` (a dry run) skips the API key lookup.

    The project's `[providers.<name>]` goes over the person's own `config.toml`, except the
    address of a provider that takes a key: the key is sent there, so only the person sets it.
    """
    own = dict(project.extra.get("providers", {}).get(name, {}))
    if "base_url" in own and pv.needs_key(name):
        raise AssetError(
            f"[providers.{name}] base_url is not read from pixelwright.toml, because your API "
            f"key would be sent there. If you trust that address, set it in "
            f"{config_dir() / CONFIG_FILE}"
        )
    cfg = {**provider_settings(name), **own}
    if cfg.pop("enabled", True) is False:
        raise AssetError(f"provider {name} is disabled in pixelwright.toml")
    if name == "replay":
        cfg["folder"] = str(project.root / cfg.get("folder", "replay"))
    if pv.needs_key(name):
        cfg["api_key"] = api_key(project.root, name) if key else "dry-run"
    return cfg


def default_provider(project: Project, kind: str | None) -> str:
    defaults = project.extra.get("defaults", {})
    return str((kind and defaults.get(kind)) or defaults.get("provider") or "comfyui")


def _preset(project: Project, name: str) -> dict[str, Any]:
    return dict(project.extra.get("presets", {}).get(name, {}))


def _prompt(asset: Asset, preset: dict[str, Any], text: str) -> str:
    """Provider preamble, then the game's style kit, then the request."""
    if not text.strip() and not preset.get("preamble"):
        raise AssetError("say what to paint: a prompt, or a preamble in [presets.<provider>]")
    kit = style_kit(asset).prompt(int(preset.get("scale", DEFAULT_SCALE)))
    return " ".join(p for p in (sentence(preset.get("preamble", "")), kit, text.strip()) if p)


def _provider(asset: Asset, name: str | None, *, key: bool = True) -> tuple[str, pv.Provider]:
    name = name or default_provider(asset.project, asset.settings().kind)
    return name, pv.get(name, **provider_config(asset.project, name, key=key))


def _new_seed(provider: str) -> int | None:
    """Asking again without a seed paints another picture: a random seed, told in the result.
    `replay` has none, because it finds its recorded pictures by the request."""
    return None if provider == "replay" else secrets.randbelow(2**31 - 1000)  # some add 0..n


def generate(
    asset: Asset,
    prompt: str = "",
    *,
    provider: str | None = None,
    mode: str | None = None,
    init: str | None = None,
    n: int = 1,
    seed: int | None = None,
    size: tuple[int, int] | None = None,
    dry_run: bool = False,
    budget_override: bool = False,
    normalize: bool = True,
) -> GenerateResult:
    """Paint with a provider; each image becomes an input and then a normalised version.

    With no `seed` a random one is used and told in the result; the same request with the
    same seed comes from the cache, free. `init` is `input` (the newest input, the default
    when there is one), `none`, or a version name.
    """
    project = asset.project
    name, prov = _provider(asset, provider, key=not dry_run)
    preset = _preset(project, name)
    text = _prompt(asset, preset, prompt)
    seed = _new_seed(name) if seed is None else seed
    init_path: Path | None = None
    if init not in (None, "input", "none"):
        init_path = asset.version_path(str(init))
    elif init != "none" and mode in (None, "img2img", "edit") and asset.inputs():
        init_path = asset.inputs()[-1]
    mode = mode or ("img2img" if init_path is not None else "txt2img")
    if mode == "txt2img":
        init_path = None
    if mode == "inpaint":
        raise AssetError("inpaint repaints an issue: pass the issue instead")
    canvas = asset.settings().canvas
    scale = int(preset.get("scale", DEFAULT_SCALE))
    kit = style_kit(asset)
    req = pv.GenRequest(
        mode=mode,
        prompt=text,
        negative=str(preset.get("negative", "")),
        size=size or (canvas["width"] * scale, canvas["height"] * scale),
        init_image=init_path,
        references=kit.references[: prov.capabilities.n_references],
        palette=kit.colors if kit.colors and prov.capabilities.palette_input else None,
        seed=seed,
        n=n,
        params=dict(preset.get("params", {})),
    )
    pv.check_capability(prov, req)
    out = GenerateResult(name, mode, text, pv.request_hash(name, req), seed)
    if dry_run:
        out.estimate_usd = prov.estimate(req).usd
        return out
    guard = None if budget_override else budget_guard(project.root, project.extra)
    result = _paid_run(asset, prov, req, guard, out)
    with tempfile.TemporaryDirectory() as tmp:
        for i, data in enumerate(result.images, 1):
            src = Path(tmp) / f"{name}-{result.request_hash[:8]}-{i}.png"
            src.write_bytes(_png(data))
            out.inputs.append(asset.add_input(src))
    for path in out.inputs if normalize else []:
        res = flow.normalize(asset, path)
        flow.run_checks(asset, res.version)
        out.versions.append(res.version)
        out.warnings += res.warnings
    return out


def _paid_run(
    asset: Asset, prov: pv.Provider, req: pv.GenRequest, guard: Guard | None, out: GenerateResult
) -> pv.GenResult:
    """Call the provider and write the cost down at once: whatever fails later, the money
    is spent and the monthly budget must know."""
    root = asset.project.root
    result = pv.run(prov, req, pv.Cache(root / "cache"), guard)
    Ledger(root).record(prov.name, result, asset=asset.rel)
    out.cost_usd = 0.0 if result.cache_hit else result.cost.usd
    out.cache_hit = result.cache_hit
    out.warnings += result.warnings
    return result


def _png(data: bytes) -> bytes:
    """Re-encode whatever the provider sent as an RGBA PNG."""
    with Image.open(io.BytesIO(data)) as im:
        rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    return encode_png(RGBImage.from_array(rgba))


def _areas_mask(areas: list[dict[str, Any]], shape: tuple[int, int]) -> np.ndarray:
    if not areas:
        return np.ones(shape, dtype=bool)
    on = np.zeros(shape, dtype=bool)
    for area in areas:
        x, y, w, h = (int(v) for v in area["box"])
        on[y : y + h, x : x + w] = True
    return on


def repaint(
    asset: Asset,
    issue_id: str,
    prompt: str = "",
    *,
    provider: str | None = None,
    seed: int | None = None,
    dry_run: bool = False,
    budget_override: bool = False,
) -> GenerateResult:
    """Inpaint the areas of an issue on its version and propose the result as a fix.

    An issue that is not open is refused before anything is sent."""
    project = asset.project
    log = IssueLog(asset)
    issue = log.issue(issue_id)
    if issue.state != "open":
        raise IssueError(f"issue {issue_id} is {issue.state}")
    with Image.open(asset.version_path(issue.version)) as im:
        base = np.asarray(im.convert("RGBA"), dtype=np.uint8)
    h, w = base.shape[:2]
    latest = asset.latest() or issue.version
    with Image.open(asset.version_path(latest)) as im:
        if im.size != (w, h):
            raise IssueError(
                f"issue {issue_id} is on {issue.version} ({w}x{h}), but {latest} is "
                f"{im.width}x{im.height}: raise it again on {latest}"
            )
    region = _areas_mask(issue.areas, (h, w))
    name, prov = _provider(asset, provider, key=not dry_run)
    preset = _preset(project, name)
    text = _prompt(asset, preset, prompt or issue.message)
    seed = _new_seed(name) if seed is None else seed
    scale = int(preset.get("scale", DEFAULT_SCALE))
    big = np.repeat(np.repeat(base, scale, axis=0), scale, axis=1)
    big_mask = np.repeat(np.repeat(region, scale, axis=0), scale, axis=1)
    with tempfile.TemporaryDirectory() as tmp:
        init, mask = Path(tmp) / "init.png", Path(tmp) / "mask.png"
        init.write_bytes(encode_png(RGBImage.from_array(big)))
        white = np.where(big_mask[..., None], 255, 0).astype(np.uint8).repeat(3, axis=2)
        mask.write_bytes(encode_png(RGBImage.from_array(white)))
        req = pv.GenRequest(
            mode="inpaint",
            prompt=text,
            negative=str(preset.get("negative", "")),
            size=(w * scale, h * scale),
            init_image=init,
            mask=mask,
            seed=seed,
            params=dict(preset.get("params", {})),
        )
        pv.check_capability(prov, req)
        out = GenerateResult(name, "inpaint", text, pv.request_hash(name, req), seed)
        if dry_run:
            out.estimate_usd = prov.estimate(req).usd
            return out
        guard = None if budget_override else budget_guard(project.root, project.extra)
        result = _paid_run(asset, prov, req, guard, out)
    painted = Image.open(io.BytesIO(result.images[0])).convert("RGBA")
    if painted.size != (w * scale, h * scale):
        painted = painted.resize((w * scale, h * scale), Image.Resampling.NEAREST)
    cells = np.asarray(painted)[scale // 2 :: scale, scale // 2 :: scale]
    merged = base.copy()
    merged[region] = cells[region]
    image = Image.fromarray(merged, "RGBA")
    out.fix = log.propose_fix(issue_id, image, by="ai", base=issue.version).id
    return out
