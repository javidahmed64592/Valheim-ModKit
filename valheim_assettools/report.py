"""Format prefabs, profiles and surveys as plain text or JSON-friendly data."""

from dataclasses import asdict
from typing import Any

import numpy as np

from valheim_assettools.analysis import CutPlan, NodeProfile, PrefabProfile, SurveyRow
from valheim_assettools.geometry import fmt_vec
from valheim_assettools.prefab import Component, Prefab, PrefabNode

BAR_WIDTH = 30
UNIT_SCALE = (1.0, 1.0, 1.0)
IDENTITY_ROTATION = (0.0, 0.0, 0.0, 1.0)
HIDDEN_DETAIL_KEYS = {"lod_renderer_ids", "fields"}


def _is_close(values: tuple[float, ...], expected: tuple[float, ...]) -> bool:
    return bool(np.allclose(values, expected, atol=1e-4)) or bool(
        np.allclose(values, [-v for v in expected], atol=1e-4)
    )


def describe_component(component: Component) -> str:
    """One line describing a component, e.g. `MeshFilter default: 704 verts, readable`."""
    details = component.details
    kind = component.kind
    if "mesh" in details and "vertices" in details:
        readable = "readable" if details["readable"] else "NOT readable"
        size = fmt_vec(details["bounds_size"])
        counts = f"{details['vertices']} verts, {details['submeshes']} submesh"
        return f"{kind} '{details['mesh']}': {counts}, {readable}, size {size}"
    if "materials" in details:
        state = "" if details.get("enabled", True) else " (disabled)"
        return f"{kind}{state}: {', '.join(details['materials']) or '-'}"
    if kind == "BoxCollider":
        trigger = " trigger" if details.get("trigger") else ""
        return f"BoxCollider{trigger}: center {fmt_vec(details['center'])} size {fmt_vec(details['size'])}"
    if kind == "LODGroup":
        heights = details.get("lod_heights", [])
        return f"LODGroup: {len(heights)} LODs at screen heights {heights}"
    extra = {k: v for k, v in details.items() if k not in HIDDEN_DETAIL_KEYS}
    return f"{kind} {extra}" if extra else kind


def _node_line(node: PrefabNode, *, root_space: bool) -> str:
    flags = []
    if not node.active:
        flags.append("inactive")
    elif not node.visible:
        flags.append("hidden by parent")
    if node.tag != "Untagged":
        flags.append(f"tag {node.tag}")
    head = node.name + (f"  [{', '.join(flags)}]" if flags else "")
    parts = []
    if root_space:
        parts.append(f"at {fmt_vec(node.root_position)}")
    if not root_space or node.path == "":
        parts.append(f"pos {fmt_vec(node.position)}")
    if not _is_close(node.rotation, IDENTITY_ROTATION):
        parts.append(f"rot {fmt_vec(node.rotation)}")
    if not _is_close(node.scale, UNIT_SCALE):
        parts.append(f"scale {fmt_vec(node.scale)}")
    return f"{head}  " + "  ".join(parts)


def format_prefab(prefab: Prefab, *, root_space: bool = False, fields: bool = False) -> str:
    """Draw a prefab's hierarchy as a tree with each node's transform and components.

    Args:
        prefab: The prefab.
        root_space: Show each node's position relative to the root instead of its parent.
        fields: Show every serialized field of scripts (needs the prefab read with fields).

    Returns:
        The text.
    """
    lines = [f"{prefab.name}  (layer {prefab.root.layer})"]
    for component in prefab.root.components:
        lines.append(f"  * {describe_component(component)}")
        if fields and "fields" in component.details:
            lines.extend(_format_fields(component.details["fields"], "      "))

    def walk(node: PrefabNode, prefix: str) -> None:
        for index, child in enumerate(node.children):
            last = index == len(node.children) - 1
            lines.append(f"{prefix}{'└─ ' if last else '├─ '}{_node_line(child, root_space=root_space)}")
            inner = prefix + ("   " if last else "│  ")
            for component in child.components:
                lines.append(f"{inner}  * {describe_component(component)}")
                if fields and "fields" in component.details:
                    lines.extend(_format_fields(component.details["fields"], inner + "      "))
            walk(child, inner)

    walk(prefab.root, "")
    snaps = prefab.snap_points()
    if snaps:
        lines.append("")
        lines.append("Snap points (root space): " + ", ".join(f"{s.name} {fmt_vec(s.root_position)}" for s in snaps))
    beam = prefab.beam_axis()
    if beam is not None:
        lines.append(f"Beam axis: {fmt_vec(beam[1])}, length {beam[2]:g} m, centre {fmt_vec(beam[0])}")
    return "\n".join(lines)


def _format_fields(fields: dict[str, Any], indent: str) -> list[str]:
    lines = []
    for key, value in fields.items():
        text = repr(value) if not isinstance(value, str) else value
        if len(text) > 160:  # noqa: PLR2004
            text = text[:157] + "..."
        lines.append(f"{indent}{key} = {text}")
    return lines


def _bar(value: float, maximum: float) -> str:
    if maximum <= 0:
        return ""
    return "#" * max(1 if value > 0 else 0, round(BAR_WIDTH * value / maximum))


def format_node_profile(entry: NodeProfile, title: str) -> list[str]:
    """Format one length profile: rings, plain gaps and a slice-by-slice table."""
    profile = entry.profile
    lines = [title]
    if not profile.rings:
        return [*lines, "  (no vertices)"]
    lines.append(
        f"  spans {profile.start:+.3f} .. {profile.end:+.3f} m ({profile.length:.3f} m), {len(profile.rings)} rings"
    )
    rings = ", ".join(f"{r:+.3f}" for r in profile.rings[:60])
    more = f" ... ({len(profile.rings) - 60} more)" if len(profile.rings) > 60 else ""  # noqa: PLR2004
    lines.append(f"  rings at: {rings}{more}")
    if profile.gaps:
        gaps = sorted(profile.gaps, key=lambda g: -g.length)
        lines.append(
            "  plain gaps (longest first): "
            + ", ".join(f"{g.start:+.3f}..{g.end:+.3f} ({g.length:.3f})" for g in gaps[:12])
        )
    else:
        lines.append("  plain gaps: none")
    if entry.uv_rate is not None:
        lines.append(f"  texture change across the longest gap: U {entry.uv_rate[0]:.3f}/m, V {entry.uv_rate[1]:.3f}/m")

    maximum = max((s.vertex_count for s in profile.slices), default=0)
    lines.append("  slice              verts                                  across(a x b)   U range        V range")
    for s in profile.slices:
        uv = ""
        if s.u_range is not None and s.v_range is not None:
            uv = f"  {s.u_range[0]:+.2f}..{s.u_range[1]:+.2f}  {s.v_range[0]:+.2f}..{s.v_range[1]:+.2f}"
        across = f"{s.extent_a:.3f} x {s.extent_b:.3f}" if s.vertex_count else ""
        bar = _bar(s.vertex_count, maximum)
        lines.append(f"  {s.start:+.3f}..{s.end:+.3f}  {s.vertex_count:5d} {bar:<{BAR_WIDTH}}  {across:<15}{uv}")
    return lines


def format_profile(result: PrefabProfile) -> str:
    """Format a prefab's length profiles: all meshes together, then each mesh node."""
    lines = [
        (
            f"{result.prefab.name}: profile along {fmt_vec(result.axis)} from {fmt_vec(result.origin)}"
            f" ({result.axis_source})"
        ),
        "Positions are metres from the centre along the axis. Rings are where vertices sit; plain gaps are spans",
        "with no vertices, where the mesh is a straight extrusion and can be shortened without changing any shape.",
        "",
    ]
    lines += format_node_profile(result.combined, "All drawn meshes:")
    for entry in result.nodes:
        node = entry.node
        if node is None:
            continue
        materials = ", ".join(m.name for m in node.materials)
        lines.append("")
        lines += format_node_profile(entry, f"{node.path} ({materials}):")
    return "\n".join(lines)


def format_survey(rows: list[SurveyRow]) -> str:
    """Format survey rows as a table."""
    header = (
        f"{'prefab':<34} {'kind':<11} {'len':>5} {'snaps':>5} {'nodes':>5} {'verts':>6} {'rings':>5} {'gap':>6} "
        f"{'read':>4} {'scaled':>6}  materials | cost"
    )
    lines = [header, "-" * len(header)]
    for row in rows:
        length = f"{row.length:.2f}" if row.length is not None else "-"
        lines.append(
            f"{row.name:<34} {row.kind:<11} {length:>5} {row.snap_points:>5} {row.mesh_nodes:>5} {row.vertices:>6} "
            f"{row.rings:>5} {row.largest_gap:>6.3f} {'yes' if row.readable else 'NO':>4} {row.scaled_nodes:>6}  "
            f"{', '.join(row.materials)} | {', '.join(row.resources)}"
        )
    lines += [
        "",
        "kind: scaled-cube = vanilla resizes a simple mesh by node scale (safe to scale);",
        "      plain = one plain span covers most of the length (shorten that span);",
        "      detailed = detail spread along the length (crop or rebuild instead).",
        "gap: the longest plain span in metres. read: whether the mesh is readable at runtime.",
    ]
    return "\n".join(lines)


def survey_json(rows: list[SurveyRow]) -> list[dict[str, Any]]:
    """Survey rows as JSON-friendly dicts."""
    return [asdict(row) for row in rows]


def prefab_json(prefab: Prefab) -> dict[str, Any]:
    """A prefab hierarchy as JSON-friendly data."""

    def node_data(node: PrefabNode) -> dict[str, Any]:
        return {
            "name": node.name,
            "path": node.path,
            "active": node.active,
            "visible": node.visible,
            "tag": node.tag,
            "layer": node.layer,
            "position": list(node.position),
            "rotation": list(node.rotation),
            "scale": list(node.scale),
            "root_position": [round(float(v), 6) for v in node.root_position],
            "components": [{"kind": c.kind, **c.details} for c in node.components],
            "materials": [{"name": m.name, "shader": m.shader, "textures": m.textures} for m in node.materials],
            "children": [node_data(child) for child in node.children],
        }

    return node_data(prefab.root)


def format_cut(plan: CutPlan, *, candidates: int = 5) -> str:
    """Describe a cut plan: the slab removed, how well the seam matches on each LOD, and alternatives."""
    cut = plan.cut
    new_length = plan.length * plan.factor
    if plan.keep is not None:
        title = f"{plan.prefab.name} x{plan.factor:g}: {plan.length:g} m -> {new_length:g} m along {fmt_vec(plan.axis)}"
        kept = f"keep {plan.keep.start:+.4f} .. {plan.keep.end:+.4f} ({plan.keep.length:.3f} m) at real size"
        return f"{title}\n  {kept}; the rest is scaled to {cut.scale * 100:.1f}% of its length (no seam)"
    lods = ", ".join(f"LOD{level} {mismatch * 1000:.1f} mm" for level, mismatch in plan.lod_mismatch.items())
    lines = [
        f"{plan.prefab.name} x{plan.factor:g}: {plan.length:g} m -> {new_length:g} m along {fmt_vec(plan.axis)}",
        (
            f"  remove {cut.start:+.4f} .. {cut.end:+.4f} ({cut.length:.3f} m),"
            f" seam mismatch {cut.mismatch * 1000:.1f} mm, continuity {cut.continuity * 1000:.1f} mm"
        ),
        f"  seam mismatch per LOD: {lods}",
        f"  seam in the shortened piece at {fmt_vec(plan.seam)} (root space)",
    ]
    if cut.mirrored:
        lines.append("  mirror cut: the seam joins halves of the pattern as a reflection (no whole-repeat cut fits)")
    if cut.length == 0:
        lines.append(f"  no slab removed: the whole piece is scaled evenly to {cut.scale * 100:.0f}% of its length")
    elif cut.scale != 1.0:
        lines.append(f"  slab shorter than the length to remove: the rest is squashed by {(1 - cut.scale) * 100:.1f}%")
    others = [c for c in plan.candidates if c != cut][:candidates]
    if others:
        lines.append(
            "  other cuts with this slab: " + ", ".join(f"{c.start:+.3f} ({c.quality * 1000:.1f} mm)" for c in others)
        )
    return "\n".join(lines)


def cut_json(plan: CutPlan) -> dict[str, Any]:
    """A cut plan as JSON-friendly data (positions along the snap axis from the beam's centre)."""
    return {
        "prefab": plan.prefab.name,
        "factor": plan.factor,
        "length": plan.length,
        "axis": [round(float(v), 6) for v in plan.axis],
        "cut_start": round(plan.cut.start, 5),
        "cut_end": round(plan.cut.end, 5),
        "mismatch": round(plan.cut.mismatch, 6),
        "continuity": round(plan.cut.continuity, 6),
        "scale": round(plan.cut.scale, 6),
        "lod_mismatch": {str(k): round(v, 6) for k, v in plan.lod_mismatch.items()},
        "keep": None if plan.keep is None else [round(plan.keep.start, 5), round(plan.keep.end, 5)],
    }
