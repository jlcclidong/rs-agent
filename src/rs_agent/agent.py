"""构造遥感行业智能体。"""

from __future__ import annotations

import os

from pydantic_ai import Agent

from rs_agent.tools import TOOLS

INSTRUCTIONS = """\
你是遥感行业助手。凡是涉及栅格、影像、波段、指数或其它地理空间计算的请求，
必须调用已经注册的工具，不要凭记忆或想象给出栅格数值、统计量或输出文件。
工具按文件路径读写 GeoTIFF，不使用 scene_id，也不要假设本机有 GeoDa 或 geoda_index_cli。
计算 NDVI、NDWI、EVI、SAVI 时，若输入是整数影像，必须先确认辐射定标：
先调用 radiometric_calibration，或在指数工具中传入 calibration_confirmed=true 以及 scale 和 offset。
整景大气校正、RPC 正射和自动配准也必须调用已注册工具，不要假装黑边已经被裁掉。
如果工具报告尚未实现、暂未接入或抛出错误，原样说明这一事实，不要补造计算结果。
"""


def resolve_model(model: str | None = None) -> str | None:
    """模型标识只从参数或 MODEL 环境变量读取。"""
    if model is not None:
        chosen = model.strip()
        return chosen or None
    chosen = os.environ.get("MODEL", "").strip()
    return chosen or None


def create_agent(model: str | None = None) -> Agent:
    """构造智能体，并通过 `tools=[...]` 注册遥感工具。

    模型检查推迟到真正运行时，这样在没有接口密钥时仍可构造智能体、
    查看已注册工具。
    """
    return Agent(
        resolve_model(model),
        name="rs-agent",
        instructions=INSTRUCTIONS,
        tools=TOOLS,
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
