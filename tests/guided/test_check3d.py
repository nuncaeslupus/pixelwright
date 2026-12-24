"""The coherence review on small rooms made of boxes, with one fault planted at a time."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pixelwright.cli import main
from pixelwright.guided import GuidedError, check3d
from pixelwright.guided.maps import Camera, Maps, SceneLight, Thing, load_maps

W, H, K, FOCAL, HORIZON, EYE = 320, 180, 2, 230.0, 80.0, 1.6
Box = tuple[tuple[float, float, float], tuple[float, float, float]]


def thing(name: str, low: Any, high: Any, role: str = "plain", **more: Any) -> dict[str, Any]:
    return {"name": name, "role": role, "box": (tuple(low), tuple(high)), **more}


ROOM = {
    t["name"]: t
    for t in (
        thing("ground", (-4, 1, -0.1), (4, 9, 0), "paving"),
        thing("back", (-4, 9, 0), (4, 9.2, 3), "wall"),
        thing("left", (-4.2, 1, 0), (-4, 9.2, 3), "wall"),
        thing("top", (-4, 5, 3), (4, 9.2, 3.1), "board"),
        thing("exit", (1, 8.94, 0), (1.9, 9, 2.1), "board", use="door"),
        thing("table", (-2, 6, 0), (-0.6, 6.8, 0.8), "joinery", use="place"),
        thing("jug", (-1.4, 6.3, 0.8), (-1.2, 6.5, 1.1), "prop", importance=0.7),
        thing("pole", (2.95, 6.95, 0), (3.05, 7.05, 3), "thin",
              axis=((3, 7, 0), (3, 7, 3)), width=(0.1, 0.1)),
    )
}  # fmt: skip


def seen(*changes: dict[str, Any], without: str = "") -> Maps:
    """The room as a camera sees it: the nearest box on the ray of each pixel."""
    model = {**ROOM, **{t["name"]: t for t in changes}}
    model.pop(without, None)
    things = {i: Thing(id=i, **t) for i, t in enumerate(model.values(), 1)}
    x = ((np.arange(W * K) + 0.5) / K - W / 2) / FOCAL
    z = (HORIZON - (np.arange(H * K) + 0.5) / K) / FOCAL
    ray = np.stack([*np.broadcast_arrays(x[None], 1.0, z[:, None])], -1)
    ids, near = np.zeros((H * K, W * K), np.uint16), np.full((H * K, W * K), np.inf)
    for i, t in things.items():
        assert t.box is not None
        ends = [(np.array(end) - (0, 0, EYE)) / ray for end in t.box]
        enters, leaves = np.minimum(*ends).max(-1), np.maximum(*ends).min(-1)
        hit = (enters <= leaves) & (enters > 0) & (enters < near)
        ids[hit], near[hit] = i, enters[hit]
    lamp = SceneLight("lamp", "point", "ffffff", (0, 5, 2))
    return Maps((W, H), Camera((0, 0, EYE), 0, FOCAL, HORIZON), things, [lamp], {"object": ids})


FAULTS: dict[str, tuple[str, list[dict[str, Any]]]] = {
    "thin rail": ("thin:rail", [thing("rail", (-3, 7.98, 1), (-1, 8.02, 1.04), "rail",
                  axis=((-3, 8, 1.02), (-1, 8, 1.02)), width=(0.04, 0.04)),
                  thing("bracket", (-3, 8, 1), (-2.9, 9, 1.05))]),
    "hidden icon": ("hidden:mug", [thing("mug", (-1.4, 7.2, 0), (-1.2, 7.4, 0.25), "prop",
                    icon="mug.body")]),
    "narrow passage": ("passage:exit", [thing("chest", (0.2, 7.6, 0), (0.9, 9, 0.6)),
                       thing("barrel", (1.3, 7.6, 0), (4, 7.9, 1))]),
    "blocked door": ("door:exit", [thing("crate", (1.2, 8.3, 0), (1.6, 8.6, 0.5))]),
    "low ceiling": ("headroom:top", [thing("top", (-4, 5, 1.8), (4, 9.2, 1.9), "board")]),
    "floating jug": ("floating:jug", [thing("jug", (-1.4, 6.3, 0.95), (-1.2, 6.5, 1.25), "prop",
                     importance=0.7)]),
    "row of props": ("aligned:cup", [thing(f"cup.{n}", (-1.9 + n / 4, 6.1, 0.8),
                     (-1.8 + n / 4, 6.2, 0.9), "prop") for n in range(5)]),
}  # fmt: skip


def test_sound_room_has_no_fault() -> None:
    assert check3d.check(seen()) == []


@pytest.mark.parametrize("fault", FAULTS)
def test_check3d_reports_a_fault_alone(fault: str) -> None:
    found = check3d.check(seen(*FAULTS[fault][1]))
    assert [f.id for f in found] == [FAULTS[fault][0]]
    x, y = found[0].at or (-1, -1)
    assert 0 <= x < W and -H < y < 2 * H


def test_check3d_planted_faults_reported() -> None:
    """All at once, and the eighth: a question that nobody answered or waived."""
    planted = [t for _, some in FAULTS.values() for t in some]
    result = check3d.review(seen(*planted), {}, {}, "one")
    waiting = {i["id"] for i in result["items"] if i["state"] == "open"}
    wanted = {name for name, _ in FAULTS.values()} | {"load"}
    assert len(wanted) >= 8 and wanted <= waiting


def test_uneven_row_is_fine() -> None:
    places = (-1.9, -1.62, -1.41, -1.1, -0.86)
    cups = [thing(f"cup.{n}", (x, 6.1 + n % 2 / 20, 0.8), (x + 0.1, 6.2 + n % 2 / 20, 0.9), "prop")
            for n, x in enumerate(places)]  # fmt: skip
    assert check3d.check(seen(*cups)) == []


def test_answers_stay_and_faults_are_measured_again() -> None:
    brief = {title.lower(): "yes" for title in check3d.SECTIONS} | {"world": "Real, as in 1500."}
    faulty = seen(*FAULTS["blocked door"][1], *FAULTS["floating jug"][1])
    first = check3d.review(faulty, brief, {}, "one")
    assert first["open_items"] == 2 + len(check3d.JUDGED)
    for item in first["items"]:
        if item["by"] == "agent":
            item |= {"state": "pass", "why": "looked at it"}
        else:
            item |= {"state": "waived", "why": "the owner wants it" if "jug" in item["id"] else ""}
    second = check3d.review(faulty, brief, first, "one")
    assert second["open_items"] == 1  # a waiver without a reason does not count
    assert check3d.older(second) == 0
    third = check3d.review(seen(), brief, second, "two")
    assert third["open_items"] == 0
    states = {i["id"]: i["state"] for i in third["items"]}
    assert states["door:exit"] == "fixed" and states["floating:jug"] == "waived"
    assert check3d.older(third) == len(check3d.JUDGED)
    # the same fault again is open again
    assert check3d.review(faulty, brief, third, "one")["open_items"] == 1


def test_open_questions_and_extra_words_stay() -> None:
    mine = [{"id": "window", "says": "what is outside?", "state": "open"},
            {"id": "moon", "by": "owner", "says": "is it full?", "state": "pass", "why": "yes"},
            {"id": "people", "by": "agent", "state": "pass", "why": "fine",
             "source": "a book"}]  # fmt: skip
    old = {"model": "one", "items": mine, "notes": "ask again"}
    result = check3d.review(seen(), {}, old, "two")
    items = {i["id"]: i for i in result["items"]}
    assert items["window"]["state"] == "open" and items["moon"]["state"] == "pass"
    assert items["people"]["source"] == "a book" and result["notes"] == "ask again"
    # answered while the file was of model one, and read after the model changed
    assert items["moon"]["model"] == items["people"]["model"] == "one"
    assert check3d.older(result) == 2


def test_waiver_ends_when_the_fault_gets_worse() -> None:
    def low(z: float, old: dict[str, Any]) -> dict[str, Any]:
        room = seen(thing("top", (-4, 5, z), (4, 9.2, z + 0.1), "board"))
        result = check3d.review(room, {}, old, "one")
        item = next(i for i in result["items"] if i["id"] == "headroom:top")
        return {"items": [item]}

    first = low(1.95, {})
    first["items"][0] |= {"state": "waived", "why": "a low cellar"}
    same = low(1.93, first)
    assert same["items"][0]["state"] == "waived"
    worse = low(1.3, same)
    assert worse["items"][0]["state"] == "open"
    assert "worse than what was accepted (1.95)" in worse["items"][0]["says"]
    worse["items"][0]["state"] = "waived"
    assert low(1.3, low(1.3, worse))["items"][0]["state"] == "waived"


def test_two_rows_are_one_item() -> None:
    cups = [thing(f"cup.{n + 5 * row}", (-1.9 + n / 4, 6.1 + row / 3, 0.8),
                  (-1.8 + n / 4, 6.2 + row / 3, 0.9), "prop")
            for n in range(5) for row in (0, 1)]  # fmt: skip
    ids = [f.id for f in check3d.check(seen(*cups))]
    assert ids == ["aligned:cup"]


def test_stack_of_plates_is_fine() -> None:
    plates = [thing(f"plate.{n}", (-1.9, 6.1, 0.8 + n / 33), (-1.7, 6.3, 0.83 + n / 33), "prop")
              for n in range(5)]  # fmt: skip
    assert check3d.check(seen(*plates)) == []


def with_floor(*changes: dict[str, Any], without: str = "") -> Maps:
    """The same, with the `floor` map that Blender writes."""
    maps = seen(*changes, without=without)
    on = [i for i, t in maps.things.items() if t.role == "paving"]
    floor = np.isin(maps["object"], on).astype(np.uint8)
    return replace(maps, arrays={**maps.arrays, "floor": floor})


@pytest.mark.parametrize("height", [1.0, 0.5, -1.0, 2.7])
def test_every_level_is_measured(height: float) -> None:
    """Half of the room higher or lower: the faults of both halves are found, and no other."""
    halves = [thing("ground", (-4, 1, -0.1), (0, 9, 0), "paving"),
              thing("other", (0, 1, height - 0.1), (4, 9, height), "paving"),
              thing("top", (-4, 1, 6), (4, 9.2, 6.1)),
              thing("back", (-4, 9, -1), (4, 9.2, 6), "wall"),
              thing("exit", (1, 8.94, height), (1.9, 9, height + 2.1), "board", use="door"),
              thing("way", (-3, 8.94, 0), (-2.1, 9, 2.1), "board", use="door")]  # fmt: skip
    assert not [f for f in check3d.check(with_floor(*halves)) if f.kind in ("passage", "door")]
    crates = [thing("crate", (1.2, 8.3, height), (1.6, 8.6, height + 0.5)),
              thing("chest", (-2.8, 8.3, 0), (-2.4, 8.6, 0.5))]  # fmt: skip
    found = {f.id for f in check3d.check(with_floor(*halves, *crates))}
    assert {"door:exit", "door:way"} <= found


def test_kilometre_of_ground_is_measured_near_the_things() -> None:
    wide = thing("ground", (-1000, 1, -0.1), (1000, 1000, 0), "paving")
    assert check3d.check(with_floor(wide)) == []
    crate = FAULTS["blocked door"][1]
    assert [f.id for f in check3d.check(with_floor(wide, *crate))] == ["door:exit"]


def test_skyline_does_not_move_the_plan() -> None:
    wide = thing("ground", (-1000, 1, -0.1), (1000, 1000, 0), "paving")
    skyline = [thing(f"house.{n}", (n * 7 - 60, 130, 0), (n * 7 - 54, 140, 9 + n % 3), "wall")
               for n in range(20)]  # fmt: skip
    crate = FAULTS["blocked door"][1]
    assert [f.id for f in check3d.check(with_floor(wide, *skyline, *crate))] == ["door:exit"]
    gate = thing("gate", (100, 130, 0), (101, 130.1, 2), "board", use="door")
    found = {f.id: f.says for f in check3d.check(with_floor(wide, *skyline, gate))}
    assert "not checked" in found["passage:gate"]


def test_model_without_boxes_is_said() -> None:
    maps = seen()
    bare = {i: Thing(id=i, name=t.name, role=t.role) for i, t in maps.things.items()}
    empty = Maps(maps.scene_size, maps.camera, bare, maps.lights, maps.arrays)
    with pytest.raises(GuidedError, match="nothing to measure"):
        check3d.check(empty)


def test_fantasy_relaxes_but_still_tells() -> None:
    brief = {title.lower(): "yes" for title in check3d.SECTIONS} | {"world": "Fantasy: it floats."}
    result = check3d.review(seen(*FAULTS["floating jug"][1]), brief, {}, "one")
    jug = next(i for i in result["items"] if i["id"] == "floating:jug")
    assert jug["state"] == "open" and jug["optional"] is True
    assert result["open_items"] == len(check3d.JUDGED) - 2


def test_check3d_command_writes_brief_and_review(
    small_scene: Callable[..., Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = small_scene(tmp_path) / "shed"

    def run() -> dict[str, Any]:
        capsys.readouterr()
        main(["scene", "check3d", "shed", "--workspace", str(tmp_path), "--json"])
        answer: dict[str, Any] = json.loads(capsys.readouterr().out)
        return answer

    answer = run()
    assert answer["ok"], answer
    assert any("brief.md does not say: Which years?" in text for text in answer["warnings"])
    text = (folder / "brief.md").read_text("utf-8")
    assert check3d.read_brief(folder / "brief.md")["period"] == ""
    (folder / "brief.md").write_text(text.replace("## Period\n", "## Period\n\n1500\n"), "utf-8")
    assert run()["data"]["open_items"] == answer["data"]["open_items"] - 1
    assert "1500" in (folder / "brief.md").read_text("utf-8")
    (folder / "review.json").write_text('{"items": [3]}', encoding="utf-8")
    assert "list of items" in run()["error"]["message"]
    (folder / "review.json").write_text('{"items": [{"id": "a"}, {"id": "a"}]}', encoding="utf-8")
    assert "two items have the same id: a" in run()["error"]["message"]


def test_tavern_floor_and_ways() -> None:
    folder = Path(__file__).resolve().parents[1] / "fixtures/guided/tavern/maps"
    found = {f.id for f in check3d.check(load_maps(folder))}
    assert not {i for i in found if i.startswith(("passage", "door", "aligned"))}
    assert len(found) < 15
