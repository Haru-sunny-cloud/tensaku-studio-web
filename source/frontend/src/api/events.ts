import type { StudioEvent } from '../types/contract';
import { API_BASE, urls } from './client';

/* ---- サーバーが生きているかの見張り ---- */
const PING_EVERY = 2000;
const PING_TIMEOUT = 1500;
let up = true;
let probing: Promise<boolean> | null = null;
const listeners = new Set<(up: boolean) => void>();
let waiters: (() => void)[] = [];

async function ping(): Promise<boolean> {
  const abort = new AbortController();
  const timer = window.setTimeout(() => abort.abort(), PING_TIMEOUT);
  try {
    const res = await fetch(`${API_BASE}/health`, { signal: abort.signal, cache: 'no-store' });
    return res.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

/** いますぐ確かめる。確かめている最中なら、その結果を一緒に待つ */
export function probeServer(): Promise<boolean> {
  probing ??= ping().then((ok) => {
    probing = null;
    if (ok !== up) {
      up = ok;
      listeners.forEach((l) => l(ok));
      if (ok) waiters.splice(0).forEach((resolve) => resolve());
    }
    return ok;
  });
  return probing;
}

/** サーバーが戻るまで待つ（つながっていればすぐ返る） */
export function whenServerUp(): Promise<void> {
  return up ? Promise.resolve() : new Promise((resolve) => waiters.push(resolve));
}

/** 2秒ごとに確かめ、切れた・戻ったを知らせる */
export function watchServer(onChange: (up: boolean) => void): () => void {
  listeners.add(onChange);
  const check = () => void probeServer();
  const timer = window.setInterval(check, PING_EVERY);
  document.addEventListener('visibilitychange', check);
  check();
  return () => {
    listeners.delete(onChange);
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', check);
  };
}

/** SSE は通知だけ。つなぎ直したら onReconnect で取り直す。 */
export function subscribeEvents(
  pid: string,
  onEvent: (event: StudioEvent) => void,
  onReconnect: () => void,
): () => void {
  if (typeof EventSource === 'undefined') return () => {};
  const source = new EventSource(urls.events(pid));
  let broken = false;
  source.onopen = () => {
    if (broken) {
      broken = false;
      onReconnect();
    }
  };
  source.onerror = () => {
    broken = true;
    void probeServer();
  };
  source.onmessage = (message) => {
    try {
      onEvent(JSON.parse(message.data) as StudioEvent);
    } catch {
      /* 壊れた通知は読み飛ばす */
    }
  };
  return () => source.close();
}
