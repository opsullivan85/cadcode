"""Command line: list, inspect, build, preview and tweak parts."""

import argparse
import os
from pathlib import Path

from build123d import Part

from cadcode.export import FORMATS, export, file_stem, params_record
from cadcode.part import load_part, make_params, part_names, walk_params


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
    for sub in (build, show, diff):
        sub.add_argument("part")
        sub.add_argument("-s", "--set", action="append", default=[], metavar="NAME=VALUE")
    diff.add_argument("reference", type=Path)
    diff.add_argument("--tolerance", type=float, help="allowed difference in mm³ (default: 1)")
    diff.add_argument(
        "-o", "--out", type=Path, help="write the missing and extra material here as STEP"
    )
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
            print(f"{name:20} {(load_part(name).__doc__ or '').strip().splitlines()[0]}")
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
    params = make_params(module.Params, dict(s.split("=", 1) for s in args.set))
    part = module.build(params)
    part.label = args.part

    if args.command == "show":
        from ocp_vscode import show

        show(part, names=[args.part])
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
