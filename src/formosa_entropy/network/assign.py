"""把路段中點歸到視窗與方格（規格第 4 節）。左、下界包含，右、上界排除。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class Grid:
    """以站點為原點的正方視窗。``shifted`` 為真時格線往左下平移半格，視窗本身不動。"""

    side_m: float
    cell_m: float
    shifted: bool = False

    def __post_init__(self) -> None:
        if self.side_m <= 0 or self.cell_m <= 0:
            raise ValueError("邊長與格寬必須為正")
        if self.side_m % self.cell_m != 0:
            raise ValueError("視窗邊長必須是格寬的整數倍")

    @property
    def half(self) -> float:
        return self.side_m / 2.0

    @property
    def n_side(self) -> int:
        return int(self.side_m // self.cell_m) + (1 if self.shifted else 0)

    @property
    def n_cells(self) -> int:
        return self.n_side**2

    @property
    def origin(self) -> float:
        """第 0 行／列的起點（相對站點的公尺）。"""
        return -self.half - (self.cell_m / 2.0 if self.shifted else 0.0)

    def bounds(self, row: int, col: int) -> tuple[float, float, float, float]:
        """方格範圍（xmin, ymin, xmax, ymax），已裁切到視窗內。"""
        x0 = self.origin + col * self.cell_m
        y0 = self.origin + row * self.cell_m
        a = self.half
        return max(x0, -a), max(y0, -a), min(x0 + self.cell_m, a), min(y0 + self.cell_m, a)


def inside(dx: npt.ArrayLike, dy: npt.ArrayLike, side_m: float) -> npt.NDArray[np.bool_]:
    dx = np.asarray(dx, dtype=np.float64)
    dy = np.asarray(dy, dtype=np.float64)
    a = side_m / 2.0
    return (-a <= dx) & (dx < a) & (-a <= dy) & (dy < a)


def assign_cells(
    dx: npt.ArrayLike, dy: npt.ArrayLike, grid: Grid
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.int64], npt.NDArray[np.int64]]:
    """回傳 (cell_id, row, col)。只接受視窗內的點；row=0 在南側。"""
    dx = np.asarray(dx, dtype=np.float64)
    dy = np.asarray(dy, dtype=np.float64)
    if not np.all(inside(dx, dy, grid.side_m)):
        raise ValueError("assign_cells 只接受視窗內的點")
    # 緊貼右、上界的點在相加時可能捨入到界上，折回最後一格，避免格號溢位到下一列。
    last = grid.n_side - 1
    col = np.minimum(np.floor((dx - grid.origin) / grid.cell_m), last).astype(np.int64)
    row = np.minimum(np.floor((dy - grid.origin) / grid.cell_m), last).astype(np.int64)
    return row * grid.n_side + col, row, col
