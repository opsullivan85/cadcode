"""Working out which parts a change can affect, so only those are built.

Anything not known to be harmless counts as affecting every part.
"""

import ast
import subprocess
from collections.abc import Iterable
from pathlib import Path

from cadcode.part import TEST_SUFFIX
from cadcode.project import Project

# Changes here can't alter a part or what the per-part checks say about it. Projects can add
# their own, as `harmless` in their settings.
HARMLESS = (".vscode/", ".github/")
HARMLESS_SUFFIXES = (".md",)


def part_name(path: Path) -> str:
    """The part that a module defines or tests, such as `folder.part`. `path` is within parts."""
    return ".".join(path.with_suffix("").parts).removesuffix(TEST_SUFFIX)


def imported_modules(name: str, source: str, package: str) -> set[str]:
    """What a part's module may import from the parts package, by dotted name below there.

    `from x import y` counts as `x.y`, as `y` can be a module.
    """
    folder = [package, *name.split(".")[:-1]]
    modules: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            above = folder[: len(folder) - node.level + 1] if node.level else []
            base = ".".join(above + ([node.module] if node.module else []))
            modules += [f"{base}.{alias.name}" for alias in node.names]
    prefix = f"{package}."
    return {m.removeprefix(prefix) for m in modules if m.startswith(prefix)}


def imported_parts(name: str, source: str, known: Iterable[str], package: str) -> set[str]:
    """The other parts a part's module imports. Importing a folder counts as all of it."""
    modules = imported_modules(name, source, package)
    return {
        part
        for part in known
        for module in modules
        if part != name
        and (
            f"{module}.".startswith((f"{part}.", f"{part}{TEST_SUFFIX}."))
            or part.startswith(f"{module}.")
        )
    }


def _harmless(path: str, project: Project) -> bool:
    listed = (*HARMLESS, *project.settings.harmless)
    return path.endswith(HARMLESS_SUFFIXES) or any(
        path == each or (each.endswith("/") and path.startswith(each)) for each in listed
    )


def affected_parts(changed: Iterable[str], sources: dict[str, str], project: Project) -> set[str]:
    """The parts to check, given the changed files and each part's source by name.

    Paths are relative to the project's root.
    """
    affected: set[str] = set()
    for path in changed:
        full = project.root / path
        if full.is_relative_to(project.parts) and path.endswith("__init__.py"):
            # With its dot; empty at the top.
            folder = part_name(full.relative_to(project.parts)).removesuffix("__init__")
            affected |= {name for name in sources if name.startswith(folder)}
        elif full.is_relative_to(project.parts) and path.endswith(".py"):
            affected.add(part_name(full.relative_to(project.parts)))
        elif full.is_relative_to(project.references):
            affected.add(full.stem)
        elif not _harmless(path, project):
            return set(sources)
    # A part that imports an affected one is affected too.
    imports = {
        name: imported_parts(name, source, sources, project.package)
        for name, source in sources.items()
    }
    while more := {n for n, used in imports.items() if used & affected} - affected:
        affected |= more
    return affected & set(sources)


def _git(root: Path, *args: str) -> list[str]:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def changed_files(base: str, root: Path) -> list[str] | None:
    """Files under `root` that differ from where this work left `base`, committed or not.

    None if git can't say, such as when `base` doesn't exist.
    """
    try:
        fork = _git(root, "merge-base", base, "HEAD")[0]
        # Without renames, a moved file is listed under both names.
        tracked = _git(root, "diff", "--name-only", "--relative", "--no-renames", fork)
        return tracked + _git(root, "ls-files", "--others", "--exclude-standard")
    except (OSError, subprocess.CalledProcessError, IndexError):
        return None


def part_sources(parts: Path) -> dict[str, str]:
    """Each part's source by name, along with its tests', as they may import other parts."""
    sources: dict[str, str] = {}
    for path in sorted(parts.rglob("*.py")):
        if path.stem != "__init__":
            name = part_name(path.relative_to(parts))
            sources[name] = sources.get(name, "") + path.read_text() + "\n"
    return sources
