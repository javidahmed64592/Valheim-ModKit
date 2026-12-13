---
name: deploy-dev
description: Deploy built Valheim mod DLLs into the user's r2modman Dev (or Minimal) profile, safely even while the game or server runs. Use after building one or two mods for the user to test, or when they ask to deploy several together.
---

# Deploy mods to the Dev profile

```bash
~/.claude/skills/deploy-dev/deploy.sh [--build] [--profile Dev|Minimal] <mod> [<mod>...]
```

- `<mod>` is `PaintBrush`, `Valheim-PaintBrush` or a repo path.
- `--build` runs `dotnet build -c Release` first; otherwise the newest Release DLL is used.
- The script copies to a temp file and moves it over the old DLL. Never `cp` straight onto a plugin DLL: if Valheim or the dedicated server is running, an in-place write corrupts the loaded code and crashes the game.
- It prints each mod's version, build time and branch, and says when the game is running and needs a restart. Pass that on to the user.

**When to deploy:** after building one or two mods, deploy to Dev without being asked and say so. Deploy to `Minimal` too if the user says they're on the Minimalist profile. For many mods at once, the user installs the CI packages themselves unless they ask me to deploy them all together.

The dedicated server's plugins folder is a symlink to Dev, so a deploy also reaches the server; check it with the `server-check` skill.
