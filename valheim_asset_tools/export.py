"""Export a prefab's meshes as an OBJ (with MTL and PNG textures) for Blender or other 3D tools."""

import re
from pathlib import Path

from valheim_asset_tools.analysis import PlacedMesh

SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_name(name: str) -> str:
    """Make a name safe for file names and OBJ/MTL identifiers."""
    return SAFE_NAME.sub("_", name).strip("_") or "unnamed"


def obj_text(meshes: list[PlacedMesh], mtl_name: str) -> str:
    """Build OBJ text for meshes already in root space.

    Unity is left-handed and OBJ is right-handed, so X is negated and triangle winding reversed. This
    matches what Blender and UnityPy's own exporter expect.

    Args:
        meshes: The meshes to write, one OBJ group per node.
        mtl_name: The MTL file name to reference.

    Returns:
        The OBJ file contents.
    """
    lines = [f"mtllib {mtl_name}"]
    offset = 1
    for placed in meshes:
        node, mesh = placed.node, placed.mesh
        lines.append(f"g {safe_name(node.path or node.name)}")
        lines.extend(f"v {-x:.6f} {y:.6f} {z:.6f}" for x, y, z in placed.vertices)
        has_uvs = mesh.uvs is not None and len(mesh.uvs) == len(mesh.vertices)
        if has_uvs:
            lines.extend(f"vt {u:.6f} {v:.6f}" for u, v in mesh.uvs)  # type: ignore[union-attr]
        for index, triangles in enumerate(mesh.triangles):
            material = node.materials[index].name if index < len(node.materials) else "default"
            lines.append(f"usemtl {safe_name(material)}")
            for a, b, c in triangles + offset:
                if has_uvs:
                    lines.append(f"f {c}/{c} {b}/{b} {a}/{a}")
                else:
                    lines.append(f"f {c} {b} {a}")
        offset += len(mesh.vertices)
    return "\n".join(lines) + "\n"


def export_obj(meshes: list[PlacedMesh], out_dir: Path, name: str, *, textures: bool = True) -> list[Path]:
    """Write `<name>.obj`, `<name>.mtl` and (optionally) each material's main texture as PNG.

    Args:
        meshes: The meshes to write, in root space.
        out_dir: The folder to write into (created if needed).
        name: The base file name.
        textures: Also decode and write each material's `_MainTex`.

    Returns:
        The files written.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    base = safe_name(name)
    obj_path, mtl_path = out_dir / f"{base}.obj", out_dir / f"{base}.mtl"
    written = [obj_path, mtl_path]

    mtl_lines: list[str] = []
    seen: set[str] = set()
    for placed in meshes:
        for material in placed.node.materials:
            material_name = safe_name(material.name)
            if material_name in seen:
                continue
            seen.add(material_name)
            mtl_lines += [f"newmtl {material_name}", "Kd 1 1 1"]
            if textures and material.main_texture is not None:
                texture_path = out_dir / f"{safe_name(material.main_texture.m_Name)}.png"
                try:
                    material.main_texture.image.save(texture_path)
                except (AttributeError, ValueError, OSError, NotImplementedError):
                    continue
                written.append(texture_path)
                mtl_lines.append(f"map_Kd {texture_path.name}")

    obj_path.write_text(obj_text(meshes, mtl_path.name), encoding="utf-8")
    mtl_path.write_text("\n".join(mtl_lines) + "\n", encoding="utf-8")
    return written
