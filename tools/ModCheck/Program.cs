// ModCheck: checks Valheim mod DLLs against the installed game, for `valheim-assets game-check`.
//
//   ModCheck version <managedDir>
//       Prints the game version (Version.CurrentVersion), e.g. "1.0.30".
//   ModCheck check <managedDir> <mod.dll>...
//       Prints one JSON object per DLL:
//       {"dll": ..., "missing": [...], "patches": [...], "dynamic": [...]}
//       - missing: types and members the DLL uses from the game's assemblies that the game no longer has
//         (a changed signature counts: compiled calls bind to the exact signature).
//       - patches: Harmony patches whose target (from [HarmonyPatch] attributes, names included) isn't in the game.
//       - dynamic: patch classes that pick their target in code (TargetMethod), which can't be checked here.

using System.Text.Json;

using Mono.Cecil;
using Mono.Cecil.Cil;

if (args.Length < 2)
{
    Console.Error.WriteLine("usage: ModCheck version <managedDir> | ModCheck check <managedDir> <mod.dll>...");
    return 2;
}

string managed = args[1];
return args[0] switch
{
    "version" => PrintVersion(managed),
    "check" => Check(managed, args.Skip(2).ToArray()),
    _ => 2,
};

static int PrintVersion(string managed)
{
    var module = ModuleDefinition.ReadModule(Path.Combine(managed, "assembly_valheim.dll"));
    TypeDefinition version = module.GetType("Version");
    MethodDefinition cctor = version?.Methods.FirstOrDefault(m => m.IsConstructor && m.IsStatic);
    if (cctor == null)
    {
        Console.Error.WriteLine("Version's static constructor not found");
        return 1;
    }

    // Version.CurrentVersion = new GameVersion(major, minor, patch): the three constants before the first newobj.
    var instructions = cctor.Body.Instructions;
    for (int i = 3; i < instructions.Count; i++)
    {
        if (instructions[i].OpCode == OpCodes.Newobj && instructions[i].Operand is MethodReference ctor
            && ctor.DeclaringType.Name == "GameVersion" && ctor.Parameters.Count == 3)
        {
            int?[] parts = [Constant(instructions[i - 3]), Constant(instructions[i - 2]), Constant(instructions[i - 1])];
            if (parts.All(p => p.HasValue))
            {
                Console.WriteLine(string.Join(".", parts.Select(p => p.Value)));
                return 0;
            }
        }
    }

    Console.Error.WriteLine("Version.CurrentVersion not found");
    return 1;
}

static int? Constant(Instruction instruction)
{
    OpCode op = instruction.OpCode;
    if (op == OpCodes.Ldc_I4 || op == OpCodes.Ldc_I4_S)
    {
        return Convert.ToInt32(instruction.Operand);
    }

    OpCode[] shortForms = [OpCodes.Ldc_I4_0, OpCodes.Ldc_I4_1, OpCodes.Ldc_I4_2, OpCodes.Ldc_I4_3, OpCodes.Ldc_I4_4,
        OpCodes.Ldc_I4_5, OpCodes.Ldc_I4_6, OpCodes.Ldc_I4_7, OpCodes.Ldc_I4_8];
    int index = Array.IndexOf(shortForms, op);
    return index >= 0 ? index : null;
}

static int Check(string managed, string[] dlls)
{
    var gameAssemblies = new HashSet<string>(Directory.GetFiles(managed, "*.dll").Select(Path.GetFileNameWithoutExtension));
    foreach (string dll in dlls)
    {
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(managed);
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(dll)));
        var module = ModuleDefinition.ReadModule(dll, new ReaderParameters { AssemblyResolver = resolver });

        var missing = new SortedSet<string>();
        foreach (TypeReference type in module.GetTypeReferences())
        {
            if (FromGame(type.Scope, gameAssemblies) && !Resolves(type))
            {
                missing.Add("type " + type.FullName);
            }
        }

        foreach (MemberReference member in module.GetMemberReferences())
        {
            // Arrays' methods (T[,].Get, .ctor, ...) are made by the runtime, so they never resolve; skip them.
            TypeReference declaring = member.DeclaringType;
            if (declaring == null || declaring.IsArray || !FromGame(declaring.Scope, gameAssemblies))
            {
                continue;
            }

            if (!Resolves(member))
            {
                missing.Add(member.FullName);
            }
        }

        var patches = new SortedSet<string>();
        var dynamic = new SortedSet<string>();
        foreach (TypeDefinition type in AllTypes(module))
        {
            CheckPatches(type, patches, dynamic);
        }

        Console.WriteLine(JsonSerializer.Serialize(new
        {
            dll,
            missing = missing.ToArray(),
            patches = patches.ToArray(),
            dynamic = dynamic.ToArray(),
        }));
    }

    return 0;
}

static bool FromGame(IMetadataScope scope, HashSet<string> gameAssemblies)
{
    string name = scope?.Name ?? "";
    if (name.EndsWith(".dll", StringComparison.OrdinalIgnoreCase))
    {
        name = name[..^4];
    }

    return gameAssemblies.Contains(name);
}

static bool Resolves(MemberReference member)
{
    try
    {
        return member switch
        {
            TypeReference type => type.Resolve() != null,
            MethodReference method => method.Resolve() != null,
            FieldReference field => field.Resolve() != null,
            _ => true,
        };
    }
    catch (AssemblyResolutionException)
    {
        return false;
    }
}

static IEnumerable<TypeDefinition> AllTypes(ModuleDefinition module)
{
    var stack = new Stack<TypeDefinition>(module.Types);
    while (stack.Count > 0)
    {
        TypeDefinition type = stack.Pop();
        yield return type;
        foreach (TypeDefinition nested in type.NestedTypes)
        {
            stack.Push(nested);
        }
    }
}

// Harmony merges a class's [HarmonyPatch] attributes with those on each patch method. A class whose patch methods
// carry no attributes of their own patches the class's target once.
static void CheckPatches(TypeDefinition type, SortedSet<string> patches, SortedSet<string> dynamic)
{
    var classInfo = Merge(new PatchInfo(), type.CustomAttributes);
    bool patchClass = type.CustomAttributes.Any(IsHarmonyPatch);
    bool hasTargetMethod = type.Methods.Any(m => m.Name is "TargetMethod" or "TargetMethods"
        || m.CustomAttributes.Any(a => a.AttributeType.FullName is "HarmonyLib.HarmonyTargetMethod" or "HarmonyLib.HarmonyTargetMethods"));
    if (patchClass && hasTargetMethod)
    {
        dynamic.Add(type.FullName);
        return;
    }

    var annotated = type.Methods.Where(m => m.CustomAttributes.Any(IsHarmonyPatch)).ToList();
    if (annotated.Count > 0)
    {
        foreach (MethodDefinition method in annotated)
        {
            Verify(Merge(classInfo, method.CustomAttributes), type.FullName + "." + method.Name, patches);
        }
    }
    else if (patchClass)
    {
        Verify(classInfo, type.FullName, patches);
    }
}

static bool IsHarmonyPatch(CustomAttribute attribute)
{
    return attribute.AttributeType.FullName == "HarmonyLib.HarmonyPatch";
}

static PatchInfo Merge(PatchInfo start, IEnumerable<CustomAttribute> attributes)
{
    var info = start with { };
    foreach (CustomAttribute attribute in attributes.Where(IsHarmonyPatch))
    {
        foreach (CustomAttributeArgument argument in attribute.ConstructorArguments)
        {
            switch (argument.Value)
            {
                case TypeReference typeArgument:
                    info = info with { Type = typeArgument };
                    break;
                case string name:
                    info = info with { Name = name };
                    break;
                case CustomAttributeArgument[] array when array.All(a => a.Value is TypeReference):
                    info = info with { Arguments = array.Select(a => (TypeReference)a.Value).ToArray() };
                    break;
                default:
                    if (argument.Type.FullName == "HarmonyLib.MethodType")
                    {
                        info = info with { Kind = Convert.ToInt32(argument.Value) };
                    }

                    break;
            }
        }
    }

    return info;
}

static void Verify(PatchInfo info, string patch, SortedSet<string> patches)
{
    if (info.Type == null)
    {
        return;
    }

    TypeDefinition target;
    try
    {
        target = info.Type.Resolve();
    }
    catch (AssemblyResolutionException)
    {
        target = null;
    }

    if (target == null)
    {
        patches.Add($"{patch}: type {info.Type.FullName} not found");
        return;
    }

    // MethodType: 0 Normal, 1 Getter, 2 Setter, 3 Constructor, 4 StaticConstructor, 5 Enumerator, 6 Async.
    string name = info.Kind switch
    {
        1 => "get_" + info.Name,
        2 => "set_" + info.Name,
        3 => ".ctor",
        4 => ".cctor",
        _ => info.Name,
    };
    if (name == null)
    {
        return;
    }

    bool found = false;
    for (TypeDefinition current = target; current != null && !found; current = SafeBase(current))
    {
        found = current.Methods.Any(m => m.Name == name && (info.Arguments == null || SameParameters(m, info.Arguments)));
    }

    if (!found)
    {
        string arguments = info.Arguments == null ? "" : "(" + string.Join(", ", info.Arguments.Select(a => a.Name)) + ")";
        patches.Add($"{patch}: {target.FullName}.{name}{arguments} not found");
    }
}

static TypeDefinition SafeBase(TypeDefinition type)
{
    try
    {
        return type.BaseType?.Resolve();
    }
    catch (AssemblyResolutionException)
    {
        return null;
    }
}

static bool SameParameters(MethodDefinition method, TypeReference[] arguments)
{
    if (method.Parameters.Count != arguments.Length)
    {
        return false;
    }

    for (int i = 0; i < arguments.Length; i++)
    {
        TypeReference parameter = method.Parameters[i].ParameterType;
        if (parameter is ByReferenceType byReference)
        {
            parameter = byReference.ElementType;
        }

        if (parameter.FullName != arguments[i].FullName)
        {
            return false;
        }
    }

    return true;
}

internal sealed record PatchInfo
{
    public TypeReference Type { get; init; }
    public string Name { get; init; }
    public TypeReference[] Arguments { get; init; }
    public int Kind { get; init; }
}
