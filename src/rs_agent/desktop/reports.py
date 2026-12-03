"""``reporting`` 的兼容导入入口。

报告生成逻辑在 :mod:`rs_agent.desktop.reporting`；本模块只做稳定再导出，
不引入 Qt 或任何模型依赖。
"""

from __future__ import annotations

from rs_agent.desktop.reporting import (
    ReportResult,
    TaskReport,
    build_report_markdown,
    generate_report,
    generate_task_report,
    write_task_report,
)

__all__ = [
    "ReportResult",
    "TaskReport",
    "build_report_markdown",
    "generate_report",
    "generate_task_report",
    "write_task_report",
]
