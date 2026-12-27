"""Typed access to the corners of build123d whose types are incomplete."""

from typing import Any, cast

from build123d import Compound, Part, Sketch
from build123d.topology import Shape, ShapeList, Solid


def as_part(shape: object) -> Part:
    """The same geometry as a plain `Part`, whatever kind of shape an operation returned."""
    assert isinstance(shape, Shape)
    return Part(cast(Any, shape).wrapped)


def as_sketch(shape: object) -> Sketch:
    """The same, for flat shapes."""
    assert isinstance(shape, Shape)
    return Sketch(cast(Any, shape).wrapped)


def children_of(assembly: Compound) -> list[Part]:
    return list(cast(Any, assembly).children)


def solids_in(result: object) -> list[Solid]:
    """The solids in what a boolean operation returned: a shape, a list of them, or None."""
    if result is None:
        return []
    shapes = cast("list[Shape[Any]]", result if isinstance(result, ShapeList) else [result])
    return [solid for shape in shapes for solid in shape.solids()]
