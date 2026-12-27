"""Tests for choosing which parts to check."""

import pytest

from .changed import affected_parts, changed_files, imported_parts

SOURCES = {
    "a": "",
    "b": "from cadcode.parts import a",
    "c": "from cadcode.parts.b import x",
    "d": "",
}


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ([], set()),
        (["README.md", "src/cadcode/app.py", "tools/freecad_dump.py"], set()),
        (["src/cadcode/parts/d.py"], {"d"}),
        (["tests/references/d.step"], {"d"}),
        (["src/cadcode/parts/a.py"], {"a", "b", "c"}),  # through the importers
        (["src/cadcode/parts/removed.py"], set()),
        (["src/cadcode/export.py"], set(SOURCES)),
        (["uv.lock"], set(SOURCES)),
        (["tests/test_parts.py"], set(SOURCES)),
        (["something/new.cfg"], set(SOURCES)),  # unknown, so assume the worst
    ],
)
def test_affected_parts(changed, expected):
    assert affected_parts(changed, SOURCES) == expected


@pytest.mark.parametrize(
    "source",
    [
        "import cadcode.parts.hinge",
        "from cadcode.parts import hinge",
        "from cadcode.parts.hinge import Params",
        "from . import hinge",
        "from .hinge import Params",
        "def build():\n    from cadcode.parts import hinge",
    ],
)
def test_imports_between_parts_are_found(source):
    assert imported_parts(source) == {"hinge"}


def test_other_imports_are_not_parts():
    assert imported_parts("from cadcode.part import load_part\nimport cadcode.export") == set()


def test_an_unknown_base_is_reported():
    assert changed_files("no-such-ref") is None
