"""Backup translator (IndicTrans2 web API): sirf English -> Hindi, text hi bhejta hai (image nahi).
Popup ka switch on ho aur saari AI limit khatam ho tabhi use hota hai. Formal Hindi, gender ka dhyan nahi."""
from concurrent.futures import ThreadPoolExecutor

import requests

DEFAULT_URL = "https://translate-api.abym.us/translate"
LANGS = {"en"}


import re

# OCR ki aam galtiyan (stylized font): AI image dekh ke sudhaar leta, backup nahi
_FIX = [(r"\bRt(?='s\b)", "It"), (r"\bPon't\b", "Don't"), (r"\bWaa t\b", "Wait"),
        (r"\btais\b", "this"), (r"\bI'rn\b", "I'm"), (r"\brn\b", "m"),
        (r"\bbeh\b", "her"), (r"\b([Bb])ecaui?se\b", r"\1ecause"), (r"\bthrou[il]+gh\b", "through"),
        (r"\bva[il]+[il]t\b", "vault")]


_SHORT = {"a", "i", "o", "y", "hm", "hmm", "mm", "mhm", "shh", "psst", "tsk", "grr", "brr", "nth", "th"}


_DIG = str.maketrans("501734", "soltea")


_sp = [None]


def _spell(t):
    """OCR ki galat spelling ("Becauise", "throuigh") English dictionary se theek. Sirf 6+ akshar ke anjaan
    shabd; naam (beech mein Capital), awaaz (aaaa / kkuuk) aur chhote shabd nahi chhoote."""
    if _sp[0] is None:
        try:
            from spellchecker import SpellChecker
            _sp[0] = SpellChecker()
        except Exception:
            _sp[0] = False
    sp = _sp[0]
    if not sp:
        return t

    def fix(m):
        w = m.group(0)
        lw = w.lower()
        if len(w) < 6 or re.search(r"(.)\1\1", lw) or (w[0].isupper() and m.start() > 0) or lw in sp:
            return w
        c = sp.correction(lw)
        if not c or c == lw:
            return w
        return c.upper() if w.isupper() else (c.capitalize() if w[0].isupper() else c)
    return re.sub(r"[A-Za-z]+", fix, t)


def unknown_word(word):
    """Dictionary mein nahi? (Dictionary na ho to False: shak mein kuch mat hatao.)"""
    _spell("")
    sp = _sp[0]
    return bool(sp) and word.lower() not in sp


def clean(text):
    """Backup ko bhejne se pehle OCR text saaf karo. "" = kachra (bina matlab ke akshar), mat bhejo."""
    t = " ".join(text.split())
    t = re.sub(r"\.{2,}|…", "... ", t)  # "But...the" -> "But... the" (warna jud ke "But.the" aata)
    for a, b in _FIX:
        t = re.sub(a, b, t)
    t = _spell(t)
    t = re.sub(r"[^\w\s.,!?'\"()\-:;~]", "", t).strip()
    # hakla ke bolna "Th-this", "I-in", "Tr-treasure": asli shabd hi rakho (warna "Th" kachra gina jaata)
    t = re.sub(r"\b([A-Za-z]{1,3})-(?=\1[A-Za-z])", "", t, flags=re.I)
    # comic font mein OCR akshar ko ank padh leta: "i5" -> "is", "Pewce55" -> "Pewcess" ("67th" jaise rehne do)
    t = re.sub(r"\b(?=\w*[A-Za-z])(?=\w*\d)(?!\d+(?:st|nd|rd|th|s|k|m)\b)\w+\b",
               lambda m: m.group(0).translate(_DIG), t)
    words = re.findall(r"[A-Za-z']+", t)
    real =[w for w in words if (len(w.strip("'")) >= 2 and re.search(r"[aeiouyAEIOUY]", w))
            or w.lower() in _SHORT or re.fullmatch(r"(?i)h+m+|m+|s+h+|g+r+|p+s+t+|t+s+k*", w)]
    letters = sum(len(w) for w in real)
    toks = [w for w in t.split() if re.search(r"\w", w)]
    junk = [w for w in toks if re.search(r"\d", w) and re.search(r"[A-Za-z]", w)
            and not re.fullmatch(r"\d+(?:st|nd|rd|th|s|k|m)\W*", w)]  # "60n6" jaisa
    if letters < 3 or junk or len(real) < 0.75 * max(1, len(toks), len(words)):
        return ""
    # shuru mein akela atka akshar ("W what") hata do
    t = re.sub(r"^([A-Za-z])\s+(?=\1)", "", t, flags=re.I)
    return t


def _one(text, key, url):
    text = clean(text)
    if not text.strip():
        return ""
    r = requests.post(url, json={"text": text, "source_lang": "en", "target_lang": ["hi"]},
                      headers={"X-API-Key": key}, timeout=60)
    r.raise_for_status()
    return r.json()["results"][0]["translation"]


def translate(texts, cfg):
    """texts: har bubble ka text. Ek request mein ek hi bubble (kai lines jod deta hai), isliye saath-saath."""
    key = cfg.get("api_key", "")
    url = cfg.get("url") or DEFAULT_URL
    with ThreadPoolExecutor(6) as ex:
        return list(ex.map(lambda t: _one(t, key, url), texts))
