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
from cadcode.compare import TOLERANCE_MM3, compare, load_reference
from cadcode.export import export, file_stem
from cadcode.part import PartParams, load_part, part_names, scale_params
from cadcode.project import find_project

NUDGE = 0.01  # how far to scale the defaults, both ways
# Enough for these comparisons, and three times faster than the default.
VOLUME_ACCURACY = 1e-3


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


def cases(name: str, nudged: bool = True) -> Iterator[tuple[str, Case]]:
    """A part at its defaults and any `VARIANTS`, and with the defaults nudged up and down."""
    module = load_part(name)
    defaults = module.Params()
    for params in [defaults, *getattr(module, "VARIANTS", [])]:
        yield file_stem(name, params), Case(name, params)
    for scale in (1 - NUDGE, 1 + NUDGE) if nudged else ():
        yield f"{name}-scaled={scale:g}", Case(name, defaults, scale)


def together(label: str) -> pytest.MarkDecorator:
    """Runs tests in one process, so that they share what `build` remembers."""
    return pytest.mark.xdist_group(label)


def part_cases(nudged: bool = True) -> Iterator[ParameterSet]:
    for name in part_names():
        for label, case in cases(name, nudged):
            yield pytest.param(case, id=label, marks=together(label))


def assembly_cases() -> Iterator[ParameterSet]:
    for name in part_names():
        for assembly in assemblies(load_part(name)):
            for label, case in cases(name):
                yield pytest.param(case, assembly, id=f"{assembly}-{label}", marks=together(label))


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


# A nudge doesn't change how files are written, so the exports skip those cases.
as_modeled = pytest.mark.parametrize("part", list(part_cases(nudged=False)), indirect=True)


@as_modeled
def test_step_round_trip_keeps_volume(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.step")
    exported = import_step(tmp_path / "part.step")
    before, after = (exact_volume(shape, VOLUME_ACCURACY) for shape in (part, exported))
    assert after == pytest.approx(before, rel=1e-5)


def test_stl_is_watertight(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.stl")
    triangles = stl_triangles(tmp_path / "part.stl")
    assert open_edges(triangles) == 0
    volume = np.linalg.det(triangles).sum() / 6
    assert volume == pytest.approx(exact_volume(part, VOLUME_ACCURACY), rel=0.01)


@as_modeled
def test_3mf_is_watertight(part: Part, tmp_path: Path) -> None:
    export(part, tmp_path / "part.3mf")
    assert manifold_meshes(tmp_path / "part.3mf") == [True]


@pytest.mark.parametrize(("case", "assembly"), list(assembly_cases()))
def test_assembled_parts_do_not_collide(case: Case, assembly: str) -> None:
    built = build_assembly(load_part(case.part), assembly, case.scaled_params())
    assert list(collisions(built)) == []


def reference_file(name: str) -> Path:
    return find_project().references / f"{name}.step"


def reference_cases() -> Iterator[ParameterSet]:
    for name in part_names():
        if reference_file(name).is_file():
            case = Case(name, load_part(name).Params())
            yield pytest.param(case, id=name, marks=together(name))


@pytest.mark.parametrize("case", list(reference_cases()))
def test_part_matches_its_reference(case: Case) -> None:
    module = load_part(case.part)
    tolerance = getattr(module, "REFERENCE_TOLERANCE_MM3", TOLERANCE_MM3)
    result = compare(module.build(case.params), load_reference(reference_file(case.part)))
    assert result.matches(tolerance), result.report(tolerance)
