"""Read a prefab's GameObject hierarchy: transforms, meshes, materials, colliders, LODs and scripts."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from valheim_assettools.geometry import Quat, Vec3, trs_matrix
from valheim_assettools.unity import component_fields, component_kind, object_name

SNAPPOINT_TAG = "snappoint"
BUILTIN_TAGS = {
    0: "Untagged",
    1: "Respawn",
    2: "Finish",
    3: "EditorOnly",
    5: "MainCamera",
    6: "Player",
    7: "GameController",
}
RENDERER_KINDS = {"MeshRenderer", "SkinnedMeshRenderer"}


@dataclass
class MaterialInfo:
    """A material and its textures."""

    name: str
    shader: str
    textures: dict[str, str] = field(default_factory=dict)
    main_texture: Any = field(default=None, repr=False)


@dataclass
class Component:
    """One component on a GameObject."""

    kind: str
    path_id: int
    details: dict[str, Any] = field(default_factory=dict)
    reader: Any = field(default=None, repr=False)


@dataclass
class PrefabNode:
    """One GameObject in a prefab, with its transform relative to its parent and to the prefab root."""

    name: str
    path: str
    active: bool
    visible: bool
    tag: str
    layer: str
    position: Vec3
    rotation: Quat
    scale: Vec3
    matrix: np.ndarray = field(repr=False)
    components: list[Component] = field(default_factory=list)
    children: list["PrefabNode"] = field(default_factory=list)
    mesh: Any = field(default=None, repr=False)
    materials: list[MaterialInfo] = field(default_factory=list)

    def walk(self) -> Iterator["PrefabNode"]:
        """Yield this node and every node below it, depth first."""
        yield self
        for child in self.children:
            yield from child.walk()

    def component(self, kind: str) -> Component | None:
        """Return the first component of this kind, if any."""
        return next((c for c in self.components if c.kind == kind), None)

    @property
    def root_position(self) -> np.ndarray:
        """The node's position in the prefab root's space."""
        return self.matrix[:3, 3].copy()

    @property
    def renderer(self) -> Component | None:
        """The node's mesh renderer, if it has one."""
        return next((c for c in self.components if c.kind in RENDERER_KINDS), None)


@dataclass
class Prefab:
    """A prefab's hierarchy."""

    name: str
    root: PrefabNode

    def nodes(self) -> Iterator[PrefabNode]:
        """Yield every node, depth first."""
        return self.root.walk()

    def find(self, path: str) -> PrefabNode:
        """Return the node at a path like `New/high`."""
        for node in self.nodes():
            if node.path == path:
                return node
        msg = f"{self.name} has no node '{path}'."
        raise KeyError(msg)

    def snap_points(self) -> list[PrefabNode]:
        """The snap point nodes (tag `snappoint`), in hierarchy order."""
        return [node for node in self.nodes() if node.tag == SNAPPOINT_TAG]

    def components(self, kind: str) -> list[tuple[PrefabNode, Component]]:
        """Every component of a kind, with the node it's on."""
        return [(node, c) for node in self.nodes() for c in node.components if c.kind == kind]

    def lod_renderer_ids(self) -> list[set[int]]:
        """The renderer component ids in each LOD level, from every LODGroup (merged by level)."""
        levels: list[set[int]] = []
        for _node, lod_group in self.components("LODGroup"):
            for index, ids in enumerate(lod_group.details.get("lod_renderer_ids", [])):
                while len(levels) <= index:
                    levels.append(set())
                levels[index].update(ids)
        return levels

    def mesh_nodes(self, *, lod: int | None = 0, include_hidden: bool = False) -> list[PrefabNode]:
        """Nodes that draw a mesh.

        Args:
            lod: Keep only renderers in this LOD level (and renderers in no LOD group). None keeps all.
            include_hidden: Also keep nodes that are inactive or under an inactive parent.

        Returns:
            The nodes, in hierarchy order.
        """
        levels = self.lod_renderer_ids()
        other_levels: set[int] = set()
        if lod is not None:
            for index, ids in enumerate(levels):
                if index != lod:
                    other_levels |= ids
            if lod < len(levels):
                other_levels -= levels[lod]

        nodes = []
        for node in self.nodes():
            renderer = node.renderer
            if node.mesh is None or renderer is None:
                continue
            if not include_hidden and not node.visible:
                continue
            if renderer.path_id in other_levels:
                continue
            nodes.append(node)
        return nodes

    def beam_axis(self, along: int | None = None) -> tuple[np.ndarray, np.ndarray, float] | None:
        """The beam's axis from its snap points: (centre, unit direction, length).

        With two snap points it's the line between them (from the first to the second). With more (the
        log beam has a top and bottom snap point at each end) it's the root axis along which the snap
        points spread furthest, through the middle of their bounding box, like HalfBeam's factory.

        Args:
            along: Use this root axis (0 = x, 1 = y, 2 = z) through the snap points' bounding box instead,
                for pieces whose snap points spread equally in several directions (the grausten medium cubes).

        Returns:
            None with fewer than two snap points, or when they all sit in one place.
        """
        snaps = self.snap_points()
        if len(snaps) < 2:  # noqa: PLR2004
            return None
        if len(snaps) == 2 and along is None:  # noqa: PLR2004
            a, b = snaps[0].root_position, snaps[1].root_position
            length = float(np.linalg.norm(b - a))
            return None if length == 0 else ((a + b) / 2, (b - a) / length, length)
        points = np.array([s.root_position for s in snaps])
        low, high = points.min(axis=0), points.max(axis=0)
        index = int(np.argmax(high - low)) if along is None else along
        length = float(high[index] - low[index])
        if length == 0:
            return None
        direction = np.zeros(3)
        direction[index] = 1.0
        return (low + high) / 2, direction, length


def _vec(value: Any) -> Vec3:  # noqa: ANN401
    return (float(value.x), float(value.y), float(value.z))


def _quat(value: Any) -> Quat:  # noqa: ANN401
    return (float(value.x), float(value.y), float(value.z), float(value.w))


def _mesh_summary(mesh: Any) -> dict[str, Any]:  # noqa: ANN401
    aabb = mesh.m_LocalAABB
    return {
        "mesh": mesh.m_Name,
        "vertices": int(mesh.m_VertexData.m_VertexCount) if mesh.m_VertexData else 0,
        "submeshes": len(mesh.m_SubMeshes or []),
        "readable": bool(mesh.m_IsReadable),
        "bounds_center": _vec(aabb.m_Center),
        "bounds_size": tuple(2 * v for v in _vec(aabb.m_Extent)),
    }


def _material(pointer: Any) -> MaterialInfo:  # noqa: ANN401
    if not pointer.m_PathID:
        return MaterialInfo("<none>", "")
    try:
        material = pointer.read()
    except (FileNotFoundError, KeyError, ValueError) as error:
        return MaterialInfo(f"<unresolved: {error}>", "")
    try:
        shader_reader = material.m_Shader.deref()
        shader = object_name(shader_reader)
        parsed = getattr(shader_reader.read(), "m_ParsedForm", None)
        shader = getattr(parsed, "m_Name", "") or shader
    except (FileNotFoundError, KeyError, ValueError, AttributeError):
        shader = ""
    info = MaterialInfo(material.m_Name, shader)
    for slot, env in material.m_SavedProperties.m_TexEnvs:
        if not env.m_Texture.m_PathID:
            continue
        try:
            texture = env.m_Texture.read()
        except (FileNotFoundError, KeyError, ValueError) as error:
            info.textures[slot] = f"<unresolved: {error}>"
            continue
        scale, offset = _vec_2(env.m_Scale), _vec_2(env.m_Offset)
        extra = "" if scale == (1.0, 1.0) and offset == (0.0, 0.0) else f" scale={scale} offset={offset}"
        info.textures[slot] = (
            f"{texture.m_Name} {getattr(texture, 'm_Width', '?')}x{getattr(texture, 'm_Height', '?')}{extra}"
        )
        if slot == "_MainTex":
            info.main_texture = texture
    return info


def _vec_2(value: Any) -> tuple[float, float]:  # noqa: ANN401
    return (round(float(value.x), 4), round(float(value.y), 4))


def read_component(reader: Any, node: PrefabNode, *, fields: bool) -> Component:  # noqa: ANN401
    """Read one component, filling in the details shown by `prefab` and storing meshes/materials on the node.

    Args:
        reader: The component's object reader.
        node: The node the component is on (its mesh and materials are set here).
        fields: Also read every serialized field of scripts (slower; resolves pointers).

    Returns:
        The component.
    """
    kind = component_kind(reader)
    component = Component(kind, int(reader.path_id), reader=reader)
    details = component.details
    raw = reader.type.name

    if raw == "MeshFilter":
        mesh_pointer = reader.read().m_Mesh
        if mesh_pointer.m_PathID:
            node.mesh = mesh_pointer.read()
            details.update(_mesh_summary(node.mesh))
    elif raw in RENDERER_KINDS:
        renderer = reader.read()
        details["enabled"] = bool(renderer.m_Enabled)
        node.materials = [_material(m) for m in renderer.m_Materials]
        details["materials"] = [m.name for m in node.materials]
        if raw == "SkinnedMeshRenderer" and renderer.m_Mesh.m_PathID:
            node.mesh = renderer.m_Mesh.read()
            details.update(_mesh_summary(node.mesh))
    elif raw == "BoxCollider":
        collider = reader.read()
        details.update(center=_vec(collider.m_Center), size=_vec(collider.m_Size), trigger=bool(collider.m_IsTrigger))
    elif raw == "MeshCollider":
        collider = reader.read()
        details.update(convex=bool(collider.m_Convex), trigger=bool(collider.m_IsTrigger))
        if collider.m_Mesh.m_PathID:
            details["mesh"] = collider.m_Mesh.read().m_Name
    elif raw in ("CapsuleCollider", "SphereCollider"):
        details.update({k: v for k, v in component_fields(reader, resolve=False).items() if k.startswith("m_")})
    elif raw == "LODGroup":
        lod_group = reader.read()
        details["lod_renderer_ids"] = [[int(r.renderer.m_PathID) for r in lod.renderers] for lod in lod_group.m_LODs]
        details["lod_heights"] = [round(float(lod.screenRelativeHeight), 4) for lod in lod_group.m_LODs]
    elif raw == "RectTransform":
        rect = reader.read()
        details.update(
            anchor_min=_vec2(rect.m_AnchorMin),
            anchor_max=_vec2(rect.m_AnchorMax),
            anchored_position=_vec2(rect.m_AnchoredPosition),
            size_delta=_vec2(rect.m_SizeDelta),
            pivot=_vec2(rect.m_Pivot),
        )
    elif raw == "MonoBehaviour" and fields:
        details["fields"] = component_fields(reader)
    return component


def _read_node(
    transform: Any,  # noqa: ANN401
    parent_matrix: np.ndarray,
    parent_path: str,
    *,
    parent_visible: bool,
    tag_names: dict[int, str],
    layer_names: dict[int, str],
    is_root: bool,
    fields: bool,
) -> PrefabNode:
    game_object = transform.m_GameObject.read()
    position, rotation, scale = (
        _vec(transform.m_LocalPosition),
        _quat(transform.m_LocalRotation),
        _vec(transform.m_LocalScale),
    )
    matrix = parent_matrix if is_root else parent_matrix @ trs_matrix(position, rotation, scale)
    path = "" if is_root else (f"{parent_path}/{game_object.m_Name}" if parent_path else game_object.m_Name)
    active = bool(game_object.m_IsActive)
    node = PrefabNode(
        name=game_object.m_Name,
        path=path,
        active=active,
        visible=active and parent_visible,
        tag=tag_names.get(game_object.m_Tag, str(game_object.m_Tag)),
        layer=layer_names.get(game_object.m_Layer, str(game_object.m_Layer)),
        position=position,
        rotation=rotation,
        scale=scale,
        matrix=matrix,
    )
    for entry in game_object.m_Component:
        pointer = entry.component
        # A plain Transform is already shown as the node's position; a UI RectTransform also has anchors.
        if pointer.m_PathID == transform.object_reader.path_id and transform.object_reader.type.name != "RectTransform":
            continue
        node.components.append(read_component(pointer.deref(), node, fields=fields))
    node.children = [
        _read_node(
            child.read(),
            matrix,
            path,
            parent_visible=node.visible,
            tag_names=tag_names,
            layer_names=layer_names,
            is_root=False,
            fields=fields,
        )
        for child in transform.m_Children
    ]
    return node


def _root_transform(game_object: Any) -> Any:  # noqa: ANN401
    """The GameObject's Transform, or its RectTransform for UI prefabs (UnityPy only looks for a Transform)."""
    if game_object.m_Transform is not None:
        return game_object.m_Transform
    for entry in game_object.m_Component:
        if entry.component.deref().type.name == "RectTransform":
            return entry.component
    msg = f"{game_object.m_Name} has no Transform or RectTransform"
    raise ValueError(msg)


def _vec2(value: Any) -> tuple[float, float]:  # noqa: ANN401
    return (round(float(value.x), 3), round(float(value.y), 3))


def read_prefab(
    game_object_reader: Any,  # noqa: ANN401
    tag_names: dict[int, str] | None = None,
    layer_names: dict[int, str] | None = None,
    *,
    fields: bool = False,
) -> Prefab:
    """Read a prefab from its root GameObject.

    The root's own transform is ignored (it's replaced when the piece is placed), so every node's matrix is
    relative to the root, matching `localPosition` of the root's children in game code.

    Args:
        game_object_reader: The root GameObject's object reader.
        tag_names: Tag numbers to names (see `Game.tag_names`). Defaults to Unity's built-in tags.
        layer_names: Layer numbers to names (see `Game.layer_names`).
        fields: Also read every serialized field of scripts.

    Returns:
        The prefab hierarchy.
    """
    game_object = game_object_reader.read()
    root = _read_node(
        _root_transform(game_object).read(),
        np.eye(4),
        "",
        parent_visible=True,
        tag_names=tag_names or BUILTIN_TAGS,
        layer_names=layer_names or {},
        is_root=True,
        fields=fields,
    )
    return Prefab(game_object.m_Name, root)
