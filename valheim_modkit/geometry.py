"""Small 3D maths helpers using Unity's conventions (left-handed, quaternions stored as x, y, z, w)."""

from collections.abc import Sequence

import numpy as np

Vec3 = tuple[float, float, float]
Quat = tuple[float, float, float, float]
VectorLike = Sequence[float] | np.ndarray
NEAR_ZERO = 1e-9


def quaternion_to_matrix(rotation: VectorLike) -> np.ndarray:
    """Return the 3x3 rotation matrix of a Unity quaternion (x, y, z, w)."""
    x, y, z, w = rotation
    norm = np.sqrt(x * x + y * y + z * z + w * w)
    if norm < NEAR_ZERO:
        return np.eye(3)
    x, y, z, w = x / norm, y / norm, z / norm, w / norm
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def trs_matrix(position: VectorLike, rotation: VectorLike, scale: VectorLike) -> np.ndarray:
    """Return the 4x4 matrix of a Unity transform's local position, rotation and scale."""
    matrix = np.eye(4)
    matrix[:3, :3] = quaternion_to_matrix(rotation) * np.asarray(scale, dtype=float)
    matrix[:3, 3] = position
    return matrix


def transform_points(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Apply a 4x4 matrix to an (N, 3) array of points."""
    points = np.asarray(points, dtype=float).reshape(-1, 3)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def unit(vector: VectorLike) -> np.ndarray:
    """Return a vector scaled to length 1 (or unchanged if it has no length)."""
    array = np.asarray(vector, dtype=float)
    length = float(np.linalg.norm(array))
    return array if length < NEAR_ZERO else array / length


def perpendicular_basis(axis: VectorLike) -> tuple[np.ndarray, np.ndarray]:
    """Return two unit vectors perpendicular to the axis and to each other.

    The first prefers the world up direction (or forward when the axis is vertical), so for a horizontal
    beam the two directions read as "height" and "depth", and for a pole as "depth" and "width".
    """
    direction = unit(axis)
    reference = np.array([0.0, 1.0, 0.0])
    if abs(float(direction @ reference)) > 0.9:  # noqa: PLR2004
        reference = np.array([0.0, 0.0, 1.0])
    first = unit(reference - (reference @ direction) * direction)
    second = unit(np.cross(direction, first))
    return first, second


def fmt_vec(values: VectorLike, digits: int = 3) -> str:
    """Format a vector compactly, e.g. `(1, 0.25, -0.5)`."""
    parts = []
    for value in values:
        text = f"{float(value):.{digits}f}".rstrip("0").rstrip(".")
        parts.append("0" if text in ("-0", "") else text)
    return "(" + ", ".join(parts) + ")"
