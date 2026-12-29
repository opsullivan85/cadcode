"""Pytest plugin, active wherever cadcode is installed.

Collecting a project's parts folder also collects the checks that every part gets, from
`part_checks`. `--changed` limits per-part tests to the parts a change can affect.
"""

import os
from pathlib import Path
from typing import Any, cast

import pytest

from cadcode.project import Project, find_project
from cadcode.testing.changed import affected_parts, changed_files, part_name, part_sources

CHECKS = Path(__file__).with_name("part_checks.py")

pytest.register_assert_rewrite("cadcode.testing.part_checks")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--changed",
        nargs="?",
        const="",
        metavar="BASE",
        help="check only parts affected since BASE (default: what is being pushed, or upstream)",
    )


def pytest_configure(config: pytest.Config) -> None:
    # pytest-xdist adds this too, but is optional.
    config.addinivalue_line("markers", "xdist_group(name): run these tests in one process")


def project_here() -> Project | None:
    """The current project, if it's one with parts. This plugin loads in others too."""
    try:
        project = find_project()
    except ValueError:
        return None
    return project if (project.parts / "__init__.py").is_file() else None


def pytest_collect_file(file_path: Path, parent: pytest.Collector) -> pytest.Module | None:
    """Add the checks that every part gets, in place of the parts folder's `__init__.py`."""
    if file_path.name != "__init__.py":
        return None
    project = project_here()
    if project is None or file_path != project.parts / "__init__.py":
        return None
    return cast(Any, pytest.Module).from_parent(parent, path=CHECKS)


def default_base() -> str:
    # pre-commit sets this to the remote's commit when pushing.
    return os.environ.get("PRE_COMMIT_FROM_REF") or "@{upstream}"


def part_of(item: pytest.Item, parts: Path) -> str | None:
    """The part a test is about, if it's about one."""
    if item.path == CHECKS:
        params = getattr(getattr(item, "callspec", None), "params", {})
        # Without any cases, pytest makes one test to skip, which has a placeholder.
        return getattr(params.get("part") or params.get("case"), "part", None)
    return part_name(item.path.relative_to(parts)) if item.path.is_relative_to(parts) else None


def base_of(config: pytest.Config) -> str | None:
    """What `--changed` compares with, or None without it."""
    base = config.getoption("--changed")
    return None if base is None else base or default_base()


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Say what will be checked. Once, as the processes that run the tests can't print."""
    base, project = base_of(session.config), project_here()
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if base is None or project is None or not reporter:
        return
    changed = changed_files(base, project.root)
    if changed is None:
        reporter.write_line(f"--changed: can't compare with {base!r}, so checking every part")
        return
    affected = affected_parts(changed, part_sources(project.parts), project)
    names = ", ".join(sorted(affected)) or "none"
    reporter.write_line(f"--changed: parts affected since {base}: {names}")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    base, project = base_of(config), project_here()
    if base is None or project is None or (changed := changed_files(base, project.root)) is None:
        return
    affected = affected_parts(changed, part_sources(project.parts), project)
    skipped = [item for item in items if part_of(item, project.parts) not in (None, *affected)]
    config.hook.pytest_deselected(items=skipped)
    items[:] = [item for item in items if item not in skipped]
