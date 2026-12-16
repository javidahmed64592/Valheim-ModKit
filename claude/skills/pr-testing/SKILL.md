---
name: pr-testing
description: Write the Screenshots and Testing sections of a Valheim mod pull request - pictures from the game that show the change working, what was verified, then numbered in-game steps with Expected lines and exact log commands. Use whenever writing or updating a PR description in a Valheim-* repo.
---

# PR Testing section

The user tests each PR in game while reviewing, so the Testing section is a checklist they can follow without reading the code.

**Before writing it,** test the change in the real game yourself with the `devharness` skill, wherever the same input always gives the same result. Checks worth repeating go in the mod's `game-checks/` folder. Balance, animations and how something looks or feels are the user's to judge, so those get steps.

**First line:** what I verified myself, for example "Build, format and version checks pass (`ci-local`); the server check loads 1.1.0 with no warnings; the DLL is deployed to the Dev profile." With DevHarness, name the checks that passed, and say if they failed on the old build. If it isn't deployed, say "install the CI package".

**Then numbered steps:**
- Group them under short bold headings when there are several areas: the change itself, things that must still work, side fixes.
- Each step says exactly what to do: setup, keys, cheats (`devcommands`, `nocost`, `god`, `spawn <Prefab> <n>`, the mod's own commands) and how many players. Find the keys in the README and code; don't guess.
- Each step has an indented `- Expected:` line saying what the user should see. Where it helps, also say what happened before the fix.
- For log checks, give the exact command and its expected output, e.g.
  `grep "Whole-swing hit" ~/.config/r2modmanPlus-local/Valheim/profiles/Dev/BepInEx/LogOutput.log`.

## Screenshots section

Wherever a change can be seen in the game, the PR has a `## Screenshots` section above Testing, as evidence that the feature works or the bug is fixed. DevHarness takes the pictures (`devharness` skill): `game.screenshot(path)` in a script run with `devharness check`, or `devharness screenshot picture.png`. If there's nothing to see (docs, CI, refactoring), leave the section out. If there is but it couldn't be pictured, say why.

- **Bug fix:** before and after, from the same spot in the same scene. Run the same script on the released build and the new one with `--use <dll>`. For something that moves, show a few moments with their times.
- **Feature:** the feature in use, with its setting at two or three values if it has one, and something of the game's own next to it when size or colour matters.
- Look at every picture before using it: daylight (`tod 0.5`, `env Clear`), the subject in clear view, and nothing in front of it.
- Crop to what matters and label each part, then join them into one image with ImageMagick (`-annotate`, `magick montage`).
- One sentence above each image says what to look at. Only claim what the picture or the measurements show.
- Upload with the PR, without committing the files: write `![What it shows](file.png)` in the body, then run `gh pr create` or `gh pr edit <number>` with `--body-file body.md --attach ./file.png` in the pictures' folder. `gh` replaces the path with the uploaded image's link; check that it did with `gh pr view --json body`.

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
