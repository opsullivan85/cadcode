"""Checks that apply to any part: sound geometry, a watertight mesh, and printability."""

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from build123d import Part
from build123d.topology import Shape
from numpy.typing import NDArray
from OCP.OCP.BRepGProp import BRepGProp
from OCP.OCP.GProp import GProp_GProps

from cadcode.export import export

MIN_EDGE_MM = 0.05  # anything shorter is almost always a sliver left by a boolean or fillet
BED_MM = 0.01  # this close to the lowest point counts as on the print bed
FLAT_DEG = 89.5  # an underside this close to level is a bridge
MIN_AREA_MM2 = 1  # smaller overhangs aren't worth reporting

type Triangles = NDArray[np.float64]  # corners, as an (n, 3, 3) array


def exact_volume(shape: Shape[Any], accuracy: float = 1e-7) -> float:
    """The volume to within a fraction `accuracy`: a larger one can be far quicker.

    `shape.volume` can be 1% off for lofted surfaces.
    """
    properties = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, properties, accuracy, False, False)
    return properties.Mass()


def stl_triangles(path: Path) -> Triangles:
    """The triangles in a binary STL."""
    record = np.dtype([("normal", "<f4", 3), ("corners", "<f4", (3, 3)), ("attribute", "<u2")])
    return np.fromfile(path, record, offset=84)["corners"].astype(float)


def mesh(part: Part) -> Triangles:
    """The part as it would be exported for printing."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "part.stl"
        export(part, path)
        return stl_triangles(path)


def _corner_ids(triangles: Triangles) -> NDArray[np.intp]:
    """A number for each distinct corner, as an (n, 3) array."""
    _, ids = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    return ids.reshape(-1, 3)


def open_edges(triangles: Triangles) -> int:
    """Count mesh edges that lack exactly one neighbour running the opposite way."""
    ids = _corner_ids(triangles)
    size = int(ids.max()) + 1
    start, end = ids.ravel(), np.roll(ids, -1, axis=1).ravel()
    edges, counts = np.unique(start * size + end, return_counts=True)
    twins = edges % size * size + edges // size
    return int(np.count_nonzero((counts != 1) | ~np.isin(twins, edges[counts == 1])))


def problems(part: Part, triangles: Triangles | None = None) -> list[str]:
    """What's wrong with a part's geometry. Empty if it's sound."""
    found: list[str] = []
    if not part.is_valid:
        found.append("not a valid solid")
    if (count := len(part.solids())) != 1:
        found.append(f"{count} separate solids")
    shortest = min(part.edges(), key=lambda edge: edge.length)
    if shortest.length <= MIN_EDGE_MM:
        at = shortest.center()
        where = f"{at.X:.2f}, {at.Y:.2f}, {at.Z:.2f}"
        found.append(f"sliver edge, {shortest.length:.3f} mm long at ({where})")
    if count := open_edges(mesh(part) if triangles is None else triangles):
        found.append(f"mesh isn't watertight: {count} open edges")
    return found


@dataclass(frozen=True)
class Overhang:
    angle: float  # steepest, in degrees from vertical; 90 is level
    area: float
    low: tuple[float, ...]  # corners of its bounding box
    high: tuple[float, ...]

    def __str__(self) -> str:
        kind = "bridge" if self.angle >= FLAT_DEG else f"{self.angle:.0f}° overhang"
        low, high = (", ".join(f"{c:.1f}" for c in v) for v in (self.low, self.high))
        return f"{kind}, {self.area:.0f} mm² from ({low}) to ({high})"


def overhangs(
    triangles: Triangles, limit: float = 45, up: tuple[float, float, float] = (0, 0, 1)
) -> list[Overhang]:
    """Undersides leaning more than `limit` degrees from vertical when printed with `up` up.

    Faces on the print bed don't count. Touching triangles are reported as one.
    """
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    size = np.linalg.norm(normals, axis=1)
    height = triangles @ np.array(up)
    with np.errstate(invalid="ignore", divide="ignore"):
        angle = np.degrees(np.arcsin(np.clip(-(normals @ np.array(up)) / size, -1, 1)))
    # A little leeway, so that a face at exactly the limit passes.
    steep = (size > 0) & (angle > limit + 0.1) & (height.max(axis=1) > height.min() + BED_MM)

    found: list[Overhang] = []
    for group in (steep & (angle >= FLAT_DEG), steep & (angle < FLAT_DEG)):
        if not group.any():
            continue
        corners, angles, areas = triangles[group], angle[group], size[group] / 2
        ids = _corner_ids(corners)
        labels = np.arange(ids.max() + 1)
        while True:  # spread the lowest label until each touching patch shares one
            before = labels.copy()
            np.minimum.at(labels, ids.ravel(), np.repeat(labels[ids].min(axis=1), 3))
            if np.array_equal(before, labels):
                break
        patches = labels[ids[:, 0]]
        for patch in np.unique(patches):
            mine = patches == patch
            points = corners[mine].reshape(-1, 3)
            if (area := float(areas[mine].sum())) >= MIN_AREA_MM2:
                low, high = (tuple(map(float, f(axis=0))) for f in (points.min, points.max))
                found.append(Overhang(float(angles[mine].max()), area, low, high))
    return sorted(found, key=lambda o: -o.area)
