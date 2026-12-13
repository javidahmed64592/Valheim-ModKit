#!/usr/bin/env bash
# Starts the dedicated server with the Dev profile's plugins, waits for the world, stops it cleanly and
# summarises what the user's mods logged.
# Usage: server-check.sh [--disable <mod> "<Feature>[,<Feature>...]"]... [--log <file>] [--force]
#   --disable  turns features off in the server's copy of that mod's cfg for this run only (restored after).
#   --log      where to keep the full log (default: a new temp folder).
#   --force    run even though the game client is open.
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

log=""
force=false
declare -a disable_mods=() disable_features=()
while (($#)); do
    case "$1" in
        --disable) disable_mods+=("$2"); disable_features+=("$3"); shift 2 ;;
        --log) log="$2"; shift ;;
        --force) force=true ;;
        -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; exit 1 ;;
    esac
    shift
done
log="${log:-$(mktemp -d)/server.log}"

if pidof valheim_server.x86_64 >/dev/null; then
    echo "The dedicated server is already running (pid $(pidof valheim_server.x86_64)). Stop it first if it's yours." >&2
    exit 1
fi
if pidof valheim.x86_64 >/dev/null && ! $force; then
    echo "The game client is open: the user may be playing. Ask before running, then pass --force." >&2
    exit 1
fi

cd "$SERVER_DIR"
config="$SERVER_DIR/BepInEx/config"
declare -a backups=()
restore() {
    for b in "${backups[@]}"; do mv -f "$b" "${b%.server-check-backup}"; done
}
trap restore EXIT

for i in "${!disable_mods[@]}"; do
    repo="$(mod_repo "${disable_mods[$i]}")"
    [[ -n "$repo" ]] || { echo "No mod repo for ${disable_mods[$i]}" >&2; exit 1; }
    guid="$(grep -oP 'PluginGUID\s*=\s*"\K[^"]+' "$repo/Plugin.cs" | head -1)"
    cfg="$config/$guid.cfg"
    [[ -f "$cfg" ]] || { echo "No server cfg $cfg yet: run once without --disable first." >&2; exit 1; }
    cp "$cfg" "$cfg.server-check-backup"
    backups+=("$cfg.server-check-backup")
    sed -i "s/^DisabledFeatures = .*/DisabledFeatures = ${disable_features[$i]}/" "$cfg"
    echo "Turned off in $guid: ${disable_features[$i]}"
done

rm -f BepInEx/LogOutput.log
./start_server_bepinex.sh >/dev/null 2>&1 &
connected=false
for _ in $(seq 1 90); do
    if grep -q "Game server connected" BepInEx/LogOutput.log 2>/dev/null; then connected=true; break; fi
    if ! pidof valheim_server.x86_64 >/dev/null && [[ -f BepInEx/LogOutput.log ]] && ((SECONDS > 20)); then break; fi
    sleep 2
done
sleep 5
cp BepInEx/LogOutput.log "$log" 2>/dev/null || true
if pidof valheim_server.x86_64 >/dev/null; then
    kill -INT $(pidof valheim_server.x86_64)
    for _ in $(seq 1 15); do pidof valheim_server.x86_64 >/dev/null || break; sleep 2; done
    pidof valheim_server.x86_64 >/dev/null && kill -9 $(pidof valheim_server.x86_64)
fi

# Headless noise from the game, Jotunn and other mods: never ours.
noise='MockManager\] Not fixing|HDR Render Texture|image effect Main Camera|AmplifyOcclusion|custom render path shader|AsyncResourceUpload failed|Missing audio clip|altbiome|video decode shader|Could not find material Hidden/Video'

echo "== Result: $($connected && echo "world loaded (Game server connected)" || echo "WORLD DID NOT LOAD")"
echo "== Our mods loaded:"
grep -oP 'Loading \[\K[^\]]+(?=\] \(javidahmed64592\.)' "$log" | sed 's/^/   /' || echo "   none"
echo "== Features off or failed:"
grep -E 'Feature "[^"]+" is off|mod is off|SafePatcher' "$log" | sed -E 's/^\[[^]]+\] */   /' || echo "   none"
echo "== Warnings and errors (known noise left out):"
grep -E '^\[(Warning|Error|Fatal)' "$log" | grep -Ev "$noise" | sort | uniq -c | sort -rn | head -40 || echo "   none"
echo "== Full log: $log"
