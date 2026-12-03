"""在后台 QThread 中执行桌面 NDVI 主路径。

定标、网格对齐和整幅 NDVI 计算都可能耗时，必须离开 GUI 主线程。本模块只
封装 :func:`rs_agent.desktop.ndvi_workflow.execute_ndvi_job`，不借用
``AgentWorker``，也不把桌面计算塞进对话智能体。
"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from rs_agent.desktop.ndvi_workflow import NdviJob, NdviRunResult, execute_ndvi_job


class NdviComputeWorker(QThread):
    """在独立线程中执行一次 NDVI 桌面计算。"""

    progress = Signal(str)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, job: NdviJob, parent: object | None = None) -> None:
        super().__init__(parent)
        self._job = job

    @property
    def job(self) -> NdviJob:
        """本次计算使用的请求。"""
        return self._job

    def run(self) -> None:  # noqa: D401 - QThread 入口
        """在线程内执行定标、对齐与指数计算。"""
        if self.isInterruptionRequested():
            return
        try:
            self.progress.emit("进行中：正在检查文件、定标并对齐网格…")
            result: NdviRunResult = execute_ndvi_job(self._job)
            if self.isInterruptionRequested():
                return
            self.progress.emit("进行中：正在写出 NDVI 结果…")
            self.completed.emit(result)
        except Exception as exc:  # noqa: BLE001 - 必须把失败稳定地送回界面
            if self.isInterruptionRequested():
                return
            message = str(exc).strip() or exc.__class__.__name__
            self.failed.emit(message)
