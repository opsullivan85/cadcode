"""Working out which parts a change can affect, so only those are built.

Anything not known to be harmless counts as affecting every part.
"""

import ast
import subprocess
from collections.abc import Iterable
from pathlib import Path

from cadcode.part import TEST_SUFFIX

ROOT = Path(__file__).parents[1]
PARTS = "src/cadcode/parts/"
REFERENCES = "tests/references/"

# Changes here can't alter a part or what the per-part checks say about it.
HARMLESS = (
    *(f"src/cadcode/{name}.py" for name in ("app", "cli", "render", "sweep")),
    "tools/",
    ".vscode/",
    ".github/",
)
HARMLESS_SUFFIXES = (".md",)
HARMLESS_TESTS = ("tests/test_tools.py", "tests/test_changed.py")


def imported_parts(source: str) -> set[str]:
    """The other parts a part's module imports."""
    modules: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # Parts are siblings, so a relative import starts at `cadcode.parts`.
            package = ["cadcode.parts"] if node.level == 1 else []
            base = ".".join(package + ([node.module] if node.module else []))
            modules += [f"{base}.{alias.name}" for alias in node.names]
    return {m.split(".")[2] for m in modules if m.startswith("cadcode.parts.")}


def affected_parts(changed: Iterable[str], sources: dict[str, str]) -> set[str]:
    """The parts to check, given the changed files and each part's source by name."""
    affected: set[str] = set()
    for path in changed:
        if path.startswith(PARTS) and path.endswith(".py") and not path.endswith("__init__.py"):
            affected.add(Path(path).stem.removesuffix(TEST_SUFFIX))
        elif path.startswith(REFERENCES):
            affected.add(Path(path).stem)
        elif not (
            path.startswith(HARMLESS) or path.endswith(HARMLESS_SUFFIXES) or path in HARMLESS_TESTS
        ):
            return set(sources)
    # A part that imports an affected one is affected too.
    imports = {name: imported_parts(source) for name, source in sources.items()}
    while more := {n for n, used in imports.items() if used & affected} - affected:
        affected |= more
    return affected & set(sources)


def _git(*args: str) -> list[str]:
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def changed_files(base: str) -> list[str] | None:
    """Files that differ from where this work left `base`, committed or not.

    None if git can't say, such as when `base` doesn't exist.
    """
    try:
        fork = _git("merge-base", base, "HEAD")[0]
        # Without renames, a moved file is listed under both names.
        tracked = _git("diff", "--name-only", "--no-renames", fork)
        return tracked + _git("ls-files", "--others", "--exclude-standard")
    except (OSError, subprocess.CalledProcessError, IndexError):
        return None


def part_sources() -> dict[str, str]:
    """Each part's source by name, along with its tests', as they may import other parts."""
    sources: dict[str, str] = {}
    for path in sorted((ROOT / PARTS).glob("*.py")):
        if path.stem != "__init__":
            name = path.stem.removesuffix(TEST_SUFFIX)
            sources[name] = sources.get(name, "") + path.read_text() + "\n"
    return sources
