"""Writing parts to files."""

import re
from pathlib import Path

from build123d import Mesher, Part, export_step, export_stl

from cadcode.part import PartParams

FORMATS = ("step", "3mf", "stl")

# Mesh accuracy for STL/3MF: finer than FDM or resin printers resolve.
MESH_TOLERANCE_MM = 0.01
MESH_ANGLE_RAD = 0.1


def export(part: Part, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    match path.suffix:
        case ".step":
            ok = export_step(part, path)
        case ".stl":
            ok = export_stl(part, path, MESH_TOLERANCE_MM, MESH_ANGLE_RAD)
        case ".3mf":
            mesher = Mesher()
            mesher.add_shape(part, MESH_TOLERANCE_MM, MESH_ANGLE_RAD)
            mesher.write(path)
            ok = path.exists()
        case _:
            raise ValueError(f"unsupported format: {path.suffix}")
    if not ok:
        raise RuntimeError(f"export failed: {path}")


def file_stem(name: str, params: PartParams) -> str:
    """Name the file after whatever differs from the defaults, so variants stay apart."""
    defaults = type(params)()
    changed = [f"{k}={v}" for k, v in params if v != getattr(defaults, k)]
    return re.sub(r"[^\w.=+-]", "_", "-".join([name, *changed]))
