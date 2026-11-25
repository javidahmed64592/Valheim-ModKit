#!/usr/bin/env bash
# Claude Code SessionStart hook: in a Valheim repository, check the mods against the game if it changed.
#
# What this prints goes into the session, so Claude starts with the game version and anything an update broke.
# Options are passed to game-check, e.g. `--plugins <profile>/BepInEx/plugins`. It's quick when the game is
# unchanged; after an update it builds every mod (about a minute) and refreshes ../valheim-decompiled.
set -uo pipefail

cwd="$(jq -r '.cwd // empty' 2>/dev/null || true)"
case "${cwd:-$PWD}" in
    */Valheim-* | */valheim-decompiled*) ;;
    *) exit 0 ;;
esac

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
args=(--if-changed "$@")
decompiled="$(dirname "$repo")/valheim-decompiled"
[[ -d "$decompiled/.git" ]] && args+=(--decompiled "$decompiled")

echo "Valheim game check (valheim-assets game-check ${args[*]}):"
cd "$repo" && uv run --quiet valheim-assets game-check "${args[@]}" 2>&1 | grep -v '^  Valheim-.*\.\.\.$' | tail -n 80
exit 0
