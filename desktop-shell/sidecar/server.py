#!/usr/bin/env python3
"""rs-agent 桌面壳的本地计算 sidecar。

sidecar 只监听回环地址，启动后立刻在 stdout 打印一行握手 JSON，随后才在
请求处理里惰性导入 rasterio / numpy / rs-agent，避免重依赖拖慢 Electron 的
启动超时：

    {"event": "listening", "host": "127.0.0.1", "port": 43127}

HTTP 接口（请求与响应都是 JSON）：

* ``GET  /health``         健康检查，``mode`` 为 ``index-service``。
* ``POST /scene/open``     检查一景或多波段角色路径的元数据与可用性。
* ``POST /index/compute``  薄封装 ``rs_agent.services.indices.IndexService``。
* ``POST /hrcfr/compute``  调用 ``rs_algorithms.hrcfr`` 的高分耕地提取推理，
  写出分类 GeoTIFF 与三色预览图。
* ``POST /preview``        从真实影像/计算结果生成快视图并另存新文件。
* ``POST /workspace/list`` 列出工作区中的任务（一层含 ``task.json`` 的目录）。
* ``POST /task/create``    用 ``rs_agent.desktop.tasks.create_task`` 落盘新任务。
* ``POST /task/create-in-folder`` 把用户选中的文件夹直接初始化为任务根：
  有 ``task.json`` 就打开；没有就在该文件夹补齐任务子目录并登记其中影像。
* ``POST /task/delete``   删除任务：用户自选文件夹（``write_in_place``）或
  工作区外目录只取消登记（移除 task.json / layers.json），不递归删除用户
  文件夹；应用工作区内的自有任务目录才连同目录一起删除。
* ``POST /task/import-folder`` 把任意文件夹导入为任务：有 ``task.json`` 就打开，
  没有就在应用工作区新建任务，并用 ``extra_roots`` 只登记源文件夹里的栅格路径。
* ``POST /workspace/open`` 打开已有任务，返回任务、对话和图层。
* ``POST /layer/list``     列出任务 ``input/`` / ``results/`` / ``reports/`` 中的真实文件。
* ``POST /layer/register`` 调 ``tasks.register_layer`` 登记一景已有文件，不复制源影像。
* ``POST /conversation/*`` 复用 ``rs_agent.desktop.conversations`` 做对话 CRUD。
* ``POST /agent/chat``      在 Python 侧经 OpenAI 兼容接口真发一轮对话并落盘历史。
* ``POST /config/model/get`` 读取显式 ``env_path`` 中的模型配置摘要（不含密钥）。
* ``POST /config/model/save`` 写入显式 ``env_path``；空密钥不覆盖旧密钥。

任务与对话的唯一约定在 Python 侧（``tasks.py`` / ``conversations.py``）；本模块
只负责 HTTP 适配和把同一任务目录上的 JSON 读改写串行化。默认工作区根与 Qt
桌面端对齐为 ``$XDG_DATA_HOME/rs-agent/rs-agent/workspace``，可用
``RS_AGENT_WORKSPACE_ROOT`` 覆盖到临时目录做测试。

模型配置接口只处理调用方显式传入的用户配置文件路径，不读取仓库根 ``.env``，
也不把密钥放进响应、日志或状态摘要。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import shutil
import struct
import sys
import threading
import time
import traceback
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping

SERVICE_NAME = "rs-agent-sidecar"
SERVICE_MODE = "index-service"
MAX_REQUEST_BYTES = 16 * 1024 * 1024
_EPSILON = 1e-12

_MODULES: dict[str, Any] = {}
_TASK_MODULES: dict[str, Any] = {}
_CONFIG_MODULES: dict[str, Any] = {}
_CHAT_MODULES: dict[str, Any] = {}
_HRCFR_MODULES: dict[str, Any] = {}
# tasks.py / conversations.py 本身没有锁；ThreadingHTTPServer 下在同一进程内
# 用一把全局写锁把任务 JSON 的读改写串行化，避免并发请求互相覆盖索引。
_TASK_LOCK = threading.Lock()
_TASK_ENDPOINTS = frozenset(
    {
        "/workspace/list",
        "/task/create",
        "/task/create-in-folder",
        "/task/delete",
        "/task/import-folder",
        "/workspace/open",
        "/conversation/create",
        "/conversation/list",
        "/conversation/get",
        "/conversation/append",
        "/conversation/cards",
        "/conversation/delete",
        "/layer/list",
        "/layer/register",
    }
)


class RequestError(ValueError):
    """请求无法处理时返回给客户端的可预期错误。"""

    def __init__(self, message: str, *, code: str = "invalid_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _lazy_modules() -> dict[str, Any]:
    """请求到达后才导入重依赖，保证 listening 握手不被导入拖慢。"""
    if not _MODULES:
        from rs_agent.desktop.preview import (  # noqa: PLC0415
            PreviewError,
            build_preview,
            write_preview_geotiff,
        )
        from rs_agent.io.raster import read_raster_header  # noqa: PLC0415
        from rs_agent.services.indices import (  # noqa: PLC0415
            BandInput,
            IndexService,
            NeedsInput,
            SceneMetadata,
        )

        _MODULES.update(
            {
                "PreviewError": PreviewError,
                "build_preview": build_preview,
                "write_preview_geotiff": write_preview_geotiff,
                "read_raster_header": read_raster_header,
                "BandInput": BandInput,
                "IndexService": IndexService,
                "NeedsInput": NeedsInput,
                "SceneMetadata": SceneMetadata,
            }
        )
    return _MODULES


def _task_modules() -> dict[str, Any]:
    """惰性导入任务/对话模块，避免工作区请求拉起 rasterio 等重依赖。"""
    if not _TASK_MODULES:
        from rs_agent.desktop import conversations as conversations_module  # noqa: PLC0415
        from rs_agent.desktop import tasks as tasks_module  # noqa: PLC0415

        _TASK_MODULES.update(
            {
                "tasks": tasks_module,
                "conversations": conversations_module,
                "create_task": tasks_module.create_task,
                "create_task_in_folder": tasks_module.create_task_in_folder,
                "open_task": tasks_module.open_task,
                "ensure_external_task_mirror": tasks_module.ensure_external_task_mirror,
                "find_external_task_mirror": tasks_module.find_external_task_mirror,
                "list_layers": tasks_module.list_layers,
                "register_layer": tasks_module.register_layer,
                "register_discovered_layers": tasks_module.register_discovered_layers,
                "create_conversation": conversations_module.create_conversation,
                "list_conversations": conversations_module.list_conversations,
                "load_conversation": conversations_module.load_conversation,
                "append_message": conversations_module.append_message,
                "set_conversation_cards": conversations_module.set_conversation_cards,
                "set_conversation_title": conversations_module.set_conversation_title,
                "conversation_title_is_auto": conversations_module.conversation_title_is_auto,
                "fallback_conversation_title": conversations_module.fallback_conversation_title,
                "delete_conversation": conversations_module.delete_conversation,
                "StaleCardWriteError": conversations_module.StaleCardWriteError,
                "conversations_dir": conversations_module.conversations_dir,
            }
        )
    return _TASK_MODULES


def _chat_modules() -> dict[str, Any]:
    """惰性导入无 Qt 的对话服务，避免 sidecar 启动时拉起模型依赖。"""
    if not _CHAT_MODULES:
        from rs_agent.desktop.chat_service import (  # noqa: PLC0415
            ChatNotConfigured,
            generate_conversation_title,
            run_chat_turn,
            safe_error_message,
        )

        _CHAT_MODULES.update(
            {
                "ChatNotConfigured": ChatNotConfigured,
                "generate_conversation_title": generate_conversation_title,
                "run_chat_turn": run_chat_turn,
                "safe_error_message": safe_error_message,
            }
        )
    return _CHAT_MODULES


def _hrcfr_modules() -> dict[str, Any]:
    """惰性导入高分耕地提取算法包，避免普通对话请求加载 torch。"""
    if not _HRCFR_MODULES:
        from rs_algorithms.hrcfr import extract_cropland  # noqa: PLC0415

        _HRCFR_MODULES.update({"extract_cropland": extract_cropland})
    return _HRCFR_MODULES


def default_workspace_root() -> Path:
    """与 Qt ``MainWindow.default_workspace_root()`` 对齐的默认工作区根。

    Qt 在 organizationName / applicationName 都是 ``rs-agent`` 时把 AppDataLocation
    放在 ``$XDG_DATA_HOME/rs-agent/rs-agent``，其下再建 ``workspace``。Electron
    不能用 ``app.getPath('userData')`` 当任务目录，所以这里独立计算同一个路径；
    测试可用 ``RS_AGENT_WORKSPACE_ROOT`` 覆盖。
    """
    override = str(os.environ.get("RS_AGENT_WORKSPACE_ROOT") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    xdg = str(os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg and Path(xdg).expanduser().is_absolute():
        base = Path(xdg).expanduser()
    else:
        base = Path.home() / ".local" / "share"
    return (base / "rs-agent" / "rs-agent" / "workspace").resolve()


def _workspace_root(payload: Mapping[str, Any]) -> Path:
    value = payload.get("workspace_root")
    if value is None or (isinstance(value, str) and not value.strip()):
        return default_workspace_root()
    return _resolve_path(value, field="workspace_root")


def _root_within(workspace_root: Path, candidate: Path) -> bool:
    """判断 candidate 是否位于 workspace_root 之内（不含根本身）。"""
    try:
        relative = candidate.expanduser().resolve().relative_to(
            workspace_root.expanduser().resolve()
        )
    except (OSError, ValueError):
        return False
    return relative != Path(".")


def _task_is_external(task_root: Path, workspace_root: Path) -> bool:
    """判断任务根是否在工作区之外。"""
    return not _root_within(workspace_root, task_root)


def _task_writes_in_place(task_root: Path) -> bool:
    """用户用「新建任务」选中的文件夹直接作为可写任务根。

    这类任务在 ``task.json`` 里带 ``write_in_place``，与旧的外部导入任务
    （需要工作区镜像）区分开；坏 task.json 一律按需要镜像处理。
    """
    try:
        task = _task_modules()["open_task"](task_root)
    except (OSError, ValueError):
        return False
    return bool(getattr(task, "write_in_place", False))


def _writable_task_root(task_root: Path, workspace_root: Path) -> Path:
    """返回实际可写任务根。

    工作区内任务和用户直选文件夹的任务直接写入；旧的外部导入任务仍然
    只通过已有工作区镜像写入，绝不回写源目录。
    """
    if not _task_is_external(task_root, workspace_root):
        return task_root
    if _task_writes_in_place(task_root):
        return task_root
    modules = _task_modules()
    mirror = modules["find_external_task_mirror"](workspace_root, task_root)
    if mirror is None:
        raise RequestError(
            "该任务在工作区外，尚未建立工作区镜像；请先打开或导入该任务，再登记图层或写入对话",
            code="external_task_not_mirrored",
            status=409,
        )
    return mirror.root


def _task_root(payload: Mapping[str, Any]) -> Path:
    value = payload.get("task_root")
    if not isinstance(value, str) or not value.strip():
        raise RequestError("task_root 必须是非空路径字符串")
    return Path(value).expanduser().resolve()


def _task_dir(payload: Mapping[str, Any]) -> Path:
    value = payload.get("task_dir") or payload.get("task_root")
    if not isinstance(value, str) or not value.strip():
        raise RequestError("task_dir 必须是非空路径字符串")
    return Path(value).expanduser().resolve()


def _task_summary(task: Any) -> dict[str, Any]:
    summary = task.to_dict()
    # 结果目录沿用 tasks.Task.results_dir（<task_root>/results），只补进 DTO，
    # 不改变 tasks.py 的磁盘约定。
    summary.setdefault("results_dir", str(task.results_dir))
    return summary


def _conversation_summary(conversation: Any) -> dict[str, Any]:
    return conversation.to_dict()


def _task_file_entry(path: Path, task_root: Path, kind: str) -> dict[str, Any]:
    """把任务子目录里的一个真实文件转成只读 DTO，不读取影像内容。"""
    try:
        stat = path.stat()
        relative = str(path.relative_to(task_root))
    except (OSError, ValueError):
        stat = None
        relative = path.name
    modules = _task_modules()
    suffix = path.suffix.lower()
    lower_name = path.name.lower()
    return {
        "path": str(path.resolve()),
        "name": path.name,
        "relative_path": relative,
        "kind": kind,
        "suffix": suffix,
        "is_raster": suffix in modules["tasks"].RASTER_EXTENSIONS,
        # 高分耕地提取的三色预览图：只放开文件名点击预览，不参与两景对比勾选。
        "is_preview_image": lower_name.endswith(("_result.jpg", "_result.jpeg")),
        "size": None if stat is None else stat.st_size,
    }


def _task_files_by_kind(task: Any) -> dict[str, list[dict[str, Any]]]:
    """列出任务根这一层的影像与 input/results/reports 里的真实文件。

    根这一层只收影像文件（按输入影像展示），不会把 ``task.json``、
    ``layers.json`` 或 ``previews/`` 子目录当成可开算文件；也不扫描工作区
    其它任务或预览缓存。
    """
    modules = _task_modules()
    result: dict[str, list[dict[str, Any]]] = {"input": [], "results": [], "reports": []}
    try:
        root_candidates = sorted(task.root.iterdir())
    except OSError:
        root_candidates = []
    for path in root_candidates:
        if (
            path.is_file()
            and not path.name.startswith(".")
            and path.suffix.lower() in modules["tasks"].RASTER_EXTENSIONS
        ):
            result["input"].append(_task_file_entry(path, task.root, "input"))
    directories = (
        ("input", task.input_dir),
        ("results", task.results_dir),
        ("reports", task.reports_dir),
    )
    for kind, directory in directories:
        if not directory.is_dir():
            continue
        try:
            candidates = sorted(directory.rglob("*"))
        except OSError:
            continue
        for path in candidates:
            if path.is_file() and not path.name.startswith("."):
                result[kind].append(_task_file_entry(path, task.root, kind))
    return result


def _layer_summaries(task: Any) -> list[dict[str, Any]]:
    return [item.to_dict() for item in _task_modules()["list_layers"](task)]


def _optional_text(value: Any, *, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RequestError(f"{field} 必须是字符串")
    return value


def _run_task_operation(operation: Any) -> dict[str, Any]:
    """执行任务操作，把文件冲突/格式错误转成可读的 HTTP 错误。"""
    try:
        return operation()
    except RequestError:
        raise
    except FileExistsError as exc:
        raise RequestError(str(exc), code="already_exists", status=409) from exc
    except (ValueError, OSError) as exc:
        stale_error = _TASK_MODULES.get("StaleCardWriteError")
        if stale_error is not None and isinstance(exc, stale_error):
            # 代数过期是并发写的正常结果，交给 /conversation/cards 返回 stale DTO。
            raise
        raise RequestError(str(exc), code="task_error") from exc


def _list_workspace(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    warnings: list[dict[str, str]] = []
    tasks: list[dict[str, Any]] = []

    def scan() -> None:
        if not workspace_root.is_dir():
            return
        try:
            candidates = sorted(workspace_root.iterdir(), key=lambda item: item.name)
        except OSError as exc:
            raise RequestError(
                f"无法读取工作区：{workspace_root}（{exc}）",
                code="workspace_unreadable",
            ) from exc
        for child in candidates:
            if not child.is_dir() or child.name.startswith("."):
                continue
            if not (child / modules["tasks"].TASK_METADATA_FILE).is_file():
                continue
            try:
                task = modules["open_task"](child)
            except (ValueError, OSError) as exc:
                warnings.append({"path": str(child), "message": str(exc)})
                continue
            tasks.append(_task_summary(task))

    with _TASK_LOCK:
        _run_task_operation(scan)
    tasks.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("name") or "")), reverse=True)
    return {
        "ok": True,
        "workspace_root": str(workspace_root),
        "tasks": tasks,
        "warnings": warnings,
    }


def _create_task(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip():
        raise RequestError("任务名称不能为空")
    task_id = _optional_text(payload.get("task_id"), field="task_id")

    def create() -> Any:
        return modules["create_task"](workspace_root, name, task_id=task_id)

    with _TASK_LOCK:
        task = _run_task_operation(create)
    return {
        "ok": True,
        "workspace_root": str(workspace_root),
        "task": _task_summary(task),
        "conversations": [],
    }


def _create_task_in_folder(payload: Mapping[str, Any]) -> dict[str, Any]:
    """把用户选中的文件夹直接作为任务目录打开或初始化。

    与 ``/task/import-folder`` 不同：这里不建工作区镜像，也不把任务放回应用
    工作区。文件夹已有 ``task.json`` 时直接打开；没有时在原文件夹补齐任务
    子目录，并扫描文件夹根、``input/``、``results/`` 中已有影像登记进
    ``layers.json``，原件保持原位。
    """
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    raw_folder = (
        payload.get("folder")
        or payload.get("source_dir")
        or payload.get("task_dir")
    )
    folder = _resolve_path(raw_folder, field="folder")
    if not folder.is_dir():
        raise RequestError(
            f"选择的路径不是文件夹：{folder}",
            code="invalid_folder",
        )
    requested_name = _optional_text(payload.get("name"), field="name")

    def create_or_open() -> dict[str, Any]:
        metadata_path = folder / modules["tasks"].TASK_METADATA_FILE
        if metadata_path.is_file():
            task = modules["open_task"](folder)
            result = _task_open_payload(task, ensure_dirs=True, read_only=False)
            result.update(
                {
                    "created": False,
                    "imported": False,
                    "opened": True,
                    "in_place": True,
                }
            )
            return result
        chosen_name = (requested_name or folder.name or "未命名任务").strip() or "未命名任务"
        task = modules["create_task_in_folder"](folder, chosen_name)
        result = _task_open_payload(
            task,
            extra_roots=[folder],
            ensure_dirs=False,
        )
        result.update(
            {
                "created": True,
                "imported": False,
                "opened": False,
                "in_place": True,
            }
        )
        return result

    with _TASK_LOCK:
        result = _run_task_operation(create_or_open)
    return {
        "ok": True,
        "folder": str(folder),
        "workspace_root": str(workspace_root),
        **result,
    }


def _delete_task(payload: Mapping[str, Any]) -> dict[str, Any]:
    """删除任务；绝不把用户自选文件夹或工作区外目录递归删掉。

    - ``write_in_place`` 任务只取消登记：移除应用写入的 ``task.json`` 与
      ``layers.json``，保留文件夹里的原始影像、结果和对话；
    - 工作区内应用自建的任务目录才连同目录删除；
    - 工作区外且不是 ``write_in_place`` 的旧外部任务同样只做取消登记，
      防止把用户目录当成任务缓存递归删除。
    """
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _task_root(payload)
    resolved_workspace = workspace_root.expanduser().resolve()
    resolved_task = task_root.expanduser().resolve()
    if resolved_task == resolved_workspace:
        raise RequestError(
            "不能把应用工作区根当作任务删除",
            code="invalid_task_root",
            status=400,
        )
    within_workspace = _root_within(resolved_workspace, resolved_task)
    write_in_place = _task_writes_in_place(resolved_task)
    remove_directory = within_workspace and not write_in_place

    if not resolved_task.exists():
        return {
            "ok": True,
            "mode": "missing",
            "task_root": str(resolved_task),
            "workspace_root": str(resolved_workspace),
            "write_in_place": write_in_place,
            "within_workspace": within_workspace,
            "removed_files": [],
            "deleted_directory": False,
        }
    if not resolved_task.is_dir():
        raise RequestError(
            f"任务路径不是文件夹：{resolved_task}",
            code="invalid_task_root",
            status=400,
        )

    if remove_directory:
        # 只有工作区内、带 task.json 的自有任务才允许递归删除。
        metadata_path = resolved_task / modules["tasks"].TASK_METADATA_FILE
        if not metadata_path.is_file():
            raise RequestError(
                "任务目录缺少 task.json，拒绝递归删除",
                code="task_metadata_missing",
                status=409,
            )
        with _TASK_LOCK:
            _run_task_operation(lambda: shutil.rmtree(resolved_task))
        return {
            "ok": True,
            "mode": "delete",
            "task_root": str(resolved_task),
            "workspace_root": str(resolved_workspace),
            "write_in_place": False,
            "within_workspace": True,
            "removed_files": [],
            "deleted_directory": True,
        }

    removed: list[str] = []
    with _TASK_LOCK:
        for name in (
            modules["tasks"].TASK_METADATA_FILE,
            modules["tasks"].LAYER_REGISTRY_FILE,
        ):
            path = resolved_task / name
            if path.is_file() or path.is_symlink():
                path.unlink()
                removed.append(str(path))
    return {
        "ok": True,
        "mode": "unregister",
        "task_root": str(resolved_task),
        "workspace_root": str(resolved_workspace),
        "write_in_place": write_in_place,
        "within_workspace": within_workspace,
        "removed_files": removed,
        "deleted_directory": False,
    }


def _task_open_payload(
    task: Any,
    *,
    extra_roots: list[Path] | None = None,
    ensure_dirs: bool = True,
    read_only: bool = False,
) -> dict[str, Any]:
    """组装打开任务后的统一 DTO：对话、图层与三类目录真实文件。

    ``extra_roots`` 只用于「任意文件夹导入为任务」时登记源文件夹里的栅格；
    始终只写任务自己的 layers.json，不往源文件夹写任何东西。

    ``read_only`` 保留给只需要查看任务、不补子目录的调用场景。工作区外的任务
    打开时不会再用它：sidecar 总是先建立工作区镜像，再把镜像根返回给调用方。
    """
    modules = _task_modules()
    warnings: list[dict[str, str]] = []
    if ensure_dirs and not read_only:
        # 旧任务可能缺子目录；按需补齐，读不了的图层/对话只记警告，不拖垮整任务。
        for directory in modules["tasks"].TASK_SUBDIRECTORIES:
            try:
                (task.root / directory).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                warnings.append({"path": str(task.root / directory), "message": str(exc)})
    try:
        conversations = [
            item.to_dict() for item in modules["list_conversations"](task)
        ]
    except (ValueError, OSError) as exc:
        conversations = []
        warnings.append(
            {"path": str(task.root / modules["conversations"].CONVERSATIONS_DIRECTORY), "message": str(exc)}
        )
    if not read_only:
        try:
            # 只扫任务自身的 input/results，加上调用方明确给出的源文件夹；
            # 绝不把工作区根当作 extra_roots，也不扫描 userData/previews 里的预览缓存。
            modules["register_discovered_layers"](task, extra_roots=extra_roots)
        except (ValueError, OSError) as exc:
            warnings.append({"path": str(task.layer_registry_path), "message": str(exc)})
    try:
        layers = _layer_summaries(task)
    except (ValueError, OSError) as exc:
        layers = []
        warnings.append({"path": str(task.layer_registry_path), "message": str(exc)})
    return {
        "task": _task_summary(task),
        "conversations": conversations,
        "layers": layers,
        "files_by_kind": _task_files_by_kind(task),
        "warnings": warnings,
    }


def _open_workspace_task(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _task_dir(payload)
    external = _task_is_external(task_root, workspace_root)
    in_place = external and _task_writes_in_place(task_root)

    def open_task() -> dict[str, Any]:
        if external and not in_place:
            # 旧的外部导入任务先建/复用镜像；响应和后续写盘都只指向镜像。
            # 首次建镜像时会把源任务栅格登记到镜像 layers.json，源目录只读。
            task = modules["ensure_external_task_mirror"](workspace_root, task_root)
            return _task_open_payload(task, ensure_dirs=True, read_only=False)
        task = modules["open_task"](task_root)
        return _task_open_payload(task, ensure_dirs=True, read_only=False)

    with _TASK_LOCK:
        result = _run_task_operation(open_task)
    response = {"ok": True, "external": external, "in_place": in_place, **result}
    if external and not in_place:
        # 告诉调用方来源仍在工作区外；可写 task_root 已经是上面的镜像。
        response["external_source_root"] = result["task"].get("external_source_root") or str(task_root)
    return response


def _import_folder_task(payload: Mapping[str, Any]) -> dict[str, Any]:
    """打开用户选中的已有任务文件夹；普通文件夹不再导入为任务。

    - 文件夹根已有 ``task.json``：工作区内直接打开；工作区外先建/复用
      工作区镜像再打开镜像，源目录始终只读，也不改写源 task.json；
    - 没有 ``task.json``：明确报错，不在应用工作区新建导入任务，也不建镜像。
      源文件夹不写 task.json、不建子目录、不复制原件。
    """
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    raw_source = (
        payload.get("source_dir")
        or payload.get("folder")
        or payload.get("import_dir")
    )
    source_dir = _resolve_path(raw_source, field="source_dir")
    if not source_dir.is_dir():
        raise RequestError(
            f"选择的路径不是文件夹：{source_dir}",
            code="invalid_source",
        )

    def open_existing() -> dict[str, Any]:
        metadata_path = source_dir / modules["tasks"].TASK_METADATA_FILE
        if not metadata_path.is_file():
            raise RequestError(
                f"选择的文件夹不是任务（缺少 {modules['tasks'].TASK_METADATA_FILE}）：{source_dir}",
                code="not_a_task",
                status=400,
            )
        external = _task_is_external(source_dir, workspace_root)
        in_place = external and _task_writes_in_place(source_dir)
        if external and not in_place:
            # 旧的外部任务继续走工作区镜像，不再只读打开源根。
            task = modules["ensure_external_task_mirror"](workspace_root, source_dir)
            result = _task_open_payload(task, ensure_dirs=True, read_only=False)
        else:
            task = modules["open_task"](source_dir)
            result = _task_open_payload(task, ensure_dirs=True, read_only=False)
        result.update(
            {
                "imported": False,
                "opened": True,
                "external": external,
                "in_place": in_place,
            }
        )
        if external and not in_place:
            result["external_source_root"] = (
                result["task"].get("external_source_root") or str(source_dir)
            )
        return result

    with _TASK_LOCK:
        result = _run_task_operation(open_existing)
    return {
        "ok": True,
        "source_dir": str(source_dir),
        "workspace_root": str(workspace_root),
        **result,
    }


def _create_conversation(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    title = _optional_text(payload.get("title"), field="title")
    conversation_id = _optional_text(
        payload.get("conversation_id"), field="conversation_id"
    )

    def create() -> Any:
        task = modules["open_task"](task_root)
        return task, modules["create_conversation"](
            task,
            title=title,
            conversation_id=conversation_id,
        )

    with _TASK_LOCK:
        task, conversation = _run_task_operation(create)
    return {
        "ok": True,
        "task": _task_summary(task),
        "conversation": _conversation_summary(conversation),
    }


def _list_conversations(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    task_root = _task_root(payload)

    def load() -> tuple[Any, list[dict[str, Any]]]:
        task = modules["open_task"](task_root)
        # 列举历史保持只读；缺失的 conversations/ 不在这一步补建。
        return task, [item.to_dict() for item in modules["list_conversations"](task)]

    with _TASK_LOCK:
        task, conversations = _run_task_operation(load)
    return {"ok": True, "task": _task_summary(task), "conversations": conversations}


def _get_conversation(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _task_modules()
    task_root = _task_root(payload)
    conversation_id = payload.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise RequestError("conversation_id 必须是非空字符串")

    def load() -> tuple[Any, Any]:
        task = modules["open_task"](task_root)
        return task, modules["load_conversation"](task, conversation_id)

    with _TASK_LOCK:
        task, conversation = _run_task_operation(load)
    return {
        "ok": True,
        "task": _task_summary(task),
        "conversation": conversation.to_dict(),
    }


def _append_conversation_message(payload: Mapping[str, Any]) -> dict[str, Any]:
    """向指定对话追加一条可见文本消息，并返回刷新后的完整对话。"""
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    conversation_id = payload.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise RequestError("conversation_id 必须是非空字符串")
    role = payload.get("role")
    if role not in {"user", "assistant"}:
        raise RequestError("role 必须是 user 或 assistant")
    content = payload.get("content")
    if not isinstance(content, str) or not content.strip():
        raise RequestError("content 必须是非空文本")

    def append() -> tuple[Any, Any, bool]:
        task = modules["open_task"](task_root)
        existing = modules["load_conversation"](task, conversation_id)
        should_title = (
            role == "user"
            and modules["conversation_title_is_auto"](existing.title)
            and not any(message.role == "user" for message in existing.messages)
        )
        # 第一句用户话会由 append_message 先写首句截短标题；这里再尝试模型标题。
        conversation = modules["append_message"](task, conversation_id, role, content)
        return task, conversation, should_title

    with _TASK_LOCK:
        task, conversation, should_title = _run_task_operation(append)
    if should_title:
        try:
            chat = _chat_modules()
            generated = chat["generate_conversation_title"](content)
        except Exception:  # noqa: BLE001 - 标题失败静默退回截短标题
            generated = None
        if generated:
            def retitle() -> Any:
                return modules["set_conversation_title"](
                    task, conversation_id, generated
                )

            try:
                with _TASK_LOCK:
                    conversation = _run_task_operation(retitle)
            except Exception:  # noqa: BLE001 - 标题不能打断历史写入
                pass
    return {
        "ok": True,
        "task": _task_summary(task),
        "conversation": conversation.to_dict(),
    }


def _set_conversation_cards(payload: Mapping[str, Any]) -> dict[str, Any]:
    """整体替换方案卡 / 结果卡快照，不改写纯文本消息。

    ``write_generation`` 由渲染进程随每次直接落盘单调递增。这里把序号交给
    ``conversations.set_conversation_cards`` 做进程内硬门禁：旧 IPC 即使更晚
    拿到写锁，只要代数不大于已接受的最大值，就返回 stale 且不改盘。
    """
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    conversation_id = payload.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise RequestError("conversation_id 必须是非空字符串")
    cards = payload.get("cards")
    if cards is None:
        cards = []
    if not isinstance(cards, list):
        raise RequestError("cards 必须是列表")
    write_generation = payload.get("write_generation")
    if write_generation is not None and (
        not isinstance(write_generation, int) or isinstance(write_generation, bool)
    ):
        raise RequestError("write_generation 必须是整数")

    def replace() -> tuple[Any, Any]:
        task = modules["open_task"](task_root)
        return task, modules["set_conversation_cards"](
            task,
            conversation_id,
            cards,
            write_generation=write_generation,
        )

    try:
        with _TASK_LOCK:
            task, conversation = _run_task_operation(replace)
    except modules["StaleCardWriteError"]:
        # 旧写不盖新：返回可识别的 stale，渲染侧静默作废即可。
        return {
            "ok": False,
            "stale": True,
            "message": "卡片写盘已过期（有更新的写）",
        }
    return {
        "ok": True,
        "task": _task_summary(task),
        "conversation": conversation.to_dict(),
    }


def _delete_conversation(payload: Mapping[str, Any]) -> dict[str, Any]:
    """删除指定对话并同步 index.json，返回剩余会话列表。"""
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    conversation_id = payload.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise RequestError("conversation_id 必须是非空字符串")

    def remove() -> tuple[Any, list[dict[str, Any]]]:
        task = modules["open_task"](task_root)
        remaining = modules["delete_conversation"](task, conversation_id)
        return task, [item.to_dict() for item in remaining]

    with _TASK_LOCK:
        task, conversations = _run_task_operation(remove)
    return {
        "ok": True,
        "task": _task_summary(task),
        "conversation_id": conversation_id,
        "conversations": conversations,
    }


def _agent_chat(payload: Mapping[str, Any]) -> dict[str, Any]:
    """真发一轮模型请求，并让 Python 侧把用户消息和助手回复写入历史。

    模型调用不占用任务写锁；只有追加消息时借用 sidecar 的全局锁。
    任何异常都转换成不含密钥的中文说明，traceback 不进入响应。
    """
    modules = _task_modules()
    chat = _chat_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    conversation_id = payload.get("conversation_id")
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise RequestError("conversation_id 必须是非空字符串")
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip():
        raise RequestError("message 必须是非空文本")
    raw_paths = payload.get("selected_paths", [])
    if raw_paths is None:
        raw_paths = []
    if not isinstance(raw_paths, list) or not all(
        isinstance(item, str) for item in raw_paths
    ):
        raise RequestError("selected_paths 必须是路径字符串数组")

    task = _run_task_operation(lambda: modules["open_task"](task_root))
    try:
        result = chat["run_chat_turn"](
            task,
            conversation_id,
            message,
            selected_paths=raw_paths,
            write_lock=_TASK_LOCK,
        )
    except chat["ChatNotConfigured"] as exc:
        raise RequestError(
            chat["safe_error_message"](exc),
            code="model_not_configured",
        ) from exc
    except (ValueError, OSError) as exc:
        raise RequestError(
            chat["safe_error_message"](exc),
            code="chat_input_error",
        ) from exc
    except Exception as exc:  # noqa: BLE001 - 模型/网络错误必须安全回传
        raise RequestError(
            chat["safe_error_message"](exc),
            code="chat_failed",
            status=502,
        ) from exc
    return {"ok": True, **result}


def _list_task_layers(payload: Mapping[str, Any]) -> dict[str, Any]:
    """刷新任务：扫任务根这一层、input、results、reports，并清理失效登记。

    工作区内任务与 ``write_in_place`` 的原地任务都允许更新自己的
    ``layers.json``：补登记新拷入的影像，并移除磁盘上已不存在的登记项。
    旧的外部导入任务仍走工作区镜像，源目录只读，绝不在源目录写 ``layers.json``。
    范围始终限于任务目录，不接收 extra_roots，也不扫描 ``previews/``。
    """
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _task_root(payload)
    external = _task_is_external(task_root, workspace_root)
    writable = (not external) or _task_writes_in_place(task_root)
    warnings: list[dict[str, str]] = []

    with _TASK_LOCK:
        task = _run_task_operation(lambda: modules["open_task"](task_root))
        if writable:
            try:
                modules["register_discovered_layers"](task, prune_missing=True)
            except (ValueError, OSError) as exc:
                warnings.append({"path": str(task.layer_registry_path), "message": str(exc)})
        try:
            layers = _layer_summaries(task)
        except (ValueError, OSError) as exc:
            layers = []
            warnings.append({"path": str(task.layer_registry_path), "message": str(exc)})
    return {
        "ok": True,
        "task": _task_summary(task),
        "layers": layers,
        "files_by_kind": _task_files_by_kind(task),
        "warnings": warnings,
    }


def _register_task_layer(payload: Mapping[str, Any]) -> dict[str, Any]:
    """登记一景已有文件；路径已被登记时直接返回原图层，不重复追加。"""
    modules = _task_modules()
    workspace_root = _workspace_root(payload)
    task_root = _writable_task_root(_task_root(payload), workspace_root)
    source = _resolve_path(payload.get("path"), field="path")
    display_name = _optional_text(payload.get("display_name"), field="display_name")
    role = _optional_text(payload.get("role"), field="role") or modules["tasks"].DEFAULT_LAYER_ROLE

    def register() -> tuple[Any, Any, bool]:
        task = modules["open_task"](task_root)
        if not source.is_file():
            raise ValueError(f"要登记的图层不是可读文件：{source}")
        for existing in modules["list_layers"](task):
            if Path(existing.path).expanduser().resolve() == source:
                return task, existing, False
        layer = modules["register_layer"](
            task,
            source,
            display_name=display_name,
            role=role,
        )
        return task, layer, True

    with _TASK_LOCK:
        task, layer, created = _run_task_operation(register)
    return {
        "ok": True,
        "task": _task_summary(task),
        "layer": layer.to_dict(),
        "created": created,
        "layers": _layer_summaries(task),
    }


def _model_config_modules() -> dict[str, Any]:
    """惰性导入无 Qt 的模型配置模块，保持 sidecar 握手轻量。"""
    if not _CONFIG_MODULES:
        from rs_agent.desktop.model_settings import (  # noqa: PLC0415
            load_model_config,
            safe_config_error_message,
            save_model_config,
        )

        _CONFIG_MODULES.update(
            {
                "load_model_config": load_model_config,
                "save_model_config": save_model_config,
                "safe_config_error_message": safe_config_error_message,
            }
        )
    return _CONFIG_MODULES


def _model_env_path(payload: Mapping[str, Any]) -> Path:
    """模型配置必须由主进程显式给出用户目录路径，sidecar 不猜仓库位置。"""
    value = payload.get("env_path")
    if not isinstance(value, str) or not value.strip():
        raise RequestError("env_path 必须是非空路径字符串")
    return Path(value).expanduser().resolve()


def _optional_string(payload: Mapping[str, Any], field: str) -> str:
    value = payload.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RequestError(f"{field} 必须是字符串")
    return value


def _string_alias(payload: Mapping[str, Any], *fields: str) -> str:
    """接受主进程的 snake_case，也兼容测试直接传 camelCase。"""
    for field in fields:
        if field in payload:
            return _optional_string(payload, field)
    return ""


def _get_model_config(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _model_config_modules()
    target = _model_env_path(payload)
    config = modules["load_model_config"](env_path=target, environ=os.environ)
    return {
        "ok": True,
        "env_path": str(target),
        "config": config.as_dialog_payload(),
    }


def _save_model_config(payload: Mapping[str, Any]) -> dict[str, Any]:
    modules = _model_config_modules()
    target = _model_env_path(payload)
    use_proxy = payload.get("use_system_proxy", payload.get("useSystemProxy"))
    if not isinstance(use_proxy, bool):
        raise RequestError("use_system_proxy 必须是布尔值")
    try:
        config = modules["save_model_config"](
            model=_optional_string(payload, "model"),
            base_url=_string_alias(payload, "base_url", "baseUrl"),
            api_key=_string_alias(payload, "api_key", "apiKey"),
            use_system_proxy=use_proxy,
            env_path=target,
            environ=os.environ,
        )
    except (OSError, ValueError) as exc:
        # 文案只含路径/配置问题，不包含用户输入的密钥。
        raise RequestError(
            modules["safe_config_error_message"](exc, os.environ),
            code="config_save_failed",
        ) from exc

    # 开关只对进程里真实存在的代理变量生效；没有变量时如实提示，
    # 不把“已保存开关”说成代理已经启用。
    from rs_agent.desktop.env import detect_proxy_environment  # noqa: PLC0415

    proxy_active = bool(detect_proxy_environment(os.environ))
    response = {
        "ok": True,
        "env_path": str(target),
        "config": config.as_dialog_payload(),
        "proxy_active": bool(use_proxy and proxy_active),
    }
    if use_proxy and not proxy_active:
        response["warning"] = (
            "当前环境未检测到可用的系统代理变量；已保存开关，"
            "但对话请求不会使用虚假代理。请关闭开关或改用接口可达的网络。"
        )
    return response


def _task_endpoint(pathname: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    if pathname == "/workspace/list":
        return _list_workspace(payload)
    if pathname == "/task/create":
        return _create_task(payload)
    if pathname == "/task/create-in-folder":
        return _create_task_in_folder(payload)
    if pathname == "/task/delete":
        return _delete_task(payload)
    if pathname == "/task/import-folder":
        return _import_folder_task(payload)
    if pathname == "/workspace/open":
        return _open_workspace_task(payload)
    if pathname == "/conversation/create":
        return _create_conversation(payload)
    if pathname == "/conversation/list":
        return _list_conversations(payload)
    if pathname == "/conversation/get":
        return _get_conversation(payload)
    if pathname == "/conversation/append":
        return _append_conversation_message(payload)
    if pathname == "/conversation/cards":
        return _set_conversation_cards(payload)
    if pathname == "/conversation/delete":
        return _delete_conversation(payload)
    if pathname == "/layer/list":
        return _list_task_layers(payload)
    if pathname == "/layer/register":
        return _register_task_layer(payload)
    raise RequestError(f"未知任务接口：{pathname}", code="not_found", status=404)


def _json_ready(value: Any) -> Any:
    """把 Path、numpy 标量与非有限浮点转成标准 JSON 可接受的值。"""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_ready(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    # numpy 标量通常有 item()，但这里不主动导入 numpy。
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_ready(item())
        except (TypeError, ValueError):
            pass
    return str(value)


def _resolve_path(value: Any, *, field: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise RequestError(f"{field} 必须是非空路径字符串")
    return Path(value).expanduser().resolve()


def _optional_path(value: Any, *, field: str) -> Path | None:
    if value is None:
        return None
    return _resolve_path(value, field=field)


def _resolve_path_hint(value: Any, *, field: str) -> str | None:
    path = _optional_path(value, field=field)
    return None if path is None else str(path)


def _int_value(value: Any, *, field: str, minimum: int | None = None) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise RequestError(f"{field} 必须是整数") from exc
    if minimum is not None and result < minimum:
        raise RequestError(f"{field} 必须大于等于 {minimum}")
    return result


def _float_value(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise RequestError(f"{field} 必须是数字") from exc
    if not math.isfinite(result):
        raise RequestError(f"{field} 必须是有限数")
    return result


def _scale_offset(raw_scale: float, raw_offset: float) -> tuple[float | None, float | None, bool]:
    """沿用 RasterHeader 的约定：1.0/0.0 表示文件没有写 scale/offset。"""
    present = not (
        math.isclose(float(raw_scale), 1.0, rel_tol=0, abs_tol=_EPSILON)
        and math.isclose(float(raw_offset), 0.0, rel_tol=0, abs_tol=_EPSILON)
    )
    return (float(raw_scale) if present else None, float(raw_offset) if present else None, present)


def _inspect_file(path: Path) -> dict[str, Any]:
    modules = _lazy_modules()
    try:
        header = modules["read_raster_header"](str(path))
    except (OSError, ValueError) as exc:
        raise RequestError(
            f"无法读取栅格：{path}（{exc}）",
            code="raster_unreadable",
        ) from exc

    from rasterio.transform import array_bounds  # noqa: PLC0415

    left, bottom, right, top = array_bounds(header.height, header.width, header.transform)
    dtypes = list(header.dtypes)
    dtype = dtypes[0] if dtypes and len(set(dtypes)) == 1 else "mixed"
    scale_offset_pairs = [
        _scale_offset(header.band_scales[index], header.band_offsets[index])
        for index in range(header.count)
    ]
    bands: list[dict[str, Any]] = []
    for index in range(header.count):
        scale, offset, present = scale_offset_pairs[index]
        bands.append(
            {
                "band": index + 1,
                "dtype": header.dtypes[index],
                "nodata": header.band_nodata[index],
                "description": header.band_descriptions[index],
                "scale": scale,
                "offset": offset,
                "scale_offset_present": present,
                "tags": dict(header.band_tags[index]),
            }
        )

    metadata = {
        "path": str(path),
        "width": header.width,
        "height": header.height,
        "band_count": header.count,
        "dtype": dtype,
        "band_dtypes": dtypes,
        "crs": None if header.crs is None else header.crs.to_string(),
        "crs_epsg": None if header.crs is None else header.crs.to_epsg(),
        "crs_wkt": None if header.crs is None else header.crs.to_wkt(),
        "transform": list(header.transform)[:6],
        "resolution": [abs(float(header.transform.a)), abs(float(header.transform.e))],
        "bounds": [float(left), float(bottom), float(right), float(top)],
        "nodata": header.nodata,
        "band_nodata": list(header.band_nodata),
        "band_descriptions": list(header.band_descriptions),
        "band_scales": [item[0] for item in scale_offset_pairs],
        "band_offsets": [item[1] for item in scale_offset_pairs],
        "band_scale_offset_present": [item[2] for item in scale_offset_pairs],
        "tags": dict(header.tags),
        "band_tags": [dict(item) for item in header.band_tags],
    }
    return {"path": str(path), "metadata": metadata, "bands": bands}


def _parse_band_specs(value: Any) -> list[dict[str, Any]]:
    if value is None:
        raise RequestError("bands 必须是对象或数组")
    if isinstance(value, Mapping):
        items = list(value.items())
    elif isinstance(value, list):
        items = []
        for index, item in enumerate(value):
            if not isinstance(item, Mapping) or "role" not in item:
                raise RequestError(f"bands[{index}] 必须是带 role 的对象")
            item = dict(item)
            role = item.pop("role")
            items.append((role, item))
    else:
        raise RequestError("bands 必须是对象或数组")

    allowed = {
        "path",
        "band",
        "scale",
        "offset",
        "product",
        "metadata_path",
        "metadata_band",
    }
    specs: list[dict[str, Any]] = []
    for raw_role, raw_value in items:
        role = str(raw_role).strip().lower()
        if not role:
            raise RequestError("波段角色不能为空")
        if isinstance(raw_value, str):
            raw_value = {"path": raw_value}
        if not isinstance(raw_value, Mapping):
            raise RequestError(f"波段 {role} 必须是路径字符串或对象")
        unknown = set(raw_value) - allowed
        if unknown:
            raise RequestError(f"波段 {role} 含有未知字段：{', '.join(sorted(unknown))}")
        path = _resolve_path(raw_value.get("path"), field=f"bands.{role}.path")
        band = _int_value(raw_value.get("band", 1), field=f"bands.{role}.band", minimum=1)
        scale = None
        offset = None
        if raw_value.get("scale") is not None:
            scale = _float_value(raw_value["scale"], field=f"bands.{role}.scale")
        if raw_value.get("offset") is not None:
            offset = _float_value(raw_value["offset"], field=f"bands.{role}.offset")
        product = raw_value.get("product")
        if product is not None and not isinstance(product, str):
            raise RequestError(f"bands.{role}.product 必须是字符串")
        metadata_path = _resolve_path_hint(
            raw_value.get("metadata_path"), field=f"bands.{role}.metadata_path"
        )
        metadata_band = raw_value.get("metadata_band")
        if metadata_band is not None:
            metadata_band = _int_value(
                metadata_band, field=f"bands.{role}.metadata_band", minimum=1
            )
        specs.append(
            {
                "role": role,
                "path": str(path),
                "band": band,
                "scale": scale,
                "offset": offset,
                "product": product,
                "metadata_path": metadata_path,
                "metadata_band": metadata_band,
            }
        )
    return specs


def _parse_metadata(value: Any) -> Any:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise RequestError("metadata 必须是对象")
    allowed = {
        "product",
        "sentinel_xml",
        "landsat_mtl",
        "quantification_value",
        "boa_add_offset",
        "landsat_collection",
        "landsat_processing_level",
        "reflectance_gain",
        "reflectance_offset",
    }
    unknown = set(value) - allowed
    if unknown:
        raise RequestError(f"metadata 含有未知字段：{', '.join(sorted(unknown))}")
    modules = _lazy_modules()
    product = value.get("product")
    if product is not None and not isinstance(product, str):
        raise RequestError("metadata.product 必须是字符串")
    quantification = value.get("quantification_value")
    if quantification is not None:
        quantification = _float_value(
            quantification, field="metadata.quantification_value"
        )
    collection = value.get("landsat_collection")
    if collection is not None:
        collection = _int_value(collection, field="metadata.landsat_collection")
    level = value.get("landsat_processing_level")
    if level is not None and not isinstance(level, str):
        raise RequestError("metadata.landsat_processing_level 必须是字符串")
    return modules["SceneMetadata"](
        product=product,
        sentinel_xml=_resolve_path_hint(
            value.get("sentinel_xml"), field="metadata.sentinel_xml"
        ),
        landsat_mtl=_resolve_path_hint(
            value.get("landsat_mtl"), field="metadata.landsat_mtl"
        ),
        quantification_value=quantification,
        boa_add_offset=_float_mapping(
            value.get("boa_add_offset"), field="metadata.boa_add_offset", int_keys=False
        ),
        landsat_collection=collection,
        landsat_processing_level=level,
        reflectance_gain=_float_mapping(
            value.get("reflectance_gain"), field="metadata.reflectance_gain", int_keys=True
        ),
        reflectance_offset=_float_mapping(
            value.get("reflectance_offset"), field="metadata.reflectance_offset", int_keys=True
        ),
    )


def _float_mapping(
    value: Any, *, field: str, int_keys: bool
) -> dict[Any, float] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise RequestError(f"{field} 必须是对象")
    result: dict[Any, float] = {}
    for key, item in value.items():
        if int_keys:
            try:
                parsed_key: Any = int(key)
            except (TypeError, ValueError) as exc:
                raise RequestError(f"{field} 的键必须是整数") from exc
        elif key is None:
            parsed_key = None
        else:
            try:
                parsed_key = int(key)
            except (TypeError, ValueError):
                parsed_key = str(key).strip().lower()
        result[parsed_key] = _float_value(item, field=f"{field}.{key}")
    return result


def _inspect_scene(payload: Mapping[str, Any]) -> dict[str, Any]:
    bands_value = payload.get("bands")
    path_value = payload.get("path") or payload.get("raster_path")
    if bands_value is None and not path_value:
        raise RequestError("请提供 path 或 bands")

    if bands_value is not None:
        specs = _parse_band_specs(bands_value)
        if not specs:
            raise RequestError("bands 不能为空")
        unique_paths: list[Path] = []
        seen: set[str] = set()
        for spec in specs:
            path = Path(spec["path"])
            if str(path) not in seen:
                seen.add(str(path))
                unique_paths.append(path)
        inspected = {str(path): _inspect_file(path) for path in unique_paths}
        roles_by_path: dict[str, list[str]] = {str(path): [] for path in unique_paths}
        band_entries: list[dict[str, Any]] = []
        for spec in specs:
            path = spec["path"]
            info = inspected[path]
            roles_by_path[path].append(spec["role"])
            if spec["band"] > info["metadata"]["band_count"]:
                raise RequestError(
                    f"{path} 只有 {info['metadata']['band_count']} 个波段，"
                    f"无法检查第 {spec['band']} 波段",
                    code="band_missing",
                )
            entry = dict(info["bands"][spec["band"] - 1])
            entry["role"] = spec["role"]
            entry["path"] = path
            band_entries.append(entry)

        files = []
        for path in unique_paths:
            info = inspected[str(path)]
            files.append(
                {
                    **info,
                    "roles": roles_by_path[str(path)],
                }
            )
        provided = {spec["role"] for spec in specs}
        available = {
            index: all(role in provided for role in roles)
            for index, roles in (
                ("ndvi", ("red", "nir")),
                ("ndwi", ("green", "nir")),
                ("evi", ("blue", "red", "nir")),
                ("savi", ("red", "nir")),
            )
        }
        return {
            "ok": True,
            "scene": {
                "path": specs[0]["path"],
                "files": files,
                "bands": band_entries,
                "provided_roles": sorted(provided),
                "available_indices": [name for name, ready in available.items() if ready],
            },
        }

    path = _resolve_path(path_value, field="path")
    info = _inspect_file(path)
    return {
        "ok": True,
        "scene": {
            "path": str(path),
            "files": [{**info, "roles": []}],
            "bands": [{**band, "role": None, "path": str(path)} for band in info["bands"]],
            "provided_roles": [],
            "available_indices": [],
            "note": "只检查了文件可读性；计算指数前仍需提供并确认波段角色。",
        },
    }


def _result_statistics(path: Path, nodata: float | None) -> dict[str, Any]:
    """分块读取本次写出的结果，给出真实像元统计（不是示意数字）。"""
    import numpy as np  # noqa: PLC0415
    import rasterio  # noqa: PLC0415
    from rasterio.windows import Window  # noqa: PLC0415

    total = 0
    count = 0
    minimum = math.inf
    maximum = -math.inf
    value_sum = 0.0
    square_sum = 0.0
    with rasterio.open(path) as dataset:
        total = int(dataset.width) * int(dataset.height)
        for row in range(0, dataset.height, 1024):
            for column in range(0, dataset.width, 1024):
                window = Window(
                    column,
                    row,
                    min(1024, dataset.width - column),
                    min(1024, dataset.height - row),
                )
                values = dataset.read(1, window=window)
                valid = np.isfinite(values)
                if nodata is not None and math.isfinite(float(nodata)):
                    valid &= values != float(nodata)
                selected = values[valid]
                if selected.size == 0:
                    continue
                count += int(selected.size)
                minimum = min(minimum, float(np.min(selected)))
                maximum = max(maximum, float(np.max(selected)))
                value_sum += float(np.sum(selected, dtype=np.float64))
                square_sum += float(np.sum(np.square(selected, dtype=np.float64)))
    if count == 0:
        return {
            "valid_pixels": 0,
            "total_pixels": total,
            "valid_ratio": 0.0,
            "min": None,
            "max": None,
            "mean": None,
            "std": None,
        }
    mean = value_sum / count
    variance = max(0.0, square_sum / count - mean * mean)
    return {
        "valid_pixels": count,
        "total_pixels": total,
        "valid_ratio": count / total if total else 0.0,
        "min": minimum,
        "max": maximum,
        "mean": mean,
        "std": math.sqrt(variance),
    }


def _compute_index(payload: Mapping[str, Any]) -> dict[str, Any]:
    index = payload.get("index")
    if not isinstance(index, str) or not index.strip():
        raise RequestError("index 必须是非空字符串")
    specs = _parse_band_specs(payload.get("bands"))
    if not specs:
        raise RequestError("bands 不能为空")
    modules = _lazy_modules()

    band_inputs: dict[str, Any] = {}
    for spec in specs:
        band_inputs[spec["role"]] = modules["BandInput"](
            role=spec["role"],
            path=spec["path"],
            band=spec["band"],
            scale=spec["scale"],
            offset=spec["offset"],
            product=spec["product"],
            metadata_path=spec["metadata_path"],
            metadata_band=spec["metadata_band"],
        )

    output_path = _optional_path(payload.get("output_path"), field="output_path")
    results_dir = _optional_path(payload.get("results_dir"), field="results_dir")
    chunk_size = payload.get("chunk_size")
    if chunk_size is not None:
        chunk_size = _int_value(chunk_size, field="chunk_size", minimum=1)
    max_pixels = payload.get("max_pixels")
    if max_pixels is not None:
        max_pixels = _int_value(max_pixels, field="max_pixels", minimum=1)
    output_nodata = payload.get("output_nodata")
    if output_nodata is not None:
        output_nodata = _float_value(output_nodata, field="output_nodata")
    params = payload.get("params")
    if params is not None:
        if not isinstance(params, Mapping):
            raise RequestError("params 必须是对象")
        params = {
            str(key): _float_value(item, field=f"params.{key}")
            for key, item in params.items()
        }

    service_kwargs: dict[str, Any] = {}
    if results_dir is not None:
        service_kwargs["results_dir"] = results_dir
    if chunk_size is not None:
        service_kwargs["chunk_size"] = chunk_size
    if "max_pixels" in payload:
        service_kwargs["max_pixels"] = max_pixels
    service = modules["IndexService"](**service_kwargs)

    compute_kwargs: dict[str, Any] = {
        "roles_confirmed": bool(payload.get("roles_confirmed", False)),
        "calibration_confirmed": bool(payload.get("calibration_confirmed", False)),
        "metadata": _parse_metadata(payload.get("metadata")),
        "params": params,
        "chunk_size": chunk_size,
        "max_pixels": max_pixels,
        "results_dir": results_dir,
    }
    if output_path is not None:
        compute_kwargs["output_path"] = output_path
    if output_nodata is not None:
        compute_kwargs["output_nodata"] = output_nodata

    outcome = service.compute(index, band_inputs, **compute_kwargs)
    if isinstance(outcome, modules["NeedsInput"]):
        return {"ok": False, **outcome.to_dict()}
    result = outcome.to_dict()
    result["statistics"] = _result_statistics(
        Path(outcome.output_path), outcome.output_nodata
    )
    return {"ok": True, **result}


def _hrcfr_compute(payload: Mapping[str, Any]) -> dict[str, Any]:
    """对一幅影像执行高分耕地提取，写出分类 GeoTIFF 与三色预览图。

    sidecar 只负责调用仓库内的 ``rs_algorithms.hrcfr``；权重与配置按算法包
    自身位置定位，不读取 /home/li 下的原始算法目录。
    """
    input_value = payload.get("input_path") or payload.get("source_path")
    if not input_value:
        raise RequestError("input_path 必须是非空路径字符串")
    source = _resolve_path(input_value, field="input_path")
    if not source.is_file():
        raise RequestError(f"输入影像不存在或不是文件：{source}", code="raster_unreadable")
    results_value = payload.get("results_dir") or payload.get("output_dir")
    results_dir = _resolve_path(results_value, field="results_dir")
    if not results_dir.is_dir():
        raise RequestError(f"结果目录不存在：{results_dir}", code="invalid_results_dir")

    try:
        module = _hrcfr_modules()
        outcome = module["extract_cropland"](source, results_dir)
    except ValueError as exc:
        raise RequestError(str(exc), code="hrcfr_input_error") from exc
    except (OSError, RuntimeError) as exc:
        raise RequestError(
            f"高分耕地提取失败：{exc}", code="hrcfr_failed", status=500
        ) from exc

    import numpy as np  # noqa: PLC0415
    import rasterio  # noqa: PLC0415

    with rasterio.open(outcome.classification_path) as dataset:
        values = dataset.read(1)
        class_counts = [
            {"value": int(item), "count": int((values == item).sum())}
            for item in np.unique(values)
        ]
        total = int(values.size)
    return {
        "ok": True,
        "output_path": outcome.classification_path,
        "preview_path": outcome.preview_path,
        "width": outcome.width,
        "height": outcome.height,
        "unique_classes": list(outcome.unique_classes),
        "class_counts": class_counts,
        "total_pixels": total,
        "results_dir": str(results_dir),
    }


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _encode_png(array: Any) -> bytes:
    """把 build_preview 返回的 uint8 灰度/RGB 数组编码成 PNG。

    Chromium 的 ``<img>`` 不能直接显示 GeoTIFF，所以 /preview 在请求
    ``png: true`` 时额外写一份可直接显示的 PNG；这里只用标准库，不新增依赖。
    """
    shape = tuple(int(item) for item in array.shape)
    if len(shape) == 2:
        height, width = shape
        color_type = 0
        rows = [array[row].tobytes() for row in range(height)]
    elif len(shape) == 3 and shape[2] == 3:
        height, width, _ = shape
        color_type = 2
        rows = [array[row].tobytes() for row in range(height)]
    else:  # pragma: no cover - build_preview 只产出灰度或 RGB
        raise RequestError("快视图数组必须是灰度或 RGB", code="preview_failed")
    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 6))
        + _png_chunk(b"IEND", b"")
    )


def _unique_png_path(geotiff_path: Path, source: Path) -> Path:
    directory = geotiff_path.parent
    stem = geotiff_path.stem
    while True:
        candidate = directory / f"{stem}_{secrets.token_hex(4)}.png"
        if not candidate.exists() and candidate.resolve() != source.resolve():
            return candidate


def _write_preview_png(preview: Any, geotiff_path: Path, source: Path) -> Path:
    target = _unique_png_path(geotiff_path, source)
    try:
        target.write_bytes(_encode_png(preview.array))
    except OSError as exc:
        raise RequestError(f"无法写出预览 PNG：{target}（{exc}）", code="preview_failed") from exc
    return target


def _preview(payload: Mapping[str, Any]) -> dict[str, Any]:
    source_value = payload.get("source_path") or payload.get("path")
    if not source_value:
        raise RequestError("请提供 source_path 或 path")
    source = _resolve_path(source_value, field="source_path")
    max_size = payload.get("max_size", 2048)
    max_size = _int_value(max_size, field="max_size", minimum=16)
    bands = payload.get("bands")
    if bands is not None:
        if not isinstance(bands, list) or not bands:
            raise RequestError("bands 必须是波段号数组")
        bands = [_int_value(item, field="bands", minimum=1) for item in bands]
    percentiles = payload.get("percentiles", [2.0, 98.0])
    if not isinstance(percentiles, (list, tuple)) or len(percentiles) != 2:
        raise RequestError("percentiles 必须是两个数字")
    percentiles = (
        _float_value(percentiles[0], field="percentiles[0]"),
        _float_value(percentiles[1], field="percentiles[1]"),
    )
    if percentiles[0] > percentiles[1]:
        raise RequestError("percentiles 的低分位不能大于高分位")
    ramp = payload.get("ramp")
    if ramp is not None and not isinstance(ramp, str):
        raise RequestError("ramp 必须是字符串")
    if isinstance(ramp, str):
        ramp = ramp.strip().lower() or None
    vmin = payload.get("vmin")
    vmax = payload.get("vmax")
    if (vmin is None) != (vmax is None):
        raise RequestError("vmin 与 vmax 必须同时提供")
    if vmin is not None:
        vmin = _float_value(vmin, field="vmin")
        vmax = _float_value(vmax, field="vmax")
        if vmax <= vmin:
            raise RequestError("vmax 必须大于 vmin")
    index_key = payload.get("index_key")
    if index_key is not None and not isinstance(index_key, str):
        raise RequestError("index_key 必须是字符串")
    if isinstance(index_key, str):
        index_key = index_key.strip().lower() or None
    # 高分耕地分类 GeoTIFF 的预览按固定三色上色；普通影像/指数预览保持原行为。
    classification = payload.get("classification") is True

    output_path = _optional_path(payload.get("output_path"), field="output_path")
    results_dir = _optional_path(payload.get("results_dir"), field="results_dir")
    if output_path is None:
        directory = results_dir or (Path.cwd() / "results")
        directory.mkdir(parents=True, exist_ok=True)
        while True:
            candidate = directory / f"preview_{time.time_ns()}_{secrets.token_hex(4)}.tif"
            if not candidate.exists():
                output_path = candidate
                break

    modules = _lazy_modules()
    try:
        preview = modules["build_preview"](
            source,
            max_size=max_size,
            bands=bands,
            percentiles=percentiles,
            ramp=ramp,
            vmin=vmin,
            vmax=vmax,
            index_key=index_key,
            classification=classification,
        )
        written = modules["write_preview_geotiff"](preview, output_path)
    except modules["PreviewError"] as exc:
        raise RequestError(str(exc), code="preview_failed") from exc

    result = {
        "ok": True,
        "source_path": preview.source_path,
        "preview_path": str(Path(written).resolve()),
        "source_width": preview.source_width,
        "source_height": preview.source_height,
        "width": preview.width,
        "height": preview.height,
        "bands": list(preview.bands),
        "mode": preview.mode,
        "ramp": preview.ramp,
        "composition": getattr(preview, "composition", ""),
        "sensor": getattr(preview, "sensor", None),
        "vmin": getattr(preview, "vmin", None),
        "vmax": getattr(preview, "vmax", None),
        "fixed_range": bool(getattr(preview, "fixed_range", False)),
        "percentiles": list(preview.percentiles),
        "stretch_limits": [list(item) for item in preview.stretch_limits],
        "overview_level": preview.overview_level,
    }
    # 布尔字段必须是真正的 JSON true；字符串 "true" 不触发扩展，保持旧行为。
    if payload.get("png") is True:
        png_path = _write_preview_png(preview, Path(written), source)
        result["preview_png_path"] = str(png_path.resolve())
    return result


class SidecarHandler(BaseHTTPRequestHandler):
    server_version = "rs-agent-sidecar/0.2"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": SERVICE_NAME,
                    "mode": SERVICE_MODE,
                    "pid": os.getpid(),
                    "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        try:
            payload = self._read_json()
            if path == "/scene/open":
                result = _inspect_scene(payload)
            elif path == "/index/compute":
                result = _compute_index(payload)
            elif path == "/hrcfr/compute":
                result = _hrcfr_compute(payload)
            elif path == "/preview":
                result = _preview(payload)
            elif path == "/config/model/get":
                result = _get_model_config(payload)
            elif path == "/config/model/save":
                result = _save_model_config(payload)
            elif path == "/agent/chat":
                result = _agent_chat(payload)
            elif path in _TASK_ENDPOINTS:
                result = _task_endpoint(path, payload)
            else:
                self._send_json(404, {"ok": False, "error": "not_found", "path": path})
                return
        except RequestError as exc:
            self._send_json(
                exc.status,
                {"ok": False, "error": exc.code, "message": str(exc)},
            )
            return
        except Exception as exc:  # noqa: BLE001 - HTTP 服务不能因单次请求退出
            traceback.print_exc(file=sys.stderr)
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": "internal_error",
                    "message": f"本地计算服务处理请求失败：{exc}",
                },
            )
            return
        self._send_json(200, result)

    def _read_json(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise RequestError("请求缺少 Content-Length")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise RequestError("Content-Length 无效") from exc
        if length <= 0:
            raise RequestError("请求体不能为空")
        if length > MAX_REQUEST_BYTES:
            raise RequestError(
                f"请求体过大（{length} 字节，上限 {MAX_REQUEST_BYTES}）",
                code="request_too_large",
                status=413,
            )
        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RequestError("请求体必须是 UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise RequestError("请求体必须是 JSON 对象")
        return payload

    def _send_json(self, status: int, payload: Mapping[str, Any]) -> None:
        body = json.dumps(
            _json_ready(payload),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        # Electron 只关心启动握手，访问日志写到 stderr，避免弄脏 stdout。
        sys.stderr.write("[sidecar] " + (fmt % args) + "\n")
        sys.stderr.flush()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="rs-agent desktop shell sidecar")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示由系统分配空闲端口")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), SidecarHandler)
    host, port = server.server_address[:2]

    print(
        json.dumps({"event": "listening", "host": host, "port": port}, ensure_ascii=False),
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
