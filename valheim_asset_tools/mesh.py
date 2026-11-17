"""Read mesh geometry and analyse how a beam's detail is spread along its length.

The question for shortening a piece without stretching its trim: which parts of the mesh are a plain
extrusion (the same cross-section all along, so they can be shortened freely) and which hold detail
(trims, caps, bolts) that must keep its size and only be moved.

A plain extrusion has vertices only where its cross-section changes. So along the beam axis, vertices
cluster into "rings" at the detail, and long gaps between rings are spans that can be cut or squashed
without changing any shape. UV ranges per slice show whether the texture there runs along the length
(it would squash with the geometry) or repeats.
"""

from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np
from UnityPy.helpers.MeshHelper import MeshHandler

from valheim_asset_tools.geometry import VectorLike, perpendicular_basis, unit

RING_TOLERANCE = 0.002


@dataclass
class MeshData:
    """A mesh's geometry in its own (mesh-local) space."""

    name: str
    vertices: np.ndarray
    triangles: list[np.ndarray]
    uvs: np.ndarray | None = None
    readable: bool = False

    @property
    def triangle_count(self) -> int:
        """The number of triangles over all submeshes."""
        return sum(len(t) for t in self.triangles)

    @property
    def all_triangles(self) -> np.ndarray:
        """Every submesh's triangles in one (M, 3) array."""
        non_empty = [t for t in self.triangles if len(t)]
        return np.vstack(non_empty) if non_empty else np.zeros((0, 3), dtype=int)


def read_mesh(mesh: Any) -> MeshData:  # noqa: ANN401
    """Decode a UnityPy Mesh into numpy arrays.

    Args:
        mesh: A UnityPy Mesh object.

    Returns:
        The mesh's vertices, triangles per submesh and first UV channel.
    """
    handler = MeshHandler(mesh)
    handler.process()
    vertices = np.asarray(handler.m_Vertices or [], dtype=float).reshape(-1, 3)
    triangles = [np.asarray(sub, dtype=int).reshape(-1, 3) for sub in handler.get_triangles()]
    uvs = np.asarray(handler.m_UV0, dtype=float).reshape(-1, 2) if handler.m_UV0 else None
    return MeshData(str(mesh.m_Name), vertices, triangles, uvs, bool(mesh.m_IsReadable))


@dataclass
class Slice:
    """Statistics of the vertices in one slice along an axis."""

    start: float
    end: float
    vertex_count: int
    extent_a: float
    extent_b: float
    u_range: tuple[float, float] | None = None
    v_range: tuple[float, float] | None = None


@dataclass
class Gap:
    """A span along the axis with no vertices: the mesh is a plain extrusion there."""

    start: float
    end: float

    @property
    def length(self) -> float:
        """The gap's length."""
        return self.end - self.start


@dataclass
class LengthProfile:
    """How a mesh's vertices are spread along an axis."""

    axis: np.ndarray
    origin: np.ndarray
    start: float
    end: float
    rings: list[float]
    gaps: list[Gap]
    slices: list[Slice] = field(default_factory=list)

    @property
    def length(self) -> float:
        """The mesh's length along the axis."""
        return self.end - self.start

    def largest_gap(self) -> Gap | None:
        """The longest plain span, if any."""
        if not self.gaps:
            return None
        return max(self.gaps, key=lambda gap: gap.length)


def project(points: np.ndarray, origin: VectorLike, axis: VectorLike) -> np.ndarray:
    """Return each point's position along the axis, measured from the origin."""
    return (np.asarray(points, dtype=float) - np.asarray(origin, dtype=float)) @ unit(axis)


def find_rings(positions: np.ndarray, tolerance: float = RING_TOLERANCE) -> list[float]:
    """Group positions along an axis into rings: clusters closer together than the tolerance.

    Args:
        positions: Positions along the axis.
        tolerance: Positions closer than this belong to the same ring.

    Returns:
        The mean position of each ring, in increasing order.
    """
    if len(positions) == 0:
        return []
    ordered = np.sort(positions)
    breaks = np.flatnonzero(np.diff(ordered) > tolerance) + 1
    return [float(group.mean()) for group in np.split(ordered, breaks)]


def find_gaps(rings: list[float], min_length: float) -> list[Gap]:
    """Return the spans between neighbouring rings that are at least `min_length` long."""
    return [Gap(a, b) for a, b in pairwise(rings) if b - a >= min_length]


def length_profile(
    vertices: np.ndarray,
    origin: VectorLike,
    axis: VectorLike,
    *,
    uvs: np.ndarray | None = None,
    bins: int = 20,
    min_gap: float = 0.05,
) -> LengthProfile:
    """Analyse how vertices are spread along an axis.

    Args:
        vertices: (N, 3) points, in the same space as the origin and axis.
        origin: The point positions are measured from (e.g. the centre between the snap points).
        axis: The direction to measure along (e.g. from one snap point to the other).
        uvs: Optional (N, 2) texture coordinates of the vertices.
        bins: The number of equal slices to report.
        min_gap: The shortest span between rings to report as a gap.

    Returns:
        The rings, gaps and per-slice statistics.
    """
    direction = unit(axis)
    first, second = perpendicular_basis(direction)
    centred = np.asarray(vertices, dtype=float) - np.asarray(origin, dtype=float)
    positions = centred @ direction
    across_a = centred @ first
    across_b = centred @ second

    rings = find_rings(positions)
    if not rings:
        return LengthProfile(direction, np.asarray(origin, dtype=float), 0.0, 0.0, [], [])

    start, end = float(positions.min()), float(positions.max())
    edges = np.linspace(start, end, bins + 1) if end > start else np.array([start, end])
    slices = []
    for low, high in pairwise(edges):
        inside = (positions >= low) & ((positions < high) | (high == edges[-1]) & (positions <= high))
        count = int(inside.sum())
        if count == 0:
            slices.append(Slice(float(low), float(high), 0, 0.0, 0.0))
            continue
        u_range = v_range = None
        if uvs is not None and len(uvs) == len(positions):
            u_range = (float(uvs[inside, 0].min()), float(uvs[inside, 0].max()))
            v_range = (float(uvs[inside, 1].min()), float(uvs[inside, 1].max()))
        slices.append(
            Slice(
                float(low),
                float(high),
                count,
                float(np.ptp(across_a[inside])),
                float(np.ptp(across_b[inside])),
                u_range,
                v_range,
            )
        )

    return LengthProfile(
        direction,
        np.asarray(origin, dtype=float),
        start,
        end,
        rings,
        find_gaps(rings, min_gap),
        slices,
    )


def uv_along_gap(
    positions: np.ndarray,
    uvs: np.ndarray,
    triangles: np.ndarray,
    gap: Gap,
) -> tuple[float, float] | None:
    """Estimate how much the texture changes per metre across a gap.

    Looks at triangle edges that cross the whole gap and returns the median change in U and V per metre
    along the axis. A large value means the texture runs along the length there, so squashing the gap
    squashes the texture (wood grain). Near zero means the texture repeats across it.

    Args:
        positions: Each vertex's position along the axis.
        uvs: (N, 2) texture coordinates.
        triangles: (M, 3) vertex indices.
        gap: The gap to measure.

    Returns:
        (change in U per metre, change in V per metre), or None when no edge spans the gap.
    """
    rates = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        i, j = triangles[:, a], triangles[:, b]
        low = np.minimum(positions[i], positions[j])
        high = np.maximum(positions[i], positions[j])
        spans = (low <= gap.start + RING_TOLERANCE) & (high >= gap.end - RING_TOLERANCE)
        if not spans.any():
            continue
        distance = np.abs(positions[i[spans]] - positions[j[spans]])
        delta = np.abs(uvs[i[spans]] - uvs[j[spans]])
        rates.append(delta / distance[:, None])
    if not rates:
        return None
    median = np.median(np.vstack(rates), axis=0)
    return float(median[0]), float(median[1])
