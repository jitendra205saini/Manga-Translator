const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");

test("offline reader restores the offset and saves a new one across page boundaries", async () => {
  const html = fs.readFileSync("server/library.html", "utf8");
  const script = html.split("<script>")[1].split("</script>")[0];
  const nodes = {}, events = {}, writes = [];
  const strip = nodes.strip = {
    style: {},
    replaceChildren(...pages) {
      this.children = pages;
      this.lastElementChild = pages.at(-1);
    },
    getBoundingClientRect: () => ({top: 60 - ctx.scrollY})
  };
  const ctx = {
    history: {state: {book: "abc"}}, innerHeight: 700, scrollY: 0,
    document: {getElementById: id => nodes[id] ??= {}, querySelectorAll: () => []},
    setTimeout, clearTimeout,
    window: {
      addEventListener: (name, fn) => events[name] = fn,
      scrollTo: (_, y) => ctx.scrollY = y
    },
    Image: class {
      getBoundingClientRect() {
        const i = strip.children.indexOf(this);
        const top = 60 + i * 1000 - ctx.scrollY;
        return {top, bottom: top + this.height, height: this.height};
      }
    },
    fetch: async (url, opts) => {
      if (opts.body) writes.push(JSON.parse(opts.body));
      return {ok:true, json:async () => url.includes("/layout/")
        ? [[700,1000],[700,1000],[700,1000]]
        : [{id:"abc",count:3,position:2,fraction:0.35}]};
    }
  };
  await vm.runInNewContext(script, ctx);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ctx.scrollY, 1350);
  assert.equal(strip.children[2].loading, "lazy");
  ctx.scrollY = 2200;
  events.scroll();
  events.pagehide();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(writes.at(-1), {position:3, fraction:0.2});
  nodes.prev.onclick();
  assert.equal(ctx.scrollY, 1000);
});
