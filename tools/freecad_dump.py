"""Summarize a FreeCAD project, as a starting point for porting it to a part.

    uv run python tools/freecad_dump.py model.FCStd --step reference.step

Prints variables, expressions, sketch geometry and constraints, the features of each
body, and where the edges and faces that fillets, chamfers and drafts selected are.
`--step` also writes the finished body, to compare the port with.
FreeCAD isn't needed. Only open files you trust.
"""

import argparse
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from build123d import Shape, export_step, import_brep

# Properties that describe what a feature does.
FEATURE_PROPERTIES = (
    "Profile",
    "BaseFeature",
    "Type",
    "Length",
    "Length2",
    "Offset",
    "Reversed",
    "Midplane",
    "UpToFace",
    "Sections",
    "Radius",
    "ChamferType",
    "Size",
    "Size2",
    "Angle",
    "UseAllEdges",
    "Suppressed",
    "MapMode",
    "AttachmentSupport",
    "AttachmentOffset",
    "Placement",
)
NOT_VARIABLES = ("Label", "Label2", "ExpressionEngine", "Visibility", "_ElementMapVersion")
EXTENT_TYPES = ("Length", "ThroughAll", "UpToFirst", "UpToFace", "TwoLengths", "UpToShape")
CONSTRAINTS = {6: "Distance", 7: "DistanceX", 8: "DistanceY", 9: "Angle", 11: "Radius"} | {
    18: "Diameter",
    19: "Weight",
}


def vector(values: object) -> str:
    return "(" + ", ".join(f"{float(v):.3f}" for v in values) + ")"  # pyright: ignore[reportArgumentType, reportGeneralTypeIssues]


def describe(shape: Shape[Any]) -> str:
    """One edge or face: its type and where it is."""
    box = shape.bounding_box()
    kind = shape.geom_type.name
    return f"{kind} from {vector(box.min)} to {vector(box.max)}"


def value_of(prop: ET.Element) -> str:
    """A property's content on one line."""
    parts = []
    for element in prop.iter():
        if element is prop:
            continue
        keep = {
            k: v
            for k, v in element.attrib.items()
            if k in ("value", "obj", "sub", "Px", "Py", "Pz", "A", "Ox", "Oy", "Oz")
        }
        parts.extend(
            f"{v}" if k in ("value", "obj", "sub") else f"{k}={v}" for k, v in keep.items()
        )
    return " ".join(parts)


def is_identity(prop: ET.Element) -> bool:
    """Whether a placement neither moves nor turns anything."""
    return all(
        float(element.get(k, "0")) == 0
        for element in prop.iter("PropertyPlacement")
        for k in ("Px", "Py", "Pz", "A")
    )


def sketch_lines(properties: ET.Element) -> list[str]:
    lines = []
    for index, geometry in enumerate(
        properties.iterfind(".//Property[@name='Geometry']//Geometry")
    ):
        construction = geometry.find("Construction")
        flag = (
            " (construction)"
            if construction is not None and construction.get("value") == "1"
            else ""
        )
        for element in geometry:
            if element.tag not in ("GeoExtensions", "Construction"):
                numbers = " ".join(
                    f"{k}={float(v):.4f}"
                    for k, v in element.attrib.items()
                    if k not in ("NormalX", "NormalY", "NormalZ", "AngleXU") and not k.endswith("Z")
                )
                lines.append(f"g{index} {element.tag}{flag} {numbers}")
    for constraint in properties.iter("Constrain"):
        value, name = float(constraint.get("Value", "0")), constraint.get("Name", "")
        kind = int(constraint.get("Type", "0"))
        if kind in CONSTRAINTS and (value or name):
            on = [constraint.get(k) for k in ("First", "FirstPos", "Second", "SecondPos")]
            lines.append(f"{CONSTRAINTS[kind]} {name or '-'} = {value:.4f} on {on}")
    return lines


class Project:
    def __init__(self, path: Path, scratch: Path) -> None:
        self.archive = zipfile.ZipFile(path)
        self.scratch = scratch
        self.root = ET.fromstring(self.archive.read("Document.xml"))
        self.shapes: dict[str, Shape[Any] | None] = {}

    def shape(self, name: str) -> Shape[Any] | None:
        """The saved result of an object, if it has one."""
        if name not in self.shapes:
            member = f"{name}.Shape.brp"
            found = member in self.archive.namelist() and self.archive.getinfo(member).file_size
            if found:
                target = self.scratch / "shape.brp"  # a fixed name, whatever the archive says
                target.write_bytes(self.archive.read(member))
                self.shapes[name] = import_brep(target)
            else:
                self.shapes[name] = None
        return self.shapes[name]

    def selections(self, prop: ET.Element) -> list[str]:
        """Where the sub-elements of a link, such as Edge12, are."""
        link = prop.find("LinkSub")
        if link is None or (shape := self.shape(link.get("value", ""))) is None:
            return []
        lines = []
        for sub in link.iter("Sub"):
            name = sub.get("value", "")
            for prefix, found in (("Edge", shape.edges), ("Face", shape.faces)):
                if name.startswith(prefix):
                    lines.append(f"{name}: {describe(found()[int(name.removeprefix(prefix)) - 1])}")
        return lines

    def types(self) -> dict[str, str]:
        return {o.get("name", ""): o.get("type", "") for o in self.root.iterfind("Objects/Object")}

    def body(self, name: str | None) -> Shape[Any]:
        """The finished shape of a body: the only one, unless named."""
        bodies = [n for n, kind in self.types().items() if kind == "PartDesign::Body"]
        if name is None and len(bodies) != 1:
            raise SystemExit(f"error: choose a --body from: {', '.join(bodies) or 'none found'}")
        chosen = name or bodies[0]
        if chosen not in bodies or (shape := self.shape(chosen)) is None:
            raise SystemExit(f"error: no saved shape for a body called {chosen!r}")
        return shape

    def report(self) -> list[str]:
        types = self.types()
        lines: list[str] = []
        for data in self.root.iterfind("ObjectData/Object"):
            name = data.get("name", "")
            kind = types.get(name, "")
            properties = data.find("Properties")
            if properties is None or kind in (
                "App::Origin",
                "App::Line",
                "App::Plane",
                "App::Point",
            ):
                continue
            lines.append(f"\n== {name} [{kind}]")
            for expression in properties.iter("Expression"):
                lines.append(f"  {expression.get('path')} = {expression.get('expression')}")
            for prop in properties.iterfind("Property"):
                key = prop.get("name", "")
                if kind == "App::VarSet" and key not in NOT_VARIABLES:
                    lines.append(f"  var {key}: {value_of(prop)}")
                elif key in FEATURE_PROPERTIES and (text := value_of(prop)):
                    if key in ("Placement", "AttachmentOffset") and is_identity(prop):
                        continue
                    if key == "Type" and kind.endswith(("Pad", "Pocket")):
                        text = EXTENT_TYPES[int(text.split()[0])]
                    lines.append(f"  {key}: {text}")
                elif key == "Base":
                    lines.extend(f"  {line}" for line in self.selections(prop))
            if kind == "Sketcher::SketchObject":
                lines.extend(f"  {line}" for line in sketch_lines(properties))
                if (shape := self.shape(name)) is not None:
                    lines.extend(f"  profile {describe(edge)}" for edge in shape.edges())
            elif (shape := self.shape(name)) is not None and shape.solids():
                valid = "" if shape.is_valid else "  INVALID SOLID"
                volume = sum(solid.volume for solid in shape.solids())
                lines.append(f"  result: {volume:.3f} mm³, {len(shape.faces())} faces{valid}")
        return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize a FreeCAD project.")
    parser.add_argument("project", type=Path, help="an .FCStd file")
    parser.add_argument("--step", type=Path, help="write the finished body here")
    parser.add_argument("--body", help="which body to write, if there are several")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        project = Project(args.project, Path(folder))
        print("\n".join(project.report()))
        if args.step:
            args.step.parent.mkdir(parents=True, exist_ok=True)
            if not export_step(project.body(args.body), args.step):
                raise SystemExit(f"error: couldn't write {args.step}")


if __name__ == "__main__":
    main()
