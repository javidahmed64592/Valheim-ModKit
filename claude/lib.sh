#!/usr/bin/env bash
# Shared helpers for the Valheim mod skills. Source it; don't run it.

# The mod repositories are next to this one, and the dedicated server next to the game, unless these say otherwise.
GITHUB_DIR="${VALHEIM_GITHUB_DIR:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
# The scripts that the mods' CI runs, from the copy of actions-valheim-mods next to the mods.
CHECK_VERSION="$GITHUB_DIR/actions-valheim-mods/actions/ci/dotnet-version-check/check-version.sh"
PACKAGE="$GITHUB_DIR/actions-valheim-mods/actions/build/package/package.sh"
PROFILES_DIR="${R2MODMAN_PROFILES_DIR:-$HOME/.config/r2modmanPlus-local/Valheim/profiles}"
SERVER_DIR="${VALHEIM_SERVER_DIR:-$(dirname "${VALHEIM_DIR:-/}")/Valheim dedicated server}"

# The mod repo for a name ("PaintBrush", "Valheim-PaintBrush") or a path; empty when there isn't one.
mod_repo() {
    local arg="$1"
    if [[ -d "$arg" && -f "$arg/manifest.json" ]]; then
        (cd "$arg" && pwd)
    elif [[ -d "$GITHUB_DIR/$arg" && -f "$GITHUB_DIR/$arg/manifest.json" ]]; then
        echo "$GITHUB_DIR/$arg"
    elif [[ -d "$GITHUB_DIR/Valheim-$arg" && -f "$GITHUB_DIR/Valheim-$arg/manifest.json" ]]; then
        echo "$GITHUB_DIR/Valheim-$arg"
    fi
}

# The repo's csproj.
mod_csproj() { ls "$1"/*.csproj 2>/dev/null | head -1; }

# The DLL name (the csproj's AssemblyName, or the csproj's file name).
mod_assembly() {
    local csproj name
    csproj="$(mod_csproj "$1")"
    name="$(grep -oP '(?<=<AssemblyName>)[^<]+' "$csproj" | head -1)"
    echo "${name:-$(basename "$csproj" .csproj)}"
}

# The Thunderstore name and version from manifest.json.
mod_name() { grep -oP '"name"\s*:\s*"\K[^"]+' "$1/manifest.json" | head -1; }
mod_version() { grep -oP '"version_number"\s*:\s*"\K[^"]+' "$1/manifest.json" | head -1; }

# The newest Release build of the mod's DLL.
mod_dll() {
    local repo="$1" asm
    asm="$(mod_assembly "$repo")"
    find "$repo/bin/Release" -name "$asm.dll" -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-
}

# Running Valheim processes ("client", "server"), one per line.
valheim_running() {
    pidof valheim.x86_64 >/dev/null && echo client
    pidof valheim_server.x86_64 >/dev/null && echo server
    true
}
