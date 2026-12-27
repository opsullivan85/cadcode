"""Checks that every part gets for free. A part's own tests go beside it, in `<part>_test.py`."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple, cast

import numpy as np
import pytest
from _pytest.mark import ParameterSet
from build123d import Mesher, Part, import_step
from pydantic import ValidationError

from cadcode.assembly import assemblies, build_assembly, collisions
from cadcode.checks import MIN_EDGE_MM, exact_volume, open_edges, stl_triangles
from cadcode.export import export, file_stem
from cadcode.part import PartParams, load_part, part_names, scale_params

NUDGE = 0.01  # how far to scale the defaults, both ways


class Case(NamedTuple):
    part: str
    params: PartParams
    scale: float = 1

    def scaled_params(self) -> PartParams:
        if self.scale == 1:
            return self.params
        try:
            return scale_params(self.params, self.scale)
        except ValidationError as error:  # a clear refusal is fine, as in `cad sweep`
            pytest.skip(f"the part rejects this: {error.errors()[0]['msg']}")


def cases(name: str) -> Iterator[tuple[str, Case]]:
    """A part at its defaults, at any `VARIANTS`, and with the defaults nudged up and down."""
    module = load_part(name)
    defaults = module.Params()
    for params in [defaults, *getattr(module, "VARIANTS", [])]:
        yield file_stem(name, params), Case(name, params)
    for scale in (1 - NUDGE, 1 + NUDGE):
        yield f"{name}-scaled={scale:g}", Case(name, defaults, scale)


def part_cases() -> Iterator[ParameterSet]:
    for name in part_names():
        for label, case in cases(name):
            yield pytest.param(case, id=label)


def assembly_cases() -> Iterator[ParameterSet]:
    for name in part_names():
        for assembly in assemblies(load_part(name)):
            for label, case in cases(name):
                yield pytest.param(case, assembly, id=f"{assembly}-{label}")


@pytest.fixture(scope="module", params=part_cases())
def part(request: pytest.FixtureRequest) -> Part:
    case: Case = request.param
    return load_part(case.part).build(case.scaled_params())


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


@pytest.mark.parametrize(("case", "assembly"), list(assembly_cases()))
def test_assembled_parts_do_not_collide(case: Case, assembly: str) -> None:
    built = build_assembly(load_part(case.part), assembly, case.scaled_params())
    assert list(collisions(built)) == []
