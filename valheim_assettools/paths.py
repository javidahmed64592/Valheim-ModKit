"""Locate the Valheim install and the folders the tools read from and write to."""

import os
from dataclasses import dataclass
from pathlib import Path

VALHEIM_DIR_ENV = "VALHEIM_DIR"
CACHE_DIR_NAME = "valheim-asset-tools"
DEFAULT_OUTPUT_DIR = Path("out")


class GameNotFoundError(FileNotFoundError):
    """Raised when the Valheim install can't be found or doesn't look like one."""


@dataclass(frozen=True)
class GamePaths:
    """Paths inside a Valheim install that the tools read from."""

    game_dir: Path

    @property
    def data_dir(self) -> Path:
        """The `valheim_Data` folder."""
        return self.game_dir / "valheim_Data"

    @property
    def softref_dir(self) -> Path:
        """The folder holding the SoftRef manifests and bundles."""
        return self.data_dir / "StreamingAssets" / "SoftRef"

    @property
    def bundles_dir(self) -> Path:
        """The folder holding the asset bundles, named by hash."""
        return self.softref_dir / "Bundles"

    @property
    def manifest_extended(self) -> Path:
        """The text manifest listing bundle dependencies and every asset's bundle."""
        return self.softref_dir / "manifest_extended"

    @property
    def hash_file(self) -> Path:
        """A small file that changes whenever the bundles are rebuilt (i.e. on game updates)."""
        return self.softref_dir / "hash"

    @property
    def globalgamemanagers(self) -> Path:
        """The file holding the tag and layer names."""
        return self.data_dir / "globalgamemanagers"

    @property
    def resources_assets(self) -> Path:
        """The file holding the localisation CSVs and their load order."""
        return self.data_dir / "resources.assets"

    def bundle(self, name: str) -> Path:
        """Return the path of a bundle by its hash name."""
        return self.bundles_dir / name

    def content_hash(self) -> str:
        """Return a short string that changes whenever the game's bundles change."""
        if self.hash_file.is_file():
            return self.hash_file.read_bytes().hex()
        return str(self.manifest_extended.stat().st_mtime_ns)

    @classmethod
    def resolve(cls, game_dir: Path | None = None) -> "GamePaths":
        """Find the Valheim install from the argument or the `VALHEIM_DIR` environment variable.

        Args:
            game_dir: The Valheim install folder. Falls back to `$VALHEIM_DIR` when not given.

        Returns:
            The paths inside that install.

        Raises:
            GameNotFoundError: If no folder was given or it has no SoftRef manifest.
        """
        if game_dir is None:
            env_value = os.environ.get(VALHEIM_DIR_ENV)
            if not env_value:
                msg = f"Pass --game-dir or set {VALHEIM_DIR_ENV} to the Valheim install folder."
                raise GameNotFoundError(msg)
            game_dir = Path(env_value)

        paths = cls(game_dir.expanduser())
        if not paths.manifest_extended.is_file():
            msg = f"{paths.game_dir} doesn't look like a Valheim install: {paths.manifest_extended} is missing."
            raise GameNotFoundError(msg)
        return paths


def cache_dir() -> Path:
    """Return the folder for caches (the CAB index), following `XDG_CACHE_HOME`."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / CACHE_DIR_NAME
