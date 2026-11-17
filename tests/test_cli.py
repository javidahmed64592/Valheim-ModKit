"""Tests for the `valheim-assets` command line, run against a fake game."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import FakeGame, beam_prefab, mono_behaviour

from valheim_assettools import cli
from valheim_assettools.cli import build_parser, main
from valheim_assettools.mesh import MeshData
from valheim_assettools.paths import GamePaths


@dataclass
class Run:
    """Runs the CLI against a fake game holding `test_beam`."""

    root: Any
    capsys: pytest.CaptureFixture[str]
    games: list[FakeGame] = field(default_factory=list)

    def factory(self, paths: GamePaths) -> Any:  # noqa: ANN401
        """Build the fake game (typed Any so it can stand in for Game)."""
        game = FakeGame(paths, {"test_beam": self.root})
        self.games.append(game)
        return game

    def __call__(self, *argv: str) -> tuple[int, str, str]:
        """Run with these arguments; returns (exit code, stdout, stderr)."""
        code = main(list(argv), game_factory=self.factory)
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err


@pytest.fixture
def run(
    game_dir: Path,
    patch_meshes: Callable[[dict[str, MeshData]], None],
    capsys: pytest.CaptureFixture[str],
) -> Run:
    """A CLI runner using the fake install folder and the fake beam's meshes."""
    root, meshes = beam_prefab()
    patch_meshes(meshes)
    return Run(root, capsys)


def test_parser_requires_a_command() -> None:
    """Running with no command is an argparse error."""
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_find(run: Run) -> None:
    """Find lists matching prefabs, any extension with --any, and JSON with --json."""
    code, out, _ = run("find", "test_beam")
    assert code == 0
    assert "c4210710  Assets/GameElements/Pieces/test_beam.prefab" in out
    assert "icons" not in out
    _, out, _ = run("find", "test_beam", "--any", "--limit", "1")
    assert "... 2 more" in out
    _, out, _ = run("find", "test_beam", "--json")
    assert json.loads(out)[0]["name"] == "test_beam"
    _, out, _ = run("find", "nothing")
    assert out.strip() == "No matches."


def test_prefab(run: Run) -> None:
    """Prefab prints the tree, or JSON including script fields."""
    code, out, _ = run("prefab", "test_beam", "--root-space")
    assert code == 0
    assert "Beam axis" in out
    _, out, _ = run("-v", "prefab", "test_beam", "--json")
    data = json.loads(out)
    assert data["components"][0]["fields"]["m_name"] == "$piece_test"


def test_unknown_prefab_and_game(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown prefabs and a missing install are reported with exit code 2."""
    code, _, err = run("prefab", "woodiron_pol")
    assert code == 2
    assert "Did you mean: woodiron_pole" in err
    monkeypatch.delenv("VALHEIM_DIR")
    code, _, err = run("find", "x")
    assert code == 2
    assert "VALHEIM_DIR" in err


def test_profile(run: Run) -> None:
    """Profile prints the rings and gaps."""
    code, out, _ = run("profile", "test_beam", "--bins", "4", "--all-lods")
    assert code == 0
    assert "All drawn meshes:" in out
    assert "New/low" in out


def test_render(run: Run, tmp_path: Path) -> None:
    """Render writes one PNG per prefab, with gap or ring markers."""
    code, out, _ = run("render", "test_beam", "--out", str(tmp_path), "--views", "front", "--size", "100", "--gaps")
    assert code == 0
    assert (tmp_path / "test_beam.png").is_file()
    assert out.strip() == str(tmp_path / "test_beam.png")
    run("render", "test_beam", "--out", str(tmp_path), "--views", "top", "--size", "100", "--rings", "--no-textures")


def test_render_nothing_to_draw(run: Run, tmp_path: Path) -> None:
    """A prefab without drawn meshes at that LOD says so."""
    _, out, _ = run("render", "test_beam", "--out", str(tmp_path), "--lod", "5")
    assert "nothing to draw" in out


def test_export(run: Run, tmp_path: Path) -> None:
    """Export writes OBJ, MTL and textures into a folder per prefab."""
    code, out, _ = run("export", "test_beam", "--out", str(tmp_path))
    assert code == 0
    assert (tmp_path / "test_beam" / "test_beam.obj").is_file()
    assert "wood_d.png" in out


def test_survey(run: Run, caplog: pytest.LogCaptureFixture) -> None:
    """Survey covers matching prefabs and skips ones that can't be read."""
    code, out, _ = run("survey", "Pieces/(test_beam|woodiron)")
    assert code == 0
    assert "test_beam" in out
    assert "Skipping Assets/GameElements/Pieces/woodiron_pole.prefab" in caplog.text
    _, out, _ = run("survey", "Pieces/test_beam", "--json")
    assert json.loads(out)[0]["kind"] == "plain"


def test_dump_from_prefab(run: Run) -> None:
    """Dump reads a prefab's script components, optionally keeping some fields."""
    _, out, _ = run("dump", "Piece", "--prefab", "test_beam", "--fields", "m_name")
    assert json.loads(out) == [{"object": "", "m_name": "$piece_test"}]


def test_dump_from_bundles(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dump scans loaded bundles, filtering by object name."""
    components = [
        mono_behaviour("ItemDrop", {"m_itemData": 1}, owner="Wood"),
        mono_behaviour("ItemDrop", {}, owner="Stone"),
    ]
    monkeypatch.setattr(cli, "iter_script_components", lambda _env, _name: iter(components))
    _, out, _ = run("dump", "ItemDrop", "--bundle", "b1", "b2", "--match", "wood", "--no-resolve")
    assert json.loads(out) == [{"object": "Wood", "m_itemData": 1}]
    assert run.games[-1].loaded == ["b1", "b2"]


def test_broken_pipe(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Output piped into a closed reader exits quietly instead of printing a traceback."""

    def closed_pipe(_game: Any, _args: Any) -> int:  # noqa: ANN401
        raise BrokenPipeError

    duplicated: list[int] = []
    monkeypatch.setattr(cli.os, "dup2", lambda _fd, target: duplicated.append(target))
    monkeypatch.setattr(cli, "cmd_find", closed_pipe)
    monkeypatch.setattr(cli.sys, "stdout", SimpleNamespace(fileno=lambda: 41))
    code, _, _ = run("find", "x")
    assert code == 1
    assert duplicated == [41]


def test_cut(run: Run, tmp_path: Path) -> None:
    """Cut prints the plan and writes a before/after render, or JSON; impossible cuts are reported."""
    code, out, _ = run("cut", "test_beam", "--out", str(tmp_path), "--views", "front", "--size", "100")
    assert code == 0
    assert "test_beam x0.5" in out
    assert (tmp_path / "test_beam_x0.5.png").is_file()
    _, out, _ = run("cut", "test_beam", "--factor", "0.25", "--slab", "1.2", "--json", "--no-render")
    assert json.loads(out)[0]["scale"] == pytest.approx(0.5 / 0.8)
    _, out, _ = run("cut", "test_beam", "--factor", "0.01", "--no-render")
    assert "No room" in out
    _, out, _ = run("cut", "test_beam", "--json", "--out", str(tmp_path), "--views", "front", "--size", "50")
    assert json.loads(out)[0]["prefab"] == "test_beam"


def test_cut_keep(run: Run, tmp_path: Path) -> None:
    """--keep stretches around a span, draws both span edges and reports when it doesn't fit."""
    code, out, _ = run("cut", "test_beam", "--keep", "-0.2", "0.2", "--out", str(tmp_path), "--views", "front")
    assert code == 0
    assert "at real size" in out
    _, out, _ = run("cut", "test_beam", "--factor", "0.1", "--keep", "-0.2", "0.2", "--no-render")
    assert "doesn't fit" in out


def test_cut_axis_options(run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--axis picks the beam axis and --icon-axis the icon direction."""
    from PIL import Image  # noqa: PLC0415

    icon = Image.new("RGBA", (64, 64))
    icon.paste((200, 100, 50, 255), (16, 16, 48, 48))
    monkeypatch.setattr(cli, "piece_icon", lambda _prefab: icon)
    _, out, _ = run(
        "cut", "test_beam", "--slab", "0", "--axis", "x", "--no-render", "--icon", str(tmp_path), "--icon-axis", "y"
    )
    assert "along (1, 0, 0)" in out
    assert (tmp_path / "test_beam_x0.5.png").is_file()
    _, out, _ = run(
        "cut",
        "test_beam",
        "--keep",
        "-0.2",
        "0.2",
        "--axis",
        "x",
        "--no-render",
        "--icon",
        str(tmp_path),
        "--icon-axis",
        "x",
    )
    assert "at real size" in out


def test_cut_icon_option(run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--icon writes the cut vanilla icon, or reports a piece without one."""
    from PIL import Image  # noqa: PLC0415

    icon = Image.new("RGBA", (64, 64))
    icon.paste((200, 100, 50, 255), (8, 28, 56, 36))
    monkeypatch.setattr(cli, "piece_icon", lambda _prefab: icon)
    _, out, _ = run("cut", "test_beam", "--no-render", "--icon", str(tmp_path))
    assert (tmp_path / "test_beam_x0.5.png").is_file()
    assert "test_beam_x0.5.png" in out
    _, out, _ = run("cut", "test_beam", "--no-render", "--json", "--icon", str(tmp_path / "quiet"))
    assert (tmp_path / "quiet" / "test_beam_x0.5.png").is_file()
    monkeypatch.setattr(cli, "piece_icon", lambda _prefab: None)
    _, _, err = run("cut", "test_beam", "--no-render", "--icon", str(tmp_path))
    assert "no icon to cut" in err


def test_index(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Index rebuilds the CAB index and reports its size."""
    monkeypatch.setattr(
        cli, "load_cab_index", lambda _paths, rebuild: {"cab-a": "b1", "cab-b": "b1"} if rebuild else {}
    )
    _, out, _ = run("index")
    assert out.strip() == "Indexed 2 files in 1 bundles."
