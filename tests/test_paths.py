"""Tests for locating the game install and cache folder."""

from pathlib import Path

import pytest

from valheim_asset_tools.paths import CACHE_DIR_NAME, GameNotFoundError, GamePaths, cache_dir


def test_resolve_from_environment(game_dir: Path) -> None:
    """The install is found through VALHEIM_DIR."""
    paths = GamePaths.resolve()
    assert paths.game_dir == game_dir
    assert paths.bundles_dir == game_dir / "valheim_Data" / "StreamingAssets" / "SoftRef" / "Bundles"
    assert paths.bundle("abc") == paths.bundles_dir / "abc"
    assert paths.globalgamemanagers == game_dir / "valheim_Data" / "globalgamemanagers"


def test_resolve_from_argument(game_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit folder wins over the environment variable."""
    monkeypatch.delenv("VALHEIM_DIR")
    assert GamePaths.resolve(game_dir).game_dir == game_dir


def test_resolve_without_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an argument or VALHEIM_DIR the error says how to fix it."""
    monkeypatch.delenv("VALHEIM_DIR", raising=False)
    with pytest.raises(GameNotFoundError, match="VALHEIM_DIR"):
        GamePaths.resolve()


def test_resolve_wrong_folder(tmp_path: Path) -> None:
    """A folder without the manifest isn't accepted."""
    with pytest.raises(GameNotFoundError, match="doesn't look like a Valheim install"):
        GamePaths.resolve(tmp_path)


def test_content_hash(game_paths: GamePaths) -> None:
    """The hash file's bytes identify the game version, with the manifest's mtime as a fallback."""
    assert game_paths.content_hash() == "0102"
    game_paths.hash_file.unlink()
    assert game_paths.content_hash() == str(game_paths.manifest_extended.stat().st_mtime_ns)


def test_cache_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The cache follows XDG_CACHE_HOME, else ~/.cache."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert cache_dir() == tmp_path / CACHE_DIR_NAME
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert cache_dir() == tmp_path / "home" / ".cache" / CACHE_DIR_NAME
