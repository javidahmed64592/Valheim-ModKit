"""Tests for the game environment: CAB lookups, asset containers and tag names."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fakes import FakeReader

from valheim_asset_tools import environment as environment_module
from valheim_asset_tools.environment import Game, GameEnvironment
from valheim_asset_tools.manifest import AssetLocation
from valheim_asset_tools.paths import GamePaths


@pytest.fixture
def loaded() -> list[tuple[str, bool]]:
    """The files the `env` fixture was asked to load, with whether each was a dependency."""
    return []


@pytest.fixture
def env(game_paths: GamePaths, monkeypatch: pytest.MonkeyPatch, loaded: list[tuple[str, bool]]) -> GameEnvironment:
    """An environment whose file loading is recorded instead of parsing real bundles."""
    environment = GameEnvironment(game_paths, {"cab-abc": "bundle1", "cab-empty": "bundle2"})

    def fake_load_file(file: str, name: str | None = None, is_dependency: bool = False) -> object:  # noqa: FBT001, FBT002
        loaded.append((Path(file).name, is_dependency))
        if Path(file).name == "bundle1":
            environment.register_cab("CAB-abc", cast("Any", SimpleNamespace(name="cab")))
        return SimpleNamespace(loaded_as=name)

    monkeypatch.setattr(environment, "load_file", fake_load_file)
    return environment


def test_load_bundle_once(env: GameEnvironment, loaded: list[tuple[str, bool]]) -> None:
    """A bundle is only loaded the first time it's asked for."""
    env.load_bundle("bundle1")
    env.load_bundle("bundle1")
    assert loaded == [("bundle1", False)]


def test_find_file_loads_the_holding_bundle(env: GameEnvironment, loaded: list[tuple[str, bool]]) -> None:
    """A missing CAB loads its bundle as a dependency; a second lookup is served from memory."""
    cab = env.find_file("CAB-abc")
    assert cab.name == "cab"
    env.find_file("CAB-abc")
    assert loaded == [("bundle1", True)]


def test_find_file_errors(env: GameEnvironment) -> None:
    """Unknown CABs, and bundles that don't contain the CAB they're indexed for, raise."""
    with pytest.raises(FileNotFoundError, match="No bundle holds CAB-zzz"):
        env.find_file("CAB-zzz")
    with pytest.raises(FileNotFoundError, match="has no CAB-empty"):
        env.find_file("CAB-empty")


def test_find_file_builtin_resources(env: GameEnvironment, game_paths: GamePaths) -> None:
    """Unity's built-in resource files are loaded from the Resources folder."""
    resources = game_paths.data_dir / "Resources"
    resources.mkdir(parents=True)
    (resources / "unity default resources").write_bytes(b"")
    result = env.find_file("unity default resources")
    assert result.loaded_as == "unity default resources"


def _asset_bundle(container: list[tuple[str, Any]]) -> FakeReader:
    return FakeReader("AssetBundle", SimpleNamespace(m_Container=container))


def test_game_find_asset(game_paths: GamePaths, monkeypatch: pytest.MonkeyPatch) -> None:
    """Assets are found through the loaded bundle's container, by case-insensitive path."""
    game = Game(game_paths)
    root = FakeReader("GameObject", SimpleNamespace(m_Name="test_beam"))
    pointer = SimpleNamespace(deref=lambda: root)
    bundle = _asset_bundle([("assets/gameelements/pieces/test_beam.prefab", SimpleNamespace(asset=pointer))])
    loaded: list[str] = []
    monkeypatch.setattr(game.environment, "load_bundle", lambda name, **_: loaded.append(name))
    monkeypatch.setattr(GameEnvironment, "objects", property(lambda _self: [FakeReader("Mesh"), bundle]))

    location = game.manifest.find_prefab("test_beam")
    assert game.find_asset(location) is root
    assert loaded == ["c4210710"]
    with pytest.raises(KeyError, match="is not in bundle"):
        game.find_asset(AssetLocation("x", "c4210710", "Assets/missing.prefab"))
    assert game.load("other") is game.environment


def test_tag_and_layer_names(game_paths: GamePaths, monkeypatch: pytest.MonkeyPatch) -> None:
    """Custom tags start at 20000 and empty layer slots are skipped."""
    manager = FakeReader("TagManager", typetree={"tags": ["snappoint", "roof"], "layers": ["Default", "", "piece"]})
    monkeypatch.setattr(
        environment_module.UnityPy, "load", lambda _path: SimpleNamespace(objects=[FakeReader("X"), manager])
    )
    game = Game(game_paths)
    assert game.tag_names[20001] == "roof"
    assert game.tag_names[0] == "Untagged"
    assert game.layer_names == {0: "Default", 2: "piece"}


def test_tag_names_without_tag_manager(game_paths: GamePaths, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing TagManager leaves only the built-in tags."""
    monkeypatch.setattr(environment_module.UnityPy, "load", lambda _path: SimpleNamespace(objects=[]))
    game = Game(game_paths)
    assert game.tag_names[0] == "Untagged"
    assert 20000 not in game.tag_names
    assert game.layer_names == {}
