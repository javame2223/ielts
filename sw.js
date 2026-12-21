const ROOT = new URL(self.registration.scope);
const PREFIX = 'ielts-pack:' + ROOT.pathname + ':';
const CACHE = PREFIX + '7b3a58643687e812';
const CORE = ['./', './manifest.webmanifest', './icon.svg', './icon-192.png', './icon-512.png', './apple-touch-icon.png'];
const DATA = new Set(["./data/reading.js", "./data/listening.js", "./data/grammar.js", "./data/writing.js", "./data/speaking.js", "./data/idioms.js", "./data/watch.js", "./data/live.js", "./data/words.js", "./data/search.js"]);
const absolute = path => new URL(path, ROOT).href;
const files = new Set([...CORE, ...DATA].map(absolute));
const entry = absolute('./');

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await cache.addAll(CORE.map(path => new Request(absolute(path), {cache: self.registration.active ? 'no-cache' : 'default'})));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(k => k !== CACHE && (k.startsWith(PREFIX) ||
      (ROOT.pathname === '/ielts/' && /^ielts-pack-[a-f0-9]{10}$/.test(k)))).map(k => caches.delete(k)));
    await self.clients.claim();
  })());
});

// The first page can load a lesson before its service worker takes control.
self.addEventListener('message', event => {
  const path = event.data && event.data.loadedLesson;
  if (!DATA.has(path)) return;
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    const url = absolute(path);
    if (!await cache.match(url)) await cache.add(new Request(url, {cache: 'force-cache'}));
  })().catch(() => {}));
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET' || req.headers.has('range')) return;
  const url = new URL(req.url);
  url.hash = '';
  if (url.origin !== ROOT.origin || !url.pathname.startsWith(ROOT.pathname)) return;
  const audio = url.pathname.startsWith(ROOT.pathname + 'audio/') && url.pathname.endsWith('.mp3');
  const key = url.href === absolute('index.html') ? entry : url.href;
  if (url.search || (!files.has(key) && !audio)) return;
  const cached = () => caches.match(key, {cacheName: CACHE}).catch(() => undefined);
  const result = (async () => {
    if (audio) {
      const hit = await cached();
      if (hit) return {response: hit};
    }
    try {
      const response = await fetch(req, {cache: audio ? 'default' : 'no-cache'});
      if (response.status === 200 && !response.redirected) {
        const copy = response.clone();
        const saved = caches.open(CACHE).then(cache => cache.put(key, copy)).catch(() => {});
        return {response, saved};
      }
      if (response.status >= 500) return {response: await cached() || response};
      return {response};
    } catch {
      return {response: await cached() || Response.error()};
    }
  })();
  event.waitUntil(result.then(out => out.saved));
  event.respondWith(result.then(out => out.response));
});
