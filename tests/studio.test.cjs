const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const html = fs.readFileSync("server/sfx-studio.html", "utf8");
const script = html.split("<script>")[1].split("</script>")[0];

test("the Firefox studio link and bundled studio agree", () => {
  const popup = fs.readFileSync("extension/popup.html", "utf8");
  const server = fs.readFileSync("server/server.py", "utf8");
  assert.ok(popup.includes('href="http://127.0.0.1:47391/studio/"'));
  assert.ok(server.includes('@app.get("/studio/")'));
  for (const [, name] of html.matchAll(/url\(fonts\/([^)]+)\)/g)) {
    assert.ok(server.includes('"' + name + '"'));
  }
  new vm.Script(script);
});

test("studio curves stay ordered even when the handles cross", () => {
  const ctx = {};
  vm.runInNewContext(script.slice(script.indexOf("function curve("), script.indexOf("function shape(")), ctx);
  for (const bend of [-150, 0, 150]) for (const wave of [-75, 0, 75])
    for (const taper of [-75, 0, 75]) for (let i = 0; i <= 100; i++) {
      const [top, bottom] = ctx.bounds(i / 100, {bend, wave, taper}, [[0, 3, 0, 0], [0, -3, 0, 0]]);
      assert.ok(bottom - top >= .15999);
    }
});
