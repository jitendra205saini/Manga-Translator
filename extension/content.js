(() => {
  if (window.__mangaTrLoaded) return;
  window.__mangaTrLoaded = true;

  const MIN_W = 400;
  const MIN_H = 300;
  const AHEAD = 8000; // upper bound for fast forward scrolling
  const deferredPages = new Set();
  let wholeChapter = "", speed = 0, lastScroll = 0, lastY = 0, scrollTimer = null;
  const chapterURL = () => location.href.split("#")[0];

  // MangaFire unmounts images outside its reading window. The numbered
  // containers survive, so give each one a persistent translation target.
  const fireSlot = ".reader-strip .reader-page[data-index]";
  const fireImages = new Set();
  let fire = null;
  function fireChapter() {
    const url = new URL(location.href);
    return /^(www\.)?mangafire\.to$/.test(url.hostname) &&
      /^\/title\/[^/]+\/chapter\/[^/]+\/?$/.test(url.pathname) ? url.origin + url.pathname : "";
  }
  function stopDiscovery() {
    if (!fire) return;
    clearInterval(fire.timer);
    fire.frame?.remove();
    fire.frame = null;
  }
  function clearFire() {
    stopDiscovery();
    for (const img of fireImages) {
      originals.delete(img);
      spills.delete(img);
      img.remove();
    }
    fireImages.clear();
    fire?.style.remove();
    fire = null;
  }
  function collectFire(doc, state) {
    for (const slot of doc.querySelectorAll(fireSlot)) {
      const index = slot.dataset.index;
      const src = slot.querySelector("img.reader-page__image")?.src;
      if (src && /^https:\/\//.test(src) && !state.urls.has(index)) state.urls.set(index, src);
    }
  }
  function syncFire(state, final = false) {
    const slots = [...document.querySelectorAll(fireSlot)];
    if (!slots.length) return;
    collectFire(document, state);
    state.pending = 0;
    for (const slot of slots) {
      const src = state.urls.get(slot.dataset.index);
      if (!src) { state.pending++; continue; }
      // Wait for earlier URLs before starting the next run of pages.
      if (state.pending && !final) { state.pending++; continue; }
      let img = state.targets.get(slot);
      if (!img) {
        img = document.createElement("img");
        img.className = "mt-fire-page";
        img.alt = "Page " + (Number(slot.dataset.index) + 1);
        img.loading = "lazy";
        img.src = src;
        state.targets.set(slot, img);
        fireImages.add(img);
      }
      if (img.parentNode !== slot) slot.appendChild(img);
      enqueue(img);
    }
    if (!state.pending) stopDiscovery();
  }
  function scanFire() {
    const key = fireChapter();
    if (fire && fire.key !== key) clearFire();
    if (!key || !document.querySelectorAll(fireSlot).length) return;
    wholeChapter = chapterURL();
    if (!fire) {
      const style = document.createElement("style");
      style.textContent = '.reader-strip .reader-page[data-index]{position:relative}' +
        '.reader-page img.mt-fire-page{position:absolute;inset:0;width:100%;height:100%;visibility:hidden;pointer-events:none}' +
        '.reader-page img.mt-fire-page[data-mt-done]{visibility:visible;pointer-events:auto;z-index:2}' +
        '.reader-page:has(> img.mt-fire-page[data-mt-done]) > :is(.reader-page__image,.reader-page__number,.reader-page__error){visibility:hidden}';
      document.head.appendChild(style);
      fire = {key, style, urls:new Map(), targets:new WeakMap(), attempts:0};
    }
    const state = fire;
    syncFire(state, state.finished);
    if (!state.pending || state.frame || state.finished) return;
    // Walk the same public chapter in an isolated viewport. Never scroll
    // the reader's own window or request a different chapter.
    const frame = state.frame = document.createElement("iframe");
    frame.style.cssText = "position:fixed;left:-2000px;top:0;width:1024px;height:800px;opacity:0;pointer-events:none";
    frame.setAttribute("aria-hidden", "true");
    frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
    frame.tabIndex = -1;
    frame.src = location.href;
    document.body.appendChild(frame);
    let last = "", stalled = 0;
    const skipped = new Set();
    state.timer = setInterval(() => {
      if (!on || fire !== state || key !== fireChapter()) { clearInterval(state.timer); frame.remove(); return; }
      const doc = frame.contentDocument;
      const slots = doc && doc.location.origin + doc.location.pathname === key
        ? [...doc.querySelectorAll(fireSlot)] : [];
      if (slots.length) {
        collectFire(doc, state);
        syncFire(state);
        if (!state.frame) return;
        const next = slots.find(s => !state.urls.has(s.dataset.index) && !skipped.has(s.dataset.index));
        if (next) {
          const index = next.dataset.index;
          if (index !== last) {
            last = index;
            stalled = 0;
            const rect = next.getBoundingClientRect();
            frame.contentWindow.scrollTo({top:rect.top + frame.contentWindow.scrollY +
              Math.max(0, ((rect.height || 0) - frame.contentWindow.innerHeight) / 2 || 0), behavior:"instant"});
          } else if (++stalled >= 10) skipped.add(index);
          return;
        }
      } else if (++state.attempts < 50) return;
      state.finished = true;
      stopDiscovery();
      syncFire(state, true);
    }, 300);
  }

  function lookAhead(height, velocity) {
    // About four seconds of motion, with at least two screens ready.
    return Math.min(AHEAD, Math.max(1800, height * 2, velocity * 4000));
  }

  function readingScroll() {
    if (!on || scrollTimer !== null) return;
    scrollTimer = setTimeout(() => {
      scrollTimer = null;
      if (!on) return;
      const now = Date.now(), elapsed = Math.max(1, now - lastScroll);
      const forward = Math.max(0, scrollY - lastY);
      speed = forward ? Math.min(2, forward / Math.min(elapsed, 350)) : 0;
      lastScroll = now;
      lastY = scrollY;
      const bottom = innerHeight + lookAhead(innerHeight, speed);
      for (const img of deferredPages) {
        if (img.isConnected) {
          if (img.getBoundingClientRect().top <= bottom) enqueue(img);
        }
        else deferredPages.delete(img);
      }
      maybePrefetch();
    }, 150);
  }
  addEventListener("scroll", readingScroll, {passive:true});
  addEventListener("pageshow", event => {
    if (!on || !event.persisted) return;
    warming.clear();
    lastY = scrollY;
    speed = 0;
    scan();
    schedulePump();
  });
  let on = false;
  let seen = new WeakSet();   // har image sirf ek baar
  const originals = new Map(); // OFF par wapas lagane ke liye
  // Readers can destroy and recreate pages while scrolling. Keep recent
  // results (including temporary fallback translations) until OFF.
  const recent = new Map();
  const processed = new Set();
  let processedUrl = "";
  function trackPage(src) {
    if (processedUrl !== location.href) {
      processed.clear();
      processedUrl = location.href;
    }
    processed.add(src);
  }
  function remember(url, hindi, revision) {
    if (!/^https?:/.test(url)) return;
    recent.delete(url);
    recent.set(url, {hindi, revision});
    if (recent.size > 40) recent.delete(recent.keys().next().value);
  }
  let showOriginal = false;    // Alt+O: original / Hindi ke beech badlo

  function toggleOriginal() {
    showOriginal = !showOriginal;
    for (const [img, o] of originals) {
      if (o.hindi) img.src = showOriginal ? o.src : o.hindi;
    }
    return showOriginal;
  }
  const queue = [];
  let io = null;
  let mo = null;

  // lazy-load wali sites: asli URL data-src jaise attribute mein hota hai, image abhi load nahi hui
  const LAZY = ["data-src", "data-lazy-src", "data-original", "data-url"];
  function lazySrc(img) {
    for (const a of LAZY) {
      const v = (img.getAttribute(a) || "").trim();
      if (v && !/^(data:|blob:|#)/i.test(v)) {
        try {
          const url = new URL(v, location.href);
          if (/^https?:$/.test(url.protocol)) return url.href;
        } catch {}
      }
    }
    // browser ka apna lazy-load: tab chhod do to image kabhi load nahi hoti, URL seedha bhejo
    if ((img.loading === "lazy" || !img.complete) && /^https?:/.test(img.src)) return img.src;
    return null;
  }
  // ---------- webtoon: site ne lambi image tukdon mein kaati, bubble do tukdon mein bat jaata hai ----------
  // upar/neeche chipke hue (same chaudai) tukde dhoondho, unhe saath bhejo
  function adjacent(cur, dir) {
    const r = cur.getBoundingClientRect();
    if (r.height < 5) return null;
    let best = null, bg = 1e9;
    for (const i of document.images) {
      if (fireImages.has(cur) && !fireImages.has(i)) continue;
      if (i === cur) continue;
      const q = i.getBoundingClientRect();
      if (q.height < 5 || Math.abs(q.width - r.width) > 0.15 * r.width) continue;
      if (Math.min(q.right, r.right) - Math.max(q.left, r.left) < 0.5 * r.width) continue;
      const gap = dir > 0 ? q.top - r.bottom : r.top - q.bottom;
      if (gap > -5 && gap < 40 && gap < bg) { bg = gap; best = i; }
    }
    return best;
  }
  function origSrc(nb) {
    const o = originals.get(nb);
    const s = o ? o.url || o.src : nb.currentSrc || nb.src;
    try { return new URL(s, location.href).href; } catch (e) { return null; }
  }
  function stack(img, dir) {
    const out = [];
    let cur = img, tot = 0;
    for (let k = 0; k < 4; k++) {
      const nb = adjacent(cur, dir);
      if (!nb || !nb.complete || !nb.naturalWidth) break;
      const src = origSrc(nb);
      if (!src || !/^https?:/.test(src)) break;
      out.push({ img: nb, src, w: nb.naturalWidth, h: nb.naturalHeight });
      tot += nb.naturalHeight * img.naturalWidth / nb.naturalWidth;
      if (tot >= 500) break;
      cur = nb;
    }
    return out;
  }
  const inStack = (img) => !!(adjacent(img, 1) || adjacent(img, -1));

  // padosi ka kata bubble is page par: target img -> Map(source img -> [{url, rects, y0, s}])
  const spills = new Map();
  function addSpills(res, own, prev, next) {
    const W = own.naturalWidth;
    const touched = new Set();
    // A redo can move the spill to another strip or remove it entirely.
    for (const [target, sources] of spills) {
      if (sources.delete(own)) touched.add(target);
      if (!sources.size) spills.delete(target);
    }
    for (const sp of (res.ctx && res.spill) || []) {
      const isPrev = sp.dir === "prev";
      const url = "data:image/png;base64," + sp.patch;
      const list = (isPrev ? prev : next).slice(0, res.ctx[isPrev ? 0 : 1]);
      const hs = list.map((n) => Math.max(1, Math.round(n.h * W / n.w)));
      let acc = 0;
      list.forEach((n, k) => {
        if (!spills.has(n.img)) spills.set(n.img, new Map());
        const m = spills.get(n.img);
        // ek source ka ek hi (taaza) patch: redo par purana hata do
        const arr = (touched.has(n.img) ? m.get(own) : null) || [];
        // next: patch upar se, paas wala tukda sabse upar. prev: y0 compose mein patch ki oonchai se
        arr.push({ url, rects: sp.rects, s: n.w / W, y0: isPrev ? null : acc, stackHs: hs, idx: k });
        m.set(own, arr);
        touched.add(n.img);
        acc += hs[k];
      });
    }
    for (const t of touched) {
      if (spills.has(t)) {
        // An earlier standalone no-text result has no drawable base yet.
        if (empty.has(t)) {
          empty.delete(t);
          seen.delete(t);
          enqueue(t);
        }
        compose(t);
        continue;
      }
      const o = originals.get(t);
      if (!o?.base) continue;
      o.tok = (o.tok || 0) + 1;
      o.patchFailed = false;
      o.hindi = o.base;
      if (!o.recheck) remember(o.url, o.base, o.revision);
      for (const a in o.lazyAttrs || {}) t.setAttribute(a, o.base);
      if (!showOriginal) t.src = o.base;
    }
  }
  const loadImg = (u) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = u; });
  const composing = new Set();
  let edgeJob = null;

  function recordEdges(o, res, prev, next) {
    if (res?.revision) o.revision = res.revision;
    o.missing = res?.missing_edges || [];
    o.recheck = !!(o.missing.length || res?.spill?.length);
    o.deferred = res?.spill?.some(sp => {
      const side = sp.dir === "prev" ? 0 : 1;
      return (side ? next : prev).length < res.ctx?.[side];
    }) ? {spill: res.spill, ctx: res.ctx} : null;
  }

  // A lazy neighbour can arrive after the owner is already marked mtDone.
  // Keep the visible translation until a better stitched result is ready.
  function checkEdges() {
    if (!on || edgeJob || document.hidden) return;
    for (const [img, o] of originals) {
      if (!img.isConnected || !img.complete || (!o.deferred && !o.missing?.length)) continue;
      const prev = stack(img, -1), next = stack(img, 1);
      if (o.deferred) {
        const pending = o.deferred;
        recordEdges(o, {...pending, missing_edges:o.missing}, prev, next);
        if (!o.deferred) addSpills(pending, img, prev, next);
      }
      if (o.deferred || !needsEdges({missing_edges:o.missing}, prev, next) || !/^https?:/.test(o.url) ||
          limitUntil > Date.now() || o.edgeAfter > Date.now() || o.edgeAttempts >= 3) continue;
      const id = generation, chapter = location.href;
      o.edgeAttempts = (o.edgeAttempts || 0) + 1;
      o.edgeAfter = Date.now() + 10000 * o.edgeAttempts;
      const refs = list => list.map(n => ({src:n.src}));
      const msg = {type:"translate", url:o.url, src:o.url, checked:true,
                   prev:refs(prev), next:refs(next)};
      const job = requestPage(msg, img, id).then(res => {
        if (generation !== id || location.href !== chapter || originals.get(img) !== o || !img.isConnected) return;
        if (res?.retry_after > 0) {
          o.edgeAttempts--;
          o.edgeAfter = Date.now() + res.retry_after * 1000;
          limitUntil = Math.max(limitUntil, o.edgeAfter);
          limitBusy = !!res.busy;
          return;
        }
        if (!res?.image || res.error || res.provider === "skip" || needsEdges(res, prev, next)) return;
        if (img.src !== o.hindi && img.src !== o.originalUrl && img.src !== o.url) return;
        if ([...prev, ...next].some(n => !n.img.isConnected || origSrc(n.img) !== n.src)) return;
        o.tok = (o.tok || 0) + 1;
        o.hindi = o.base = "data:image/png;base64," + res.image;
        recordEdges(o, res, prev, next);
        o.edgeAttempts = 0;
        if (!o.recheck) remember(o.url, o.base, o.revision);
        for (const a in o.lazyAttrs) img.setAttribute(a, o.base);
        if (!showOriginal) img.src = o.base;
        addSpills(res, img, prev, next);
        compose(img);
      }).catch(e => console.warn("[manga-tr] edge retry", e)).finally(() => {
        if (edgeJob === job) {
          edgeJob = null;
          setTimeout(checkEdges, 250);
        }
      });
      edgeJob = job;
      return;
    }
  }
  function compose(t) {
    if (!spills.has(t) || !originals.has(t)) return;
    const job = drawSpills(t);
    composing.add(job);
    job.finally(() => composing.delete(job));
    return job;
  }
  async function drawSpills(t) {
    const o = originals.get(t), m = spills.get(t);
    if (!o || !o.base || !m || !m.size) return;
    const tok = (o.tok = (o.tok || 0) + 1);
    try {
      const base = await loadImg(o.base);
      const c = document.createElement("canvas");
      c.width = base.naturalWidth;
      c.height = base.naturalHeight;
      const ctx = c.getContext("2d");
      ctx.drawImage(base, 0, 0);
      for (const arr of m.values()) for (const sp of arr) {
        const p = await loadImg(sp.url);
        let y0 = sp.y0;
        if (y0 == null) {
          // prev: patch ke neeche se ginti; paas wala tukda (idx 0) sabse neeche
          let acc = p.naturalHeight;
          for (let k = 0; k <= sp.idx; k++) acc -= sp.stackHs[k];
          y0 = acc;
        }
        const th = c.height / sp.s;  // target ki oonchai patch ke scale mein
        for (const [x0, ry0, x1, ry1] of sp.rects) {
          const a = Math.max(ry0, y0), b = Math.min(ry1, y0 + th);
          if (b <= a) continue;
          ctx.drawImage(p, x0, a, x1 - x0, b - a, x0 * sp.s, (a - y0) * sp.s, (x1 - x0) * sp.s, (b - a) * sp.s);
        }
      }
      if (tok !== o.tok || originals.get(t) !== o) return;
      o.hindi = c.toDataURL("image/png");
      if (!o.recheck) remember(o.url, o.hindi, o.revision);
      for (const a in o.lazyAttrs || {}) t.setAttribute(a, o.hindi);
      if (!showOriginal) t.src = o.hindi;
      o.patchFailed = false;
    } catch (e) {
      if (tok === o.tok) o.patchFailed = true;
      console.warn("[manga-tr] spill compose fail", e);
    }
  }

  const loaded = (img) => img.complete && img.naturalWidth >= MIN_W &&
    (img.naturalHeight >= MIN_H || (img.naturalHeight >= 40 && inStack(img)));

  function isCandidate(img) {
    if (img.dataset.mtDone || seen.has(img)) return false;
    // screen par chhoti dikhne wali (thumbnails, ads) skip
    if (img.getBoundingClientRect().width < Math.min(350, innerWidth * 0.8)) return false;
    return loaded(img) || !!lazySrc(img);
  }

  function reconcile(img) {
    const o = originals.get(img);
    if (!o || !on) return;
    const src = img.src;
    const lazy = lazySrc(img);
    const changed = (url) => /^(https?:|blob:)/.test(url) &&
      url !== o.url && url !== o.originalUrl;
    if (changed(src) || changed(lazy)) {
      // Same element now represents a different page.
      originals.delete(img);
      spills.delete(img);
      seen.delete(img);
      tries.delete(img);
      delete img.dataset.mtDone;
      for (const a in o.lazyAttrs) {
        if (img.getAttribute(a) === o.hindi) img.removeAttribute(a);
      }
      if (src === o.hindi && lazy) img.src = lazy;
      if (!img.complete) img.addEventListener("load", () => enqueue(img), { once: true });
      return;
    }
    if (showOriginal) return;
    if (img.hasAttribute("srcset")) img.removeAttribute("srcset");
    if (src !== o.hindi) img.src = o.hindi;
  }

  function enqueue(img) {
    if (!on || !img.isConnected) return;
    if (!fireImages.has(img) && img.closest?.(fireSlot) && fireChapter()) return;
    reconcile(img);
    if (empty.has(img)) {
      if (empty.get(img) === sourceOf(img)) return;
      empty.delete(img);
      seen.delete(img);
    }
    if (!isCandidate(img)) { deferredPages.delete(img); return; }
    // A remounted page already displayed in this session needs no worker.
    if (!fresh.has(img) && recent.has(sourceOf(img))) {
      deferredPages.delete(img);
      seen.add(img);
      processImage(img, Promise.resolve(), generation, false).catch(e => console.warn("[manga-tr]", e));
      return;
    }
    const velocity = Date.now() - lastScroll < 1200 ? speed : 0;
    if (wholeChapter !== chapterURL() && !fresh.has(img) && !spills.has(img) &&
        !tries.has(img) && img.getBoundingClientRect().top > innerHeight + lookAhead(innerHeight, velocity)) {
      deferredPages.add(img);
      return;
    }
    deferredPages.delete(img);
    seen.add(img);
    queue.push(img);
    sortNeeded = true;
    badge(img, "wait");
    schedulePump();
  }

  // ---------- loading parda: user ko dikhe ki page translate ho raha hai ----------
  const badges = new Map();
  let styled = false;
  let limitUntil = 0, limitBusy = false;
  function limitText() {
    const s = Math.max(1, Math.ceil((limitUntil - Date.now()) / 1000));
    if (limitBusy) return `Google AI abhi busy — ${s < 60 ? s + " sec" : Math.ceil(s / 60) + " min"} mein dobara`;
    return `AI ki free limit khatam — ~${Math.ceil(s / 60)} min baad apne aap`;
  }
  setInterval(() => {
    if (limitUntil > Date.now()) for (const [img, el] of badges) if (el.classList.contains("limit")) el.querySelector("span").textContent = limitText();
  }, 20000);
  function badge(img, state) {
    let el = badges.get(img);
    if (!state || img.dataset.mtDone) { if (el) { el.remove(); badges.delete(img); } return; }
    if (!styled) {
      styled = true;
      const st = document.createElement("style");
      st.textContent = `
        .mt-ov{position:absolute;z-index:2147483646;pointer-events:none;display:flex;justify-content:flex-end;
          background:transparent;overflow:hidden}
        .mt-ov>div{align-self:flex-start;margin:8px;display:flex;align-items:center;gap:10px;
          background:rgba(20,20,20,.85);color:#fff;font:600 15px/1.2 system-ui,sans-serif;padding:10px 16px;border-radius:22px}
        .mt-ov i{width:18px;height:18px;border:3px solid #fff4;border-top-color:#ff9a3c;border-radius:50%;
          animation:mtspin .8s linear infinite;display:none}
        .mt-ov.work i{display:block}
        @keyframes mtspin{to{transform:rotate(360deg)}}`;
      document.documentElement.appendChild(st);
    }
    if (!el) {
      el = document.createElement("div");
      el.className = "mt-ov";
      el.innerHTML = "<div><i></i><span></span></div>";
      badges.set(img, el);
    }
    el.classList.toggle("work", state === "work");
    el.classList.toggle("limit", state === "limit");
    el.querySelector("span").textContent = state === "work" ? "अनुवाद हो रहा है…" :
      state === "limit" ? limitText() : state === "server" ? "सर्वर का इंतज़ार है…" : "कतार में…";
    place(img, el);
  }
  function place(img, el) {
    if (img.dataset.mtDone) { badge(img, null); return; }
    // MangaFire scrolls the strip independently of the document. Let the
    // numbered page carry its own status instead of copying viewport offsets.
    if (fireImages.has(img)) {
      const slot = img.parentNode;
      if (!img.isConnected || !slot) { el.style.display = "none"; return; }
      if (el.parentNode !== slot) slot.appendChild(el);
      Object.assign(el.style, {display:"flex", inset:"0"});
      return;
    }
    if (el.parentNode !== document.body) document.body.appendChild(el);
    const r = img.getBoundingClientRect();
    if (!img.isConnected || !r.width) { el.style.display = "none"; return; }
    Object.assign(el.style, { display: "flex", left: r.left + scrollX + "px", top: r.top + scrollY + "px",
      width: r.width + "px", height: r.height + "px" });
  }
  let raf = 0;
  const placeAll = () => {
    if (!raf) raf = requestAnimationFrame(() => { raf = 0; badges.forEach((el, img) => place(img, el)); });
  };
  addEventListener("scroll", placeAll, { passive: true, capture: true });
  addEventListener("resize", placeAll);
  setInterval(placeAll, 1000);  // lazy images load hone se layout khisakta hai

  // Fetch concurrently but commit results in reading order.
  let generation = 0, active = 0, scheduled = false;
  let tail = Promise.resolve();
  const WORKERS = 8;
  let sortNeeded = true;
  const warming = new Map();
  function warmQueue() {
    for (const img of warming.keys()) {
      if (!img.isConnected || !queue.includes(img)) warming.delete(img);
    }
    for (const img of queue.slice(0, 2)) {
      if (warming.size >= 2) break;
      if (!img.isConnected || warming.has(img) || fresh.has(img)) continue;
      const url = sourceOf(img);
      if (!/^https?:/.test(url) || recent.has(url)) continue;
      // Probe only the local cache. Neighbours and translations stay in order.
      const result = requestPage({type:"translate", url, probe:true}, img, generation).catch(() => null);
      warming.set(img, {url, result, started:Date.now()});
    }
  }
  const empty = new Map();
  const sourceOf = img => (loaded(img) ? null : lazySrc(img)) || img.currentSrc || img.src;

  function schedulePump() {
    if (scheduled) return;
    scheduled = true;
    queueMicrotask(() => { scheduled = false; pump(); });
  }

  // One local health check per tab while the server restarts. Leave completed
  // pages in place and resume the remaining queue through normal cache probes.
  let outage = null;
  function waitForServer(img) {
    if (img.isConnected && !img.dataset.mtDone) {
      if (!queue.includes(img)) queue.push(img);
      sortNeeded = true;
      badge(img, "server");
    } else {
      seen.delete(img);
      badge(img, null);
    }
    if (outage) return;
    warming.clear();
    const state = outage = {delay: 2000};
    async function check() {
      if (!on || outage !== state) return;
      let status;
      try { status = await chrome.runtime.sendMessage({type:"serverReady"}); } catch {}
      if (!on || outage !== state) return;
      if (status?.ready) {
        outage = null;
        sortNeeded = true;
        schedulePump();
      } else {
        state.delay = Math.min(10000, state.delay * 2);
        state.timer = setTimeout(check, state.delay);
      }
    }
    state.timer = setTimeout(check, state.delay);
  }

  function pump() {
    if (outage) return;
    if (!on || !queue.length || active >= WORKERS) return;
    if (sortNeeded) {
      const top = new Map(queue.map(img => [img, img.getBoundingClientRect().top]));
      queue.sort((a, b) => top.get(a) - top.get(b));
      sortNeeded = false;
    }
    while (active < WORKERS && queue.length) {
      const img = queue.shift();
      const warm = warming.get(img);
      warming.delete(img);
      if (!img.isConnected) { seen.delete(img); badge(img, null); continue; }
      const id = generation;
      const before = tail;
      active++;
      tail = processImage(img, before, id, !tries.has(img), warm).catch(e => {
        console.warn("[manga-tr]", e);
      }).finally(() => {
        if (id !== generation) return;
        active--;
        schedulePump();
        maybePrefetch();
      });
    }
    warmQueue();
  }

  function needsEdges(hit, prev, next) {
    return (prev.length && (hit?.no_text || hit?.missing_edges?.includes("prev"))) ||
           (next.length && (hit?.no_text || hit?.missing_edges?.includes("next")));
  }
  // A lost reply used to leave a spinner even after the server saved the page.
  async function requestPage(msg, img, id) {
    let timer, probe, checking = false;
    const rescue = new Promise((resolve, reject) => {
      timer = msg.probe ? setTimeout(() => resolve(null), 5500)
        : setTimeout(() => reject(Object.assign(new Error("Page timed out"), {timedOut:true})), 75000);
      if (msg.url && !msg.fresh && !msg.probe) probe = setInterval(async () => {
        if (checking || id !== generation || !img.isConnected) return;
        checking = true;
        try {
          const r = await chrome.runtime.sendMessage({ type: "translate", url: msg.url, probe: true });
          if ((r?.image || r?.no_text) && !needsEdges(r, msg.prev, msg.next)) resolve(r);
        } catch {} finally { checking = false; }
      }, 8000);
    });
    try {
      return await Promise.race([chrome.runtime.sendMessage(msg), rescue]);
    } finally {
      clearTimeout(timer);
      clearInterval(probe);
    }
  }

  // fail hua page khud dobara bhejo (scroll ka intezaar nahi): 3s, 10s, 25s, 45s, phir har minute
  let tries = new WeakMap();
  const gaveUp = new Set();
  const pendingRetries = new Map();
  function resumeRetry(img) {
    const job = pendingRetries.get(img);
    if (!job) return;
    pendingRetries.delete(img);
    clearTimeout(job.timer);
    gaveUp.delete(img);
    if (!on || job.id !== generation || img.dataset.mtDone) return;
    seen.delete(img);
    badge(img, null);
    if (job.url !== sourceOf(img)) tries.delete(img);
    enqueue(img);
  }
  addEventListener("online", () => {
    if (!on || limitUntil > Date.now()) return;
    for (const img of pendingRetries.keys()) resumeRetry(img);
  });
  // tab par wapas aaye: jo pages chhoot gaye the (screenshot ki zaroorat thi) unhe phir se
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !on) return;
    for (const img of gaveUp) resumeRetry(img);
  });
  function retryLater(img, delay) {
    if (!img.isConnected) { seen.delete(img); badge(img, null); return; }
    const n = (tries.get(img) || 0) + 1;
    tries.set(img, n);
    const id = generation;
    if (n > 3) { gaveUp.add(img); badge(img, null); }
    else badge(img, "wait");
    const job = {id, url:sourceOf(img)};
    pendingRetries.set(img, job);
    job.timer = setTimeout(() => {
      if (pendingRetries.get(img) === job) resumeRetry(img);
    }, delay || [10000, 25000, 45000][n - 1] || 60000);
  }

  // ---------- right-click "dobara translate": cache chhod ke naya ----------
  const fresh = new WeakSet();
  function redo(srcUrl) {
    const img = [...document.images].find((i) => i.src === srcUrl || i.currentSrc === srcUrl);
    return img ? redoImage(img) : false;
  }
  // Popup: every finished page that is currently visible.
  function redoVisible() {
    const shown = [...originals.keys(), ...empty.keys()].filter(img => {
      const r = img.getBoundingClientRect();
      return img.isConnected && Math.min(r.bottom, innerHeight) - Math.max(r.top, 0) > 40;
    });
    shown.forEach(redoImage);
    return shown.length;
  }
  // Settings or saved pages changed: start this chapter again in place.
  function restart() {
    const whole = wholeChapter;
    stop();
    if (!on) return;
    start();
    if (whole) { wholeChapter = whole; scan(); }
  }
  async function forgetChapter() {
    const urls = new Set(processedUrl === location.href ? processed : []);
    for (const o of originals.values()) urls.add(o.url);
    for (const src of empty.values()) urls.add(src);
    for (const img of [...queue, ...deferredPages]) urls.add(sourceOf(img));
    const list = [...urls].filter(u => /^https?:/.test(u)).slice(0, 3000);
    if (!list.length) return {error:"No pages found in this tab."};
    const result = await chrome.runtime.sendMessage({type:"forgetPages", urls:list});
    if (!result || result.error) return result || {error:"Could not clear this chapter."};
    restart();
    return result;
  }
  function redoImage(img) {
    const o = originals.get(img);
    if (o) {
      recent.delete(o.url);
      if (o.srcset) img.setAttribute("srcset", o.srcset);
      for (const a in o.lazyAttrs || {}) img.setAttribute(a, o.lazyAttrs[a]);
      originals.delete(img);
      img.src = o.src;
    }
    delete img.dataset.mtDone;
    seen.delete(img);
    tries.delete(img);
    gaveUp.delete(img);
    pendingRetries.delete(img);
    empty.delete(img);
    fresh.add(img);
    const go = () => enqueue(img);
    if (img.complete && img.naturalWidth) setTimeout(go, 50);
    else img.addEventListener("load", go, { once: true });
    return true;
  }

  // ---------- agla chapter: is chapter ke saare page ho gaye to agle ke pehle 4 pehle se ----------
  let prefetched = "";
  const NEXT_TXT = /^\s*(next|next chapter|next chap|ch\.? ?next|다음|다음 화|下一[章话話页]|अगला)\s*[>»→›]*\s*$/i;
  function nextChapterUrl() {
    const rel = document.querySelector('a[rel="next"][href], link[rel="next"][href]');
    if (rel) return rel.href;
    for (const a of document.querySelectorAll("a[href]")) {
      const t = (a.textContent || a.getAttribute("title") || a.getAttribute("aria-label") || "").trim();
      if (NEXT_TXT.test(t) || /next[-_ ]?chap/i.test(a.className + " " + a.id)) return a.href;
    }
    return null;
  }
  function maybePrefetch() {
    if (!on || document.hidden || active || queue.length || badges.size || gaveUp.size || edgeJob ||
        deferredPages.size || limitUntil > Date.now() || prefetched === location.href) return;
    const pages = [...originals.keys(), ...empty.keys()].filter(img => img.isConnected);
    if (pages.length < 3 || pages.some(img => originals.get(img)?.deferred ||
        img.getBoundingClientRect().bottom > innerHeight * 2)) return;
    prefetchNext();
  }

  async function prefetchNext() {
    if (prefetched === location.href || !on) return;
    const href = nextChapterUrl();
    if (!href || href === location.href || new URL(href).origin !== location.origin) return;
    prefetched = location.href;
    try {
      const id = generation, source = location.href;
      const response = await fetch(href, { credentials: "same-origin" });
      if (!response.ok || new URL(response.url).origin !== location.origin || response.url === source) return;
      const html = await response.text();
      if (!on || id !== generation || source !== location.href) return;
      const doc = new DOMParser().parseFromString(html, "text/html");
      const urls = [];
      for (const i of doc.querySelectorAll("img")) {
        let u = null;
        for (const a of [...LAZY, "src"]) {
          const v = (i.getAttribute(a) || "").trim();
          if (!v || v.startsWith("#")) continue;
          try {
            const candidate = new URL(v, response.url);
            if (!/^https?:$/.test(candidate.protocol)) continue;
            u = candidate.href;
            break;
          } catch { continue; }
        }
        if (!u || /logo|icon|avatar|banner|ads?[/_-]|sprite|\.gif(\?|$)|\.svg(\?|$)/i.test(u)) continue;
        const w = +i.getAttribute("width") || 0;
        if (w && w < 300) continue;
        if (!urls.includes(u)) urls.push(u);
        if (urls.length >= 4) break;
      }
      if (urls.length) {
        console.log("[manga-tr] agla chapter pehle se:", urls.length, "pages");
        chrome.runtime.sendMessage({ type: "prefetch", urls, chapterUrl: response.url, source }).catch(() => {});
      }
    } catch (e) { console.warn("[manga-tr] prefetch fail", e); }
  }

  // Tarika 0: same-origin image ho to seedha canvas se
  function canvasBase64(img) {
    try {
      const c = document.createElement("canvas");
      c.width = img.naturalWidth;
      c.height = img.naturalHeight;
      c.getContext("2d").drawImage(img, 0, 0);
      return c.toDataURL("image/png").split(",")[1];
    } catch (e) {
      return null; // cross-origin -> canvas taint
    }
  }

  function fullRect(img) {
    // screenshot sirf dikh rahe tab ka hota hai: tab chhoda hua ho to galat page aa jaata
    if (document.hidden) return null;
    const r = img.getBoundingClientRect();
    const full = r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth;
    return full ? { x: r.left, y: r.top, w: r.width, h: r.height, vw: innerWidth } : null;
  }

  async function processImage(img, before, id, retry = true, warm = null) {
    const lazy = loaded(img) ? null : lazySrc(img);
    const src = lazy || img.currentSrc || img.src;
    badge(img, "work");
    let ok = false;
    try {
      const saved = !fresh.has(img) && recent.get(src);
      // Probe before copying a large canvas or asking for neighbouring strips.
      let cached;
      if (!saved && !fresh.has(img) && /^https?:/.test(src)) {
        cached = warm?.url === src && Date.now() - warm.started < 15000
          ? await warm.result
          : await requestPage({ type: "translate", url: src, probe: true }, img, id);
        if (id !== generation) return;
        if (cached?.serverDown) { waitForServer(img); return; }
        if (cached?.retry && cached.error) throw new Error(cached.error);
        if (!cached?.image && !cached?.no_text) cached = null;
      }
      const neighbours = !saved && (!cached || cached.no_text || cached.spill || cached.missing_edges);
      const prev = neighbours ? stack(img, -1) : [], next = neighbours ? stack(img, 1) : [];
      if (needsEdges(cached, prev, next)) cached = null;
      const msg = { type: "translate", image: lazy || saved || cached ? null : canvasBase64(img), fresh: fresh.delete(img), checked: true };
      msg.prev = prev.map((n) => ({ src: n.src }));
      msg.next = next.map((n) => ({ src: n.src }));
      if (/^https?:/.test(src)) msg.url = src;  // agla chapter pehle se translate hua ho to seedha cache
      if (lazy && !saved && !cached) {
        msg.src = lazy;
      } else if (!saved && !cached && !msg.image) {
        if (/^https?:/.test(src)) msg.src = src;
        msg.rect = fullRect(img);
      }
      let res = cached;
      if (!saved && !res) {
        if (limitUntil > Date.now() && !msg.fresh) {
          res = { retry_after: Math.max(1, Math.ceil((limitUntil - Date.now()) / 1000)), busy: limitBusy };
        } else {
          res = await requestPage(msg, img, id);
        }
      }
      if (id !== generation) return;
      if (!saved && (!res || res.provider === "skip" ||
          (!res.image && !res.error && !res.retry_after && res.bubbles !== 0 && !res.no_text))) {
        throw new Error("No usable translation response");
      }
      if (res?.serverDown) {
        if (msg.fresh && src === sourceOf(img)) fresh.add(img);
        waitForServer(img);
        return;
      }
      if (res?.error && !res.retry_after) throw new Error(res.error);
      if (!img.isConnected && res?.image && !res.spill?.length && !res.missing_edges?.length &&
          !recent.has(src)) {
        remember(src, "data:image/png;base64," + res.image, res.revision);
      }
      if (res?.no_text && img.isConnected && src === sourceOf(img)) {
        trackPage(src);
        empty.set(img, src);
        tries.delete(img);
        ok = true;
        return;
      }
      if (img.isConnected) badge(img, "wait");
      await before;
      if (id !== generation || !on || img.dataset.mtDone) return;
      if (!img.isConnected) { seen.delete(img); badge(img, null); return; }
      if (src !== sourceOf(img)) {
        seen.delete(img);
        badge(img, null);
        enqueue(img);
        return;
      }
      if (saved || (res && res.image)) {
        const lazyAttrs = {};
        for (const a of LAZY) if (img.hasAttribute(a)) lazyAttrs[a] = img.getAttribute(a);
        originals.set(img, { url: src, originalUrl: img.src, src: img.getAttribute("src") || src, srcset: img.getAttribute("srcset"), lazyAttrs });
        img.removeAttribute("srcset");
        const pic = img.closest("picture");
        if (pic) pic.querySelectorAll("source").forEach((s) => {
          s.dataset.mtSrcset = s.getAttribute("srcset") || "";
          s.removeAttribute("srcset");
        });
        img.dataset.mtDone = "1";
        const hindi = saved?.hindi || "data:image/png;base64," + res.image;
        trackPage(src);
        recordEdges(originals.get(img), saved || res, prev, next);
        if (!originals.get(img).recheck) remember(src, hindi, originals.get(img).revision);
        originals.get(img).hindi = hindi;
        originals.get(img).base = hindi;
        // site ka lazy-loader baad mein original wapas na laga de
        for (const a in lazyAttrs) img.setAttribute(a, hindi);
        if (fireImages.has(img)) img.loading = "eager";
        if (!showOriginal) img.src = hindi;
        ok = true;
        tries.delete(img);
        if (!saved) addSpills(res, img, prev, next);
        compose(img);
      } else if (res && res.retry_after) {
        // AI ki free limit khatam: page par saaf batao, limit khulte hi apne aap (tries nahi ginte)
        limitUntil = Math.max(limitUntil, Date.now() + res.retry_after * 1000);
        limitBusy = !!res.busy;
        badge(img, "limit");
        setTimeout(() => { if (id !== generation) return; seen.delete(img); if (on && !img.dataset.mtDone) enqueue(img); }, res.retry_after * 1000 + 3000);

      } else if (res) {
        // is page par translate karne ko kuch nahi (bina text ka page / patli patti): waisa hi rehne do
        tries.delete(img);
        empty.set(img, src);
        ok = true;
      }
    } catch (e) {
      if (id !== generation) return;
      console.warn("[manga-tr]", e);
      if (retry && e?.timedOut) {
        // Release the ordered queue before another potentially long request.
        retryLater(img, 3000);
        return;
      }
      if (retry && img.isConnected) {
        // Keep the page's place for the first retry, without blocking forever.
        badge(img, "wait");
        await new Promise(resolve => setTimeout(resolve, 3000));
        if (id !== generation) return;
        if (!img.isConnected) { seen.delete(img); badge(img, null); return; }
        return processImage(img, before, id, false);
      }
      retryLater(img);
    } finally {
      if (id === generation && (ok || !on || img.dataset.mtDone)) badge(img, null);
      await before;
    }
  }

  function restoreAll() {
    for (const [img, o] of originals) {
      if (o.srcset) img.setAttribute("srcset", o.srcset);
      for (const a in o.lazyAttrs || {}) img.setAttribute(a, o.lazyAttrs[a]);
      img.src = o.src;
      delete img.dataset.mtDone;
      const pic = img.closest("picture");
      if (pic) pic.querySelectorAll("source").forEach((s) => {
        if (s.dataset.mtSrcset) s.setAttribute("srcset", s.dataset.mtSrcset);
        delete s.dataset.mtSrcset;
      });
    }
    originals.clear();
    recent.clear();
    processed.clear();
  }

  // har 3s: poore chapter ki bachi hui images (kram queue khud sambhalti hai: upar se neeche)
  let scanTimer = null;
  function scan() {
    sortNeeded = true;
    if (wholeChapter && wholeChapter !== chapterURL()) wholeChapter = "";
    scanFire();
    deferredPages.clear();
    // lazy URL download se mana (403) hua tha, ab image page par load ho gayi: is baar seedha usi se
    for (const img of empty.keys()) if (!img.isConnected) { empty.delete(img); seen.delete(img); }
    for (const img of pendingRetries.keys()) if (!img.isConnected) resumeRetry(img);
    for (const img of badges.keys()) if (!img.isConnected) badge(img, null);
    document.querySelectorAll("img").forEach(enqueue);
    checkEdges();
    maybePrefetch();
  }

  function watch(img) {
    reconcile(img);
    io.observe(img);
    if (!img.complete) img.addEventListener("load", () => {
      if (gaveUp.has(img)) { resumeRetry(img); return; }
      enqueue(img);
    }, { once: true });
  }

  function start() {
    if (io) return;
    lastY = scrollY;
    lastScroll = Date.now();
    seen = new WeakSet();
    io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const img = e.target;
        if (img.complete && img.naturalWidth) enqueue(img);
        else img.addEventListener("load", () => enqueue(img), { once: true });
      }
    }, { threshold: [0, 0.5, 1], rootMargin: `${AHEAD}px 0px` });
    document.querySelectorAll("img").forEach(watch);

    // infinite scroll / naye pages
    mo = new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "attributes" && m.target.tagName === "IMG") enqueue(m.target);
        for (const n of m.addedNodes) {
          if (n.nodeType !== 1) continue;
          if (n.tagName === "IMG") watch(n);
          else if (n.querySelectorAll) n.querySelectorAll("img").forEach(watch);
        }
      }
    });
    mo.observe(document.documentElement, { childList: true, subtree: true,
      attributeFilter: ["src", "srcset", ...LAZY] });
    scan();
    scanTimer = setInterval(scan, 3000);
  }

  function stop() {
    if (outage) clearTimeout(outage.timer);
    outage = null;
    editor?.close();
    drawing?.remove();
    drawing = null;
    if (io) io.disconnect();
    if (mo) mo.disconnect();
    io = mo = null;
    clearInterval(scanTimer);
    clearTimeout(scrollTimer);
    scrollTimer = null;
    speed = 0;
    wholeChapter = "";
    deferredPages.clear();
    generation++;
    edgeJob = null;
    active = 0;
    tail = Promise.resolve();
    tries = new WeakMap();
    empty.clear();
    gaveUp.clear();
    for (const job of pendingRetries.values()) clearTimeout(job.timer);
    pendingRetries.clear();
    limitUntil = 0;
    queue.length = 0;
    warming.clear();
    badges.forEach((el) => el.remove());
    badges.clear();
    restoreAll();
    clearFire();
  }

  const library = { busy: false, message: "" };
  async function saveChapter() {
    if (!on) throw Error("Turn translation on first.");
    wholeChapter = chapterURL();
    scan();
    const url = location.href, id = generation;
    if (composing.size) await Promise.all([...composing]);
    const pending = () => fire?.pending || edgeJob || active || queue.length || badges.size || gaveUp.size || composing.size ||
      [...originals].some(([img, o]) => img.isConnected && o.deferred);
    if (pending()) throw Error("Wait for the remaining pages to finish, then save.");
    const ordered = () => [...document.images].filter(i => originals.has(i) || empty.has(i))
      .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
    const images = ordered();
    if (processedUrl === url) {
      const present = new Set(images.map(i => originals.get(i)?.url || empty.get(i)));
      const missing = [...processed].filter(src => !present.has(src)).length;
      if (missing) throw Error(missing + " previously processed page(s) missing. Load them before saving.");
    }
    if (images.some(i => originals.get(i)?.patchFailed || (empty.has(i) && spills.has(i))))
      throw Error("A split bubble failed to load. Retry the affected page before saving.");
    if (!images.length) throw Error("No pages found. Load the chapter first.");
    const snapshot = images.map(i => originals.get(i)?.hindi || empty.get(i));
    const pages = [];
    const check = () => {
      if (!on || id !== generation || url !== location.href || pending())
        throw Error("Chapter changed. Wait for all pages and save again.");
    };
    for (const [index, img] of images.entries()) {
      check();
      library.message = "Saving page " + (index + 1) + " of " + images.length;
      const src = empty.get(img);
      const image = src ? (loaded(img) && sourceOf(img) === src ? canvasBase64(img) : null)
                        : originals.get(img)?.hindi?.split(",")[1];
      const result = await chrome.runtime.sendMessage({ type: "libraryPage", image, src });
      if (!result?.key) throw Error(result?.error || "Could not save a page.");
      pages.push(result.key);
    }
    check();
    const final = ordered();
    if (images.length !== final.length || final.some((img, i) =>
        images[i] !== img || snapshot[i] !== (originals.get(img)?.hindi || empty.get(img))))
      throw Error("Page layout changed. Save again after loading finishes.");
    const result = await chrome.runtime.sendMessage({ type: "libraryBook", pages });
    if (!result?.count) throw Error(result?.error || "Chapter could not be saved.");
    library.message = "Saved " + result.count + " pages on this PC.";
  }

  function applyEdit(img, o, result) {
    recent.delete(o.url);
    if (!on || !img.isConnected || originals.get(img) !== o) return;
    const prev = stack(img, -1), next = stack(img, 1);
    o.tok = (o.tok || 0) + 1;
    o.hindi = o.base = "data:image/png;base64," + result.image;
    recordEdges(o, result, prev, next);
    if (!o.recheck) remember(o.url, o.base, o.revision);
    for (const a in o.lazyAttrs) img.setAttribute(a, o.base);
    if (!showOriginal) img.src = o.base;
    addSpills(result, img, prev, next);
    compose(img);
  }

  // ---------- missed text: the reader draws a box, only that part is translated ----------
  // Screen rectangle -> the page under most of it, in that image's own pixels.
  function boxTarget(rect) {
    let best = null, most = 0;
    for (const img of [...originals.keys(), ...empty.keys()]) {
      if (!img.isConnected || !img.naturalWidth) continue;
      const r = img.getBoundingClientRect();
      const left = Math.max(rect.left, r.left), right = Math.min(rect.right, r.right);
      const top = Math.max(rect.top, r.top), bottom = Math.min(rect.bottom, r.bottom);
      const area = Math.max(0, right - left) * Math.max(0, bottom - top);
      if (area <= most) continue;
      most = area;
      const sx = img.naturalWidth / r.width, sy = img.naturalHeight / r.height;
      best = {img, box:[(left - r.left) * sx, (top - r.top) * sy, (right - r.left) * sx, (bottom - r.top) * sy].map(Math.round)};
    }
    return best;
  }
  async function translateBox({img, box}) {
    const o = originals.get(img), id = generation;
    const url = o ? o.url : empty.get(img);
    if (!/^https?:/.test(url || "")) throw Error("This site's images cannot be edited.");
    if (o && !o.revision && o.hindi) throw Error("Use Translate this page again on this page first.");
    const image = o ? null : canvasBase64(img);
    const result = await chrome.runtime.sendMessage({type:"translateBox", url, box, revision:o?.revision, image});
    if (!result?.image) throw Error(result?.error || "Could not translate this text.");
    if (id !== generation) return result;
    if (o) applyEdit(img, o, result);
    else if (empty.get(img) === url) {
      // The page is saved now. The normal queue shows it from the cache.
      empty.delete(img);
      seen.delete(img);
      enqueue(img);
    }
    return result;
  }
  let drawing = null;
  function drawBox() {
    if (!on || drawing || editor) return;
    const host = drawing = document.createElement("div");
    const root = host.attachShadow({mode:"closed"});
    root.innerHTML = `<style>
      #layer{position:fixed;inset:0;z-index:2147483647;cursor:crosshair;background:#0003;touch-action:none}
      #box{position:fixed;border:3px solid #ff9a3c;background:#ff9a3c22;border-radius:4px;display:none}
      #tip{position:fixed;top:16px;left:50%;transform:translateX(-50%);background:#141414;color:#fff;
        font:600 15px/1.4 system-ui;padding:10px 18px;border-radius:22px;max-width:90vw;text-align:center}
    </style><div id="layer"><div id="box"></div><div id="tip" role="status">छूटे हुए टेक्स्ट पर माउस से बॉक्स बनाएँ · Esc = बंद</div></div>`;
    document.documentElement.append(host);
    const layer = root.querySelector("#layer"), frame = root.querySelector("#box"), tip = root.querySelector("#tip");
    let start = null;
    const rect = e => ({left:Math.min(start.x, e.clientX), right:Math.max(start.x, e.clientX),
                        top:Math.min(start.y, e.clientY), bottom:Math.max(start.y, e.clientY)});
    const close = () => { removeEventListener("keydown", key, true); host.remove(); if (drawing === host) drawing = null; };
    const key = e => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); } };
    addEventListener("keydown", key, true);
    layer.onpointerdown = e => {
      if (e.button) return;
      e.preventDefault();
      start = {x:e.clientX, y:e.clientY};
      layer.setPointerCapture(e.pointerId);
    };
    layer.onpointermove = e => {
      if (!start) return;
      const r = rect(e);
      Object.assign(frame.style, {display:"block", left:r.left + "px", top:r.top + "px",
        width:r.right - r.left + "px", height:r.bottom - r.top + "px"});
    };
    layer.onpointerup = async e => {
      if (!start) return;
      const r = rect(e);
      start = null;
      const target = r.right - r.left > 8 && r.bottom - r.top > 8 ? boxTarget(r) : null;
      if (!target) { frame.style.display = "none"; tip.textContent = "पेज के टेक्स्ट पर बॉक्स बनाएँ · Esc = बंद"; return; }
      // Let the reader keep scrolling while the text is translated.
      layer.style.pointerEvents = "none";
      layer.style.background = "transparent";
      frame.style.display = "none";
      tip.textContent = "अनुवाद हो रहा है…";
      try {
        const result = await translateBox(target);
        tip.textContent = result.hi || "हो गया";
        setTimeout(close, 1500);
      } catch (error) {
        tip.textContent = error.message;
        setTimeout(close, 5000);
      }
    };
  }

  let editor = null;
  async function editPage(src) {
    if (editor) return;
    const img = [...originals.keys()].find(i => i.isConnected && (i.src === src || i.currentSrc === src));
    const o = originals.get(img);
    const host = document.createElement("div");
    const root = host.attachShadow({mode:"closed"});
    root.innerHTML = `<style>
      dialog{width:min(460px,88vw);border:0;border-radius:16px;padding:0;background:#fff;color:#192335;
        font:15px/1.5 system-ui;box-shadow:0 16px 70px #0004;color-scheme:light}
      dialog::backdrop{background:#08112599}header,footer{padding:16px 20px}
      header{font-size:19px;font-weight:700;border-bottom:1px solid #ddd}
      section{overflow:auto;max-height:52vh;padding:0 20px}
      label{display:block;margin:15px 0;color:#475569;overflow-wrap:anywhere}
      textarea{width:100%;box-sizing:border-box;margin-top:6px;border:1px solid #96a7bc;
        border-radius:8px;padding:9px;font:18px/1.45 system-ui;resize:vertical}
      aside{padding:12px 20px 0;font-size:14px}footer{display:flex;justify-content:flex-end;gap:10px}
      button{padding:9px 16px;border:0;border-radius:8px;cursor:pointer;font:inherit}
      #save{background:#11624c;color:white}button:disabled{opacity:.5;cursor:default}
    </style><dialog aria-label="Edit Hindi translation"><header>Edit Hindi translation</header>
    <section></section><aside role="status">Loading dialogue…</aside>
    <footer><button id="close">Cancel</button><button id="save" disabled>Save changes</button></footer></dialog>`;
    document.documentElement.append(host);
    const dialog = editor = root.querySelector("dialog");
    const status = root.querySelector("aside"), save = root.querySelector("#save");
    const close = root.querySelector("#close");
    dialog.onclose = () => { host.remove(); editor = null; };
    close.onclick = () => dialog.close();
    dialog.oncancel = e => { if (close.disabled) e.preventDefault(); };
    dialog.onkeydown = e => e.stopPropagation();
    dialog.showModal();
    if (!o?.revision || !/^https?:/.test(o.url)) {
      status.textContent = "No editable dialogue found. Use Translate this page again with the updated server.";
      return;
    }
    const revision = o.revision;
    const request = changes => chrome.runtime.sendMessage({type:"editPage", url:o.url, revision, changes});
    try {
      const data = await request();
      if (editor !== dialog) return;
      if (!data?.lines) throw Error(data?.error || "Update the local server to edit translations.");
      const inputs = data.lines.map((line, i) => {
        const label = document.createElement("label");
        label.textContent = (i+1) + ". " + (line.source || "Unreadable source");
        const input = document.createElement("textarea");
        input.lang = "hi"; input.rows = 2; input.maxLength = 500; input.value = line.hi;
        label.append(input); root.querySelector("section").append(label);
        return input;
      });
      status.textContent = "Changes stay on this PC. Clear a field to restore its original lettering.";
      save.disabled = false;
      save.onclick = async () => {
        const changes = {};
        inputs.forEach((input, i) => {
          const value = input.value.trim().replace(/\s+/g, " ");
          if (value !== data.lines[i].hi) changes[i] = value;
        });
        if (!Object.keys(changes).length) { dialog.close(); return; }
        if (originals.get(img) !== o || o.revision !== revision || !img.isConnected) {
          status.textContent = "Page changed. Close and reopen the editor."; return;
        }
        save.disabled = close.disabled = true;
        inputs.forEach(input => input.readOnly = true);
        status.textContent = "Saving and redrawing…";
        try {
          const result = await request(changes);
          if (!result?.image) throw Error(result?.error || "Save failed.");
          if (o.revision === revision) applyEdit(img, o, result);
          dialog.close();
        } catch (e) {
          status.textContent = e.message;
          save.disabled = close.disabled = false;
          inputs.forEach(input => input.readOnly = false);
        }
      };
    } catch (e) { status.textContent = e.message; }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "edit") {
      editPage(msg.srcUrl);
      sendResponse({ok:true});
      return;
    }
    if (msg.type === "wholeChapter") {
      if (on) {
        if (fire?.finished && fire.pending) { fire.finished = false; fire.attempts = 0; }
        wholeChapter = chapterURL();
        scan();
      }
      sendResponse({ok:on});
      return;
    }
    if (msg.type === "saveChapter") {
      if (!library.busy) {
        library.busy = true;
        library.message = "Checking pages…";
        saveChapter().catch(e => { library.message = e.message; }).finally(() => { library.busy = false; });
      }
      sendResponse(library);
      return;
    }
    if (msg.type === "redo") {
      sendResponse({ ok: on && redo(msg.srcUrl) });
      return;
    }
    if (msg.type === "drawBox") {
      drawBox();
      sendResponse({ on });
      return;
    }
    if (msg.type === "redoVisible") {
      sendResponse({ count: on ? redoVisible() : 0, on });
      return;
    }
    if (msg.type === "restart") {
      if (on) restart();
      sendResponse({ ok: on });
      return;
    }
    if (msg.type === "forgetChapter") {
      if (!on) { sendResponse({error:"Turn translation on first."}); return; }
      if (library.busy) { sendResponse({error:"Wait until the chapter is saved."}); return; }
      forgetChapter().then(sendResponse).catch(e => sendResponse({error:e.message}));
      return true;
    }
    if (msg.type === "progress") {
      const done = [...originals.keys(), ...empty.keys()].filter(i => i.isConnected).length;
      const deferred = deferredPages.size + (fire?.pending || 0);
      sendResponse({ library, done, deferred, total: done + badges.size + gaveUp.size + deferred, failed: gaveUp.size, limitMin: limitUntil > Date.now() ? Math.ceil((limitUntil - Date.now()) / 60000) : 0, limitBusy });
      return;
    }
    if (msg.type === "toggleOriginal") {
      sendResponse({ showOriginal: toggleOriginal() });
      return;
    }
    if (msg.type === "state") {
      on = msg.on;
      on ? start() : stop();
    }
  });

  chrome.runtime.sendMessage({ type: "getState" })
    .then((r) => { if (r && r.on) { on = true; start(); } })
    .catch(() => {});
})();
