# FastAPI server: POST /translate  {image: base64 | src: url, lang, page_url, fast}
import dllfix  # noqa: F401  (PIL se pehle)
import asyncio
import base64
import json
import os
import re
import traceback
from contextlib import asynccontextmanager

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import detector
import llm
import mangaocr
import translator
import library
import cache_tools


def _warm_one(name, prepare):
    try:
        prepare()
    except Exception as exc:
        print(f"[server] {name} warm-up failed:", exc)


@asynccontextmanager
async def lifespan(app):
    # NLLB sirf backup hai: startup par load nahi, zaroorat padne par hoga
    # detector + LaMa pehle se load: pehla page intezaar na kare
    def warm():
        import inpaint
        import numpy as np
        from PIL import Image

        def detection():
            if detector.available():
                detector.detect(Image.new("RGB", (800, 1100), "white"))

        def japanese():
            if mangaocr.available():
                mangaocr.read([Image.new("RGB", (60, 200), "white")])

        def cleanup():
            if inpaint.available():
                arr = np.full((200, 200, 3), 255, np.uint8)
                m = np.zeros((200, 200), np.uint8)
                m[80:120, 80:120] = 1
                inpaint.inpaint_region(arr, m, (80, 80, 120, 120))

        def local():
            import indictrans
            if indictrans.available():
                indictrans.translate(["Hello, how are you?"])

        def english():
            import paddle_ocr
            if paddle_ocr.available("en"):
                paddle_ocr.recognize(Image.new("RGB", (200, 60), "white"), "en")

        # DirectML models share a lock. Keep their startup runs sequential.
        for prepare in (detection, japanese, cleanup, local, english):
            _warm_one(prepare.__name__, prepare)
    await asyncio.to_thread(warm)
    print("[server] ready on http://127.0.0.1:47391")
    trimmer = asyncio.create_task(cache_tools.keep_trimmed(translator.CACHE_DIR))
    try:
        yield
    finally:
        trimmer.cancel()


app = FastAPI(lifespan=lifespan)
app.include_router(library.router)
app.include_router(cache_tools.router)
# sirf apna browser extension aur apna /setup page: koi website tumhara AI quota use na kar sake
ALLOWED_ORIGIN = r"^(moz-extension|chrome-extension)://[^/]+$|^http://(127\.0\.0\.1|localhost):47391$"
app.add_middleware(CORSMiddleware, allow_origin_regex=ALLOWED_ORIGIN, allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def block_websites(request, call_next):
    origin = request.headers.get("origin")
    if request.url.path.startswith("/library"):
        foreign = request.headers.get("sec-fetch-site") == "cross-site"
        navigation = request.headers.get("sec-fetch-mode") == "navigate"
        if (request.url.hostname not in {"127.0.0.1", "localhost"}
                or (origin and not re.fullmatch(ALLOWED_ORIGIN, origin))
                or (foreign and not origin and not navigation)):
            return JSONResponse({"error": "Local library only"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        return response
    if request.method == "POST" and origin and not re.match(ALLOWED_ORIGIN, origin):
        return JSONResponse({"error": "only the Manga Translator extension can use this server"}, status_code=403)
    return await call_next(request)


class TranslateRequest(BaseModel):
    image: str = ""
    src: str = ""        # image URL: server khud download karega (hotlink protection ke liye page ka Referer)
    lang: str = "Auto"
    page_url: str = ""
    fast: bool = False   # Fast mode: Groq pehle
    url: str = ""        # page ki asli image URL: agla chapter pehle se translate ho to seedha cache se
    fresh: bool = False  # "dobara translate karo": cache mat dekho
    cacheOnly: bool = False
    prev_images: list[str] = []  # upar wale tukde, paas wala pehle (webtoon ke kate bubble poore dikhane ke liye)
    next_images: list[str] = []  # neeche wale tukde
    backup: bool = False  # AI limit khatam ho to backup translator (popup switch)
    gemini: bool | None = None  # popup switch: Gemini chalaye (None = purana extension, jaisa hai waisa)
    local: bool | None = None   # popup switch: PC par local AI (IndicTrans2, English)
    groq: bool | None = None    # popup switch: Groq
    sfx: bool = True     # popup switch: art par bane sound effects bhi Hindi mein


def download_image(url, referer):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0",
        "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
    }
    # browser ki tarah: doosri site ko sirf site ka naam ("https://site.com/"), na chale to poora page URL
    refs = [None]
    if referer:
        from urllib.parse import urlsplit
        p, u = urlsplit(referer), urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}/"
        refs = [origin, referer] if (p.scheme, p.netloc) != (u.scheme, u.netloc) else [referer, origin]
    for ref in refs:
        h = dict(headers, **({"Referer": ref} if ref else {}))
        r = requests.get(url, headers=h, timeout=30)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            return r.content
    raise RuntimeError(f"image download fail: HTTP {r.status_code} {url}")


@app.get("/health")
async def health(gemini: int = None, local: int = None, groq: int = None):
    if groq is not None:
        llm.PREFS["groq"] = bool(groq)
    if gemini is not None:  # popup ke switch: status turant sahi dikhe
        llm.PREFS["gemini"] = bool(gemini)
    if local is not None:
        llm.PREFS["local"] = bool(local)
    gpu_lost = detector._cpu_only or mangaocr._cpu_only  # GPU toota, CPU par chal raha: tray restart karega
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "version.txt"), encoding="utf-8") as f:
            ver = f.read().strip()
    except Exception:
        ver = ""
    has_backup = bool(llm.load_config().get("backup", {}).get("api_key"))
    return {"ok": True, "version": ver, "backup": has_backup, "gpu_lost": gpu_lost, "providers": llm.provider_status(),
            "usage": llm.usage_today(), "gemini_keys": llm.key_status(),
            "local_model": __import__("indictrans").NAME}


HERE = os.path.dirname(os.path.abspath(__file__))
SETUP_ORIGINS = {"http://127.0.0.1:47391", "http://localhost:47391"}


def _mask(k):
    keys = [x for x in k.replace(",", " ").split() if x]
    if not keys:
        return ""
    m = keys[0][:4] + "..." + keys[0][-4:]
    return m + (f" (+{len(keys) - 1} more)" if len(keys) > 1 else "")


@app.get("/studio/")
def sfx_studio():
    return FileResponse(os.path.join(HERE, "sfx-studio.html"),
                        headers={"X-Frame-Options": "DENY", "Cache-Control": "no-cache"})


@app.get("/studio/fonts/{name}")
def studio_font(name: str):
    if name not in {"Kalam-Bold.ttf", "Kalam-Regular.ttf", "YatraOne-Regular.ttf", "Baloo2.ttf"}:
        return JSONResponse({}, status_code=404)
    path = os.path.join(HERE, "fonts", name)
    if not os.path.isfile(path):
        return JSONResponse({}, status_code=404)
    return FileResponse(path, media_type="font/ttf")


@app.get("/setup")
async def setup_page():
    return FileResponse(os.path.join(HERE, "setup.html"))


@app.get("/icon.png")
async def icon():
    return FileResponse(os.path.join(HERE, "..", "extension", "icons", "icon128.png"))


@app.get("/config")
async def get_config():
    cfg = llm.load_config()
    out = {p: _mask(cfg.get(p, {}).get("api_key", "")) for p in ("gemini", "groq", "backup")}
    out["gemini_keys"] = llm.key_status(cfg)
    return out


@app.post("/keys/test")
async def keys_test(request: Request):
    """Setup page: har Gemini key Google se check karo (sahi / galat)."""
    if request.headers.get("origin") not in SETUP_ORIGINS:
        raise HTTPException(403, "only from the setup page")
    keys = llm.gemini_keys(llm.load_config())
    res = await asyncio.gather(*(asyncio.to_thread(llm.test_key, k) for k in keys))
    return [{"n": n, "result": r, "note": note} for n, (r, note) in enumerate(res, 1)]


@app.post("/config")
async def set_config(request: Request):
    # sirf apne /setup page se: koi aur website keys na badal sake
    if request.headers.get("origin") not in SETUP_ORIGINS:
        raise HTTPException(403, "keys can only be changed from http://127.0.0.1:47391/setup")
    body = await request.json()
    path = llm.CONFIG_PATH
    cfg = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    # Gemini: alag-alag khaane (slots). "" = purani rakho, "-" = hatao
    if isinstance(body.get("gemini_keys"), list):
        old = llm.gemini_keys(llm.load_config())
        new = []
        for i, v in enumerate(body["gemini_keys"]):
            v = str(v or "").strip()
            if v == "-":
                continue
            if v:
                new += [k for k in re.split(r"[,\s]+", v) if k]
            elif i < len(old):
                new.append(old[i])
        new += old[len(body["gemini_keys"]):]
        seen = set()
        new = [k for k in new if not (k in seen or seen.add(k))]
        cfg.setdefault("gemini", {})["api_key"] = ",".join(new)
        llm.keys_changed()
        body.pop("gemini", None)
    for p in ("gemini", "groq", "backup"):
        key = str(body.get(p) or "").strip()
        if key:
            cfg.setdefault(p, {})["api_key"] = key
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    full = llm.load_config()
    return {"ready": bool(full["gemini"]["api_key"] or full["groq"]["api_key"])}


class EditRequest(BaseModel):
    url: str = Field(min_length=1, max_length=16384)
    lang: str = Field(max_length=32)
    revision: str = Field(pattern="^[a-f0-9]{24}$")
    changes: dict[int, str] = Field(default_factory=dict, max_length=200)
    sfx: bool = True


class BoxRequest(BaseModel):
    url: str = Field(min_length=1, max_length=16384)
    lang: str = Field(max_length=32)
    sfx: bool = True
    revision: str = Field(default="", pattern="^(?:[a-f0-9]{24})?$")
    box: tuple[int, int, int, int]
    image: str = ""
    page_url: str = ""
    fast: bool = False
    gemini: bool | None = None
    local: bool | None = None
    groq: bool | None = None


class ForgetRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=3000)


@app.post("/edit")
async def edit(req: EditRequest):
    return await translator.edit_page(req.url, req.lang, req.revision, req.changes, req.sfx)


@app.post("/box")
async def box(req: BoxRequest):
    """Reader ne chhoote text par box banaya: sirf wahi hissa translate karo."""
    for name in ("gemini", "local", "groq"):
        if getattr(req, name) is not None:
            llm.PREFS[name] = getattr(req, name)
    try:
        raw = base64.b64decode(req.image.split(",", 1)[-1]) if req.image else None
        return await translator.translate_box(req.url, req.lang, req.sfx, req.revision, req.box, raw,
                                              req.page_url, req.fast)
    except Exception as e:
        traceback.print_exc()
        return {"error": f"Could not translate the box ({type(e).__name__})."}


@app.post("/forget")
async def forget(req: ForgetRequest):
    """Popup: sirf khule chapter ka saved translation hatao."""
    return await translator.forget_pages(req.urls)


@app.post("/translate")
async def translate(req: TranslateRequest):
    try:
        if req.url and not req.fresh:
            hit = await translator.url_cached(req.url, req.lang, req.sfx)
            if hit and not translator.needs_edges(hit, req.prev_images, req.next_images):
                return hit
        if req.cacheOnly:
            return {"cached": False}
        if req.image:
            raw = base64.b64decode(req.image.split(",", 1)[-1])
        elif req.src.startswith(("http://", "https://")):
            raw = await asyncio.to_thread(download_image, req.src, req.page_url)
        else:
            return {"error": "image ya src nahi mila"}
        if req.gemini is not None:
            llm.PREFS["gemini"] = req.gemini
        if req.groq is not None:
            llm.PREFS["groq"] = req.groq
        if req.local is not None:
            llm.PREFS["local"] = req.local
        nb = lambda xs: [base64.b64decode(x.split(",", 1)[-1]) for x in xs] or None
        return await translator.translate_page(raw, req.lang, req.page_url, req.fast, req.url, req.fresh,
                                               nb(req.prev_images), nb(req.next_images), req.backup, req.sfx)
    except llm.GeminiBusy as e:
        print("[gemini] busy: page 30s baad dobara")
        return {"error": str(e), "retry_after": 30, "busy": True}
    except Exception as e:
        traceback.print_exc()
        wait = llm.limit_wait()
        if wait:
            return {"error": "AI ki free limit khatam", "retry_after": wait}
        return {"error": str(e)}
