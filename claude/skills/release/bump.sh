#!/usr/bin/env bash
# Sets a mod's version everywhere CI checks it and turns "## Unreleased" into "## <version>".
# Usage: bump.sh <mod> <version>
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

[[ $# -eq 2 ]] || { sed -n '2,3p' "$0"; exit 1; }
repo="$(mod_repo "$1")"; version="$2"
[[ -n "$repo" ]] || { echo "No mod repo for $1" >&2; exit 1; }
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version must be X.Y.Z" >&2; exit 1; }
cd "$repo"

old="$(mod_version "$repo")"
top="$(grep -m1 '^## ' CHANGELOG.md)"
case "$top" in
    "## Unreleased") sed -i "0,/^## Unreleased\$/s//## $version/" CHANGELOG.md ;;
    "## $version") ;;
    *) echo "CHANGELOG's top heading is '$top': put this release's lines under '## Unreleased' first." >&2; exit 1 ;;
esac

csproj="$(mod_csproj "$repo")"
sed -i -E "s/(\"version_number\"\s*:\s*\")[^\"]+/\1$version/" manifest.json
sed -i -E "s#<Version>[^<]+</Version>#<Version>$version</Version>#" "$csproj"
sed -i -E "s/(PluginVersion\s*=\s*\")[^\"]+/\1$version/" Plugin.cs

echo "$(mod_name "$repo"): $old -> $version"
bash .github/scripts/check-version.sh
git status --short
