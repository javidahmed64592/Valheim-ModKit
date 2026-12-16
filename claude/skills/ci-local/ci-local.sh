#!/usr/bin/env bash
# Runs a Valheim mod repo's CI checks locally.
# Usage: ci-local.sh [--full] [<mod>]   (<mod> defaults to the current folder)
#   quick (default): on the working tree, as it is: format check, Release build, collection-constructor
#                    grep (CI's newer SDK flags IDE0028 on these), unit tests if it has any, version check.
#   --full:          every step of ci.yml and package.yml on a clean worktree of HEAD with GITHUB_ACTIONS=true,
#                    which builds against the NuGet game DLLs with warnings as errors, as CI does.
set -uo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

full=false
target="."
for arg in "$@"; do
    case "$arg" in
        --full) full=true ;;
        -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
        *) target="$arg" ;;
    esac
done
repo="$(mod_repo "$target")"
[[ -n "$repo" ]] || { echo "Not a Valheim mod repo: $target" >&2; exit 1; }
[[ -f "$CHECK_VERSION" && -f "$PACKAGE" ]] || { echo "Clone javidahmed64592/actions-valheim-mods into $GITHUB_DIR first: its scripts run here too." >&2; exit 1; }

failed=()
step() {
    local name="$1"; shift
    local out
    if out="$("$@" 2>&1)"; then
        echo "ok    $name"
    else
        echo "FAIL  $name"
        echo "$out" | grep -E "error|warning|FAIL|mismatch|vulnerable|differ|IDE0028|^  " | sort -u | head -30 | sed 's/^/      /'
        failed+=("$name")
    fi
}

collections() {
    ! grep -rnE '(List|Dictionary|HashSet|Queue|Stack|SortedDictionary|SortedList|LinkedList)<[^=;]*>\??\s+[A-Za-z_][A-Za-z0-9_]*\s*=\s*new\([^)]+\);|return new JArray\([^,]*$' \
        --include=*.cs --exclude-dir=obj --exclude-dir=bin . \
        | sed 's/$/   <- use [] or a collection expression; CI flags IDE0028/'
}
build_clean() {
    # CI treats warnings as errors, so a warning fails here too.
    local out
    out="$(dotnet build -c Release -nologo 2>&1)" || { echo "$out"; return 1; }
    ! grep -E "warning [A-Z]+[0-9]+" <<<"$out"
}
vulnerable() {
    local out
    out="$(dotnet list package --vulnerable --include-transitive 2>&1)"
    echo "$out"
    ! grep -q "has the following vulnerable packages" <<<"$out"
}
has_tests() { [[ -f tests/Tests.csproj ]]; }
format_tests() { dotnet format tests --verify-no-changes; }
run_tests() {
    # As in build_clean: CI treats warnings as errors.
    local out
    out="$(dotnet test tests -nologo 2>&1)" || { echo "$out"; return 1; }
    ! grep -E "warning [A-Z]+[0-9]+" <<<"$out"
}

if $full; then
    work="$(mktemp -d)"
    git -C "$repo" worktree add --detach -q "$work/repo" HEAD || exit 1
    trap 'git -C "$repo" worktree remove --force "$work/repo"; rm -rf "$work"' EXIT
    cd "$work/repo"
    export GITHUB_ACTIONS=true
    echo "Full CI on $(git log --oneline -1) (clean worktree, GITHUB_ACTIONS=true)"
    step "restore" dotnet restore
    step "format" dotnet format --verify-no-changes --no-restore
    step "build" dotnet build --no-restore -c Release
    step "collections" collections
    if has_tests; then
        step "format tests" format_tests
        step "unit tests" run_tests
    fi
    step "package" bash "$PACKAGE"
    step "version" bash "$CHECK_VERSION"
    step "vulnerable packages" vulnerable
else
    cd "$repo"
    echo "Quick checks on $(basename "$repo") working tree ($(git branch --show-current))"
    step "format" dotnet format --verify-no-changes --no-restore
    step "build (no warnings)" build_clean
    step "collections" collections
    if has_tests; then
        step "format tests" format_tests
        step "unit tests" run_tests
    fi
    step "version" bash "$CHECK_VERSION"
fi

if ((${#failed[@]})); then
    echo "Failed: ${failed[*]}"
    exit 1
fi
echo "All passed."
