# Purana text hatana + Hindi text box mein fit karke likhna
import dllfix  # noqa: F401  (PIL se pehle)
import os
import re
import threading
from contextvars import ContextVar

import cv2
import numpy as np
from PIL import ImageDraw, ImageFont, features

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "fonts")
FONT_CANDIDATES = [
    os.path.join(HERE, "fonts", "Baloo2.ttf"),  # comic jaisa, OFL license
    os.path.join(HERE, "fonts", "NotoSansDevanagari-Regular.ttf"),
    r"C:\Windows\Fonts\Nirmala.ttc",
    r"C:\Windows\Fonts\Nirmala.ttf",
]
FONT_PATH = next((p for p in FONT_CANDIDATES if os.path.exists(p)), None)
HAS_RAQM = features.check("raqm")
_fonts = threading.local()


# bubble ke style ke hisaab se Hindi font (sab SIL OFL, server/fonts mein): (file, variable weight)
STYLE_FONTS = {
    "shout": ("Baloo2.ttf", b"ExtraBold"),
    "whisper": ("Baloo2.ttf", b"Regular"),
    "thought": ("Kalam-Regular.ttf", None),
    "narration": ("Hind-Medium.ttf", None),
    "scary": ("YatraOne-Regular.ttf", None),
    "elegant": ("RozhaOne-Regular.ttf", None),
}
STYLE_NAMES = ["normal", "shout", "whisper", "thought", "narration", "scary", "elegant"]
_style = ContextVar("bubble_style", default="normal")


def split_style(text):
    """"\x02" + control char = AI ka bataya style (llm.style_mark). Return (style, text)."""
    m = re.search("\x02([\x10-\x1f])", text or "")
    if not m:
        return "normal", text
    i = ord(m.group(1)) - 0x10
    return (STYLE_NAMES[i] if i < len(STYLE_NAMES) else "normal"), text.replace(m.group(0), "")


def get_font(size, weight=b"SemiBold"):
    if FONT_PATH is None:
        raise RuntimeError("Devanagari font nahi mila. server/fonts mein NotoSansDevanagari-Regular.ttf rakho.")
    path = FONT_PATH
    sf = STYLE_FONTS.get(_style.get())
    if sf and os.path.exists(os.path.join(FONT_DIR, sf[0])) and weight == b"SemiBold":
        path, weight = os.path.join(FONT_DIR, sf[0]), (sf[1] or weight)
    if not hasattr(_fonts, "cache"):
        _fonts.cache = {}
    cache = _fonts.cache
    font = cache.get((size, weight, path))
    if font is None:
        layout = ImageFont.Layout.RAQM if HAS_RAQM else ImageFont.Layout.BASIC
        font = ImageFont.truetype(path, size, layout_engine=layout)
        try:
            if weight in font.get_variation_names():
                font.set_variation_by_name(weight)
        except Exception:
            pass  # variable font nahi
        if len(cache) >= 96:
            cache.pop(next(iter(cache)))
        cache[(size, weight, path)] = font
    return font


def bg_color(arr, box, pad=4):
    # Box ke border ke pixels ka median = bubble ka background color
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = box
    region = arr[max(0, y0 - pad):min(h, y1 + pad), max(0, x0 - pad):min(w, x1 + pad)]
    if region.size == 0:
        return (255, 255, 255)
    border = np.concatenate([region[0], region[-1], region[:, 0], region[:, -1]])
    return tuple(int(v) for v in np.median(border, axis=0))


def luminance(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def wrap_text(draw, text, font, max_w, lengths=None):
    words = re.sub(r"\s+([,।!?…:;])", r"\1", text).split()
    if lengths is None:
        lengths = {}
    lines, cur = [], ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if trial not in lengths:
            lengths[trial] = draw.textlength(trial, font=font)
        if lengths[trial] <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def balanced_wrap(draw, text, font, max_w, lengths=None):
    """Utni hi lines jitni greedy wrap deta, par sab lines lagbhag barabar chaudai ki
    (aakhri line mein akela shabd na latke). Bubble oval hai, isliye beech wali line thodi lambi chal jaati hai."""
    if lengths is None:
        lengths = {}
    lines = wrap_text(draw, text, font, max_w, lengths)
    n = len(lines)
    if n <= 1:
        return lines
    lo, hi = max_w * 0.4, max_w
    for _ in range(9):
        mid = (lo + hi) / 2
        if len(wrap_text(draw, text, font, mid, lengths)) <= n:
            hi = mid
        else:
            lo = mid
    return wrap_text(draw, text, font, hi, lengths)


def _line_fg(fg, i, n):
    """fg ek rang, ya [(upar se kitna neeche 0..1, rang), ...] (har line ka apna rang): line i ka rang."""
    if not isinstance(fg, list):
        return fg
    f = (i + 0.5) / max(1, n)
    return min(fg, key=lambda r: abs(r[0] - f))[1]


def draw_in_box(draw, text, box, fg, bg, thickness):
    x0, y0, x1, y1 = map(int, box)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return False
    return _typeset(draw, text, None, x0, y0, w, h, fg, bg, thickness)


def is_sfx(text):
    """AI ne SFX bataya (\x01 nishaan) aur chhota hai: bubble ke bahar ho to bada comic style."""
    t = text.lstrip("\x01").strip()
    beats = t.rstrip("!").split()
    repeated = 2 <= len(beats) <= 4 and len(set(beats)) == 1 and len(beats[0]) <= 12
    return text.startswith("\x01") and (0 < len(t) <= 16 or repeated)


def draw_sfx(draw, text, box, fg=(0, 0, 0)):
    """Keep the original ink and give the sound effect a contrasting outline."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if min(w, h) <= 0:
        return False
    stroke_color = (255, 255, 255) if luminance(fg) < 145 else (0, 0, 0)
    return _typeset(draw, text, None, x0, y0, w, h, fg, stroke_color, h, sfx=True)


def line_mask(arr, box):
    """Box ke andar lambi seedhi lines (panel border, frame): inhe mitana nahi hai."""
    x0, y0, x1, y1 = box
    region = arr[y0:y1, x0:x1]
    if region.size == 0:
        return None
    gray = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
    dark = (gray < 110).astype(np.uint8)
    h, w = dark.shape
    hor = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, max(15, int(w * 0.6))), np.uint8))
    ver = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((max(15, int(h * 0.6)), 1), np.uint8))
    return cv2.dilate(hor | ver, np.ones((3, 3), np.uint8), iterations=1)


def _slot(area, y, height, width, center):
    """A contiguous span that is safe across the full height of the ink."""
    if area is None:
        return 0, width
    cols = area[y:y + height].all(axis=0)
    edges = np.flatnonzero(np.diff(cols, prepend=False, append=False))
    return max(zip(edges[::2], edges[1::2]),
               key=lambda ab: ab[1] - ab[0] - abs((ab[0] + ab[1]) / 2 - center) * .35,
               default=(0, 0))


_DEPENDENT = frozenset("है हैं हूँ हो था थी थे थीं का की के को से ने पर में तक भी ही".split())


def _oval_lines(draw, words, font, count, lengths, capacities=None):
    """Distribute whole words across short ends and a wider middle."""
    shaped = capacities is not None
    if not (2 if shaped else 3) <= count <= min(9, len(words)) or len(words) > 40:
        return None
    def advance(s):
        if s not in lengths:
            lengths[s] = draw.textlength(s, font=font)
        return lengths[s]
    space = advance(" ")
    widths = [0]
    for word in words:
        widths.append(widths[-1] + advance(word) + space)
    if shaped:
        if min(capacities) <= 0:
            return None
        weights = [w / max(capacities) for w in capacities]
    else:
        weights = [1 - .38 * ((2 * i / (count - 1)) - 1) ** 2 for i in range(count)]
    unit = (widths[-1] - count * space) / sum(weights)
    # A break cannot split a Devanagari cluster. Exact shaped ink is checked
    # separately against the mask after choosing the word boundaries.
    states = {0: (0, ())}
    for row, weight in enumerate(weights):
        following = {}
        for start, (cost, lines) in states.items():
            for end in range(start + 1, len(words) - (count - row - 1) + 1):
                width = widths[end] - widths[start] - space
                if shaped and width > capacities[row]:
                    break
                score = cost + (width / weight - unit) ** 2
                if shaped and start:
                    # Prefer keeping postpositions and auxiliaries with their phrase.
                    if words[start].rstrip("।?!…,") in _DEPENDENT:
                        score += (.5 * unit) ** 2
                    if end == len(words) and end == start + 1 and width < .55 * unit:
                        score += unit ** 2
                if end not in following or score < following[end][0]:
                    following[end] = score, lines + (end,)
        states = following
    if len(words) not in states:
        return None
    breaks = states[len(words)][1]
    return tuple(" ".join(words[a:b]) for a, b in zip((0,) + breaks, breaks))


def _typeset(draw, text, area, ox, oy, w, h, fg, bg, thickness, sfx=False, weight=None):
    """Fit actual shaped glyphs, including vowel marks and strokes."""
    from PIL import Image
    if not text.strip() or min(w, h) < 2:
        return False
    alternate = None
    max_block = h
    if area is None:
        cx, cy, width = w / 2, h / 2, w
    else:
        ys, xs = np.nonzero(area)
        if not len(xs):
            return False
        cx, cy = xs.mean(), ys.mean()
        width = int(xs.max() - xs.min() + 1)
        # A divider or an inward notch can put the centroid in empty space.
        # Keep the normal layout candidate and try the broadest band too.
        center_row = int(cy)
        if not area[center_row, int(cx)] or np.count_nonzero(area[center_row]) < width * .55:
            spans = np.count_nonzero(area, axis=1)
            # A narrow divider may fit inside the inter-line gap.
            occupied = cv2.morphologyEx((spans > 0).astype(np.uint8)[:, None],
                                        cv2.MORPH_CLOSE, np.ones((5, 1), np.uint8))
            runs = np.flatnonzero(np.diff(occupied.ravel() > 0, prepend=False, append=False))
            max_block = int(np.max(runs[1::2] - runs[::2]))
            edges = np.flatnonzero(np.diff(spans >= spans.max() * .6, prepend=False, append=False))
            start, end = max(zip(edges[::2], edges[1::2]),
                             key=lambda ab: spans[ab[0]:ab[1]].sum())
            alternate = (int(start) + int(end)) // 2
    top_size = min(110, h * 2) if sfx else min(48, max(14, (thickness or 32) * 1.5), h * 2)

    def layout(size):
        font = get_font(size, weight or (b"ExtraBold" if sfx else b"SemiBold"))
        stroke = max(1, size // (8 if sfx else 12))
        gap = max(1, size // 10)
        tried = set()
        lengths = {}
        bounds = {}
        slots = {}

        def measure(line):
            if line not in bounds:
                bounds[line] = draw.textbbox((0, 0), line, font=font, stroke_width=stroke)
            return bounds[line]

        def shaped_lines(lines):
            # Estimate available widths from this wrap, then check the new ink
            # against the mask again because changing words can change row height.
            if sfx or not 2 <= len(lines) <= 9:
                return None
            words = " ".join(lines).split()
            if not len(lines) < len(words) <= 40:
                return None
            heights = [measure(line)[3] - measure(line)[1] for line in lines]
            total = sum(heights) + gap * (len(lines) - 1)
            if total > max_block:
                return None
            y = min(h - total, max(0, round(cy - total / 2)))
            capacities = []
            for bh in heights:
                if (y, bh) not in slots:
                    slots[y, bh] = _slot(area, y, bh, w, cx)
                a, b = slots[y, bh]
                capacities.append(b - a - 2 * stroke)
                y += bh + gap
            return _oval_lines(draw, words, font, len(lines), lengths, capacities)

        def choices():
            counts = set()
            refined = set()
            for factor in ((1,) if area is None else (1, .84, .68, .52, .38)):
                lines = tuple(balanced_wrap(draw, text, font, max(1, width * factor - 2 * stroke), lengths))
                if len(lines) not in refined:
                    refined.add(len(lines))
                    shaped = shaped_lines(lines)
                    if shaped:
                        yield shaped
                yield lines
                if area is None:
                    continue
                words = " ".join(lines).split()
                for count in (len(lines), len(lines) + 1):
                    if count in counts or count * size * .8 > max_block:
                        continue
                    counts.add(count)
                    oval = _oval_lines(draw, words, font, count, lengths)
                    if oval:
                        yield oval

        for lines in choices():
            if lines in tried:
                continue
            tried.add(lines)
            boxes = [measure(line) for line in lines]
            total = sum(b - t for _, t, _, b in boxes) + gap * (len(lines) - 1)
            if total > max_block:
                continue
            mid = min(h - total, max(0, round(cy - total / 2)))
            step = min(size // 3, (h - total) // 2)
            offsets = (0, -step, step) if area is not None and step else (0,)
            if alternate is not None:
                extra = alternate - total // 2 - mid
                # The widest rows of a divided oval sit next to the divider.
                # Try both ends of that band as well as its midpoint.
                offsets = tuple(dict.fromkeys((extra, int(end)-total-mid,
                                                int(start)-mid, *offsets)))
            for offset in offsets:
                y = mid + offset
                if y < 0 or y + total > h:
                    continue
                pos = []
                for left, top, right, bottom in boxes:
                    bh, bw = bottom - top, right - left
                    if (y, bh) not in slots:
                        slots[y, bh] = _slot(area, y, bh, w, cx)
                    a, b = slots[y, bh]
                    if bw > b - a:
                        break
                    x = min(b - bw, max(a, round(cx - bw / 2)))
                    pos.append((int(ox + x - left), int(oy + y - top)))
                    y += bh + gap
                else:
                    return font, stroke, lines, pos, boxes
        return None

    best = None
    lo, hi = 10, int(top_size)
    while lo <= hi:
        size = (lo + hi) // 2
        candidate = layout(size)
        if candidate:
            best, lo = candidate, size + 1
        else:
            hi = size - 1
    if best:
        # Avoid a small dangling last word when a slightly smaller complete
        # layout saves a line. Never shrink SFX or reflow an explicit break.
        if (area is not None and not sfx and "\n" not in text and len(best[2]) >= 3
                and len(best[2][-1].split()) == 1):
            last = best[4][-1]
            if last[2]-last[0] < .42 * max(r-l for l, _, r, _ in best[4]):
                size = best[0].size
                for smaller in dict.fromkeys((round(size*.95), round(size*.90))):
                    if not 10 <= smaller < size:
                        continue
                    compact = layout(smaller)
                    if compact and len(compact[2]) < len(best[2]):
                        best = compact
                        break
        font, stroke, lines, positions, boxes = best
        # Add breathing room only after choosing the font, never at its expense.
        if not sfx and 2 <= len(lines) <= 9:
            extra = max(1, font.size // 12)
            spread = []
            for i, (line, (x, y)) in enumerate(zip(lines, positions)):
                y += round((i - (len(lines) - 1) / 2) * extra)
                l, t, r, b = draw.textbbox((x - ox, y - oy), line, font=font, stroke_width=stroke)
                if t < 0 or b > h or l < 0 or r > w:
                    break
                if area is not None and not area[t:b, l:r].all():
                    break
                spread.append((x, y))
            else:
                positions = spread
        for i, (line, pos) in enumerate(zip(lines, positions)):
            if getattr(draw, "_review_rows", None) is not None:
                l, t, r, b = boxes[i]
                draw._review_rows.append((pos[0]+l, pos[1]+t, pos[0]+r, pos[1]+b))
            draw.text(pos, line, font=font, fill=_line_fg(fg, i, len(lines)),
                      stroke_width=stroke, stroke_fill=bg)
        return True

    # A long unbreakable word can exceed even the minimum font. Scale
    # the complete shaped block together so no conjunct is split.
    font = get_font(18, weight or (b"ExtraBold" if sfx else b"SemiBold"))
    slots = []
    for height in sorted({max(1, int(h * f)) for f in (1, .9, .75, .6, .45, .3, .15)}):
        for center in (cy,) if alternate is None else (cy, alternate):
            y = min(h-height, max(0, round(center-height/2)))
            a, b = _slot(area, y, height, w, cx)
            slots.append((int(a), int(b), y, height))
    # Choose the largest readable scale before rasterizing the shaped block.
    best = None
    lengths, bounds, seen = {}, {}, set()
    factors = (1.6,) if sfx or " " not in text else (1.6, 1, 2.2, .75)
    for factor in factors:
        lines = tuple(balanced_wrap(draw, text, font, max(40, width * factor), lengths))
        if lines in seen:
            continue
        seen.add(lines)
        for line in lines:
            if line not in bounds:
                bounds[line] = draw.textbbox((0, 0), line, font=font, stroke_width=1)
        boxes = [bounds[line] for line in lines]
        tw = max(1, max(r-l for l, t, r, b in boxes))
        th = sum(b-t+2 for l, t, r, b in boxes)
        option = max((min((b-a)/tw, height/th, 1), a, b, y, height)
                     for a, b, y, height in slots)
        if best is None or option[0] > best[0][0]:
            best = option, lines, boxes, tw, th
    (scale, a, b, y, height), lines, boxes, tw, th = best
    if scale <= 0:
        return False
    tile = Image.new("RGBA", (tw, th))
    ink = ImageDraw.Draw(tile)
    row = 0
    for i, (line, (left, top, right, bottom)) in enumerate(zip(lines, boxes)):
        ink.text(((tw-right+left)//2-left, row-top), line, font=font,
                 fill=_line_fg(fg, i, len(lines)), stroke_width=1, stroke_fill=bg)
        row += bottom-top+2
    tile = tile.resize((max(1, int(tw*scale)), max(1, int(th*scale))), Image.Resampling.LANCZOS)
    at = (int(ox + (a+b-tile.width)//2), int(oy + y + (height-tile.height)//2))
    if getattr(draw, "_review_rows", None) is not None:
        draw._review_rows.append((*at, at[0]+tile.width, at[1]+tile.height))
    if draw._image.mode == "RGBA":
        draw._image.alpha_composite(tile, dest=at)
    else:
        draw._image.paste(tile, at, tile)
    return True


def draw_in_mask(draw, text, mask, ox, oy, fg, bg, thickness, tbox=None, weight=None):
    """Bubble ki asli shape mein text fit karo (oval ho ya tircha)."""
    # chhote bubble mein kinare se kam jagah chhodo (6 px ek chhote bubble ka bada hissa kha jaata hai)
    hh, ww = mask.shape
    pad = int(max(3, min(6, min(hh, ww) / 20)))
    # kinare par 0 ki patti: warna erode/distance transform mask ke kinare ko bubble ka andar samajhte hain
    P = pad + 2
    mask = (mask != 0).astype(np.uint8)
    padded = np.pad(mask, P)
    inner = cv2.erode(padded, np.ones((3, 3), np.uint8), iterations=pad)[P:-P, P:-P]
    if tbox is not None and tbox[2] > tbox[0]:
        # bubble bahut bada (page ke safed hisse se juda): asli text ke aas-paas tak hi
        x0, y0, x1, y1 = tbox
        w, h = x1 - x0, y1 - y0
        if inner.sum() > 6 * max(1, w * h):
            lim = np.zeros_like(inner)
            ex, ey = int(w * 0.6) + 20, int(h * 0.4) + 20
            lim[max(0, y0 - oy - ey):max(0, y1 - oy + ey), max(0, x0 - ox - ex):max(0, x1 - ox + ex)] = 1
            inner = inner & lim
    if inner.sum() < 50:
        inner = mask
    if tbox is not None and inner.size <= 750000:
        # Erosion can disconnect an adjacent lobe or the white gutter. Keep
        # only the body under this dialogue when the source clearly picks one.
        x,y,r,b = tbox
        roi = np.s_[max(0,y-oy):max(0,b-oy), max(0,x-ox):max(0,r-ox)]
        n, labels = cv2.connectedComponents(inner, connectivity=4)
        if n > 2 and inner[roi].size:
            votes = np.bincount(labels[roi].ravel(), minlength=n)
            k = 1 + int(votes[1:].argmax())
            if votes[k] >= max(50, .55*(r-x)*(b-y), .90*votes[1:].sum()):
                inner = (labels == k).astype(np.uint8)
    return _typeset(draw, text, inner, ox, oy, ww, hh, fg, bg, thickness, weight=weight)


# ---------------- ML detector wale groups (kind = "bubble" / "free") ----------------
def _ellipse_mask(w, h, shrink=0.06):
    m = np.zeros((h, w), np.uint8)
    cv2.ellipse(m, (w // 2, h // 2), (max(1, int(w * (0.5 - shrink))), max(1, int(h * (0.5 - shrink)))),
                0, 0, 360, 1, -1)
    return m


def _is_flat(arr, box):
    x0, y0, x1, y1 = box
    region = arr[max(0, y0 - 6):y1 + 6, max(0, x0 - 6):x1 + 6]
    if region.size == 0:
        return True
    g = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)
    border = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    return border.std() < 18


def _interior(arr, ebox, around=None):
    """Text ke chaaron taraf ka band safed (ya bubble rang) hissa: mitana isi ke andar.
    Return ebox jitna mask, ya None agar safed area na mile."""
    H, W = arr.shape[:2]
    x0, y0, x1, y1 = around or ebox
    pad = 12
    X0, Y0, X1, Y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    # text box bubble se bahar nikla ho to bhi khidki use poora ghere (warna mask ka size alag, page fail)
    X0, Y0, X1, Y1 = min(X0, ebox[0]), min(Y0, ebox[1]), max(X1, ebox[2]), max(Y1, ebox[3])
    gray = cv2.cvtColor(arr[Y0:Y1, X0:X1], cv2.COLOR_RGB2GRAY)
    bright = (gray > 170).astype(np.uint8)
    n, labels = cv2.connectedComponents(bright, connectivity=4)
    ex0, ey0, ex1, ey1 = ebox
    inner = labels[ey0 - Y0:ey1 - Y0, ex0 - X0:ex1 - X0]
    if inner.size == 0 or n < 2:
        return None
    counts = np.bincount(inner.ravel(), minlength=n)
    counts[0] = 0
    k = int(counts.argmax())
    if counts[k] < 0.25 * inner.size:
        return None
    comp = (labels == k).astype(np.uint8)
    cs, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(comp)
    cv2.drawContours(filled, [max(cs, key=cv2.contourArea)], -1, 1, -1)  # text ke chhed bhar do
    filled = cv2.erode(filled, np.ones((3, 3), np.uint8), iterations=2)   # outline se door
    return filled[ey0 - Y0:ey1 - Y0, ex0 - X0:ex1 - X0]


def _erase(arr, ebox, m, bg, around=None):
    """m (text mask) ko bubble ke andar tak seemit karke bg rang bharo."""
    inside = _interior(arr, ebox, around)
    if inside is not None:
        m = m & inside
    m = _drop_edge_blobs(m)
    if around is not None:
        l,t,r,b = around
        x,y,u,v = ebox
        if (r-l)*(b-t) > 3*(u-x)*(v-y):
            # An oval outline may cross two sides of a text-box corner.
            # Check undilated pixels so nearby letters don't join the outline.
            gray = cv2.cvtColor(arr[y:v,x:u], cv2.COLOR_RGB2GRAY)
            ink = (np.abs(gray.astype(np.int16)-int(luminance(bg))) > 55).astype(np.uint8)
            _, labels = cv2.connectedComponents(ink)
            crossing = np.intersect1d(labels[[0,-1],:], labels[:,[0,-1]])
            if np.any(crossing):
                border = np.isin(labels, crossing[crossing != 0]).astype(np.uint8)
                m = m & (1 - cv2.dilate(border, None, iterations=2))
    arr[ebox[1]:ebox[3], ebox[0]:ebox[2]][m.astype(bool)] = bg


def _drop_edge_blobs(m):
    """Dabbe ke kinare ko chhoota bada tukda text nahi (tirche panel ke bahar page ka kona): use mat mitao.
    Asli text kinare tak nahi aata (dabba text se 6 px bada)."""
    m = m.astype(np.uint8)
    h, w = m.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    drop = [i for i in range(1, n)
            if st[i, cv2.CC_STAT_AREA] > 0.04 * h * w
            and (st[i, cv2.CC_STAT_LEFT] == 0 or st[i, cv2.CC_STAT_TOP] == 0
                 or st[i, cv2.CC_STAT_LEFT] + st[i, cv2.CC_STAT_WIDTH] >= w
                 or st[i, cv2.CC_STAT_TOP] + st[i, cv2.CC_STAT_HEIGHT] >= h)]
    if drop:
        m = m & ~np.isin(lab, drop)
    return m


def _bubble_shape(arr, bbox, bg, text_box=None):
    """Bubble ki asli shape (chaukor, tircha, jude bubble ka apna hissa): bubble rang ka sabse bada
    hissa jo beech mein hai, chhed (text) bhar ke. bbox ke size ka 0/1 mask, ya None."""
    bx0, by0, bx1, by1 = bbox
    bub = arr[by0:by1, bx0:bx1]
    if bub.size == 0 or min(bub.shape[:2]) < 12:
        return None
    gray = cv2.cvtColor(bub, cv2.COLOR_RGB2GRAY).astype(np.int16)
    same = (np.abs(gray - int(luminance(bg))) < 45).astype(np.uint8)
    # In a loose detection the largest white region may be the gutter.
    # Seal narrow outline gaps and follow the OCR centre instead.
    if text_box is not None:
        x,y,r,b = text_box
        h,w = same.shape
        cx,cy = (x+r)//2-bx0, (y+b)//2-by0
        if (0 <= cx < w and 0 <= cy < h and w*h > 2*(r-x)*(b-y)
                and min(r-x,b-y) >= 16):
            roi = np.s_[max(0,y-by0):b-by0, max(0,x-bx0):r-bx0]
            for gap in (3, 7, 14):
                core = cv2.erode(same, None, iterations=gap)
                _, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=4)
                # A leftover letter or the gutter can cover the centre pixel.
                # Choose the component supporting most of the source lettering.
                votes = np.bincount(labels[roi].ravel())
                if len(votes) < 2:
                    break
                k = 1 + int(votes[1:].argmax())
                l,t,cw,ch,_ = stats[k]
                if (l > 0 and t > 0 and l+cw < w and t+ch < h
                        and cw >= .75*(r-x) and ch >= .75*(b-y)):
                    contours, _ = cv2.findContours((labels == k).astype(np.uint8),
                                                    cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    inside = np.zeros_like(same)
                    cv2.drawContours(inside, contours, -1, 1, -1)
                    if inside[roi].sum() >= .65*(r-x)*(b-y):
                        return inside
    n, lab = cv2.connectedComponents(same, connectivity=4)
    if n < 2:
        return None
    h, w = same.shape
    c = lab[h // 4:h - h // 4, w // 4:w - w // 4]
    cnt = np.bincount(c.ravel(), minlength=n)
    cnt[0] = 0
    k = int(cnt.argmax())
    if cnt[k] == 0:
        return None
    comp = (lab == k).astype(np.uint8)
    # bubble ke bahar ka safed page juda ho to component bbox ke kinaron tak phail jaata: tab mat lo
    edge = comp[0].sum() + comp[-1].sum() + comp[:, 0].sum() + comp[:, -1].sum()
    if edge > 0.5 * (2 * w + 2 * h):
        return None
    cs, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(comp)
    cv2.drawContours(filled, [max(cs, key=cv2.contourArea)], -1, 1, -1)
    if filled.sum() < 0.35 * h * w:
        return None
    return cv2.erode(filled, np.ones((3, 3), np.uint8), iterations=2)


def _clean_seam_letters(arr, orig, group, ebox, bg):
    """Recover a line of glyphs excluded by the usual edge-blob protection."""
    x,y,r,b = group["box"]
    l,t,u,v = ebox
    thickness = float(group["thickness"])
    if (not 8 <= thickness <= 100 or (u-l)*(v-t) > 200000
            or max(bg)-min(bg) > 12 or not (min(bg) >= 235 or max(bg) <= 20)
            or not re.search(r"[A-Za-z]{3}", group.get("text") or "")):
        return
    tile = arr[t:v,l:u]
    gray = cv2.cvtColor(tile, cv2.COLOR_RGB2GRAY)
    light = min(bg) >= 235
    surviving = gray < 95 if light else gray > 160
    if np.count_nonzero(surviving) < 20:
        return
    source = orig[t:v,l:u]
    level = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY)
    delta = cv2.absdiff(level, np.full_like(level, int(luminance(bg))))
    if np.count_nonzero(delta <= 15) < .70 * delta.size:
        return
    # Classify whole source components, even after the first pass broke up
    # their strokes. A contour crossing either lateral edge is never a letter.
    _, labels, stats, _ = cv2.connectedComponentsWithStats((delta > 35).astype(np.uint8))
    candidates = []
    for k,(a,c,w,h,n) in enumerate(stats[1:], 1):
        if (a < 2 or a+w > u-l-2 or a+l < x-3 or a+w+l > r+3
                or not .35*thickness <= h <= 1.7*thickness
                or not 2 <= w <= 2.6*thickness or n < 10 or n > .85*w*h
                or w > 3*h or (c <= 1 and c+h >= v-t-1)):
            continue
        if not ((y <= 2 and c <= .35*thickness) or
                (b >= len(arr)-2 and v-t-c-h <= .35*thickness)):
            continue
        candidates.append((k,c+h/2,h))
    if not 3 <= len(candidates) <= 100:
        return
    accepted = [k for k,mid,h in candidates if sum(
        abs(mid-other) <= .32*thickness and .55*h <= height <= 1.8*h
        for _,other,height in candidates) >= 3]
    if not accepted:
        return
    letters = np.isin(labels, accepted)
    if not (letters & surviving).any():
        return
    pixels = source[letters]
    if np.count_nonzero(np.ptp(pixels, axis=1) > 28) > .08*len(pixels):
        return
    clean = cv2.dilate(letters.astype(np.uint8), None, iterations=1).astype(bool)
    tile[clean & (letters | (labels == 0))] = bg


def erase_ml(img, groups, ready_sounds=None):
    """Translation se pehle hi saare text mitao (AI ke jawab ke intezaar ke saath-saath chalta hai).
    Return (orig_arr, erased_arr, plans) - plans[i] = group i ke likhne ki jagah."""
    import inpaint
    orig = np.array(img.convert("RGB"))
    arr = orig.copy()
    H, W = arr.shape[:2]
    plans = []
    for index, g in enumerate(groups):
        x0, y0, x1, y1 = g["box"]
        p = 6
        ebox = (max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p))
        # This renderer rebuilds the background from the original patch itself.
        # Keep its tile separate so adjacent repairs never sample Hindi lettering.
        target = ready_sounds.get(index) if ready_sounds else None
        if target and is_sfx(target) and g["kind"] == "free" and not g.get("bbox"):
            px, py = max(6, (x1-x0)//10), max(6, (y1-y0)//10)
            pad = max(px, py)
            context = (max(0,x0-px), max(0,y0-py), min(W,x1+px), min(H,y1+py))
            isolated = all(j == index or b[2] <= x0-pad or b[0] >= x1+pad or
                           b[3] <= y0-pad or b[1] >= y1+pad
                           for j, b in enumerate(other["box"] for other in groups))
            if isolated and not text_blur(orig, context):
                l,t,r,b = ebox
                tile = _outlined_gradient(orig[t:b,l:r], target.lstrip("\x01").strip())
                if tile is not None:
                    plans.append(("ready", ebox, (target, tile), 0, 0, None, g["thickness"]))
                    continue
        bg = bg_color(arr, ebox, pad=2)
        if g["kind"] == "bubble" and g.get("bbox"):
            bx0, by0, bx1, by1 = g["bbox"]
            bbg = bg_color(arr, (bx0 + (bx1 - bx0) // 4, by0 + (by1 - by0) // 4,
                                 bx1 - (bx1 - bx0) // 4, by1 - (by1 - by0) // 4), pad=0)
            # lagbhag safed (rang nahi) = pura safed; halka peela / gulabi bubble apne rang mein hi bharo
            chroma = max(bbg) - min(bbg)
            bg = (255, 255, 255) if luminance(bbg) > 200 and chroma < 14 else bbg
            sample = _bubble_glow(orig, g) if max(bg) <= 110 else None
            if sample:
                (_, _, radius, distance), bg = sample
                arr[y0:y1,x0:x1][distance <= 2*radius] = bg
            # text pixels mitao (bubble outline bachi rahe: sirf text box ke andar)
            m = inpaint.text_mask(arr, ebox, grow=3)
            if m is not None:
                _erase(arr, ebox, m, bg, around=g["bbox"])
            if not sample and (y0 <= 2 or y1 >= H-2):
                _clean_seam_letters(arr, orig, g, ebox, bg)
            shape = _bubble_shape(arr, g["bbox"], bg, g["box"])
            if shape is not None:
                # tight text box ke bahar bache letter ke tukde: bubble ke andar, text ke paas ke gehre pixel bhi mitao
                gr = int(max(6, g["thickness"] * 1.2))
                sx0, sy0 = max(bx0, ebox[0] - gr), max(by0, ebox[1] - gr)
                sx1, sy1 = min(bx1, ebox[2] + gr), min(by1, ebox[3] + gr)
                if sx1 > sx0 and sy1 > sy0:
                    reg = arr[sy0:sy1, sx0:sx1]
                    diff = np.abs(reg.astype(np.int16) - np.array(bg, np.int16)).max(axis=2) > 35
                    sel = diff & shape[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0].astype(bool)
                    # Outside the OCR box, only clear fragments touching the text.
                    _, labels = cv2.connectedComponents(sel.astype(np.uint8))
                    touched = np.unique(labels[max(0, ebox[1]-sy0):ebox[3]-sy0,
                                                max(0, ebox[0]-sx0):ebox[2]-sx0])
                    fragments = np.isin(labels, touched[touched != 0]).astype(np.uint8)
                    clean = cv2.dilate(fragments, np.ones((3, 3), np.uint8))
                    protected = line_mask(arr, (sx0, sy0, sx1, sy1))
                    if protected is not None:
                        clean &= 1 - protected
                    reg[(clean & shape[sy0 - by0:sy1 - by0, sx0 - bx0:sx1 - bx0]).astype(bool)] = bg
            # Hindi: bubble ki asli shape (mili to), warna andar ka oval
            bub = arr[by0:by1, bx0:bx1]
            em = shape if shape is not None else _ellipse_mask(bx1 - bx0, by1 - by0)
            gray = cv2.cvtColor(bub, cv2.COLOR_RGB2GRAY).astype(np.int16)
            same = (np.abs(gray - int(luminance(bg))) < 60).astype(np.uint8)
            same = cv2.morphologyEx(same, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
            mask = em & same
            if mask.sum() < 0.3 * em.sum():
                mask = em
            plans.append(("mask", ebox, mask, bx0, by0, bg, g["thickness"] * 1.3))
        else:
            flat = not g.get("_ko_sound") and _is_flat(arr, g["box"])
            if flat:
                m = inpaint.text_mask(arr, ebox, grow=4)
                lines = line_mask(arr, ebox)
                if m is not None and lines is not None:
                    m = m & (1 - lines)  # panel ki border mat mitao
            else:
                # art par: box ko 10% bada karke, uske andar band letters (kaale + safed outline)
                bx0, by0, bx1, by1 = g["box"]
                px, py = max(6, (bx1 - bx0) // 10), max(6, (by1 - by0) // 10)
                ebox = (max(0, bx0 - px), max(0, by0 - py), min(W, bx1 + px), min(H, by1 + py))
                m = inpaint.content_mask(arr, ebox)
                if m is None:  # kuch na mila: purana tarika
                    lm = inpaint.letter_mask(arr, ebox, grow=5)
                    tm = inpaint.text_mask(arr, ebox, grow=2)
                    m = lm if tm is None else np.maximum(lm, tm & cv2.dilate(lm, np.ones((9, 9), np.uint8)))
            if m is not None:
                if flat:
                    _erase(arr, ebox, m, bg)
                else:
                    # Reuse the original artwork boundaries even after inpainting.
                    allowed = inpaint.artwork_limits(arr, ebox, g["box"])
                    if g.get("_ko_sound") and luminance(bg) < 120:
                        # Include glowing stroke tips inside the confirmed lettering.
                        gray = cv2.cvtColor(arr[by0:by1, bx0:bx1], cv2.COLOR_RGB2GRAY)
                        highlights = (gray > 175).astype(np.uint8)
                        if .01 < highlights.mean() < .35:
                            glow = cv2.dilate(highlights, np.ones((11, 11), np.uint8))
                            m = m.copy()
                            m[by0-ebox[1]:by1-ebox[1], bx0-ebox[0]:bx1-ebox[0]] |= glow
                    m = m & allowed
                    if not m.any():
                        plans.append(("box", ebox, None, 0, 0, bg, g["thickness"]))
                        continue
                    full = np.zeros((H, W), np.uint8)
                    full[ebox[1]:ebox[3], ebox[0]:ebox[2]] = m
                    inpaint.inpaint_region(arr, full, ebox)
                    # doosra pass: pehli baar ke baad bhi letter ke tukde bache hon to sirf wahi dobara
                    left = inpaint.letter_mask(arr, ebox, grow=3)
                    if left is not None and (left & m).sum() > 0.08 * max(1, m.sum()):
                        full[ebox[1]:ebox[3], ebox[0]:ebox[2]] = (
                            left & allowed & cv2.dilate(m, np.ones((5, 5), np.uint8)))
                        inpaint.inpaint_region(arr, full, ebox)
                    bg = bg_color(arr, ebox, pad=2)
            plans.append(("box", ebox, None, 0, 0, bg, g["thickness"]))
    _split_shared(plans, groups)
    return orig, arr, plans


def _box_dist(box, x0, y0, w, h):
    """(h, w) grid par har pixel ki box se doori (box ke andar 0). Grid ka kona (x0, y0) page par."""
    xs = np.arange(x0, x0 + w, dtype=np.float32)[None, :]
    ys = np.arange(y0, y0 + h, dtype=np.float32)[:, None]
    dx = np.maximum(np.maximum(box[0] - xs, xs - box[2]), 0)
    dy = np.maximum(np.maximum(box[1] - ys, ys - box[3]), 0)
    return np.sqrt(dx * dx + dy * dy)


def _split_shared(plans, groups):
    """Jude hue bubbles (do safed bubble bina line ke mile hue): ek ki likhne wali jagah mein doosre ka
    hissa bhi aa jaata hai, aur dono anuvaad ek hi jagah ek ke upar ek likhe jaate the.
    Har pixel usi text ka jiske asli text box ke wo sabse paas hai."""
    boxes = [g["box"] for g in groups]
    for i, plan in enumerate(plans):
        if plan[0] != "mask":
            continue
        kind, ebox, mask, ox, oy, bg, thick = plan
        h, w = mask.shape
        others = [(j,b) for j, b in enumerate(boxes) if j != i
                  and b[0] < ox + w and b[2] > ox and b[1] < oy + h and b[3] > oy]
        if not others:
            continue
        own = _box_dist(boxes[i], ox, oy, w, h)
        keep = np.ones_like(mask, dtype=bool)
        for j, b in others:
            other = _box_dist(b, ox, oy, w, h)
            keep &= own <= other
            if j >= len(plans) or plans[j][0] != "mask":
                continue
            # Intersecting OCR rectangles both have distance zero. Assign
            # tied pixels once, in page coordinates even for offset masks.
            ys, xs = np.nonzero(keep & (own == other))
            if len(xs):
                a = boxes[i]
                x, y = 2*(xs+ox), 2*(ys+oy)
                da = (x-a[0]-a[2])**2 + (y-a[1]-a[3])**2
                db = (x-b[0]-b[2])**2 + (y-b[1]-b[3])**2
                keep[ys,xs] = da <= db if i < j else da < db
        new = (mask.astype(bool) & keep).astype(mask.dtype)
        for j, (left, top, right, bottom) in enumerate(boxes):
            if (j != i and groups[j].get("kind") == "free" and left < ox+w
                    and right > ox and top < oy+h and bottom > oy):
                new[max(0,top-oy-4):bottom-oy+4, max(0,left-ox-4):right-ox+4] = 0
        # A short reply may own very little of an oversized shared bubble.
        # Keep its partition if it still covers the original lettering.
        l,t,r,b = boxes[i]
        covered = new[max(0,t-oy):max(0,b-oy), max(0,l-ox):max(0,r-ox)].sum()
        if new.sum() >= 0.15 * max(1, mask.sum()) or covered >= max(100, .75*(r-l)*(b-t)):
            plans[i] = (kind, ebox, new, ox, oy, bg, thick)


def text_color(crop):
    """Original text ka rang (comic-translate ka tarika, Apache-2.0): kinaron se background,
    Otsu se text pixels, unka median. Lagbhag sleti = kaala / safed. Pakka na ho to None."""
    if crop is None or crop.ndim != 3 or min(crop.shape[:2]) < 8:
        return None
    h, w = crop.shape[:2]
    bw = max(2, min(h, w) // 8)
    if h <= 2 * bw or w <= 2 * bw:
        return None
    ring = np.concatenate([crop[:bw, bw:-bw].reshape(-1, 3), crop[-bw:, bw:-bw].reshape(-1, 3),
                           crop[bw:-bw, :bw].reshape(-1, 3), crop[bw:-bw, -bw:].reshape(-1, 3)]).astype(np.float64)
    bg = np.median(ring, axis=0)
    flat = crop.reshape(-1, 3).astype(np.float64)
    dist = np.sqrt(((flat - bg) ** 2).sum(1))
    d8 = np.clip(dist, 0, 255).astype(np.uint8).reshape(-1, 1)
    t, _ = cv2.threshold(d8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    sel = dist > max(float(t), 25.0)
    if sel.sum() < 15:
        return None
    px = flat[sel]
    bl = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    fg = np.percentile(px, 20, axis=0) if bl >= 170 else np.percentile(px, 80, axis=0) if bl <= 85 else np.median(px, axis=0)
    r, g, b = (int(round(v)) for v in fg)
    if max(r, g, b) - min(r, g, b) < 40:  # rang nahi, sleti: kaala ya safed
        return (0, 0, 0) if luminance((r, g, b)) < 128 else (255, 255, 255)
    return (r, g, b)


def _text_pixels(crop):
    """Return the foreground mask, or None for insufficient ink."""
    h, w = crop.shape[:2]
    bw = max(2, min(h, w) // 8)
    if h <= 2 * bw or w <= 2 * bw:
        return None
    ring = np.concatenate([crop[:bw].reshape(-1, 3), crop[-bw:].reshape(-1, 3),
                           crop[:, :bw].reshape(-1, 3), crop[:, -bw:].reshape(-1, 3)]).astype(np.float32)
    bg = np.median(ring, axis=0)
    dist = np.sqrt(((crop.astype(np.float32) - bg) ** 2).sum(2))
    d8 = np.clip(dist, 0, 255).astype(np.uint8)
    t, _ = cv2.threshold(d8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    sel = dist > max(float(t), 25.0)
    return sel if sel.sum() >= 30 else None


def _rot(a, deg, interp=cv2.INTER_NEAREST):
    """a ko uske beech ke chaaron or deg degree (counter-clockwise) ghumao, size wahi."""
    h, w = a.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), deg, 1.0)
    return cv2.warpAffine(a, M, (w, h), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def text_layout(orig, box, within=None):
    """Original text ka jhukaav aur har line ka rang (tircha chat box, rangeen naam + safed message).
    Lautata hai (angle, rows): angle = kitne degree counter-clockwise ghumaane par lines seedhi hoti hain
    (0 = seedha); rows = [(0..1 upar se, rang), ...] sirf jab lines ke rang sach mein alag hon, warna None."""
    x0, y0, x1, y1 = box
    crop = orig[y0:y1, x0:x1]
    if crop.size == 0 or min(crop.shape[:2]) < 14:
        return 0, None
    sel = _text_pixels(crop)
    if sel is None:
        return 0, None
    if within is not None and within.shape == sel.shape and within.any():
        sel = sel & within  # bubble ke bahar (page ka safed kona) text nahi
        if sel.sum() < 30:
            return 0, None
    h, w = sel.shape
    # akshar se bade tukde (panel ke bahar page ka safed kona, frame) text nahi
    n, lab, st, _ = cv2.connectedComponentsWithStats(sel.astype(np.uint8), connectivity=8)
    big = [i for i in range(1, n) if st[i, cv2.CC_STAT_HEIGHT] > 0.45 * h or st[i, cv2.CC_STAT_WIDTH] > 0.45 * w]
    if big:
        sel = sel & ~np.isin(lab, big)
        if sel.sum() < 30:
            return 0, None
    angle = 0
    if h <= 2.5 * w:  # khada (vertical) text nahi
        # chhoti copy, diagonal tak pad (ghumaane par kone na katen); har angle par rows ka profile kitna "nukeela"
        s = min(1.0, 140 / max(h, w))
        b = cv2.resize(sel.astype(np.uint8) * 255, (max(4, int(w * s)), max(4, int(h * s))), interpolation=cv2.INTER_AREA)
        d = int(np.hypot(*b.shape)) + 2
        py, px = (d - b.shape[0]) // 2, (d - b.shape[1]) // 2
        b = np.pad(b, ((py, d - b.shape[0] - py), (px, d - b.shape[1] - px))).astype(np.float32)

        def score(a):
            p = _rot(b, a, cv2.INTER_LINEAR).sum(1)
            return float((p * p).sum())

        base = score(0)
        best = max(range(-30, 31, 3), key=score)
        best = max(range(best - 2, best + 3), key=score)
        # sach mein tircha (>= 3 degree) aur seedhe se saaf behtar: warna seedha hi (galti se ghumana bura dikhta)
        if abs(best) >= 3 and score(best) > base * 1.15:
            angle = best
    # lines (seedha karke) aur unka rang
    if angle:
        selr = _rot(sel.astype(np.uint8), angle) > 0
        cr = _rot(crop, angle, cv2.INTER_LINEAR)
    else:
        selr, cr = sel, crop
    prof = selr.sum(1)
    on = prof > max(1, 0.12 * prof.max())
    rows, i = [], 0
    while i < len(on):
        if on[i]:
            j = i
            while j < len(on) and on[j]:
                j += 1
            if j - i >= 3:
                rows.append((i, j))
            i = j
        else:
            i += 1
    if len(rows) < 2:
        return angle, None
    top, bot = rows[0][0], rows[-1][1]
    out, info = [], []
    for a, b2 in rows:
        px_ = cr[a:b2][selr[a:b2]].astype(np.float32)
        if len(px_) < 10:
            continue
        c = np.median(px_, axis=0)
        r, g, b3 = (int(round(v)) for v in c)
        if max(r, g, b3) - min(r, g, b3) < 40:  # sleti: kaala ya safed
            r = g = b3 = 0 if luminance((r, g, b3)) < 128 else 255
        xs = np.nonzero(selr[a:b2].any(0))[0]
        out.append((((a + b2) / 2 - top) / max(1, bot - top), (r, g, b3)))
        info.append((a, b2, int(xs.max() - xs.min()) if len(xs) else 0))
    cols = [c for _, c in out]

    def cd(c1, c2):
        return sum((p - q) ** 2 for p, q in zip(c1, c2)) ** 0.5

    spread = max((cd(c1, c2) for c1 in cols for c2 in cols), default=0)
    if spread <= 70:
        return angle, None
    # chat / game ka "naam + message": ek chhoti alag rang ki line (naam), uske neeche sab ek rang (message).
    # Upar ki lines (tirche text mein seedha box padosi ka kona pakad leta hai) padosi ki hain: unhe bhi chhodo
    for k in range(0, max(1, len(cols) // 2 + 1)):
        if k + 1 >= len(cols):
            break
        rest = cols[k + 1:]
        if (all(cd(cols[k], c) > 70 for c in rest) and all(cd(rest[0], c) <= 40 for c in rest)
                and info[k][2] < 0.6 * max(i[2] for i in info[k + 1:])):
            a, b2, _ = info[k]
            return angle, {"name": (0, b2 + max(2, (b2 - a) // 3), crop.shape[1], crop.shape[0]),
                           "fg": rest[0], "frac": (info[k + 1][0] - top) / max(1, bot - top)}
    return angle, out


def _name_poly(box, angle, band):
    """Naam wali patti (seedhe kiye crop mein y a..b) ko asli page ke coordinates ka polygon banao."""
    a, b, w, h = band
    x0, y0 = box[0], box[1]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    Mi = cv2.invertAffineTransform(M)
    pts = np.array([[-w, a], [2 * w, a], [2 * w, b], [-w, b]], np.float32)
    pts = cv2.transform(pts[None], Mi)[0]
    return (pts + [x0, y0]).astype(np.int32)


def _derotate_box(box, deg):
    """Tirche text ka seedha (ghumaane se pehle ka) box: bahar wale seedhe box se andar ka asli size."""
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    t = np.radians(abs(deg))
    c, s = np.cos(t), np.sin(t)
    den = c * c - s * s
    w = (W * c - H * s) / den if den > 0.2 else W * 0.8
    h = (H * c - W * s) / den if den > 0.2 else H * 0.8
    w, h = max(w, W * 0.5), max(h, H * 0.3)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (int(cx - w / 2), int(cy - h / 2), int(cx + w / 2), int(cy + h / 2))


def _fit_sound(tile, w, h):
    """Fit shaped letters, outlines and accents together within the source box."""
    from PIL import Image
    bounds = tile.getbbox()
    if not bounds or min(w,h) < 2:
        return None
    tile = tile.crop(bounds)
    sx, sy = w/tile.width, h/tile.height
    # Avoid flattening a word into an unreadable line in extreme boxes.
    limit = min(1., sx, sy) * 1.95
    size = (max(1, round(tile.width*min(sx,limit))),
            max(1, round(tile.height*min(sy,limit))))
    if tile.size != size:
        tile = tile.resize(size, Image.Resampling.LANCZOS)
    return tile


def _angled_sound(out, text, box, fg, angle, sigma, tile=None, curves=None):
    """Rotate the full outline first, then fit visible ink inside the target."""
    from PIL import Image, ImageFilter
    x, y, right, bottom = box
    w, h = right - x, bottom - y
    if min(w, h) < 2:
        return False
    if tile is None:
        l, t, r, b = _derotate_box(box, angle) if angle else box
        # Near the box diagonal, inverse rotation can leave only a few
        # pixels of height. Shape at a readable size before fitting the tilt.
        if angle and b-t < h*.6:
            r, b = l+w, t+h
        tile = Image.new("RGBA", (r - l + 4, b - t + 4))
        if not draw_sfx(ImageDraw.Draw(tile), text, (2, 2, tile.width-2, tile.height-2), fg):
            return False
    bounds = tile.getbbox()
    if curves is not None and bounds and max(w/(bounds[2]-bounds[0]), h/(bounds[3]-bounds[1])) <= 1.95:
        # Premultiply to avoid dark halos where the outline meets transparency.
        pixels = _warp_sound(tile.convert("RGBa"), bounds, curves)
        tile = Image.fromarray(pixels, "RGBa").convert("RGBA")
    elif angle:
        tile = tile.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)
    if sigma:
        tile = tile.filter(ImageFilter.GaussianBlur(sigma))
    tile = _fit_sound(tile, w, h)
    if tile is None:
        return False
    at = (x + (w - tile.width)//2, y + (h - tile.height)//2)
    out.paste(tile, at, tile.getchannel("A"))
    return True


def _pick_fg(orig, ebox, bg):
    """Text ka rang: original se, agar background se saaf alag dikhe; warna kaala / safed."""
    x0, y0, x1, y1 = ebox
    c = text_color(orig[y0:y1, x0:x1])
    if c is not None and abs(luminance(c) - luminance(bg)) >= 90:
        return c
    return (0, 0, 0) if luminance(bg) > 128 else (255, 255, 255)


def _relative_light(rgb):
    v = np.asarray(rgb, dtype=float) / 255
    linear = np.where(v <= .04045, v / 12.92, ((v + .055) / 1.055) ** 2.4)
    return float(linear @ [.2126, .7152, .0722])


def _dialogue_glow(crop, bg):
    """Look for a consistent coloured halo fading out from near-white strokes."""
    if max(bg) > 35 or not 400 <= crop.shape[0]*crop.shape[1] <= 450000:
        return None
    bright = crop.min(axis=2) >= 170
    if not .012 < bright.mean() < .42:
        return None
    distance = cv2.distanceTransform((~bright).astype(np.uint8), cv2.DIST_L2, 5)
    ring = crop[(distance >= 2) & (distance < 4)]
    outer = crop[(distance >= 7) & (distance < 10)]
    if min(len(ring), len(outer)) < 30:
        return None
    color = np.median(ring, axis=0) - bg
    strength = color.max()
    if np.ptp(color) < 20 or strength < 32:
        return None
    hi, lo = color.argmax(), color.argmin()
    if (ring[:,hi].astype(float) - ring[:,lo] > 12).mean() < .65:
        return None
    fade = (np.median(outer[:,hi]) - bg[hi]) / strength
    if fade > .72:
        return None
    radius = float(np.clip(3.5 + 8*fade, 3.5, 9))
    core = tuple(np.median(crop[bright], axis=0).astype(int).tolist())
    return core, np.maximum(color, 0), radius, distance


def _panel_color(crop, background, current):
    """Only recover discarded chromatic ink on a uniform dark panel."""
    h, w = crop.shape[:2]
    if current != (255, 255, 255) or min(w, h) < 16 or max(background) > 45:
        return current
    delta = np.abs(crop.astype(np.int16) - background).max(axis=2)
    if max(delta[0].max(), delta[-1].max(), delta[:, 0].max(), delta[:, -1].max()) > 12:
        return current
    ink = crop[delta > 40]
    if not .01 <= len(ink) / (w * h) <= .32:
        return current
    color = tuple(map(int, np.median(ink, axis=0)))
    if max(color) - min(color) < 60:
        return current
    # Antialiased edges should lie between the ink and background colors.
    vector = np.subtract(color, background, dtype=float)
    pixels = ink.astype(float) - background
    coverage = np.clip((pixels @ vector) / (vector @ vector), 0, 1)
    if (np.abs(pixels - coverage[:, None] * vector).max(axis=1) <= 12).mean() < .98:
        return current
    contrast = (_relative_light(color) + .05) / (_relative_light(background) + .05)
    return color if contrast >= 4.5 else current


def title_palette(patch, ink):
    """Sample only stroke interiors. Interpolate in both axes across letter gaps."""
    core = cv2.erode(ink.astype(np.uint8), np.ones((3, 3), np.uint8))
    if core.sum() < 100:
        return None
    x, y, w, h = cv2.boundingRect(core)
    weight = core[y:y+h, x:x+w].astype(np.float32)
    samples = patch[y:y+h, x:x+w].astype(np.float32) * weight[..., None]
    def smooth(arr):
        grid = cv2.resize(arr, (48, 32), interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(grid, (0, 0), 2.0)
    density = smooth(weight)
    rgb = smooth(samples)
    if density.min() < .001:
        # Short centered lines leave corners empty. Use a row average only
        # when the measured ink in each row is already nearly uniform.
        if density.mean(axis=1).min() < .01:
            return None
        rows = rgb.sum(axis=1, keepdims=True) / density.sum(axis=1)[:, None, None]
        valid = density > .08
        if not valid.any() or np.percentile(np.abs(rgb[valid] / density[valid, None]
                                                    - np.broadcast_to(rows, rgb.shape)[valid]), 95) > 18:
            return None
        palette = rows
    else:
        palette = rgb / density[..., None]
    return np.clip(np.rint(palette), 0, 255).astype(np.uint8)


def _art_sound_ink(patch, cleaned):
    """Sample only saturated strokes already removed by the cleanup pass."""
    gray = cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)
    low, high = cv2.minMaxLoc(gray)[:2]
    src = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    if high > 100 and low < 155:
        # White outlines can keep darker lettering legible on mixed artwork.
        # Only sample enclosed regions that actually changed during cleanup.
        white = cv2.inRange(patch, (225, 225, 225), (255, 255, 255))
        if not .02 < cv2.countNonZero(white) / white.size < .35:
            return None
        enclosed = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        outside = cv2.copyMakeBorder(enclosed, 1, 1, 1, 1, cv2.BORDER_CONSTANT)
        cv2.floodFill(outside, None, (0, 0), 255)
        inside = outside[1:-1, 1:-1] == 0
        changed = cv2.inRange(cv2.absdiff(patch, cleaned), (0, 0, 0), (22, 22, 22)) == 0
        ink = inside & changed & (src < 190)
        if not .055 < ink.mean() < .48:
            return None
        a, b, c = cv2.split(patch)
        chroma = cv2.subtract(cv2.max(cv2.max(a, b), c), cv2.min(cv2.min(a, b), c))
        if np.count_nonzero(ink & (chroma >= 40)) < .65 * np.count_nonzero(ink):
            return None
        # Reject exposed artwork inside counters (e.g. the hole of an O).
        saturation = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)[:, :, 1]
        ink &= saturation >= 100
        if ink.mean() < .055:
            return None
        return ink, (255,)*3
    delta = cv2.subtract(src, gray) if high <= 100 else cv2.subtract(gray, src)
    ink = delta >= 75
    if not .055 < ink.mean() < .48:
        return None
    if ink[0].any() or ink[-1].any() or ink[:, 0].any() or ink[:, -1].any():
        return None
    a, b, c = cv2.split(patch)
    chroma = cv2.subtract(cv2.max(cv2.max(a, b), c), cv2.min(cv2.min(a, b), c))
    if np.count_nonzero(ink & (chroma >= 45)) < .9 * np.count_nonzero(ink):
        return None
    return ink, (int(high if high <= 100 else low),)*3


def _restore_grain(restored, mask):
    """Transfer only fine luminance detail from nearby intact background."""
    h, w = mask.shape
    if min(h, w) < 48 or not mask.any():
        return
    gray = cv2.cvtColor(restored, cv2.COLOR_RGB2GRAY)
    target = cv2.mean(gray, mask=mask)[0]
    # A donor must be clear of the repair and have similar lightness.
    side = 24
    step = side // 2
    def sums(channel):
        table = cv2.integral(channel)
        return (table[side::step, side::step] - table[side::step, :-side:step]
                - table[:-side:step, side::step] + table[:-side:step, :-side:step])
    means = sums(gray) / (side * side)
    valid = (sums(mask) == 0) & (np.abs(means - target) < 24)
    if np.count_nonzero(valid) < 3:
        return
    # Reject flat fills and hard edges. Median energy avoids copying line art.
    smooth = cv2.GaussianBlur(gray, (11, 11), 2.5)
    detail = cv2.absdiff(gray, smooth)
    energy = sums(detail) / (side * side)
    typical = np.median(energy[valid])
    if not 1.5 <= typical <= 14:
        return
    valid &= (energy >= .7 * typical) & (energy <= 1.3 * typical)
    rows, cols = np.nonzero(valid)
    if len(rows) < 2:
        return
    # Sample intact patches deterministically, with overlapping feathered edges.
    grain = gray.astype(np.float32) - smooth
    np.clip(grain, -4*typical, 4*typical, out=grain)
    win = np.sin(np.pi * (np.arange(side) + .5) / side) ** 2
    window = np.outer(win, win).astype(np.float32)
    layer = np.zeros((h+2*side, w+2*side), np.float32)
    rng = np.random.default_rng(0)
    tiles = np.lib.stride_tricks.sliding_window_view(grain, (side, side))[::step, ::step]
    for y in (0, step):
        for x in (0, step):
            ny, nx = (h+step-y+side-1)//side, (w+step-x+side-1)//side
            ids = rng.integers(len(rows), size=(ny, nx))
            patches = tiles[rows[ids], cols[ids]] * window
            layer[y:y+ny*side, x:x+nx*side] += patches.transpose(0, 2, 1, 3).reshape(ny*side, nx*side)
    delta = layer[step:step+h, step:step+w] * 1.45
    cv2.add(restored, cv2.merge((delta, delta, delta)), dst=restored, mask=mask, dtype=cv2.CV_8U)


def _erased_envelope(original, cleaned, box):
    x,y,r,b = box
    w,h = r-x,b-y
    if w < 64 or h < 32 or w*h > 400000:
        return None
    delta = cv2.absdiff(original[y:b,x:r], cleaned[y:b,x:r])
    mask = (delta.max(axis=2) >= 65).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(mask)[2][1:]
    glyphs = stats[(stats[:,3] >= .32*h) & (stats[:,4] >= .005*w*h)]
    if not 4 <= len(glyphs) <= 12:
        return None
    return _sound_envelope(glyphs[:,0]+glyphs[:,2]/2, glyphs[:,1], glyphs[:,3], w, h)


def _sound_envelope(centers, tops, heights, width, height, *, outlined=False):
    """Fit two quadratic boundaries from a single row of distinct glyphs."""
    if len(centers) < (3 if outlined else 4) or width < 32 or height < 24:
        return None
    order = np.argsort(centers)
    xs = np.asarray(centers, dtype=float)[order]
    if np.ptp(xs) < .45 * width or np.min(np.diff(xs)) < .035 * width:
        return None
    u = (xs-xs[0]) / np.ptp(xs)
    if np.max(np.diff(u)) > .55:
        return None
    top = np.asarray(tops, dtype=float)[order]
    sizes = np.asarray(heights, dtype=float)[order]
    if sizes.min() < .55 * sizes.max():
        return None
    edges = np.column_stack((top, top+sizes))
    # Quadratic Bezier basis. Limit curvature and reject inconsistent rows.
    def basis(v):
        return np.column_stack(((1-v)**2, 2*v*(1-v), v**2))
    design = basis(u)
    controls = np.linalg.lstsq(design, edges, rcond=None)[0]
    if np.max(abs(design @ controls-edges)) > height*.09:
        return None
    bend = controls[1] - (controls[0]+controls[2])/2
    taper = np.ptp(controls[[0,2],1]-controls[[0,2],0])
    if max(np.max(abs(bend))/2, taper) < max(2, height*.018):
        return None
    # The middle control contributes half its displacement at the midpoint.
    controls[1] += np.clip(bend, -.60*height, .60*height)-bend
    curves = basis(np.linspace(0,1,width)) @ controls
    if np.min(curves[:,1]-curves[:,0]) < .4*height:
        return None
    return ((curves-curves.min())*((height-1)/np.ptp(curves))).astype(np.float32)


def _warp_sound(alpha, bounds, curves):
    """Map the entire shaped word, including vowel marks, between the edges."""
    l,t,r,b = bounds
    h = int(round(float(curves.max())))+1
    w = len(curves)
    x = np.linspace(l,r-1,w,dtype=np.float32)
    y = np.arange(h,dtype=np.float32)[:,None]
    v = (y-curves[:,0])/(curves[:,1]-curves[:,0])
    return cv2.remap(np.asarray(alpha), np.broadcast_to(x,(h,w)).copy(),
                     t+v*(b-t-1), cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT)


def _ridge_width(ink):
    dist = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    ridge = dist[(dist >= 1.5) & (dist == cv2.dilate(dist, None))]
    return float(2*np.median(ridge)) if ridge.size else 0


def _weight_retry(weight, target, actual):
    weights = (b"Regular", b"Medium", b"Bold", b"ExtraBold")
    if abs(actual-target) <= max(2, .25*target):
        return None
    step = 2 if abs(actual-target) > .55*target else 1
    index = weights.index(weight) + (step if actual < target else -step)
    candidate = weights[max(0, min(index, len(weights)-1))]
    return candidate if candidate != weight else None


def _rim_style(ink, white, glyph_height, source_width=None):
    """Estimate relative stroke width at ridge pixels and sample the white rim."""
    if source_width is None:
        source_width = _ridge_width(ink)
    ratio = source_width / glyph_height if source_width else .18
    weight = (b"Regular" if ratio < .09 else b"Medium" if ratio < .13
              else b"Bold" if ratio < .18 else b"ExtraBold")
    # Measure outward from the actual ink. Doubling the ridge radius of
    # a white band rounds odd widths up and exaggerates a one-pixel rim.
    limit = max(2, min(7, round(glyph_height*.055)))
    distance = cv2.distanceTransform(1-ink, cv2.DIST_L2, 5)
    rim = 0
    for width in range(1, limit+1):
        ring = (distance > width-.5) & (distance <= width+.5)
        if not ring.any() or np.mean(white[ring] != 0) < .55:
            break
        rim = width
    return weight, max(1, rim)


def _vertical_sound_palette(patch, core):
    """Use a page-aligned gradient only when strokes at the same y agree."""
    h = patch.shape[0]
    ys, xs = np.nonzero(core)
    if len(ys) < 100 or ys[-1]-ys[0] < 32:
        return None
    # Sample bounded strips, avoiding both the outline and the artwork
    # showing through letter counters. Interpolate missing rows.
    samples = patch[ys,xs]
    positions, colors = [], []
    cuts = np.searchsorted(ys, np.linspace(ys[0],ys[-1]+1,17))
    for lo,hi in zip(cuts,cuts[1:]):
        if hi-lo >= 12:
            positions.append((int(ys[lo])+int(ys[hi-1]))/2)
            colors.append(np.median(samples[lo:hi],axis=0))
    if len(colors) < 10 or np.ptp(colors,axis=0).max() < 28:
        return None
    rows = np.stack([np.interp(np.arange(h), positions, channel)
                     for channel in np.asarray(colors).T],axis=1)
    # Avoid turning a left-to-right palette into horizontal stripes.
    if np.mean(np.max(np.abs(samples-rows[ys]),axis=1) > 22) > .10:
        return None
    return np.rint(rows).astype(np.uint8)[:,None,:]


def _contrast_sound(patch):
    """Find a row of high-contrast glyphs even when their rim is open."""
    h,w = patch.shape[:2]
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    for bright in (False, True):
        binary = (gray > 208 if bright else gray < 87).astype(np.uint8)
        if not .05 < binary.mean() < .52:
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
        ids = [i for i,(x,y,a,b,n) in enumerate(stats) if i and x>1 and x+a<w-1
               and b>.28*h and n>.008*w*h and .08 < n/(a*b) < .82]
        if not 3 <= len(ids) <= 12:
            continue
        ink = np.isin(labels,ids).astype(np.uint8)
        x,y,a,b = cv2.boundingRect(ink)
        if a < .65*w or b < .45*h or np.sum(stats[ids,2]) > 1.65*a:
            continue
        # Require a consistent contrasting band around each separate glyph.
        # Sample one pixel beyond the antialiased fringe.
        expanded = cv2.dilate(ink,None,iterations=2)
        band = (expanded - cv2.dilate(ink,None)).astype(bool)
        if not band.any():
            continue
        color = np.median(patch[band],axis=0).astype(np.int16)
        if (bright and luminance(color)>110) or (not bright and luminance(color)<200):
            continue
        similar = np.max(np.abs(patch.astype(np.int16)-color),axis=2) <= 42
        if np.mean(similar[band]) < .65:
            continue
        for k in ids:
            l,t,c,d,_ = stats[k]
            region = np.s_[max(0,t-2):t+d+2,l-2:l+c+2]
            own = cv2.dilate((labels[region]==k).astype(np.uint8),None,iterations=2)
            edge = (own>0) & band[region]
            if not edge.any() or similar[region][edge].mean() < .55:
                break
        else:
            # A flat background matching the band needs no extra outline.
            far = (cv2.dilate(ink,None,iterations=8)-cv2.dilate(ink,None,iterations=6))>0
            if not far.any():
                continue
            contrast = np.max(np.abs(np.median(patch[far],axis=0)-color))
            if contrast < 15 and np.percentile(np.abs(patch[far]-color),90)>30:
                continue
            return labels,stats,ids,similar.astype(np.uint8),tuple(map(int,color)),contrast
    return None


def _outlined_gradient(patch, text):
    """Prefer enclosed lettering, then try a measured contrasting outline."""
    h, w = patch.shape[:2]
    if min(h,w) < 75 or h*w > 400000:
        return None
    white = cv2.inRange(patch, (205,)*3, (255,)*3)
    # On dark backgrounds the holes in white letters can look like dark
    # glyphs with white outlines. Check for a coloured outer band first.
    checked = False
    if .065 < cv2.countNonZero(white)/(w*h) < .45 and np.median(patch[::6,::6]) < 110:
        detected = _contrast_sound(patch)
        checked = True
        if detected is not None and luminance(detected[4]) < 110:
            return _paint_sound(patch,text,*detected)
    closed = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((3,3), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(255-closed)
    ids = [i for i,(x,y,a,b,n) in enumerate(stats) if i and x*y and x+a<w and y+b<h
           and b>.36*h and n>.01*w*h]
    if 3 <= len(ids) <= 12:
        result = _paint_sound(patch,text,labels,stats,ids,white,(255,255,255))
        if result is not None:
            return result
    if not checked:
        detected = _contrast_sound(patch)
    return _paint_sound(patch,text,*detected) if detected is not None else None


def _paint_sound(patch,text,labels,stats,ids,white,rim_color,contrast=None):
    from PIL import Image
    h,w = patch.shape[:2]
    ink = np.isin(labels, ids).astype(np.uint8)
    x,y,a,b = cv2.boundingRect(ink)
    if a < .63*w or not .065 < ink.mean() < .45:
        return None
    core = cv2.erode(ink, None, iterations=2)
    colors = [np.median(patch[(core>0) & (labels==i)], axis=0) for i in ids
              if np.count_nonzero((core>0) & (labels==i)) > 25]
    if len(colors)!=len(ids):
        return None
    if luminance(rim_color)>155 and np.median(np.ptp(colors,axis=1)) < 45 and max(map(np.mean, colors)) > 155:
        return None
    source_width = _ridge_width(ink)
    weight, rim = _rim_style(ink, white, np.median(stats[ids,3]), source_width)
    if contrast is not None:
        rim = 0 if contrast < 15 else max(2,rim)
        # Keep a new outline inside the tile even for a clipped original.
        y = max(y,rim)
        b = min(b,h-y-rim)
    centers = stats[ids,0]+stats[ids,2]/2
    order = np.argsort(centers)
    palette = _vertical_sound_palette(patch, core)
    if palette is None:
        palette = np.stack([np.interp(np.linspace(0,w,256),centers[order],c[order])
                            for c in np.array(colors).T],axis=1).astype(np.uint8)[None]
    def shape(weight):
        alpha = Image.new("L",(a,b))
        if not _typeset(ImageDraw.Draw(alpha),text,None,0,0,a,b,255,0,b,sfx=True,weight=weight):
            return None
        bounds = alpha.getbbox()
        if not bounds:
            return None
        l,t,r,bt = bounds
        # Warp the shaped run as a unit so vowel marks stay attached.
        span = np.ptp(centers)
        if span < .35*a:
            return None
        mid = stats[ids,1] + stats[ids,3]/2
        slope = np.polyfit(centers, mid, 1)[0]
        rise = float(np.clip(slope*span, -.38*b, .38*b))
        height = min(b-abs(rise), 1.95*(bt-t))
        start = y + (b-height-rise)/2
        scale = a/(r-l)
        matrix = np.float32([[scale,0,x-l*scale],
                             [rise/(r-l),height/(bt-t),start-l*rise/(r-l)-t*height/(bt-t)]])
        curves = _sound_envelope(centers, stats[ids,1], stats[ids,3], a, b, outlined=True)
        if curves is None or np.max(curves[:,1]-curves[:,0]) > 1.95*(bt-t):
            warped = cv2.warpAffine(np.asarray(alpha),matrix,(w,h),flags=cv2.INTER_CUBIC)
        else:
            warped = np.zeros((h,w), np.uint8)
            warped[y:y+b,x:x+a] = _warp_sound(alpha, bounds, curves)
        return warped

    warped = shape(weight)
    if warped is None:
        return None
    # Stretching changes stroke width. Try one neighbouring style only when
    # the measured result is off, and keep the closer fully shaped word.
    actual = _ridge_width((warped >= 128).astype(np.uint8))
    if source_width and actual:
        retry = _weight_retry(weight, source_width, actual)
        if retry:
            alternative = shape(retry)
            if alternative is not None:
                width = _ridge_width((alternative >= 128).astype(np.uint8))
                if width and abs(width-source_width) < abs(actual-source_width):
                    warped = alternative
    layer = Image.new("RGBA",(w,h),rim_color)
    stroke = min(rim, x, y, w-x-a, h-y-b)
    if stroke < 1 and rim:
        return None
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*stroke+1,)*2)
    layer.putalpha(Image.fromarray(cv2.dilate(warped,kernel)))
    layer.paste(Image.fromarray(palette).resize((w,h)),(0,0),Image.fromarray(warped))
    # Thin serifs may disappear when closing the white rim. Include its
    # connected tips, but never follow an outline into a white panel.
    if contrast is None:
        _, rims, sizes, _ = cv2.connectedComponentsWithStats(white)
        near = np.unique(rims[cv2.dilate(ink, None, iterations=2)>0])
        small_rims = [j for j in near if j and sizes[j,4] < .18*w*h
                      and sizes[j,2] < .9*w and sizes[j,3] < .95*h]
        mask = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*rim+5,)*2))
        if small_rims:
            mask |= cv2.dilate(np.isin(rims, small_rims).astype(np.uint8), None, iterations=2)
    else:
        # Open outlines have an antialiased fringe and sometimes a soft shadow.
        radius = 2 if not rim else min(9, rim + (6 if contrast < 40 else 4))
        mask = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*radius+1,)*2))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7,7),np.uint8))
    if mask.mean() > .65:
        return None
    # Repair only lettering at source resolution. A blurred, expanded mask
    # also wipes out fine speed lines and textures between letters.
    restored = cv2.inpaint(patch, mask, 3, cv2.INPAINT_NS)
    if contrast is not None:
        _restore_grain(restored, mask)
    base = Image.fromarray(restored)
    base.paste(layer,(0,0),layer)
    return base


def _stroke_angle(patch, cleaned, fallback):
    # Use the centres of several strokes so one tall glyph cannot set the tilt.
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    ink = (gray < 65) & (cv2.absdiff(gray, cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)) > 35)
    points = []
    for i, strip in enumerate(np.array_split(ink, 8, axis=1)):
        ys = np.nonzero(strip)[0]
        if len(ys) >= 15:
            points.append(((i+.5)*gray.shape[1]/8, np.median(ys)))
    if len(points) < 5:
        return fallback
    x, y = np.array(points).T
    slope, intercept = np.polyfit(x, y, 1)
    angle = round(np.degrees(np.arctan(slope)))
    if abs(angle) <= 42 and np.median(abs(y - slope*x - intercept)) < .09*gray.shape[0]:
        return angle if abs(angle) >= 4 else 0
    return fallback


def _outlined_sound(patch, cleaned):
    """Remove leftover white stroke only around erased dark lettering."""
    h, w = patch.shape[:2]
    if min(h, w) < 36 or h*w > 500000:
        return None
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    light = cv2.inRange(patch, (215,)*3, (255,)*3)
    ink = (gray < 65) & (cv2.absdiff(gray, cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)) > 35)
    near = cv2.dilate(light, np.ones((13,13), np.uint8))
    seed = (ink & (near > 0)).astype(np.uint8)
    if not .025 < seed.mean() < .4:
        return None
    # Letter outlines can touch the white page gutter. Limit growth by
    # distance from erased ink instead of following the connected gutter.
    rim = (light > 0) & (cv2.dilate(seed, np.ones((15,15), np.uint8)) > 0)
    if (rim & (cleaned.min(axis=2) > 210)).mean() < .018:
        return None
    holes = cv2.dilate((rim | (seed > 0)).astype(np.uint8), np.ones((5,5), np.uint8))
    if holes.mean() > .54:
        return None
    # A panel rule crossing the lettering must not bleed into the gutter.
    ends = np.vstack((gray[:6], gray[-6:]))
    rules = np.flatnonzero(ends.max(axis=0) < 55)
    for x in rules:
        if x < 10 or x >= w//2 or ends[:, :x-1].min() < 225:
            continue
        stop = x
        while stop < w and stop in rules:
            stop += 1
        if stop-x > 7 or not holes[:, x].any():
            continue
        repaired = cleaned.copy()
        template = np.median(np.concatenate((patch[:6,:stop], patch[-6:,:stop])), axis=0)
        repaired[:, :stop] = np.where(holes[:, :stop, None] > 0, template, patch[:, :stop])
        repaired[:, stop:] = cv2.inpaint(cleaned[:, stop:], holes[:, stop:], 3, cv2.INPAINT_NS)
        return repaired
    return cv2.inpaint(cleaned, holes, 3, cv2.INPAINT_NS)


def _sound_residue(patch, cleaned):
    """Repair white silhouettes left by a fill on textured backgrounds."""
    white = cv2.inRange(cleaned, (220, 220, 220), (255, 255, 255))
    if not .05 < white.mean()/255 < .45:
        return None
    original = cv2.inRange(patch, (225, 225, 225), (255, 255, 255))
    if not .02 < original.mean()/255 < .35:
        return None
    changed = cv2.inRange(cv2.absdiff(patch, cleaned), (0, 0, 0), (25, 25, 25)) == 0
    if np.count_nonzero(changed & (white > 0)) < .06 * white.size:
        return None
    if white[0].any() or white[-1].any() or white[:, 0].any() or white[:, -1].any():
        return None
    h, w = white.shape
    # Keep separate highlights out of the repair and recover background
    # visible through counters of outlined letters.
    seed = (changed & (white > 0) & (cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)[:, :, 1] >= 100))
    if seed.mean() < .055:
        return None
    count, labels = cv2.connectedComponents(white)
    selected = np.bincount(labels[seed], minlength=count) >= 20
    white = selected[labels].astype(np.uint8) * 255
    seed &= white > 0
    white = cv2.morphologyEx(white, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    near = cv2.dilate(seed.astype(np.uint8), np.ones((19, 19), np.uint8))
    # Preserve original texture visible inside closed letters.
    strokes = (seed | ((original > 0) & (near > 0))).astype(np.uint8)
    mask = cv2.dilate(white & (strokes * 255), np.ones((7, 7), np.uint8))
    restored = cleaned.copy()
    cv2.copyTo(patch, white & ~mask, restored)
    size = (max(1, w//4), max(1, h//4))
    small = cv2.resize(patch, size, interpolation=cv2.INTER_AREA)
    holes = cv2.resize(mask, size, interpolation=cv2.INTER_AREA)
    # Estimate the base color only from intact neighbors. Deep holes without
    # enough nearby samples retain the previous inpainting fallback.
    valid = (holes == 0).astype(np.float32)
    weights = cv2.GaussianBlur(valid, (0, 0), 4)
    if weights.min() < .02:
        fill = cv2.inpaint(small, holes, 3, cv2.INPAINT_NS)
    else:
        total = cv2.GaussianBlur(small * valid[..., None], (0, 0), 4)
        fill = np.rint(total / weights[..., None]).clip(0, 255).astype(np.uint8)
    region = cv2.dilate(mask, np.ones((15, 15), np.uint8))
    region[(labels > 0) & ~selected[labels]] = 0
    cv2.copyTo(cv2.resize(fill, (w, h)), region, restored)
    _restore_grain(restored, region)
    fade = cv2.GaussianBlur(mask, (15, 15), 3).astype(np.float32)/255
    fade = np.maximum(fade, strokes)
    blended = cv2.blendLinear(restored, patch, fade, 1-fade)
    cv2.copyTo(blended, region, restored)
    return restored


def _colored_sound(patch, text, angle=0, cleaned=None):
    """Sample in lettering coordinates, keeping page artwork untouched."""
    from PIL import Image
    h, w = patch.shape[:2]
    if min(h, w) < 48 or h*w > 500000:
        return None
    flat = _flat_title_ink(patch)
    if flat is None and cleaned is not None:
        flat = _art_sound_ink(patch, cleaned)
    if flat is None:
        return None
    ink, bg = flat
    binary = ink.astype(np.uint8)
    if angle:
        # Bound the transformed ink instead of clipping long diagonal words.
        matrix = cv2.getRotationMatrix2D((w/2, h/2), angle, 1.)
        points = cv2.findNonZero(binary).reshape(-1, 2)
        rotated = points @ matrix[:, :2].T + matrix[:, 2]
        x, y = np.floor(rotated.min(axis=0))
        iw, ih = map(int, np.ceil(rotated.max(axis=0)) - (x, y) + 1)
        if min(iw, ih) < 16 or iw*ih > 500000:
            return None
        matrix[:, 2] -= (x, y)
        binary = cv2.warpAffine(binary, matrix, (iw, ih), flags=cv2.INTER_NEAREST)
        patch = cv2.warpAffine(patch, matrix, (iw, ih))
        ink = binary.astype(bool)
        w, h = iw + 12, ih + 12
    stats = cv2.connectedComponentsWithStats(binary)[2][1:]
    if np.count_nonzero(stats[:, cv2.CC_STAT_AREA] >= max(20, ink.size//500)) < 2:
        return None
    colors = title_palette(patch, ink)
    if colors is None and angle:
        # Slanted strokes leave empty corners. Interpolate a horizontal
        # gradient only when columns have consistent interior colors.
        core = cv2.erode(binary, None)
        rows, cols = np.nonzero(core)
        if len(cols) < 100:
            return None
        counts = np.bincount(cols)
        valid = np.flatnonzero(counts >= 3)
        if len(valid) < .5 * iw:
            return None
        samples = patch[rows, cols].astype(np.float32)
        means = np.stack([np.bincount(cols, channel) for channel in samples.T], axis=1)
        means /= np.maximum(counts[:, None], 1)
        if np.mean(np.abs(samples - means[cols]).max(axis=1) > 35) > .10:
            return None
        colors = np.stack([np.interp(np.arange(iw), valid, channel[valid])
                           for channel in means.T], axis=1).astype(np.uint8)[None]
        colors = cv2.GaussianBlur(colors, (9, 1), 2)
    if colors is None:
        return None
    contrast = cv2.cvtColor(colors, cv2.COLOR_RGB2GRAY).astype(np.int16) - luminance(bg)
    if contrast.min() < 65 and contrast.max() > -65:
        return None
    # Estimate stroke width relative to the lettering, independent of padding.
    _, _, _, height = cv2.boundingRect(binary)
    area = cv2.countNonZero(binary)
    perimeter = area - cv2.countNonZero(cv2.erode(binary, None))
    weight = b"Bold" if area < perimeter * height * .07 else b"ExtraBold"
    alpha = Image.new("L", (w, h))
    if not _typeset(ImageDraw.Draw(alpha), text, None, 0, 0, w, h, 255, 0, h,
                    sfx=True, weight=weight):
        return None
    bounds = alpha.getbbox()
    if not bounds:
        return None
    l, t, r, b = bounds
    stroke = min(l, t, w-r, h-b, max(1, (b-t)//16))
    if not stroke:
        return None
    size = 2*stroke+1
    outline = cv2.dilate(np.asarray(alpha), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    tile = Image.new("RGBA", (w, h), "black" if contrast.min() > 0 else "white")
    tile.putalpha(Image.fromarray(outline))
    fill = Image.fromarray(colors).resize((r-l, b-t), Image.Resampling.BILINEAR)
    tile.paste(fill, bounds, alpha.crop(bounds))
    return tile


def _edge_effect(patch, core, bg):
    """Measure up to six pixels outside the ink, using cardinal silhouette edges."""
    profiles = []
    for axis in (0, 1):
        lines = core if axis else core.T
        rows = np.flatnonzero(lines.any(axis=1))
        if len(rows) < 20:
            return None
        sample = lines[rows]
        for sign in (-1, 1):
            ends = (sample.argmax(1) if sign < 0 else
                    sample.shape[1] - 1 - sample[:, ::-1].argmax(1))
            # Diagonal edges exaggerate thickness along a scanline.
            straight = np.flatnonzero((rows[2:] - rows[:-2] == 2) &
                                      (ends[2:] == ends[:-2]) &
                                      (ends[2:] == ends[1:-1])) + 1
            if len(straight) < 10:
                return None
            keep = straight[::(len(straight)+63)//64]
            pos = rows[keep, None]
            offsets = ends[keep, None] + sign * np.arange(1, 8)
            if offsets.min() < 0 or offsets.max() >= sample.shape[1]:
                return None
            values = (patch[pos, offsets] if axis else patch[offsets, pos]).astype(np.int16)
            profile = np.median(values, axis=0).astype(np.int16)
            if (np.abs(values - profile).max(axis=2) <= 20).mean() < .68:
                return None
            profiles.append(profile)
    profiles = np.array(profiles)
    visible = np.abs(profiles - bg).max(axis=2) > 12
    widths = visible.sum(axis=1)
    if widths.max() < 2 or widths.max() > 6 or np.any(np.diff(visible.astype(int)) > 0):
        return None
    if widths.min() >= 2 and np.ptp(widths) <= 1:
        rings = profiles[:, :widths.min()]
        if np.ptp(rings[:, 1:], axis=0).max() > 30 or np.ptp(rings[:, 0], axis=0).max() > 85:
            return None
        return (0, 0), np.median(rings, axis=0).astype(np.uint8)
    # A drop shadow extends on only one side of each axis.
    # Ignore a one-pixel antialias fringe opposite the shadow.
    top, bottom, left, right = (int(w) if w > 1 else 0 for w in widths)
    if min(top, bottom) or min(left, right):
        return None
    shadow = profiles[visible & (widths[:, None] > 1)]
    median = np.median(shadow, axis=0)
    for side, width in enumerate(widths):
        if width > 2 and np.max(np.abs(profiles[side, width-1] - median)) > 30:
            visible[side, width-1] = False
    top, bottom, left, right = map(int, visible.sum(axis=1) * (widths > 1))
    shadow = profiles[visible & (widths[:, None] > 1)]
    if np.ptp(shadow, axis=0).max() > 30:
        return None
    return (right-left, bottom-top), np.median(shadow, axis=0, keepdims=True).astype(np.uint8)


def _flat_title_ink(patch, effects=None):
    """Find colored lettering on a solid panel, without a second model pass."""
    bg = tuple(map(int, patch[0, 0]))
    edges = np.concatenate((patch[0], patch[-1], patch[:, 0], patch[:, -1]))
    if cv2.norm(edges, np.broadcast_to(patch[0, 0], edges.shape), cv2.NORM_INF) > 6:
        return None
    channels = cv2.split(cv2.absdiff(patch, bg))
    distance = cv2.max(cv2.max(channels[0], channels[1]), channels[2])
    ink = distance > 48
    if not .10 < ink.mean() < .48:
        return None
    # A second flat ink color or a soft halo can be part of the lettering.
    red, green, blue = cv2.split(patch)
    chroma = cv2.subtract(cv2.max(cv2.max(red, green), blue), cv2.min(cv2.min(red, green), blue))
    if effects is not None:
        # Saturated panels can have stronger chroma than the lettering.
        # Use only candidate ink to set the threshold on colored backgrounds.
        peak = (int(chroma.max()) if max(bg)-min(bg) <= 12 else
                int(cv2.minMaxLoc(chroma, mask=ink.view(np.uint8))[1]))
        if peak >= 65:
            core = ink & (chroma >= (7 * peak + 9) // 10)
            count = np.count_nonzero(core)
            if .10 * ink.size <= count < .98 * np.count_nonzero(distance > 12):
                effect = _edge_effect(patch, core, bg)
                if effect is not None:
                    # Never erase unrelated artwork outside the sampled halo.
                    halo = cv2.dilate(core.astype(np.uint8), np.ones((13, 13), np.uint8))
                    if not np.any((distance > 12) & (halo == 0)):
                        effects.append(effect)
                        return core, bg
    # Reject texture, low-contrast shading and ordinary monochrome dialogue.
    if np.count_nonzero((distance > 8) & ~ink) > .04 * ink.size:
        return None
    if np.count_nonzero(ink & (chroma > 24)) < .6 * np.count_nonzero(ink):
        return None
    return ink, bg


def _gradient_title(orig, groups, i, text, erased=None):
    """Return an isolated replacement only after matching ink and fitting Hindi."""
    from PIL import Image

    g = groups[i]
    _, text = split_style(text or "")
    if not text.strip() or "\x01" in text:
        return None
    if not g.get("bbox") or g.get("kind") != "bubble":
        return None
    x, y, r, b = g["box"]
    u, v, s, t = g["bbox"]
    if (min(r-x, b-y) < 90 or not .8*(r-x) <= s-u <= 1.08*(r-x)
            or not .8*(b-y) <= t-v <= 1.08*(b-y)):
        return None
    if min(x, y, orig.shape[1]-r, orig.shape[0]-b) < 20:
        return None
    patch = orig[y-20:b+20, x-20:r+20]
    gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    effects = []
    flat = _flat_title_ink(patch, effects)
    dark_art = False
    if flat is not None:
        ink, bg = flat
    elif erased is not None and max(gray[0].max(), gray[-1].max(),
                                    gray[:, 0].max(), gray[:, -1].max()) <= 95:
        # Reuse the page cleanup only for bright, isolated lettering.
        # A highlight outside the detected text or residual ink is unsafe.
        ink = gray >= 155
        if not .10 < ink.mean() < .48:
            return None
        red, green, blue = cv2.split(patch)
        chroma = cv2.subtract(cv2.max(cv2.max(red, green), blue), cv2.min(cv2.min(red, green), blue))
        if np.count_nonzero(ink & (chroma >= 45)) < .9 * np.count_nonzero(ink):
            return None
        cleaned = erased[y-20:b+20, x-20:r+20]
        dark_art = True
    else:
        if min(gray[0].min(), gray[-1].min(), gray[:,0].min(), gray[:,-1].min()) < 135:
            return None
        red, green, blue = cv2.split(patch)
        chroma = cv2.subtract(cv2.max(cv2.max(red, green), blue), cv2.min(cv2.min(red, green), blue))
        ink = (chroma > 32) & (gray < 154)
        if not .10 < ink.mean() < .48 or (gray[~ink] < 110).mean() > .03:
            return None
    # Avoid treating a solid colored illustration as a row of letters.
    stats = cv2.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:]
    if np.count_nonzero(stats[:, cv2.CC_STAT_AREA] >= max(25, ink.size // 1000)) < 3:
        return None
    if dark_art:
        mask = cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8))
        if (mask[:20].any() or mask[-20:].any() or mask[:, :20].any() or mask[:, -20:].any()
                or np.any((gray > 95) & (mask == 0))
                or cv2.minMaxLoc(cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY), mask=mask)[1] > 95):
            return None
    else:
        mask = cv2.dilate(ink.astype(np.uint8), np.ones((13, 13), np.uint8))
    if mask[:5].any() or mask[-5:].any() or mask[:, :5].any() or mask[:, -5:].any():
        return None
    if any(j != i and max(x-20, other["box"][0]) < min(r+20, other["box"][2])
           and max(y-20, other["box"][1]) < min(b+20, other["box"][3])
           for j, other in enumerate(groups)):
        return None
    colors = title_palette(patch, ink)
    if colors is None:
        return None
    if flat is not None:
        # Reject gradients that fade into the panel, including interpolated gaps.
        light = cv2.cvtColor(colors, cv2.COLOR_RGB2GRAY).astype(np.int16)
        if np.min(np.abs(light - luminance(bg))) < 65:
            return None
    w, h = r-x, b-y
    alpha = Image.new("L", (w, h))
    draw = ImageDraw.Draw(alpha)
    if not _typeset(draw, text, None, 0, 0, w, h, 255, 0, 40, sfx=True):
        return None
    bounds = alpha.getbbox()
    if not bounds:
        return None
    l, top, right, bottom = bounds
    stroke = max(2, min(5, h // 65))
    margin = len(effects[0][1]) if effects and effects[0][0] == (0, 0) else stroke
    if min(l, top, w-right, h-bottom) < margin:
        return None
    # Keep the original page and cached erase plan untouched on failure.
    crop = patch.copy()
    if dark_art:
        cv2.copyTo(cleaned, mask, crop)
    elif flat is not None:
        crop[mask != 0] = bg
    else:
        import inpaint
        # Copy just the context needed by inpaint_region, even on a long strip.
        pad = max(w, h) + 32
        left, upper = max(0, x-pad), max(0, y-pad)
        restored = orig[upper:b+pad, left:r+pad].copy()
        full = np.zeros(restored.shape[:2], np.uint8)
        local = np.s_[y-upper-20:b-upper+20, x-left-20:r-left+20]
        full[local] = mask
        inpaint.inpaint_region(restored, full, (x-left, y-upper, r-left, b-upper))
        crop[mask != 0] = restored[local][mask != 0]
    panel = Image.fromarray(crop)
    border = "black" if dark_art or (flat is not None and luminance(bg) < 128) else "white"
    if effects:
        # The measured RGB already includes opacity over this same flat background.
        (dx, dy), rings = effects[0]
        for radius, color in reversed(list(enumerate(rings, 1))):
            if dx or dy:
                layer = alpha
            else:
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1, 2*radius+1))
                layer = Image.fromarray(cv2.dilate(np.asarray(alpha), kernel))
            panel.paste(tuple(map(int, color)), (20+dx, 20+dy, w+20+dx, h+20+dy), layer)
    else:
        outline = cv2.dilate(np.asarray(alpha), cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (2*stroke+1, 2*stroke+1)))
        panel.paste(border, (20, 20, w+20, h+20), Image.fromarray(outline))
    fill = Image.fromarray(colors).resize((right-l, bottom-top), Image.Resampling.BILINEAR)
    panel.paste(fill, (l+20, top+20), alpha.crop(bounds))
    return panel, (x-20, y-20)


def _bubble_glow(orig, group):
    """Sample the dark floor separately from the halo around the letters."""
    if group.get("kind") != "bubble" or not group.get("bbox"):
        return None
    x,y,r,b = group["box"]
    l,t,u,v = group["bbox"]
    if (u-l)*(v-t) > 750000 or x >= r or y >= b:
        return None
    region = orig[t:v:4,l:u:4]
    if not region.size or (region.max(axis=2) < 55).mean() < .20:
        return None
    floor = tuple(np.percentile(region.reshape(-1,3), 7, axis=0).astype(int).tolist())
    glow = _dialogue_glow(orig[y:b,x:r], floor)
    return (glow, floor) if glow is not None else None


def render_ml(img, groups, texts, pre=None, review=None, glow_hits=None):
    if not any(split_style(t or "")[1].replace("\x01", "").strip() for t in texts):
        return img.copy()
    orig, arr, plans = pre if pre is not None else erase_ml(img, groups)
    if any(plan[0] == "ready" and plan[2][0] != text for plan, text in zip(plans, texts)):
        orig, arr, plans = erase_ml(img, groups)
    arr = arr.copy()
    # jis text ka AI ne "" diya (watermark / noise), uska original wapas
    for (kind, ebox, *_), text in zip(plans, texts):
        if not split_style(text or "")[1].replace("\x01", "").strip():
            x0, y0, x1, y1 = ebox
            arr[y0:y1, x0:x1] = orig[y0:y1, x0:x1]

    # tircha text aur line-wise rang (rangeen naam + safed message): pehle sabka naap
    layouts, tboxes = [], []
    H, W = orig.shape[:2]
    for (kind, ebox, mask, ox, oy, *_), text, g in zip(plans, texts, groups):
        _, t = split_style(text or "")
        lay = (0, None)
        tb = tuple(int(v) for v in (g.get("box") or ebox))
        tb = (max(0, tb[0]), max(0, tb[1]), min(W, tb[2]), min(H, tb[3]))
        if tb[2] - tb[0] < 8 or tb[3] - tb[1] < 8:
            tb = ebox
        if kind != "ready" and t.replace("\x01", "").strip():
            try:
                lay = text_layout(orig, tb)
                if is_sfx(t):
                    lay = lay[0], None
            except Exception as e:
                print("[render] layout fail:", e)
        layouts.append(lay)
        tboxes.append(tb)
    # chat ka naam (username) jaisa tha waisa rakho: original pixels wapas, Hindi uske neeche
    for (kind, ebox, *_), (angle, rows), tb in zip(plans, layouts, tboxes):
        if isinstance(rows, dict):
            pm = np.zeros(arr.shape[:2], np.uint8)
            cv2.fillPoly(pm, [_name_poly(tb, angle, rows["name"])], 1)
            x0, y0, x1, y1 = ebox
            keep = np.zeros_like(pm)
            keep[y0:y1, x0:x1] = 1
            sel = (pm & keep).astype(bool)
            arr[sel] = orig[sel]

    from PIL import Image
    out = Image.fromarray(arr)
    draw = ImageDraw.Draw(out)
    for i, ((kind, ebox, mask, ox, oy, bg, thick), text, (angle, rows), tb) in enumerate(
            zip(plans, texts, layouts, tboxes)):
        if kind == "ready":
            out.paste(mask[1], ebox)
            continue
        if groups[i].get("bbox") and not isinstance(rows, dict):
            try:
                title = _gradient_title(orig, groups, i, text, arr)
                if title is not None:
                    out.paste(*title)
                    continue
            except Exception as exc:
                print("[render] gradient unavailable, using normal lettering:", exc)
        style, text = split_style(text or "")
        sfx = is_sfx(text)
        text = text.replace("\x01", "").strip()
        if not text:
            continue
        sigma = text_blur(orig, ebox)
        # Erase padding is background, not extra space for lettering.
        sound_box = (max(tb[0], ebox[0]), max(tb[1], ebox[1]),
                     min(tb[2], ebox[2]), min(tb[3], ebox[3]))
        if min(sound_box[2]-sound_box[0], sound_box[3]-sound_box[1]) < 12:
            sound_box = ebox
        if sfx and kind == "box" and not sigma:
            # Extra inpaint context can include panel edges and dilute thin ink.
            x0,y0,x1,y1 = (max(ebox[0],tb[0]-6), max(ebox[1],tb[1]-6),
                           min(ebox[2],tb[2]+6), min(ebox[3],tb[3]+6))
            tile = _outlined_gradient(orig[y0:y1,x0:x1], text)
            if tile is not None:
                out.paste(tile, (x0,y0))
                continue
        if sfx and kind == "box" and not sigma:
            x0, y0, x1, y1 = ebox
            outline = _outlined_sound(orig[y0:y1, x0:x1], arr[y0:y1, x0:x1])
            if outline is not None:
                angle = _stroke_angle(orig[y0:y1, x0:x1], arr[y0:y1, x0:x1], angle)
                changed = np.any(outline != arr[y0:y1, x0:x1], axis=2)
                out.paste(Image.fromarray(outline), ebox, Image.fromarray(changed))
            curves = _erased_envelope(orig, arr, sound_box)
            tile = _colored_sound(orig[y0:y1, x0:x1], text, angle, arr[y0:y1, x0:x1])
            if tile is not None:
                repair = _sound_residue(orig[y0:y1, x0:x1], arr[y0:y1, x0:x1])
                if repair is not None:
                    changed = np.any(repair != arr[y0:y1, x0:x1], axis=2)
                    out.paste(Image.fromarray(repair), ebox, Image.fromarray(changed))
                if _angled_sound(out, text, sound_box, None, angle, sigma, tile, curves):
                    continue
        fg = _pick_fg(orig, ebox, bg)
        if not sfx and not rows and fg == (255, 255, 255) and max(bg) <= 45:
            x0, y0, x1, y1 = ebox
            fg = _panel_color(orig[y0:y1, x0:x1], bg, fg)
        fgc = fg
        name = rows if isinstance(rows, dict) else None
        if name:
            c = name["fg"]
            fgc = c if abs(luminance(c) - luminance(bg)) >= 60 else fg
            # naam ki patti mein Hindi nahi: mask se wo hissa hatao / box upar se chhota
            if kind == "mask":
                pm = np.zeros(mask.shape, np.uint8)
                poly = _name_poly(tb, angle, name["name"]) - [ox, oy]
                cv2.fillPoly(pm, [poly.astype(np.int32)], 1)
                m2 = mask & (1 - pm)
                if m2.sum() > 0.3 * mask.sum():
                    mask = m2
        elif rows:
            fgc = [(f, c if abs(luminance(c) - luminance(bg)) >= 60 else fg) for f, c in rows]
        # dhundhla ya tircha original: Hindi alag layer par likho, phir dhundhla / ghuma ke chipkao
        if sfx and kind == "box":
            token = _style.set(style)
            try:
                if not _angled_sound(out, text, sound_box, fg, angle, sigma,
                                     curves=None if sigma else curves):
                    out.paste(img.crop(ebox), ebox)
            finally:
                _style.reset(token)
            continue
        glow = None
        if (kind == "mask" and not name and not sfx and not sigma
                and max(bg) <= 90 and mask.size <= 750000):
            gx, gy, gr, gb = tb
            sample = _bubble_glow(orig, groups[i])
            if sample is not None:
                glow, bg = sample
                fgc = glow[0]
                if abs(angle) > 25 and (gy == 0 or gb == H):
                    angle = 0
        layer = None
        if sigma or angle or glow is not None:
            # Bound intermediate buffers by the lettering, even on tall strips.
            if kind == "mask":
                mh, mw = mask.shape
                target = (ox, oy, ox + mw, oy + mh)
            else:
                target = ebox
            tx, ty, right, bottom = target
            pad = int(4 * sigma + 4)
            if angle:
                pad += max(right-tx, bottom-ty) // 2
            lx, ly = max(0, tx-pad), max(0, ty-pad)
            layer = Image.new("RGBA", (min(out.width, right+pad)-lx,
                                       min(out.height, bottom+pad)-ly))
            def local(box):
                return box[0]-lx, box[1]-ly, box[2]-lx, box[3]-ly
            ox, oy = ox-lx, oy-ly
            tb = local(tb)
        box = local(ebox) if layer is not None else ebox
        d = ImageDraw.Draw(layer) if layer is not None else draw
        if review is not None:
            d._review_rows = review.setdefault(i, []) if not angle and not sfx else None
        center = None
        token = _style.set(style)
        try:
            if kind == "mask":
                m = mask
                if angle:
                    mh, mw = mask.shape
                    m = _rot(mask, angle)
                    if m.sum() < 0.5 * mask.sum():
                        m = mask
                    center = (ox + mw / 2, oy + mh / 2)
                if glow is not None:
                    # Leave room for light to fade before reaching the bubble edge.
                    inset = min(18, round(min(m.shape)*.06))
                    smaller = cv2.erode(m, None, iterations=inset)
                    if smaller.sum() > .55*m.sum():
                        m = smaller
                placed = draw_in_mask(d, text, m, ox, oy, fgc, bg, thick, None if angle else tb,
                                      weight=b"Regular" if glow is not None else None)
            else:
                if sfx:
                    placed = draw_sfx(d, text, box, fg)
                else:
                    sbg = (255, 255, 255) if luminance(fg) < 128 else (0, 0, 0)
                    b = box
                    if angle:
                        b = local(_derotate_box(ebox, angle))
                        center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                    if name:  # naam ke neeche wala hissa
                        bx0, by0, bx1, by1 = b
                        b = (bx0, int(by0 + (by1 - by0) * min(0.6, name["frac"])), bx1, by1)
                    placed = draw_in_box(d, text, b, fgc, sbg, thick)
        finally:
            _style.reset(token)
        if not placed:
            if review is not None and not sfx:
                review[i] = None
            out.paste(img.crop(ebox), ebox)
            continue
        if layer is not None:
            from PIL import ImageFilter
            if review is not None and d._review_rows:
                review[i] = [(x+lx, y+ly, r+lx, b+ly) for x,y,r,b in d._review_rows]
            if center is not None:
                # seedha likha, ab original jitna (clockwise) ghumao
                layer = layer.rotate(-angle, resample=Image.BICUBIC, center=center)
            if sigma:
                layer = layer.filter(ImageFilter.GaussianBlur(sigma))
            # Rotation and blur can spread ink past the protected boundary.
            layer = layer.crop(local(target))
            if kind == "mask":
                alpha = np.asarray(layer.getchannel("A"))
                layer.putalpha(Image.fromarray(alpha * (mask != 0)))
            base = out.crop(target).convert("RGBA")
            if glow is not None:
                core, color, radius, old_distance = glow
                pixels = np.array(base.convert("RGB"))
                # Remove remnants of the old halo only inside the bubble.
                x,y,u,v = max(gx,tx), max(gy,ty), min(gr,right), min(gb,bottom)
                if u > x and v > y:
                    old = old_distance[y-gy:v-gy,x-gx:u-gx] < radius*2.5
                    old &= mask[y-ty:v-ty,x-tx:u-tx] != 0
                    pixels[y-ty:v-ty,x-tx:u-tx][old] = bg
                # Ignore the dark outline that normal dialogue uses for contrast.
                ink = np.asarray(layer)[:,:,:3].min(axis=2).astype(np.float32)
                ink = np.clip((ink-min(bg))/max(1,min(core)-min(bg)),0,1) * (alpha.astype(np.float32)/255)
                near = cv2.GaussianBlur(ink, (0,0), max(1.1, radius*.38))
                soft = cv2.GaussianBlur(ink, (0,0), radius*1.35)
                # A narrow halo needs a stronger core to survive reader downscaling.
                gain = float(np.clip(6.0/radius, 1, 1.45))
                halo = (near*1.35 + soft*1.8) * gain * (mask != 0)
                tint = color.astype(np.float32)
                lit = np.minimum(255, pixels + halo[:,:,None]*tint)
                mixed = lit + ink[:,:,None]*(np.array(core,np.float32)-lit)
                out.paste(Image.fromarray(mixed.astype(np.uint8)), (tx,ty))
                if glow_hits is not None:
                    glow_hits.add(i)
                continue
            out.paste(Image.alpha_composite(base, layer).convert("RGB"), (tx, ty))
    return out


def text_blur(orig, box):
    """Original text kitna dhundhla hai: Gaussian sigma (0 = saaf). Rang / contrast se fark nahi padta
    (sabse tez kinare ki dhalaan / rang ka faasla). Saaf text ~4.1, sigma 1.5 ~2.1, sigma 2.5 ~1.5."""
    x0, y0, x1, y1 = box
    crop = orig[y0:y1, x0:x1]
    if crop.size == 0 or min(crop.shape[:2]) < 10:
        return 0
    g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    rng = np.percentile(g, 98) - np.percentile(g, 2)
    if rng < 40:  # text hi nahi / bahut halka
        return 0
    gx, gy = cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)
    s = float(np.percentile(np.sqrt(gx * gx + gy * gy), 99.5) / (rng + 1))
    sigma = (4.15 / max(s, 0.3) - 1) * 1.15
    return round(min(sigma, 4), 1) if sigma >= 1.3 else 0
