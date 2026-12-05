// admin/fields.js —— 通用字段控件：双语并排输入框 + 可重绘的列表编辑器 + 右侧抽屉。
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
//
// 列表有两种形态（都由 listEditor 渲染，字段控件始终是 admin.js 的 renderNode，
// 这里只负责「外壳」与交互）：
//   variant: 'rows'    —— 面板里的列表：一行一条（摘要 + 编辑/↑/↓/删除 + 拖拽），
//                         字段在右侧抽屉里编辑；抽屉里的修改落在深拷贝上。
//   variant: 'inline'  —— 抽屉里嵌套的小数组（badges / paragraphs）：字段直接摊开。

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

  // ------------------------------------------------------------ 右侧抽屉
  //
  // 一个页面只有一只抽屉（#drawer-root 挂载点写在 templates/admin.html 里），
  // 结构在这里按需构建：遮罩 + 面板（标题 / 可滚动正文 / 固定底栏）。
  // 打开时锁背景滚动，Esc / 点遮罩 / 「取消」都走 cancel，不碰深拷贝之外的任何东西。

  let drawerShell = null;
  let drawerState = null;      // { onSave, onCancel }
  let drawerReturnFocus = null;

  function ensureShell() {
    if (drawerShell) return drawerShell;

    let root = document.querySelector('#drawer-root');
    if (!root) {
      // 外壳模板缺失时兜底：动态建一个挂载点，后台不至于完全打不开抽屉。
      root = el('div');
      root.id = 'drawer-root';
      root.hidden = true;
      document.body.append(root);
    }
    root.replaceChildren();

    const overlay = el('div', 'drawer-overlay');

    const panel = el('aside', 'drawer');
    panel.tabIndex = -1;
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 'drawer-title');

    const head = el('header', 'drawer-head');
    const title = el('h2', 'drawer-title');
    title.id = 'drawer-title';
    head.append(title, makeButton('关闭', 'btn btn-small', () => cancelDrawer()));

    const body = el('div', 'drawer-body');
    body.id = 'drawer-body';

    const foot = el('footer', 'drawer-foot');
    const cancelBtn = makeButton('取消', 'btn', () => cancelDrawer());
    cancelBtn.id = 'drawer-cancel';
    const saveBtn = makeButton('保存', 'btn btn-primary', () => saveDrawer());
    saveBtn.id = 'drawer-save';
    foot.append(cancelBtn, saveBtn);

    panel.append(head, body, foot);
    root.append(overlay, panel);

    // 点遮罩 = 取消；点面板内部不会冒泡到这里（overlay 是面板的兄弟节点）。
    overlay.addEventListener('click', () => cancelDrawer());

    drawerShell = { root, overlay, panel, title, body, saveBtn, cancelBtn };
    return drawerShell;
  }

  function closeShell() {
    const shell = drawerShell;
    const previous = drawerReturnFocus;
    drawerState = null;
    drawerReturnFocus = null;
    document.body.classList.remove('drawer-open');
    if (shell) {
      shell.root.hidden = true;
      shell.body.replaceChildren();
    }
    // 关掉后把焦点还给触发它的那一行，键盘用户不会丢位置。
    if (previous && typeof previous.focus === 'function') previous.focus();
  }

  /** 保存当前抽屉；返回是否真的有抽屉可存。 */
  function saveDrawer() {
    const state = drawerState;
    if (!state) return false;
    closeShell();
    if (state.onSave) state.onSave();
    return true;
  }

  /** 丢弃当前抽屉。 */
  function cancelDrawer() {
    const state = drawerState;
    if (!state) return false;
    closeShell();
    if (state.onCancel) state.onCancel();
    return true;
  }

  /**
   * 打开抽屉。render(body) 由调用方填充正文（列表条目 = admin.js 的 renderNode）。
   * 只允许一只抽屉：先取消上一只（正常情况下不会发生，遮罩挡住了背景）。
   */
  function openDrawer(opts) {
    const shell = ensureShell();
    cancelDrawer();
    drawerState = { onSave: opts.onSave, onCancel: opts.onCancel };
    shell.title.textContent = opts.title || '';
    shell.body.replaceChildren();
    if (opts.render) opts.render(shell.body);
    drawerReturnFocus = document.activeElement && document.activeElement.focus
      ? document.activeElement
      : null;
    shell.root.hidden = false;
    // 锁背景滚动（CSS：body.drawer-open { overflow: hidden }）。
    document.body.classList.add('drawer-open');
    shell.panel.focus();
  }

  // 抽屉打开时接管 Esc / Ctrl+S（捕获阶段，先于 admin.js 挂在 document 上的全局
  // Ctrl+S 保存）。抽屉里的 Ctrl+S 等于点「保存」，绝不会把整页内容提交上去。
  // 例外：媒体库选图弹窗（<dialog>）开着时，Esc 归它自己关，不能顺手把抽屉也取消。
  document.addEventListener('keydown', (event) => {
    if (!drawerState) return;
    if (document.querySelector('dialog[open]')) return;
    const key = String(event.key || '');
    const saveKey = (event.ctrlKey || event.metaKey) && key.toLowerCase() === 's';
    if (key === 'Escape' || saveKey) {
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === 'function') {
        event.stopImmediatePropagation();
      }
      if (key === 'Escape') cancelDrawer();
      else saveDrawer();
    }
  }, true);

  // ------------------------------------------------------------ 列表编辑器

  /**
   * 列表编辑器。
   *
   * 路径里的下标每次重绘都会重新计算，所以「删除第 2 条」不会让后面几条的
   * 输入框绑到错误的字段上（v1 用 DOM 下标，删一条就全错位）。
   *
   * @param {object} cfg
   * @param {string} cfg.label        列表标题
   * @param {string} cfg.path         列表的点号路径
   * @param {function(): Array} cfg.getItems  现读当前数组
   * @param {function(string, Array): void} cfg.onChange
   * @param {'rows'|'inline'} [cfg.variant]
   *        rows（默认）= 行 + 抽屉；inline = 字段直接摊开的小卡片（抽屉里的嵌套数组）
   * @param {function(*, number, string): HTMLElement} cfg.renderItem  仅 inline 用
   * @param {function(string, *): object} [cfg.editItem]
   *        rows 用：开始编辑一条，返回 {render(body), finish(), cancel()}；
   *        finish() 返回改完的条目并结束深拷贝作用域，cancel() 丢弃拷贝。
   * @param {function(): *} cfg.newItem   新增条目的模板（必须字段齐全）
   * @param {string} [cfg.addLabel]
   * @param {function(*, number): {title: string, meta: string}} [cfg.summaryOf]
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
    const inline = cfg.variant === 'inline';

    const wrap = el('div', inline ? 'list-editor list-inline' : 'list-editor');

    const head = el('div', 'list-head');
    const count = el('span', 'list-count');
    head.append(el('span', 'list-title', label), count);

    const rows = el('div', inline ? 'list-rows inline-rows' : 'list-rows');
    const add = makeButton(addLabel || '新增', 'add-btn', addItem);

    wrap.append(head, rows, add);

    function items() {
      const value = getItems();
      return Array.isArray(value) ? value : [];
    }

    function commit(next, focusIndex) {
      onChange(path, next);
      redraw(focusIndex);
    }

    function redraw(focusIndex) {
      const list = items();
      rows.replaceChildren();
      count.textContent = `（${list.length} 项）`;

      if (!list.length) {
        rows.append(el('div', 'list-empty', emptyHint || '（空列表，点下面的按钮新增）'));
        return;
      }

      list.forEach((item, index) => {
        rows.append(inline ? renderInlineRow(item, index) : renderRow(item, index));
      });

      // 重绘后把焦点放回刚被移动/新增的那一行，键盘用户不会丢位置。
      if (typeof focusIndex === 'number' && rows.children[focusIndex]) {
        const target = rows.children[focusIndex];
        target.tabIndex = -1;
        if (typeof target.focus === 'function') target.focus();
      }
    }

    function move(index, delta) {
      const list = items();
      const target = index + delta;
      if (target < 0 || target >= list.length) return;
      const next = list.slice();
      [next[index], next[target]] = [next[target], next[index]];
      commit(next, target);
    }

    function remove(index) {
      const next = items().slice();
      next.splice(index, 1);
      // 删完聚焦到原位置的下一行（删的是最后一行则聚焦新的最后一行）。
      commit(next, Math.min(index, next.length - 1));
    }

    // ------------------------------------------------------------ 行 + 抽屉（rows）

    function rowSummary(item, index) {
      const result = summaryOf ? summaryOf(item, index) : null;
      return {
        title: result && result.title ? result.title : `条目 ${index + 1}`,
        meta: result && result.meta ? result.meta : '',
      };
    }

    function renderRow(item, index) {
      const row = el('div', 'list-row');
      row.setAttribute('draggable', 'true');
      row.tabIndex = -1;

      row.append(el('span', 'row-handle', '⋮⋮'));

      const summary = rowSummary(item, index);
      const main = el('div', 'row-main');
      const line = el('div', 'row-line');
      line.append(
        el('span', 'row-index', `#${index + 1}`),
        el('span', 'row-text', summary.title),
      );
      main.append(line);
      if (summary.meta) main.append(el('span', 'row-meta', summary.meta));
      row.append(main);

      const tools = el('div', 'row-tools');
      const edit = makeButton('编辑', 'row-btn', () => editAt(index));
      edit.setAttribute('aria-label', `编辑第 ${index + 1} 条`);
      const up = makeButton('↑', 'row-btn', () => move(index, -1));
      up.title = '上移';
      up.setAttribute('aria-label', `上移第 ${index + 1} 条`);
      const down = makeButton('↓', 'row-btn', () => move(index, 1));
      down.title = '下移';
      down.setAttribute('aria-label', `下移第 ${index + 1} 条`);
      const del = makeButton('删除', 'row-btn row-btn-danger', () => remove(index));
      del.setAttribute('aria-label', `删除第 ${index + 1} 条`);
      tools.append(edit, up, down, del);
      row.append(tools);

      bindDrag(row, index);
      return row;
    }

    function editAt(index) {
      const list = items();
      if (!cfg.editItem || index < 0 || index >= list.length) return;
      const itemPath = `${path}.${index}`;
      const handle = cfg.editItem(itemPath);
      openDrawer({
        title: `编辑${label}`,
        render: (body) => handle.render(body),
        onSave: () => {
          const value = handle.finish();
          const next = items().slice();
          next[index] = value;
          // 替换整个对象（不是逐字段赋值），再走统一的 onChange → markDirty → 重绘。
          commit(next, index);
        },
        onCancel: () => handle.cancel(),
      });
    }

    // ------------------------------------------------------------ 拖拽排序
    //
    // 只用 HTML5 拖放（触屏不支持也没关系：↑/↓ 一直在，功能不依赖拖拽）。
    // 按钮上按下不开始拖拽；指示线按鼠标落在行的上半/下半决定插在前后。

    let dragFrom = -1;

    function clearDropMarks() {
      Array.prototype.forEach.call(rows.children, (child) => {
        child.classList.remove('drop-before', 'drop-after');
      });
    }

    function clearDragState() {
      dragFrom = -1;
      clearDropMarks();
      Array.prototype.forEach.call(rows.children, (child) => {
        child.classList.remove('dragging');
      });
    }

    function dropPosition(row, event) {
      const rect = row.getBoundingClientRect();
      const middle = rect.top + rect.height / 2;
      return event.clientY < middle ? 'before' : 'after';
    }

    function moveByDrag(from, over, position) {
      const list = items();
      if (from < 0 || from >= list.length || over < 0 || over >= list.length) return;
      let target = position === 'before' ? over : over + 1;
      if (from < target) target -= 1;
      if (target === from) return;
      const next = list.slice();
      const moved = next.splice(from, 1)[0];
      next.splice(target, 0, moved);
      commit(next, target);
    }

    function bindDrag(row, index) {
      row.addEventListener('dragstart', (event) => {
        // 在按钮上按下不算拖拽（否则点「编辑」时手一抖就变成拖动）。
        if (event.target && event.target.closest && event.target.closest('button')) {
          event.preventDefault();
          return;
        }
        dragFrom = index;
        row.classList.add('dragging');
        if (event.dataTransfer) {
          event.dataTransfer.effectAllowed = 'move';
          try {
            event.dataTransfer.setData('text/plain', String(index));
          } catch (err) {
            // 个别浏览器在非用户手势下限制 setData；不影响本页内的拖拽。
          }
        }
      });

      row.addEventListener('dragover', (event) => {
        if (dragFrom < 0) return;
        event.preventDefault();
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
        const position = dropPosition(row, event);
        clearDropMarks();
        row.classList.add(position === 'before' ? 'drop-before' : 'drop-after');
      });

      row.addEventListener('dragleave', (event) => {
        if (event.relatedTarget && row.contains(event.relatedTarget)) return;
        row.classList.remove('drop-before', 'drop-after');
      });

      row.addEventListener('drop', (event) => {
        if (dragFrom < 0) return;
        event.preventDefault();
        const position = dropPosition(row, event);
        const from = dragFrom;
        clearDragState();
        moveByDrag(from, index, position);
      });

      row.addEventListener('dragend', () => { clearDragState(); });
    }

    // ------------------------------------------------------------ 嵌套数组（inline）

    function renderInlineRow(item, index) {
      const itemPath = `${path}.${index}`;
      const card = el('div', 'inline-item');
      card.tabIndex = -1;

      const headRow = el('div', 'inline-head');
      const tools = el('div', 'row-tools inline-tools');
      const up = makeButton('↑', 'row-btn', () => move(index, -1));
      up.title = '上移';
      up.setAttribute('aria-label', `上移第 ${index + 1} 项`);
      const down = makeButton('↓', 'row-btn', () => move(index, 1));
      down.title = '下移';
      down.setAttribute('aria-label', `下移第 ${index + 1} 项`);
      const del = makeButton('删除', 'row-btn row-btn-danger', () => remove(index));
      del.setAttribute('aria-label', `删除第 ${index + 1} 项`);
      tools.append(up, down, del);
      headRow.append(el('span', 'row-index', `#${index + 1}`), tools);

      const body = el('div', 'inline-body');
      body.append(renderItem(item, index, itemPath));

      card.append(headRow, body);
      return card;
    }

    function addItem() {
      // rows 形态：先进抽屉填模板，保存时才 push 进数组。
      if (!inline && cfg.editItem) {
        const seed = newItem();
        const index = items().length;
        const itemPath = `${path}.${index}`;
        const handle = cfg.editItem(itemPath, seed);
        openDrawer({
          title: `新增${label}`,
          render: (body) => handle.render(body),
          onSave: () => {
            const value = handle.finish();
            const next = items().concat([value]);
            commit(next, next.length - 1);
          },
          onCancel: () => handle.cancel(),
        });
        return;
      }
      const next = items().concat([newItem()]);
      commit(next, next.length - 1);
    }

    redraw();
    return wrap;
  }

  NS.el = el;
  NS.makeButton = makeButton;
  NS.bilingualField = bilingualField;
  NS.listEditor = listEditor;
  // admin.js 切标签页时关抽屉（丢弃深拷贝）；Ctrl+S 的全局保存也用它规避。
  NS.closeDrawer = cancelDrawer;
  NS.isDrawerOpen = () => drawerState !== null;
}(window.HomepageAdmin = window.HomepageAdmin || {}));
