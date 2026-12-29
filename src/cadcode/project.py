"""Finding the project that `cad` is run in, and its settings.

A project's parts are in a folder beside its `pyproject.toml`, which can hold these settings:

    [tool.cadcode]
    parts = "parts"             # the folder, if it's called something else
    harmless = ["scripts/"]     # changes here can't alter a part, so `pytest --changed` skips them
"""

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Settings(BaseModel):
    """The `[tool.cadcode]` table."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    parts: Path = Path("parts")
    harmless: tuple[str, ...] = Field(default=(), description="Files, or folders ending in /")


class Project(BaseModel):
    model_config = ConfigDict(frozen=True)

    root: Path  # where `pyproject.toml` is
    settings: Settings = Settings()

    @property
    def parts(self) -> Path:
        """The folder of parts. Its name is also the package they are imported from."""
        return self.root / self.settings.parts

    @property
    def package(self) -> str:
        return self.parts.name

    @property
    def references(self) -> Path:
        """Where `<part>.step` is what the tests compare a part with."""
        return self.root / "tests/references"


def find_project(start: Path | None = None) -> Project:
    """The project that a folder is in: the current one, unless given."""
    start = (start or Path.cwd()).resolve()
    for folder in (start, *start.parents):
        file = folder / "pyproject.toml"
        if file.is_file():
            table = tomllib.loads(file.read_text()).get("tool", {}).get("cadcode", {})
            try:
                return Project(root=folder, settings=Settings.model_validate(table))
            except ValidationError as error:
                raise ValueError(f"[tool.cadcode] in {file}: {error}") from None
    raise ValueError(f"no pyproject.toml in {start} or above it")
