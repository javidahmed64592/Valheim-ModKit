"""A UnityPy environment that loads Valheim's bundles and resolves references between them on demand."""

import logging
from functools import cached_property
from typing import Any

import UnityPy
from UnityPy.environment import simplify_name

from valheim_asset_tools.bundle_index import load_cab_index
from valheim_asset_tools.manifest import AssetLocation, Manifest
from valheim_asset_tools.paths import GamePaths
from valheim_asset_tools.prefab import BUILTIN_TAGS

logger = logging.getLogger(__name__)

CUSTOM_TAG_START = 20000


class GameEnvironment(UnityPy.Environment):
    """UnityPy environment that finds a referenced CAB's bundle through the CAB index.

    Only the bundles you ask for are listed in `objects`. Bundles holding referenced objects (scripts,
    materials, textures) are loaded the first time something points into them.
    """

    def __init__(self, paths: GamePaths, cab_index: dict[str, str]) -> None:
        """Create an empty environment for a Valheim install.

        Args:
            paths: The game paths.
            cab_index: CAB name (lower case) to bundle file name, from `load_cab_index`.
        """
        super().__init__(path=str(paths.bundles_dir))
        self.game_paths = paths
        self.cab_index = cab_index
        self.loaded_bundles: set[str] = set()

    def load_bundle(self, name: str, *, is_dependency: bool = False) -> None:
        """Load a bundle by its hash name, once."""
        if name in self.loaded_bundles:
            return
        logger.debug("Loading bundle %s", name)
        self.load_file(str(self.game_paths.bundle(name)), is_dependency=is_dependency)
        self.loaded_bundles.add(name)

    def find_file(self, name: str, is_dependency: bool = True) -> Any:  # noqa: ANN401, FBT001, FBT002
        """Return the CAB with this name, loading the bundle that holds it if needed.

        Args:
            name: The CAB name, e.g. `CAB-f78add41ea118a2fa5f83cc81e6280d1`.
            is_dependency: Whether a newly loaded bundle is a dependency (kept out of `objects`).

        Returns:
            The loaded serialized file.

        Raises:
            FileNotFoundError: If no bundle holds that CAB.
        """
        if cab := self.get_cab(name):
            return cab
        bundle = self.cab_index.get(simplify_name(name))
        if bundle is None:
            # Unity's built-in files ("unity default resources", "unity_builtin_extra") aren't bundles.
            for folder in (self.game_paths.data_dir / "Resources", self.game_paths.data_dir):
                builtin = folder / name.rsplit("/", 1)[-1]
                if builtin.is_file():
                    return self.load_file(str(builtin), name=name, is_dependency=is_dependency)
            msg = f"No bundle holds {name}."
            raise FileNotFoundError(msg)
        self.load_bundle(bundle, is_dependency=is_dependency)
        if cab := self.get_cab(name):
            return cab
        msg = f"Bundle {bundle} was loaded but has no {name}."
        raise FileNotFoundError(msg)


class Game:
    """Entry point for reading the game: the manifest, the CAB index and loaded bundles."""

    def __init__(self, paths: GamePaths) -> None:
        """Open a Valheim install.

        Args:
            paths: The game paths.
        """
        self.paths = paths
        self.manifest = Manifest.from_file(paths.manifest_extended)
        self.environment = GameEnvironment(paths, load_cab_index(paths))

    def load(self, bundle: str) -> GameEnvironment:
        """Load a bundle so its objects are listed in `environment.objects`."""
        self.environment.load_bundle(bundle)
        return self.environment

    def find_asset(self, location: AssetLocation) -> Any:  # noqa: ANN401
        """Load an asset's bundle and return the asset's object reader.

        Args:
            location: The asset, from the manifest.

        Returns:
            The UnityPy object reader for the asset (for a prefab, its root GameObject).

        Raises:
            KeyError: If the bundle doesn't list the asset in its container.
        """
        self.load(location.bundle)
        wanted = location.path.lower()
        for path, pointer in self._containers.items():
            if path == wanted:
                return pointer.deref()
        msg = f"{location.path} is not in bundle {location.bundle}."
        raise KeyError(msg)

    @property
    def _containers(self) -> dict[str, Any]:
        containers: dict[str, Any] = {}
        for obj in self.environment.objects:
            if obj.type.name == "AssetBundle":
                bundle = obj.read()
                for path, info in bundle.m_Container:
                    containers.setdefault(path.lower(), info.asset)
        return containers

    @cached_property
    def tag_names(self) -> dict[int, str]:
        """Map tag numbers to names (custom tags start at 20000, e.g. 20000 is `snappoint`)."""
        return {**BUILTIN_TAGS, **{CUSTOM_TAG_START + i: tag for i, tag in enumerate(self._tag_manager["tags"])}}

    @cached_property
    def layer_names(self) -> dict[int, str]:
        """Map layer numbers to names (e.g. 10 is `piece`)."""
        return {i: layer for i, layer in enumerate(self._tag_manager["layers"]) if layer}

    @cached_property
    def _tag_manager(self) -> dict[str, Any]:
        environment = UnityPy.load(str(self.paths.globalgamemanagers))
        for obj in environment.objects:
            if obj.type.name == "TagManager":
                return obj.read_typetree()
        return {"tags": [], "layers": []}
