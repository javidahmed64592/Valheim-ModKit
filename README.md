[![Python](https://img.shields.io/badge/Python-3.13-3776AB.svg?style=flat&logo=python&logoColor=ffd343)](https://docs.python.org/3.13/)
[![CI](https://img.shields.io/github/actions/workflow/status/javidahmed64592/valheim-modkit/ci.yml?branch=main&style=flat-square&label=CI&logo=github)](https://github.com/javidahmed64592/valheim-modkit/actions/workflows/ci.yml)
[![Build](https://img.shields.io/github/actions/workflow/status/javidahmed64592/valheim-modkit/build.yml?branch=main&style=flat-square&label=Build&logo=github)](https://github.com/javidahmed64592/valheim-modkit/actions/workflows/build.yml)
[![Docs](https://img.shields.io/github/actions/workflow/status/javidahmed64592/valheim-modkit/docs.yml?branch=main&style=flat-square&label=Docs&logo=github)](https://github.com/javidahmed64592/valheim-modkit/actions/workflows/docs.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

<!-- omit from toc -->
# Valheim ModKit

The tools I make my Valheim mods with:

- **[Commands](#commands)** that read prefabs, meshes, scripts, translations and world saves straight from the game's files. They answer questions the code can't, because the answers are set in the Unity editor: how a piece is built, where its snap points are, or what its `Piece` fields say.
- **[A mod template](#mod-template)** that makes a complete mod repository: one that builds, passes CI and turns off just the feature that broke when a game update breaks a patch.
- **[Checks](#game-check)** that run every mod against the game after an update, and find shared files that have drifted apart.
- **[Claude Code skills](#claude-code-skills)** for deploying, testing, releasing and starting mods.
- **[A guide](docs/source/guide/standards.rst)** to the standards my mods follow, safe patching, and the pitfalls I ran into.

To test mods in the running game, see [Valheim-DevHarness](https://github.com/javidahmed64592/Valheim-DevHarness).

This isn't a mod. It reads the game's files in place and has none of them in it: everything it extracts goes to the git-ignored `out/` folder.

<!-- omit from toc -->
## Table of Contents
- [Setup](#setup)
- [Commands](#commands)
  - [find](#find)
  - [prefab](#prefab)
  - [profile](#profile)
  - [render](#render)
  - [cut](#cut)
  - [export](#export)
  - [survey](#survey)
  - [dump](#dump)
  - [loc](#loc)
  - [world](#world)
  - [index](#index)
  - [game-check](#game-check)
  - [drift](#drift)
- [Mod template](#mod-template)
- [How it works](#how-it-works)
- [Development](#development)
- [Claude Code skills](#claude-code-skills)
- [License](#license)

## Setup

To set up a whole machine for the mods (the environment, the Claude Code skills and hooks, the update watcher, the decompiled game, BepInEx on the dedicated server and DevHarness), or to put it right after moving folders:

```sh
tools/setup/setup.sh [--check] [--plugins <profile>/BepInEx/plugins]
```

The guide's *Setting up a machine* page explains each step. For ModKit alone, install the dependencies with [uv](https://docs.astral.sh/uv/):

```sh
uv sync
```

Point the tools at the Valheim install, either once in your shell profile or per command with `--game-dir`:

```sh
export VALHEIM_DIR=/path/to/steamapps/common/Valheim
```

This is the same variable the mods' `Directory.Build.props` uses.
Run any command with `uv run modkit <command>`, and add `--help` after a command to see all of its options.
Add `-v` before the command to log which bundles are loaded.

## Commands

### find

Find assets by a regular expression on their path. By default only prefabs are listed; use `--any` for meshes, textures and sounds.

```sh
uv run modkit find 'Pieces/.*(beam|pole)'
uv run modkit find 'shieldgenerator' --any
```

### prefab

Print a prefab's hierarchy with each node's transform and components:
- meshes, with vertex counts and whether they're readable at runtime
- materials and colliders
- LOD groups and script classes
- the snap points and beam axis
- for UI prefabs (such as `BuildUIV2`, the build menu), each RectTransform's anchors, position, size and pivot

```sh
uv run modkit prefab woodiron_beam
uv run modkit prefab woodiron_beam --root-space   # positions relative to the prefab root
uv run modkit prefab woodiron_beam --fields       # every field of Piece, WearNTear, ...
uv run modkit prefab woodiron_beam --json
```

### profile

Show where a mesh's detail sits along a beam's length. This is the command for shortening pieces without stretching their trims.
- **Axis:** the line between the two snap points (or the longest side for other pieces).
- **Rings:** the positions along that axis where vertices sit.
- **Plain gaps:** spans with no vertices, where the mesh is a straight extrusion and can be shortened without changing any shape.
- **Texture rate:** how fast the texture runs along each gap, so you can tell whether squashing it squashes the wood grain.

```sh
uv run modkit profile darkwood_beam
uv run modkit profile woodiron_beam --bins 40 --min-gap 0.1
```

### render

Render orthographic previews (front, top, side and iso by default) to `out/renders/<prefab>.png`, textured and with the snap points marked.
`--gaps` marks the edges of plain gaps and `--rings` marks every ring.

```sh
uv run modkit render darkwood_beam woodiron_beam --gaps
uv run modkit render stave_deco_beam_2m --views front iso --size 1400
```

### cut

Prototype shortening a beam without stretching its trims.
1. **Remove a slab:** take out a slab across the beam and slide the far end back to close the gap.
2. **Choose where:** search for the slab whose two faces have the same cross-section. Inside a plain stretch, a whole number of pattern repeats apart, or through a band works.
3. **Check continuity:** compare the sections just either side of the seam, to reject mirror-image matches that would join halves of different motifs.
4. **Fall back if needed:** when only a mirror match fits, remove whole repeats instead and squash the rest slightly, up to 15%.

Each run prints the slab, as positions along the snap axis from the beam's centre, plus the seam mismatch on every LOD. It also renders before and after at the same scale to `out/cuts/`.

```sh
uv run modkit cut darkwood_beam woodiron_beam                 # half length
uv run modkit cut darkwood_beam --factor 0.25                 # quarter length
uv run modkit cut stave_deco_beam_26 --slab 0.9825            # force 3 whole rings, squash the rest
uv run modkit cut woodiron_beam --at -0.45 --no-render --json  # a given slab start, as JSON
uv run modkit cut darkwood_beam --icon out/icons --no-render   # also cut the vanilla icon the same way
```

### export

Export the meshes (most detailed LOD, visible nodes) as OBJ + MTL + PNG textures to `out/models/<prefab>/`, ready for Blender.

```sh
uv run modkit export woodiron_beam
uv run modkit export woodiron_beam --hidden --all-lods   # also snow caps, worn variants and every LOD
```

### survey

Summarise many prefabs in one table. Each row shows:
- the length between snap points
- mesh nodes and vertex count
- rings and the longest plain gap
- whether the meshes are readable, and whether vanilla scales them by node
- materials and build cost

The `kind` column suggests how the piece could be shortened:

| kind | Meaning | What to do |
| ---- | ------- | ---------- |
| `scaled-cube` | Vanilla already resizes a simple mesh by node scale | Scaling is safe |
| `plain` | One plain span covers most of the length | Shorten that span |
| `detailed` | Detail is spread along the length | Crop or rebuild |

```sh
uv run modkit survey 'GameElements/Pieces/[^/]*(beam|pole)[^/]*$'
uv run modkit survey 'Pieces/woodiron' --json
```

### dump

Dump the fields of script components by class (`Piece`, `WearNTear`, `ItemDrop`, `Recipe`, ...) as JSON, with pointers resolved to names.
It scans bundle `c4210710` (most pieces and items) by default, or one prefab with `--prefab`.

```sh
uv run modkit dump Piece --prefab woodiron_beam --fields m_name,m_category,m_resources
uv run modkit dump ItemDrop --match Wood --fields m_itemData > out/wood.json
uv run modkit dump Recipe --no-resolve > out/recipes.json
```

### loc

Show what `$tokens` say in the game, or find the token for some text, in any of the game's languages.
The `$` is optional. Searches are case-insensitive regular expressions and show 50 results unless `--limit` says otherwise.

```sh
uv run modkit loc '$piece_workbench' item_wood       # $piece_workbench = Workbench ...
uv run modkit loc --text '^workbench$'               # which token says "Workbench"?
uv run modkit loc --key '^se_rested' --source        # also show which CSV set each text
uv run modkit loc piece_workbench --language German  # $piece_workbench = Werkbank
uv run modkit loc --languages
```

It exits with 1 if a token isn't found or a search finds nothing.

### world

Read a world save: a summary, the saved objects (ZDOs) with their data, and the location instances.
It finds worlds by name in `worlds_local` and in Steam Cloud's folder, taking the newest if both have one; you can also pass a save folder.
It reads the latest complete save (the one with a `_main.<N>.ok` file) unless `--save` names another.

```sh
uv run modkit world                                         # list the worlds (--backups for backups too)
uv run modkit world "Dev world"                             # day, object count, global keys, most common objects
uv run modkit world Dedicated --prefab portal               # every portal with its data (tag, owner, mod keys)
uv run modkit world "Dev world" --key bondedcompanion       # objects carrying a mod's ZDO keys
uv run modkit world "Dev world" --near 120 -340 --radius 10 # what's saved around a spot, nearest first
uv run modkit world "Dev world" --prefab '^piece_' --count  # how many of each piece
uv run modkit world "Dev world" --locations --prefab vendor # location instances and whether they're placed
```

`--json` prints JSON (byte arrays as base64), `--limit` sets how many rows (default 20) and `--full` shows long text in full.
The command exits with 1 when a search finds nothing.

The game saves prefab names and data keys as hashes. To show names, `world` hashes every name it can find:
- the prefab names in the manifest;
- the location names in `_GameMain` and the LocationList prefabs (cached per game version);
- every string literal in the decompiled game code (`$VALHEIM_DECOMPILED_DIR`, or `valheim-decompiled` next to the mods);
- every string literal and translation key in the `Valheim-*` mod repositories (`$VALHEIM_MODS_DIR`).
A hash with no known name shows as `#<hash>`. Keys built at runtime show this way, such as `_ZoneCtrl`'s spawn timers.
Old single-file worlds (`<name>.db`) aren't read: load them in the game once to convert them.

### index

Rebuild the cached index of which bundle holds which file. This normally happens automatically the first time the tools run after a game update.

```sh
uv run modkit index
```

### game-check

After a Valheim update, check every mod against the new game in one go.
It finds the `Valheim-*` mod repositories next to this one (or in `--mods-dir`, or `$VALHEIM_MODS_DIR`) and looks for the three ways an update breaks a mod:

- **Source:** each mod is built against the installed game, after deleting Krafs.Publicizer's cached copy of the game assembly (`obj/*/PublicizedAssemblies`), which never refreshes on its own. A removed or renamed type or member shows up as a build error.
- **Built DLLs:** a changed signature, such as an added optional parameter, still compiles, but DLLs built before it fail at runtime with `MissingMethodException`. Every game member a DLL uses is resolved against the installed game. `--plugins` checks the mods installed in a profile (the published DLLs). `--ci` also builds each mod the way CI does, against its older reference package, and checks that DLL, which is what gets published from CI.
- **Harmony patch targets:** targets named by string (`[HarmonyPatch(typeof(Player), "CopyPiece")]`) aren't checked by the compiler, so every `[HarmonyPatch]` target is resolved too. Patches that pick their target in code (`TargetMethod`) can't be checked; `-v` lists them.

```sh
uv run modkit game-check --plugins ~/.config/r2modmanPlus-local/Valheim/profiles/Modded/BepInEx/plugins
uv run modkit game-check --ci
uv run modkit game-check --if-changed   # does nothing unless the game changed since a check that passed
uv run modkit game-check --decompiled ../valheim-decompiled --notify
```

It prints the game version and whether it changed since the last check, then each mod and DLL with what's broken, and exits with 1 if anything is.
The full report is also kept in `~/.cache/valheim-modkit/game-check.txt`.
`--decompiled` decompiles the game (`ilspycmd`) into a local git repository and commits it whenever the game changed, so `git diff HEAD~1` there lists what an update changed. A missing or empty folder becomes a new repository, so it comes back by itself after the folders move. Keep that repository local: it's the game's code.
`--notify` shows the result as a desktop notification.
The metadata is read by a small C# helper, `tools/ModCheck` (Mono.Cecil), built with the .NET SDK the mods already use the first time it's needed.

#### Running it automatically

`tools/update-watch` runs the check without anyone having to remember it:

- **When Steam updates the game:** `tools/update-watch/install.sh [game-check options]` installs a systemd user unit that watches `assembly_valheim.dll`, waits two minutes for Steam to finish, then runs `game-check --if-changed --ci --notify` (and `--decompiled ../valheim-decompiled` if that repository exists). It needs `VALHEIM_DIR` and `BEPINEX_PROFILE_DIR`, which the mods' builds read. Run it by hand with `systemctl --user start valheim-game-check.service`; its output is in `journalctl --user -u valheim-game-check`.
- **When a Claude Code session starts in a mod repository:** `tools/update-watch/session-start.sh` is a `SessionStart` hook. In a `Valheim-*` or `valheim-decompiled` folder it runs `game-check --if-changed` (with `--decompiled`), so the session starts knowing the game version and anything an update broke. It takes under a second when nothing changed. In `~/.claude/settings.json`:

  ```json
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|resume|clear",
        "hooks": [{ "type": "command", "command": "<this repo>/tools/update-watch/session-start.sh --plugins <profile>/BepInEx/plugins", "timeout": 600 }]
      }
    ]
  }
  ```

### drift

Every mod repository carries copies of the same files: `Core/SafePatcher.cs`, `Directory.Build.props`, `.editorconfig`, the CI workflows and a few more.
The workflows only say which shared actions to run; the steps are in [actions-valheim-mods](https://github.com/javidahmed64592/actions-valheim-mods), so a change there reaches every mod by itself.
A fix made in one copy has to reach the others.
`drift` compares each repository's copies with the canonical ones in [`mod-template/`](mod-template/), where the mod's name is written as `ModTemplate`, and lists the repositories whose copies differ or are missing.

```sh
uv run modkit drift                      # every Valheim-* repo next to this one (or --mods-dir, $VALHEIM_MODS_DIR)
uv run modkit drift PaintBrush --diff    # one repo, with unified diffs
uv run modkit drift --allowed            # also list the intended differences and why
```

Before comparing, each repository's own names (its root namespace and assembly name) are replaced with `ModTemplate`. The `using` lines at the top of a C# file are also sorted, because the formatter orders them by name and the mod's own namespace sorts to a different place in each repository.
[`mod-template/drift.toml`](mod-template/drift.toml) lists the files every repository must have, the ones it may leave out (a mod with no player text has no `Translations.cs`), and the intended differences (or missing files) with their reasons.
It exits with 1 if anything differs that isn't listed there, and `--json` prints the result as JSON.
Every mod's CI runs it too, and shows a warning when a copy is behind.

To change a shared file, change it in `mod-template/` first; `drift` then lists every repository that still needs the change.
`mod-template/` is also the template for new mods: see [Mod template](#mod-template).

## Mod template

[`mod-template/`](mod-template/) is also a `dotnet new` template that creates a complete mod repository: `Plugin.cs` with the SafePatcher wiring, translations, `manifest.json`, a README with the usual sections, `CHANGELOG.md`, CI and packaging.
A new mod builds, passes CI and loads on the server before any code is written.

```sh
dotnet new install ./mod-template        # once; claude/install.sh does it too
dotnet new valheim-mod -n BetterFishing -o Valheim-BetterFishing --description "Fishing that's less fiddly." [--keys]
```

Then run `dotnet format` in the new folder: where the mod's own namespace belongs among the imports depends on its name.

The name replaces `ModTemplate` everywhere. Its lower-case form makes the GUID (`javidahmed64592.betterfishing`) and the translation token prefix, and its spaced form makes the display name (`Better Fishing`).
`--description` fills in the README, manifest and csproj, so all three start the same.
`--keys` adds `Core/KeyBinding.cs` and the patch that keeps hotkey combos from also triggering debug keys.

`Core/ConfigReload.cs` reloads the mod's config file whenever it changes on disk, so a setting edited in a text editor applies without restarting the game or the server.
It waits until the file has been unchanged for half a second, then reloads on the main thread, and logs which settings changed (`Config reloaded: General.LinkSlack.`).
Each changed setting raises its `SettingChanged` event, as when it is changed in game.
On a server, Jotunn then sends the changed admin-only settings to every player; on a client connected to a server, Jotunn keeps the server's values for those.
A mod that reads a setting only at startup marks it with `ConfigReload.NeedsRestart(entry)`, and a reload that changes it logs a warning that it applies after a restart.

`tests/` holds the mod's unit tests (xUnit), run with `dotnet test tests`.
They run against the built mod and the real game, Unity, BepInEx and Jotunn DLLs: from the local install, or from NuGet in CI.
Unity's maths and colours, config entries and the game's plain classes work; anything that calls into the engine (GameObjects, `Quaternion.Euler`, `ZDO`) only works in the game, so keep the logic worth testing in methods without those.
`TestEnvironment.NewConfig()` gives a class's `BindConfig` an empty config file, and `TranslationsTests` checks that the mod finds its embedded translation files and that every token in the code has English text.
`Directory.Build.props` keeps the tests out of the mod's DLL and lets them see its internal classes, and CI runs them when the folder exists.

After changing anything in `mod-template/`, run `tools/template-check/check.sh`.
It creates a mod with and without `--keys` in a temporary folder, then runs the full local CI (a clean build as GitHub Actions does it, format, unit tests, package, version and audit), a build against the installed game, and `drift` on each.
It runs locally because it needs the .NET SDK and the game.

After changing `Core/SafePatcher.cs`, also run `tools/safepatcher-check/check.sh`.
It breaks patches in 19 ways on the dedicated server, with mods and saves of its own, and compares which features SafePatcher turns off with `expected.txt`.

## How it works

- **Finding assets:** `valheim_Data/StreamingAssets/SoftRef/manifest_extended` lists every asset's path and bundle, and the bundles each bundle depends on.
  The real content is in the ~800 hashed bundles under `SoftRef/Bundles/`. Most pieces, items and recipes are in `c4210710`.
- **Cross-bundle references:** objects point at other bundles by `CAB-...` name (for example every script's MonoScript is in bundle `86c3d76e`).
  The tools read each bundle's small directory block once to map CAB names to bundle files.
  The map is cached in `~/.cache/valheim-modkit/` and rebuilt when the game's `SoftRef/hash` changes.
  Referenced bundles are then loaded only when something points into them.
- **Names:** script classes, tags (e.g. `snappoint`, `leaky`) and layers (e.g. `piece`) are resolved to names. Tag and layer names come from the TagManager in `globalgamemanagers`.
- **Localisation:** the game's translations are CSV TextAssets in `valheim_Data/resources.assets`.
  A `LocalizationSettings` object there lists them in load order (`localization`, `localization_extra`, ... the console files last).
  The game loads every one of them, and a later key replaces an earlier one, so `loc` does the same; it parses them with the same rules as `Localization.LoadCSV`.
- **World saves:** since world version 40 a save is a folder: `<x>_<y>__<size>_<version>.chunk` files hold the ZDOs (every saved object) of one area each.
  `_main.<N>.chunks` lists the chunk files of save N, and `_main.<N>.db2` holds the net time and the zone system (global keys, locations).
  `_main.<N>.ok` is written last. The reader follows `ZNet.LoadWorld`, `ZDOMan.LoadChunks` and `ZDO.Load`.
- **Geometry:** meshes are decoded with UnityPy and placed in prefab-root space.
  The root's own transform is ignored, so positions match `localPosition` of the root's children in mod code. Coordinates are Unity's (left-handed); OBJ export mirrors X for Blender.

## Development

```sh
uv sync --extra dev
uv run ruff format .
uv run ruff check .
uv run ty check .
uv run pytest
uv run bandit -r valheim_modkit/
```

The tests use small stand-ins for UnityPy objects (`tests/fakes.py`), so they run without the game installed.

## Claude Code skills

[`claude/`](claude/README.md) holds Claude Code skills and a pre-push hook for the mod repos: deploying to the Dev profile, server checks, tests in the real game, local CI and releases.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
