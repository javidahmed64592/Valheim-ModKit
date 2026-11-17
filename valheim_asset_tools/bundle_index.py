"""Map the `CAB-...` files inside each bundle to the bundle's file name.

Objects in one bundle point at objects in another by CAB name (for example every MonoBehaviour points at
its MonoScript in a separate bundle). Valheim names its bundle files by hash, so UnityPy can't find the
right file on its own. This reads only each bundle's small directory block (not the data) to build the
map, and caches it until the game's bundles change.
"""

import json
import logging
import struct
from pathlib import Path
from typing import BinaryIO

from UnityPy.helpers.CompressionHelper import DECOMPRESSION_MAP

from valheim_asset_tools.paths import GamePaths, cache_dir

logger = logging.getLogger(__name__)

UNITYFS_SIGNATURE = b"UnityFS"
COMPRESSION_MASK = 0x3F
BLOCKS_INFO_AT_END = 0x80
ALIGNED_HEADER_VERSION = 7
HASH_SIZE = 16
BLOCK_INFO_SIZE = 10
NODE_FIXED_SIZE = 20


class BundleFormatError(ValueError):
    """Raised when a file isn't a UnityFS bundle this reader understands."""


def _read_cstring(stream: BinaryIO) -> bytes:
    data = bytearray()
    while (byte := stream.read(1)) not in (b"", b"\0"):
        data += byte
    return bytes(data)


def parse_blocks_info(data: bytes) -> list[str]:
    """Return the node paths listed in a decompressed UnityFS blocks-info block."""
    offset = HASH_SIZE
    (block_count,) = struct.unpack_from(">i", data, offset)
    offset += 4 + block_count * BLOCK_INFO_SIZE
    (node_count,) = struct.unpack_from(">i", data, offset)
    offset += 4

    nodes = []
    for _ in range(node_count):
        offset += NODE_FIXED_SIZE
        end = data.index(b"\0", offset)
        nodes.append(data[offset:end].decode("utf-8"))
        offset = end + 1
    return nodes


def read_bundle_directory(path: Path) -> list[str]:
    """Read the names of the files inside a UnityFS bundle without decompressing its data.

    Args:
        path: The bundle file.

    Returns:
        The paths of the files inside the bundle, e.g. `CAB-f78add41ea118a2fa5f83cc81e6280d1`.

    Raises:
        BundleFormatError: If the file isn't a UnityFS bundle.
    """
    with path.open("rb") as stream:
        signature = _read_cstring(stream)
        if signature != UNITYFS_SIGNATURE:
            msg = f"{path} is not a UnityFS bundle (signature {signature!r})."
            raise BundleFormatError(msg)

        (version,) = struct.unpack(">I", stream.read(4))
        _read_cstring(stream)  # player version
        _read_cstring(stream)  # engine version
        _size, compressed, uncompressed, flags = struct.unpack(">qIII", stream.read(20))

        if version >= ALIGNED_HEADER_VERSION:
            stream.seek((stream.tell() + 15) // 16 * 16)
        if flags & BLOCKS_INFO_AT_END:
            stream.seek(-compressed, 2)
        raw = stream.read(compressed)

    decompress = DECOMPRESSION_MAP.get(flags & COMPRESSION_MASK)
    if decompress is None:
        msg = f"{path} uses an unsupported compression type {flags & COMPRESSION_MASK}."
        raise BundleFormatError(msg)
    return parse_blocks_info(bytes(decompress(raw, uncompressed)))


def build_cab_index(bundles_dir: Path) -> dict[str, str]:
    """Map every lower-case CAB name to the bundle file holding it.

    Args:
        bundles_dir: The folder of bundles.

    Returns:
        CAB name (lower case, without `.resS` resources) to bundle file name.
    """
    index: dict[str, str] = {}
    for bundle in sorted(bundles_dir.iterdir()):
        if not bundle.is_file():
            continue
        try:
            nodes = read_bundle_directory(bundle)
        except (BundleFormatError, OSError, struct.error, ValueError) as error:
            logger.warning("Skipping %s: %s", bundle.name, error)
            continue
        for node in nodes:
            index[node.lower()] = bundle.name
    return index


def load_cab_index(paths: GamePaths, *, rebuild: bool = False) -> dict[str, str]:
    """Return the CAB index, building and caching it on first use or after a game update.

    Args:
        paths: The game paths.
        rebuild: Ignore any cached index and build it again.

    Returns:
        CAB name (lower case) to bundle file name.
    """
    cache_file = cache_dir() / f"cab-index-{paths.content_hash()}.json"
    if cache_file.is_file() and not rebuild:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    logger.info("Indexing bundles in %s (only needed once per game version)...", paths.bundles_dir)
    index = build_cab_index(paths.bundles_dir)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(index, indent=0, sort_keys=True), encoding="utf-8")
    return index
