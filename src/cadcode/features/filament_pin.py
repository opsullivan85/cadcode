"""A pin cut from a piece of filament, and the hole it goes in.

Datum: the middle of the pin, which lies along X.
"""

from math import sqrt

from build123d import Circle, Cylinder, Part, Polygon, Rot
from pydantic import Field

from cadcode.part import PartParams
from cadcode.profiles import slab
from cadcode.shapes import as_part, as_sketch


class FilamentPin(PartParams):
    """A piece of filament, and its hole."""

    diameter: float = Field(default=1.75, gt=0, description="Pin, such as filament")
    # Found by printing: this fits better than 0.2.
    clearance: float = Field(default=0.1, ge=0, description="Added to the hole's diameter")

    @property
    def hole_radius(self) -> float:
        return (self.diameter + self.clearance) / 2

    @property
    def hole_top(self) -> float:
        """How far the hole reaches above its axis: more than its radius, as it's a teardrop."""
        return self.hole_radius * sqrt(2)

    def hole(self, length: float) -> Part:
        """A teardrop, so it prints without support: its top is a 90° point."""
        side = self.hole_radius / sqrt(2)
        point = Polygon((side, side), (0, 2 * side), (-side, side), align=None)
        return slab(as_sketch(Circle(self.hole_radius) + point), length)

    def rod(self, length: float) -> Part:
        """The pin itself, for assemblies."""
        return as_part(Rot(0, 90, 0) * Cylinder(self.diameter / 2, length))
