"""Tests for mesh decoding and the length profile analysis."""

from types import SimpleNamespace

import numpy as np
import pytest
from fakes import box_mesh

from valheim_asset_tools import mesh as mesh_module
from valheim_asset_tools.mesh import (
    Gap,
    MeshData,
    find_gaps,
    find_rings,
    length_profile,
    project,
    read_mesh,
    uv_along_gap,
)


def test_read_mesh(monkeypatch: pytest.MonkeyPatch) -> None:
    """MeshHandler output becomes numpy arrays."""

    class FakeHandler:
        def __init__(self, _mesh: object) -> None:
            self.m_Vertices = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
            self.m_UV0 = [(0, 0), (1, 0), (0, 1)]

        def process(self) -> None:
            pass

        def get_triangles(self) -> list[list[tuple[int, ...]]]:
            return [[(0, 1, 2)], []]

    monkeypatch.setattr(mesh_module, "MeshHandler", FakeHandler)
    data = read_mesh(SimpleNamespace(m_Name="tri", m_IsReadable=True))
    assert data.vertices.shape == (3, 3)
    assert data.uvs is not None
    assert data.uvs.shape == (3, 2)
    assert data.triangle_count == 1
    assert data.readable
    assert data.all_triangles.tolist() == [[0, 1, 2]]


def test_read_mesh_without_uvs(monkeypatch: pytest.MonkeyPatch) -> None:
    """A mesh without UVs or vertices still decodes."""

    class EmptyHandler:
        def __init__(self, _mesh: object) -> None:
            self.m_Vertices = None
            self.m_UV0 = None

        def process(self) -> None:
            pass

        def get_triangles(self) -> list[list[tuple[int, ...]]]:
            return [[]]

    monkeypatch.setattr(mesh_module, "MeshHandler", EmptyHandler)
    data = read_mesh(SimpleNamespace(m_Name="empty", m_IsReadable=False))
    assert data.uvs is None
    assert data.vertices.shape == (0, 3)
    assert data.all_triangles.shape == (0, 3)


def test_find_rings_and_gaps() -> None:
    """Close positions form one ring; gaps shorter than the minimum are dropped."""
    rings = find_rings(np.array([0.0, 0.001, 0.5, 1.0, 0.999]))
    assert np.allclose(rings, [0.0005, 0.5, 0.9995])
    assert find_rings(np.array([])) == []
    gaps = find_gaps([0.0, 0.03, 1.0], min_length=0.05)
    assert gaps == [Gap(0.03, 1.0)]
    assert gaps[0].length == pytest.approx(0.97)


def test_project() -> None:
    """Positions are measured along the (normalised) axis from the origin."""
    assert np.allclose(project(np.array([[2.0, 5, 0]]), (1, 0, 0), (2, 0, 0)), [1.0])


def test_length_profile_of_trimmed_beam() -> None:
    """A box with trims near both ends has one long plain gap between them, and slices see the UVs."""
    beam = box_mesh("beam", rings=(-0.9, 0.9))
    profile = length_profile(beam.vertices, (0, 0, 0), (1, 0, 0), uvs=beam.uvs, bins=4)
    assert profile.length == pytest.approx(2.0)
    assert len(profile.rings) == 4
    gap = profile.largest_gap()
    assert gap is not None
    assert (gap.start, gap.end) == pytest.approx((-0.9, 0.9))
    assert [s.vertex_count for s in profile.slices] == [8, 0, 0, 8]
    first = profile.slices[0]
    assert first.extent_a == pytest.approx(0.2)
    assert first.u_range == pytest.approx((0.0, 0.05))
    assert profile.slices[1].u_range is None


def test_length_profile_edge_cases() -> None:
    """No vertices gives an empty profile; all vertices in one plane gives one slice and no gaps."""
    empty = length_profile(np.zeros((0, 3)), (0, 0, 0), (1, 0, 0))
    assert empty.rings == []
    assert empty.largest_gap() is None
    flat = length_profile(np.array([[0.0, 0, 0], [0.0, 1, 0]]), (0, 0, 0), (1, 0, 0))
    assert len(flat.slices) == 1
    assert flat.slices[0].vertex_count == 2
    assert flat.gaps == []


def test_uv_along_gap() -> None:
    """Edges spanning the gap show how fast the texture runs along the length; none gives None."""
    beam = box_mesh("beam", length=2.0)
    positions = project(beam.vertices, (0, 0, 0), (1, 0, 0))
    assert beam.uvs is not None
    rate = uv_along_gap(positions, beam.uvs, beam.all_triangles, Gap(-1.0, 1.0))
    assert rate is not None
    assert rate[0] == pytest.approx(0.5)
    assert rate[1] == pytest.approx(0.0, abs=0.2)
    assert uv_along_gap(positions, beam.uvs, beam.all_triangles, Gap(5.0, 6.0)) is None


def test_mesh_data_without_triangles() -> None:
    """An empty mesh reports no triangles."""
    data = MeshData("none", np.zeros((0, 3)), [np.zeros((0, 3), dtype=int)])
    assert data.triangle_count == 0
    assert data.all_triangles.shape == (0, 3)
