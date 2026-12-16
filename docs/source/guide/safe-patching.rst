Safe patching
=============

A game update can remove a method that a mod patches. With Harmony's own ``PatchAll`` one missing method throws, and
everything after it is skipped, so the whole mod is dead or, worse, half alive. ``Core/SafePatcher.cs`` turns off only
the feature that broke, and writes one line to the log about it.

Features and core
-----------------

.. code-block:: csharp

   [HarmonyPatch(typeof(Minimap), nameof(Minimap.UpdatePlayerPins))]
   [Feature(Feature)]
   internal static class Minimap_UpdatePlayerPins_Patch
   {
       public const string Feature = "Player icons after teleport";
       // ...
   }

- A patch class with ``[Feature("...")]`` can be turned off on its own. Classes with the same name go together.
- A patch class without it is *core*: if it fails, the whole mod turns off.
- **When in doubt, it's core.** Turning everything off never leaves a broken state, but turning off one feature in the
  middle of a session might.
- Code that isn't a patch asks ``SafePatcher.IsOn(name)`` before it relies on a feature.
- The plugin applies its patches first. ``SafePatcher.PatchAll`` returns false when core failed, and the plugin then
  doesn't register its pieces and RPCs.
- A transpiler counts what it changed and throws when that is nothing. Otherwise the feature would seem to work.

How a fault is found
--------------------

Before a patch class is applied, SafePatcher reads the code it can reach and looks up every game method and field in it.
This finds most faults at startup, while Mono would only notice when the code first runs.

What it can't see, such as a call through a delegate, is caught by a guard: a finalizer on every patched method. It
takes the exceptions that mean "the game no longer has this", turns off the feature they came from, and lets every other
exception pass.

Two things about the guard matter when you change it:

- **It doesn't ask Harmony for** ``__originalMethod``. That costs about 245 ns on every patched call: without it, 10,000
  patched calls went from 4.6 to 2.1 ms. The guard finds the method on its own stack, and only after an
  exception.
- **Never patch** ``ObjectDB.Awake``, ``ObjectDB.CopyOtherDB``, ``ObjectDB.UpdateRegisters`` **or**
  ``ZNetScene.Awake``. Jotunn wraps every patch on those four, and the guard is one method shared by all patches. Jotunn
  then runs, and allocates, at every patched call in the mod, which took the game to 1 frame per second. SafePatcher
  puts no guard on these, but use Jotunn's events instead: ``ItemManager.OnItemsRegistered`` and
  ``PrefabManager.OnPrefabsRegistered``.

Testing it
----------

- ``DisabledFeatures`` under ``[Debug]`` in a mod's settings turns features off by name, to see that the rest still
  works.
- ``tools/safepatcher-check/check.sh`` breaks patches in many ways on a dedicated server and compares what SafePatcher
  turns off with what it should. Run it after any change to ``SafePatcher.cs``.
