/* 画像やダウンロードなど、画面が直接読む /api/ の物を、ページの中の作業役から受け取って返す。答案は外へ送らない。 */
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith('/api/')) return;
  e.respondWith((async () => {
    const page = (e.clientId && await self.clients.get(e.clientId)) || (await self.clients.matchAll({ type: 'window' }))[0];
    if (!page) return new Response('', { status: 503 });
    const { port1, port2 } = new MessageChannel();
    const answer = new Promise((done) => { port1.onmessage = (m) => done(m.data); });
    const body = ['GET', 'HEAD'].includes(e.request.method) ? null : await e.request.arrayBuffer();
    page.postMessage({ type: 'api', method: e.request.method, url: url.pathname + url.search, headers: [...e.request.headers], body }, [port2]);
    const { status, headers, body: bytes } = await answer;
    return new Response([204, 304].includes(status) ? null : bytes, { status, headers });
  })());
});
