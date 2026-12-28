"""Tests for the helpers that parts are written with."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Annotated, Any

import pytest
from build123d import Box, BuildPart, Compound, Location, Pos, export_brep
from pydantic import Field, ValidationError

from cadcode import app, cli
from cadcode.assembly import assemble, collisions
from cadcode.checks import mesh, open_edges, overhangs, problems, stl_triangles
from cadcode.compare import REFERENCES, Comparison, compare, load_reference
from cadcode.export import MAX_STEM, export, file_stem, params_record
from cadcode.part import (
    PartParams,
    changed_params,
    load_part,
    make_params,
    part_names,
    scale_params,
    walk_params,
)
from cadcode.render import render
from cadcode.select import edge_at, face_at
from cadcode.shapes import as_part, children_of
from cadcode.sweep import NO_SWEEP, attempt, nudges, swept

ROOT = Path(__file__).parents[1]


class Cup(PartParams):
    diameter: float = Field(default=10, gt=0)
    height: float = Field(default=20, gt=0)


class Tray(PartParams):
    wall: float = Field(default=2, gt=0)
    mug: Cup = Cup(diameter=80)


@pytest.mark.parametrize(
    "name", [n for n in part_names() if (ROOT / REFERENCES / f"{n}.step").exists()]
)
def test_part_matches_its_reference(name: str) -> None:
    module = load_part(name)
    reference = load_reference(ROOT / REFERENCES / f"{name}.step")
    tolerance = getattr(module, "REFERENCE_TOLERANCE_MM3", 1.0)
    result = compare(module.build(module.Params()), reference)
    assert result.matches(tolerance), result.report(tolerance)


def test_compare_finds_missing_and_extra_material() -> None:
    reference = Box(10, 10, 10)
    assert compare(Box(10, 10, 10), reference).matches()
    result = compare(Box(10, 10, 10).moved(Location((1, 0, 0))), reference)
    assert result.reliable()
    assert not result.matches()
    assert (result.missing_volume, result.extra_volume) == pytest.approx((100, 100))
    assert "MISMATCH" in result.report()


def test_compare_distrusts_overlapping_solids_with_nothing_in_common() -> None:
    a, b = Box(10, 10, 10), Box(10, 10, 10)
    failed = Comparison(1000, 1000, a.solids(), b.solids(), True, boxes_overlap=True)
    assert not failed.reliable()
    assert compare(a, b.moved(Location((20, 0, 0)))).reliable()


def test_compare_reads_a_step_file(tmp_path: Path) -> None:
    export(Box(1, 2, 3), tmp_path / "box.step")
    assert compare(Box(1, 2, 3), load_reference(tmp_path / "box.step")).matches()
    with pytest.raises(ValueError, match="no reference"):
        load_reference(tmp_path / "absent.step")


def test_edge_and_face_are_picked_by_position() -> None:
    box = Box(2, 4, 6)
    assert edge_at(box, (1, 2, 0)).length == pytest.approx(6)
    assert face_at(box, (1, 0, 0)).area == pytest.approx(24)
    with BuildPart() as builder:
        Box(2, 4, 6)
    assert edge_at(builder, (1, 2, 0)).length == pytest.approx(6)


@pytest.mark.parametrize(
    ("point", "message"), [((1.5, 2, 0), "nearest is 0.500"), ((1, 2, 3), "3 edges")]
)
def test_edge_at_refuses_to_guess(point: tuple[float, float, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        edge_at(Box(2, 4, 6), point)


def test_groups_are_set_and_listed_by_dotted_name() -> None:
    params = make_params(Tray, {"mug.height": "30"})
    assert (params.mug.diameter, params.mug.height) == (80, 30)  # keeps the group's default
    assert [name for name, _, _ in walk_params(params)] == ["wall", "mug.diameter", "mug.height"]
    assert changed_params(params) == {"mug.height": 30}
    assert file_stem("tray", params) == "tray-mug.height=30.0"
    assert file_stem("tray", Tray()) == "tray"


def test_scaling_reaches_into_groups() -> None:
    params = scale_params(Tray(), 1.5)
    assert [value for _, _, value in walk_params(params)] == [3, 120, 30]


def test_test_modules_are_not_parts() -> None:
    assert "examples.l_bracket" in part_names()
    assert not [name for name in part_names() if name.endswith("_test")]


@pytest.mark.parametrize("key", ["mug", "mug.widht", "wall.thickness", "cup.height"])
def test_bad_dotted_names_are_rejected(key: str) -> None:
    with pytest.raises((ValueError, ValidationError)):
        make_params(Tray, {key: 1})


def test_long_file_names_are_hashed_and_recorded() -> None:
    short = make_params(Tray, {"wall": 3})
    assert params_record("tray", short) is None
    params = make_params(Tray, {"wall": 3, "mug.height": 31, "mug.diameter": 81})
    name = "t" * MAX_STEM
    stem = file_stem(name, params)
    assert len(stem) == MAX_STEM + 11
    assert stem != file_stem(name, short)
    record = params_record(name, params)
    assert record is not None
    assert json.loads(record)["params"] == {"wall": 3, "mug.diameter": 81, "mug.height": 31}


def test_app_builds_something_it_can_send_between_processes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import pickle

    def ignore(*_: Any, **__: Any) -> None:
        pass

    monkeypatch.setattr(app, "show", ignore)
    result = app.build_and_show("examples.l_bracket", {"width": 50}, 0, app.Camera.KEEP)
    assert isinstance(result, app.Built)
    assert result.command == "uv run cad build examples.l_bracket -s width=50.0"
    export(pickle.loads(pickle.dumps(result)).part, tmp_path / "part.step")
    failed = app.build_and_show("examples.l_bracket", {"width": -1}, 0, app.Camera.KEEP)
    assert isinstance(failed, app.Failed)
    assert failed.message.startswith("width: ")
    assert list(failed.fields) == ["width"]


def test_freecad_dump_reports_variables_and_selected_edges(tmp_path: Path) -> None:
    document = """<Document>
      <Objects><Object name="Vars" type="App::VarSet"/>
        <Object name="Fillet" type="PartDesign::Fillet"/>
        <Object name="Body" type="PartDesign::Body"/></Objects>
      <ObjectData>
        <Object name="Vars"><Properties>
          <Property name="width" group="Base"><Float value="12.5"/></Property>
        </Properties></Object>
        <Object name="Fillet"><Properties>
          <Property name="Base"><LinkSub value="Pad"><Sub value="Edge1"/></LinkSub></Property>
          <Property name="Radius"><Float value="3"/></Property>
        </Properties></Object>
      </ObjectData></Document>"""
    export_brep(Box(1, 2, 3), tmp_path / "pad.brp")
    with zipfile.ZipFile(tmp_path / "model.FCStd", "w") as archive:
        archive.writestr("Document.xml", document)
        archive.write(tmp_path / "pad.brp", "Pad.Shape.brp")
        archive.write(tmp_path / "pad.brp", "Body.Shape.brp")
    step = tmp_path / "body.step"
    script = ROOT / "tools/freecad_dump.py"
    command = [sys.executable, script, tmp_path / "model.FCStd", "--step", step]
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert "var width: 12.5" in output
    assert "Radius: 3" in output
    assert "Edge1: LINE from (-0.500, -1.000, -1.500)" in output
    assert compare(Box(1, 2, 3), load_reference(step)).matches()


def test_an_assembly_can_use_a_part_twice_and_reports_collisions() -> None:
    box = Box(10, 10, 10)
    touching = assemble(a=box, b=Pos(10, 0, 0) * box)
    assert [child.label for child in children_of(touching)] == ["a", "b"]
    assert list(collisions(touching)) == []
    [(first, second, volume)] = collisions(assemble(a=box, b=Pos(9, 0, 0) * box))
    assert (first, second) == ("a", "b")
    assert volume == pytest.approx(100)


def test_open_edges_spots_a_hole(tmp_path: Path) -> None:
    export(Box(1, 1, 1), tmp_path / "box.stl")
    triangles = stl_triangles(tmp_path / "box.stl")
    assert open_edges(triangles) == 0
    assert open_edges(triangles[1:]) == 3


def test_problems_are_described() -> None:
    assert problems(Box(1, 1, 1)) == []
    apart = Box(1, 1, 1) + Pos(5, 0, 0) * Box(1, 1, 0.01)
    found = "; ".join(problems(as_part(apart)))
    assert "2 separate solids" in found
    assert "sliver edge, 0.010 mm" in found


def test_overhangs_depend_on_which_way_is_up() -> None:
    slotted = Box(10, 10, 2) - Pos(0, 0, -1) * Box(6, 20, 2)  # along the underside
    table = mesh(as_part(slotted))
    [bridge] = overhangs(table)
    assert bridge.angle == pytest.approx(90)
    assert bridge.area == pytest.approx(60)
    assert bridge.low == pytest.approx((-3, -5, 0))
    assert overhangs(table, up=(0, 0, -1)) == []


def reddish_pixels(path: Path) -> int:
    from matplotlib.image import imread

    pixels: Any = imread(path)
    return int((pixels[..., 0] > pixels[..., 2] + 0.15).sum())


def test_render_draws_each_part_of_an_assembly(tmp_path: Path) -> None:
    box = Box(10, 10, 10)
    pair = assemble(a=box, b=Pos(20, 0, 0) * box)
    render(pair, tmp_path / "both.png", views=("front",))
    assert reddish_pixels(tmp_path / "both.png") > 0  # the second part's color
    render(pair, tmp_path / "cut.png", views=("front",), section=("x", 6))
    assert reddish_pixels(tmp_path / "cut.png") == 0  # it's wholly beyond the cut


def test_render_explains_bad_requests(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown view"):
        render(Box(1, 1, 1), tmp_path / "x.png", views=("sideways",))
    with pytest.raises(ValueError, match="removes everything"):
        render(Compound(children=[Box(1, 1, 1)]), tmp_path / "x.png", section=("x", -9))


def test_sweep_nudges_numbers_only() -> None:
    names = [name for name, _ in nudges(make_params(Tray, {}), factors=(0.9, 1.1))]
    assert names == ["wall", "wall", "mug.diameter", "mug.diameter", "mug.height", "mug.height"]


class Marked(PartParams):
    wall: Annotated[float, NO_SWEEP] = Field(default=2, gt=0)
    depth: float = Field(default=5, gt=0)
    mug: Cup = Cup()
    spare: Annotated[Cup, NO_SWEEP] = Cup()


class Nested(PartParams):
    inner: Marked = Marked()


def test_sweep_leaves_out_what_is_marked_or_excluded() -> None:
    spare = ["spare.diameter", "spare.height"]
    mug = ["mug.diameter", "mug.height"]
    assert swept(Marked()) == (["depth", *mug], ["wall", *spare])
    assert swept(Marked(), exclude=["mug"]) == (["depth"], ["wall", *mug, *spare])
    assert swept(Marked(), names=["wall", "depth"]) == (["wall", "depth"], [])
    assert swept(Nested())[0] == ["inner.depth", "inner.mug.diameter", "inner.mug.height"]
    with pytest.raises(ValueError, match="unknown parameter 'mu'"):
        swept(Marked(), exclude=["mu"])


def test_sweep_tells_rejected_from_broken() -> None:
    assert attempt("examples.l_bracket", {}, "width", 50.0).status == "ok"
    rejected = attempt("examples.l_bracket", {}, "width", 20.0)
    assert (rejected.status, rejected.change) == ("rejected", "width=20")
    assert "overhang the width" in rejected.detail


def test_check_command_fails_on_problems(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["cad", "check", "examples.l_bracket"])
    cli.main()
    assert "undersides" in capsys.readouterr().out

    def broken(*_: Any) -> list[str]:
        return ["it broke"]

    monkeypatch.setattr("cadcode.checks.problems", broken)
    with pytest.raises(SystemExit):
        cli.main()
    assert "it broke" in capsys.readouterr().out
