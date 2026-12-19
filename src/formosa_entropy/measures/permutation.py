"""重排對照（規格 5.3）：把格號在邊之間隨機置換，角度、長度與正反向配對都不動。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .decompose import decompose
from .orientation import FloatArray, IntArray, direction_matrix


def stable_order(u: npt.ArrayLike, v: npt.ArrayLike, key: npt.ArrayLike) -> IntArray:
    """依 (u, v, key) 原整數排序的索引，讓重排結果與輸入列順序無關。"""
    return np.lexsort((np.asarray(key), np.asarray(v), np.asarray(u)))


def station_seed(base_seed: int, station_code: str) -> int:
    return base_seed + int(station_code)


def permute_cells(cell: npt.ArrayLike, seed: int, replicates: int) -> Iterator[IntArray]:
    """連續產生 ``replicates`` 次置換。每次都從原始格號出發，共用同一個位元產生器。"""
    cell = np.asarray(cell, dtype=np.int64)
    rng = np.random.default_rng(seed)
    for _ in range(replicates):
        yield rng.permutation(cell)


@dataclass(frozen=True)
class NullDistribution:
    values: FloatArray

    @property
    def mean(self) -> float:
        return float(self.values.mean())

    @property
    def q025(self) -> float:
        return float(np.quantile(self.values, 0.025, method="linear"))

    @property
    def q975(self) -> float:
        return float(np.quantile(self.values, 0.975, method="linear"))

    def excess(self, observed: float) -> float:
        """實際 I 減去重排平均，允許負值，不可代回恆等式。"""
        return observed - self.mean


def null_mutual_information(
    cell: npt.ArrayLike,
    k: npt.ArrayLike,
    weight: npt.ArrayLike,
    n_cells: int,
    n_bins: int,
    seed: int,
    replicates: int,
) -> NullDistribution:
    values = np.empty(replicates, dtype=np.float64)
    for i, shuffled in enumerate(permute_cells(cell, seed, replicates)):
        d = decompose(direction_matrix(shuffled, k, weight, n_cells, n_bins))
        if d is None:
            raise ValueError("沒有有效邊，無法重排")
        values[i] = d.mi
    return NullDistribution(values)
