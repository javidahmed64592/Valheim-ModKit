Setting up a machine
====================

The tools find the game, the profile and each other through folders. When one of them moves, such as the
repositories or the Steam library, most of what follows breaks without saying so: the update watcher has the old paths
in its unit, the skills link to the old repository, and the session-start hook finds nothing to check.

One command sets everything up, or puts it right after a move:

.. code-block:: sh

   tools/setup/setup.sh --plugins ~/.config/r2modmanPlus-local/Valheim/profiles/Modded/BepInEx/plugins

It's safe to run again: each step only changes what's missing or out of date. ``--check`` only reports, and exits
with 1 if anything needs doing. ``--profile`` picks the r2modman profile the mods build against (``Dev`` by default),
and ``--plugins`` is a folder whose published DLLs ``game-check`` also checks, usually the profile you play with.

What you install yourself
-------------------------

- Valheim from Steam, and the Valheim Dedicated Server for ``server-check``, ``safepatcher-check`` and DevHarness
  sessions with a server. The server is expected next to the game.
- An r2modman profile called ``Dev`` with BepInExPack_Valheim and Jotunn. The mods build against it, and DevHarness
  plays with it.
- ``git``, ``uv``, the .NET SDK, ``jq`` and ``python3``; ``gamescope`` and ``xdotool`` for DevHarness.
- The repositories next to each other: Valheim-ModKit, the mods, Valheim-DevHarness and actions-valheim-mods.

What the script does
--------------------

Environment
   ``VALHEIM_DIR`` and ``BEPINEX_PROFILE_DIR`` go in ``~/.config/environment.d/valheim-modding.conf``, with
   ``~/.dotnet/tools`` on the ``PATH`` for ``ilspycmd``. Everything started after logging in again sees them: the
   editor, terminals, and Claude Code with its hooks. For shells that start before that, ``~/.bashrc`` can read the
   same file, so the paths are only in one place:

   .. code-block:: sh

      [[ -f ~/.config/environment.d/valheim-modding.conf ]] && { set -a; . ~/.config/environment.d/valheim-modding.conf; set +a; }

   When ``VALHEIM_DIR`` is wrong or missing, the game is looked for in every Steam library.

Claude Code
   ``claude/install.sh`` links the skills, adds the pre-push hook and installs ``devharness`` and the mod template. The
   ``SessionStart`` hook in ``~/.claude/settings.json`` runs ``tools/update-watch/session-start.sh``, so a session in a
   mod repository starts knowing whether the game changed.

Update watcher
   ``tools/update-watch/install.sh`` writes the paths into a systemd user unit, so it's installed again whenever they
   change.

Decompiled game
   ``../valheim-decompiled`` is a local git repository of the game's code, made and refreshed by
   ``modkit game-check --decompiled``. It must never get a remote, and the script says so if it has one.

Dedicated server
   The server doesn't come with BepInEx. It gets its own copy of the profile's: ``BepInEx/core``, ``doorstop_libs``,
   ``doorstop_config.ini`` and ``start_server_bepinex.sh``, with its own ``BepInEx/config``. Its
   ``BepInEx/plugins`` is a link to the profile's plugins, so a ``deploy-dev`` reaches the server too.
   ``start_server_bepinex.sh`` gets ``-public 0``, which keeps the test server out of the public server list. A
   start script that's already there is left as it is, and a plugins folder with files in it isn't replaced.

DevHarness
   ``devharness`` plays with the build in ``Valheim-DevHarness/bin/Release``, so the script builds it once. Nothing
   needs installing in the profile.
