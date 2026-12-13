---
name: pr-testing
description: Write the Testing section of a Valheim mod pull request - what was verified, then numbered in-game steps with Expected lines and exact log commands. Use whenever writing or updating a PR description in a Valheim-* repo.
---

# PR Testing section

The user tests each PR in game while reviewing, so the Testing section is a checklist they can follow without reading the code.

**First line:** what I verified myself, for example "Build, format and version checks pass (`ci-local`); the server check loads 1.1.0 with no warnings; the DLL is deployed to the Dev profile." If it isn't deployed, say "install the CI package".

**Then numbered steps:**
- Group them under short bold headings when there are several areas: the change itself, things that must still work, side fixes.
- Each step says exactly what to do: setup, keys, cheats (`devcommands`, `nocost`, `god`, `spawn <Prefab> <n>`, the mod's own commands) and how many players. Find the keys in the README and code; don't guess.
- Each step has an indented `- Expected:` line saying what the user should see. Where it helps, also say what happened before the fix.
- For log checks, give the exact command and its expected output, e.g.
  `grep "Whole-swing hit" ~/.config/r2modmanPlus-local/Valheim/profiles/Dev/BepInEx/LogOutput.log`.

**Example**

```markdown
## Testing

Build, format and version checks pass; the server check loads 1.1.0 cleanly. Deployed to the Dev profile.

**Copying a colour**
1. Equip the brush, aim at a painted piece and press `Shift+Middle-Click`.
   - Expected: the brush takes that piece's colour and strength, and the key hints show "Copy colour" while Shift is held.

**Still works**
2. Open the brush menu (right-click).
   - Expected: only the colour panel shows, with no grid flash, and the window ends just below the palettes.
```

Every PR ends with the attribution line given in the session.
