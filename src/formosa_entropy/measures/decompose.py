"""把整體方向熵拆成格內平均熵與「方格、方向」互資訊（規格 5.2）。單位為 nat。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .orientation import FloatArray


class NumericCheckError(RuntimeError):
    """守恆式或上下界驗算失敗。"""


@dataclass(frozen=True)
class Decomposition:
    total_weight: float
    h: float
    h_local: float
    mi: float
    p_cell: FloatArray  # 每格占總權重比例
    p_bin: FloatArray  # 整體方向分布
    h_cell: FloatArray  # 每格熵，空格為 NaN
    contribution: FloatArray  # 每格對互資訊的貢獻，空格為 0


def _entropy_rows(p: FloatArray) -> FloatArray:
    out = np.zeros_like(p)
    mask = p > 0
    out[mask] = p[mask] * np.log(p[mask])
    return -out.sum(axis=-1)


def decompose(matrix: npt.ArrayLike) -> Decomposition | None:
    """分解方格 × 方向矩陣。沒有任何有效權重時回傳 None，不回傳假的 0。"""
    m = np.asarray(matrix, dtype=np.float64)
    if m.ndim != 2:
        raise ValueError("矩陣必須是二維")
    total = float(m.sum())
    if not total > 0:
        return None
    p = m / total
    p_cell = p.sum(axis=1)
    p_bin = p.sum(axis=0)
    h = float(_entropy_rows(p_bin))

    h_cell = np.full(m.shape[0], np.nan)
    occupied = p_cell > 0
    h_cell[occupied] = _entropy_rows(p[occupied] / p_cell[occupied, None])
    h_local = float(np.sum(p_cell[occupied] * h_cell[occupied]))

    ratio = np.zeros_like(p)
    mask = p > 0
    ratio[mask] = p[mask] / np.outer(p_cell, p_bin)[mask]
    terms = np.zeros_like(p)
    terms[mask] = p[mask] * np.log(ratio[mask])
    contribution = terms.sum(axis=1)
    return Decomposition(
        total_weight=total,
        h=h,
        h_local=h_local,
        mi=h - h_local,
        p_cell=p_cell,
        p_bin=p_bin,
        h_cell=h_cell,
        contribution=contribution,
    )


def verify(d: Decomposition, matrix: npt.ArrayLike, weight_sum: float, tol: float = 1e-9) -> dict:
    """規格要求每次執行都做的驗算。回傳各項誤差，超出容差就拋錯。"""
    m = np.asarray(matrix, dtype=np.float64)
    n_bins = m.shape[1]
    occupied = d.p_cell[d.p_cell > 0]
    h_cells = float(-np.sum(occupied * np.log(occupied)))
    half = n_bins // 2
    report = {
        "mass_relative_error": abs(d.total_weight - weight_sum) / weight_sum,
        "half_turn_max_abs": float(np.max(np.abs(d.p_bin - np.roll(d.p_bin, half)))),
        "contribution_sum_error": abs(float(d.contribution.sum()) - d.mi),
        "cell_position_entropy": h_cells,
    }
    failures = []
    if report["mass_relative_error"] > tol:
        failures.append("總權重不守恆")
    if report["half_turn_max_abs"] > tol:
        failures.append("正反向分布不對稱")
    if report["contribution_sum_error"] > tol:
        failures.append("各格貢獻總和不等於 I")
    if not (np.log(2) - tol <= d.h <= np.log(n_bins) + tol):
        failures.append("H 超出 [ln 2, ln B]")
    if not (-tol <= d.mi <= min(d.h, h_cells) + tol):
        failures.append("I 超出 [0, min(H, H(cell))]")
    if failures:
        raise NumericCheckError("；".join(failures) + f"：{report}")
    return report


def effective_n(cell: npt.ArrayLike, weight: npt.ArrayLike, n_cells: int) -> FloatArray:
    """每格有效樣本量 (Σw)²/Σw²，每條邊只計一次。空格為 NaN。"""
    cell = np.asarray(cell, dtype=np.int64)
    w = np.asarray(weight, dtype=np.float64)
    s1 = np.bincount(cell, weights=w, minlength=n_cells)
    s2 = np.bincount(cell, weights=w * w, minlength=n_cells)
    out = np.full(n_cells, np.nan)
    np.divide(s1 * s1, s2, out=out, where=s2 > 0)
    return out
