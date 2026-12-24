"""`look.json`: what a person set on the light desk, over the settings of the scene."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

LOOK = "look.json"


def with_look(guided: Mapping[str, Any], look: Mapping[str, Any]) -> dict[str, Any]:
    """The [guided] table with a look over its finish."""
    finish = dict(guided.get("finish", {}))
    lights = {name: dict(some) for name, some in finish.get("lights", {}).items()}
    for name, some in look.get("lights", {}).items():
        lights[name] = {**lights.get(name, {}), **some}
    return {**guided, "finish": {**finish, **look, **({"lights": lights} if lights else {})}}
