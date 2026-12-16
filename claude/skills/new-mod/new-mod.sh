#!/usr/bin/env bash
# Creates a new Valheim mod repository from mod-template/ and checks it end to end, without publishing anything.
# Usage: new-mod.sh <Name> "<description>" [--keys]
#   <Name> is PascalCase (BetterFishing); the repo is Valheim-<Name> next to the other mods.
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"
here="$(dirname "$(readlink -f "$0")")"
modkit="$(cd "$here/../../.." && pwd)"

[[ $# -ge 2 ]] || { sed -n '2,4p' "$0"; exit 1; }
name="$1"; description="$2"; shift 2
[[ "$name" =~ ^[A-Z][A-Za-z0-9]+$ ]] || { echo "Name must be PascalCase letters and digits, like BetterFishing." >&2; exit 1; }
(( ${#description} <= 250 )) || { echo "The description is over Thunderstore's 250 characters." >&2; exit 1; }
repo="$GITHUB_DIR/Valheim-$name"
[[ ! -e "$repo" ]] || { echo "$repo already exists." >&2; exit 1; }

dotnet new install "$modkit/mod-template" --force >/dev/null
(cd "$GITHUB_DIR" && dotnet new valheim-mod -n "$name" -o "Valheim-$name" --description "$description" "$@" >/dev/null)
# Where the mod's own namespace sorts among the imports depends on its name.
dotnet format "$repo" >/dev/null
git -C "$repo" init -q -b main
git -C "$repo" add -A
git -C "$repo" commit -qm "Create $name from the mod template

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
echo "Created $repo"

"$modkit/claude/skills/ci-local/ci-local.sh" --full "$repo"
"$modkit/claude/skills/ci-local/ci-local.sh" "$repo"
(cd "$modkit" && uv run modkit drift --mods-dir "$GITHUB_DIR" "$name")
"$modkit/claude/skills/deploy-dev/deploy.sh" "$repo"
echo
echo "Next: run the server-check skill, then ask the user before creating the GitHub repo (see SKILL.md)."
