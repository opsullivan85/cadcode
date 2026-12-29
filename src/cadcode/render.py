"""Pictures of a part without a browser: several views side by side, in one PNG."""

from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from build123d import Align, Box, Compound, GeomType, Part, Pos
from build123d.topology import Shape

from cadcode.assembly import COLORS
from cadcode.shapes import as_part, children_of

type Point = tuple[float, float, float]
type Vector3 = np.ndarray[Any, Any]

# Where the camera is, from what it looks at.
VIEWS: dict[str, Point] = {
    "iso": (1, -1, 1),
    "back": (-1, 1, 1),
    "under": (1, -1, -1),
    "front": (0, -1, 0),
    "rear": (0, 1, 0),
    "right": (1, 0, 0),
    "left": (-1, 0, 0),
    "top": (0, 0, 1),
    "bottom": (0, 0, -1),
}
DEFAULT_VIEWS = ("iso", "back", "right", "under")
SECTION_VIEWS = {"x": ("right", "iso"), "y": ("rear", "back"), "z": ("top", "iso")}
PANEL_PX = 900
MARGIN = 1.08
MESH_TOLERANCE_MM = 0.02
MESH_ANGLE_RAD = 0.1


def cut(shape: Shape[Any], axis: str, at: float) -> Part | None:
    """What's left of a shape after removing everything beyond `at` along an axis, if anything."""
    index = "xyz".index(axis)
    box = shape.bounding_box()
    low, high = list(box.min), list(box.max)
    if at <= low[index]:
        return None
    if at >= high[index]:
        return as_part(shape)
    low, high = [c - 1 for c in low], [c + 1 for c in high]
    high[index] = at
    size = [b - a for a, b in zip(low, high, strict=True)]
    align = (Align.MIN, Align.MIN, Align.MIN)
    kept = shape & Pos(low[0], low[1], low[2]) * Box(size[0], size[1], size[2], align=align)
    return Part(children=list(kept.solids())) if kept else None


def mesh_faces(shape: Shape[Any]) -> pv.PolyData:
    corners, triangles = shape.tessellate(MESH_TOLERANCE_MM, MESH_ANGLE_RAD)
    faces = np.insert(np.array(triangles), 0, 3, axis=1)  # each starts with its corner count
    return pv.PolyData(np.array([(c.X, c.Y, c.Z) for c in corners]), faces=faces.ravel())


def _edges(shape: Shape[Any]) -> pv.PolyData:
    """The part's real edges, not the mesh's."""
    points: list[Point] = []
    lines: list[int] = []
    for edge in shape.edges():
        steps = 2 if edge.geom_type == GeomType.LINE else 32
        lines += [steps, *range(len(points), len(points) + steps)]
        points += [(p.X, p.Y, p.Z) for p in edge.positions(np.linspace(0, 1, steps).tolist())]
    return pv.PolyData(np.array(points), lines=lines)


def parts_of(shape: Shape[Any]) -> list[Shape[Any]]:
    """The parts of an assembly, or the shape itself if it isn't one."""
    children = children_of(shape) if isinstance(shape, Compound) else []
    return [*children] or [shape]


def view_axes(view: str) -> tuple[Vector3, Vector3, Vector3]:
    """Which way is right, up, and out of the page in a view."""
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}; available: {', '.join(VIEWS)}")
    out = np.array(VIEWS[view], dtype=float)
    out /= np.linalg.norm(out)
    up = np.array((0, 1, 0) if abs(out[2]) > 0.99 else (0, 0, 1), dtype=float)
    across = np.cross(up, out)
    across /= np.linalg.norm(across)
    return across, np.cross(out, across), out


def add_faces(plotter: Any, faces: pv.PolyData, color: str, ambient: float = 0) -> None:
    """Draw a mesh, pushed back a little so that lines on its surface aren't broken up by it."""
    mapper = plotter.add_mesh(faces, color=color, smooth_shading=True, ambient=ambient).mapper
    mapper.SetResolveCoincidentTopologyToPolygonOffset()
    mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(2, 2)


def aim(
    plotter: Any, view: str, corners: np.ndarray[Any, Any], at: Point | None, size: float | None
) -> None:
    """Point the camera, and fit the bounding box unless told what to look at."""
    across, above, out = view_axes(view)
    flat = corners @ np.array([across, above]).T
    middle = (flat.min(axis=0) + flat.max(axis=0)) / 2
    focus = np.array(at) if at else middle @ np.array([across, above])
    camera = plotter.camera
    reach = float(np.linalg.norm(np.ptp(corners, axis=0))) + float(np.abs(corners).max())
    camera.focal_point = focus
    camera.position = focus + out * 3 * reach
    camera.up = above
    camera.parallel_projection = True
    camera.parallel_scale = size / 2 if size else float(np.ptp(flat, axis=0).max()) / 2 * MARGIN
    camera.clipping_range = (reach / 100, 10 * reach)


def render(
    shape: Shape[Any],
    path: Path,
    views: tuple[str, ...] = (),
    section: tuple[str, float] | None = None,
    at: Point | None = None,
    size: float | None = None,
) -> None:
    """Write a PNG with one panel per view. Each part of an assembly gets its own color.

    `section` cuts away everything beyond a point on an axis. `at` is what to look at, and
    `size` how many mm to show; without them the whole shape fits.
    """
    for view in views:
        view_axes(view)  # fails if there's no such view
    parts = parts_of(shape)
    views = views or (SECTION_VIEWS[section[0]] if section else DEFAULT_VIEWS)
    drawn: list[tuple[str, str, pv.PolyData, pv.PolyData]] = []
    for index, part in enumerate(parts):
        shown = cut(part, *section) if section else part
        if shown is not None:
            color = COLORS[index % len(COLORS)]
            drawn.append((part.label, color, mesh_faces(shown), _edges(shown)))
    if not drawn:
        raise ValueError("the section removes everything")
    box = np.array([bounds for _, _, faces, _ in drawn for bounds in corners_of(faces)])
    columns = min(2, len(views))
    rows = -(-len(views) // columns)
    plotter: Any = pv.Plotter(
        off_screen=True, shape=(rows, columns), window_size=[PANEL_PX * columns, PANEL_PX * rows]
    )
    plotter.set_background("white")
    plotter.enable_anti_aliasing("ssaa")
    for index, view in enumerate(views):
        plotter.subplot(*divmod(index, columns))
        for _, color, faces, edges in drawn:
            add_faces(plotter, faces, color)
            plotter.add_mesh(edges, color="black", line_width=2)
        plotter.add_text(view, font_size=12, color="black")
        if index == 0 and len(drawn) > 1:
            entries = [[label, color] for label, color, _, _ in drawn]
            plotter.renderer.add_legend(
                labels=entries, bcolor="white", size=(0.25, 0.04 * len(entries))
            )
        aim(plotter, view, box, at, size)
    path.parent.mkdir(parents=True, exist_ok=True)
    plotter.screenshot(path)
    plotter.close()


def corners_of(faces: pv.PolyData) -> list[Point]:
    x0, x1, y0, y1, z0, z1 = faces.bounds
    return [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
