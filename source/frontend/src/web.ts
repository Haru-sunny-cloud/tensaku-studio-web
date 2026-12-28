/**
 * リンクで開ける版の入口。サーバーの代わりに、ページの中の作業役が返事をする。
 * 答案・点・文は、このブラウザの中（IndexedDB）だけに置き、外へは送らない。
 */
import { useStudio } from './store/studioStore';

type Reply = { status: number; headers: [string, string][]; body: Uint8Array<ArrayBuffer> };
/** 作業役の返事が1つもないまま、これだけ待ったら、止まったとみなす（5秒 × 回数）。重い読み取りの間も、進みは届く */
const QUIET = 12;
const BASE = new URL('./', window.location.href);
const STEPS = ['準備しています', 'PDFの部品を読み込んでいます', 'もうすぐ開きます'];

let ui: Worker;
let count = 0;
let quiet = 0;
/** 保存できない・止まった、を画面の上の帯に出す。直ったら null */
const tell = (storage: 'full' | 'failed' | 'stopped' | null) => {
  if (useStudio.getState().storage !== storage) useStudio.setState({ storage });
};
const waiting = new Map<number, (r: Reply) => void>();
const sources = new Map<string, Set<LocalEvents>>();
let health: Reply | null = null;
/** 用紙の読み取りの進み（%）。作業役が読みながら送ってくる */
let sheet = { ticket: '', done: 0 };

async function ask(method: string, url: string, headers: [string, string][], body: ArrayBuffer | null): Promise<Reply> {
  const isHealth = method === 'GET' && url === '/api/v1/health';
  if (isHealth && health) return health;       // 組版などで手がふさがっている間も、止まったとはみなさない
  if (url.startsWith('/api/v1/read-sheet/progress?')) {        // 作業役は読む仕事で手がふさがり、尋ねても返事が遅れる
    const known = new URLSearchParams(url.split('?')[1]).get('ticket') === sheet.ticket;
    const body = new TextEncoder().encode(JSON.stringify(known ? { done: sheet.done, total: 100 } : { done: null, total: null }));
    return { status: 200, headers: [['content-type', 'application/json']], body };
  }
  const id = ++count;
  const reply = await new Promise<Reply>((done) => {
    waiting.set(id, done);
    ui.postMessage({ type: 'request', id, method, url, headers, body }, body ? [body] : []);
  });
  if (isHealth && reply.status === 200) health = reply;
  return reply;
}

/** 作業役からの知らせを、いつもの EventSource と同じ形で渡す */
class LocalEvents {
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  private readonly project: string;

  constructor(url: string) {
    this.project = decodeURIComponent(/projects\/([^/]+)\/events/.exec(url)?.[1] ?? '');
    const known = sources.get(this.project);
    if (known) known.add(this);
    else {
      sources.set(this.project, new Set([this]));
      ui.postMessage({ type: 'listen', project: this.project });
    }
    queueMicrotask(() => this.onopen?.());
  }

  close() {
    sources.get(this.project)?.delete(this);
  }
}

function worker(role: 'ui' | 'build', onMessage: (data: any) => void): Promise<Worker> { // eslint-disable-line @typescript-eslint/no-explicit-any
  return new Promise((done, fail) => {
    const w = new Worker(new URL(`worker.js?role=${role}&v=${import.meta.env.VITE_WEB}`, BASE), { type: 'module' });
    w.onerror = (e) => fail(new Error(e.message));
    w.onmessage = ({ data }) => {
      if (data.type === 'ready') done(w);
      else if (data.type === 'failed') fail(new Error(data.detail));
      else if (data.type === 'warn') console.error(data.detail);
      else onMessage(data);
    };
  });
}

function screen() {
  const root = document.getElementById('root')!;
  root.innerHTML = `<main class="t3-boot"><h1>Tensaku Studio</h1><p role="status"></p><div class="t3-boot-bar"><i></i></div>
    <small>答案は、このブラウザの中だけに保存します。</small></main>`;
  // 2回目からは控えを使って数秒で開く。長い時だけ、止まっていないことと訳を言う
  const slow = setTimeout(() => {
    const small = root.querySelector('.t3-boot small');
    if (small && bar.isConnected) small.textContent = 'はじめて開く時や、更新のあとは、部品（約50MB）を受け取るので1〜2分かかることがあります。次からは早く開きます。';
  }, 6000);
  const status = root.querySelector('p')!;
  const bar = root.querySelector('i')!;
  return {
    /** share は、受け取る部品のうち届いた分（0〜1）。棒の8割をこれで進める */
    step(n: number, share = 0) { status.textContent = `${STEPS[n] ?? ''}${n < 2 && share > 0 ? ` ${Math.round(share * 100)}%` : ''}`; bar.style.width = `${Math.max(4, Math.round(share * 80))}%`; },
    stop(title: string, text: string, detail = '') {
      clearTimeout(slow);
      status.textContent = title;
      bar.parentElement!.remove();
      const small = root.querySelector('small')!;
      small.textContent = text;
      if (detail) { const pre = document.createElement('pre'); pre.textContent = detail; small.after(pre); }
    },
  };
}

/** 使える状態になったら true。もう1つのタブで開いている時などは、理由を出して false */
export async function bootWeb(): Promise<boolean> {
  const view = screen();
  view.step(0);
  if (!('serviceWorker' in navigator) || !navigator.locks) {
    view.stop('このブラウザでは開けません。', '新しい Chrome・Edge・Safari で開いてください。');
    return false;
  }
  // 2つのタブで同時に直すと、片方の保存が消える
  const alone = await new Promise<boolean>((done) => {
    void navigator.locks.request('tensaku-studio', { ifAvailable: true }, (lock) => {
      done(!!lock);
      return lock ? new Promise(() => {}) : undefined;
    });
  });
  if (!alone) {
    view.stop('別のタブで開いています。', 'そちらのタブで続けるか、閉じてからこのページを読み込み直してください。');
    return false;
  }
  try {
    await navigator.serviceWorker.register(new URL('sw.js', BASE));
    await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {
      await Promise.race([
        new Promise((r) => navigator.serviceWorker.addEventListener('controllerchange', r, { once: true })),
        new Promise((r) => setTimeout(r, 3000)),
      ]);
      // 強制の再読み込みで開くと画像を渡せないので、普通に1回だけ開き直す
      if (!navigator.serviceWorker.controller && !sessionStorage.getItem('tensaku-reloaded')) {
        sessionStorage.setItem('tensaku-reloaded', '1');
        window.location.reload();
        return false;
      }
    }
    sessionStorage.removeItem('tensaku-reloaded');
    navigator.serviceWorker.addEventListener('message', (e) => {
      if (e.data?.type !== 'api') return;
      const { method, url, headers, body } = e.data;
      void ask(method, url, headers, body).then((r) => e.ports[0].postMessage(r));
    });
    navigator.serviceWorker.startMessages();
    void navigator.storage?.persist?.();

    let refused: 'full' | 'failed' | null = null;       // 保存を断られている間の理由
    let dead = false;
    setInterval(() => {
      if (dead || !waiting.size) quiet = 0;
      else if (++quiet >= QUIET) tell('stopped');
    }, 5000);

    // 組版の係は、画面の係が部品を受け取り終えてから、裏で用意する（同じ物を2回受け取らず、控えを使う）。先に頼まれた分は、用意ができてから渡す
    let hire = () => {};
    const hired = new Promise<void>((go) => { hire = go; });
    let builder: Promise<Worker> | null = null;
    const jobs = new Map<number, number>();
    const built = (id: number, zip: Uint8Array<ArrayBuffer> | null) => {
      if (!jobs.has(id)) return;
      clearTimeout(jobs.get(id));
      jobs.delete(id);
      ui.postMessage({ type: 'built', id, zip }, zip ? [zip.buffer] : []);
    };
    /** 組版の係を外す。次に頼まれた時に、新しく用意する */
    const fire = () => {
      void builder?.then((w) => w.terminate(), () => {});
      builder = null;
      [...jobs.keys()].forEach((id) => built(id, null));
    };
    const crew = () => (builder ??= hired.then(() => worker('build', (data) => {
      if (data.type === 'built') built(data.id, data.zip);
      else if (data.type === 'dead') fire();
    })));
    void hired.then(crew).catch(() => { builder = null; });
    ui = await worker('ui', (data) => {
      quiet = 0;
      if (!dead) tell(refused);
      if (data.type === 'progress') { view.step(data.step, data.share); if (data.step === 2) hire(); }
      else if (data.type === 'response') { waiting.get(data.id)?.(data); waiting.delete(data.id); if (data.detail) console.error(data.detail); }
      else if (data.type === 'sheet') sheet = data;
      else if (data.type === 'event') sources.get(data.project)?.forEach((s) => s.onmessage?.({ data: data.data }));
      else if (data.type === 'saved') tell(refused = null);
      else if (data.type === 'save-failed') { console.error(data.detail); tell(refused = data.full ? 'full' : 'failed'); }
      else if (data.type === 'dead') { dead = true; tell('stopped'); }
      else if (data.type === 'build') {
        jobs.set(data.id, window.setTimeout(fire, 180000));
        crew().then((w) => w.postMessage(data, [data.pdf.buffer]), fire);
      }
    });
    // 開いた直後は問い合わせが重なって返事が遅れる。生きていることを先に控え、切れたとみなさない
    await ask('GET', '/api/v1/health', [], null);
  } catch (e) {
    const why = String((e as Error)?.message ?? e);
    view.stop('開けませんでした。', /STORAGE/.test(why) ? 'このブラウザの保存場所を使えません。添削は消していません。ブラウザを開き直すか、空き容量を作ってください。' : '通信を確かめて、読み込み直してください。', why);
    return false;
  }

  const real = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : input, window.location.href);
    if (url.origin !== window.location.origin || !url.pathname.startsWith('/api/')) return real(input, init);
    const request = new Request(input, init);
    const body = ['GET', 'HEAD'].includes(request.method) ? null : await request.arrayBuffer();
    const reply = await ask(request.method, url.pathname + url.search, [...request.headers], body);
    if (init?.signal?.aborted) throw new DOMException('', 'AbortError');
    return new Response([204, 304].includes(reply.status) ? null : reply.body, { status: reply.status, headers: reply.headers });
  };
  (window as unknown as { EventSource: unknown }).EventSource = LocalEvents;

  // 保存（download）の要求は、ブラウザによって作業役を通らない。先に受け取ってから保存する
  const click = HTMLAnchorElement.prototype.click;
  const isFile = (a: HTMLAnchorElement | null | undefined) => !!a?.hasAttribute('download') && new URL(a.href).pathname.startsWith('/api/');
  const save = async (a: HTMLAnchorElement) => {
    const res = await window.fetch(a.href).catch(() => null);
    if (!res?.ok) {
      useStudio.getState().toast({ tone: 'stop', message: 'ファイルを保存できませんでした。', detail: 'もう一度書き出してください。' });
      return;
    }
    const out = document.createElement('a');
    out.href = URL.createObjectURL(await res.blob());
    out.download = a.download;
    click.call(out);
    setTimeout(() => URL.revokeObjectURL(out.href), 60000);
  };
  HTMLAnchorElement.prototype.click = function () { if (isFile(this)) void save(this); else click.call(this); };
  document.addEventListener('click', (e) => {
    const a = (e.target as Element | null)?.closest?.('a');
    if (a && isFile(a)) { e.preventDefault(); void save(a); }
  }, true);
  return true;
}
