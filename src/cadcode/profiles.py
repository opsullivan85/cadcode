"""Working from a side view: a sketch whose X and Y are the part's Y and Z."""

from collections.abc import Callable
from math import hypot

from build123d import Part, Plane, Sketch, extrude, fillet

from cadcode.rounds import varying_fillet
from cadcode.select import edge_at
from cadcode.shapes import as_sketch

type Point = tuple[float, float]  # (y, z)


def slab(profile: Sketch, width: float) -> Part:
    """A side view, extruded to `width` about the middle."""
    return extrude(Plane.YZ * profile, width / 2, both=True)


def near(point: Point, others: list[Point], within: float = 0.01) -> bool:
    return any(hypot(point[0] - y, point[1] - z) < within for y, z in others)


def round_corners(profile: Sketch, corners: list[Point], radius: float) -> Sketch:
    """A side view with some of its corners rounded."""
    chosen = [v for v in profile.vertices() if near((v.X, v.Y), corners)]
    if len(chosen) != len(corners):
        raise ValueError("the side view has no such corner")
    return as_sketch(fillet(chosen, radius))


def round_sides(
    body: Part, profile: Sketch, foot: float, radius_at: Callable[[float, float], float]
) -> Part:
    """Round both sides of a `slab`, all but the bottom, which is at `foot`.

    `radius_at` gives the radius at each corner of the profile, from its y and z.
    """
    half = body.bounding_box().max.X
    middles = [edge.position_at(0.5) for edge in profile.edges()]
    edges = [
        edge_at(body, (side * half, middle.X, middle.Y))
        for middle in middles
        if middle.Y > foot + 0.01
        for side in (-1, 1)
    ]
    return varying_fillet(body, edges, lambda at: radius_at(at.Y, at.Z))
