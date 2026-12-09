"""构造遥感行业智能体。"""

from __future__ import annotations

import functools
import inspect
import os
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic_ai import Agent, ToolFailed

from rs_agent.tools import TOOLS

INSTRUCTIONS = """\
你是遥感行业助手。凡是涉及栅格、影像、波段、指数或其它地理空间计算的请求，
必须调用已经注册的工具，不要凭记忆或想象给出栅格数值、统计量或输出文件。
工具按文件路径读写 GeoTIFF，不使用 scene_id，也不要假设本机有 GeoDa 或 geoda_index_cli。
计算 NDVI、NDWI、EVI、SAVI 时，若输入是整数影像，必须先确认辐射定标：
先调用 radiometric_calibration，或在指数工具中传入 calibration_confirmed=true 以及 scale 和 offset。
当前产品只保留 NDVI、NDWI、EVI、SAVI 四项指数算法；正射、配准、
大气校正、波段运算、镶嵌、分类等旧功能已经移除。不要声称可以运行它们，
也不要补造计算结果。如果工具报告错误，原样说明这一事实。
"""


def resolve_model(model: str | None = None) -> str | None:
    """模型标识只从参数或 MODEL 环境变量读取。"""
    if model is not None:
        chosen = model.strip()
        return chosen or None
    chosen = os.environ.get("MODEL", "").strip()
    return chosen or None


def model_available(model: str | None = None) -> bool:
    """判断是否配置了可用于对话的模型标识。

    没有 MODEL 环境变量且调用方未传入模型标识时返回 False，
    桌面层仍可打开影像和创建任务，只禁用对话入口。
    """
    return resolve_model(model) is not None


ToolFunction = TypeVar("ToolFunction", bound=Callable[..., Any])


def wrap_tool(tool: ToolFunction) -> ToolFunction:
    """包装工具函数，把执行期异常转成模型可见的工具失败结果。

    包装保留原函数名、文档字符串和签名，因此 pydantic_ai 仍按原名注册工具。
    原始工具函数不在此修改，直接调用时仍会抛出 ValueError 等异常。
    """
    signature = inspect.signature(tool)

    if inspect.iscoroutinefunction(tool):

        @functools.wraps(tool)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await tool(*args, **kwargs)
            except ToolFailed:
                raise
            except Exception as exc:
                raise ToolFailed(str(exc)) from exc

        async_wrapper.__signature__ = signature  # type: ignore[attr-defined]
        return async_wrapper  # type: ignore[return-value]

    @functools.wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return tool(*args, **kwargs)
        except ToolFailed:
            raise
        except Exception as exc:
            raise ToolFailed(str(exc)) from exc

    wrapper.__signature__ = signature  # type: ignore[attr-defined]
    return wrapper  # type: ignore[return-value]


# 注册给智能体的是包装后的函数；TOOLS 中原函数保持不变，仍供测试和脚本直接调用。
WRAPPED_TOOLS = tuple(wrap_tool(tool) for tool in TOOLS)


def create_agent(model: str | None = None) -> Agent:
    """构造智能体，并注册包装后的遥感工具。

    模型检查推迟到真正运行时，这样在没有接口密钥时仍可构造智能体、
    查看已注册工具。没有模型时本函数不会退出或崩溃，
    后续可通过 run_sync(..., model=...) 或 override 注入测试模型。
    """
    return Agent(
        resolve_model(model),
        name="rs-agent",
        instructions=INSTRUCTIONS,
        tools=WRAPPED_TOOLS,
        defer_model_check=True,
    )


def tool_names(agent: Agent) -> list[str]:
    """列出智能体上已注册的函数工具名，不发起模型请求。"""
    names: list[str] = []
    for toolset in agent.toolsets:
        registered = getattr(toolset, "tools", None)
        if isinstance(registered, dict):
            names.extend(str(name) for name in registered)
    return sorted(names)
