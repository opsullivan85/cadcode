"""Engineering drawings: aligned views at one scale, as an SVG or PNG.

The lines are vectors, from the CAD kernel's hidden line removal. Shading, if any, is a picture
from PyVista laid under them. The kernel has an exact algorithm too, but that one draws lines
that should be hidden behind lofted surfaces, so this uses the one that works on a fine mesh.

Views are placed in third-angle projection: the top view is above the front, and the left view
to its left. Everything on the sheet is in mm of paper, so the SVG prints at its stated scale.
"""

import base64
from dataclasses import dataclass
from io import BytesIO
from math import ceil, radians
from pathlib import Path
from typing import Any, cast

import numpy as np
import pyvista as pv
import resvg_py
from build123d import Compound, Edge, GeomType
from build123d.topology import Shape
from OCP.OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.OCP.BRepLib import BRepLib
from OCP.OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.OCP.HLRAlgo import HLRAlgo_Projector
from OCP.OCP.HLRBRep import HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
from PIL import Image

from cadcode.assembly import COLORS
from cadcode.render import Point, add_faces, aim, corners_of, cut, mesh_faces, parts_of, view_axes

type Path2D = np.ndarray[Any, Any]  # one point per row

# Column and row of each view, counted from the front view.
CELLS = {
    "front": (0, 0),
    "top": (0, 1),
    "bottom": (0, -1),
    "right": (1, 0),
    "left": (-1, 0),
    "rear": (2, 0),
    "iso": (-1, 1),
    "back": (1, 1),
    "under": (1, -1),
}
PICTORIAL = ("iso", "back", "under")
DEFAULT_VIEWS = ("front", "top", "left", "iso")
SHADING = ("none", "iso", "all")  # `iso` is every view that isn't square on

SCALES = (50, 20, 10, 5, 2, 1, 1 / 2, 1 / 5, 1 / 10, 1 / 20, 1 / 50, 1 / 100)  # ISO 5455
SHEET_MM = (400, 277)  # A3 inside its margins, either way up
MARGIN_MM = 5
GAP_MM = 15  # between views
DIMENSION_MM = 10  # from the view to its dimension line
OVERSHOOT_MM = 1.5  # of extension lines, past the dimension line
ARROW_MM = 3
TEXT_MM = 3.5
MESH_MM = 0.01  # how far lines may stray from the true curve, on paper
MESH_ANGLE_RAD = 0.05
# An edge is drawn thin if its faces are tangent there. That's a fact about the geometry, not a
# matter of taste: tangent faces come out within 0.01°, and real creases are far above this.
TANGENT_DEG = 0.1
SAMPLE_MM = 0.4  # the outline of a cut is drawn as chords this long
MAX_SAMPLES = 400
SAME_MM = 0.01  # lines this close, on paper, are the same line
PNG_PX_PER_MM = 12  # about 300 dpi
SOLO_COLOR = "#dfe3e8"
# Position and strength, seen from the camera: x is right, y is up, and it looks from (0, 0, 1).
LIGHTS: tuple[tuple[Point, float], ...] = (((-0.5, 1, 0.8), 0.6), ((0.6, 0.2, 1), 0.25))

STYLE = """
.visible, .tangent, .hidden, .thin { fill: none; stroke: #1d1d1f; stroke-linecap: round;
  stroke-linejoin: round }
.visible { stroke-width: .35 }
.tangent { stroke-width: .13; stroke: #6b6f76 }
.hidden { stroke-width: .25; stroke-dasharray: 2 1.2; stroke-linecap: butt; stroke: #6b6f76 }
.thin { stroke-width: .18 }
.solid { fill: #1d1d1f }
text { fill: #1d1d1f; font: 3.5px Arial, Helvetica, sans-serif; text-anchor: middle }
@media (prefers-color-scheme: dark) {
  .visible, .thin { stroke: #e8e6e1 }
  .tangent, .hidden { stroke: #a09d97 }
  .solid, text { fill: #e8e6e1 }
  image { filter: brightness(.45) }
}
"""


@dataclass
class View:
    """One view, and how far the part extends in it, in mm of the part."""

    name: str
    low: Path2D
    high: Path2D


@dataclass
class Lines:
    """What to draw in a view, in mm of the part."""

    visible: list[Path2D]
    tangent: list[Path2D]
    hidden: list[Path2D]


def _view(name: str, meshes: list[pv.PolyData]) -> View:
    across, above, _ = view_axes(name)
    points = np.vstack([mesh.points for mesh in meshes]) @ np.array([across, above]).T
    return View(name, points.min(axis=0), points.max(axis=0))


def parse_scale(text: str) -> float:
    """`1:2` is half size, `2:1` double."""
    paper, _, real = text.partition(":")
    try:
        scale = float(paper) / float(real)
    except (ValueError, ZeroDivisionError):
        scale = 0
    if not 0 < scale < float("inf"):
        raise ValueError(f"expected a scale such as 1:2, got {text!r}")
    return scale


def scale_name(scale: float) -> str:
    return f"{scale:g}:1" if scale >= 1 else f"1:{1 / scale:g}"


def _sample(edge: Edge, scale: float) -> np.ndarray[Any, Any]:
    steps = 2
    if edge.geom_type != GeomType.LINE:
        steps = min(MAX_SAMPLES, max(8, ceil(float(cast(Any, edge).length) * scale / SAMPLE_MM)))
    return np.array([(p.X, p.Y, p.Z) for p in edge.positions(np.linspace(0, 1, steps).tolist())])


def _lines(compounds: tuple[Any, ...], tolerance: float) -> list[Path2D]:
    """The short straight edges in what hidden line removal returned, joined into long paths."""
    pieces: list[Path2D] = []
    for compound in compounds:
        if compound is None or compound.IsNull():
            continue
        BRepLib.BuildCurves3d_s(compound)  # they come with flat curves only
        for edge in Compound(compound).edges():
            # Not `positions`: it measures along the edge, and fails on those of almost no length.
            ends = (edge.start_point(), edge.end_point())
            pieces.append(np.array([(p.X, p.Y) for p in ends]))
    return [simplify(path, tolerance) for path in chain(pieces)]


def chain(pieces: list[Path2D]) -> list[Path2D]:
    """Join pieces end to end, wherever exactly two of them meet. Repeated pieces are dropped."""

    def key(point: Path2D) -> tuple[int, int]:
        return round(float(point[0]) * 1e4), round(float(point[1]) * 1e4)

    links: dict[tuple[int, int], dict[tuple[int, int], Path2D]] = {}
    for start, end in pieces:
        a, b = key(start), key(end)
        if a != b:
            links.setdefault(a, {})[b] = end
            links.setdefault(b, {})[a] = start
    paths: list[Path2D] = []
    # Start from the ends and junctions. What's left after that is closed loops.
    for first in sorted(links, key=lambda k: len(links[k]) == 2):
        while links[first]:
            here = first
            path = [np.array(first) / 1e4]
            while links[here]:
                there, point = links[here].popitem()
                junction = len(links[there]) != 2
                del links[there][here]
                path.append(point)
                here = there
                if junction:
                    break
            paths.append(np.array(path))
    return paths


def simplify(path: Path2D, tolerance: float) -> Path2D:
    """Leave out points that are within `tolerance` of the line without them."""
    keep = {0, len(path) - 1}
    spans = [(0, len(path) - 1)]
    while spans:
        a, b = spans.pop()
        if b - a < 2:
            continue
        chord, inner = path[b] - path[a], path[a + 1 : b] - path[a]
        length = _apart(path[b], path[a])
        if length > tolerance:
            share = np.clip(inner @ chord / length**2, 0, 1)
            inner = inner - share[:, None] * chord
        away = cast(Path2D, np.linalg.norm(inner, axis=1))
        if float(np.max(away)) > tolerance:
            middle = a + 1 + int(np.argmax(away))
            keep.add(middle)
            spans += [(a, middle), (middle, b)]
    return path[sorted(keep)]


def merge_straight(paths: list[Path2D], tolerance: float) -> list[Path2D]:
    """Join straight lines that overlap or touch, so that their dashes don't fill each other in."""
    curved = [path for path in paths if len(path) > 2]
    lines: list[tuple[Path2D, float, list[tuple[float, float]]]] = []  # direction, offset, spans
    for start, end in (path for path in paths if len(path) == 2):
        length = _apart(start, end)
        if length < tolerance:
            continue
        along = (end - start) / length
        if along[0] < -1e-6 or (abs(along[0]) <= 1e-6 and along[1] < 0):
            along = -along
        offset = float(along[0] * start[1] - along[1] * start[0])
        low, high = sorted((float(along @ start), float(along @ end)))
        for other, other_offset, spans in lines:
            if abs(other_offset - offset) < tolerance and np.allclose(other, along, atol=1e-5):
                spans.append((low, high))
                break
        else:
            lines.append((along, offset, [(low, high)]))
    merged: list[Path2D] = []
    for along, offset, spans in lines:
        joined: list[tuple[float, float]] = []
        for low, high in sorted(spans):
            if joined and low <= joined[-1][1] + tolerance:
                joined[-1] = (joined[-1][0], max(joined[-1][1], high))
            else:
                joined.append((low, high))
        across = np.array([-along[1], along[0]])
        merged += [np.array([a * along, b * along]) + offset * across for a, b in joined]
    return curved + merged


def _prepare(part: Shape[Any], scale: float) -> Any:
    """A copy for hidden line removal: meshed, and with its smooth edges marked."""
    copy = BRepBuilderAPI_Copy(part.wrapped, True, False).Shape()
    BRepLib.EncodeRegularity_s(copy, radians(TANGENT_DEG))
    BRepMesh_IncrementalMesh(copy, MESH_MM / scale, False, MESH_ANGLE_RAD, True)
    return copy


def _project(prepared: list[Any], view: str, scale: float) -> Lines:
    across, _, out = view_axes(view)
    hlr = HLRBRep_PolyAlgo()
    for shape in prepared:
        hlr.Load(shape)
    hlr.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*out), gp_Dir(*across))))
    hlr.Update()
    found = HLRBRep_PolyHLRToShape()
    found.Update(hlr)
    same = SAME_MM / scale
    return Lines(
        visible=_lines((found.VCompound(), found.OutLineVCompound()), same / 2),
        tangent=_lines((found.Rg1LineVCompound(), found.RgNLineVCompound()), same / 2),
        hidden=merge_straight(
            _lines((found.HCompound(), found.OutLineHCompound()), same / 2), same
        ),
    )


def _cut_outlines(
    part: Shape[Any], section: tuple[str, float], scale: float, onto: np.ndarray[Any, Any]
) -> list[Path2D]:
    """The outlines of the faces a section made, which `onto` turns to face the viewer."""
    index, at = "xyz".index(section[0]), section[1]
    outlines: list[Path2D] = []
    for face in part.faces():
        box = face.bounding_box()
        if max(abs(list(box.min)[index] - at), abs(list(box.max)[index] - at)) > 1e-4:
            continue
        for wire in face.wires():
            # Edge by edge, to keep the corners.
            points = [_sample(edge, scale) for edge in wire.order_edges()]
            outlines.append(np.vstack(_head_to_tail(points)) @ onto.T)
    return outlines


def _apart(a: Path2D, b: Path2D) -> float:
    return float(np.linalg.norm(a - b))


def _head_to_tail(paths: list[Path2D]) -> list[Path2D]:
    """Consecutive edges of a loop, each turned to start where the last one ended."""
    turned = [paths[0]]
    if len(paths) > 1:
        start, end = (min(_apart(p, q) for q in paths[1][[0, -1]]) for p in paths[0][[0, -1]])
        if start < end:
            turned = [paths[0][::-1]]
    for path in paths[1:]:
        last = turned[-1][-1]
        turned.append(path[::-1] if _apart(path[-1], last) < _apart(path[0], last) else path)
    return turned


def _shading(meshes: list[tuple[pv.PolyData, str]], view: View, scale: float) -> str:
    """The view's shaded faces as a PNG data URL, exactly filling its bounds."""
    width, height = np.maximum(np.ceil((view.high - view.low) * scale * PNG_PX_PER_MM), 1)
    plotter: Any = pv.Plotter(
        off_screen=True, window_size=[int(width), int(height)], lighting="none"
    )
    for position, intensity in LIGHTS:
        plotter.add_light(
            pv.Light(position=position, intensity=intensity, light_type="camera light")
        )
    plotter.enable_anti_aliasing("ssaa")
    for faces, color in meshes:
        add_faces(plotter, faces, color, ambient=0.35)
    across, above, _ = view_axes(view.name)
    x, y = (view.low + view.high) / 2
    focus = x * across + y * above
    corners = np.array([corner for faces, _ in meshes for corner in corners_of(faces)])
    aim(plotter, view.name, corners, tuple(focus), float(view.high[1] - view.low[1]))
    pixels = plotter.screenshot(return_img=True, transparent_background=True)
    plotter.close()
    data = BytesIO()
    Image.fromarray(pixels).save(data, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()


def _place(views: list[View], scale: float) -> tuple[dict[str, Path2D], Path2D]:
    """Where each view's (0, 0) goes on the sheet, with y up, and the sheet's size."""
    spans: list[dict[int, tuple[float, float]]] = []
    for axis in (0, 1):
        sizes: dict[int, float] = {}
        for view in views:
            cell = CELLS[view.name][axis]
            size = float(view.high[axis] - view.low[axis]) * scale
            sizes[cell] = max(sizes.get(cell, 0), size)
        position, placed = 0.0, dict[int, tuple[float, float]]()
        for cell in sorted(sizes):
            placed[cell] = (position, sizes[cell])
            position += sizes[cell] + GAP_MM
        spans.append(placed)
    origins: dict[str, Path2D] = {}
    for view in views:
        origin = np.zeros(2)
        for axis in (0, 1):
            cell = CELLS[view.name][axis]
            start, room = spans[axis][cell]
            spare = room - float(view.high[axis] - view.low[axis]) * scale
            # Square-on views in a row or column are equally big, so this lines them up. Only
            # a pictorial view can be bigger: keep the others next to the front view then.
            share = 0.5 if view.name in PICTORIAL else (1.0 if cell < 0 else 0.0)
            origin[axis] = start + spare * share - view.low[axis] * scale
        origins[view.name] = origin
    size = np.array([max(a + b for a, b in placed.values()) for placed in spans])
    return origins, size


def _d(path: Path2D, close: bool = False) -> str:
    points = " ".join(f"{x:.3f},{-y:.3f}" for x, y in path)
    return f"M{points}{'Z' if close else ''}"


def _dimension(low: float, high: float, edge: float, value: float, upright: bool) -> list[str]:
    """A dimension below what it measures, or to its right if `upright`. In sheet mm, y up."""

    def path(*points: tuple[float, float], close: bool = False) -> str:
        return _d(np.array([(y, x) if upright else (x, y) for x, y in points]), close)

    label = f"{value:.1f}".removesuffix(".0")
    away = 1 if upright else -1
    line = edge + away * DIMENSION_MM
    text_width = 0.6 * TEXT_MM * len(label)
    fits = high - low > text_width + 2 * ARROW_MM + 2
    out: list[str] = []
    for x in (low, high):
        out.append(
            f'<path class="thin" d="{path((x, edge + away), (x, line + away * OVERSHOOT_MM))}"/>'
        )
    # With no room between them, the arrows point inwards from outside, and the text is beyond.
    tail = 0 if fits else ARROW_MM + 2
    text_at = (low + high) / 2 if fits else high + tail + text_width / 2 + 1
    out.append(f'<path class="thin" d="{path((low - tail, line), (high + tail, line))}"/>')
    for x, inwards in ((low, 1), (high, -1)):
        back = x + ARROW_MM * (inwards if fits else -inwards)
        head = path((x, line), (back, line + 0.5), (back, line - 0.5), close=True)
        out.append(f'<path class="solid" d="{head}"/>')
    # Beside its line, the text sits on it; past its end, level with it.
    lift = 1 if fits else -TEXT_MM * 0.36
    if upright:
        x, y = line - lift, -text_at
        out.append(f'<text transform="translate({x:.3f} {y:.3f}) rotate(-90)">{label}</text>')
    else:
        out.append(f'<text x="{text_at:.3f}" y="{-(line + lift):.3f}">{label}</text>')
    return out


def _overall_dimensions(
    views: list[View], origins: dict[str, Path2D], scale: float, skip: str
) -> tuple[list[str], Path2D]:
    """The part's size along each axis, each once, except along `skip`.

    Also returns how far right and down they reach on the sheet.
    """
    done = set(skip)
    reach = np.zeros(2)
    out: list[str] = []
    for view in sorted(views, key=lambda v: list(CELLS).index(v.name)):
        if view.name in PICTORIAL:
            continue
        low, high = (origins[view.name] + scale * end for end in (view.low, view.high))
        for side, direction in enumerate(view_axes(view.name)[:2]):
            axis = "xyz"[int(np.abs(direction).argmax())]
            if axis not in done:
                done.add(axis)
                size = float(view.high[side] - view.low[side])
                upright = side == 1
                edge = high[0] if upright else low[1]
                out += _dimension(low[side], high[side], edge, size, upright)
                past = DIMENSION_MM + OVERSHOOT_MM
                index = 0 if upright else 1
                reach[index] = max(reach[index], edge + past if upright else past - edge)
    return out, reach


def _hatches(count: int) -> str:
    """Section lining, at a different angle for each part."""
    return "".join(
        f'<pattern id="hatch{i}" width="2" height="2" patternUnits="userSpaceOnUse" '
        f'patternTransform="rotate({(45, 135, 20, 110, 70, 160)[i % 6]})">'
        '<path class="thin" d="M0,1 H2"/></pattern>'
        for i in range(count)
    )


def draw(
    shape: Shape[Any],
    views: tuple[str, ...] = (),
    section: tuple[str, float] | None = None,
    scale: float | None = None,
    shade: str = "iso",
    hidden: bool = False,
    dimensions: bool = True,
) -> tuple[str, float]:
    """An SVG drawing, and its scale: by default, the largest standard one that fits on A3.

    `section` cuts away everything beyond a point on an axis, and hatches the cut. `hidden` adds
    dashed lines for hidden edges, in the square-on views.
    """
    names = tuple(dict.fromkeys(views or DEFAULT_VIEWS))
    for name in names:
        view_axes(name)  # fails if there's no such view
    colored = [
        (cut(part, *section) if section else part, COLORS[index % len(COLORS)])
        for index, part in enumerate(parts_of(shape))
    ]
    shown = [(part, color) for part, color in colored if part is not None]
    if not shown:
        raise ValueError("the section removes everything")
    parts: list[Shape[Any]] = [part for part, _ in shown]
    solo = len(colored) == 1
    meshes = [(mesh_faces(part), SOLO_COLOR if solo else color) for part, color in shown]
    drawn = [_view(name, [faces for faces, _ in meshes]) for name in names]
    if scale is None:
        scale = _fitting_scale(drawn)
    origins, size = _place(drawn, scale)
    prepared = [_prepare(part, scale) for part in parts]
    body: list[str] = []
    for view in drawn:
        origin = origins[view.name]
        if shade == "all" or (shade == "iso" and view.name in PICTORIAL):
            x, y = origin[0] + view.low[0] * scale, origin[1] + view.high[1] * scale
            width, height = (view.high - view.low) * scale
            body.append(
                f'<image x="{x:.3f}" y="{-y:.3f}" width="{width:.3f}" height="{height:.3f}" '
                f'preserveAspectRatio="none" href="{_shading(meshes, view, scale)}"/>'
            )
        across, above, out = view_axes(view.name)
        if section and out["xyz".index(section[0])] > 1e-6:
            outlined = [
                _cut_outlines(part, section, scale, np.array([across, above])) for part in parts
            ]
        else:
            outlined = []
        for index, outlines in enumerate(outlined):
            if outlines:
                d = "".join(_d(origin + scale * path, close=True) for path in outlines)
                body.append(f'<path fill="url(#hatch{index})" fill-rule="evenodd" d="{d}"/>')
        lines = _project(prepared, view.name, scale)
        layers = [("tangent", lines.tangent), ("visible", lines.visible)]
        if hidden and view.name not in PICTORIAL:
            layers.insert(0, ("hidden", lines.hidden))
        for style, paths in layers:
            if paths:
                d = "".join(_d(origin + scale * path) for path in paths)
                body.append(f'<path class="{style}" d="{d}"/>')
    right, below = size[0], 0.0
    if dimensions:
        marks, reach = _overall_dimensions(drawn, origins, scale, section[0] if section else "")
        body += marks
        right, below = max(right, reach[0]), reach[1]
    width, height = right + 2 * MARGIN_MM, size[1] + below + 2 * MARGIN_MM
    left, top = -MARGIN_MM, -size[1] - MARGIN_MM
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.2f}mm" height="{height:.2f}mm" '
        f'viewBox="{left:.2f} {top:.2f} {width:.2f} {height:.2f}">'
        f"<style>{STYLE}</style><defs>{_hatches(len(shown) if section else 0)}</defs>\n"
        + "\n".join(body)
        + "\n</svg>\n"
    ), scale


def _fitting_scale(views: list[View]) -> float:
    for scale in SCALES:
        _, size = _place(views, scale)
        if max(size) <= SHEET_MM[0] and min(size) <= SHEET_MM[1]:
            return scale
    return SCALES[-1]


def save(svg: str, path: Path) -> None:
    """Write a drawing as it is, or as a PNG on white."""
    if path.suffix not in (".svg", ".png"):
        raise ValueError(f"expected a .svg or .png file, got {path.name!r}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".svg":
        path.write_text(svg)
        return
    dpi = PNG_PX_PER_MM * 25.4
    path.write_bytes(bytes(resvg_py.svg_to_bytes(svg_string=svg, dpi=dpi, background="white")))
