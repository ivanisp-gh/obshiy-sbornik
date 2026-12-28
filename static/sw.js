const cacheName='sbornik-static-1';
self.addEventListener('install',e=>e.waitUntil(self.skipWaiting()));
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('fetch',e=>{
 const u=new URL(e.request.url);
 if(u.origin!==location.origin||e.request.method!=='GET')return;
 if(u.pathname.startsWith('/static/'))e.respondWith((async()=>{
  const cache=await caches.open(cacheName);
  try{const r=await fetch(e.request);if(r.ok)await cache.put(e.request,r.clone());return r}
  catch{return await cache.match(e.request)||Response.error()}
 })());
 else if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>new Response('Нет связи со сборником. Запустите сервер и обновите страницу.',{headers:{'Content-Type':'text/plain;charset=utf-8'}})));
});
