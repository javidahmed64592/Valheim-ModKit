Building and checking
=====================

Building
--------

``VALHEIM_DIR`` is the game's folder and ``BEPINEX_PROFILE_DIR`` the ``BepInEx`` folder of a mod manager profile with
Jotunn. With both set, ``dotnet build -c Release`` works in every mod. Building with Roslyn's analyzers is part of the
standard: there are no warnings.

CI builds without the game, against the NuGet package ``Pfhoenix.Valheim.ModProjectReferences``.

Before a commit
---------------

The ``ci-local`` skill runs what CI runs. By hand, at least run ``dotnet format --verify-no-changes``, as a build
doesn't report every style error that CI fails on.

CI uses the newest .NET SDK, which can be stricter than yours:

- Start collections with ``[]``, also where you would give a size or a comparer. ``new(count)`` failed CI with IDE0028.
- Avoid range checks with negative numbers, such as ``t < -0.001f || t > 1.001f``. An older ``dotnet format`` rewrites
  them in a way that the newer one refuses.
- When a chain of ``if`` and a nested ``? :`` are both refused, a ``switch`` expression with ``when`` passes.

After a game update
-------------------

``modkit game-check`` tells which mods broke. It builds every mod against the installed game, looks up each game member
that the built DLLs use, and checks every patch's target. ``tools/update-watch`` runs it when Steam updates the game.

The package that CI builds against is often older than the game. Then a mod can build in CI and fail in the game: a
method that got one more optional parameter still compiles, but the DLL asks for the old one. Add ``--ci`` to check the
DLLs as CI builds them, and do so before a release. Fix it in a way that works on both versions, by looking the method
up by name. If that isn't possible, publish a local build instead of CI's.

Reading the game's code
-----------------------

``ilspycmd`` decompiles the game's DLLs. Most of the code is in ``assembly_valheim.dll``; ``ZInput`` is in
``assembly_utils.dll``, and ``Localization`` and ``GuiBar`` are in ``assembly_guiutils.dll``.

Keep decompiled code in a local git repository next to the mods, with a commit for each version of the game, so that
``git diff`` shows what an update changed. ``game-check --decompiled <folder>`` keeps it up to date. It's the game's
code, so it must never be published.

Many values aren't in the code at all, but in prefabs. Read those with ``modkit prefab`` and ``modkit dump``.

Another mod's assets are often inside its DLL. A bundle starts with ``UnityFS`` and a zero byte, followed by the format
version, two version texts and its size as a 64-bit big-endian number. Cut that part out into a file, and give its
full path to ``modkit dump <Class> --bundle <file> --no-resolve``.

In the game
-----------

A test that only builds says nothing about the game. With
`Valheim-DevHarness <https://github.com/javidahmed64592/Valheim-DevHarness>`_ the real game runs hidden, so a mod's
``game-checks/`` can press keys, look at the world and play with several players. ``devharness measure`` shows what a
mod costs per frame.

The ``server-check`` skill starts the dedicated server with the mods, and reports their versions, errors and
switched-off features.
