---
name: ci-local
description: Run a Valheim mod repo's CI checks locally (format, Release build with no warnings, IDE0028 collection-constructor grep, version check; --full adds a clean worktree build with GITHUB_ACTIONS=true, packaging and the vulnerable-package audit). Use before committing or pushing C#, and when GitHub Actions is slow or a CI failure needs reproducing.
---

# Run CI locally

```bash
~/.claude/skills/ci-local/ci-local.sh [--full] [<mod>]     # <mod> defaults to the current folder
```

- **Quick (default)**, on the working tree as it is, a few seconds:
  - `dotnet format --verify-no-changes --no-restore`: `dotnet build` doesn't report the IDE style errors CI fails on.
  - Release build, failing on any warning: CI treats warnings as errors.
  - The collection-constructor grep: CI's newer SDK flags IDE0028 on `List<T> x = new(capacity)` and `new(StringComparer...)`, which local builds miss. Use `[]`.
  - `check-version.sh`: manifest, csproj, `PluginVersion` and the top CHANGELOG heading agree (`## Unreleased` is allowed).
- **`--full`** runs every step of `ci.yml` and `package.yml` on a clean `git worktree` of HEAD (so uncommitted changes are left out) with `GITHUB_ACTIONS=true`, which builds against the NuGet game DLLs like CI does. Use it when Actions is delayed, or to reproduce a CI-only failure.

A pre-push hook runs the quick checks before any `git push` I make in a mod repo, and blocks the push if one fails.

**Formatter pitfalls CI still catches:**
- Range checks with negative literals: `dotnet format` rewrites them into a pattern that CI's SDK then flags as IDE0047. Use `Mathf.Abs(t - 0.5f) > 0.501f` instead.
- Nested ternaries trip RCS1238 and if/return chains trip IDE0046. A switch expression with `when` guards satisfies both.
