"""Find files that should be the same in every mod repository but aren't (`valheim-assets drift`).

Every mod repository carries copies of the same files: the SafePatcher, the CI workflows and scripts, the build
props and the editor config. A fix made in one copy has to reach all of them, and it's easy to miss one. The
canonical copies live in `mod-template/`, with the mod's name written as `ModTemplate`; this module compares each
repository's copies against them.

Before comparing, each repository's own names (its root namespace and its assembly name) are replaced by
`ModTemplate`, and the `using` lines at the top of a C# file are sorted, because the formatter orders them by name
and the mod's own namespace sorts differently in each repository.

`mod-template/drift.toml` lists which files are compared and which differences are intended.
"""

import difflib
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from valheim_assettools.gamecheck import MOD_PREFIX, assembly_name, find_mod_repos

TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "mod-template"
RULES_FILE_NAME = "drift.toml"
PLACEHOLDER = "ModTemplate"
USING_LINE = re.compile(r"^using [\w.]+(\s*=\s*[\w.<>, ]+)?;$")


class Status(StrEnum):
    """How a repository's copy of a shared file compares with the template's."""

    SAME = "same"
    DIFFERENT = "different"
    MISSING = "missing"
    ALLOWED = "allowed"
    ABSENT = "absent"  # an optional file the repository doesn't use


@dataclass(frozen=True)
class Allowed:
    """A difference (or a missing required file) that is intended, with the reason."""

    repo: str
    file: str
    reason: str


@dataclass(frozen=True)
class Rules:
    """Which files are shared, and which differences are intended."""

    required: tuple[str, ...]
    optional: tuple[str, ...]
    allowed: tuple[Allowed, ...] = ()

    @property
    def files(self) -> tuple[str, ...]:
        """Every shared file, required first."""
        return self.required + self.optional

    def allowance(self, repo: str, file: str) -> Allowed | None:
        """Return the allowance for this repository's file to differ or be missing, if there is one."""
        return next((a for a in self.allowed if a.repo == repo and a.file == file), None)


@dataclass
class FileResult:
    """One repository's copy of one shared file."""

    repo: str
    file: str
    status: Status
    diff: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class DriftReport:
    """Every repository's shared files, compared with the template."""

    repos: list[str]
    results: list[FileResult]

    @property
    def problems(self) -> list[FileResult]:
        """The copies that differ from the template or are missing, apart from the allowed ones."""
        return [r for r in self.results if r.status in (Status.DIFFERENT, Status.MISSING)]


def load_rules(template_dir: Path | None = None) -> Rules:
    """Read `drift.toml` from the template folder (default: `mod-template/`)."""
    data = tomllib.loads(((template_dir or TEMPLATE_DIR) / RULES_FILE_NAME).read_text(encoding="utf-8"))
    allowed = tuple(
        Allowed(repo=entry["repo"], file=entry["file"], reason=entry["reason"]) for entry in data.get("allowed", [])
    )
    return Rules(required=tuple(data["required"]), optional=tuple(data.get("optional", [])), allowed=allowed)


def repo_names(repo: Path) -> list[str]:
    """Return the names a repository's files use for the mod: its root namespace and its assembly name."""
    names = {assembly_name(repo)}
    plugin = repo / "Plugin.cs"
    if plugin.is_file():
        match = re.search(r"^namespace\s+(\w+)", plugin.read_text(encoding="utf-8"), re.MULTILINE)
        if match:
            names.add(match.group(1))
    return sorted(names, key=len, reverse=True)


def normalise(text: str, names: Sequence[str]) -> list[str]:
    """Return a file's lines with the mod's names replaced by the placeholder and its leading `using` lines sorted."""
    for name in names:
        text = re.sub(rf"\b{re.escape(name)}\b", PLACEHOLDER, text)
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    head = 0
    while head < len(lines) and (not lines[head] or USING_LINE.match(lines[head])):
        head += 1
    usings = sorted(line for line in lines[:head] if line)
    if usings:
        lines = [*usings, "", *lines[head:]]
    return lines


def compare_repo(repo: Path, rules: Rules, template_dir: Path | None = None) -> list[FileResult]:
    """Compare one repository's shared files with the template's (default: `mod-template/`)."""
    template_dir = template_dir or TEMPLATE_DIR
    name = repo.name.removeprefix(MOD_PREFIX)
    names = repo_names(repo)
    results = []
    for file in rules.files:
        path = repo / file
        if not path.is_file():
            allowance = rules.allowance(name, file) if file in rules.required else None
            if allowance:
                results.append(FileResult(name, file, Status.ALLOWED, reason=allowance.reason))
            else:
                results.append(FileResult(name, file, Status.MISSING if file in rules.required else Status.ABSENT))
            continue
        expected = normalise((template_dir / file).read_text(encoding="utf-8"), [])
        actual = normalise(path.read_text(encoding="utf-8"), names)
        if actual == expected:
            results.append(FileResult(name, file, Status.SAME))
            continue
        diff = list(difflib.unified_diff(expected, actual, f"template/{file}", f"{name}/{file}", lineterm=""))
        allowance = rules.allowance(name, file)
        if allowance:
            results.append(FileResult(name, file, Status.ALLOWED, diff, allowance.reason))
        else:
            results.append(FileResult(name, file, Status.DIFFERENT, diff))
    return results


def check_drift(mods_dir: Path, template_dir: Path | None = None, only: Sequence[str] = ()) -> DriftReport:
    """Compare every mod repository in a folder (or only the named ones) with the template.

    The template defaults to `mod-template/`.
    """
    template_dir = template_dir or TEMPLATE_DIR
    rules = load_rules(template_dir)
    repos = find_mod_repos(mods_dir)
    if only:
        wanted = {n.removeprefix(MOD_PREFIX).lower() for n in only}
        repos = [r for r in repos if r.name.removeprefix(MOD_PREFIX).lower() in wanted]
    results = [result for repo in repos for result in compare_repo(repo, rules, template_dir)]
    return DriftReport(repos=[r.name.removeprefix(MOD_PREFIX) for r in repos], results=results)


def format_drift(report: DriftReport, *, show_diff: bool = False, show_allowed: bool = False) -> str:
    """Summarise a drift report: per shared file, which repositories differ or miss it."""
    lines = [f"Compared {len(report.repos)} mod repositories with mod-template/."]
    by_file: dict[str, list[FileResult]] = {}
    for result in report.results:
        by_file.setdefault(result.file, []).append(result)
    for file, results in by_file.items():
        different = [r.repo for r in results if r.status == Status.DIFFERENT]
        missing = [r.repo for r in results if r.status == Status.MISSING]
        allowed = [r for r in results if r.status == Status.ALLOWED]
        same = sum(r.status == Status.SAME for r in results)
        if not different and not missing and not (show_allowed and allowed):
            continue
        lines.append("")
        lines.append(f"{file}  ({same} match)")
        if different:
            lines.append(f"  differs: {', '.join(different)}")
        if missing:
            lines.append(f"  missing: {', '.join(missing)}")
        if show_allowed:
            lines.extend(f"  allowed: {r.repo} ({r.reason})" for r in allowed)
        if show_diff:
            for result in results:
                if result.status == Status.DIFFERENT or (show_allowed and result.status == Status.ALLOWED):
                    lines.extend(f"    {line}" for line in result.diff)
    if not report.problems:
        lines.append("")
        lines.append("No drift: every shared file matches the template (apart from the allowed differences).")
    return "\n".join(lines)


def drift_json(report: DriftReport) -> dict[str, object]:
    """Return a drift report as JSON-ready data."""
    return {
        "repos": report.repos,
        "problems": [
            {"repo": r.repo, "file": r.file, "status": str(r.status), "diff": r.diff} for r in report.problems
        ],
        "allowed": [
            {"repo": r.repo, "file": r.file, "reason": r.reason} for r in report.results if r.status == Status.ALLOWED
        ],
    }
