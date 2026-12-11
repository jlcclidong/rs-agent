'use strict';

/**
 * 方案卡角色行布局回归：
 *
 * 角色容器必须是独立的 div.plan-roles，不能复用两列的 dl.plan-lead；否则红光 /
 * 近红外两行会被塞进同一水平行，影像与波段下拉互相叠压。这里用隐藏 Electron
 * 窗口读取真实 getBoundingClientRect，确认两个角色各自独占一行、控件不重叠。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');

const ROOT = path.resolve(__dirname, '..');

function captureSink() {
  let text = '';
  return {
    write(chunk) {
      text += String(chunk);
      return true;
    },
    text() {
      return text;
    },
  };
}

function parseWorkspaceResult(output) {
  const line = output
    .split(/\r?\n/)
    .find((item) => item.startsWith('WORKSPACE_RESULT '));
  assert.ok(line, `隐藏窗钩子未输出 WORKSPACE_RESULT：\n${output}`);
  return JSON.parse(line.slice('WORKSPACE_RESULT '.length));
}

async function runWorkspace(steps) {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-role-layout-'));
  const configHome = path.join(base, 'config');
  fs.mkdirSync(configHome, { recursive: true });
  const spec = path.join(base, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: path.join(base, 'workspace'),
      // userData（recent-tasks.json、模型配置）必须指向临时目录，避免旧任务污染断言。
      XDG_CONFIG_HOME: configHome,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), base, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：方案卡角色容器是 div.plan-roles，红光/近红外各占一行且控件不重叠', {
  timeout: 120000,
}, async (t) => {
  const run = await runWorkspace([
    // 空卡也有两个角色行，足以覆盖容器种类与行间布局。
    { type: 'submitComposer', text: '算 NDVI' },
  ]);
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const snapshot = run.payload.steps[0].snapshot;
  assert.equal(snapshot.planVisible, true, '关键词意图应直接出方案卡');

  const container = snapshot.planRolesContainer;
  assert.ok(container, '快照应带角色容器信息');
  assert.equal(container.tag, 'div', '角色容器必须是 div，不能再用 dl');
  const classes = container.className.split(/\s+/).filter(Boolean);
  assert.ok(classes.includes('plan-roles'), `角色容器缺少 plan-roles：${container.className}`);
  assert.ok(!classes.includes('plan-lead'), `角色容器不能再复用 plan-lead：${container.className}`);

  const rows = snapshot.planRoleLayout;
  assert.equal(rows.length, 2, 'NDVI 卡片应有两个角色行');
  assert.deepEqual(rows.map((row) => row.role), ['red', 'nir']);

  // 两个角色必须竖直排开：下一行顶边不能压到上一行底边之上。
  for (let index = 1; index < rows.length; index += 1) {
    const previous = rows[index - 1];
    const current = rows[index];
    assert.ok(
      current.rect.top >= previous.rect.bottom - 1,
      `角色行 ${current.role} 与 ${previous.role} 仍在同一水平行挤叠：`
        + `${current.rect.top} < ${previous.rect.bottom}`,
    );
  }

  for (const row of rows) {
    assert.ok(row.rect.width > 0 && row.rect.height > 0, `${row.role} 角色行没有实际尺寸`);
    assert.equal(row.selects.length, 2, `${row.role} 应有影像与波段两个下拉`);

    const [imageSelect, bandSelect] = row.selects;
    // 同一行内影像与波段不得重叠：要么左右排开，要么窄屏换行后上下排开。
    const sideBySide = imageSelect.rect.right <= bandSelect.rect.left + 0.5;
    const stacked = bandSelect.rect.top >= imageSelect.rect.bottom - 0.5;
    assert.ok(
      sideBySide || stacked,
      `${row.role} 的影像与波段选择器重叠：`
        + `${JSON.stringify(imageSelect.rect)} / ${JSON.stringify(bandSelect.rect)}`,
    );

    // 两个下拉都必须落在本角色行内，不能被容器裁切或横向溢出。
    for (const select of row.selects) {
      assert.ok(
        select.rect.left >= row.rect.left - 0.5 && select.rect.right <= row.rect.right + 0.5,
        `${select.label} 超出角色行边界：${JSON.stringify(select.rect)} / ${JSON.stringify(row.rect)}`,
      );
    }

    // 状态文字（如「未选择影像」「待确认」）也不能压在下拉上。
    if (row.status && row.status.width > 0) {
      const statusClear = row.status.left >= bandSelect.rect.right - 0.5
        || row.status.top >= bandSelect.rect.bottom - 0.5;
      assert.ok(
        statusClear,
        `${row.role} 的状态文字压住波段选择器：`
          + `${JSON.stringify(row.status)} / ${JSON.stringify(bandSelect.rect)}`,
      );
    }
  }
});
