"""Shorten a beam by cutting a section out of its mesh, so trims and patterns keep their size.

Instead of scaling a piece along its length (which stretches every trim), remove the slab between two
planes across the beam and close the gap: everything past the second plane slides back by the removed
length. The seam is invisible when the beam's cross-section is the same on both planes, which holds:

- inside one plain span (any two planes there cut the same profile), or
- one or more whole periods apart in a repeating pattern (darkwood strips, stave rings), or
- at mirrored points of a symmetric pattern.

`find_cuts` searches every pair of planes the right distance apart and scores how well their
cross-sections match, so one rule finds the cut for plain, banded and patterned pieces alike. It also
compares the sections a little before and after both planes. A true repeat matches there too
("continuity"). A mirrored match only closes the seam: past it the piece shows the reflection of what's
before it ("reflected"), merging two halves of different motifs (half of one ring joined to the far half
of another).

When the best cut of the exact length is such a mirror merge (a 0.33 m ring spacing can't make
1.118 m), `plan_removal` removes a whole number of repeats instead and squashes the rest of the piece
slightly along its length (the `scale` of the cut) so the ends still land on the snap points. Plain and
banded cuts are always kept at the exact length, whatever their score.

Positions are measured along the beam axis from the centre between the snap points (the axis runs from
the first snap point to the second, as in HalfBeam's `BeamFrame`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from valheim_assettools.geometry import VectorLike, perpendicular_basis, unit

PLANE_EPSILON = 1e-7
SIDE_EPSILON = 1e-6
SAMPLE_SPACING = 0.01
MAX_SAMPLES = 400
DEFAULT_STEP = 0.005
DEFAULT_MARGIN = 0.05
CENTRED_TOLERANCE = 0.002
CONTINUITY_OFFSETS = (-0.02, -0.01, 0.01, 0.02)
PATTERN_TOLERANCE = 0.005
MIRROR_RATIO = 2.0
REFLECTION_OFFSETS = (0.01, 0.02)
SEAM_PRUNE = 3 * PATTERN_TOLERANCE
MAX_SQUASH = 0.15
REMOVAL_STEP = 0.01


@dataclass
class Geometry:
    """A mesh in root space: vertices, UVs and triangles per submesh."""

    vertices: np.ndarray
    triangles: list[np.ndarray]
    uvs: np.ndarray | None = None

    @property
    def all_triangles(self) -> np.ndarray:
        """Every submesh's triangles in one (M, 3) array."""
        non_empty = [t for t in self.triangles if len(t)]
        return np.vstack(non_empty) if non_empty else np.zeros((0, 3), dtype=int)


@dataclass(frozen=True)
class Cut:
    """A slab to remove: from `start` to `end` along the axis, and how well the result holds together.

    `mismatch` is how far apart the two faces are (the seam), `continuity` how far apart the sections
    are just either side of them (0 for a true repeat), `reflected` how well the piece past the seam
    mirrors the piece before it, and `scale` the squash applied to the rest of the piece along its
    length when the slab is shorter than the length to remove (1 = none).
    """

    start: float
    end: float
    mismatch: float
    continuity: float = 0.0
    scale: float = 1.0
    reflected: float = float("inf")

    @property
    def mirrored(self) -> bool:
        """Whether the seam joins halves of different motifs (it matches as a reflection, not a repeat)."""
        return self.continuity > PATTERN_TOLERANCE and self.reflected * MIRROR_RATIO < self.continuity

    @property
    def quality(self) -> float:
        """The worse of the seam and continuity mismatches, in metres (lower is better)."""
        return max(self.mismatch, self.continuity)

    @property
    def length(self) -> float:
        """The removed length."""
        return self.end - self.start

    @property
    def centre(self) -> float:
        """The middle of the removed slab, relative to the beam's centre."""
        return (self.start + self.end) / 2


def cross_section(
    geometry: Geometry,
    origin: VectorLike,
    axis: VectorLike,
    position: float,
) -> np.ndarray:
    """Slice the mesh with the plane across the axis at `position`.

    Args:
        geometry: The mesh.
        origin: The point positions are measured from.
        axis: The beam direction (the plane's normal).
        position: Where along the axis to slice.

    Returns:
        (S, 2, 2) line segments in the plane, in the 2D basis from `perpendicular_basis(axis)`.
    """
    direction = unit(axis)
    first, second = perpendicular_basis(direction)
    centred = geometry.vertices - np.asarray(origin, dtype=float)
    # Nudge the plane so vertices lying exactly on it don't produce zero-length segments.
    heights = centred @ direction - (position + PLANE_EPSILON)
    flat = np.stack([centred @ first, centred @ second], axis=1)
    triangles = geometry.all_triangles
    if len(triangles) == 0:
        return np.zeros((0, 2, 2))

    points: list[np.ndarray] = []
    masks: list[np.ndarray] = []
    for a, b in ((0, 1), (1, 2), (2, 0)):
        ha, hb = heights[triangles[:, a]], heights[triangles[:, b]]
        crosses = (ha < 0) != (hb < 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(crosses, ha / (ha - hb), 0.0)
        pa, pb = flat[triangles[:, a]], flat[triangles[:, b]]
        points.append(pa + (pb - pa) * share[:, None])
        masks.append(crosses)

    crossing = np.stack(masks, axis=1)
    keep = crossing.sum(axis=1) == 2  # noqa: PLR2004
    stacked = np.stack(points, axis=1)[keep]
    edges = crossing[keep]
    # Each crossing triangle has exactly two crossing edges: they are the segment's ends.
    order = np.argsort(~edges, axis=1, kind="stable")[:, :2]
    return np.take_along_axis(stacked, order[:, :, None], axis=1)


def sample_segments(segments: np.ndarray, spacing: float = SAMPLE_SPACING) -> np.ndarray:
    """Turn segments into points about `spacing` apart (including both ends), at most `MAX_SAMPLES`."""
    samples = []
    for start, end in segments:
        count = max(1, int(np.ceil(np.linalg.norm(end - start) / spacing)))
        steps = np.linspace(0.0, 1.0, count + 1)[:, None]
        samples.append(start + (end - start) * steps)
    if not samples:
        return np.zeros((0, 2))
    points = np.vstack(samples)
    stride = int(np.ceil(len(points) / MAX_SAMPLES))
    return points[::stride]


def section_mismatch(section_a: np.ndarray, section_b: np.ndarray) -> float:
    """How far apart two cross-sections (as segments) are, in metres (0 when they're the same shape)."""
    return points_mismatch(sample_segments(section_a), section_a, sample_segments(section_b), section_b)


def distances_to_segments(points: np.ndarray, segments: np.ndarray) -> np.ndarray:
    """Each point's distance to the nearest of the segments."""
    starts, ends = segments[:, 0], segments[:, 1]
    edges = ends - starts
    lengths = np.maximum((edges**2).sum(axis=1), 1e-18)
    offsets = points[:, None, :] - starts[None, :, :]
    share = np.clip((offsets * edges[None, :, :]).sum(axis=2) / lengths[None, :], 0.0, 1.0)
    nearest = starts[None, :, :] + share[:, :, None] * edges[None, :, :]
    return np.linalg.norm(points[:, None, :] - nearest, axis=2).min(axis=1)


def points_mismatch(
    points_a: np.ndarray, segments_a: np.ndarray, points_b: np.ndarray, segments_b: np.ndarray
) -> float:
    """How far apart two cross-sections are, in metres.

    It's the larger of the two mean distances from one section's sample points to the other section's
    segments, so missing or extra parts on either side count and identical shapes score 0.
    """
    if len(points_a) == 0 or len(points_b) == 0:
        return 0.0 if len(points_a) == len(points_b) else float("inf")
    return float(
        max(distances_to_segments(points_a, segments_b).mean(), distances_to_segments(points_b, segments_a).mean())
    )


def combined(geometries: Sequence[Geometry]) -> Geometry:
    """Merge several meshes into one (for scoring cuts across every drawn node)."""
    vertices, triangles, offset = [], [], 0
    for geometry in geometries:
        vertices.append(geometry.vertices)
        triangles.append(geometry.all_triangles + offset)
        offset += len(geometry.vertices)
    if not vertices:
        return Geometry(np.zeros((0, 3)), [np.zeros((0, 3), dtype=int)])
    return Geometry(np.vstack(vertices), [np.vstack(triangles)])


class SectionSampler:
    """Slices a mesh across its axis and caches each slice's sampled points by position."""

    def __init__(self, geometry: Geometry, origin: VectorLike, axis: VectorLike) -> None:
        """Prepare to slice a mesh along an axis."""
        self.geometry = geometry
        self.origin = origin
        self.axis = axis
        self._slices: dict[float, tuple[np.ndarray, np.ndarray]] = {}

    def slice(self, position: float) -> tuple[np.ndarray, np.ndarray]:
        """The cross-section at a position along the axis: (sample points, segments)."""
        key = round(position, 6)
        if key not in self._slices:
            segments = cross_section(self.geometry, self.origin, self.axis, position)
            self._slices[key] = (sample_segments(segments), segments)
        return self._slices[key]

    def mismatch(self, position_a: float, position_b: float) -> float:
        """How far apart the cross-sections at two positions are."""
        return points_mismatch(*self.slice(position_a), *self.slice(position_b))


def find_cuts(
    geometry: Geometry,
    origin: VectorLike,
    axis: VectorLike,
    removal: float,
    *,
    extent: tuple[float, float],
    step: float = DEFAULT_STEP,
    margin: float = DEFAULT_MARGIN,
    sampler: SectionSampler | None = None,
) -> list[Cut]:
    """Score every slab of length `removal` along the beam, best match first.

    Args:
        geometry: The mesh (all drawn nodes combined).
        origin: The beam's centre.
        axis: The beam direction.
        removal: How much length to remove.
        extent: The beam's (start, end) along the axis; the slab stays `margin` inside it.
        step: Distance between candidate positions.
        margin: How far from each end the slab must stay, so end caps are never cut.
        sampler: A sampler to reuse between calls on the same mesh (slices are cached).

    Returns:
        Every candidate, sorted by quality then by distance from the centre. Continuity is only measured
        when the seam itself nearly matches; otherwise it's taken to be as bad as the seam.
    """
    low, high = extent[0] + margin, extent[1] - margin - removal
    if removal <= 0 or high < low:
        return []
    starts = np.arange(low, high + step / 2, step)
    slices = sampler or SectionSampler(geometry, origin, axis)

    def continuity(start: float) -> float:
        values = [
            slices.mismatch(start + offset, start + removal + offset)
            for offset in CONTINUITY_OFFSETS
            if extent[0] <= start + offset and start + removal + offset <= extent[1]
        ]
        return float(np.mean(values)) if values else 0.0

    def reflected(start: float) -> float:
        values = [
            slices.mismatch(start - offset, start + removal + offset)
            for offset in REFLECTION_OFFSETS
            if extent[0] <= start - offset and start + removal + offset <= extent[1]
        ]
        return float(np.mean(values)) if values else float("inf")

    cuts = []
    for start in starts:
        seam = slices.mismatch(float(start), float(start + removal))
        if seam <= SEAM_PRUNE:
            cut = Cut(float(start), float(start + removal), seam, continuity(float(start)))
            if cut.continuity > PATTERN_TOLERANCE:
                cut = Cut(cut.start, cut.end, seam, cut.continuity, reflected=reflected(float(start)))
        else:
            cut = Cut(float(start), float(start + removal), seam, seam)
        cuts.append(cut)
    return sorted(cuts, key=lambda c: (round(c.quality, 4), abs(c.centre)))


def choose_cut(cuts: Sequence[Cut], tolerance: float = CENTRED_TOLERANCE) -> Cut | None:
    """Pick the most centred cut among those within `tolerance` metres of the best match.

    A centred cut keeps both ends of the piece looking like the vanilla ends.
    """
    if not cuts:
        return None
    best = min(c.quality for c in cuts)
    good = [c for c in cuts if c.quality <= best + tolerance]
    return min(good, key=lambda c: (abs(c.centre), c.quality))


def plan_removal(
    geometry: Geometry,
    origin: VectorLike,
    axis: VectorLike,
    length: float,
    removal: float,
    *,
    extent: tuple[float, float],
    step: float = DEFAULT_STEP,
    margin: float = DEFAULT_MARGIN,
    max_squash: float = MAX_SQUASH,
) -> tuple[Cut | None, list[Cut]]:
    """Choose a cut removing `removal` metres, falling back to a shorter slab plus a slight squash.

    First every slab of exactly `removal` is tried. If the best one is a mirror merge, shorter slabs are
    tried, down to the one that needs `max_squash` of squashing, and the least squashed one that keeps
    the pattern (not mirrored, quality within `PATTERN_TOLERANCE`) wins. Otherwise the mirror cut stays.

    Returns:
        The chosen cut (None if nothing fits) and the exact-length candidates, best first.
    """
    sampler = SectionSampler(geometry, origin, axis)
    exact = find_cuts(geometry, origin, axis, removal, extent=extent, step=step, margin=margin, sampler=sampler)
    chosen = choose_cut(exact)
    if chosen is None or not chosen.mirrored:
        return chosen, exact

    remaining = length - removal
    shortest = length - remaining / (1.0 - max_squash)
    for slab in np.arange(removal - REMOVAL_STEP, shortest - 1e-9, -REMOVAL_STEP):
        shorter = find_cuts(
            geometry, origin, axis, float(slab), extent=extent, step=step, margin=margin, sampler=sampler
        )
        candidate = choose_cut(shorter)
        if candidate is not None and not candidate.mirrored and candidate.quality <= PATTERN_TOLERANCE:
            squash = remaining / (length - float(slab))
            return Cut(candidate.start, candidate.end, candidate.mismatch, candidate.continuity, squash), exact
    return chosen, exact


def _clip(polygon: list[tuple[np.ndarray, np.ndarray | None, float]], limit: float, *, keep_below: bool) -> list:
    """Clip a polygon of (position, uv, axis position) corners to one side of a plane."""

    def inside(corner: tuple[np.ndarray, np.ndarray | None, float]) -> bool:
        return corner[2] <= limit + SIDE_EPSILON if keep_below else corner[2] >= limit - SIDE_EPSILON

    result = []
    for index, current in enumerate(polygon):
        previous = polygon[index - 1]
        if inside(current) != inside(previous):
            share = (limit - previous[2]) / (current[2] - previous[2])
            uv = None if current[1] is None else previous[1] + (current[1] - previous[1]) * share  # type: ignore[operator]
            result.append((previous[0] + (current[0] - previous[0]) * share, uv, limit))
        if inside(current):
            result.append(current)
    # A polygon lying flat on the plane has no area on the kept side: drop it rather than make slivers.
    if all(abs(corner[2] - limit) <= SIDE_EPSILON for corner in result):
        return []
    return result


def cut_geometry(geometry: Geometry, origin: VectorLike, axis: VectorLike, cut: Cut) -> Geometry:
    """Remove the slab between the cut's planes and slide everything past it back to close the gap.

    Triangles crossing a plane are clipped to it (new vertices get interpolated UVs). Triangles wholly
    inside the slab are dropped. The result isn't re-centred: see `recentre`.

    Args:
        geometry: The mesh in root space.
        origin: The beam's centre.
        axis: The beam direction.
        cut: The slab to remove.

    Returns:
        The shortened mesh.
    """
    direction = unit(axis)
    positions = (geometry.vertices - np.asarray(origin, dtype=float)) @ direction
    vertices = list(geometry.vertices)
    uvs = None if geometry.uvs is None else list(geometry.uvs)
    shifted = list(positions >= cut.end - SIDE_EPSILON)
    new_triangles: list[np.ndarray] = []

    def add_polygon(polygon: list, *, right: bool, out: list[tuple[int, int, int]]) -> None:
        indices = []
        for position, uv, _ in polygon:
            vertices.append(position)
            if uvs is not None:
                uvs.append(uv)
            shifted.append(right)
            indices.append(len(vertices) - 1)
        out.extend((indices[0], indices[i], indices[i + 1]) for i in range(1, len(indices) - 1))

    for submesh in geometry.triangles:
        kept: list[tuple[int, int, int]] = []
        for triangle in submesh:
            t = positions[triangle]
            if (t <= cut.start + SIDE_EPSILON).all() or (t >= cut.end - SIDE_EPSILON).all():
                kept.append((int(triangle[0]), int(triangle[1]), int(triangle[2])))
                continue
            corners = [
                (geometry.vertices[i], None if geometry.uvs is None else geometry.uvs[i], float(positions[i]))
                for i in triangle
            ]
            left = _clip(corners, cut.start, keep_below=True)
            if len(left) >= 3:  # noqa: PLR2004
                add_polygon(left, right=False, out=kept)
            right = _clip(corners, cut.end, keep_below=False)
            if len(right) >= 3:  # noqa: PLR2004
                add_polygon(right, right=True, out=kept)
        new_triangles.append(np.array(kept, dtype=int).reshape(-1, 3))

    result = np.array(vertices, dtype=float).reshape(-1, 3)
    result[np.array(shifted, dtype=bool)] -= direction * cut.length
    used = np.unique(np.concatenate([t.ravel() for t in new_triangles])) if new_triangles else np.zeros(0, dtype=int)
    return _compact(result, None if uvs is None else np.array(uvs, dtype=float), new_triangles, used)


def _compact(vertices: np.ndarray, uvs: np.ndarray | None, triangles: list[np.ndarray], used: np.ndarray) -> Geometry:
    """Drop vertices no triangle uses and renumber the triangles."""
    remap = np.full(len(vertices), -1, dtype=int)
    remap[used] = np.arange(len(used))
    return Geometry(vertices[used], [remap[t] for t in triangles], None if uvs is None else uvs[used])


def recentre_offset(origin: VectorLike, axis: VectorLike, length: float, factor: float) -> np.ndarray:
    """The translation that puts a cut beam where HalfBeam puts the shortened piece.

    HalfBeam maps the snap points as if the piece were scaled by `factor` about the root origin
    (centre `c` goes to `factor * c`). After the cut, the first end hasn't moved, so the whole mesh moves
    by `(factor - 1) * c + axis * removed / 2`.
    """
    centre = np.asarray(origin, dtype=float)
    return (factor - 1.0) * centre + unit(axis) * (length * (1.0 - factor)) / 2


def shorten(
    geometries: Sequence[Geometry],
    origin: VectorLike,
    axis: VectorLike,
    *,
    length: float,
    factor: float,
    cut: Cut,
) -> list[Geometry]:
    """Cut every mesh with the same slab and move the results to the shortened piece's position.

    When the cut has a `scale` below 1, the rest of the piece is squashed along the axis about its first
    end so the far end still lands where the full-length cut would have put it.
    """
    direction = unit(axis)
    offset = recentre_offset(origin, axis, length, factor)
    first_end = np.asarray(origin, dtype=float) - direction * length / 2
    shortened = []
    for geometry in geometries:
        result = cut_geometry(geometry, origin, axis, cut)
        if cut.scale != 1.0:
            along = (result.vertices - first_end) @ direction
            result.vertices = result.vertices - np.outer(along * (1.0 - cut.scale), direction)
        result.vertices = result.vertices + offset
        shortened.append(result)
    return shortened


@dataclass(frozen=True)
class KeepSpan:
    """A span along the beam that keeps its real size while the rest of the piece is scaled to fit.

    For pieces with one feature to protect (the dvergr pole's copper band) on wood whose grain can't be
    cut cleanly: nothing is removed, so there's no seam.
    """

    start: float
    end: float

    @property
    def length(self) -> float:
        """The kept length."""
        return self.end - self.start


def keep_scale(length: float, factor: float, span: KeepSpan) -> float:
    """How much the parts outside the span are scaled so the whole piece ends up `factor * length` long.

    Raises:
        ValueError: If the span alone is longer than the new length.
    """
    new_length = length * factor
    if span.length >= new_length:
        msg = f"The kept span ({span.length:.3f} m) doesn't fit in the new length ({new_length:.3f} m)."
        raise ValueError(msg)
    return (new_length - span.length) / (length - span.length)


def keep_positions(positions: np.ndarray, length: float, factor: float, span: KeepSpan) -> np.ndarray:
    """Map positions along the beam (from its centre) to the shortened piece, keeping the span's size.

    Outside the span positions are scaled; inside they only move. The first end maps to the first end of
    the shortened piece, so the piece stays centred.
    """
    scale = keep_scale(length, factor, span)
    start = -length * factor / 2
    before = start + scale * (np.minimum(positions, span.start) + length / 2)
    inside = np.clip(positions, span.start, span.end) - span.start
    after = scale * (np.maximum(positions, span.end) - span.end)
    return before + inside + after


def keep_source_position(t_out: np.ndarray, length: float, factor: float, span: KeepSpan) -> np.ndarray:
    """The inverse of `keep_positions`: where a point of the shortened piece came from."""
    scale = keep_scale(length, factor, span)
    kept_start = float(keep_positions(np.array([span.start]), length, factor, span)[0])
    kept_end = kept_start + span.length
    return np.where(
        t_out < kept_start,
        span.start - (kept_start - t_out) / scale,
        np.where(t_out <= kept_end, span.start + (t_out - kept_start), span.end + (t_out - kept_end) / scale),
    )


def keep_span(
    geometries: Sequence[Geometry],
    origin: VectorLike,
    axis: VectorLike,
    *,
    length: float,
    factor: float,
    span: KeepSpan,
) -> list[Geometry]:
    """Shorten meshes by scaling everything outside the span along the beam, and place them like HalfBeam.

    The beam's centre moves to `factor * origin`, as the snap points do.
    """
    direction = unit(axis)
    centre = np.asarray(origin, dtype=float)
    result = []
    for geometry in geometries:
        positions = (geometry.vertices - centre) @ direction
        moved = keep_positions(positions, length, factor, span)
        vertices = geometry.vertices + np.outer(moved - positions, direction) + (factor - 1.0) * centre
        result.append(Geometry(vertices, list(geometry.triangles), geometry.uvs))
    return result
