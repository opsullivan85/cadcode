# cadcode

Parametric parts for 3D printing, in build123d. Read `README.md` first: it has the commands, the conventions for parts, and the modeling guidelines.

## Printing

Unless told otherwise, design for:

- FDM printing with +Z up, as modeled, and no supports. Short bridges are fine.
- A flat underside, without fillets or chamfers where it meets the bed.
- 1.75 mm filament as pins, in holes with 0.2 mm added to the diameter.
- Rounded edges where hands or straps touch, but not on mating faces.

## Working on a part

- Look at it before calling it done: `uv run cad render <part>`, then read the PNG. For anything that mates, render the assembly with a `--section` through the joint.
- Give any part that mates with something an entry in `ASSEMBLIES`.
- Run `uv run cad check <part>` and `uv run cad sweep <part> -q` after changing geometry.
- Use these commands instead of one-off scripts. If one can't show or measure what you need, extend it.
- When porting, match the original first and commit that. Redesign in a later commit.
- Reference STEP files in `tests/references/` are for checking a port. Don't commit one if a redesign is about to follow.
