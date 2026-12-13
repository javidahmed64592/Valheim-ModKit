#!/usr/bin/env bash
# Deploys mod DLLs into an r2modman profile without disturbing a running game.
# Usage: deploy.sh [--build] [--profile Dev|Minimal] <mod> [<mod>...]
#   <mod> is a repo path, "Valheim-Name" or "Name". --build runs a Release build first.
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

profile=Dev
build=false
mods=()
while (($#)); do
    case "$1" in
        --build) build=true ;;
        --profile) profile="$2"; shift ;;
        -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
        *) mods+=("$1") ;;
    esac
    shift
done
((${#mods[@]})) || { echo "Name at least one mod." >&2; exit 1; }

plugins="$PROFILES_DIR/$profile/BepInEx/plugins"
[[ -d "$plugins" ]] || { echo "No profile at $plugins" >&2; exit 1; }

running="$(valheim_running | paste -sd, -)"
failed=0
for mod in "${mods[@]}"; do
    repo="$(mod_repo "$mod")"
    if [[ -z "$repo" ]]; then echo "$mod: no mod repo found" >&2; failed=1; continue; fi
    name="$(mod_name "$repo")"
    if $build; then
        if ! out="$(cd "$repo" && dotnet build -c Release -nologo 2>&1)"; then
            echo "$out" | grep -E " error |error [A-Z]+[0-9]+" | sort -u >&2
            echo "$name: build failed, not deployed" >&2; failed=1; continue
        fi
        echo "$out" | grep -E "warning [A-Z]+[0-9]+" | sort -u || true
    fi
    dll="$(mod_dll "$repo")"
    if [[ -z "$dll" ]]; then echo "$name: no Release build; run with --build" >&2; failed=1; continue; fi
    dest="$plugins/Aestelwen-$name"
    mkdir -p "$dest"
    target="$dest/$(basename "$dll")"
    # A new file moved over the old one: a running game keeps reading its own copy (an in-place write corrupts it).
    cp "$dll" "$target.tmp"
    mv "$target.tmp" "$target"
    echo "$name $(mod_version "$repo") -> $profile ($(date -r "$dll" +%H:%M:%S) build, branch $(git -C "$repo" branch --show-current))"
done

if [[ -n "$running" ]]; then
    echo "Valheim is running ($running): restart it to load the new builds."
fi
exit $failed
