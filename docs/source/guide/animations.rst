Weapons and animations
======================

How the game's attacks and the player's animations work, for anything that changes combat or shows a weapon.

How an attack works
-------------------

- The weapon's ``Attack`` data has the damage, reach, angle and stamina. The animation only decides when the hit lands
  and what it looks like, so **any attack animation plays with any weapon**. ``Humanoid.StartAttack`` makes a copy of
  the weapon's attack, and changing that copy changes this one attack.
- ``StartAttack`` is called every frame while an attack is waiting. Only a call that returns true has started one.
- Animations carry events. ``TrailOn`` and ``TrailOff`` are the start and end of the swing, and ``Hit`` or
  ``OnAttackTrigger`` is the one moment when the game looks for targets. ``Chain`` is when the next attack of a combo may
  cut in, and ``Speed`` changes the speed from there on.
- An "Area" attack's size is its ray width, which is 4 m for a sledge and 0.5 m or less for most other weapons.
- A movement modifier of -5% makes jogging 5% slower and sprinting 7.5%, and running, jumping and dodging cost 5% more
  stamina. Sheathed items don't count.

The player's animator
---------------------

- It runs with physics. A bone that is changed in ``LateUpdate`` has to be put back on frames without a physics step, or
  the changes add up.
- **Never bind or rebind it.** Worn items bring skeletons of their own, the names clash, and every animation breaks.
- Adding or removing a ``PlayableGraph`` output shows the default pose for a frame, with the hips at the feet. Attach it
  when the player appears, and leave it there.
- Swapping the controller for another override of the same one keeps the state that is playing, and only exchanges the
  clip. An attack that uses the same state as the one before goes on in the middle instead of starting again.
- The states marked "no" under *Repeats* below can't start again while they play.
- ``SetParent(joint)`` keeps an item's size in the world. If the bone is scaled to nearly nothing at that moment, the item
  is enormous once the bone is back.

New animations need a Unity project and an asset bundle. The game uses Unity 6000.0.85f2; a bundle from a newer editor
may not load.

Attack timings
--------------

In seconds, with the changes of speed inside each animation included. Measured in December 2026.

.. list-table::
   :header-rows: 1

   * - Trigger
     - Swing
     - Hit
     - Length
     - Repeats
   * - ``knife_stab0``, ``1``, ``2``
     - 0.11-0.40, 0.10-0.27, 0.20-0.37
     - 0.19, 0.15, 0.28
     - 0.44, 0.40, 0.54
     - no
   * - ``knife_secondary``
     - 0.74-1.00
     - 0.89
     - 1.39
     - yes
   * - ``dual_knives0``, ``1``, ``2``
     - 0.05-0.30, 0.04-0.28, 0.12-0.30
     - 0.17, 0.16, 0.16
     - 0.36, 0.36, 0.56
     - no
   * - ``dual_knives_secondary``
     - from 0.48
     - 0.84
     - 1.50
     - yes
   * - ``swing_longsword0``, ``1``, ``2``
     - 0.40-0.68, 0.20-0.37, 0.26-0.40
     - 0.46, 0.25, 0.35
     - 1.10, 0.81, 0.81
     - no
   * - ``sword_secondary``
     - 0.92-1.12
     - 1.02
     - 1.77
     - no
   * - ``greatsword0``, ``1``, ``2``
     - 0.46-0.77, 0.37-0.63, 0.53-0.72
     - 0.60, 0.49, 0.64
     - 1.17, 1.00, 1.50
     - no
   * - ``greatsword_secondary``
     - 0.72-0.98
     - 0.96
     - 2.00
     - no
   * - ``swing_axe0``, ``1``, ``2``
     - 0.44-0.68, 0.34-0.52, 0.50-0.62
     - 0.56, 0.45, 0.58
     - 1.13, 0.56, 0.86
     - yes
   * - ``axe_secondary``
     - 0.92-1.18
     - 1.12
     - 1.83
     - no
   * - ``dualaxes0``, ``1``, ``2``, ``3``
     - 0.13-0.35, 0.29-0.56, 0.26-0.67, 0.24-0.63
     - 0.21, 0.37, 0.33 + 0.55, 0.37 + 0.54
     - 1.27, 1.43, 1.50, 1.50
     - yes
   * - ``dualaxes_secondary``
     - 0.82-1.08
     - 0.91
     - 1.90
     - yes
   * - ``battleaxe_attack0``, ``1``, ``2``
     - 0.88-1.15, 0.21-0.39, 0.28-0.42
     - 1.02, 0.31, 0.43
     - 1.64, 0.92, 1.10
     - yes
   * - ``battleaxe_secondary``
     - 0.22-0.42
     - 0.38
     - 0.75
     - yes
   * - ``mace_secondary``
     - 0.99-1.29
     - 1.14
     - 1.98
     - yes
   * - ``swing_sledge``
     - 0.86-1.18
     - 1.16
     - 1.53
     - yes
   * - ``spear_poke``
     - 0.19-0.36
     - 0.34
     - 0.40
     - yes
   * - ``atgeir_attack0``, ``1``, ``2``
     - 0.37-0.53, 0.28-0.59, 0.51-0.72
     - 0.47, 0.55, 0.61
     - 0.67, 0.70, 1.15
     - yes
   * - ``atgeir_secondary``
     - 0.51-0.81
     - 0.56
     - 1.38
     - yes
   * - ``unarmed_attack0``, ``1``
     - from 0.35, from 0.34
     - 0.42, 0.45
     - 0.71, 0.60
     - yes
   * - ``unarmed_kick``
     - from 0.39
     - 0.44
     - 1.48
     - yes

What they look like
-------------------

- **Quick pokes**, good out of a roll or a sprint and after a parry: ``knife_stab2`` and ``dual_knives2``.
- **Leaps**, good in the air and bad on the ground: ``knife_secondary`` and ``dual_knives_secondary``.
- **Slow pokes:** ``sword_secondary`` and ``greatsword_secondary``.
- **A slow upward swing**, bad in the air: ``mace_secondary``.
- **Downward swings from above:** ``swing_longsword2``, ``greatsword2``, ``battleaxe_attack2`` and ``axe_secondary``.
- **Forward thrusts**, good for chasing: ``dualaxes_secondary`` and ``battleaxe_secondary``.

The left weapon strikes in ``unarmed_attack1``, ``dualaxes0``, ``dualaxes1`` and the first hit of ``dualaxes2``. Both
strike in ``dual_knives0`` to ``2``, ``dualaxes_secondary`` and the second hits of ``dualaxes2`` and ``dualaxes3``. This
comes from how far each arm moves before the hit, so look at an attack in the game before relying on it.

No animation moves the left arm alone. For a left-handed attack, ActiveCombat's ``StanceMirror`` mirrors a right-handed
one.
