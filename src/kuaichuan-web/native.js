/* =============================================================================
   快传 · 原生后端桥
   页面既能在浏览器里以纯前端方式演示（mock），也能由 WKWebView 外壳
   通过本地 HTTP + SSE 接上真实引擎（live）。
   ========================================================================== */
(() => {
  'use strict';

  const api = {
    mode: 'mock',
    bootstrap: null,
    handlers: new Map(),
    source: null,

    on(type, fn) {
      if (!this.handlers.has(type)) this.handlers.set(type, []);
      this.handlers.get(type).push(fn);
    },

    emit(event) {
      (this.handlers.get(event.type) || []).forEach((fn) => fn(event));
      (this.handlers.get('*') || []).forEach((fn) => fn(event));
    },

    async init() {
      try {
        const res = await fetch('/api/bootstrap', { cache: 'no-store' });
        if (!res.ok) return false;
        this.bootstrap = await res.json();
      } catch {
        return false;
      }
      this.mode = 'live';
      this.listen();
      return true;
    },

    listen() {
      if (this.source) this.source.close();
      const source = new EventSource('/api/events');
      source.onopen = async () => {
        try {
          const res = await fetch('/api/bootstrap', { cache: 'no-store' });
          if (res.ok) this.emit({ type: 'resync', snapshot: await res.json() });
        } catch { /* 重连后再同步 */ }
      };
      source.onmessage = (event) => {
        try {
          this.emit(JSON.parse(event.data));
        } catch {
          /* 心跳或半包，忽略 */
        }
      };
      source.onerror = () => {
        /* EventSource 会自动重连，无需干预 */
      };
      this.source = source;
    },

    async post(path, payload) {
      const res = await fetch(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload || {}),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `${path} 返回 ${res.status}`);
      return data;
    },

    async upload(file, name = file.name, group = "", directory = false) {
      const res = await fetch(`/api/upload?name=${encodeURIComponent(name)}&group=${group || crypto.randomUUID().replaceAll('-', '')}&directory=${directory ? 1 : 0}`, {
        method: 'POST', body: directory ? new Blob([]) : file,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || '读取文件失败');
      return data;
    },

    discover(timeout = 3) {
      return this.post('/api/discover', { timeout }).then((r) => r.devices || []);
    },

    pick(kind) {
      return this.post('/api/pick', { kind }).then((r) => r.items || []);
    },

    stat(paths) {
      return this.post('/api/stat', { paths }).then((r) => r.items || []);
    },

    send(paths, target) {
      return this.post('/api/send', { paths, target });
    },

    sendMessage(text, target, id) { return this.post('/api/message/send', { text, target, id }); },
    clearMessages(peerId, address) { return this.post('/api/message/clear', { peerId, address }); },
    background(enabled) { return this.post('/api/background', { enabled }); },
    cancel(batch) { return this.post('/api/send/cancel', { batch }); },
    retry(batch, paths) { return this.post('/api/send/retry', { batch, paths }); },
    reveal(path) { return this.post('/api/reveal', { path }); },

    recvStart(dir) {
      return this.post('/api/recv/start', { dir });
    },

    recvStop() {
      return this.post('/api/recv/stop', {});
    },

    submitCode(code, requestId) {
      return this.post('/api/pair-code', { code, requestId });
    },

    clearHistory() {
      return this.post('/api/history/clear', {});
    },

    /* 外壳拖放文件时由 Swift 注入：window.__kcDrop([paths]) */
    bindDrop(handler) {
      window.__kcDrop = handler;
    },
  };

  window.KC = api;
})();
