"""Tests for reading prefab hierarchies."""

from types import SimpleNamespace

import numpy as np
import pytest
from fakes import LAYER_NAMES, TAG_NAMES, FakePointer, FakeReader, Node, beam_prefab, material, mesh, null, vec

from valheim_assettools.prefab import Prefab, read_component, read_prefab


@pytest.fixture
def prefab() -> Prefab:
    """The fake beam, read with script fields."""
    root, _ = beam_prefab()
    return read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES, fields=True)


def test_hierarchy_and_transforms(prefab: Prefab) -> None:
    """Paths, tags, layers and root-space positions are read; the root's own position is ignored."""
    assert prefab.name == "test_beam"
    assert [n.path for n in prefab.nodes()][:3] == ["", "$hud_snappoint_end 1", "$hud_snappoint_end 2"]
    high = prefab.find("New/high")
    assert high.layer == "piece"
    assert np.allclose(high.root_position, (0, 0, 0))
    assert prefab.root.position == (0.0, 1.0, 0.0)
    assert prefab.find("collider").tag == "leaky"
    with pytest.raises(KeyError, match="no node 'nope'"):
        prefab.find("nope")


def test_snap_points_and_beam_axis(prefab: Prefab) -> None:
    """The two snap points define the beam axis even though they're inactive."""
    assert [s.name for s in prefab.snap_points()] == ["$hud_snappoint_end 1", "$hud_snappoint_end 2"]
    beam = prefab.beam_axis()
    assert beam is not None
    centre, direction, length = beam
    assert np.allclose(centre, 0)
    assert np.allclose(direction, (-1, 0, 0))
    assert length == 2


def test_beam_axis_needs_two_distinct_snaps() -> None:
    """Pieces with fewer than two separate snap points have no beam axis."""
    root = Node("odd")
    assert read_prefab(root.go_reader).beam_axis() is None
    root.child(Node("a", tag=20000))
    root.child(Node("b", tag=20000))
    assert read_prefab(root.go_reader, TAG_NAMES).beam_axis() is None
    root.child(Node("c", tag=20000))
    assert read_prefab(root.go_reader, TAG_NAMES).beam_axis() is None


def test_beam_axis_from_four_snaps() -> None:
    """With top and bottom snap points at each end, the axis runs along the widest spread."""
    root = Node("log_beam")
    for name, x, y in (("top 1", 1, 0.25), ("top 2", -1, 0.25), ("bottom 1", 1, -0.25), ("bottom 2", -1, -0.25)):
        root.child(Node(name, position=(x, y, 0), tag=20000))
    beam = read_prefab(root.go_reader, TAG_NAMES).beam_axis()
    assert beam is not None
    centre, direction, length = beam
    assert np.allclose(centre, 0)
    assert np.allclose(direction, (1, 0, 0))
    assert length == 2
    # An explicit axis wins, also for two snap points.
    across = read_prefab(root.go_reader, TAG_NAMES).beam_axis(along=1)
    assert across is not None
    assert np.allclose(across[1], (0, 1, 0))
    assert across[2] == pytest.approx(0.5)


def test_components(prefab: Prefab) -> None:
    """Scripts resolve to class names, meshes and materials are summarised, fields are read."""
    kinds = [c.kind for c in prefab.root.components]
    assert kinds == ["Piece", "WearNTear", "LODGroup"]
    piece = prefab.root.component("Piece")
    assert piece is not None
    assert piece.details["fields"]["m_name"] == "$piece_test"
    assert piece.details["fields"]["m_resources"][0]["m_resItem"] == "ItemDrop:Wood"
    assert "m_Name" not in piece.details["fields"]
    assert prefab.root.component("Rigidbody") is None

    high = prefab.find("New/high")
    filter_details = high.components[0].details
    assert filter_details["mesh"] == "beam_high"
    assert filter_details["vertices"] == 24
    assert filter_details["readable"]
    assert filter_details["bounds_size"] == (1.0, 0.2, 0.2)
    assert high.renderer is not None
    assert high.renderer.details == {"enabled": True, "materials": ["wood_mat"]}
    assert high.materials[0].shader == "Custom/Piece"
    assert high.materials[0].textures == {"_MainTex": "wood_d 4x4"}

    box = prefab.find("collider").components[0]
    assert box.details == {"center": (0.0, 0.0, 0.0), "size": (1.0, 1.0, 1.0), "trigger": False}

    lod = prefab.root.component("LODGroup")
    assert lod is not None
    assert lod.details["lod_heights"] == [0.3, 0.1]


def test_mesh_nodes_by_lod_and_visibility(prefab: Prefab) -> None:
    """LOD 0 keeps the high mesh; hidden snow only appears when asked for; None keeps every LOD."""
    assert [n.path for n in prefab.mesh_nodes()] == ["New/high"]
    assert [n.path for n in prefab.mesh_nodes(lod=1)] == ["New/low"]
    assert [n.path for n in prefab.mesh_nodes(lod=None)] == ["New/high", "New/low"]
    assert [n.path for n in prefab.mesh_nodes(include_hidden=True)] == ["New/high", "beam_snow"]
    assert prefab.mesh_nodes(lod=5) == []


def test_visibility_follows_parents() -> None:
    """A node under an inactive parent is hidden even if it's active itself."""
    root = Node("root")
    worn = root.child(Node("Worn", active=False))
    worn.child(Node("high"))
    prefab = read_prefab(root.go_reader)
    high = prefab.find("Worn/high")
    assert high.active
    assert not high.visible
    assert prefab.root.tag == "Untagged"


def test_other_component_kinds() -> None:
    """Mesh colliders, capsules, skinned meshes, unresolved materials and missing meshes are handled."""
    node_builder = Node("thing")
    prefab = read_prefab(node_builder.go_reader)
    node = prefab.root

    collider = FakeReader(
        "MeshCollider",
        SimpleNamespace(m_Convex=True, m_IsTrigger=False, m_Mesh=FakePointer(mesh("col"))),
    )
    assert read_component(collider, node, fields=False).details == {"convex": True, "trigger": False, "mesh": "col"}

    capsule = FakeReader("CapsuleCollider", typetree={"m_Radius": 0.5, "m_Height": 2.0, "other": 1})
    assert read_component(capsule, node, fields=False).details == {"m_Radius": 0.5, "m_Height": 2.0}

    skinned = FakeReader(
        "SkinnedMeshRenderer",
        SimpleNamespace(
            m_Enabled=False,
            m_Mesh=FakePointer(mesh("body", 10)),
            m_Materials=[null(), FakePointer(None, error=FileNotFoundError("gone")), FakePointer(material("m"))],
        ),
    )
    details = read_component(skinned, node, fields=False).details
    assert details["enabled"] is False
    assert details["mesh"] == "body"
    assert details["materials"][0] == "<none>"
    assert details["materials"][1].startswith("<unresolved")
    assert node.mesh is not None

    empty_filter = FakeReader("MeshFilter", SimpleNamespace(m_Mesh=null()))
    assert read_component(empty_filter, node, fields=False).details == {}

    unknown = FakeReader("Rigidbody", SimpleNamespace())
    assert read_component(unknown, node, fields=False).kind == "Rigidbody"


def test_material_texture_edge_cases() -> None:
    """Unresolvable textures and shaders are reported; tiled textures show their scale."""
    tiled_env = SimpleNamespace(
        m_Texture=FakePointer(FakeReader("Texture2D", SimpleNamespace(m_Name="t", m_Width=8, m_Height=8))),
        m_Scale=vec(2, 1, 0),
        m_Offset=vec(0, 0, 0),
    )
    missing_env = SimpleNamespace(
        m_Texture=FakePointer(None, error=KeyError("x")), m_Scale=vec(1, 1, 0), m_Offset=vec(0, 0, 0)
    )
    broken = FakeReader(
        "Material",
        SimpleNamespace(
            m_Name="odd",
            m_Shader=FakePointer(None, error=FileNotFoundError("no shader")),
            m_SavedProperties=SimpleNamespace(m_TexEnvs=[("_DetailTex", tiled_env), ("_MainTex", missing_env)]),
        ),
    )
    node = read_prefab(Node("n").go_reader).root
    renderer = FakeReader("MeshRenderer", SimpleNamespace(m_Enabled=True, m_Materials=[FakePointer(broken)]))
    read_component(renderer, node, fields=False)
    info = node.materials[0]
    assert info.shader == ""
    assert info.textures["_DetailTex"] == "t 8x8 scale=(2.0, 1.0) offset=(0.0, 0.0)"
    assert info.textures["_MainTex"].startswith("<unresolved")
    assert info.main_texture is None


def _ui_node(name: str) -> Node:
    """A node whose transform is a UI RectTransform, which UnityPy's m_Transform doesn't find."""
    node = Node(name)
    node.transform_reader.type.name = "RectTransform"
    node.transform.m_AnchorMin = vec(0, 1, 0)
    node.transform.m_AnchorMax = vec(1, 1, 0)
    node.transform.m_AnchoredPosition = vec(0, -39, 0)
    node.transform.m_SizeDelta = vec(-36, 32, 0)
    node.transform.m_Pivot = vec(0.5, 0.5, 0)
    node.game_object.m_Transform = None
    return node


def test_ui_prefab_with_rect_transforms() -> None:
    """UI prefabs are read through their RectTransforms, which are listed with their anchors and size."""
    root = _ui_node("BuildUIV2")
    root.child(_ui_node("TabContainer"))
    prefab = read_prefab(root.go_reader)
    tabs = prefab.find("TabContainer")
    assert [c.kind for c in tabs.components] == ["RectTransform"]
    assert tabs.components[0].details == {
        "anchor_min": (0.0, 1.0),
        "anchor_max": (1.0, 1.0),
        "anchored_position": (0.0, -39.0),
        "size_delta": (-36.0, 32.0),
        "pivot": (0.5, 0.5),
    }


def test_prefab_without_transform() -> None:
    """A GameObject with no transform at all can't be read as a prefab."""
    node = Node("broken")
    node.game_object.m_Transform = None
    node.game_object.m_Component = []
    with pytest.raises(ValueError, match="no Transform or RectTransform"):
        read_prefab(node.go_reader)
