---
name: server-check
description: Run the Valheim dedicated server with the Dev profile's mods, wait for the world to load, stop it cleanly and summarise our mods' versions, warnings, errors and switched-off features. Use after deploying mod builds, to check a patch applies against the real game, or to test that a SafePatcher feature turns off from the config.
---

# Check mods on the dedicated server

```bash
~/.claude/skills/server-check/server-check.sh [--disable <mod> "<Feature>,<Feature>"]... [--edit <mod> "<Key>=<Value>"]... [--log <file>] [--force]
```

- The server loads the Dev profile's plugins (its plugins folder is a symlink to Dev), so deploy first (`deploy-dev` skill).
- It takes about a minute: start, wait for `Game server connected`, `kill -INT` for a clean save, then the summary:
  - **Result:** whether the world loaded.
  - **Our mods loaded:** every `javidahmed64592.*` plugin with its version. Check the versions you expect.
  - **Features off or failed:** SafePatcher lines. Anything not asked for with `--disable` means a patch target is missing.
  - **Warnings and errors:** everything except known headless noise (Jotunn MockManager, shaders, video decode, AmplifyOcclusion, audio, altbiome). Anything listed is worth reading in the full log.
- `--disable PaintBrush "Key hints"` turns those features off in the server's cfg for this run only; the cfg is restored after. Use it to prove a new feature switches off cleanly.
- `--edit BenchLink "LinkSlack=2"` sets that key in the server's cfg once the world has loaded (restored after), and the summary adds the mod's `Config reloaded:` lines. Use it to check a mod reloads its config live; several `--edit`s on one mod give one reload.
- Pass `--log <scratchpad>/server.log` to keep the log somewhere you'll find it.

**Use it freely:** the user hardly ever runs the server; it's my tool. It refuses to start if the server is already running (check whether that's one I started) or, without `--force`, if the game client is open: the user may be playing, so ask first.

Patches on client-only classes still apply on the server, so transpiler target checks show up here. For UI and gameplay, use the `devharness` skill.
