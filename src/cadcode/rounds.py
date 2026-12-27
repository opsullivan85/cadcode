"""Rounds whose radius changes along the way, which build123d's `fillet` can't make."""

from collections.abc import Callable, Iterable

from build123d import Edge, Part, Vector, Vertex
from OCP.OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

from cadcode.shapes import as_part


def varying_fillet(part: Part, edges: Iterable[Edge], radius_at: Callable[[Vector], float]) -> Part:
    """Round `edges`, and those that smoothly continue them.

    `radius_at` gives the radius at each end of an edge. In between, it changes gradually.
    """
    solid = part.solid()
    assert solid is not None
    maker = BRepFilletAPI_MakeFillet(solid.wrapped)
    for edge in edges:
        maker.Add(edge.wrapped)
    for contour in range(1, maker.NbContours() + 1):
        first = Vertex(maker.FirstVertex(contour))
        at = Vector(first.X, first.Y, first.Z)
        for index in range(1, maker.NbEdges(contour) + 1):
            # The kernel's edges can run either way, so follow the contour from its start.
            edge = Edge(maker.Edge(contour, index))
            ends = [edge.position_at(0), edge.position_at(1)]
            _, after = sorted(ends, key=lambda end: (end - at).length)
            maker.SetRadius(radius_at(at), radius_at(after), contour, index)
            at = after
    maker.Build()
    if not maker.IsDone():
        raise ValueError("couldn't round the edges: reduce the radius")
    return as_part(Part(maker.Shape()))
