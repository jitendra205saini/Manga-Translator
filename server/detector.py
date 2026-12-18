# ML text/bubble detector: ogkalu/comic-text-and-bubble-detector (RT-DETR-v2, Apache-2.0, ONNX)
# Classes: 0 = bubble, 1 = text_bubble (text inside a bubble), 2 = text_free (text on artwork / SFX)
import os
import threading

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(HERE, "models", "comic-text-and-bubble-detector", "detector.onnx")
LABELS = {0: "bubble", 1: "text_bubble", 2: "text_free"}
SIZE = 640

_sess = None
from gpu_lock import LOCK as _lock  # sab GPU models ka ek hi lock


def available():
    return os.path.exists(MODEL_PATH)


_cpu_only = False


def _session():
    global _sess
    if _sess is None:
        import onnxruntime as ort
        wanted = ("CPUExecutionProvider",) if _cpu_only else ("DmlExecutionProvider", "CPUExecutionProvider")
        providers = [p for p in wanted if p in ort.get_available_providers()]
        try:
            _sess = ort.InferenceSession(MODEL_PATH, providers=providers)
        except Exception:
            _sess = ort.InferenceSession(MODEL_PATH, providers=["CPUExecutionProvider"])
        print("[detector] loaded on", _sess.get_providers()[0])
    return _sess


def _run(feed):
    """GPU (DirectML) sleep / driver update ke baad toot jaata hai ("GPU device instance has been suspended").
    Usi process mein GPU session dobara banana atak jaata hai, isliye seedha CPU. (Tray server restart kare to GPU wapas.)"""
    global _sess, _cpu_only
    try:
        return _session().run(None, feed)
    except Exception as e:
        if _cpu_only:
            raise
        print(f"[detector] GPU fail ({str(e)[:80]}), ab CPU par")
        _sess, _cpu_only = None, True
        return _session().run(None, feed)


SLICE_RATIO = 2.0  # isse lamba page (webtoon) tukdon mein: 640x640 mein dabane se chhota text chhoot jaata tha
OVERLAP = 0.2       # tukde 20% ek doosre par chadhe (comic-translate slicer jaisa), kinare par kata bubble na chhoote


def detect(img, threshold=0.3):
    """Return list of {"label", "box": (x0,y0,x1,y1), "score"} in original image pixels."""
    W, H = img.size
    if H <= W * 2.6:  # aam webtoon page (1000x2500) ek hi baar: har tukda detector ka ek aur pass (speed)
        return _detect_one(img, threshold)
    sh = int(W * SLICE_RATIO)
    step = int(sh * (1 - OVERLAP))
    starts = list(range(0, max(1, H - sh) + 1, step))
    if starts[-1] + sh < H:
        starts.append(H - sh)
    out = []
    for y in starts:
        for d in _detect_one(img.crop((0, y, W, y + sh)), threshold):
            b = d["box"]
            d["box"] = (b[0], b[1] + y, b[2], b[3] + y)
            d["cut"] = (b[1] <= 2 and y > 0) or (b[3] >= sh - 2 and y + sh < H)
            out.append(d)
    return _dedup(out)


def _inter(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h)


def _ar(b):
    return max(1, (b[2] - b[0]) * (b[3] - b[1]))


def _dedup(dets):
    """Tukdon ke chadhe hisse mein ek hi cheez do baar mili: ek rakho. Kinare par kata box poore box mein mila do."""
    keep = []
    # pehle poore (na kate) aur pakke box
    for d in sorted(dets, key=lambda d: (d.get("cut", False), -d["score"])):
        b = d["box"]
        hit = None
        for k in keep:
            if k["label"] != d["label"]:
                continue
            i = _inter(b, k["box"])
            if i >= 0.85 * _ar(b) or i >= 0.5 * min(_ar(b), _ar(k["box"])):
                hit = k
                break
        if hit is None:
            keep.append(d)
        elif d.get("cut") or hit.get("cut"):
            # dono adhoore ho sakte: milakar poora box (bahut bada na ho)
            kb = hit["box"]
            u = (min(b[0], kb[0]), min(b[1], kb[1]), max(b[2], kb[2]), max(b[3], kb[3]))
            if _ar(u) <= 3 * max(_ar(b), _ar(kb)):
                hit["box"] = u
                hit["cut"] = hit.get("cut") and d.get("cut")
    for k in keep:
        k.pop("cut", None)
    return keep


def _detect_one(img, threshold=0.3):
    W, H = img.size
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    x = np.asarray(rgb.resize((SIZE, SIZE)), dtype=np.float32)
    x /= 255.0
    x = np.ascontiguousarray(x.transpose(2, 0, 1)[None])
    feed = {"images": x, "orig_target_sizes": np.array([[W, H]], dtype=np.int64)}
    with _lock:
        labels, boxes, scores = _run(feed)
    out = []
    for lab, box, sc in zip(labels[0], boxes[0], scores[0]):
        if sc < threshold or int(lab) not in LABELS:
            continue
        x0, y0, x1, y1 = (float(v) for v in box)
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        x1, y1 = min(W, int(x1)), min(H, int(y1))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        out.append({"label": LABELS[int(lab)], "box": (x0, y0, x1, y1), "score": float(sc)})
    return out
