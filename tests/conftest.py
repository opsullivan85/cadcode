"""`--changed` limits the per-part tests to the parts a change can affect."""

import os

import pytest

from .changed import PARTS, ROOT, affected_parts, changed_files, part_name, part_sources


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
        return part_name(item.path.relative_to(ROOT).as_posix())
    params = getattr(getattr(item, "callspec", None), "params", {})
    if case := params.get("part") or params.get("case"):
        return case.part
    return params.get("name")


def base_of(config: pytest.Config) -> str | None:
    """What `--changed` compares with, or None without it."""
    base = config.getoption("--changed")
    return None if base is None else base or default_base()


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Say what will be checked. Once, as the processes that run the tests can't print."""
    base = base_of(session.config)
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if base is None or not reporter:
        return
    changed = changed_files(base)
    if changed is None:
        reporter.write_line(f"--changed: can't compare with {base!r}, so checking every part")
        return
    names = ", ".join(sorted(affected_parts(changed, part_sources()))) or "none"
    reporter.write_line(f"--changed: parts affected since {base}: {names}")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    base = base_of(config)
    if base is None or (changed := changed_files(base)) is None:
        return
    affected = affected_parts(changed, part_sources())
    skipped = [item for item in items if part_of(item) not in (None, *affected)]
    config.hook.pytest_deselected(items=skipped)
    items[:] = [item for item in items if item not in skipped]
