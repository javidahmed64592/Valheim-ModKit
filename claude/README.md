# Claude Code skills for the Valheim mods

Skills and a hook that turn the mod repos' routine steps into scripts, so Claude Code runs them the same way every time.
They work across every `Valheim-*` repo.

| Skill | What it does |
|---|---|
| `deploy-dev` | Copies built mod DLLs into the r2modman Dev (or Minimal) profile, safely while the game runs. |
| `server-check` | Runs the dedicated server with the Dev profile's mods. It reports their versions, warnings and switched-off features, and can turn features off for one run. |
| `ci-local` | Runs CI's checks locally: quick on the working tree, or `--full` on a clean worktree with CI's settings. |
| `release` | Bumps a mod's version everywhere CI checks it, and tags merged v1+ releases. |
| `pr-testing` | How to write a pull request's in-game Testing steps. |
| `devharness` | Tests mods in the real game, hidden: keys, checks, screenshots, several players and performance. It lives in [Valheim-DevHarness](https://github.com/javidahmed64592/Valheim-DevHarness/tree/main/claude/skills/devharness). |
| `new-mod` | Creates a new mod repository from `mod-template/`, checks it end to end, and sets up GitHub once agreed. |

The `pre-push-check.py` hook runs `ci-local`'s quick checks before Claude pushes a mod repo, and blocks the push if one fails. It checks the working tree, so an uncommitted file that fails the checks also blocks the push.

## Install

```sh
claude/install.sh
```

`tools/setup/setup.sh` runs it, along with the rest of a machine's setup. It links each skill into `~/.claude/skills/`, adds the hook to `~/.claude/settings.json` and installs the `valheim-mod` template. With Valheim-DevHarness next to this repository, it also links the `devharness` skill and installs that command. It's safe to run again.
Edits here take effect straight away through the links.

The mod repositories are expected next to this one, r2modman's profiles in `~/.config`, and the dedicated server next to the game in `VALHEIM_DIR`. Change these with `VALHEIM_GITHUB_DIR`, `R2MODMAN_PROFILES_DIR` and `VALHEIM_SERVER_DIR` (see `lib.sh`).

The skills are written for my own mods: they assume my GitHub and Thunderstore names, and r2modman profiles called Dev and Minimal. Change those if you take them over. The `devharness` skill works for anyone's mods as it is.
