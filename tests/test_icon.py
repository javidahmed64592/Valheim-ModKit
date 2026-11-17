"""Tests for cutting piece icons."""

from types import SimpleNamespace

import numpy as np
import pytest
from fakes import FakeReader, Node, mono_behaviour
from PIL import Image

from valheim_assettools import icon as icon_module
from valheim_assettools.cut import Cut, KeepSpan
from valheim_assettools.icon import beam_axis_in_image, cut_icon, piece_icon, source_position
from valheim_assettools.prefab import read_prefab


def beam_icon() -> Image.Image:
    """A 64x64 icon of a horizontal beam from x=8 to x=56 whose red channel encodes x."""
    pixels = np.zeros((64, 64, 4), dtype=np.uint8)
    pixels[28:36, 8:56, 0] = np.arange(8, 56, dtype=np.uint8) * 4
    pixels[28:36, 8:56, 3] = 255
    return Image.fromarray(pixels, "RGBA")


def test_beam_axis_in_image() -> None:
    """The beam's direction and extent come from the opaque pixels."""
    alpha = np.asarray(beam_icon())[..., 3]
    centre, direction, start, end = beam_axis_in_image(alpha)
    assert np.allclose(centre, (32, 32))
    assert abs(direction[0]) == pytest.approx(1.0)
    assert end - start == pytest.approx(47.0)


def test_source_position() -> None:
    """Positions before the slab map straight back; those after skip the slab; a squash stretches back."""
    cut = Cut(-0.5, 0.5, 0.0)
    assert np.allclose(source_position(np.array([-0.5, -0.1, 0.4]), 2.0, 0.5, cut), [-1.0, -0.6, 0.9])
    squashed = Cut(-0.4, 0.4, 0.0, scale=1.0 / 1.2)
    assert source_position(np.array([-0.5]), 2.0, 0.5, squashed)[0] == pytest.approx(-1.0)


def test_cut_icon_keeps_both_ends() -> None:
    """The shortened icon is half as long, centred, and shows the vanilla ends with the middle removed."""
    result = np.asarray(cut_icon(beam_icon(), Cut(-0.5, 0.5, 0.0), 2.0, 0.5))
    opaque = np.nonzero(result[32, :, 3] > 128)[0]
    assert opaque.min() == pytest.approx(20, abs=1)
    assert opaque.max() == pytest.approx(43, abs=1)
    # The left end still shows the vanilla left end, the right end the vanilla right end.
    assert int(result[32, opaque.min(), 0]) == pytest.approx(8 * 4, abs=12)
    assert int(result[32, opaque.max(), 0]) == pytest.approx(55 * 4, abs=12)
    assert result[0, 0, 3] == 0


def test_cut_icon_keeping_a_span() -> None:
    """With a kept span the icon is shortened by stretching around it instead of cutting."""
    result = np.asarray(cut_icon(beam_icon(), Cut(0, 0, 0), 2.0, 0.5, keep=KeepSpan(-0.2, 0.2)))
    opaque = np.nonzero(result[32, :, 3] > 128)[0]
    assert opaque.max() - opaque.min() == pytest.approx(23, abs=2)


def test_cut_icon_with_explicit_direction() -> None:
    """An explicit direction overrides the one found from the icon's shape."""
    across = np.asarray(cut_icon(beam_icon(), Cut(0, 0, 0, scale=0.5), 0.1, 0.5, direction=(0.0, 1.0)))
    opaque_rows = np.nonzero(across[:, 32, 3] > 128)[0]
    assert opaque_rows.max() - opaque_rows.min() < 8
    assert np.count_nonzero(across[32, :, 3] > 128) == pytest.approx(47, abs=2)


def test_piece_icon(monkeypatch: pytest.MonkeyPatch) -> None:
    """The icon comes from the Piece's m_icon sprite; missing pieces, pointers or sprites give None."""
    sprite = SimpleNamespace(image=beam_icon().convert("RGB"))
    monkeypatch.setattr(icon_module, "_deref", lambda pointer, _file: sprite if pointer["m_PathID"] == 7 else None)

    root = Node("beam")
    root.add(mono_behaviour("Piece", {"m_icon": {"m_FileID": 0, "m_PathID": 7}}))
    found = piece_icon(read_prefab(root.go_reader))
    assert found is not None
    assert found.mode == "RGBA"

    missing = Node("missing")
    missing.add(mono_behaviour("Piece", {"m_icon": {"m_FileID": 0, "m_PathID": 3}}))
    assert piece_icon(read_prefab(missing.go_reader)) is None
    null = Node("null")
    null.add(mono_behaviour("Piece", {"m_icon": {"m_FileID": 0, "m_PathID": 0}}))
    assert piece_icon(read_prefab(null.go_reader)) is None
    assert piece_icon(read_prefab(Node("plain").go_reader)) is None


def test_deref_errors() -> None:
    """Pointers that can't be resolved give None."""
    broken = SimpleNamespace(objects={})
    assert icon_module._deref({"m_FileID": 0, "m_PathID": 5}, broken) is None
    target = FakeReader("Sprite", SimpleNamespace(m_Name="s"))
    assert (
        icon_module._deref(
            {"m_FileID": 0, "m_PathID": target.path_id}, SimpleNamespace(objects={target.path_id: target})
        ).m_Name
        == "s"
    )
