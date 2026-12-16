using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;

using FakeGame;

using HarmonyLib;

using ModTemplate.Core;

namespace SafePatcherCheck;

/// <summary>Which patches are applied: those that name the scenario in Prepare, and the ones without a Prepare.</summary>
internal static class Scenario
{
    public static string Now = "";

    public static bool Is(params string[] names) => names.Contains(Now);
}

[Feature("Transpiled plain")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Plain_Broken
{
    private static bool Prepare() => Scenario.Is("plain", "two features", "nested", "foreign harmony", "foreign ilhook", "foreign hook", "timer on guard");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Second on plain")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Plain_Second
{
    private static bool Prepare() => Scenario.Is("two features");

    private static void Postfix() { }
}

[Feature("Other")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Other))]
internal static class Other_Works
{
    public static int Runs;

    private static void Postfix() => Runs++;
}

[Feature("Outer")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Outer))]
internal static class Outer_Works
{
    private static bool Prepare() => Scenario.Is("nested");

    private static void Postfix() { }
}

[Feature("Outer broken")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Outer))]
internal static class Outer_Broken
{
    private static bool Prepare() => Scenario.Is("outer broken");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Inner fine")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Plain_InsideOuter
{
    private static bool Prepare() => Scenario.Is("outer broken");

    private static void Postfix() { }
}

[Feature("Over int")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Over), [typeof(int)])]
internal static class OverInt_Works
{
    private static bool Prepare() => Scenario.Is("overload string", "overload ref");

    private static void Postfix() { }
}

[Feature("Over string")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Over), [typeof(string)])]
internal static class OverString_Broken
{
    private static bool Prepare() => Scenario.Is("overload string");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Over ref")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Over), [typeof(int)], [ArgumentType.Ref])]
internal static class OverRef_Broken
{
    private static bool Prepare() => Scenario.Is("overload ref");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Static")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Static))]
internal static class Static_Broken
{
    private static bool Prepare() => Scenario.Is("static");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Constructor")]
[HarmonyPatch(typeof(Thing), MethodType.Constructor, [typeof(int)])]
internal static class Constructor_Broken
{
    private static bool Prepare() => Scenario.Is("constructor");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Nested type")]
[HarmonyPatch(typeof(Thing.Nested), nameof(Thing.Nested.Plain))]
internal static class NestedType_Broken
{
    private static bool Prepare() => Scenario.Is("nested type");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Struct")]
[HarmonyPatch(typeof(Value), nameof(Value.Add))]
internal static class Struct_Broken
{
    private static bool Prepare() => Scenario.Is("struct");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("ZNet")]
[HarmonyPatch(typeof(ZNet), nameof(ZNet.Update))]
internal static class ZNetUpdate_Broken
{
    private static bool Prepare() => Scenario.Is("ZNet.Update");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("ZNet second")]
[HarmonyPatch(typeof(ZNet), nameof(ZNet.FixedUpdate))]
internal static class ZNetFixedUpdate_Works
{
    private static bool Prepare() => Scenario.Is("ZNet.Update");

    private static void Postfix() { }
}

/// <summary>No feature, so it's core: the whole mod goes off.</summary>
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Core_Broken
{
    private static bool Prepare() => Scenario.Is("core");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Missing));
}

[Feature("Direct")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class PatchClass_Broken
{
    private static bool Prepare() => Scenario.Is("patch class");

    [MethodImpl(MethodImplOptions.NoInlining)]
    private static void Postfix()
    {
        Breaks.Missing();
        GC.KeepAlive(Scenario.Now);
    }
}

[Feature("Ordinary")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Ordinary_Throws
{
    private static bool Prepare() => Scenario.Is("ordinary exception");

    private static IEnumerable<CodeInstruction> Transpiler(IEnumerable<CodeInstruction> code) => Breaks.Insert(code, nameof(Breaks.Ordinary));
}

[Feature("Bystander")]
[HarmonyPatch(typeof(Thing), nameof(Thing.Plain))]
internal static class Bystander_Works
{
    private static bool Prepare() => Scenario.Is("another mod's exception");

    private static void Postfix() { }
}
