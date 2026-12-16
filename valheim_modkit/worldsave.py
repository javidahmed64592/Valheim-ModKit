"""Read Valheim world saves in the chunked format (world version 40 and later).

A world folder holds one save as `_main.<N>.*`, written in this order (ZNet.SaveWorldThread):

- `<x>_<y>__<size>_<version>.chunk`: the ZDOs (every saved object) of one area, as a short world version, a count
  and each ZDO (ZDO.Save). The `.chunks` file lists which chunk files belong to save N (ChunkSaveMapping).
- `_main.<N>.db2`: an int world version, the net time as a double, then ZoneSystem's gzip-compressed block (generated
  zones, global keys, locations), then the random and persistent event systems (not read here).
- `_main.<N>.ok`: written last, so a save without it is incomplete.

Older worlds are one `<name>.db` file in a different layout; load them in the game once to convert them.
"""

import gzip
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CHUNKED_SAVE_VERSION = 40
NUM_ITEMS_VERSION = 33
# EnvMan.m_dayLengthSec on _GameMain (`dump EnvMan --prefab _GameMain`); the code's default is 1200.
DAY_LENGTH_SECONDS = 1800
OBJECT_TYPES = ("Default", "Prioritized", "Solid", "Terrain")
CONNECTION_TYPES = {1: "Portal", 2: "SyncTransform", 3: "Spawned", 0x10: "Target"}
_MAIN = re.compile(r"_main\.(\d+)\.ok$")

# ZDO.ExtraDataFlags
_CONNECTIONS = 0x1
_PERSISTENT = 0x100
_DISTANT = 0x200
_ROTATION = 0x1000
_SMALL_POSITION = 0x2000
# The data kinds, in the order ZDO.Save writes them, each with its flag bit.
DATA_KINDS = ("float", "vec3", "quat", "int", "long", "string", "bytes")
_KIND_FLAGS = dict(zip(DATA_KINDS, (0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80), strict=True))

Vector = tuple[float, ...]


class WorldSaveError(ValueError):
    """Raised when a world save can't be found or read."""


class Reader:
    """Reads the little-endian values of C#'s BinaryReader (and ZPackage) from bytes."""

    def __init__(self, data: bytes) -> None:
        """Read from the start of `data`."""
        self.data = data
        self.pos = 0

    def _unpack(self, fmt: str) -> tuple[Any, ...]:
        values = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return values

    def u8(self) -> int:
        """A byte."""
        return self._unpack("<B")[0]

    def boolean(self) -> bool:
        """A one-byte bool."""
        return self.u8() != 0

    def i16(self) -> int:
        """A signed 16-bit int."""
        return self._unpack("<h")[0]

    def u16(self) -> int:
        """An unsigned 16-bit int."""
        return self._unpack("<H")[0]

    def i32(self) -> int:
        """A signed 32-bit int."""
        return self._unpack("<i")[0]

    def u32(self) -> int:
        """An unsigned 32-bit int."""
        return self._unpack("<I")[0]

    def i64(self) -> int:
        """A signed 64-bit int."""
        return self._unpack("<q")[0]

    def f32(self) -> float:
        """A 32-bit float."""
        return self._unpack("<f")[0]

    def f64(self) -> float:
        """A 64-bit float."""
        return self._unpack("<d")[0]

    def vector3(self) -> Vector:
        """Three floats."""
        return self._unpack("<3f")

    def quaternion(self) -> Vector:
        """Four floats (x, y, z, w)."""
        return self._unpack("<4f")

    def vector2s(self) -> tuple[int, int]:
        """Two shorts."""
        return self._unpack("<2h")

    def string(self) -> str:
        """A UTF-8 string after a 7-bit-encoded byte length."""
        length = shift = 0
        while True:
            part = self.u8()
            length |= (part & 0x7F) << shift
            shift += 7
            if not part & 0x80:
                break
        text = self.data[self.pos : self.pos + length].decode("utf-8", errors="replace")
        self.pos += length
        return text

    def byte_array(self) -> bytes:
        """Bytes after an int length."""
        length = self.i32()
        value = self.data[self.pos : self.pos + length]
        self.pos += length
        return value

    def num_items(self) -> int:
        """ZPackage.ReadNumItems: one byte, or two when the first has its top bit set."""
        count = self.u8()
        if count & 0x80:
            count = ((count & 0x7F) << 8) | self.u8()
        return count

    def small_rotation(self) -> Vector:
        """ZPackage.ReadSmallRotation: Euler angles in half degrees, packed into two or four bytes."""
        packed = self.u16()
        if packed & 0x8000:
            return (0.0, (packed & 0x7FFF) * 0.5, 0.0)
        packed = (packed << 16) | self.u16()
        return ((packed & 0x3FF) * 0.5, ((packed >> 10) & 0x3FF) * 0.5, ((packed >> 20) & 0x3FF) * 0.5)


@dataclass
class Zdo:
    """One saved object."""

    prefab: int
    position: Vector
    rotation: Vector = (0.0, 0.0, 0.0)
    persistent: bool = False
    distant: bool = False
    object_type: str = "Default"
    connection: tuple[str, int] | None = None
    data: dict[str, dict[int, Any]] = field(default_factory=dict)
    chunk: str = ""

    def keys(self) -> Iterator[int]:
        """Every data key hash, whatever its kind."""
        for values in self.data.values():
            yield from values


_READERS = {
    "float": Reader.f32,
    "vec3": Reader.vector3,
    "quat": Reader.quaternion,
    "int": Reader.i32,
    "long": Reader.i64,
    "string": Reader.string,
    "bytes": Reader.byte_array,
}


def read_zdo(reader: Reader, version: int) -> Zdo:
    """Read one ZDO the way ZDO.Load does."""
    flags = reader.u16()
    if version < CHUNKED_SAVE_VERSION:
        reader.vector2s()  # the sector, no longer saved
    if flags & _SMALL_POSITION:
        x, z = reader.vector2s()
        position: Vector = (float(x), 0.0, float(z))
    else:
        position = reader.vector3()
    zdo = Zdo(
        prefab=reader.i32(),
        position=position,
        persistent=bool(flags & _PERSISTENT),
        distant=bool(flags & _DISTANT),
        object_type=OBJECT_TYPES[(flags >> 10) & 3],
    )
    if flags & _ROTATION:
        zdo.rotation = reader.small_rotation() if version >= CHUNKED_SAVE_VERSION else reader.vector3()
    if flags & _CONNECTIONS:
        kind = reader.u8()
        zdo.connection = (CONNECTION_TYPES.get(kind, str(kind)), reader.i32())
    for kind in DATA_KINDS:
        if flags & _KIND_FLAGS[kind]:
            count = reader.num_items() if version >= NUM_ITEMS_VERSION else reader.u8()
            read_value = _READERS[kind]
            zdo.data[kind] = {reader.i32(): read_value(reader) for _ in range(count)}
    return zdo


@dataclass(frozen=True)
class ChunkInfo:
    """One entry of the `.chunks` file."""

    chunk: int
    size: int
    version: int
    zdos: int

    @property
    def file_name(self) -> str:
        """The chunk's file name (ChunkSaveMapping.GetChunkFilename)."""
        return f"{self.chunk >> 8:02x}_{self.chunk & 0xFF:02x}__{self.size}_{self.version}.chunk"


def read_chunk_index(data: bytes) -> tuple[int, list[ChunkInfo]]:
    """Read a `.chunks` file: the total ZDO count and the chunk files of this save."""
    reader = Reader(data)
    reader.u16()
    total = reader.i32()
    count = reader.i32()
    chunks = [ChunkInfo(reader.u16(), reader.u8(), reader.u32(), reader.i32()) for _ in range(count)]
    return total, chunks


def read_chunk(data: bytes, name: str = "") -> list[Zdo]:
    """Read every ZDO in a `.chunk` file."""
    reader = Reader(data)
    version = reader.i16()
    count = reader.i32()
    zdos = [read_zdo(reader, version) for _ in range(count)]
    for zdo in zdos:
        zdo.chunk = name
    return zdos


@dataclass
class Location:
    """A location instance (dungeon, altar, village, ...)."""

    prefab: int
    position: Vector
    placed: bool


@dataclass
class WorldMain:
    """What the `.db2` file holds, as far as it is read here."""

    version: int
    net_time: float
    generated_zones: int = 0
    location_version: int = 0
    global_keys: list[str] = field(default_factory=list)
    locations_generated: bool = False
    locations: list[Location] = field(default_factory=list)

    @property
    def day(self) -> int:
        """The in-game day (EnvMan.GetDay)."""
        return int(self.net_time // DAY_LENGTH_SECONDS)


def read_main(data: bytes) -> WorldMain:
    """Read a `.db2` file's version, net time and ZoneSystem block (ZNet.LoadWorld, ZoneSystem.Load).

    Raises:
        WorldSaveError: If the version is older than the chunked format.
    """
    reader = Reader(data)
    version = reader.i32()
    if version < CHUNKED_SAVE_VERSION:
        msg = f"World version {version} isn't the chunked format (40+)."
        raise WorldSaveError(msg)
    main = WorldMain(version=version, net_time=reader.f64())
    zone = Reader(gzip.decompress(reader.byte_array()))
    main.generated_zones = zone.i32()
    zone.pos += 4 * main.generated_zones
    main.location_version = zone.i32()
    main.global_keys = [zone.string() for _ in range(zone.i32())]
    main.locations_generated = zone.boolean()
    main.locations = [Location(zone.i32(), zone.vector3(), zone.boolean()) for _ in range(zone.i32())]
    return main


@dataclass
class WorldSave:
    """One complete save of a world."""

    folder: Path
    number: int

    def path(self, extension: str) -> Path:
        """The `_main.<N>.<extension>` file."""
        return self.folder / f"_main.{self.number}.{extension}"

    def main(self) -> WorldMain:
        """Read the `.db2` file."""
        return read_main(self.path("db2").read_bytes())

    def chunks(self) -> tuple[int, list[ChunkInfo]]:
        """Read the `.chunks` file."""
        return read_chunk_index(self.path("chunks").read_bytes())

    def zdos(self) -> Iterator[Zdo]:
        """Every saved object, chunk by chunk.

        Raises:
            WorldSaveError: If a listed chunk file is missing.
        """
        for info in self.chunks()[1]:
            path = self.folder / info.file_name
            if not path.is_file():
                msg = f"{path} is listed in {self.path('chunks').name} but missing."
                raise WorldSaveError(msg)
            yield from read_chunk(path.read_bytes(), info.file_name)


def save_numbers(folder: Path) -> list[int]:
    """The complete saves (those with an `.ok` file) in a world folder, oldest first."""
    if not folder.is_dir():
        return []
    return sorted(int(m.group(1)) for p in folder.iterdir() if (m := _MAIN.match(p.name)))


def default_worlds_dirs() -> list[Path]:
    """Where the game keeps worlds on Linux: worlds_local, then Steam Cloud's folder for each Steam user."""
    home = Path.home()
    dirs = [home / ".config/unity3d/IronGate/Valheim/worlds_local"]
    dirs += sorted((home / ".local/share/Steam/userdata").glob("*/892970/remote/worlds"))
    return dirs


def list_worlds(worlds_dirs: list[Path]) -> list[tuple[str, Path, int]]:
    """Every world folder with a complete save: (name, folder, latest save number)."""
    found = []
    for worlds_dir in worlds_dirs:
        if not worlds_dir.is_dir():
            continue
        for folder in sorted(worlds_dir.iterdir()):
            numbers = save_numbers(folder)
            if numbers:
                found.append((folder.name, folder, numbers[-1]))
    return found


def find_save(world: str, worlds_dirs: list[Path], number: int | None = None) -> WorldSave:
    """Find a world's save by folder path or name; of several folders with that name, the newest save wins.

    Raises:
        WorldSaveError: If there's no complete save, the save number doesn't exist, or it's an old `.db` world.
    """
    given = Path(world).expanduser()
    if given.is_dir():
        if not save_numbers(given):
            msg = f"{given} has no complete save (no _main.<N>.ok file)."
            raise WorldSaveError(msg)
        folders = [given]
    else:
        folders = [d / world for d in worlds_dirs if save_numbers(d / world)]
        if not folders:
            old = [d / f"{world}.db" for d in worlds_dirs if (d / f"{world}.db").is_file()]
            hint = f" {old[0]} is an old single-file save: load it in the game once to convert it." if old else ""
            msg = f"No world '{world}' with a complete save in {', '.join(map(str, worlds_dirs))}.{hint}"
            raise WorldSaveError(msg)
    folder = max(folders, key=lambda f: WorldSave(f, save_numbers(f)[-1]).path("ok").stat().st_mtime_ns)
    numbers = save_numbers(folder)
    if number is None:
        return WorldSave(folder, numbers[-1])
    if number not in numbers:
        msg = f"{folder} has no save {number}; it has {', '.join(map(str, numbers))}."
        raise WorldSaveError(msg)
    return WorldSave(folder, number)
