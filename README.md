# cadcode

Configurable mechanical parts, modeled in [build123d](https://build123d.readthedocs.io). All lengths are in mm.

## Use

```sh
uv sync                                         # set up
uv run pre-commit install                       # set up the git hooks, once per clone
uv run cad list                                 # parts
uv run cad params l_bracket                     # a part's parameters and defaults
uv run cad build l_bracket                      # write STEP and 3MF to out/
uv run cad build l_bracket -s width=60 -f stl   # change a parameter, pick a format
uv run cad show l_bracket                       # preview (viewer must be running)
uv run cad app                                  # tweak and export in the browser
uv run cad diff l_bracket old.step              # compare a part with another CAD tool's export
```

Files are named after the parameters you changed, so variants don't overwrite each other. If that name would be too long, it ends in a hash instead, and a `.json` file beside the export lists the parameters.

Related parameters can be grouped, and are then set as `-s group.name=value`.
Set `CADCODE_OUT` to export somewhere else, such as a Windows folder under `/mnt/c`.

`cad app` serves <http://localhost:8080>, with a form generated from each part's `Params` and a live preview. Exports arrive as browser downloads. Builds run in the background, so the form stays usable during a slow one. Refresh the page after editing a part's code. The app is for one tab at a time: the preview follows the tab opened last.

Git hooks lint, format and type-check on commit, and run the tests on push. To run them by hand: `uv run pre-commit run --all-files` and `uv run pytest`.

Building and checking every part gets slow, so the push hook and CI run `pytest --changed`, which checks only the parts a change can affect: those whose module or reference file changed, and parts that import them. A change to shared code or dependencies still checks them all, as does every push to `main`. `uv run pytest` always checks everything.

## Preview

Either:

- **VS Code:** install the "OCP CAD Viewer" extension in WSL, not just in Windows, and open the viewer.
- **Browser:** run `uv run python -m ocp_viewer` and open <http://localhost:3939/viewer>. This works from a Windows browser too.

## Add a part

Create `src/cadcode/parts/<name>.py` with:

- a docstring: what the part is, then where its datum (origin) sits
- `class Params(PartParams)`: every dimension, with a `default=` (the type checker needs the keyword), a unit-free description and limits
- `build(p: Params) -> Part`
  - to group some, make them a `PartParams` subclass of their own and use it as a field: `mug: Cup = Cup(diameter=80)`
- optionally `VARIANTS`: a list of other `Params` to test, such as the extremes you expect to use

The CLI and the generic tests find it automatically. `l_bracket.py` is the example to copy.

The tests check every part, at its defaults and each variant, for: one valid solid, no sliver edges,
an intact STEP export, and watertight STL and 3MF meshes.

Guidelines:

- Put the origin on a functional feature, such as a mounting face or bore axis.
- Derive dimensions from parameters. A bare number in `build` is usually a missing parameter.
- Reject impossible combinations in a validator, so you get a clear message and not a kernel error.
- Take holes and threads from `bd_warehouse`, which has the standard fastener sizes.
- Create fasteners before `with BuildPart()`. Inside it, they get fused into your part.
- Fillet late. Select edges and faces with `edge_at(part, point)` and `face_at` from `cadcode.select`, which fail when nothing is there. Indexing or sorting an edge list can silently pick the wrong one after a parameter changes.
- Make fits and printer clearances parameters.

## FreeCAD

- **To FreeCAD:** import the STEP file. It arrives as exact geometry, without a feature history.
- **From FreeCAD:** export STEP, then `import_step("file.step")` in build123d.

## Port a FreeCAD model

1. `uv run python tools/freecad_dump.py model.FCStd` prints its variables, sketches, features, and where each filleted or chamfered edge is. FreeCAD isn't needed.
2. Export the finished body from FreeCAD as STEP, to `tests/references/<part>.step`.
3. Write the part, and check it with `uv run cad diff <part> tests/references/<part>.step`. Add `-o out` to write the missing and extra material as STEP files.

The tests compare a part's defaults with its reference file, if it has one, to within 1 mm³. Set `REFERENCE_TOLERANCE_MM3` in the part's module to allow more. Delete the reference once the part is meant to differ from it.

## Versions

`bd-warehouse` caps the build123d version, so build123d can trail its latest release.
`uv lock --upgrade` picks up newer versions once `bd-warehouse` supports them.
