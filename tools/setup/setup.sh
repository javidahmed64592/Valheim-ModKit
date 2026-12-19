#!/usr/bin/env bash
# Set up this machine for the Valheim mods, or check that it still is (after moving folders, a new Steam library or
# a new machine). Safe to run again: each step only changes what's missing or out of date.
#
#   tools/setup/setup.sh [--check] [--profile <name>] [--plugins <dir>]...
#
#   --check    Only report; change nothing. Exits with 1 if anything needs doing.
#   --profile  The r2modman profile the mods build against and DevHarness plays (default: Dev).
#   --plugins  A plugins folder whose published DLLs game-check also checks, for the update watcher and the
#              session-start hook (e.g. ~/.config/r2modmanPlus-local/Valheim/profiles/Modded/BepInEx/plugins).
#
# What it looks after, in order: the tools, the game, the profile, VALHEIM_DIR and BEPINEX_PROFILE_DIR in
# ~/.config/environment.d, the Claude Code skills and hooks, the update watcher, ../valheim-decompiled, BepInEx on the
# dedicated server, and a build of DevHarness. docs/source/guide/setup.rst explains each one.
set -uo pipefail
here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
source "$repo/claude/lib.sh"

check=false
profile=Dev
plugins=()
while (($#)); do
    case "$1" in
        --check) check=true ;;
        --profile) profile="$2"; shift ;;
        --plugins) plugins+=("$(readlink -f "$2")"); shift ;;
        -h | --help) sed -n '2,14p' "$0"; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done

env_file="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d/valheim-modding.conf"
settings="$HOME/.claude/settings.json"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
decompiled="$GITHUB_DIR/valheim-decompiled"
devharness="$GITHUB_DIR/Valheim-DevHarness"
watch_args=()
for dir in "${plugins[@]}"; do watch_args+=(--plugins "$dir"); done

todo=0
changed=0
env_changed=false
ok() { printf '  ok     %s\n' "$1"; }
fixed() { printf '  fixed  %s\n' "$1"; changed=$((changed + 1)); }
# Something that needs doing: in --check mode always, otherwise only what this script can't do itself.
needs() { printf '  TODO   %s\n' "$1"; todo=$((todo + 1)); }
note() { printf '  note   %s\n' "$1"; }
step() { printf '\n%s\n' "$1"; }

# --- Tools ------------------------------------------------------------------------------------------------------
step "Tools"
for tool in git uv dotnet jq python3; do
    if command -v "$tool" >/dev/null; then ok "$tool"; else needs "$tool isn't installed, and everything needs it"; fi
done
for tool in gamescope xdotool; do
    if command -v "$tool" >/dev/null; then ok "$tool"; else needs "$tool isn't installed: DevHarness needs it"; fi
done
ilspy="$(command -v ilspycmd || echo "$HOME/.dotnet/tools/ilspycmd")"
if [[ -x "$ilspy" ]]; then
    ok "ilspycmd"
elif $check || ! command -v dotnet >/dev/null; then
    needs "ilspycmd: dotnet tool install -g ilspycmd (game-check --decompiled needs it)"
elif dotnet tool install -g ilspycmd >/dev/null 2>&1; then
    fixed "ilspycmd installed with dotnet tool install -g"
else
    needs "ilspycmd: dotnet tool install -g ilspycmd failed"
fi

# --- The game ---------------------------------------------------------------------------------------------------
step "The game"
game_ok() { [[ -f "$1/valheim_Data/Managed/assembly_valheim.dll" ]]; }
steam_libraries() {
    local vdf
    for vdf in "$HOME/.local/share/Steam/steamapps/libraryfolders.vdf" "$HOME/.steam/steam/steamapps/libraryfolders.vdf"; do
        [[ -f "$vdf" ]] && grep -oP '"path"\s+"\K[^"]+' "$vdf"
    done | sort -u
}
game_dir="${VALHEIM_DIR:-}"
SERVER_DIR="${VALHEIM_SERVER_DIR:-}"
if [[ -n "$game_dir" ]] && game_ok "$game_dir"; then
    ok "Valheim in $game_dir"
else
    [[ -n "$game_dir" ]] && note "VALHEIM_DIR is $game_dir, but the game isn't there"
    game_dir=""
    while read -r library; do
        if game_ok "$library/steamapps/common/Valheim"; then game_dir="$library/steamapps/common/Valheim"; break; fi
    done < <(steam_libraries)
    if [[ -n "$game_dir" ]]; then
        ok "Valheim found in a Steam library: $game_dir"
    else
        needs "Valheim isn't installed in any Steam library: install it, or set VALHEIM_DIR"
    fi
fi
[[ -n "$game_dir" && -z "$SERVER_DIR" ]] && SERVER_DIR="$(dirname "$game_dir")/Valheim dedicated server"

# --- The profile ------------------------------------------------------------------------------------------------
step "The $profile profile"
profile_dir="$PROFILES_DIR/$profile"
bepinex="$profile_dir/BepInEx"
if [[ -d "$bepinex/core" ]]; then
    ok "BepInEx in $profile_dir"
    if compgen -G "$bepinex/plugins/ValheimModding-Jotunn" >/dev/null; then
        ok "Jotunn, which the mods build against"
    else
        needs "Jotunn isn't in the $profile profile: add it in r2modman"
    fi
else
    needs "No r2modman profile $profile with BepInEx in $PROFILES_DIR: make it in r2modman, with BepInExPack_Valheim and Jotunn"
fi

# --- Environment ------------------------------------------------------------------------------------------------
step "Environment ($env_file)"
wanted_env=""
if [[ -n "$game_dir" && -d "$bepinex/core" ]]; then
    wanted_env="# Valheim modding: written by Valheim-ModKit's tools/setup/setup.sh. The mods' builds and ModKit read these.
VALHEIM_DIR=$game_dir
BEPINEX_PROFILE_DIR=$bepinex
PATH=\${HOME}/.dotnet/tools:\${PATH}
"
    # The values count, not how the file is written: read it as systemd does, with ${HOME} and ${PATH} expanded.
    current_env="$(
        [[ -f "$env_file" ]] || exit 0
        unset VALHEIM_DIR BEPINEX_PROFILE_DIR
        set -a && source "$env_file" 2>/dev/null
        echo "${VALHEIM_DIR:-}|${BEPINEX_PROFILE_DIR:-}|$([[ ":$PATH:" == *":$HOME/.dotnet/tools:"* ]] && echo tools)"
    )"
    if [[ "$current_env" == "$game_dir|$bepinex|tools" ]]; then
        ok "VALHEIM_DIR and BEPINEX_PROFILE_DIR"
    elif $check; then
        needs "VALHEIM_DIR and BEPINEX_PROFILE_DIR aren't set there, or point at old folders"
    else
        mkdir -p "$(dirname "$env_file")"
        printf '%s' "$wanted_env" > "$env_file"
        fixed "VALHEIM_DIR and BEPINEX_PROFILE_DIR written"
        env_changed=true
    fi
    # The rest of this script, and what it runs, uses the new values.
    export VALHEIM_DIR="$game_dir" BEPINEX_PROFILE_DIR="$bepinex"
    case ":$PATH:" in *":$HOME/.dotnet/tools:"*) ;; *) export PATH="$HOME/.dotnet/tools:$PATH" ;; esac
    if ! grep -qs 'valheim-modding.conf' "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.profile" "$HOME/.bash_profile"; then
        note "Terminals get these after logging in again. To read them in every new shell straight away, add to ~/.bashrc:"
        note "  set -a; . \"$env_file\"; set +a"
    fi
else
    needs "Can't write it until the game and the profile are there"
fi

# --- Claude Code ------------------------------------------------------------------------------------------------
step "Claude Code"
claude_ok=true
for skill in "$repo"/claude/skills/*/ "$devharness"/claude/skills/*/; do
    [[ -d "$skill" ]] || continue
    [[ "$(readlink -f "$HOME/.claude/skills/$(basename "$skill")")" == "$(readlink -f "$skill")" ]] || claude_ok=false
done
grep -qsF "$repo/claude/hooks/pre-push-check.py" "$settings" || claude_ok=false
command -v devharness >/dev/null || claude_ok=false
if $claude_ok; then
    ok "skills, pre-push hook and the devharness command"
elif $check; then
    needs "skills, pre-push hook or the devharness command missing or pointing elsewhere: claude/install.sh"
elif "$repo/claude/install.sh" >/dev/null; then
    fixed "skills, pre-push hook and the devharness command (claude/install.sh)"
else
    needs "claude/install.sh failed: run it to see why"
fi

# The SessionStart hook runs game-check when a session starts in a mod repository.
hook_command="$repo/tools/update-watch/session-start.sh${watch_args[*]:+ ${watch_args[*]}}"
hook_state="$(python3 - "$settings" "$hook_command" "$check" <<'PY'
import json, os, sys
path, command, check = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
settings = json.load(open(path)) if os.path.exists(path) else {}
entries = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
ours = [h for e in entries for h in e.get("hooks", []) if "update-watch/session-start.sh" in h.get("command", "")]
if [h["command"] for h in ours] == [command]:
    print("ok")
    sys.exit()
if check:
    print("todo")
    sys.exit()
for entry in entries:
    entry["hooks"] = [h for h in entry.get("hooks", []) if h not in ours]
entries[:] = [e for e in entries if e.get("hooks")]
entries.append({"matcher": "startup|resume|clear", "hooks": [{"type": "command", "command": command, "timeout": 600}]})
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path + ".tmp", "w") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")
os.replace(path + ".tmp", path)
print("fixed")
PY
)"
case "$hook_state" in
    ok) ok "session-start hook" ;;
    fixed) fixed "session-start hook in $settings" ;;
    *) needs "session-start hook missing, or with other paths or --plugins" ;;
esac

# --- Update watcher ---------------------------------------------------------------------------------------------
step "Update watcher (tools/update-watch)"
service="$units/valheim-game-check.service"
watch_ok=false
if [[ -f "$service" && -n "$game_dir" ]] && grep -qF "WorkingDirectory=$repo" "$service" &&
    grep -qF -- "--game-dir $game_dir " "$service" && grep -qF -- "${watch_args[*]-}" "$service" &&
    systemctl --user is-enabled valheim-game-check.path >/dev/null 2>&1; then
    watch_ok=true
fi
if $watch_ok; then
    ok "runs game-check when Steam updates the game"
elif $check || [[ -z "$game_dir" || ! -d "$bepinex/core" ]]; then
    needs "the systemd unit is missing, off, or has old paths: tools/update-watch/install.sh${watch_args[*]:+ ${watch_args[*]}}"
elif "$repo/tools/update-watch/install.sh" "${watch_args[@]}" >/dev/null; then
    fixed "systemd unit installed with the current paths"
else
    needs "tools/update-watch/install.sh failed: run it to see why"
fi

# --- Decompiled game --------------------------------------------------------------------------------------------
step "Decompiled game ($decompiled)"
if [[ -d "$decompiled/.git" ]]; then
    if [[ -n "$(git -C "$decompiled" remote)" ]]; then
        needs "it has a remote, and must never have one (it's the game's code): git -C $decompiled remote remove <name>"
    elif [[ -z "$(git -C "$decompiled" log --oneline -1 2>/dev/null)" ]]; then
        needs "the repository is empty: run game-check with --decompiled"
    else
        ok "$(git -C "$decompiled" log --format=%s -1)"
    fi
elif $check || [[ -z "$game_dir" ]]; then
    needs "missing: uv run modkit game-check --decompiled ../valheim-decompiled creates it"
else
    echo "  Decompiling and checking every mod against the game (about a minute)..."
    (cd "$repo" && uv run --quiet modkit game-check --decompiled "$decompiled" >/dev/null 2>&1)
    if [[ -d "$decompiled/.git" ]] && [[ -n "$(git -C "$decompiled" log --oneline -1 2>/dev/null)" ]]; then
        fixed "decompiled: $(git -C "$decompiled" log --format=%s -1)"
    else
        needs "game-check --decompiled didn't create it: run it to see why"
    fi
fi

# --- Dedicated server -------------------------------------------------------------------------------------------
step "Dedicated server (${SERVER_DIR:-next to the game})"
if [[ -z "$SERVER_DIR" ]]; then
    needs "can't look for it until the game is found"
elif [[ ! -x "$SERVER_DIR/valheim_server.x86_64" ]]; then
    needs "not installed: install \"Valheim Dedicated Server\" in Steam (steam steam://install/896660), or set VALHEIM_SERVER_DIR"
elif [[ ! -d "$bepinex/core" ]]; then
    needs "can't give it BepInEx until the $profile profile has it"
else
    # Its own BepInEx core, config and start script, the profile's plugins through a link.
    missing=()
    cmp -s "$bepinex/core/BepInEx.Preloader.dll" "$SERVER_DIR/BepInEx/core/BepInEx.Preloader.dll" || missing+=("BepInEx core")
    for file in doorstop_libs doorstop_config.ini start_server_bepinex.sh; do
        [[ -e "$SERVER_DIR/$file" ]] || missing+=("$file")
    done
    link="$SERVER_DIR/BepInEx/plugins"
    plugins_ok=false
    [[ -L "$link" && "$(readlink -f "$link")" == "$(readlink -f "$bepinex/plugins")" ]] && plugins_ok=true
    $plugins_ok || missing+=("plugins link to $profile")
    if ((${#missing[@]} == 0)); then
        ok "BepInEx, with the $profile profile's plugins"
    elif $check; then
        needs "missing or out of date: $(IFS=,; echo "${missing[*]}" | sed 's/,/, /g')"
    elif [[ -e "$link" && ! -L "$link" ]] && [[ -n "$(ls -A "$link" 2>/dev/null)" ]]; then
        needs "$link is a folder with files in it: move them, then run this again to link it to $profile"
    else
        mkdir -p "$SERVER_DIR/BepInEx/config" "$SERVER_DIR/BepInEx/patchers"
        rm -rf "$SERVER_DIR/BepInEx/core" && cp -r "$bepinex/core" "$SERVER_DIR/BepInEx/core"
        rm -rf "$SERVER_DIR/doorstop_libs" && cp -r "$profile_dir/doorstop_libs" "$SERVER_DIR/doorstop_libs"
        for file in doorstop_config.ini winhttp.dll changelog.txt; do
            [[ -f "$profile_dir/$file" ]] && cp "$profile_dir/$file" "$SERVER_DIR/$file"
        done
        if [[ ! -f "$SERVER_DIR/start_server_bepinex.sh" ]]; then
            # Kept if it's there, as it may have been changed. A test server stays out of the public list.
            cp "$profile_dir/start_server_bepinex.sh" "$SERVER_DIR/"
            grep -q -- '-public' "$SERVER_DIR/start_server_bepinex.sh" ||
                sed -i 's/^\(exec \.\/valheim_server\.x86_64 .*\)$/\1 -public 0/' "$SERVER_DIR/start_server_bepinex.sh"
            chmod +x "$SERVER_DIR/start_server_bepinex.sh"
        fi
        [[ -f "$SERVER_DIR/BepInEx/config/BepInEx.cfg" || ! -f "$bepinex/config/BepInEx.cfg" ]] ||
            cp "$bepinex/config/BepInEx.cfg" "$SERVER_DIR/BepInEx/config/"
        $plugins_ok || { rm -rf "$link"; ln -s "$bepinex/plugins" "$link"; }
        fixed "BepInEx from the $profile profile: $(IFS=,; echo "${missing[*]}" | sed 's/,/, /g')"
    fi
fi

# --- DevHarness -------------------------------------------------------------------------------------------------
step "DevHarness ($devharness)"
dll="$devharness/bin/Release/DevHarness.dll"
if [[ ! -d "$devharness" ]]; then
    needs "not next to this repository: clone Valheim-DevHarness to test mods in the real game"
elif [[ -f "$dll" ]]; then
    ok "built: devharness plays with $dll"
elif $check || [[ -z "$game_dir" || ! -d "$bepinex/core" ]]; then
    needs "not built: dotnet build -c Release in $devharness"
elif (cd "$devharness" && dotnet build -c Release -nologo >/dev/null 2>&1); then
    fixed "built: devharness plays with $dll"
else
    needs "dotnet build -c Release failed in $devharness: run it to see why"
fi

# --- Summary ----------------------------------------------------------------------------------------------------
echo
if ((todo == 0 && changed == 0)); then
    echo "Everything is set up."
elif ((todo == 0)); then
    echo "Set up: $changed fixed."
else
    echo "$todo to do$( ((changed)) && echo ", $changed fixed")."
fi
$env_changed && echo "Log out and in again (or at least restart your editor and terminals), so everything sees the new variables."
((todo == 0))
