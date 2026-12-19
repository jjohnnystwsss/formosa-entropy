"""方位分箱與「方格 × 方向」路長矩陣（規格 5.1）。純陣列函式，不碰檔案也不碰圖。"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


def check_bins(n_bins: int) -> None:
    if n_bins <= 0 or n_bins % 4 != 0:
        raise ValueError(f"分箱數必須是 4 的正倍數，收到 {n_bins}")


def bin_edges(bearing_deg: npt.ArrayLike, n_bins: int = 36, offset_deg: float = 0.0) -> IntArray:
    """把每條邊的方位指定到第一個方向箱。

    正北在第 0 箱中央，各箱為左閉右開，例如 36 箱時第 0 箱是 [355, 360) 聯集 [0, 5)。
    「edges」指路網的邊，不是箱界。``offset_deg`` 供敏感度檢查把所有方位整體平移。
    """
    check_bins(n_bins)
    theta = np.asarray(bearing_deg, dtype=np.float64)
    if not np.all(np.isfinite(theta)):
        raise ValueError("方位含 NaN 或無限值，應先由過濾步驟排除")
    width = 360.0 / n_bins
    theta = np.mod(theta + offset_deg, 360.0)
    k = np.floor(np.mod(theta + width / 2.0, 360.0) / width).astype(np.int64)
    # np.mod 對極小負數可能回傳 360.0 本身，折回第 0 箱。
    return np.mod(k, n_bins)


def opposite_bin(k: npt.ArrayLike, n_bins: int = 36) -> IntArray:
    check_bins(n_bins)
    return np.mod(np.asarray(k, dtype=np.int64) + n_bins // 2, n_bins)


def opposite_bin_disputes(
    bearing_deg: npt.ArrayLike, n_bins: int = 36, offset_deg: float = 0.0
) -> IntArray:
    """找出「先加 180 度再分箱」與「直接取對向箱」不一致的邊，只可能發生在浮點箱界。"""
    theta = np.mod(np.asarray(bearing_deg, dtype=np.float64) + offset_deg, 360.0)
    direct = opposite_bin(bin_edges(theta, n_bins), n_bins)
    independent = bin_edges(np.mod(theta - 180.0, 360.0), n_bins)
    return np.flatnonzero(direct != independent)


def direction_matrix(
    cell: npt.ArrayLike,
    k: npt.ArrayLike,
    weight: npt.ArrayLike,
    n_cells: int,
    n_bins: int = 36,
) -> FloatArray:
    """M[cell, k] += w/2，M[cell, 對向箱] += w/2。每條邊的總權重只算一次。"""
    check_bins(n_bins)
    cell = np.asarray(cell, dtype=np.int64)
    k = np.asarray(k, dtype=np.int64)
    weight = np.asarray(weight, dtype=np.float64)
    if not (cell.shape == k.shape == weight.shape):
        raise ValueError("cell、k、weight 長度必須相同")
    if cell.size and (cell.min() < 0 or cell.max() >= n_cells):
        raise ValueError("cell 超出範圍")
    if np.any(~np.isfinite(weight)) or np.any(weight < 0):
        raise ValueError("權重必須是有限的非負數")
    half = weight / 2.0
    size = n_cells * n_bins
    flat = np.bincount(cell * n_bins + k, weights=half, minlength=size)
    flat = flat + np.bincount(cell * n_bins + opposite_bin(k, n_bins), weights=half, minlength=size)
    return flat.reshape(n_cells, n_bins)


def bin_centers(n_bins: int = 36) -> FloatArray:
    check_bins(n_bins)
    return np.arange(n_bins, dtype=np.float64) * (360.0 / n_bins)
