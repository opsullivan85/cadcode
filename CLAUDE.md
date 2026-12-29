# cadcode

Tools for parametric parts for 3D printing, in build123d. Read `README.md` first: it has the commands, the conventions for parts, and the modeling guidelines.

Other projects install `src/cadcode/` as a package, from git. So nothing in it may import from `parts/` or `tests/`, or assume it runs in this repo: get folders from `find_project()`. What it needs to run goes in `dependencies`, not the `dev` group. `parts/` here only holds examples, which double as test pieces.

## Printing

Unless told otherwise, design for:

- FDM printing with +Z up, as modeled, and no supports. Short bridges are fine.
- A flat underside, without fillets or chamfers where it meets the bed.
- Filament as pins, using `FilamentPin` from `cadcode.features.filament_pin` for the pin and its hole.
- Rounded edges where hands or straps touch, but not on mating faces.

## Tuned values

- Sizes, clearances and other values found by printing belong in code, as the default of a described parameter, usually in `src/cadcode/features/`. Code is the only source for them.
- Take them from there: reuse the feature or its default, rather than retyping the number in a part.
- Don't write the numbers in this file, the README or other docs. Name the class or parameter instead.
- When a print shows that a value should change, change that default, and check the parts that use it.

## Working on a part

- Look at it before calling it done: `uv run cad render <part>`, then read the PNG. For anything that mates, render the assembly with a `--section` through the joint.
- Look in `src/cadcode/features/` for an existing joint or fit before designing one. See "Reuse a design" in the README.
- Give any part that mates with something an entry in `ASSEMBLIES`.
- Run `uv run cad check <part>` and `uv run cad sweep <part> -q` after changing geometry.
- Use these commands instead of one-off scripts. If one can't show or measure what you need, extend it.
- When porting, match the original first and commit that. Redesign in a later commit.
- Reference STEP files in `tests/references/` are for checking a port. Don't commit one if a redesign is about to follow.
