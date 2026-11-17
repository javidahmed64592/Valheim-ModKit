"""Tests for cutting a slab out of a beam mesh."""

import numpy as np
import pytest
from fakes import box_mesh

from valheim_assettools.cut import (
    Cut,
    Geometry,
    KeepSpan,
    SectionSampler,
    choose_cut,
    combined,
    cross_section,
    cut_geometry,
    distances_to_segments,
    find_cuts,
    keep_positions,
    keep_scale,
    keep_source_position,
    keep_span,
    plan_removal,
    points_mismatch,
    recentre_offset,
    sample_segments,
    section_mismatch,
    shorten,
)

X_AXIS = (1.0, 0.0, 0.0)
ORIGIN = (0.0, 0.0, 0.0)


def box(length: float = 2.0, size: float = 0.2, rings: tuple[float, ...] = ()) -> Geometry:
    """A box along X as cut geometry."""
    data = box_mesh("box", length=length, size=size, rings=rings)
    return Geometry(data.vertices, data.triangles, data.uvs)


def surface_area(geometry: Geometry) -> float:
    """The total area of a mesh's triangles."""
    corners = geometry.vertices[geometry.all_triangles]
    return float(
        np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1).sum() / 2
    )


def bumpy(period: float = 0.5, length: float = 2.0, amplitude: float = 0.5) -> Geometry:
    """A beam along X whose height follows a triangle wave: a repeating (and mirror-symmetric) pattern."""
    xs = np.round(np.arange(-length / 2, length / 2 + 1e-9, period / 4), 6)
    vertices, triangles = [], []
    for x in xs:
        phase = ((x + length / 2) / period) % 1.0
        height = 0.1 + amplitude * (1 - abs(2 * phase - 1))
        vertices += [(x, 0.0, -0.1), (x, height, -0.1), (x, height, 0.1), (x, 0.0, 0.1)]
    for ring in range(len(xs) - 1):
        a, b = ring * 4, (ring + 1) * 4
        for side in range(4):
            i, j = a + side, a + (side + 1) % 4
            triangles += [(i, j, b + (side + 1) % 4), (i, b + (side + 1) % 4, b + side)]
    return Geometry(np.array(vertices, dtype=float), [np.array(triangles, dtype=int)])


def test_cut_properties() -> None:
    """Length, centre, quality and the mirror test come from the fields."""
    cut = Cut(-0.5, 0.3, mismatch=0.001, continuity=0.002)
    assert cut.length == pytest.approx(0.8)
    assert cut.centre == pytest.approx(-0.1)
    assert cut.quality == 0.002
    assert not cut.mirrored
    assert Cut(0, 1, 0.001, continuity=0.02, reflected=0.001).mirrored
    assert not Cut(0, 1, 0.001, continuity=0.02, reflected=0.015).mirrored


def test_cross_section_of_a_box() -> None:
    """A slice across a box is its square outline; empty geometry gives no segments."""
    segments = cross_section(box(), ORIGIN, X_AXIS, 0.3)
    assert segments.shape == (8, 2, 2)
    points = sample_segments(segments)
    assert np.allclose(np.abs(points).max(axis=0), 0.1)
    empty = Geometry(np.zeros((0, 3)), [np.zeros((0, 3), dtype=int)])
    assert cross_section(empty, ORIGIN, X_AXIS, 0.0).shape == (0, 2, 2)
    assert sample_segments(np.zeros((0, 2, 2))).shape == (0, 2)


def test_sample_segments_is_capped() -> None:
    """Long outlines are thinned to at most MAX_SAMPLES points."""
    long = np.array([[[0.0, 0.0], [100.0, 0.0]]])
    assert len(sample_segments(long)) <= 400


def test_mismatch_measures() -> None:
    """Identical sections score 0, shifted ones score the shift, and empty ones are handled."""
    square = cross_section(box(), ORIGIN, X_AXIS, 0.0)
    bigger = cross_section(box(size=0.3), ORIGIN, X_AXIS, 0.0)
    assert section_mismatch(square, square) == pytest.approx(0.0, abs=1e-9)
    assert section_mismatch(square, bigger) == pytest.approx(0.05, abs=0.01)
    empty = np.zeros((0, 2, 2))
    assert section_mismatch(empty, empty) == 0.0
    assert section_mismatch(square, empty) == float("inf")
    distances = distances_to_segments(np.array([[0.0, 1.0], [5.0, 0.0]]), np.array([[[0.0, 0.0], [2.0, 0.0]]]))
    assert np.allclose(distances, [1.0, 3.0])
    assert points_mismatch(np.zeros((0, 2)), empty, np.zeros((0, 2)), empty) == 0.0


def test_sampler_caches_slices() -> None:
    """Each position is sliced once."""
    sampler = SectionSampler(box(), ORIGIN, X_AXIS)
    first = sampler.slice(0.25)
    assert sampler.slice(0.2500000001) is first
    assert sampler.mismatch(0.1, -0.1) == pytest.approx(0.0, abs=1e-9)


def test_find_cuts_in_a_plain_box() -> None:
    """Every slab of a plain box matches; the most centred one is chosen."""
    cuts = find_cuts(box(), ORIGIN, X_AXIS, 1.0, extent=(-1.0, 1.0), step=0.05)
    assert len(cuts) == 19
    best = choose_cut(cuts)
    assert best is not None
    assert best.centre == pytest.approx(0.0, abs=0.03)
    assert best.quality == pytest.approx(0.0, abs=1e-6)
    assert find_cuts(box(), ORIGIN, X_AXIS, 1.95, extent=(-1.0, 1.0)) == []
    assert find_cuts(box(), ORIGIN, X_AXIS, 0.0, extent=(-1.0, 1.0)) == []
    assert choose_cut([]) is None


def test_find_cuts_keeps_whole_repeats() -> None:
    """In a repeating pattern the best slab is a whole number of periods long and continuous."""
    beam = bumpy(period=0.5)
    cut, exact = plan_removal(beam, ORIGIN, X_AXIS, 2.0, 1.0, extent=(-1.0, 1.0), step=0.025)
    assert cut is not None
    assert cut.scale == 1.0
    assert cut.quality < 0.001
    assert exact[0].quality < 0.001


def test_plan_removal_squashes_when_only_a_mirror_fits() -> None:
    """When the exact slab can only match as a mirror, whole repeats are removed and the rest squashed."""
    beam = bumpy(period=0.5)
    cut, _ = plan_removal(beam, ORIGIN, X_AXIS, 2.0, 1.25, extent=(-1.0, 1.0), step=0.025, max_squash=0.4)
    assert cut is not None
    assert cut.length == pytest.approx(1.0, abs=0.011)
    assert cut.scale == pytest.approx(0.75 / (2.0 - cut.length), abs=1e-6)
    assert not cut.mirrored


def test_plan_removal_keeps_a_mirror_when_squash_is_too_big() -> None:
    """If no shorter slab fits within the squash limit, the mirror cut is kept."""
    beam = bumpy(period=0.5)
    cut, _ = plan_removal(beam, ORIGIN, X_AXIS, 2.0, 1.25, extent=(-1.0, 1.0), step=0.025, max_squash=0.05)
    assert cut is not None
    assert cut.scale == 1.0
    assert cut.length == pytest.approx(1.25)


def test_cut_geometry_closes_the_gap() -> None:
    """Removing a slab shortens the box, clips crossing triangles and keeps UVs."""
    geometry = box(rings=(-0.9, 0.9))
    result = cut_geometry(geometry, ORIGIN, X_AXIS, Cut(-0.4, 0.6, 0.0))
    xs = result.vertices[:, 0]
    assert xs.min() == pytest.approx(-1.0)
    assert xs.max() == pytest.approx(0.0)
    assert result.uvs is not None
    assert len(result.uvs) == len(result.vertices)
    seam = np.isclose(xs, -0.4)
    assert seam.sum() >= 8
    # The four 0.2 m sides of a box now 1 m long.
    assert surface_area(result) == pytest.approx(0.8)


def test_cut_geometry_drops_triangles_inside_the_slab() -> None:
    """Triangles wholly inside the slab disappear; geometry without UVs works."""
    geometry = box(rings=(-0.5, -0.25, 0.25, 0.5))
    geometry.uvs = None
    result = cut_geometry(geometry, ORIGIN, X_AXIS, Cut(-0.5, 0.5, 0.0))
    assert result.uvs is None
    assert np.allclose(result.vertices[:, 0].max(), 0.0)
    assert sum(len(t) for t in result.triangles) == 16
    assert surface_area(result) == pytest.approx(0.8)


def test_recentre_and_shorten() -> None:
    """The shortened beam sits where HalfBeam puts the piece; a squash scales the rest to fit."""
    assert np.allclose(recentre_offset(ORIGIN, X_AXIS, 2.0, 0.5), (0.5, 0, 0))
    assert np.allclose(recentre_offset((0, 1, 0), X_AXIS, 2.0, 0.5), (0.5, -0.5, 0))

    [half] = shorten([box()], ORIGIN, X_AXIS, length=2.0, factor=0.5, cut=Cut(-0.5, 0.5, 0.0))
    assert half.vertices[:, 0].min() == pytest.approx(-0.5)
    assert half.vertices[:, 0].max() == pytest.approx(0.5)

    [squashed] = shorten([box()], ORIGIN, X_AXIS, length=2.0, factor=0.5, cut=Cut(-0.4, 0.4, 0.0, scale=1.0 / 1.2))
    assert squashed.vertices[:, 0].min() == pytest.approx(-0.5)
    assert squashed.vertices[:, 0].max() == pytest.approx(0.5)


def test_combined() -> None:
    """Meshes merge with renumbered triangles; nothing merges to an empty mesh."""
    merged = combined([box(), box()])
    assert len(merged.vertices) == 16
    assert merged.all_triangles.max() == 15
    assert len(combined([]).vertices) == 0
    assert Geometry(np.zeros((0, 3)), []).all_triangles.shape == (0, 3)


def test_keep_span_mapping() -> None:
    """The kept span keeps its length, the rest is scaled, the ends land on the new ends, and it inverts."""
    span = KeepSpan(-0.4, -0.1)
    assert span.length == pytest.approx(0.3)
    scale = keep_scale(2.0, 0.5, span)
    assert scale == pytest.approx(0.7 / 1.7)
    positions = np.array([-1.0, -0.4, -0.1, 1.0])
    moved = keep_positions(positions, 2.0, 0.5, span)
    assert moved[0] == pytest.approx(-0.5)
    assert moved[3] == pytest.approx(0.5)
    assert moved[2] - moved[1] == pytest.approx(0.3)
    samples = np.linspace(-0.5, 0.5, 11)
    back = keep_source_position(samples, 2.0, 0.5, span)
    assert np.allclose(keep_positions(back, 2.0, 0.5, span), samples)
    with pytest.raises(ValueError, match="doesn't fit"):
        keep_scale(2.0, 0.1, span)


def test_keep_span_geometry() -> None:
    """Meshes are stretched around the span and moved with the piece's centre."""
    [result] = keep_span([box()], (0.0, 1.0, 0.0), X_AXIS, length=2.0, factor=0.5, span=KeepSpan(-0.4, -0.1))
    xs = result.vertices[:, 0]
    assert xs.min() == pytest.approx(-0.5)
    assert xs.max() == pytest.approx(0.5)
    assert np.allclose(result.vertices[:, 1].mean(), -0.5)
