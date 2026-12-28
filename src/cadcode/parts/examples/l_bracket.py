"""L-bracket with two screw holes per leg.

Datum: the outside corner of the bend, centred on the width. The base lies on
the XY plane along +X; the wall lies on the YZ plane along +Z.
"""

from typing import Self

from bd_warehouse.fastener import ClearanceHole, SocketHeadCapScrew
from build123d import (
    Align,
    Box,
    BuildPart,
    GridLocations,
    Locations,
    Mode,
    Part,
    Plane,
    fillet,
)
from pydantic import Field, model_validator

from cadcode.part import PartParams, remember
from cadcode.select import edge_at


class Params(PartParams):
    width: float = Field(default=40, gt=0, description="Size along the bend")
    base_length: float = Field(default=40, gt=0, description="Base leg, from the outside corner")
    wall_height: float = Field(default=40, gt=0, description="Wall leg, from the outside corner")
    thickness: float = Field(default=5, gt=0, description="Thickness of both legs")
    bend_fillet: float = Field(default=4, gt=0, description="Inside bend radius")
    screw: str = Field(default="M4-0.7", description="Screw size as <diameter>-<pitch>")
    hole_spacing: float = Field(
        default=22, gt=0, description="Hole centre distance, along the width"
    )

    @property
    def cap_screw(self) -> SocketHeadCapScrew:
        return SocketHeadCapScrew(size=self.screw, length=20, simple=True)

    @model_validator(mode="after")
    def check_geometry(self) -> Self:
        head = self.cap_screw.head_diameter
        if self.hole_spacing + head > self.width:
            raise ValueError("screw heads overhang the width: reduce hole_spacing or widen")
        for leg in ("base_length", "wall_height"):
            if getattr(self, leg) - self.thickness - self.bend_fillet < head:
                raise ValueError(f"{leg} leaves no flat area for the screw heads")
        return self


# Extra configurations for the tests: the corners of the range you expect to use.
VARIANTS = [
    Params(width=16, hole_spacing=8, base_length=17, wall_height=17),  # near the limits
    Params(width=120, base_length=80, wall_height=60, thickness=10, screw="M8-1.25"),
]


@remember
def build(p: Params) -> Part:
    def flat_centre(leg: float) -> float:
        """Middle of the flat between the bend fillet and the end of the leg."""
        return (p.thickness + p.bend_fillet + leg) / 2

    # Made outside BuildPart: inside it, the screw itself would join the bracket.
    screw = p.cap_screw
    corner = (Align.MIN, Align.CENTER, Align.MIN)
    base_top = Plane((flat_centre(p.base_length), 0, p.thickness))
    wall_face = Plane(
        (p.thickness, 0, flat_centre(p.wall_height)), x_dir=(0, 0, 1), z_dir=(1, 0, 0)
    )

    with BuildPart() as bracket:
        Box(p.base_length, p.width, p.thickness, align=corner)
        Box(p.thickness, p.width, p.wall_height, align=corner)
        bend = edge_at(bracket, (p.thickness, 0, p.thickness))
        fillet(bend, p.bend_fillet)
        for face in (base_top, wall_face):
            with Locations(face), GridLocations(0, p.hole_spacing, 1, 2):
                ClearanceHole(screw, depth=p.thickness, counter_sunk=False, mode=Mode.SUBTRACT)
    assert bracket.part is not None  # the boxes above made it
    return bracket.part


if __name__ == "__main__":  # run this file to preview it
    from ocp_vscode import show

    show(build(Params()), names=["l_bracket"])
