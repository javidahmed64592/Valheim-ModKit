"""Shared fixtures: a fake Valheim install folder and patched mesh decoding."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fakes import MANIFEST_TEXT

from valheim_asset_tools import analysis
from valheim_asset_tools.mesh import MeshData
from valheim_asset_tools.paths import GamePaths


@pytest.fixture
def game_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder laid out like a Valheim install, with a manifest and an empty bundles folder."""
    softref = tmp_path / "Valheim" / "valheim_Data" / "StreamingAssets" / "SoftRef"
    (softref / "Bundles").mkdir(parents=True)
    (softref / "manifest_extended").write_text(MANIFEST_TEXT, encoding="utf-8")
    (softref / "hash").write_bytes(b"\x01\x02")
    monkeypatch.setenv("VALHEIM_DIR", str(tmp_path / "Valheim"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "Valheim"


@pytest.fixture
def game_paths(game_dir: Path) -> GamePaths:
    """Paths of the fake install."""
    return GamePaths(game_dir)


@pytest.fixture
def patch_meshes(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, MeshData]], None]:
    """Make `read_mesh` return prepared geometry, keyed by the fake mesh's name."""

    def apply(meshes: dict[str, MeshData]) -> None:
        def fake_read_mesh(mesh: Any) -> MeshData:  # noqa: ANN401
            return meshes[mesh.m_Name]

        monkeypatch.setattr(analysis, "read_mesh", fake_read_mesh)

    return apply
