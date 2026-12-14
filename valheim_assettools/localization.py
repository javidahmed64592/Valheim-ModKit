"""Read Valheim's localisation tables: what each `$token` shows in a language, as the game resolves it.

The game keeps its translations in CSV TextAssets inside `resources.assets`. A `LocalizationSettings`
MonoBehaviour lists them in load order, and `Localization.SetupLanguage` loads every one of them in turn,
so a key in a later file replaces the same key in an earlier one. The parsing here follows
`Localization.LoadCSV` and `DoQuoteLineSplit` (assembly_guiutils), quirks included.
"""

import re
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import UnityPy

from valheim_assettools.paths import GamePaths

SETTINGS_CLASS = "LocalizationSettings"
DEFAULT_LANGUAGE = "English"
_BOM = "﻿"
_PPTR = struct.Struct("<iq")


class LocalizationError(LookupError):
    """Raised when the localisation files can't be found or don't name the language."""


@dataclass(frozen=True)
class LocalizationFile:
    """One CSV TextAsset, in the game's load order."""

    name: str
    text: str


@dataclass(frozen=True)
class Entry:
    """A token's text in one language, and the file that set it."""

    key: str
    text: str
    source: str

    @property
    def token(self) -> str:
        """The key as mods and prefabs write it, with the `$` in front."""
        return f"${self.key}"


def _align4(offset: int) -> int:
    return (offset + 3) & ~3


def read_load_order(raw: bytes) -> list[tuple[int, int]]:
    """Read the ordered list of CSV references from a LocalizationSettings MonoBehaviour's raw bytes.

    Layout: m_GameObject PPtr, m_Enabled (4 bytes with padding), m_Script PPtr, m_Name (aligned
    string), then `List<TextAsset> m_localizations` as a count and that many PPtrs.

    Args:
        raw: The MonoBehaviour's serialized data.

    Returns:
        Each entry's (file id, path id); file id 0 means the same assets file.
    """
    offset = _PPTR.size + 4 + _PPTR.size
    (name_length,) = struct.unpack_from("<i", raw, offset)
    offset = _align4(offset + 4 + name_length)
    (count,) = struct.unpack_from("<i", raw, offset)
    offset += 4
    return [_PPTR.unpack_from(raw, offset + i * _PPTR.size) for i in range(count)]


def split_rows(text: str) -> list[list[str]]:
    r"""Split CSV text into rows of cells the way `Localization.DoQuoteLineSplit` does.

    A `"` toggles quoting and `""` inside quotes is a literal quote; commas and newlines inside quotes
    are kept. `\\r` is never stripped, and the text after the last newline is always a final row.
    """
    rows: list[list[str]] = []
    row: list[str] = []
    cell: list[str] = []
    quoted = False
    i = 0
    while i < len(text):
        char = text[i]
        i += 1
        if char == '"':
            if quoted and i < len(text) and text[i] == '"':
                cell.append('"')
                i += 1
            else:
                quoted = not quoted
        elif char == "," and not quoted:
            row.append("".join(cell))
            cell = []
        elif char == "\n" and not quoted:
            row.append("".join(cell))
            cell = []
            rows.append(row)
            row = []
        else:
            cell.append(char)
    row.append("".join(cell))
    rows.append(row)
    return rows


def _strip_citations(cell: str) -> str:
    if cell.startswith('"'):
        cell = cell[1:]
        if cell.endswith('"'):
            cell = cell[:-1]
    return cell


def _header_and_body(text: str) -> tuple[list[str], str]:
    text = text.removeprefix(_BOM)
    header, _, body = text.partition("\n")
    # StringReader.ReadLine drops the line ending; the header is split on bare commas.
    return [_strip_citations(cell) for cell in header.removesuffix("\r").split(",")], body


def file_languages(text: str) -> list[str]:
    """Return the languages a CSV file has columns for."""
    header, _ = _header_and_body(text)
    return [name for name in header[1:] if name]


def parse_csv(text: str, language: str) -> list[tuple[str, str]] | None:
    """Read one CSV file's (key, text) pairs for a language, the way `Localization.LoadCSV` does.

    Rows whose key is empty or starts with `//` are skipped, as are rows too short to reach the
    language's column. An empty cell falls back to the English column.

    Returns:
        The pairs in file order, or None if the file has no column for the language.
    """
    header, body = _header_and_body(text)
    if language not in header:
        return None
    column = header.index(language)
    pairs = []
    for row in split_rows(body):
        key = row[0]
        if not key or key.startswith("//") or len(row) <= column:
            continue
        value = row[column].strip()
        if not value or value[0] == "\r":
            value = row[1]
        pairs.append((key, value))
    return pairs


def build_table(files: Iterable[LocalizationFile], language: str = DEFAULT_LANGUAGE) -> dict[str, Entry]:
    """Merge the files in load order, later keys replacing earlier ones, as `SetupLanguage` does.

    Raises:
        LocalizationError: If no file has a column for the language.
    """
    table: dict[str, Entry] = {}
    found = False
    for file in files:
        pairs = parse_csv(file.text, language)
        if pairs is None:
            continue
        found = True
        for key, text in pairs:
            table.pop(key, None)
            table[key] = Entry(key, text, file.name)
    if not found:
        msg = f"No localisation file has a '{language}' column."
        raise LocalizationError(msg)
    return table


def _text(script: Any) -> str:  # noqa: ANN401
    return script.decode("utf-8", errors="replace") if isinstance(script, bytes) else str(script)


def _script_class(reader: Any) -> str | None:  # noqa: ANN401
    script = reader.read(check_read=False).m_Script
    return script.read().m_ClassName if script else None


def load_files(paths: GamePaths) -> list[LocalizationFile]:
    """Read the localisation CSVs from `resources.assets`, in the order the game loads them.

    Raises:
        LocalizationError: If the file or its LocalizationSettings can't be found.
    """
    resources = paths.resources_assets
    if not resources.is_file():
        msg = f"{resources} not found."
        raise LocalizationError(msg)
    environment = UnityPy.load(str(resources))
    texts: dict[int, Any] = {}
    settings = None
    for reader in environment.objects:
        if reader.type.name == "TextAsset":
            texts[reader.path_id] = reader
        elif reader.type.name == "MonoBehaviour" and settings is None and _script_class(reader) == SETTINGS_CLASS:
            settings = reader
    if settings is None:
        msg = f"No {SETTINGS_CLASS} in {resources}."
        raise LocalizationError(msg)
    files = []
    for file_id, path_id in read_load_order(settings.get_raw_data()):
        if file_id != 0 or path_id not in texts:
            msg = f"{SETTINGS_CLASS} lists a file outside {resources.name} (file {file_id}, path {path_id})."
            raise LocalizationError(msg)
        asset = texts[path_id].read()
        files.append(LocalizationFile(asset.m_Name, _text(asset.m_Script)))
    return files


def normalise_key(token: str) -> str:
    """Turn `$piece_workbench` or `piece_workbench` into the table's key."""
    return token.strip().removeprefix("$")


def search(
    table: dict[str, Entry],
    *,
    key: str | None = None,
    text: str | None = None,
) -> list[Entry]:
    """Return the entries whose key and text match the given regular expressions (case-insensitive)."""
    key_pattern = re.compile(key.removeprefix("$"), re.IGNORECASE) if key else None
    text_pattern = re.compile(text, re.IGNORECASE) if text else None
    return [
        entry
        for entry in table.values()
        if (key_pattern is None or key_pattern.search(entry.key))
        and (text_pattern is None or text_pattern.search(entry.text))
    ]


def entry_json(entry: Entry, *, source: bool) -> dict[str, str]:
    """An entry as JSON, with its source file when asked."""
    data = {"token": entry.token, "text": entry.text}
    if source:
        data["source"] = entry.source
    return data


def format_entry(entry: Entry, *, source: bool) -> str:
    r"""One line per entry: `$token = text`; newlines in the text are shown as `\\n`."""
    shown = entry.text.replace("\r", "").replace("\n", "\\n")
    suffix = f"  [{entry.source}]" if source else ""
    return f"{entry.token} = {shown}{suffix}"


def all_languages(files: Iterable[LocalizationFile]) -> list[str]:
    """Every language any file has a column for, in first-seen order."""
    seen: dict[str, None] = {}
    for file in files:
        for language in file_languages(file.text):
            seen.setdefault(language)
    return list(seen)
