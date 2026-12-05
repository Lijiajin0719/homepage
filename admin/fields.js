// admin/fields.js —— 通用字段控件：双语并排输入框 + 可重绘的列表编辑器。
//
// 【为什么不是 ES module】本机 Python（Windows / Anaconda 3.11）的 mimetypes 从注册表
// 读到 .js → text/plain，Flask 的 send_from_directory 于是用
// `Content-Type: text/plain` 返回 /admin/*.js。浏览器对 <script type="module"> 强制
// 要求 JavaScript MIME 类型，text/plain 会直接报
// "Failed to load module script" 并让整个后台白屏；经典 <script src> 没有 nosniff
// 头时会被正常嗅探执行。所以这里用经典脚本 + 全局命名空间，不改后端也能跑。
//
// 约定：所有 DOM 一律用 createElement / textContent 构建，不做任何 HTML 字符串拼接；
// 也不使用浏览器原生的阻塞式对话框——错误与二次确认全部走页面内面板。

(function (NS) {
  'use strict';

  /** 建一个元素；text 用 textContent 写入（杜绝把后端或用户输入当 HTML 解析）。 */
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  /** 建一个 type=button 的按钮。 */
  function makeButton(text, className, handler) {
    const node = el('button', className, text);
    node.type = 'button';
    if (handler) node.addEventListener('click', handler);
    return node;
  }

  // 超过这个长度的单行文本改用 <textarea>，否则输入框里根本看不全。
  const LONG_TEXT = 120;

  /**
   * 双语字段：左右两个输入框，缺失一侧红色左边框。
   *
   * getValue() 必须每次现读当前值。setPath 写回时用**新对象**替换旧引用，
   * 如果输入事件里 spread 的是渲染时捕获的旧对象，「先改中文再改英文」
   * 会把中文那次修改整个丢掉（简报 v1 方案里的数据丢失 bug）。
   *
   * @param {string} label        中文标签
   * @param {string} path         点号路径，交给 onChange
   * @param {function(): object} getValue  返回当前 {zh, en}（可能是 undefined）
   * @param {function(string, object): void} onChange
   * @param {{long?: boolean}} [options]  long=true 强制用 <textarea>
   */
  function bilingualField(label, path, getValue, onChange, options) {
    const opts = options || {};
    const wrap = el('div', 'field field-bilingual');
    wrap.append(el('label', 'field-label', label));

    const row = el('div', 'bilingual-row');
    ['zh', 'en'].forEach((lang) => {
      const current = getValue() || {};
      const text = typeof current[lang] === 'string' ? current[lang] : '';

      const box = el('div', `lang-box lang-${lang}`);
      const tag = el('span', 'lang-tag', lang === 'zh' ? '中文' : 'English');

      const useTextarea = opts.long === true || text.length > LONG_TEXT;
      const input = el(useTextarea ? 'textarea' : 'input');
      if (useTextarea) input.rows = 4;
      else input.type = 'text';
      input.value = text;
      input.dataset.path = `${path}.${lang}`;

      const sync = () => box.classList.toggle('missing', input.value.trim() === '');
      input.addEventListener('input', () => {
        sync();
        // 关键：spread 的是 getValue() 现读回来的对象，不是渲染时捕获的旧引用。
        onChange(path, Object.assign({}, getValue() || {}, { [lang]: input.value }));
      });
      sync();

      box.append(tag, input);
      row.append(box);
    });
    wrap.append(row);
    return wrap;
  }

  /**
   * 列表编辑器：条目用 <details> 折叠，重排/删除/新增后整块重绘。
   *
   * 路径里的下标每次重绘都会重新计算，所以「删除第 2 条」不会让后面几条的
   * 输入框绑到错误的字段上（v1 用 DOM 下标，删一条就全错位）。
   *
   * @param {object} cfg
   * @param {string} cfg.label        列表标题
   * @param {string} cfg.path         列表的点号路径
   * @param {function(): Array} cfg.getItems  现读当前数组
   * @param {function(string, Array): void} cfg.onChange
   * @param {function(*, number, string): HTMLElement} cfg.renderItem
   * @param {function(): *} cfg.newItem   新增条目的模板（必须字段齐全）
   * @param {string} [cfg.addLabel]
   * @param {function(*, number): string} [cfg.summaryOf]  折叠时显示的摘要
   * @param {string} [cfg.emptyHint]
   */
  function listEditor(cfg) {
    const label = cfg.label;
    const path = cfg.path;
    const getItems = cfg.getItems;
    const onChange = cfg.onChange;
    const renderItem = cfg.renderItem;
    const newItem = cfg.newItem;
    const addLabel = cfg.addLabel;
    const summaryOf = cfg.summaryOf;
    const emptyHint = cfg.emptyHint;

    const wrap = el('div', 'list-editor');

    const head = el('div', 'list-head');
    const count = el('span', 'list-count');
    const expandAll = makeButton('全部展开', 'link-btn', () => setAllOpen(true));
    const collapseAll = makeButton('全部折叠', 'link-btn', () => setAllOpen(false));
    head.append(el('span', 'list-title', label), count, expandAll, collapseAll);

    const rows = el('div', 'list-rows');
    const add = makeButton(addLabel || '新增', 'add-btn', addItem);

    wrap.append(head, rows, add);

    // 列表条目不多时默认展开；刚新增的那一条强制展开并滚到可见处。
    const AUTO_OPEN_MAX = 4;
    let justAdded = -1;

    function items() {
      const value = getItems();
      return Array.isArray(value) ? value : [];
    }

    function setAllOpen(open) {
      Array.from(rows.children).forEach((child) => {
        if (child.tagName === 'DETAILS') child.open = open;
      });
    }

    function redraw() {
      const list = items();
      rows.replaceChildren();
      count.textContent = `（${list.length} 项）`;

      if (!list.length) {
        rows.append(el('div', 'list-empty', emptyHint || '（空列表，点下面的按钮新增）'));
        justAdded = -1;
        return;
      }

      list.forEach((item, index) => {
        const itemPath = `${path}.${index}`;
        const row = el('details', 'list-row');
        row.open = list.length <= AUTO_OPEN_MAX || index === justAdded;

        const summary = el('summary', 'row-summary');
        const text = el('span', 'row-text');
        summary.append(el('span', 'row-index', `#${index + 1}`), text);

        const body = el('div', 'row-body');
        body.append(renderItem(item, index, itemPath));

        const tools = el('div', 'row-tools');
        tools.append(
          makeButton('↑ 上移', 'row-btn', () => move(index, -1)),
          makeButton('↓ 下移', 'row-btn', () => move(index, 1)),
          makeButton('删除', 'row-btn row-btn-danger', () => remove(index)),
        );
        body.append(tools);

        row.append(summary, body);
        // 摘要每次现读 items()[index]：bilingual 元素写回时整个元素会被替换，
        // 捕获的 item 引用会变旧。
        const refreshSummary = () => {
          text.textContent = summaryOf ? summaryOf(items()[index], index) : '';
        };
        refreshSummary();
        row.addEventListener('input', refreshSummary);
        rows.append(row);
      });

      justAdded = -1;
    }

    function commit(next) {
      onChange(path, next);
      redraw();
    }

    function move(index, delta) {
      const list = items();
      const target = index + delta;
      if (target < 0 || target >= list.length) return;
      const next = list.slice();
      [next[index], next[target]] = [next[target], next[index]];
      commit(next);
    }

    function remove(index) {
      const next = items().slice();
      next.splice(index, 1);
      commit(next);
    }

    function addItem() {
      const next = items().concat([newItem()]);
      justAdded = next.length - 1;
      commit(next);
      const last = rows.lastElementChild;
      if (last && typeof last.scrollIntoView === 'function') {
        last.scrollIntoView({ block: 'nearest' });
      }
    }

    redraw();
    return wrap;
  }

  NS.el = el;
  NS.makeButton = makeButton;
  NS.bilingualField = bilingualField;
  NS.listEditor = listEditor;
}(window.HomepageAdmin = window.HomepageAdmin || {}));
