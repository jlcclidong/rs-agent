"""桌面对话写文件工具的沙箱。

只有桌面对话路径（``run_chat_turn`` / ``create_chat_agent``）会把写文件工具
包进本模块。直接调用普通工具函数、单元测试和脚本不受影响，仍然可以把输出
写到调用方给出的任意临时路径。

当前对话白名单里会写盘的只有 ``radiometric_calibration``，输出参数固定为
``output_path``。对话里允许写出的文件必须落到当前任务的 ``results/``
目录，且不能与任一输入文件相同。校验发生在真正的 ``write_raster`` 之前，
用 ``Path.expanduser().resolve()`` 比较绝对路径，并额外检查硬链接等
同一 inode 的写法。
"""

from __future__ import annotations

import functools
import inspect
import os
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic_ai import ToolFailed

from rs_agent.agent import WRAPPED_TOOLS
from rs_agent.desktop.tasks import Task

# 对话白名单里会把文件写出的工具：工具名 -> 输入路径参数名。
# 指数工具写死 roles_confirmed=True，若暴露给模型就会绕开方案卡确认，必须排除；
# 正射、配准、大气校正等整景能力也不在对话白名单里。
# 当前实际会写盘的只有 radiometric_calibration；新增写工具时在这里登记输入
# 路径参数名，输出参数固定为 output_path。
WRITE_TOOL_INPUTS: dict[str, tuple[str, ...]] = {
    "radiometric_calibration": ("input_path",),
}

_INDEX_NAME_PATTERN = re.compile(r"(?i)(?<![A-Za-z0-9])(NDVI|NDWI|EVI|SAVI)(?![A-Za-z0-9])")
_INDEX_ACTION_PATTERN = re.compile(
    r"(算|计算|生成|做出|做|求|输出|导出|处理成|跑|看看|看一下|查看|想看)"
)
_INDEX_WORD_PATTERN = re.compile(r"指数")
_INDEX_WORD_ACTION_PATTERN = re.compile(
    r"(算|计算|生成|做出|做|求|输出|导出)"
    r"[^，。；;,.!?！？\n]{0,16}"
    r"(NDVI|NDWI|EVI|SAVI|归一化植被指数|归一化水体指数|植被指数|水体指数|指数)",
    re.IGNORECASE,
)
# 高分耕地提取是独立的分割任务，即使句中另有「指数」也不能按指数拦截。
_HRCFR_PATTERN = re.compile(
    r"(高分耕地提取|提取耕地|耕地提取|(?<![A-Za-z0-9])HRCFR(?![A-Za-z0-9]))",
    re.IGNORECASE,
)


class ChatWriteRejected(ValueError):
    """对话写工具的输出路径不满足沙箱约束。"""


def is_index_compute_request(text: str) -> bool:
    """判断用户是否明确要求计算指数（而不是只提到指数名词）。

    只拦截有计算动作的句子。例如「算 NDVI」「帮我计算一下 NDWI」「算指数」
    返回 True；「NDVI 是什么」「给我讲讲 NDVI」返回 False。
    「用波段运算把结果写回原文件」不含指数名词，也会返回 False，交给写工具
    沙箱按覆盖输入拒绝。
    """
    value = str(text or "")
    # 高分耕地提取走专用方案卡；同一句里即便出现指数名词也不能被当成指数。
    if _HRCFR_PATTERN.search(value):
        return False
    if _INDEX_NAME_PATTERN.search(value) and _INDEX_ACTION_PATTERN.search(value):
        return True
    if _INDEX_WORD_PATTERN.search(value) and _INDEX_WORD_ACTION_PATTERN.search(value):
        return True
    return False


def _resolved(path: str | Path) -> Path:
    """把路径展开 ``~`` 后解析成绝对路径，不要求目标已经存在。"""
    return Path(str(path)).expanduser().resolve()


def _same_file(first: Path, second: Path) -> bool:
    """检查两个已存在路径是否指向同一个 inode（硬链接、符号链接等）。"""
    try:
        return first.exists() and second.exists() and os.path.samefile(first, second)
    except OSError:
        return False


def validate_chat_write_path(
    task: Task,
    output_path: str | Path,
    input_paths: Iterable[str | Path] = (),
) -> Path:
    """校验对话写工具的输出路径。

    规则：

    * 输出不能与任一输入路径相同，包括 ``~``、相对路径和同一 inode 的写法；
    * 输出必须位于当前任务的 ``results/`` 目录内，不能写到任务外或 ``input/``。

    Returns:
        解析后的绝对输出路径。

    Raises:
        ChatWriteRejected: 输出路径不满足上述任一条规则。
    """
    text = str(output_path or "").strip()
    if not text:
        raise ChatWriteRejected("输出路径不能为空；请把结果写到当前任务的 results/ 目录。")

    destination = _resolved(text)
    for raw in input_paths:
        if raw is None or str(raw).strip() == "":
            continue
        source = _resolved(raw)
        if destination == source or _same_file(destination, source):
            raise ChatWriteRejected(
                f"禁止覆盖输入文件：{source}。请把结果写成当前任务 results/ 下的新文件。"
            )

    input_dir = _resolved(task.input_dir)
    try:
        destination.relative_to(input_dir)
    except ValueError:
        pass
    else:
        raise ChatWriteRejected(
            f"不能把输出写到当前任务的 input/ 目录（{input_dir}）：{destination}"
        )

    results_dir = _resolved(task.results_dir)
    try:
        destination.relative_to(results_dir)
    except ValueError as exc:
        raise ChatWriteRejected(
            f"输出必须位于当前任务的 results/ 目录（{results_dir}）内，"
            f"不能写到输入目录、源文件位置或任务目录以外：{destination}"
        ) from exc
    return destination


def _input_paths_from_bound(bound: inspect.BoundArguments, names: Sequence[str]) -> list[str]:
    """从已绑定参数里取出输入路径；列表参数按元素展开。"""
    paths: list[str] = []
    for name in names:
        value = bound.arguments.get(name)
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            paths.extend(str(item) for item in value if item is not None)
        elif str(value).strip():
            paths.append(str(value))
    return paths


def guard_chat_write_tool(tool: Callable[..., Any], task: Task) -> Callable[..., Any]:
    """把单个写文件工具包进当前任务的沙箱。

    包装保留原函数名、文档字符串和签名，因此智能体仍按原来的工具名注册。
    校验失败时抛 :class:`pydantic_ai.ToolFailed`，模型会看到中文失败原因，
    但底层 ``write_raster``、``dump_json`` 或模型保存不会被调用。
    """
    name = getattr(tool, "__name__", "")
    input_names = WRITE_TOOL_INPUTS.get(name)
    if input_names is None:
        raise ValueError(f"不是受沙箱管理的对话写工具：{name}")
    # 对话写工具的输出参数统一是 output_path；None 表示未提供，可跳过。
    output_names: tuple[str, ...] = ("output_path",)
    signature = inspect.signature(tool)

    @functools.wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            # 允许省略非路径参数；只要输出和输入能定位就可以先做沙箱校验。
            bound = signature.bind_partial(*args, **kwargs)
        except TypeError as exc:
            raise ToolFailed(f"无法校验写工具参数：{exc}") from exc
        input_paths = _input_paths_from_bound(bound, input_names)
        try:
            # 每个会写盘的输出参数都要单独校验。只有 None 表示“可选输出未提供”，
            # 可以跳过；空串和纯空白仍是显式给出的路径，必须交给
            # validate_chat_write_path 拒绝，不能悄悄落到进程 cwd。
            for output_name in output_names:
                output_value = bound.arguments.get(output_name)
                if output_value is None:
                    continue
                # 校验和写出必须使用同一个规范化路径：先 strip 掉首尾空白，
                # 再把 validate 返回的绝对路径写回绑定参数，最后用它调用工具。
                # 否则“  /abs/results/x.tif”会通过校验，却按原串写到进程 cwd 下。
                destination = validate_chat_write_path(
                    task, str(output_value).strip(), input_paths
                )
                bound.arguments[output_name] = str(destination)
        except ChatWriteRejected as exc:
            raise ToolFailed(str(exc)) from exc
        return tool(*bound.args, **bound.kwargs)

    wrapper.__signature__ = signature  # type: ignore[attr-defined]
    return wrapper


def sandbox_chat_tools(
    task: Task,
    tools: Iterable[Callable[..., Any]] | None = None,
) -> tuple[Callable[..., Any], ...]:
    """按当前任务包装对话工具集合。

    只包装 :data:`WRITE_TOOL_INPUTS` 中列出的写文件工具；只读工具原样返回。
    不传 ``tools`` 时使用全部已包装工具，但桌面对话应传入自己的白名单子集。
    输出参数名固定为 ``output_path``。
    """
    source_tools = tuple(WRAPPED_TOOLS if tools is None else tools)
    return tuple(
        guard_chat_write_tool(tool, task)
        if getattr(tool, "__name__", "") in WRITE_TOOL_INPUTS
        else tool
        for tool in source_tools
    )


__all__ = [
    "ChatWriteRejected",
    "WRITE_TOOL_INPUTS",
    "guard_chat_write_tool",
    "is_index_compute_request",
    "sandbox_chat_tools",
    "validate_chat_write_path",
]
