/* 文字の読み取りの作業役。今のアプリと同じ型を、ブラウザの中で動かす。画像は外へ送らない。 */
import * as ort from 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/ort.wasm.min.mjs';

ort.env.wasm.numThreads = 1;
ort.env.wasm.wasmPaths = 'https://cdn.jsdelivr.net/npm/onnxruntime-web@1.31.1/dist/';
/** 読み取りの型。受け取れなければ、少し置いて、次に頼まれた時にもう一度受け取る */
let session = null;
let missed = -Infinity;
const open = () => {
  if (performance.now() - missed < 10000) return Promise.reject(new Error('読み取りの型を受け取れません'));
  return (session ??= fetch(new URL('rec.onnx', self.location.href))
    .then((r) => { if (!r.ok) throw new Error(`rec.onnx ${r.status}`); return r.arrayBuffer(); })
    .then((model) => ort.InferenceSession.create(model, { executionProviders: ['wasm'] }))
    .catch((e) => { session = null; missed = performance.now(); throw e; }));
};
open().catch(() => {});

let line = Promise.resolve();
self.onmessage = ({ data }) => {
  line = line.then(async () => {
    try {
      const s = await open();
      const out = (await s.run({ [s.inputNames[0]]: new ort.Tensor('float32', data.x, [1, 3, 48, data.width]) }))[s.outputNames[0]];
      const [, cols, letters] = out.dims;
      const best = new Int32Array(cols);
      const sure = new Float32Array(cols);
      for (let c = 0; c < cols; c++) {
        for (let l = 0, at = c * letters; l < letters; l++) if (out.data[at + l] > sure[c]) { sure[c] = out.data[at + l]; best[c] = l; }
      }
      self.postMessage({ id: data.id, best, sure });
    } catch (e) { self.postMessage({ id: data.id, failed: String(e) }); }
  });
};
