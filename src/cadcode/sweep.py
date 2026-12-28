"""Nudging each parameter in turn, to find values that break a part.

A part can build at its defaults and still fail right beside them, such as when a changed
radius makes two surfaces only just touch.
"""

import multiprocessing
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from cadcode.checks import problems
from cadcode.part import PartParams, load_part, make_params, walk_params

FACTORS = (0.75, 0.9, 1.1, 1.25)

# Marks a parameter, or a whole group, for sweeps to leave alone:
#     tip_radius: Annotated[float, NO_SWEEP] = Field(default=4, description="...")
NO_SWEEP = object()


@dataclass(frozen=True)
class Outcome:
    change: str  # such as "width=22"
    status: Literal["ok", "rejected", "FAILED"]
    detail: str = ""


def nudges(params: PartParams, factors: Iterable[float] = FACTORS) -> Iterator[tuple[str, Any]]:
    """Each numeric parameter with each nearby value, and each switch flipped."""
    for name, _, value in walk_params(params):
        if isinstance(value, bool):
            yield name, not value
        elif isinstance(value, int):
            yield from ((name, n) for n in sorted({round(value * f) for f in factors} - {value}))
        elif isinstance(value, float) and value:
            yield from ((name, round(value * f, 6)) for f in factors)


def _within(name: str, groups: Iterable[str]) -> bool:
    """Whether a dotted name is one of `groups`, or in one."""
    return any(f"{name}.".startswith(f"{group}.") for group in groups)


def _marked(params: PartParams, prefix: str = "") -> Iterator[str]:
    """The parameters and groups marked `NO_SWEEP`, by dotted name."""
    for name, field in type(params).model_fields.items():
        value = getattr(params, name)
        if NO_SWEEP in field.metadata:
            yield prefix + name
        elif isinstance(value, PartParams):
            yield from _marked(value, f"{prefix}{name}.")


def swept(
    params: PartParams, names: Iterable[str] = (), exclude: Iterable[str] = ()
) -> tuple[list[str], list[str]]:
    """The parameters to sweep, and those left out by `exclude` or `NO_SWEEP`.

    Only `names` are swept, if there are any, even those marked `NO_SWEEP`. `exclude` can
    name groups too.
    """
    names, exclude = list(names), list(exclude)
    known = [name for name, _, _ in walk_params(params)]
    unknown = [n for n in names if n not in known]
    unknown += [x for x in exclude if not any(_within(name, [x]) for name in known)]
    if unknown:
        raise ValueError(f"unknown parameter {unknown[0]!r}")
    left_out = exclude if names else [*exclude, *_marked(params)]
    wanted = names or known
    return (
        [name for name in known if name in wanted and not _within(name, left_out)],
        [name for name in known if name in wanted and _within(name, left_out)],
    )


def attempt(part: str, base: dict[str, Any], name: str, value: Any) -> Outcome:
    """Build and check a part with one parameter changed. Runs in a worker process."""
    change = f"{name}={value:g}" if isinstance(value, float) else f"{name}={value}"
    module = load_part(part)
    try:
        params = make_params(module.Params, {**base, name: value})
    except ValidationError as error:
        messages = [e["msg"].removeprefix("Value error, ") for e in error.errors()]
        return Outcome(change, "rejected", "; ".join(messages))
    try:
        found = problems(module.build(params))
    except Exception as error:  # the kernel raises all sorts for impossible geometry
        found = [f"build failed: {error}"]
    return Outcome(change, "FAILED" if found else "ok", "; ".join(found))


def sweep(
    part: str,
    base: dict[str, Any],
    names: Iterable[str] = (),
    exclude: Iterable[str] = (),
    factors: Iterable[float] = FACTORS,
) -> Iterator[Outcome]:
    """Try values around `base`, for the parameters that `swept` picks."""
    params = make_params(load_part(part).Params, base)
    chosen, _ = swept(params, names, exclude)
    tries = [(n, v) for n, v in nudges(params, factors) if n in chosen]
    # Fresh processes: the kernel can crash outright, and doesn't promise to survive a fork.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(mp_context=context) as pool:
        futures = [pool.submit(attempt, part, base, *each) for each in tries]
        for each, future in zip(tries, futures, strict=True):
            try:
                yield future.result()
            except BrokenProcessPool:  # some build crashed; try this one on its own
                yield _alone(part, base, *each)


def _alone(part: str, base: dict[str, Any], name: str, value: Any) -> Outcome:
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        try:
            return pool.submit(attempt, part, base, name, value).result()
        except BrokenProcessPool:
            return Outcome(f"{name}={value}", "FAILED", "the build crashed the CAD kernel")
