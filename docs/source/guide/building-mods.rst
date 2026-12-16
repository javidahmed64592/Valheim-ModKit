The building mods
=================

BetterHammer, BetterHoe and PaintBrush are used together to build tidy bases that look the way the player wants. The
more alike they feel, the less there is to learn, so they share their keys, their hints and their grid. Check a new
control in one of them against the other two.

Modifier keys
-------------

.. list-table::
   :header-rows: 1

   * - Key
     - Meaning in all three
   * - Alt
     - Act on many pieces, or on an area: select, mark or paint everything that is connected
   * - Ctrl
     - With Alt: only one type of piece. Alone: size, grid or move
   * - Shift
     - With Alt: reach further. Alone: the other way to do the same, such as copying, or snapping to the grid

- Left-click does the tool's work. In the hammer and brush, middle-click takes it away: build and remove, paint and
  clear.
- Clicking a piece that is in BetterHammer's selection acts on the whole selection. Any other piece is on its own.
- B takes out the hammer, N the hoe and O the brush.
- Each tool has its own undo. A shared one would be hard to predict when switching between tools.

Key hints
---------

Hints say what a key does *now*, with the tool in hand and the modifiers held, and not every combination at once.

1. **Modifiers** are at the top left, below the hotbar, always in the order Alt, Ctrl, Shift. Each row says what the key
   does, and changes while another is held. A row that does nothing is hidden, and keeps its space.
2. **Mouse buttons** are the game's own row at the bottom, with new labels. A button that does nothing is hidden. The
   scroll wheel says "Zoom" when there is nothing to rotate, as the game then zooms.
3. **Everything else** is at the bottom right, just above the mouse row, with the most used at the bottom.

The sizes are the same in all three mods: the left panel is at (16, 190), its labels are at least 230 wide, and rows are
32 high and 12 apart.

Each README shows the three sections under *Keyhints*, with ``keyhints_modifiers.png``, ``keyhints_mouse.png`` and
``keyhints_keys.png``.

Working together
----------------

- No mod needs another. The hammer and brush each have a public class for the others (``BetterHammerApi``,
  ``PaintApi``), which they find through BepInEx's list of plugins and reflection. Nothing in such a class is renamed or removed.
- All three change the same hints, placement ghost and build menu. **Only undo what your own mod changed**, and keep
  track of that. Setting everything back each frame undid the other mods' changes, more than once.

The grid
--------

The hammer's grid and the hoe's terrain grid have the same origin and lines. The hoe takes the hammer's snap distance when
it's installed, and 0.5 m otherwise. Levelling keeps the exact height, and holding Shift snaps it to the grid, so bases
that aren't on the grid don't have to move.
