"""Test link for the filament-pinned tent joint: a socket at one end and a tongue at the other.

Print two to try the joint's fit with a new printer or filament. It is also the example to copy
for using `TentJoint` in a part.

Datum: the socket's pin axis, centred on the width. The tongue points along +Y.

Print it as modeled, +Z up. The only bridge is the roof of the socket.
"""

from typing import Self

from build123d import Compound, Part, Polygon, Pos
from pydantic import Field, model_validator

from cadcode.assembly import assemble
from cadcode.features.tent_joint import TentJoint
from cadcode.part import PartParams, remember
from cadcode.profiles import slab
from cadcode.shapes import as_part


class Params(PartParams):
    width: float = Field(default=16, gt=0, description="Size along the pin")
    joint: TentJoint = TentJoint()

    @model_validator(mode="after")
    def check_geometry(self) -> Self:
        if self.width < self.joint.least_width:
            raise ValueError("width leaves less than the joint's wall beside the socket")
        return self

    @property
    def pitch(self) -> float:
        """Pin to pin."""
        return 2 * self.joint.front + self.joint.gap


VARIANTS = [Params(joint=TentJoint(wall_gap=0.1))]


@remember
def build(p: Params) -> Part:
    joint = p.joint
    bottom, top = joint.bottom, joint.roof + joint.wall
    lean = joint.run(top - bottom)
    # Both ends lean the same way, so that joined links meet face to face.
    side = [(-joint.front, bottom), (lean - joint.front, top), (lean + joint.front, top),
            (joint.front, bottom)]  # fmt: skip
    body = slab(Polygon(*side, align=None), p.width)
    body = body - joint.socket() - joint.pin.hole(p.width)
    # The neck starts inside the wall behind the socket.
    tongue = joint.tongue(joint.front + joint.wall / 2)
    return as_part(body + Pos(0, p.pitch, 0) * tongue)


def joined(p: Params) -> Compound:
    """Two links and their pin, with the joint pulled tight."""
    link = build(p)
    return assemble(
        first=Pos(0, -p.pitch, p.joint.seat_travel) * link,
        second=link,
        pin=p.joint.seated_pin(p.width),
    )


ASSEMBLIES = {"joined": joined}


if __name__ == "__main__":  # run this file to preview it
    from ocp_vscode import show

    show(build(Params()), names=["tent_joint"])
