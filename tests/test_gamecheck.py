"""Tests for `game-check`, with a fake command runner standing in for dotnet and git."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from valheim_modkit import cli, gamecheck
from valheim_modkit.environment import Game
from valheim_modkit.gamecheck import (
    CommandResult,
    DllReport,
    ModCheck,
    ModReport,
    Options,
    Report,
    assembly_name,
    build_errors,
    clear_publicizer_cache,
    copy_tracked_files,
    find_mod_repos,
    fingerprint,
    format_report,
    load_state,
    notification,
    published_dlls,
    refresh_decompiled,
    run_command,
    run_game_check,
    save_state,
)
from valheim_modkit.paths import GamePaths

BROKEN_MEMBER = "System.Void GridNavigationUtility::ConfigureExplicitNavigation(RectTransform,Navigation)"
BROKEN_PATCH = "Mod.Patches.P.Postfix: BuildUi.PressedFavoriteButton not found"


@dataclass
class FakeRunner:
    """Answers dotnet and git commands the way the real tools would, and records them."""

    version: str = "1.0.30"
    broken: set[str] = field(default_factory=set)
    build_fails: set[str] = field(default_factory=set)
    helper_fails: bool = False
    calls: list[tuple[list[str], Path | None, dict[str, str]]] = field(default_factory=list)

    def __call__(self, command: Sequence[str], cwd: Path | None, env: Mapping[str, str] | None) -> CommandResult:
        """Run a fake command."""
        command = list(command)
        self.calls.append((command, cwd, dict(env or {})))
        if command[:2] == ["dotnet", "build"] and cwd is None:
            return CommandResult(1 if self.helper_fails else 0, "helper build output")
        if command[:2] == ["dotnet", "build"]:
            return self._build(cwd)
        if command[0] == "git":
            assert cwd is not None
            listed = sorted(path.name for path in cwd.iterdir() if path.is_file())
            return CommandResult(0, "\n".join([*listed, "bin/Release/old.dll", "missing.cs", ""]))
        if command[2] == "version":
            return CommandResult(0, f"{self.version}\n")
        return CommandResult(0, "\n".join(self._report(Path(dll)) for dll in command[4:]) + "\nnot json\n")

    def _build(self, repo: Path | None) -> CommandResult:
        assert repo is not None
        if repo.name in self.build_fails:
            return CommandResult(1, f"/x/{repo.name}/Plugin.cs(3,5): error CS0117: gone [/x/{repo.name}/Mod.csproj]\n")
        dll = repo / "bin" / "Release" / f"{assembly_name(repo)}.dll"
        dll.parent.mkdir(parents=True, exist_ok=True)
        dll.write_bytes(b"dll")
        return CommandResult(0, "Build succeeded.")

    def _report(self, dll: Path) -> str:
        broken = dll.stem in self.broken
        return json.dumps(
            {
                "dll": str(dll),
                "missing": [BROKEN_MEMBER] if broken else [],
                "patches": [BROKEN_PATCH] if broken else [],
                "dynamic": ["Mod.Patches.Dynamic"],
            }
        )


def make_repo(mods_dir: Path, name: str, assembly: str | None = None) -> Path:
    """Make a mod repository folder with a csproj."""
    repo = mods_dir / f"Valheim-{name}"
    repo.mkdir(parents=True)
    assembly_line = f"<AssemblyName>{assembly}</AssemblyName>" if assembly else ""
    (repo / f"{name}.csproj").write_text(f"<Project><PropertyGroup>{assembly_line}</PropertyGroup></Project>")
    (repo / "Plugin.cs").write_text("class Plugin {}")
    return repo


@pytest.fixture
def managed(tmp_path: Path) -> Path:
    """A game install with its Managed folder."""
    folder = tmp_path / "Valheim" / "valheim_Data" / "Managed"
    folder.mkdir(parents=True)
    (folder / "assembly_valheim.dll").write_bytes(b"game v1")
    return folder


def options_for(
    tmp_path: Path, *, plugin_dirs: list[Path] | None = None, ci: bool = False, if_changed: bool = False
) -> Options:
    """Options for the fake install and mods folder."""
    return Options(
        game_dir=tmp_path / "Valheim",
        mods_dir=tmp_path / "mods",
        plugin_dirs=plugin_dirs or [],
        ci=ci,
        if_changed=if_changed,
    )


def test_fingerprint_follows_the_game_code(managed: Path) -> None:
    """The fingerprint changes when the game's assemblies do."""
    before = fingerprint(managed)
    assert before == fingerprint(managed)
    (managed / "assembly_valheim.dll").write_bytes(b"game v2")
    assert fingerprint(managed) != before


def test_state_round_trip(tmp_path: Path) -> None:
    """The last check is remembered; a missing or unreadable file means no previous check."""
    assert load_state(tmp_path) is None
    save_state(tmp_path / "state", Report(version="1.0.30", fingerprint="abc", previous=None))
    state = load_state(tmp_path / "state")
    assert state is not None
    assert state["fingerprint"] == "abc"
    assert state["problems"] == "0"
    (tmp_path / "state" / gamecheck.STATE_FILE_NAME).write_text("not json")
    assert load_state(tmp_path / "state") is None
    (tmp_path / "state" / gamecheck.STATE_FILE_NAME).write_text("[1]")
    assert load_state(tmp_path / "state") is None


def test_find_mod_repos(tmp_path: Path) -> None:
    """Only Valheim-* folders with a project count."""
    mods = tmp_path / "mods"
    assert find_mod_repos(mods) == []
    make_repo(mods, "B")
    make_repo(mods, "A")
    (mods / "Valheim-Docs").mkdir()
    (mods / "Other").mkdir()
    assert [repo.name for repo in find_mod_repos(mods)] == ["Valheim-A", "Valheim-B"]


def test_assembly_name(tmp_path: Path) -> None:
    """The csproj's AssemblyName, or the project's name."""
    assert assembly_name(make_repo(tmp_path, "One", "Custom")) == "Custom"
    assert assembly_name(make_repo(tmp_path, "Two")) == "Two"


def test_clear_publicizer_cache(tmp_path: Path) -> None:
    """The cached publicized assemblies are deleted, the rest of obj stays."""
    repo = make_repo(tmp_path, "Mod")
    cache = repo / "obj" / "Release" / "PublicizedAssemblies" / "x"
    cache.mkdir(parents=True)
    (repo / "obj" / "Release" / "keep.txt").write_text("keep")
    clear_publicizer_cache(repo)
    assert not cache.parent.exists()
    assert (repo / "obj" / "Release" / "keep.txt").exists()


def test_build_errors() -> None:
    """Errors are listed once each and shortened; a failure without errors still says so."""
    output = (
        "/home/me/Valheim-Mod/Patches/P.cs(1,2): error CS0117: gone [/home/me/Valheim-Mod/Mod.csproj]\n"
        "/home/me/Valheim-Mod/Patches/P.cs(1,2): error CS0117: gone [/home/me/Valheim-Mod/Mod.csproj]\n"
        "warning: fine\n"
    )
    assert build_errors(output, 1) == ["Patches/P.cs(1,2): error CS0117: gone"]
    assert build_errors("Build succeeded.", 0) == []
    assert build_errors("restore failed\n\nnetwork down\n", 1) == ["build failed: restore failed / network down"]
    assert build_errors("", 1) == ["build failed"]


def test_copy_tracked_files(tmp_path: Path) -> None:
    """Listed files are copied; build output and missing files are skipped."""
    repo = make_repo(tmp_path, "Mod")
    destination = tmp_path / "copy"
    copy_tracked_files(repo, destination, FakeRunner())
    assert (destination / "Plugin.cs").read_text() == "class Plugin {}"
    assert not (destination / "bin").exists()


def test_modcheck_helper(managed: Path, tmp_path: Path) -> None:
    """The helper is built once, reads the version, and parses its JSON lines."""
    runner = FakeRunner(broken={"Broken"})
    helper = ModCheck(runner, project=tmp_path / "ModCheck")
    assert helper.version(managed) == "1.0.30"
    reports = helper.check(managed, [tmp_path / "Broken.dll", tmp_path / "Fine.dll"])
    assert [report.problems for report in reports] == [2, 0]
    assert helper.check(managed, []) == []
    builds = [call for call in runner.calls if call[0][:2] == ["dotnet", "build"]]
    assert len(builds) == 1
    assert helper.dll == tmp_path / "ModCheck" / "bin" / "Release" / "net10.0" / "ModCheck.dll"


def test_modcheck_version_unknown(managed: Path, tmp_path: Path) -> None:
    """No output means the version isn't known."""
    runner = FakeRunner(version="")
    assert ModCheck(runner, project=tmp_path).version(managed) == "unknown"


def test_modcheck_build_failure(managed: Path, tmp_path: Path) -> None:
    """A helper that won't build stops the check with its output."""
    with pytest.raises(RuntimeError, match="helper build output"):
        ModCheck(FakeRunner(helper_fails=True), project=tmp_path).version(managed)


def test_published_dlls(tmp_path: Path) -> None:
    """Only the mods' own DLLs are picked up from plugin folders."""
    plugins = tmp_path / "plugins"
    (plugins / "Aestelwen-Mod").mkdir(parents=True)
    (plugins / "Aestelwen-Mod" / "Mod.dll").write_bytes(b"")
    (plugins / "Other").mkdir()
    (plugins / "Other" / "Other.dll").write_bytes(b"")
    assert published_dlls([plugins], {"Mod"}) == [plugins / "Aestelwen-Mod" / "Mod.dll"]


def test_run_game_check(managed: Path, tmp_path: Path) -> None:
    """Every mod is built and checked, the CI build too, and the published DLLs."""
    mods = tmp_path / "mods"
    make_repo(mods, "Good")
    make_repo(mods, "Broken")
    make_repo(mods, "Failing")
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "Good.dll").write_bytes(b"")
    runner = FakeRunner(broken={"Broken"}, build_fails={"Valheim-Failing"})
    logged: list[str] = []
    report = run_game_check(
        options_for(tmp_path, plugin_dirs=[plugins], ci=True),
        tmp_path / "state",
        runner=runner,
        log=logged.append,
        modcheck=ModCheck(runner, project=tmp_path / "ModCheck"),
    )
    assert report is not None
    assert report.version == "1.0.30"
    problems = {mod.name: mod.problems for mod in report.mods}
    assert problems == {"Valheim-Broken": 4, "Valheim-Failing": 2, "Valheim-Good": 0}
    assert [Path(dll.dll).name for dll in report.published] == ["Good.dll"]
    assert report.problems == 6
    local_builds = [call for call in runner.calls if call[0][:2] == ["dotnet", "build"] and "VALHEIM_DIR" in call[2]]
    assert {call[2]["VALHEIM_DIR"] for call in local_builds} == {str(tmp_path / "Valheim")}
    ci_builds = [call for call in runner.calls if call[2].get("GITHUB_ACTIONS") == "true"]
    assert len(ci_builds) == 3
    assert any("CI does" in line for line in logged)
    assert load_state(tmp_path / "state") is not None


def test_if_changed_skips_an_unchanged_game(managed: Path, tmp_path: Path) -> None:
    """With --if-changed, a game that passed last time isn't checked again; a changed one is."""
    make_repo(tmp_path / "mods", "Good")
    runner = FakeRunner()
    options = options_for(tmp_path, if_changed=True)
    modcheck = ModCheck(runner, project=tmp_path / "ModCheck")
    first = run_game_check(options, tmp_path / "state", runner=runner, log=lambda _: None, modcheck=modcheck)
    assert first is not None
    assert first.changed
    logged: list[str] = []
    second = run_game_check(options, tmp_path / "state", runner=runner, log=logged.append, modcheck=modcheck)
    assert second is None
    assert "hasn't changed" in logged[0]
    (managed / "assembly_valheim.dll").write_bytes(b"game v2")
    third = run_game_check(options, tmp_path / "state", runner=runner, log=lambda _: None, modcheck=modcheck)
    assert third is not None
    assert third.changed


def test_format_report() -> None:
    """The report says whether the game changed and lists each problem."""
    broken = DllReport("/p/Aestelwen-Mod/Mod.dll", missing=[BROKEN_MEMBER], patches=[BROKEN_PATCH], dynamic=["Dyn"])
    report = Report(
        version="1.0.30",
        fingerprint="new",
        previous={"fingerprint": "old", "version": "1.0.16", "checked": "2026-10-03"},
        mods=[
            ModReport("Valheim-Mod", build_errors=["P.cs: error"], built=DllReport("x"), ci_errors=["ci"], ci=broken),
            ModReport("Valheim-Fine"),
        ],
        published=[broken, DllReport("/p/Aestelwen-Fine/Fine.dll")],
    )
    text = format_report(report, verbose=True)
    assert "Valheim 1.0.30 (changed since the check on 2026-10-03 (Valheim 1.0.16))" in text
    assert "    build error: P.cs: error" in text
    assert "    CI build error: ci" in text
    assert f"    CI build: missing from the game: {BROKEN_MEMBER}" in text
    assert f"    patch target missing: {BROKEN_PATCH}" in text
    assert "    target picked in code (not checked): Dyn" in text
    assert "Aestelwen-Mod/Mod.dll: 2 problems" in text
    assert "Aestelwen-Fine/Fine.dll: ok" in text
    assert "Valheim-Fine: ok" in text
    assert text.endswith("6 problems found.")

    quiet = format_report(Report("1.0.30", "same", {"fingerprint": "same"}, mods=[ModReport("Valheim-Fine")]))
    assert "(unchanged since the last check)" in quiet
    assert "target picked in code" not in quiet
    assert quiet.endswith("Everything works with this game version.")
    assert "(first check)" in format_report(Report("1.0.30", "x", None))
    assert "1 problem found." in format_report(Report("1.0.30", "x", None, mods=[ModReport("M", build_errors=["e"])]))
    many = format_report(Report("1.0.30", "x", None, mods=[ModReport("M", build_errors=[f"e{i}" for i in range(12)])]))
    assert "    build error: e9" in many
    assert "e10" not in many
    assert "    ...and 2 more build errors" in many


def test_run_command(tmp_path: Path) -> None:
    """Commands run in their folder with extra variables, and both outputs are captured."""
    result = run_command(["sh", "-c", 'echo "$EXTRA"; echo err >&2; pwd'], tmp_path, {"EXTRA": "value"})
    assert result.returncode == 0
    assert result.output.splitlines() == ["value", str(tmp_path), "err"]


def test_cli_game_check(game_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """`game-check` runs without loading the game's bundles and exits 1 when something is broken."""
    seen: list[Options] = []

    def fake_run(options: Options, state_dir: Path) -> Report | None:
        seen.append(options)
        if options.if_changed:
            return None
        return Report("1.0.30", "x", None, mods=[ModReport("Valheim-Mod", build_errors=["e"])])

    monkeypatch.setattr(cli, "run_game_check", fake_run)
    monkeypatch.setenv(cli.MODS_DIR_ENV, "/mods")

    def no_game(_: GamePaths) -> Game:
        msg = "game-check mustn't load the game"
        raise AssertionError(msg)

    assert cli.main(["game-check", "--plugins", "/plugins", "--ci"], game_factory=no_game) == 1
    assert "Valheim-Mod: 1 problem" in capsys.readouterr().out
    assert seen[0].mods_dir == Path("/mods")
    assert seen[0].plugin_dirs == [Path("/plugins")]
    assert seen[0].ci
    assert seen[0].game_dir == game_dir
    assert cli.main(["game-check", "--if-changed", "--mods-dir", "/elsewhere"], game_factory=no_game) == 0
    assert seen[1].mods_dir == Path("/elsewhere")


def test_cli_game_check_notifies(
    game_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--notify` shows the result on the desktop and the full report is kept in the cache folder."""
    seen: list[Options] = []
    sent: list[list[str]] = []

    def fake_run(options: Options, state_dir: Path) -> Report | None:
        seen.append(options)
        return Report("1.0.30", "x", None, mods=[ModReport("Valheim-Fine")])

    def fake_command(command: Sequence[str], *_: object) -> CommandResult:
        sent.append(list(command))
        return CommandResult(0, "")

    monkeypatch.setattr(cli, "run_game_check", fake_run)
    monkeypatch.setattr(cli, "run_command", fake_command)
    monkeypatch.setattr(cli, "cache_dir", lambda: tmp_path / "cache")
    assert cli.main(["game-check", "--notify", "--decompiled", "/decompiled"]) == 0
    capsys.readouterr()
    assert seen[0].decompiled == Path("/decompiled")
    assert sent == [
        [
            "notify-send",
            "--app-name=Valheim mods",
            "--urgency=normal",
            "Valheim 1.0.30: all 1 mods work",
            "Checked after the game changed.",
        ]
    ]
    assert "Valheim-Fine: ok" in (tmp_path / "cache" / gamecheck.REPORT_FILE_NAME).read_text()


@dataclass
class FakeDecompiler:
    """Answers the git and ilspycmd commands of `refresh_decompiled`."""

    tracked: list[str] = field(default_factory=lambda: [".gitignore", "Old.cs", "assembly_utils/Gone.cs"])
    not_git: bool = False
    ilspy_fails: bool = False
    changed: bool = True
    commit_fails: bool = False
    calls: list[list[str]] = field(default_factory=list)

    def __call__(self, command: Sequence[str], cwd: Path | None, env: Mapping[str, str] | None) -> CommandResult:
        """Run a fake command."""
        command = list(command)
        self.calls.append(command)
        if command[:2] == ["git", "ls-files"]:
            return CommandResult(
                128 if self.not_git else 0, "fatal: not a git repository" if self.not_git else "\n".join(self.tracked)
            )
        if command[0] == "ilspy":
            return CommandResult(1 if self.ilspy_fails else 0, "Error: bad\n\nassembly")
        if command[:2] == ["git", "status"]:
            return CommandResult(0, " M Old.cs\n" if self.changed else "")
        if command[:2] == ["git", "commit"]:
            return CommandResult(1 if self.commit_fails else 0, "no author")
        return CommandResult(0, "")


def test_refresh_decompiled(tmp_path: Path) -> None:
    """The old code is removed (except .gitignore), each assembly is decompiled into its folder and committed."""
    repo = tmp_path / "decompiled"
    (repo / "assembly_utils").mkdir(parents=True)
    (repo / ".git").mkdir()
    for name in (".gitignore", "Old.cs", "assembly_utils/Gone.cs"):
        (repo / name).write_text("x")
    runner = FakeDecompiler()
    assert refresh_decompiled(repo, tmp_path / "Managed", "1.0.30", runner, ilspy="ilspy") == []
    assert (repo / ".gitignore").exists()
    assert not (repo / "Old.cs").exists()
    assert not (repo / "assembly_utils" / "Gone.cs").exists()
    ilspy = [call for call in runner.calls if call[0] == "ilspy"]
    assert [(call[3], Path(call[4]).name) for call in ilspy] == [
        (str(repo), "assembly_valheim.dll"),
        (str(repo / "assembly_utils"), "assembly_utils.dll"),
        (str(repo / "assembly_guiutils"), "assembly_guiutils.dll"),
    ]
    commit = runner.calls[-1]
    assert commit[:3] == ["git", "commit", "-q"]
    assert commit[-1].startswith("Valheim 1.0.30 (decompiled ")


def test_refresh_decompiled_problems(tmp_path: Path) -> None:
    """Nothing to commit is fine; a broken repository, a failed decompile or commit are reported."""
    (tmp_path / ".git").mkdir()
    unchanged = FakeDecompiler(tracked=[], changed=False)
    assert refresh_decompiled(tmp_path, tmp_path, "1", unchanged, ilspy="ilspy") == []
    assert not any(call[:2] == ["git", "commit"] for call in unchanged.calls)
    assert "isn't a git repository" in refresh_decompiled(tmp_path, tmp_path, "1", FakeDecompiler(not_git=True))[0]
    failed = refresh_decompiled(tmp_path, tmp_path, "1", FakeDecompiler(tracked=[], ilspy_fails=True), ilspy="ilspy")
    assert failed == [
        "decompiling assembly_valheim failed (`git checkout .` there restores the old code): Error: bad / assembly"
    ]
    uncommitted = refresh_decompiled(
        tmp_path, tmp_path, "1", FakeDecompiler(tracked=[], commit_fails=True), ilspy="ilspy"
    )
    assert uncommitted == ["committing the decompiled code failed: no author"]


def test_refresh_decompiled_creates_a_missing_repository(tmp_path: Path) -> None:
    """A missing folder becomes a new local repository, with a .gitignore, before the code is decompiled into it."""
    repo = tmp_path / "moved" / "valheim-decompiled"
    runner = FakeDecompiler(tracked=[])
    assert refresh_decompiled(repo, tmp_path / "Managed", "1.0.32", runner, ilspy="ilspy") == []
    assert runner.calls[0] == ["git", "init", "-q", "-b", "main"]
    assert not any(call[:2] == ["git", "remote"] for call in runner.calls)
    assert (repo / ".gitignore").read_text() == "bin/\nobj/\n"
    assert runner.calls[-1][:3] == ["git", "commit", "-q"]


def test_refresh_decompiled_leaves_other_folders_alone(tmp_path: Path) -> None:
    """A folder with files in it that isn't a repository is reported, not taken over; a failed git init too."""
    (tmp_path / "notes.txt").write_text("mine")
    runner = FakeDecompiler()
    problems = refresh_decompiled(tmp_path, tmp_path, "1", runner, ilspy="ilspy")
    assert problems == [
        f"{tmp_path} isn't a git repository, and has files in it: make it one, or empty it to start again"
    ]
    assert runner.calls == []
    assert (tmp_path / "notes.txt").read_text() == "mine"

    def no_git(command: Sequence[str], cwd: Path | None, env: Mapping[str, str] | None) -> CommandResult:
        return CommandResult(127, "git: not found\n")

    empty = tmp_path / "empty"
    assert refresh_decompiled(empty, tmp_path, "1", no_git, ilspy="ilspy") == [
        f"creating the git repository {empty} failed: git: not found"
    ]


def test_ilspycmd_falls_back_to_the_dotnet_tools_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """The decompiler is found on the PATH, or in ~/.dotnet/tools where `dotnet tool install -g` puts it."""
    monkeypatch.setattr(gamecheck.shutil, "which", lambda _: None)
    assert gamecheck.ilspycmd().endswith(".dotnet/tools/ilspycmd")
    monkeypatch.setattr(gamecheck.shutil, "which", lambda _: "/bin/ilspycmd")
    assert gamecheck.ilspycmd() == "/bin/ilspycmd"


def test_run_game_check_decompiles_once_per_game(
    managed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decompiled code is refreshed when the game changes; a failed refresh counts as a problem and is retried."""
    make_repo(tmp_path / "mods", "Good")
    runner = FakeRunner()
    refreshed: list[str] = []
    result: list[str] = ["ilspycmd missing"]

    def fake_refresh(repo: Path, managed: Path, version: str, runner: object) -> list[str]:
        refreshed.append(version)
        return list(result)

    monkeypatch.setattr(gamecheck, "refresh_decompiled", fake_refresh)
    options = options_for(tmp_path, if_changed=True)
    options.decompiled = tmp_path / "decompiled"
    (options.decompiled / ".git").mkdir(parents=True)
    modcheck = ModCheck(runner, project=tmp_path / "ModCheck")

    def check() -> Report | None:
        return run_game_check(options, tmp_path / "state", runner=runner, log=lambda _: None, modcheck=modcheck)

    failed = check()
    assert failed is not None
    assert failed.problems == 1
    assert "Decompiled code: ilspycmd missing" in format_report(failed)
    result.clear()
    assert check() is not None
    assert check() is None
    assert refreshed == ["1.0.30", "1.0.30"]
    assert (load_state(tmp_path / "state") or {}).get("decompiled") == fingerprint(managed)

    # The state still says it was decompiled, but the repository has gone, as after moving the folders.
    (options.decompiled / ".git").rmdir()
    assert check() is not None
    assert refreshed == ["1.0.30", "1.0.30", "1.0.30"]


def test_notification() -> None:
    """The notification names what's broken and where the details are."""
    details = Path("/cache/game-check.txt")
    fine = Report("1.0.30", "x", None, mods=[ModReport("Valheim-A"), ModReport("Valheim-B")])
    assert notification(fine, details) == ("Valheim 1.0.30: all 2 mods work", "Checked after the game changed.")
    broken = Report(
        "1.0.30",
        "x",
        None,
        mods=[ModReport("Valheim-A", build_errors=["e"]), ModReport("Valheim-B")],
        published=[DllReport("/p/BetterHammer.dll", missing=["m"])],
        decompile_errors=["e"],
    )
    title, body = notification(broken, details)
    assert title == "Valheim 1.0.30: 3 mods need fixing"
    assert body == "A, installed BetterHammer, the decompiled code\nDetails: /cache/game-check.txt"
