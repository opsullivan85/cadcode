"""The part convention, and how parts are found."""

import importlib
import pkgutil
import sys
from collections.abc import Callable, Iterator, Mapping
from functools import lru_cache
from types import ModuleType
from typing import Any, cast

from pydantic import BaseModel, ConfigDict
from pydantic.fields import FieldInfo

from cadcode.project import find_project

TEST_SUFFIX = "_test"  # a part's own tests are in `<part>_test.py`


class PartParams(BaseModel):
    """Base for a part's parameters, and for groups of them.

    Immutable, validated, and typo-proof. A field whose value is another `PartParams`
    is a group, and its parameters are named `group.name`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)


def walk_params(params: PartParams, prefix: str = "") -> Iterator[tuple[str, FieldInfo, Any]]:
    """Each parameter as (dotted name, field, value), with groups expanded."""
    for name, field in type(params).model_fields.items():
        value = getattr(params, name)
        if isinstance(value, PartParams):
            yield from walk_params(value, f"{prefix}{name}.")
        else:
            yield prefix + name, field, value


def changed_params(params: PartParams) -> dict[str, Any]:
    """The parameters that differ from the defaults, by dotted name."""
    defaults = {name: value for name, _, value in walk_params(type(params)())}
    return {name: value for name, _, value in walk_params(params) if value != defaults[name]}


def make_params[P: PartParams](params_type: type[P], overrides: Mapping[str, Any]) -> P:
    """The default parameters, with some replaced by dotted name.

    Overriding one member of a group keeps the rest of that group's defaults.
    """
    values = params_type().model_dump()
    for key, value in overrides.items():
        *groups, leaf = key.split(".")
        target: dict[str, Any] = values
        for group in groups:
            inner = target.get(group)
            if not isinstance(inner, dict):
                raise ValueError(f"unknown parameter {key!r}")
            target = cast("dict[str, Any]", inner)
        if isinstance(target.get(leaf), dict):
            raise ValueError(f"{key!r} is a group: set {key}.<name>")
        target[leaf] = value  # an unknown leaf is rejected by validation
    return params_type.model_validate(values)


def scale_params[P: PartParams](params: P, factor: float) -> P:
    """The same parameters with every float, angles included, multiplied by `factor`."""
    scaled = {
        name: value * factor if isinstance(value, float) else value
        for name, _, value in walk_params(params)
    }
    return make_params(type(params), scaled)


def remember[**P, R](build: Callable[P, R]) -> Callable[P, R]:
    """Decorates a part's `build`, so that using it again in an assembly takes no time.

    Callers share the result, so they mustn't change its shape.
    """
    return cast("Callable[P, R]", lru_cache(maxsize=8)(build))


def parts_package() -> ModuleType:
    """The current project's package of parts, which needn't be installed."""
    project = find_project()
    if not (project.parts / "__init__.py").is_file():
        raise ValueError(f"no parts here: expected a package at {project.parts}")
    parent = str(project.parts.parent)
    if sys.path[0] != parent:  # first, as an installed package can have the same name
        sys.path.insert(0, parent)
    package = importlib.import_module(project.package)
    if str(project.parts) not in package.__path__:
        raise ValueError(f"{project.package!r} is also the name of a package at {package.__file__}")
    return package


def part_names() -> list[str]:
    """Every module in the parts package, as `folder.part`, except tests and helpers.

    Helpers are modules or folders whose name starts with `_`.
    """
    parts = parts_package()
    prefix = f"{parts.__name__}."
    modules = pkgutil.walk_packages(parts.__path__, prefix)
    names = (m.name.removeprefix(prefix) for m in modules if not m.ispkg)
    return sorted(n for n in names if not n.endswith(TEST_SUFFIX) and "._" not in f".{n}")


def load_part(name: str) -> ModuleType:
    if name not in part_names():
        raise ValueError(f"unknown part {name!r}; available: {', '.join(part_names())}")
    return importlib.import_module(f"{parts_package().__name__}.{name}")
