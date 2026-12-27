"""Writing parts to files."""

import hashlib
import json
import re
from pathlib import Path

from build123d import Mesher, Part, export_step, export_stl

from cadcode.part import PartParams, changed_params, walk_params

FORMATS = ("step", "3mf", "stl")

# Mesh accuracy for STL/3MF: finer than FDM or resin printers resolve.
MESH_TOLERANCE_MM = 0.01
MESH_ANGLE_RAD = 0.1

# Longer names are hashed: filesystems stop at 255 characters, and Windows paths at 260.
MAX_STEM = 100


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


def _descriptive_stem(name: str, params: PartParams) -> str:
    changed = [f"{k}={v}" for k, v in changed_params(params).items()]
    return re.sub(r"[^\w.=+-]", "_", "-".join([name, *changed]))


def file_stem(name: str, params: PartParams) -> str:
    """Name the file after whatever differs from the defaults, so variants stay apart.

    A name that would be too long becomes a hash; see `params_record`.
    """
    stem = _descriptive_stem(name, params)
    if len(stem) <= MAX_STEM:
        return stem
    return f"{name}-{hashlib.sha256(stem.encode()).hexdigest()[:10]}"


def params_record(name: str, params: PartParams) -> str | None:
    """What a hashed file name stands for, as JSON to save beside it. None if not hashed."""
    if file_stem(name, params) == _descriptive_stem(name, params):
        return None
    values = {key: value for key, _, value in walk_params(params)}
    return json.dumps({"part": name, "params": values}, indent=2) + "\n"
