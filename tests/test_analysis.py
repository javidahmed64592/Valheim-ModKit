"""Tests for profiles, surveys, render input and script scans."""

from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest
from fakes import LAYER_NAMES, TAG_NAMES, FakeReader, Node, beam_prefab, box_mesh, mono_behaviour

from valheim_asset_tools.analysis import (
    classify,
    iter_script_components,
    piece_summary,
    placed_meshes,
    profile_axis,
    profile_prefab,
    render_meshes,
    ring_markers,
    snap_markers,
    survey_prefab,
)
from valheim_asset_tools.mesh import MeshData, length_profile
from valheim_asset_tools.prefab import Prefab, read_prefab

PatchMeshes = Callable[[dict[str, MeshData]], None]


@pytest.fixture
def beam(patch_meshes: PatchMeshes) -> Prefab:
    """The fake beam with its mesh geometry patched in."""
    root, meshes = beam_prefab()
    patch_meshes(meshes)
    return read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES)


def test_placed_meshes(beam: Prefab) -> None:
    """Drawn meshes are moved into root space and know whether their node is scaled."""
    placed = placed_meshes(beam)
    assert [p.node.path for p in placed] == ["New/high"]
    assert placed[0].vertices.shape == (16, 3)
    assert not placed[0].scaled


def test_profile_axis_fallbacks(beam: Prefab) -> None:
    """Without two snap points the longest side of the bounds is used."""
    origin, axis, source = profile_axis(beam, np.zeros((0, 3)))
    assert source.startswith("snap points")
    no_snaps = read_prefab(Node("x").go_reader)
    origin, axis, source = profile_axis(no_snaps, np.array([[0.0, 0, 0], [1, 3, 0]]))
    assert np.allclose(axis, (0, 1, 0))
    assert np.allclose(origin, (0.5, 1.5, 0))
    assert source == "longest bounds axis (y)"
    _, _, source = profile_axis(no_snaps, np.zeros((0, 3)))
    assert source == "no geometry"


def test_profile_prefab(beam: Prefab) -> None:
    """The combined profile and each node's profile find the plain span between the trims."""
    result = profile_prefab(beam, bins=4)
    gap = result.combined.profile.largest_gap()
    assert gap is not None
    assert gap.length == pytest.approx(1.8)
    assert result.combined.uv_rate is None
    assert len(result.nodes) == 1
    assert result.nodes[0].uv_rate is not None


def test_classify(beam: Prefab, patch_meshes: PatchMeshes) -> None:
    """Scaled simple meshes, plain extrusions and detailed meshes are told apart."""
    placed = placed_meshes(beam)
    profile = length_profile(placed[0].vertices, (0, 0, 0), (1, 0, 0))
    assert classify(profile, placed) == "plain"
    assert classify(profile, []) == "no-mesh"

    detailed = box_mesh("d", rings=tuple(np.linspace(-0.8, 0.8, 9)))
    assert classify(length_profile(detailed.vertices, (0, 0, 0), (1, 0, 0)), placed) == "detailed"

    root, meshes = beam_prefab(scaled=True)
    meshes["beam_high"] = box_mesh("beam_high")
    patch_meshes(meshes)
    scaled = placed_meshes(read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES))
    assert scaled[0].scaled
    assert classify(length_profile(scaled[0].vertices, (0, 0, 0), (1, 0, 0)), scaled) == "scaled-cube"


def test_piece_summary_and_survey(beam: Prefab) -> None:
    """The survey row reads the Piece's name, cost and the mesh statistics."""
    assert piece_summary(beam) == ("$piece_test", 2, ["Wood x2"])
    assert piece_summary(read_prefab(Node("x").go_reader)) == ("", None, [])
    row = survey_prefab(beam, "c4210710")
    assert row.name == "test_beam"
    assert row.length == 2
    assert row.snap_points == 2
    assert row.mesh_nodes == 1
    assert row.materials == ["wood_mat"]
    assert row.kind == "plain"
    assert row.largest_gap == pytest.approx(1.8)


def test_survey_without_geometry() -> None:
    """A prefab with nothing drawn still gets a row."""
    row = survey_prefab(read_prefab(Node("empty").go_reader), "b")
    assert row.kind == "no-mesh"
    assert row.length is None
    assert row.largest_gap == 0.0


def test_render_meshes_and_markers(beam: Prefab) -> None:
    """Textures are decoded once and can be turned off; markers come from snaps and gaps."""
    placed = placed_meshes(beam, lod=None)
    meshes = render_meshes(placed)
    assert meshes[0].texture is not None
    assert meshes[0].texture is meshes[1].texture
    assert render_meshes(placed, textures=False)[0].texture is None

    assert [m.label for m in snap_markers(beam)] == ["end 1", "end 2"]
    profile = profile_prefab(beam, min_gap=0.5)
    assert [m.label for m in ring_markers(profile)] == ["-0.900", "+0.900"]
    assert len(ring_markers(profile, gaps_only=False)) == 4


def test_iter_script_components() -> None:
    """Only MonoBehaviours whose script matches are returned; broken ones are skipped."""
    piece = mono_behaviour("Piece")
    other = mono_behaviour("ItemDrop")
    shared = FakeReader("MonoBehaviour", SimpleNamespace(m_Script=piece.obj.m_Script))
    shared.assets_file = piece.assets_file

    class Unreadable(FakeReader):
        def read(self, check_read: bool = True) -> object:  # noqa: FBT001, FBT002
            raise ValueError

    unresolved = FakeReader("MonoBehaviour", SimpleNamespace(m_Script=SimpleNamespace(m_FileID=1, m_PathID=5)))
    unresolved.obj.m_Script.read = lambda: (_ for _ in ()).throw(FileNotFoundError())
    environment = SimpleNamespace(
        objects=[FakeReader("Transform"), piece, other, shared, Unreadable("MonoBehaviour"), unresolved]
    )
    assert list(iter_script_components(environment, "piece")) == [piece, shared]
