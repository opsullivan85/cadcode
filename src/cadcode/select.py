"""Picking edges and faces by where they are.

`sort_by_distance(point)[0]` always returns something, so a changed parameter can
silently move a fillet to the wrong edge. These raise instead.
"""

from typing import Any

from build123d import Builder, Edge, Face, Shape, VectorLike

TOLERANCE_MM = 0.01


def _only_at[S: Shape[Any]](found: list[S], point: VectorLike, kind: str, tolerance: float) -> S:
    near = [(shape.distance_to(point), shape) for shape in found]
    hits = [shape for distance, shape in near if distance <= tolerance]
    if len(hits) == 1:
        return hits[0]
    where = tuple(round(float(c), 3) for c in point)  # pyright: ignore[reportArgumentType, reportGeneralTypeIssues]
    if hits:
        raise ValueError(f"{len(hits)} {kind}s at {where}: pick a point away from their ends")
    nearest = min((distance for distance, _ in near), default=float("inf"))
    raise ValueError(f"no {kind} at {where}: the nearest is {nearest:.3f} mm away")


def edge_at(
    shape: Shape[Any] | Builder[Any], point: VectorLike, tolerance: float = TOLERANCE_MM
) -> Edge:
    """The one edge passing through `point`."""
    return _only_at(list(shape.edges()), point, "edge", tolerance)


def face_at(
    shape: Shape[Any] | Builder[Any], point: VectorLike, tolerance: float = TOLERANCE_MM
) -> Face:
    """The one face passing through `point`."""
    return _only_at(list(shape.faces()), point, "face", tolerance)
