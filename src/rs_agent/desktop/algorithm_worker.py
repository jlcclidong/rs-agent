"""在后台 QThread 中执行通用桌面算法。

当前产品只保留 NDVI、NDWI、EVI、SAVI 四项指数，真正耗时的是指数计算、
定标与对齐，必须离开 GUI 主线程。本模块只封装
:func:`execute_algorithm_job`，不借用对话智能体，也不在窗口槽函数里直接
调用同步处理函数；旧整景请求会得到明确中文错误，而不是悄悄执行。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from rs_agent.desktop.algorithm_workflow import (
    AlgorithmRunResult,
    IndexJob,
    SceneJob,
    execute_algorithm_job,
)


class AlgorithmWorker(QThread):
    """在独立线程中执行一次通用桌面算法。"""

    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        job: IndexJob | SceneJob,
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)
        self._job = job

    @property
    def job(self) -> IndexJob | SceneJob:
        """本次计算使用的请求。"""
        return self._job

    def run(self) -> None:  # noqa: D401 - QThread 入口
        """在线程内执行预检后的处理并写结果。"""
        if self.isInterruptionRequested():
            return
        try:
            self.progress.emit("进行中：正在后台执行已登记算法…")
            result = execute_algorithm_job(self._job)
            if self.isInterruptionRequested():
                return
            if isinstance(result, AlgorithmRunResult) or hasattr(result, "output_path"):
                self.progress.emit("进行中：正在整理输出与运行记录…")
            self.completed.emit(result)
        except Exception as exc:  # noqa: BLE001 - 必须把失败稳定地送回界面
            if self.isInterruptionRequested():
                return
            message = str(exc).strip() or exc.__class__.__name__
            self.failed.emit(message)
