"""Tests for OBJ export."""

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

from fakes import LAYER_NAMES, TAG_NAMES, beam_prefab

from valheim_asset_tools.analysis import PlacedMesh, placed_meshes
from valheim_asset_tools.export import export_obj, obj_text, safe_name
from valheim_asset_tools.mesh import MeshData
from valheim_asset_tools.prefab import MaterialInfo, read_prefab


def _meshes(patch_meshes: Callable[[dict[str, MeshData]], None]) -> list[PlacedMesh]:
    root, meshes = beam_prefab()
    patch_meshes(meshes)
    return placed_meshes(read_prefab(root.go_reader, TAG_NAMES, LAYER_NAMES), lod=None)


def test_safe_name() -> None:
    """Spaces and symbols become underscores; empty names get a placeholder."""
    assert safe_name("$hud snap/1") == "hud_snap_1"
    assert safe_name("$$") == "unnamed"


def test_obj_text(patch_meshes: Callable[[dict[str, MeshData]], None]) -> None:
    """X is mirrored, winding reversed, indices offset per mesh, and meshes without UVs skip vt."""
    meshes = _meshes(patch_meshes)
    meshes[1].mesh.uvs = None
    text = obj_text(meshes, "beam.mtl")
    lines = text.splitlines()
    assert lines[0] == "mtllib beam.mtl"
    assert "g New_high" in lines
    first_vertex = next(line for line in lines if line.startswith("v "))
    assert first_vertex == "v 1.000000 -0.100000 -0.100000"
    assert "f 6/6 2/2 1/1" in lines
    assert "f 22 18 17" in lines
    assert "usemtl wood_mat" in lines


def test_obj_text_without_materials(patch_meshes: Callable[[dict[str, MeshData]], None]) -> None:
    """Submeshes without a material use `default`."""
    meshes = _meshes(patch_meshes)[:1]
    meshes[0].node.materials = []
    assert "usemtl default" in obj_text(meshes, "x.mtl")


def test_export_obj(tmp_path: Path, patch_meshes: Callable[[dict[str, MeshData]], None]) -> None:
    """OBJ, MTL and one PNG per texture are written; a texture that can't be saved is skipped."""
    meshes = _meshes(patch_meshes)
    written = export_obj(meshes, tmp_path / "out", "test beam")
    assert [p.name for p in written] == ["test_beam.obj", "test_beam.mtl", "wood_d.png"]
    mtl = (tmp_path / "out" / "test_beam.mtl").read_text()
    assert "newmtl wood_mat" in mtl
    assert "map_Kd wood_d.png" in mtl
    assert mtl.count("newmtl wood_mat") == 1

    meshes[0].node.materials = [MaterialInfo("bad", "", main_texture=SimpleNamespace(m_Name="bad"))]
    written = export_obj(meshes[:1], tmp_path / "bad", "bad")
    assert [p.name for p in written] == ["bad.obj", "bad.mtl"]
    assert [p.name for p in export_obj(meshes, tmp_path / "plain", "p", textures=False)] == ["p.obj", "p.mtl"]
