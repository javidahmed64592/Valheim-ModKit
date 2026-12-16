#!/usr/bin/env bash
# Checks in the real game that mod-template/Core/SafePatcher.cs turns off the right feature when a patch breaks:
# a small mod calls a method that its stub DLL no longer has, in 19 ways, on a dedicated server with its own BepInEx
# and saves. What happens is compared with expected.txt. Run it after changing SafePatcher.cs. Takes about a minute.
#
# Usage: tools/safepatcher-check/check.sh [--source <SafePatcher.cs>] [--update]
#   --source  tests another copy, such as an older one or one that's broken on purpose.
#   --update  writes what happened to expected.txt. Look at the diff before committing it.
#
# Needs VALHEIM_DIR, BEPINEX_PROFILE_DIR (as the mods' builds do) and the dedicated server.
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
source "$here/../../claude/lib.sh"
: "${VALHEIM_DIR:?Set VALHEIM_DIR to the Valheim install folder}"
: "${BEPINEX_PROFILE_DIR:?Set BEPINEX_PROFILE_DIR to the BepInEx folder of a mod manager profile}"

code="$here/../../mod-template/Core/SafePatcher.cs"
update=false
while (($#)); do
    case "$1" in
        --source) code="$(realpath "$2")"; shift ;;
        --update) update=true ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; exit 1 ;;
    esac
    shift
done
[[ -x "$SERVER_DIR/valheim_server.x86_64" ]] || { echo "No dedicated server in $SERVER_DIR." >&2; exit 1; }
running="$(valheim_running | paste -sd, -)"
[[ -z "$running" ]] || { echo "Valheim is running ($running). Close it first." >&2; exit 1; }

work="$(mktemp -d)"
server=""
finish() {
    if [[ -n "$server" ]] && kill -0 "$server" 2>/dev/null; then
        kill -INT "$server"
        for _ in $(seq 1 30); do kill -0 "$server" 2>/dev/null || break; sleep 1; done
        kill -9 "$server" 2>/dev/null || true
    fi
    rm -rf "$work"
}
trap finish EXIT

cp -r "$here"/{game,stub,mod} "$work/"
rm -rf "$work"/*/{bin,obj} # an editor may have left these
build() { # build <project folder> <output folder> [options...]
    local out
    out="$(dotnet build "$work/$1" -c Release -nologo -o "$work/$2" "${@:3}" 2>&1)" || { echo "$out" | grep -E "error" | sort -u >&2; exit 1; }
}
build game out-game
build stub out-full -p:DefineConstants=FULL
rm -rf "$work/stub/obj"
build stub out-stripped
build mod out-mod "-p:Source=$code" "-p:Core=$here/../../mod-template/Core" "-p:GameDll=$work/out-game/FakeGame.dll" "-p:StubDll=$work/out-full/SafePatchStub.dll"

bepinex="$work/BepInEx"
mkdir -p "$bepinex/plugins"
cp -r "$BEPINEX_PROFILE_DIR/core" "$bepinex/"
cp "$work/out-mod/SafePatcherCheck.dll" "$work/out-game/FakeGame.dll" "$work/out-stripped/SafePatchStub.dll" "$bepinex/plugins/"

log="$bepinex/LogOutput.log"
(
    cd "$SERVER_DIR"
    export DOORSTOP_ENABLED=1 DOORSTOP_TARGET_ASSEMBLY="$bepinex/core/BepInEx.Preloader.dll" SteamAppId=892970
    export LD_LIBRARY_PATH="$BEPINEX_PROFILE_DIR/../doorstop_libs:./linux64:${LD_LIBRARY_PATH:-}"
    export LD_PRELOAD="libdoorstop_x64.so${LD_PRELOAD:+:$LD_PRELOAD}"
    exec ./valheim_server.x86_64 -batchmode -nographics -name check -port 2476 -world Check -password checking -public 0 -savedir "$work/saves"
) >"$work/server.log" 2>&1 &
server=$!
for _ in $(seq 1 180); do
    grep -aq "RESULT done" "$log" 2>/dev/null && break
    kill -0 "$server" 2>/dev/null || break
    sleep 1
done
grep -a "RESULT" "$log" 2>/dev/null | sed 's/.*RESULT //' | grep -v '^done$' >"$work/found.txt" || true
if ! grep -aq "RESULT done" "$log" 2>/dev/null; then
    echo "The scenarios didn't finish. The end of the log:" >&2
    tail -n 30 "$log" "$work/server.log" >&2 || true
    exit 1
fi

if $update; then
    cp "$work/found.txt" "$here/expected.txt"
    echo "Wrote $here/expected.txt."
elif diff -u --label expected --label found "$here/expected.txt" "$work/found.txt"; then
    echo "SafePatcher check passed: $(grep -c 'patched=' "$work/found.txt") scenarios."
else
    echo "SafePatcher check FAILED."
    exit 1
fi
