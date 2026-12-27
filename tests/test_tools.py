"""Tests for the helpers that parts are written with."""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from build123d import Box, BuildPart, Location, export_brep
from pydantic import Field, ValidationError

from cadcode import app
from cadcode.compare import REFERENCES, Comparison, compare, load_reference
from cadcode.export import MAX_STEM, export, file_stem, params_record
from cadcode.part import PartParams, changed_params, load_part, make_params, part_names, walk_params
from cadcode.select import edge_at, face_at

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
def test_part_matches_its_reference(name):
    module = load_part(name)
    reference = load_reference(ROOT / REFERENCES / f"{name}.step")
    tolerance = getattr(module, "REFERENCE_TOLERANCE_MM3", 1.0)
    result = compare(module.build(module.Params()), reference)
    assert result.matches(tolerance), result.report(tolerance)


def test_compare_finds_missing_and_extra_material():
    reference = Box(10, 10, 10)
    assert compare(Box(10, 10, 10), reference).matches()
    result = compare(Box(10, 10, 10).moved(Location((1, 0, 0))), reference)
    assert result.reliable()
    assert not result.matches()
    assert (result.missing_volume, result.extra_volume) == pytest.approx((100, 100))
    assert "MISMATCH" in result.report()


def test_compare_distrusts_overlapping_solids_with_nothing_in_common():
    a, b = Box(10, 10, 10), Box(10, 10, 10)
    failed = Comparison(1000, 1000, a.solids(), b.solids(), True, boxes_overlap=True)
    assert not failed.reliable()
    assert compare(a, b.moved(Location((20, 0, 0)))).reliable()


def test_compare_reads_a_step_file(tmp_path):
    export(Box(1, 2, 3), tmp_path / "box.step")
    assert compare(Box(1, 2, 3), load_reference(tmp_path / "box.step")).matches()
    with pytest.raises(ValueError, match="no reference"):
        load_reference(tmp_path / "absent.step")


def test_edge_and_face_are_picked_by_position():
    box = Box(2, 4, 6)
    assert edge_at(box, (1, 2, 0)).length == pytest.approx(6)
    assert face_at(box, (1, 0, 0)).area == pytest.approx(24)
    with BuildPart() as builder:
        Box(2, 4, 6)
    assert edge_at(builder, (1, 2, 0)).length == pytest.approx(6)


@pytest.mark.parametrize(
    ("point", "message"), [((1.5, 2, 0), "nearest is 0.500"), ((1, 2, 3), "3 edges")]
)
def test_edge_at_refuses_to_guess(point, message):
    with pytest.raises(ValueError, match=message):
        edge_at(Box(2, 4, 6), point)


def test_groups_are_set_and_listed_by_dotted_name():
    params = make_params(Tray, {"mug.height": "30"})
    assert (params.mug.diameter, params.mug.height) == (80, 30)  # keeps the group's default
    assert [name for name, _, _ in walk_params(params)] == ["wall", "mug.diameter", "mug.height"]
    assert changed_params(params) == {"mug.height": 30}
    assert file_stem("tray", params) == "tray-mug.height=30.0"


@pytest.mark.parametrize("key", ["mug", "mug.widht", "wall.thickness", "cup.height"])
def test_bad_dotted_names_are_rejected(key):
    with pytest.raises((ValueError, ValidationError)):
        make_params(Tray, {key: 1})


def test_long_file_names_are_hashed_and_recorded():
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


def test_app_builds_something_it_can_send_between_processes(monkeypatch, tmp_path):
    import pickle

    monkeypatch.setattr(app, "show", lambda *args, **kwargs: None)
    result = app.build_and_show("l_bracket", {"width": 50}, 0, app.Camera.KEEP)
    assert isinstance(result, app.Built)
    assert result.command == "uv run cad build l_bracket -s width=50.0"
    export(pickle.loads(pickle.dumps(result)).part, tmp_path / "part.step")
    failed = app.build_and_show("l_bracket", {"width": -1}, 0, app.Camera.KEEP)
    assert isinstance(failed, app.Failed)
    assert failed.message.startswith("width: ")
    assert list(failed.fields) == ["width"]


def test_freecad_dump_reports_variables_and_selected_edges(tmp_path):
    document = """<Document>
      <Objects><Object name="Vars" type="App::VarSet"/>
        <Object name="Fillet" type="PartDesign::Fillet"/></Objects>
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
    command = [sys.executable, ROOT / "tools/freecad_dump.py", tmp_path / "model.FCStd"]
    output = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert "var width: 12.5" in output
    assert "Radius: 3" in output
    assert "Edge1: LINE from (-0.500, -1.000, -1.500)" in output
