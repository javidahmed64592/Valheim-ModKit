"""Render quick orthographic previews of a prefab's meshes to a PNG, with textures and simple shading.

This is a small software rasteriser (numpy + Pillow), so no GPU or Blender is needed. It's for looking
at shapes and where trims sit, not for pretty pictures.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from valheim_assettools.geometry import unit

BACKGROUND = (40, 42, 48)
LABEL_COLOUR = (230, 230, 230)
SNAP_COLOUR = (255, 70, 70)
MARKER_COLOUR = (80, 200, 255)
AMBIENT = 0.45
BRIGHTNESS = 1.6
LIGHT_DIRECTION = unit((-0.4, 0.8, -0.45))
PANEL_MARGIN = 24
LABEL_HEIGHT = 18
PLANE_MARKER_REACH = 0.22


@dataclass(frozen=True)
class View:
    """An orthographic camera: the direction it looks in and which way is up on screen."""

    name: str
    forward: tuple[float, float, float]
    up: tuple[float, float, float]

    @property
    def right(self) -> np.ndarray:
        """The screen's right direction (Unity convention: right = up x forward)."""
        return unit(np.cross(self.up, self.forward))


VIEWS = {
    "front": View("front (looking +Z)", (0, 0, 1), (0, 1, 0)),
    "back": View("back (looking -Z)", (0, 0, -1), (0, 1, 0)),
    "side": View("side (looking -X)", (-1, 0, 0), (0, 1, 0)),
    "top": View("top (looking down)", (0, -1, 0), (0, 0, 1)),
    "iso": View("iso", (0.6, -0.5, 0.62), (0, 1, 0)),
}
DEFAULT_VIEWS = ("front", "top", "side", "iso")


@dataclass
class RenderMesh:
    """Geometry to draw, already in root space."""

    vertices: np.ndarray
    triangles: np.ndarray
    uvs: np.ndarray | None = None
    texture: np.ndarray | None = None
    colour: tuple[int, int, int] = (190, 170, 140)


@dataclass
class Marker:
    """A point or plane to overlay, e.g. a snap point or a ring along the beam."""

    position: np.ndarray
    label: str = ""
    colour: tuple[int, int, int] = SNAP_COLOUR
    plane_normal: np.ndarray | None = field(default=None)


def texture_array(texture: Any, max_size: int = 1024) -> np.ndarray | None:  # noqa: ANN401
    """Decode a UnityPy Texture2D into an (H, W, 3) uint8 array, shrunk to at most `max_size`."""
    try:
        image = texture.image.convert("RGB")
    except (AttributeError, ValueError, OSError, NotImplementedError):
        return None
    image.thumbnail((max_size, max_size))
    return np.asarray(image)


def _sample(texture: np.ndarray, uv: np.ndarray) -> np.ndarray:
    height, width = texture.shape[:2]
    u = np.mod(uv[:, 0], 1.0)
    v = np.mod(uv[:, 1], 1.0)
    x = np.clip((u * width).astype(int), 0, width - 1)
    y = np.clip(((1.0 - v) * height).astype(int), 0, height - 1)
    return texture[y, x].astype(float)


def _project(points: np.ndarray, view: View) -> tuple[np.ndarray, np.ndarray]:
    right, up, forward = view.right, unit(view.up), unit(view.forward)
    up = unit(up - (up @ forward) * forward)
    right = unit(np.cross(up, forward))
    screen = np.stack([points @ right, points @ up], axis=1)
    depth = points @ forward
    return screen, depth


def _raster_triangle(
    image: np.ndarray,
    zbuffer: np.ndarray,
    pixels: np.ndarray,
    depth: np.ndarray,
    *,
    colour_of: Callable[[np.ndarray], np.ndarray],
    shade: float,
) -> None:
    height, width = zbuffer.shape
    x0, y0 = np.floor(pixels.min(axis=0)).astype(int)
    x1, y1 = np.ceil(pixels.max(axis=0)).astype(int)
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x1, width - 1), min(y1, height - 1)
    if x0 > x1 or y0 > y1:
        return

    (ax, ay), (bx, by), (cx, cy) = pixels
    area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
    if abs(area) < 1e-9:  # noqa: PLR2004
        return
    grid_x, grid_y = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
    w0 = ((bx - grid_x) * (cy - grid_y) - (cx - grid_x) * (by - grid_y)) / area
    w1 = ((cx - grid_x) * (ay - grid_y) - (ax - grid_x) * (cy - grid_y)) / area
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)  # noqa: PLR2004
    if not inside.any():
        return

    weights = np.stack([w0[inside], w1[inside], w2[inside]], axis=1)
    z = weights @ depth
    ys, xs = grid_y[inside].astype(int), grid_x[inside].astype(int)
    closer = z < zbuffer[ys, xs]
    if not closer.any():
        return
    ys, xs, z, weights = ys[closer], xs[closer], z[closer], weights[closer]
    zbuffer[ys, xs] = z
    image[ys, xs] = np.clip(colour_of(weights) * shade * BRIGHTNESS, 0, 255)


def render_panel(
    meshes: Sequence[RenderMesh], view: View, scale: float, centre: np.ndarray, size: tuple[int, int]
) -> np.ndarray:
    """Render meshes from one view into an (H, W, 3) uint8 array.

    Args:
        meshes: The geometry to draw.
        view: The camera.
        scale: Pixels per metre.
        centre: The screen-space point (in metres) at the middle of the panel.
        size: (width, height) in pixels.

    Returns:
        The rendered panel.
    """
    width, height = size
    image = np.zeros((height, width, 3), dtype=float)
    image[:] = BACKGROUND
    zbuffer = np.full((height, width), np.inf)
    forward = unit(view.forward)

    for mesh in meshes:
        screen, depth = _project(mesh.vertices, view)
        pixels = np.empty_like(screen)
        pixels[:, 0] = (screen[:, 0] - centre[0]) * scale + width / 2
        pixels[:, 1] = height / 2 - (screen[:, 1] - centre[1]) * scale

        corners = mesh.vertices[mesh.triangles]
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        lengths = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)

        for index, triangle in enumerate(mesh.triangles):
            normal = normals[index]
            facing = normal if normal @ forward < 0 else -normal
            shade = AMBIENT + (1 - AMBIENT) * max(0.0, float(facing @ -LIGHT_DIRECTION))
            if mesh.texture is not None and mesh.uvs is not None:
                triangle_uvs = mesh.uvs[triangle]
                texture = mesh.texture

                def colour_of(
                    weights: np.ndarray, uv: np.ndarray = triangle_uvs, tex: np.ndarray = texture
                ) -> np.ndarray:
                    return _sample(tex, weights @ uv)
            else:
                flat = np.asarray(mesh.colour, dtype=float)

                def colour_of(weights: np.ndarray, colour: np.ndarray = flat) -> np.ndarray:
                    return np.broadcast_to(colour, (len(weights), 3))

            _raster_triangle(image, zbuffer, pixels[triangle], depth[triangle], colour_of=colour_of, shade=shade)

    return image.astype(np.uint8)


def draw_markers(
    panel: Image.Image,
    markers: Sequence[Marker],
    view: View,
    scale: float,
    centre: np.ndarray,
) -> None:
    """Draw markers onto a rendered panel (anything outside the panel is clipped).

    Points are drawn as circles. Planes are drawn as short lines across the model, with their labels
    alternating above and below so neighbouring labels don't overlap.
    """
    draw = ImageDraw.Draw(panel)
    width, height = panel.size
    plane_index = 0
    for marker in markers:
        screen, _ = _project(np.asarray(marker.position, dtype=float).reshape(1, 3), view)
        x = (screen[0, 0] - centre[0]) * scale + width / 2
        y = height / 2 - (screen[0, 1] - centre[1]) * scale
        if marker.plane_normal is None:
            radius = 4
            draw.ellipse([x - radius, y - radius, x + radius, y + radius], outline=marker.colour, width=2)
            if marker.label:
                draw.text((x + 6, y - 6), marker.label, fill=marker.colour)
            continue

        normal_screen, _ = _project(np.asarray(marker.plane_normal, dtype=float).reshape(1, 3), view)
        nx, ny = normal_screen[0]
        if abs(nx) < 1e-6 and abs(ny) < 1e-6:  # noqa: PLR2004
            continue  # The plane faces the camera, so it covers the whole view.
        # On screen (y down), a plane shows as a line perpendicular to its projected normal.
        dx, dy = unit((ny, nx))
        reach = PLANE_MARKER_REACH * scale
        start, end = (x - dx * reach, y - dy * reach), (x + dx * reach, y + dy * reach)
        draw.line([start, end], fill=marker.colour, width=1)
        if marker.label:
            anchor = start if plane_index % 2 == 0 else end
            label_x = min(max(anchor[0] + 2, 2), width - 44)
            label_y = min(max(anchor[1] - 12 if anchor[1] <= y else anchor[1] + 2, 2), height - 14)
            draw.text((label_x, label_y), marker.label, fill=marker.colour)
        plane_index += 1


def render_views(
    meshes: Sequence[RenderMesh],
    *,
    views: Sequence[str] = DEFAULT_VIEWS,
    longest_side: int = 1100,
    pixels_per_metre: float | None = None,
    max_width: int = 1600,
    markers: Sequence[Marker] = (),
    title: str = "",
) -> Image.Image:
    """Render several views into one image, each panel cropped to the model and packed into rows.

    Every view uses the same scale, so sizes can be compared between panels.

    Args:
        meshes: The geometry to draw, in root space.
        views: Names from `VIEWS`.
        longest_side: Pixels for the model's longest projected extent.
        pixels_per_metre: A fixed scale instead (so several renders can be compared), overriding longest_side.
        max_width: Panels wrap onto a new row past this width.
        markers: Points or planes to overlay.
        title: Text at the top left.

    Returns:
        The combined image.
    """
    all_points = np.vstack([m.vertices for m in meshes]) if meshes else np.zeros((1, 3))
    chosen = [VIEWS[name] for name in views]

    boxes = []
    for view in chosen:
        screen, _ = _project(all_points, view)
        boxes.append((screen.min(axis=0), screen.max(axis=0)))
    extent = max(1e-6, *(float((high - low).max()) for low, high in boxes))
    scale = pixels_per_metre if pixels_per_metre else longest_side / extent

    panels: list[tuple[View, np.ndarray, tuple[int, int]]] = []
    for view, (low, high) in zip(chosen, boxes, strict=True):
        width = int((high[0] - low[0]) * scale) + 2 * PANEL_MARGIN
        height = int((high[1] - low[1]) * scale) + 2 * PANEL_MARGIN
        panels.append((view, (low + high) / 2, (max(width, 160), max(height, 60))))

    # Pack panels left to right, wrapping rows at max_width.
    placements: list[tuple[int, int]] = []
    x = y = row_height = 0
    top = LABEL_HEIGHT if title else 0
    for _view, _centre, (width, height) in panels:
        if x and x + width > max_width:
            x, y, row_height = 0, y + row_height, 0
        placements.append((x, top + y))
        x += width
        row_height = max(row_height, height + LABEL_HEIGHT)
    canvas_width = max(px + size[0] for (px, _), (_, _, size) in zip(placements, panels, strict=True))
    canvas_height = top + y + row_height

    canvas = Image.new("RGB", (canvas_width, canvas_height), BACKGROUND)
    draw = ImageDraw.Draw(canvas)
    if title:
        draw.text((6, 2), title, fill=LABEL_COLOUR)
    for (view, centre, size), (px, py) in zip(panels, placements, strict=True):
        panel = Image.fromarray(render_panel(meshes, view, scale, centre, size))
        draw_markers(panel, markers, view, scale, centre)
        canvas.paste(panel, (px, py + LABEL_HEIGHT))
        draw.text((px + 6, py + 2), f"{view.name}   1 m = {scale:.0f} px", fill=LABEL_COLOUR)
    return canvas


def stack_images(images: Sequence[Image.Image]) -> Image.Image:
    """Stack images vertically, left-aligned, on the background colour."""
    width = max((image.width for image in images), default=1)
    height = sum(image.height for image in images) or 1
    canvas = Image.new("RGB", (width, height), BACKGROUND)
    y = 0
    for image in images:
        canvas.paste(image, (0, y))
        y += image.height
    return canvas
