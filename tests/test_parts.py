"""Checks every part gets for free, plus specific checks for individual parts."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from _pytest.mark import ParameterSet
from build123d import Box, Mesher, Part, import_step
from pydantic import ValidationError

from cadcode.assembly import assemblies, build_assembly, collisions
from cadcode.checks import MIN_EDGE_MM, exact_volume, open_edges, stl_triangles
from cadcode.export import export, file_stem
from cadcode.part import PartParams, load_part, part_names
from cadcode.parts import l_bracket


def cases() -> Iterator[ParameterSet]:
    """Every part at its defaults, plus any `VARIANTS` its module lists."""
    for name in part_names():
        module = load_part(name)
        for params in [module.Params(), *getattr(module, "VARIANTS", [])]:
            yield pytest.param((module, params), id=file_stem(name, params))


@pytest.fixture(scope="module", params=cases())
def part(request: pytest.FixtureRequest) -> Part:
    module, params = request.param
    return module.build(params)


def manifold_meshes(path: Path) -> list[bool]:
    """Whether each mesh in a 3MF file is watertight, according to lib3mf.

    `Mesher.read` would also turn the mesh back into a solid, which takes far longer
    than the check: over half a minute for a large part.
    """
    model = cast(Any, Mesher()).model
    model.QueryReader("3mf").ReadFromFile(str(path))
    meshes = model.GetMeshObjects()
    result: list[bool] = []
    while meshes.MoveNext():
        result.append(meshes.GetCurrentMeshObject().IsManifoldAndOriented())
    return result


def test_part_is_one_valid_solid(part: Part) -> None:
    assert part.is_valid
    assert len(part.solids()) == 1
    assert part.volume > 0


def test_part_has_no_sliver_edges(part: Part) -> None:
    assert min(edge.length for edge in part.edges()) > MIN_EDGE_MM


def test_step_round_trip_keeps_volume(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.step")
    exported = import_step(tmp_path / "part.step")
    assert exact_volume(exported) == pytest.approx(exact_volume(part), rel=1e-6)


def test_stl_is_watertight(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.stl")
    triangles = stl_triangles(tmp_path / "part.stl")
    assert open_edges(triangles) == 0
    volume = np.linalg.det(triangles).sum() / 6
    assert volume == pytest.approx(exact_volume(part), rel=0.01)


def test_3mf_is_watertight(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.3mf")
    assert manifold_meshes(tmp_path / "part.3mf") == [True]


def assembly_cases() -> Iterator[ParameterSet]:
    """Every assembly, at the part's defaults and each of its `VARIANTS`."""
    for name in part_names():
        module = load_part(name)
        for assembly in assemblies(module):
            for params in [module.Params(), *getattr(module, "VARIANTS", [])]:
                case = f"{assembly}-{file_stem(name, params)}"
                yield pytest.param(name, assembly, params, id=case)


@pytest.mark.parametrize(("name", "assembly", "params"), list(assembly_cases()))
def test_assembled_parts_do_not_collide(name: str, assembly: str, params: PartParams) -> None:
    assert list(collisions(build_assembly(load_part(name), assembly, params))) == []


def test_open_edges_spots_a_hole(tmp_path: Path) -> None:
    export(Box(1, 1, 1), tmp_path / "box.stl")
    triangles = stl_triangles(tmp_path / "box.stl")
    assert open_edges(triangles) == 0
    assert open_edges(triangles[1:]) == 3


def test_l_bracket_follows_its_parameters() -> None:
    p = l_bracket.Params(width=60, base_length=50, wall_height=30, thickness=4)
    part = l_bracket.build(p)
    size = part.bounding_box().size
    assert (size.X, size.Y, size.Z) == pytest.approx((50, 60, 30), abs=1e-3)
    # 6 outer planes + 2 inner flats + 1 bend fillet + 4 holes
    assert len(part.faces()) == 13


@pytest.mark.parametrize(
    "bad",
    [{"width": -1}, {"hole_spacing": 38}, {"wall_height": 12}, {"screw": "M99"}, {"widht": 40}],
)
def test_l_bracket_rejects_bad_parameters(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        l_bracket.Params(**bad)


def test_file_name_lists_only_changed_parameters() -> None:
    assert file_stem("l_bracket", l_bracket.Params()) == "l_bracket"
    assert file_stem("l_bracket", l_bracket.Params(width=50)) == "l_bracket-width=50.0"
