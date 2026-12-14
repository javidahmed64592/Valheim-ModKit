"""Tests for the string hashes and the world-save reader."""

import os
from pathlib import Path

import pytest
from savefakes import FakeZdo, Writer, chunk_bytes, main_bytes, write_world

from valheim_assettools.hashnames import HashNames, literals_in, stable_hash, translation_names
from valheim_assettools.worldsave import (
    ChunkInfo,
    Reader,
    WorldSaveError,
    default_worlds_dirs,
    find_save,
    list_worlds,
    read_chunk,
    read_main,
    save_numbers,
)

PORTAL = FakeZdo(
    "portal_wood",
    (7.5, 78.25, -296.0),
    rotation=(0x8000 | 180,),
    flags=0x100 | 0x200 | (2 << 10),
    connection=(1, 1234),
    data={
        "float": {"health": 50.0},
        "vec3": {"scale": (1.0, 2.0, 3.0)},
        "quat": {"rot": (0.0, 0.0, 0.0, 1.0)},
        "int": {"cheated": 1},
        "long": {"creator": 1262270726},
        "string": {"tag": "Portal 2"},
        "bytes": {"blob": b"\x01\x02"},
    },
)


def test_stable_hash_matches_the_game() -> None:
    """Values taken from a real save and the game's code."""
    assert stable_hash("portal_wood") == -661882940
    assert stable_hash("tag") == 696029674
    assert stable_hash("") == 371857150
    assert stable_hash("a\0b") == stable_hash("a")


def test_hash_names(tmp_path: Path) -> None:
    """Names come from literals (bin/obj skipped), ZDOID key pairs and translation keys."""
    (tmp_path / "Mod" / "obj").mkdir(parents=True)
    (tmp_path / "Mod" / "Code.cs").write_text('const string Key = "mod_key"; var s = "say \\"hi\\"";')
    (tmp_path / "Mod" / "obj" / "Gen.cs").write_text('"generated"')
    (tmp_path / "Mod" / "Translations").mkdir()
    (tmp_path / "Mod" / "Translations" / "English.json").write_text('{"piece_mod_bed": "Bed", "item_mod_collar": "C"}')
    (tmp_path / "Broken" / "Translations").mkdir(parents=True)
    (tmp_path / "Broken" / "Translations" / "English.json").write_text("{")
    folders = [tmp_path / "Mod", tmp_path / "Broken", tmp_path / "missing"]
    assert literals_in(folders) == {"mod_key", 'say \\"hi\\"'}
    assert translation_names(folders) == {"piece_mod_bed", "mod_bed", "item_mod_collar", "mod_collar"}
    names = HashNames(["portal_wood"])
    names.add(["target"], zdoid_keys=True)
    assert names.name(stable_hash("target_u")) == "target_u"
    assert names.known(stable_hash("portal_wood"))
    assert names.name(5) == "#5"
    assert len(names) == 4


def test_reader_values() -> None:
    """Strings with long lengths, two-byte item counts and both rotation encodings."""
    text = "x" * 200
    data = (
        Writer()
        .string(text)
        .num_items(300)
        .num_items(5)
        .pack("<H", 0x8000 | 181)
        .pack("<HH", (2 | 4 << 10 | 6 << 20) >> 16, (2 | 4 << 10 | 6 << 20) & 0xFFFF)
        .bytes()
    )
    reader = Reader(data)
    assert reader.string() == text
    assert reader.num_items() == 300
    assert reader.num_items() == 5
    assert reader.small_rotation() == (0.0, 90.5, 0.0)
    assert reader.small_rotation() == (1.0, 2.0, 3.0)


def test_read_chunk_every_field() -> None:
    """Flags, small positions, connections and every data kind come back."""
    small = FakeZdo("Beech1", (12.0, 0.0, -4.0), small_position=True)
    zdos = read_chunk(chunk_bytes([PORTAL, small]), "00_01__0_1.chunk")
    portal, beech = zdos
    assert portal.prefab == stable_hash("portal_wood")
    assert portal.position == (7.5, 78.25, -296.0)
    assert portal.rotation == (0.0, 90.0, 0.0)
    assert (portal.persistent, portal.distant, portal.object_type) == (True, True, "Solid")
    assert portal.connection == ("Portal", 1234)
    assert portal.data["string"] == {stable_hash("tag"): "Portal 2"}
    assert portal.data["bytes"] == {stable_hash("blob"): b"\x01\x02"}
    assert len(list(portal.keys())) == 7
    assert portal.chunk == "00_01__0_1.chunk"
    assert beech.position == (12.0, 0.0, -4.0)
    assert beech.data == {}


def test_read_chunk_before_chunked_saves() -> None:
    """Version 39 ZDOs carry a sector and a full-float rotation."""
    old = FakeZdo("Rock", (1.0, 2.0, 3.0), rotation=(0, 0, 0, 0, 0, 0))
    zdo = read_chunk(chunk_bytes([old], version=39))[0]
    assert zdo.position == (1.0, 2.0, 3.0)
    assert zdo.rotation == (0.0, 0.0, 0.0)


def test_read_main() -> None:
    """Version, net time, zones, global keys and locations; old versions are refused."""
    main = read_main(main_bytes(net_time=5500.0, locations=(("Vendor_BlackForest", (1.0, 2.0, 3.0), True),)))
    assert (main.version, main.day, main.generated_zones, main.location_version) == (42, 3, 2, 7)
    assert main.global_keys == ["defeated_eikthyr"]
    assert main.locations_generated
    assert main.locations[0].prefab == stable_hash("Vendor_BlackForest")
    assert main.locations[0].placed
    with pytest.raises(WorldSaveError, match="chunked"):
        read_main(main_bytes(version=37))


def test_chunk_file_name() -> None:
    """Chunk file names are hex x/y, size and version."""
    assert ChunkInfo(0x1E20, 1, 26, 0).file_name == "1e_20__1_26.chunk"


def test_world_save_files(tmp_path: Path) -> None:
    """A save reads its chunks in order; a missing chunk file is an error."""
    folder = write_world(tmp_path / "worlds" / "Test", {(0x0001, 0, 5): [PORTAL], (0x1E1E, 1, 2): [PORTAL, PORTAL]})
    save = find_save("Test", [tmp_path / "worlds"])
    assert save.number == 3
    assert save.chunks()[0] == 3
    assert [z.chunk for z in save.zdos()] == ["00_01__0_5.chunk", "1e_1e__1_2.chunk", "1e_1e__1_2.chunk"]
    (folder / "1e_1e__1_2.chunk").unlink()
    with pytest.raises(WorldSaveError, match="missing"):
        list(save.zdos())


def test_find_save(tmp_path: Path) -> None:
    """By name the newest save wins; by path, number or error otherwise."""
    local = write_world(tmp_path / "local" / "Test", {}, number=4)
    cloud = write_world(tmp_path / "cloud" / "Test", {}, number=9)
    (cloud / "_main.2.ok").write_bytes(b"")
    os.utime(local / "_main.4.ok", (1, 1))
    dirs = [tmp_path / "local", tmp_path / "cloud", tmp_path / "missing"]
    assert find_save("Test", dirs).folder == cloud
    assert find_save(str(local), dirs).number == 4
    assert find_save("Test", dirs, 2).number == 2
    with pytest.raises(WorldSaveError, match="no save 5"):
        find_save("Test", dirs, 5)
    (tmp_path / "local" / "Old.db").write_bytes(b"")
    with pytest.raises(WorldSaveError, match="old single-file save"):
        find_save("Old", dirs)
    (tmp_path / "empty").mkdir()
    with pytest.raises(WorldSaveError, match="no complete save"):
        find_save(str(tmp_path / "empty"), dirs)
    assert save_numbers(cloud) == [2, 9]
    assert list_worlds(dirs) == [("Test", local, 4), ("Test", cloud, 9)]


def test_default_worlds_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """worlds_local first, then each Steam user's cloud folder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    cloud = tmp_path / ".local/share/Steam/userdata/42/892970/remote/worlds"
    cloud.mkdir(parents=True)
    assert default_worlds_dirs() == [tmp_path / ".config/unity3d/IronGate/Valheim/worlds_local", cloud]
