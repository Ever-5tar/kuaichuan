const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(__dirname + '/../src/kuaichuan-web/app.js', 'utf8');
const controls = {};
const noop = () => {};
const state = { files: [{ id: 'a', path: 'a', status: 'error', batch: 'b1' }], target: 'peer' };
const ctx = { state, LIVE: true, $: id => controls[id] ??= {}, renderQueue: noop, toast: noop,
  extOf: String, fmtSize: String, actionNote: {}, actionbar: { dataset: {} }, sendBtn: { classList: { remove: noop } } };
vm.runInNewContext(src.slice(src.indexOf('  function queuedFiles('), src.indexOf('  function sendRound(')), ctx);
ctx.addFiles([{ path: 'a' }]);
assert.equal(ctx.retryGroup().batch, 'b1');
ctx.addFiles([{ path: 'b', name: 'b' }]);
assert.equal(controls['#retry-btn'].hidden, false);
assert.deepEqual(Array.from(ctx.retryGroup().paths), ['a']);
assert.deepEqual(Array.from(ctx.queuedFiles(), f => f.path), ['b']);
