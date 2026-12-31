/* =============================================================================
   快传 · 交互脚本
   本地后端驱动真实传输，独立打开静态页面时提供演示：
   设备发现 → 选择目标 → 入队 → 串行发送（按字节计进度）→ 校验 → 归档
   ========================================================================== */
(() => {
  'use strict';

  /* ---------- 数据 ---------- */

  const EMPTY_MODE = new URLSearchParams(location.search).has('empty');
  const KC = window.KC || null;
  let LIVE = false;          // true = 由本地后端驱动，false = 纯前端演示

  let DEVICES = EMPTY_MODE ? [] : [
    {
      id: 'd-wang',
      name: '设计部-王工的 MacBook Pro',
      addr: '192.168.137.222:47564',
      fp: 'A7F2···9C31',
      paired: true,
    },
    {
      id: 'd-room',
      name: '会议室 iMac',
      addr: '192.168.137.18:47564',
      fp: '4C81···2B7E',
      paired: false,
    },
  ];

  const SEED_FILES = [
    { name: '2026 年度华东区渠道复盘_v12.pdf', size: 8_912_896 },
    { name: '产品演示录屏.mov', size: 412_316_672 },
    { name: '交付清单.txt', size: 1_842 },
  ];

  const state = {
    page: 'send',
    target: null,
    files: [],
    sending: false,
    cancelToken: 0,
    batch: null,
    cancelling: false,
    messages: [],
    chatPosting: false,
    chatClearing: false,
    clearedMessages: new Set(),
    codeRequest: null,
    codeQueue: [],
    recv: { on: false, code: null, addr: '', dir: '' },
    history: [],
  };

  /* ---------- 工具 ---------- */

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g,
    (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));

  const fmtSize = (bytes) => {
    if (bytes < 1024) return `${bytes} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let value = bytes / 1024;
    let i = 0;
    while (value >= 1024 && i < units.length - 1) {
      value /= 1024;
      i += 1;
    }
    return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[i]}`;
  };

  const fmtEta = (seconds) => {
    if (!Number.isFinite(seconds) || seconds <= 0) return '剩余 —:—';
    const total = Math.round(seconds);
    const mm = String(Math.floor(total / 60)).padStart(2, '0');
    const ss = String(total % 60).padStart(2, '0');
    return `剩余 ${mm}:${ss}`;
  };

  const extOf = (name) => {
    const dot = name.lastIndexOf('.');
    if (dot < 0 || dot === name.length - 1) return 'FILE';
    return name.slice(dot + 1, dot + 5).toUpperCase();
  };

  const uid = (() => {
    let n = 0;
    return () => `f${++n}`;
  })();

  const toast = (message, kind = 'info') => {
    const wrap = $('#toasts');
    const el = document.createElement('div');
    el.className = 'toast';
    el.dataset.kind = kind;
    el.textContent = message;
    wrap.appendChild(el);
    window.setTimeout(() => {
      el.style.transition = 'opacity 200ms ease-out';
      el.style.opacity = '0';
      window.setTimeout(() => el.remove(), 220);
    }, 2600);
  };

  /* ---------- 渲染：设备 ---------- */

  const deviceStrip = $('#device-strip');
  const deviceEmpty = $('#device-empty');
  const deviceHint = $('#device-hint');

  function renderDevices() {
    deviceStrip.innerHTML = '';
    deviceEmpty.hidden = DEVICES.length > 0;
    const onlineCount = DEVICES.filter((device) => device.online === true).length;
    const pairedCount = DEVICES.filter((device) => device.paired).length;
    deviceHint.textContent = DEVICES.length
      ? `${onlineCount} 台在线 · ${pairedCount} 台已配对`
      : '未发现设备';

    DEVICES.forEach((device) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'device';
      btn.setAttribute('role', 'radio');
      btn.setAttribute('aria-checked', String(state.target === device.id));
      btn.dataset.id = device.id;
      btn.innerHTML = `
        <span class="device__name">${escapeHtml(device.name)}</span>
        <span class="device__meta">${device.online === false ? '离线 · ' : ''}${escapeHtml(device.addr)}</span>
        <span class="device__flag">已选</span>
      `;
      btn.addEventListener('click', () => {
        if (state.sending) return;
        state.target = state.target === device.id ? null : device.id;
        renderDevices();
        updateAction();
      });
      deviceStrip.appendChild(btn);
    });
    renderMessages();
  }

  /* ---------- 渲染：队列 ---------- */

  const queueEl = $('#queue');
  const pageSend = $('#page-send');

  function rowTemplate(file) {
    const stateText = {
      queued: '等待发送',
      sending: '发送中',
      done: file.dir ? '目录已创建' : '已完成 · SHA-256 校验通过',
      error: file.detail || '发送失败',
      cancelled: '已取消，可续传',
    }[file.status];

    const pct = Math.round(file.pct || 0);
    const showPct = file.status === 'queued' ? '—' : `${pct}%`;

    return `
      <span class="qrow__type">${escapeHtml(file.ext)}</span>
      <span class="qrow__name" title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span>
      <span class="qrow__meta" data-state="${file.status}">${fmtSize(file.size)} · ${escapeHtml(stateText)}</span>
      <span class="qrow__bar"><i style="width:${pct}%"></i></span>
      <span class="qrow__pct">${showPct}</span>
      <button class="qrow__op" type="button" aria-label="从队列移除 ${escapeHtml(file.name)}" data-remove="${escapeHtml(file.id)}">
        <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true" fill="none"
             stroke="currentColor" stroke-width="1.5" stroke-linecap="round">
          <path d="M4 4l8 8M12 4l-8 8"/>
        </svg>
      </button>
    `;
  }

  function renderQueue() {
    queueEl.innerHTML = '';
    state.files.forEach((file) => {
      const li = document.createElement('li');
      li.className = 'qrow';
      li.dataset.id = file.id;
      li.dataset.state = file.status;
      li.innerHTML = rowTemplate(file);
      queueEl.appendChild(li);
    });

    pageSend.classList.toggle('has-items', state.files.length > 0);

    const hint = $('#queue-hint');
    if (!state.files.length) {
      hint.textContent = '';
    } else {
      const total = state.files.reduce((sum, f) => sum + f.size, 0);
      hint.textContent = `${state.files.length} 项 · ${fmtSize(total)}`;
    }
  }

  function patchRow(file) {
    const li = Array.from(queueEl.children).find((row) => row.dataset.id === file.id);
    if (!li) return;
    const pct = Math.round(file.pct || 0);
    li.dataset.state = file.status;
    li.querySelector('.qrow__bar > i').style.width = `${pct}%`;
    li.querySelector('.qrow__pct').textContent = file.status === 'queued' ? '—' : `${pct}%`;
    const meta = li.querySelector('.qrow__meta');
    meta.dataset.state = file.status;
    meta.textContent = `${fmtSize(file.size)} · ${
      { queued: '等待发送', sending: '发送中', done: file.dir ? '目录已创建' : '已完成 · SHA-256 校验通过', error: file.detail || '发送失败', cancelled: '已取消，可续传' }[file.status]
    }`;
  }

  queueEl.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-remove]');
    if (!btn || state.sending) return;
    const id = btn.dataset.remove;
    state.files = state.files.filter((f) => f.id !== id);
    renderQueue();
    updateAction();
  });

  /* ---------- 渲染：记录 ---------- */

  function renderHistory() {
    const list = $('#history');
    const empty = $('#hist-empty');
    list.innerHTML = '';
    empty.hidden = state.history.length > 0;

    state.history.forEach((item) => {
      const li = document.createElement('li');
      li.className = 'hrow';
      li.innerHTML = `
        <span class="hrow__dir" data-dir="${item.dir}">${item.dir === 'out' ? '发出' : '收到'}</span>
        <span>
          <span class="hrow__peer">${escapeHtml(item.peer)}</span>
          <span class="hrow__sum">${item.count} 项 · ${fmtSize(item.size)}</span>
        </span>
        <span class="hrow__time">${escapeHtml(item.time)}</span>
        <span class="history-actions">
          ${item.paths?.length ? `<button class="btn btn--quiet btn--tiny" type="button" data-reveal="${escapeHtml(item.paths[0])}">定位</button>` : ''}
          ${item.dir === 'out' ? `<button class="btn btn--quiet btn--tiny" type="button" data-resend="${escapeHtml(item.id)}">重发</button>` : ''}
        </span>
      `;
      list.appendChild(li);
    });

    $('#hist-hint').textContent = state.history.length
      ? `${state.history.length} 次会话`
      : '本次会话';
  }

  $('#history').addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-resend]');
    if (!btn) return;
    const item = state.history.find((h) => h.id === btn.dataset.resend);
    if (!item || item.dir !== 'out' || state.sending) return;
    if (LIVE && item.paths) {
      try {
        const entries = await KC.stat(item.paths);
        state.files = [];
        addFiles(entries);
        if (item.target) {
          const target = { ...item.target, id: item.target.id || `manual:${item.target.addr}`, manual: true };
          if (!DEVICES.some((d) => d.id === target.id)) DEVICES.push(target);
          state.target = target.id;
        }
      } catch (err) {
        toast(`无法重发：${err.message}`, 'error');
        return;
      }
    } else state.target = item.targetId;
    renderDevices();
    setPage('send');
    toast('已按上次的会话重新入队');
  });

  /* ---------- 仪表 ---------- */

  const SEGMENTS = 48;
  const meter = $('#meter');
  const track = $('#meter-track');
  for (let i = 0; i < SEGMENTS; i += 1) track.appendChild(document.createElement('i'));
  const segmentEls = $$('i', track);

  let lastLit = -1;

  function renderMeter({ percent = 0, speed = 0, eta = Infinity, phase = 'idle' } = {}) {
    const lit = Math.round((percent / 100) * SEGMENTS);
    if (lit !== lastLit) {
      segmentEls.forEach((seg, index) => seg.classList.toggle('on', index < lit));
      lastLit = lit;
    }
    track.setAttribute('aria-valuenow', String(Math.round(percent)));
    meter.dataset.state = phase;
    $('#meter-speed').textContent = phase === 'idle' ? '—' : speed.toFixed(1);
    $('#meter-eta').textContent = phase === 'sending' ? fmtEta(eta) : phase === 'done' ? '完成' : '剩余 —:—';
  }

  /* ---------- 动作条 ---------- */

  const sendBtn = $('#send-btn');
  const actionNote = $('#action-note');
  const actionbar = $('#actionbar');

  function queuedFiles() {
    return state.files.filter((file) => file.status === 'queued');
  }

  function retryGroup() {
    const failed = state.files.filter((file) => file.batch && ['error', 'cancelled'].includes(file.status));
    const batch = failed[0]?.batch;
    return { batch, paths: failed.filter((file) => file.batch === batch).map((file) => file.path) };
  }

  function updateAction() {
    const pending = queuedFiles();
    const count = pending.length;
    const retry = retryGroup();
    $('#retry-btn').hidden = !LIVE || state.sending || !retry.batch;
    $('#retry-btn').textContent = "重试原批次 (" + retry.paths.length + ")";
    const total = pending.reduce((sum, f) => sum + f.size, 0);

    if (state.sending) {
      // 真实链路的取消由引擎控制，界面只如实呈现"发送中"
      sendBtn.disabled = state.cancelling;
      sendBtn.textContent = state.cancelling ? '正在取消…' : '取消';
      sendBtn.classList.add('is-busy');
      actionbar.dataset.live = 'true';
      return;
    }

    sendBtn.classList.remove('is-busy');
    actionbar.dataset.live = 'false';

    if (!count) {
      const completed = state.files.filter((file) => file.status === 'done').length;
      sendBtn.disabled = true;
      sendBtn.textContent = '发送文件';
      actionNote.textContent = completed ? `已发送 ${completed} 项` : '';
      return;
    }
    if (!state.target) {
      sendBtn.disabled = true;
      sendBtn.textContent = '发送文件';
      actionNote.textContent = `${count} 项已就绪，请先选择接收设备`;
      return;
    }

    sendBtn.disabled = false;
    sendBtn.textContent = '发送文件';
    actionNote.textContent = `${count} 项 · ${fmtSize(total)} 待发送`;
  }

  /* ---------- 发送流程 ---------- */

  function addFiles(entries) {
    if (state.sending) {
      toast('传输中，稍后再添加', 'error');
      return;
    }
    let added = 0;
    entries.forEach((entry) => {
      // 真实模式下用绝对路径当主键，与服务端进度事件的 key 对齐
      const id = entry.path || uid();
      if (state.files.some((f) => f.id === id)) return;
      state.files.push({
        id,
        path: entry.path || '',
        dir: Boolean(entry.dir),
        name: entry.name,
        size: entry.size || 0,
        ext: entry.dir ? 'DIR' : extOf(entry.name),
        status: 'queued',
        pct: 0,
      });
      added += 1;
    });
    if (!added) {
      toast('这些文件已经在队列里了');
      return;
    }
    renderQueue();
    updateAction();
    toast(`已加入 ${added} 项`, 'ok');
  }

  function sendRound() {
    if (state.sending) return;
    const files = queuedFiles();
    if (!files.length || !state.target) return;
    if (LIVE) {
      sendLive(files);
      return;
    }

    state.sending = true;
    state.cancelToken += 1;
    const token = state.cancelToken;
    const total = files.reduce((sum, f) => sum + f.size, 0);
    let finishedBytes = 0;
    updateAction();

    const speedBase = 42 + Math.random() * 46;

    const sendOne = (file) => new Promise((resolve) => {
      const duration = Math.min(4200, 900 + (file.size / 1024 / 1024) * 26);
      const started = performance.now();
      const order = files.indexOf(file) + 1;
      file.status = 'sending';
      patchRow(file);
      actionNote.textContent = `正在发送 ${order}/${files.length} · ${escapeHtml(file.name)}`;

      const tick = () => {
        if (token !== state.cancelToken) {
          file.status = 'queued';
          file.pct = 0;
          patchRow(file);
          resolve(false);
          return;
        }
        const elapsed = performance.now() - started;
        const local = Math.min(1, elapsed / duration);
        file.pct = local * 100;
        patchRow(file);

        const doneBytes = finishedBytes + file.size * local;
        const percent = total ? (doneBytes / total) * 100 : ((order - 1 + local) / files.length) * 100;
        const speed = speedBase * (0.86 + Math.random() * 0.28);
        renderMeter({
          percent,
          speed,
          eta: ((total - doneBytes) / 1024 / 1024) / speed,
          phase: 'sending',
        });
        actionNote.textContent = `正在发送 ${order}/${files.length} · ${Math.round(percent)}%`;

        if (local >= 1) {
          finishedBytes += file.size;
          file.status = 'done';
          file.pct = 100;
          patchRow(file);
          resolve(true);
          return;
        }
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });

    (async () => {
      for (const file of files) {
        if (token !== state.cancelToken) break;
        // eslint-disable-next-line no-await-in-loop
        const ok = await sendOne(file);
        if (!ok) break;
      }

      state.sending = false;
      const cancelled = token !== state.cancelToken;
      const allDone = files.every((f) => f.status === 'done');

      if (cancelled) {
        // 保留已完成的进度，未完成的文件回到队列等待重发
        renderMeter({ percent: total ? (finishedBytes / total) * 100 : 0, phase: finishedBytes ? 'done' : 'idle' });
        toast('已取消，未完成的文件回到队列');
      } else if (allDone) {
        renderMeter({ percent: 100, phase: 'done' });
        meter.classList.add('is-done');
        window.setTimeout(() => meter.classList.remove('is-done'), 760);
        archive('out', files.length, total);
        toast('全部发送完成，校验通过', 'ok');
      }
      updateAction();
    })();
  }

  function archive(dir, count, size) {
    const now = new Date();
    const peer = DEVICES.find((d) => d.id === state.target);
    state.history.unshift({
      id: `h${state.history.length + 1}`,
      dir,
      peer: dir === 'out' ? (peer ? peer.name : '手动地址') : '设计部-王工的 MacBook Pro',
      count,
      size,
      time: `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`,
      targetId: state.target,
    });
    renderHistory();
  }

  sendBtn.addEventListener('click', async () => {
    if (state.sending) {
      if (LIVE) {
        state.cancelling = true;
        updateAction();
        try { await KC.cancel(state.batch); }
        catch (err) { state.cancelling = false; updateAction(); toast(err.message, 'error'); }
        return;
      }
      state.cancelToken += 1;
      return;
    }
    sendRound();
  });

  /* ---------- 文件来源：选择 / 拖放 / 粘贴 ---------- */

  async function pickFiles(kind = 'files') {
    if (LIVE) {
      try {
        const picked = await KC.pick(kind);
        const items = await KC.stat(picked.map((item) => item.path));
        if (items.length) addFiles(items);
      } catch (err) {
        toast(`打开选择面板失败：${err.message}`, 'error');
      }
      return;
    }
    const input = document.createElement('input');
    input.type = 'file';
    input.multiple = true;
    input.addEventListener('change', () => {
      const entries = Array.from(input.files || []).map((f) => ({ name: f.name, size: f.size }));
      if (entries.length) addFiles(entries);
    });
    input.click();
  }

  $('#dropzone').addEventListener('click', () => pickFiles());
  $('#dropzone').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      pickFiles();
    }
  });

  let dragDepth = 0;
  const dropHint = $('#drop-hint');

  window.addEventListener('dragenter', (event) => {
    if (!event.dataTransfer || !Array.from(event.dataTransfer.types).includes('Files')) return;
    dragDepth += 1;
    dropHint.classList.add('is-on');
    $('#dropzone').classList.add('is-over');
  });

  window.addEventListener('dragover', (event) => event.preventDefault());

  window.addEventListener('dragleave', () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) {
      dropHint.classList.remove('is-on');
      $('#dropzone').classList.remove('is-over');
    }
  });

  window.addEventListener('drop', async (event) => {
    event.preventDefault();
    dragDepth = 0;
    dropHint.classList.remove('is-on');
    $('#dropzone').classList.remove('is-over');
    // 真实模式下由外壳拦截系统拖放并回传绝对路径
    if (LIVE) {
      if (state.sending) return toast('传输中，稍后再添加', 'error');
      try {
        const readEntry = async (entry, prefix = '') => {
          const path = prefix + entry.name;
          if (entry.isFile) return [{ file: await new Promise((resolve, reject) => entry.file(resolve, reject)), path }];
          const reader = entry.createReader();
          const records = [{ path, dir: true }];
          while (true) {
            const batch = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
            if (!batch.length) break;
            for (const child of batch) records.push(...await readEntry(child, path + '/'));
          }
          return records;
        };
        const entries = Array.from(event.dataTransfer.items || []).map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
        const records = entries.length ? (await Promise.all(entries.map((entry) => readEntry(entry)))).flat()
          : Array.from(event.dataTransfer.files || []).map((file) => ({ file, path: file.name }));
        toast('正在读取拖入的文件…');
        const roots = new Map();
        const group = crypto.randomUUID().replaceAll('-', '');
        for (const record of records) {
          const item = await KC.upload(record.file || new Blob([]), record.path, group, Boolean(record.dir));
          roots.set(item.path, item);
        }
        const items = Array.from(roots.values());
        addFiles(items);
      } catch (err) {
        toast(`读取文件失败：${err.message}`, 'error');
      }
      return;
    }
    const entries = Array.from(event.dataTransfer?.files || []).map((f) => ({ name: f.name, size: f.size }));
    if (entries.length) addFiles(entries);
  });

  async function pickDir() {
    if (state.recv.on) {
      toast('请先停止接收，再更改保存目录', 'error');
      return;
    }
    if (!LIVE) {
      toast('演示模式不改变目录');
      return;
    }
    try {
      const items = await KC.pick('folder');
      if (items.length) {
        const saved = await KC.post('/api/preferences', { recvDir: items[0].path });
        state.recv.dir = saved.recvDir;
        paintRecv();
        toast('接收目录已更新');
      }
    } catch (err) {
      toast(`打开目录选择面板失败：${err.message}`, 'error');
    }
  }

  async function pasteFiles() {
    if (LIVE) {
      // 浏览器拿不到剪贴板里文件的绝对路径，只能提示走原生选择
      try {
        const items = await KC.post('/api/paste', {});
        const files = await KC.stat(items.paths || []);
        if (files.length) addFiles(files);
        else toast('剪贴板里没有文件，请先在 Finder 中复制文件', 'error');
      } catch (err) { toast(`粘贴失败：${err.message}`, 'error'); }
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      const entries = [];
      for (const item of items) {
        const type = item.types.find((t) => t !== 'text/plain');
        if (!type) continue;
        const blob = await item.getType(type);
        entries.push({ name: `粘贴的文件.${type.split('/')[1] || 'bin'}`, size: blob.size });
      }
      if (!entries.length) throw new Error('empty');
      addFiles(entries);
    } catch {
      toast('剪贴板里没有可发送的文件', 'error');
    }
  }

  /* ---------- 接收 ---------- */

  const recvToggle = $('#recv-toggle');
  const pairCode = $('#pair-code');
  const inbox = $('#inbox');

  function paintRecv() {
    const recv = state.recv;
    recvToggle.textContent = recv.on ? '停止接收' : '开始接收';
    $('#recv-state').textContent = recv.on ? '正在接收' : '未开始';
    $('#net-led').dataset.state = recv.on ? 'busy' : 'off';
    $('#copy-code').disabled = !recv.on;
    pairCode.classList.toggle('is-live', recv.on);

    if (recv.on && recv.code) {
      $$('span', pairCode).forEach((span, index) => { span.textContent = recv.code[index] || '—'; });
    } else {
      $$('span', pairCode).forEach((span) => { span.textContent = '—'; });
    }
    $('#recv-addr').textContent = recv.on ? (recv.addr || '—') : '未启动';
    if (recv.on && recv.addr) $('#host-ip').textContent = recv.addr;
    if (recv.dir) {
      $('#recv-dir').textContent = recv.dir.replace(/^\/Users\/[^/]+/, '~');
    }
  }

  async function setRecv(on) {
    if (LIVE) {
      recvToggle.disabled = true;
      try {
        const result = on
          ? await KC.recvStart(state.recv.dir || '')
          : await KC.recvStop();
        state.recv = {
          on: Boolean(result.on),
          code: result.code || null,
          addr: result.addr || '',
          dir: result.dir || state.recv.dir || '',
        };
        paintRecv();
        toast(result.on ? '接收端已启动' : '已停止接收', result.on ? 'ok' : 'info');
      } catch (err) {
        toast(`操作失败：${err.message}`, 'error');
        paintRecv();
      } finally {
        recvToggle.disabled = false;
      }
      return;
    }

    state.recv.on = on;
    if (on) {
      const code = String(Math.floor(100000 + Math.random() * 899999));
      state.recv.code = code;
      state.recv.addr = '192.168.1.23:47564';
      toast('接收端已启动', 'ok');
    } else {
      state.recv.code = null;
      state.recv.addr = '';
    }
    paintRecv();
  }

  recvToggle.addEventListener('click', () => setRecv(!state.recv.on));

  $('#copy-code').addEventListener('click', async () => {
    if (!state.recv.code) return;
    try {
      await navigator.clipboard.writeText(state.recv.code);
      toast('配对码已复制', 'ok');
    } catch {
      toast(`配对码：${state.recv.code}`, 'info');
    }
  });

  let inboxSeq = 0;
  function simulateReceive() {
    if (!state.recv.on) {
      toast('先开始接收，才能收到文件', 'error');
      return;
    }
    inboxSeq += 1;
    const names = ['季度汇报_最终版.key', '设计规范_v3.pdf', '现场照片 04.jpg'];
    const file = {
      id: `r${inboxSeq}`,
      name: names[(inboxSeq - 1) % names.length],
      size: 3_400_000 + inboxSeq * 1_180_000,
      ext: extOf(names[(inboxSeq - 1) % names.length]),
      status: 'sending',
      pct: 0,
    };

    const li = document.createElement('li');
    li.className = 'qrow';
    li.dataset.id = file.id;
    li.dataset.state = 'sending';
    li.innerHTML = rowTemplate(file);
    inbox.prepend(li);
    $('#inbox-empty').hidden = true;
    $('#inbox-hint').textContent = '接收中';

    const started = performance.now();
    const duration = 1600 + Math.random() * 1400;
    const tick = () => {
      const local = Math.min(1, (performance.now() - started) / duration);
      file.pct = local * 100;
      if (local >= 1) file.status = 'done';
      const node = inbox.querySelector(`.qrow[data-id="${escapeHtml(file.id)}"]`);
      if (node) {
        node.dataset.state = file.status;
        node.querySelector('.qrow__bar > i').style.width = `${Math.round(file.pct)}%`;
        node.querySelector('.qrow__pct').textContent = `${Math.round(file.pct)}%`;
        const meta = node.querySelector('.qrow__meta');
        meta.dataset.state = file.status;
        meta.textContent = `${fmtSize(file.size)} · ${
          file.status === 'done' ? '已完成 · SHA-256 校验通过' : '接收中'
        }`;
      }
      if (local < 1) {
        requestAnimationFrame(tick);
      } else {
        $('#inbox-hint').textContent = '空闲';
        archive('in', 1, file.size);
        toast(`${escapeHtml(file.name)} 已保存`, 'ok');
      }
    };
    requestAnimationFrame(tick);
  }

  /* ---------- 导航 ---------- */

  const META = {
    send: '会话',
    recv: '接收设置',
    hist: '记录',
  };

  function setPage(page) {
    state.page = page;
    $$('.page').forEach((section) => {
      const active = section.id === `page-${page}`;
      section.hidden = !active;
      section.classList.toggle('is-active', active);
    });
    $$('[data-nav]').forEach((btn) => {
      const active = btn.dataset.nav === page;
      btn.classList.toggle('is-active', active);
      if (active) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    $('#page-title').textContent = META[page];
    $('#main').scrollTop = 0;
  }

  document.addEventListener('click', (event) => {
    const nav = event.target.closest('[data-nav]');
    if (nav) setPage(nav.dataset.nav);
  });

  /* ---------- 其它动作 ---------- */

  document.addEventListener('click', (event) => {
    const btn = event.target.closest('[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;

    if (action === 'rescan') {
      if (LIVE) {
        refreshDevicesLive();
        return;
      }
      deviceHint.textContent = '正在搜索';
      window.setTimeout(() => renderDevices(), 620);
    }
    if (action === 'manual') {
      const addr = window.prompt('输入接收端显示的地址（例如 192.168.1.8:47564）');
      if (addr && addr.trim()) {
        const target = { id: `manual:${addr.trim()}`, name: addr.trim(), addr: addr.trim(), tls: true, manual: true };
        DEVICES = DEVICES.filter((d) => d.id !== target.id);
        DEVICES.push(target);
        state.target = target.id;
        renderDevices();
        updateAction();
      }
    }
    if (action === 'pick') pickFiles();
    if (action === 'pick-folder') pickFiles('folder');
    if (action === 'paste') pasteFiles();
    if (action === 'clear') {
      if (state.sending) return;
      state.files = [];
      renderQueue();
      renderMeter({ percent: 0, phase: 'idle' });
      updateAction();
    }
    if (action === 'copy-code') return;
    if (action === 'pick-dir') pickDir();
    if (action === 'simulate') simulateReceive();
    if (action === 'clear-hist') {
      state.history = [];
      renderHistory();
      if (LIVE) KC.clearHistory().catch(() => {});
      toast('记录已清空');
    }
    if (action === 'code-ok') submitCode();
    if (action === 'code-cancel') {
      $('#code-modal').hidden = true;
      const request = state.codeRequest;
      const action = request?.kind === 'chat'
        ? KC.submitCode('', request.requestId) : KC.cancel(state.batch);
      action.catch((err) => toast(err.message, 'error'));
    }
  });

  $('#code-input')?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      submitCode();
    }
  });

  document.addEventListener('keydown', (event) => {
    const mod = event.metaKey || event.ctrlKey;
    if (mod && event.key.toLowerCase() === 'o') {
      event.preventDefault();
      pickFiles();
    }
    if (event.key === 'Enter' && state.page === 'send' && !sendBtn.disabled) {
      const tag = document.activeElement?.tagName;
      const onButton = document.activeElement === sendBtn;
      if (tag !== 'INPUT' && tag !== 'TEXTAREA' && !onButton) sendBtn.click();
    }
    if (event.key === 'Escape') {
      dropHint.classList.remove('is-on');
      $('#dropzone').classList.remove('is-over');
    }
  });

  /* ---------- 原生后端（live 模式） ---------- */

  function openCodeModal(prompt, request = {}) {
    if (state.codeRequest && request.requestId && state.codeRequest.requestId !== request.requestId) {
      if (!state.codeQueue.some((item) => item.requestId === request.requestId)) state.codeQueue.push(request);
      return;
    }
    state.codeRequest = request;
    $('#code-prompt').textContent = prompt || '对方接收端窗口上显示的 6 位数字，输一次即可长期免密。';
    $('#code-input').value = '';
    $('#code-error').hidden = true;
    $('#code-modal').hidden = false;
    window.setTimeout(() => $('#code-input').focus(), 30);
  }

  async function submitCode() {
    const value = $('#code-input').value.trim();
    if (!/^\d{6}$/.test(value)) {
      $('#code-error').hidden = false;
      return;
    }
    $('#code-modal').hidden = true;
    try {
      await KC.submitCode(value, state.codeRequest?.requestId);
    } catch (err) {
      toast(`配对失败：${err.message}`, 'error');
    }
  }

  async function sendLive(files) {
    const paths = files.map((file) => file.path).filter(Boolean);
    if (!paths.length) {
      toast('没有可发送的路径', 'error');
      return;
    }
    const target = DEVICES.find((d) => d.id === state.target) || {};
    state.sending = true;
    state.batch = null;
    updateAction();
    try {
      const res = await KC.send(paths, target);
      if (state.sending) state.batch = res.batch;
    } catch (err) {
      state.sending = false;
      updateAction();
      toast(`无法启动发送：${err.message}`, 'error');
    }
  }

  function applyProgress(event) {
    if (state.batch && event.batch && event.batch !== state.batch) return;

    event.rows.forEach((row) => {
      let file = state.files.find((f) => f.id === row.id);
      if (!file) {
        file = {
          id: row.id, path: row.id, name: row.name, size: row.size,
          ext: row.dir ? 'DIR' : extOf(row.name), dir: Boolean(row.dir), status: 'queued', pct: 0,
        };
        state.files.push(file);
        renderQueue();
      }
      file.size = row.size || file.size;
      file.batch = event.batch;
      file.status = row.status;
      file.dir = Boolean(row.dir);
      file.detail = row.detail;
      file.pct = row.status === 'done' ? 100 : (row.size ? (row.done / row.size) * 100 : 0);
      patchRow(file);
    });

    const eta = event.speed > 0 ? (event.total - event.done) / event.speed : Infinity;
    renderMeter({
      percent: event.percent,
      speed: event.speed / 1024 / 1024,
      eta,
      phase: event.final ? 'done' : 'sending',
    });

    // 收尾的那一帧不再改写文案：结束态由 send_done 负责，
    // 否则"正在发送 100%"会盖掉"已发送 N 项"
    const pending = event.rows.some((r) => !['done', 'error', 'cancelled'].includes(r.status));
    if (pending || !event.final) {
      actionNote.textContent = `正在发送 ${event.finished}/${event.rows.length} · ${Math.round(event.percent)}%`;
    }
  }

  function appendInboxRow(event) {
    let node = Array.from(inbox.children).find((el) => el.dataset.id === event.id);
    if (!node) {
      node = document.createElement('li');
      node.className = 'qrow';
      node.dataset.id = event.id;
      inbox.prepend(node);
    }
    const done = event.state === 'done';
    const paused = event.state === 'paused';
    const pct = done ? 100 : (event.size ? Math.min(100, event.done / event.size * 100) : 0);
    node.dataset.state = done ? 'done' : paused ? 'cancelled' : 'sending';
    node.innerHTML = `
      <span class="qrow__type">${event.dir ? 'DIR' : escapeHtml(extOf(event.name))}</span>
      <span class="qrow__name" title="${escapeHtml(event.name)}">${escapeHtml(event.name)}</span>
      <span class="qrow__meta" data-state="${done ? 'done' : paused ? 'cancelled' : 'sending'}">${fmtSize(event.size)} · ${done ? (event.verified ? '已完成 · SHA-256 校验通过' : '已完成') : paused ? '已中断，可续传' : '接收中'}</span>
      <span class="qrow__bar"><i style="width:${pct}%"></i></span>
      <span class="qrow__pct">${Math.round(pct)}%</span>
      ${done && event.path ? `<button class="btn btn--quiet btn--tiny" type="button" data-reveal="${escapeHtml(event.path)}" aria-label="在 Finder 中定位 ${escapeHtml(event.name)}" title="在 Finder 中定位">↗</button>` : '<span></span>'}`;
    $('#inbox-empty').hidden = true;
    $('#inbox-hint').textContent = inbox.querySelector('[data-state="sending"]') ? '接收中' : '空闲';
  }

  async function loadHistory() {
    try {
      const res = await fetch('/api/history', { cache: 'no-store' });
      const data = await res.json();
      state.history = data.history || [];
      renderHistory();
    } catch {
      /* 历史读不到不影响主流程 */
    }
  }

  async function refreshDevicesLive(silent = false) {
    if (!silent) deviceHint.textContent = '正在搜索';
    try {
      const manual = DEVICES.filter((d) => d.manual);
      DEVICES = [...await KC.discover(3), ...manual];
      const preferred = DEVICES.find((d) => d.paired) || DEVICES[0];
      // 轮询时不要打断用户已经做出的选择
      if (!state.target || !DEVICES.some((d) => d.id === state.target)) {
        state.target = preferred ? preferred.id : null;
      }
      renderDevices();
      updateAction();
    } catch (err) {
      if (!silent) {
        deviceHint.textContent = '搜索失败';
        toast(`搜索设备失败：${err.message}`, 'error');
      }
    }
  }

  function startDiscoveryLoop() {
    window.setInterval(() => {
      if (state.sending || document.hidden) return;
      refreshDevicesLive(true);
    }, 12000);
  }

  function bindLive() {
    KC.on('resync', (event) => {
      const seed = event.snapshot;
      if (seed.messages) state.messages = seed.messages.filter((message) => !state.clearedMessages.has(messageKey(message)));
      state.history = seed.history || state.history;
      state.recv = seed.recv || state.recv;
      const current = new Map(DEVICES.map((peer) => [peer.id, peer]));
      (seed.peers || []).forEach((peer) => { if (!current.has(peer.id)) current.set(peer.id, peer); });
      DEVICES = Array.from(current.values());
      if (seed.send) {
        state.sending = true; state.batch = seed.send.batch; applyProgress(seed.send);
      } else if (state.sending && seed.lastSend) {
        state.sending = false; state.batch = null;
        applyProgress({ ...seed.lastSend, final: true });
      }
      paintRecv(); renderDevices(); renderHistory(); updateAction();
    });
    KC.on('progress', applyProgress);

    KC.on('send_started', (event) => {
      state.batch = event.batch;
      state.sending = true;
      state.cancelling = false;
      applyProgress({ ...event, rows: event.items, total: 0, done: 0, percent: 0, speed: 0, finished: 0 });
      renderQueue();
      updateAction();
    });
    KC.on('send_done', (event) => {
      if (state.batch && event.batch !== state.batch) return;
      state.sending = false;
      state.cancelling = false;
      state.batch = null;
      if (state.codeRequest?.kind !== 'chat') $('#code-modal').hidden = true;
      updateAction();
      if (event.ok) {
        renderMeter({ percent: 100, phase: 'done' });
        toast('发送完成', 'ok');
      } else if (event.cancelled) {
        toast('已取消，已接收的分块会保留，可重试未完成项');
        actionNote.textContent = `已完成 ${event.doneCount} 项，其余可续传`;
      } else {
        renderMeter({ percent: 0, phase: 'error' });
        toast(`发送失败：${event.error || event.failed.join('、')}`, 'error');
      }
      loadHistory();
    });

    KC.on('need_code', (event) => openCodeModal(event.prompt, event));
    KC.on('code_closed', (event) => {
      state.codeQueue = state.codeQueue.filter((item) => item.requestId !== event.requestId);
      if (state.codeRequest?.requestId === event.requestId) {
        state.codeRequest = null;
        $('#code-modal').hidden = true;
        const next = state.codeQueue.shift();
        if (next) openCodeModal(next.prompt, next);
      }
    });
    KC.on('messages_cleared', (event) => removeClearedMessages(event.removed));
    KC.on('message', (event) => {
      const message = event.message;
      if (state.clearedMessages.has(messageKey(message))) return;
      const index = state.messages.findIndex((item) => item.id === message.id && item.direction === message.direction
        && (message.direction === 'out' || item.peerId === message.peerId));
      if (index < 0) state.messages.push(message); else state.messages[index] = message;
      if (message.direction === 'in' && !DEVICES.some((peer) => peer.id === message.peerId)) {
        DEVICES.push({ id: message.peerId, name: message.peerName, addr: message.peerAddr, paired: true, tls: true });
        if (!state.target) state.target = message.peerId;
        renderDevices();
      }
      renderMessages();
      if (message.direction === 'in') toast(`${message.peerName}：${message.text.slice(0, 60)}`);
    });
    KC.on('peers_changed', () => { if (!state.sending) refreshDevicesLive(true); });
    KC.on('background_error', (event) => toast(`后台接收未启动：${event.error}`, 'error'));
    KC.on('recv_file', appendInboxRow);
    KC.on('recv_state', (event) => { state.recv = { ...state.recv, ...event }; paintRecv(); });
    KC.on('history_changed', loadHistory);

    // 外壳拦截窗口拖放后把真实路径交回来
    KC.bindDrop(async (paths) => {
      try {
        const items = await KC.stat(paths);
        if (items.length) addFiles(items);
      } catch (err) {
        toast(`读取拖入的文件失败：${err.message}`, 'error');
      }
    });
  }

  /* ---------- 启动 ---------- */

  async function boot() {
    LIVE = KC ? await KC.init() : false;

    if (LIVE) {
      const seed = KC.bootstrap || {};
      DEVICES = seed.peers || [];
      state.messages = seed.messages || [];
      applyTheme(seed.preferences?.theme || 'dark');
      const identity = seed.identity || {};
      if (identity.name) $('#host-name').textContent = identity.name;
      if (identity.ip) $('#host-ip').textContent = `${identity.ip}:${identity.port || ''}`.replace(/:$/, '');
      if (identity.fp) {
        const clean = String(identity.fp).replace(/^sha256:/, '');
        $('#host-fp').textContent = clean;
      }
      if (seed.recv) {
        state.recv = {
          on: Boolean(seed.recv.on),
          code: seed.recv.code || null,
          addr: seed.recv.addr || '',
          dir: seed.recv.dir || '',
        };
      }
      state.history = seed.history || [];

      // 真实链路下不提供"模拟接收"
      document.querySelectorAll('[data-live-hide]').forEach((el) => { el.hidden = true; });

      bindLive();
      if (seed.lastSend && !seed.send) applyProgress({ ...seed.lastSend, final: true });
      if (seed.send) {
        state.sending = true;
        state.batch = seed.send.batch;
        applyProgress(seed.send);
      }
      if (seed.codeRequests?.length) seed.codeRequests.forEach((request) => openCodeModal(request.prompt, request));
      else if (seed.needCode) openCodeModal();
      paintRecv();
      renderHistory();
      if (!seed.send) renderMeter({ percent: 0, phase: 'idle' });
      renderDevices();
      updateAction();
      setPage('send');
      await refreshDevicesLive();
      startDiscoveryLoop();
      return;
    }

    renderDevices();
    SEED_FILES.forEach((seed) => {
      state.files.push({
        id: uid(),
        name: seed.name,
        size: seed.size,
        ext: extOf(seed.name),
        status: 'queued',
        pct: 0,
      });
    });
    renderQueue();
    renderHistory();
    renderMeter({ percent: 0, phase: 'idle' });
    setRecv(false);
    // 已配对的设备优先作为默认目标，减少一次点击
    const preferred = DEVICES.find((d) => d.paired) || DEVICES[0];
    if (preferred) state.target = preferred.id;
    renderDevices();
    updateAction();
    setPage('send');
    $('#net-led').dataset.state = 'off';
  }

  function messageKey(message) {
    return JSON.stringify([message.direction, message.direction === 'in' ? message.peerId : '', message.id]);
  }

  function removeClearedMessages(removed) {
    removed.forEach((message) => state.clearedMessages.add(messageKey(message)));
    state.messages = state.messages.filter((message) => !state.clearedMessages.has(messageKey(message)));
    renderMessages();
  }

  function renderMessages() {
    const peer = DEVICES.find((item) => item.id === state.target);
    const messages = state.messages.filter((item) => peer && (item.peerId === peer.id || (
      peer.addr && item.peerAddr === peer.addr && (
        peer.id.startsWith('manual:') || item.peerId.startsWith('manual:') || item.peerId === item.peerAddr
      )
    )));
    $('#chat-peer').textContent = peer?.name || '';
    $('#chat-empty').hidden = messages.length > 0;
    $('#chat-clear').disabled = !LIVE || !messages.length || state.chatClearing;
    $('#chat-input').disabled = !LIVE || !peer;
    $('#chat-send').disabled = !LIVE || !peer || state.chatPosting || !$('#chat-input').value.trim();
    const list = $('#messages');
    const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
    list.replaceChildren();
    messages.forEach((message) => {
      const row = document.createElement('li');
      row.className = `message message--${message.direction}`;
      const text = document.createElement('p');
      text.className = 'message__text';
      text.textContent = message.text;
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.className = 'message__copy';
      copy.setAttribute('aria-label', '复制这条消息');
      copy.title = '复制这条消息';
      copy.textContent = '⧉';
      copy.addEventListener('click', async () => {
        try {
          await navigator.clipboard.writeText(message.text);
          toast('消息已复制', 'ok');
        } catch {
          toast('无法复制消息，请检查剪贴板权限', 'error');
        }
      });
      const meta = document.createElement('span');
      meta.className = 'message__meta';
      const clock = new Date(message.time * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
      meta.textContent = `${clock} · ${message.direction === 'in' ? message.peerName : ({sending: '发送中', sent: '已送达', failed: '未送达'})[message.status] || message.status}`;
      row.append(text, copy, meta);
      if (message.status === 'failed' && message.direction === 'out') {
        const retry = document.createElement('button');
        retry.type = 'button'; retry.className = 'btn btn--quiet btn--tiny';
        retry.textContent = '重试'; retry.title = message.error || '重试这条消息';
        retry.addEventListener('click', async () => {
          retry.disabled = true;
          try { await KC.sendMessage(message.text, peer, message.id); }
          catch (err) { toast(err.message, 'error'); retry.disabled = false; }
        });
        row.append(retry);
      }
      list.append(row);
    });
    if (atBottom) list.scrollTop = list.scrollHeight;
  }

  const chatClearDialog = $('#chat-clear-dialog');
  let chatClearTarget = null;
  $('#chat-clear').addEventListener('click', () => {
    chatClearTarget = DEVICES.find((item) => item.id === state.target);
    if (!chatClearTarget) return;
    $('#chat-clear-description').textContent = `将清空本机与 ${chatClearTarget.name} 的聊天记录。对方的记录会保留。`;
    chatClearDialog.returnValue = 'cancel';
    chatClearDialog.showModal();
  });
  chatClearDialog.addEventListener('close', async () => {
    const peer = chatClearTarget;
    chatClearTarget = null;
    if (chatClearDialog.returnValue !== 'clear' || !peer) return;
    state.chatClearing = true;
    $('#chat-clear').disabled = true;
    try {
      const result = await KC.clearMessages(peer.id, peer.addr || '');
      removeClearedMessages(result.removed);
      toast('聊天记录已清空', 'ok');
    } catch (err) {
      toast(`清空失败：${err.message}`, 'error');
    } finally {
      state.chatClearing = false;
      renderMessages();
    }
  });

  $('#chat-input').addEventListener('input', () => {
    $('#chat-send').disabled = !state.target || state.chatPosting || !$('#chat-input').value.trim();
  });
  $('#chat-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const peer = DEVICES.find((item) => item.id === state.target);
    const text = $('#chat-input').value;
    if (!peer || !text.trim() || !LIVE || state.chatPosting) return;
    state.chatPosting = true;
    $('#chat-send').disabled = true;
    try {
      await KC.sendMessage(text, peer, crypto.randomUUID());
      if ($('#chat-input').value === text) $('#chat-input').value = '';
    } catch (err) { toast(err.message, 'error'); }
    state.chatPosting = false;
    renderMessages();
  });
  let chatComposing = false;
  $('#chat-input').addEventListener('compositionstart', () => { chatComposing = true; });
  $('#chat-input').addEventListener('compositionend', () => { chatComposing = false; });
  $('#chat-input').addEventListener('keydown', (event) => {
    if (event.isComposing || chatComposing || event.keyCode === 229) return;
    if (event.key === 'Enter' && !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey) {
      event.preventDefault();
      if (!event.repeat) $('#chat-form').requestSubmit();
    }
  });

  window.__kcResume = async () => {
    if (!LIVE) return;
    try {
      const response = await fetch('/api/bootstrap', { cache: 'no-store' });
      if (response.ok) KC.emit({ type: 'resync', snapshot: await response.json() });
    } catch { /* 后端暂不可用，SSE 会继续重连 */ }
  };

  const themeToggle = $('#theme-toggle');
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="color-scheme"]').content = theme;
    const label = theme === 'dark' ? '切换到浅色主题' : '切换到深色主题';
    themeToggle.setAttribute('aria-label', label);
    themeToggle.title = label;
    themeToggle.setAttribute('aria-pressed', String(theme === 'light'));
    try { localStorage.setItem('kc-theme', theme); } catch { /* 存储受限时仍可切换 */ }
  }
  themeToggle.addEventListener('click', async () => {
    const previous = document.documentElement.dataset.theme;
    const next = previous === 'dark' ? 'light' : 'dark';
    themeToggle.disabled = true;
    applyTheme(next);
    try {
      if (LIVE) await KC.post('/api/preferences', { theme: next });
    } catch (err) {
      applyTheme(previous);
      toast(`主题保存失败：${err.message}`, 'error');
    } finally { themeToggle.disabled = false; }
  });
  let initialTheme = 'dark';
  try { if (localStorage.getItem('kc-theme') === 'light') initialTheme = 'light'; } catch { /* 使用默认主题 */ }
  applyTheme(initialTheme);
  $('#retry-btn').addEventListener('click', async () => {
    const retry = retryGroup();
    if (state.sending || !retry.batch) return;
    state.sending = true;
    state.batch = null;
    updateAction();
    try {
      const result = await KC.retry(retry.batch, retry.paths);
      if (state.sending) state.batch = result.batch;
    } catch (err) { state.sending = false; updateAction(); toast(`无法重试：${err.message}`, 'error'); }
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-reveal]');
    if (!button || !LIVE) return;
    try { await KC.reveal(button.dataset.reveal); }
    catch (err) { toast(`无法定位：${err.message}`, 'error'); }
  });
  boot();
})();
