---
name: new-mod
description: Create a new Valheim mod repository from the mod template (Plugin, SafePatcher, translations, CI, packaging), check it builds and loads, and set up its GitHub repo once the user agrees. Use when the user wants to start a new mod.
---

# Start a new mod

**1. Agree the basics with the user:**
- the name, in PascalCase, e.g. `BetterFishing`;
- a one-line description of at most 250 characters, which goes in the README, manifest and csproj;
- whether it has hotkeys (`--keys`).

Look for notes on the mod in memory first. What was decided goes in the new mod's `docs/design.md`, which the template starts.

**2. Create and check it:**
```bash
~/.claude/skills/new-mod/new-mod.sh <Name> "<description>" [--keys]
```
This makes `Valheim-<Name>` next to the other mods with `dotnet new valheim-mod`, then runs `git init` and the first commit. Then it runs:
- the full local CI;
- the quick checks;
- `drift`;
- a deploy to the Dev profile.

Then run the `server-check` skill: the new mod should load at 0.1.0 with no warnings.

**3. Ask the user before publishing anything.** When they agree:
```bash
cd Valheim-<Name>   # next to the other mods
gh repo create javidahmed64592/Valheim-<Name> --public --source . --description "<description>" --push
```
The GitHub description must match the manifest's.

**4. Set up the workspace:** add the repo to the VS Code workspace, and link its Claude memory folder to the shared one (see the shared-memory note in memory).

**What the template gives:**
- `Plugin.cs` with GUID `javidahmed64592.<name>`, `NetworkCompatibility(NotEnforced, None)` and the SafePatcher wiring. Change the compatibility level if the mod needs it, following the code standards.
- Translations with the token prefix `<name>_`.
- `Core/ConfigReload.cs`, which reloads the config when its file changes. Read settings through `.Value` when they're used rather than copying them at startup, or mark startup-only ones with `ConfigReload.NeedsRestart(...)`.
- `tests/`, unit tests run with `dotnet test tests`, starting with `TranslationsTests` (every token in the code has English text). Put logic that doesn't need the engine in its own methods and test it; `TestEnvironment.NewConfig()` gives `BindConfig` a config file.
- The README sections the docs conventions ask for.
- `docs/design.md` to fill in, and a `CLAUDE.md` that points to it and the guide.
- `CHANGELOG.md` at `## 0.1.0`.
- A placeholder `icon.png`, which needs replacing before the first release.
- `--keys` adds `Core/KeyBinding.cs` and the debug-key combo patch.

**Changing the template itself:** edit `Valheim-ModKit/mod-template/`, then run `tools/template-check/check.sh`. It creates a mod with and without `--keys`, then runs the full CI, the local build and drift on each. A change to a shared file also shows up in `modkit drift` for every mod.
