from typing import Any

import pytest
from pydantic import ValidationError

from cadcode.parts.examples.l_bracket import Params, build


def test_follows_its_parameters() -> None:
    p = Params(width=60, base_length=50, wall_height=30, thickness=4)
    part = build(p)
    size = part.bounding_box().size
    assert (size.X, size.Y, size.Z) == pytest.approx((50, 60, 30), abs=1e-3)
    # 6 outer planes + 2 inner flats + 1 bend fillet + 4 holes
    assert len(part.faces()) == 13


@pytest.mark.parametrize(
    "bad",
    [{"width": -1}, {"hole_spacing": 38}, {"wall_height": 12}, {"screw": "M99"}, {"widht": 40}],
)
def test_rejects_bad_parameters(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Params(**bad)
