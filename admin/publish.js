// admin/publish.js —— 发布页：远程状态、预览、两步确认发布、步骤日志、备份回滚。
//
// 「发布」按钮在预览成功之前保持 disabled；点下去先进入确认态，再点一次才真正
// POST /api/publish。所有日志一律用 textContent 写入，不做 HTML 字符串拼接。
// 经典脚本（非 ES module）的原因见 fields.js 顶部说明。

(function (NS) {
  'use strict';

  const el = NS.el;
  const makeButton = NS.makeButton;

  function kv(label, id) {
    const row = el('div', 'kv');
    const value = el('span', 'kv-value');
    value.id = id;
    value.textContent = '…';
    row.append(el('span', 'kv-key', label), value);
    return { row, value };
  }

  function formatTime(seconds) {
    if (!seconds) return '';
    const date = new Date(seconds * 1000);
    if (Number.isNaN(date.getTime())) return '';
    return date.toLocaleString('zh-CN');
  }

  /**
   * @param {HTMLElement} root
   * @param {object} deps
   * @param {function(string, object=): Promise<object>} deps.api
   * @param {Promise<{data?: object, err?: Error}>} [deps.status]
   *        admin.js 进页时已经拉好的 /api/status（永不 reject），refresh() 与
   *        runPreview() 共用，省掉一次重复请求。
   * @param {function(string, string[]): void} [deps.onError]
   * @param {function(): Promise<void>} [deps.onRestored]  备份恢复成功后让 admin.js 重新载入内容
   * @param {function(string, string=): void} [deps.toast] 成功/失败都要给一句明确的提示
   */
  function initPublish(root, deps) {
    const api = deps.api;
    const onError = deps.onError;
    const onRestored = deps.onRestored;
    const toast = deps.toast || function () {};
    root.replaceChildren();

    const wrap = el('div', 'publish');

    // ---- 远程状态（/api/status）----
    const statusBox = el('div', 'pub-status');
    const remote = kv('远程仓库', 'pub-remote');
    const files = kv('工作区改动', 'pub-files');
    const fresh = kv('构建状态', 'pub-fresh');
    const credNotice = el('div', 'notice notice-warn');
    credNotice.id = 'pub-cred';
    credNotice.textContent = '远程地址内嵌了凭据：可以发布，但不推荐；建议改用 SSH 或凭据管理器。';
    credNotice.hidden = true;
    statusBox.append(remote.row, files.row, fresh.row, credNotice);

    // ---- 操作 ----
    const actions = el('div', 'pub-actions');
    const previewBtn = makeButton('预览待提交内容', 'btn', () => {
      // 手动点预览必须拿最新状态，不能复用进页时那一份。
      dropStatus();
      runPreview();
    });
    previewBtn.id = 'btn-preview';
    const publishBtn = makeButton('发布', 'btn btn-primary', onPublishClick);
    publishBtn.id = 'btn-do-publish';
    publishBtn.disabled = true;
    const cancelBtn = makeButton('取消', 'btn', () => setArmed(false));
    cancelBtn.id = 'btn-cancel-publish';
    cancelBtn.hidden = true;
    const hint = el('span', 'pub-hint');
    hint.id = 'pub-hint';
    hint.textContent = '请先点「预览待提交内容」，预览成功后「发布」才会启用。';
    actions.append(previewBtn, publishBtn, cancelBtn, hint);

    const logBox = el('div', 'publish-log');
    logBox.id = 'publish-log';

    // ---- 备份回滚 ----
    const backupTitle = el('h3', 'pub-sub', '备份回滚');
    const backupHint = el('p', 'muted',
      '回滚会覆盖当前 content.json（回滚前会自动再备份一次），未保存的改动会丢失。');
    const backups = el('ul', 'backup-list');
    backups.id = 'backup-list';

    wrap.append(statusBox, actions, logBox, backupTitle, backupHint, backups);
    root.append(wrap);

    let previewOk = false;
    let armed = false;
    let running = false;

    // /api/status 单飞：进页时 admin.js 已经拉过一次（deps.status），refresh() 与
    // runPreview() 共用同一个在飞请求，不再各发一次。状态真正变了（发布 / 手动点预览）
    // 才用 dropStatus() 作废，让下一次 refreshStatus() 重新拉。
    let statusInFlight = deps.status || null;

    function dropStatus() {
      statusInFlight = null;
    }

    function loadStatus() {
      if (!statusInFlight) {
        statusInFlight = api('/api/status').then(
          (data) => ({ data }),
          (err) => ({ err }),
        );
      }
      return statusInFlight;
    }

    function syncButtons() {
      previewBtn.disabled = running;
      publishBtn.disabled = running || !previewOk;
    }

    function setArmed(value) {
      armed = value;
      publishBtn.textContent = value ? '确认发布（再点一次）' : '发布';
      publishBtn.classList.toggle('btn-danger', value);
      cancelBtn.hidden = !value;
    }

    function log(lines) {
      logBox.replaceChildren();
      lines.forEach((line) => logBox.append(el('pre', 'log-line', line)));
    }

    // 进页时的占位日志。之后 #publish-log 只由 runPreview() / runPublish() / 恢复备份
    // 改写 —— refresh() 绝不碰它（见 refresh() 上方说明）。
    log(['点「预览待提交内容」查看将要提交的文件；预览成功后「发布」按钮才会启用。']);

    async function refreshStatus() {
      const result = await loadStatus();
      if (result.err) {
        // remote 已由后端掩码成 https://***@host/path，这里只负责显示。
        remote.value.textContent = `获取失败：${result.err.message}`;
        return;
      }
      const data = result.data || {};
      remote.value.textContent = data.remote || '（未配置 origin 远程仓库）';
      const list = Array.isArray(data.files) ? data.files : [];
      files.value.textContent = list.length ? `${list.length} 个文件有改动` : '工作区干净';
      fresh.value.textContent = data.build_fresh ? '产物是最新的' : '内容已改动但尚未构建';
      credNotice.hidden = !data.remote_has_credentials;
    }

    async function runPreview() {
      if (running) return false;
      running = true;
      previewOk = false;
      setArmed(false);
      syncButtons();
      hint.textContent = '正在预览…';

      await refreshStatus();

      try {
        const data = await api('/api/publish/preview', { method: 'POST' });
        const list = Array.isArray(data.files) ? data.files : [];
        const lines = [`待提交文件（${list.length}）`];
        if (list.length) list.forEach((name) => lines.push(`  ${name}`));
        else lines.push('  （无）');
        lines.push('', '变更统计', data.diff_stat || '（无）');
        if (data.build_fresh === false) {
          lines.push('', '提示：内容已改动但尚未构建，发布时会自动构建。');
        }
        log(lines);
        previewOk = true;
        hint.textContent = data.build_fresh === false
          ? '内容已改动但尚未构建，发布时会自动构建。确认无误后点「发布」。'
          : '预览完成。确认无误后点「发布」。';
        return true;
      } catch (err) {
        log([`预览失败：${err.message}`]);
        hint.textContent = '预览失败，发布按钮保持禁用。';
        if (onError) onError('预览失败', [err.message]);
        return false;
      } finally {
        running = false;
        syncButtons();
      }
    }

    async function onPublishClick() {
      if (running || !previewOk) return;
      if (!armed) {
        setArmed(true);
        hint.textContent = '再点一次「确认发布」才会真正推送到远程仓库。';
        return;
      }
      await runPublish();
    }

    async function runPublish() {
      running = true;
      setArmed(false);
      syncButtons();
      hint.textContent = '正在发布，请不要关闭页面…';

      let data = null;
      let failure = null;
      try {
        data = await api('/api/publish', { method: 'POST' });
      } catch (err) {
        failure = err;
        data = err.data || null;
      }

      const lines = [];
      if (failure) lines.push(`发布失败（HTTP ${failure.status || '?'}）：${failure.message}`);
      if (data && data.message) lines.push(data.message);
      if (data && Array.isArray(data.warnings)) {
        data.warnings.forEach((w) => lines.push(`注意：${w}`));
      }
      if (data && Array.isArray(data.steps)) {
        data.steps.forEach((step) => {
          lines.push('', `[${step.step}] exit=${step.code}`);
          if (step.stdout) lines.push(step.stdout);
          if (step.stderr) lines.push(step.stderr);
        });
      }
      if (data && Array.isArray(data.conflicts) && data.conflicts.length) {
        lines.push('', '冲突文件：');
        data.conflicts.forEach((name) => lines.push(`  ${name}`));
      }
      if (data && Array.isArray(data.errors) && data.errors.length) {
        lines.push('', '错误：');
        data.errors.forEach((line) => lines.push(`  ${line}`));
      }
      if (data && Array.isArray(data.warnings) && data.warnings.length) {
        lines.push('', '警告：');
        data.warnings.forEach((line) => lines.push(`  ${line}`));
      }
      log(lines);

      // 成败都要有醒目反馈：日志在面板里，toast 保证不看面板也知道结果。
      if (failure) {
        toast(`发布失败：${(data && data.message) || failure.message || '未知原因'}`, 'error');
      } else {
        const warn = (data && Array.isArray(data.warnings) && data.warnings.length)
          ? '（有提示，见日志）' : '';
        toast(`发布成功：${(data && data.message) || '已推送'}${warn}`, 'ok');
      }

      // 无论成败都要重新预览才能再发，避免看着旧预览盲目重试。
      previewOk = false;
      running = false;
      syncButtons();
      hint.textContent = failure
        ? '发布未成功，详见下方日志；修好问题后请重新预览。'
        : '发布流程已结束，详见下方日志。';

      // 推送之后工作区状态一定变了，作废进页时那份 /api/status 再重新拉。
      dropStatus();
      await refreshStatus();
      await refreshBackups();

      if (failure && onError) {
        const errs = data && Array.isArray(data.errors) && data.errors.length
          ? data.errors
          : [failure.message];
        onError('发布失败', errs);
      }
    }

    async function refreshBackups() {
      let data;
      try {
        data = await api('/api/backups');
      } catch (err) {
        backups.replaceChildren(el('li', 'muted', `备份列表获取失败：${err.message}`));
        return;
      }
      const list = Array.isArray(data.backups) ? data.backups : [];
      backups.replaceChildren();
      if (!list.length) {
        backups.append(el('li', 'muted', '（还没有备份）'));
        return;
      }
      list.forEach((item) => {
        const li = el('li', 'backup-item');
        const btn = makeButton(`恢复到 ${item.name}`, 'btn btn-small');
        let itemArmed = false;
        btn.addEventListener('click', async () => {
          if (!itemArmed) {
            itemArmed = true;
            btn.textContent = '确认恢复（会覆盖当前内容）';
            btn.classList.add('btn-danger');
            return;
          }
          btn.disabled = true;
          try {
            await api(`/api/backups/${encodeURIComponent(item.name)}/restore`, { method: 'POST' });
            log([`已恢复到备份 ${item.name}`]);
            if (onRestored) await onRestored();
            await refreshBackups();
          } catch (err) {
            const errs = err.data && Array.isArray(err.data.errors) && err.data.errors.length
              ? err.data.errors
              : [err.message];
            if (onError) onError('恢复备份失败', errs);
            itemArmed = false;
            btn.disabled = false;
            btn.classList.remove('btn-danger');
            btn.textContent = `恢复到 ${item.name}`;
          }
        });
        li.append(
          el('span', 'backup-name', item.name),
          el('span', 'muted', formatTime(item.mtime)),
          btn,
        );
        backups.append(li);
      });
    }

    /**
     * 备份列表与预览日志是两块独立内容。
     *
     * 旧实现在这里 log([...]) 写占位文案，而 admin.js 的 renderTab 不 await refresh()，
     * 「保存并发布」紧接着 runPreview()；/api/backups 比 /api/publish/preview 慢时，
     * refresh() 会在预览写完日志之后把 #publish-log 整个覆盖回占位文案 —— 待提交文件
     * 清单 / diff_stat / build_fresh 提示全部丢失，而「发布」按钮却已经启用了。
     * 所以 refresh() 只刷状态与备份列表，一个字都不写 #publish-log。
     */
    async function refresh() {
      await refreshStatus();
      await refreshBackups();
    }

    syncButtons();
    return { refresh, runPreview };
  }

  NS.initPublish = initPublish;
}(window.HomepageAdmin = window.HomepageAdmin || {}));
