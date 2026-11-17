"""Parse the SoftRef `manifest_extended` file, which maps every asset path to the bundle holding it."""

import difflib
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ASSET_ID_PREFIX = "- asset ID:"
BUNDLE_PREFIX = "bundle:"
PATH_PREFIX = "path in bundle:"
DEPENDENCY_SECTION = "bundle dependencies:"
ASSET_SECTION = "asset locations:"


class AssetNotFoundError(LookupError):
    """Raised when no asset matches a name."""


@dataclass(frozen=True)
class AssetLocation:
    """One asset listed in the manifest."""

    asset_id: str
    bundle: str
    path: str

    @property
    def name(self) -> str:
        """The file name without folders or extension, e.g. `wood_beam` (usually the prefab's name)."""
        return PurePosixPath(self.path).stem

    @property
    def extension(self) -> str:
        """The lower-case extension including the dot, e.g. `.prefab`."""
        return PurePosixPath(self.path).suffix.lower()


def _value(line: str, prefix: str) -> str:
    return line.split(prefix, 1)[1].strip()


def parse_manifest(text: str) -> tuple[dict[str, list[str]], list[AssetLocation]]:
    """Parse the manifest text into bundle dependencies and asset locations.

    Args:
        text: The contents of `manifest_extended`.

    Returns:
        A map of bundle name to the bundles it depends on, and every asset location.
    """
    dependencies: dict[str, list[str]] = {}
    assets: list[AssetLocation] = []
    section = ""
    current_bundle = ""
    asset_id = ""
    bundle = ""

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped in (DEPENDENCY_SECTION, ASSET_SECTION):
            section = stripped
            continue

        if section == DEPENDENCY_SECTION:
            if stripped.startswith("- " + BUNDLE_PREFIX):
                current_bundle = _value(stripped, BUNDLE_PREFIX)
                dependencies[current_bundle] = []
            elif stripped.startswith("- ") and current_bundle:
                dependencies[current_bundle].append(stripped[2:].strip())
        elif section == ASSET_SECTION:
            if stripped.startswith(ASSET_ID_PREFIX):
                asset_id = _value(stripped, ASSET_ID_PREFIX)
            elif stripped.startswith(BUNDLE_PREFIX):
                bundle = _value(stripped, BUNDLE_PREFIX)
            elif stripped.startswith(PATH_PREFIX):
                assets.append(AssetLocation(asset_id, bundle, _value(stripped, PATH_PREFIX)))

    return dependencies, assets


class Manifest:
    """Look up assets and bundle dependencies."""

    def __init__(self, dependencies: dict[str, list[str]], assets: list[AssetLocation]) -> None:
        """Create a manifest from parsed data.

        Args:
            dependencies: Bundle name to the bundles it depends on.
            assets: Every asset location.
        """
        self.dependencies = dependencies
        self.assets = assets

    @classmethod
    def from_file(cls, path: Path) -> "Manifest":
        """Read and parse a `manifest_extended` file."""
        return cls(*parse_manifest(path.read_text(encoding="utf-8-sig", errors="replace")))

    def search(self, pattern: str, extension: str | None = None) -> list[AssetLocation]:
        """Find assets whose path matches a regular expression (case-insensitive).

        Args:
            pattern: A regular expression searched for anywhere in the asset path.
            extension: Only return assets with this extension, e.g. `.prefab`.

        Returns:
            The matching assets, sorted by path.
        """
        regex = re.compile(pattern, re.IGNORECASE)
        wanted = extension.lower() if extension else None
        matches = [a for a in self.assets if regex.search(a.path) and (wanted is None or a.extension == wanted)]
        return sorted(matches, key=lambda a: a.path.lower())

    def find_prefab(self, name: str) -> AssetLocation:
        """Find a prefab by its name (case-insensitive), or by its full path in the bundle.

        Args:
            name: The prefab name, e.g. `woodiron_beam`, or a path ending in `.prefab`.

        Returns:
            The prefab's location. A prefab under `GameElements` is preferred when names clash.

        Raises:
            AssetNotFoundError: If no prefab has that name. The message suggests close matches.
        """
        wanted = name.lower()
        prefabs = [a for a in self.assets if a.extension == ".prefab"]
        matches = [a for a in prefabs if wanted in (a.name.lower(), a.path.lower())]
        if not matches:
            names = sorted({a.name for a in prefabs})
            close = difflib.get_close_matches(name, names, n=5, cutoff=0.6)
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            msg = f"No prefab named '{name}'.{hint}"
            raise AssetNotFoundError(msg)
        return sorted(matches, key=lambda a: ("/GameElements/" not in a.path, a.path))[0]

    def dependencies_of(self, bundle: str) -> list[str]:
        """Return the bundles a bundle depends on."""
        return self.dependencies.get(bundle, [])
