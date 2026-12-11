'use strict';

/**
 * 对话回复的安全 Markdown 子集。
 *
 * 只解析段落、列表、标题、分隔线、代码块和少量行内标记（粗体、斜体、
 * 行内代码）。输出全部由 createTextNode / strong / em / code 等真实 DOM
 * 节点组成，不经过 innerHTML；链接、图片和原始 HTML 都按纯文本显示，
 * 避免把模型输出当成标签执行。
 *
 * 解析层（parseInline / parseBlocks）不依赖 DOM，Node 测试可直接 require。
 */
(function initRichText(root) {
  // 粗体放在斜体前面，避免 **重点** 被当成两个 *重点*。
  const INLINE_PATTERN = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\n]+\*)/g;

  function parseInline(value) {
    const text = String(value ?? '');
    if (!text) {
      return [];
    }
    const spans = [];
    let lastIndex = 0;
    let match;
    INLINE_PATTERN.lastIndex = 0;
    while ((match = INLINE_PATTERN.exec(text)) !== null) {
      if (match.index > lastIndex) {
        spans.push({ type: 'text', text: text.slice(lastIndex, match.index) });
      }
      const token = match[0];
      if (token.startsWith('**')) {
        spans.push({ type: 'strong', text: token.slice(2, -2) });
      } else if (token.startsWith('`')) {
        spans.push({ type: 'code', text: token.slice(1, -1) });
      } else {
        spans.push({ type: 'em', text: token.slice(1, -1) });
      }
      lastIndex = match.index + token.length;
    }
    if (lastIndex < text.length) {
      spans.push({ type: 'text', text: text.slice(lastIndex) });
    }
    return spans;
  }

  /**
   * 把整段回复拆成块。
   *
   * 返回的块类型：
   * - paragraph：{ lines: spans[][] }，行内换行渲染成 <br>；
   * - list：{ ordered, items: spans[][] }；
   * - heading：{ level, spans }；
   * - code：{ text }；
   * - hr：{}
   */
  function parseBlocks(value) {
    const text = String(value ?? '').replace(/\r\n?/g, '\n');
    const lines = text.split('\n');
    const blocks = [];
    let paragraph = null;
    let list = null;
    let fence = null;

    function closeParagraph() {
      paragraph = null;
    }

    function closeList() {
      list = null;
    }

    for (const rawLine of lines) {
      const line = rawLine.replace(/\s+$/, '');
      if (fence !== null) {
        if (/^\s*```/.test(line)) {
          blocks.push({ type: 'code', text: fence.lines.join('\n') });
          fence = null;
        } else {
          fence.lines.push(rawLine);
        }
        continue;
      }
      if (/^\s*```/.test(line)) {
        closeParagraph();
        closeList();
        fence = { lines: [] };
        continue;
      }
      if (!line.trim()) {
        closeParagraph();
        closeList();
        continue;
      }
      const heading = /^(#{1,6})\s+(.*)$/.exec(line);
      if (heading !== null) {
        closeParagraph();
        closeList();
        blocks.push({
          type: 'heading',
          level: heading[1].length,
          spans: parseInline(heading[2].trim()),
        });
        continue;
      }
      if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
        closeParagraph();
        closeList();
        blocks.push({ type: 'hr' });
        continue;
      }
      const unordered = /^\s*[-*+]\s+(.*)$/.exec(line);
      const ordered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
      if (unordered !== null || ordered !== null) {
        closeParagraph();
        const nextOrdered = ordered !== null;
        if (list === null || list.ordered !== nextOrdered) {
          list = { type: 'list', ordered: nextOrdered, items: [] };
          blocks.push(list);
        }
        list.items.push(parseInline((unordered || ordered)[1]));
        continue;
      }
      // 引用块先按普通段落显示，避免 > 符号裸露；不做嵌套引用。
      const paragraphLine = line.replace(/^\s*>\s?/, '');
      closeList();
      if (paragraph === null) {
        paragraph = { type: 'paragraph', lines: [] };
        blocks.push(paragraph);
      }
      paragraph.lines.push(parseInline(paragraphLine));
    }
    if (fence !== null) {
      blocks.push({ type: 'code', text: fence.lines.join('\n') });
    }
    return blocks;
  }

  function appendInline(container, spans, doc) {
    for (const span of spans) {
      if (span.type === 'strong') {
        const node = doc.createElement('strong');
        node.textContent = span.text;
        container.appendChild(node);
      } else if (span.type === 'em') {
        const node = doc.createElement('em');
        node.textContent = span.text;
        container.appendChild(node);
      } else if (span.type === 'code') {
        const node = doc.createElement('code');
        node.textContent = span.text;
        container.appendChild(node);
      } else {
        container.appendChild(doc.createTextNode(span.text));
      }
    }
  }

  /** 把安全 Markdown 子集追加到指定容器。浏览器侧使用。 */
  function appendTo(container, value) {
    const doc = root && root.document;
    if (!container || !doc) {
      return container;
    }
    for (const block of parseBlocks(value)) {
      if (block.type === 'paragraph') {
        const node = doc.createElement('p');
        block.lines.forEach((spans, index) => {
          if (index > 0) {
            node.appendChild(doc.createElement('br'));
          }
          appendInline(node, spans, doc);
        });
        container.appendChild(node);
      } else if (block.type === 'list') {
        const node = doc.createElement(block.ordered ? 'ol' : 'ul');
        for (const item of block.items) {
          const entry = doc.createElement('li');
          appendInline(entry, item, doc);
          node.appendChild(entry);
        }
        container.appendChild(node);
      } else if (block.type === 'heading') {
        const node = doc.createElement(`h${Math.min(6, block.level + 2)}`);
        appendInline(node, block.spans, doc);
        container.appendChild(node);
      } else if (block.type === 'code') {
        const pre = doc.createElement('pre');
        const code = doc.createElement('code');
        code.textContent = block.text;
        pre.appendChild(code);
        container.appendChild(pre);
      } else if (block.type === 'hr') {
        container.appendChild(doc.createElement('hr'));
      }
    }
    return container;
  }

  const api = { parseBlocks, parseInline, appendTo };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.rsAgentRichText = api;
  }
})(typeof window !== 'undefined' ? window : null);
