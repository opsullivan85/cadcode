"""A rigid joint, locked by a filament pin: a tent-shaped tongue goes up into a matching socket.

The tent's sloped walls stop the tongue turning about the pin, and the pin holds it up against
them. The tongue's hole sits a little lower than the socket's, so the pin pulls it tight.

Datum: the pin axis, centred on the width. The pin lies along X. The socket opens at `bottom`,
and in front, at -Y, where a slit lets the tongue's neck out.

Both halves print as modeled, +Z up. The only bridges are the flat roofs of the socket and slit.

In a part, use it as a group of parameters, `joint: TentJoint = TentJoint()`, and leave `wall`
around the socket:

    first = body - p.joint.socket() - p.joint.pin.hole(p.width)
    second = body + p.joint.tongue(neck)

Lean the end of the body that the neck comes out of by `slope`, towards the tongue, and stop it
`gap` short of the other body's `front`. If it leans the other way, the neck is thin at its foot.

`parts/examples/tent_joint.py` is a small part that does just this.
"""

from math import cos, radians, sin, tan
from typing import Self

from build123d import Align, Box, Part, Plane, Polygon, Pos, Sketch, extrude
from pydantic import Field, model_validator

from cadcode.features.filament_pin import FilamentPin
from cadcode.part import PartParams
from cadcode.profiles import slab
from cadcode.shapes import as_part

ENTRY_SLACK = 0.5  # spare height for the tongue in the channel below a socket
PIN_HOLE_MARGIN = 0.2  # between the pin hole and the rounds above it


class TentJoint(PartParams):
    """A tongue and socket, locked by a filament pin."""

    width: float = Field(
        default=10, gt=0, description="Along the pin: the clearance makes the tongue narrower"
        " than this, and the socket wider",
    )  # fmt: skip
    length: float = Field(default=12, gt=0, description="Tongue, at its foot")
    height: float = Field(default=6, gt=0, description="Tongue, off the underside")
    slope: float = Field(
        default=60, ge=45, le=80, description="Angle of the tongue's walls, from flat"
    )
    neck_width: float = Field(default=4, gt=0, description="Neck that joins the tongue to its part")
    wall: float = Field(default=2.4, gt=0, description="Least material around the socket")
    clearance: float = Field(default=0.1, ge=0, description="At the socket's sides and roof")
    wall_gap: float = Field(
        default=0,
        ge=0,
        description="Gap at the tongue's sloped walls. With none, joined parts sit flush",
    )
    pin_height: float = Field(default=3, gt=0, description="Pin axis above the underside")
    pin_slack: float = Field(
        default=0.05,
        ge=0,
        description="Play left when the pin is in: less is tighter, but harder to assemble",
    )
    pin: FilamentPin = FilamentPin()

    @model_validator(mode="after")
    def check_geometry(self) -> Self:
        above = self.height - self.pin_height + self.pin_draw - self.pin.hole_top
        if min(above, self.pin_height - self.pin_draw - self.pin.hole_radius) < 1:
            raise ValueError("the tongue needs 1 mm above and below its pin hole")
        if self.pin_draw < 0:
            raise ValueError("pin_slack is more than the pin's clearance gives")
        if self.length / 2 <= self.run(self.height):
            raise ValueError("the tongue comes to a point: make it longer, lower or steeper")
        if self.neck_width >= self.tongue_width - 2:
            raise ValueError("neck_width must be over 2 mm less than the tongue's width")
        return self

    def run(self, height: float) -> float:
        """How far the sloped walls go along Y as they rise by `height`."""
        return height / tan(radians(self.slope))

    def along(self, thickness: float) -> float:
        """The length along Y of something `thickness` thick, measured square to the slope."""
        return thickness / sin(radians(self.slope))

    @property
    def tongue_width(self) -> float:
        return self.width - self.clearance

    @property
    def socket_width(self) -> float:
        return self.width + self.clearance

    @property
    def least_width(self) -> float:
        """The narrowest body that leaves `wall` on both sides of the socket."""
        return self.socket_width + 2 * self.wall

    @property
    def bottom(self) -> float:
        """The underside of both halves."""
        return -self.pin_height

    @property
    def top(self) -> float:
        """The top of the tongue and its neck."""
        return self.bottom + self.height

    @property
    def roof(self) -> float:
        """The top of the socket. It has twice the clearance, as a bridge droops."""
        return self.top + self.seat_travel + 2 * self.clearance

    @property
    def socket_y(self) -> float:
        """Half the socket's length, at the underside."""
        return self.length / 2 + self.along(self.wall_gap)

    @property
    def front(self) -> float:
        """How far before the pin the socket's body starts, to leave `wall` at the slope."""
        return self.socket_y + self.along(self.wall)

    @property
    def gap(self) -> float:
        """Between the front of the socket's body and the part the neck joins, along Y."""
        return self.along(self.clearance)

    @property
    def seat_travel(self) -> float:
        """How far the tongue rises from its modeled place until the sloped walls touch."""
        return self.wall_gap / cos(radians(self.slope))

    @property
    def pin_draw(self) -> float:
        """How far the tongue's hole sits below the socket's, so the pin pulls it up tight."""
        return self.seat_travel + self.pin.clearance - self.pin_slack

    @property
    def entry_depth(self) -> float:
        """How deep `entry` must be for the tongue to pass below the wall beside the slit."""
        lip = (self.socket_width - self.neck_width) / 2 - self.clearance
        return self.height + lip + ENTRY_SLACK

    def top_radius(self, wanted: float) -> float:
        """The radius for the sides of a body `wall` above the roof: `wanted`, or less to stay
        above the pin hole."""
        return min(wanted, self.roof + self.wall - self.pin.hole_top - PIN_HOLE_MARGIN)

    def profile(self, half_length: float, top: float) -> Sketch:
        """Side view of a tent with the joint's slope, from the underside up to `top`."""
        half_top = half_length - self.run(top - self.bottom)
        return Polygon(
            (-half_length, self.bottom), (half_length, self.bottom), (half_top, top),
            (-half_top, top),
            align=None,
        )  # fmt: skip

    def socket(self) -> Part:
        """The space for the tongue, and a slit in front for its neck. Cut `pin.hole` too."""
        slit = Pos(0, 0, self.bottom) * Box(
            self.neck_width + 2 * self.clearance,
            2 * self.front,
            self.roof - self.bottom,
            align=(Align.CENTER, Align.MAX, Align.MIN),
        )
        return as_part(slab(self.profile(self.socket_y, self.roof), self.socket_width) + slit)

    def entry(self, depth: float) -> Part:
        """A channel below the socket, for a joint with material underneath it.

        The tongue slides in from the front, then up into the socket along the slope of its
        walls. The walls beside the slit start as 45° chamfers, so they print without support.
        """
        bottom, floor = self.bottom, self.bottom - depth
        slit, wide = self.neck_width / 2 + self.clearance, self.socket_width / 2
        lip = bottom - (wide - slit)
        ahead = -self.socket_y - self.run(depth)
        under = Polygon(
            (-self.socket_y, bottom), (self.socket_y, bottom), (self.socket_y, floor),
            (ahead, floor),
            align=None,
        )  # fmt: skip
        front = Polygon(
            (-slit, bottom), (slit, bottom), (wide, lip), (wide, floor), (-wide, floor),
            (-wide, lip),
            align=None,
        )  # fmt: skip
        # From the pin out past the front.
        ahead_of_pin = extrude(Plane.XZ * front, 2 * self.front, dir=(0, -1, 0))
        return as_part(slab(under, self.socket_width) + ahead_of_pin)

    def tent(self) -> Part:
        """The tongue alone, without a neck or pin hole."""
        return slab(self.profile(self.length / 2, self.top), self.tongue_width)

    def neck(self, length: float) -> Part:
        """From `length` before the pin up to it, starting along the joint's slope."""
        start = -length + self.run(self.height)
        side = Polygon(
            (-length, self.bottom), (0, self.bottom), (0, self.top), (start, self.top), align=None
        )
        return slab(side, self.neck_width)

    def tongue_hole(self) -> Part:
        """The pin's hole in the tongue: cut it after joining the tongue to anything."""
        return Pos(0, 0, -self.pin_draw) * self.pin.hole(2 * self.width)

    def tongue(self, neck: float) -> Part:
        """A tongue with its hole, and a neck that starts `neck` before the pin."""
        return as_part(self.tent() + self.neck(neck) - self.tongue_hole())

    def seated_pin(self, length: float) -> Part:
        """The pin, for assemblies: where it sits when the joint is pulled tight."""
        return as_part(Pos(0, 0, (self.seat_travel - self.pin_draw) / 2) * self.pin.rod(length))
