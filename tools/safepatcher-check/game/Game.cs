using System;
using System.Runtime.CompilerServices;

namespace FakeGame;

public class Thing
{
    public int Count;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public Thing() => Count = 1;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public Thing(int count) => Count = count;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public void Plain() => Count++;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public void Other() => Count++;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public int Over(int by) => Count += by;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public int Over(string by) => Count += by.Length;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public int Over(ref int by) => Count += by;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void Static(Thing thing, float unused) => thing.Count++;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public void Outer()
    {
        Plain();
        Count++;
    }

    public class Nested
    {
        public int Count;

        [MethodImpl(MethodImplOptions.NoInlining)]
        public void Plain() => Count++;
    }
}

public struct Value
{
    public int Count;

    [MethodImpl(MethodImplOptions.NoInlining)]
    public void Add(ref int by) => Count += by;
}

/// <summary>Another mod, with a break of its own that isn't ours to swallow.</summary>
public static class OtherMod
{
    [MethodImpl(MethodImplOptions.NoInlining)]
    public static void Break() => throw new MissingMethodException("another mod");
}
