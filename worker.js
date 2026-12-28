/* 作業役。`?role=ui` は画面の返事と保存、`?role=build` は返却PDFの組版。 */
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/pyodide.mjs';

const role = new URL(self.location.href).searchParams.get('role');
const here = new URL('./', self.location.href);
let py, runtime, saving = null, dirty = false;
const asked = new Map();
const warn = (detail) => self.postMessage({ type: 'warn', detail: String(detail).slice(-1500) });
self.addEventListener('unhandledrejection', (e) => warn(e.reason));
let count = 0;

/** 読み取りの係。2つに分けて、同時に読む */
const readers = [];
const read = (width, bytes) => new Promise((done) => {
  if (!readers.length) {
    for (let i = 0; i < 2; i++) {
      const w = new Worker(new URL('ocr.js', self.location.href), { type: 'module' });
      w.busy = 0;
      w.onmessage = ({ data }) => { w.busy--; asked.get(data.id)?.(data.failed ? undefined : py.toPy([data.best, data.sure])); asked.delete(data.id); if (data.failed) warn(data.failed); };
      w.onerror = (e) => { warn(`読み取りの係: ${e.message}`); w.broken = true; for (const [id, f] of asked) if (w.ids?.has(id)) { f(undefined); asked.delete(id); } };
      readers.push(w);
    }
  }
  const w = readers.reduce((a, b) => (b.busy < a.busy ? b : a));
  if (w.broken) { done(undefined); return; }
  const id = ++count;
  asked.set(id, done);
  (w.ids ??= new Set()).add(id);
  w.busy++;
  const raw = bytes.toJs();
  const x = new Float32Array(raw.slice().buffer);
  w.postMessage({ id, width, x }, [x.buffer]);
});

const sync = (load) => new Promise((done, fail) => py.FS.syncfs(load, (e) => (e ? fail(e) : done())));
/** 変わった所だけを、ブラウザの保存場所（IndexedDB）へ写す */
function save() {
  dirty = true;
  saving ??= (async () => {
    try {
      while (dirty) { dirty = false; await sync(false); }
      self.postMessage({ type: 'saved' });
    } catch { self.postMessage({ type: 'save-failed' }); } finally { saving = null; }
  })();
  return saving;
}

async function boot() {
  const step = (n) => self.postMessage({ type: 'progress', step: n });
  py = await loadPyodide();
  step(1);
  await py.loadPackage(['pymupdf', 'opencv-python', 'numpy', 'pydantic', 'pillow', 'fastapi', 'starlette', 'ssl'], { messageCallback() {} });
  step(2);
  const zip = await (await fetch(new URL(`app.zip?v=${new URL(self.location.href).searchParams.get('v')}`, here))).arrayBuffer();
  py.FS.mkdir('/app');
  py.unpackArchive(zip, 'zip', { extractDir: '/app' });
  py.FS.symlink('legacy_tools', '/app/engine/道具');
  py.FS.symlink('rules', '/app/engine/資料');
  if (role === 'ui') {
    py.FS.mkdir('/data');
    py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data');
    await sync(true);
  }
  await py.runPythonAsync(`
import os, sys
sys.path[:0] = ['/app/backend', '/app/web', '/app/lib']
sys.dont_write_bytecode = True
os.environ['TENSAKU_DATA_DIR'] = '${role === 'ui' ? '/data' : '/tmp/data'}'
import warnings; warnings.simplefilter('ignore')
import runtime
runtime.install()
import app.main
runtime.attach()
`);
  runtime = py.pyimport('runtime');
  if (role === 'ui') {
    runtime.start((project, settings, answer, pdf) => new Promise((done) => {
      const id = ++count;
      asked.set(id, done);
      const data = pdf.toJs();
      self.postMessage({ type: 'build', id, project, settings, answer, pdf: data }, [data.buffer]);
    }), read);
  }
  self.postMessage({ type: 'ready' });
}
const ready = boot().catch((e) => { self.postMessage({ type: 'failed', detail: String(e?.message ?? e).slice(-1500) }); throw e; });

self.onmessage = async ({ data }) => {
  await ready;
  if (data.type === 'request') {
    const body = py.toPy(new Uint8Array(data.body ?? 0));
    const headers = py.toPy(data.headers);
    try {
      const result = await runtime.handle(data.method, data.url, headers, body.tobytes());
      const [status, sent, bytes] = result.toJs();
      result.destroy();
      // 案件が消えないよう、保存が終わってから返事をする
      if (data.method !== 'GET') await save();
      self.postMessage({ type: 'response', id: data.id, status, headers: sent, body: bytes }, [bytes.buffer]);
    } catch (e) {
      self.postMessage({ type: 'response', id: data.id, status: 500, headers: [], body: new Uint8Array(), detail: String(e).slice(-1500) });
    } finally { body.destroy(); headers.destroy(); }
  } else if (data.type === 'listen') {
    // Python の待ち受けは、then を付けて初めて動き出す
    runtime.listen(data.project, (event) => {
      self.postMessage({ type: 'event', project: data.project, data: event });
      void save();        // 枠の検出や組版の結果も残す
    }).then(() => {}, warn);
  } else if (data.type === 'built') {
    asked.get(data.id)?.(data.zip ? py.toPy(data.zip).tobytes() : undefined);
    asked.delete(data.id);
  } else if (data.type === 'build') {
    let zip = null;
    const pdf = py.toPy(data.pdf);
    try {
      const made = runtime.compose_job(data.project, data.settings, data.answer, pdf.tobytes());
      if (made) { zip = made.toJs(); made.destroy(); }
    } catch (e) { warn(e); } finally { pdf.destroy(); }
    self.postMessage({ type: 'built', id: data.id, zip });
  }
};
