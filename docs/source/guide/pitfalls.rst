Pitfalls
========

Things that went wrong in a real mod, and that you can't see by reading the code.

Multiplayer
-----------

An RPC to yourself runs at once
   ``InvokeRPC`` to an owner that is this computer calls the handler before it returns. Set any state the answer needs
   *before* sending. It also means that playing alone never shows a timing problem.

A granted chest isn't yours yet
   When a container's owner allows it to be opened, the answer arrives before the ZDO with the new owner and contents.
   Wait for ``IsOwner()``, then call ``Container.Load()``, and only then change anything. An owner that has just lost
   the chest doesn't answer at all, so ask the new one.

Jotunn's "everybody" leaves out the host
   ``CustomRPC.SendPackage(ZRoutedRpc.Everybody, ...)`` only sends to other peers, unlike the game's own
   ``InvokeRoutedRPC``. In a world hosted from the game, the host's player is never told. Send to
   ``ZRoutedRpc.instance.m_id`` as well when ``ZNet.instance.IsDedicated()`` is false. A dedicated server hides this.

Don't ask for ownership every frame
   ``ItemDrop.RequestOwn()`` or ``ClaimOwnership()`` in code that only counts or shows things makes every player nearby
   do the same, and the item goes back and forth between them. Claim it once, when it's about to change.

Saving
------

Data on a portal isn't saved
   All portals are saved in a chunk of their own, which is only written again when a portal is added, removed or
   connected. Anything else set on a portal's ZDO works until the world is loaded again. Call
   ``ZDOMan.SetDirtyPortals()`` before a save, as PortalNetwork does in a prefix on ``ZDOMan.PrepareSave``.

Containers are saved as bytes
   ``ZDOVars.s_items`` used to be a string and is now a byte array. ``GetString`` finds nothing, and the container looks
   empty. Read ``GetByteArray`` first, then the string for old saves.

``Inventory.AddItem`` returning true means all of it
   The item went in as it is, or was merged into other stacks. After a merge ``m_stack`` still has the old number, so
   using it as "what is left" duplicates items. Only after false is it what didn't fit.

``modkit world`` shows what a mod really saved.

Keys
----

``KeyboardShortcut.IsDown()`` is false while walking
   BepInEx's check fails while any other key is held. ``KeyBinding`` doesn't have this problem.

Some screens don't count as typing
   ``Player.TakeInput()`` covers the chat, but not a text box in the map or in a panel. Check the chat, console, text
   input and map, and whether a text box is selected.

Keeping a key from other mods
   A key can't be used up, but the game and Jotunn read theirs through ``ZInput``. After ``ZInput.Update``, reset the
   pressed ``ButtonDef`` with ``ResetState()`` in the frame your mod used it. Only do this for keys that depend on what
   the player looks at.

Jotunn's buttons don't work in free fly
   They only report a press while ``Player.TakeInput()`` is true, and it's false in free fly, which photo mode uses. Read
   ``KeyBinding.IsDown()`` there.

Combos and debug mode
   In debug mode the game reads Z, B, K and L whatever else is held, so Ctrl+Z also toggles flying. Mods with keys have
   ``Patches/PlayerUpdateDebugKeysPatch.cs`` for this.

Harmony and Mono
----------------

A patch on a tiny method may never run
   Mono puts methods of under 20 bytes of IL straight into their callers, from the original code. Check the size with
   ``ilspycmd -il -t <Type> <dll>``, and patch the caller if it's smaller.

Replacing a plugin's DLL crashes a running game
   Mono reads the file while the game runs. Copy to a new name and ``mv`` it over the old one, which leaves the running
   game its own copy. The ``deploy-dev`` skill does this.

Screens and text
----------------

Text in a short Jotunn input box is invisible
   Below a height of about 32 pixels the space inside is less than a line, and nothing is drawn. Stretch both texts and
   set ``verticalOverflow`` to ``Overflow``. TextMeshPro's ``Ellipsis`` hides a title in a low box the same way.

Missing symbols draw nothing
   The game's font has no "×", for example. Draw small icons as sprites.

"LiberationSans SDF Font Asset was not found"
   ``TextMeshProUGUI`` looks for its font as soon as it wakes. Create the object inactive, add the component, set the
   font, then activate it.

A health bar that stops moving
   ``GuiBar`` waits half a second after every rise before it fills, so a small change every frame holds it still. Set
   ``m_delayTimer`` to 0 after ``Hud.UpdateHealth``.

Colours and materials
---------------------

Setting a piece's colour may do little or nothing
   ``Custom/Piece`` multiplies its texture by ``_Color``, so it only gets darker, and ``Custom/Rug`` ignores ``_Color``.
   Colour a copy of the texture instead, from how light each pixel is: ``PaintTextures`` in PaintBrush does this. Skip it
   on a dedicated server, which has no graphics.

Fragments turn pink
   The pieces of a destroyed object use its materials for a few more seconds. Keep a material you made for about 10
   seconds after its last use.

Valheim Performance Optimizations shows the old look
   It draws pieces in batches with their original materials. It leaves out a piece with a property it doesn't know, so
   give changed pieces one through ``MaterialMan``.

A map pin loses its colour
   The map sets every pin's colour on each frame. Put the colour in the sprite, or set it again after the map's update.

Changing meshes
---------------

A mesh can't be read
   Some, such as all shingle roofs, have ``isReadable`` false: their vertices are only on the graphics card. Copy them
   back with ``GetVertexBuffer``, ``GetIndexBuffer`` and ``GraphicsBuffer.GetData``: ``MeshReader`` in HalfRoof does
   this. A dedicated server has no graphics card, so skip it there.

A cut shows as a dark band
   The game's step between light and dark is hard, and some flat planks have normals that change from one end to the
   other. After cutting a part out, give the vertices on both sides of the seam the same normal.

A scaled piece is full-size again
   The game doesn't save the scale of an object's root, unless its ``ZNetView`` has ``m_syncInitialScale``. Scale the
   objects under the root instead, and move the snap points.

Prefabs outside a world
-----------------------

At the main menu, creatures aren't loaded and are only in ``manifest_extended``. Call
``SoftReferenceableAssets.Runtime.MakeAllAssetsLoadable()`` in the plugin's ``Awake``, then load them by the ID from
``Runtime.GetAllAssetPathsInBundleMappedToAssetID()``.

For a copy of a creature without its scripts, set ``Animator.applyRootMotion`` to false, or the model sinks into the
ground. The model's origin is at its feet; its collider may not be.

Seeing yourself as another player
---------------------------------

To try other players' map pins alone, add this for a while, and don't commit it. "Visible to other players" has to be
ticked on the map.

.. code-block:: csharp

   [HarmonyPatch(typeof(ZNet), nameof(ZNet.GetOtherPublicPlayers))]
   internal static class DebugOwnPlayerPinPatch
   {
       private static void Postfix(ZNet __instance, List<ZNet.PlayerInfo> playerList)
       {
           playerList.AddRange(__instance.m_players.Where(player =>
               player.m_publicPosition && !player.m_characterID.IsNone() && player.m_characterID == __instance.m_characterID));
       }
   }

`Valheim-DevHarness <https://github.com/javidahmed64592/Valheim-DevHarness>`_ plays with several real players, which is
the better test for anything that sends data.
