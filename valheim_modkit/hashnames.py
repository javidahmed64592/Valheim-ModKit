"""Turn the game's string hashes (prefab names, ZDO data keys, location names) back into names.

The game stores names as `string.GetStableHashCode()` (assembly_utils StringExtensionMethods). A hash can't be
reversed, so we hash every name we can find and look the hash up: prefab names from the asset manifest, and
every string literal in the decompiled game code and in the mod repositories (ZDOVars keys, RPC names, mod keys).
"""

import json
import re
from collections.abc import Iterable
from pathlib import Path

_MASK = 0xFFFFFFFF
_SKIP_DIRS = {"bin", "obj", ".git"}
_LITERAL = re.compile(r'"((?:[^"\\\n]|\\.){1,80})"')
# Mods name pieces and items `<prefix><prefab name>` in their translations, also when the name is built at runtime.
TRANSLATION_PREFIXES = ("piece_", "item_")
# GetHashZDOID stores a ZDOID under two int/long keys: name + "_u" (user) and name + "_i" (id).
ZDOID_SUFFIXES = ("_u", "_i")


def _signed(value: int) -> int:
    value &= _MASK
    return value - (1 << 32) if value & 0x80000000 else value


def stable_hash(text: str) -> int:
    """The game's `GetStableHashCode`: two interleaved djb2-xor hashes over UTF-16 code units, wrapping at 32 bits."""
    units = text.encode("utf-16-le")
    chars = [int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
    first = second = 5381
    i = 0
    while i < len(chars) and chars[i] != 0:
        first = ((first << 5) + first ^ chars[i]) & _MASK
        if i == len(chars) - 1 or chars[i + 1] == 0:
            break
        second = ((second << 5) + second ^ chars[i + 1]) & _MASK
        i += 2
    return _signed(first + second * 1566083941)


def literals_in(folders: Iterable[Path]) -> set[str]:
    """Every short string literal in the C# files under these folders (bin, obj and .git skipped)."""
    found: set[str] = set()
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.rglob("*.cs"):
            if _SKIP_DIRS.intersection(path.relative_to(folder).parts):
                continue
            found.update(_LITERAL.findall(path.read_text(encoding="utf-8", errors="replace")))
    return found


def translation_names(folders: Iterable[Path]) -> set[str]:
    """The keys of the mods' `Translations/English.json` files, and each key without a piece/item prefix."""
    found: set[str] = set()
    for folder in folders:
        for path in folder.glob("**/Translations/English.json"):
            if _SKIP_DIRS.intersection(path.relative_to(folder).parts):
                continue
            try:
                keys = json.loads(path.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            for key in keys if isinstance(keys, dict) else ():
                found.add(key)
                found.update(key.removeprefix(prefix) for prefix in TRANSLATION_PREFIXES if key.startswith(prefix))
    return found


class HashNames:
    """A hash-to-name table; unknown hashes show as `#<hash>`."""

    def __init__(self, names: Iterable[str] = ()) -> None:
        """Start the table with these names."""
        self._names: dict[int, str] = {}
        self.add(names)

    def add(self, names: Iterable[str], *, zdoid_keys: bool = False) -> None:
        """Add names; with `zdoid_keys`, also each name's `_u`/`_i` ZDOID key pair."""
        for name in names:
            self._names.setdefault(stable_hash(name), name)
            if zdoid_keys:
                for suffix in ZDOID_SUFFIXES:
                    self._names.setdefault(stable_hash(name + suffix), name + suffix)

    def name(self, value: int) -> str:
        """The name for a hash, or `#<hash>` if it isn't known."""
        return self._names.get(value, f"#{value}")

    def known(self, value: int) -> bool:
        """Whether the hash has a name."""
        return value in self._names

    def __len__(self) -> int:
        """How many names the table holds."""
        return len(self._names)
