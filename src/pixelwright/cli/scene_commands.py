"""`pw scene`: scenes built in layers (spec `status/m7/spec.md`)."""

from __future__ import annotations

import json
import time
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image

from pixelwright import guided
from pixelwright import scene as sc
from pixelwright import scene_layers as sl
from pixelwright.cli.flow_commands import _guard, _project
from pixelwright.cli.registry import Outcome, Param, PwError, command
from pixelwright.guided import build as gd
from pixelwright.guided import styles
from pixelwright.guided.look import LOOK, with_look

if TYPE_CHECKING:
    from pixelwright.guided.maps import Maps  # needs [scene3d]

# What each action takes besides the scene's name.
USES: dict[str, tuple[str, ...]] = {
    "new": ("background", "horizon", "door", "camera"),
    "analyze": ("apply",),
    "scale": ("at",),
    "sizes": ("near", "far"),
    "prompt": ("at", "height"),
    "compose": ("state", "frame", "gif", "viewport", "no_shadows", "guides"),
    "layers": ("zoom",),
    "maps": ("compare",),
    "build": ("from",),
    "desk": ("look",),
}
ACTIONS = (
    "new", "show", "analyze", "scale", "sizes", "prompt", "compose", "layers", "maps", "pixels",
    "finish", "export", "build", "check3d",
    "style", "learn", "paint-prompt", "desk",
)  # fmt: skip


def _with_look(scene: sc.Scene, settings: dict[str, Any]) -> dict[str, Any]:
    """What a person set on the light desk goes over the scene's own settings."""
    path = scene.path.with_suffix("") / LOOK
    if not path.is_file():
        return settings
    try:
        return with_look(settings, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise PwError("invalid", f"{path}: not a look of the light desk ({exc})") from exc


def _states(raw: list[str]) -> dict[str, str]:
    out = {}
    for item in raw:
        layer, sep, state = item.partition("=")
        if not sep or not layer or not state:
            raise PwError("usage", f"--state takes layer=state, got {item!r}", exit_code=2)
        out[layer] = state
    return out


def _guided(
    scene: sc.Scene, work: Callable[[Path, Maps, Image.Image, dict[str, Any]], Outcome], phase: str
) -> Outcome:
    """Run a phase of a guided scene: its folder, its maps, the painting, its settings."""
    if scene.guided is None:
        raise PwError("invalid", f"{scene.name}: only a scene with a [guided] table has {phase}")
    guided.require_extra()
    from pixelwright.guided.maps import load_maps

    folder = scene.path.with_suffix("")
    settings = sc.table(scene.guided.get(phase, {}), f"guided.{phase}")
    maps = load_maps(folder / "maps")
    size = (scene.width, scene.viewport[1])
    if tuple(maps.scene_size) != size:
        raise PwError("invalid", f"{scene.name}: its maps are for {maps.scene_size}, not {size}")
    painting = folder / "painting.png"
    if not painting.is_file():
        raise PwError("missing", f"{scene.name}: put the painted render in {painting}")
    try:
        with Image.open(painting) as image:
            image.load()
            picture = image.convert("RGB")
    except (OSError, Image.DecompressionBombError) as exc:
        raise PwError("invalid", f"{painting}: not a readable picture ({exc})") from exc
    try:
        return work(folder, maps, picture, settings)
    except guided.GuidedError as exc:
        if str(exc).startswith("[guided.finish") and (folder / LOOK).is_file():
            raise PwError("invalid", f"{exc} (look for it in {folder / LOOK} too)") from exc
        raise


def _maps(scene: sc.Scene, older: str | None) -> Outcome:
    """Phase 2: the 3D model in, `maps/` and `scene.glb` out."""
    from pixelwright.guided import blender as gb
    from pixelwright.guided.maps import load_maps

    folder, size = scene.path.with_suffix(""), (scene.width, scene.viewport[1])
    old = load_maps(Path(older)) if older else None
    if old is not None and old["object"].shape != tuple(gb.EDGES * n for n in reversed(size)):
        raise PwError("invalid", f"{older}: maps of another size, nothing to compare with")
    try:
        maps = gb.render_maps(folder / "model.py", folder, size)
        data: dict[str, Any] = {"objects": len(maps.things), "maps": sorted(maps.arrays)}
        outputs = [str(folder / "maps" / n) for n in gb.FILES] + [str(folder / "scene.glb")]
        text = f"{folder.name}: {len(maps.things)} objects, {len(maps.arrays)} maps"
        if old is not None:
            again = gb.render_maps(folder / "model.py", folder, size)
            data["compared"] = {**gb.compare(maps, old), **gb.between(maps, again)}
            report = folder / "maps" / "compared.json"
            report.write_text(json.dumps(data["compared"], indent=1) + "\n", encoding="utf-8")
            outputs.append(str(report))
            text += (
                f", {data['compared']['object_pixels_changed_pct']} % of the pixels changed object"
            )
    except gb.BlenderMissing as exc:
        raise PwError("missing", str(exc)) from exc
    return Outcome(outputs=outputs, data=data, text=text)


def _pixels(folder: Path, maps: Maps, painting: Image.Image, raw: dict[str, Any]) -> Outcome:
    """Phase 4: maps and painting in, `plan/` out."""
    from pixelwright.guided import blend
    from pixelwright.guided import pixels as gp

    settings = gp.settings_from(raw)
    plan = gp.make_plan(maps, painting, settings)
    paths = gp.save_plan(plan, folder / "plan")
    warnings = list(plan.warnings)
    for name, path in blend.others(folder).items():
        other = gp.make_plan(maps, blend.open_painting(path), settings)
        paths += gp.save_plan(other, folder / "plan" / name)
        warnings += [f"{path.name}: {told}" for told in other.warnings]
    drawn = len(set(plan.drawn.ravel().tolist()) - {0})
    data = {"things": len(set(plan.owner.ravel().tolist())), "drawn_from_the_3d": drawn,
            "candles": len(plan.candles), "moved": len(warnings)}  # fmt: skip
    return Outcome(outputs=[str(p) for p in paths], data=data, warnings=warnings,
                   text=f"{folder.name}: {data['things']} things, {drawn} thin ones drawn from the "
                   f"3D: {paths[0].parent}")  # fmt: skip


def _chosen(
    folder: Path, maps: Maps, painting: Image.Image, picture: Any, background: Any, settings: Any
) -> tuple[Image.Image, Any, Any]:
    """The painting and its plan, or the mix of several that the settings ask for."""
    from pixelwright.guided import blend
    from pixelwright.guided.pixels import load_plan

    if settings.paint.plain:
        return painting, picture, background
    plans = {blend.MAIN: (picture, background)}
    for name in settings.paint.names & set(blend.others(folder)):
        plans[name] = load_plan(folder / "plan" / name, maps.scene_size)
    painting, (picture, background) = blend.blended(folder, maps, painting, settings.paint, plans)
    return painting, picture, background


def _desk(scene: sc.Scene, before: Mapping[str, Any], look: str | None) -> Outcome:
    """The page with sliders, or the look that a person copied from it. `before`: without look."""

    def work(folder: Path, maps: Maps, painting: Image.Image, raw: dict[str, Any]) -> Outcome:
        from pixelwright.guided import desk as gk
        from pixelwright.guided import finish as gf

        groups = set(maps.light_groups())
        if look is not None:
            text = look
            if not look.lstrip().startswith("{"):
                try:
                    there = Path(look).is_file()
                except (OSError, ValueError):  # a text too long to be the name of a file
                    there = False
                if not there:
                    raise PwError(
                        "missing", f"--look takes the settings or a file, not {look[:80]!r}"
                    )
                text = Path(look).read_text(encoding="utf-8")
            kept = folder / LOOK
            kept.write_text(
                json.dumps(gk.check_look(text, maps, folder), indent=1) + "\n", encoding="utf-8"
            )
            return Outcome(outputs=[str(kept)], text=f"{folder.name}: {kept}; now `pw scene build`")
        plain = gf.settings_from(before.get("finish", {}), groups)
        path = folder / gk.PAGE
        made = gk.page(folder, maps, painting, plain, gf.settings_from(raw, groups))
        path.write_text(made, encoding="utf-8")
        return Outcome(outputs=[str(path)], text=f"{folder.name}: open {path} in a browser")

    return _guided(scene, work, "finish")


def _finish(folder: Path, maps: Maps, painting: Image.Image, raw: dict[str, Any]) -> Outcome:
    """Phase 5: the plan in, `finish/` out."""
    from pixelwright.guided import finish as gf
    from pixelwright.guided.pixels import load_plan

    settings = gf.settings_from(raw, set(maps.light_groups()))
    picture, background = load_plan(folder / "plan", maps.scene_size)
    painting, picture, background = _chosen(folder, maps, painting, picture, background, settings)
    result = gf.finish(maps, painting, picture, background, settings)
    paths = gf.save_finish(result, folder / "finish")
    data = {"colours": len(result.still.palette), "ramps": len(result.ramps)}
    here = set(maps.light_groups()) | {t.group for t in maps.things.values()}
    lacks = sorted(set(settings.optional) - here)
    warnings = [f"the style speaks of {', '.join(lacks)}: not in this scene"] if lacks else []
    return Outcome(outputs=[str(p) for p in paths], data=data, warnings=warnings,
                   text=f"{folder.name}: {data['colours']} colours, {data['ramps']} ramps: "
                   f"{paths[0]}")  # fmt: skip


def _export(
    scene: sc.Scene, folder: Path, maps: Maps, painting: Image.Image, raw: dict[str, Any]
) -> Outcome:
    """Phase 6: the finished scene in, `export/` out. `raw`: the light settings of phase 5."""
    from pixelwright.guided import export as ge
    from pixelwright.guided import finish as gf

    light = gf.settings_from(raw, set(maps.light_groups()))
    look = ge.settings_from(sc.table((scene.guided or {}).get("preview", {}), "guided.preview"))
    plan = ge.load_plan(folder / "plan", maps.scene_size)
    still, behind = ge.load_finish(folder / "finish", maps.scene_size, light)
    painting, plan["picture"], _ = _chosen(
        folder, maps, painting, plan["picture"], plan["picture"], light
    )
    result = ge.export(maps, painting, plan, still, behind, light, look)
    paths = ge.save_export(result, folder)
    data = {"flames": len(result.sprites), "colours": len(result.palette),
            "lights": sorted(maps.light_groups()), "frames": len(result.preview)}  # fmt: skip
    return Outcome(outputs=[str(p) for p in paths], data=data,
                   text=f"{folder.name}: {data['flames']} flames, {data['frames']} frames: "
                   f"{folder / 'export'}")  # fmt: skip


def _phase(scene: sc.Scene, phase: str, older: str | None = None) -> Outcome:
    """One phase, and a note of what it read and wrote for `pw scene build`."""
    folder, size = scene.path.with_suffix(""), (scene.width, scene.viewport[1])
    record = gd.Record.load(folder, scene.guided or {}, size)
    with record.running(phase) as finished:
        if phase == "maps":
            done = _maps(scene, older)
            finished(done.outputs, done.warnings)
            return done
        works: dict[str, Callable[[Path, Maps, Image.Image, dict[str, Any]], Outcome]]
        works = {"pixels": _pixels, "finish": _finish, "export": partial(_export, scene)}
        done = _guided(scene, works[phase], "finish" if phase == "export" else phase)
        finished(done.outputs, done.warnings)
    return done


def _waiting(folder: Path) -> list[str]:
    from pixelwright.guided.check3d import REVIEW, read_review, version_of

    try:
        review = read_review(folder / REVIEW)
    except guided.GuidedError:
        return []  # the page says what is wrong with the file
    out = []
    items = review.get("items", [])
    if some := sum(i.get("state") == "open" and not i.get("optional") for i in items):
        out.append(f"the review of the 3D has {some} open items: pw scene check3d")
    if review and review.get("model") != version_of(folder / "maps"):
        out.append("the review of the 3D is of an earlier model: pw scene check3d")
    return out


def _paint_prompt(scene: sc.Scene, root: Path) -> Outcome:
    """Phase 3 is done by an image model or a person: this makes all they need."""
    if scene.guided is None:
        raise PwError("invalid", f"{scene.name}: only a scene with a [guided] table is painted")
    guided.require_extra()
    from pixelwright.guided import blender as gb
    from pixelwright.guided import finish as gf
    from pixelwright.guided import prompt as gp
    from pixelwright.guided.check3d import BRIEF, read_brief
    from pixelwright.guided.maps import load_maps

    folder = scene.path.with_suffix("")
    maps = load_maps(folder / "maps")
    raw = sc.table(scene.guided.get("finish", {}), "guided.finish")
    light = gf.settings_from(raw, set(maps.light_groups()))
    style = styles.text(root, scene.guided.get("style", styles.DEFAULT), styles.PROMPT)
    said = gp.text(maps, style, read_brief(folder / BRIEF), light)
    out = folder / gp.FOLDER
    out.mkdir(exist_ok=True)
    (out / gp.TEXT).write_text(said, encoding="utf-8")
    paths = [out / gp.TEXT, *(out / name for name in gb.TO_PAINT)]
    model = folder / "model.py"
    made = min((p.stat().st_mtime for p in paths[1:] if p.is_file()), default=0.0)
    beside = [p.stat().st_mtime for p in folder.rglob("*.py")]
    if not all(p.is_file() for p in paths[1:]) or made < max(beside, default=0.0):
        try:
            gb.render_to_paint(model, out, (scene.width, scene.viewport[1]))
        except gb.BlenderMissing as exc:
            raise PwError("missing", f"{paths[0]} is written, its renders not: {exc}") from exc
    order = [found.group for found in gp.lights(maps, light)]
    return Outcome(outputs=[str(p) for p in paths], data={"lights": order},
                   text=f"{folder.name}: {paths[0]}, to send with one of the renders")  # fmt: skip


def _check3d(scene: sc.Scene) -> Outcome:
    """The coherence review: measures the model, and keeps what was answered."""
    if scene.guided is None:
        raise PwError("invalid", f"{scene.name}: only a scene with a [guided] table has a model")
    guided.require_extra()
    from pixelwright.guided import check3d as gc
    from pixelwright.guided.maps import load_maps

    folder = scene.path.with_suffix("")
    maps, path, brief = load_maps(folder / "maps"), folder / gc.REVIEW, folder / gc.BRIEF
    old, answers = gc.read_review(path), gc.read_brief(brief)
    outputs = [str(path)]
    if not brief.exists():
        brief.write_text(gc.blank_brief(scene.name), encoding="utf-8")
        outputs.append(str(brief))
    result = gc.review(maps, answers, old, gc.version_of(folder / "maps"))
    new = path.with_suffix(".tmp")
    new.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    new.replace(path)
    waiting = [i for i in result["items"] if i["state"] == "open" and not i.get("optional")]
    warnings = [i["says"] for i in waiting if i["by"] == "script"]
    if stale := gc.older(result):
        warnings.append(f"{stale} answers were given for an earlier model: look at them again")
    return Outcome(outputs=outputs, data=result, warnings=warnings,
                   text=f"{folder.name}: {len(waiting)} open items: {path}")  # fmt: skip


def _of_style(folder: Path, style: str) -> list[str]:
    """The scenes that say they are of a style."""
    out = []
    for path in sorted(folder.glob("*.toml")):
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(raw.get("guided"), dict) and raw["guided"].get("style") == style:
            out.append(path.stem)
    return out


def _learn(scene: sc.Scene, root: Path) -> Outcome:
    """The owner likes a finished scene: its colours by material go to the style's library."""

    def work(folder: Path, maps: Maps, painting: Image.Image, raw: dict[str, Any]) -> Outcome:
        from pixelwright.guided import export as ge
        from pixelwright.guided import finish as gf

        light = gf.settings_from(raw, set(maps.light_groups()))
        still, _ = ge.load_finish(folder / "finish", maps.scene_size, light)
        owner = ge.load_plan(folder / "plan", maps.scene_size)["owner"].astype(int)
        found = gf.ramps_by_material(gf.indexed(still), owner, maps)
        name = (scene.guided or {}).get("style", styles.DEFAULT)
        path = styles.learn(root, name, found)
        others = [n for n in _of_style(scene.path.parent, name) if n != scene.name]
        warnings = [f"{', '.join(others)}: of the same style, so the next build makes the finish "
                    "again and its colours may move a little"] if others else []  # fmt: skip
        return Outcome(outputs=[str(path)], data={"materials": sorted(found)}, warnings=warnings,
                       text=f"{folder.name}: {len(found)} materials: {path}")  # fmt: skip

    return _guided(scene, work, "finish")


def _build(scene: sc.Scene, start: str | None) -> Outcome:
    """Every phase that is out of date, in order, then `review.html`."""
    if scene.guided is None:
        raise PwError("invalid", f"{scene.name}: only a scene with a [guided] table can be built")
    folder, size = scene.path.with_suffix(""), (scene.width, scene.viewport[1])
    first = gd.PHASES.index(start) if start else None
    outputs, warnings, seconds = [], [], {}
    for i, phase in enumerate(gd.PHASES):
        record = gd.Record.load(folder, scene.guided, size)
        if first is not None and i < first:
            record.adopt(phase)
        due, told = (i >= first, []) if first is not None else record.due(phase)
        warnings += told
        if due:
            began = time.monotonic()
            done = _phase(scene, phase)
            seconds[phase] = round(time.monotonic() - began, 1)
            outputs += done.outputs
            warnings += done.warnings
        elif phase in record.phases:
            warnings += record.phases[phase]["warnings"]
    warnings += _waiting(folder)
    page = gd.write_page(folder, warnings)
    ran = ", ".join(seconds) or "nothing, all was up to date"
    return Outcome(outputs=[str(page), *outputs], data={"ran": list(seconds), "seconds": seconds},
                   warnings=warnings, text=f"{folder.name}: ran {ran}: {page}")  # fmt: skip


@command(
    "scene",
    "scenes in layers: new, show, analyze, scale --at Y, sizes, prompt --at Y, compose, layers; "
    "from a 3D model: maps (runs Blender), pixels, finish, export, "
    "or build, which runs those that are out of date (the scene's model.py is a program and "
    "runs with your permissions: only build scenes you trust); check3d reviews the model; "
    "paint-prompt writes what the painter gets; "
    "desk makes a page with sliders for light and colour, and --look keeps what it copies; "
    "style <name> starts a style, learn <scene> adds the ramps of an approved scene to its style",
    Param("action", positional=True, required=True, choices=ACTIONS),
    Param("name", help="scene name: scenes/<name>.toml", positional=True),
    Param("background", help="new: background asset, e.g. scenes/crypt-bg"),
    Param("horizon", "int", help="new: eye-level row"),
    Param("door", help="new: a door's base row and height in px, Y:H (e.g. 170:60)"),
    Param("camera", help="new: camera", choices=sc.CAMERAS, default="frontal"),
    Param("at", "float", help="scale/prompt: row where the feet or base touch the floor"),
    Param("height", "float", help="prompt: the prop's height in px (default: a person)"),
    Param("near", "float", help="sizes: nearest walkable row (default: bottom)"),
    Param("far", "float", help="sizes: farthest walkable row"),
    Param("state", "list", help="compose: layer=state, e.g. tomb=open"),
    Param("frame", "int", help="compose: animation frame", default=0),
    Param("gif", "bool", help="compose: also write the animated scene as a GIF"),
    Param("viewport", "int", help="compose: crop the view starting at this column"),
    Param("no_shadows", "bool", help="compose: leave out contact shadows"),
    Param("guides", "bool", help="compose: also write the scene with horizon, floor and bases"),
    Param("apply", "bool", help="analyze: write the estimated horizon to the scene file"),
    Param("compare", help="maps: a folder with older maps; render twice and say what changed"),
    Param("from", help="build: start again at this phase", choices=gd.PHASES),
    Param("look", help="desk: keep this look, the settings that the page copies: text or a file"),
    Param("zoom", "int", help="layers: scale the preview GIF by this whole factor", default=1),
    uses={action: ("name", *USES.get(action, ())) for action in ACTIONS},
)
@_guard
def cmd_scene(root: Path, a: dict[str, Any]) -> Outcome:
    project = _project(root)
    action, name = a["action"], a["name"]
    if not name:
        raise PwError("usage", "name the scene, e.g. pw scene show crypt", exit_code=2)
    if action == "new":
        if not (a["background"] and a["horizon"] is not None and a["door"]):
            raise PwError("usage", "new needs --background, --horizon and --door Y:H", exit_code=2)
        y, _, h = a["door"].partition(":")
        path = sc.new_scene(project, name, a["background"], horizon=a["horizon"],
                            door_y=int(y), door_h=int(h), camera=a["camera"])  # fmt: skip
        return Outcome(outputs=[str(path)], text=f"scene {name}: {path}")
    if action == "style":
        made = styles.start(project.root, name)
        return Outcome(outputs=[str(p) for p in made], text=f"style {name}: {made[0]}")
    scene = sc.load_scene(project, name)
    if scene.guided is not None:
        before = styles.resolve(project.root, scene.guided)
        # a new look takes the place of the old one, whatever that one says
        now = before if action == "desk" and a["look"] is not None else _with_look(scene, before)
        scene = replace(scene, guided=now)
        if action == "desk":
            return _desk(scene, before, a["look"])
    if action == "desk":
        raise PwError("invalid", f"{name}: only a scene with a [guided] table has a desk")
    if action == "learn":
        return _learn(scene, project.root)
    if action == "show":
        data = scene.to_dict()
        return Outcome(data=data, text=f"{name}: {len(scene.layers)} layer(s), horizon "
                       f"{scene.horizon:g}, {scene.camera}")  # fmt: skip
    if action == "analyze":
        bg = sc.background_image(scene, project)
        vx, vy, agree = sc.vanishing_point(bg)
        est = sc.Scene(**{**scene.__dict__, "horizon": float(vy)})
        warnings = est.checks()
        data = {
            "vanishing_point": [vx, vy], "agreement": round(agree, 3), "horizon": vy,
            "was": scene.horizon, "camera_height_m": round(est.camera_height, 2),
        }  # fmt: skip
        if a["apply"]:
            if vy >= scene.ref_y or warnings or agree < sc.MIN_VP_AGREEMENT:
                raise PwError(
                    "invalid",
                    f"not applied: horizon {vy} disagrees with the scale reference or is a weak "
                    "estimate; set horizon and the reference by hand (--guides helps)",
                    details=data,
                )
            sc.set_horizon(scene, vy)
        verb = "set" if a["apply"] else "estimated"
        text = (
            f"{name}: horizon {verb} at row {vy} (was {scene.horizon:g}); "
            f"camera {est.camera_height:.1f} m above the floor"
        )
        outputs = [str(scene.path)] if a["apply"] else []
        return Outcome(data=data, warnings=warnings, outputs=outputs, text=text)
    if action in ("scale", "prompt") and a["at"] is None:
        raise PwError("usage", f"{action} needs --at <row>", exit_code=2)
    if action == "scale":
        h = scene.person_height(a["at"])
        return Outcome(
            data={"at": a["at"], "person": h}, text=f"a person at row {a['at']:g}: {h:.1f} px"
        )
    if action == "sizes":
        sizes = sc.suggested_sizes(scene, a["near"], a["far"])
        rows = [{"height": s, "prompt": sc.size_prompt(s, sizes[0])} for s in sizes]
        return Outcome(
            data={"sizes": rows}, text="draw characters at " + ", ".join(f"{s} px" for s in sizes)
        )
    if action == "prompt":
        text = sc.scene_prompt(scene, a["at"], a["height"])
        return Outcome(data={"prompt": text}, text=text)
    if action == "layers":
        if a["zoom"] < 1:
            raise PwError("usage", "--zoom must be 1 or more", exit_code=2)
        paths, manifest, warnings = sl.write_layers(scene, project, zoom=a["zoom"])
        c = manifest["checks"]
        text = (f"{name}: {len(manifest['layers'])} layer(s), {len(manifest['lights'])} light(s), "
                f"{c['preview_frames']} frames, {c['off_palette']} off-palette colour(s), "
                f"brightness swing {c['brightness_swing']:.0%}: {paths[-1].parent}")  # fmt: skip
        return Outcome(outputs=[str(p) for p in paths], data=manifest, warnings=warnings,
                       text=text)  # fmt: skip
    if action in gd.PHASES:
        return _phase(scene, action, a["compare"])
    if action == "paint-prompt":
        return _paint_prompt(scene, project.root)
    if action == "check3d":
        return _check3d(scene)
    if action == "build":
        return _build(scene, a["from"])
    states = _states(a["state"])
    out = sc.compose(scene, project, states=states, frame=a["frame"], shadows=not a["no_shadows"])
    paths = sc.write_outputs(
        scene,
        project,
        out,
        viewport_x=a["viewport"],
        gif=a["gif"],
        states=states,
        shadows=not a["no_shadows"],
    )
    if a["guides"]:
        g = project.export_dir / sc.SCENES_DIR / f"{name}-guides.png"
        Image.fromarray(sc.guides(scene, out), "RGBA").save(g)
        paths.append(g)
    return Outcome(outputs=[str(p) for p in paths], data=sc.layout(scene, out),
                   warnings=out.warnings, text=f"{name}: {paths[0]}")  # fmt: skip
