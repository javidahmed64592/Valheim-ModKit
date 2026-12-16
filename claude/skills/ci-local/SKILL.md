---
name: ci-local
description: Run a Valheim mod repo's CI checks locally (format, Release build with no warnings, IDE0028 collection-constructor grep, unit tests, version check; --full adds a clean worktree build with GITHUB_ACTIONS=true, packaging and the vulnerable-package audit). Use before committing or pushing C#, and when GitHub Actions is slow or a CI failure needs reproducing.
---

# Run CI locally

```bash
~/.claude/skills/ci-local/ci-local.sh [--full] [<mod>]     # <mod> defaults to the current folder
```

- **Quick (default)**, on the working tree as it is, a few seconds:
  - `dotnet format --verify-no-changes --no-restore`: `dotnet build` doesn't report the IDE style errors CI fails on.
  - Release build, failing on any warning: CI treats warnings as errors.
  - The collection-constructor grep: CI's newer SDK flags IDE0028 on `List<T> x = new(capacity)` and `new(StringComparer...)`, which local builds miss. Use `[]`.
  - The unit tests in `tests/`, if the mod has any: format check, then `dotnet test tests`, failing on any warning.
  - `check-version.sh`: manifest, csproj, `PluginVersion` and the top CHANGELOG heading agree (`## Unreleased` is allowed).
- **`--full`** runs what the mods' CI does (the actions in `actions-valheim-mods`, whose scripts it runs from the copy next to the mods) on a clean `git worktree` of HEAD (so uncommitted changes are left out) with `GITHUB_ACTIONS=true`, which builds against the NuGet game DLLs like CI does. Use it when Actions is delayed, or to reproduce a CI-only failure.

A pre-push hook runs the quick checks before any `git push` I make in a mod repo, and blocks the push if one fails.

**Unit test failures that aren't the mod's fault:**
- `ECall methods must be packaged into a system module`: the test reached the engine (GameObjects, `Quaternion.Euler`, `ZDO`), which only works in the game. Test a method that doesn't.
- `new Attack()` fails the same way, because its field initializers create an `AnimationCurve`. Use `RuntimeHelpers.GetUninitializedObject(typeof(Attack))` and set the fields the test needs.
- Anything that logs through `UnityEngine.Debug` throws, so a test of a path that logs an error fails on the log call.
- `AccessTools` fails in its type initializer on .NET 10. Use plain reflection.
- Every test that touches the mod fails with `Undefined resource string ID:0x80070057`: the mod's DLL has an `IgnoresAccessChecksTo("")` attribute. `RemoveEmptyPublicizerAttribute` in `Directory.Build.props` drops it, so check that the mod has the current copy, then delete `obj` and `bin/Debug` and run again.

**Formatter pitfalls CI still catches:**
- Range checks with negative literals: `dotnet format` rewrites them into a pattern that CI's SDK then flags as IDE0047. Use `Mathf.Abs(t - 0.5f) > 0.501f` instead.
- Nested ternaries trip RCS1238 and if/return chains trip IDE0046. A switch expression with `when` guards satisfies both.
