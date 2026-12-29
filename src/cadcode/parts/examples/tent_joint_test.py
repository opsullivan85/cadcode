from typing import Any

import pytest
from build123d import Pos, Rot
from pydantic import ValidationError

from cadcode.assembly import overlap
from cadcode.features.tent_joint import TentJoint
from cadcode.parts.examples.tent_joint import Params, build


@pytest.mark.parametrize(("up", "turn"), [(0.05, 0), (0, -1), (0, 1)])
def test_joint_is_rigid(up: float, turn: float) -> None:
    """The tongue fits, but can't go up any further or turn about the pin."""
    p = Params()
    second = build(p)
    first = Pos(0, -p.pitch, 0) * second
    assert overlap(first, second) == pytest.approx(0, abs=1e-3)
    assert overlap(Pos(0, 0, up) * Rot(turn, 0, 0) * first, second) > 0.1


@pytest.mark.parametrize(
    "bad",
    [{"pin": {"diameter": 3.5}}, {"pin_slack": 0.5}, {"length": 6}, {"neck_width": 9}],
)
def test_joint_rejects_bad_parameters(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TentJoint.model_validate(bad)


def test_link_needs_walls_beside_the_socket() -> None:
    with pytest.raises(ValidationError, match="wall"):
        Params(width=12)
