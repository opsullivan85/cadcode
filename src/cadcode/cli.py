"""Command line: list, inspect, build, check, preview and tweak parts."""

import argparse
import os
from pathlib import Path
from types import ModuleType
from typing import Any

from build123d import Compound, Part

from cadcode.export import FORMATS, export, file_stem, params_record
from cadcode.part import load_part, make_params, part_names, walk_params

UP: dict[str, tuple[float, float, float]] = {
    "+x": (1, 0, 0),
    "-x": (-1, 0, 0),
    "+y": (0, 1, 0),
    "-y": (0, -1, 0),
    "+z": (0, 0, 1),
    "-z": (0, 0, -1),
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="cad", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list the parts")
    commands.add_parser("params", help="show a part's parameters").add_argument("part")
    app = commands.add_parser("app", help="tweak and export parts in the browser")
    app.add_argument("--port", type=int, default=8080)
    build = commands.add_parser("build", help="export a part")
    show = commands.add_parser("show", help="send a part to the OCP CAD Viewer")
    diff = commands.add_parser("diff", help="compare a part with a reference STEP file")
    render = commands.add_parser("render", help="draw a part from several sides, as a PNG")
    check = commands.add_parser("check", help="check geometry, printability and assemblies")
    sweep = commands.add_parser("sweep", help="nudge each parameter, to find what breaks a part")
    for sub in (build, show, diff, render, check, sweep):
        sub.add_argument("part")
        sub.add_argument("-s", "--set", action="append", default=[], metavar="NAME=VALUE")
    diff.add_argument("reference", type=Path)
    diff.add_argument("--tolerance", type=float, help="allowed difference in mm³ (default: 1)")
    diff.add_argument(
        "-o", "--out", type=Path, help="write the missing and extra material here as STEP"
    )
    for sub in (show, render):
        sub.add_argument("-a", "--assembly", help="show this assembly, not the part alone")
    render.add_argument(
        "-v", "--view", action="append", default=[], help="iso, back, under, front, rear, "
        "right, left, top or bottom; repeat for more (default: a useful few)",
    )  # fmt: skip
    render.add_argument("--section", metavar="AXIS=MM", help="cut away all beyond, such as x=0")
    render.add_argument("--at", metavar="X,Y,Z", help="look at this point")
    render.add_argument("--size", type=float, help="how many mm to show (default: all of it)")
    render.add_argument("-o", "--out", type=Path, help="default: out/render/<part>.png")
    check.add_argument(
        "--up", choices=UP, default="+z", help="which way is up when printing (default: +z)"
    )
    check.add_argument(
        "--overhang", type=float, default=45, help="report undersides leaning more than this "
        "from vertical (default: 45°)",
    )  # fmt: skip
    sweep.add_argument(
        "-p", "--param", action="append", default=[], help="only this one; repeat for more"
    )
    sweep.add_argument(
        "-x", "--exclude", action="append", default=[], metavar="PARAM",
        help="leave out this parameter or group; repeat for more",
    )  # fmt: skip
    sweep.add_argument("-q", "--quiet", action="store_true", help="list only the failures")
    build.add_argument(
        "-f", "--format", action="append", choices=FORMATS, help="default: step, 3mf"
    )
    build.add_argument(
        "-o", "--out", type=Path, default=Path(os.environ.get("CADCODE_OUT", "out")),
        help="output folder (default: $CADCODE_OUT, or ./out)",
    )  # fmt: skip
    return parser.parse_args()


def run(args: argparse.Namespace) -> None:
    if args.command == "list":
        for name in part_names():
            print(f"{name:32} {(load_part(name).__doc__ or '').strip().splitlines()[0]}")
        return

    if args.command == "app":
        from cadcode.app import serve

        serve(args.port)
        return

    module = load_part(args.part)
    if args.command == "params":
        for name, field, default in walk_params(module.Params()):
            print(f"{name:28} {default!s:10} {field.description or ''}")
        return

    if bad := [s for s in args.set if "=" not in s]:
        raise ValueError(f"expected NAME=VALUE, got {bad[0]!r}")
    overrides = dict(s.split("=", 1) for s in args.set)
    if args.command == "sweep":
        sweep_part(args, overrides)
        return
    params = make_params(module.Params, overrides)
    if args.command in ("show", "render") and args.assembly:
        from cadcode.assembly import build_assembly

        preview(args, build_assembly(module, args.assembly, params), file_stem(args.part, params))
        return
    part = module.build(params)
    part.label = args.part

    if args.command in ("show", "render"):
        preview(args, part, file_stem(args.part, params))
        return
    if args.command == "check":
        check_part(args, module, part, params)
        return
    if args.command == "diff":
        diff_part(args, part, file_stem(args.part, params))
        return
    for suffix in args.format or ["step", "3mf"]:
        path = args.out / f"{file_stem(args.part, params)}.{suffix}"
        export(part, path)
        print(path)
    if record := params_record(args.part, params):
        path = args.out / f"{file_stem(args.part, params)}.json"
        path.write_text(record)
        print(path)


def preview(args: argparse.Namespace, shape: Compound, stem: str) -> None:
    if args.command == "show":
        from ocp_vscode import show

        show(shape, names=[shape.label])
        return
    from cadcode.render import render

    section = None
    if args.section:
        axis, _, at = args.section.partition("=")
        if axis not in ("x", "y", "z") or not at:
            raise ValueError(f"expected a section such as x=0, got {args.section!r}")
        section = (axis, float(at))
    look_at = None
    if args.at:
        x, y, z = map(float, args.at.split(","))
        look_at = (x, y, z)
    if args.assembly:
        stem += f"-{args.assembly.replace(' ', '_')}"
    path = args.out or Path(os.environ.get("CADCODE_OUT", "out")) / "render" / f"{stem}.png"
    render(shape, path, tuple(args.view), section, look_at, args.size)
    print(path)


def check_part(args: argparse.Namespace, module: ModuleType, part: Part, params: Any) -> None:
    from cadcode.assembly import assemblies, build_assembly, collisions
    from cadcode.checks import exact_volume, mesh, overhangs, problems

    size = part.bounding_box().size
    print(f"size    {size.X:.2f} × {size.Y:.2f} × {size.Z:.2f} mm")
    print(f"volume  {exact_volume(part):.0f} mm³")
    triangles = mesh(part)
    found = problems(part, triangles)
    for name in assemblies(module):
        for a, b, volume in collisions(build_assembly(module, name, params)):
            found.append(f"in {name!r}, {a} and {b} overlap by {volume:.3f} mm³")
    print(f"\nprinted with {args.up} up, undersides over {args.overhang:g}° from vertical:")
    for overhang in overhangs(triangles, args.overhang, UP[args.up]) or ["none"]:
        print(f"  {overhang}")
    print("\nproblems:")
    for problem in found or ["none"]:
        print(f"  {problem}")
    if found:
        raise SystemExit(1)


def sweep_part(args: argparse.Namespace, overrides: dict[str, Any]) -> None:
    from cadcode.sweep import sweep, swept

    params = make_params(load_part(args.part).Params, overrides)
    _, left_out = swept(params, args.param, args.exclude)
    if left_out:
        print(f"left out: {', '.join(left_out)}", flush=True)
    counts = {"ok": 0, "rejected": 0, "FAILED": 0}
    for outcome in sweep(args.part, overrides, args.param, args.exclude):
        counts[outcome.status] += 1
        if outcome.status == "FAILED" or not args.quiet:
            print(f"{outcome.status:8}  {outcome.change:28}  {outcome.detail}".rstrip(), flush=True)
    print(", ".join(f"{count} {status}" for status, count in counts.items()))
    if counts["FAILED"]:
        raise SystemExit(1)


def diff_part(args: argparse.Namespace, part: Part, stem: str) -> None:
    from cadcode.compare import TOLERANCE_MM3, compare, load_reference

    tolerance = TOLERANCE_MM3 if args.tolerance is None else args.tolerance
    result = compare(part, load_reference(args.reference))
    print(result.report(tolerance))
    if args.out:
        for label, solids in (("missing", result.missing), ("extra", result.extra)):
            if solids:
                export(Part(children=solids), args.out / f"{stem}-{label}.step")
                print(args.out / f"{stem}-{label}.step")
    if not result.matches(tolerance):
        raise SystemExit(1)


def main() -> None:
    try:
        run(parse_args())
    except ValueError as error:  # bad part name, parameter or value
        raise SystemExit(f"error: {error}") from None
