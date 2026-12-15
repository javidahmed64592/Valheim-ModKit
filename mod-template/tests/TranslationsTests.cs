using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.RegularExpressions;

using Xunit;

namespace ModTemplate.Tests;

/// <summary>
/// Checks the embedded Translations/&lt;Language&gt;.json files: a token with no English text shows up in the game as
/// <c>[token]</c>.
/// </summary>
public class TranslationsTests
{
    private const string ResourcePrefix = "ModTemplate.Translations.";
    private const string English = ResourcePrefix + "English.json";

    /// <summary>First words of the game's own tokens too, so a token that starts with one may not be the mod's.</summary>
    private static readonly string[] GamePrefixes = ["item", "piece", "msg", "se", "skill", "hud", "menu"];

    private static readonly Assembly Mod = Assembly.Load("ModTemplate");

    /// <summary>With the wrong prefix the mod finds no files, and every text shows as its token.</summary>
    [Fact]
    public void TheModLooksForTheFilesWhereTheyAre()
    {
        FieldInfo prefix = typeof(Core.Translations).GetField("ResourcePrefix", BindingFlags.NonPublic | BindingFlags.Static);

        Assert.Equal(ResourcePrefix, prefix.GetRawConstantValue());
    }

    [Fact]
    public void EveryTokenInTheCodeHasEnglishText()
    {
        Dictionary<string, string> english = Read(English);
        IEnumerable<string> prefixes = english.Keys.Select(key => key.Split('_')[0])
            .Append("ModTemplate".ToLowerInvariant())
            .Distinct()
            .Except(GamePrefixes);
        Regex token = new($@"\$((?:{string.Join('|', prefixes)})_\w+)");

        // A token ending in _ is finished in code ("$mod_level_" + level), so any key starting with it will do.
        IEnumerable<string> missing = SourceFiles()
            .SelectMany(file => token.Matches(File.ReadAllText(file)).Select(match => match.Groups[1].Value))
            .Distinct()
            .Where(key => !english.ContainsKey(key)
                && !(key.EndsWith('_') && english.Keys.Any(other => other.StartsWith(key, StringComparison.Ordinal))));

        Assert.Empty(missing);
    }

    [Fact]
    public void NoTextIsEmpty()
    {
        Assert.Empty(Languages().SelectMany(language => Read(language).Where(text => string.IsNullOrWhiteSpace(text.Value))
            .Select(text => $"{language}: {text.Key}")));
    }

    [Fact]
    public void OtherLanguagesOnlyHaveKeysEnglishHas()
    {
        Dictionary<string, string> english = Read(English);

        Assert.Empty(Languages().SelectMany(language => Read(language).Keys.Except(english.Keys).Select(key => $"{language}: {key}")));
    }

    private static IEnumerable<string> Languages()
    {
        return Mod.GetManifestResourceNames().Where(name => name.StartsWith(ResourcePrefix, StringComparison.Ordinal));
    }

    private static Dictionary<string, string> Read(string resource)
    {
        using Stream stream = Mod.GetManifestResourceStream(resource);
        Assert.NotNull(stream);
        return JsonSerializer.Deserialize<Dictionary<string, string>>(stream);
    }

    /// <summary>The mod's own C# files, without the tests and build output.</summary>
    private static IEnumerable<string> SourceFiles([CallerFilePath] string thisFile = "")
    {
        string root = Path.GetDirectoryName(Path.GetDirectoryName(thisFile));
        string[] skipped = ["tests", "bin", "obj"];
        return Directory.EnumerateFiles(root, "*.cs", SearchOption.AllDirectories)
            .Where(file => !skipped.Contains(Path.GetRelativePath(root, file).Split(Path.DirectorySeparatorChar)[0]));
    }
}
