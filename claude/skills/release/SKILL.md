---
name: release
description: Release a Valheim mod - bump the version in manifest, csproj, Plugin.cs and CHANGELOG, open or update the release PR, and after the user merges, tag v1+ releases. Use when the user asks for a release, a version bump, or to tag published mods.
---

# Release a mod

**1. Changelog.** Every user-facing change has a line under `## Unreleased` at the top of `CHANGELOG.md`. If the top heading is already a published version, add `## Unreleased` above it first. Lines are short and say what changed for the player.

**2. Pick the version.**
- Fixes only: patch (`0.7.0 → 0.7.1`). New features or changed behaviour: minor (`0.7.0 → 0.8.0`). v1.0.0 only when the user decides.
- A mod that has never been published stays at its first version: fold new lines in, don't bump.
- A mod's v1 PR also brings its `Core/SafePatcher.cs` up to the canonical copy in Valheim-AssetTools `mod-template/`, and removes its allowance from `mod-template/drift.toml`.
- Before releasing, run `uv run valheim-assets drift <mod>` in Valheim-AssetTools. Fix any shared file that differs, or explain why it's left.

**3. Bump.**
```bash
~/.claude/skills/release/bump.sh <mod> <X.Y.Z>
```
It sets all four places, renames `## Unreleased`, and runs `check-version.sh`. Then:
- Check that the README's first line, the manifest `description` and the csproj `<Description>` are still identical and still describe the mod (at most 250 characters).
- Run the `ci-local` skill.
- Commit as `Release X.Y.Z`, staging files by name. The user edits READMEs and screenshots alongside me, so never use `git commit -a`.

**4. The PR.**
- By default, a release PR on branch `release-X.Y.Z` after the feature PRs are merged.
- When the user asks to publish each PR as soon as it's merged, put the bump in the feature PR itself and add the version to its title, like `Copy colour with Shift+Middle-Click (1.1.0)`.

**5. After the user merges** (they publish on Thunderstore themselves):
- `git checkout main && git pull --prune`, then delete the merged local branch.
- Tag only v1.0.0 and later, and only when the user asks; pre-v1 releases are never tagged:
  ```bash
  ~/.claude/skills/release/tag.sh <mod>
  ```
  It checks that HEAD on main is the release commit, then creates and pushes the annotated tag `Release vX.Y.Z`.
- Update the published versions in the backlog memory.
