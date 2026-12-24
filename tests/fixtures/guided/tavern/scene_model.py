"""The tavern as `pw scene maps` wants it: the geometry of `model.py`, and what each thing is.

A new scene says this in its own `model.py`, where it makes each object. This one is apart because
`model.py` is frozen as the prototype ran it.
"""

import sys
from pathlib import Path

import numpy as np

source = Path(__file__).with_name("model.py").read_text(encoding="utf-8")
argv, sys.argv = sys.argv, ["model.py", ".", "1920"]
g = {"__name__": "tavern"}
exec(compile(source[: source.index("if GLB:")], "model.py", "exec"), g)  # up to the camera
sys.argv = argv
bpy, PARTS, GROUP = g["bpy"], g["PARTS"], g["GROUP"]

ROLES = {
    "thin": "beam post knee joist tie brace rod trestle frame rope cleat girder stringer_ handle",
    "rail": "handrail rail baluster newel",
    "stone": "stone voussoir",
    "paving": "flagstone",
    "joint": "subfloor hearth_core chimney_core door_back",
    "wall": "back_wall left_wall right_wall",
    "board": "floorboard gallery ceiling panel door door_up counter tabletop",
    "joinery": "stringer",
    "step": "tread riser",
    "slab": "mantel shelf",
    "prop": "jug bottle plate ham pot book herb bread turned leaf mug foam",
    "flame": "flame embers",
    "glass": "night",
}
ROLE = {kind: role for role, kinds in ROLES.items() for kind in kinds.split()}
FAMILY = set(  # parts that are one thing even when the model does not say so
    "stone voussoir flagstone floorboard ceiling gallery panel door tabletop counter herb leaf rug "
    "wheel tread riser".split()
)
PROPS = "jug bottle mug plate turned ham pot book herb".split()
SCENERY = set(  # props so big, or so hidden, that the approved picture gave them no importance
    "turned.0559 turned.0561 turned.0597 turned.0599 turned.0633 turned.0638 turned.0784 jug.0858 "
    "rod.0859 book.0867 book.0868 book.0869".split()
)
SILL = "beam.0107"  # between the stones and the boards
MUG = {"mug": "body", "turned": "hoop"}

meshes = [o for o in g["COL"].objects if o.type == "MESH"]
chest = [i for i, o in enumerate(meshes) if o.name.startswith("chest")]
in_chest = {i + n for i in chest for n in range(5)}
for i, o in enumerate(meshes):
    kind, material = o.name.split(".")[0], o.data.materials[0].name
    group = "chest.0" if i in in_chest else GROUP.get(o.name, "")
    family = group.split(".")[0] if group else kind
    if ROLE.get(kind) == "flame":
        role = "flame"
    elif material in ("lamp_glass", "night_glass", "wax"):
        role = "candle" if family == "candle" else "glass"
    elif family == "stool":
        role = "frame"
    elif o.name == "beam.0983":  # the rail on the back of the settle
        role = "thin"
    elif family == "settle":
        role = "joinery"
    else:
        by_material = {"mortar": "joint", "flagstone": "paving", "plaster": "wall"}
        role = by_material.get(material, ROLE.get(kind, "plain"))
    o["role"], o["group"] = role, group or (kind if kind in FAMILY else o.name)
    o["floor"] = kind in ("flagstone", "floorboard", "subfloor", "rug") or o.name == SILL
    if o.name == "bottle.0824":  # the gold bottle, the one the player needs
        o["importance"] = 1.0
    elif family in ("candle", "settle", "stool"):
        o["importance"] = {"candle": 0.8, "settle": 0.42, "stool": 0.3}[family]
    elif o.name not in SCENERY and family in PROPS and (group or kind not in FAMILY):
        o["importance"] = 0.7
    if part := PARTS.get(o.name):
        o["axis"] = [*map(float, part["a"]), *map(float, part["b"])]
        thick = [part["r"]] * 2 if "r" in part else [np.linalg.norm(part[side]) for side in "yz"]
        o["width"] = [2 * float(t) for t in thick]
        o["round"] = "r" in part
    if family == "bottle" and kind == "bottle":
        o["round"] = True
    if family == "mug":
        o["icon"] = "mug." + MUG.get(kind, kind)
for name, colour in g["FLAT"].items():
    bpy.data.materials[name].diffuse_color = colour

fire = g["Vector"]((g["FX"], g["FY"], 0.65))
for o in [o for o in g["COL"].objects if o.type == "LIGHT"]:
    if o.data.color[2] > 1.8 * o.data.color[0]:
        o["group"], o["kind"] = "moon", "sun"
    elif (o.location - fire).length < 0.4:
        o["group"] = "fire"
    elif o.data.type == "POINT":
        o["group"] = "candles"
