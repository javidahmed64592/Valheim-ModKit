"""Tests for reading the game's localisation CSVs and the `loc` command."""

import json
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from valheim_assettools import localization
from valheim_assettools.cli import main
from valheim_assettools.localization import (
    Entry,
    LocalizationError,
    LocalizationFile,
    all_languages,
    build_table,
    entry_json,
    file_languages,
    format_entry,
    load_files,
    normalise_key,
    parse_csv,
    read_load_order,
    search,
    split_rows,
)
from valheim_assettools.paths import GamePaths

MAIN_CSV = (
    '﻿"","English","German"\r\n'
    "piece_workbench,Workbench,Werkbank\r\n"
    "// comment,ignored,ignored\r\n"
    ",no key,no key\r\n"
    'item_note,"Line one\nline, two","Zeile ""eins"""\r\n'
    "item_untranslated,Only English,\r\n"
    "item_short,Short\r\n"
    "item_twice,First,Erste\r\n"
    "item_twice,Second,Zweite\r\n"
)
EXTRA_CSV = '"","English"\nitem_twice,From extra\nitem_extra,Extra\n'
FRENCH_CSV = '"","French"\nitem_wood,Bois\n'


def settings_raw(entries: list[tuple[int, int]], name: str = "LocalizationSettings") -> bytes:
    """A LocalizationSettings MonoBehaviour's serialized bytes."""
    encoded = name.encode()
    padding = b"\0" * (-len(encoded) % 4)
    head = struct.pack("<iq", 0, 1) + struct.pack("<i", 1) + struct.pack("<iq", 0, 2)
    body = struct.pack("<i", len(encoded)) + encoded + padding + struct.pack("<i", len(entries))
    return head + body + b"".join(struct.pack("<iq", *entry) for entry in entries)


def test_read_load_order_handles_padding() -> None:
    """The list starts after the name, padded to four bytes."""
    assert read_load_order(settings_raw([(0, 348), (0, 400)])) == [(0, 348), (0, 400)]
    assert read_load_order(settings_raw([(1, 5)], name="Odd")) == [(1, 5)]


def test_split_rows_quotes_and_newlines() -> None:
    r"""Quotes keep commas and newlines; a doubled quote is literal; \\r is kept; the tail is a row."""
    assert split_rows('a,"b,c"\n"x\ny","say ""hi"""\r\nlast') == [
        ["a", "b,c"],
        ["x\ny", 'say "hi"\r'],
        ["last"],
    ]


def test_file_languages_strips_bom_and_quotes() -> None:
    """The header's quoted names are unquoted; the key column is left out."""
    assert file_languages(MAIN_CSV) == ["English", "German"]


def test_parse_csv_follows_the_game() -> None:
    """Comments, empty keys and short rows are skipped; empty cells fall back to English."""
    assert parse_csv(MAIN_CSV, "German") == [
        ("piece_workbench", "Werkbank"),
        ("item_note", 'Zeile "eins"'),
        ("item_untranslated", "Only English"),
        ("item_twice", "Erste"),
        ("item_twice", "Zweite"),
    ]
    english = dict(parse_csv(MAIN_CSV, "English") or [])
    assert english["item_note"] == "Line one\nline, two"
    assert english["item_short"] == "Short"
    assert parse_csv(MAIN_CSV, "French") is None


def test_build_table_later_rows_win() -> None:
    """A later row or file replaces the key; files without the language are skipped."""
    files = [
        LocalizationFile("localization", MAIN_CSV),
        LocalizationFile("localization_french", FRENCH_CSV),
        LocalizationFile("localization_extra", EXTRA_CSV),
    ]
    table = build_table(files)
    assert table["item_twice"] == Entry("item_twice", "From extra", "localization_extra")
    assert table["piece_workbench"].source == "localization"
    assert list(table)[-1] == "item_extra"
    assert build_table(files, "French")["item_wood"].text == "Bois"
    with pytest.raises(LocalizationError, match="Klingon"):
        build_table(files, "Klingon")
    assert all_languages(files) == ["English", "German", "French"]


def test_search_and_formatting() -> None:
    """Searches match key and text case-insensitively; output shows tokens and escapes newlines."""
    table = build_table([LocalizationFile("localization", MAIN_CSV)])
    assert [e.key for e in search(table, key="$PIECE_")] == ["piece_workbench"]
    assert [e.key for e in search(table, text="line, two")] == ["item_note"]
    assert [e.key for e in search(table, key="item", text="^only")] == ["item_untranslated"]
    note = table["item_note"]
    assert format_entry(note, source=False) == "$item_note = Line one\\nline, two"
    assert format_entry(note, source=True).endswith("  [localization]")
    assert entry_json(note, source=False) == {"token": "$item_note", "text": "Line one\nline, two"}
    assert entry_json(note, source=True)["source"] == "localization"
    assert normalise_key(" $item_wood ") == "item_wood"


class FakeObject:
    """A resources.assets object reader."""

    def __init__(self, type_name: str, path_id: int, data: Any = None, raw: bytes = b"") -> None:  # noqa: ANN401
        """Create a reader returning `data` when read."""
        self.type = SimpleNamespace(name=type_name)
        self.path_id = path_id
        self.data = data
        self.raw = raw

    def read(self, check_read: bool = True) -> Any:  # noqa: ANN401, FBT001, FBT002
        """Return the parsed object."""
        return self.data

    def get_raw_data(self) -> bytes:
        """Return the serialized bytes."""
        return self.raw


def script(class_name: str) -> Any:  # noqa: ANN401
    """A MonoBehaviour's m_Script reference to a script class."""
    return SimpleNamespace(read=lambda: SimpleNamespace(m_ClassName=class_name))


def resources(order: list[tuple[int, int]], *, settings: bool = True) -> list[FakeObject]:
    """The objects of a fake resources.assets."""
    objects = [
        FakeObject("TextAsset", 10, SimpleNamespace(m_Name="localization", m_Script=MAIN_CSV)),
        FakeObject("TextAsset", 11, SimpleNamespace(m_Name="localization_extra", m_Script=EXTRA_CSV.encode())),
        FakeObject("MonoBehaviour", 20, SimpleNamespace(m_Script=None)),
        FakeObject("MonoBehaviour", 21, SimpleNamespace(m_Script=script("Other"))),
    ]
    if settings:
        objects.append(
            FakeObject(
                "MonoBehaviour", 22, SimpleNamespace(m_Script=script("LocalizationSettings")), settings_raw(order)
            )
        )
    return objects


@pytest.fixture
def fake_resources(game_dir: Path, monkeypatch: pytest.MonkeyPatch) -> list[FakeObject]:
    """Make resources.assets exist and UnityPy load these objects from it."""
    paths = GamePaths(game_dir)
    paths.resources_assets.write_bytes(b"")
    objects = resources([(0, 10), (0, 11)])
    monkeypatch.setattr(localization.UnityPy, "load", lambda _path: SimpleNamespace(objects=objects))
    return objects


def test_load_files_in_settings_order(fake_resources: list[FakeObject], game_dir: Path) -> None:
    """Files come back in the settings' order, bytes decoded."""
    files = load_files(GamePaths(game_dir))
    assert [f.name for f in files] == ["localization", "localization_extra"]
    assert files[1].text == EXTRA_CSV


def test_load_files_errors(game_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing file, missing settings or a reference elsewhere are errors."""
    paths = GamePaths(game_dir)
    with pytest.raises(LocalizationError, match="not found"):
        load_files(paths)
    paths.resources_assets.write_bytes(b"")
    for objects, message in (
        (resources([], settings=False), "No LocalizationSettings"),
        (resources([(1, 10)]), "outside"),
        (resources([(0, 99)]), "outside"),
    ):
        monkeypatch.setattr(
            localization.UnityPy, "load", lambda _path, objects=objects: SimpleNamespace(objects=objects)
        )
        with pytest.raises(LocalizationError, match=message):
            load_files(paths)


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    """Run the CLI; returns (exit code, stdout, stderr)."""
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.usefixtures("fake_resources")
def test_cli_lookup(capsys: pytest.CaptureFixture[str]) -> None:
    """Tokens are looked up with or without $; missing ones are reported and fail."""
    code, out, err = run(capsys, "loc", "$piece_workbench", "item_twice", "--source")
    assert code == 0
    assert out.splitlines() == [
        "$piece_workbench = Workbench  [localization]",
        "$item_twice = From extra  [localization_extra]",
    ]
    assert not err
    code, out, err = run(capsys, "loc", "piece_workbench", "nope", "--language", "German")
    assert code == 1
    assert out == "$piece_workbench = Werkbank\n"
    assert err == "not found: nope\n"


@pytest.mark.usefixtures("fake_resources")
def test_cli_search_languages_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    """Searches honour --limit; --languages lists columns; --json prints JSON; no match fails."""
    code, out, _ = run(capsys, "loc", "--key", "^item_", "--limit", "2", "--json")
    assert code == 0
    assert [e["token"] for e in json.loads(out)] == ["$item_note", "$item_untranslated"]
    assert run(capsys, "loc", "--languages") == (0, "English\nGerman\n", "")
    assert json.loads(run(capsys, "loc", "--languages", "--json")[1]) == ["English", "German"]
    assert run(capsys, "loc", "--text", "nothing like this")[0] == 1
    code, _, err = run(capsys, "loc", "x", "--language", "Klingon")
    assert code == 2
    assert "Klingon" in err


@pytest.mark.usefixtures("game_dir")
def test_cli_needs_something_to_do(capsys: pytest.CaptureFixture[str]) -> None:
    """With nothing to look up it explains the options."""
    code, _, err = run(capsys, "loc")
    assert code == 2
    assert "--key" in err
