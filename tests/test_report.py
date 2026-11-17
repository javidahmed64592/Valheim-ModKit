"""Tests for the text and JSON reports."""

from collections.abc import Callable

import pytest
from fakes import LAYER_NAMES, TAG_NAMES, FakeReader, Node, beam_prefab

from valheim_asset_tools.analysis import profile_prefab, survey_prefab
from valheim_asset_tools.mesh import MeshData
from valheim_asset_tools.prefab import Component, Prefab, read_prefab
from valheim_asset_tools.report import (
    describe_component,
    format_prefab,
    format_profile,
    format_survey,
    prefab_json,
    survey_json,
)


@pytest.fixture
def beam(patch_meshes: Callable[[dict[str, MeshData]], None]) -> Prefab:
    """The fake beam read with script fields."""
    root, meshes = beam_prefab()
    patch_meshes(meshes)
    return read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES, fields=True)


def test_describe_component() -> None:
    """Each component kind gets a short readable line."""
    mesh = Component(
        "MeshFilter", 1, {"mesh": "m", "vertices": 8, "submeshes": 1, "readable": False, "bounds_size": (1, 2, 3)}
    )
    assert describe_component(mesh) == "MeshFilter 'm': 8 verts, 1 submesh, NOT readable, size (1, 2, 3)"
    assert (
        describe_component(Component("MeshRenderer", 1, {"enabled": False, "materials": []}))
        == "MeshRenderer (disabled): -"
    )
    box = Component("BoxCollider", 1, {"center": (0, 0, 0), "size": (1, 1, 1), "trigger": True})
    assert describe_component(box) == "BoxCollider trigger: center (0, 0, 0) size (1, 1, 1)"
    assert describe_component(Component("MeshCollider", 1, {"convex": True})) == "MeshCollider {'convex': True}"
    assert describe_component(Component("Piece", 1, {"fields": {"a": 1}})) == "Piece"


def test_format_prefab(beam: Prefab) -> None:
    """The tree shows flags, transforms, components, snap points and the beam axis."""
    text = format_prefab(beam)
    assert text.startswith("test_beam  (layer piece)\n  * Piece")
    assert "├─ $hud_snappoint_end 1  [inactive, tag snappoint]  pos (1, 0, 0)" in text
    assert "rot (0, 0, 0.707, 0.707)  scale (0.2, 2, 0.2)" in text
    assert "beam_snow  [inactive]" in text
    assert "LODGroup: 2 LODs at screen heights [0.3, 0.1]" in text
    assert "Beam axis: (-1, 0, 0), length 2 m" in text
    assert "m_name = $piece_test" not in text

    detailed = format_prefab(beam, root_space=True, fields=True)
    assert "m_name = $piece_test" in detailed
    assert "at (1, 0, 0)" in detailed


def test_format_prefab_hidden_child_and_long_fields() -> None:
    """Nodes under inactive parents are flagged and long field values are cut."""
    root = Node("root")
    worn = root.child(Node("Worn", active=False))
    worn.child(Node("high")).add(FakeReader("Rigidbody"))
    prefab = read_prefab(root.go_reader)
    prefab.root.components.append(Component("Piece", 1, {"fields": {"long": "x" * 300}}))
    text = format_prefab(prefab, fields=True)
    assert "high  [hidden by parent]" in text
    assert "long = " + "x" * 157 + "..." in text
    assert "Snap points" not in text


def test_format_profile(beam: Prefab) -> None:
    """The profile shows rings, gaps, the texture rate and the slice table for each node."""
    text = format_profile(profile_prefab(beam, bins=4))
    assert "profile along (-1, 0, 0)" in text
    assert "4 rings" in text
    assert "plain gaps (longest first): -0.900..+0.900 (1.800)" in text
    assert "texture change across the longest gap" in text
    assert "New/high (wood_mat):" in text


def test_format_profile_without_geometry_or_gaps() -> None:
    """Empty prefabs and meshes without gaps are reported plainly."""
    text = format_profile(profile_prefab(read_prefab(Node("empty").go_reader)))
    assert "(no vertices)" in text


def test_format_profile_long_ring_list(patch_meshes: Callable[[dict[str, MeshData]], None]) -> None:
    """More than 60 rings are cut short, and no gaps reads 'none'."""
    from fakes import box_mesh  # noqa: PLC0415

    root, meshes = beam_prefab()
    meshes["beam_high"] = box_mesh("beam_high", rings=tuple(i / 40 - 0.99 for i in range(80)))
    patch_meshes(meshes)
    text = format_profile(profile_prefab(read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES), min_gap=0.5))
    assert "more)" in text
    assert "plain gaps: none" in text


def test_survey_formats(beam: Prefab) -> None:
    """Survey rows render as a table and as JSON."""
    rows = [survey_prefab(beam, "c4210710"), survey_prefab(read_prefab(Node("empty").go_reader), "b")]
    text = format_survey(rows)
    assert "test_beam" in text
    assert "plain" in text
    assert "Wood x2" in text
    assert survey_json(rows)[0]["piece_name"] == "$piece_test"


def test_prefab_json(beam: Prefab) -> None:
    """The JSON tree has transforms, components and materials."""
    data = prefab_json(beam)
    assert data["name"] == "test_beam"
    new = next(c for c in data["children"] if c["name"] == "New")
    high = new["children"][0]
    assert high["components"][0]["kind"] == "MeshFilter"
    assert high["materials"][0]["name"] == "wood_mat"
    assert high["root_position"] == [0.0, 0.0, 0.0]
