"""Tests for naming, filtering and printing world saves, and the `world` command."""

import json
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeGame, mono_behaviour
from savefakes import FakeZdo, chunk_bytes, write_world

from valheim_assettools.cli import main
from valheim_assettools.hashnames import HashNames, stable_hash
from valheim_assettools.paths import GamePaths
from valheim_assettools.worldreport import (
    Filters,
    build_names,
    filter_zdos,
    format_value,
    format_zdo,
    game_names,
    location_names,
)
from valheim_assettools.worldsave import read_chunk

PORTAL = FakeZdo(
    "portal_wood",
    (10.0, 5.0, 0.0),
    rotation=(0x8000 | 180,),
    connection=(1, 99),
    data={"string": {"tag": "Portal 1", "items": "x" * 200}, "bytes": {"blob": b"\x01"}, "vec3": {"scale": (1, 2, 3)}},
)
BEECH = FakeZdo("Beech1", (0.0, 0.0, 3.0), small_position=True, data={"float": {"health": 12.5}})
MOD = FakeZdo("mod_bed", (100.0, 0.0, 100.0), data={"long": {"mod_owner_u": 7}})


def fake_game(game_paths: GamePaths, locations: list[dict[str, Any]] | None = None) -> FakeGame:
    """A fake game whose bundle holds a ZoneSystem with these locations."""
    game = FakeGame(game_paths, {})
    game.environment.objects = [
        mono_behaviour(
            "ZoneSystem", {"m_locations": locations or [{"m_prefabName": "Vendor_BlackForest", "m_name": ""}]}
        ),
        mono_behaviour("Other", {}),
    ]
    return game


def test_location_and_game_names_are_cached(game_paths: GamePaths) -> None:
    """Prefab names from the manifest and location names from the bundle, cached by game version."""
    game = fake_game(game_paths, [{"m_prefabName": "Crypt2", "m_name": "Crypt"}, {"m_prefabName": ""}])
    assert location_names(game.environment) == {"Crypt2", "Crypt"}
    names = game_names(game)
    assert {"Crypt2", "test_beam"} <= set(names)
    assert game.loaded == ["d59cfac"]
    assert game_names(fake_game(game_paths)) == names


def test_build_names_adds_code_names(game_paths: GamePaths, tmp_path: Path) -> None:
    """Literals, ZDOID pairs and translation keys from code folders."""
    mod = tmp_path / "Valheim-Mod"
    (mod / "Translations").mkdir(parents=True)
    (mod / "Plugin.cs").write_text('const string Owner = "mod_owner";')
    (mod / "Translations" / "English.json").write_text('{"piece_mod_bed": "Bed"}')
    names = build_names(fake_game(game_paths), [mod])
    zdo = read_chunk(chunk_bytes([MOD]))[0]
    assert names.name(zdo.prefab) == "mod_bed"
    assert names.name(next(zdo.keys())) == "mod_owner_u"


def test_filters_and_formatting() -> None:
    """Filters combine; near sorts by distance; values print compactly."""
    names = HashNames(["portal_wood", "Beech1", "tag", "items", "blob", "scale", "health"])
    zdos = read_chunk(chunk_bytes([PORTAL, BEECH, MOD]), "c.chunk")
    assert [names.name(z.prefab) for z in filter_zdos(zdos, Filters(prefab="PORTAL"), names)] == ["portal_wood"]
    assert len(filter_zdos(zdos, Filters(key="^health$"), names)) == 1
    near = filter_zdos(zdos, Filters(near=(9.0, 0.0), radius=20), names)
    assert [names.name(z.prefab) for z in near] == ["portal_wood", "Beech1"]
    assert not Filters().active
    assert Filters().distance((5.0, 0.0, 5.0)) == 0.0
    text = format_zdo(zdos[0], names, distance=1.0)
    assert text.splitlines()[0] == "portal_wood  (10, 5, 0)  rot (0, 90, 0)  1 m away  Portal connection  [c.chunk]"
    assert '    string tag = "Portal 1"' in text
    assert "... (200 chars)" in text
    assert "x" * 200 in format_zdo(zdos[0], names, full=True)
    assert "    bytes blob = <1 bytes>" in text
    assert format_value("a\nb") == '"a\\nb"'
    assert format_value(12.5) == "12.5"
    assert format_value(3) == "3"


@pytest.fixture
def world(game_paths: GamePaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A world called Test in a worlds folder, and a mods folder naming its prefabs."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("VALHEIM_MODS_DIR", str(tmp_path / "mods"))
    code = tmp_path / "mods" / "Valheim-Fake"
    code.mkdir(parents=True)
    (code / "Names.cs").write_text('"Beech1" "portal_wood" "tag"')
    worlds = tmp_path / "worlds"
    write_world(
        worlds / "Test",
        {(0x0001, 0, 1): [PORTAL], (0x1E1E, 1, 4): [BEECH, BEECH, MOD]},
        net_time=4000.0,
        locations=(("Vendor_BlackForest", (10.0, 0.0, 10.0), True), ("Crypt2", (500.0, 0.0, 0.0), False)),
    )
    write_world(worlds / "Test_backup_auto-1", {})
    return worlds


def run_world(game_paths: GamePaths, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run `world` against the fake game; returns (exit code, stdout, stderr)."""

    def factory(_paths: GamePaths) -> Any:  # noqa: ANN401
        """The fake game (typed Any so it can stand in for Game)."""
        return fake_game(game_paths)

    code = main(["world", *argv], game_factory=factory)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_world_list(world: Path, game_paths: GamePaths, capsys: pytest.CaptureFixture[str]) -> None:
    """Listing hides backups unless asked; JSON too."""
    code, out, _ = run_world(game_paths, capsys, "--worlds-dir", str(world))
    assert code == 0
    assert out.splitlines() == [f"Test  (save 3)  {world / 'Test'}"]
    out = run_world(game_paths, capsys, "--list", "--backups", "--json", "--worlds-dir", str(world))[1]
    assert [w["name"] for w in json.loads(out)] == ["Test", "Test_backup_auto-1"]


def test_world_summary(world: Path, game_paths: GamePaths, capsys: pytest.CaptureFixture[str]) -> None:
    """The summary counts objects and locations; JSON has the same facts."""
    code, out, _ = run_world(game_paths, capsys, "Test", "--worlds-dir", str(world))
    assert code == 0
    assert "Day 2  (net time 4,000 s)" in out
    assert "Objects: 4 in 2 chunk files" in out
    assert "Global keys: defeated_eikthyr" in out
    assert "Locations: 2 (1 placed); 2 zones generated" in out
    assert "        2  Beech1" in out
    data = json.loads(run_world(game_paths, capsys, "Test", "--json", "--worlds-dir", str(world))[1])
    assert data["objects"] == 4
    assert data["most_common"]["Beech1"] == 2


def test_world_objects(world: Path, game_paths: GamePaths, capsys: pytest.CaptureFixture[str]) -> None:
    """Object searches print, count, limit and fail when nothing matches."""
    dirs = ("--worlds-dir", str(world))
    code, out, err = run_world(game_paths, capsys, "Test", "--prefab", "beech", "--limit", "1", *dirs)
    assert code == 0
    assert out.startswith("Beech1  (0, 0, 3)")
    assert "1 more" in err
    out = run_world(game_paths, capsys, "Test", "--near", "10", "0", "--radius", "1", *dirs)[1]
    assert "0 m away" in out
    assert run_world(game_paths, capsys, "Test", "--count", *dirs)[1].splitlines()[0] == "        2  Beech1"
    assert json.loads(run_world(game_paths, capsys, "Test", "--count", "--json", *dirs)[1])["Beech1"] == 2
    data = json.loads(run_world(game_paths, capsys, "Test", "--prefab", "portal", "--json", *dirs)[1])
    assert data[0]["data"]["bytes"] == {f"#{stable_hash('blob')}": "AQ=="}
    assert data[0]["connection"] == {"type": "Portal", "hash": 99}
    assert run_world(game_paths, capsys, "Test", "--prefab", "nothing", *dirs)[0] == 1


def test_world_locations(world: Path, game_paths: GamePaths, capsys: pytest.CaptureFixture[str]) -> None:
    """Locations print with placement and distance, and as JSON."""
    dirs = ("--worlds-dir", str(world))
    out = run_world(game_paths, capsys, "Test", "--locations", "--near", "0", "0", "--radius", "1000", *dirs)[1]
    assert out.splitlines() == [
        "Vendor_BlackForest  (10, 0, 10)  placed  14.14 m away",
        f"#{stable_hash('Crypt2')}  (500, 0, 0)  not placed  500 m away",
    ]
    data = json.loads(run_world(game_paths, capsys, "Test", "--locations", "--json", "--prefab", "vendor", *dirs)[1])
    assert data == [{"prefab": "Vendor_BlackForest", "position": [10.0, 0.0, 10.0], "placed": True}]
    assert run_world(game_paths, capsys, "Test", "--locations", "--prefab", "none", "--limit", "0", *dirs)[0] == 1


def test_world_errors(world: Path, game_paths: GamePaths, capsys: pytest.CaptureFixture[str]) -> None:
    """A missing world or save number is an error, exit 2."""
    code, _, err = run_world(game_paths, capsys, "Nope", "--worlds-dir", str(world))
    assert code == 2
    assert "No world 'Nope'" in err
    assert run_world(game_paths, capsys, "Test", "--save", "8", "--worlds-dir", str(world))[0] == 2
