"""Tests for the preview renderer."""

from types import SimpleNamespace

import numpy as np
from fakes import box_mesh, texture
from PIL import Image

from valheim_assettools.render import (
    BACKGROUND,
    VIEWS,
    Marker,
    RenderMesh,
    draw_markers,
    render_panel,
    render_views,
    stack_images,
    texture_array,
)


def _box(*, textured: bool) -> RenderMesh:
    data = box_mesh("box", length=2.0, size=0.5)
    tex = np.full((4, 4, 3), 200, dtype=np.uint8) if textured else None
    return RenderMesh(data.vertices, data.all_triangles, data.uvs, tex)


def test_texture_array() -> None:
    """Textures decode to RGB arrays, are shrunk, and undecodable ones give None."""
    array = texture_array(texture(size=8).obj, max_size=4)
    assert array is not None
    assert array.shape == (4, 4, 3)
    assert texture_array(SimpleNamespace()) is None


def test_render_panel_draws_the_box() -> None:
    """The box covers the middle of the front view; the corners stay background."""
    panel = render_panel([_box(textured=True)], VIEWS["front"], scale=50, centre=np.zeros(2), size=(120, 60))
    assert panel.shape == (60, 120, 3)
    assert tuple(panel[30, 60]) != BACKGROUND
    assert tuple(panel[2, 2]) == BACKGROUND
    flat = render_panel([_box(textured=False)], VIEWS["top"], scale=50, centre=np.zeros(2), size=(120, 60))
    assert tuple(flat[30, 60]) != BACKGROUND


def test_render_panel_skips_offscreen_and_degenerate_triangles() -> None:
    """Triangles outside the panel or with no area draw nothing."""
    far = RenderMesh(np.array([[100.0, 100, 0], [101, 100, 0], [100, 101, 0]]), np.array([[0, 1, 2]]))
    line = RenderMesh(np.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0]]), np.array([[0, 1, 2]]))
    panel = render_panel([far, line], VIEWS["front"], scale=10, centre=np.zeros(2), size=(20, 20))
    assert (panel == BACKGROUND).all()


def test_nearer_triangles_win() -> None:
    """The depth buffer keeps the triangle nearest the camera, whichever is drawn first."""
    near = RenderMesh(np.array([[-1.0, -1, -1], [1, -1, -1], [0, 1, -1]]), np.array([[0, 1, 2]]), colour=(255, 0, 0))
    far = RenderMesh(np.array([[-1.0, -1, 1], [1, -1, 1], [0, 1, 1]]), np.array([[0, 1, 2]]), colour=(0, 0, 255))
    for order in ([near, far], [far, near]):
        panel = render_panel(order, VIEWS["front"], scale=10, centre=np.zeros(2), size=(30, 30))
        red, _, blue = panel[15, 15]
        assert red > blue


def test_draw_markers() -> None:
    """Points, planes (labelled alternately) and planes facing the camera are handled."""
    panel = Image.new("RGB", (100, 100), BACKGROUND)
    markers = [
        Marker(np.zeros(3), "snap"),
        Marker(np.array([0.2, 0, 0]), "+0.2", plane_normal=np.array([1.0, 0, 0])),
        Marker(np.array([-0.2, 0, 0]), "-0.2", plane_normal=np.array([1.0, 0, 0])),
        Marker(np.zeros(3), "", plane_normal=np.array([0.0, 0, 1])),
        Marker(np.zeros(3)),
    ]
    draw_markers(panel, markers, VIEWS["front"], scale=100, centre=np.zeros(2))
    assert np.asarray(panel).max() > max(BACKGROUND)


def test_render_views_layout() -> None:
    """Panels share one scale and wrap into rows; a title adds a header line."""
    image = render_views([_box(textured=False)], views=("front", "side", "top", "iso"), longest_side=200, max_width=400)
    assert image.width <= 400 + 300
    assert image.height > 100
    titled = render_views(
        [_box(textured=True)], views=("front",), longest_side=100, title="box", markers=[Marker(np.zeros(3), "c")]
    )
    assert titled.height > render_views([_box(textured=True)], views=("front",), longest_side=100).height
    assert render_views([], views=("front",)).width >= 160


def test_fixed_scale_and_stacking() -> None:
    """A fixed scale keeps sizes comparable; stacked images keep their heights and the widest width."""
    small = render_views([_box(textured=False)], views=("front",), pixels_per_metre=50)
    large = render_views([_box(textured=False)], views=("front",), pixels_per_metre=100)
    assert large.width > small.width
    stacked = stack_images([small, large])
    assert stacked.size == (large.width, small.height + large.height)
    assert stack_images([]).size == (1, 1)
