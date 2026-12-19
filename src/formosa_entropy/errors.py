"""對應 CLI 結束碼的例外（規格第 9 節）。"""


class FormosaError(RuntimeError):
    exit_code = 1


class ConfigError(FormosaError):
    """2：參數或設定無效。"""

    exit_code = 2


class SourceError(FormosaError):
    """3：來源缺漏、損毀或與預期不符。"""

    exit_code = 3


class NumericCheckError(FormosaError):
    """4：守恆式、上下界或交叉核對失敗。"""

    exit_code = 4


class ReportError(FormosaError):
    """5：報告、授權標示或 run 對應檢查未通過。"""

    exit_code = 5
