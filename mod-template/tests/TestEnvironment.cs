using System;
using System.IO;
using System.Runtime.CompilerServices;

using BepInEx;
using BepInEx.Configuration;

using Xunit;

// Mods keep their settings and state in static classes, so tests that run at the same time would change each other's.
[assembly: CollectionBehavior(DisableTestParallelization = true)]

namespace ModTemplate.Tests;

/// <summary>
/// Stands in for what BepInEx sets up before a mod loads: the config folder (a temporary one, so tests never touch a
/// real profile) and the mod's config file.
/// </summary>
internal static class TestEnvironment
{
    /// <summary>An empty config file, for a class's <c>BindConfig</c>: every setting starts at its default.</summary>
    public static ConfigFile NewConfig()
    {
        return new ConfigFile(Path.Combine(Paths.ConfigPath, Guid.NewGuid() + ".cfg"), saveOnInit: false)
        {
            SaveOnConfigSet = false,
        };
    }

    [ModuleInitializer]
    internal static void UseTemporaryConfigFolder()
    {
        string folder = Directory.CreateTempSubdirectory("ModTemplate.Tests-").FullName;
        _ = typeof(Paths).GetProperty(nameof(Paths.ConfigPath)).GetSetMethod(nonPublic: true).Invoke(null, [folder]);
        AppDomain.CurrentDomain.ProcessExit += (_, _) => Directory.Delete(folder, recursive: true);
    }
}
