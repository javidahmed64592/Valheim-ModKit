#!/usr/bin/env bash
# Links the Valheim mod skills into ~/.claude/skills and adds the pre-push hook to ~/.claude/settings.json.
# Safe to run again: existing links are refreshed and the hook is added once.
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
source "$here/lib.sh"
devharness="$GITHUB_DIR/Valheim-DevHarness"
skills_dir="$HOME/.claude/skills"
settings="$HOME/.claude/settings.json"
mkdir -p "$skills_dir"

for skill in "$here"/skills/*/ "$devharness"/claude/skills/*/; do
    [[ -d "$skill" ]] || continue
    name="$(basename "$skill")"
    link="$skills_dir/$name"
    if [[ -e "$link" && ! -L "$link" ]]; then
        echo "skip $name: $link exists and isn't a link" >&2
        continue
    fi
    ln -sfn "${skill%/}" "$link"
    echo "linked $name"
done

hook="$here/hooks/pre-push-check.py"
python3 - "$settings" "$hook" <<'PY'
import json, os, sys
path, hook = sys.argv[1], sys.argv[2]
settings = json.load(open(path)) if os.path.exists(path) else {}
entries = settings.setdefault("hooks", {}).setdefault("PreToolUse", [])
if any(h.get("command") == hook for e in entries for h in e.get("hooks", [])):
    print("pre-push hook already installed")
else:
    entries.append({"matcher": "Bash", "hooks": [{"type": "command", "command": hook, "timeout": 300,
                                                 "statusMessage": "Running mod checks before push"}]})
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    print("added pre-push hook to", path)
PY

# The devharness skill's command, run from the repository's code as it is.
if command -v uv >/dev/null && [[ -d "$devharness/runner" ]]; then
    uv tool install --quiet --force --editable "$devharness/runner" && echo "installed devharness"
fi

# The new-mod skill's `dotnet new valheim-mod` template, installed from the folder.
if command -v dotnet >/dev/null; then
    dotnet new install "$here/../mod-template" --force >/dev/null && echo "installed the valheim-mod template"
fi
