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
```

Files are named after the parameters you changed, so variants don't overwrite each other.
Set `CADCODE_OUT` to export somewhere else, such as a Windows folder under `/mnt/c`.

`cad app` serves <http://localhost:8080>, with a form generated from each part's `Params` and a live preview. Exports arrive as browser downloads. Refresh the page after editing a part's code. The app is for one tab at a time: the preview follows the tab opened last.

Git hooks lint, format and type-check on commit, and run the tests on push. To run them by hand: `uv run pre-commit run --all-files` and `uv run pytest`.

## Preview

Either:

- **VS Code:** install the "OCP CAD Viewer" extension in WSL, not just in Windows, and open the viewer.
- **Browser:** run `uv run python -m ocp_viewer` and open <http://localhost:3939/viewer>. This works from a Windows browser too.

## Add a part

Create `src/cadcode/parts/<name>.py` with:

- a docstring: what the part is, then where its datum (origin) sits
- `class Params(PartParams)`: every dimension, with a `default=` (the type checker needs the keyword), a unit-free description and limits
- `build(p: Params) -> Part`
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
- Fillet late, and select edges by position or direction, not by index in the full edge list.
- Make fits and printer clearances parameters.

## FreeCAD

- **To FreeCAD:** import the STEP file. It arrives as exact geometry, without a feature history.
- **From FreeCAD:** export STEP, then `import_step("file.step")` in build123d.

## Versions

`bd-warehouse` caps the build123d version, so build123d can trail its latest release.
`uv lock --upgrade` picks up newer versions once `bd-warehouse` supports them.
