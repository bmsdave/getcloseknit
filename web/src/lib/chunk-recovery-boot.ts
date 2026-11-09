/**
 * A page kept in the page cache (docs/edge-cache.md) can outlive one of its files: a chunk gone from the new build and
 * from the cache. It must recover by itself and never show an error, so this boot script (first in the root layout's
 * head, before the app's own code can fail) watches for one of the app's files failing to load and reloads once with
 * ck_fresh=1, which makes nginx replace the kept copy with a page of the current build. The guard stops a loop if that
 * fails too: at most one reload per URL in RECOVERY_WINDOW_MS, none if storage is blocked. The parameter leaves the
 * address bar at once. The CSP allows it: script-src has 'unsafe-inline' for Next's own bootstrap.
 *
 * React puts the app's stylesheets and async scripts ahead of this in the head, and an inline script waits for pending
 * stylesheets, so a file can fail before the listeners exist: the resource timings are read too, here and at load.
 */
export const RECOVERY_PARAM = "ck_fresh";
export const RECOVERY_WINDOW_MS = 300_000;

export const CHUNK_RECOVERY_BOOT = `(function(){var p=${JSON.stringify(RECOVERY_PARAM)};`
  + `try{var a=new URL(location.href);if(a.searchParams.has(p)){a.searchParams.delete(p);`
  + `history.replaceState(history.state,"",a.pathname+a.search+a.hash)}}catch(e){}`
  + `function own(u){return typeof u==="string"&&u.indexOf("/_next/static/")>=0}`
  + `function again(){try{var s=window.sessionStorage,k="ck-recovered:"+location.pathname+location.search,`
  + `t=Number(s.getItem(k))||0;if(Date.now()-t<${RECOVERY_WINDOW_MS})return;s.setItem(k,String(Date.now()));`
  + `var b=new URL(location.href);b.searchParams.set(p,"1");location.replace(b.href)}catch(e){}}`
  + `addEventListener("error",function(e){var t=e.target;if(t&&(t.tagName==="SCRIPT"&&own(t.src)`
  + `||t.tagName==="LINK"&&t.rel==="stylesheet"&&own(t.href)))again()},true);`
  + `addEventListener("unhandledrejection",function(e){var r=e.reason;`
  + `if(r&&(r.name==="ChunkLoadError"||/Loading (CSS )?chunk|Failed to load chunk/.test(String(r.message))))again()});`
  + `function seen(){try{performance.getEntriesByType("resource").forEach(function(r){`
  + `if(r.responseStatus>=400&&own(r.name)&&!/\\.map$/.test(r.name))again()})}catch(e){}}`
  + `seen();addEventListener("load",seen)})()`;
