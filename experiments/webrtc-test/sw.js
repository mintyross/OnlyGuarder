self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",e=>e.waitUntil(self.clients.claim()));
self.addEventListener("fetch",e=>{
  if(!new URL(e.request.url).pathname.startsWith("/rtc/"))return;
  e.respondWith((async()=>{
    const m=/bytes=(\d+)-(\d*)/.exec(e.request.headers.get("range")||"bytes=0-");
    const page=(await self.clients.matchAll())[0],c=new MessageChannel();
    const a=await new Promise(r=>{c.port1.onmessage=x=>r(x.data);page.postMessage({from:+m[1],to:m[2]?+m[2]:undefined},[c.port2])});
    return new Response(a.body,{status:206,headers:{"Content-Type":"video/mp4","Accept-Ranges":"bytes","Content-Length":a.body.length,"Content-Range":`bytes ${a.from}-${a.to}/${a.size}`}});
  })());
});
