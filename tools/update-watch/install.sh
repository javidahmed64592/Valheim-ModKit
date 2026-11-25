#!/usr/bin/env bash
# Install a systemd user unit that runs `game-check` whenever Steam updates Valheim, with a desktop notification.
#
#   tools/update-watch/install.sh [game-check options...]
#
# Needs VALHEIM_DIR and BEPINEX_PROFILE_DIR (the mods' builds read them). Options are passed to game-check, e.g. `--plugins <profile>/BepInEx/plugins`.
# `--decompiled ../valheim-decompiled` is added when that repository exists.
# Uninstall: systemctl --user disable --now valheim-game-check.path, then delete the two units.
set -euo pipefail

: "${VALHEIM_DIR:?Set VALHEIM_DIR to the Valheim install folder}"
: "${BEPINEX_PROFILE_DIR:?Set BEPINEX_PROFILE_DIR to the BepInEx folder of the r2modman profile the mods build against}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

args=("$@")
decompiled="$(dirname "$repo")/valheim-decompiled"
if [[ -d "$decompiled/.git" && " ${args[*]-} " != *" --decompiled "* ]]; then
    args+=(--decompiled "$decompiled")
fi

mkdir -p "$units"
for unit in valheim-game-check.path valheim-game-check.service; do
    sed -e "s|@GAME_DIR@|$VALHEIM_DIR|g" \
        -e "s|@REPO@|$repo|g" \
        -e "s|@BEPINEX_PROFILE_DIR@|$BEPINEX_PROFILE_DIR|g" \
        -e "s|@PATH@|$HOME/.dotnet/tools:$(dirname "$(command -v uv)"):$(dirname "$(command -v dotnet)"):/usr/bin:/bin|g" \
        -e "s|@SLEEP@|$(command -v sleep)|g" \
        -e "s|@UV@|$(command -v uv)|g" \
        -e "s|@ARGS@|${args[*]-}|g" \
        "$here/$unit" > "$units/$unit"
done
systemctl --user daemon-reload
systemctl --user enable --now valheim-game-check.path
echo "Watching $VALHEIM_DIR/valheim_Data/Managed/assembly_valheim.dll"
echo "Test it with: systemctl --user start valheim-game-check.service (then journalctl --user -u valheim-game-check)"
