const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

function reader(send, probe = () => ({cached:false})) {
  const timers = new Map(), badges = new Map(), shown = [];
  const timer = (fn, ms) => { timers.set(ms, fn); return ms; };
  const ctx = { location: {href: "https://example.org/chapter"},
    innerWidth: 900, window: {}, document: { images: [], querySelectorAll() { return this.images; }, addEventListener() {} }, addEventListener() {},
    console: { warn() {} }, queueMicrotask, setTimeout: timer, setInterval: timer,
    clearTimeout: id => timers.delete(id), clearInterval: id => timers.delete(id),
    chrome: { runtime: { onMessage: { addListener() {} },
      sendMessage: async msg => msg.type === "translate" ? (msg.probe ? probe(msg) : send(msg)) : msg.type.startsWith("library") ? send(msg) : null } },
    report(img, state) { if (state) badges.set(img, state); else badges.delete(img); }
  };
  const code = fs.readFileSync("extension/content.js", "utf8").replace(/\}\)\(\);\s*$/, `
    on = true; badge = report; canvasBase64 = () => "png"; stack = () => [];
    prefetchNext = () => {}; window.api = { addSpills, spills, originals, enqueue, stop, empty, saveChapter, library, doc:document };
  })();`);
  vm.runInNewContext(code, ctx);
  function image(n) {
    let src = "https://example.org/" + n;
    return { complete: true, naturalWidth: 500, naturalHeight: 600, dataset: {},
      isConnected: true, getBoundingClientRect: () => ({ width: 500, top: n * 600 }),
      get src() { return src; }, set src(v) { src = v; if (v.startsWith("data:")) shown.push(n); },
      getAttribute(k) { return this[k]; }, hasAttribute() { return false; },
      removeAttribute() {}, closest() { return null; } };
  }
  return { ...ctx.window.api, timers, badges, shown, image };
}
const tick = () => new Promise(resolve => setImmediate(resolve));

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

test("chapter longer than the worker pool drains and cached blanks need no work", async () => {
  let requests = 0;
  const r = reader(() => { requests++; return {image:"page"}; },
    msg => msg.url.endsWith("/5") ? {no_text:true} : {cached:false});
  for (let n=25; n>0; n--) r.enqueue(r.image(n));
  await tick();
  assert.deepEqual(r.shown, Array.from({length:25}, (_,i) => i+1).filter(i=>i!==5));
  assert.equal(requests, 24);
  assert.equal(r.badges.size, 0);
  assert.equal(r.empty.size, 1);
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
