"""桌面任务的文件布局、元数据与图层注册表。

每个任务占一个独立文件夹，固定包含 input/、results/、reports/ 三个子目录。
任务元数据写入 task.json，图层注册表写入 layers.json。
本模块只登记调用方给出的文件路径，不复制、不移动，也不覆盖原始影像。
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TASK_METADATA_FILE = "task.json"
LAYER_REGISTRY_FILE = "layers.json"
TASK_SUBDIRECTORIES = ("input", "results", "reports", "conversations")
DEFAULT_LAYER_ROLE = "input"
RASTER_EXTENSIONS = (".tif", ".tiff")


def _now_iso() -> str:
    """返回带时区的 UTC 时间字符串。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_task_id(task_id: str) -> str:
    """拒绝会逃出工作区根目录的任务标识。"""
    chosen = task_id.strip()
    if not chosen or chosen in {".", ".."}:
        raise ValueError("任务标识不能为空，也不能是 . 或 ..")
    if "/" in chosen or "\\" in chosen or Path(chosen).is_absolute():
        raise ValueError("任务标识不能包含路径分隔符，也不能是绝对路径")
    if Path(chosen).name != chosen:
        raise ValueError("任务标识必须是单级文件夹名")
    return chosen


def _write_json(path: Path, payload: Any) -> None:
    """先写临时文件再替换，避免留下写了一半的 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path, description: str) -> Any:
    """读取 JSON，并把格式或权限问题转成明确的 ValueError。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"找不到{description}：{path}") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取{description}：{path}（{exc}）") from exc


@dataclass(frozen=True)
class Task:
    """一个桌面任务及其在磁盘上的根目录。"""

    task_id: str
    name: str
    root: Path
    created_at: str
    # 工作区外任务的源目录绝对路径；普通任务为 None。镜像任务只在工作区写盘，
    # 这里记录的源路径仅用于复用镜像和展示，绝不用于回写。
    external_source_root: str | None = None
    # 用户新建任务时直接选中的文件夹就是可写任务根，不再建工作区镜像。
    # 旧 task.json 没有该字段时保持 False，导入外部任务仍沿用镜像规则。
    write_in_place: bool = False

    @property
    def input_dir(self) -> Path:
        """输入影像目录。"""
        return self.root / "input"

    @property
    def results_dir(self) -> Path:
        """工具输出目录。"""
        return self.root / "results"

    @property
    def reports_dir(self) -> Path:
        """报告目录。"""
        return self.root / "reports"

    @property
    def conversations_dir(self) -> Path:
        """任务内多段对话与历史目录。"""
        return self.root / "conversations"

    @property
    def metadata_path(self) -> Path:
        """任务元数据文件路径。"""
        return self.root / TASK_METADATA_FILE

    @property
    def layer_registry_path(self) -> Path:
        """图层注册表文件路径。"""
        return self.root / LAYER_REGISTRY_FILE

    def to_dict(self) -> dict[str, Any]:
        """转换成可写入 task.json 的普通字典。

        ``external_source_root`` 只在任务确实是外部源的镜像时写入；
        普通任务保持原来的四个字段，旧版 task.json 也能直接打开。
        """
        payload = {
            "task_id": self.task_id,
            "name": self.name,
            "root": str(self.root),
            "created_at": self.created_at,
        }
        if self.external_source_root:
            payload["external_source_root"] = self.external_source_root
        if self.write_in_place:
            payload["write_in_place"] = True
        return payload


@dataclass(frozen=True)
class Layer:
    """登记在任务中的一幅图层。"""

    layer_id: str
    path: str
    display_name: str
    role: str
    added_at: str

    def to_dict(self) -> dict[str, Any]:
        """转换成可写入 layers.json 的普通字典。"""
        return {
            "layer_id": self.layer_id,
            "path": self.path,
            "display_name": self.display_name,
            "role": self.role,
            "added_at": self.added_at,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "Layer":
        """从 layers.json 的一项恢复图层。"""
        try:
            return cls(
                layer_id=str(payload["layer_id"]),
                path=str(payload["path"]),
                display_name=str(payload.get("display_name") or Path(str(payload["path"])).name),
                role=str(payload.get("role") or DEFAULT_LAYER_ROLE),
                added_at=str(payload["added_at"]),
            )
        except KeyError as exc:
            raise ValueError(f"图层记录缺少字段：{exc}") from exc


def create_task(
    workspace_root: str | Path,
    name: str,
    *,
    task_id: str | None = None,
    external_source_root: str | Path | None = None,
) -> Task:
    """在工作区根目录下创建任务文件夹和元数据。

    Args:
        workspace_root: 存放所有任务的父目录。
        name: 显示给用户的任务名称。
        task_id: 可选任务标识；省略时自动生成。
        external_source_root: 仅镜像外部任务时传入源目录绝对路径。

    Returns:
        已创建的任务。
    """
    chosen_name = name.strip()
    if not chosen_name:
        raise ValueError("任务名称不能为空")
    chosen_id = _validate_task_id(task_id or uuid.uuid4().hex)
    root = Path(workspace_root).expanduser().resolve() / chosen_id
    if root.exists():
        raise FileExistsError(f"任务目录已存在：{root}")

    root.mkdir(parents=True)
    for directory in TASK_SUBDIRECTORIES:
        (root / directory).mkdir()
    source = (
        str(Path(external_source_root).expanduser().resolve())
        if external_source_root is not None
        else None
    )
    task = Task(
        task_id=chosen_id,
        name=chosen_name,
        root=root,
        created_at=_now_iso(),
        external_source_root=source,
    )
    _write_json(task.metadata_path, task.to_dict())
    _write_json(task.layer_registry_path, {"layers": []})
    return task


def create_task_in_folder(
    folder: str | Path,
    name: str,
    *,
    task_id: str | None = None,
) -> Task:
    """把用户选中的文件夹直接初始化成任务目录。

    与 :func:`create_task` 不同，这里不另建工作区子目录，``folder`` 本身就是
    任务根。已有文件保持不动，只按需补齐任务子目录、``task.json`` 和
    ``layers.json``；不会复制、移动或改写文件夹里已有的影像。
    """
    chosen_name = name.strip()
    if not chosen_name:
        raise ValueError("任务名称不能为空")
    root = Path(folder).expanduser().resolve()
    if root.exists() and not root.is_dir():
        raise ValueError(f"任务路径不是文件夹：{root}")
    if (root / TASK_METADATA_FILE).exists():
        raise FileExistsError(f"文件夹已有 task.json，应直接打开：{root}")

    root.mkdir(parents=True, exist_ok=True)
    for directory in TASK_SUBDIRECTORIES:
        (root / directory).mkdir(exist_ok=True)
    task = Task(
        task_id=_validate_task_id(task_id or uuid.uuid4().hex),
        name=chosen_name,
        root=root,
        created_at=_now_iso(),
        write_in_place=True,
    )
    _write_json(task.metadata_path, task.to_dict())
    # 文件夹里可能已经有用户自己的 layers.json；只有缺失时才写空清单。
    if not task.layer_registry_path.exists():
        _write_json(task.layer_registry_path, {"layers": []})
    return task


def open_task(task_dir: str | Path) -> Task:
    """从任务文件夹（或其中的 task.json）重新读出任务元数据。"""
    candidate = Path(task_dir).expanduser()
    folder = candidate.parent if candidate.name == TASK_METADATA_FILE else candidate
    metadata_path = folder / TASK_METADATA_FILE
    payload = _read_json(metadata_path, "任务元数据")
    if not isinstance(payload, dict):
        raise ValueError(f"任务元数据格式不正确：{metadata_path}")
    try:
        task_id = str(payload["task_id"])
        name = str(payload["name"])
        created_at = str(payload["created_at"])
    except KeyError as exc:
        raise ValueError(f"任务元数据缺少字段：{exc}") from exc
    # 旧任务没有该字段，保持 None；镜像任务的源路径按绝对路径保存。
    external_source_root = payload.get("external_source_root")
    if external_source_root is not None and not isinstance(external_source_root, str):
        raise ValueError(f"任务元数据字段 external_source_root 必须是字符串：{metadata_path}")
    write_in_place = payload.get("write_in_place", False)
    if not isinstance(write_in_place, bool):
        raise ValueError(f"任务元数据字段 write_in_place 必须是布尔值：{metadata_path}")
    return Task(
        task_id=task_id,
        name=name,
        root=folder.resolve(),
        created_at=created_at,
        external_source_root=(
            str(Path(external_source_root).expanduser().resolve())
            if external_source_root and external_source_root.strip()
            else None
        ),
        write_in_place=write_in_place,
    )


def _is_within(root: str | Path, candidate: str | Path) -> bool:
    """判断 candidate 是否位于 root 之内（不含根本身）。"""
    try:
        relative = Path(candidate).expanduser().resolve().relative_to(
            Path(root).expanduser().resolve()
        )
    except (OSError, ValueError):
        return False
    return relative != Path(".")


def find_external_task_mirror(
    workspace_root: str | Path,
    source_task_dir: str | Path,
) -> Task | None:
    """在工作区里查找某个外部源目录已经建好的镜像任务。

    只比较 ``task.json`` 里的 ``external_source_root``；同一绝对源路径始终
    复用同一个镜像，避免每次打开都新建一套目录。
    """
    source = Path(source_task_dir).expanduser().resolve()
    workspace = Path(workspace_root).expanduser().resolve()
    if not workspace.is_dir():
        return None
    try:
        children = sorted(workspace.iterdir(), key=lambda item: item.name)
    except OSError:
        return None
    for child in children:
        if not child.is_dir() or child.name.startswith("."):
            continue
        if not (child / TASK_METADATA_FILE).is_file():
            continue
        try:
            task = open_task(child)
        except (OSError, ValueError):
            # 单个损坏的镜像不阻塞其它候选；真正打开时会再给出明确错误。
            continue
        if not task.external_source_root:
            continue
        if Path(task.external_source_root).expanduser().resolve() == source:
            return task
    return None


def ensure_external_task_mirror(
    workspace_root: str | Path,
    source_task_dir: str | Path,
    *,
    name: str | None = None,
) -> Task:
    """为工作区外的已有任务建立或复用工作区镜像任务。

    镜像使用新的工作区 ``task_id``，并在 ``task.json`` 里记录源目录绝对路径
    ``external_source_root``。源目录只读：这里最多读取 ``task.json`` 和
    ``layers.json``，绝不改写源上的任何文件。源上已有 ``layers.json`` 时复制
    到镜像作为起点，之后所有写盘都只落在镜像。
    """
    source = Path(source_task_dir).expanduser().resolve()
    workspace = Path(workspace_root).expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"外部任务目录不存在：{source}")
    if not (source / TASK_METADATA_FILE).is_file():
        raise ValueError(f"外部任务缺少 {TASK_METADATA_FILE}：{source}")
    if source == workspace or _is_within(workspace, source):
        raise ValueError(f"源任务在工作区内，不需要建立镜像：{source}")

    existing = find_external_task_mirror(workspace, source)
    if existing is not None:
        return existing

    source_task = open_task(source)
    chosen_name = (name or source_task.name or source.name or "外部任务").strip() or "外部任务"
    mirror = create_task(
        workspace,
        chosen_name,
        external_source_root=source,
    )
    source_layers = source / LAYER_REGISTRY_FILE
    if source_layers.is_file():
        # 只读取并复制这一个注册表文件；源目录不会被写入或移动。
        shutil.copyfile(source_layers, mirror.layer_registry_path)
    # 首次建镜像时把源任务里的栅格按绝对路径登记进镜像 layers.json；
    # 复用镜像时不再重扫源目录，之后所有清单变更都以镜像为准。
    register_discovered_layers(mirror, extra_roots=[source])
    return mirror


def _load_layers(task: Task) -> list[Layer]:
    """读取图层注册表；文件缺失时视为空注册表。"""
    if not task.layer_registry_path.exists():
        return []
    payload = _read_json(task.layer_registry_path, "图层注册表")
    if isinstance(payload, list):
        entries = payload
    elif isinstance(payload, dict):
        entries = payload.get("layers", [])
    else:
        raise ValueError(f"图层注册表格式不正确：{task.layer_registry_path}")
    if not isinstance(entries, list):
        raise ValueError(f"图层注册表格式不正确：{task.layer_registry_path}")
    layers: list[Layer] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"图层记录格式不正确：{task.layer_registry_path}")
        layers.append(Layer.from_dict(entry))
    return layers


def register_layer(
    task: Task,
    path: str | Path,
    *,
    display_name: str | None = None,
    role: str = DEFAULT_LAYER_ROLE,
) -> Layer:
    """把已有文件登记为任务图层，不复制或改写源文件。"""
    source = Path(path).expanduser()
    if not source.is_file():
        raise ValueError(f"要登记的图层不是可读文件：{source}")
    chosen_role = role.strip()
    if not chosen_role:
        raise ValueError("图层角色不能为空")
    layer = Layer(
        layer_id=uuid.uuid4().hex,
        path=str(source.resolve()),
        display_name=(display_name or source.name).strip() or source.name,
        role=chosen_role,
        added_at=_now_iso(),
    )
    layers = _load_layers(task)
    layers.append(layer)
    _write_json(task.layer_registry_path, {"layers": [item.to_dict() for item in layers]})
    return layer


def list_layers(task: Task) -> list[Layer]:
    """列出任务中已登记的图层，保持登记顺序。"""
    return _load_layers(task)


def _iter_raster_files(directory: Path, *, recursive: bool) -> Iterable[Path]:
    """按路径顺序列出目录中的 GeoTIFF，扩展名大小写不敏感。"""
    if not directory.is_dir():
        return
    candidates = directory.rglob("*") if recursive else directory.iterdir()
    for path in sorted(candidates):
        if path.is_file() and path.suffix.lower() in RASTER_EXTENSIONS:
            yield path


def discover_raster_files(
    task: Task,
    *,
    extra_roots: Iterable[str | Path] | None = None,
) -> list[tuple[Path, str]]:
    """扫描任务根这一层、``input/``、``results/`` 以及额外根目录中的 GeoTIFF。

    任务根这一层只检查直接放在根下的栅格（角色 ``input``），不递归进
    ``conversations/``、``previews/`` 等子目录；``input/``、``results/`` 仍然递归。
    额外根目录只检查根这一层的栅格（角色 ``input``）和它下面的 ``input/``、
    ``results/``（后者递归，角色分别为 ``input``、``result``）；不会递归扫描
    同一工作区里的其它任务子目录。返回 ``(绝对路径, 角色)``，扩展名大小写不敏感，
    不读取影像内容，也不复制文件。已登记路径的去重由
    :func:`register_discovered_layers` 负责。
    """
    discovered: list[tuple[Path, str]] = []
    seen: set[Path] = set()

    def add(path: Path, role: str) -> None:
        resolved = path.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        discovered.append((resolved, role))

    # 用户可能直接把影像复制到任务根；根这一层按输入影像登记，不递归子目录。
    for path in _iter_raster_files(task.root, recursive=False):
        add(path, "input")

    # 当前任务自己的 input/、results/ 始终递归扫描，和打开已有任务保持一致。
    for directory, role in ((task.input_dir, "input"), (task.results_dir, "result")):
        for path in _iter_raster_files(directory, recursive=True):
            add(path, role)

    for extra_root in extra_roots or ():
        root = Path(extra_root).expanduser()
        if not root.is_dir():
            continue
        # 用户选定文件夹根目录只取这一层，避免把其它任务子目录里的图挂进来。
        for path in _iter_raster_files(root, recursive=False):
            add(path, "input")
        for directory, role in ((root / "input", "input"), (root / "results", "result")):
            for path in _iter_raster_files(directory, recursive=True):
                add(path, role)
    return discovered


def register_discovered_layers(
    task: Task,
    *,
    extra_roots: Iterable[str | Path] | None = None,
    prune_missing: bool = False,
) -> list[Layer]:
    """把任务文件夹中尚未登记的 GeoTIFF 自动加入图层注册表。

    除任务根这一层、``input/``、``results/`` 外，可传入用户新建任务时选定的
    ``extra_roots``，让文件夹根目录和其中的 ``input/``、``results/`` 也自动登记。
    按绝对路径去重：``layers.json`` 中已经存在的文件不会被重复登记。
    任务根与 ``input/`` 中的文件使用 ``input`` 角色，``results/`` 中的文件使用
    ``result`` 角色。

    ``prune_missing`` 为真时，先从注册表移除磁盘上已经不存在的路径；只改
    ``layers.json``，不删除任何影像文件。刷新文件夹列表时使用这个选项。
    """
    layers = _load_layers(task)
    if prune_missing:
        existing = [layer for layer in layers if Path(layer.path).expanduser().exists()]
        if len(existing) != len(layers):
            _write_json(
                task.layer_registry_path,
                {"layers": [item.to_dict() for item in existing]},
            )
        layers = existing
    known = {Path(layer.path).expanduser().resolve() for layer in layers}
    registered: list[Layer] = []
    for path, role in discover_raster_files(task, extra_roots=extra_roots):
        if path in known:
            continue
        layer = register_layer(task, path, display_name=path.name, role=role)
        known.add(path)
        registered.append(layer)
    return registered


def unregister_layer(task: Task, layer_id: str) -> Layer:
    """从图层注册表移除一项，默认不删除磁盘上的任何文件。

    Args:
        task: 当前任务。
        layer_id: 要移除的图层标识。

    Returns:
        被移除的图层记录。

    Raises:
        ValueError: 图层不存在时抛出，避免调用方误以为已删除。
    """
    layers = _load_layers(task)
    target: Layer | None = None
    remaining: list[Layer] = []
    for layer in layers:
        if layer.layer_id == layer_id:
            target = layer
        else:
            remaining.append(layer)
    if target is None:
        raise ValueError(f"找不到图层：{layer_id}")
    _write_json(task.layer_registry_path, {"layers": [item.to_dict() for item in remaining]})
    return target


def update_layer_role(task: Task, layer_id: str, role: str) -> Layer:
    """更新一个已登记图层的角色，用于桌面端的红光/近红外绑定。

    只改 ``layers.json`` 中的角色字段，不复制、不移动也不改写影像文件。
    """
    chosen_role = role.strip()
    if not chosen_role:
        raise ValueError("图层角色不能为空")
    layers = _load_layers(task)
    updated: list[Layer] = []
    found: Layer | None = None
    for layer in layers:
        if layer.layer_id == layer_id:
            found = Layer(
                layer_id=layer.layer_id,
                path=layer.path,
                display_name=layer.display_name,
                role=chosen_role,
                added_at=layer.added_at,
            )
            updated.append(found)
        else:
            updated.append(layer)
    if found is None:
        raise ValueError(f"找不到图层：{layer_id}")
    _write_json(task.layer_registry_path, {"layers": [item.to_dict() for item in updated]})
    return found
