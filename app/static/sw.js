// 批次 4 · L18 决策：保留 Service Worker，但刻意不做离线壳。
//
// 为什么不删：这里曾挂过 cache-first 的 SW，用户浏览器里可能还留着 `tg-gallery*`
// 缓存；本文件的 activate 就是负责把它们清掉，删掉注册反而让遗留缓存留在设备上。
// 为什么不做离线壳：图库图片受登录态保护，任何缓存策略都可能把 A 的图留给 B，
// 所以既不缓存页面也不缓存图片——不写 fetch 监听等价于「全部走网络」。
// 要做离线壳，前提是先给 /images 与 /api 定一套按用户隔离的可缓存策略。
//
// 原实现是 app/webapi.py 里的一个 base64 常量（改一个字都得先解码才能 review），
// 现在搬进本文件，和其它页脚本一样可直读、可 `node --check`。
self.addEventListener('install', (e) => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(
  caches.keys()
    .then((keys) => Promise.all(
      keys.filter((k) => k.startsWith('tg-gallery')).map((k) => caches.delete(k))))
    .then(() => self.clients.claim())
));
// 没有 fetch 监听 = 受保护图片、API 结果、控制台页面一律不缓存。
