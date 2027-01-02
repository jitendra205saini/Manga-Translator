# PaddleOCR (PP-OCRv3 detection + PP-OCRv5 recognition), ONNX: monkt/paddleocr-onnx (Apache-2.0).
# Korean / Chinese / English ke liye Windows OCR se behtar. Torch / paddle ke bina, seedha onnxruntime.
# Return format Windows OCR jaisa: [{"text": str, "box": (x0, y0, x1, y1)}]
import math
import os

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "models", "paddleocr")
LANG_DIR = {"ko": "korean", "zh_hans": "chinese", "zh_hant": "chinese", "en": "english"}
# English: poore page ke liye Windows OCR, par moti comic font wale bubble translator._reocr_paddle se dobara
DET_LIMIT = 1280          # lambi side isse badi ho to chhota karke dhundho
REC_H = 48

# BGR pixels have only 256 possible values. Preserve the original rounding
# while avoiding full-size float64 buffers on every detector call.
_VALUES = np.arange(256, dtype=np.float32).reshape(1, 256, 1) / 255.0
_LUT = ((_VALUES - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)).astype(np.float32)


def _normalize(arr):
    return np.ascontiguousarray(cv2.LUT(arr, _LUT).transpose(2, 0, 1)[None])

_det = None
_rec = {}
_dicts = {}
from gpu_lock import LOCK as _lock  # sab GPU models ka ek hi lock
_cpu_only = False


def _path(*p):
    return os.path.join(DIR, *p)


def available(lang):
    d = LANG_DIR.get(lang)
    return bool(d) and all(os.path.exists(p) for p in
                           (_path("detection", "v3", "det.onnx"), _path("languages", d, "rec.onnx"), _path("languages", d, "dict.txt")))


def _session(path):
    import onnxruntime as ort
    wanted = ("CPUExecutionProvider",) if _cpu_only else ("DmlExecutionProvider", "CPUExecutionProvider")
    prov = [p for p in wanted if p in ort.get_available_providers()]
    try:
        return ort.InferenceSession(path, providers=prov)
    except Exception:
        return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


def _load(lang):
    global _det
    if _det is None:
        _det = _session(_path("detection", "v3", "det.onnx"))
        print("[paddle] det loaded on", _det.get_providers()[0])
    d = LANG_DIR[lang]
    if d not in _rec:
        # rec ki input width har line alag hai: DirectML har naye shape par dheema, isliye CPU (chhota model, tez)
        import onnxruntime as ort
        _rec[d] = ort.InferenceSession(_path("languages", d, "rec.onnx"), providers=["CPUExecutionProvider"])
        with open(_path("languages", d, "dict.txt"), encoding="utf-8") as f:
            _dicts[d] = ["<blank>"] + [l.rstrip("\r\n") for l in f] + [" "]
        print(f"[paddle] {d} rec loaded")
    return _rec[d], _dicts[d]


# ---------- detection (DBNet) ----------
def _detect(arr):
    h, w = arr.shape[:2]
    s = min(1.0, DET_LIMIT / max(h, w))
    nh, nw = max(32, int(round(h * s / 32)) * 32), max(32, int(round(w * s / 32)) * 32)
    x = _normalize(cv2.resize(arr, (nw, nh)) if (w, h) != (nw, nh) else arr)
    prob = _det.run(None, {"x": x})[0][0, 0]
    mask = (prob > 0.3).astype(np.uint8)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    sx, sy = w / nw, h / nh
    boxes = []
    for c in contours:
        if cv2.contourArea(c) < 12:
            continue
        x0, y0, bw, bh = cv2.boundingRect(c)
        if float(prob[y0:y0 + bh, x0:x0 + bw][mask[y0:y0 + bh, x0:x0 + bw] > 0].mean()) < 0.55:
            continue
        # DB ka "unclip" (ratio 1.6): sikuda hua area failao, warna akshar ke upar-neeche ke stroke kat jaate (찮 -> 잖)
        pad = cv2.contourArea(c) * 1.6 / max(1.0, cv2.arcLength(c, True))
        x0, y0, x1, y1 = x0 - pad, y0 - pad, x0 + bw + pad, y0 + bh + pad
        box = (max(0, int(x0 * sx)), max(0, int(y0 * sy)),
               min(w, int(math.ceil(x1 * sx))), min(h, int(math.ceil(y1 * sy))))
        rect = cv2.minAreaRect(c.astype(np.float32) * np.array([sx, sy], np.float32))
        boxes.append((box, rect, pad * min(sx, sy)))
    return boxes


# ---------- recognition (CTC) ----------
def _rec_batch(sess, chars, crops):
    out = []
    for i in range(0, len(crops), 16):
        part = crops[i:i + 16]
        ws = [max(16, int(math.ceil(REC_H * c.shape[1] / max(1, c.shape[0])))) for c in part]
        W = min(max(ws), 2400)
        x = np.zeros((len(part), 3, REC_H, W), np.float32)
        for k, (c, cw) in enumerate(zip(part, ws)):
            r = cv2.resize(c, (min(cw, W), REC_H)).astype(np.float32) / 255.0
            x[k, :, :, :r.shape[1]] = ((r - 0.5) / 0.5).transpose(2, 0, 1)
        pred = sess.run(None, {"x": x})[0]
        idx, conf = pred.argmax(2), pred.max(2)
        for row, cf in zip(idx, conf):
            txt, sc, prev = [], [], 0
            for t, p in zip(row, cf):
                if t != 0 and t != prev and t < len(chars):
                    txt.append(chars[t])
                    sc.append(p)
                prev = t
            out.append(("".join(txt).strip(), float(np.mean(sc)) if sc else 0.0))
    return out


def _straighten(arr, rect, pad):
    """Sample a tilted word directly from the page without rotating the page."""
    (cx, cy), (w, h), angle = rect
    if h > w:
        w, h, angle = h, w, angle - 90
    angle = (angle + 90) % 180 - 90
    if not 8 <= abs(angle) <= 55 or h < 3 or w < 1.6 * h:
        return None
    width, height = math.ceil(w + 2 * pad), math.ceil(h + 2 * pad)
    scale = min(1., 1600 / width, 256 / height)
    width, height = max(1, round(width * scale)), max(1, round(height * scale))
    transform = cv2.getRotationMatrix2D((cx, cy), angle, scale)
    transform[:, 2] += (width / 2 - cx, height / 2 - cy)
    return cv2.warpAffine(arr, transform, (width, height), borderMode=cv2.BORDER_REPLICATE)


def _retry_tilted(arr, detections, results, sess, chars):
    crops, indexes = [], []
    for i, (_, rect, pad) in enumerate(detections):
        if results[i][1] >= .90:
            continue
        crop = _straighten(arr, rect, pad)
        if crop is not None:
            indexes.append(i)
            crops.append(crop)
            if len(crops) == 4:
                break
    if not crops:
        return
    alternatives = _rec_batch(sess, chars, crops)
    for i, (text, score) in zip(indexes, alternatives):
        old, confidence = results[i]
        letters = sum(c.isascii() and c.isalpha() for c in text)
        if (score >= max(.80, confidence + .04) and
                letters >= max(2, .85 * sum(c.isalpha() for c in old))):
            results[i] = text, score


def _flatten_arc(arr):
    """Straighten one well-supported curved line for recognition only."""
    h,w = arr.shape[:2]
    if w < 64 or h < 32 or w < h or w > 6*h:
        return None
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    rim = np.concatenate((gray[0],gray[-1],gray[:,0],gray[:,-1]))
    bg = int(np.median(rim))
    if np.mean(np.abs(rim.astype(np.int16)-bg) < 35) < .7:
        return None
    ink = gray < bg-65 if bg > 128 else gray > bg+65
    if not .04 < ink.mean() < .55:
        return None
    xs, ys = [], []
    for i in range(12):
        section = ink[:, i*w//12:(i+1)*w//12]
        rows = np.flatnonzero(section.any(axis=1))
        if len(rows) >= .16*h:
            xs.append((i+.5)/6-1)
            ys.append((rows[0]+rows[-1])/2)
    if len(xs) < 8 or min(xs) > -.6 or max(xs) < .6:
        return None
    a,b,c = np.polyfit(xs, ys, 2)
    if not .12*h <= abs(a) <= .85*h or np.mean(np.abs(np.polyval((a,b,c),xs)-ys)) > .085*h:
        return None
    path = np.polyval((a,b,c), np.linspace(-1,1,w))
    if path.min() < 0 or path.max() >= h:
        return None
    yy,xx = np.indices((h,w),dtype=np.float32)
    yy += (path-h/2).astype(np.float32)
    return cv2.remap(arr,xx,yy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,
                     borderValue=(bg,bg,bg))


def english_sound_reads(crop):
    """Batch upright and slanted readings of one isolated comic effect."""
    with _lock:
        sess, chars = _load("en")
    arr = cv2.cvtColor(np.asarray(crop.convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = arr.shape[:2]
    variants = [arr]
    straight = _flatten_arc(arr)
    if straight is not None:
        variants.append(straight)
    if h > 1.25*w:
        for direction in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE):
            side = cv2.rotate(arr, direction)
            variants.extend([side, cv2.resize(side, (h, round(w*1.3)))])
    for slope in (-.55, -.28, 0, .28, .55):
        if slope == 0 and w >= 2*h:
            continue  # Do not count an identical image as two votes.
        transform = np.float32([[1, 0, 0], [-slope, 1, slope*w/2]])
        flat = cv2.warpAffine(arr, transform, (w,h), borderMode=cv2.BORDER_REPLICATE)
        variants.append(cv2.resize(flat, (max(w,2*h),h)))
    with _lock:
        return _rec_batch(sess, chars, variants)


def korean_sound_reads(crop):
    """Recognize an already localized effect without a second detection pass."""
    with _lock:
        sess, chars = _load("ko")
    arr = cv2.cvtColor(np.asarray(crop.convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = arr.shape[:2]
    variants = [arr]
    for skew in (.1, .2):
        matrix = np.float32([[1, skew, -skew * h / 2], [0, 1, 0]])
        upright = cv2.warpAffine(arr, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)
        for scale in (1.2, 1.5, 2.1):
            variants.append(cv2.resize(upright, None, fx=scale, fy=1))
    return _rec_batch(sess, chars, variants)


def recognize(img, lang):
    """img: PIL RGB. Lines upar se neeche."""
    global _det, _cpu_only
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    arr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    with _lock:
        try:
            sess, chars = _load(lang)
            detections = _detect(arr)
        except Exception as e:
            if _cpu_only:
                raise
            print("[paddle] GPU fail, CPU par:", e)
            _cpu_only, _det = True, None
            sess, chars = _load(lang)
            detections = _detect(arr)
    # _load always pins recognition to CPU. Let LaMa use DirectML meanwhile.
    H, W = arr.shape[:2]
    boxes = [item[0] for item in detections]
    crops = []
    for x0, y0, x1, y1 in boxes:
        m = max(3, int(0.15 * (y1 - y0)))
        crops.append(arr[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)])
    res = _rec_batch(sess, chars, crops) if crops else []
    if lang == "en" and res:
        try:
            _retry_tilted(arr, detections, res, sess, chars)
        except Exception as exc:
            print("[paddle] tilt retry failed, keeping first pass:", exc)
    lines = [{"text": t, "box": b, "confidence": sc}
             for b, (t, sc) in zip(boxes, res) if t and sc >= 0.5]
    lines.sort(key=lambda l: (l["box"][1], l["box"][0]))
    return lines
