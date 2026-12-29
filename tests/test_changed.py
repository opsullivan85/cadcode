"""Tests for choosing which parts to check."""

from pathlib import Path

import pytest

from cadcode.project import Project, Settings
from cadcode.testing.changed import affected_parts, changed_files, imported_parts

PROJECT = Project(root=Path("/project"), settings=Settings(harmless=("app.py", "scripts/")))

SOURCES = {
    "a": "",
    "b": "from parts import a",
    "c": "from parts.b import x",
    "d": "",
    "owner.project.e": "",
    "owner.project.f": "from .e import x",
    "owner.other.g": "from parts.owner import project",
}
NESTED = {"owner.project.e", "owner.project.f", "owner.other.g"}


CHANGES: list[tuple[list[str], set[str]]] = [
    ([], set()),
    (["README.md", "app.py", "scripts/a.py", ".github/ci.yml"], set()),
    (["parts/d.py"], {"d"}),
    (["parts/d_test.py"], {"d"}),
    (["tests/references/d.step"], {"d"}),
    (["parts/a.py"], {"a", "b", "c"}),  # through the importers
    (["parts/removed.py"], set()),
    (["parts/owner/project/f.py"], {"owner.project.f", "owner.other.g"}),
    (["parts/owner/project/e_test.py"], NESTED),
    (["parts/owner/other/__init__.py"], {"owner.other.g"}),
    (["parts/__init__.py"], set(SOURCES)),
    (["src/export.py"], set(SOURCES)),
    (["app.pyi"], set(SOURCES)),  # only a folder covers what starts with it
    (["uv.lock"], set(SOURCES)),
    (["tests/test_fit.py"], set(SOURCES)),
    (["something/new.cfg"], set(SOURCES)),  # unknown, so assume the worst
]


@pytest.mark.parametrize(("changed", "expected"), CHANGES)
def test_affected_parts(changed: list[str], expected: set[str]) -> None:
    assert affected_parts(changed, SOURCES, PROJECT) == expected


@pytest.mark.parametrize(
    "source",
    [
        "import parts.tools.hinge",
        "from parts.tools import hinge",
        "from parts.tools.hinge import Params",
        "from parts.tools.hinge_test import helper",
        "from . import hinge",
        "from .hinge import Params",
        "from ..tools import hinge",
        "def build():\n    from parts.tools import hinge",
    ],
)
def test_imports_between_parts_are_found(source: str) -> None:
    known = ["tools.door", "tools.hinge", "tools.hinge_pin", "hinge"]
    assert imported_parts("tools.door", source, known, "parts") == {"tools.hinge"}


def test_other_imports_are_not_parts() -> None:
    source = "from cadcode.part import load_part\nimport cadcode.export"
    assert imported_parts("a", source, ["part", "export"], "parts") == set()


def test_an_unknown_base_is_reported() -> None:
    assert changed_files("no-such-ref", Path(__file__).parent) is None
