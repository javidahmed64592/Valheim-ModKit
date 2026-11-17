"""Small stand-ins for UnityPy objects, so the tools can be tested without the game's files."""

import itertools
from types import SimpleNamespace
from typing import Any

import numpy as np
from PIL import Image

from valheim_assettools.manifest import Manifest, parse_manifest
from valheim_assettools.mesh import MeshData
from valheim_assettools.paths import GamePaths

_ids = itertools.count(1)


def vec(x: float, y: float, z: float, w: float | None = None) -> SimpleNamespace:
    """A Unity vector or quaternion."""
    return SimpleNamespace(x=x, y=y, z=z) if w is None else SimpleNamespace(x=x, y=y, z=z, w=w)


class FakeReader:
    """Stands in for UnityPy's ObjectReader."""

    def __init__(
        self,
        type_name: str,
        obj: Any = None,  # noqa: ANN401
        *,
        typetree: dict[str, Any] | Exception | None = None,
        name: str | None = None,
        assets_file: Any = None,  # noqa: ANN401
    ) -> None:
        """Create a reader for an object of a Unity type."""
        self.type = SimpleNamespace(name=type_name)
        self.obj = obj if obj is not None else SimpleNamespace()
        self.path_id = next(_ids)
        self.typetree: dict[str, Any] | Exception = typetree if typetree is not None else {}
        self.name = name
        self.assets_file = assets_file
        if hasattr(self.obj, "__dict__"):
            self.obj.object_reader = self

    def read(self, check_read: bool = True) -> Any:  # noqa: ANN401, FBT001, FBT002
        """Return the parsed object."""
        return self.obj

    def parse_as_object(self) -> Any:  # noqa: ANN401
        """Return the parsed object (what UnityPy's PPtr.read calls)."""
        return self.obj

    def read_typetree(self) -> dict[str, Any]:
        """Return the typetree dict."""
        if isinstance(self.typetree, Exception):
            raise self.typetree
        return self.typetree

    def peek_name(self) -> str | None:
        """Return the object's name, if it has one."""
        if self.name is not None:
            return self.name
        return getattr(self.obj, "m_Name", None)


class FakePointer:
    """Stands in for a UnityPy PPtr."""

    def __init__(self, target: FakeReader | None, file_id: int = 0, error: Exception | None = None) -> None:
        """Point at a reader (None is a null pointer)."""
        self.target = target
        self.m_FileID = file_id
        self.m_PathID = target.path_id if target is not None else (99 if error else 0)
        self.error = error

    def deref(self) -> FakeReader:
        """Return the reader pointed at."""
        if self.error:
            raise self.error
        assert self.target is not None
        return self.target

    def read(self) -> Any:  # noqa: ANN401
        """Return the parsed object pointed at."""
        return self.deref().read()


def null() -> FakePointer:
    """A null pointer."""
    return FakePointer(None)


def script(class_name: str, namespace: str = "") -> FakePointer:
    """A pointer to a MonoScript."""
    return FakePointer(FakeReader("MonoScript", SimpleNamespace(m_ClassName=class_name, m_Namespace=namespace)))


def mono_behaviour(class_name: str, typetree: dict[str, Any] | None = None, owner: str = "") -> FakeReader:
    """A MonoBehaviour component with a script class and fields."""
    game_object = FakeReader("GameObject", SimpleNamespace(m_Name=owner)) if owner else None
    obj = SimpleNamespace(m_Script=script(class_name), m_GameObject=FakePointer(game_object))
    return FakeReader("MonoBehaviour", obj, typetree=typetree, name="")


def texture(name: str = "tex", size: int = 4) -> FakeReader:
    """A Texture2D whose image is a small gradient."""
    pixels = np.zeros((size, size, 3), dtype=np.uint8)
    pixels[..., 0] = np.linspace(0, 255, size, dtype=np.uint8)
    image = Image.fromarray(pixels)
    return FakeReader("Texture2D", SimpleNamespace(m_Name=name, m_Width=size, m_Height=size, image=image))


def material(name: str = "wood_mat", main: FakeReader | None = None, *, shader: str = "Custom/Piece") -> FakeReader:
    """A Material with an optional main texture."""
    shader_reader = FakeReader("Shader", SimpleNamespace(m_Name="", m_ParsedForm=SimpleNamespace(m_Name=shader)))
    envs = [
        ("_MainTex", SimpleNamespace(m_Texture=FakePointer(main), m_Scale=vec(1, 1, 0), m_Offset=vec(0, 0, 0))),
        ("_BumpMap", SimpleNamespace(m_Texture=null(), m_Scale=vec(1, 1, 0), m_Offset=vec(0, 0, 0))),
    ]
    obj = SimpleNamespace(
        m_Name=name,
        m_Shader=FakePointer(shader_reader),
        m_SavedProperties=SimpleNamespace(m_TexEnvs=envs),
    )
    return FakeReader("Material", obj)


def mesh(name: str, vertex_count: int = 8, *, readable: bool = True) -> FakeReader:
    """A Mesh header (geometry comes from `box_mesh` via a patched `read_mesh`)."""
    obj = SimpleNamespace(
        m_Name=name,
        m_VertexData=SimpleNamespace(m_VertexCount=vertex_count),
        m_SubMeshes=[object()],
        m_IsReadable=readable,
        m_LocalAABB=SimpleNamespace(m_Center=vec(0, 0, 0), m_Extent=vec(0.5, 0.1, 0.1)),
    )
    return FakeReader("Mesh", obj)


class Node:
    """Builds a fake GameObject + Transform with components and children."""

    def __init__(
        self,
        name: str,
        *,
        position: tuple[float, float, float] = (0, 0, 0),
        rotation: tuple[float, float, float, float] = (0, 0, 0, 1),
        scale: tuple[float, float, float] = (1, 1, 1),
        active: bool = True,
        tag: int = 0,
        layer: int = 10,
    ) -> None:
        """Create a node."""
        self.game_object = SimpleNamespace(m_Name=name, m_IsActive=active, m_Tag=tag, m_Layer=layer, m_Component=[])
        self.transform = SimpleNamespace(
            m_LocalPosition=vec(*position),
            m_LocalRotation=vec(*rotation),
            m_LocalScale=vec(*scale),
            m_Children=[],
        )
        self.go_reader = FakeReader("GameObject", self.game_object)
        self.transform_reader = FakeReader("Transform", self.transform)
        self.transform.m_GameObject = FakePointer(self.go_reader)
        self.game_object.m_Transform = FakePointer(self.transform_reader)
        self.add(self.transform_reader)

    def add(self, component: FakeReader) -> FakeReader:
        """Attach a component and point it back at this GameObject."""
        if hasattr(component.obj, "__dict__") and component.type.name != "MonoBehaviour":
            component.obj.m_GameObject = FakePointer(self.go_reader)
        self.game_object.m_Component.append(SimpleNamespace(component=FakePointer(component)))
        return component

    def child(self, node: "Node") -> "Node":
        """Add a child node."""
        self.transform.m_Children.append(FakePointer(node.transform_reader))
        return node

    def mesh(self, mesh_reader: FakeReader, *materials: FakeReader) -> FakeReader:
        """Add a MeshFilter and MeshRenderer; returns the renderer."""
        self.add(FakeReader("MeshFilter", SimpleNamespace(m_Mesh=FakePointer(mesh_reader))))
        renderer = FakeReader(
            "MeshRenderer",
            SimpleNamespace(m_Enabled=True, m_Materials=[FakePointer(m) for m in materials]),
        )
        return self.add(renderer)


def box_mesh(name: str, length: float = 2.0, size: float = 0.2, *, rings: tuple[float, ...] = ()) -> MeshData:
    """A box along X (centred on the origin) with optional extra vertex rings, like a beam with trims."""
    half = size / 2
    positions = sorted({-length / 2, length / 2, *rings})
    corners = [(-half, -half), (-half, half), (half, half), (half, -half)]
    vertices = np.array([(x, y, z) for x in positions for y, z in corners], dtype=float)
    uvs = np.array([((x + length / 2) / length, i / 4) for x in positions for i in range(4)], dtype=float)
    triangles = []
    for ring in range(len(positions) - 1):
        a, b = ring * 4, (ring + 1) * 4
        for side in range(4):
            i, j = a + side, a + (side + 1) % 4
            k, m = b + (side + 1) % 4, b + side
            triangles += [(i, j, k), (i, k, m)]
    return MeshData(name, vertices, [np.array(triangles, dtype=int)], uvs, readable=True)


SNAP_TAG = 20000
TAG_NAMES = {0: "Untagged", SNAP_TAG: "snappoint", 20004: "leaky"}
LAYER_NAMES = {0: "Default", 10: "piece"}


def beam_prefab(*, scaled: bool = False, with_lods: bool = True) -> tuple[Node, dict[str, MeshData]]:
    """A fake 2 m beam: two snap points, a mesh (two LODs), a collider, a hidden snow cap and a Piece.

    Returns:
        The root node and the mesh data keyed by mesh name (for patching `read_mesh`).
    """
    wood_texture = texture("wood_d")
    wood = material("wood_mat", wood_texture)
    root = Node("test_beam", position=(0, 1, 0))
    item_drop = mono_behaviour("ItemDrop", owner="Wood")
    piece = mono_behaviour(
        "Piece",
        {
            "m_Name": "",
            "m_name": "$piece_test",
            "m_category": 2,
            "m_resources": [{"m_resItem": {"m_FileID": 0, "m_PathID": item_drop.path_id}, "m_amount": 2}],
        },
    )
    piece.assets_file = SimpleNamespace(objects={item_drop.path_id: item_drop})
    root.add(piece)
    root.add(mono_behaviour("WearNTear", {"m_health": 400.0}))

    root.child(Node("$hud_snappoint_end 1", position=(1, 0, 0), tag=SNAP_TAG, active=False))
    root.child(Node("$hud_snappoint_end 2", position=(-1, 0, 0), tag=SNAP_TAG, active=False))

    collider = root.child(Node("collider", rotation=(0, 0, 0.7071068, 0.7071068), scale=(0.2, 2, 0.2), tag=20004))
    collider.add(
        FakeReader("BoxCollider", SimpleNamespace(m_Center=vec(0, 0, 0), m_Size=vec(1, 1, 1), m_IsTrigger=False))
    )

    new = root.child(Node("New", scale=(0.5, 1, 1) if scaled else (1, 1, 1)))
    high = new.child(Node("high"))
    high_renderer = high.mesh(mesh("beam_high", 24), wood)
    low = new.child(Node("low"))
    low_renderer = low.mesh(mesh("beam_low", 8), wood)

    snow = root.child(Node("beam_snow", active=False))
    snow.mesh(mesh("snow"), material("snow_mat"))

    if with_lods:
        lods = [
            SimpleNamespace(screenRelativeHeight=0.3, renderers=[SimpleNamespace(renderer=FakePointer(high_renderer))]),
            SimpleNamespace(screenRelativeHeight=0.1, renderers=[SimpleNamespace(renderer=FakePointer(low_renderer))]),
        ]
        root.add(FakeReader("LODGroup", SimpleNamespace(m_LODs=lods)))

    meshes = {
        "beam_high": box_mesh("beam_high", rings=(-0.9, 0.9)),
        "beam_low": box_mesh("beam_low"),
        "snow": box_mesh("snow", size=0.05),
    }
    return root, meshes


MANIFEST_TEXT = """﻿SoftRef manifest - Text\r
version: 2\r
bundles directory: ./Bundles\r
bundle dependencies:\r
- bundle: c4210710\r
  dependencies: \r
  - 86c3d76e\r
  - 6a33a62\r
- bundle: 6a33a62\r
  dependencies: \r
asset locations:\r
- asset ID: aaa\r
  bundle: c4210710\r
  path in bundle: Assets/GameElements/Pieces/test_beam.prefab\r
- asset ID: bbb\r
  bundle: c4210710\r
  path in bundle: Assets/world/Props/test_beam.prefab\r
- asset ID: ccc\r
  bundle: 6a33a62\r
  path in bundle: Assets/GameElements/Pieces/icons/test_beam.png\r
- asset ID: ddd\r
  bundle: c4210710\r
  path in bundle: Assets/GameElements/Pieces/woodiron_pole.prefab\r
"""


class FakeGame:
    """Stands in for `Game`, serving fake prefabs by name."""

    def __init__(self, paths: GamePaths, prefabs: dict[str, Node]) -> None:
        """Create a fake game with prefab roots keyed by asset name."""
        self.paths = paths
        self.manifest = Manifest(*parse_manifest(MANIFEST_TEXT))
        self.prefabs = prefabs
        self.tag_names = TAG_NAMES
        self.layer_names = LAYER_NAMES
        self.loaded: list[str] = []
        self.environment = SimpleNamespace(objects=[])

    def find_asset(self, location: Any) -> FakeReader:  # noqa: ANN401
        """Return the root GameObject reader of a prefab."""
        if location.name not in self.prefabs:
            raise KeyError(location.path)
        return self.prefabs[location.name].go_reader

    def load(self, bundle: str) -> Any:  # noqa: ANN401
        """Record a bundle load."""
        self.loaded.append(bundle)
        return self.environment
