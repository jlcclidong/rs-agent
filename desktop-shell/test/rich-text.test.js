'use strict';

/**
 * 对话回复的安全 Markdown 子集：只验证纯解析层，不启动 Electron。
 * 渲染层仍由隐藏窗验收覆盖，这里钉住段落、列表和行内标记的结构。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const rich = require('../renderer/rich-text');

function spansText(spans) {
  return spans.map((span) => span.text).join('');
}

test('段落之间空一行，行内换行保留为同一段', () => {
  const blocks = rich.parseBlocks('第一行\n第二行\n\n下一段');
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].type, 'paragraph');
  assert.equal(blocks[0].lines.length, 2);
  assert.equal(spansText(blocks[0].lines[0]), '第一行');
  assert.equal(spansText(blocks[0].lines[1]), '第二行');
  assert.equal(spansText(blocks[1].lines[0]), '下一段');
});

test('无序列表和有序列表分组，且行内粗体/代码被识别', () => {
  const blocks = rich.parseBlocks('- **算指数**：NDVI\n- 结果写到 `results/`\n\n1. 第一步\n2. 第二步');
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].type, 'list');
  assert.equal(blocks[0].ordered, false);
  assert.deepEqual(blocks[0].items.map(spansText), [
    '算指数：NDVI',
    '结果写到 results/',
  ]);
  assert.equal(blocks[0].items[0][0].type, 'strong');
  assert.equal(blocks[0].items[1][1].type, 'code');
  assert.equal(blocks[1].type, 'list');
  assert.equal(blocks[1].ordered, true);
  assert.equal(blocks[1].items.length, 2);
});

test('标题、分隔线和代码块不会裸露 Markdown 符号', () => {
  const blocks = rich.parseBlocks('### 小标题\n\n---\n\n```text\nNDVI = (NIR - Red)\n```');
  assert.deepEqual(blocks.map((block) => block.type), [
    'heading',
    'hr',
    'code',
  ]);
  assert.equal(blocks[0].level, 3);
  assert.equal(blocks[2].text, 'NDVI = (NIR - Red)');
});

test('原始 HTML 和链接保持纯文本，不会被当成标签', () => {
  const blocks = rich.parseBlocks('<img src=x onerror=alert(1)> [链接](https://example.com)');
  assert.equal(blocks.length, 1);
  assert.equal(
    spansText(blocks[0].lines[0]),
    '<img src=x onerror=alert(1)> [链接](https://example.com)',
  );
  assert.equal(blocks[0].lines[0].every((span) => span.type === 'text'), true);
});

test('空文本不产生块', () => {
  assert.deepEqual(rich.parseBlocks(''), []);
  assert.deepEqual(rich.parseBlocks('\n\n  \n'), []);
});
