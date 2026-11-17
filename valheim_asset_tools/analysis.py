"""High-level operations behind the command line: prefab summaries, length profiles and surveys."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from valheim_asset_tools.geometry import transform_points
from valheim_asset_tools.mesh import LengthProfile, MeshData, length_profile, project, read_mesh, uv_along_gap
from valheim_asset_tools.prefab import Prefab, PrefabNode
from valheim_asset_tools.render import Marker, RenderMesh, texture_array
from valheim_asset_tools.unity import plain_value

PLAIN_FRACTION = 0.8
SIMPLE_RING_COUNT = 4
UNIT_SCALE_TOLERANCE = 1e-3


@dataclass
class PlacedMesh:
    """A mesh node with its geometry in root space."""

    node: PrefabNode
    mesh: MeshData
    vertices: np.ndarray

    @property
    def scaled(self) -> bool:
        """Whether the node or a parent carries a non-unit scale, like vanilla's resized cube beams."""
        axis_lengths = np.linalg.norm(self.node.matrix[:3, :3], axis=0)
        return bool(np.any(np.abs(axis_lengths - 1.0) > UNIT_SCALE_TOLERANCE))


def placed_meshes(prefab: Prefab, *, lod: int | None = 0, include_hidden: bool = False) -> list[PlacedMesh]:
    """Read every drawn mesh of a prefab and move its vertices into root space."""
    placed = []
    for node in prefab.mesh_nodes(lod=lod, include_hidden=include_hidden):
        mesh = read_mesh(node.mesh)
        placed.append(PlacedMesh(node, mesh, transform_points(node.matrix, mesh.vertices)))
    return placed


def profile_axis(prefab: Prefab, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, str]:
    """Choose the axis to profile along: between the two snap points, else the longest bounding-box side.

    Returns:
        (origin, direction, description of where the axis came from).
    """
    beam = prefab.beam_axis()
    if beam is not None:
        centre, direction, length = beam
        return centre, direction, f"snap points ({length:g} m apart)"
    if len(points) == 0:
        return np.zeros(3), np.array([1.0, 0.0, 0.0]), "no geometry"
    low, high = points.min(axis=0), points.max(axis=0)
    index = int(np.argmax(high - low))
    direction = np.zeros(3)
    direction[index] = 1.0
    return (low + high) / 2, direction, f"longest bounds axis ({'xyz'[index]})"


@dataclass
class NodeProfile:
    """The length profile of one mesh node, or of all of them together (node None)."""

    node: PrefabNode | None
    profile: LengthProfile
    uv_rate: tuple[float, float] | None


@dataclass
class PrefabProfile:
    """Length profiles of a prefab's meshes along its beam axis."""

    prefab: Prefab
    origin: np.ndarray
    axis: np.ndarray
    axis_source: str
    combined: NodeProfile
    nodes: list[NodeProfile] = field(default_factory=list)


def profile_prefab(
    prefab: Prefab,
    *,
    lod: int | None = 0,
    include_hidden: bool = False,
    bins: int = 20,
    min_gap: float = 0.05,
) -> PrefabProfile:
    """Profile how a prefab's mesh detail is spread along its beam axis.

    Args:
        prefab: The prefab.
        lod: The LOD level to use (None for every renderer).
        include_hidden: Include inactive nodes (snow caps, worn/broken variants).
        bins: Slices per profile.
        min_gap: The shortest plain span to report.

    Returns:
        A profile for all meshes together and for each mesh node.
    """
    meshes = placed_meshes(prefab, lod=lod, include_hidden=include_hidden)
    all_points = np.vstack([m.vertices for m in meshes]) if meshes else np.zeros((0, 3))
    origin, axis, source = profile_axis(prefab, all_points)

    def node_profile(placed: PlacedMesh | None) -> NodeProfile:
        if placed is None:
            vertices, uvs = all_points, None
        else:
            vertices, uvs = placed.vertices, placed.mesh.uvs
        profile = length_profile(vertices, origin, axis, uvs=uvs, bins=bins, min_gap=min_gap)
        rate = None
        gap = profile.largest_gap()
        if placed is not None and gap is not None and uvs is not None:
            rate = uv_along_gap(project(vertices, origin, axis), uvs, placed.mesh.all_triangles, gap)
        return NodeProfile(placed.node if placed else None, profile, rate)

    return PrefabProfile(
        prefab,
        origin,
        axis,
        source,
        node_profile(None),
        [node_profile(m) for m in meshes],
    )


def classify(profile: LengthProfile, meshes: list[PlacedMesh]) -> str:
    """Suggest how a beam could be shortened, from its length profile.

    Returns:
        `scaled-cube` when vanilla already resizes a simple mesh with the node scale (scaling is safe),
        `plain` when one plain span covers most of the length (shorten that span),
        `detailed` when detail is spread along the length (needs cropping or rebuilding), or `no-mesh`.
    """
    if not meshes or profile.length == 0:
        return "no-mesh"
    if len(profile.rings) <= SIMPLE_RING_COUNT and all(m.scaled for m in meshes):
        return "scaled-cube"
    gap = profile.largest_gap()
    if gap is not None and gap.length >= PLAIN_FRACTION * profile.length:
        return "plain"
    return "detailed"


@dataclass
class SurveyRow:
    """One prefab's summary in a survey."""

    name: str
    bundle: str
    piece_name: str
    category: Any
    resources: list[str]
    snap_points: int
    length: float | None
    mesh_nodes: int
    vertices: int
    readable: bool
    scaled_nodes: int
    materials: list[str]
    rings: int
    largest_gap: float
    kind: str


def piece_summary(prefab: Prefab) -> tuple[str, Any, list[str]]:
    """Return the Piece's name token, category and resources (e.g. `Wood x2`), if it has a Piece."""
    pieces = prefab.components("Piece")
    if not pieces:
        return "", None, []
    reader = pieces[0][1].reader
    tree = reader.read_typetree()
    resources = []
    for requirement in tree.get("m_resources", []):
        item = plain_value(requirement.get("m_resItem"), reader.assets_file) or "?"
        resources.append(f"{str(item).split(':', 1)[-1]} x{requirement.get('m_amount')}")
    return str(tree.get("m_name", "")), tree.get("m_category"), resources


def survey_prefab(prefab: Prefab, bundle: str) -> SurveyRow:
    """Summarise a prefab for the survey table."""
    meshes = placed_meshes(prefab)
    all_points = np.vstack([m.vertices for m in meshes]) if meshes else np.zeros((0, 3))
    origin, axis, _ = profile_axis(prefab, all_points)
    profile = length_profile(all_points, origin, axis)
    piece_name, category, resources = piece_summary(prefab)
    beam = prefab.beam_axis()
    gap = profile.largest_gap()
    return SurveyRow(
        name=prefab.name,
        bundle=bundle,
        piece_name=piece_name,
        category=category,
        resources=resources,
        snap_points=len(prefab.snap_points()),
        length=beam[2] if beam else None,
        mesh_nodes=len(meshes),
        vertices=sum(len(m.mesh.vertices) for m in meshes),
        readable=all(m.mesh.readable for m in meshes),
        scaled_nodes=sum(m.scaled for m in meshes),
        materials=sorted({mat.name for m in meshes for mat in m.node.materials}),
        rings=len(profile.rings),
        largest_gap=gap.length if gap else 0.0,
        kind=classify(profile, meshes),
    )


def render_meshes(meshes: list[PlacedMesh], *, textures: bool = True) -> list[RenderMesh]:
    """Turn placed meshes into render input, decoding each node's main texture once."""
    cache: dict[int, np.ndarray | None] = {}
    result = []
    for placed in meshes:
        texture = None
        material = placed.node.materials[0] if placed.node.materials else None
        if textures and material is not None and material.main_texture is not None:
            key = id(material.main_texture)
            if key not in cache:
                cache[key] = texture_array(material.main_texture)
            texture = cache[key]
        result.append(RenderMesh(placed.vertices, placed.mesh.all_triangles, placed.mesh.uvs, texture))
    return result


def snap_markers(prefab: Prefab) -> list[Marker]:
    """Markers for each snap point, labelled by the end of the name (e.g. `end 1`)."""
    return [Marker(node.root_position, node.name.removeprefix("$hud_snappoint_")) for node in prefab.snap_points()]


def ring_markers(profile: PrefabProfile, *, gaps_only: bool = True) -> list[Marker]:
    """Plane markers at ring positions (or only at the edges of plain gaps) along the beam axis."""
    positions: list[float]
    if gaps_only:
        positions = sorted({p for gap in profile.combined.profile.gaps for p in (gap.start, gap.end)})
    else:
        positions = profile.combined.profile.rings
    return [
        Marker(profile.origin + profile.axis * position, f"{position:+.3f}", (80, 200, 255), profile.axis)
        for position in positions
    ]


def iter_script_components(environment: Any, class_name: str) -> Iterator[Any]:  # noqa: ANN401
    """Yield every MonoBehaviour in the loaded (non-dependency) bundles whose script class matches.

    Script pointers are resolved once per script, so scanning tens of thousands of components is quick.
    """
    wanted = class_name.lower()
    matches: dict[tuple[int, int, int], bool] = {}
    for obj in environment.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            script = obj.read(check_read=False).m_Script
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        key = (id(obj.assets_file), script.m_FileID, script.m_PathID)
        if key not in matches:
            try:
                resolved = script.read()
                matches[key] = str(resolved.m_ClassName).lower() == wanted
            except (FileNotFoundError, ValueError, KeyError, AttributeError):
                matches[key] = False
        if matches[key]:
            yield obj
