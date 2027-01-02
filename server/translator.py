# Pipeline: detect -> OCR -> group -> translate -> render
import asyncio
import base64
import gzip
import hashlib
import os
import io
import json
import re
import statistics
import tempfile
import time
import unicodedata
from collections import OrderedDict

from PIL import Image, ImageChops

import detector
import mangaocr
import paddle_ocr
import llm
from nllb import translate_texts
import backup_api
from ocr_windows import CJK_LANGS, OcrLanguageMissing, recognize_lines
from render import erase_ml, render_ml

KANA = re.compile(r"[\u3040-\u30ff]")
LATIN = re.compile(r"[A-Za-z]")
HANGUL = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
HAN = re.compile(r"[\u4e00-\u9fff]")
VALID_LANGS = {"ja", "ko", "zh_hans", "zh_hant", "en"}

_cache = OrderedDict()
_series_lang = {}  # series -> pehchani hui language (Auto mode tez)
_series_vote = {}  # series -> [pichhle pages ki language]: 2 page ek jaise hon tab hi yaad rakho
_ocr_lock = asyncio.Lock()   # OCR/render ek time par ek; AI calls ek saath chal sakti hain
_nllb_lock = asyncio.Lock()  # GPU
MAX_CACHE = 64
MAX_CACHE_BYTES = 64 * 1024 * 1024
_reads = {}


def _remember_page(key, page):
    """Budget encoded images and seam patches once per shared page."""
    _cache[key] = page
    _cache.move_to_end(key)
    while len(_cache) > MAX_CACHE:
        _cache.popitem(last=False)
    used = 0
    seen = set()
    for k, item in reversed(list(_cache.items())):
        if id(item) in seen:
            continue
        size = len(item.get("image") or "") + sum(
            len(s.get("patch") or "") for s in item.get("spill") or ())
        if used + size > MAX_CACHE_BYTES:
            del _cache[k]
        else:
            used += size
            seen.add(id(item))


def _count(pattern, lines):
    return sum(len(pattern.findall(l["text"])) for l in lines)


async def _ocr(img, lang):
    try:
        return await recognize_lines(img, lang)
    except OcrLanguageMissing as e:
        # Windows mein Korean/Chinese pack nahi: PaddleOCR se pehchano
        if lang != "en" and paddle_ocr.available(lang):
            return await asyncio.to_thread(paddle_ocr.recognize, img, lang)
        print("[warn]", e)
        return None


async def detect_and_ocr(img):
    # Quick check: pehle Japanese, phir Korean. Mil gaya to turant return.
    ja = await _ocr(img, "ja") or []
    kana, han, latin = _count(KANA, ja), _count(HAN, ja), _count(LATIN, ja)
    # English page par Japanese OCR bhi kuch kana bana deta hai: Latin zyada ho to Japanese nahi
    if kana >= 5 and kana >= 0.15 * (kana + han) and kana + han > latin:
        return "ja", ja

    if latin < 20:  # bahut saara Latin = English, Korean OCR ki zaroorat nahi
        ko = await _ocr(img, "ko") or []
        # credits / website header par Korean OCR 2-4 jhoothe akshar bana deta hai: pakka saboot chahiye
        if _count(HANGUL, ko) >= 8 and _count(HANGUL, ko) > _count(LATIN, ko):
            return "ko", ko

    if han >= 3 and han > latin:
        zh = await _ocr(img, "zh_hans")
        if zh:
            return "zh_hans", zh

    en = await _ocr(img, "en")
    if en is None:
        raise RuntimeError("Koi OCR language pack nahi mila. INSTALL_OCR_LANGUAGES.bat chalao.")
    return "en", en


def _thick(box):
    return min(box[2] - box[0], box[3] - box[1])


def _fix_english(text):
    # In narrow comic lettering OCR can split the U in THROUGH into LI.
    text = re.sub(r"\b(thro)li(gh(?:out)?)\b",
                  lambda m: m[1] + ("U" if m[2].isupper() else "u") + m[2],
                  text, flags=re.I)
    text = re.sub(r"-\s+(?=[a-zA-Z])", "", text)
    if sum(c.isupper() for c in text) > sum(c.islower() for c in text):
        # ALL CAPS manga text -> normal case (NLLB isse better samajhta hai)
        text = text.lower()
        text = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), text)
        text = re.sub(r"\bi\b", "I", text)
    return text


def _center_in(box, outer, pad=6):
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return outer[0] - pad <= cx <= outer[2] + pad and outer[1] - pad <= cy <= outer[3] + pad


def _overlap_frac(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1, min(_area(a), _area(b)))


def _area(b):
    return max(1, (b[2] - b[0]) * (b[3] - b[1]))


def _letters(t):
    return len(re.findall(r"[A-Za-z]", t or ""))


def _latin_heavy(groups):
    t = "".join(g.get("text") or "" for g in groups)
    lat = len(re.findall(r"[A-Za-zＡ-Ｚａ-ｚ]", t))
    cjk = len(KANA.findall(t)) + len(HAN.findall(t))
    return lat >= 8 and lat > 2 * cjk


def _read_crop(crop, scale=1):
    if scale > 1:
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
    lines = [dict(line) for line in paddle_ocr.recognize(crop, "en") if _letters(line.get("text"))]
    for line in lines:
        line["box"] = tuple(round(v / scale) for v in line["box"])
    lines.sort(key=lambda line: (line["box"][1], line["box"][0]))
    text = _fix_english(" ".join(line["text"] for line in lines)) if lines else ""
    letters = sum(_letters(line["text"]) for line in lines)
    score = sum(_letters(line["text"]) * line["confidence"] for line in lines) / max(1, letters)
    return lines, text, score


def _reocr_paddle(img, groups):
    """Compare Windows and crop OCR. Limit expensive rescans per page."""
    if not paddle_ocr.available("en"):
        return
    retries = 3
    for g in groups:
        if g["kind"] != "bubble" or (g.get("lines") and all(
                line.get("_rescued") for line in g["lines"])):
            continue
        x0, y0, x1, y1 = [int(v) for v in g["box"]]
        x0, y0 = max(0, x0 - 8), max(0, y0 - 8)
        x1, y1 = min(img.width, x1 + 8), min(img.height, y1 + 8)
        if x1 - x0 < 16 or y1 - y0 < 12:
            continue
        try:
            crop = img.crop((x0, y0, x1, y1))
            ls, new, score = _read_crop(crop)
        except Exception as e:
            print("[reocr] paddle fail:", e)
            return
        old = g["text"] or ""
        junk = not old.strip() or "€" in old or not backup_api.clean(old)
        if junk and score < 0.8 and retries and max(crop.size) <= 768:
            retries -= 1
            try:
                alt = _read_crop(crop, 2)
                if alt[2] > score and _letters(alt[1]) >= 0.85 * _letters(new):
                    ls, new, score = alt
            except Exception as e:
                print("[reocr] upscale failed:", e)
        if not ls or score < (0.65 if junk else 0.8):
            continue
        if not junk and _letters(new) < _letters(old) * 0.85:
            continue
        for l in ls:
            b = l["box"]
            l["box"] = (b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0)
        ls.sort(key=lambda l: (l["box"][1], l["box"][0]))
        g["lines"] = ls
        g["text"] = new
        g["thickness"] = statistics.median([_thick(l["box"]) for l in ls])
        print(f"[reocr] {old[:30]!r} -> {g['text'][:40]!r}")


def _merge_same_bubble(groups, lang):
    """Ek bubble mein detector ne text ke do tukde diye (jaise alag font wali "WAS REALLY WORRIED!"):
    alag-alag render hone par doosra tukda chhota aur bubble ke kone mein aata. Paas wale tukde ek karo."""
    if lang in CJK_LANGS:
        return groups
    out = []
    for g in sorted(groups, key=lambda g: g["box"][1]):
        p = next((o for o in out if o["bbox"] and g["bbox"] == o["bbox"] and g["kind"] == "bubble"), None)
        gap = g["box"][1] - p["box"][3] if p else 0
        if p and gap < 4 * max(p["thickness"], g["thickness"]):
            b, c = p["box"], g["box"]
            p["box"] = (min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3]))
            p["lines"] = p["lines"] + g["lines"]
            p["text"] = " ".join(t for t in (p["text"], g["text"]) if t)
            p["thickness"] = statistics.median([_thick(l["box"]) for l in p["lines"]]) if p["lines"] else p["thickness"]
            continue
        out.append(g)
    return out


def _recover_bubbles(bubbles, regions, lines):
    """Recover missed text only inside detected bubbles with supporting OCR."""
    found = []
    for b in sorted(bubbles, key=_area):
        if any(_center_in(d["box"], b, pad=0) for d in regions + found):
            continue
        boxes = []
        for line in lines:
            box = line["box"]
            if not _center_in(box, b, pad=0) or _area(box) > _area(b):
                continue
            if _overlap_frac(box, b) < 0.85 or any(
                    _overlap_frac(box, d["box"]) > 0.5 for d in regions + found):
                continue
            text = str(line.get("text") or "")
            if len(re.findall(r"[^\W\d_]", text)) >= 2 or re.search(r"[ぁ-ヿ一-鿿가-힣]", text):
                boxes.append(box)
        if boxes:
            x0, y0, x1, y1 = zip(*boxes)
            found.append({"label": "text_bubble", "score": 0.0,
                          "box": (min(x0), min(y0), max(x1), max(y1))})
    return found


def _rescue_missing_dialogue(img, bubbles, regions, lines, top, height):
    """Retry outline-only English bubbles once, within the owning strip."""
    if not bubbles or not paddle_ocr.available("en"):
        return lines
    result = list(lines)
    covered = regions + _recover_bubbles(bubbles, regions, lines)
    attempts = 0
    for b in sorted(bubbles, key=_area):
        if not top <= (b[1] + b[3]) / 2 < top + height:
            continue
        if any(_center_in(d["box"], b, pad=0) for d in covered):
            continue
        x, y, right, bottom = map(int, b)
        x, y = max(0, x), max(0, y)
        w, h = min(img.width, right) - x, min(img.height, bottom) - y
        if min(w, h) < 24 or max(w, h) > 1536:
            continue
        crop = img.crop((x, y, x + w, y + h))
        interior = crop.crop((w // 5, h // 5, w - w // 5, h - h // 5))
        low, high = interior.convert("L").getextrema()
        if high - low < 45:
            continue
        attempts += 1
        covered.append({"box": b})
        try:
            reads, _, _ = _read_crop(crop, 2 if max(w, h) < 160 else 1)
        except Exception as exc:
            print("[bubble] crop OCR failed:", exc)
            break
        for line in reads:
            text = line["text"]
            if line["confidence"] < .8 or len(re.findall("[A-Za-z]", text)) < 2 or _credit(text):
                continue
            l, t, r, bottom = line["box"]
            if 0 <= l < r <= w and 0 <= t < bottom <= h:
                result.append(dict(line, box=(x + l, y + t, x + r, y + bottom), _rescued=True))
        if attempts == 3:
            break
    return result


def ml_groups(img, lines, lang, dets=None, allow_ja=True, strip=None):
    """ML detector se text regions; OCR lines unme baanto. Region ka OCR na mile to AI image se padhega."""
    dets = detector.detect(img) if dets is None else dets
    bubbles = [d["box"] for d in dets if d["label"] == "bubble"]
    # ek hi text ke kai (overlapping) boxes: sirf sabse pakka rakho
    keep = []
    for d in sorted((d for d in dets if d["label"] != "bubble"), key=lambda d: -d["score"]):
        b = d["box"]
        if any(_overlap_frac(b, k["box"]) > 0.6 for k in keep):
            continue
        keep.append(d)
    if lang == "en" and strip is not None:
        lines = _rescue_missing_dialogue(img, bubbles, keep, lines, *strip)
    dets = keep + _recover_bubbles(bubbles, keep, lines)
    if allow_ja or lang == "ja":  # language user ne chuni / sirf local AI: Japanese OCR se page ki bhasha mat badlo
        lang = _manga_ocr(img, dets, lines, lang)
    groups = []
    for d in dets:
        box = d["box"]
        mine = [l for l in lines if _center_in(l["box"], box)]
        sep = "" if lang in CJK_LANGS else " "
        if lang in CJK_LANGS and (box[3] - box[1]) > 1.3 * (box[2] - box[0]):
            mine.sort(key=lambda l: (-l["box"][2], l["box"][1]))
        else:
            mine.sort(key=lambda l: (l["box"][1], l["box"][0]))
        text = d.get("confirmed_sound") or sep.join(l["text"] for l in mine)
        if d.get("mocr"):  # Japanese: manga-ocr Windows OCR se kahin behtar (khada text, furigana)
            text = d["mocr"]
        if lang == "en" and text:
            text = _fix_english(text)
        # text ka bubble: jo bubble is text ke center ko sabse chhota gherta hai
        bbox = None
        if d["label"] == "text_bubble":
            cands = [b for b in bubbles if _center_in(box, b, pad=0)]
            if cands:
                # jude / chadhe hue bubbles: jisme text ka sabse bada hissa aata hai wahi (barabar ho to chhota)
                bbox = max(cands, key=lambda b: (round(_overlap_frac(box, b), 2), -_area(b)))
        th = statistics.median([_thick(l["box"]) for l in mine]) if mine else             max(16, min(40, min(box[2] - box[0], box[3] - box[1]) / 3))
        groups.append({"lines": mine, "text": text, "box": box, "bbox": bbox,
                       "confirmed_sound": bool(d.get("confirmed_sound")),
                       "repeat": bool(d.get("repeat")),
                       "speech": d["label"] == "text_bubble",
                       "kind": "bubble" if bbox else "free", "vertical": False, "thickness": th})
    if lang not in CJK_LANGS:
        # detector ke text box se chhooti OCR line (bubble ki beech wali line): warna na mitti na translate hoti.
        # jis bubble ke andar hai, usi ke group mein jodo
        used = {id(l) for g in groups for l in g["lines"]}
        for l in lines:
            if id(l) in used or not str(l.get("text", "")).strip():
                continue
            g = next((g for g in groups if g["bbox"] and _center_in(l["box"], g["bbox"], pad=0)), None)
            if g is None:
                continue
            g["lines"] = sorted(g["lines"] + [l], key=lambda x: (x["box"][1], x["box"][0]))
            b, c = g["box"], l["box"]
            g["box"] = (min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3]))
            g["text"] = _fix_english(" ".join(x["text"] for x in g["lines"])) if lang == "en" else \
                " ".join(x["text"] for x in g["lines"])
            used.add(id(l))
    groups = _merge_same_bubble(groups, lang)
    # padhne ka order: pehle panel (manga ke khaane), phir panel ke andar upar se neeche
    rtl = lang == "ja"
    try:
        panels = _panels(img, rtl)
    except Exception as e:
        print("[panels] fail:", e)
        panels = []

    def panel_of(g):
        b = g["box"]
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        for i, (x0, y0, x1, y1) in enumerate(panels):
            if x0 <= cx < x1 and y0 <= cy < y1:
                return i
        return len(panels)

    Hh = max((g["box"][3] for g in groups), default=1)
    band = max(1, Hh // 6)
    groups.sort(key=lambda g: (panel_of(g), g["box"][1] // band, -g["box"][2] if rtl else g["box"][0]))
    return groups, lang


def _panels(img, rtl=False):
    """Page ke panels padhne ke order mein (khaali patti / gutter par kaat-kaat ke, XY-cut).
    Sirf numpy, chhoti copy par: kuch milliseconds. Webtoon jaise ek hi lambe panel par ek hi rect milega."""
    import numpy as np
    W, H = img.size
    s = min(1.0, 600 / max(W, H))
    g = np.asarray(img.convert("L").resize((max(1, int(W * s)), max(1, int(H * s)))), dtype=np.uint8)
    # gutter: poori line lagbhag ek hi rang (safed ya kaali)
    light, dark = g > 225, g < 30
    min_gap = 3
    min_side = max(40, min(g.shape) // 8)

    def gaps(m, axis):
        # axis=1: har row ke liye; axis=0: har column ke liye
        full = (m.mean(axis=axis) > 0.97)
        runs, i, n = [], 0, len(full)
        while i < n:
            if full[i]:
                j = i
                while j < n and full[j]:
                    j += 1
                runs.append((i, j))
                i = j
            else:
                i += 1
        return [r for r in runs if r[1] - r[0] >= min_gap and r[0] > 0 and r[1] < n]

    def pieces(runs, n):
        out, start = [], 0
        for a, b in runs:
            if a > start:
                out.append((start, a))
            start = b
        if start < n:
            out.append((start, n))
        # asli panel kam se kam page ka ~1/8: chhota tukda (bubble ke andar ki safed jagah) bagal wale mein jodo
        merged = []
        for p in out:
            if merged and (p[1] - p[0] < min_side or merged[-1][1] - merged[-1][0] < min_side):
                merged[-1] = (merged[-1][0], p[1])
            else:
                merged.append(p)
        return merged

    res = []

    def cut(x0, y0, x1, y1, depth, horiz, flipped=False):
        sub_l, sub_d = light[y0:y1, x0:x1], dark[y0:y1, x0:x1]
        for m in (sub_l, sub_d):
            if horiz:
                ps = pieces(gaps(m, 1), y1 - y0)
                if len(ps) > 1:
                    for a, b in ps:
                        cut(x0, y0 + a, x1, y0 + b, depth + 1, False)
                    return
            else:
                ps = pieces(gaps(m, 0), x1 - x0)
                if len(ps) > 1:
                    for a, b in (reversed(ps) if rtl else ps):
                        cut(x0 + a, y0, x0 + b, y1, depth + 1, True)
                    return
        if depth < 8 and not flipped:
            # is disha mein kuch nahi mila: doosri disha ek baar try karo
            return cut(x0, y0, x1, y1, depth + 1, not horiz, True)
        res.append((x0, y0, x1, y1))

    cut(0, 0, g.shape[1], g.shape[0], 0, True)
    return [(int(x0 / s), int(y0 / s), int(x1 / s) + 1, int(y1 / s) + 1) for x0, y0, x1, y1 in res]


def _manga_ocr(img, dets, lines, lang):
    """Japanese page (ya aisa page jahan Windows OCR ko kuch khaas na mila): har text box manga-ocr se padho.
    d["mocr"] mein text rakhta hai. Return: language (manga-ocr ko kana mile to "ja")."""
    if not dets or not mangaocr.available():
        return lang
    latin = sum(len(LATIN.findall(l["text"])) for l in lines)
    if lang != "ja" and not (lang == "en" and latin < 15):
        return lang
    W, H = img.size
    crops = []
    for d in dets:
        x0, y0, x1, y1 = d["box"]
        crops.append(img.crop((max(0, x0 - 4), max(0, y0 - 4), min(W, x1 + 4), min(H, y1 + 4))))
    try:
        texts = mangaocr.read(crops)
    except Exception as e:
        print("[manga-ocr] fail:", e)
        return lang
    if lang != "ja":
        kana = sum(len(KANA.findall(t)) for t in texts)
        jp = kana + sum(len(HAN.findall(t)) for t in texts)
        lat = sum(len(re.findall(r"[A-Za-zＡ-Ｚａ-ｚ]", t)) for t in texts)
        # moti English font ko manga-ocr "BUTTHEPEOPし日WANT..." padhta hai: do-chaar kana se page Japanese nahi
        if kana < 5 or lat > jp:
            return lang  # Japanese nahi hai
    for d, t in zip(dets, texts):
        d["mocr"] = t if (KANA.search(t) or HAN.search(t)) else ""
    print(f"[manga-ocr] {len(texts)} box(es) padhe")
    return "ja"


# ---------- disk cache (server band hone par bhi yaad) ----------
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
CACHE_VERSION = "v9"


def _disk_get(key, follow=True, editing=False):
    if not re.fullmatch(r"[\w.-]+", key):
        return None
    path = os.path.join(CACHE_DIR, key + ".json")
    try:
        compressed = key.startswith("p_")
        with (gzip.open(path + ".gz", "rt", encoding="utf-8") if compressed
              else open(path, encoding="utf-8")) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        if "page_key" in data:
            if editing and not follow:
                return data
            return _disk_get(data["page_key"], False, editing) if follow else None
        if not editing:
            data.pop("_editor", None)
        return data
    except Exception:
        return None


def _disk_put(key, result):
    if not re.fullmatch(r"[\w.-]+", key):
        return False
    for delay in (0, .05, .2, .5):
        if delay:
            time.sleep(delay)
        try:
            _atomic_write(key, result)
            return True
        except PermissionError as exc:
            error = exc
        except (OSError, TypeError, ValueError) as exc:
            error = exc
            break
    print("[cache] save fail:", error)
    return False


def _atomic_write(key, result):
    compressed = key.startswith("p_")
    path = os.path.join(CACHE_DIR, key + (".json.gz" if compressed else ".json"))
    tmp = None
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=CACHE_DIR, delete=False) as f:
            tmp = f.name
            payload = json.dumps(result, separators=(",", ":")).encode()
            if compressed:
                with gzip.GzipFile(fileobj=f, mode="wb", compresslevel=2) as stream:
                    stream.write(payload)
            else:
                f.write(payload)
        from cache_tools import write_lock
        with write_lock:
            os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
_debug_n = [0]


def save_debug(img, out):
    # aakhri 40 pages ka original + translated (gadbad dekhne ke liye)
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        _debug_n[0] = (_debug_n[0] % 40) + 1
        n = _debug_n[0]
        img.save(os.path.join(DEBUG_DIR, f"{n:02d}_in.jpg"), quality=85)
        out.save(os.path.join(DEBUG_DIR, f"{n:02d}_out.jpg"), quality=85)
        print(f"    [debug] {n:02d}")
    except Exception as e:
        print("[debug] save fail:", e)


async def _detect_lang(img, dets):
    """Language sirf bubbles ke andar ke text se pehchano: art ke upar ke SFX (jaise English manhwa mein
    Korean 쿠웅) ko Japanese OCR Chinese akshar padh leta tha aur poora page Chinese maan liya jaata tha."""
    boxes = [d["box"] for d in dets if d["label"] == "text_bubble"]
    if not boxes:
        return await detect_and_ocr(img)
    W, H = img.size
    only = Image.new("RGB", img.size, (255, 255, 255))
    for x0, y0, x1, y1 in boxes:
        b = (max(0, int(x0) - 6), max(0, int(y0) - 6), min(W, int(x1) + 6), min(H, int(y1) + 6))
        only.paste(img.crop(b), b[:2])
    lang, _ = await detect_and_ocr(only)
    return lang, (await _ocr(img, lang) or [])  # asli lines poore page se (art ka text bhi)


def _variant(lang_choice, sfx):
    """SFX band wale pages alag save hote hain: switch badalne par galat page cache se na aaye."""
    return lang_choice if sfx else lang_choice + "-nosfx"


def _url_key(url, lang_choice):
    return "u" + hashlib.md5(url.encode("utf-8", "ignore")).hexdigest() + "_" + lang_choice + "_" + CACHE_VERSION


def _refresh_glow(page):
    """Refresh old bubble pixels from the saved original without OCR or a provider."""
    import numpy as np
    from render import _bubble_glow
    e = page["_editor"]
    w,h,top,*_ = e["geometry"]
    bubbles_only = all(g.get("kind") == "bubble" and g.get("bbox") for g in e["groups"])
    pairs = [(g,s) for g,s in zip(e["groups"], e["lines"])
             if s and "\x01" not in s and g.get("bbox") and
             (bubbles_only or top <= g["bbox"][1] < g["bbox"][3] <= top+h)]
    if not pairs:
        return None
    src = _restore_editor_image(page)
    orig = np.asarray(src)
    pairs = [(g,s) for g,s in pairs if _bubble_glow(orig, g) is not None]
    if not pairs:
        return None
    if bubbles_only:
        hits = set()
        refreshed = _render_page(src, e["groups"], e["lines"], erase_ml(src, e["groups"]),
                                 page["lang"], page["provider"], *e["geometry"], editing=True,
                                 glow_hits=hits)
        if (not hits or refreshed["_editor"]["lines"] != e["lines"] or
                any("Text did not fit" in reasons for reasons in refreshed["_editor"]["review"].values())):
            return None
        result = dict(page)
        result.pop("spill", None)
        result.pop("ctx", None)
        result.update(refreshed)
        result["_editor"] = {**e, **refreshed["_editor"], "marks": e["marks"]}
        return result
    groups, lines = map(list, zip(*pairs))
    pre = erase_ml(src, groups)
    hits = set()
    rendered = render_ml(src, groups, lines, pre=pre, glow_hits=hits)
    if not hits:
        return None
    base = Image.open(io.BytesIO(base64.b64decode(page["image"]))).convert("RGB")
    for i in hits:
        _,_,mask,x,y,*_ = pre[2][i]
        region = (x,y,x+mask.shape[1],y+mask.shape[0])
        base.paste(rendered.crop(region), (x,y-top), Image.fromarray((mask != 0).astype("uint8")*255))
    original = src.crop((0,top,w,top+h))
    r,g,b = ImageChops.difference(original, base).split()
    changed = ImageChops.lighter(ImageChops.lighter(r,g),b).point(lambda v: 255 if v else 0)
    undo = src.copy()
    undo.paste((0,0,0), (0,top,w,top+h), ImageChops.invert(changed))
    editor = dict(e, glow_version=1, undo=_b64png(undo), mask=_b64png(changed.convert("1")))
    return dict(page, image=_b64png(base), revision=os.urandom(12).hex(), _editor=editor)


def _read_pixel_page(key):
    page = _disk_get(key, editing=True)
    if not page:
        return page
    editor = page.get("_editor") or {}
    if editor.get("groups") and not editor.get("glow_version"):
        try:
            updated = _refresh_glow(page)
            if updated and _disk_put(key, updated):
                page = updated
        except Exception as exc:
            print("[glow] kept saved translation:", type(exc).__name__)
    page.pop("_editor", None)
    return page


async def _read_page(key):
    # Resolve URL pointers through the same memory cache as pixel requests.
    if key.startswith("u"):
        disk = await asyncio.to_thread(_disk_get, key, follow=False, editing=True)
        if disk and "page_key" in disk:
            target = disk["page_key"]
            if not isinstance(target, str) or target.startswith("u"):
                return None
            disk = await _cached(target)
        elif disk:
            disk.pop("_editor", None)
    elif key.startswith("p_"):
        async with _write_lock(key):
            disk = await asyncio.to_thread(_read_pixel_page, key)
    else:
        disk = await asyncio.to_thread(_disk_get, key)
    if key in _cache:
        return _cache[key]
    if disk:
        _remember_page(key, disk)
    return disk


async def _cached(key):
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    task = _reads.get(key)
    if task is None:
        task = asyncio.create_task(_read_page(key))
        _reads[key] = task
        task.add_done_callback(lambda done: _reads.pop(key, None))
    return await asyncio.shield(task)


async def url_cached(url, lang_choice="Auto", sfx=True):
    """Isi image URL ka translation pehle ho chuka (jaise agla chapter pehle se)? Download bhi nahi karna padta."""
    hit = await _cached(_url_key(url, _variant(lang_choice, sfx))) if url else None
    if hit:
        print("[cache] URL se mila (pehle se translate)")
        llm.usage_bump("cached")
    return hit


_inflight = {}  # key -> Future: ek hi page do baar aaye (prefetch + asli) to ek hi baar translate
_raw_jobs = {}
_pixel_keys = OrderedDict()  # small digest pairs only, never retain decoded images
_page_writes = [asyncio.Lock() for _ in range(32)]


def _write_lock(key):
    # Keep edits atomic with fresh renders without blocking unrelated chapters.
    return _page_writes[hash(key) % len(_page_writes)]


def needs_edges(hit, prev, next_):
    missing = hit.get("missing_edges", ())
    return bool((prev and (hit.get("no_text") or "prev" in missing)) or
                (next_ and (hit.get("no_text") or "next" in missing)))


def _cacheable(result):
    """Keep completed pages from every translator. Retry failures."""
    return result.get("provider") != "skip" and not result.get("error")


async def _save_url(ukey, key, result):
    if ukey and (result.get("image") or result.get("no_text")) and _cacheable(result):
        _remember_page(ukey, result)
        # A locked page file must not leave a pointer to missing or stale data.
        if result.get("save_failed"):
            fallback = {k: v for k, v in result.items() if k != "save_failed"}
            return await asyncio.to_thread(_disk_put, ukey, fallback)
        return await asyncio.to_thread(_disk_put, ukey, {"page_key": key})
    return False


def _decode_page(raw):
    # Match identical pixels across CDN URLs and lossless re-encodings.
    with Image.open(io.BytesIO(raw)) as source:
        img = source.convert("RGB")
    digest = hashlib.sha256(str(img.size).encode())
    for y in range(0, img.height, 512):
        digest.update(img.crop((0, y, img.width, min(y + 512, img.height))).tobytes())
    return img, "p_" + digest.hexdigest()


def _request_key(raw, lang_choice, prev_raws, next_raws):
    suffix = "_" + lang_choice + "_" + CACHE_VERSION
    if prev_raws or next_raws:  # padosi tukdon ke saath: kata bubble poora
        h = hashlib.md5()
        for r in (prev_raws or []) + [b"|"] + (next_raws or []):
            h.update(hashlib.md5(r).digest())
        suffix += "_n" + h.hexdigest()[:12]
    return hashlib.sha256(raw).digest(), suffix


async def translate_page(raw, lang_choice="Auto", page_url="", fast=False, url="", fresh=False,
                         prev_raws=None, next_raws=None, backup=False, sfx=True):
    saved_as = _variant(lang_choice, sfx)
    digest, suffix = await asyncio.to_thread(_request_key, raw, saved_as, prev_raws, next_raws)
    # Explicit retries bypass saved results, but identical concurrent clicks
    # in the same chapter should start only one new translation.
    job_key = (digest, suffix, page_url, fast, backup) if fresh else (digest, suffix)
    args = (raw, digest, suffix, lang_choice, page_url, fast, fresh, prev_raws, next_raws, backup, sfx)
    task = _raw_jobs.get(job_key)
    if task is None:
        task = asyncio.create_task(_resolve_page(*args))
        _raw_jobs[job_key] = task

        def finished(done):
            _raw_jobs.pop(job_key, None)
            if not done.cancelled():
                done.exception()  # all callers may have navigated away

        task.add_done_callback(finished)
    key, result = await asyncio.shield(task)
    ukey = _url_key(url, saved_as) if url else None
    await _save_url(ukey, key, result)
    return result


async def _resolve_page(raw, digest, suffix, lang_choice, page_url, fast, fresh,
                        prev_raws, next_raws, backup, sfx=True):
    pixel_key = _pixel_keys.get(digest)
    img = None
    if pixel_key is None or fresh:
        img, pixel_key = await asyncio.to_thread(_decode_page, raw)
        _pixel_keys[digest] = pixel_key
        if len(_pixel_keys) > 1024:
            _pixel_keys.popitem(last=False)
    _pixel_keys.move_to_end(digest)
    key = pixel_key + suffix
    if not fresh:
        hit = await _cached(key)
        hit_key = key
        if not hit:
            hit_key = hashlib.md5(raw).hexdigest() + suffix
            hit = await _cached(hit_key)
            if not hit and key in _cache:
                hit, hit_key = _cache[key], key
        if hit:
            del img
            llm.usage_bump("cached")
            return hit_key, hit
        if key in _inflight:
            del img
            hit = await asyncio.shield(_inflight[key])
            return key, hit
    fut = asyncio.get_running_loop().create_future()
    _inflight[key] = fut
    try:
        if img is None:
            img, _ = await asyncio.to_thread(_decode_page, raw)
        result = await _translate_page(img, lang_choice, page_url, fast, prev_raws, next_raws, backup, sfx)
        if _cacheable(result):
            async with _write_lock(key):
                await _store_page(key, result)
        if not fut.done():
            fut.set_result(result)
    except BaseException as e:
        if not fut.done():
            fut.set_exception(e)
            fut.exception()
        raise
    finally:
        if _inflight.get(key) is fut:
            _inflight.pop(key, None)
    return key, result


async def _store_page(key, result):
    if result.get("image") or result.get("no_text"):
        if not await asyncio.to_thread(_disk_put, key, result):
            result["save_failed"] = True
    result.pop("_editor", None)
    _remember_page(key, result)


def _restore_editor_image(page):
    data = page["_editor"]
    w, h, top, bottom, _, _ = data["geometry"]
    def decode(encoded):
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as im:
            return im.copy()
    original = decode(data["undo"])
    base = decode(page["image"])
    base.paste(original.crop((0, top, w, top + h)), (0, 0), decode(data["mask"]))
    original.paste(base, (0, top))
    return original


def _editor_key(ukey):
    ref = _disk_get(ukey, follow=False, editing=True)
    return (ref or {}).get("page_key", ukey)


def _edit_sync(key, revision, changes):
    page = _disk_get(key, follow=False, editing=True)
    if not page or "_editor" not in page:
        return {"error": "No editable text saved. Translate this page again first."}
    if page.get("revision") != revision:
        return {"error": "The saved page changed. Reload the chapter before editing."}
    data = page["_editor"]
    groups, lines = data["groups"], data["lines"]
    if not changes:
        items = []
        for i, (g, line) in enumerate(zip(groups, lines)):
            item = {"source": g["text"], "hi": llm.strip_marks(line)}
            flags = data.get("review", {}).get(str(i), [])
            if flags:
                # Existing Firefox builds display source as a plain-text label.
                item.update(original=g["text"], warnings=flags)
                item["source"] = "⚠ " + ", ".join(flags) + " — " + (g["text"] or "Unreadable source")
            items.append(item)
        return {"lines": items}
    marks = data["marks"]
    cleared = set(data.get("cleared", []))
    for index, value in changes.items():
        if not 0 <= index < len(lines) or len(value) > 500 or any(ord(c) < 32 for c in value):
            return {"error": "Invalid correction. Use up to 500 characters per bubble."}
        lines[index] = marks[index] + value.strip() if value.strip() else ""
        if lines[index]:
            cleared.discard(index)
        else:
            cleared.add(index)
    img = _restore_editor_image(page)
    result = _render_page(img, groups, lines, erase_ml(img, groups), page["lang"],
                          page["provider"], *data["geometry"], editing=True)
    result["_editor"]["marks"] = marks
    result["_editor"]["cleared"] = sorted(cleared)
    for index in cleared:
        result["_editor"].get("review", {}).pop(str(index), None)
    if page.get("missing_edges"):
        result["missing_edges"] = page["missing_edges"]
    result["edited"] = True
    if not _disk_put(key, result):
        return {"error": "Save failed. Your previous translation is unchanged."}
    result.pop("_editor")
    return result


def _page_head(key):
    """Ek page ki saari files (language, SFX, padosi tukde) ka saanjha hissa."""
    parts = key.split("_")
    return "_".join(parts[:2]) if parts[0] == "p" else parts[0]


def _forget_files(urls):
    from cache_tools import _name, write_lock
    lookups = {"u" + hashlib.md5(u.encode("utf-8", "ignore")).hexdigest() for u in urls}
    try:
        names = [n for n in os.listdir(CACHE_DIR) if _name.fullmatch(n)]
    except FileNotFoundError:
        names = []
    heads, found = set(lookups), set()
    for name in names:
        head = _page_head(name.split(".")[0])
        if head in lookups:
            found.add(head)
            page = _disk_get(name.split(".")[0], follow=False, editing=True) or {}
            if isinstance(page.get("page_key"), str):
                heads.add(_page_head(page["page_key"]))
    freed = failed = 0
    for name in names:
        if _page_head(name.split(".")[0]) not in heads:
            continue
        path = os.path.join(CACHE_DIR, name)
        try:
            with write_lock:
                size = os.path.getsize(path)
                os.unlink(path)
            freed += size
        except FileNotFoundError:
            pass
        except OSError:
            failed += 1
    return heads, found, freed, failed


async def forget_pages(urls):
    """Sirf in images ka saved translation hatao (disk + RAM). Baaki chapters waise hi rehte hain."""
    heads, found, freed, failed = await asyncio.to_thread(_forget_files, urls)
    hit = {id(v) for k, v in _cache.items() if _page_head(k) in heads}
    for key, value in list(_cache.items()):
        if _page_head(key) in heads or id(value) in hit:
            if key.startswith("u") and _page_head(key) in heads:
                found.add(_page_head(key))
            del _cache[key]
    print(f"[cache] {len(found)} page hataye, {freed // 1024} KB")
    return {"pages": len(found), "bytes": freed, "failed": failed}


async def edit_page(url, lang, revision, changes, sfx=True):
    key = await asyncio.to_thread(_editor_key, _url_key(url, _variant(lang, sfx)))
    async with _write_lock(key):
        result = await asyncio.to_thread(_edit_sync, key, revision, changes)
        if result.get("edited"):
            for key, value in list(_cache.items()):
                if value.get("revision") == revision:
                    _remember_page(key, result)
        return result


async def _box_group(img, box, lang):
    """Reader ne jo box banaya uske andar ka text + bubble. box stitched image ke pixels mein."""
    x0, y0, x1, y1 = box
    mx, my = int((x1 - x0) * .6) + 24, int((y1 - y0) * .6) + 24
    ax, ay = max(0, x0 - mx), max(0, y0 - my)
    area = img.crop((ax, ay, min(img.width, x1 + mx), min(img.height, y1 + my)))
    # baaki sab safed: padosi bubble ke shabd is box mein na aayein
    only = Image.new("RGB", area.size, "white")
    only.paste(img.crop(box), (x0 - ax, y0 - ay))
    async with _ocr_lock:
        dets = await asyncio.to_thread(detector.detect, area, .12)
        if lang == "ja" and mangaocr.available():
            text = (await asyncio.to_thread(mangaocr.read, [img.crop(box)]))[0]
            lines = []
        else:
            if lang != "en" and paddle_ocr.available(lang):
                lines = await asyncio.to_thread(paddle_ocr.recognize, only, lang) or []
            else:
                lines = await _ocr(only, lang) or []
            text = None
    def page_box(b):
        return (int(b[0]) + ax, int(b[1]) + ay, int(b[2]) + ax, int(b[3]) + ay)
    lines = sorted((dict(l, box=page_box(l["box"])) for l in lines), key=lambda l: (l["box"][1], l["box"][0]))
    if text is None:
        text = ("" if lang in CJK_LANGS else " ").join(l["text"] for l in lines)
        if lang == "en" and text:
            text = _fix_english(text)
    # tight text box: detector ka text jo box ke andar hai, warna OCR lines, warna poora box
    inside = [page_box(d["box"]) for d in dets if d["label"] != "bubble"
              and _overlap_frac(page_box(d["box"]), box) > .7] or [l["box"] for l in lines]
    tight = (max(x0, min(b[0] for b in inside)), max(y0, min(b[1] for b in inside)),
             min(x1, max(b[2] for b in inside)), min(y1, max(b[3] for b in inside))) if inside else box
    if tight[2] - tight[0] < 8 or tight[3] - tight[1] < 8:
        tight = box
    bubbles = [page_box(d["box"]) for d in dets if d["label"] == "bubble"]
    bubbles = [b for b in bubbles if _center_in(tight, b, pad=0) and _overlap_frac(tight, b) > .8]
    bbox = min(bubbles, key=_area) if bubbles else None
    thick = statistics.median([_thick(l["box"]) for l in lines]) if lines else \
        max(16, min(40, min(tight[2] - tight[0], tight[3] - tight[1]) / 3))
    group = {"lines": lines, "text": text, "box": tight, "bbox": bbox, "kind": "bubble" if bbox else "free",
             "vertical": False, "thickness": thick}
    if lang == "en":
        # crop OCR sirf bubble par chalta hai: reader ne khud chuna hai, isliye yahan hamesha
        probe = dict(group, kind="bubble")
        async with _ocr_lock:
            await asyncio.to_thread(_reocr_paddle, img, [probe])
        group.update(text=probe["text"], lines=probe["lines"], thickness=probe["thickness"])
    return group


async def translate_box(url, lang_choice, sfx, revision, box, raw=None, page_url="", fast=False):
    """Chhoota hua text: reader ke box ko saved page mein jodo. Baaki bubbles waise hi rehte hain."""
    saved_as = _variant(lang_choice, sfx)
    ukey = _url_key(url, saved_as)
    key = await asyncio.to_thread(_editor_key, ukey)
    page = await asyncio.to_thread(_disk_get, key, False, True)
    data = (page or {}).get("_editor")
    if data:
        if page.get("revision") != revision:
            return {"error": "The saved page changed. Reload the chapter and try again."}
        img = await asyncio.to_thread(_restore_editor_image, page)
        groups, hindi, marks = list(data["groups"]), list(data["lines"]), list(data["marks"])
        geometry, cleared = data["geometry"], set(data.get("cleared", []))
        lang = page.get("lang")
    else:
        if not raw:
            return {"error": "Could not get the original image. Use Translate this page again first."}
        img, pixel_key = await asyncio.to_thread(_decode_page, raw)
        key = pixel_key + "_" + saved_as + "_" + CACHE_VERSION
        page, groups, hindi, marks, cleared = None, [], [], [], set()
        geometry, lang = [img.width, img.height, 0, 0, 0, 0], ""
    own_w, own_h, top = geometry[:3]
    x0, y0, x1, y1 = box
    x0, x1 = max(0, min(x0, own_w)), max(0, min(x1, own_w))
    y0, y1 = max(0, min(y0, own_h)), max(0, min(y1, own_h))
    if x1 - x0 < 16 or y1 - y0 < 12:
        return {"error": "The box is too small. Draw it around the whole text."}
    if lang_choice in VALID_LANGS:
        lang = lang_choice
    lang = lang or _series_lang.get(llm.series_key(page_url)) or "en"
    box = (x0, y0 + top, x1, y1 + top)
    group = await _box_group(img, box, lang)
    ai = await llm.translate_with_llm(img, [group], lang, page_url, fast)
    line = ai[0][0] if ai and ai[0] else ""
    if lang == "en":
        line = _sound_fallback(group, line or "")
    if not llm.strip_marks(line).strip():
        if not ai and llm.PREFS.get("gemini", True) and llm.gemini_busy_recent():
            return {"error": "Google AI is busy. Try again in a minute."}
        return {"error": "Could not read or translate this text. Turn Gemini on and draw the box again."}
    # usi jagah ka purana (galat / adhoora) text naye se badlo
    keep = [i for i, g in enumerate(groups) if _overlap_frac(g["box"], box) < .5]
    cleared = {n for n, i in enumerate(keep) if i in cleared}
    groups = [groups[i] for i in keep] + [group]
    hindi = [hindi[i] for i in keep] + [line]
    marks = [marks[i] for i in keep] + [re.match(r"^(?:\x02[\x10-\x1f])?\x01?", line).group()]
    provider = ai[1] if ai else (page or {}).get("provider", "local")
    result = await asyncio.to_thread(
        lambda: _render_page(img, groups, hindi, erase_ml(img, groups), lang, provider, *geometry, editing=True))
    result["_editor"]["marks"] = marks
    result["_editor"]["cleared"] = sorted(cleared)
    for index in cleared:
        result["_editor"].get("review", {}).pop(str(index), None)
    if page and page.get("missing_edges"):
        result["missing_edges"] = page["missing_edges"]
    result["edited"] = True
    async with _write_lock(key):
        if page:
            now = await asyncio.to_thread(_disk_get, key, False, True)
            if not now or now.get("revision") != revision:
                return {"error": "The saved page changed. Reload the chapter and try again."}
        if not await asyncio.to_thread(_disk_put, key, result):
            return {"error": "Save failed. Your previous translation is unchanged."}
        result.pop("_editor")
        for k, value in list(_cache.items()):
            if k == key or (page and value.get("revision") == revision):
                _remember_page(k, result)
    await _save_url(ukey, key, result)
    print(f"[box] {group['text'][:60]!r} -> {llm.strip_marks(line)}")
    return dict(result, hi=llm.strip_marks(line))


SEAM_CTX = 500  # padosi page ka kitna hissa saath jode (px, is page ki chaudai par)


def _encode_strip(img, top, height):
    return _b64png(img.crop((0, top, img.width, top + height)))


def _b64png(im):
    buf = io.BytesIO()
    im.save(buf, format="PNG", compress_level=1)
    return base64.b64encode(buf.getvalue()).decode()


def _stitch(img, prev_raws, next_raws, limits=(SEAM_CTX, SEAM_CTX)):
    """Webtoon: site ne lambi image ko tukdon mein kaata, bubble do tukdon mein bat jaata hai.
    Upar wale tukdon ka neeche ka hissa + ye page + neeche walon ka upar ka hissa jodo.
    prev_raws / next_raws: paas wala pehle. Lautao (image, L, R, kitne upar wale, kitne neeche wale)."""
    W, h = img.size

    def chain(raws, limit):
        out, tot = [], 0
        for raw in raws or []:
            try:
                n = Image.open(io.BytesIO(raw)).convert("RGB")
            except Exception:
                break
            if abs(n.width - W) > 0.15 * W:  # alag chaudai: ek hi patti ke tukde nahi
                break
            if n.width != W:
                n = n.resize((W, max(1, round(n.height * W / n.width))))
            out.append(n)
            tot += n.height
            if tot >= limit:
                break
        return out, tot

    prev, pt = chain(prev_raws, limits[0])
    nxt, nt = chain(next_raws, limits[1])
    L, R = min(limits[0], pt), min(limits[1], nt)
    if not L and not R:
        return img, 0, 0, 0, 0
    out = Image.new("RGB", (W, L + h + R))
    y = L - pt  # upar wale tukde: sirf aakhri L px dikhein
    for part in reversed(prev):
        out.paste(part, (0, y))
        y += part.height
    out.paste(img, (0, L))
    y = L + h
    for part in nxt:
        out.paste(part, (0, y))
        y += part.height
    return out, L, R, len(prev), len(nxt)


def _region(g):
    return g.get("bbox") or g["box"]


def _owned_groups(groups, top, height):
    # Use the whole bubble centre, even when the text sits on another strip.
    owned = []
    for group in groups:
        _, y0, _, y1 = _region(group)
        if top <= (y0 + y1) / 2 < top + height:
            owned.append(group)
    return owned


def _expand_seam(page, stitched, dets, prev_raws, next_raws):
    """Extend only detections crossing the page seam and reaching the crop edge."""
    img, top, bottom, _, _ = stitched
    edges = []
    for d in dets:
        _, y, _, end = d["box"]
        edges.append((top == SEAM_CTX and y <= 16 and end > top,
                      bottom == SEAM_CTX and end >= img.height - 16 and y < top + page.height))
    limits = tuple(1000 if any(e[i] for e in edges) else SEAM_CTX for i in (0, 1))
    if max(limits) == SEAM_CTX:
        return stitched, dets
    wider = _stitch(page, prev_raws, next_raws, limits)
    big, new_top, new_bottom, _, _ = wider
    shift = new_top - top
    if not shift and new_bottom == bottom:
        return stitched, dets
    candidates = detector.detect(big)
    updated, changed = [], False
    for d, (up, down) in zip(dets, edges):
        x, y, right, end = d["box"]
        box = (x, y + shift, right, end + shift)
        matches = []
        if (up and shift) or (down and new_bottom > bottom):
            for c in candidates:
                a, b, r, z = c["box"]
                if c["label"] != d["label"] or not ((up and b < box[1] - 4) or
                                                     (down and z > box[3] + 4)):
                    continue
                overlap = max(0, min(right, r) - max(x, a))
                vertical = min(box[3], z) - max(box[1], b)
                if overlap >= .7 * max(right - x, r - a) and vertical >= .85 * (end - y):
                    matches.append(c)
        if matches:
            updated.append(max(matches, key=lambda c: c["score"]))
            changed = True
        else:
            updated.append(dict(d, box=box))
    return (wider, updated) if changed else (stitched, dets)


_SOUNDS = {"TAK": "टक!", "TAT": "टप!", "HALT": "रुक!", "SWISH": "स्विश!",
           "HOP": "फुदक!", "BURP": "डकार!", "FLINCH": "चौंक!",
           "BZZT": "भन्न!", "MUMBLE": "बड़बड़!",
           "FWOOSH": "फूँऽ!", "FWISH": "स्विश!",
           "CLACK": "खटाक!", "THUNK": "धप्प!", "KLANG": "टनन्!", "SLAM": "धड़ाम!",
           "TAP": "टप!", "THWUMP": "धप्प!", "CRACK": "कड़ाक!", "RUMBLE": "गड़गड़!",
           "CRASH": "धड़ाम!", "AAHRUUHAAA": "आऽऽहूँऽऽ!",
           "DRIP": "टप!", "CLICK": "क्लिक!", "STRUGGLE": "छटपट!",
           "BOOM": "धड़ाम!", "BANG": "धाँय!", "THUD": "धप्प!", "WHAM": "धड़ाम!",
           "WHOOSH": "फूँऽ!", "SPLASH": "छपाक!", "CLANG": "टनन्!", "SMACK": "चटाक!",
           "SWOOSH": "सर्र!", "BEEP": "बीप!", "DING": "टिंग!", "THUMP": "धप!",
           "CLINK": "खनक!", "RUMBLING": "गड़गड़!", "BUZZ": "भन्न!", "KNOCK": "खट!",
           "KABOOM": "धड़ाम!", "KERPLUNK": "छपाक!", "RATTLE": "खड़खड़!",
           "RUSTLE": "सरसर!", "CREAK": "चर्र!", "THWACK": "चटाक!", "CLATTER": "खटर-पटर!"}


def _sound_beats(text):
    """Allow spaced lettering or up to four repeats of one known sound."""
    word = re.sub(r"^SFX\s*[:：-]\s*", "", (text or "").strip().upper()).rstrip("!.…")
    if not word or len(word) > 96:
        return ()
    if re.fullmatch(r"A{2,}H+R+U{2,}[\s-]*H+A{2,}H?", word):
        return ("AAHRUUHAAA",)
    if re.fullmatch(r"[A-Z](?:[\s-]+[A-Z]){2,15}", word):
        word = re.sub(r"[\s-]", "", word)
    repeat = re.fullmatch(r"([A-Z]{3,16}?)\1{1,3}", word)
    if repeat and repeat[1] in _SOUNDS:
        return (repeat[1],) * (len(word) // len(repeat[1]))
    parts = re.split(r"[\s!.,…–—-]+", word)
    if len(parts) > 4:
        return ()
    beats = tuple(_single_sound(part) for part in parts)
    return beats if beats[0] and len(set(beats)) == 1 else ()


def _cry(text):
    return bool(re.fullmatch(r"UGH[,\s]+AH[!.…]*", (text or "").strip().upper()))


def _fragmented_sound(text):
    """Candidate only. A split read must agree with a normal OCR read."""
    token = unicodedata.normalize("NFKC", text or "").strip().rstrip("!.…")
    if not re.fullmatch(r"[A-Z]{1,6}(?:[\s‐‑–—-]+[A-Z]{1,6}){1,3}", token):
        return ()
    joined = re.sub("[^A-Z]", "", token)
    return (joined,) if joined in _SOUNDS else ()


def _retry_sound(crop):
    try:
        reads = paddle_ocr.english_sound_reads(crop)
    except Exception:
        return ""
    votes = {}
    direct = set()
    for word, score in reads:
        beats = _sound_beats(unicodedata.normalize("NFKC", word or ""))
        if beats and score >= .86:
            direct.add(beats)
        elif not beats:
            beats = _fragmented_sound(word)
        if beats and score >= .86:
            votes.setdefault(beats, []).append(score)
    if len(votes) != 1:
        return ""
    beats, scores = next(iter(votes.items()))
    return " ".join(beats) if beats in direct and len(scores) >= 2 and max(scores) >= .94 else ""


def _join_seam_sounds(img, groups, seams):
    """Join two known sound fragments only after a whole-crop OCR consensus."""
    for seam in seams:
        fragments = []
        for g in groups:
            if not _artwork(g) or g.get("confirmed_sound"):
                continue
            text = unicodedata.normalize("NFKC", g.get("text") or "").strip().rstrip("!.…")
            if re.fullmatch("[A-Z]{1,7}", text) and not _sound_key(text):
                fragments.append((g,text))
        pairs = []
        for upper,head in fragments:
            x,y,r,b = upper["box"]
            if abs(b-seam) > 14 or y >= seam-8:
                continue
            for lower,tail in fragments:
                l,t,u,v = lower["box"]
                if abs(t-seam) > 14 or v <= seam+8 or abs(t-b) > 18:
                    continue
                word = head+tail
                box = (min(x,l),y,max(r,u),v)
                if (word not in _SOUNDS or min(r,u)-max(x,l) < .45*min(r-x,u-l)
                        or not _sound_shape(box[2]-box[0],v-y)):
                    continue
                if any(g is not upper and g is not lower and _overlap_frac(g["box"],box) > .1
                       for g in groups):
                    continue
                pairs.append((upper,lower,word,box))
        if len(pairs) != 1 or not paddle_ocr.available("en"):
            continue
        upper,lower,word,box = pairs[0]
        if _retry_sound(img.crop(box)) != word:
            continue
        merged = dict(upper, box=box, text=word, confirmed_sound=True,
                      lines=upper.get("lines", []) + lower.get("lines", []))
        groups = [merged if g is upper else g for g in groups if g is not lower]
    return groups


def _recover_repeats(img, keep, weak):
    """Use a verified effect as a template for weak boxes on this page."""
    remaining = 5
    for seed in sorted(keep.copy(), key=lambda d: not d.get("confirmed_sound")):
        if seed["label"] != "text_free":
            continue
        x, y, r, b = seed["box"]
        w, h = r-x, b-y
        if not _sound_shape(w, h):
            continue
        key = seed.get("confirmed_sound")
        widths = [w]
        for d in weak:
            a, t, c, u = d["box"]
            if not (.7*h <= u-t <= 1.4*h and .38*w <= c-a <= 1.4*w):
                continue
            # A detector can return only the first letter of a repeated effect.
            partial = c-a < .7*w
            if partial:
                c = min(img.width, a+round(statistics.median(widths)))
                u = min(img.height, t+h)
            box = (a,t,c,u)
            if c-a < .7*w or any(_overlap_frac(box, k["box"]) > .15 or
                                 _overlap_frac(k["box"], box) > .15 for k in keep):
                continue
            if not remaining or not paddle_ocr.available("en"):
                return
            if not key:
                remaining -= 1
                key = _retry_sound(img.crop(seed["box"]))
            if not remaining or not _sound_key(key):
                break
            remaining -= 1
            match = _retry_sound(img.crop(box))
            if match and _sound_beats(match) == _sound_beats(key):
                if not partial:
                    widths.append(c-a)
                seed["confirmed_sound"] = key
                seed["repeat"] = True
                keep.append(dict(d, box=box, confirmed_sound=match, repeat=True))


def _detect_with_sounds(img):
    candidates = detector.detect(img, threshold=.03)
    keep = [d for d in candidates if d.get("score", 1) >= .3]
    budget = 2
    for d in sorted(candidates, key=lambda v: -v.get("score", 1)):
        if d["label"] != "text_free" or not .18 <= d.get("score", 1) < .3:
            continue
        x, y, r, b = d["box"]
        if not _sound_shape(r-x, b-y):
            continue
        if any(_overlap_frac(d["box"], k["box"]) > .25 for k in keep):
            continue
        if not budget or not paddle_ocr.available("en"):
            break
        budget -= 1
        try:
            _, word, score = _read_crop(img.crop((max(0,x-8), max(0,y-8),
                                                min(img.width,r+8), min(img.height,b+8))))
        except Exception:
            continue
        if score >= .94 and _sound_key(word):
            keep.append(dict(d, confirmed_sound=word))
        elif not _credit(word) and (score < .8 or _sound_key(word) or _noisy_sound(word)):
            sound = _retry_sound(img.crop((x,y,r,b)))
            if sound:
                keep.append(dict(d, confirmed_sound=sound))
    weak = sorted((d for d in candidates if d["label"] == "text_free" and d.get("score", 1) < .18),
                  key=lambda d: -d["score"])
    if weak:
        _recover_repeats(img, keep, weak)
    return keep


def _sound_shape(w, h):
    return 24 <= h <= 640 and 32 <= w <= 700 and .2 <= w/h <= 5


def _noisy_sound(text):
    # Only retry isolated uppercase fragments resembling known effects.
    token = text.strip().rstrip("!.…")
    if _fragmented_sound(token) and not _sound_key(token):
        return True
    if not re.fullmatch(r"[A-Z0-9|]{3,16}", token) or _sound_key(token):
        return False
    return any(len(key) == len(token) and sum(a != b for a,b in zip(key, token)) == 1
               for key in _SOUNDS)


def _sound_key(text):
    beats = _sound_beats(text)
    return beats[0] if beats else ""


def _single_sound(word):
    if word in _SOUNDS:
        return word
    # Stretching a vowel is common in drawn sounds. Only accept known words.
    if re.fullmatch(r"[A-Z]{3,32}", word):
        short = re.sub(r"([AEIOU])\1{2,}", r"\1\1", word)
        if short in _SOUNDS:
            return short
        short = re.sub(r"([AEIOU])\1+", r"\1", word)
        if short in _SOUNDS:
            return short
    return ""


_DOMAIN = re.compile(r"(?:https?://)?(?:www\.)?[\w-]{3,}(?:\.[\w-]+)*"
                     r"\.(?:com|net|org|io|to|xyz)(?:/[\w./-]*)?", re.I)
_CREDIT = re.compile(r"\b(?:support (?:our|the) translation team|"
                     r"read (?:this )?(?:manga|manhua|manhwa) (?:at|on) \S+\.\w+|"
                     r"translated by .{1,35}scans)\b", re.I)


def _artwork(g):
    return g.get("kind") == "free" and not g.get("bbox") and not g.get("speech")


def _credit(text):
    text = " ".join((text or "").split()).strip("'\"! .")
    return bool(_DOMAIN.fullmatch(text) or _CREDIT.search(text))


def _logo_matches(img, groups):
    """Compare only nearby-sized free text with a confirmed domain on this image."""
    import cv2
    import numpy as np
    anchors = [g for g in groups if _DOMAIN.fullmatch((g.get("text") or "").strip("'\"! ."))][:6]
    if not anchors:
        return set()
    def edges(box):
        x, y, r, b = box
        crop = img.crop((x - 26, y - 24, r + 26, b + 24))
        return cv2.Canny(np.asarray(crop.convert("L")), 55, 145)

    matched = set()
    for anchor in anchors:
        x, y, r, b = anchor["box"]
        w, h = r - x, b - y
        if not (80 <= w <= 1200 and 32 <= h <= 240 and w >= 2 * h):
            continue
        template = edges(anchor["box"])[35:-35, 43:-43]
        if np.count_nonzero(template) < 80:
            continue
        for g in groups:
            a, t, right, bottom = g["box"]
            if (id(g) in matched or abs(t - y) < h or abs(right - a - w) > 24
                    or abs(bottom - t - h) > 16 or _sound_key(g.get("text")) or _cry(g.get("text"))):
                continue
            score = cv2.matchTemplate(edges(g["box"]), template, cv2.TM_CCORR_NORMED)
            if score.max() >= .60:
                matched.add(id(g))
    return matched


async def _screen_artwork(img, groups, lang):
    """Exclude credits before inpainting and AI. Never suppress a speech bubble."""
    free = [g for g in groups if _artwork(g)]
    if not free:
        return groups
    blocked = {id(g) for g in free if _credit(g.get("text"))}
    if blocked and len(free) > len(blocked):
        blocked.update(await asyncio.to_thread(_logo_matches, img, free))
    budget = 3
    dialogue_budget = 2
    sound_budget = 2
    for g in free:
        if not budget:
            break
        x, y, r, b = g["box"]
        old = g.get("text") or ""
        if (lang == "en" and dialogue_budget and id(g) not in blocked
                and 24 <= b-y <= 225 and 120 <= r-x <= 850 and r-x >= 1.6*(b-y)
                and (not old.strip() or re.search(r"[\\|]|\b[a-z][A-Z]\b", old))
                and paddle_ocr.available("en")):
            dialogue_budget -= 1
            try:
                _, candidate, score = _read_crop(img.crop((max(0,x-8), max(0,y-8),
                                                          min(img.width,r+8), min(img.height,b+8))))
            except Exception:
                candidate, score = "", 0
            if score >= .87 and len(re.findall(r"[A-Za-z]{2,}", candidate)) >= 4:
                if _credit(candidate):
                    blocked.add(id(g))
                else:
                    g["text"] = _fix_english(candidate)
                continue
        if id(g) in blocked or (old.strip() and not _noisy_sound(old)):
            continue
        if (lang == "en" and sound_budget and _sound_shape(r-x, b-y)
                and paddle_ocr.available("en")):
            sound_budget -= 1
            sound = await asyncio.to_thread(_retry_sound, img.crop((x,y,r,b)))
            if sound:
                g.update(text=sound, confirmed_sound=True)
                budget -= 1
                continue
        if old.strip():
            continue
        if not (12 <= b - y <= 240 and 24 <= r - x <= 1600 and
                r - x >= (0.75 if lang == "en" else 2) * (b - y)):
            continue
        budget -= 1
        crop = img.crop((max(0, x-10), max(0, y-10), min(img.width, r+10), min(img.height, b+10)))
        try:
            lines = await _ocr(crop, "en") or []
        except Exception:
            continue
        text = " ".join(line["text"] for line in lines)
        if _credit(text):
            blocked.add(id(g))
        elif lang == "en" and (_sound_key(text) or _cry(text)):
            g["text"] = text
    return [g for g in groups if id(g) not in blocked]


_KO_SOUNDS = {
    "저벅": "ठक", "터벅": "धप", "뚜벅": "टक", "두근": "धक",
    "쿵": "धड़ाम", "쾅": "धड़ाम", "탕": "धाँय", "퍽": "धप्प",
    "철컥": "खटाक", "딸깍": "क्लिक", "똑똑": "खट खट", "덜컹": "खड़ाक",
    "휘익": "फ़्यूँ", "휙": "फ़ट्", "우웅": "भन्न्न", "바스락": "सरसर",
}


def _korean_effects(img, groups):
    """Check compact free lettering on the stitched image, after strip ownership."""
    budget = 3
    for g in groups:
        if not _artwork(g):
            continue
        text = (g.get("text") or "").strip(" !.…")
        x, y, r, b = g["box"]
        if not (0 < y < b < img.height and 32 <= b-y <= 320 and
                36 <= r-x <= 440 and .55 <= (r-x)/(b-y) <= 3):
            continue
        if text in _KO_SOUNDS and any(
                line.get("confidence", 0) >= .9 and line["text"].strip(" !.…") == text
                for line in g.get("lines", [])):
            g["_ko_sound"] = _KO_SOUNDS[text]
            continue
        if not budget or (text and text not in _KO_SOUNDS and
                          not re.fullmatch("[가-힣]{1,4}", text)):
            continue
        if not paddle_ocr.available("ko"):
            continue
        budget -= 1
        try:
            reads = paddle_ocr.korean_sound_reads(img.crop((x, y, r, b)))
        except Exception as exc:
            print("[sfx] Korean crop unavailable:", exc)
            break
        votes = [word.strip(" !.…") for word, score in reads if score >= .65]
        if not votes or len(set(votes)) != 1:
            continue
        key = votes[0]
        if key in _KO_SOUNDS and len(votes) >= (5 if len(key) == 1 else 4):
            g["_ko_sound"] = _KO_SOUNDS[key]
            g["text"] = key


def _drawn_sound(g, lang):
    """SFX switch band: art par bani awaaz (bubble ke bahar). Dialogue aur caption kabhi nahi."""
    if not _artwork(g):
        return False
    text = (g.get("text") or "").strip()
    if (g.get("_ko_sound") or g.get("confirmed_sound") or g.get("repeat")
            or _sound_key(text) or _cry(text)):
        return True
    if lang != "en" or not text:
        return False
    if (HANGUL.search(text) or KANA.search(text)) and not re.search(r"[A-Za-z]{3}", text):
        return True
    # "KWAJIK", "SHAAAK!": akela shabd jo English dictionary mein nahi
    word = re.fullmatch(r"([A-Za-z]{3,24})[!?.…~]*", text)
    return bool(word) and backup_api.unknown_word(word[1])


def _sound_fallback(group, translated):
    """Rescue standalone artwork sounds only when no Hindi was supplied."""
    if not _artwork(group):
        return translated
    beats = _sound_beats(group.get("text"))
    answer = llm.strip_marks(translated).strip().rstrip("!.…")
    if group.get("repeat") and beats:
        answer = ""  # Each physical mark already has its own box.
    if (group.get("text") or "").strip("!. ").upper() == "CLENCH" and answer in ("", "क्लेंच", "क्लैन्च"):
        return llm.SFX_MARK + "कस!"
    if _cry(group.get("text")) and (not answer or _cry(answer)):
        ending = "…" if group["text"].strip().endswith(("..", "…")) else "!"
        return llm.SFX_MARK + "उफ़, आह" + ending
    if not beats or (answer and _sound_key(answer) != beats[0]):
        return translated
    return llm.SFX_MARK + " ".join(_SOUNDS[key].rstrip("!") for key in beats) + "!"


async def _translate_page(img, lang_choice, page_url, fast, prev_raws=None, next_raws=None, backup=False,
                          sfx=True):
    t0 = time.time()
    own_w, own_h = img.size
    page = img
    stitched = await asyncio.to_thread(_stitch, page, prev_raws, next_raws)
    img, L, R, n_prev, n_next = stitched
    if own_h < 150 and not (L or R):
        # webtoon ki patli patti akeli aayi (padosi tukde nahi mile): isme poora bubble ho hi nahi sakta,
        # AI se anuvaad karwaya to galat Hindi patti par likh di jaati thi. Waisi hi chhod do.
        print(f"[translate] {img.size} patli patti, padosi nahi mile: chhodi")
        return {"image": None, "lang": "", "bubbles": 0}

    # pehle detector (GPU ~0.1 s): is page par koi text hi nahi to OCR / AI ka time mat lagao
    if not detector.available():
        raise RuntimeError("Bubble detector model nahi mila. Installer / SETUP.bat dobara chalao.")
    # GPU (DirectML) par detector, PaddleOCR, manga-ocr ek saath chale to onnxruntime crash: isliye lock mein
    async with _ocr_lock:
        # SFX band: awaaz dhoondhne wale extra OCR passes bhi nahi
        dets = await asyncio.to_thread(_detect_with_sounds if sfx else detector.detect, img)
        if L == SEAM_CTX or R == SEAM_CTX:
            stitched, dets = await asyncio.to_thread(_expand_seam, page, stitched, dets, prev_raws, next_raws)
            img, L, R, n_prev, n_next = stitched
    if not any(L <= (d["box"][1] + d["box"][3]) / 2 < L + own_h for d in dets):
        print(f"[translate] {img.size} koi text nahi: chhoda ({time.time() - t0:.1f}s)")
        if L or R:  # padosi ka kata bubble is par chipkana pad sakta hai: asli image lautao
            return {"image": await asyncio.to_thread(_encode_strip, img, L, own_h), "lang": "", "bubbles": 0, "provider": "none"}
        # Only persist a detector-confirmed empty page. Thin incomplete
        # strips and OCR failures must remain eligible for another attempt.
        return {"image": None, "lang": "", "bubbles": 0, "no_text": True}

    async with _ocr_lock:
        t_ocr = time.time()
        skey = llm.series_key(page_url)
        fixed_lang = False
        if lang_choice not in VALID_LANGS and not llm.PREFS.get("gemini", True) and not llm.PREFS.get("groq", True):
            # sirf local AI on: wo English -> Hindi model hai, to language pehchanne ka kaam hi nahi.
            # Seedha English OCR (Japanese / Korean OCR ki galat pehchaan aur uska time dono bache)
            lang_choice = "en"
        if lang_choice in VALID_LANGS:
            lang, lines = lang_choice, (await _ocr(img, lang_choice) or [])
            fixed_lang = True
        elif skey in _series_lang:
            # is series ki language pehle se pata: sirf ek OCR pass (pehle 4 tak hote the)
            lang = _series_lang[skey]
            lines = await _ocr(img, lang) or []
            # yaad ki hui language galat lag rahi (Korean OCR par bahut Latin / kuch nahi mila): dobara pehchano
            if sum(len(l["text"]) for l in lines) < 4 or (lang != "en" and _count(LATIN, lines) > 40):
                _series_lang.pop(skey, None)
                lang, lines = await _detect_lang(img, dets)
        else:
            lang, lines = await _detect_lang(img, dets)
        if lang_choice not in VALID_LANGS and skey not in _series_lang and sum(len(l["text"]) for l in lines) >= 20:
            votes = _series_vote.setdefault(skey, [])
            votes.append(lang)
            if len(votes) >= 2 and votes[-1] == votes[-2]:
                _series_lang[skey] = lang
        # Korean / Chinese: PaddleOCR v5 Windows OCR se kaafi sahi padhta hai (language pehchanne ke baad)
        if lang != "en" and paddle_ocr.available(lang):
            try:
                lines = await asyncio.to_thread(paddle_ocr.recognize, img, lang) or lines
            except Exception as e:
                print("[paddle] fail, Windows OCR wala text:", e)
        t_ocr = time.time() - t_ocr
        groups, lang = await asyncio.to_thread(ml_groups, img, lines, lang, dets, not fixed_lang, (L, own_h))
        if lang in CJK_LANGS and lang_choice not in VALID_LANGS and _latin_heavy(groups):
            # English page galti se Japanese/Chinese maana gaya (manga-ocr ne moti English font ko
            # "BUTTHEPEOPし日..." padha): English OCR se dobara, aur series ki galat yaad bhi hatao
            print(f"[lang] {lang} -> en (text zyaadatar English)")
            _series_lang.pop(skey, None)
            for d in dets:
                d.pop("mocr", None)
            lang, lines = "en", (await _ocr(img, "en") or [])
            groups, lang = await asyncio.to_thread(ml_groups, img, lines, "en", dets, strip=(L, own_h))
        had_groups = bool(groups)
        if lang == "en" and (L or R):
            seams = [edge for edge in (L, L+own_h) if 0 < edge < img.height]
            groups = await asyncio.to_thread(_join_seam_sounds, img, groups, seams)
        groups = await _screen_artwork(img, groups, lang)
        if had_groups and not groups and not (L or R):
            return {"image": None, "lang": lang, "bubbles": 0, "no_text": True}
        if L or R:
            groups = _owned_groups(groups, L, own_h)
        if lang == "en" and groups:
            await asyncio.to_thread(_reocr_paddle, img, groups)
        if lang in ("en", "ko") and groups:
            await asyncio.to_thread(_korean_effects, img, groups)
        if not sfx and groups:
            groups = [g for g in groups if not _drawn_sound(g, lang)]
            if not groups and not (L or R):
                return {"image": None, "lang": lang, "bubbles": 0, "no_text": True}
    if not groups and (L or R):
        # apna koi bubble nahi, par padosi ka kata bubble is par chipkana pad sakta hai: asli image hi lauta do
        result = {"image": await asyncio.to_thread(_encode_strip, img, L, own_h), "lang": lang, "bubbles": 0, "provider": "none"}
    elif not groups:
        result = {"image": None, "lang": lang, "bubbles": 0}
    else:
        # text mitana (LaMa) aur AI translation saath-saath
        ready = {i: _sound_fallback(g, "") for i,g in enumerate(groups)
                 if lang == "en" and g.get("repeat") and g.get("confirmed_sound")
                 and _artwork(g) and _sound_key(g["text"]) and not g.get("_ko_sound")}
        erase_task = asyncio.create_task(asyncio.to_thread(erase_ml, img, groups, ready))
        if all(g.get("_ko_sound") or i in ready for i,g in enumerate(groups)):
            ai = ([""] * len(groups), "local-sfx")
        else:
            ai = await llm.translate_with_llm(img, groups, lang, page_url, fast)
        pre = await erase_task
        bcfg = llm.load_config().get("backup", {})
        if ai:
            hindi, provider = ai
        elif llm.PREFS.get("gemini", True) and llm.gemini_busy_recent():
            # Google ki bheed thodi der ki hoti hai: kharab backup Hindi ki jagah page thodi der baad Gemini se
            raise llm.GeminiBusy("Gemini abhi busy (503), thodi der baad dobara")
        elif backup and lang in backup_api.LANGS and bcfg.get("api_key"):
            # saari AI limit khatam, popup ka backup switch on: English -> Hindi web API
            provider = "backup"
            try:
                hindi = await asyncio.to_thread(backup_api.translate, [g["text"] or "" for g in groups], bcfg)
            except Exception as e:
                raise RuntimeError(f"AI limit khatam aur backup translator bhi nahi chala ({e}).")
            llm.usage_bump("backup")
        else:
            provider = "nllb"
            try:
                async with _nllb_lock:
                    hindi = await asyncio.to_thread(translate_texts, [g["text"] for g in groups], lang)
                hindi = [h if g["text"] else "" for g, h in zip(groups, hindi)]
            except Exception as e:
                # koi translator nahi chala (jaise Gemini band, local ko Korean SFX): error dene se extension
                # atak jaata / page baar-baar maangta. Page original hi lautao (cache nahi), padhna chalta rahe
                print(f"[translate] koi translator nahi chala ({e}): page original")
                provider = "skip"
                hindi = [""] * len(groups)
        if lang == "en":
            hindi = [_sound_fallback(g, h) for g, h in zip(groups, hindi)]
        hindi = [llm.SFX_MARK + g["_ko_sound"] + "!" if g.get("_ko_sound") else h
                 for g, h in zip(groups, hindi)]
        if not sfx:  # AI ne image dekh kar jise SFX kaha: khaali = original art wapas
            hindi = ["" if _artwork(g) and llm.SFX_MARK in (h or "") else h for g, h in zip(groups, hindi)]
        result = await asyncio.to_thread(
            _render_page, img, groups, hindi, pre, lang, provider, own_w, own_h, L, R, n_prev, n_next)
        for g, h in zip(groups, hindi):
            print(f"    {g['text']}  ->  {h}")

    print(f"[translate] {img.size} lang={lang} via={result.get('provider', '-')} bubbles={result['bubbles']} "
          f"{time.time() - t0:.1f}s (ocr {t_ocr:.1f}s)")
    # A standalone first pass can clip a bubble. Only recheck a touched
    # edge when that neighbour actually becomes available.
    missing = []
    if not L and any(d["box"][1] <= 16 for d in dets):
        missing.append("prev")
    if not R and any(d["box"][3] >= own_h + L - 16 for d in dets):
        missing.append("next")
    if missing and result.get("image"):
        result["missing_edges"] = missing
    if result.get("image") and result.get("bubbles"):
        llm.usage_bump("pages")
    return result


def _review_dialogue(groups, hindi, rows, pre, out, original=None):
    """Advisory checks for the local editor. Never rewrite or retransmit text."""
    import cv2
    import numpy as np
    flags = {}
    spans = []
    def warn(i, reason):
        flags.setdefault(str(i), set()).add(reason)

    for i, (g, line) in enumerate(zip(groups, hindi)):
        source = str(g.get("text") or "").strip()
        if g.get("kind") != "bubble" or "\x01" in line or _credit(source):
            continue
        text = llm.strip_marks(line).strip()
        if not text:
            if llm._has_words(source):
                warn(i, "Missing translation")
            continue
        if llm._still_english(text) and re.search(r"[A-Za-z]{3}", text):
            warn(i, "Check English text")
        if i not in rows:
            continue
        if rows[i] is None:
            warn(i, "Text did not fit")
            continue
        spans.extend((t, b, l, r, i) for l, t, r, b in rows[i])
        # Inspect the OCR region, not the entire bubble and its outline.
        if not re.search(r"[A-Za-z]{3}", source):
            continue
        x, y, r, b = map(int, g["box"])
        if not (0 <= x < r <= out.width and 0 <= y < b <= out.height
                and (r-x)*(b-y) <= 200000):
            continue
        orig = pre[0][y:b, x:r]
        gray = cv2.cvtColor(orig, cv2.COLOR_RGB2GRAY)
        light = np.count_nonzero(gray > 200) >= gray.size * .65
        if not light and np.count_nonzero(gray < 55) < gray.size * .65:
            continue
        ink = gray < 95 if light else gray > 160
        count = np.count_nonzero(ink)
        if count < 40:
            continue
        cleaned = cv2.cvtColor(pre[1][y:b, x:r], cv2.COLOR_RGB2GRAY)
        left = ink & (cleaned < 95 if light else cleaned > 160)
        # At a strip seam real letters can be clipped by the image itself.
        seam = y <= 2 or b >= out.height-2
        threshold = .10 if seam else .25
        if np.count_nonzero(left) < threshold * count:
            continue
        final = np.asarray(out.crop((x, y, r, b)))
        unchanged = left & np.all(final == orig, axis=2)
        if np.count_nonzero(unchanged) >= threshold * count:
            stats = cv2.connectedComponentsWithStats(unchanged.astype(np.uint8))[2][1:]
            interior = ((stats[:,0] > 0) & ((stats[:,1] > 0) | (y <= 2))
                        & (stats[:,0]+stats[:,2] < r-x)
                        & ((stats[:,1]+stats[:,3] < b-y) | (b >= out.height-2)))
            if np.count_nonzero(interior & (stats[:, 4] >= 7) & (stats[:, 3] >= 5)) >= (2 if seam else 3):
                warn(i, "Possible original lettering")

    for idx, reason in llm._page_issues(groups, hindi, original).items():
        warn(idx, reason)
    active = []
    for top, bottom, left, right, i in sorted(spans):
        active = [s for s in active if s[1] > top]
        for t, b, l, r, j in active:
            if i == j:
                continue
            overlap = min(right, r) - max(left, l)
            if (overlap > .2 * min(right-left, r-l)
                    and min(bottom, b)-top > .3 * min(bottom-top, b-t)):
                warn(i, "Possible overlap")
                warn(j, "Possible overlap")
        active.append((top, bottom, left, right, i))
    return {k: sorted(v) for k, v in flags.items()}


def _render_page(img, groups, hindi, pre, lang, provider, own_w, own_h, L, R, n_prev, n_next,
                 editing=False, glow_hits=None):
    rows = {}
    out = render_ml(img, groups, hindi, pre, review=rows, glow_hits=glow_hits)
    can_edit = pre is not None and provider != "skip"
    try:
        review = _review_dialogue(groups, hindi, rows, pre, out, img) if can_edit else {}
    except Exception as exc:
        # An optional diagnostic must never block delivery of a rendered page.
        print("[review] skipped:", type(exc).__name__)
        review = {}
    editable = can_edit and (editing or any(hindi) or bool(review))
    if not editing:
        save_debug(img, out)
    spill = []
    if L or R:
        # Rotated lettering and erasure can extend beyond OCR boxes.
        # Keep strip coordinates but preserve unrelated neighbour pixels.
        for direction, top, height in (("prev", 0, L), ("next", L + own_h, R)):
            if not height:
                continue
            area = (0, top, own_w, top + height)
            patch = out.crop(area).convert("RGB")
            diff = ImageChops.difference(img.crop(area).convert("RGB"), patch)
            bounds = diff.getbbox()
            if bounds:
                r, g, b = diff.split()
                mask = ImageChops.lighter(ImageChops.lighter(r, g), b)
                layer = Image.new("RGBA", patch.size)
                layer.paste(patch, (0, 0), mask.point(lambda v: 255 if v else 0))
                spill.append({"dir": direction, "patch": _b64png(layer),
                              "rects": [list(bounds)]})
        out = out.crop((0, L, own_w, L + own_h))
    result = {"image": _b64png(out), "lang": lang, "bubbles": len(groups), "provider": provider}
    if editable:
        # Save only original pixels changed by lettering plus the stitched margins.
        # The editor reconstructs the original from the rendered PNG on demand.
        original = img.crop((0, L, own_w, L + own_h))
        r, g, b = ImageChops.difference(original, out).split()
        changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v else 0)
        undo = Image.new("RGB", img.size)
        undo.paste(original, (0, L), changed)
        if L:
            undo.paste(img.crop((0, 0, own_w, L)))
        if R:
            undo.paste(img.crop((0, L + own_h, own_w, img.height)), (0, L + own_h))
        result["_editor"] = {
            "glow_version": 1,
            "review": review,
            "groups": [dict(kind=g["kind"], text=str(g.get("text") or "")[:500],
                            confirmed_sound=bool(g.get("confirmed_sound")),
                            box=list(map(int, g["box"])), thickness=float(g["thickness"]),
                            bbox=list(map(int, g["bbox"])) if g.get("bbox") else None) for g in groups],
            "lines": hindi, "undo": _b64png(undo), "mask": _b64png(changed.convert("1")),
            "marks": [re.match(r"^(?:\x02[\x10-\x1f])?\x01?", h).group() for h in hindi],
            "geometry": [own_w, own_h, L, R, n_prev, n_next],
        }
        result["revision"] = os.urandom(12).hex()
    if spill:
        result["spill"] = spill
        result["ctx"] = [n_prev, n_next]
    return result
