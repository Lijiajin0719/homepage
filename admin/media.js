// admin/media.js —— 媒体库：拖拽 / 粘贴 / 点选上传、缩略图网格、删除（409 时显示引用位置）。
//
// 依赖注入：api 由 admin.js 传进来，保证所有 fetch 都走同一个封装。
// 经典脚本（非 ES module）的原因见 fields.js 顶部说明。

(function (NS) {
  'use strict';

  const el = NS.el;
  const makeButton = NS.makeButton;

  const ACCEPT = 'image/png,image/jpeg,image/gif,image/webp';

  // ------------------------------------------------------------ 粘贴接管的单例路由
  //
  // 早期版本在 initMedia 里 document.addEventListener('paste', …)：每进出一次媒体库
  // 就多挂一个监听器，旧监听器的 isActive 闭包共享 currentTab 不会失效，于是
  // 「进出 3 次 → 一次 Ctrl+V 触发 3 次 /api/upload，同一张图被传 3 份」。
  //
  // 改成：document 上永远只有**一个** paste 监听器，它把事件转发给 activeMedia
  // 指向的「当前挂载的那一个实例」。initMedia 再怎么重跑都不会叠加监听器。

  let activeMedia = null;
  let pasteBound = false;

  function onDocumentPaste(event) {
    if (!activeMedia) return;
    activeMedia.handlePaste(event);
  }

  function bindPasteOnce() {
    if (pasteBound) return;
    pasteBound = true;
    document.addEventListener('paste', onDocumentPaste);
  }

  function fetchNames(api) {
    return api('/api/images').then((data) => (Array.isArray(data.images) ? data.images : []));
  }

  function makeCell(name, handlers) {
    const onPick = handlers.onPick;
    const onDelete = handlers.onDelete;
    const cell = el('figure', 'media-cell');
    const img = el('img', 'media-img');
    img.src = `/assets/images/${encodeURIComponent(name)}`;
    img.alt = name;
    img.loading = 'lazy';
    if (onPick) {
      img.classList.add('clickable');
      img.title = '点击复制路径';
      img.addEventListener('click', () => onPick(`assets/images/${name}`));
    }
    const caption = el('figcaption', 'media-cap', name);
    cell.append(img, caption);

    if (onDelete) {
      const tools = el('div', 'media-tools');
      const del = makeButton('删除', 'btn btn-small btn-danger');
      let armed = false;
      del.addEventListener('click', () => {
        if (!armed) {
          armed = true;
          del.textContent = '确认删除？';
          return;
        }
        del.disabled = true;
        onDelete(name, () => {
          armed = false;
          del.disabled = false;
          del.textContent = '删除';
        });
      });
      tools.append(del);
      cell.append(tools);
    }
    return cell;
  }

  /**
   * 在 root 里搭出媒体库并接管上传。
   *
   * @param {HTMLElement} root
   * @param {object} deps
   * @param {function(string, object=): Promise<object>} deps.api
   * @param {function(): boolean} [deps.isActive]  只有当前标签页是媒体库时才响应粘贴
   * @param {function(string): void} [deps.onPick]
   * @param {function(string): void} [deps.onError]
   * @param {function(string): Promise<void>} [deps.onUploaded]
   * @param {function(string): Promise<void>} [deps.onDeleted]
   * @returns {{refresh: function, upload: function, handlePaste: function, destroy: function}}
   *          destroy() 摘掉粘贴接管（换标签页时由 admin.js 调用）。
   */
  function initMedia(root, deps) {
    const api = deps.api;
    const isActive = deps.isActive;
    const onPick = deps.onPick;
    const onError = deps.onError;
    const onUploaded = deps.onUploaded;
    const onDeleted = deps.onDeleted;
    root.replaceChildren();

    const wrap = el('div', 'media');

    const drop = el('div', 'media-drop');
    drop.id = 'media-drop';
    drop.tabIndex = 0;
    const file = el('input');
    file.type = 'file';
    file.id = 'media-file';
    file.multiple = true;
    file.accept = ACCEPT;
    file.hidden = true;
    drop.append(
      el('p', 'media-drop-text', '拖拽图片到这里，或点击选择文件；也可以直接 Ctrl+V 粘贴截图'),
      el('p', 'muted', '支持 PNG / JPEG / GIF / WebP，单张不超过 8MB，长边超过 2400px 会自动缩小。点击缩略图可复制路径。'),
      file,
    );

    const status = el('div', 'media-status');
    status.id = 'media-status';
    const grid = el('div', 'media-grid');
    grid.id = 'media-grid';

    wrap.append(drop, status, grid);
    root.append(wrap);

    async function refresh() {
      let names;
      try {
        names = await fetchNames(api);
      } catch (err) {
        grid.replaceChildren(el('p', 'muted', `图片列表获取失败：${err.message}`));
        return;
      }
      grid.replaceChildren();
      if (!names.length) {
        grid.append(el('p', 'muted', '（媒体库还是空的）'));
        return;
      }
      names.forEach((name) => {
        grid.append(makeCell(name, { onPick, onDelete: remove }));
      });
    }

    async function upload(fileObj) {
      status.textContent = `正在上传 ${fileObj.name}…`;
      const form = new FormData();
      form.append('file', fileObj);
      try {
        // 超过 8MB 时后端返回 413 + JSON，api() 会照常解析成 ApiError。
        const data = await api('/api/upload', { method: 'POST', body: form });
        status.textContent = `已上传 ${data.path}`;
        if (onUploaded) await onUploaded(data.path);
        return data.path;
      } catch (err) {
        status.textContent = `上传失败：${err.message}`;
        if (onError) onError(err.message);
        return null;
      }
    }

    async function uploadAll(fileList) {
      const files = Array.from(fileList || []);
      for (const fileObj of files) await upload(fileObj);
      await refresh();
    }

    async function remove(name, reset) {
      try {
        await api(`/api/images/${encodeURIComponent(name)}`, { method: 'DELETE' });
        status.textContent = `已删除 ${name}`;
        if (onDeleted) await onDeleted(name);
        await refresh();
      } catch (err) {
        // 409 的 message 里带着「被哪些字段引用」，原样显示出来。
        status.textContent = `删除失败：${err.message}`;
        if (onError) onError(err.message);
        if (reset) reset();
      }
    }

    drop.addEventListener('click', () => file.click());
    drop.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        file.click();
      }
    });
    file.addEventListener('change', () => {
      uploadAll(file.files);
      file.value = '';
    });

    drop.addEventListener('dragover', (event) => {
      event.preventDefault();
      drop.classList.add('over');
    });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (event) => {
      event.preventDefault();
      drop.classList.remove('over');
      uploadAll(event.dataTransfer.files);
    });

    function handlePaste(event) {
      if (isActive && !isActive()) return;
      const files = event.clipboardData ? event.clipboardData.files : null;
      if (!files || !files.length) return;
      event.preventDefault();
      uploadAll(files);
    }

    const instance = { refresh, upload, handlePaste, destroy };

    function destroy() {
      // 只有自己还是「当前实例」时才清空，避免旧实例的 destroy 把新实例的接管摘掉。
      if (activeMedia === instance) activeMedia = null;
    }

    activeMedia = instance;
    bindPasteOnce();
    return instance;
  }

  // ------------------------------------------------------------ 图片字段的选图弹窗

  let pickerCtx = null;

  function closePicker() {
    if (!pickerCtx) return;
    const dialog = pickerCtx.dialog;
    const grid = pickerCtx.grid;
    if (typeof dialog.close === 'function' && dialog.open) dialog.close();
    else dialog.removeAttribute('open');
    grid.replaceChildren();
  }

  /**
   * 打开「从媒体库选择」弹窗。点缩略图即回调 onPick(相对路径) 并关闭。
   * 弹窗里的网格每次打开都重新拉 /api/images，所以刚上传的图立刻可选。
   */
  async function openPicker(deps) {
    const api = deps.api;
    const onPick = deps.onPick;
    const onError = deps.onError;
    const dialog = document.querySelector('#media-picker');
    const grid = document.querySelector('#picker-grid');
    const closeBtn = document.querySelector('#picker-close');
    if (!dialog || !grid || !closeBtn) {
      if (onError) onError('选图弹窗不可用');
      return;
    }

    if (!pickerCtx || pickerCtx.dialog !== dialog) {
      pickerCtx = { dialog, grid };
      closeBtn.addEventListener('click', closePicker);
      dialog.addEventListener('click', (event) => {
        if (event.target === dialog) closePicker();
      });
      dialog.addEventListener('close', () => grid.replaceChildren());
    }

    grid.replaceChildren(el('p', 'muted', '加载中…'));
    if (typeof dialog.showModal === 'function') {
      if (!dialog.open) dialog.showModal();
    } else {
      dialog.setAttribute('open', '');
    }

    let names;
    try {
      names = await fetchNames(api);
    } catch (err) {
      grid.replaceChildren(el('p', 'muted', `图片列表获取失败：${err.message}`));
      if (onError) onError(err.message);
      return;
    }

    grid.replaceChildren();
    if (!names.length) {
      grid.append(el('p', 'muted', '媒体库还是空的，请先到「媒体库」标签页上传图片。'));
      return;
    }
    names.forEach((name) => {
      grid.append(makeCell(name, {
        onPick: (path) => {
          if (onPick) onPick(path);
          closePicker();
        },
      }));
    });
  }

  NS.initMedia = initMedia;
  NS.openPicker = openPicker;
}(window.HomepageAdmin = window.HomepageAdmin || {}));
