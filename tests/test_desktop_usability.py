"""桌面工作站可用性修复：主题、图层扫描/移除、@ 选文件、模型设置与代理。"""

from __future__ import annotations

import inspect
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QLabel, QLineEdit  # noqa: E402

from rs_agent.desktop import (  # noqa: E402
    create_task,
    list_layers,
    register_discovered_layers,
    register_layer,
    unregister_layer,
)
from rs_agent.desktop.agent_worker import (  # noqa: E402
    AgentWorker,
    proxy_environment,
    safe_error_message,
)
from rs_agent.desktop.app import (  # noqa: E402
    ensure_input_method_module,
    main as desktop_main,
)
from rs_agent.desktop.canvas import LayerCard  # noqa: E402
from rs_agent.desktop.env import normalize_proxy_url, update_env_file  # noqa: E402
from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.panels import _render_message_content  # noqa: E402
from rs_agent.desktop.settings_dialog import (  # noqa: E402
    ModelSettingsDialog,
    load_model_settings,
    save_model_settings,
)
from rs_agent.desktop.theme import (  # noqa: E402
    CANVAS,
    CHROME,
    STYLESHEET,
)
from tests.raster_factory import write_tif  # noqa: E402


def _write_sample(path: Path, rows: int = 30, columns: int = 40) -> None:
    write_tif(path, np.arange(3 * rows * columns, dtype=np.uint16).reshape(3, rows, columns))


def test_theme_keeps_chrome_and_canvas_colors_without_deep_blocks() -> None:
    """标题栏、工具条、画布与分割条使用既定主题，子标签不露出深色色块。"""
    assert f"background: {CHROME}" in STYLESHEET
    assert f"background: {CANVAS}" in STYLESHEET
    assert "#TitleBar QWidget" in STYLESHEET
    assert "#TitleBar #TaskChip" in STYLESHEET
    assert "QLabel {\n    background: transparent;" in STYLESHEET
    assert "#PreviewStack, #EmptyState" in STYLESHEET
    assert "#EyeButton[layerVisible=" in STYLESHEET
    assert "#EyeButton[visible=" not in STYLESHEET
    assert "#MainSplitter::handle" in STYLESHEET
    assert "#CompareSplitter::handle" in STYLESHEET
    assert "linear-gradient" not in STYLESHEET


def test_unregister_layer_keeps_source_file(tmp_path: Path) -> None:
    """注销只改 layers.json，不删除源文件。"""
    task = create_task(tmp_path, "注销任务", task_id="unregister")
    source = tmp_path / "keep.tif"
    write_tif(source, np.ones((3, 8, 9), dtype=np.float32))
    before = source.read_bytes()
    layer = register_layer(task, source, display_name="保留文件")

    removed = unregister_layer(task, layer.layer_id)

    assert removed.layer_id == layer.layer_id
    assert list_layers(task) == []
    assert source.is_file()
    assert source.read_bytes() == before


def test_window_removes_layer_from_list_but_keeps_file(
    tmp_path: Path, qapp: object
) -> None:
    """窗口移除卡片后列表清空，源文件仍然存在。"""
    source = tmp_path / "remove.tif"
    _write_sample(source)
    before = source.read_bytes()
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.show()
        layer = window.open_raster(source)
        assert window.layer_count.text() == "1"
        window._remove_layer(layer.layer_id)
        qapp.processEvents()  # type: ignore[attr-defined]

        assert window.layer_count.text() == "0"
        assert layer.layer_id not in window._cards
        assert list_layers(window.current_task) == []
        assert window.current_layer is None
        assert window.preview_stack.currentWidget() is window.empty_state
        assert source.read_bytes() == before
    finally:
        window.close()


def test_open_task_scans_input_and_results_and_dedupes(tmp_path: Path, qapp: object) -> None:
    """打开任务时扫描 input/、results/，已登记路径不重复。"""
    task = create_task(tmp_path / "workspace", "扫描任务", task_id="scan")
    input_path = task.input_dir / "可见.TIF"
    result_path = task.results_dir / "结果.tiff"
    write_tif(input_path, np.ones((1, 8, 9), dtype=np.float32))
    write_tif(result_path, np.ones((1, 8, 9), dtype=np.float32))
    (task.input_dir / "说明.txt").write_text("不是栅格", encoding="utf-8")
    registered = register_layer(task, input_path, display_name="已登记输入")

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_task_from(task.root)
        layers = list_layers(task)
        assert len(layers) == 2
        assert [Path(layer.path) for layer in layers] == [
            Path(registered.path),
            result_path.resolve(),
        ]
        assert [layer.role for layer in layers] == ["input", "result"]
        assert window.layer_count.text() == "2"
    finally:
        window.close()


def test_new_task_includes_existing_rasters_from_selected_folder(
    tmp_path: Path, qapp: object
) -> None:
    """新建任务会登记选定文件夹根、input/、results/ 里的栅格，但不扫其它任务子目录。"""
    workspace = tmp_path / "选定文件夹"
    (workspace / "input").mkdir(parents=True)
    (workspace / "results").mkdir()
    (workspace / "另一个任务" / "input").mkdir(parents=True)
    root_tif = workspace / "根目录.TIF"
    input_tif = workspace / "input" / "输入.tiff"
    result_tif = workspace / "results" / "结果.TIF"
    other_task_tif = workspace / "另一个任务" / "input" / "旧图.tif"
    for path in (root_tif, input_tif, result_tif, other_task_tif):
        _write_sample(path)

    window = MainWindow(workspace_root=workspace)
    try:
        window.show()
        task = window.create_task_in(workspace, "新任务", task_id="new-task")
        qapp.processEvents()  # type: ignore[attr-defined]

        layers = list_layers(task)
        by_path = {Path(layer.path): layer for layer in layers}
        assert root_tif.resolve() in by_path
        assert input_tif.resolve() in by_path
        assert result_tif.resolve() in by_path
        assert by_path[root_tif.resolve()].role == "input"
        assert by_path[input_tif.resolve()].role == "input"
        assert by_path[result_tif.resolve()].role == "result"
        assert other_task_tif.resolve() not in by_path

        assert window.layer_count.text() == str(len(layers))
        card_ids = {
            card.layer_id for card in window.layer_container.findChildren(LayerCard)
        }
        assert card_ids == {layer.layer_id for layer in layers}
        for path in (root_tif, input_tif, result_tif, other_task_tif):
            assert path.is_file()

        # 再次扫描同一组根目录时，已登记路径不会重复出现在 layers.json。
        assert register_discovered_layers(task, extra_roots=[workspace]) == []
        assert len(list_layers(task)) == len(layers)
    finally:
        window.close()


def test_switching_task_and_removing_layer_detach_old_cards(
    tmp_path: Path, qapp: object
) -> None:
    """切换任务或移除图层后，旧卡片立刻脱离容器，不靠 deleteLater 稍后消失。"""
    old_source = tmp_path / "旧图.tif"
    _write_sample(old_source)
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.show()
        old_layer = window.open_raster(old_source)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window._cards[old_layer.layer_id] in window.layer_container.findChildren(
            LayerCard
        )

        window.create_task_in(tmp_path / "空工作区", "空任务", task_id="empty-task")
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.layer_count.text() == "0"
        assert window.layer_empty.isVisible()
        remaining = window.layer_container.findChildren(LayerCard)
        assert remaining == []
        assert old_layer.layer_id not in window._cards

        another_source = tmp_path / "另一个.tif"
        _write_sample(another_source)
        layer = window.open_raster(another_source)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window._cards[layer.layer_id] in window.layer_container.findChildren(
            LayerCard
        )

        window.remove_layer(layer.layer_id)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.layer_count.text() == "0"
        assert window.layer_container.findChildren(LayerCard) == []
        assert list_layers(window.current_task) == []
        assert another_source.is_file()
    finally:
        window.close()



    """隐藏图层后眼睛按钮仍在，可再次点击恢复显示。"""
    source = tmp_path / "eye.tif"
    _write_sample(source)
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.show()
        layer = window.open_raster(source)
        qapp.processEvents()  # type: ignore[attr-defined]
        card = window._cards[layer.layer_id]
        entry = window._entries[layer.layer_id]
        assert card.eye_button.isVisible()

        card.eye_button.click()
        qapp.processEvents()  # type: ignore[attr-defined]
        assert entry.visible is False
        assert card.visible is False
        assert card.eye_button.isVisible()
        assert card.eye_button.property("layerVisible") == "false"

        card.eye_button.click()
        qapp.processEvents()  # type: ignore[attr-defined]
        assert entry.visible is True
        assert card.visible is True
        assert card.eye_button.isVisible()
        assert card.eye_button.property("layerVisible") == "true"
    finally:
        window.close()


def test_conversation_is_wider_and_supports_at_file_selection(
    tmp_path: Path, qapp: object
) -> None:
    """右侧加宽、无能力块，输入 @ 弹出任务文件并注入本轮上下文。"""
    source = tmp_path / "at-file.tif"
    _write_sample(source)
    window = MainWindow(
        workspace_root=tmp_path / "workspace", model_available_override=True
    )
    try:
        window.resize(1440, 900)
        window.show()
        window.open_raster(source)
        qapp.processEvents()  # type: ignore[attr-defined]

        panel = window.conversation_panel
        assert window.splitter.handleWidth() >= 6
        assert window.right_panel.maximumWidth() >= 600
        assert window.splitter.sizes()[2] >= 400
        assert [panel.tabText(index) for index in range(panel.count())] == [
            "对话",
            "历史",
        ]
        assert not hasattr(panel, "capability_label")

        input_box = panel.conversation_input
        assert input_box.isEnabled()
        assert input_box.testAttribute(
            __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WA_InputMethodEnabled
        )
        input_box.setPlainText("请处理 @")
        qapp.processEvents()  # type: ignore[attr-defined]
        assert panel.mention_list.isVisible()
        assert panel.mention_list.count() == 1

        panel.select_mention(0)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert "@at-file.tif" in input_box.toPlainText()
        assert panel.mentioned_paths() == [str(source.resolve())]
        context = window.build_current_context(panel.mentioned_paths())
        assert "本轮 @ 选入的文件" in context
        assert "@at-file.tif" in context
    finally:
        window.close()


def test_conversation_renders_limited_markdown_subset() -> None:
    """助手消息的粗体、斜体、行内代码与有序/无序列表按有限 Markdown 渲染。"""
    content = (
        "你好！请先确认两点：\n"
        "1. **文件路径** 需要你指定\n"
        "2. **斜体** 与 **代码** 是否渲染\n"
        "这是 **粗体星号** 原文测试。\n"
        "- 无序项目\n"
        "* 另一个无序项目\n"
        "行内 `代码` 与 *斜体*。"
    )

    rendered = _render_message_content(content)

    assert "<strong>文件路径</strong>" in rendered
    assert "<strong>粗体星号</strong>" in rendered
    assert "**文件路径**" not in rendered
    assert "<ol" in rendered
    assert "<ul" in rendered
    assert "<li>**文件路径** 需要你指定</li>" not in rendered
    assert "<li><strong>文件路径</strong> 需要你指定</li>" in rendered
    assert "<em>斜体</em>" in rendered
    assert "<code>代码</code>" in rendered


def test_conversation_markdown_escapes_raw_html_before_formatting() -> None:
    """原始 HTML 必须先转义，不能被 QTextBrowser 当成标签执行。"""
    rendered = _render_message_content(
        "<script>alert(1)</script>\n<b>raw</b> **加粗**"
    )

    assert "<script>" not in rendered
    assert "</script>" not in rendered
    assert "<b>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "&lt;b&gt;raw&lt;/b&gt;" in rendered
    assert "<strong>加粗</strong>" in rendered


def test_switching_task_resets_mentions_and_attachment_chips(
    tmp_path: Path, qapp: object
) -> None:
    """切换/新建任务后，@ 提及、候选和旧任务芯片都不能残留。"""
    workspace_a = tmp_path / "任务A工作区"
    workspace_a.mkdir()
    a_one = workspace_a / "任务A旧图一.tif"
    a_two = workspace_a / "任务A旧图二.tif"
    _write_sample(a_one)
    _write_sample(a_two)

    workspace_b = tmp_path / "任务B工作区"
    workspace_b.mkdir()
    b_source = workspace_b / "任务B新图.tif"
    _write_sample(b_source)

    empty_workspace = tmp_path / "空工作区"

    window = MainWindow(
        workspace_root=tmp_path / "workspace", model_available_override=True
    )
    try:
        window.show()
        window.create_task_in(workspace_a, "任务 A", task_id="task-a")
        qapp.processEvents()  # type: ignore[attr-defined]

        panel = window.conversation_panel
        panel.conversation_input.setPlainText("@")
        qapp.processEvents()  # type: ignore[attr-defined]
        assert panel.mention_list.isVisible()
        assert panel.mention_list.count() == 2
        panel.select_mention(0)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert panel.mentioned_paths()

        a_one_name = a_one.name
        a_two_name = a_two.name
        chip_texts = [label.text() for label in panel.attached_labels]
        assert any(a_one_name in text for text in chip_texts)
        assert any(a_two_name in text for text in chip_texts)

        window.create_task_in(workspace_b, "任务 B", task_id="task-b")
        qapp.processEvents()  # type: ignore[attr-defined]

        assert panel.input_text() == ""
        assert panel.mentioned_paths() == []
        assert panel.mention_list.count() == 0
        assert not panel.mention_list.isVisible()
        chip_texts = [label.text() for label in panel.attached_labels]
        assert not any(a_one_name in text for text in chip_texts)
        assert not any(a_two_name in text for text in chip_texts)
        container_texts = [
            label.text()
            for label in panel.attached_container.findChildren(QLabel)
        ]
        assert not any(a_one_name in text for text in container_texts)
        assert not any(a_two_name in text for text in container_texts)
        assert any(b_source.name in text for text in chip_texts)

        # 新任务里重新输入 @，候选只能来自任务 B。
        panel.conversation_input.setPlainText("@")
        qapp.processEvents()  # type: ignore[attr-defined]
        assert panel.mention_list.isVisible()
        assert panel.mention_list.count() == 1
        candidate_texts = [
            panel.mention_list.item(index).text()
            for index in range(panel.mention_list.count())
        ]
        assert any(b_source.name in text for text in candidate_texts)
        assert not any(a_one_name in text for text in candidate_texts)
        assert not any(a_two_name in text for text in candidate_texts)
        panel.select_mention(0)
        assert panel.mentioned_paths() == [str(b_source.resolve())]

        # 切到空任务：芯片只剩提示，候选列表清空且隐藏。
        window.create_task_in(empty_workspace, "空任务", task_id="empty-task")
        qapp.processEvents()  # type: ignore[attr-defined]
        assert panel.input_text() == ""
        assert panel.mentioned_paths() == []
        assert panel.mention_list.count() == 0
        assert not panel.mention_list.isVisible()
        empty_texts = [label.text() for label in panel.attached_labels]
        assert any("未挂上文件" in text for text in empty_texts)
        assert not any(a_one_name in text for text in empty_texts)
        assert not any(a_two_name in text for text in empty_texts)
        assert not any(b_source.name in text for text in empty_texts)
    finally:
        window.close()


def test_model_settings_dialog_preserves_comments_and_blank_key(
    tmp_path: Path, qapp: object
) -> None:
    """设置保存只更新指定键，留空密钥不覆盖，也不回显完整密钥。"""
    env_path = tmp_path / ".env"
    env_path.write_text(
        "# 保留注释\nOTHER=1\nMODEL=old:model\n"
        "OPENAI_BASE_URL=https://old.invalid/v1\n"
        "OPENAI_API_KEY=existing-secret\n",
        encoding="utf-8",
    )

    dialog = ModelSettingsDialog(env_path=env_path, environ={})
    try:
        assert dialog.api_key_edit.echoMode() == QLineEdit.Password
        assert dialog.api_key_edit.text() == ""
        assert "已保存" in dialog.api_key_edit.placeholderText()
        assert dialog.model_edit.text() == "old:model"
        dialog.model_edit.setText("openai:new-model")
        dialog.base_url_edit.setText("https://new.invalid/v1")
        dialog.api_key_edit.setText("")
        dialog.proxy_check.setChecked(False)
        dialog._save()
    finally:
        dialog.close()

    text = env_path.read_text(encoding="utf-8")
    assert "# 保留注释" in text
    assert "OTHER=1" in text
    assert "OPENAI_API_KEY=existing-secret" in text
    assert "MODEL=openai:new-model" in text
    assert "OPENAI_BASE_URL=https://new.invalid/v1" in text
    assert "RSAGENT_USE_SYSTEM_PROXY=0" in text

    loaded = load_model_settings(env_path=env_path, environ={})
    assert loaded.model == "openai:new-model"
    assert loaded.base_url == "https://new.invalid/v1"
    assert loaded.api_key_configured is True
    assert loaded.use_system_proxy is False


def test_save_model_settings_can_clear_model_and_set_key(tmp_path: Path) -> None:
    """清空模型会写空 MODEL；输入新密钥时同步当前进程环境。"""
    env_path = tmp_path / ".env"
    environment: dict[str, str] = {}
    save_model_settings(
        model="openai:first",
        base_url="https://example.invalid/v1",
        api_key="new-secret",
        use_proxy=True,
        env_path=env_path,
        environ=environment,
    )
    assert environment["OPENAI_API_KEY"] == "new-secret"
    assert environment["RSAGENT_USE_SYSTEM_PROXY"] == "1"

    save_model_settings(
        model="",
        base_url="",
        api_key="",
        use_proxy=False,
        env_path=env_path,
        environ=environment,
    )
    text = env_path.read_text(encoding="utf-8")
    assert "MODEL=\n" in text
    assert "OPENAI_API_KEY=new-secret" in text
    assert environment["MODEL"] == ""
    assert environment["OPENAI_API_KEY"] == "new-secret"


def test_update_env_file_keeps_unrelated_lines(tmp_path: Path) -> None:
    """底层写入函数保留未提及变量和注释。"""
    path = tmp_path / ".env"
    path.write_text("# note\nA=1\nexport B='old value'\n", encoding="utf-8")
    update_env_file(path, {"B": "new value", "C": "3"})
    text = path.read_text(encoding="utf-8")
    assert "# note" in text
    assert "A=1" in text
    assert 'export B="new value"' in text
    assert "C=3" in text


def test_input_method_module_detection_preserves_existing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """已有模块不乱覆盖；旧 fcitx 名在只有 fcitx5 插件时改为 fcitx5。"""
    assert ensure_input_method_module({"QT_IM_MODULE": "ibus"}) == "ibus"

    env: dict[str, str] = {"XMODIFIERS": "@im=fcitx"}
    assert ensure_input_method_module(env) == "fcitx5"
    assert env["QT_IM_MODULE"] == "fcitx5"

    # 模拟 PATH 被限制且没有 XMODIFIERS：仍通过系统插件/绝对路径探测。
    monkeypatch.setattr(shutil, "which", lambda *args, **kwargs: None)
    env = {}
    assert ensure_input_method_module(env) == "fcitx5"
    assert env["QT_IM_MODULE"] == "fcitx5"
    assert "platforminputcontexts" not in env.get("QT_PLUGIN_PATH", "")

    # 用户写成旧的 fcitx 但本机只有 fcitx5 插件时，必须修正为实际模块名。
    env = {"QT_IM_MODULE": "fcitx"}
    assert ensure_input_method_module(env) == "fcitx5"
    assert env["QT_IM_MODULE"] == "fcitx5"

    from rs_agent.desktop import app as app_module

    source = inspect.getsource(app_module)
    assert source.index("    ensure_input_method_module()") < source.index(
        "QApplication([sys.argv[0]])"
    )


def test_smoke_start_writes_qt_im_module_before_qapplication(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常启动路径会在进程环境里写入可用的 QT_IM_MODULE 与插件搜索路径。"""
    monkeypatch.delenv("QT_IM_MODULE", raising=False)
    monkeypatch.delenv("XMODIFIERS", raising=False)
    monkeypatch.setenv("QT_PLUGIN_PATH", os.environ.get("QT_PLUGIN_PATH", ""))
    monkeypatch.setattr(shutil, "which", lambda *args, **kwargs: None)
    monkeypatch.setattr("rs_agent.desktop.app.load_local_env", lambda: [])

    assert desktop_main(["--smoke-test"]) == 0
    assert os.environ.get("QT_IM_MODULE") == "fcitx5"
    plugin_path = os.environ.get("QT_PLUGIN_PATH", "")
    assert plugin_path.split(os.pathsep)[0]
    assert (Path(plugin_path.split(os.pathsep)[0]) / "platforminputcontexts").is_dir()


def test_proxy_url_is_normalized_and_system_proxy_defaults_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """socks 代理改写为同主机端口 http；默认不使用系统代理。"""
    assert normalize_proxy_url("socks://127.0.0.1:7890/") == "http://127.0.0.1:7890/"
    assert (
        normalize_proxy_url("socks5://user:pass@127.0.0.1:1080")
        == "http://user:pass@127.0.0.1:1080"
    )
    assert normalize_proxy_url("http://127.0.0.1:7890/") == "http://127.0.0.1:7890/"

    env = {
        "ALL_PROXY": "socks://127.0.0.1:7890/",
        "HTTP_PROXY": "http://127.0.0.1:7890/",
        "NO_PROXY": "localhost",
    }
    with proxy_environment(env, enabled=False):
        assert "ALL_PROXY" not in env
        assert "HTTP_PROXY" not in env
        assert env["NO_PROXY"] == "localhost"
    assert env["ALL_PROXY"] == "socks://127.0.0.1:7890/"
    assert env["HTTP_PROXY"] == "http://127.0.0.1:7890/"

    env = {"ALL_PROXY": "socks://127.0.0.1:7890/"}
    with proxy_environment(env, enabled=True):
        assert env["ALL_PROXY"] == "http://127.0.0.1:7890/"
    assert env["ALL_PROXY"] == "socks://127.0.0.1:7890/"


def test_worker_hides_socks_proxy_from_httpx_and_translates_errors(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """worker 默认清理系统代理，失败信息为中文且不含密钥。"""
    monkeypatch.setenv("ALL_PROXY", "socks://127.0.0.1:7890/")
    seen: list[dict[str, str]] = []

    class FakeResult:
        output = "完成"

    class FakeAgent:
        def run_sync(self, prompt: str, **kwargs: object) -> FakeResult:
            seen.append(dict(os.environ))
            return FakeResult()

    worker = AgentWorker("测试", agent_factory=lambda _name: FakeAgent())
    completed: list[str] = []
    worker.completed.connect(completed.append)
    worker.start()
    assert worker.wait(10_000)
    qapp.processEvents()  # type: ignore[attr-defined]
    assert completed == ["完成"]
    assert "ALL_PROXY" not in seen[0]

    monkeypatch.setenv("OPENAI_API_KEY", "secret-value-123")
    message = safe_error_message(
        RuntimeError(
            "Unknown scheme for proxy URL socks://127.0.0.1:7890/ key=secret-value-123"
        )
    )
    assert "Unknown scheme" not in message
    assert "secret-value-123" not in message
    assert any("\u4e00" <= character <= "\u9fff" for character in message)
    assert "代理" in message

    timeout = safe_error_message(RuntimeError("httpx.ReadTimeout: timed out"))
    assert "超时" in timeout
    assert "timeout" not in timeout.lower()
