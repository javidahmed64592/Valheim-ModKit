"""Write small world saves in the game's chunked format, so the reader can be tested without real saves."""

import gzip
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from valheim_assettools.hashnames import stable_hash
from valheim_assettools.worldsave import DATA_KINDS


class Writer:
    """Writes values the way C#'s BinaryWriter and ZPackage do."""

    def __init__(self) -> None:
        """Start empty."""
        self.parts: list[bytes] = []

    def pack(self, fmt: str, *values: Any) -> "Writer":  # noqa: ANN401
        """Append packed values."""
        self.parts.append(struct.pack(fmt, *values))
        return self

    def string(self, text: str) -> "Writer":
        """Append a 7-bit length-prefixed UTF-8 string."""
        data = text.encode()
        length = len(data)
        while True:
            part = length & 0x7F
            length >>= 7
            self.parts.append(bytes([part | (0x80 if length else 0)]))
            if not length:
                break
        self.parts.append(data)
        return self

    def num_items(self, count: int) -> "Writer":
        """Append a ZPackage item count."""
        if count < 128:
            return self.pack("<B", count)
        return self.pack("<BB", (count >> 8) | 0x80, count & 0xFF)

    def bytes(self) -> bytes:
        """Everything written."""
        return b"".join(self.parts)


@dataclass
class FakeZdo:
    """A ZDO to write: data keys are names, hashed on writing."""

    prefab: str
    position: tuple[float, float, float]
    rotation: tuple[int, ...] | None = None  # the packed shorts, as the game writes them
    flags: int = 0
    connection: tuple[int, int] | None = None
    data: dict[str, dict[str, Any]] = field(default_factory=dict)
    small_position: bool = False


_KIND_BITS = (0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80)
_VALUE_WRITERS = {
    "float": lambda w, v: w.pack("<f", v),
    "vec3": lambda w, v: w.pack("<3f", *v),
    "quat": lambda w, v: w.pack("<4f", *v),
    "int": lambda w, v: w.pack("<i", v),
    "long": lambda w, v: w.pack("<q", v),
    "string": lambda w, v: w.string(v),
    "bytes": lambda w, v: w.pack("<i", len(v)).pack(f"{len(v)}s", v),
}


def write_zdo(writer: Writer, zdo: FakeZdo, version: int = 42) -> None:
    """Append a ZDO the way ZDO.Save does (the sector too, for versions before 40)."""
    flags = zdo.flags
    flags |= 0x1 if zdo.connection else 0
    flags |= 0x1000 if zdo.rotation else 0
    flags |= 0x2000 if zdo.small_position else 0
    for kind, bit in zip(DATA_KINDS, _KIND_BITS, strict=True):
        if zdo.data.get(kind):
            flags |= bit
    writer.pack("<H", flags)
    if version < 40:
        writer.pack("<2h", 0, 0)
    if zdo.small_position:
        writer.pack("<2h", int(zdo.position[0]), int(zdo.position[2]))
    else:
        writer.pack("<3f", *zdo.position)
    writer.pack("<i", stable_hash(zdo.prefab))
    if zdo.rotation:
        writer.pack(f"<{len(zdo.rotation)}H", *zdo.rotation)
    if zdo.connection:
        writer.pack("<Bi", *zdo.connection)
    for kind in DATA_KINDS:
        values = zdo.data.get(kind)
        if values:
            writer.num_items(len(values))
            for key, value in values.items():
                writer.pack("<i", stable_hash(key))
                _VALUE_WRITERS[kind](writer, value)


def chunk_bytes(zdos: list[FakeZdo], version: int = 42) -> bytes:
    """A `.chunk` file."""
    writer = Writer().pack("<hi", version, len(zdos))
    for zdo in zdos:
        write_zdo(writer, zdo, version)
    return writer.bytes()


def main_bytes(
    *,
    version: int = 42,
    net_time: float = 4000.0,
    keys: tuple[str, ...] = ("defeated_eikthyr",),
    locations: tuple[tuple[str, tuple[float, float, float], bool], ...] = (),
) -> bytes:
    """A `.db2` file with a ZoneSystem block (two generated zones)."""
    zone = Writer().pack("<i", 2).pack("<4h", 0, 0, 1, 0).pack("<i", 7).pack("<i", len(keys))
    for key in keys:
        zone.string(key)
    zone.pack("<?", True).pack("<i", len(locations))  # noqa: FBT003
    for name, position, placed in locations:
        zone.pack("<i", stable_hash(name)).pack("<3f", *position).pack("<?", placed)
    compressed = gzip.compress(zone.bytes())
    return Writer().pack("<id", version, net_time).pack("<i", len(compressed)).bytes() + compressed


def write_world(
    folder: Path,
    chunks: dict[tuple[int, int, int], list[FakeZdo]],
    number: int = 3,
    **main: Any,  # noqa: ANN401
) -> Path:
    """Write a complete save: the chunk files, `.chunks`, `.db2` and `.ok`."""
    folder.mkdir(parents=True, exist_ok=True)
    index = Writer().pack("<hii", 42, sum(len(z) for z in chunks.values()), len(chunks))
    for (chunk, size, version), zdos in chunks.items():
        name = f"{chunk >> 8:02x}_{chunk & 0xFF:02x}__{size}_{version}.chunk"
        (folder / name).write_bytes(chunk_bytes(zdos))
        index.pack("<HBIi", chunk, size, version, len(zdos))
    (folder / f"_main.{number}.chunks").write_bytes(index.bytes())
    (folder / f"_main.{number}.db2").write_bytes(main_bytes(**main))
    (folder / f"_main.{number}.ok").write_bytes(struct.pack("<i", 42))
    return folder
