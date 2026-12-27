"""Checks every part gets for free, plus specific checks for individual parts."""

from collections import Counter

import numpy as np
import pytest
from build123d import Box, Mesher, import_step
from OCP.OCP.BRepGProp import BRepGProp
from OCP.OCP.GProp import GProp_GProps
from pydantic import ValidationError

from cadcode.export import export, file_stem
from cadcode.part import load_part, part_names
from cadcode.parts import l_bracket

MIN_EDGE_MM = 0.05  # anything shorter is almost always a sliver left by a boolean or fillet


def cases():
    """Every part at its defaults, plus any `VARIANTS` its module lists."""
    for name in part_names():
        module = load_part(name)
        for params in [module.Params(), *getattr(module, "VARIANTS", [])]:
            yield pytest.param((module, params), id=file_stem(name, params))


@pytest.fixture(scope="module", params=cases())
def part(request):
    module, params = request.param
    return module.build(params)


def exact_volume(shape):
    """The volume to within one part in 10⁷. `shape.volume` can be 1% off for lofted surfaces."""
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, properties, 1e-7, False, False)
    return properties.Mass()


def stl_triangles(path):
    """Triangle corners from a binary STL, as an (n, 3, 3) array."""
    record = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
    return np.fromfile(path, record, offset=84)["corners"].astype(float)


def open_edges(triangles):
    """Count mesh edges that lack exactly one neighbour running the opposite way."""
    _, ids = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    corners = ids.reshape(-1, 3)
    edges = Counter((int(t[i]), int(t[i - 2])) for t in corners for i in range(3))
    return sum(n != 1 or edges[b, a] != 1 for (a, b), n in edges.items())


def manifold_meshes(path):
    """Whether each mesh in a 3MF file is watertight, according to lib3mf.

    `Mesher.read` would also turn the mesh back into a solid, which takes far longer
    than the check: over half a minute for a large part.
    """
    mesher = Mesher()
    assert mesher.model is not None
    mesher.model.QueryReader("3mf").ReadFromFile(str(path))
    meshes = mesher.model.GetMeshObjects()
    result = []
    while meshes.MoveNext():
        result.append(meshes.GetCurrentMeshObject().IsManifoldAndOriented())
    return result


def test_part_is_one_valid_solid(part):
    assert part.is_valid
    assert len(part.solids()) == 1
    assert part.volume > 0


def test_part_has_no_sliver_edges(part):
    assert min(edge.length for edge in part.edges()) > MIN_EDGE_MM


def test_step_round_trip_keeps_volume(part, tmp_path):
    export(part, tmp_path / "part.step")
    exported = import_step(tmp_path / "part.step")
    assert exact_volume(exported) == pytest.approx(exact_volume(part), rel=1e-6)


def test_stl_is_watertight(part, tmp_path):
    export(part, tmp_path / "part.stl")
    triangles = stl_triangles(tmp_path / "part.stl")
    assert open_edges(triangles) == 0
    volume = np.linalg.det(triangles).sum() / 6
    assert volume == pytest.approx(exact_volume(part), rel=0.01)


def test_3mf_is_watertight(part, tmp_path):
    export(part, tmp_path / "part.3mf")
    assert manifold_meshes(tmp_path / "part.3mf") == [True]


def test_open_edges_spots_a_hole(tmp_path):
    export(Box(1, 1, 1), tmp_path / "box.stl")
    triangles = stl_triangles(tmp_path / "box.stl")
    assert open_edges(triangles) == 0
    assert open_edges(triangles[1:]) == 3


def test_l_bracket_follows_its_parameters():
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
def test_l_bracket_rejects_bad_parameters(bad):
    with pytest.raises(ValidationError):
        l_bracket.Params(**bad)


def test_file_name_lists_only_changed_parameters():
    assert file_stem("l_bracket", l_bracket.Params()) == "l_bracket"
    assert file_stem("l_bracket", l_bracket.Params(width=50)) == "l_bracket-width=50.0"
