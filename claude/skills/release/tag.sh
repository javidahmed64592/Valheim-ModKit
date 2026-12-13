#!/usr/bin/env bash
# Tags a merged release on main: annotated "Release vX.Y.Z", pushed. Only for v1.0.0 and later.
# Usage: tag.sh <mod>
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/../../lib.sh"

repo="$(mod_repo "${1:-.}")"
[[ -n "$repo" ]] || { echo "No mod repo for ${1:-.}" >&2; exit 1; }
cd "$repo"
version="$(mod_version "$repo")"
[[ "${version%%.*}" -ge 1 ]] || { echo "$version is before v1: pre-v1 releases are never tagged." >&2; exit 1; }
[[ "$(git branch --show-current)" == main ]] || { echo "Switch to main first." >&2; exit 1; }
git pull -q --prune
if git rev-parse -q --verify "refs/tags/v$version" >/dev/null; then
    echo "v$version already exists on $(git rev-list -n1 --abbrev-commit "v$version")."; exit 0
fi
subject="$(git log -1 --format=%s)"
[[ "$subject" == *"$version"* ]] || { echo "HEAD ('$subject') isn't the $version release commit: tag it by hand." >&2; exit 1; }
git tag -a "v$version" -m "Release v$version"
# refs/tags/ in full: a branch named like the tag would make a plain name ambiguous.
git push -q origin "refs/tags/v$version"
echo "$(mod_name "$repo"): tagged v$version on $(git rev-parse --short HEAD) ($subject)"
