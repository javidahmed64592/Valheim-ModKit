#!/usr/bin/env bash
# Starts the dedicated server with the Dev profile's plugins, waits for the world, stops it cleanly and
# summarises what the user's mods logged.
# Usage: server-check.sh [--disable <mod> "<Feature>[,<Feature>...]"]... [--edit <mod> "<Key>=<Value>"]...
#                        [--log <file>] [--force]
#   --disable  turns features off in the server's copy of that mod's cfg for this run only (restored after).
#   --edit     once the world has loaded, sets Key in the server's copy of that mod's cfg (restored after), to
#              test that the mod reloads its config live; the summary shows its "Config reloaded" lines.
#   --log      where to keep the full log (default: a new temp folder).
#   --force    run even though the game client is open.
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

log=""
force=false
declare -a disable_mods=() disable_features=() edit_mods=() edit_values=()
while (($#)); do
    case "$1" in
        --disable) disable_mods+=("$2"); disable_features+=("$3"); shift 2 ;;
        --edit) edit_mods+=("$2"); edit_values+=("$3"); shift 2 ;;
        --log) log="$2"; shift ;;
        --force) force=true ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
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
    for b in "${backups[@]}"; do [[ -f "$b" ]] && mv -f "$b" "${b%.server-check-backup}"; done; true
}
trap restore EXIT

# Prints the server cfg of a mod and backs it up once, to be restored on exit.
mod_cfg() {
    local repo guid cfg
    repo="$(mod_repo "$1")"
    [[ -n "$repo" ]] || { echo "No mod repo for $1" >&2; return 1; }
    # Any case, so a mod that spells it PluginGuid is still found.
    guid="$(grep -oiP 'PluginGUID\s*=\s*"\K[^"]+' "$repo/Plugin.cs" | head -1)"
    [[ -n "$guid" ]] || { echo "No PluginGUID in $repo/Plugin.cs" >&2; return 1; }
    cfg="$config/$guid.cfg"
    [[ -f "$cfg" ]] || { echo "No server cfg $cfg yet: run once without --disable/--edit first." >&2; return 1; }
    [[ -f "$cfg.server-check-backup" ]] || cp "$cfg" "$cfg.server-check-backup"
    echo "$cfg"
}

for i in "${!edit_mods[@]}"; do
    cfg="$(mod_cfg "${edit_mods[$i]}")" || exit 1
    backups+=("$cfg.server-check-backup")
    key="${edit_values[$i]%%=*}"
    grep -q "^$key = " "$cfg" || { echo "No setting $key in $cfg" >&2; exit 1; }
done

for i in "${!disable_mods[@]}"; do
    cfg="$(mod_cfg "${disable_mods[$i]}")" || exit 1
    backups+=("$cfg.server-check-backup")
    sed -i "s/^DisabledFeatures = .*/DisabledFeatures = ${disable_features[$i]}/" "$cfg"
    # mod_cfg runs in a subshell, so its $guid is gone here; the cfg file is named after it.
    echo "Turned off in $(basename "$cfg" .cfg): ${disable_features[$i]}"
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
if $connected && ((${#edit_mods[@]})); then
    for i in "${!edit_mods[@]}"; do
        cfg="$(mod_cfg "${edit_mods[$i]}")"
        key="${edit_values[$i]%%=*}" value="${edit_values[$i]#*=}"
        sed -i "s/^$key = .*/$key = $value/" "$cfg"
        echo "Set $key = $value in $(basename "$cfg")"
    done
    sleep 5
fi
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
if ((${#edit_mods[@]})); then
    echo "== Config reloads:"
    grep -E 'Config reloaded' "$log" | sed -E 's/^\[[^]]+\] */   /' || echo "   none: the mod didn't reload its config"
fi
echo "== Warnings and errors (known noise left out):"
grep -E '^\[(Warning|Error|Fatal)' "$log" | grep -Ev "$noise" | sort | uniq -c | sort -rn | head -40 || echo "   none"
echo "== Full log: $log"
