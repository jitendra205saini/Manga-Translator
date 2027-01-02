const SERVER = "http://127.0.0.1:47391";
const key = (tabId) => `tab_${tabId}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function isOn(tabId) {
  const k = key(tabId);
  const r = await chrome.storage.session.get(k);
  return !!r[k];
}

async function setBadge(tabId, on) {
  try {
    await chrome.action.setBadgeText({ tabId, text: on ? "ON" : "" });
    await chrome.action.setBadgeBackgroundColor({ tabId, color: "#16a34a" });
  } catch (e) {}
}

const hostOf = (url) => { try { return new URL(url).hostname; } catch (e) { return ""; } };

async function getSettings() {
  const r = await chrome.storage.local.get({ lang: "Auto", sites: [], fast: false, backup: false, gemini: true, local: false, groq: true, sfx: true });
  return r;
}

async function setTabOn(tab, on) {
  await chrome.storage.session.set({ [key(tab.id)]: on });
  await setBadge(tab.id, on);
  try {
    await chrome.tabs.sendMessage(tab.id, { type: "state", on });
  } catch (e) {
    // purana tab jisme content script nahi hai -> inject karo
    if (on) {
      try {
        await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
      } catch (err) { console.warn("inject fail", err); }
    }
  }
}

// Shortcut (Alt+T) -> is tab ka ON/OFF
chrome.commands.onCommand.addListener(async (cmd) => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab) return;
  if (cmd === "toggle-translate") await setTabOn(tab, !(await isOn(tab.id)));
  if (cmd === "toggle-original") chrome.tabs.sendMessage(tab.id, { type: "toggleOriginal" }).catch(() => {});
});

// Navigation: "hamesha ON" wali site par apne aap ON, badge wapas lagao
chrome.tabs.onUpdated.addListener(async (tabId, info, tab) => {
  if (info.status !== "complete" && !info.status) return;
  if (info.status === "complete" && tab.url) {
    const { sites } = await getSettings();
    if (sites.includes(hostOf(tab.url)) && !(await isOn(tabId))) {
      await setTabOn(tab, true);
      return;
    }
  }
  setBadge(tabId, await isOn(tabId));
});
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(key(tabId)));

function bufToB64(buf) {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(s);
}

async function canvasToB64(canvas) {
  const blob = await canvas.convertToBlob({ type: "image/png" });
  return bufToB64(await blob.arrayBuffer());
}

// Browser doosri site ko sirf site ka naam bhejta hai ("https://site.com/"), poora page URL nahi.
// Kai image hosts (jaise 2xstorage) poore URL par 403 dete hain, isliye wahi bhejo jo browser bhejta.
function refFor(url, pageUrl) {
  try {
    const u = new URL(url), p = new URL(pageUrl);
    return u.origin === p.origin ? pageUrl : p.origin + "/";
  } catch (e) { return pageUrl; }
}

// Extension ki request par wahi Referer lagao jo page khud bhejta hai (image hosts hotlink check karte hain)
let refererLock = Promise.resolve();
async function withPageReferer(url, pageUrl, fn) {
  const run = refererLock.then(async () => {
    let host = "";
    try { host = new URL(url).hostname; } catch (e) {}
    if (host && pageUrl && chrome.declarativeNetRequest) {
      await chrome.declarativeNetRequest.updateSessionRules({
        removeRuleIds: [1],
        addRules: [{
          id: 1, priority: 1,
          action: { type: "modifyHeaders", requestHeaders: [{ header: "referer", operation: "set", value: pageUrl }] },  // pageUrl = refFor() ka nateeja
          condition: { requestDomains: [host], tabIds: [-1], resourceTypes: ["xmlhttprequest"] },
        }],
      }).catch((e) => console.warn("[manga-tr] referer rule fail", e));
    }
    try { return await fn(); }
    finally { await chrome.declarativeNetRequest?.updateSessionRules({ removeRuleIds: [1] }).catch(() => {}); }
  });
  refererLock = run.catch(() => {});
  return run;
}

// Tarika 1: image URL seedha download (full quality, kisi bhi format ko PNG mein badlo)
const downloads = new Map();
function fetchAsPngBase64(url, pageUrl) {
  const key = JSON.stringify([pageUrl, url]);
  if (!downloads.has(key)) {
    const job = downloadPng(url, pageUrl).finally(() => downloads.delete(key));
    downloads.set(key, job);
  }
  return downloads.get(key);
}

async function downloadPng(url, pageUrl) {
  const get = () => fetch(url, { credentials: "include", signal: AbortSignal.timeout(12000) });
  let r = await withPageReferer(url, refFor(url, pageUrl), get);
  if (!r.ok && refFor(url, pageUrl) !== pageUrl) {
    // kuch hosts ulta poora page URL maangte hain
    r = await withPageReferer(url, pageUrl, get);
  }
  if (!r.ok) throw new Error("HTTP " + r.status);
  const bmp = await createImageBitmap(await r.blob());
  const c = new OffscreenCanvas(bmp.width, bmp.height);
  c.getContext("2d").drawImage(bmp, 0, 0);
  bmp.close();
  return canvasToB64(c);
}

// Tarika 2: screenshot + crop (rate limit ~2/sec, isliye queue)
let captureChain = Promise.resolve();
function captureCrop(tab, rect) {
  const job = captureChain.then(async () => {
    const t = await chrome.tabs.get(tab.id);
    if (!t.active) throw new Error("tab is not active");
    const dataUrl = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
    await sleep(550);
    const bmp = await createImageBitmap(await (await fetch(dataUrl)).blob());
    const s = bmp.width / rect.vw; // high-DPI scale
    const sw = Math.max(1, Math.round(rect.w * s));
    const sh = Math.max(1, Math.round(rect.h * s));
    const c = new OffscreenCanvas(sw, sh);
    c.getContext("2d").drawImage(bmp, Math.round(rect.x * s), Math.round(rect.y * s), sw, sh, 0, 0, sw, sh);
    return canvasToB64(c);
  });
  captureChain = job.catch(() => {});
  return job;
}

async function postServer(body) {
  let res;
  try {
    res = await fetch(SERVER + "/translate", {
      signal: AbortSignal.timeout(body.cacheOnly ? 4500 : 120000),
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch (e) {
    return { error: "Cannot reach the local server. Open 'Manga Translator' from the Start menu.",
      retry: true, serverDown: e.name === "TypeError" };
  }
  return await res.json();
}

async function handleTranslate(msg, tab) {
  if (!tab || !(await isOn(tab.id))) return { error: "translation is OFF for this tab" };
  const st = await getSettings();
  const base = { lang: st.lang, fast: !!st.fast, page_url: tab.url || "", url: msg.url || "", fresh: !!msg.fresh, backup: !!st.backup,
                 gemini: st.gemini !== false, local: !!st.local, groq: st.groq !== false, sfx: st.sfx !== false };

  // agla chapter pehle se translate ho chuka: download/upload ke bina seedha
  if (msg.url && !msg.fresh && !msg.checked) {
    const r = await postServer({ ...base, cacheOnly: true });
    if (r?.retry && r.error) return r;
    if (r && (r.image || r.no_text)) return r;
  }

  if (msg.probe) return { cached: false };
  // webtoon ke upar/neeche wale tukde (kata bubble poora dikhane ke liye); paas wala pehle, fail par wahin ruko
  const grab = async (list) => {
    const out = [];
    for (const n of list || []) {
      const b = await fetchAsPngBase64(n.src, tab.url).catch(() => null);
      if (!b) break;
      out.push(b);
    }
    return out;
  };
  const [prev_images, next_images] = await Promise.all([grab(msg.prev), grab(msg.next)]);
  Object.assign(base, { prev_images, next_images });

  // 1) content script ne canvas se image di
  if (msg.image) return postServer({ ...base, image: msg.image });

  // 2) browser se download (page ke Referer ke saath), PNG mein badlo
  let b64 = null;
  if (msg.src) b64 = await fetchAsPngBase64(msg.src, tab.url).catch((e) => { console.warn("[manga-tr] fetch fail", e); return null; });

  // 3) server khud download kare
  if (!b64 && msg.src) {
    const r = await postServer({ ...base, src: msg.src });
    if (!r.error || !/download fail/.test(r.error)) return r;
  }

  // 4) screenshot + crop (image poori screen par ho tab)
  if (!b64 && msg.rect && tab.active) b64 = await captureCrop(tab, msg.rect).catch((e) => { console.warn("capture fail", e); return null; });
  if (!b64) return { error: "could not get the image (scroll the whole page into view)", retry: true };
  return postServer({ ...base, image: b64 });
}

async function libraryRequest(msg, tab) {
  if (!tab || !(await isOn(tab.id))) throw Error("Keep translation on while saving.");
  const book = msg.type === "libraryBook";
  let body;
  if (book) {
    const url = new URL(tab.url);
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(url.href));
    const id = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    body = { id, site: url.hostname, title: (tab.title || url.pathname).slice(0, 300), pages: msg.pages };
  } else {
    let image = msg.image;
    if (!image && /^https?:/.test(msg.src)) image = await fetchAsPngBase64(msg.src, tab.url);
    if (!image) throw Error("Page unavailable. Scroll it into view and save again.");
    body = { image };
  }
  const response = await fetch(SERVER + "/library/" + (book ? "books" : "page"), {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body), signal: AbortSignal.timeout(45000)
  });
  if (!response.ok) throw Error("Library save failed (" + response.status + "). Check server and disk space.");
  return response.json();
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const tab = sender.tab;
  if (msg.type === "serverReady" && tab) {
    fetch(SERVER + "/health", {signal: AbortSignal.timeout(3500), cache:"no-store"})
      .then(r => r.ok ? r.json() : null)
      .then(data => sendResponse({ready: data?.ok === true}))
      .catch(() => sendResponse({ready:false}));
    return true;
  }
  if (msg.type === "editPage" && tab) {
    (async () => {
      if (!(await isOn(tab.id))) throw Error("Turn translation on first.");
      const {lang, sfx} = await getSettings();
      const response = await fetch(SERVER + "/edit", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({url:msg.url, lang, sfx: sfx !== false, revision:msg.revision, changes:msg.changes || {}}),
        signal:AbortSignal.timeout(90000)
      });
      if (!response.ok) throw Error("Cannot edit this page. Check the local server version.");
      return response.json();
    })().then(sendResponse).catch(e => sendResponse({error:e.message}));
    return true;
  }
  if (msg.type === "translateBox" && tab) {
    (async () => {
      if (!(await isOn(tab.id))) throw Error("Turn translation on first.");
      const st = await getSettings();
      // A page without saved text needs its original pixels.
      const image = msg.revision ? "" : msg.image || await fetchAsPngBase64(msg.url, tab.url).catch(() => "");
      const response = await fetch(SERVER + "/box", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({url:msg.url, box:msg.box, revision:msg.revision || "", image, lang:st.lang,
          page_url:tab.url || "", fast:!!st.fast, sfx:st.sfx !== false, gemini:st.gemini !== false,
          local:!!st.local, groq:st.groq !== false}),
        signal:AbortSignal.timeout(120000)
      });
      if (!response.ok) throw Error("Update the local server to translate a box.");
      return response.json();
    })().then(sendResponse).catch(e => sendResponse({error:e.name === "TypeError" ? "Cannot reach the local server." : e.message}));
    return true;
  }
  if (msg.type === "forgetPages" && tab) {
    fetch(SERVER + "/forget", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({urls:msg.urls}), signal:AbortSignal.timeout(30000)
    }).then(r => r.ok ? r.json() : Promise.reject(Error("Update the local server to clear a chapter.")))
      .then(sendResponse)
      .catch(e => sendResponse({error:e.name === "TypeError" ? "Cannot reach the local server." : e.message}));
    return true;
  }
  if (msg.type === "libraryPage" || msg.type === "libraryBook") {
    libraryRequest(msg, tab).then(sendResponse).catch(e => sendResponse({ error: e.message }));
    return true;
  }
  if (msg.type === "setTab") {
    // popup se
    chrome.tabs.get(msg.tabId).then((t) => setTabOn(t, msg.on)).then(() => sendResponse({ ok: true }));
    return true;
  }
  if (msg.type === "getState") {
    isOn(tab?.id).then((on) => sendResponse({ on }));
    return true;
  }
  if (msg.type === "prefetch") {
    // ek-ek karke, peeche (asli pages ki jagah na le)
    (async () => {
      if (!tab?.url || tab.url !== msg.source || !Array.isArray(msg.urls)) return;
      const chapter = new URL(msg.chapterUrl);
      if (chapter.origin !== new URL(tab.url).origin || chapter.href === tab.url ||
          !/^https?:$/.test(chapter.protocol)) return;
      for (const u of msg.urls.slice(0, 4)) {
        if (!/^https?:\/\//i.test(u)) continue;
        const current = await chrome.tabs.get(tab.id);
        if (current.url !== msg.source || !(await isOn(tab.id))) break;
        const result = await handleTranslate({ src: u, url: u }, { ...current, url: chapter.href, active: false });
        if (result?.retry_after || result?.provider === "skip" || result?.error) break;
      }
    })().catch(e => console.warn("[manga-tr] prefetch stopped", e));
    sendResponse({ ok: true });
    return;
  }
  if (msg.type === "translate") {
    handleTranslate(msg, tab).then(sendResponse).catch((e) => sendResponse({ error: String(e) }));
    return true;
  }
});

// right-click: "Translate this page again" (galat bana ho to cache chhod ke naya)
function makeMenu() {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "mt-edit", title: "Edit Hindi translation", contexts: ["image"] });
    chrome.contextMenus.create({ id: "mt-box", title: "Translate missed text (draw a box)", contexts: ["page", "image"] });
    chrome.contextMenus.create({ id: "mt-redo", title: "Translate this page again", contexts: ["image"] });
  });
}
chrome.runtime.onInstalled.addListener(makeMenu);
chrome.runtime.onStartup.addListener(makeMenu);
chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === "mt-edit" && tab) chrome.tabs.sendMessage(tab.id, { type:"edit", srcUrl:info.srcUrl }).catch(() => {});
  if (info.menuItemId === "mt-box" && tab) chrome.tabs.sendMessage(tab.id, { type:"drawBox" }).catch(() => {});
  if (info.menuItemId === "mt-redo" && tab) chrome.tabs.sendMessage(tab.id, { type: "redo", srcUrl: info.srcUrl }).catch(() => {});
});
