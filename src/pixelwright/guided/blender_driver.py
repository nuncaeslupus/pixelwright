"""Runs inside Blender, never imported by pixelwright: a model in, maps and objects.json out.

`blender --background --python blender_driver.py -- job.json`. The model is a Python script that
builds the scene; what each thing is goes in custom properties of its objects:

- meshes: `role`, `group`, `importance`, `icon`, `axis` (x y z x y z), `width` (two numbers),
  `round`, `floor` (a character can stand on it; `paving` can unless it says no);
- lamps: `group`. A lamp without one only helps the plain render and is in no light map.
"""

from __future__ import annotations

import json
import math
import re
import runpy
import sys
from pathlib import Path
from typing import Any

import bpy
import numpy as np

GLOWING = ("flame", "candle", "glass")  # they give light: they cast no shadow in it
REACH = 0.4  # metres within which another surface closes a corner
WHITE = (0.55, 0.5, 0.45, 1.0)  # what the light maps are measured on
DRAWN = ("CURVE", "CURVES", "FONT", "META", "POINTCLOUD", "SURFACE", "VOLUME")  # but not meshes
SUNLIT = 2048  # px of the picture that a sun takes, to know which air it reaches
AIR_STEPS, AIR_FAR = 200, 40.0  # samples along each line of sight, and metres at most
UPWARDS = 0.3  # a worn edge is still floor, a side is not


def main(job: dict[str, Any]) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.path.insert(0, str(Path(job["model"]).parent))  # it may import a file beside it
    runpy.run_path(job["model"], run_name="__main__")
    scene = bpy.context.scene
    if scene.camera is None:
        raise SystemExit("the model sets no camera (scene.camera)")
    bpy.context.view_layer.update()
    for o in scene.objects:
        if o.type in DRAWN and not o.hide_render:
            raise SystemExit(f"{o.name}: only meshes are numbered; convert it to a mesh or hide it")
    out = Path(job["out"])
    if job.get("to_paint"):
        _to_paint(scene, out, job)
        return
    meshes = [o for o in scene.objects if o.type == "MESH" and not o.hide_render]
    lamps = [o for o in scene.objects if o.type == "LIGHT" and o.get("group") and not o.hide_render]
    if not meshes or not lamps:
        raise SystemExit("the model needs at least one mesh, and one lamp with a group")
    for o in lamps:
        group = str(o["group"])
        if not re.fullmatch(r"\w+", group) or re.search(r"_\d+$", group):
            raise SystemExit(
                f"{o.name}: light group {group!r}: use letters, digits and _, "
                "and no number after a _, which counts the masks of one group"
            )
    described = {
        "version": 1,
        "size": job["size"],
        "scene_size": job["scene_size"],
        "camera": _camera(scene.camera, *job["scene_size"]),
        "lights": [_lamp(o) for o in lamps],
        "objects": [_thing(i, o) for i, o in enumerate(meshes, 1)],
    }
    (out / "objects.json").write_text(json.dumps(described), encoding="utf-8")
    np.savez_compressed(out / "maps.npz", **_maps(scene, meshes, lamps, job))
    _simplified(out / "scene.glb", meshes)


# --- what things are --------------------------------------------------------------------


def _round(values: Any) -> list[float]:
    return [round(float(v), 4) for v in values]


def _camera(camera: Any, w: int, h: int) -> dict[str, Any]:
    data = camera.data
    ahead = camera.matrix_world.to_3x3() @ _vector(0, 0, -1)
    if data.type != "PERSP" or abs(ahead.x) > 1e-3 or ahead.y <= 0:
        raise SystemExit("the camera must be a perspective one that looks along +Y")
    if (camera.matrix_world.to_3x3() @ _vector(1, 0, 0)).normalized().x < 1 - 1e-6:
        raise SystemExit("the camera must not roll: objects.json cannot say it")
    if abs(data.shift_x) > 1e-6:
        raise SystemExit("the camera must have no shift_x: objects.json cannot say it")
    if data.sensor_fit == "VERTICAL" or h > w:
        raise SystemExit("the camera must fit its sensor to the width of a scene wider than tall")
    return {
        "eye": _round(camera.matrix_world.translation),
        "tilt": round(math.degrees(math.asin(max(-1, min(1, ahead.z)))), 3) + 0.0,
        "focal_px": round(data.lens / data.sensor_width * w, 3),
        "horizon": round(h / 2 + data.shift_y * w, 3),
    }


def _lamp(o: Any) -> dict[str, Any]:
    sun = o.data.type == "SUN" or o.get("kind") == "sun"
    colour = "".join(f"{round(_srgb(c) * 255):02x}" for c in o.data.color)
    lamp: dict[str, Any] = {
        "group": str(o["group"]),
        "kind": "sun" if sun else "point",
        "colour": colour,
        "power": round(float(o.data.energy), 4),
    }
    if o.data.type != "SUN":  # a real sun is nowhere; one that stands for it is at its window
        lamp["position"] = _round(o.matrix_world.translation)
    if sun:
        lamp["direction"] = _round(o.matrix_world.to_3x3() @ _vector(0, 0, -1))
    return lamp


def _thing(number: int, o: Any) -> dict[str, Any]:
    shape = o.evaluated_get(bpy.context.evaluated_depsgraph_get())  # with its modifiers
    corners = [o.matrix_world @ v.co for v in shape.data.vertices]
    material = o.material_slots[0].material if o.material_slots else None
    thing: dict[str, Any] = {
        "id": number,
        "name": o.name,
        "role": str(o.get("role", "plain")),
        "material": material.name if material else "",
        "group": str(o.get("group", "")),
        "importance": round(float(o.get("importance", 0)), 4),
    }
    if corners:
        thing["box"] = [_round(f(c[i] for c in corners) for i in range(3)) for f in (min, max)]
    if "axis" in o:
        ends = _round(o["axis"])
        thing["axis"] = [ends[:3], ends[3:]]
    if "width" in o:
        thing["width"] = _round(o["width"])
    if o.get("round"):
        thing["round"] = True
    if o.get("icon"):
        thing["icon"] = str(o["icon"])
    if o.get("use"):
        thing["use"] = str(o["use"])
    return thing


def _vector(x: float, y: float, z: float) -> Any:
    from mathutils import Vector

    return Vector((x, y, z))


def _srgb(c: float) -> float:
    c = min(1.0, max(0.0, c))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


# --- maps -------------------------------------------------------------------------------


def _ready(scene: Any) -> None:
    """Whatever the model did for its own renders must not change ours."""
    render, cycles = scene.render, scene.cycles
    render.engine, cycles.device = "CYCLES", "CPU"
    render.resolution_percentage, render.use_persistent_data = 100, True
    render.pixel_aspect_x = render.pixel_aspect_y = 1
    render.use_border = render.use_motion_blur = render.use_simplify = False
    render.use_compositing = render.use_sequencer = False
    scene.camera.data.dof.use_dof = False


def _maps(scene: Any, meshes: list[Any], lamps: list[Any], job: dict[str, Any]) -> dict[str, Any]:
    render, cycles = scene.render, scene.cycles
    _ready(scene)
    render.film_transparent, cycles.seed = True, 0
    render.image_settings.file_format, render.image_settings.color_depth = "OPEN_EXR", "32"
    render.image_settings.color_mode = "RGBA"
    scene.world = bpy.data.worlds.new("dark")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0
    for i, o in enumerate(meshes, 1):
        o.pass_index = i
    file = Path(job["out"]) / "pass.exr"

    def shot(material: Any, size: list[int]) -> Any:
        scene.view_layers[0].material_override = material
        render.resolution_x, render.resolution_y = size
        render.filepath = str(file)
        bpy.ops.render.render(write_still=True)
        return _pixels(file)

    # one sample in the middle of each pixel: nothing is mixed
    cycles.samples, cycles.use_denoising, cycles.max_bounces = 1, False, 0
    cycles.filter_width, cycles.use_adaptive_sampling = 0.01, False
    what = shot(_shows("what"), job["size"])
    ids = np.rint(what[..., 0]).astype(np.uint16)
    if ((ids == 0) & (what[..., 3] > 0)).any():
        raise SystemExit(
            "the picture shows something that is no object of the scene, such as an instance of a "
            "collection kept out of it: link its meshes to the scene"
        )
    normal = shot(_shows("normal"), job["size"])[..., :3] * 2 - 1
    normal[ids == 0] = 0
    can = [0] + [int(o.get("floor", o.get("role") == "paving")) for o in meshes]
    maps = {
        "object": ids,
        "distance": np.where(ids > 0, what[..., 1], 0).astype(np.float32),
        "normal": np.rint(np.clip(normal, -1, 1) * 127).astype(np.int8),
        "floor": (np.array(can)[ids] * (normal[..., 2] > UPWARDS)).astype(np.uint8),
    }
    clean = _denoises()
    more = 1 if clean else 4  # samples, where this Blender has no denoiser
    cycles.samples, cycles.use_denoising, cycles.filter_width = 16 * more, clean, 1.5
    open_ = shot(_shows("contact"), job["contact_size"])[..., 0]
    seen = shot(_shows("what"), job["contact_size"])[..., 0] > 0
    maps["contact"] = np.rint(np.where(seen, 1 - np.clip(open_, 0, 1), 0) * 255).astype(np.uint8)

    cycles.samples, cycles.max_bounces = job["light_samples"] * more, 5
    cycles.sample_clamp_indirect = 4
    for o in meshes:
        if o.get("role") in GLOWING:
            o.visible_shadow = False
    white = bpy.data.materials.new("white")
    white.use_nodes = True
    surface = white.node_tree.nodes["Principled BSDF"].inputs
    surface["Base Color"].default_value, surface["Roughness"].default_value = WHITE, 1
    every = [o for o in scene.objects if o.type == "LIGHT" and not o.hide_render]
    for group in dict.fromkeys(str(o["group"]) for o in lamps):
        for o in every:
            o.hide_render = str(o.get("group", "")) != group
        light = np.maximum(shot(white, job["light_size"])[..., :3], 0)
        maps[f"light_{group}"] = light.astype(np.float16)
    for o in every:
        o.hide_render = False
    cycles.samples, cycles.use_denoising, cycles.max_bounces, cycles.filter_width = (
        1,
        False,
        0,
        0.01,
    )
    for o in lamps:
        if o.data.type == "SUN":
            name = f"air_{o['group']}"
            maps[name] = maps.get(name, 0) + _air(scene, meshes, o, maps["distance"], shot, job)
    scene.view_layers[0].material_override = None
    file.unlink()
    return maps


def _air(
    scene: Any, meshes: list[Any], sun: Any, distance: Any, shot: Any, job: dict[str, Any]
) -> Any:
    """Metres of sunlit air that each line of sight crosses. The sun takes a picture of how far its
    light gets, and each bit of air is lit when it is nearer than that."""
    w, h = job["scene_size"]
    many = job["light_size"][0] // w
    eye, view = np.array(scene.camera.matrix_world), _camera(scene.camera, w, h)
    x = ((np.arange(w * many) + 0.5) / many - w / 2) / view["focal_px"]
    y = (view["horizon"] - (np.arange(h * many) + 0.5) / many) / view["focal_px"]
    sight = np.stack([*np.meshgrid(x, y), np.full((h * many, w * many), -1.0)], -1) @ eye[:3, :3].T
    k = distance.shape[1] // (w * many)
    far = distance[k // 2 :: k, k // 2 :: k][: h * many, : w * many]
    # in the open sky, the air is counted as far as the farthest thing in sight
    far = np.minimum(np.where(far > 0, far, far.max() or AIR_FAR), AIR_FAR)
    ends = eye[:3, 3] + sight * far[..., None]
    low, high = (np.minimum(eye[:3, 3], ends.min((0, 1))), np.maximum(eye[:3, 3], ends.max((0, 1))))
    middle, wide = (low + high) / 2, float(np.linalg.norm(high - low)) + 0.1
    corners = np.array([o.matrix_world @ _vector(*c) for o in meshes for c in o.bound_box])
    turn = np.array(sun.matrix_world.to_quaternion().to_matrix())
    back = max(wide, float(((corners - middle) @ turn[:, 2]).max())) + 1

    data = bpy.data.cameras.new("sun")
    data.type, data.ortho_scale, data.clip_start, data.clip_end = "ORTHO", wide, 0.01, back + wide
    camera, before = bpy.data.objects.new("sun", data), scene.camera
    scene.collection.objects.link(camera)
    camera.rotation_mode = "QUATERNION"
    camera.rotation_quaternion = sun.matrix_world.to_quaternion()
    camera.location = middle + turn[:, 2] * back
    glowing = [o for o in meshes if o.get("role") in GLOWING]
    for o in glowing:
        o.hide_render = True
    scene.camera = camera
    seen = shot(_shows("what"), [SUNLIT, SUNLIT])
    reach = np.where(seen[..., 3] > 0, seen[..., 1], np.inf)
    scene.camera = before
    for o in glowing:
        o.hide_render = False
    bpy.data.objects.remove(camera)

    step = float(far.max()) / AIR_STEPS
    air = np.zeros(far.shape, np.float32)
    for i in range(AIR_STEPS):
        depth = (i + 0.5) * step
        at = (eye[:3, 3] + sight * depth - middle) @ turn
        column = np.clip((at[..., 0] / wide + 0.5) * SUNLIT, 0, SUNLIT - 1).astype(int)
        row = np.clip((0.5 - at[..., 1] / wide) * SUNLIT, 0, SUNLIT - 1).astype(int)
        air += (depth < far) & (back - at[..., 2] < reach[row, column])
    return (air * step).astype(np.float32)


def _to_paint(scene: Any, out: Path, job: dict[str, Any]) -> None:
    """Two pictures to paint over, both in plain colours, so that only their light differs: that
    of the model with its shadows, and an even daylight."""
    _ready(scene)
    render, cycles, clean = scene.render, scene.cycles, _denoises()
    cycles.samples, cycles.use_denoising = job["samples"] * (1 if clean else 4), clean
    cycles.use_adaptive_sampling, cycles.adaptive_threshold = True, 0.05
    cycles.max_bounces, cycles.sample_clamp_indirect = 3, 4
    render.resolution_x, render.resolution_y = job["size"]
    render.image_settings.file_format, render.image_settings.color_depth = "PNG", "8"
    render.image_settings.color_mode, render.film_transparent = "RGB", False

    def shot(name: str) -> None:
        render.filepath = str(out / name)
        bpy.ops.render.render(write_still=True)

    for o in scene.objects:
        if o.type == "MESH" and o.material_slots and o.material_slots[0].material:
            glows = o.get("role") in GLOWING
            o.color = (*o.material_slots[0].material.diffuse_color[:3], 0 if glows else 1)
            o.visible_shadow = not glows
    flat = bpy.data.materials.new("flat")
    flat.use_nodes = True
    nodes, link = flat.node_tree.nodes, flat.node_tree.links.new
    solid, thing = nodes["Principled BSDF"], nodes.new("ShaderNodeObjectInfo")
    solid.inputs["Roughness"].default_value = 1
    glow, either = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeMixShader")
    link(thing.outputs["Color"], solid.inputs["Base Color"])
    link(thing.outputs["Color"], glow.inputs["Color"])
    link(thing.outputs["Alpha"], either.inputs[0])  # 0 = it glows in its own colour
    link(glow.outputs[0], either.inputs[1])
    link(solid.outputs[0], either.inputs[2])
    link(either.outputs[0], nodes["Material Output"].inputs["Surface"])
    scene.view_layers[0].material_override = flat
    shot("render-lit.png")
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    scene.world = bpy.data.worlds.new("day")
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes["Background"].inputs
    sky["Color"].default_value, sky["Strength"].default_value = (1, 1, 1, 1), 1.2
    sun = bpy.data.objects.new("day", bpy.data.lights.new("day", "SUN"))
    sun.data.energy, sun.data.angle, sun.data.use_shadow = 1.5, 0.5, False  # it shows the shapes
    sun.rotation_euler = (math.radians(50), 0, math.radians(-25))
    scene.collection.objects.link(sun)
    scene.view_settings.view_transform, scene.view_settings.look = "Standard", "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
    shot("render.png")


def _denoises() -> bool:
    """Some builds, like the one of Debian and Ubuntu, come without the denoiser."""
    try:
        import _cycles
    except ImportError:
        return True
    return bool(getattr(_cycles, "with_openimagedenoise", True))


def _pixels(file: Path) -> Any:
    image = bpy.data.images.load(str(file))
    image.colorspace_settings.name = "Non-Color"
    flat = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(flat)
    w, h = image.size
    bpy.data.images.remove(image)
    return flat.reshape(h, w, -1)[::-1].copy()


def _shows(what: str) -> Any:
    """A material that glows with a number: object and distance, direction, or how open it is."""
    material = bpy.data.materials.new(what)
    material.use_nodes = True
    nodes, link = material.node_tree.nodes, material.node_tree.links.new
    nodes.clear()
    glow = nodes.new("ShaderNodeEmission")
    link(glow.outputs[0], nodes.new("ShaderNodeOutputMaterial").inputs[0])
    if what == "what":
        both = nodes.new("ShaderNodeCombineXYZ")
        link(nodes.new("ShaderNodeObjectInfo").outputs["Object Index"], both.inputs[0])
        link(nodes.new("ShaderNodeCameraData").outputs["View Z Depth"], both.inputs[1])
        link(both.outputs[0], glow.inputs[0])
    elif what == "normal":
        half = nodes.new("ShaderNodeVectorMath")
        half.operation = "MULTIPLY_ADD"
        half.inputs[1].default_value = half.inputs[2].default_value = (0.5, 0.5, 0.5)
        link(nodes.new("ShaderNodeNewGeometry").outputs["Normal"], half.inputs[0])
        link(half.outputs[0], glow.inputs[0])
    else:
        corner = nodes.new("ShaderNodeAmbientOcclusion")
        corner.samples, corner.inputs["Distance"].default_value = 8, REACH
        link(corner.outputs["AO"], glow.inputs[0])
    return material


# --- a light model to look at -----------------------------------------------------------


def _simplified(path: Path, meshes: list[Any]) -> None:
    """One mesh per kind and material, in the plain colour the material has in the viewport."""
    import bmesh

    kinds: dict[tuple[str, str], list[Any]] = {}
    for o in meshes:
        slot = o.material_slots[0].material if o.material_slots else None
        kinds.setdefault((o.name.split(".")[0], slot.name if slot else ""), []).append(o)
    plain: dict[str, Any] = {}
    for (kind, name), some in kinds.items():
        if name not in plain:
            plain[name] = bpy.data.materials.new(f"plain {name}")
            plain[name].use_nodes = True
            if name:
                colour = bpy.data.materials[name].diffuse_color
                look = plain[name].node_tree.nodes["Principled BSDF"].inputs
                look["Base Color"].default_value = colour
        joined = bmesh.new()
        for o in some:
            shape = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
            data = bpy.data.meshes.new_from_object(shape)
            data.transform(o.matrix_world)
            joined.from_mesh(data)
        data = bpy.data.meshes.new(f"{kind} {name}".strip())
        joined.to_mesh(data)
        joined.free()
        data.materials.clear()
        data.materials.append(plain[name])
        bpy.context.scene.collection.objects.link(bpy.data.objects.new(data.name, data))
    for o in meshes:
        bpy.data.objects.remove(o)
    bpy.ops.export_scene.gltf(filepath=str(path), export_cameras=True, export_lights=True)


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8")))
