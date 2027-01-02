const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

test("Firefox, server and Windows installer ship the same version", () => {
  const version = JSON.parse(fs.readFileSync("extension/manifest.json", "utf8")).version;
  assert.equal(fs.readFileSync("server/version.txt", "utf8").trim(), version);
  const installer = fs.readFileSync("installer/MangaTranslator.iss", "utf8");
  assert.equal(installer.match(/^#define AppVersion "([^"]+)"/m)?.[1], version);
});

function reader(send, probe = () => ({cached:false})) {
  const timers = new Map(), badges = new Map(), shown = [];
  const timer = (fn, ms) => { timers.set(ms, fn); return ms; };
  const ctx = { URL, location: {href: "https://example.org/chapter"}, innerHeight:800, scrollY:0,
    innerWidth: 900, window: {}, document: { images: [], querySelectorAll() { return this.images; }, addEventListener() {} }, addEventListener(name, fn) { ctx[name] = fn; },
    console: { warn() {}, log() {} }, queueMicrotask, setTimeout: timer, setInterval: timer,
    clearTimeout: id => timers.delete(id), clearInterval: id => timers.delete(id),
    chrome: { runtime: { onMessage: { addListener(fn) { ctx.message = fn; } },
      sendMessage: async msg => msg.type === "translate" ? (msg.probe ? probe(msg) : send(msg)) : msg.type.startsWith("library") || msg.type === "editPage" || msg.type === "serverReady" ? send(msg) : null } },
    report(img, state) { if (state) badges.set(img, state); else badges.delete(img); }
  };
  const code = fs.readFileSync("extension/content.js", "utf8").replace(/\}\)\(\);\s*$/, `
    on = true; window.statusUI = {badge, badges, fireImages, place, restore: () => {badge = window.statusUI.badge;}};
    badge = report; canvasBase64 = () => "png"; stack = (img,dir) => img.stack?.[dir] || [];
    window.scan = scan;
    window.boxAPI = {boxTarget, translateBox};
    window.runEdgeWhileBusy = () => { active++; try { checkEdges(); } finally { active--; } };
    const prefetch = prefetchNext;
    prefetchNext = () => { window.next = true; }; window.api = { prefetch, readingScroll, lookAhead, addSpills, spills, originals, enqueue, stop, empty, saveChapter, library, composing, needsEdges, doc:document };
  })();`);
  vm.runInNewContext(code, ctx);
  function image(n) {
    let src = "https://example.org/" + n;
    return { complete: true, naturalWidth: 500, naturalHeight: 600, dataset: {},
      isConnected: true, getBoundingClientRect: () => ({ width: 500, top: n * 600 - ctx.scrollY, bottom:(n+1)*600-ctx.scrollY }),
      get src() { return src; }, set src(v) { src = v; if (v.startsWith("data:")) shown.push(n); },
      getAttribute(k) { return this[k]; }, hasAttribute() { return false; },
      removeAttribute() {}, closest() { return null; } };
  }
  return { ...ctx.window.api, scan:ctx.window.scan, ctx, timers, badges, shown, image };
}
const tick = () => new Promise(resolve => setImmediate(resolve));

test("MangaFire status stays in its scrolling slot and cannot cover completed pages", () => {
  const r = reader(() => null), ui = r.ctx.window.statusUI;
  ui.restore();
  const img = r.image(1);
  const slot = {appendChild(el) { el.parentNode = this; }};
  img.parentNode = slot;
  ui.fireImages.add(img);
  r.doc.documentElement = {appendChild() {}};
  r.doc.createElement = () => ({style:{},classList:{toggle(){}},querySelector:()=>({}),
    remove() { this.parentNode = null; }});
  ui.badge(img, "work");
  const el = ui.badges.get(img);
  assert.equal(el.parentNode, slot);
  assert.equal(el.style.inset, "0");
  img.dataset.mtDone = "1";
  ui.place(img, el);
  assert.equal(el.parentNode, null);
  ui.badge(img, "work");
  assert.equal(ui.badges.size, 0);
});

test("a late neighbour triggers seam repair during chapter translation", async () => {
  const calls = [];
  const r = reader(msg => { calls.push(msg); return {image:"joined"}; });
  const a = r.image(1), b = r.image(2);
  a.stack = {1:[{img:b, src:b.src}]};
  r.originals.set(a, {url:a.src, missing:["next"], lazyAttrs:{}});
  r.ctx.window.runEdgeWhileBusy();
  r.ctx.window.runEdgeWhileBusy();
  await tick();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].next[0].src, b.src);
  assert.equal(a.src, "data:image/png;base64,joined");
});

test("MangaFire discovers unmounted pages without moving the reader and keeps translated layers", async () => {
  const calls = [];
  const r = reader(msg => { calls.push(msg.url); return {image:"translated"}; });
  const url = "https://mangafire.to/title/example/chapter/abc";
  r.ctx.location.href = url;
  const slot = n => ({
    dataset:{index:String(n)}, native:null,
    querySelector() { return this.native; },
    getBoundingClientRect: () => ({top:n*2400}),
    appendChild(img) { img.parentNode = this; this.layer = img; r.doc.images.push(img); }
  });
  const slots = Array.from({length:13}, (_,n) => slot(n));
  const remote = slots.map((_,n) => slot(n));
  const source = n => ({src:"https://example.org/page-" + n});
  slots[0].native = source(0);
  remote[0].native = source(0);
  const frame = {
    style:{}, setAttribute(){}, remove(){ this.removed = true; },
    contentDocument: {location:new URL(url),querySelectorAll:()=>remote},
    contentWindow: {scrollY:0, scrollTo({top}) {
      const n = top / 2400;
      remote[n].native = source(n);
    }}
  };
  r.doc.head = r.doc.body = {appendChild(){}};
  r.doc.querySelectorAll = s => s === "img" ? r.doc.images : slots;
  let index = 0;
  r.doc.createElement = tag => tag === "iframe" ? frame : tag === "style" ? {remove(){}} :
    Object.assign(r.image(index++), {remove(){ this.isConnected=false; }});
  r.scan();
  for (let i=0; i<16 && !frame.removed; i++) { r.timers.get(300)(); await tick(); }
  await tick();
  assert.equal(frame.removed, true);
  assert.deepEqual(calls, slots.map((_,n)=>source(n).src));
  assert.equal(r.ctx.scrollY, 0);
  slots[0].native = null;
  r.scan();
  slots[0].native = source(0);
  r.scan();
  await tick();
  assert.equal(slots[0].layer.src, "data:image/png;base64,translated");
  assert.equal(calls.length, slots.length);
  r.stop();
  assert.ok(slots.every(s => !s.layer.isConnected));
});

test("edit saves only changed dialogue and survives a recreated page", async () => {
  const calls = [], fields = [];
  const r = reader(msg => {
    calls.push(msg);
    if (msg.type === "translate") return {image:"before", revision:"r1"};
    if (!msg.changes) return {lines:[{source:"Wait",hi:"रुको"}, {source:"Now",hi:"अभी"}]};
    return {image:"after", revision:"r2", edited:true};
  });
  const nodes = {dialog:{showModal(){}, close(){this.onclose();}}, section:{append(){}},
    aside:{}, "#close":{}, "#save":{}};
  r.doc.documentElement = {append(){}};
  r.doc.createElement = tag => {
    const el = {append(){}, remove(){}, attachShadow(){return {querySelector:k => nodes[k]};}};
    if (tag === "textarea") fields.push(el);
    return el;
  };
  const page = r.image(1);
  r.enqueue(page);
  await tick();
  r.ctx.message({type:"edit",srcUrl:page.src}, null, () => {});
  await tick();
  assert.equal(fields[0].value, "रुको");
  fields[0].value = "रुकिए!";
  await nodes["#save"].onclick();
  assert.deepEqual({...calls[2].changes}, {"0":"रुकिए!"});
  assert.equal(calls[2].revision, "r1");
  assert.match(page.src, /after$/);
  page.isConnected = false;
  const replacement = r.image(1);
  r.enqueue(replacement);
  await tick();
  assert.match(replacement.src, /after$/);
  assert.equal(r.originals.get(replacement).revision, "r2");
  assert.equal(calls.length, 3);
});

test("relative lazy images use the final same-origin chapter URL", async () => {
  const r = reader(() => null);
  r.ctx.URL = URL;
  r.ctx.location.origin = "https://example.org";
  r.doc.querySelector = () => ({href:"https://example.org/next"});
  r.ctx.fetch = async () => ({ok:true, url:"https://example.org/books/b/", text:async()=>""});
  r.ctx.DOMParser = class {
    parseFromString() { return {querySelectorAll:()=>[
      {getAttribute:k=>k==="data-src" ? "01.jpg" : null}
    ]}; }
  };
  let message;
  r.ctx.chrome.runtime.sendMessage = async msg => { message = msg; };
  await r.prefetch();
  assert.equal(message.chapterUrl, "https://example.org/books/b/");
  assert.equal(message.urls[0], "https://example.org/books/b/01.jpg");
  assert.equal(message.source, r.ctx.location.href);
});

test("late neighbour repairs a clipped page once without clearing its translation", async () => {
  let release, count = 0;
  const r = reader(msg => {
    count++;
    assert.equal(msg.src, "https://example.org/1");
    assert.equal(msg.next[0].src, "https://example.org/2");
    return new Promise(resolve => { release = resolve; });
  }, () => ({image:"partial", missing_edges:["next"]}));
  r.ctx.URL = URL;
  const owner = r.image(1), target = r.image(2);
  r.enqueue(owner);
  await tick();
  r.scan();
  assert.equal(count, 0);
  owner.stack = {1:[{img:target, src:target.src, w:500, h:600}]};
  r.scan(); r.scan();
  assert.match(owner.src, /partial$/);
  assert.equal(count, 1);
  release({image:"whole", ctx:[0,1], spill:[{dir:"next", patch:"piece", rects:[]}]});
  await tick();
  r.scan();
  assert.equal(count, 1);
  assert.match(owner.src, /whole$/);
  assert.ok(r.spills.get(target).has(owner));
});

test("rate limited seam repair keeps the visible page and the retry budget", async () => {
  let calls = 0;
  const r = reader(() => { calls++; return {retry_after:60, busy:true}; },
                   () => ({image:"partial", missing_edges:["next"]}));
  const owner = r.image(1), target = r.image(2);
  r.enqueue(owner);
  await tick();
  owner.stack = {1:[{img:target, src:target.src, w:500, h:600}]};
  r.scan();
  await tick();
  r.scan();
  assert.equal(calls, 1);
  assert.equal(r.originals.get(owner).edgeAttempts, 0);
  assert.match(owner.src, /partial$/);
});

test("a delayed edge reply cannot overwrite a different chapter", async () => {
  let release;
  const r = reader(() => new Promise(resolve => { release = resolve; }),
                   () => ({image:"first", missing_edges:["next"]}));
  const owner = r.image(1), target = r.image(2);
  r.enqueue(owner);
  await tick();
  owner.stack = {1:[{img:target, src:target.src, w:500, h:600}]};
  r.scan();
  r.ctx.location.href += "-2";
  release({image:"stale"});
  await tick();
  assert.match(owner.src, /first$/);
});

test("cached patch waits for a lazy strip without a second translation", async () => {
  let requests = 0;
  const r = reader(() => {requests++;}, () => ({
    image:"whole", ctx:[0,1], spill:[{dir:"next", patch:"piece", rects:[]}]
  }));
  const owner = r.image(1), target = r.image(2);
  r.enqueue(owner);
  await tick();
  assert.ok(r.originals.get(owner).deferred);
  await assert.rejects(r.saveChapter(), /remaining pages/);
  owner.stack = {1:[{img:target, src:target.src, w:500, h:600}]};
  r.scan();
  assert.ok(r.spills.get(target).has(owner));
  assert.equal(requests, 0);
});

test("only a newly available clipped side invalidates a cached page", () => {
  const {needsEdges} = reader(() => null);
  const hit = {image:"partial", missing_edges:["next"]};
  assert.ok(!needsEdges(hit, [1], []));
  assert.ok(needsEdges(hit, [], [1]));
  assert.ok(!needsEdges({image:"complete"}, [1], [1]));
  assert.ok(needsEdges({no_text:true}, [1], []));
});

test("offline save waits for patches and refuses missing pages", async () => {
  const r = reader(msg => msg.type === "translate" ? {image:"base"} : null);
  r.doc.images = [r.image(1), r.image(2)];
  r.doc.images.forEach(r.enqueue);
  await tick();
  let release;
  const job = new Promise(resolve => { release = resolve; });
  r.composing.add(job);
  const save = r.saveChapter();
  r.doc.images.shift().isConnected = false;
  r.composing.delete(job);
  release();
  await assert.rejects(save, /previously processed/);
});

test("prefetch uses destination chapter and stops after tab navigation", async () => {
  const source = "https://reader.example/a", chapterUrl = "https://reader.example/b";
  let current = source, listener;
  const calls = [];
  const event = {addListener() {}};
  const chrome = {commands:{onCommand:event}, tabs:{onUpdated:event,onRemoved:event,
    get:async () => ({id:1,url:current})}, contextMenus:{onClicked:event},
    runtime:{onInstalled:event,onStartup:event,onMessage:{addListener(fn){listener=fn;}}}};
  const ctx = {chrome, URL, console, record(body){ calls.push(body); current = chapterUrl; }};
  vm.runInNewContext(fs.readFileSync("extension/background.js","utf8") + `
    isOn=async()=>true; getSettings=async()=>({});
    postServer=async body=>{ record(body); return {image:"cached"}; };
  `, ctx);
  function send(url) {
    listener({type:"prefetch", source, chapterUrl:url, urls:[source+"/1",source+"/2"]},
      {tab:{id:1,url:source}}, ()=>{});
  }
  send("https://other.example/c");
  await tick();
  assert.equal(calls.length,0);
  send(chapterUrl);
  await tick();
  assert.equal(calls.length,1);
  assert.equal(calls[0].page_url,chapterUrl);
  assert.equal(calls[0].cacheOnly,true);
});

test("next chapter preloading stops on the first provider cooldown", async () => {
  const source = "https://reader.example/a";
  let listener, calls = 0;
  const event = {addListener() {}};
  const chrome = {commands:{onCommand:event}, tabs:{onUpdated:event,onRemoved:event,
    get:async () => ({id:1,url:source})}, contextMenus:{onClicked:event},
    runtime:{onInstalled:event,onStartup:event,onMessage:{addListener(fn){listener=fn;}}}};
  vm.runInNewContext(fs.readFileSync("extension/background.js","utf8") + `
    isOn=async()=>true; handleTranslate=async()=>cooldown();
  `, {chrome, URL, console, cooldown(){calls++; return {retry_after:60};}});
  listener({type:"prefetch", source, chapterUrl:"https://reader.example/b",
            urls:[source+"/1",source+"/2"]}, {tab:{id:1,url:source}}, ()=>{});
  await tick();
  assert.equal(calls,1);
});

test("reverse replies display top to bottom and blank pages clear", async () => {
  const pending = new Map();
  const r = reader(msg => new Promise(resolve => pending.set(+msg.url.split("/").pop(), resolve)));
  const pages = [3, 2, 1].map(r.image);
  pages.forEach(r.enqueue);
  await tick();
  assert.deepEqual([...pending.keys()], [1, 2, 3]);
  pending.get(3)({ image: "third" });
  pending.get(2)({ bubbles: 0, no_text: true });
  await tick();
  assert.deepEqual(r.shown, []);
  pending.get(1)({ image: "first" });
  await tick();
  assert.deepEqual(r.shown, [1, 3]);
  assert.equal(r.badges.size, 0);
  assert.equal(r.empty.size, 1);
  pages[1].src = "https://example.org/4";
  r.enqueue(pages[1]);
  await tick();
  assert.ok(pending.has(4));
});

test("missing reply can recover from disk without refresh", async () => {
  let called = false;
  const r = reader(() => new Promise(() => {}), () => { if (called) return {image:"cached"}; called = true; });
  r.enqueue(r.image(1));
  await tick();
  await r.timers.get(8000)();
  await tick();
  assert.deepEqual(r.shown, [1]);
  assert.equal(r.badges.size, 0);
});

test("undefined and skipped responses retry instead of spinning forever", async () => {
  for (const first of [undefined, {provider:"skip", image:"original"}]) {
    let count = 0;
    const r = reader(() => ++count === 1 ? first : {image:"ok"});
    const img = r.image(1);
    r.enqueue(img);
    await tick();
    assert.equal(r.badges.get(img), "wait");
    r.timers.get(3000)();
    await tick();
    assert.deepEqual(r.shown, [1]);
    assert.equal(r.badges.size, 0);
  }
});

test("a transient failure on page one keeps page two in order", async () => {
  let first = true;
  const r = reader(msg => {
    if (msg.url.endsWith("/1") && first) { first = false; return undefined; }
    return { image: "ok" };
  });
  r.enqueue(r.image(2));
  r.enqueue(r.image(1));
  await tick();
  assert.deepEqual(r.shown, []);
  r.timers.get(3000)();
  await tick();
  assert.deepEqual(r.shown, [1, 2]);
});

test("reading speed widens the window without probing the whole chapter", async () => {
  let probes = 0;
  const r = reader(() => ({image:"page"}), () => { probes++; return {cached:false}; });
  r.doc.images = Array.from({length:25}, (_,i) => r.image(25-i));
  r.scan();
  await tick();
  assert.deepEqual(r.shown, [1,2,3,4]);
  assert.equal(probes, 4);
  r.ctx.message({type:"progress"}, null, p => {
    assert.equal(p.total, 25);
    assert.equal(p.deferred, 21);
  });
  assert.equal(r.lookAhead(800, .1), 1800);
  assert.equal(r.lookAhead(800, 5), 8000);
  r.ctx.scrollY = 800;
  r.readingScroll();
  r.timers.get(150)();
  await tick();
  assert.deepEqual(r.shown, Array.from({length:16}, (_,i) => i+1));
  r.ctx.scrollY = 0;
  r.readingScroll();
  r.timers.get(150)();
  await tick();
  assert.equal(probes, 16);
  assert.equal(r.ctx.window.next, undefined);
});

test("next chapter waits until the last translated page is near the viewport", async () => {
  const r = reader(() => ({image:"page"}));
  r.doc.images = [1,2,3].map(r.image);
  r.scan();
  await tick();
  assert.equal(r.ctx.window.next, undefined);
  r.ctx.scrollY = 1000;
  r.scan();
  assert.equal(r.ctx.window.next, true);
});

test("back navigation restores a remounted page while all eight workers wait", async () => {
  const releases = [];
  const r = reader(msg => msg.url.endsWith("/1") ? {image:"first"} :
    new Promise(resolve => releases.push(resolve)));
  const old = r.image(1);
  r.enqueue(old);
  await tick();
  old.isConnected = false;
  r.doc.images = Array.from({length:8}, (_, i) => r.image(i+2));
  r.ctx.message({type:"wholeChapter"}, null, () => {});
  await tick();
  assert.equal(releases.length, 8);
  const replacement = r.image(1);
  r.doc.images.unshift(replacement);
  r.ctx.pageshow({persisted:true});
  await tick();
  assert.equal(replacement.src, "data:image/png;base64,first");
  releases.forEach(resolve => resolve({image:"done"}));
  await tick();
});

test("124 pages probe only two ahead and reuse probes in reading order", async () => {
  let release, probes = 0, reads = 0;
  const r = reader(msg => msg.url.endsWith("/1") ? new Promise(resolve => release = resolve)
    : {image:"done"}, () => { probes++; return {cached:false}; });
  r.doc.images = Array.from({length:124}, (_,i) => r.image(124-i));
  for (const img of r.doc.images) {
    const rect = img.getBoundingClientRect;
    img.getBoundingClientRect = () => { reads++; return rect(); };
  }
  r.ctx.message({type:"wholeChapter"}, null, () => {});
  await tick();
  assert.equal(probes, 10);
  release({image:"first"});
  await tick();
  assert.equal(probes, 124);
  assert.deepEqual(r.shown, Array.from({length:124}, (_,i) => i+1));
  assert.ok(reads < 124*5, String(reads));
});

test("chapter longer than the worker pool drains and cached blanks need no work", async () => {
  let requests = 0;
  const r = reader(() => { requests++; return {image:"page"}; },
    msg => msg.url.endsWith("/5") ? {no_text:true} : {cached:false});
  r.doc.images = Array.from({length:25}, (_,i) => r.image(25-i));
  r.ctx.message({type:"wholeChapter"}, null, response => assert.ok(response.ok));
  await tick();
  assert.deepEqual(r.shown, Array.from({length:25}, (_,i) => i+1).filter(i=>i!==5));
  assert.equal(requests, 24);
  assert.equal(r.badges.size, 0);
  assert.equal(r.empty.size, 1);
});

test("a timed out first page releases later results before retry", async () => {
  const r = reader(msg => msg.url.endsWith("/1") ? new Promise(() => {}) : {image:"ok"});
  r.enqueue(r.image(1));
  await tick();
  const timeout = r.timers.get(75000);
  r.enqueue(r.image(2));
  await tick();
  assert.deepEqual(r.shown, []);
  timeout();
  await tick();
  assert.deepEqual(r.shown, [2]);
  assert.ok(r.timers.has(3000));
});

test("one health loop resumes only unfinished pages after server restart", async () => {
  let checks = 0, probes = 0, offline = false;
  const translated = [];
  const r = reader(msg => {
    if (msg.type === "serverReady") return {ready:++checks === 2};
    translated.push(msg.url);
    return {image:"new"};
  }, msg => {
    probes++;
    if (offline) return {serverDown:true, retry:true, error:"offline"};
    return msg.url.endsWith("/2") ? {image:"disk"} : {cached:false};
  });
  r.enqueue(r.image(1));
  await tick();
  offline = true;
  r.doc.images = Array.from({length:20}, (_, i) => r.image(21-i));
  r.ctx.message({type:"wholeChapter"}, null, () => {});
  await tick();
  const stalled = probes;
  r.timers.get(2000)();
  await tick();
  r.scan();
  await tick();
  assert.equal(probes, stalled);
  assert.deepEqual(r.shown, [1]);
  offline = false;
  r.timers.get(4000)();
  await tick();
  assert.equal(checks, 2);
  assert.equal(translated.length, 20);
  assert.deepEqual(r.shown, Array.from({length:21}, (_, i) => i+1));
  assert.equal(r.badges.size, 0);
});

test("offline probes skip downloads and online cancels the old retry", async () => {
  let offline = true, calls = 0;
  const r = reader(() => { calls++; return {image:"ok"}; },
    () => offline ? {retry:true,error:"offline"} : {cached:false});
  const img = r.image(1);
  r.enqueue(img);
  await tick();
  r.timers.get(3000)();
  await tick();
  assert.equal(calls, 0);
  const stale = r.timers.get(10000);
  offline = false;
  r.ctx.online();
  stale();
  await tick();
  assert.equal(calls, 1);
  assert.deepEqual(r.shown, [1]);
  assert.equal(r.badges.size, 0);
});

test("timeout releases a spinner and an old reply cannot replace the retry", async () => {
  let complete;
  const r = reader(() => complete ? {image:"retry"} : new Promise(resolve => { complete = resolve; }));
  const img = r.image(1);
  r.enqueue(img);
  await tick();
  r.timers.get(75000)();
  await tick();
  assert.equal(r.badges.get(img), "wait");
  r.timers.get(3000)();
  await tick();
  complete({image:"stale"});
  await tick();
  assert.ok(img.src.endsWith("retry"));
  assert.equal(r.badges.size, 0);
});

test("library exports the final images and original blank page in reading order", async () => {
  const saved = [];
  const r = reader(msg => {
    if (msg.type === "libraryPage") { saved.push(msg.image); return {key:String(saved.length)}; }
    if (msg.type === "libraryBook") {
      assert.deepEqual([...msg.pages], ["1","2","3"]);
      return {count:3};
    }
    return msg.url.endsWith("/2") ? {no_text:true} : {image:msg.url.slice(-1)};
  });
  r.doc.images = [3,1,2].map(r.image);
  r.doc.images.forEach(r.enqueue);
  await assert.rejects(r.saveChapter(), /remaining/);
  await tick();
  await r.saveChapter();
  assert.deepEqual(saved, ["1","png","3"]);
  assert.match(r.library.message, /Saved 3/);
});

test("failed page uploads cannot publish an incomplete chapter", async () => {
  let published = false;
  const r = reader(msg => {
    if (msg.type === "libraryBook") published = true;
    return msg.type === "libraryPage" ? {error:"No space"} : {image:"page"};
  });
  r.doc.images = [r.image(1)];
  r.doc.images.forEach(r.enqueue);
  await tick();
  await assert.rejects(r.saveChapter(), /No space/);
  assert.equal(published, false);
});

test("redo without spill restores the neighbour and invalidates pending draws", () => {
  const r = reader(() => null), owner = r.image(1), target = r.image(2);
  const o = {url: target.src, base: "data:base", hindi: "data:old", tok: 1};
  r.originals.set(target, o);
  r.spills.set(target, new Map([[owner, []]]));
  r.addSpills({}, owner, [], []);
  assert.equal(target.src, o.base);
  assert.equal(o.tok, 2);
  assert.equal(r.spills.size, 0);
});

test("clearing a chapter sends only its pages and translates them again", async () => {
  const calls = [];
  const r = reader(msg => { calls.push(msg); return {image:"again"}; });
  const a = r.image(0), b = r.image(1);
  const url = a.src, blank = b.src;
  r.originals.set(a, {url, src:url, lazyAttrs:{}, hindi:"data:old"});
  a.dataset.mtDone = "1";
  r.empty.set(b, blank);
  const sent = [];
  r.ctx.chrome.runtime.sendMessage = async msg => { sent.push(msg); return {pages:2}; };
  r.ctx.IntersectionObserver = r.ctx.MutationObserver = class { observe() {} disconnect() {} };
  const reply = await new Promise(resolve => assert.equal(r.ctx.message({type:"forgetChapter"}, null, resolve), true));
  assert.equal(reply.pages, 2);
  assert.deepEqual([...sent[0].urls].sort(), [url, blank].sort());
  assert.equal(r.originals.size, 0);
  assert.equal(a.dataset.mtDone, undefined);
});

test("a failed clear leaves the translated chapter on screen", async () => {
  const r = reader(() => null), a = r.image(0);
  r.originals.set(a, {url:a.src, src:a.src, lazyAttrs:{}, hindi:"data:old"});
  r.ctx.chrome.runtime.sendMessage = async () => ({error:"offline"});
  const reply = await new Promise(resolve => r.ctx.message({type:"forgetChapter"}, null, resolve));
  assert.equal(reply.error, "offline");
  assert.equal(r.originals.size, 1);
});

test("redo visible pages skips pages outside the screen", async () => {
  const calls = [];
  const r = reader(msg => { calls.push(msg); return {image:"new"}; });
  const near = r.image(0), far = r.image(5);
  for (const img of [near, far]) r.originals.set(img, {url:img.src, src:img.src, lazyAttrs:{}});
  let reply;
  r.ctx.message({type:"redoVisible"}, null, v => { reply = v; });
  assert.equal(reply.count, 1);
  assert.equal(r.originals.has(near), false);
  assert.equal(r.originals.has(far), true);
  r.timers.get(50)();
  await tick();
  assert.equal(calls[0].fresh, true);
});

test("a drawn box uses the page under most of it and its own pixels", async () => {
  const r = reader(() => null), a = r.image(0), b = r.image(1);
  for (const img of [a, b]) {
    img.naturalWidth = 1000; img.naturalHeight = 1200;
    const top = img === a ? 0 : 600;
    img.getBoundingClientRect = () => ({left:100, right:600, top, bottom:top+600, width:500, height:600});
    r.originals.set(img, {url:img.src, src:img.src, lazyAttrs:{}, revision:"r1"});
  }
  const api = r.ctx.window.boxAPI;
  const hit = api.boxTarget({left:150, right:250, top:590, bottom:700});
  assert.equal(hit.img, b);
  assert.deepEqual([...hit.box], [100, 0, 300, 200]);
  assert.equal(api.boxTarget({left:0, right:50, top:0, bottom:50}), null);
});

test("a box on a page without text shows the saved page through the queue", async () => {
  const sent = [];
  const r = reader(() => null, () => ({image:"saved"})), img = r.image(0), url = img.src;
  r.empty.set(img, url);
  const send = r.ctx.chrome.runtime.sendMessage;
  r.ctx.chrome.runtime.sendMessage = async msg => {
    if (msg.type !== "translateBox") return send(msg);
    sent.push(msg); return {image:"saved", hi:"रुको", revision:"r2"};
  };
  const result = await r.ctx.window.boxAPI.translateBox({img, box:[1, 2, 30, 40]});
  assert.equal(result.hi, "रुको");
  assert.equal(sent[0].image, "png");
  assert.equal(sent[0].url, url);
  for (let i = 0; i < 6; i++) await tick();
  assert.equal(r.empty.size, 0);
  assert.equal(img.src, "data:image/png;base64,saved");
});

test("a failed box leaves the page unchanged", async () => {
  const r = reader(() => null), img = r.image(0), old = img.src;
  r.originals.set(img, {url:old, src:old, lazyAttrs:{}, revision:"r1", hindi:"data:old"});
  r.ctx.chrome.runtime.sendMessage = async () => ({error:"unreadable"});
  await assert.rejects(r.ctx.window.boxAPI.translateBox({img, box:[1, 2, 30, 40]}), /unreadable/);
  assert.equal(img.src, old);
  assert.equal(r.originals.size, 1);
});
