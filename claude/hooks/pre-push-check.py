#!/usr/bin/env python3
"""Claude Code PreToolUse hook (Bash): check a Valheim mod repo before `git push`.

Runs the ci-local quick checks and blocks the push (exit 2, reason on stderr) when one fails. Pushes of tags or
deletions are let through, and so is everything that isn't a push or isn't in a mod repo.
"""

import json
import os
import re
import shlex
import subprocess
import sys

CI_LOCAL = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "skills", "ci-local", "ci-local.sh")


def push_repo(command: str, cwd: str) -> str | None:
    """The folder a `git push` in this command runs in, or None when it doesn't push a branch."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return None
    folder = cwd
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "cd" and i + 1 < len(tokens):
            folder = os.path.normpath(os.path.join(folder, os.path.expanduser(tokens[i + 1])))
            i += 2
            continue
        if tok == "git":
            j = i + 1
            here = folder
            while j < len(tokens) and tokens[j].startswith("-"):
                if tokens[j] == "-C" and j + 1 < len(tokens):
                    here = os.path.normpath(os.path.join(folder, os.path.expanduser(tokens[j + 1])))
                    j += 2
                else:
                    j += 1
            if j < len(tokens) and tokens[j] == "push":
                rest = []
                for t in tokens[j + 1 :]:
                    if t in ("&&", "||", ";", "|"):
                        break
                    rest.append(t)
                tags_only = ("--tags", "--delete", "-d")
                if any(t in tags_only or t.startswith(("refs/tags/", ":")) for t in rest):
                    return None
                return here
        i += 1
    return None


def main() -> int:
    """Read the hook input, and run the checks when it pushes a mod repo."""
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return 0
    command = data.get("tool_input", {}).get("command", "")
    if not re.search(r"\bgit\b.*\bpush\b", command):
        return 0
    repo = push_repo(command, data.get("cwd") or os.getcwd())
    if repo is None or not os.path.isfile(os.path.join(repo, "manifest.json")):
        return 0
    if not any(name.endswith(".csproj") for name in os.listdir(repo)):
        return 0
    result = subprocess.run(  # noqa: S603 (our own script, on a folder from the command)
        ["/usr/bin/env", "bash", CI_LOCAL, repo], capture_output=True, text=True, timeout=280, check=False
    )
    if result.returncode == 0:
        return 0
    print(f"Push blocked: the ci-local quick checks failed in {repo}. Fix these, then push again.", file=sys.stderr)
    print(result.stdout + result.stderr, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
