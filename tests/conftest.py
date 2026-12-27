"""`--changed` limits the per-part tests to the parts a change can affect."""

import os

import pytest

from cadcode.part import TEST_SUFFIX

from .changed import PARTS, ROOT, affected_parts, changed_files, part_sources


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--changed",
        nargs="?",
        const="",
        metavar="BASE",
        help="check only parts affected since BASE (default: what is being pushed, or upstream)",
    )


def default_base() -> str:
    # pre-commit sets this to the remote's commit when pushing.
    return os.environ.get("PRE_COMMIT_FROM_REF") or "@{upstream}"


def part_of(item: pytest.Item) -> str | None:
    """The part a test is about, if it's about one."""
    if item.path.is_relative_to(ROOT / PARTS):
        return item.path.stem.removesuffix(TEST_SUFFIX)
    params = getattr(getattr(item, "callspec", None), "params", {})
    if case := params.get("part") or params.get("case"):
        return case.part
    return params.get("name")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    base = config.getoption("--changed")
    if base is None:
        return
    base = base or default_base()
    changed = changed_files(base)
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if changed is None:
        if reporter:
            reporter.write_line(f"--changed: can't compare with {base!r}, so checking every part")
        return
    sources = part_sources()
    affected = affected_parts(changed, sources)
    if reporter:
        names = ", ".join(sorted(affected)) or "none"
        reporter.write_line(f"--changed: parts affected since {base}: {names}")
    skipped = [item for item in items if part_of(item) not in (None, *affected)]
    config.hook.pytest_deselected(items=skipped)
    items[:] = [item for item in items if item not in skipped]
