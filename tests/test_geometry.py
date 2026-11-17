"""Tests for the 3D maths helpers."""

import numpy as np
import pytest

from valheim_asset_tools.geometry import (
    fmt_vec,
    perpendicular_basis,
    quaternion_to_matrix,
    transform_points,
    trs_matrix,
    unit,
)

QUARTER_TURN_Z = (0.0, 0.0, 0.7071068, 0.7071068)


def test_quaternion_to_matrix() -> None:
    """A quarter turn about Z maps X to Y; a zero quaternion is treated as no rotation."""
    rotation = quaternion_to_matrix(QUARTER_TURN_Z)
    assert np.allclose(rotation @ [1, 0, 0], [0, 1, 0], atol=1e-6)
    assert np.allclose(quaternion_to_matrix((0, 0, 0, 0)), np.eye(3))


def test_trs_and_transform_points() -> None:
    """Scale, then rotate, then translate, as Unity does."""
    matrix = trs_matrix((0, -1, 0), QUARTER_TURN_Z, (2, 1, 1))
    points = transform_points(matrix, np.array([[1.0, 0, 0], [0, 1.0, 0]]))
    assert np.allclose(points, [[0, 1, 0], [-1, -1, 0]], atol=1e-6)


def test_unit() -> None:
    """Vectors are normalised; a zero vector is left alone."""
    assert np.allclose(unit((3, 0, 4)), (0.6, 0, 0.8))
    assert np.allclose(unit((0, 0, 0)), (0, 0, 0))


@pytest.mark.parametrize("axis", [(1, 0, 0), (0, 1, 0), (1, 1, 0)])
def test_perpendicular_basis(axis: tuple[float, float, float]) -> None:
    """The basis is orthonormal and perpendicular to the axis, also for vertical axes."""
    first, second = perpendicular_basis(axis)
    direction = unit(axis)
    for vector in (first, second):
        assert np.isclose(np.linalg.norm(vector), 1)
        assert np.isclose(vector @ direction, 0)
    assert np.isclose(first @ second, 0)


def test_fmt_vec() -> None:
    """Trailing zeros and negative zero are dropped."""
    assert fmt_vec((1.0, -0.0, 0.25, -0.5004)) == "(1, 0, 0.25, -0.5)"
    assert fmt_vec(np.array([0.123456]), digits=2) == "(0.12)"
