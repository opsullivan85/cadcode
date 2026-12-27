"""Showing parts together, and finding where they collide.

A part's module can list assemblies next to its `VARIANTS`:

    def chain(p: Params) -> Compound:
        strip = build(p)
        return assemble(lower=strip, upper=Pos(0, p.length, 0) * strip)

    ASSEMBLIES = {"chain": chain}
"""

from collections.abc import Callable, Iterator
from itertools import combinations
from types import ModuleType
from typing import Any

from build123d import Color, Compound, Part, Shape, ShapeList

from cadcode.checks import exact_volume

COLORS = ("lightsteelblue", "salmon", "goldenrod", "mediumseagreen", "plum", "sandybrown")
COLLISION_MM3 = 0.001  # less than this is parts touching, plus rounding

type Assembly = Callable[[Any], Compound]


def assemble(**parts: Shape[Any]) -> Compound:
    """Parts as one labeled assembly. Position each one first, such as `Pos(0, 9, 0) * part`."""
    children: list[Part] = []
    for label, shape in parts.items():
        # A fresh wrapper, so that one part can be used more than once.
        child = Part(shape.wrapped)
        child.label = label
        child.color = Color(COLORS[len(children) % len(COLORS)])
        children.append(child)
    return Compound(children=children)


def assemblies(module: ModuleType) -> dict[str, Assembly]:
    """The assemblies a part's module defines."""
    return getattr(module, "ASSEMBLIES", {})


def build_assembly(module: ModuleType, name: str, params: Any) -> Compound:
    known = assemblies(module)
    if name not in known:
        raise ValueError(f"unknown assembly {name!r}; available: {', '.join(known) or 'none'}")
    result = known[name](params)
    result.label = name
    return result


def overlap(a: Shape[Any], b: Shape[Any]) -> float:
    """The volume two shapes share, in mm³."""
    common = a & b
    if common is None:
        return 0
    shapes = common if isinstance(common, ShapeList) else [common]
    return sum(exact_volume(solid) for shape in shapes for solid in shape.solids())


def collisions(assembly: Compound) -> Iterator[tuple[str, str, float]]:
    """Pairs of parts that overlap, and by how much in mm³."""
    for a, b in combinations(assembly.children, 2):
        if (volume := overlap(a, b)) > COLLISION_MM3:
            yield a.label, b.label, volume
