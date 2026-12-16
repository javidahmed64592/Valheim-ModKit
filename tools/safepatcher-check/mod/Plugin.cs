using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;

using BepInEx;
using BepInEx.Logging;

using FakeGame;

using HarmonyLib;

using ModTemplate.Core;

using MonoMod.RuntimeDetour;

using UnityEngine;

namespace SafePatcherCheck;

/// <summary>Plays the scenarios one after the other, and logs what SafePatcher did in each as RESULT lines.</summary>
[BepInPlugin("check.safepatcher", "SafePatcherCheck", "1.0.0")]
public class Plugin : BaseUnityPlugin
{
    private const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Static;

    private readonly List<string> _logged = [];
    private ManualLogSource _log;

    private void Awake()
    {
        _log = new ManualLogSource("SafePatcher");
        _log.LogEvent += (_, entry) => _logged.Add($"[{entry.Level}] {entry.Data}");
        _ = StartCoroutine(PlayAll());
    }

    private IEnumerator PlayAll()
    {
        while (ZNet.instance == null || !ZNet.instance.IsServer() || ZNet.World == null)
        {
            yield return null;
        }

        yield return new WaitForSeconds(2);

        Thing thing = new(5);
        (string Name, Action Call)[] scenarios =
        [
            ("plain", thing.Plain),
            ("two features", thing.Plain),
            ("nested", thing.Outer),
            ("outer broken", thing.Outer),
            ("overload string", () => thing.Over("a")),
            ("overload ref", () => { int by = 1; _ = thing.Over(ref by); }),
            ("static", () => Thing.Static(thing, 1f)),
            ("constructor", () => _ = new Thing(3)),
            ("nested type", new Thing.Nested().Plain),
            ("struct", () => { Value value = new(); int by = 1; value.Add(ref by); }),
            ("foreign harmony", thing.Plain),
            ("foreign ilhook", thing.Plain),
            ("foreign hook", thing.Plain),
            ("timer on guard", thing.Plain),
            ("core", thing.Plain),
            ("patch class", thing.Plain),
            ("ordinary exception", thing.Plain),
            ("another mod's exception", thing.Plain),
            // The game calls this one itself.
            ("ZNet.Update", null),
        ];
        foreach ((string name, Action call) in scenarios)
        {
            yield return Play(name, call, thing);
        }

        Logger.LogInfo("RESULT done");
    }

    private IEnumerator Play(string name, Action call, Thing thing)
    {
        Reset();
        Scenario.Now = name;
        Harmony ours = new("check.safepatcher");
        Harmony foreign = new("check.foreign");
        bool patched = SafePatcher.PatchAll(ours, Config, _log);
        IDisposable hook = AddForeign(name, foreign);

        List<string> calls = [];
        for (int i = 0; i < 3; i++)
        {
            // The first time twice in the same frame, which should still be logged once.
            for (int j = 0; call != null && j < (i == 0 ? 2 : 1); j++)
            {
                calls.Add(Try(call));
            }

            yield return null;
            yield return null;
        }

        int before = Other_Works.Runs;
        thing.Other();
        HashSet<string> off = (HashSet<string>)typeof(SafePatcher).GetField("Off", Private).GetValue(null);
        IEnumerable<string> left = ours.GetPatchedMethods()
            .Select(method => $"{method.DeclaringType.Name}.{method.Name}/{method.GetParameters().Length}")
            .OrderBy(method => method, StringComparer.Ordinal);
        Logger.LogInfo($"RESULT {name}: patched={patched} enabled={SafePatcher.ModEnabled} "
            + $"off=[{string.Join(", ", off.OrderBy(feature => feature, StringComparer.Ordinal))}] calls=[{string.Join(" ", calls)}] "
            + $"otherWorks={Other_Works.Runs == before + 1} stillPatched=[{string.Join(" ", left)}]");
        foreach (string line in _logged)
        {
            Logger.LogInfo("RESULT      " + line);
        }

        hook?.Dispose();
        foreign.UnpatchSelf();
        ours.UnpatchSelf();
        yield return null;
        yield return null;
    }

    /// <summary>What other mods do to the same method, or to the guard itself.</summary>
    private static IDisposable AddForeign(string name, Harmony foreign)
    {
        MethodInfo plain = AccessTools.Method(typeof(Thing), nameof(Thing.Plain));
        switch (name)
        {
            case "foreign harmony":
                _ = foreign.Patch(plain, prefix: new HarmonyMethod(typeof(Plugin), nameof(DoNothing)));
                return null;
            case "another mod's exception":
                _ = foreign.Patch(plain, prefix: new HarmonyMethod(typeof(OtherMod), nameof(OtherMod.Break)));
                return null;
            case "timer on guard":
                _ = foreign.Patch(AccessTools.Method(typeof(SafePatcher), "Guard"), transpiler: new HarmonyMethod(typeof(Plugin), nameof(ChangeNothing)));
                return null;
            case "foreign ilhook":
                return new ILHook(plain, il => new MonoMod.Cil.ILCursor(il).Emit(Mono.Cecil.Cil.OpCodes.Nop));
            case "foreign hook":
                return new Hook(plain, (Action<Action<Thing>, Thing>)((original, self) => original(self)));
            default:
                return null;
        }
    }

    private static string Try(Action call)
    {
        try
        {
            call();
            return "fine";
        }
        catch (Exception exception)
        {
            return exception.GetType().Name;
        }
    }

    /// <summary>SafePatcher is made to patch once per game, so what it remembers has to go between scenarios.</summary>
    private void Reset()
    {
        _logged.Clear();
        foreach (string field in new[] { "Owners", "Features", "Off" })
        {
            object remembered = typeof(SafePatcher).GetField(field, Private).GetValue(null);
            _ = remembered.GetType().GetMethod("Clear").Invoke(remembered, null);
        }

        typeof(SafePatcher).GetProperty("ModEnabled").SetValue(null, false);
    }

    private static void DoNothing() { }

    private static IEnumerable<CodeInstruction> ChangeNothing(IEnumerable<CodeInstruction> code) => code;
}
