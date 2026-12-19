"""Check the Valheim mods against the installed game after a game update (`modkit game-check`).

A game update can break a mod in three ways, and each needs its own check:

- Source: a type or member the mod uses was removed or renamed. Every mod is built against the installed game,
  after clearing Krafs.Publicizer's cached copy of the game assembly, which never refreshes on its own.
- Built DLLs: a member's signature changed (an optional parameter added, a different return type). The source still
  compiles, but DLLs built before (published ones, or CI's, which builds against an older reference package) fail at
  runtime. The ModCheck helper resolves every game member a DLL uses against the installed game.
- Harmony patch targets named by string aren't compile-checked. ModCheck resolves every `[HarmonyPatch]` target.

The last checked game is remembered, so `--if-changed` can skip unchanged games (for running whenever Steam touches
the game, or at the start of every work session). `--decompiled` also keeps a local git repository of the decompiled
game code up to date, one commit per game change, so `git diff` there lists what an update changed.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess  # nosec B404 - runs dotnet and git with fixed arguments, no shell
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

FINGERPRINT_FILES = ("assembly_valheim.dll", "assembly_utils.dll", "assembly_guiutils.dll")
STATE_FILE_NAME = "game-check.json"
REPORT_FILE_NAME = "game-check.txt"
DECOMPILED_EXTRAS = ("assembly_utils", "assembly_guiutils")
DECOMPILED_GITIGNORE = "bin/\nobj/\n"
MOD_PREFIX = "Valheim-"
MODCHECK_PROJECT = Path(__file__).resolve().parents[1] / "tools" / "ModCheck"
BUILD_ENV = {"MSBuildEnableWorkloadResolver": "false"}
CI_ENV = {"GITHUB_ACTIONS": "true"}
SKIPPED_COPY_DIRS = ("bin/", "obj/", "dist/")
SHOWN_BUILD_ERRORS = 10


@dataclass(frozen=True)
class CommandResult:
    """What a command printed (stdout and stderr together) and its exit code."""

    returncode: int
    output: str


Runner = Callable[[Sequence[str], Path | None, Mapping[str, str] | None], CommandResult]


def run_command(command: Sequence[str], cwd: Path | None = None, env: Mapping[str, str] | None = None) -> CommandResult:
    """Run a command and capture its output.

    Args:
        command: The program and its arguments.
        cwd: The folder to run it in.
        env: Variables added to the current environment.

    Returns:
        The exit code and output.
    """
    result = subprocess.run(  # noqa: S603  # nosec B603 - fixed dotnet/git commands, no shell
        list(command),
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        check=False,
    )
    return CommandResult(result.returncode, result.stdout + result.stderr)


@dataclass
class DllReport:
    """ModCheck's findings for one DLL."""

    dll: str
    missing: list[str] = field(default_factory=list)
    patches: list[str] = field(default_factory=list)
    dynamic: list[str] = field(default_factory=list)

    @property
    def problems(self) -> int:
        """How many things are broken."""
        return len(self.missing) + len(self.patches)


@dataclass
class ModReport:
    """Results for one mod repository."""

    name: str
    build_errors: list[str] = field(default_factory=list)
    built: DllReport | None = None
    ci_errors: list[str] = field(default_factory=list)
    ci: DllReport | None = None

    @property
    def problems(self) -> int:
        """How many things are broken."""
        return (
            len(self.build_errors)
            + len(self.ci_errors)
            + (self.built.problems if self.built else 0)
            + (self.ci.problems if self.ci else 0)
        )


@dataclass
class Report:
    """Everything `game-check` found."""

    version: str
    fingerprint: str
    previous: dict[str, str] | None
    mods: list[ModReport] = field(default_factory=list)
    published: list[DllReport] = field(default_factory=list)
    decompiled: str | None = None
    decompile_errors: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        """Whether the game's code changed since the last check."""
        return self.previous is None or self.previous.get("fingerprint") != self.fingerprint

    @property
    def problems(self) -> int:
        """How many things are broken."""
        return (
            sum(mod.problems for mod in self.mods)
            + sum(dll.problems for dll in self.published)
            + len(self.decompile_errors)
        )


def managed_dir(game_dir: Path) -> Path:
    """Return the folder holding the game's .NET assemblies."""
    return game_dir / "valheim_Data" / "Managed"


def fingerprint(managed: Path) -> str:
    """Return a short hash of the game's own assemblies, which changes whenever their code does."""
    digest = hashlib.sha256()
    for name in FINGERPRINT_FILES:
        path = managed / name
        digest.update(name.encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


def load_state(state_dir: Path) -> dict[str, str] | None:
    """Return what the last check recorded, or None."""
    path = state_dir / STATE_FILE_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def save_state(state_dir: Path, report: Report) -> None:
    """Record this check, so the next one knows whether the game changed."""
    state_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "fingerprint": report.fingerprint,
        "version": report.version,
        "checked": datetime.now(UTC).isoformat(timespec="seconds"),
        "problems": str(report.problems),
    }
    if report.decompiled:
        state["decompiled"] = report.decompiled
    (state_dir / STATE_FILE_NAME).write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def find_mod_repos(mods_dir: Path) -> list[Path]:
    """Return the mod repositories in a folder: `Valheim-*` folders with a .csproj."""
    if not mods_dir.is_dir():
        return []
    return sorted(
        path
        for path in mods_dir.iterdir()
        if path.is_dir() and path.name.startswith(MOD_PREFIX) and any(path.glob("*.csproj"))
    )


def assembly_name(repo: Path) -> str:
    """Return the DLL name a repository builds (its csproj's AssemblyName, or the project's name)."""
    csproj = next(iter(sorted(repo.glob("*.csproj"))))
    match = re.search(r"<AssemblyName>\s*([^<]+?)\s*</AssemblyName>", csproj.read_text(encoding="utf-8"))
    return match.group(1) if match else csproj.stem


def clear_publicizer_cache(repo: Path) -> None:
    """Delete Krafs.Publicizer's copies of the game assembly, so the build publicizes the current one."""
    for cache in repo.glob("obj/*/PublicizedAssemblies"):
        shutil.rmtree(cache, ignore_errors=True)


def build_errors(output: str, returncode: int) -> list[str]:
    """Return a build's distinct errors, without the long paths, or why it failed if it listed none."""
    errors = sorted({_short_error(line) for line in output.splitlines() if ": error " in line})
    if returncode != 0 and not errors:
        tail = [line for line in output.splitlines() if line.strip()][-3:]
        errors = ["build failed: " + " / ".join(tail)] if tail else ["build failed"]
    return errors


def _short_error(line: str) -> str:
    """Shorten a build error line to the path inside the repository, without the trailing project.

    `/path/Valheim-Mod/Folder/File.cs(1,2): error CS0001: text [/path/Mod.csproj]` becomes
    `Folder/File.cs(1,2): error CS0001: text`.
    """
    line = re.sub(r"\s*\[[^\]]*\.csproj\]\s*$", "", line.strip())
    return re.sub(r"^.*?/" + re.escape(MOD_PREFIX) + r"[^/]+/", "", line)


def build(repo: Path, runner: Runner, env: Mapping[str, str] | None = None) -> list[str]:
    """Build a repository in Release and return its errors.

    Args:
        repo: The repository (or a copy of it).
        runner: Runs commands.
        env: Extra variables (CI_ENV builds against the reference package).

    Returns:
        The build's errors; empty if it built.
    """
    result = runner(
        ["dotnet", "build", "-c", "Release", "--no-incremental"],
        repo,
        {**BUILD_ENV, **(env or {})},
    )
    return build_errors(result.output, result.returncode)


def copy_tracked_files(repo: Path, destination: Path, runner: Runner) -> None:
    """Copy a repository's tracked and untracked (not ignored) files, without build output."""
    listed = runner(["git", "ls-files", "-co", "--exclude-standard"], repo, None)
    for name in listed.output.splitlines():
        if not name or name.startswith(SKIPPED_COPY_DIRS):
            continue
        source = repo / name
        if source.is_file():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


class ModCheck:
    """The ModCheck helper (tools/ModCheck), built on first use."""

    def __init__(self, runner: Runner, project: Path = MODCHECK_PROJECT) -> None:
        """Set up the helper.

        Args:
            runner: Runs commands.
            project: The helper's project folder.
        """
        self._runner = runner
        self._project = project
        self._built = False

    @property
    def dll(self) -> Path:
        """The built helper."""
        return self._project / "bin" / "Release" / "net10.0" / "ModCheck.dll"

    def _run(self, *arguments: str) -> CommandResult:
        if not self._built:
            result = self._runner(["dotnet", "build", str(self._project), "-c", "Release"], None, None)
            if result.returncode != 0:
                msg = "Couldn't build the ModCheck helper:\n" + result.output
                raise RuntimeError(msg)
            self._built = True
        return self._runner(["dotnet", str(self.dll), *arguments], None, None)

    def version(self, managed: Path) -> str:
        """Return the game version from its code, e.g. `1.0.30`, or `unknown`."""
        result = self._run("version", str(managed))
        lines = result.output.strip().splitlines()
        return lines[-1] if result.returncode == 0 and lines else "unknown"

    def check(self, managed: Path, dlls: Sequence[Path]) -> list[DllReport]:
        """Check DLLs against the game: missing members and Harmony patch targets.

        Args:
            managed: The game's Managed folder.
            dlls: The DLLs to check.

        Returns:
            One report per DLL that ModCheck could read.
        """
        if not dlls:
            return []
        result = self._run("check", str(managed), *(str(dll) for dll in dlls))
        reports = []
        for line in result.output.splitlines():
            if not line.startswith("{"):
                continue
            data = json.loads(line)
            reports.append(
                DllReport(
                    dll=data["dll"],
                    missing=list(data.get("missing", [])),
                    patches=list(data.get("patches", [])),
                    dynamic=list(data.get("dynamic", [])),
                )
            )
        return reports


def ilspycmd() -> str:
    """Return the ILSpy command line decompiler: on the PATH, or where `dotnet tool install -g` puts it."""
    return shutil.which("ilspycmd") or str(Path.home() / ".dotnet" / "tools" / "ilspycmd")


def create_decompiled_repo(repo: Path, runner: Runner) -> list[str]:
    """Start the local git repository for the decompiled code, in a folder that is missing or empty.

    It never gets a remote: it's the game's code.

    Args:
        repo: The folder to start it in.
        runner: Runs commands.

    Returns:
        What went wrong; empty if the repository was created.
    """
    if repo.exists() and any(repo.iterdir()):
        return [f"{repo} isn't a git repository, and has files in it: make it one, or empty it to start again"]
    repo.mkdir(parents=True, exist_ok=True)
    result = runner(["git", "init", "-q", "-b", "main"], repo, None)
    if result.returncode != 0:
        return [f"creating the git repository {repo} failed: {result.output.strip()}"]
    (repo / ".gitignore").write_text(DECOMPILED_GITIGNORE, encoding="utf-8")
    return []


def refresh_decompiled(repo: Path, managed: Path, version: str, runner: Runner, ilspy: str | None = None) -> list[str]:
    """Replace a git repository's decompiled game code with the installed game's, and commit it.

    The game's own assembly goes at the root, assembly_utils and assembly_guiutils in folders of those names, so
    `git diff HEAD~1` lists what the last update changed. A missing or empty folder becomes a new repository.

    Args:
        repo: The local git repository holding the decompiled code (never pushed: it's the game's code).
        managed: The game's Managed folder.
        version: The game version, for the commit message.
        runner: Runs commands.
        ilspy: The decompiler (default: ilspycmd).

    Returns:
        What went wrong; empty if the repository is up to date.
    """
    if not (repo / ".git").exists() and (problems := create_decompiled_repo(repo, runner)):
        return problems
    listed = runner(["git", "ls-files"], repo, None)
    if listed.returncode != 0:
        return [f"{repo} isn't a git repository: {listed.output.strip()}"]
    for name in listed.output.splitlines():
        if name and name != ".gitignore":
            (repo / name).unlink(missing_ok=True)

    ilspy = ilspy or ilspycmd()
    targets = [(repo, "assembly_valheim"), *((repo / name, name) for name in DECOMPILED_EXTRAS)]
    for folder, name in targets:
        result = runner([ilspy, "-p", "-o", str(folder), str(managed / f"{name}.dll")], None, None)
        if result.returncode != 0:
            tail = " / ".join(line for line in result.output.splitlines() if line.strip())[-300:]
            return [f"decompiling {name} failed (`git checkout .` there restores the old code): {tail}"]

    runner(["git", "add", "-A"], repo, None)
    if not runner(["git", "status", "--porcelain"], repo, None).output.strip():
        return []
    today = datetime.now(UTC).date().isoformat()
    result = runner(["git", "commit", "-q", "-m", f"Valheim {version} (decompiled {today})"], repo, None)
    return [] if result.returncode == 0 else [f"committing the decompiled code failed: {result.output.strip()}"]


@dataclass
class Options:
    """What to check."""

    game_dir: Path
    mods_dir: Path
    plugin_dirs: list[Path] = field(default_factory=list)
    ci: bool = False
    if_changed: bool = False
    decompiled: Path | None = None


def published_dlls(plugin_dirs: Sequence[Path], names: set[str]) -> list[Path]:
    """Return the DLLs in plugin folders that are one of the mods (by assembly name)."""
    found = []
    for folder in plugin_dirs:
        found.extend(sorted(path for path in folder.rglob("*.dll") if path.stem in names))
    return found


def run_game_check(
    options: Options,
    state_dir: Path,
    runner: Runner = run_command,
    log: Callable[[str], None] = print,
    modcheck: ModCheck | None = None,
) -> Report | None:
    """Check every mod against the installed game.

    Args:
        options: What to check.
        state_dir: Where the last check is remembered.
        runner: Runs commands.
        log: Prints progress.
        modcheck: The helper (default: tools/ModCheck).

    Returns:
        The report, or None if `if_changed` is set and the game hasn't changed since a check that found nothing.
    """
    managed = managed_dir(options.game_dir)
    previous = load_state(state_dir)
    current = fingerprint(managed)
    decompiled = (previous or {}).get("decompiled")
    # The state only says what was decompiled: the repository itself may have been moved or deleted since.
    up_to_date = options.decompiled is None or (decompiled == current and (options.decompiled / ".git").exists())
    if (
        options.if_changed
        and previous
        and previous.get("fingerprint") == current
        and previous.get("problems") == "0"
        and up_to_date
    ):
        version, checked = previous.get("version", "?"), previous.get("checked", "?")
        log(f"Valheim {version} hasn't changed since the last check ({checked}).")
        return None

    modcheck = modcheck or ModCheck(runner)
    report = Report(version=modcheck.version(managed), fingerprint=current, previous=previous, decompiled=decompiled)
    if options.decompiled is not None and not up_to_date:
        log(f"Valheim {report.version}: decompiling into {options.decompiled}...")
        report.decompile_errors = refresh_decompiled(options.decompiled, managed, report.version, runner)
        if not report.decompile_errors:
            report.decompiled = current
    repos = find_mod_repos(options.mods_dir)
    log(f"Valheim {report.version}: checking {len(repos)} mods in {options.mods_dir}")

    for repo in repos:
        log(f"  {repo.name}: building against the installed game...")
        clear_publicizer_cache(repo)
        mod = ModReport(name=repo.name, build_errors=build(repo, runner, {"VALHEIM_DIR": str(options.game_dir)}))
        dll = repo / "bin" / "Release" / f"{assembly_name(repo)}.dll"
        if not mod.build_errors and dll.is_file():
            mod.built = next(iter(modcheck.check(managed, [dll])), None)
        if options.ci:
            log(f"  {repo.name}: building the way CI does...")
            _check_ci_build(repo, mod, managed, runner, modcheck)
        report.mods.append(mod)

    names = {assembly_name(repo) for repo in repos}
    report.published = modcheck.check(managed, published_dlls(options.plugin_dirs, names))
    save_state(state_dir, report)
    return report


def _check_ci_build(repo: Path, mod: ModReport, managed: Path, runner: Runner, modcheck: ModCheck) -> None:
    """Build a clean copy against CI's reference package and check the DLL against the installed game."""
    with tempfile.TemporaryDirectory(prefix="game-check-") as temp:
        copy = Path(temp) / repo.name
        copy_tracked_files(repo, copy, runner)
        mod.ci_errors = build(copy, runner, CI_ENV)
        dll = copy / "bin" / "Release" / f"{assembly_name(repo)}.dll"
        if not mod.ci_errors and dll.is_file():
            mod.ci = next(iter(modcheck.check(managed, [dll])), None)


def format_report(report: Report, *, verbose: bool = False) -> str:
    """Describe the report for the terminal.

    Args:
        report: What was found.
        verbose: Also list patch classes whose targets couldn't be checked.

    Returns:
        The text.
    """
    if report.previous is None:
        changed = "first check"
    elif report.changed:
        version, checked = report.previous.get("version", "?"), report.previous.get("checked", "?")
        changed = f"changed since the check on {checked} (Valheim {version})"
    else:
        changed = "unchanged since the last check"
    lines = [f"Valheim {report.version} ({changed})", ""]
    lines.extend(f"Decompiled code: {error}" for error in report.decompile_errors)

    for mod in report.mods:
        lines.append(f"{mod.name}: {'ok' if mod.problems == 0 else _count(mod.problems, 'problem')}")
        lines.extend(_error_lines(mod.build_errors, "build error"))
        lines.extend(_dll_lines(mod.built, "", verbose=verbose))
        lines.extend(_error_lines(mod.ci_errors, "CI build error"))
        lines.extend(_dll_lines(mod.ci, "CI build: ", verbose=verbose))

    if report.published:
        lines.append("")
        lines.append("Published DLLs:")
        for dll in report.published:
            name = f"{Path(dll.dll).parent.name}/{Path(dll.dll).name}"
            lines.append(f"{name}: {'ok' if dll.problems == 0 else _count(dll.problems, 'problem')}")
            lines.extend(_dll_lines(dll, "", verbose=verbose))

    lines.append("")
    lines.append(
        "Everything works with this game version."
        if report.problems == 0
        else f"{_count(report.problems, 'problem')} found."
    )
    return "\n".join(lines)


def notification(report: Report, details: Path) -> tuple[str, str]:
    """Return a desktop notification's title and text for a report.

    Args:
        report: What was found.
        details: Where the full report was written.

    Returns:
        The title and the text.
    """
    broken = [mod.name.removeprefix(MOD_PREFIX) for mod in report.mods if mod.problems]
    broken.extend(f"installed {Path(dll.dll).stem}" for dll in report.published if dll.problems)
    if report.decompile_errors:
        broken.append("the decompiled code")
    if not broken:
        return f"Valheim {report.version}: all {len(report.mods)} mods work", "Checked after the game changed."
    return (
        f"Valheim {report.version}: {_count(len(broken), 'mod')} need fixing",
        f"{', '.join(broken)}\nDetails: {details}",
    )


def _error_lines(errors: list[str], label: str) -> list[str]:
    """List the first build errors; a missing reference can cause hundreds."""
    lines = [f"    {label}: {error}" for error in errors[:SHOWN_BUILD_ERRORS]]
    if len(errors) > SHOWN_BUILD_ERRORS:
        lines.append(f"    ...and {len(errors) - SHOWN_BUILD_ERRORS} more {label}s")
    return lines


def _dll_lines(dll: DllReport | None, prefix: str, *, verbose: bool) -> list[str]:
    if dll is None:
        return []
    lines = [f"    {prefix}missing from the game: {member}" for member in dll.missing]
    lines.extend(f"    {prefix}patch target missing: {patch}" for patch in dll.patches)
    if verbose:
        lines.extend(f"    {prefix}target picked in code (not checked): {name}" for name in dll.dynamic)
    return lines


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"
