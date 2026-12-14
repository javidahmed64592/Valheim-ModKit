using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;

using BepInEx;
using BepInEx.Configuration;
using BepInEx.Logging;

using Jotunn;

using UnityEngine;

namespace ModTemplate.Core;

/// <summary>
/// <para>
/// Reloads the mod's config file when it changes on disk, so a setting edited in a text editor applies without
/// restarting the game or server. The reload runs on the main thread, half a second after the last change, so an
/// editor's several writes give one reload.
/// </para>
/// <para>
/// Each setting whose value changed raises its <c>SettingChanged</c> event, as when it is changed in game. On a
/// server, Jotunn sends the changed admin-only settings to every player. On a client connected to a server, the
/// admin-only settings keep the server's values (Jotunn stops the reload from changing them), and the log says so
/// for each one edited in the file.
/// </para>
/// <para>This file is the same in every mod apart from its namespace.</para>
/// </summary>
internal static class ConfigReload
{
    /// <summary>How long the file has to stay unchanged before it is read, in seconds.</summary>
    private const float Delay = 0.5f;

    private static readonly HashSet<ConfigEntryBase> RestartOnly = [];

    /// <summary>Each setting's text in the file when it was last read, to tell which ones were edited.</summary>
    private static Dictionary<ConfigDefinition, string> _fileValues = [];

    private static BaseUnityPlugin _plugin;
    private static ManualLogSource _log;
    private static FileSystemWatcher _watcher;
    private static Coroutine _pending;

    /// <summary>Starts watching the plugin's config file. Call at the end of Awake, after every setting is bound.</summary>
    public static void Watch(BaseUnityPlugin plugin, ManualLogSource log)
    {
        _plugin = plugin;
        _log = log;

        string path = plugin.Config.ConfigFilePath;
        _watcher = new FileSystemWatcher(Path.GetDirectoryName(path), Path.GetFileName(path))
        {
            NotifyFilter = NotifyFilters.LastWrite | NotifyFilters.FileName | NotifyFilters.Size,
            // Raises the events on the main thread.
            SynchronizingObject = ThreadingHelper.SynchronizingObject,
        };
        _watcher.Changed += OnFileEvent;
        _watcher.Created += OnFileEvent;
        // Editors that save to a temporary file and rename it over the config.
        _watcher.Renamed += OnFileEvent;
        _watcher.EnableRaisingEvents = true;
        _fileValues = TryReadFileValues(path) ?? [];

        // SafePatcher's list of features to turn off is only read when the mod patches the game.
        if (plugin.Config.TryGetEntry("Debug", "DisabledFeatures", out ConfigEntry<string> disabledFeatures))
        {
            _ = RestartOnly.Add(disabledFeatures);
        }
    }

    /// <summary>
    /// Marks settings that are only read at startup, so a reload that changes one says it applies after a restart.
    /// </summary>
    public static void NeedsRestart(params ConfigEntryBase[] entries)
    {
        RestartOnly.UnionWith(entries);
    }

    public static void Stop()
    {
        _watcher?.Dispose();
        _watcher = null;
    }

    private static void OnFileEvent(object sender, FileSystemEventArgs e)
    {
        if (_plugin == null)
        {
            return;
        }

        if (_pending != null)
        {
            _plugin.StopCoroutine(_pending);
        }

        _pending = _plugin.StartCoroutine(ReloadSoon());
    }

    private static IEnumerator ReloadSoon()
    {
        // Realtime, so it still runs while the game is paused.
        yield return new WaitForSecondsRealtime(Delay);
        _pending = null;
        Reload();
    }

    private static void Reload()
    {
        ConfigFile config = _plugin.Config;
        Dictionary<ConfigDefinition, string> fileValues = TryReadFileValues(config.ConfigFilePath);
        if (fileValues == null)
        {
            // Still being written: the write that finishes it raises another event.
            return;
        }

        List<ConfigEntryBase> changed = [];
        void OnChanged(object sender, SettingChangedEventArgs e)
        {
            // A mod's own handler can change a setting again (to correct a bad value), which raises it twice.
            if (!changed.Contains(e.ChangedSetting))
            {
                changed.Add(e.ChangedSetting);
            }
        }

        // Without this, every changed setting would write the whole file back while the rest are still being read.
        bool saveOnSet = config.SaveOnConfigSet;
        config.SaveOnConfigSet = false;
        config.SettingChanged += OnChanged;
        try
        {
            config.Reload();
        }
        catch (IOException e)
        {
            _log.LogDebug("Couldn't read the config file yet: " + e.Message);
            return;
        }
        finally
        {
            config.SettingChanged -= OnChanged;
            config.SaveOnConfigSet = saveOnSet;
        }

        List<string> live = [];
        List<string> restart = [];
        foreach (ConfigEntryBase entry in changed)
        {
            (RestartOnly.Contains(entry) ? restart : live).Add(NameOf(entry));
        }

        // On a client connected to a server, Jotunn keeps the server's values for synced settings.
        List<string> serverKept = [];
        if (ZNet.instance != null && !ZNet.instance.IsServer())
        {
            foreach (KeyValuePair<ConfigDefinition, string> setting in fileValues)
            {
                if (_fileValues.TryGetValue(setting.Key, out string before) && before == setting.Value)
                {
                    continue;
                }

                if (config.ContainsKey(setting.Key) && config[setting.Key] is { } entry && entry.IsSyncable()
                    && !changed.Contains(entry))
                {
                    serverKept.Add(NameOf(entry));
                }
            }
        }

        _fileValues = fileValues;

        if (live.Count > 0)
        {
            _log.LogInfo("Config reloaded: " + string.Join(", ", live) + ".");
        }

        if (restart.Count > 0)
        {
            _log.LogWarning("Config reloaded: " + string.Join(", ", restart) + " will change when the game restarts.");
        }

        if (serverKept.Count > 0)
        {
            _log.LogWarning("Config reloaded: " + string.Join(", ", serverKept) + " " +
                (serverKept.Count == 1 ? "is" : "are") +
                " set by the server while you're connected; the file's value applies in single player.");
        }
    }

    private static string NameOf(ConfigEntryBase entry)
    {
        return entry.Definition.Section + "." + entry.Definition.Key;
    }

    /// <summary>
    /// Reads each setting's text from the file the way BepInEx does, or returns null if the file can't be read yet.
    /// </summary>
    private static Dictionary<ConfigDefinition, string> TryReadFileValues(string path)
    {
        string[] lines;
        try
        {
            lines = File.ReadAllLines(path);
        }
        catch (IOException e)
        {
            _log.LogDebug("Couldn't read the config file yet: " + e.Message);
            return null;
        }

        Dictionary<ConfigDefinition, string> values = [];
        string section = string.Empty;
        foreach (string raw in lines)
        {
            string line = raw.Trim();
            if (line.StartsWith("#", StringComparison.Ordinal))
            {
                continue;
            }

            if (line.StartsWith("[", StringComparison.Ordinal) && line.EndsWith("]", StringComparison.Ordinal))
            {
                section = line.Substring(1, line.Length - 2);
                continue;
            }

            string[] parts = line.Split(['='], 2);
            if (parts.Length == 2)
            {
                values[new ConfigDefinition(section, parts[0].Trim())] = parts[1].Trim();
            }
        }

        return values;
    }
}
