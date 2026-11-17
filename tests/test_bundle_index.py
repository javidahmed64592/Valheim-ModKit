"""Tests for reading bundle directories and the cached CAB index."""

import json
import struct
from pathlib import Path

import pytest
from UnityPy.helpers.CompressionHelper import compress_lz4

from valheim_asset_tools import bundle_index
from valheim_asset_tools.bundle_index import (
    BundleFormatError,
    build_cab_index,
    load_cab_index,
    parse_blocks_info,
    read_bundle_directory,
)
from valheim_asset_tools.paths import GamePaths, cache_dir

LZ4HC = 3
COMBINED = 0x40
AT_END = 0x80


def blocks_info(nodes: list[str]) -> bytes:
    """Build an uncompressed UnityFS blocks-info block listing the given nodes."""
    data = bytearray(b"\0" * 16)
    data += struct.pack(">i", 1) + struct.pack(">IIH", 100, 100, 0)
    data += struct.pack(">i", len(nodes))
    for offset, node in enumerate(nodes):
        data += struct.pack(">qqI", offset, 10, 4) + node.encode() + b"\0"
    return bytes(data)


def write_bundle(path: Path, nodes: list[str], *, flags: int = LZ4HC | COMBINED, version: int = 8) -> None:
    """Write a minimal UnityFS file whose directory lists the nodes."""
    info = blocks_info(nodes)
    compressed = compress_lz4(info) if flags & 0x3F == LZ4HC else info
    header = b"UnityFS\0" + struct.pack(">I", version) + b"5.x.x\0" + b"6000.0.75f1\0"
    header += struct.pack(">qIII", 0, len(compressed), len(info), flags)
    if version >= 7:
        header += b"\0" * (-len(header) % 16)
    body = b"DATA" * 8
    path.write_bytes(header + body + compressed if flags & AT_END else header + compressed + body)


def test_parse_blocks_info() -> None:
    """Node names are read after the block list."""
    assert parse_blocks_info(blocks_info(["CAB-a", "CAB-a.resS"])) == ["CAB-a", "CAB-a.resS"]


@pytest.mark.parametrize(
    ("flags", "version"),
    [(LZ4HC | COMBINED, 8), (LZ4HC | AT_END, 8), (0 | COMBINED, 6)],
)
def test_read_bundle_directory(tmp_path: Path, flags: int, version: int) -> None:
    """Directories are read whether the info is compressed, at the end, or in an unaligned old header."""
    path = tmp_path / "bundle"
    write_bundle(path, ["CAB-abc"], flags=flags, version=version)
    assert read_bundle_directory(path) == ["CAB-abc"]


def test_read_bundle_directory_rejects_other_files(tmp_path: Path) -> None:
    """Non-UnityFS files and unknown compression are reported."""
    other = tmp_path / "other"
    other.write_bytes(b"UnityWeb\0rest")
    with pytest.raises(BundleFormatError, match="not a UnityFS bundle"):
        read_bundle_directory(other)
    odd = tmp_path / "odd"
    write_bundle(odd, ["CAB-x"], flags=0x3F | COMBINED)
    with pytest.raises(BundleFormatError, match="unsupported compression"):
        read_bundle_directory(odd)


def test_build_cab_index_skips_bad_files(tmp_path: Path) -> None:
    """Every CAB maps to its bundle (lower case); unreadable files and folders are skipped."""
    write_bundle(tmp_path / "b1", ["CAB-One", "CAB-One.resS"])
    write_bundle(tmp_path / "b2", ["CAB-Two"])
    (tmp_path / "broken").write_bytes(b"garbage")
    (tmp_path / "folder").mkdir()
    assert build_cab_index(tmp_path) == {"cab-one": "b1", "cab-one.ress": "b1", "cab-two": "b2"}


def test_load_cab_index_caches(game_paths: GamePaths, monkeypatch: pytest.MonkeyPatch) -> None:
    """The index is built once per game version and read from the cache after that."""
    write_bundle(game_paths.bundle("b1"), ["CAB-One"])
    assert load_cab_index(game_paths) == {"cab-one": "b1"}
    cache_file = cache_dir() / f"cab-index-{game_paths.content_hash()}.json"
    assert json.loads(cache_file.read_text()) == {"cab-one": "b1"}

    def fail(_path: Path) -> dict[str, str]:
        raise AssertionError

    monkeypatch.setattr(bundle_index, "build_cab_index", fail)
    assert load_cab_index(game_paths) == {"cab-one": "b1"}
    monkeypatch.setattr(bundle_index, "build_cab_index", lambda _path: {"cab-new": "b9"})
    assert load_cab_index(game_paths, rebuild=True) == {"cab-new": "b9"}
