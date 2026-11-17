"""Tests for parsing and searching the SoftRef manifest."""

from pathlib import Path

import pytest
from fakes import MANIFEST_TEXT

from valheim_asset_tools.manifest import AssetLocation, AssetNotFoundError, Manifest, parse_manifest


@pytest.fixture
def manifest() -> Manifest:
    """The fake manifest."""
    return Manifest(*parse_manifest(MANIFEST_TEXT))


def test_parse_dependencies_and_assets() -> None:
    """Both sections are parsed, with Windows line endings and a BOM."""
    dependencies, assets = parse_manifest(MANIFEST_TEXT)
    assert dependencies == {"c4210710": ["86c3d76e", "6a33a62"], "6a33a62": []}
    assert assets[0] == AssetLocation("aaa", "c4210710", "Assets/GameElements/Pieces/test_beam.prefab")
    assert len(assets) == 4


def test_asset_location_properties() -> None:
    """Name and extension come from the path."""
    asset = AssetLocation("id", "b", "Assets/Pieces/Wood_Beam.PREFAB")
    assert asset.name == "Wood_Beam"
    assert asset.extension == ".prefab"


def test_search(manifest: Manifest) -> None:
    """Search is a case-insensitive regex, optionally limited by extension, sorted by path."""
    assert [a.asset_id for a in manifest.search("TEST_beam")] == ["ccc", "aaa", "bbb"]
    assert [a.asset_id for a in manifest.search("test_beam", ".PNG")] == ["ccc"]
    assert manifest.search("nothing") == []


def test_find_prefab_prefers_game_elements(manifest: Manifest) -> None:
    """When two prefabs share a name the one under GameElements wins."""
    assert manifest.find_prefab("Test_Beam").asset_id == "aaa"
    assert manifest.find_prefab("assets/world/props/test_beam.prefab").asset_id == "bbb"


def test_find_prefab_suggests_close_names(manifest: Manifest) -> None:
    """A typo gets suggestions; a nonsense name gets none."""
    with pytest.raises(AssetNotFoundError, match="Did you mean: woodiron_pole"):
        manifest.find_prefab("woodiron_pol")
    with pytest.raises(AssetNotFoundError, match=r"No prefab named 'zzz'\.$"):
        manifest.find_prefab("zzz")


def test_dependencies_and_from_file(tmp_path: Path) -> None:
    """A manifest read from disk answers dependency lookups."""
    path = tmp_path / "manifest_extended"
    path.write_text(MANIFEST_TEXT, encoding="utf-8")
    manifest = Manifest.from_file(path)
    assert manifest.dependencies_of("c4210710") == ["86c3d76e", "6a33a62"]
    assert manifest.dependencies_of("missing") == []
