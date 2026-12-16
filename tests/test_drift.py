"""Tests for `drift`: comparing the mod repositories' shared files with mod-template/."""

from pathlib import Path

import pytest

from valheim_modkit import cli, drift
from valheim_modkit.drift import (
    Rules,
    Status,
    check_drift,
    compare_repo,
    drift_json,
    format_drift,
    load_rules,
    normalise,
    repo_names,
)
from valheim_modkit.environment import Game
from valheim_modkit.paths import GamePaths

SAFE_PATCHER = """using HarmonyLib;

using ModTemplate.Core;

namespace ModTemplate.Core;

internal static class SafePatcher
{
}
"""

RULES = """
required = ["ci.yml"]
optional = ["Core/SafePatcher.cs"]

[[allowed]]
repo = "Tests"
file = "ci.yml"
reason = "runs its tests"
"""


def write(path: Path, text: str) -> None:
    """Write a file, making its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_repo(mods: Path, name: str, namespace: str, assembly: str | None = None) -> Path:
    """A mod repository with a csproj and a Plugin.cs, laid out like the real ones."""
    repo = mods / f"Valheim-{name}"
    csproj = f"<Project><PropertyGroup><AssemblyName>{assembly}</AssemblyName></PropertyGroup></Project>"
    write(repo / f"{name}.csproj", csproj if assembly else "<Project />")
    write(repo / "manifest.json", "{}")
    write(repo / "Plugin.cs", f"namespace {namespace};\n")
    return repo


@pytest.fixture
def template(tmp_path: Path) -> Path:
    """A template folder with one required and one optional file."""
    folder = tmp_path / "template"
    write(folder / "drift.toml", RULES)
    write(folder / "ci.yml", "steps:\n  - run: dotnet build\n")
    write(folder / "Core" / "SafePatcher.cs", SAFE_PATCHER)
    return folder


def test_load_rules(template: Path) -> None:
    """The rules list the required and optional files and the allowed differences."""
    rules = load_rules(template)
    assert rules.files == ("ci.yml", "Core/SafePatcher.cs")
    allowed = rules.allowance("Tests", "ci.yml")
    assert allowed is not None
    assert allowed.reason == "runs its tests"
    assert rules.allowance("Tests", "Core/SafePatcher.cs") is None


def test_repo_names(tmp_path: Path) -> None:
    """A repository's names are its namespace and assembly name, longest first."""
    repo = make_repo(tmp_path, "TarExtractor", "TarExtractorMod", "TarExtractor")
    assert repo_names(repo) == ["TarExtractorMod", "TarExtractor"]
    assert repo_names(make_repo(tmp_path, "PaintBrush", "PaintBrush")) == ["PaintBrush"]


def test_normalise_replaces_names_and_sorts_usings() -> None:
    """Names become the placeholder, using lines sort as one block, and trailing space and lines go."""
    text = "using Zed.Core;  \r\n\r\nusing HarmonyLib;\n\nnamespace Zed.Patches;\n// Zedder stays\n\n\n"
    assert normalise(text, ["Zed"]) == [
        "using HarmonyLib;",
        "using ModTemplate.Core;",
        "",
        "namespace ModTemplate.Patches;",
        "// Zedder stays",
    ]
    assert normalise("namespace A;\n", []) == ["namespace A;"]


def test_compare_repo_statuses(tmp_path: Path, template: Path) -> None:
    """Each shared file is the same, different, missing (required), absent (optional) or allowed."""
    rules = load_rules(template)
    same = make_repo(tmp_path, "Same", "Same")
    write(same / "ci.yml", "steps:\n  - run: dotnet build\n")
    write(same / "Core" / "SafePatcher.cs", SAFE_PATCHER.replace("ModTemplate", "Same"))
    assert [r.status for r in compare_repo(same, rules, template)] == [Status.SAME, Status.SAME]

    other = make_repo(tmp_path, "Other", "Other")
    write(other / "Core" / "SafePatcher.cs", SAFE_PATCHER.replace("ModTemplate", "Other").replace("{\n}", "{ }"))
    results = compare_repo(other, rules, template)
    assert [r.status for r in results] == [Status.MISSING, Status.DIFFERENT]
    assert "+internal static class SafePatcher { }" not in results[1].diff
    assert any(line.startswith("+{ }") for line in results[1].diff)

    allowed = make_repo(tmp_path, "Tests", "Tests")
    write(allowed / "ci.yml", "steps:\n  - run: dotnet test\n")
    results = compare_repo(allowed, rules, template)
    assert [r.status for r in results] == [Status.ALLOWED, Status.ABSENT]
    assert results[0].reason == "runs its tests"


def test_allowed_to_miss_a_required_file(tmp_path: Path, template: Path) -> None:
    """A repository may lack a required file when the rules say why."""
    mods = tmp_path / "mods"
    make_repo(mods, "Tests", "Tests")
    report = check_drift(mods, template)
    assert not report.problems
    assert "  allowed: Tests (runs its tests)" in format_drift(report, show_allowed=True)


def test_check_drift_and_format(tmp_path: Path, template: Path) -> None:
    """The report covers every mod repository (or the named ones) and lists only the problems by default."""
    mods = tmp_path / "mods"
    good = make_repo(mods, "Good", "Good")
    write(good / "ci.yml", "steps:\n  - run: dotnet build\n")
    make_repo(mods, "Bad", "Bad")
    (mods / "Valheim-Branding").mkdir()

    report = check_drift(mods, template)
    assert report.repos == ["Bad", "Good"]
    assert [(r.repo, r.file, r.status) for r in report.problems] == [("Bad", "ci.yml", Status.MISSING)]
    text = format_drift(report)
    assert "ci.yml  (1 match)" in text
    assert "  missing: Bad" in text
    assert "Core/SafePatcher.cs" not in text
    assert drift_json(report)["problems"] == [{"repo": "Bad", "file": "ci.yml", "status": "missing", "diff": []}]

    only = check_drift(mods, template, only=["Valheim-good"])
    assert only.repos == ["Good"]
    assert not only.problems
    assert "No drift" in format_drift(only)


def test_format_shows_diff_and_allowed(tmp_path: Path, template: Path) -> None:
    """--diff prints each difference and --allowed lists the intended ones with their reasons."""
    mods = tmp_path / "mods"
    repo = make_repo(mods, "Tests", "Tests")
    write(repo / "ci.yml", "steps:\n  - run: dotnet test\n")
    report = check_drift(mods, template)
    assert not report.problems
    text = format_drift(report, show_diff=True, show_allowed=True)
    assert "  allowed: Tests (runs its tests)" in text
    assert "    +  - run: dotnet test" in text


def test_cli_drift(
    tmp_path: Path, template: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`drift` works without the game, as in CI, exits 1 on drift, 0 without, and 2 without repositories."""
    monkeypatch.delenv("VALHEIM_DIR", raising=False)
    monkeypatch.setattr(drift, "TEMPLATE_DIR", template)
    mods = tmp_path / "mods"
    make_repo(mods, "Bad", "Bad")

    def no_game(_paths: GamePaths) -> Game:
        msg = "drift mustn't load the game"
        raise AssertionError(msg)

    assert cli.main(["drift", "--mods-dir", str(mods)], game_factory=no_game) == 1
    assert "missing: Bad" in capsys.readouterr().out
    write(mods / "Valheim-Bad" / "ci.yml", "steps:\n  - run: dotnet build\n")
    assert cli.main(["drift", "--mods-dir", str(mods), "--json"]) == 0
    assert '"problems": []' in capsys.readouterr().out
    assert cli.main(["drift", "--mods-dir", str(tmp_path / "empty")]) == 2
    assert cli.main(["drift", "--mods-dir", str(mods), "Missing"]) == 2
    assert "named Missing" in capsys.readouterr().err


def test_real_template_rules() -> None:
    """The shipped rules name files that exist in mod-template/."""
    rules: Rules = load_rules()
    for file in rules.files:
        assert (drift.TEMPLATE_DIR / file).is_file(), file
