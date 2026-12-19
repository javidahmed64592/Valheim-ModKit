# Valheim ModKit

Tools for the Aestelwen Valheim mods, whose `Valheim-*` repositories are next to this one.
**A change here reaches further than this repository:** the skills and hooks are linked into `~/.claude`, so they change for every session straight away, and `mod-template/` has the canonical copies of files that every mod has.

## Layout

- `valheim_modkit/` - The `modkit` command: reads the game's files and world saves, `game-check` and `drift`
- `mod-template/` - The `dotnet new valheim-mod` template. `drift.toml` says which files mods share, and which differences are intended
- `claude/` - Claude Code skills, the pre-push hook and their installer
- `tools/setup/` - Sets up a machine for the mods, or checks that it still is after folders move
- `tools/ModCheck/` - C# helper of `game-check` that reads the DLLs
- `tools/template-check/` - Creates mods from the template and runs their whole CI
- `tools/safepatcher-check/` - Breaks patches on the dedicated server to see what SafePatcher turns off
- `tools/update-watch/` - Runs `game-check` when Steam updates the game, and at the start of a session
- `docs/` - Sphinx documentation, published to GitHub Pages. `docs/source/guide/` has the standards and pitfalls for all mods

## Commands

```sh
uv sync --all-extras              # Install dependencies
uv run ruff format .              # Formatting
uv run ruff check .               # Linting
uv run ty check .                 # Type checking
uv run pytest                     # Tests with coverage; they don't need the game
uv run bandit -r valheim_modkit/  # Security check
tools/setup/setup.sh --check      # When builds, skills or hooks can't find the game or each other
tools/template-check/check.sh     # After any change in mod-template/
tools/safepatcher-check/check.sh  # After a change of SafePatcher.cs; needs the dedicated server
```

## Rules

- **Never commit anything from the game:** no assets, no decompiled code. Extracted files go in `out/`. `../valheim-decompiled` is a local repository that must never get a remote.
- This repository is public: no personal paths, Steam IDs or tokens. Find folders through environment variables or next to this repository.
- Change a shared file in `mod-template/` first. `uv run modkit drift` then lists the mods that still need it, and they get it at their next release.
- Use `uv` for everything, never `pip`. Docstrings (Google style) and type hints everywhere, tests included.
- Look facts about the game up with `modkit` or in `../valheim-decompiled` instead of guessing.
- When something about making mods turns out to be wrong or surprising, add it to `docs/source/guide/` in the same pull request, not only to a session's memory.
