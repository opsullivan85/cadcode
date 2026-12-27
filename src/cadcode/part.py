"""The part convention, and how parts are found."""

import importlib
import pkgutil
from types import ModuleType

from pydantic import BaseModel, ConfigDict

from cadcode import parts


class PartParams(BaseModel):
    """Base for a part's parameters: immutable, validated, and typo-proof."""

    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)


def part_names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(parts.__path__))


def load_part(name: str) -> ModuleType:
    if name not in part_names():
        raise ValueError(f"unknown part {name!r}; available: {', '.join(part_names())}")
    return importlib.import_module(f"cadcode.parts.{name}")
