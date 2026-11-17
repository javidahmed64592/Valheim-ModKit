"""High-level operations behind the command line: prefab summaries, length profiles and surveys."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from valheim_assettools.cut import (
    DEFAULT_MARGIN,
    DEFAULT_STEP,
    Cut,
    Geometry,
    KeepSpan,
    choose_cut,
    combined,
    cross_section,
    find_cuts,
    keep_positions,
    keep_scale,
    keep_span,
    plan_removal,
    recentre_offset,
    section_mismatch,
    shorten,
)
from valheim_assettools.geometry import transform_points
from valheim_assettools.mesh import LengthProfile, MeshData, length_profile, project, read_mesh, uv_along_gap
from valheim_assettools.prefab import Prefab, PrefabNode
from valheim_assettools.render import Marker, RenderMesh, texture_array
from valheim_assettools.unity import plain_value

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


@dataclass
class CutPlan:
    """A shortened version of a beam: the chosen cut, the alternatives and the resulting meshes."""

    prefab: Prefab
    factor: float
    origin: np.ndarray
    axis: np.ndarray
    length: float
    cut: Cut
    candidates: list[Cut]
    lod_mismatch: dict[int, float]
    original: list[PlacedMesh]
    shortened: list[Geometry]
    keep: KeepSpan | None = None

    @property
    def seam(self) -> np.ndarray:
        """Where the seam (or, for a kept span, its start) ends up in the shortened piece (root space)."""
        if self.keep is not None:
            start = keep_positions(np.array([self.keep.start]), self.length, self.factor, self.keep)[0]
            return self.factor * self.origin + self.axis * start
        offset = recentre_offset(self.origin, self.axis, self.length, self.factor)
        return self.origin + self.axis * self.cut.start + offset

    @property
    def seam_end(self) -> np.ndarray:
        """For a kept span, where its end ends up; otherwise the same as `seam`."""
        if self.keep is None:
            return self.seam
        return self.seam + self.axis * self.keep.length


def plan_keep(prefab: Prefab, factor: float, span: KeepSpan, along: int | None = None) -> CutPlan:
    """Shorten a beam by scaling everything outside `span`, which keeps its real size (no seam).

    Raises:
        ValueError: If the prefab has no beam axis or the span doesn't fit in the new length.
    """
    beam = prefab.beam_axis(along)
    if beam is None:
        msg = f"{prefab.name} needs snap points along a beam to be shortened."
        raise ValueError(msg)
    origin, axis, length = beam
    scale = keep_scale(length, factor, span)
    original = placed_meshes(prefab)
    shortened = keep_span([_geometry(m) for m in original], origin, axis, length=length, factor=factor, span=span)
    cut = Cut(span.start, span.end, 0.0, scale=scale)
    return CutPlan(prefab, factor, origin, axis, length, cut, [], {}, original, shortened, keep=span)


def _geometry(placed: PlacedMesh) -> Geometry:
    return Geometry(placed.vertices, placed.mesh.triangles, placed.mesh.uvs)


def plan_cut(
    prefab: Prefab,
    factor: float,
    *,
    start: float | None = None,
    slab: float | None = None,
    along: int | None = None,
    step: float = DEFAULT_STEP,
    margin: float = DEFAULT_MARGIN,
) -> CutPlan:
    """Find (or apply a given) cut that shortens a beam to `factor` of its length, keeping its pattern.

    Args:
        prefab: A beam or pole with two snap points.
        factor: The new length as a fraction of the old, e.g. 0.5.
        start: Use this slab start instead of searching (positions along the snap axis from the centre).
        slab: Remove a slab of this length instead of the exact length, squashing the rest to fit (e.g. a
            whole number of pattern repeats). It must not be longer than the length to remove. 0 removes
            nothing and scales the whole piece evenly, for pieces whose shape or texture can't be cut cleanly.
        along: Use this root axis (0 = x, 1 = y, 2 = z) as the beam axis (see `Prefab.beam_axis`).
        step: Search step in metres.
        margin: How far from the ends the slab must stay.

    Returns:
        The plan, with the seam mismatch of the chosen cut checked on every LOD level.

    Raises:
        ValueError: If the prefab isn't a two-snap-point piece or no cut fits.
    """
    beam = prefab.beam_axis(along)
    if beam is None:
        msg = f"{prefab.name} needs snap points along a beam to be shortened."
        raise ValueError(msg)
    origin, axis, length = beam
    removal = length * (1.0 - factor)
    original = placed_meshes(prefab)
    scoring = combined([_geometry(m) for m in original])
    positions = project(scoring.vertices, origin, axis)
    extent = (float(positions.min()), float(positions.max())) if len(positions) else (-length / 2, length / 2)

    if slab is not None and not 0 <= slab <= removal:
        msg = f"--slab must be between 0 and the length to remove ({removal:.3f} m)."
        raise ValueError(msg)
    if slab is None:
        cut, candidates = plan_removal(scoring, origin, axis, length, removal, extent=extent, step=step, margin=margin)
    elif slab == 0:
        cut, candidates = Cut(0.0, 0.0, 0.0), []
    else:
        candidates = find_cuts(scoring, origin, axis, slab, extent=extent, step=step, margin=margin)
        cut = choose_cut(candidates)
    width = removal if slab is None else slab
    if start is not None:
        sections = (cross_section(scoring, origin, axis, start), cross_section(scoring, origin, axis, start + width))
        cut = Cut(start, start + width, section_mismatch(*sections))
    if cut is not None and slab is not None:
        cut = Cut(cut.start, cut.end, cut.mismatch, cut.continuity, (length - removal) / (length - slab), cut.reflected)
    if cut is None:
        msg = f"No room to remove {removal:.3f} m from {prefab.name} ({length:g} m)."
        raise ValueError(msg)

    lod_mismatch = {}
    for level in range(max(1, len(prefab.lod_renderer_ids()))):
        level_geometry = combined([_geometry(m) for m in placed_meshes(prefab, lod=level)])
        lod_mismatch[level] = section_mismatch(
            cross_section(level_geometry, origin, axis, cut.start),
            cross_section(level_geometry, origin, axis, cut.end),
        )

    shortened = shorten([_geometry(m) for m in original], origin, axis, length=length, factor=factor, cut=cut)
    return CutPlan(prefab, factor, origin, axis, length, cut, candidates, lod_mismatch, original, shortened)
