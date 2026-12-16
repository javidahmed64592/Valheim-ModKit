using System;
using System.Collections.Generic;
using System.Reflection.Emit;
using System.Runtime.CompilerServices;

using HarmonyLib;

namespace SafePatcherCheck;

/// <summary>Calls what's gone. It's only reached by name, so SafePatcher's check of the code can't see it coming.</summary>
internal static class Hidden
{
    public static void Run() => Stub.Call();
}

/// <summary>What the patches here call or insert.</summary>
internal static class Breaks
{
    private static readonly Action RunHidden = (Action)Delegate.CreateDelegate(
        typeof(Action), typeof(Breaks).Assembly.GetType("SafePatcherCheck.Hidden").GetMethod("Run"));

    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void Missing()
    {
        RunHidden();
        GC.KeepAlive(RunHidden);
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void Ordinary() => throw new InvalidOperationException("ordinary");

    /// <summary>Puts a call of one of these at the start of a method.</summary>
    public static IEnumerable<CodeInstruction> Insert(IEnumerable<CodeInstruction> code, string name)
    {
        List<CodeInstruction> list = [.. code];
        CodeInstruction first = list[0];
        list.Insert(0, new CodeInstruction(OpCodes.Call, AccessTools.Method(typeof(Breaks), name)).MoveLabelsFrom(first));
        return list;
    }
}
