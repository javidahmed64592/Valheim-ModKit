"""Name, filter and print what a world save holds (for the `world` command)."""

import base64
import json
import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from valheim_assettools.analysis import iter_script_components
from valheim_assettools.hashnames import HashNames, literals_in, translation_names
from valheim_assettools.paths import cache_dir
from valheim_assettools.worldsave import ChunkInfo, Location, WorldMain, WorldSave, Zdo

# The bundle holding _GameMain (ZoneSystem) and the LocationList prefabs.
LOCATIONS_BUNDLE = "d59cfac"
LOCATION_CLASSES = ("ZoneSystem", "LocationList")
TEXT_LIMIT = 120


def location_names(environment: Any) -> set[str]:  # noqa: ANN401
    """Every location's prefab name (and display name) from the loaded ZoneSystem and LocationList components."""
    names: set[str] = set()
    for class_name in LOCATION_CLASSES:
        for reader in iter_script_components(environment, class_name):
            for location in reader.read_typetree().get("m_locations", []):
                names.update(name for name in (location.get("m_prefabName"), location.get("m_name")) if name)
    return names


def game_names(game: Any) -> list[str]:  # noqa: ANN401
    """Prefab and location names from the game, cached per game version (reading locations loads a bundle)."""
    cache_file = cache_dir() / f"world-names-{game.paths.content_hash()}.json"
    if cache_file.is_file():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    names = {asset.name for asset in game.manifest.assets if asset.extension == ".prefab"}
    names |= location_names(game.load(LOCATIONS_BUNDLE))
    result = sorted(names)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(result, indent=0), encoding="utf-8")
    return result


def build_names(game: Any, source_dirs: Iterable[Path]) -> HashNames:  # noqa: ANN401
    """Names for prefabs, locations and data keys: the game's, then string literals and translations in the code."""
    names = HashNames(game_names(game))
    source_dirs = list(source_dirs)
    names.add(sorted(literals_in(source_dirs)), zdoid_keys=True)
    names.add(sorted(translation_names(source_dirs)))
    return names


@dataclass(frozen=True)
class Filters:
    """Which objects or locations to show."""

    prefab: str | None = None
    key: str | None = None
    near: tuple[float, float] | None = None
    radius: float = 32.0

    @property
    def active(self) -> bool:
        """Whether any filter is set."""
        return bool(self.prefab or self.key or self.near)

    def distance(self, position: tuple[float, ...]) -> float:
        """Horizontal distance from `near` (0 without it)."""
        if self.near is None:
            return 0.0
        return math.hypot(position[0] - self.near[0], position[2] - self.near[1])


def filter_zdos(zdos: Iterable[Zdo], filters: Filters, names: HashNames) -> list[Zdo]:
    """The objects matching every filter, nearest first when `near` is set."""
    prefab = re.compile(filters.prefab, re.IGNORECASE) if filters.prefab else None
    key = re.compile(filters.key, re.IGNORECASE) if filters.key else None
    found = [
        zdo
        for zdo in zdos
        if (prefab is None or prefab.search(names.name(zdo.prefab)))
        and (key is None or any(key.search(names.name(k)) for k in zdo.keys()))
        and (filters.near is None or filters.distance(zdo.position) <= filters.radius)
    ]
    if filters.near is not None:
        found.sort(key=lambda zdo: filters.distance(zdo.position))
    return found


def filter_locations(locations: Iterable[Location], filters: Filters, names: HashNames) -> list[Location]:
    """The locations matching the prefab and `near` filters, nearest first when `near` is set."""
    prefab = re.compile(filters.prefab, re.IGNORECASE) if filters.prefab else None
    found = [
        location
        for location in locations
        if (prefab is None or prefab.search(names.name(location.prefab)))
        and (filters.near is None or filters.distance(location.position) <= filters.radius)
    ]
    if filters.near is not None:
        found.sort(key=lambda location: filters.distance(location.position))
    return found


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _vector(values: Iterable[float]) -> str:
    return "(" + ", ".join(_number(v) for v in values) + ")"


def format_value(value: Any, *, full: bool = False) -> str:  # noqa: ANN401
    """A data value for text output: vectors rounded, bytes as a length, long text cut short unless `full`."""
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, tuple):
        return _vector(value)
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, str):
        text = value.replace("\r", "\\r").replace("\n", "\\n")
        if not full and len(text) > TEXT_LIMIT:
            text = f"{text[:TEXT_LIMIT]}... ({len(value)} chars)"
        return f'"{text}"'
    return str(value)


def format_zdo(zdo: Zdo, names: HashNames, *, full: bool = False, distance: float | None = None) -> str:
    """An object as a header line and one line per data value."""
    parts = [names.name(zdo.prefab), _vector(zdo.position)]
    if any(zdo.rotation):
        parts.append(f"rot {_vector(zdo.rotation)}")
    if distance is not None:
        parts.append(f"{_number(distance)} m away")
    if zdo.connection:
        parts.append(f"{zdo.connection[0]} connection")
    lines = ["  ".join(parts) + f"  [{zdo.chunk}]"]
    for kind, values in zdo.data.items():
        for key, value in sorted(values.items(), key=lambda item: names.name(item[0])):
            lines.append(f"    {kind} {names.name(key)} = {format_value(value, full=full)}")
    return "\n".join(lines)


def _json_value(value: Any) -> Any:  # noqa: ANN401
    if isinstance(value, bytes):
        return base64.b64encode(value).decode()
    if isinstance(value, tuple):
        return list(value)
    return value


def zdo_json(zdo: Zdo, names: HashNames) -> dict[str, Any]:
    """An object as JSON, keys named, bytes as base64."""
    return {
        "prefab": names.name(zdo.prefab),
        "position": list(zdo.position),
        "rotation": list(zdo.rotation),
        "persistent": zdo.persistent,
        "distant": zdo.distant,
        "type": zdo.object_type,
        "connection": {"type": zdo.connection[0], "hash": zdo.connection[1]} if zdo.connection else None,
        "chunk": zdo.chunk,
        "data": {
            kind: {names.name(key): _json_value(value) for key, value in values.items()}
            for kind, values in zdo.data.items()
        },
    }


def location_json(location: Location, names: HashNames) -> dict[str, Any]:
    """A location instance as JSON."""
    return {"prefab": names.name(location.prefab), "position": list(location.position), "placed": location.placed}


def format_location(location: Location, names: HashNames, *, distance: float | None = None) -> str:
    """A location instance as one line."""
    parts = [names.name(location.prefab), _vector(location.position), "placed" if location.placed else "not placed"]
    if distance is not None:
        parts.append(f"{_number(distance)} m away")
    return "  ".join(parts)


def count_by_prefab(zdos: Iterable[Zdo], names: HashNames) -> list[tuple[str, int]]:
    """How many objects of each prefab, most first."""
    return Counter(names.name(zdo.prefab) for zdo in zdos).most_common()


def format_counts(counts: list[tuple[str, int]]) -> str:
    """One `count  name` line per prefab."""
    return "\n".join(f"{count:>9,}  {name}" for name, count in counts)


@dataclass
class Summary:
    """The overview the `world` command prints with no filters."""

    save: WorldSave
    main: WorldMain
    chunks: list[ChunkInfo]
    total: int
    counts: list[tuple[str, int]]


def summary_json(summary: Summary, top: int) -> dict[str, Any]:
    """The overview as JSON."""
    main = summary.main
    return {
        "folder": str(summary.save.folder),
        "save": summary.save.number,
        "version": main.version,
        "net_time": main.net_time,
        "day": main.day,
        "objects": summary.total,
        "chunk_files": [info.file_name for info in summary.chunks],
        "global_keys": main.global_keys,
        "generated_zones": main.generated_zones,
        "locations": len(main.locations),
        "locations_placed": sum(location.placed for location in main.locations),
        "most_common": dict(summary.counts[:top]),
    }


def format_summary(summary: Summary, top: int) -> str:
    """The overview as text."""
    main = summary.main
    placed = sum(location.placed for location in main.locations)
    lines = [
        f"World: {summary.save.folder.name}  ({summary.save.folder})",
        f"Save {summary.save.number}, world version {main.version}",
        f"Day {main.day}  (net time {main.net_time:,.0f} s)",
        f"Objects: {summary.total:,} in {len(summary.chunks)} chunk files",
        f"Global keys: {', '.join(sorted(main.global_keys)) or 'none'}",
        f"Locations: {len(main.locations):,} ({placed:,} placed); {main.generated_zones:,} zones generated",
        f"Most common objects (top {top}):",
        format_counts(summary.counts[:top]),
    ]
    return "\n".join(lines)
