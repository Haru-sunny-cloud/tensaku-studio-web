/* 作業役。`?role=ui` は画面の返事と保存、`?role=build` は返却PDFの組版。 */
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.29.0/full/pyodide.mjs';

const role = new URL(self.location.href).searchParams.get('role');
const here = new URL('./', self.location.href);
let py, runtime, saving = null, dirty = false, failed = false, later = 0, wait = 3000;
const asked = new Map();
const warn = (detail) => self.postMessage({ type: 'warn', detail: String(detail).slice(-1500) });
self.addEventListener('unhandledrejection', (e) => warn(e.reason));
let count = 0;

/** 読み取りの係。2つに分けて、同時に読む */
const readers = [];
let hired = 0;
function hireReaders() {
  if (!readers.length && hired < 6) {
    for (let i = 0; i < 2; i++) {
      hired++;
      const w = new Worker(new URL('ocr.js', self.location.href), { type: 'module' });
      w.busy = 0;
      w.onmessage = ({ data }) => { w.busy--; asked.get(data.id)?.(data.failed ? undefined : py.toPy([data.best, data.sure])); asked.delete(data.id); if (data.failed) warn(data.failed); };
      w.onerror = (e) => { warn(`読み取りの係: ${e.message}`); readers.splice(readers.indexOf(w), 1); for (const [id, f] of asked) if (w.ids?.has(id)) { f(undefined); asked.delete(id); } };
      readers.push(w);
    }
  }
}
const read = (width, bytes) => new Promise((done) => {
  hireReaders();
  if (!readers.length) { done(undefined); return; }
  const w = readers.reduce((a, b) => (b.busy < a.busy ? b : a));
  const id = ++count;
  asked.set(id, done);
  (w.ids ??= new Set()).add(id);
  w.busy++;
  const raw = bytes.toJs();
  const x = new Float32Array(raw.slice().buffer);
  w.postMessage({ id, width, x }, [x.buffer]);
});

const rest = (ms) => new Promise((done) => setTimeout(done, ms));
const sync = (load) => new Promise((done, fail) => py.FS.syncfs(load, (e) => (e ? fail(e) : done())));
/** 切れた接続は、覚えられたまま使われ続ける。捨てて、次に開き直す */
function reconnect() {
  const { dbs } = py.FS.filesystems.IDBFS;
  for (const name of Object.keys(dbs)) { try { dbs[name].close(); } catch { /* もう切れている */ } delete dbs[name]; }
}
/** 保存場所とのやりとり1回。返事が来ないままになることがあるので、待つ長さを決めておく */
async function exchange(load) {
  let timer;
  try {
    await Promise.race([sync(load), new Promise((_, fail) => { timer = setTimeout(() => fail(new Error('保存場所から返事がありません')), 30000); })]);
  } catch (e) { reconnect(); throw e; } finally { clearTimeout(timer); }
}
/**
 * 変わった所だけを、ブラウザの保存場所（IndexedDB）へ写す。断られたら、すぐに2回やり直し、それでもだめなら画面に言う。
 * その後も、間を空けてやり直し続ける。待つ人は、だめと分かった所で先へ進む（直した物は、ここには残っている）。
 */
function save() {
  dirty = true;
  saving ??= (async () => {
    clearTimeout(later);
    try {
      for (let n = 0; dirty;) {
        dirty = false;
        try { await exchange(false); n = 0; } catch (e) {
          dirty = true;
          if (failed || ++n > 2) throw e;
          await rest(150 * n);
        }
      }
      failed = false;
      wait = 3000;
      self.postMessage({ type: 'saved' });
    } catch (e) {
      failed = true;
      self.postMessage({ type: 'save-failed', full: e?.name === 'QuotaExceededError', detail: String(e?.message ?? e) });
      later = setTimeout(save, wait);
      wait = Math.min(30000, wait * 2);
    } finally { saving = null; }
  })();
  return saving;
}
/** Python が壊れて、もう何も受け付けない */
const isDead = (e) => !!e?.pyodide_fatal_error || /fatally failed/i.test(String(e));

/** 初めに受け取る物の大きさの合計（Pyodide 0.29.0 の本体と、下の loadPackage の物）。版か物を替えたら、測り直す */
const PARTS = 47_558_658;
/** 届いたバイト数を数えて、棒に本当の進みを出す。前に開いた時の控えがあれば、すぐ終わる */
function countParts(tell) {
  const plain = self.fetch;
  let got = 0;
  let told = 0;
  self.fetch = async (...args) => {
    const res = await plain(...args);
    if (!res.ok || !res.body || !(res.url || String(args[0]?.url ?? args[0])).includes('/pyodide/')) return res;
    const counted = res.body.pipeThrough(new TransformStream({
      transform(chunk, out) {
        got += chunk.byteLength;
        const now = Math.min(1, got / PARTS);
        if (now - told >= 0.01) { told = now; tell(now); }
        out.enqueue(chunk);
      },
    }));
    return new Response(counted, { status: res.status, statusText: res.statusText, headers: res.headers });
  };
  return () => { self.fetch = plain; };
}

async function boot() {
  const step = (n, share) => self.postMessage({ type: 'progress', step: n, share });
  let at = 0;
  const stop = countParts((share) => step(at, share));
  py = await loadPyodide();
  at = 1;
  await py.loadPackage(['pymupdf', 'opencv-python', 'numpy', 'pydantic', 'pillow', 'fastapi', 'starlette', 'ssl'], { messageCallback() {} });
  stop();
  step(2, 1);
  const got = await fetch(new URL(`app.zip?v=${new URL(self.location.href).searchParams.get('v')}`, here));
  if (!got.ok) throw new Error(`app.zip ${got.status}`);
  const zip = await got.arrayBuffer();
  py.FS.mkdir('/app');
  py.unpackArchive(zip, 'zip', { extractDir: '/app' });
  py.FS.symlink('legacy_tools', '/app/engine/道具');
  py.FS.symlink('rules', '/app/engine/資料');
  if (role === 'ui') {
    py.FS.mkdir('/data');
    py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data');
    await exchange(true).catch(() => exchange(true)).catch((e) => { throw new Error(`STORAGE ${e?.message ?? e}`); });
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
    }), read, (ticket, done) => self.postMessage({ type: 'sheet', ticket, done }));
  }
  self.postMessage({ type: 'ready' });
  if (role === 'ui') hireReaders();       // 答案を置いてからでなく、開いた時に字を読む用意をしておく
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
      if (isDead(e)) self.postMessage({ type: 'dead' });
    } finally { body.destroy(); headers.destroy(); }
  } else if (data.type === 'listen') {
    // Python の待ち受けは、then を付けて初めて動き出す
    runtime.listen(data.project, (event) => {
      self.postMessage({ type: 'event', project: data.project, data: event });
      if (!event.includes('"status":"running"')) void save();        // 枠の検出や組版の結果も残す。途中の進みでは、残す物は変わらない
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
    } catch (e) { warn(e); if (isDead(e)) self.postMessage({ type: 'dead' }); } finally { pdf.destroy(); }
    self.postMessage({ type: 'built', id: data.id, zip });
  }
};
