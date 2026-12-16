Standards
=========

What every mod follows. The mod template already does most of it, so this page is mainly for adding to a mod.

**A mod makes the game more engaging without making it feel like a different game.** It builds on what Valheim already does
instead of replacing it, and it doesn't make the game easier as a side effect.

Layout
------

- Only ``Plugin.cs`` is at the root of the repository. Other code goes in a folder per feature, and namespaces follow
  the folders (``<Mod>.<Folder>``).
- ``Core/`` has the code that isn't about one feature, including the files every mod shares.
- ``Patches/<Type><Method>Patch.cs`` has one class, ``<Type>_<Method>_Patch``. A patch is thin: it calls a method on the
  feature it belongs to, so the feature doesn't have to expose its private state. Many tiny patches that do the same
  thing can share a file.
- When several features patch one method, use a single patch that calls them in a fixed order, unless they need to
  :doc:`turn off separately <safe-patching>`.
- ``Prefabs/`` has the code that builds pieces and items.
- A namespace never has the same name as a class in it: ``Deposit``, not ``AutoDeposit``.

Shared files
------------

Files such as ``Core/SafePatcher.cs`` and ``Core/KeyBinding.cs`` are copied into each mod, with only the namespace
changed. There is deliberately no shared library mod: it would be one more thing for players to install, its version
would have to match every mod, and one fault in it would break them all.

Change the copy in ``mod-template/`` first. ``modkit drift`` then lists the mods that still have the old one, and each
gets it at its next release.

Who needs the mod
-----------------

Every plugin says so with ``[NetworkCompatibility(...)]``:

``EveryoneMustHaveMod``, ``Minor``
   The mod adds pieces or items, or the other players or the server need it to understand its RPCs or saved data.

``NotEnforced``, ``None``
   The mod works for a player who is the only one to have it.

When a feature adds a piece, an RPC or saved data to a ``NotEnforced`` mod, look at the level again.

Names
-----

``PluginName`` is the name to show, with spaces: "Half Beam". The plugin GUID and the Thunderstore package name have no
spaces. Other mods show ``PluginName``, for example as a heading in BetterHammer's build menu.

Settings
--------

- Settings that change the game for others are synced with the server: pass
  ``new ConfigurationManagerAttributes { IsAdminOnly = true }`` and end the description with "(Synced with server)".
  Settings about a player's own screen and keys stay local.
- Settings apply as soon as the config file is saved, through ``Core/ConfigReload.cs``. Read ``entry.Value`` when it's
  needed, and use ``SettingChanged`` to update anything that was built from a setting.
- Keys are always a ``KeyBinding``: one dropdown for the key and one for the modifier. A text setting can be mistyped.
- Positions and offsets are one ``float`` per axis, with a range. BepInEx writes a ``Vector3`` as JSON at full
  precision, so 0.16 comes back as 0.1599999964237213.
- A changed default shouldn't overwrite what players chose. A new default only goes to settings that still have the old
  one; ActiveCombat's ``Core/ConfigMigration.cs`` reads the old defaults from the comments in the config file, before
  the first ``Bind`` rewrites them.

Text
----

- Everything a player reads is a token in ``Translations/English.json``. Tokens start with the mod's name in lower case,
  such as ``benchlink_``. Pieces are ``piece_<name>`` and ``piece_<name>_description``.
- Use the game's own token when it has one. ``modkit loc --text 'Workbench'`` finds it.
- Put values in with ``Localization.instance.Localize("$token", words)``, and ``$1``, ``$2`` in the text.
- Write keys as ``$KEY_Use``, so they follow the player's own bindings.
- Text that is saved or sent to others stays a token, and is translated when it's shown: each player may use another
  language.

Multiplayer
-----------

- Only the owner of a ZDO writes to it. Others send the owner an RPC with ``ZNetView.InvokeRPC``; the owner makes the
  change, and answers if needed.
- Check wards with ``PrivateArea.CheckAccess``, and containers with ``CheckAccess`` and ``ZDOVars.s_inUse``
  (``IsInUse()`` only knows about this computer).
- To decide whether to *show* something to an admin, use
  ``ZNet.instance.IsServer() || SynchronizationManager.Instance.PlayerIsAdmin``. The game's own
  ``LocalPlayerIsAdminOrHost()`` was false for an admin on a dedicated server with crossplay. The server still checks
  for itself with ``ZNet.IsAdmin``.

:doc:`pitfalls` has the mistakes that are easy to make here.

Feeling like the game
---------------------

- Copy values from the game while it runs instead of guessing them. The speed of a scrolling list, for example, comes
  from the crafting list's ``ScrollRect``: the game uses 1000 to 3000, far from Unity's default.
- When something needs a crafting station, take the most upgraded one in range, then the one with the longest build
  range, then the nearest.
- The game shows its own message when a piece can't be placed, which hides one shown earlier in the same frame. Show
  your reason from a postfix on ``Player.TryPlacePiece`` when it returned false.
- Don't block the gamepad. If it hasn't been tested, the README says so.

Key hints
---------

- Hints have to fit under the minimap. Put the ones that apply to every tool in a panel at the top left, and those for
  the selected tool above the game's own row, as BetterHammer does.
- A hint for a feature that is turned off isn't shown (``SafePatcher.IsOn``).
- BetterHammer, BetterHoe and PaintBrush belong together, and share more than this: see :doc:`building-mods`.

Saving to a file
----------------

Use ``Newtonsoft.Json``, which comes with the game, and never Unity's ``JsonUtility``: it left out a list of nested
classes without an error, and the players' saved copies were gone after a restart. Store vectors and rotations as
``float[]``. Test that what is read back is what was written.

What to write down
------------------

- ``docs/design.md`` says what the code can't: the aim, how the parts fit together, what is saved, the decisions with
  their reasons, and what was tried and dropped. Planned work and ideas are at the end, under those names.
- How one part works is in the comment of its class, and only there.
- ``CLAUDE.md`` has what a session needs to know before its first change: the commands, and rules that are easy to break.
- When a change makes one of them untrue, the same pull request corrects it.

README, changelog and versions
------------------------------

- The first line of the README, ``description`` in ``manifest.json`` and ``<Description>`` in the project file are the
  same sentence. It says what the mod is for, and isn't a list of features. Thunderstore allows 250 characters.
- The README doesn't list every setting, as such a list goes out of date. It says where the config file is, and that
  the server's values are used for settings marked "(Synced with server)".
- It does have *Compatibility*, with the mods that are known to clash, and *Uninstalling*, with what happens to the
  world. For a mod with a screen of its own, the README explains the ideas in the order the screen shows them, and
  leaves numbers and recipes to the screen.
- Link to another mod's Thunderstore page, not to its repository.
- Changes go under ``## Unreleased`` in ``CHANGELOG.md``. Releasing turns that into the version's heading, and CI checks
  that the version is the same in the manifest, the project file, the plugin and the changelog.
- A mod that was never published keeps its first version, and new lines are added to that.
- Releases from 1.0.0 get an annotated tag, ``vX.Y.Z``, with the message "Release vX.Y.Z". Earlier ones get none.
