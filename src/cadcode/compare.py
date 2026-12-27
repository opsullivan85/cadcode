"""Comparing a part with a reference solid, such as a STEP export from another CAD tool."""

from dataclasses import dataclass
from pathlib import Path

from build123d import Compound, ShapeList, Solid, import_step

from cadcode.checks import exact_volume

TOLERANCE_MM3 = 1.0
REFERENCES = Path("tests/references")  # <part>.step here is checked by the tests


@dataclass(frozen=True)
class Comparison:
    part_volume: float
    reference_volume: float
    missing: list[Solid]  # in the reference, not in the part
    extra: list[Solid]  # in the part, not in the reference
    reference_valid: bool
    boxes_overlap: bool

    @property
    def missing_volume(self) -> float:
        return sum(exact_volume(solid) for solid in self.missing)

    @property
    def extra_volume(self) -> float:
        return sum(exact_volume(solid) for solid in self.extra)

    def reliable(self, tolerance: float = TOLERANCE_MM3) -> bool:
        """Whether the booleans can be believed. A broken one fails quietly."""
        # Overlapping solids with nothing in common: the kernel gave up.
        nothing_common = (
            self.missing_volume >= 0.999 * self.reference_volume
            and self.extra_volume >= 0.999 * self.part_volume
        )
        if nothing_common and self.boxes_overlap:
            return False
        common_from_reference = self.reference_volume - self.missing_volume
        common_from_part = self.part_volume - self.extra_volume
        return abs(common_from_reference - common_from_part) <= tolerance

    def matches(self, tolerance: float = TOLERANCE_MM3) -> bool:
        return self.reliable(tolerance) and self.missing_volume + self.extra_volume <= tolerance

    def report(self, tolerance: float = TOLERANCE_MM3) -> str:
        lines = [
            f"part       {self.part_volume:14.2f} mm³",
            f"reference  {self.reference_volume:14.2f} mm³",
        ]
        for label, solids in (("missing", self.missing), ("extra", self.extra)):
            lines.append(f"{label:10} {sum(map(exact_volume, solids)):14.2f} mm³")
            for solid in sorted(solids, key=exact_volume, reverse=True)[:5]:
                box = solid.bounding_box()
                if (volume := exact_volume(solid)) > tolerance / 10:
                    lo, hi = (", ".join(f"{c:.2f}" for c in v) for v in (box.min, box.max))
                    lines.append(f"    {volume:.2f} mm³ from ({lo}) to ({hi})")
        if not self.reference_valid:
            lines.append("warning: the reference is not a valid solid")
        if not self.reliable(tolerance):
            lines.append(
                "warning: a boolean operation failed, so don't trust the differences above"
            )
        lines.append("match" if self.matches(tolerance) else "MISMATCH")
        return "\n".join(lines)


def _difference(a: Compound | Solid, b: Compound | Solid) -> list[Solid]:
    result = a - b
    shapes = result if isinstance(result, ShapeList) else [result]
    return [solid for shape in shapes if shape is not None for solid in shape.solids()]


def compare(part: Compound | Solid, reference: Compound | Solid) -> Comparison:
    a, b = part.bounding_box(), reference.bounding_box()
    overlap = all(lo < hi for lo, hi in zip(a.min, b.max, strict=True)) and all(
        lo < hi for lo, hi in zip(b.min, a.max, strict=True)
    )
    return Comparison(
        part_volume=exact_volume(part),
        reference_volume=exact_volume(reference),
        missing=_difference(reference, part),
        extra=_difference(part, reference),
        reference_valid=reference.is_valid,
        boxes_overlap=overlap,
    )


def load_reference(path: Path) -> Compound:
    if not path.is_file():
        raise ValueError(f"no reference file: {path}")
    return import_step(path)
