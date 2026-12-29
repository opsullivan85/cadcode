"""Tests for using cadcode from another project."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from cadcode.project import find_project

PART = '''"""A block."""

from build123d import Box, Part
from pydantic import Field

from cadcode.part import PartParams, remember
from {package}._shared import HEIGHT


class Params(PartParams):
    width: float = Field(default=10, gt=0)


@remember
def build(p: Params) -> Part:
    return Box(p.width, 10, HEIGHT)
'''


def make_project(root: Path, parts: str = "parts", settings: str = "") -> Path:
    (root / "pyproject.toml").write_text(f"[tool.cadcode]\n{settings}\n")
    folder = root / parts / "mine"
    folder.mkdir(parents=True)
    (folder.parent / "__init__.py").touch()
    (folder.parent / "_shared.py").write_text("HEIGHT = 5\n")
    (folder / "__init__.py").touch()
    (folder / "block.py").write_text(PART.format(package=folder.parent.name))
    return root


def run(root: Path, *command: str) -> str:
    """Run a command in a project, away from this one's pytest session."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "PRE_COMMIT"))}
    result = subprocess.run(
        [sys.executable, "-m", *command], cwd=root, env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.parametrize("parts", ["models", "src/models"])
def test_commands_use_the_parts_of_the_project_they_run_in(tmp_path: Path, parts: str) -> None:
    make_project(tmp_path, parts, f'parts = "{parts}"')
    output = run(tmp_path / parts, "cadcode", "params", "mine.block")  # from a folder within it
    assert output.split() == ["width", "10.0"]
    assert run(tmp_path, "cadcode", "list").split() == ["mine.block", "A", "block."]
    # Sweeps build in other processes, which have to find the part too.
    output = run(tmp_path, "cadcode", "sweep", "mine.block")
    assert "4 ok, 0 rejected, 0 FAILED" in output


def test_an_installed_package_does_not_hide_the_parts(tmp_path: Path) -> None:
    for name in ("project", "installed"):
        (tmp_path / name).mkdir()
        make_project(tmp_path / name)
    installed = tmp_path / "installed"
    (installed / "parts/mine/block.py").rename(installed / "parts/mine/other.py")
    script = tmp_path / "list_parts.py"  # not `-m`, which puts the current folder first
    script.write_text("from cadcode.part import part_names\nprint(part_names())\n")
    command = [sys.executable, str(script)]
    root = tmp_path / "project"
    env = {**os.environ, "PYTHONPATH": f"{installed}{os.pathsep}{root}"}  # both, wrong one first
    output = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, check=True)
    assert output.stdout == "['mine.block']\n"


def test_every_part_is_checked_in_other_projects(tmp_path: Path) -> None:
    make_project(tmp_path, "models", 'parts = "models"')
    output = run(tmp_path, "pytest", "models", "-v", "-p", "no:cacheprovider")
    assert "test_stl_is_watertight[mine.block]" in output
    assert "test_part_is_one_valid_solid[mine.block-scaled=1.01]" in output


def test_changed_parts_are_found_in_other_projects(tmp_path: Path) -> None:
    make_project(tmp_path, "models", 'parts = "models"')
    (tmp_path / ".gitignore").write_text("__pycache__/\n")
    git = ["git", "-c", "user.name=a", "-c", "user.email=a@example.com"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-qm", "a", "--no-verify"]):
        subprocess.run([*git, *command], cwd=tmp_path, check=True)
    collect = ("pytest", "models", "--collect-only", "-q", "-p", "no:cacheprovider")
    (tmp_path / "models/mine/other.py").write_text(PART.format(package="models"))
    output = run(tmp_path, *collect, "--changed=HEAD")
    assert "parts affected since HEAD: mine.other" in output
    assert "[mine.other]" in output
    assert "[mine.block]" not in output


def test_settings_are_checked(tmp_path: Path) -> None:
    assert find_project(make_project(tmp_path) / "parts/mine").root == tmp_path
    (tmp_path / "pyproject.toml").write_text('[tool.cadcode]\npart = "models"\n')
    with pytest.raises(ValueError, match="part\n"):
        find_project(tmp_path)
