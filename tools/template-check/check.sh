#!/usr/bin/env bash
# Checks that mod-template/ still makes a working mod: creates one with and one without --keys in a temp folder,
# then runs the full local CI (clean build as GitHub Actions does it, format, package, version, audit), a local build
# against the installed game, and the drift check on each. Run it after changing anything in mod-template/.
# Usage: tools/template-check/check.sh [--keep]   (--keep leaves the generated mods for a look)
set -uo pipefail
root="$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)"
keep=false
[[ "${1:-}" == "--keep" ]] && keep=true

work="$(mktemp -d)"
$keep || trap 'rm -rf "$work"' EXIT

# Installing from the folder again picks up any change to template.json.
dotnet new install "$root/mod-template" --force >/dev/null || { echo "FAIL  install the template"; exit 1; }

failed=0
# The template's own tests only read the mod's files, so this one calls an internal class, as real tests do.
add_internal_test() {
    cat >"$1/tests/InternalsTests.cs" <<EOF
using $2.Core;

using Xunit;

namespace $2.Tests;

public class InternalsTests
{
    [Fact]
    public void InternalClassesCanBeUsed()
    {
        Assert.Equal("Test", new FeatureAttribute("Test").Name);
    }
}
EOF
}
make_mod() {
    local name="$1"; shift
    (cd "$work" && dotnet new valheim-mod -n "$name" -o "Valheim-$name" --description "Test mod made by template-check." "$@" >/dev/null) || return 1
    add_internal_test "$work/Valheim-$name" "$name"
    dotnet format "$work/Valheim-$name" >/dev/null || return 1
    git -C "$work/Valheim-$name" init -q -b main
    git -C "$work/Valheim-$name" add -A
    git -C "$work/Valheim-$name" -c user.name=check -c user.email=check@localhost commit -qm "From the template"
}

# One name sorts before the imports of BepInEx and the other ones, and one after.
for spec in "TemplateCheckKeys --keys" "ATemplateCheck"; do
    read -r name flags <<<"$spec"
    echo "== $name ${flags:-}"
    # shellcheck disable=SC2086
    if ! make_mod "$name" $flags; then echo "FAIL  dotnet new"; failed=1; continue; fi
    if ! "$root/claude/skills/ci-local/ci-local.sh" --full "$work/Valheim-$name" | sed 's/^/  /'; then failed=1; fi
    if ! "$root/claude/skills/ci-local/ci-local.sh" "$work/Valheim-$name" | sed 's/^/  /'; then failed=1; fi
done

echo "== drift"
if ! (cd "$root" && uv run modkit drift --mods-dir "$work") | sed 's/^/  /'; then failed=1; fi

$keep && echo "Generated mods kept in $work"
if ((failed)); then echo "Template check FAILED."; exit 1; fi
echo "Template check passed."
