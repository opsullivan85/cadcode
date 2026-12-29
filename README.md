# cadcode

Tools for configurable mechanical parts, modeled in [build123d](https://build123d.readthedocs.io). Write a part as a Python module with validated parameters, and get a command line, a web app, engineering drawings and tests for it. All lengths are in mm.

## Set up

Your parts can live in a project of their own, which uses cadcode as a dependency, or in a copy of this repo. Both work the same way: parts are in a `parts/` folder beside `pyproject.toml`, and `cad` finds them there.

### In your own project

You need [uv](https://docs.astral.sh/uv/). cadcode isn't on PyPI, so install it from git, at a tag:

```sh
uv init --bare --python 3.13 my-parts && cd my-parts
uv add git+https://github.com/opsullivan85/cadcode --tag v0.1.0
uv add --dev pytest pytest-xdist
mkdir parts && echo '"""My parts."""' > parts/__init__.py
```

Then copy `parts/examples/l_bracket.py` from this repo to `parts/bracket.py`, and try `uv run cad render bracket`.

Settings are optional, and go in `pyproject.toml`:

```toml
[tool.cadcode]
parts = "parts"         # the folder of parts, if it's somewhere else
harmless = ["scripts/"] # changes here can't alter a part, so `pytest --changed` skips them

[tool.pytest.ini_options]
testpaths = ["parts"]                 # brings the checks that every part gets
addopts = "-n auto --dist loadgroup"  # in parallel
```

To update, change the tag in `pyproject.toml` and run `uv lock`. To try a change to cadcode itself from there, use a local copy for one command: `uv run --with-editable ../cadcode cad list`.

### In a copy of this repo

Fork or clone it, and add your parts to `parts/`, beside `parts/examples/`. To update, merge from here. GitHub's forks of a public repo are public too, so for private parts, push a clone to a private repo of your own instead.

To work on the tools themselves, run `uv sync`, then `uv run pre-commit install` once per clone to set up the git hooks.

## Use

```sh
uv run cad list                                 # parts
uv run cad params examples.l_bracket            # a part's parameters and defaults
uv run cad build examples.l_bracket             # write STEP and 3MF to out/
uv run cad build examples.l_bracket -s width=60 -f stl # change a parameter, pick a format
uv run cad show examples.l_bracket              # preview (viewer must be running)
uv run cad app                                  # tweak and export in the browser
uv run cad diff examples.l_bracket old.step     # compare a part with another CAD tool's export
uv run cad render examples.l_bracket            # draw it from several sides, to out/render/
uv run cad draw examples.l_bracket              # engineering drawing, to out/drawing/
uv run cad check examples.l_bracket             # check geometry, overhangs and assemblies
uv run cad sweep examples.l_bracket             # nudge each parameter, to find what breaks it
uv run cad freecad model.FCStd                  # summarize a FreeCAD project, to port it
```

Files are named after the parameters you changed, so variants don't overwrite each other. If that name would be too long, it ends in a hash instead, and a `.json` file beside the export lists the parameters.

Parts are named after their place under `parts/`: `examples.l_bracket` is `examples/l_bracket.py`.

Related parameters can be grouped, and are then set as `-s group.name=value`. Groups can hold groups: `-s joint.pin.diameter=1.8`.
Set `CADCODE_OUT` to export somewhere else, such as a Windows folder under `/mnt/c`.

`cad app` serves <http://localhost:8080>, with a form generated from each part's `Params` and a live preview. Each group of parameters folds away in a section of its own. Exports arrive as browser downloads. Builds run in the background, so the form stays usable during a slow one. Refresh the page after editing a part's code. The app is for one tab at a time: the preview follows the tab opened last.

In this repo, git hooks lint, format and type-check on commit, and run the tests on push. To run them by hand: `uv run pre-commit run --all-files` and `uv run pytest`.

Our own code is strictly typed, tests included. Libraries that aren't are dealt with once, for the whole project:

- If a library has types, but incomplete ones, add it to `allowedUntypedLibraries` in `pyproject.toml`.
- If it has none, declare what we use from it in a stub in `typings/`. Anything not declared there is an error, so add names as you need them.
- If an unknown type still gets through, convert it in one typed helper, as `cadcode.shapes` does for build123d, rather than with ignore comments.

Building and checking every part gets slow, so the push hook and CI run `pytest --changed`, which works in any project with parts and checks only the parts a change can affect: those whose module, tests or reference file changed, and parts that import them. A change to shared code or dependencies still checks them all, as does every push to `main`. `uv run pytest` always checks everything. Tests run in parallel; add `-n0` to run a few without the wait for that to start, or to use a debugger.

## Preview

Either:

- **VS Code:** install the "OCP CAD Viewer" extension in WSL, not just in Windows, and open the viewer.
- **Browser:** run `uv run python -m ocp_viewer` and open <http://localhost:3939/viewer>. This works from a Windows browser too.

## Inspect a part

`cad render` writes a PNG without needing a viewer or browser. On Linux without a desktop, such as in CI, it needs the `libegl1` package. With no options it shows the whole part from four sides. To look closer:

```sh
uv run cad render examples.tent_joint -a joined --section x=0 --at 0,0,0 --size 20
```

- `-a` draws an assembly, with each part in its own color.
- `--section` cuts away everything beyond a point on an axis.
- `--at` and `--size` zoom in: the point to look at, and how many mm to show.
- `-v` picks the views, and can be repeated.

`cad check` reports broken geometry, leaky meshes, and parts that collide in an assembly, and fails if it finds any. It also lists overhangs and bridges, which are for you to judge. Use `--up` if the part isn't printed the way it's modeled.

`cad sweep` rebuilds the part with each number 10% and 25% smaller and larger. `rejected` means a validator caught the combination, which is fine. `FAILED` means the part broke: fix the geometry, or reject the values in a validator. Use `-p` for a single parameter, `-x` to leave out a parameter or a whole group, and `-q` to list only failures. To always leave one out, mark it in the part with `NO_SWEEP` from `cadcode.sweep`: `tip_radius: Annotated[float, NO_SWEEP] = Field(default=4)`. That also works on a group, and in parts that reuse the parameters. `-p` still sweeps it. It isn't part of the tests, as it takes a while: they only scale all the numbers together, by 1%.

## Make a drawing

`cad draw` makes an engineering drawing for people, where `cad render` is for inspecting a part. It writes an SVG, and a PNG of it at 300 dpi:

```sh
uv run cad draw examples.l_bracket
uv run cad draw examples.tent_joint -a joined --section x=0 --scale 2:1
```

- All views have the same scale and line up in third-angle projection: the top view is above the front, and the left view to its left. `-v` picks the views; each has a fixed place.
- The scale is the largest standard one that fits on A3, unless you set `--scale`. The SVG is sized in mm, so it prints at that scale.
- Thick lines are outlines and creases. Thin lines are where one face runs smoothly into the next, meaning the faces are tangent there. That is measured, not guessed: faces built to be tangent are so to within 0.01°.
- `--hidden` adds hidden edges as dashed lines, `--shade none|iso|all` picks which views are shaded, and `--no-dimensions` leaves out the overall size.
- `-a`, `--section` and `-s` work as for `cad render`. Cuts are hatched, at a different angle for each part.

The SVG has a transparent background, and switches to light lines for viewers who prefer a dark color scheme. The PNG is always dark on white.

## Add a part

Create `parts/<part>.py`, or put it in folders, such as `parts/<owner>/<project>/<part>.py`, with a one-line `__init__.py` in each. Parts that go together share a project folder. Modules and folders whose name starts with `_` aren't parts, so use those for helpers that several parts share. Import from another part as `parts.<owner>.<project>.<part>`. In the module, put:

- a docstring: what the part is, then where its datum (origin) sits
- `class Params(PartParams)`: every dimension, with a `default=` (the type checker needs the keyword), a unit-free description and limits
- `build(p: Params) -> Part`, decorated with `@remember`, so that assemblies don't build it again
  - to group some, make them a `PartParams` subclass of their own and use it as a field: `mug: Cup = Cup(diameter=80)`
- optionally `VARIANTS`: a list of other `Params` to test, such as the extremes you expect to use

- optionally `ASSEMBLIES`: named functions that show the part in use, such as joined to a copy of itself
  - each takes the `Params` and returns `assemble(first=..., second=...)` from `cadcode.assembly`, with the parts already positioned
  - `cad show -a` and `cad render -a` draw them, the app offers them as previews, and the tests check that nothing collides

The CLI and the generic tests find it automatically. `parts/examples/l_bracket.py` is the one to copy.

The checks in `cadcode.testing.part_checks` run whenever pytest collects the whole `parts` folder. They check every part for: one valid solid, no sliver edges, an intact STEP export, watertight STL and 3MF meshes, and assemblies that don't collide. They do so at the defaults, at each variant, and with every dimension and angle at once made 1% smaller and 1% larger. A nudge that a validator rejects is skipped, and the STEP and 3MF checks leave the nudges out, to save time.

Tests for one part only, such as how tightly it fits another, go beside it in `<part>_test.py`. Nothing in `part_checks` should name a part. To check a single part, use `uv run pytest -k examples.l_bracket`.

## Reuse a design

Designs that more than one part can use, such as joints, are in `src/cadcode/features/`:

- `TentJoint`: a rigid, hand-assembled joint, locked by a filament pin. Its defaults are proven in print.
- `FilamentPin`: only the pin and its hole. Its defaults are the filament size and hole clearance to use everywhere.

Each is a `PartParams` group, with methods that make its geometry from its own parameters. To use one, make it a field, and change its defaults there if the part needs to:

```python
class Params(PartParams):
    joint: TentJoint = TentJoint(width=15)


body = body - p.joint.socket() - p.joint.pin.hole(p.width)
```

Its parameters then show up as `joint.width` and so on, in the CLI, the app, sweeps and file names. `parts/examples/tent_joint.py` is the one to copy, and prints as a test piece for the fit.

If your parts are in a project of their own, a design that only they use can go in a helper module there, such as `parts/_joints.py`, and work the same way. To add one here:

- Move a design here once a second part wants it, or once its fit is proven in print. Helpers for a single project stay in one of its parts.
- Give the class a one-line docstring, which the app shows under the group's name.
- State the datum in the module's docstring, and keep every method's result relative to it.
- Reject what breaks the feature itself in its own validator. What depends on the part around it, such as `least_width`, is for the part to check.
- Don't import from `parts`, which isn't in the package.
- Add a small part to `parts/examples/` that uses it. That way it gets the generic tests, `cad check` and `cad sweep`.

Helpers that aren't designs, such as `cadcode.profiles` for working from side views, go directly in `cadcode`.

## Modeling guidelines

- Put the origin on a functional feature, such as a mounting face or bore axis.
- Derive dimensions from parameters. A bare number in `build` is usually a missing parameter.
- Reject impossible combinations in a validator, so you get a clear message and not a kernel error.
- Take holes and threads from `bd_warehouse`, which has the standard fastener sizes.
- Create fasteners before `with BuildPart()`. Inside it, they get fused into your part.
- Fillet late. Select edges and faces with `edge_at(part, point)` and `face_at` from `cadcode.select`, which fail when nothing is there. Indexing or sorting an edge list can silently pick the wrong one after a parameter changes.
- Make fits and printer clearances parameters. Take values already proven in print from `cadcode.features`, rather than retyping them.
- Don't let curved surfaces only just touch. Where one fades into another, bury its end about 0.1 mm deep, so that they cross at an angle. Exact tangency is the usual cause of slivers and leaky meshes that come and go as parameters change.
- Prefer one smooth curve to several narrow faces when lofting, for the same reason.
- `Shape.volume` can be 1% off for lofted surfaces. Use `exact_volume` from `cadcode.checks`.
- Run `cad sweep` before calling a part done.

## FreeCAD

- **To FreeCAD:** import the STEP file. It arrives as exact geometry, without a feature history.
- **From FreeCAD:** export STEP, then `import_step("file.step")` in build123d.

## Port a FreeCAD model

1. `uv run cad freecad model.FCStd --step tests/references/<part>.step` prints its variables, sketches, features, and where each filleted or chamfered edge is. It also writes the finished body, to compare with. FreeCAD isn't needed.
2. Write the part, and check it with `uv run cad diff <part> tests/references/<part>.step`. Add `-o out` to write the missing and extra material as STEP files.

The tests compare a part's defaults with its reference file, if it has one, to within 1 mm³. Set `REFERENCE_TOLERANCE_MM3` in the part's module to allow more. Delete the reference once the part is meant to differ from it.

## Versions

`bd-warehouse` caps the build123d version, so build123d can trail its latest release.
`uv lock --upgrade` picks up newer versions once `bd-warehouse` supports them.

## License

[MIT](LICENSE)
