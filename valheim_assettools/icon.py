"""Make a shortened piece's icon by applying the same cut to the vanilla icon.

The beam's direction in the icon is found from its opaque pixels (their principal axis), and its length in
pixels from their extent along that axis. Each output pixel is then mapped back through the cut: undo the
re-centring, the squash and the removed slab, and sample the vanilla icon there. The shortened beam stays
centred on the vanilla beam's centre, so it sits in the icon the way vanilla icons do.
"""

from typing import Any

import numpy as np
from PIL import Image

from valheim_assettools.cut import Cut, KeepSpan, keep_source_position
from valheim_assettools.prefab import Prefab

ALPHA_THRESHOLD = 16


def piece_icon(prefab: Prefab) -> Image.Image | None:
    """Return the vanilla icon of a prefab's Piece component, if it has one."""
    pieces = prefab.components("Piece")
    if not pieces:
        return None
    reader = pieces[0][1].reader
    pointer = reader.read_typetree().get("m_icon", {})
    if not pointer or not pointer.get("m_PathID"):
        return None
    sprite = _deref(pointer, reader.assets_file)
    image = getattr(sprite, "image", None) if sprite is not None else None
    return image.convert("RGBA") if image is not None else None


def _deref(pointer: dict[str, int], assets_file: Any) -> Any:  # noqa: ANN401
    from UnityPy.classes import PPtr  # noqa: PLC0415

    try:
        return PPtr(m_FileID=pointer["m_FileID"], m_PathID=pointer["m_PathID"], assetsfile=assets_file).read()
    except (FileNotFoundError, KeyError, ValueError):
        return None


def beam_axis_in_image(alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Find the beam in an icon's alpha channel: (centre, unit direction, start, end) along its long axis.

    Coordinates are (x, y) in pixels with y pointing down. Start and end are the opaque pixels' extent
    along the direction, measured from the centre.
    """
    ys, xs = np.nonzero(alpha > ALPHA_THRESHOLD)
    points = np.stack([xs, ys], axis=1).astype(float) + 0.5
    mean = points.mean(axis=0)
    _, vectors = np.linalg.eigh(np.cov((points - mean).T))
    direction = vectors[:, -1]
    along = (points - mean) @ direction
    return mean, direction, float(along.min()), float(along.max())


def source_position(t_out: np.ndarray, length: float, factor: float, cut: Cut) -> np.ndarray:
    """Map positions along the shortened beam back to the vanilla beam (both measured from the centre).

    This inverts `cut.shorten`: the shortened beam spans the middle `factor * length`; undo the move to
    the centre, then the squash about the first end, then the removed slab.
    """
    removed = length * (1.0 - factor)
    shifted = t_out - removed / 2  # before re-centring, the piece spans [-L/2, L/2 - removed]
    before_squash = -length / 2 + (shifted + length / 2) / cut.scale
    return np.where(before_squash <= cut.start, before_squash, before_squash + cut.length)


def _bilinear(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Sample an (H, W, 4) premultiplied image at fractional pixel centres; outside is transparent."""
    height, width = image.shape[:2]
    padded = np.zeros((height + 2, width + 2, 4))
    padded[1:-1, 1:-1] = image
    px, py = x - 0.5 + 1, y - 0.5 + 1
    x0 = np.clip(np.floor(px).astype(int), 0, width)
    y0 = np.clip(np.floor(py).astype(int), 0, height)
    fx = np.clip(px - x0, 0, 1)[..., None]
    fy = np.clip(py - y0, 0, 1)[..., None]
    top = padded[y0, x0] * (1 - fx) + padded[y0, x0 + 1] * fx
    bottom = padded[y0 + 1, x0] * (1 - fx) + padded[y0 + 1, x0 + 1] * fx
    return top * (1 - fy) + bottom * fy


def cut_icon(
    icon: Image.Image,
    cut: Cut,
    length: float,
    factor: float,
    *,
    keep: KeepSpan | None = None,
    direction: tuple[float, float] | None = None,
) -> Image.Image:
    """Shorten a beam's icon the same way the mesh is cut (or stretched around a kept span).

    Args:
        icon: The vanilla icon (RGBA).
        cut: The slab removed from the mesh (with its squash).
        length: The vanilla beam's length between snap points.
        factor: The new length as a fraction of the old.
        keep: Keep this span at real size and scale the rest, instead of cutting.
        direction: The beam's direction in the image, (x, y) with y down, instead of finding it from the
            opaque pixels (needed for square icons, whose shape doesn't show the direction).

    Returns:
        An icon of the same size showing the shortened beam.
    """
    rgba = np.asarray(icon.convert("RGBA"), dtype=float) / 255.0
    premultiplied = rgba.copy()
    premultiplied[..., :3] *= rgba[..., 3:4]
    alpha_channel = np.asarray(icon.convert("RGBA"))[..., 3]
    centre_xy, beam_direction, start, end = beam_axis_in_image(alpha_channel)
    if direction is not None:
        beam_direction = np.asarray(direction, dtype=float) / np.linalg.norm(direction)
        ys, xs = np.nonzero(alpha_channel > ALPHA_THRESHOLD)
        along = (np.stack([xs, ys], axis=1) + 0.5 - centre_xy) @ beam_direction
        start, end = float(along.min()), float(along.max())
    middle = centre_xy + beam_direction * (start + end) / 2
    metres_per_pixel = length / max(end - start, 1e-6)

    height, width = rgba.shape[:2]
    ys, xs = np.mgrid[0:height, 0:width].astype(float) + 0.5
    offsets = np.stack([xs - middle[0], ys - middle[1]], axis=-1)
    along_px = offsets @ beam_direction
    across = offsets - along_px[..., None] * beam_direction

    t_out = along_px * metres_per_pixel
    inside = np.abs(t_out) <= length * factor / 2 + metres_per_pixel / 2
    if keep is not None:
        t_source = keep_source_position(t_out, length, factor, keep)
    else:
        t_source = source_position(t_out, length, factor, cut)
    source = middle + across + (t_source / metres_per_pixel)[..., None] * beam_direction
    sampled = _bilinear(premultiplied, source[..., 0], source[..., 1])
    sampled[~inside] = 0.0

    alpha = sampled[..., 3:4]
    colour = np.divide(sampled[..., :3], alpha, out=np.zeros_like(sampled[..., :3]), where=alpha > 0)
    result = np.concatenate([colour, alpha], axis=-1)
    return Image.fromarray(np.clip(result * 255 + 0.5, 0, 255).astype(np.uint8), "RGBA")
