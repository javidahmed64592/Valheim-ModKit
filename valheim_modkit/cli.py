"""The `modkit` command line: inspect Valheim's files, and check the mods against the game and the template."""

import argparse
import contextlib
import json
import logging
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from valheim_modkit.analysis import (
    CutPlan,
    iter_script_components,
    placed_meshes,
    plan_cut,
    plan_keep,
    profile_prefab,
    render_meshes,
    ring_markers,
    snap_markers,
    survey_prefab,
)
from valheim_modkit.bundle_index import load_cab_index
from valheim_modkit.cut import KeepSpan
from valheim_modkit.drift import check_drift, drift_json, format_drift
from valheim_modkit.environment import Game
from valheim_modkit.export import export_obj, safe_name
from valheim_modkit.gamecheck import (
    REPORT_FILE_NAME,
    Options,
    format_report,
    notification,
    run_command,
    run_game_check,
)
from valheim_modkit.hashnames import HashNames
from valheim_modkit.icon import cut_icon, piece_icon
from valheim_modkit.localization import (
    DEFAULT_LANGUAGE,
    LocalizationError,
    all_languages,
    build_table,
    entry_json,
    format_entry,
    load_files,
    normalise_key,
    search,
)
from valheim_modkit.manifest import AssetNotFoundError
from valheim_modkit.paths import DEFAULT_OUTPUT_DIR, GameNotFoundError, GamePaths, cache_dir
from valheim_modkit.prefab import Prefab, read_prefab
from valheim_modkit.render import DEFAULT_VIEWS, VIEWS, Marker, RenderMesh, render_views, stack_images
from valheim_modkit.report import (
    cut_json,
    format_cut,
    format_prefab,
    format_profile,
    format_survey,
    prefab_json,
    survey_json,
)
from valheim_modkit.unity import component_fields, object_name
from valheim_modkit.worldreport import (
    Filters,
    Summary,
    build_names,
    count_by_prefab,
    filter_locations,
    filter_zdos,
    format_counts,
    format_location,
    format_summary,
    format_zdo,
    location_json,
    summary_json,
    zdo_json,
)
from valheim_modkit.worldsave import WorldSave, WorldSaveError, default_worlds_dirs, find_save, list_worlds

logger = logging.getLogger(__name__)

DEFAULT_DUMP_BUNDLE = "c4210710"
AXES = ("x", "y", "z")


def _print_json(data: Any) -> None:  # noqa: ANN401
    print(json.dumps(data, indent=2, default=str))


def _load_prefab(game: Game, name: str, *, fields: bool = False) -> Prefab:
    location = game.manifest.find_prefab(name)
    logger.info("%s is %s in bundle %s", name, location.path, location.bundle)
    return read_prefab(game.find_asset(location), game.tag_names, game.layer_names, fields=fields)


def _lod(args: argparse.Namespace) -> int | None:
    return None if args.all_lods else args.lod


def cmd_find(game: Game, args: argparse.Namespace) -> int:
    """List assets whose path matches a pattern."""
    extension = None if args.any else args.ext
    matches = game.manifest.search(args.pattern, extension)
    if args.json:
        _print_json([{"name": a.name, "bundle": a.bundle, "path": a.path} for a in matches[: args.limit]])
        return 0
    for asset in matches[: args.limit]:
        print(f"{asset.bundle:<9} {asset.path}")
    if len(matches) > args.limit:
        print(f"... {len(matches) - args.limit} more (use --limit)")
    if not matches:
        print("No matches.")
    return 0


def cmd_prefab(game: Game, args: argparse.Namespace) -> int:
    """Print a prefab's hierarchy."""
    prefab = _load_prefab(game, args.name, fields=args.fields or args.json)
    if args.json:
        _print_json(prefab_json(prefab))
    else:
        print(format_prefab(prefab, root_space=args.root_space, fields=args.fields))
    return 0


def cmd_profile(game: Game, args: argparse.Namespace) -> int:
    """Print how a prefab's mesh detail is spread along its beam axis."""
    prefab = _load_prefab(game, args.name)
    result = profile_prefab(prefab, lod=_lod(args), include_hidden=args.hidden, bins=args.bins, min_gap=args.min_gap)
    print(format_profile(result))
    return 0


def cmd_render(game: Game, args: argparse.Namespace) -> int:
    """Render preview images of one or more prefabs."""
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in args.names:
        prefab = _load_prefab(game, name)
        meshes = placed_meshes(prefab, lod=_lod(args), include_hidden=args.hidden)
        if not meshes:
            print(f"{prefab.name}: nothing to draw.")
            continue
        markers = snap_markers(prefab)
        if args.rings or args.gaps:
            profile = profile_prefab(prefab, lod=_lod(args), include_hidden=args.hidden, min_gap=args.min_gap)
            markers += ring_markers(profile, gaps_only=not args.rings)
        image = render_views(
            render_meshes(meshes, textures=not args.no_textures),
            views=args.views,
            longest_side=args.size,
            markers=markers,
            title=prefab.name,
        )
        path = out_dir / f"{safe_name(prefab.name)}.png"
        image.save(path)
        print(path)
    return 0


def cmd_export(game: Game, args: argparse.Namespace) -> int:
    """Export prefabs' meshes as OBJ files with textures."""
    for name in args.names:
        prefab = _load_prefab(game, name)
        meshes = placed_meshes(prefab, lod=_lod(args), include_hidden=args.hidden)
        out_dir = args.out / safe_name(prefab.name)
        for path in export_obj(meshes, out_dir, prefab.name, textures=not args.no_textures):
            print(path)
    return 0


def cmd_survey(game: Game, args: argparse.Namespace) -> int:
    """Summarise every prefab matching a pattern: snap points, meshes, detail and cost."""
    locations = game.manifest.search(args.pattern, ".prefab")
    rows = []
    for location in locations:
        try:
            prefab = read_prefab(game.find_asset(location), game.tag_names, game.layer_names)
            rows.append(survey_prefab(prefab, location.bundle))
        except (KeyError, ValueError, FileNotFoundError) as error:
            logger.warning("Skipping %s: %s", location.path, error)
    if args.json:
        _print_json(survey_json(rows))
    else:
        print(format_survey(rows))
    return 0


def cmd_dump(game: Game, args: argparse.Namespace) -> int:
    """Dump the fields of every script component of a class, as JSON."""
    if args.prefab:
        prefab = _load_prefab(game, args.prefab)
        readers = [c.reader for _node, c in prefab.components(args.class_name)]
    else:
        for bundle in args.bundle:
            game.load(bundle)
        readers = list(iter_script_components(game.environment, args.class_name))

    wanted_fields = set(args.fields.split(",")) if args.fields else None
    results = []
    for reader in readers:
        owner = object_name(reader)
        if args.match and args.match.lower() not in owner.lower():
            continue
        data = component_fields(reader, resolve=not args.no_resolve)
        if wanted_fields is not None:
            data = {k: v for k, v in data.items() if k in wanted_fields}
        results.append({"object": owner, **data})
    _print_json(results)
    return 0


def cmd_cut(game: Game, args: argparse.Namespace) -> int:
    """Shorten beams by cutting out a slab where the cross-sections match, and render before/after."""
    results = []
    for name in args.names:
        prefab = _load_prefab(game, name)
        try:
            along = AXES.index(args.axis) if args.axis else None
            if args.keep:
                plan = plan_keep(prefab, args.factor, KeepSpan(*args.keep), along)
            else:
                plan = plan_cut(
                    prefab, args.factor, start=args.at, slab=args.slab, step=args.step, margin=args.margin, along=along
                )
        except ValueError as error:
            print(f"{prefab.name}: {error}")
            continue
        if args.json:
            results.append(cut_json(plan))
        else:
            print(format_cut(plan, candidates=args.candidates))
        if args.icon:
            _write_cut_icon(prefab, plan, args.icon, quiet=args.json, icon_axis=args.icon_axis)
        if args.no_render:
            continue
        before = render_meshes(plan.original)
        after = [
            RenderMesh(geometry.vertices, geometry.all_triangles, geometry.uvs, mesh.texture)
            for geometry, mesh in zip(plan.shortened, before, strict=True)
        ]
        scale = args.size / max(plan.length, 1e-6)
        seam = [Marker(plan.seam, "seam", (80, 200, 255), plan.axis)] if plan.cut.length > 0 else []
        if plan.keep is not None:
            seam = [
                Marker(plan.seam, "kept", (80, 200, 255), plan.axis),
                Marker(plan.seam_end, "kept", (80, 200, 255), plan.axis),
            ]
        image = stack_images(
            [
                render_views(
                    before, views=args.views, pixels_per_metre=scale, markers=snap_markers(prefab), title=prefab.name
                ),
                render_views(after, views=args.views, pixels_per_metre=scale, markers=seam, title=f"x{args.factor:g}"),
            ]
        )
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"{safe_name(prefab.name)}_x{args.factor:g}.png"
        image.save(path)
        if not args.json:
            print(f"  {path}")
    if args.json:
        _print_json(results)
    return 0


def _write_cut_icon(prefab: Prefab, plan: CutPlan, out_dir: Path, *, quiet: bool, icon_axis: str | None = None) -> None:
    icon = piece_icon(prefab)
    if icon is None:
        print(f"  {prefab.name}: no icon to cut", file=sys.stderr)
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{safe_name(prefab.name)}_x{plan.factor:g}.png"
    direction = None if icon_axis is None else ((1.0, 0.0) if icon_axis == "x" else (0.0, 1.0))
    cut_icon(icon, plan.cut, plan.length, plan.factor, keep=plan.keep, direction=direction).save(path)
    if not quiet:
        print(f"  {path}")


def cmd_index(game: Game, args: argparse.Namespace) -> int:
    """Rebuild the cached CAB-to-bundle index."""
    index = load_cab_index(game.paths, rebuild=True)
    print(f"Indexed {len(index)} files in {len(set(index.values()))} bundles.")
    return 0


MODS_DIR_ENV = "VALHEIM_MODS_DIR"
DECOMPILED_DIR_ENV = "VALHEIM_DECOMPILED_DIR"
Subparsers = Any


def _mods_dir(args: argparse.Namespace) -> Path:
    return args.mods_dir or Path(os.environ.get(MODS_DIR_ENV) or Path.cwd().parent)


def _print_worlds(worlds_dirs: list[Path], args: argparse.Namespace) -> int:
    worlds = [w for w in list_worlds(worlds_dirs) if args.backups or "_backup" not in w[0]]
    if args.json:
        _print_json([{"name": name, "folder": str(folder), "save": number} for name, folder, number in worlds])
    else:
        for name, folder, number in worlds:
            print(f"{name}  (save {number})  {folder}")
    return 0


def _print_locations(save: WorldSave, filters: Filters, names: HashNames, args: argparse.Namespace) -> int:
    locations = filter_locations(save.main().locations, filters, names)
    shown = locations[: args.limit]
    if args.json:
        _print_json([location_json(location, names) for location in shown])
    else:
        for location in shown:
            distance = filters.distance(location.position) if filters.near else None
            print(format_location(location, names, distance=distance))
        _print_more(len(locations), args.limit)
    return 0 if locations else 1


def _print_summary(save: WorldSave, names: HashNames, args: argparse.Namespace) -> int:
    total, chunks = save.chunks()
    summary = Summary(save, save.main(), chunks, total, count_by_prefab(save.zdos(), names))
    if args.json:
        _print_json(summary_json(summary, args.limit))
    else:
        print(format_summary(summary, args.limit))
    return 0


def _print_objects(save: WorldSave, filters: Filters, names: HashNames, args: argparse.Namespace) -> int:
    zdos = filter_zdos(save.zdos(), filters, names)
    if args.count:
        counts = count_by_prefab(zdos, names)
        if args.json:
            _print_json(dict(counts))
        else:
            print(format_counts(counts))
    elif args.json:
        _print_json([zdo_json(zdo, names) for zdo in zdos[: args.limit]])
    else:
        for zdo in zdos[: args.limit]:
            distance = filters.distance(zdo.position) if filters.near else None
            print(format_zdo(zdo, names, full=args.full, distance=distance))
        _print_more(len(zdos), args.limit)
    return 0 if zdos else 1


def cmd_world(game: Game, args: argparse.Namespace) -> int:
    """List worlds, summarise a world save, or find its objects and locations."""
    worlds_dirs = [*(args.worlds_dir or []), *default_worlds_dirs()]
    if args.list or not args.world:
        return _print_worlds(worlds_dirs, args)
    save = find_save(args.world, worlds_dirs, args.save)
    mods_dir = _mods_dir(args)
    decompiled = args.decompiled or Path(os.environ.get(DECOMPILED_DIR_ENV) or mods_dir / "valheim-decompiled")
    names = build_names(game, [decompiled, *sorted(mods_dir.glob("Valheim-*"))])
    filters = Filters(args.prefab, args.key, tuple(args.near) if args.near else None, args.radius)
    if args.locations:
        return _print_locations(save, filters, names, args)
    if not filters.active and not args.count:
        return _print_summary(save, names, args)
    return _print_objects(save, filters, names, args)


def _print_more(found: int, limit: int) -> None:
    if found > limit:
        print(f"... {found - limit:,} more (raise --limit, or narrow the search)", file=sys.stderr)


def _add_world(commands: Subparsers) -> None:
    world = commands.add_parser(
        "world", help="Read a world save: summary, saved objects (ZDOs) with their data, and locations."
    )
    world.add_argument("world", nargs="?", help="World name (e.g. 'Dev world') or save folder; omit to list worlds.")
    world.add_argument("--list", action="store_true", help="List the worlds with a complete save.")
    world.add_argument("--backups", action="store_true", help="Also list the backup folders.")
    world.add_argument("--save", type=int, help="Read this save number instead of the latest.")
    world.add_argument(
        "--worlds-dir", type=Path, action="append", help="Also look for worlds here (searched first). Repeatable."
    )
    world.add_argument("--prefab", metavar="REGEX", help="Only objects whose prefab name matches (case-insensitive).")
    world.add_argument("--key", metavar="REGEX", help="Only objects with a data key whose name matches.")
    world.add_argument(
        "--near", type=float, nargs=2, metavar=("X", "Z"), help="Only objects near this point, nearest first."
    )
    world.add_argument("--radius", type=float, default=32.0, help="Distance for --near in metres (default 32).")
    world.add_argument("--locations", action="store_true", help="List location instances instead of objects.")
    world.add_argument("--count", action="store_true", help="Count the matching objects per prefab.")
    world.add_argument("--limit", type=int, default=20, help="Most objects, locations or summary rows (default 20).")
    world.add_argument("--full", action="store_true", help="Show long text values in full.")
    world.add_argument("--json", action="store_true", help="Print JSON.")
    world.add_argument(
        "--mods-dir",
        type=Path,
        help=f"Folder of the Valheim-* repos, scanned for names (default: ${MODS_DIR_ENV} or the parent folder).",
    )
    world.add_argument(
        "--decompiled",
        type=Path,
        help=f"Decompiled game code, scanned for names (default: ${DECOMPILED_DIR_ENV} or valheim-decompiled).",
    )
    world.set_defaults(handler=cmd_world)


def cmd_game_check(paths: GamePaths, args: argparse.Namespace) -> int:
    """Check every mod against the installed game: builds, built DLLs and Harmony patch targets."""
    mods_dir = _mods_dir(args)
    options = Options(
        game_dir=paths.game_dir,
        mods_dir=mods_dir,
        plugin_dirs=list(args.plugins or []),
        ci=args.ci,
        if_changed=args.if_changed,
        decompiled=args.decompiled,
    )
    report = run_game_check(options, cache_dir())
    if report is None:
        return 0
    text = format_report(report, verbose=args.verbose)
    details = cache_dir() / REPORT_FILE_NAME
    details.parent.mkdir(parents=True, exist_ok=True)
    details.write_text(text + "\n", encoding="utf-8")
    print()
    print(text)
    if args.notify:
        title, body = notification(report, details)
        urgency = "critical" if report.problems else "normal"
        run_command(["notify-send", "--app-name=Valheim mods", f"--urgency={urgency}", title, body])
    return 1 if report.problems else 0


def cmd_drift(args: argparse.Namespace) -> int:
    """Compare the files every mod repository shares with the canonical copies in mod-template/."""
    mods_dir = _mods_dir(args)
    report = check_drift(mods_dir, only=args.mods)
    if not report.repos:
        named = f" named {', '.join(args.mods)}" if args.mods else ""
        print(f"error: no Valheim-* mod repositories{named} in {mods_dir}", file=sys.stderr)
        return 2
    if args.json:
        _print_json(drift_json(report))
    else:
        print(format_drift(report, show_diff=args.diff, show_allowed=args.allowed))
    return 1 if report.problems else 0


def _add_drift(commands: Subparsers) -> None:
    drift = commands.add_parser(
        "drift",
        help="Find shared files (SafePatcher, CI, build props, ...) that differ from mod-template/ in any mod repo.",
    )
    drift.add_argument("mods", nargs="*", help="Only these mods, e.g. PaintBrush BetterHoe (default: all).")
    drift.add_argument(
        "--mods-dir",
        type=Path,
        help=f"Folder holding the Valheim-* mod repositories (default: ${MODS_DIR_ENV}, or this folder's parent).",
    )
    drift.add_argument("--diff", action="store_true", help="Show each difference as a unified diff.")
    drift.add_argument("--allowed", action="store_true", help="Also list the intended differences, with reasons.")
    drift.add_argument("--json", action="store_true", help="Print the result as JSON.")
    drift.set_defaults(handler=cmd_drift, needs_install=False)


def cmd_loc(paths: GamePaths, args: argparse.Namespace) -> int:
    """Look up what `$tokens` show in the game, or search the tokens by key or text."""
    if not (args.tokens or args.key or args.text or args.languages):
        print("error: give tokens to look up, --key or --text to search, or --languages", file=sys.stderr)
        return 2
    files = load_files(paths)
    if args.languages:
        languages = all_languages(files)
        if args.json:
            _print_json(languages)
        else:
            print("\n".join(languages))
        return 0
    table = build_table(files, args.language)
    entries = []
    missing = []
    for token in args.tokens:
        entry = table.get(normalise_key(token))
        if entry is None:
            missing.append(token)
        else:
            entries.append(entry)
    if args.key or args.text:
        entries += search(table, key=args.key, text=args.text)[: args.limit]
    if args.json:
        _print_json([entry_json(entry, source=args.source) for entry in entries])
    else:
        for entry in entries:
            print(format_entry(entry, source=args.source))
    for token in missing:
        print(f"not found: {token}", file=sys.stderr)
    return 1 if missing or not entries else 0


def _add_loc(commands: Subparsers) -> None:
    loc = commands.add_parser("loc", help="Show what $tokens say in the game, or find tokens by key or text.")
    loc.add_argument("tokens", nargs="*", help="Tokens to look up, with or without the $, e.g. $piece_workbench.")
    loc.add_argument("--key", metavar="REGEX", help="List tokens whose key matches (case-insensitive).")
    loc.add_argument("--text", metavar="REGEX", help="List tokens whose text matches (case-insensitive).")
    loc.add_argument("--language", default=DEFAULT_LANGUAGE, help=f"Language to show (default {DEFAULT_LANGUAGE}).")
    loc.add_argument("--languages", action="store_true", help="List the languages the game has.")
    loc.add_argument("--source", action="store_true", help="Show which localisation file set each text.")
    loc.add_argument("--limit", type=int, default=50, help="Most search results to show (default 50).")
    loc.add_argument("--json", action="store_true", help="Print JSON.")
    loc.set_defaults(handler=cmd_loc, needs_game=False)


def _add_game_check(commands: Subparsers) -> None:
    check = commands.add_parser(
        "game-check",
        help="After a game update: build every mod against the game and check built DLLs and patch targets.",
    )
    check.add_argument(
        "--mods-dir",
        type=Path,
        help=f"Folder holding the Valheim-* mod repositories (default: ${MODS_DIR_ENV}, or this folder's parent).",
    )
    check.add_argument(
        "--plugins",
        type=Path,
        action="append",
        help="Also check the mods' DLLs installed here, e.g. a profile's BepInEx/plugins folder. Repeatable.",
    )
    check.add_argument("--ci", action="store_true", help="Also build each mod the way CI does and check that DLL.")
    check.add_argument(
        "--if-changed",
        action="store_true",
        help="Do nothing if the game hasn't changed since a check that found no problems.",
    )
    check.add_argument(
        "--decompiled",
        type=Path,
        help=(
            "Also decompile the game into this local git repository (created if missing) and commit it, "
            "when the game changed or the repository is new."
        ),
    )
    check.add_argument("--notify", action="store_true", help="Show a desktop notification with the result.")
    check.set_defaults(handler=cmd_game_check, needs_game=False)


def _add_mesh_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lod", type=int, default=0, help="LOD level to use (default 0, the most detailed).")
    parser.add_argument("--all-lods", action="store_true", help="Use every renderer, whatever its LOD.")
    parser.add_argument("--hidden", action="store_true", help="Include inactive nodes (snow, worn, broken).")


def _add_find(commands: Subparsers) -> None:
    find = commands.add_parser("find", help="Find assets by a regular expression on their path.")
    find.add_argument("pattern", help="Regular expression, e.g. 'Pieces/.*beam'.")
    find.add_argument("--ext", default=".prefab", help="Only this extension (default .prefab).")
    find.add_argument("--any", action="store_true", help="Any extension (meshes, textures, sounds...).")
    find.add_argument("--limit", type=int, default=200, help="Maximum results (default 200).")
    find.add_argument("--json", action="store_true", help="Print JSON.")
    find.set_defaults(handler=cmd_find)


def _add_prefab(commands: Subparsers) -> None:
    prefab = commands.add_parser("prefab", help="Print a prefab's hierarchy, transforms and components.")
    prefab.add_argument("name", help="Prefab name, e.g. woodiron_beam.")
    prefab.add_argument("--root-space", action="store_true", help="Show positions relative to the prefab root.")
    prefab.add_argument("--fields", action="store_true", help="Show every field of script components.")
    prefab.add_argument("--json", action="store_true", help="Print JSON (includes script fields).")
    prefab.set_defaults(handler=cmd_prefab)


def _add_profile(commands: Subparsers) -> None:
    profile = commands.add_parser("profile", help="Show where mesh detail sits along a beam's length.")
    profile.add_argument("name", help="Prefab name.")
    profile.add_argument("--bins", type=int, default=20, help="Slices in the table (default 20).")
    profile.add_argument("--min-gap", type=float, default=0.05, help="Shortest plain gap to list, in metres.")
    _add_mesh_options(profile)
    profile.set_defaults(handler=cmd_profile)


def _add_render(commands: Subparsers) -> None:
    render = commands.add_parser("render", help="Render preview PNGs of prefabs.")
    render.add_argument("names", nargs="+", help="Prefab names.")
    render.add_argument("--views", nargs="+", default=list(DEFAULT_VIEWS), choices=sorted(VIEWS), help="Views to draw.")
    render.add_argument("--size", type=int, default=1100, help="Pixels for the model's longest side (default 1100).")
    render.add_argument("--gaps", action="store_true", help="Mark the edges of plain gaps along the beam.")
    render.add_argument("--rings", action="store_true", help="Mark every ring along the beam.")
    render.add_argument("--min-gap", type=float, default=0.1, help="Shortest plain gap to mark (default 0.1 m).")
    render.add_argument("--no-textures", action="store_true", help="Flat colours instead of textures.")
    render.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR / "renders", help="Output folder.")
    _add_mesh_options(render)
    render.set_defaults(handler=cmd_render)


def _add_export(commands: Subparsers) -> None:
    export = commands.add_parser("export", help="Export prefabs' meshes as OBJ + MTL + PNG textures.")
    export.add_argument("names", nargs="+", help="Prefab names.")
    export.add_argument("--no-textures", action="store_true", help="Skip writing textures.")
    export.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR / "models", help="Output folder.")
    _add_mesh_options(export)
    export.set_defaults(handler=cmd_export)


def _add_survey(commands: Subparsers) -> None:
    survey = commands.add_parser("survey", help="Summarise many prefabs (e.g. every beam) in one table.")
    survey.add_argument("pattern", help="Regular expression on prefab paths, e.g. 'Pieces/.*(beam|pole)'.")
    survey.add_argument("--json", action="store_true", help="Print JSON.")
    survey.set_defaults(handler=cmd_survey)


def _add_dump(commands: Subparsers) -> None:
    dump = commands.add_parser("dump", help="Dump script components (e.g. Piece, ItemDrop, Recipe) as JSON.")
    dump.add_argument("class_name", help="Script class, e.g. Piece, WearNTear, ItemDrop, Recipe.")
    dump.add_argument("--prefab", help="Only components inside this prefab.")
    dump.add_argument("--bundle", nargs="+", default=[DEFAULT_DUMP_BUNDLE], help="Bundles to scan (default: pieces).")
    dump.add_argument("--match", help="Only objects whose name contains this text.")
    dump.add_argument("--fields", help="Comma-separated fields to keep, e.g. m_name,m_resources.")
    dump.add_argument("--no-resolve", action="store_true", help="Don't resolve pointers to names (faster).")
    dump.set_defaults(handler=cmd_dump)


def _add_cut(commands: Subparsers) -> None:
    cut = commands.add_parser("cut", help="Shorten beams by cutting out a slab, keeping trims and patterns.")
    cut.add_argument("names", nargs="+", help="Prefab names.")
    cut.add_argument("--factor", type=float, default=0.5, help="New length as a fraction of the old (default 0.5).")
    cut.add_argument("--at", type=float, help="Start the slab here (metres from the centre) instead of searching.")
    cut.add_argument(
        "--axis", choices=AXES, help="Beam axis in the prefab, for pieces whose snap points don't show it."
    )
    cut.add_argument("--icon-axis", choices=("x", "y"), help="Beam direction in the icon, for square icons.")
    cut.add_argument(
        "--keep",
        type=float,
        nargs=2,
        metavar=("START", "END"),
        help="Keep this span at real size and scale the rest (no cut), e.g. a band.",
    )
    cut.add_argument(
        "--slab", type=float, help="Remove this much (e.g. whole repeats) and squash the rest to fit; 0 = scale evenly."
    )
    cut.add_argument("--step", type=float, default=0.005, help="Search step in metres (default 0.005).")
    cut.add_argument("--margin", type=float, default=0.05, help="Keep the slab this far from the ends (default 0.05).")
    cut.add_argument("--candidates", type=int, default=5, help="Other good cuts to list (default 5).")
    cut.add_argument("--views", nargs="+", default=["front", "iso"], choices=sorted(VIEWS), help="Views to draw.")
    cut.add_argument("--size", type=int, default=700, help="Pixels for the original length (default 700).")
    cut.add_argument("--no-render", action="store_true", help="Only print the cut.")
    cut.add_argument("--icon", type=Path, help="Also write the vanilla icon with the same cut into this folder.")
    cut.add_argument("--json", action="store_true", help="Print JSON.")
    cut.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR / "cuts", help="Output folder.")
    cut.set_defaults(handler=cmd_cut)


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="modkit",
        description="Inspect Valheim's files, and check the mods against the game and the mod template.",
    )
    parser.add_argument("--game-dir", type=Path, help="Valheim install folder (default: $VALHEIM_DIR).")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show which bundles are loaded.")
    commands = parser.add_subparsers(dest="command", required=True)
    for add in (
        _add_find,
        _add_prefab,
        _add_profile,
        _add_render,
        _add_export,
        _add_survey,
        _add_cut,
        _add_dump,
        _add_game_check,
        _add_drift,
        _add_loc,
        _add_world,
    ):
        add(commands)
    index = commands.add_parser("index", help="Rebuild the cached index of which bundle holds which file.")
    index.set_defaults(handler=cmd_index)
    return parser


def main(argv: Sequence[str] | None = None, *, game_factory: Callable[[GamePaths], Game] = Game) -> int:
    """Run the command line.

    Args:
        argv: Arguments (default: `sys.argv[1:]`).
        game_factory: Builds the Game from paths (replaced in tests).

    Returns:
        The exit code.
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
        stream=sys.stderr,
    )
    if args.verbose:
        logging.getLogger("valheim_modkit").setLevel(logging.DEBUG)
    try:
        if not getattr(args, "needs_install", True):
            return args.handler(args)
        paths = GamePaths.resolve(args.game_dir)
        if not getattr(args, "needs_game", True):
            return args.handler(paths, args)
        game = game_factory(paths)
        return args.handler(game, args)
    except (GameNotFoundError, AssetNotFoundError, LocalizationError, WorldSaveError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        # Output was piped into something that stopped reading (e.g. `| head`): exit quietly.
        with contextlib.suppress(OSError, ValueError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
