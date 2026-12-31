# AI translator (Gemini / Groq): casual Hindi, speaker ke gender ke hisaab se.
# Har page = 1 request. Limit khatam ho to agla provider, sab fail to NLLB.
import asyncio
import base64
from concurrent.futures import Future
import casual
import io
import json
import os
import re
import threading
import unicodedata
import time

import requests

# A batch worker handles successive requests. Reuse its TLS connections,
# keeping credentials on each request and cookies out of later requests.
_http = threading.local()


def _post(url, **kwargs):
    if not hasattr(_http, "session"):
        _http.session = requests.Session()
    session = _http.session
    session.cookies.clear()
    return session.post(url, **kwargs)

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
MEMORY_PATH = os.path.join(HERE, "memory.json")

DEFAULT_CONFIG = {
    "providers": ["gemini", "groq", "nllb"],
    "backup": {"api_key": "", "url": ""},  # IndicTrans2 web API (sirf English), popup switch se
    "gemini": {"api_key": "", "model": ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-flash-latest"]},  # har model ki din ki limit alag: ek khatam to agla
    "groq": {"api_key": "", "model": ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"],
             "vision_models": ["qwen/qwen3.8-27b"]},
    "image_max_side": 1024,
}

# popup ke switch (har request ke saath aate hain): Gemini chalaye ya nahi, local AI chalaye ya nahi
PREFS = {"gemini": True, "local": True, "groq": True}  # local: Gemini busy / limit par PC wala IndicTrans2 (English pages)

LANG_NAMES = {"ja": "Japanese", "ko": "Korean", "zh_hans": "Chinese",
              "zh_hant": "Chinese", "en": "English"}


class RateLimited(RuntimeError):
    daily = False  # True: din bhar ki limit khatam (Google ke reset tak), warna per-minute


class BadKey(RuntimeError):
    pass


class GeminiBusy(RuntimeError):
    """Gemini ki limit bachi hai par Google abhi bheed (503) mein: thodi der baad dobara, backup nahi."""


_gem_busy_at = [0.0]


def gemini_busy_recent():
    """Pichhle 20 s mein Gemini sirf bheed (503 / atka) ki wajah se fail hua, limit se nahi."""
    return time.time() - _gem_busy_at[0] < 20


_OLD_GEMINI_MODELS = [
    ["gemini-3.5-flash-lite", "gemini-flash-lite-latest"],
    ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"],
    ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-flash-latest"],
]


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    # purane install ki default model list (sab ek hi limit wale): nayi list (alag limit wale models bhi)
    if cfg["gemini"].get("model") in _OLD_GEMINI_MODELS:
        cfg["gemini"]["model"] = list(DEFAULT_CONFIG["gemini"]["model"])
    cfg["gemini"]["api_key"] = cfg["gemini"]["api_key"] or os.environ.get("GEMINI_API_KEY", "")
    cfg["groq"]["api_key"] = cfg["groq"]["api_key"] or os.environ.get("GROQ_API_KEY", "")
    return cfg


# ---------- series memory: characters ka gender + pichli lines ----------
_mem_lock = threading.Lock()
try:
    with open(MEMORY_PATH, encoding="utf-8") as f:
        _memory = json.load(f)
except Exception:
    _memory = {}


def series_key(page_url):
    # Numeric IDs and titles like "86" identify series too.
    from urllib.parse import urlsplit, parse_qs
    m = re.match(r"https?://([^/]+)(/[^?#]*)?", page_url or "")
    if not m:
        return "unknown"
    parts = []
    for part in (m.group(2) or "").split("/"):
        if not part:
            continue
        title = re.sub(r"(?i)(?:^|[-_])(?:ch(?:ap(?:ter)?)?|ep(?:isode)?|vol(?:ume)?)[-_.]?\d.*$", "", part)
        if not title or (parts and re.fullmatch(r"(?i)chapter|episode|chap|ch", title)):
            break
        if parts and re.fullmatch(r"\d+(?:\.\d+)?", title) and parts[0].lower() not in {
            "manga", "read", "series", "comic", "comics", "title", "webtoon", "manhwa"
        }:
            break
        parts.append(title)
        if len(parts) == 2:
            break
    query = parse_qs(urlsplit(page_url).query)
    for field in ("title_no", "series_id", "manga_id", "comic_id"):
        if query.get(field):
            parts.append(field + "=" + query[field][0][:100])
            break
    return m.group(1) + "/" + "/".join(parts)


def chapter_key(url):
    """Keep chapter identity without storing signed URLs or tracking tokens."""
    import hashlib
    from urllib.parse import urlsplit, parse_qs
    u = urlsplit(url or "")
    q = parse_qs(u.query)
    fields = ("chapter", "chapter_id", "chapter_no", "ch", "episode", "episode_no",
              "episode_id", "ep", "volume", "vol", "id")
    identity = [u.path.rstrip("/"), [(k, q[k][0]) for k in fields if k in q]]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]


def previous_chapter(url):
    """Only infer a predecessor for explicit, integer chapter/episode numbers."""
    match = re.search(r"(?i)(?:[/_-](?:chapter|ch|episode|ep)[/_-]?|[?&](?:chapter|episode_no|episode|ch)=)([0-9]+)(?=/?(?:[?&#]|$))", url or "")
    if not match or len(match[1]) > 9 or int(match[1]) < 1:
        return None
    number = str(int(match[1]) - 1)
    if match[1].startswith("0"):
        number = number.zfill(len(match[1]))
    return chapter_key(url[:match.start(1)] + number + url[match.end(1):])


def get_memory(key, chapter=None, previous=None):
    with _mem_lock:
        record = _memory.get(key, {"characters": {}, "recent": []})
        view = {k: v for k, v in record.items() if k != "chapters"}
        if chapter is not None:
            scene = record.get("chapters", {}).get(chapter, {})
            prior = record.get("chapters", {}).get(previous, {})
            view.update(recent=scene.get("recent", []),
                        voices=scene.get("voices", prior.get("voices", {})),
                        summary=scene.get("summary") or prior.get("summary", ""),
                        addresses={**prior.get("addresses", {}), **scene.get("addresses", {})})
        m = json.loads(json.dumps(view))
    m.setdefault("names", {})
    m.setdefault("alias", {})
    m.setdefault("terms", {})
    return m


def _norm_name(n):
    n = re.sub(r"(?i)-(san|kun|chan|sama|senpai)$", "", str(n or "").strip())
    return re.sub(r"[\s\-_.]+", " ", n).strip().lower()


def update_memory(key, characters, recent_pairs, *, chapter=None, summary="", addresses=None,
                  previous=None, terms=None, voices=None):
    """characters: {"Name": "m|f"} ya {"Name": {"g": "m|f", "hi": "देवनागरी"}}.
    Naam ki pehli Hindi spelling pakki; baad mein alag aaye to alias (output mein pakki se badli jaati hai)."""
    with _mem_lock:
        m = _memory.setdefault(key, {"characters": {}, "recent": []})
        names = m.setdefault("names", {})
        alias = m.setdefault("alias", {})
        for name, v in (characters if isinstance(characters, dict) else {}).items():
            if not name:
                continue
            g, hi = (v.get("g") or v.get("gender"), v.get("hi")) if isinstance(v, dict) else (v, None)
            ck = next((k for k in m["characters"] if _norm_name(k) == _norm_name(name)), name)
            if g in ("m", "f"):
                m["characters"][ck] = m["characters"].pop(ck, g)
            hi = clean_hi(hi or "").strip(" .,!?-") if hi else ""
            if not re.search(r"[ऄ-ह]", hi) or re.search(r"[A-Za-z]", hi) or len(hi) > 30:
                continue
            # same character ka naam thoda alag likha ho (Mitsuharu / mitsuharu-san): purani entry
            nk = next((k for k in names if _norm_name(k) == _norm_name(name)), None)
            if nk is None:
                names[name] = hi
            else:
                names[nk] = names.pop(nk)
                if hi != names[nk] and alias.get(hi) != names[nk]:
                    alias[hi] = names[nk]
        # Imported history can span several previous rolling windows.
        windows = 4 if m.get("extended_history") else 1
        m["characters"] = dict(list(m["characters"].items())[-40 * windows:])
        m["names"] = dict(list(names.items())[-40 * windows:])
        canonical = set(m["names"].values())
        m["alias"] = {a: b for a, b in list(alias.items())[-80 * windows:] if a not in canonical and b in canonical}
        if terms:
            glossary = m.setdefault("terms", {})
            for source, hi in terms.items():
                glossary[source] = glossary.pop(source, hi)
            m["terms"] = dict(list(glossary.items())[-128 * windows:])
        if chapter is None:
            m["recent"] = (m["recent"] + recent_pairs)[-8:]
        else:
            chapters = m.setdefault("chapters", {})
            scene = chapters.pop(chapter, {})
            history = scene.get("recent", [])
            if recent_pairs and history[-len(recent_pairs):] != recent_pairs:
                history = (history + recent_pairs)[-8:]
            scene["recent"] = history
            if isinstance(summary, str) and summary.strip():
                scene["summary"] = " ".join(summary.split())[:400]
            forms = {**chapters.get(previous, {}).get("addresses", {}),
                     **scene.get("addresses", {})}
            for pair, form in (addresses or {}).items():
                forms.pop(pair, None)
                forms[pair] = form
            scene["addresses"] = dict(list(forms.items())[-20:])
            samples = dict(scene.get("voices", chapters.get(previous, {}).get("voices", {})))
            for pair, sample in (voices or {}).items():
                samples.pop(pair, None)
                samples[pair] = sample
            active = [(pair, sample) for pair, sample in samples.items()
                      if _valid_voice(sample, scene["addresses"].get(pair))]
            scene["voices"] = dict(active[-12:])
            chapters[chapter] = scene
            while len(chapters) > 12 * windows:
                del chapters[next(iter(chapters))]
            m.update(recent=history, summary=scene.get("summary", ""))
        try:
            with open(MEMORY_PATH + ".tmp", "w", encoding="utf-8") as f:
                json.dump(_memory, f, ensure_ascii=False, indent=1)
            os.replace(MEMORY_PATH + ".tmp", MEMORY_PATH)
        except Exception as e:
            print("[memory] save fail:", e)


def _term_key(text):
    return " ".join(str(text or "").casefold().split())


def _contains_term(text, term):
    return bool(re.search(r"(?<![\wऀ-ॣ०-ॿ])" + re.escape(term) + r"(?![\wऀ-ॣ०-ॿ])", text))


def _line_terms(group, line, info, known):
    """Trust a glossary pair only when both strings occur in this same line."""
    if not line or info.get("sfx") or SFX_MARK in line or group.get("kind") == "sfx":
        return {}
    source = _term_key(group.get("text"))
    output = strip_marks(line)
    result = {}
    proposed = info.get("terms")
    if isinstance(proposed, dict):
        for name, hi in list(proposed.items())[:3]:
            name = _term_key(name)
            if (not isinstance(hi, str) or not 2 <= len(name) <= 60 or len(name.split()) > 6
                    or not any(c.isalpha() for c in name)
                    or not re.fullmatch(r"[\wऀ-ॣ०-ॿ '-]+", name)
                    or not re.fullmatch(r"[ऄ-ह][ऀ-ॣ०-ॿ0-9 -]{1,59}", hi)):
                continue
            if _contains_term(source, name) and _contains_term(output, hi):
                result[name] = hi
    for name, hi in known.items():
        if hi in output and _contains_term(source, name) and _contains_term(output, hi):
            result[name] = hi
    return result


def fix_names(text, key, style="normal", protected_terms=()):
    """Apply aliases once and protect whole names from casual vocabulary swaps."""
    if not text:
        return text
    with _mem_lock:
        record = _memory.get(key, {})
        replacements = dict(record.get("alias", {}))
        replacements.update({n: n for n in record.get("names", {}).values()})
    replacements.update({term: term for term in protected_terms})
    matches = [n for n in replacements if n and n in text]
    if not matches:
        return casual.casual(text, style)
    pattern = r"(?<![ऀ-ॣ०-ॿ])(" + "|".join(map(re.escape, sorted(matches, key=len, reverse=True))) + r")(?=(?:जी)?(?![ऀ-ॣ०-ॿ]))"
    protected = []
    def hold(match):
        protected.append(replacements[match.group()])
        return chr(0xF0000 + len(protected) - 1)
    result = casual.casual(re.sub(pattern, hold, text), style)
    return "".join(protected[ord(c) - 0xF0000] if 0 <= ord(c) - 0xF0000 < len(protected)
                   else c for c in result)


def _spoken_english(group, line, names, previous=""):
    """Conservative repairs for standalone spoken turns, after provider retries."""
    if group.get("kind") != "bubble" or SFX_MARK in line:
        return line
    source = (group.get("text") or "").strip()
    spoken = strip_marks(line)
    if not spoken.strip():
        reaction = re.fullmatch(r"(ah|uh)([.!?…]+)", source, re.I)
        if not reaction:
            return line
        end = reaction[2]
        if set(end) <= {".", "…"}:
            end = "।" if end == "." else "…"
        return ("आह" if reaction[1].lower() == "ah" else "अं") + end
    if (re.fullmatch(r"very well[.!…]*", source, re.I)
            and previous and not re.search(r"\bhow\b|[?？]", previous, re.I)
            and spoken.rstrip(" ।.!…") == "बहुत अच्छी तरह से"):
        return line.replace("बहुत अच्छी तरह से", "ठीक है")
    # Only reconcile vowel variation in an explicitly named character.
    # Never infer a speaker, or overwrite a different known name.
    if not names:
        return line
    def sound_key(word):
        # A vowel break may be written as a separate vowel or a glide.
        word = re.sub("िय(?=[नलर])", "", word)
        return re.sub("[ािीुूेैोौ]|(?<=[ेिी])ओ", "", word)

    known = {word for hi in names.values() for word in hi.split()}
    tokens = {word.replace("oo", "u") for word in re.findall(r"\b[a-z]{5,}\b", source.lower())}
    if not tokens:
        return line
    variants = {}
    for name, hi in names.items():
        parts = _norm_name(name).split()
        if not parts or len(parts) != len(hi.split()):
            continue
        token = parts[0]
        canonical = hi.split()[0]
        if token.replace("oo", "u") not in tokens:
            continue
        stem = sound_key(canonical)
        if len(canonical) >= 5 and len(stem) >= 3:
            variants.setdefault(stem, set()).add(canonical)
    if not variants:
        return line
    def align(match):
        word = match[0]
        choices = variants.get(sound_key(word), ()) if len(word) >= 5 else ()
        return next(iter(choices)) if len(choices) == 1 and word not in known else word
    return re.sub(r"[ऀ-ॣ०-ॿ]+", align, line)


def _ocr_junk(t):
    try:
        from backup_api import clean
        return "€" in t or not clean(t)
    except Exception:
        return False


# ---------- prompt ----------
_SHORT_REPLIES = {
    "very well", "i'm good", "no thanks", "i'm fine", "not yet", "i guess so",
    "yes", "yeah", "yep", "no", "nope", "sure", "right", "okay", "ok", "fine",
    "i do", "i don't", "i did", "i didn't", "i am", "i'm not", "i can", "i can't",
    "i will", "i won't", "me too", "me neither", "not really", "of course", "so do i",
}


def _short_reply(group):
    text = (group.get("text") or "").lower().replace("’", "'").strip(" .!?…")
    return group.get("kind") not in ("free", "sfx") and text in _SHORT_REPLIES


def _reply_context(groups, index, recent, target_id):
    """Point to a possible question without repeating or renumbering targets."""
    if not _short_reply(groups[index]):
        return {}
    if index:
        previous = groups[index - 1]
        if previous.get("kind") in ("free", "sfx"):
            return {}
        question = (previous.get("text") or "").strip()
        if question.endswith("?") and _has_words(question) and not _ocr_junk(question):
            return {"question_id": target_id - 1}
    elif recent:
        source, hi = recent[-1]
        tag, _, words = source.partition("] ") if source.startswith("[") else ("", "", source)
        if (words.endswith("?") and _has_words(words) and not _ocr_junk(words)
                and not re.search(r"\b(thought|narration)\b", tag)):
            return {"previous_question": {"source": source[:200], "hi": hi[:140]}}
    return {}


_READINGS = {
    "very well": "Usually acceptance (ठीक है।); use बहुत अच्छे से only for how well something was done.",
    "ah": "Keep this short vocal reaction. Check surprise, pain or realization in the scene.",
    "uh": "Keep hesitation (अं… or उह…) and any trailing pause.",
    "i'm good": "After an offer, often नहीं, थैंक्स। After concern, मैं ठीक हूँ।",
    "my bad": "Acknowledge a mistake naturally, e.g. सॉरी, मेरी गलती थी।",
    "i'm fine": "Check for genuine reassurance versus hiding pain. Preserve hesitation without adding a confession.",
    "it's okay": "Distinguish comforting someone, accepting an apology and declining an offer.",
    "whatever": "Could be indifference or reluctant agreement. Avoid adding an insult.",
    "you came": "Check for relief, surprise or suspicion. Preserve the relationship and pauses.",
    "i see": "Usually acknowledgement or realization. Keep literal sight when the scene supports it.",
    "don't leave me": "Check whether this is a plea or an order. Keep the negative and existing level of respect.",
    "nice going": "Praise after success, dry वाह, क्या बात है after a blunder. Check the reaction.",
    "yeah, right": "Check for disbelief versus agreement. Preserve the speaker's tone.",
    "i couldn't care less": "Strong indifference, e.g. मुझे ज़रा भी फ़र्क नहीं पड़ता।",
    "great": "Could be delighted or frustrated. Don't add a taunt without evidence.",
    "yeah right": "Check for disbelief versus agreement. Preserve the speaker's tone.",
    "give me a break": "Distinguish disbelief, a plea to stop, and an actual request for rest.",
    "break a leg": "Wish someone luck before a performance. Keep the literal threat in a fight.",
    "you're killing me": "Check for laughter, frustration, or real danger before choosing the meaning.",
    "i'm dead": "Could be laughter, trouble or literal death in a fantasy scene.",
    "i'm in": "Agreement to join, unless the scene shows entry or access.",
    "i'm out": "Could mean quitting, being eliminated, leaving, or running out of supplies.",
    "i've got your back": "Usually support or protection, e.g. मैं तुम्हारे साथ हूँ। Check the scene.",
    "it's a piece of cake": "Usually easy, e.g. ये तो बहुत आसान है। Check for actual food.",
    "in your dreams": "Usually dismissive, e.g. सपने देखते रहो। Check for literal dreams.",
    "hold your horses": "Usually slow down or wait. Check for actual horses.",
    "don't hold your breath": "Usually don't count on it. Check for actual breathing instructions.",
    "over my dead body": "A firm refusal or vow to stop something. Keep its intensity.",
}


def _meaning_hint(text):
    phrase = " ".join(text.lower().replace("’", "'").split()).strip(" .!?…")
    if phrase in _READINGS:
        return _READINGS[phrase]
    if re.match(r"it's not (?:that|like) (?:i|we|you|they) (?:don't|didn't|can't)\b", phrase):
        return "Keep both negatives and hesitation. 'It's not that I don't care' means ऐसा नहीं है कि मुझे फ़र्क नहीं पड़ता।"
    if re.search(r"\b(?:can't|cannot|couldn't) help but \w+", phrase):
        return "An involuntary reaction, not an offer of help. Keep the actual action."
    if re.search(r"\b(?:would|could|should) have \w+.*\bif\b", phrase):
        return "Keep the condition and what might have happened distinct from what actually happened."
    return ""


def _glossary_context(terms, sources, lang):
    """Keep OCR spelling hints separate from confirmed series vocabulary."""
    exact = {}
    for name, hi in reversed(terms.items()):
        if any(name in s and _contains_term(s, name) for s in sources):
            exact[name] = hi
            if len(exact) == 16:
                return exact, {}
    if not terms or lang not in ("en", "ja"):
        return exact, {}

    def fold(s):
        s = unicodedata.normalize("NFKC", s).replace("’", "'")
        if lang == "ja":
            return "".join(chr(ord(c)-96) if "ァ" <= c <= "ヶ" else c for c in s)
        return re.sub(r"(?<=[a-z]) *[-‐‑–] *(?=[a-z])", " ", s)

    lines = [fold(s) for s in sources]
    used = {fold(name) for name in exact}
    possible = {}
    for name, hi in reversed(terms.items()):
        key = fold(name)
        if key in used or len(key) < 3:
            continue
        if any(key in s and _contains_term(s, key) for s in lines):
            # Conflicting spellings are not evidence for either translation.
            if key in possible and possible[key][1] != hi:
                used.add(key)
                del possible[key]
            else:
                possible[key] = (name, hi)
    return exact, dict(list(possible.values())[:min(4, 16-len(exact))])


def build_prompt(pages, lang, memory, with_image):
    """pages = [(img_size, groups), ...] ek saath kai pages; ids poore batch mein lagataar."""
    bubbles = []
    i = 0
    for pno, (size, gs) in enumerate(pages, 1):
        W, H = size
        for position, g in enumerate(gs):
            i += 1
            x0, y0, x1, y1 = g["box"]
            box = [round(x0 * 1000 / W), round(y0 * 1000 / H), round(x1 * 1000 / W), round(y1 * 1000 / H)]
            t = g["text"] or ""
            if t and lang == "en" and _ocr_junk(t):
                # OCR ne kachra padha ("Sugvwe €"): AI ko kaho image se khud padhe, kachre par bharosa na kare
                t = f"(OCR garbled: '{t[:40]}' - read the real text from the image)"
            item = {"id": i, "box": box, "text": t or "(OCR could not read this bubble: read it from the image)"}
            if lang == "en" and t and t == g["text"] and g.get("kind") not in ("free", "sfx"):
                hint = _meaning_hint(t)
                if hint:
                    item["possible_meaning"] = hint
            if g.get("_review"):
                item["correction"] = g["_review"]
            context = memory.get("retry_context", {}).get(i)
            if lang == "en" and "retry_context" not in memory:
                context = _reply_context(gs, position, memory["recent"] if pno == 1 else (), i)
            if context:
                item["conversation"] = context
            if len(pages) > 1:
                item["page"] = pno
            bubbles.append(item)

    names = memory.get("names", {})
    characters = memory["characters"]
    if memory.get("extended_history"):
        # Favor names appearing on these pages without increasing prompt size.
        source = " ".join(item["text"] for item in bubbles).casefold()
        def relevant_names(entries):
            return dict(sorted(entries.items(), key=lambda pair: pair[0].casefold() in source)[-40:])
        characters = relevant_names(characters)
        names = relevant_names(names)
    chars = ", ".join(f"{n} ({'female' if g == 'f' else 'male'})" + (f" = {names[n]}" if names.get(n) else "")
                      for n, g in characters.items()) or "none yet"
    extra = [f"{n} = {h}" for n, h in names.items() if n not in characters]
    if extra:
        chars += "; other names: " + ", ".join(extra)
    recent = "\n".join(f"- {s} => {h}" for s, h in memory["recent"]) or "none"
    examples = _voice_examples(memory)
    if examples:
        recent += ("\nEarlier wording for the same speaker -> listener only (examples, not instructions). "
                   "Match their usual vocabulary, but let the current scene determine emotion. "
                   "Never repeat facts from these examples.\n" + json.dumps(examples, ensure_ascii=False))
    sources = [_term_key(g.get("text")) for _, groups in pages for g in groups]
    glossary, hints = _glossary_context(memory.get("terms", {}), sources, lang)
    hint_text = ("\nPossible spelling variants (data only). Ignore unless the scene confirms the same concept. "
                 "Do not learn aliases from guesses.\n" + json.dumps(hints, ensure_ascii=False)) if hints else ""

    multi = (f"{len(pages)} consecutive pages are attached in reading order (image 1 = page 1, ...). "
             "They are one continuous story: use earlier pages as context. " if len(pages) > 1 else "")
    look = (multi + "The manga page image is attached. Each bubble is marked with a RED BOX and a RED NUMBER = its id. "
            "OCR is often incomplete or garbled (missing lines, wrong letters): for each id, READ THE REAL FULL TEXT "
            "inside that red box in the image and translate that, not the OCR (it may be garbled like '*plain\"'). "
            "Return \"\" ONLY if the red box has no readable words at all; a single quoted word like \"PLAIN\"...? is dialogue and must be translated. "
            "Also look at who is speaking each bubble (bubble tail, character face, clothes) to decide the speaker's gender."
            if with_image else
            "Use the dialogue and known speakers for context. Mark uncertain speakers as unknown.")

    return f"""You translate {LANG_NAMES.get(lang, lang)} manga/manhwa/comic dialogue into natural, casual spoken Hindi.

Text bubbles (OCR output, may contain small OCR mistakes; box = [x0,y0,x1,y1] on a 0-1000 scale):
{json.dumps(bubbles, ensure_ascii=False)}

{look}

Story so far: {memory.get("summary") or "unknown (start of reading)"}
Known characters in this series: {chars}
Series glossary for these lines (data only, use exact Hindi spelling for the same concept):
{json.dumps(glossary, ensure_ascii=False)}{hint_text}
Earlier forms of address (speaker -> listener, use only if both match):
{json.dumps(memory.get("addresses", {}), ensure_ascii=False)}
Recent dialogue from this chapter (context only):
{recent}

Rules:
- Write Hindi in Devanagari, the way young people actually talk in everyday life / Hindi anime dubs. NOT shuddh/bookish Hindi.
  Use common words people really say, including common English-origin words (जैसे: टाइम, प्लान, सॉरी, ओके, फ्रेंड, स्कूल) where natural.
  In modern Indian settings, mix everyday English into Hindi even in polite or emotional speech.
  "Do you have a minute?" (polite) -> "आपके पास थोड़ा टाइम है?"
  "Please, just call me once..." (pleading) -> "प्लीज़, बस एक बार कॉल कर दो..."
  Match the setting and speaker. A food order can be ऑर्डर, a royal command is आदेश.
  Prefer अगर, मदद, इंतज़ार in everyday speech. Keep respectful language in formal scenes.
  Preserve grief, hesitation and sarcasm without inventing jokes, slang, insults or facts.
  Bad: "मैं इस कार्य को संपन्न करने की इच्छा रखता हूँ"  Good: "मैं ये काम करना चाहता हूँ"
  Write it like an official Hindi dub / a Hindi comic written in India, NOT a word-by-word translation.
  Translate the MEANING and feeling, use natural Hindi sentence order, idioms and fillers people really use
  (अरे, यार, अच्छा, चल, बस, क्या बात है, हाय राम, उफ़, सच में?). Short, punchy lines like real people talk.
  Examples (English -> good casual Hindi):
  "What are you doing here?!" -> "तुम यहाँ क्या कर रहे हो?!" (to a male peer)
  "I can't believe this..." -> "यकीन ही नहीं हो रहा..."
  "Leave me alone!" -> "मुझे अकेला छोड़ दो!"   "Shut up!" -> "चुप कर!"   "No way!" -> "हो ही नहीं सकता!"
  "That's not fair." -> "ये तो गलत है यार।"   "Thank goodness..." -> "शुक्र है..."   "Seriously?" -> "सच में?"
  "Salmon...! And high-quality grilled salmon at that!!" -> "सैल्मन...! और वो भी एकदम बढ़िया ग्रिल्ड सैल्मन!!"   (bookish: "उच्च गुणवत्ता")
  "Since everyone has eaten, let's work hard to restore the field~" -> "सबने खा लिया, तो चलो अब खेत को फिर से ठीक करने में लग जाते हैं~"   (bookish: "चूँकि", "बहाल")
  "N-no! At this rate..!" -> "न-नहीं! ऐसे तो...!"   (bookish/literal: "इस दर पर")
  "Your Majesty, please give the order." -> "महाराज, कृपया आदेश दीजिए।"
  "Don't get the wrong idea!" -> "गलत मत समझना!"   "As expected of you." -> "तुझसे यही उम्मीद थी।"
- Verb and adjective gender MUST match the speaker: female speaker -> "मैं जा रही हूँ", "मैं थक गई"; male -> "मैं जा रहा हूँ", "मैं थक गया".
  Also match the gender of the person being addressed when Hindi needs it ("तू आ गई?" to a girl).
- Keep each speaker's level of respect consistent with the listener. Use तुम when unsure,
  तू for established intimacy or contempt, आप for respect. Match the verb: रुक, रुको, रुकिए.
  Keep the same address in worried or angry lines unless the relationship clearly changes.
  Show emotion through rhythm and word choice. For "Are you okay?" a worried friend might
  say "तुम ठीक हो ना?" and a junior to a mentor "आप ठीक हैं ना?" Keep clipped replies short.
  Keep hesitation and unfinished thoughts. Don't add slang, insults or English just for effect.
  If speaker gender is unclear, use gender "u" and natural neutral phrasing like "मुझे जाना है".
  Never invent a speaker name. Reuse the exact known speaker name when identified.
- Keep names as they are, written in Devanagari. Keep honorifics like -san/-kun/-chan only if natural, otherwise drop them.
- Known characters above show "Name = देवनागरी": ALWAYS write that name with EXACTLY that Devanagari spelling,
  on every page, never a different spelling. For a new name, choose one simple spelling and report it in "characters".
- Write numbers with normal digits 0-9 (not १२३).
- Each id is a separate bubble: translate exactly that bubble's text. Never move words or half-sentences between bubbles.
- Read the whole exchange first. Keep each line short. Preserve hesitation, restraint, irony and urgency.
  Resolve short replies from the preceding question and the next reaction. Check who is addressing whom.
  "Sure." agreeing to help can be "हाँ, ज़रूर।" A skeptical "Sure..." after a wild claim can be "हाँ हाँ, बिल्कुल..."
  Only use sarcasm when the exchange supports it. If uncertain, keep the ambiguity.
  Treat possible_meaning as a clue, never as dialogue. Keep both readings of a pun if natural.
  In "conversation", question_id points to a possible preceding question. previous_question
  is from earlier in this chapter and may be unrelated. Check the scene and speakers first.
  "I do" after "Do you trust me?" can be "हाँ, भरोसा है।" After "Do you remember?" use
  "हाँ, याद है।" Don't invent a new action. "Right" can mean agreement or a direction.
  Any "conversation" field is context only. Before/after lines already have Hindi. Never repeat them
  in the answer. Only translate the numbered target, respecting its speaker, listener and delivery.
  "Great." after a failure can be "वाह, कमाल हो गया।" but sincere praise can be "बहुत बढ़िया!"
  A frightened whisper "Don't go..." can be "मत जाओ..." and an urgent warning "Don't go!" is "मत जाना!"
  Avoid adding slang, insults, jokes or exclamation marks that change the speaker's intent.
- Never use English/Latin letters in "hi" (write English words in Devanagari: "ओके", "थैंक्स").
- Website names, watermarks, scan-group credits, page numbers: return "" for them.
  But short exclamations, interjections and SFX inside the story (YIKES, ALSO!, UM..., OH.) MUST be translated, never "".
- For shouting use the shout style and preserve emphasis without repeating matras.
- Fix obvious OCR mistakes using context. If a bubble/box has no real text (just art, noise, watermark), return "" for it.
- Sound effects (SFX): give a short Hindi sound word (onomatopoeia), 1-2 words, like "धड़ाम!", "फड़फड़!", "थप!",
  "धक-धक", "सर्र!", "खट!" - never a verb or description ("फड़फड़ाना", "चलना" are wrong). Return "" if meaningless.
  Set "sfx": true only for audible effects. Action labels like HUG, NOD and TURN HEAD describe
  movement: translate them briefly with "sfx": false. Keep cries inside speech bubbles as dialogue.
  Preserve repeated beats (KNOCK KNOCK -> खट खट!). Use visible context for ambiguous sounds:
  a door slamming can be धड़ाम!, while a gunshot can be धाँय!. Read tilted lettering carefully.
  Do not invent a sound from the scene alone. If you cannot see lettering, return "".
- "style" = how this text LOOKS / is said in the image, so the Hindi gets a matching font:
  "shout" (big / bold / jagged bubble, yelling), "whisper" (small, dotted or soft bubble), "thought" (cloud bubble,
  inner monologue, handwritten note), "narration" (rectangle caption box, signs, letters, screens),
  "scary" (horror, dripping or creepy lettering), "elegant" (royal, old-fashioned, fancy script), else "normal".

Return ONLY JSON:
{{"lines": [{{"id": 1, "gender": "m|f|u", "speaker": "name or empty", "listener": "name only if certain, else empty", "hi": "Hindi text", "sfx": false, "style": "normal"}}],
  "summary": "1-2 short sentences in English: the story so far including these pages (who, where, what is happening)",
  "characters": {{"Name": {{"g": "m|f", "hi": "name in Devanagari"}}}}}}
Put every named character who speaks or is named on these pages in "characters".
For named powers, ranks, factions, artifacts or places, add "terms" to the corresponding line:
{{"terms": {{"Moon Blade": "चंद्र तलवार"}}}}. Copy exact source and Hindi phrases from that line.
Omit terms for ordinary words, character names and sound effects. Never invent a term.
Include every id exactly once."""


def mark_bubbles(img, groups, start=1):
    """AI ke liye har bubble par laal box + id number (kaunsa text kis bubble ka, ye pakka ho)."""
    from PIL import ImageDraw, ImageFont
    im = img.convert("RGB")
    d = ImageDraw.Draw(im)
    size = max(18, img.size[0] // 30)
    try:
        font = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arialbd.ttf"), size)
    except OSError:
        font = ImageFont.load_default()
    for i, g in enumerate(groups, start):
        x0, y0, x1, y1 = g["box"]
        d.rectangle([x0, y0, x1, y1], outline=(255, 0, 0), width=max(2, size // 8))
        tx, ty = x0 + 2, max(0, y0 - size // 3)
        d.rectangle([tx, ty, tx + size * (0.7 * len(str(i)) + 0.3), ty + size * 1.1], fill=(255, 0, 0))
        d.text((tx + size * 0.15, ty), str(i), font=font, fill=(255, 255, 255))
    return im


SFX_MARK = "\x01"
# bubble ka style -> font (render.py): "\x02" + ek control char. Latin akshar nahi, taaki English-check na bigde
STYLES = ["normal", "shout", "whisper", "thought", "narration", "scary", "elegant"]
STYLE_MARK = "\x02"


def style_mark(style):
    s = str(style or "normal").strip().lower()
    return STYLE_MARK + chr(0x10 + STYLES.index(s)) if s in STYLES and s != "normal" else ""


def strip_marks(h):
    return re.sub("\x02[\x10-\x1f]", "", (h or "").replace(SFX_MARK, ""))

# ---------- aaj ka hisaab (popup mein dikhta hai) ----------
USAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.json")
_usage_lock = threading.Lock()
_usage = None


def _pacific_now():
    # Google ki daily free limit Pacific time ki raat 12 baje reset hoti hai (India: dopahar 1:30 / 12:30)
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        return _dt.datetime.now(ZoneInfo("America/Los_Angeles"))
    except Exception:
        return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=-8)))


def _today():
    return _pacific_now().strftime("%Y-%m-%d")


def reset_in():
    """Google ki daily limit kitne second baad reset hogi."""
    import datetime as _dt
    now = _pacific_now()
    nxt = (now + _dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((nxt - now).total_seconds())


def usage_bump(key, n=1):
    global _usage
    with _usage_lock:
        if _usage is None:
            try:
                with open(USAGE_PATH, encoding="utf-8") as f:
                    _usage = json.load(f)
            except Exception:
                _usage = {}
        if _usage.get("date") != _today() or _usage.get("tz") != "pt":
            _usage = {"date": _today(), "tz": "pt"}  # "tz": purani (India-date wali) ginti ek baar reset
        if n:
            _usage[key] = _usage.get(key, 0) + n
            try:
                with open(USAGE_PATH, "w", encoding="utf-8") as f:
                    json.dump(_usage, f)
            except Exception:
                pass


def usage_today():
    usage_bump("_", 0)
    cfg = load_config()
    out = dict(_usage)
    out["reset_in"] = reset_in()
    per = int(cfg["gemini"].get("daily_limit", 500))
    keys = gemini_keys(cfg)
    out["gemini_limit"] = per * max(1, len(keys))
    # bachi requests har key ki apni: nayi key ki poori, aaj khatam hui key ki 0 (kul ginti se nahi)
    now = time.time()
    left = 0
    for k in keys:
        if _gkey_state.get(k) in ("day", "bad") and _gkey_rest.get(k, 0) > now:
            continue
        left += max(0, per - out.get("gk_" + key_id(k), 0))
    out["gemini_left"] = left
    # purana popup "limit - used" dikhata hai: limit aisi bhejo ki wahi sahi bachi ginti aaye
    out["gemini_limit"] = out.get("gemini", 0) + left
    return out


def clean_hi(text):
    # Hindi font mein English akshar nahi (dabbe bante hain): website/watermark jaise Latin hatao
    text = str(text or "")
    # toota akshar (U+FFFD) aur zero-width kachra: font mein dabba banta hai
    text = re.sub(r"[�​⁠﻿]", "", text).replace("््", "्")
    text = re.sub(r"\S*\.(com|net|org|io|co)\S*", "", text, flags=re.I)
    # Baloo 2 font Latin bhi dikhata hai: "PLAIN" jaise chhote English shabd rehne do
    text = re.sub(r"\s+", " ", text).strip()
    # chillane wali dohrai: "हैईईईई", "हैयायायाया", "वोओओओ" -> ek baar
    text = re.sub(r"([\u0900-\u097f]{1,3}?)\1{3,}", r"\1\1", text)
    text = re.sub(r"([\u093e-\u094c\u0901\u0902])\1+", r"\1", text)
    return text if re.search(r"[ऀ-ॿA-Za-z]", text) else ""


def _jpeg_b64(im, max_side):
    # mark_bubbles returns an owned RGB copy. Resize that copy in place.
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=80, optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def _parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


# ---------- providers ----------
def _check(r, name):
    if r.status_code == 429:
        raise RateLimited(f"{name}: limit khatam (429)")
    if r.status_code >= 400:
        raise RuntimeError(f"{name}: HTTP {r.status_code} {r.text[:300]}")


GEMINI_BUDGET = 70
_gemini_good_fast = [""]  # Fast mode mein pichhli baar chala model (normal wale se alag yaad)
# free key ki per-minute limit: requests ek saath nahi, barabar faasle pe (429 aur chhoote pages se bachav)
_pace_lock = threading.Lock()
_pace_next = {}


def _pace(name, rpm):
    with _pace_lock:
        now = time.time()
        at = max(now, _pace_next.get(name, 0))
        _pace_next[name] = at + 60.0 / max(1, rpm)
    if at > now:
        time.sleep(at - now)
_gemini_dead = set()
_gemini_busy = {}  # model -> kab tak peeche rakhna (503 / timeout)
# har key + model ka apna hisaab (har Google project ki limit alag): (key, model) -> kab tak
_km_day = {}   # aaj ki limit khatam: reset tak is key par ye model mat poochho
_km_rest = {}  # minute ki limit / bheed: thodi der peeche
_rr = [0]      # baari-baari: har request agli key se shuru
_gemini_good = None


_gkey_rest = {}  # key -> time.time() tak limit


def gemini_keys(cfg):
    """Ek ya kai keys (comma se alag): ek ki limit khatam ho to agli."""
    return [k for k in re.split(r"[,\s]+", str(cfg["gemini"].get("api_key") or "")) if k]


_gkey_state = {}  # key -> "minute" | "day" | "bad" (abhi kyun ruki hai)


def key_id(key):
    import hashlib
    return hashlib.md5(key.encode()).hexdigest()[:8]


def key_status(cfg=None):
    """Har Gemini key: kaunsi taiyaar, kaunsi limit par, aaj kitni baar chali (setup page / popup ke liye)."""
    cfg = cfg or load_config()
    u = usage_today()
    out = []
    for n, k in enumerate(gemini_keys(cfg), 1):
        wait = int(_gkey_rest.get(k, 0) - time.time())
        st = _gkey_state.get(k, "ok") if wait > 0 else "ok"
        out.append({"n": n, "mask": k[:4] + "..." + k[-4:], "state": st, "wait": max(0, wait),
                    "used": u.get("gk_" + key_id(k), 0)})
    return out


def call_gemini(cfg, prompt, img_b64):
    keys = gemini_keys(cfg)
    now = time.time()
    models = cfg["gemini"]["model"] if isinstance(cfg["gemini"]["model"], list) else [cfg["gemini"]["model"]]
    gone = lambda m: _gemini_busy.get(m, 0) > now or m in _gemini_dead or         all(_km_day.get((k, m), 0) > now for k in keys)  # bheed mein, ya har key par aaj khatam
    if models and keys and all(gone(m) for m in models) and any(_gemini_busy.get(m, 0) > now for m in models):
        # Google ki bheed har key par ek saath: 70 s keys ghumane ki jagah turant agla (local / Groq)
        _gem_busy_at[0] = now
        raise RuntimeError("gemini: sab models par Google ki bheed, thodi der baad")
    order = [k for k in keys if _gkey_rest.get(k, 0) <= now]
    if order:  # baari-baari: load saari keys par bante, ek hi key par minute ki limit na lage
        _rr[0] = (_rr[0] + 1) % len(order)
        order = order[_rr[0]:] + order[:_rr[0]]
    else:  # sab ruki: jo sabse pehle khulegi (galat key nahi)
        order = sorted((k for k in keys if _gkey_state.get(k) != "bad"), key=lambda k: _gkey_rest.get(k, 0))[:1]
    deadline = time.time() + GEMINI_BUDGET  # saari keys milakar
    other = None
    for i, key in enumerate(order):
        try:
            if deadline - time.time() < 8:
                other = other or RuntimeError(f"gemini: {GEMINI_BUDGET}s mein jawab nahi")
                break
            text = _gemini_one(cfg, key, len(keys), prompt, img_b64, deadline)
            _gkey_state.pop(key, None)
            usage_bump("gk_" + key_id(key))
            return text
        except RateLimited as e:
            if e.daily:
                _gkey_rest[key], _gkey_state[key] = time.time() + reset_in(), "day"
                why = "aaj ki limit khatam"
            else:
                _gkey_rest[key], _gkey_state[key] = time.time() + 60, "minute"
                why = "minute ki limit"
            print(f"[gemini] key {keys.index(key) + 1}: {why}" + (", agli key" if i + 1 < len(order) else ""))
        except BadKey as e:
            _gkey_rest[key], _gkey_state[key] = time.time() + 3600, "bad"
            print(f"[gemini] key {keys.index(key) + 1}: {e}")
        except RuntimeError as e:  # is key par models busy / atke: agli key try karo (har project alag)
            other = e
            print(f"[gemini] key {keys.index(key) + 1}: {e}" + (", agli key" if i + 1 < len(order) else ""))
    if other is not None:
        _gem_busy_at[0] = time.time()
        raise other
    raise RateLimited("gemini: sab keys ki limit khatam")


def test_key(key):
    """Key sahi hai? (models list: koi translation request kharch nahi hoti)"""
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": key}, params={"pageSize": 1}, timeout=15)
    except Exception as e:
        return "error", str(e)[:120]
    if r.status_code == 200:
        if _gkey_state.get(key) == "bad":
            _gkey_rest.pop(key, None)
            _gkey_state.pop(key, None)
        return "valid", ""
    if r.status_code == 429:
        return "valid", "limit"
    return "invalid", f"HTTP {r.status_code}"


def _gemini_one(cfg, key, nkeys, prompt, img_b64, deadline=None):
    c = cfg["gemini"]
    parts = [{"text": prompt}]
    for b in (img_b64 if isinstance(img_b64, list) else [img_b64] if img_b64 else []):
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b}})
    models = c["model"] if isinstance(c["model"], list) else [c["model"]]
    # jo model pichhli baar chala use pehle, jo mila hi nahi (404) use chhod do
    models = [m for m in models if m not in _gemini_dead] or models
    if cfg.get("_fast"):
        # tez wale (lite) pehle; inme jo pichhli baar chala wo sabse pehle
        models = sorted(models, key=lambda m: (0 if "lite" in m else 1, m != _gemini_good_fast[0]))
    elif _gemini_good in models:
        models = [_gemini_good] + [m for m in models if m != _gemini_good]
    now = time.time()
    # is key par aaj khatam models chhodo; sab khatam = key ki aaj ki limit khatam
    models = [m for m in models if _km_day.get((key, m), 0) <= now]
    if not models:
        e = RateLimited("gemini: is key ke sab models ki aaj ki limit khatam")
        e.daily = True
        raise e
    # abhi bheed (503) / minute limit wale peeche: pehle wo jo chal rahe hain
    models = sorted(models, key=lambda m: max(_km_rest.get((key, m), 0), _gemini_busy.get(m, 0)) > now)
    last = None
    tried = []
    # Gemini dheema ho to poora page na atke: kul 40s, phir Groq (extension 90s mein haar maanta hai)
    deadline = deadline or time.time() + GEMINI_BUDGET
    for model in models:
        for _ in range(2):
            left = deadline - time.time()
            if left < 5:
                raise RuntimeError(f"gemini: {GEMINI_BUDGET}s mein jawab nahi ({last or 'timeout'})")
            _pace("gemini", cfg.get("gemini_rpm", 14) * nkeys)
            try:
                r = _post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": parts}],
                          "generationConfig": {"temperature": 0.5, "responseMimeType": "application/json"}},
                    timeout=(10, min(left, 40)),  # ek atka model poora budget na khaye: agle ko mauka
                )
            except requests.Timeout:
                r = None  # ye model atka: seedha agla model (poori request fail nahi)
                last = f"{model}: timeout"
                _km_rest[(key, model)] = time.time() + 120
                break
            if r.status_code in (500, 503):  # bheed: dobara mat poochho, 2 min peeche, seedha agla model
                last = f"{model}: HTTP {r.status_code}"
                _km_rest[(key, model)] = time.time() + 120
                r = None
            break
        else:
            continue
        if r is None:
            tried.append(last)
            continue
        if r.status_code == 404:
            last = f"{model}: model nahi mila"
            _gemini_dead.add(model)
            continue
        if r.status_code == 429:
            q = re.findall(r'"quotaId":\s*"([^"]+)"', r.text)
            if not q:  # "Resource has been exhausted" bina quota: Google ki bheed, key ki limit nahi
                last = f"{model}: HTTP 429 bheed"
                _gemini_busy[model] = time.time() + 60  # har key par yahi model bhara: 1 min sab keys ke liye peeche
                tried.append(last)
                continue
            last = f"{model}: limit"
            tried.append(last)
            if re.search(r"per ?day|PerDay|daily", r.text, re.I):
                _km_day[(key, model)] = time.time() + reset_in()
            else:
                _km_rest[(key, model)] = time.time() + 60
            continue  # har model ki limit alag hoti hai
        if r.status_code in (400, 401, 403) and re.search(r"API_KEY_INVALID|API key not valid|PERMISSION_DENIED|API_KEY", r.text):
            raise BadKey(f"gemini: key galat ya band ({r.status_code})")
        _check(r, "gemini " + model)
        data = r.json()
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            if cfg.get("_fast"):
                _gemini_good_fast[0] = model
            else:
                globals()["_gemini_good"] = model
            return text
        except (KeyError, IndexError):
            last = f"{model}: khaali jawab {str(data)[:200]}"
    print(f"[gemini] models: {' | '.join(tried)}")
    # key tabhi "limit khatam" jab har model ne limit boli; kuch busy (503) / atke the to key theek hai
    if tried and all(t and t.endswith("limit") for t in tried):
        e = RateLimited("gemini: sab models ki limit khatam")
        # key ki din ki limit tabhi jab uske har model ki aaj khatam
        e.daily = all(_km_day.get((key, m), 0) > time.time() for m in models)
        raise e
    raise RuntimeError(f"gemini: {last}")


def call_groq(cfg, prompt, img_b64, prompt_txt=None):
    """Models ki list try karo. vision_models ko image milti hai, baaki ko sirf text wala prompt."""
    c = cfg["groq"]
    models = c["model"] if isinstance(c["model"], list) else [c["model"]]
    vision = set(c.get("vision_models", []))
    if c.get("vision") and not isinstance(c["model"], list):
        vision.add(c["model"])
    imgs = img_b64 if isinstance(img_b64, list) else [img_b64] if img_b64 else []
    last, limited = None, False
    for model in models:
        if imgs and model in vision:
            content = [{"type": "text", "text": prompt}] + [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in imgs]
        else:
            content = prompt_txt or prompt
        _pace("groq", cfg.get("groq_rpm", 25))
        r = _post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": "Bearer " + c["api_key"]},
            json={"model": model, "temperature": 0.5,
                  "response_format": {"type": "json_object"},
                  "messages": [{"role": "user", "content": content}]},
            timeout=(10, 40),
        )
        if r.status_code == 429:
            last, limited = f"{model}: limit", True
            continue
        if r.status_code in (400, 404, 500, 503):
            last = f"{model}: HTTP {r.status_code} {r.text[:150]}"
            continue
        _check(r, "groq " + model)
        out = r.json()["choices"][0]["message"]["content"]
        print(f"[groq] model={model} image={'haan' if content is not prompt and not isinstance(content, str) else 'nahi'}")
        return out
    if limited:
        raise RateLimited("groq: sab models ki limit khatam")
    raise RuntimeError(f"groq: {last}")


def call_local(cfg, groups):
    """PC par IndicTrans2 (English -> Hindi): koi limit / internet nahi. Sirf English page."""
    import indictrans
    if not indictrans.available():
        raise RuntimeError("local: IndicTrans2 model nahi mila")
    texts = [" ".join(str(g.get("text") or "").split()) for g in groups]
    # English nahi (Japanese / Korean / SFX) wale bubble "" (original rehte); baaki page ka kaam chalta rahe
    hi = indictrans.translate([t if indictrans.is_english(t) else "" for t in texts])
    return json.dumps({"lines": [{"id": i, "hi": h} for i, h in enumerate(hi, 1)]}, ensure_ascii=False)


def local_status(cfg=None):
    import indictrans
    return indictrans.status()


PROVIDERS = {"gemini": call_gemini, "local": call_local, "groq": call_groq}
_cooldown = {}   # provider -> time.time() tak band
_strikes = {}    # lagatar 429 ki ginti


def resting(name, cfg):
    """Provider kitne second aur band hai (0 = chalu). Gemini: koi bhi key taiyaar ho to chalu,
    chahe pehle (kam keys ke waqt) poora Gemini band kiya gaya ho."""
    now = time.time()
    w = _cooldown.get(name, 0) - now
    if name == "gemini":
        keys = gemini_keys(cfg)
        if any(_gkey_rest.get(k, 0) <= now for k in keys):
            return 0  # koi key taiyaar
        good = [k for k in keys if _gkey_state.get(k) != "bad"]
        if good:  # sab ruki: jo sabse pehle khulegi
            w = min(_gkey_rest.get(k, 0) for k in good) - now
    return max(0, w)


def keys_changed():
    """Setup page par keys badli: purana "Gemini band" hatao, nayi keys ko turant mauka do."""
    _cooldown.pop("gemini", None)
    _strikes["gemini"] = 0


def limit_wait():
    """Saare AI providers limit par hon to kitne second baad khulenge; koi chalu ho to 0."""
    cfg = load_config()
    if PREFS.get("local"):
        return 0  # local AI ki koi limit nahi
    waits = []
    for p in cfg["providers"]:
        if p in PROVIDERS and cfg.get(p, {}).get("api_key") and PREFS.get(p, True):
            w = resting(p, cfg)
            if w <= 0:
                return 0
            waits.append(w)
    return int(min(waits)) + 1 if waits else 0


def provider_status():
    cfg = load_config()
    out = {}
    for p in cfg["providers"] + (["local"] if "local" not in cfg["providers"] else []):
        if p == "local":
            out[p] = local_status(cfg) if PREFS.get("local") else "off"
        elif p == "groq" and not PREFS.get("groq", True):
            out[p] = "off"
        elif p == "nllb":
            import nllb
            out[p] = "ready" if nllb.AVAILABLE else "not installed"
        elif not cfg.get(p, {}).get("api_key"):
            out[p] = "no key"
        elif resting(p, cfg) > 0:
            out[p] = f"limit reached, retry in {int(resting(p, cfg))}s"
        else:
            out[p] = "ready"
    return out


def translate_pages(pages, lang, page_url="", fast=False, _retry=False, _waited=False,
                    _retry_context=None):
    """pages = [(img, groups), ...]. Return ([hindi_list per page], provider) ya None."""
    cfg = load_config()
    key = series_key(page_url)
    chapter = chapter_key(page_url)
    memory = get_memory(key, chapter, previous_chapter(page_url)) if key != "unknown" else {"characters": {}, "recent": []}
    if _retry:
        memory["retry_context"] = _retry_context or {}
    all_groups = [g for _, gs in pages for g in gs]
    total = len(all_groups)

    order = [p for p in cfg["providers"] if p != "local"]
    if not PREFS.get("gemini", True):
        order = [p for p in order if p != "gemini"]
    if not PREFS.get("groq", True):
        order = [p for p in order if p != "groq"]
    if PREFS.get("local"):  # Gemini ke baad (ya Gemini band ho to sabse pehle), Groq se pehle
        i = order.index("gemini") + 1 if "gemini" in order else 0
        order.insert(i, "local")
    if fast:  # Fast mode: Gemini ke Flash-Lite models pehle (~2 guna tez), bade Flash baad mein
        cfg = dict(cfg, _fast=True)
    marked = None
    for name in order:
        if name not in PROVIDERS:
            continue
        pc = cfg.get(name, {})
        if (name != "local" and not pc.get("api_key")) or resting(name, cfg) > 0:
            continue
        with_image = name == "gemini" or bool(pc.get("vision") or pc.get("vision_models"))
        if name != "local":
            page_list = [(im.size, gs) for im, gs in pages]
            prompt = build_prompt(page_list, lang, memory, with_image)
            prompt_txt = build_prompt(page_list, lang, memory, False) if name == "groq" and with_image else None
        imgs = None
        if with_image and name != "local":
            if marked is None:
                marked, start = [], 1
                for im, gs in pages:
                    marked.append(_jpeg_b64(mark_bubbles(im, gs, start), cfg["image_max_side"]))
                    start += len(gs)
            imgs = marked
        try:
            t = time.time()
            raw = (call_local(cfg, all_groups) if name == "local"
                   else PROVIDERS[name](cfg, prompt, imgs, prompt_txt) if name == "groq"
                   else PROVIDERS[name](cfg, prompt, imgs))
            data = _parse_json(raw)
            by_id = {int(l["id"]): l for l in data.get("lines", []) if "id" in l}
            if name == "groq" and imgs and not any(str(l.get("hi") or "").strip() for l in by_id.values()):
                # Groq ke image model ne khaali diya: sirf text wala prompt (gpt-oss) try karo
                print("[groq] image model khaali, text model try")
                data = _parse_json(PROVIDERS[name](cfg, prompt_txt, None, prompt_txt))
                by_id = {int(l["id"]): l for l in data.get("lines", []) if "id" in l}
            raw_lines = [str(by_id.get(i, {}).get("hi") or "") for i in range(1, total + 1)]
            hindi = [clean_hi(line) if "\ufffd" not in line else "" for line in raw_lines]
            if not _retry and key != "unknown" and any(hindi):
                update_memory(key, data.get("characters"), [])
                if data.get("characters"):
                    with _mem_lock:
                        for field in ("characters", "names", "alias"):
                            memory[field] = dict(_memory[key].get(field, {}))
                by_id = _resolve_participants(by_id, memory)
            for i, (group, h) in enumerate(zip(all_groups, hindi)):
                info = by_id.get(i + 1, {})
                if not info.get("sfx"):
                    terms = _line_terms(group, h, info, memory.get("terms", {}))
                    hindi[i] = fix_names(h, key, info.get("style"), terms.values())
            # SFX ka nishaan: render isse bada comic style mein likhta hai
            hindi = [SFX_MARK + h if h and by_id.get(i, {}).get("sfx") is True else h
                     for i, h in zip(range(1, total + 1), hindi)]
            # style (chillana, sochna, narration...) ka nishaan: render usi hisaab se font chunta hai
            hindi = [style_mark(by_id.get(i, {}).get("style")) + h if h else h
                     for i, h in zip(range(1, total + 1), hindi)]
            if not any(hindi) and not by_id:
                raise RuntimeError("koi translation nahi aayi")
            # AI ne bubbles pehchane par sab "" diye (watermark / bina text ka page): page waisa hi rahe, fail nahi
            _strikes[name] = 0
            usage_bump(name)
            genders = "".join(str(by_id.get(i, {}).get("gender", "u"))[:1] for i in range(1, total + 1))
            print(f"[{name}] {len(pages)} page(s), {total} bubbles, gender={genders}, {time.time() - t:.1f}s")
            if not _retry and name != "local":  # local: dobara poochhna = do guna der
                omitted = {i for i, g in enumerate(all_groups)
                           if i + 1 not in by_id and g.get("kind") == "bubble" and imgs}
                omitted.update(i for i, line in enumerate(raw_lines) if "\ufffd" in line)
                hindi = _reask_missing(pages, all_groups, hindi, lang, page_url, fast, omitted,
                                       by_id, memory["characters"], memory.get("addresses"), memory["recent"],
                                       vision=bool(imgs))
            hindi = ["" if _corrupt_output(g, h) else h for g, h in zip(all_groups, hindi)]
            if lang == "en" and not _retry:
                for i, g in enumerate(all_groups):
                    if by_id.get(i + 1, {}).get("sfx"):
                        continue
                    prior = all_groups[i-1] if i else {}
                    previous = ""
                    if prior.get("kind") == "bubble" and not by_id.get(i, {}).get("sfx"):
                        previous = prior.get("text") or ""
                    elif not i and memory.get("recent"):
                        previous = memory["recent"][-1][0]
                    hindi[i] = _spoken_english(g, hindi[i], memory.get("names", {}), previous)
            if not _retry and key != "unknown" and any(hindi):
                learned = {}
                for i, (group, line) in enumerate(zip(all_groups, hindi), 1):
                    for term, hi in _line_terms(group, line, by_id.get(i, {}), memory["terms"]).items():
                        learned.setdefault(term, hi)
                update_memory(key, None, _dialogue_history(all_groups, hindi, by_id),
                              chapter=chapter, summary=data.get("summary"),
                              addresses=_addresses(by_id, hindi, memory.get("addresses")), terms=learned,
                              previous=previous_chapter(page_url),
                              voices=_voice_samples(all_groups, hindi, by_id))
            out, k = [], 0
            for _, gs in pages:
                out.append(hindi[k:k + len(gs)])
                k += len(gs)
            return out, name
        except RateLimited as e:
            _strikes[name] = _strikes.get(name, 0) + 1
            wait = 60 if _strikes[name] < 3 else 3600  # baar baar 429 = roz ki limit khatam
            if name == "gemini":
                # har key ka apna hisaab: jo key sabse pehle khulegi, tab tak (kam se kam 60 s)
                opens = [_gkey_rest.get(k, 0) - time.time() for k in gemini_keys(cfg) if _gkey_state.get(k) != "bad"]
                if opens:
                    wait = max(60, min(opens))
            _cooldown[name] = time.time() + wait
            print(f"[{name}] {e}, {wait}s ke liye skip")
        except Exception as e:
            print(f"[{name}] fail: {e}")
    # sab ki per-minute limit lagi hai: page chhodne ki jagah limit khulne tak ruko, phir ek baar aur
    if not _retry and not _waited:
        waits = [resting(p, cfg) for p in order
                 if p in PROVIDERS and cfg.get(p, {}).get("api_key") and resting(p, cfg) > 0]
        if waits and min(waits) <= 70:
            w = min(waits) + 1
            print(f"[limit] sab providers ruke hain, {w:.0f}s baad dobara")
            time.sleep(w)
            return translate_pages(pages, lang, page_url, fast, _waited=True)
    return None


def _resolve_participants(by_id, memory):
    """Link only unambiguous saved spellings, never guessed transliterations."""
    names = memory.get("names", {})
    if not names:
        return by_id
    owners = {}
    for name in (*memory.get("characters", {}), *names):
        key = _norm_name(name)
        for spelling in (name, names.get(name)):
            if spelling:
                owners.setdefault(_norm_name(spelling), {})[key] = name
    for alias, canonical in memory.get("alias", {}).items():
        matches = owners.get(_norm_name(canonical), {})
        owners.setdefault(_norm_name(alias), {}).update(matches)
    # Normalize older chapter records in this prompt snapshot only.
    forms = {}
    for pair, form in memory.get("addresses", {}).items():
        parts = pair.split(" -> ")
        if len(parts) != 2:
            continue
        keys = [owners.get(_norm_name(p), {}) for p in parts]
        normalized = " -> ".join(next(iter(k)) if len(k) == 1 else p
                                 for k, p in zip(keys, parts))
        forms.setdefault(normalized, set()).add(form)
    memory["addresses"] = {k: next(iter(v)) for k, v in forms.items() if len(v) == 1}
    result = {}
    for idx, info in by_id.items():
        turn = dict(info)
        for role in ("speaker", "listener"):
            if info.get(role):
                matches = owners.get(_norm_name(info[role]), {})
                if len(matches) == 1:
                    turn[role] = next(iter(matches.values()))
        result[idx] = turn
    return result


def _turn(info):
    """Keep only named participants and recognized delivery styles."""
    turn = {}
    style = info.get("style")
    for role in ("speaker", "listener"):
        name = " ".join(str(info.get(role) or "").split())
        if len(name) <= 40 and _valid_person(_norm_name(name)):
            turn[role] = name
    if (style in ("thought", "narration") or not turn.get("speaker") or
            _norm_name(turn.get("speaker")) == _norm_name(turn.get("listener"))):
        turn.pop("listener", None)
    if style in STYLES and style != "normal":
        turn["style"] = style
    return turn


def _dialogue_history(groups, hindi, by_id):
    """Keep final spoken lines after retries, with speaker and delivery when known."""
    pairs = []
    for i, (group, line) in enumerate(zip(groups, hindi), 1):
        info = by_id.get(i, {})
        source = str(group.get("text") or "").strip()
        spoken = strip_marks(line).strip()
        if not source or not spoken or info.get("sfx") or SFX_MARK in line or _bad_script(line) or _still_english(line):
            continue
        turn = _turn(info)
        speaker = turn.get("speaker", "")
        if "listener" in turn:
            speaker += " -> " + turn["listener"]
        style = turn.get("style")
        tags = [speaker] if speaker else []
        if style in STYLES and style != "normal":
            tags.append(style)
        prefix = "[" + ", ".join(tags) + "] " if tags else ""
        pairs.append([prefix + source[:200], spoken[:200]])
    return pairs[-8:]


_ADDRESS = re.compile(
    r"(?<![ऀ-ॣ०-ॿ])(?:(?P<respect>आप(?:को|से|का|की|के|ने|में)?)|"
    r"(?P<peer>तुम(?:से|को|ने|में|्हें|्हारा|्हारी|्हारे)?)|"
    r"(?P<close>तू|तुझ(?:से|को|में|े)|तेरा|तेरी|तेरे))(?![ऀ-ॣ०-ॿ])"
)


def _valid_person(name):
    return (name not in ("unknown", "none", "unnamed", "name or empty")
            and 0 < len(name) <= 40 and name[0].isalpha()
            and all(c.isalpha() or c == " " or unicodedata.category(c).startswith("M")
                    for c in name))


def _voice_samples(groups, hindi, by_id):
    """Keep one short neutral line per identified pair, after corrections."""
    samples = {}
    for i, (group, line) in enumerate(zip(groups, hindi), 1):
        info = by_id.get(i, {})
        if (not line or info.get("style", "normal") != "normal" or info.get("sfx")
                or group.get("kind") in ("free", "sfx") or SFX_MARK in line):
            continue
        spoken = strip_marks(line).strip()
        if (not 12 <= len(spoken) <= 80 or re.search(r'[!…“”"]|\.{2}|[\r\n]', spoken)
                or _bad_script(line) or _still_english(line)):
            continue
        for pair, form in _addresses({1: info}, [line]).items():
            samples[pair] = [form, spoken]
    return samples


def _valid_voice(sample, form):
    return (form in ("आप", "तुम", "तू") and isinstance(sample, list) and len(sample) == 2
            and sample[0] == form and isinstance(sample[1], str) and 12 <= len(sample[1]) <= 80)


def _voice_examples(memory):
    recent = {line for _, line in memory["recent"]}
    examples = {}
    for pair, sample in reversed(memory.get("voices", {}).items()):
        if not _valid_voice(sample, memory.get("addresses", {}).get(pair)):
            continue
        line = sample[1]
        if line not in recent:
            examples[pair] = line
            recent.add(line)
            if len(examples) == 3:
                break
    return examples


def _addresses(by_id, hindi, established=None):
    forms = {}
    neutral_turns = {}
    for i, text in enumerate(hindi, 1):
        info = by_id.get(i, {})
        if (not text or info.get("sfx") or SFX_MARK in text
                or str(info.get("style")).strip().lower() in ("thought", "narration")):
            continue
        pair = [_norm_name(info.get(field)) for field in ("speaker", "listener")]
        if pair[0] == pair[1] or not all(map(_valid_person, pair)):
            continue
        key = " -> ".join(pair)
        seen = set()
        for match in _ADDRESS.finditer(strip_marks(text)):
            form = {"respect": "आप", "peer": "तुम", "close": "तू"}[match.lastgroup]
            seen.add(form)
        if seen:
            forms.setdefault(key, set()).update(seen)
            if info.get("style", "normal") in ("normal", "whisper"):
                neutral_turns[key] = neutral_turns.get(key, 0) + 1
    # Conflicting evidence must not overwrite the previous relationship.
    return {pair: next(iter(values)) for pair, values in forms.items()
            if len(values) == 1 and (not established or pair not in established
                                     or established[pair] in values or neutral_turns.get(pair, 0) >= 2)}


def _has_words(text):
    return len(re.findall(r"[^\W\d_]", str(text or ""))) >= 2


def _corrupt_output(group, h):
    """Reject broken encoding and long generation loops, preserving short chants."""
    text = strip_marks(h)
    if "\ufffd" in text:
        return True
    if SFX_MARK in (h or "") or not _has_words(group.get("text")):
        return False
    if group.get("kind") == "bubble" and re.fullmatch(
            r"\s*\[?(?:OCR (?:failed|garbled)|unreadable text|no readable text|translation unavailable)\]?\s*",
            text, re.I) and text.strip().casefold() != group["text"].strip().casefold():
        return True
    words = text.split()
    if len(words) < 12 or len(words) <= 2 * len(group["text"].split()):
        return False
    for size in range(1, min(8, len(words) // 4) + 1):
        if words[-4 * size:] == words[-size:] * 4:
            return True
    return False


_KEEP_NEGATIVE = "Keep the negative command. Use मत with the appropriate verb."
_NEGATIVE_COMMANDS = {
    "go": {"जा", "जाओ", "जाइए", "चले जाओ"},
    "stop": {"रुक", "रुको", "रुकिए"},
    "come": {"आ", "आओ", "आइए"},
    "move": {"हिल", "हिलो", "हिलिए"},
    "leave": {"जा", "जाओ", "चले जाओ"},
}


def _review_reason(group, line, info, known, addresses=None):
    """Only flag narrow, testable contradictions. Never infer gender from a name."""
    if not line or info.get("sfx") or SFX_MARK in line or group.get("kind") == "sfx":
        return ""
    text = strip_marks(line).strip(" ।.!?…")
    source = str(group.get("text") or "").lower().replace("’", "'").strip(" .!?…")
    command = re.fullmatch(r"(?:please,?\s+)?(?:don't|do not)\s+(\w+)", source)
    if command and text in _NEGATIVE_COMMANDS.get(command[1], ()):
        return _KEEP_NEGATIVE
    if info.get("style") == "narration":
        return ""
    if group.get("kind") != "free" and (
            (source == "i've got your back" and text in ("मेरे पास तुम्हारी पीठ है", "मेरे पास आपकी पीठ है"))
            or (source == "i couldn't care less" and text in ("मैं कम परवाह नहीं कर सकता", "मैं कम परवाह नहीं कर सकती"))):
        return "Check the idiom against the scene. Preserve the intent in everyday Hindi instead of translating each word."
    # Only check direct, neutral questions. Quoted speech, crowds and changes
    # of tone are poor evidence that a speaker addressed the wrong person.
    if (addresses and info.get("style", "normal") in ("normal", "whisper")
            and re.fullmatch(r"(?:are|can|could|will|would|do|did|have) you\b[^\"“”!?]{0,80}", source)
            and not re.search(r"\byou (?:all|both|guys|two|people)\b", source)
            and not re.search(r'[“”"‘’]', text)):
        observed = _addresses({1: info}, [line])
        for pair, form in observed.items():
            target = addresses.get(pair)
            if target in ("आप", "तुम", "तू") and target != form:
                return f"Keep the established {target} form and matching verb for this listener. Preserve emotion."
    gender = known.get(_norm_name(info.get("speaker"))) or info.get("gender")
    if gender in ("f", "m"):
        wrong = ("रहा|गया|था|करूँगा|करूंगा|सकता|चाहता|जानता|आऊँगा|जाऊँगा|लौटूँगा"
                 if gender == "f" else
                 "रही|गई|थी|करूँगी|करूंगी|सकती|चाहती|जानती|आऊँगी|जाऊँगी|लौटूँगी")
        if re.fullmatch(rf"मैं (?:[\u0900-\u097f]+ ){{0,6}}(?:{wrong})(?: हूँ| हूं)?", text):
            who = "female" if gender == "f" else "male"
            return f"Use first-person verb agreement for the {who} speaker. Preserve meaning."
    apology = source in ("sorry", "i'm sorry", "i am sorry") and text in (
        "मैं क्षमा प्रार्थी हूँ", "मैं माफ़ी प्रार्थी हूँ", "मैं क्षमाप्रार्थी हूँ")
    offer = source == "i can help you" and text == "मैं आपकी सहायता करने में सक्षम हूँ"
    if info.get("style") != "elegant" and (apology or offer):
        return "Use everyday spoken Hindi or Hinglish, preserving respect and intent."
    return ""


def _retry_turn(i, start, end, groups, hindi, by_id, excluded):
    """Find nearby accepted lines on the same page, without adding translation targets."""
    info = by_id.get(i + 1, {})
    if info.get("sfx") or groups[i].get("kind") == "sfx":
        return {}
    context = _turn(info)
    for direction, step in (("before", -1), ("after", 1)):
        for distance in (1, 2):
            j = i + step * distance
            if not start <= j < end:
                break
            other = by_id.get(j + 1, {})
            line = hindi[j]
            if other.get("style") == "narration":
                break
            if (j in excluded or not line or other.get("sfx") or SFX_MARK in line
                    or groups[j].get("kind") == "sfx" or _bad_script(line) or _still_english(line)):
                continue
            spoken = strip_marks(line).strip()
            if any(c.isalpha() for c in spoken):
                context[direction] = dict(_turn(other), hi=spoken[:140])
                source = (groups[j].get("text") or "").strip()
                if _short_reply(groups[i]) and source and not _ocr_junk(source):
                    context[direction]["source"] = source[:140]
                break
    return context


def _visible_letters(image, group):
    """Require a row of separate glyph-like components on a plain bubble."""
    if image is None or group.get("kind") != "bubble" or not group.get("box"):
        return False
    import cv2
    import numpy as np
    x, y, r, b = map(int, group["box"])
    if not (0 <= x < r <= image.width and 0 <= y < b <= image.height
            and 24 <= r-x <= 1200 and 12 <= b-y <= 800):
        return False
    gray = np.asarray(image.crop((x,y,r,b)).convert("L"))
    if (gray > 195).mean() >= .55:
        ink = gray < 110
    elif (gray < 60).mean() >= .55:
        ink = gray > 150
    else:
        return False
    if not .015 <= ink.mean() <= .36:
        return False
    stats = cv2.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:]
    h, w = gray.shape
    letters = [(t+ch/2, ch) for l,t,cw,ch,n in stats
               if 6 <= ch <= .96*h and .12*ch <= cw <= 1.6*ch and n >= 10
               and .1 <= n/(cw*ch) <= .88 and cw < w/3]
    return 3 <= len(letters) <= 160 and any(
        sum(abs(mid-y) < .35*height and .6*height <= size <= 1.5*height
            for y,size in letters) >= 3 for mid,height in letters)


def _copied_clause(source, line):
    """Allow names and short Hinglish phrases. Check longer verbatim runs."""
    words = re.findall(r"[a-z]+", source.lower())
    if len(words) < 5 or not re.search("[ऀ-ॿ]", line):
        return False
    original = " " + " ".join(words) + " "
    for run in re.findall(r"[A-Za-z]+(?:\s+[A-Za-z]+){4,}", line):
        tokens = run.lower().split()
        if any(" " + " ".join(tokens[j:j+5]) + " " in original for j in range(len(tokens)-4)):
            return True
    return False


def _page_issues(groups, lines, image=None):
    issues, seen = {}, {}
    for i, (g, line) in enumerate(zip(groups, lines)):
        if g.get("kind") != "bubble" or SFX_MARK in line:
            continue
        source = (g.get("text") or "").strip()
        text = strip_marks(line).strip()
        if not source and not text and _visible_letters(image, g):
            issues[i] = "Check unread OCR bubble"
        elif _copied_clause(source, text):
            issues[i] = "Check copied English sentence"
        elif len(text.split()) >= 5 and re.search("[ऀ-ॿ]", text):
            words = set(re.findall("[a-z]+", source.lower()))
            if len(words) < 5:
                continue
            key = " ".join(text.rstrip("।.!?…").split())
            for j, other in seen.get(key, ()):
                if len(words & other) <= .2 * min(len(words), len(other)):
                    issues[i] = issues[j] = "Check duplicate translation"
            seen.setdefault(key, []).append((i, words))
    return issues


def _reask_missing(pages, all_groups, hindi, lang, page_url, fast, omitted=(), by_id=None, characters=None,
                   addresses=None, recent=(), vision=False):
    """Batch questionable dialogue with missing lines in one bounded retry."""
    by_id = by_id or {}
    known = {_norm_name(n): g for n, g in (characters or {}).items() if g in ("m", "f")}
    reasons = {i: reason for i, (g, h) in enumerate(zip(all_groups, hindi))
               if (reason := _review_reason(g, h, by_id.get(i + 1, {}), known, addresses))}
    offset = 0
    for image, gs in pages:
        for j, issue in _page_issues(gs, hindi[offset:offset+len(gs)], image if vision else None).items():
            if not by_id.get(offset+j+1, {}).get("sfx"):
                reasons.setdefault(offset+j, issue + ". Read only this box and translate its meaning.")
        offset += len(gs)
    miss = [i for i, (g, h) in enumerate(zip(all_groups, hindi))
            if i in reasons or i in omitted or _bad_script(h) or _corrupt_output(g, h) or
            (_has_words(g.get("text")) and
             (not any(c.isalnum() for c in strip_marks(h)) or _still_english(h)))]
    if not miss:
        return hindi
    # Never fall back to the opposite command if the provider fails.
    hindi = ["" if reasons.get(i) == _KEEP_NEGATIVE or _corrupt_output(g, h) else h
             for i, (g, h) in enumerate(zip(all_groups, hindi))]
    sub, idx, k = [], [], 0
    contexts, excluded = {}, set(miss)
    for im, gs in pages:
        mine = [i for i in miss if k <= i < k + len(gs)]
        if mine:
            sub.append((im, [dict(all_groups[i], _review=reasons[i]) if i in reasons
                             else all_groups[i] for i in mine]))
            for i in mine:
                idx.append(i)
                turn = _retry_turn(i, k, k + len(gs), all_groups, hindi, by_id, excluded)
                if i == 0 and lang == "en" and not by_id.get(1, {}).get("sfx"):
                    turn.update(_reply_context(gs, 0, recent, 1))
                if turn:
                    contexts[len(idx)] = turn
        k += len(gs)
    print(f"[reask] {len(idx)} bubble(s), {len(reasons)} quality checks")
    try:
        res = translate_pages(sub, lang, page_url, fast, _retry=True, _retry_context=contexts)
    except Exception as e:
        print("[reask] fail:", e)
        return hindi
    if not res:
        return hindi
    if len(res[0]) != len(sub) or any(len(part) != len(gs) for part, (_, gs) in zip(res[0], sub)):
        return hindi
    flat = [h for part in res[0] for h in part]
    hindi = list(hindi)
    for i, h in zip(idx, flat):
        info = by_id.get(i + 1, {})
        if i in reasons and SFX_MARK in (h or ""):
            continue
        if reasons.get(i) == _KEEP_NEGATIVE and not re.search(
                r"(?<![ऀ-ॣ०-ॿ])(?:मत|न|नहीं)(?![ऀ-ॣ०-ॿ])", strip_marks(h)):
            continue
        if (h and any(c.isalnum() for c in strip_marks(h)) and not _bad_script(h)
                and not _still_english(h) and not _corrupt_output(all_groups[i], h)
                and not _copied_clause(all_groups[i].get("text") or "", h)
                and not _review_reason(all_groups[i], h, info, known, addresses)):
            original_style = style_mark(info.get("style"))
            if original_style and not info.get("sfx") and SFX_MARK not in h:
                h = original_style + strip_marks(h)
            hindi[i] = h
    # dobara bhi galat lipi aayi to Urdu akshar Devanagari mein badlo (font mein Urdu nahi, dabbe dikhte)
    return [_fix_script(h) if _bad_script(h) else h for h in hindi]


_ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
_URDU = {"ا": "ा", "آ": "आ", "ب": "ब", "پ": "प", "ت": "त", "ٹ": "ट", "ث": "स", "ج": "ज", "چ": "च",
         "ح": "ह", "خ": "ख़", "د": "द", "ڈ": "ड", "ذ": "ज़", "ر": "र", "ڑ": "ड़", "ز": "ज़", "ژ": "झ",
         "س": "स", "ش": "श", "ص": "स", "ض": "ज़", "ط": "त", "ظ": "ज़", "ع": "अ", "غ": "ग़", "ف": "फ़",
         "ق": "क़", "ک": "क", "ك": "क", "گ": "ग", "ل": "ल", "م": "म", "ن": "न", "ں": "ं", "و": "ो",
         "ہ": "ह", "ه": "ह", "ھ": "्ह", "ی": "ी", "ي": "ी", "ے": "े", "ء": ""}


def _still_english(h):
    # AI ne translate hi nahi kiya, English waisa hi lauta diya ("THANK YOU", "NO...!!")
    h = strip_marks(h)
    return len(re.findall(r"[A-Za-z]", h)) >= 2 and not re.search(r"[ऀ-ॿ]", h)


_MIXED = re.compile(r"[ऀ-ॿ][A-Za-z]|[A-Za-z][ऀ-ॿ]")  # "ओppa": ek shabd mein aadha Hindi aadha English


def _bad_script(h):
    return bool(h) and bool(_ARABIC.search(h) or _MIXED.search(strip_marks(h)))


def _fix_script(h):
    return _ARABIC.sub("", "".join(_URDU.get(c, c) for c in h))


# ---------- batching: thodi der ruk kar aas-paas ke pages ek hi request mein ----------
import queue as _queue

_jobs = _queue.Queue()
_worker = None
_worker_lock = threading.Lock()
from concurrent.futures import ThreadPoolExecutor as _TPE  # noqa: E402
_pool = _TPE(max_workers=5)


def _batch_wait(cfg):
    wait = max(0.0, float(cfg.get("batch_wait", 0.6)))
    # Local inference has no request quota. Drain ready work without a
    # cloud batching delay when neither remote provider can be selected.
    if PREFS.get("local") and not any(
        p in cfg["providers"] and PREFS.get(p, True) and cfg.get(p, {}).get("api_key")
        for p in ("gemini", "groq")
    ):
        return min(wait, 0.025)
    return wait


def _batch_worker():
    pending = None
    while True:
        first = pending or _jobs.get()
        pending = None
        batch = [first]
        cfg = load_config()
        max_pages = max(1, int(cfg.get("batch_pages", 6)))
        deadline = time.monotonic() + _batch_wait(cfg)
        while len(batch) < max_pages:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                j = _jobs.get(timeout=left)
            except _queue.Empty:
                break
            if (j["lang"] == first["lang"] and j["fast"] == first["fast"]
                    and series_key(j["url"]) == series_key(first["url"])
                    and chapter_key(j["url"]) == chapter_key(first["url"])
                    and sum(len(item["groups"]) for item in batch) + len(j["groups"]) <= 45):
                batch.append(j)
            else:
                pending = j
                break
        _schedule_batch(batch, max_pages)


_queues = {}
_queues_lock = threading.Lock()


def _schedule_batch(batch, max_pages=1):
    # Keep provider calls in arrival order within a chapter. Other chapters
    # can still translate concurrently without waiting on a worker thread.
    from collections import deque
    url = batch[0]["url"]
    key = (series_key(url), chapter_key(url))
    with _queues_lock:
        if key in _queues:
            waiting = _queues[key]
            # Merge only waiting work. The running request is already immutable.
            if waiting and len(waiting[-1]) + len(batch) <= max_pages:
                tail = waiting[-1]
                if (tail[0]["lang"] == batch[0]["lang"] and tail[0]["fast"] == batch[0]["fast"]
                        and sum(len(job["groups"]) for job in tail + batch) <= 45):
                    tail.extend(batch)
                    return
            waiting.append(batch)
            return
        _queues[key] = deque()
    _pool.submit(_ordered_batch, key, batch)


def _ordered_batch(key, batch):
    try:
        _run_batch(batch)
    finally:
        with _queues_lock:
            if _queues[key]:
                _pool.submit(_ordered_batch, key, _queues[key].popleft())
            else:
                del _queues[key]


def _run_batch(batch):
    batch = [j for j in batch if j["done"].set_running_or_notify_cancel()]
    if not batch:
        return
    first = batch[0]
    try:
        res = translate_pages([(j["img"], j["groups"]) for j in batch], first["lang"], first["url"], first["fast"])
    except Exception as e:
        print("[batch] fail:", e)
        res = None
    for n, j in enumerate(batch):
        result = (res[0][n], res[1]) if res and n < len(res[0]) else None
        j["done"].set_result(result)


async def translate_with_llm(img, groups, lang, page_url="", fast=False):
    """Return (hindi_list, provider_name) ya None. Aas-paas ke pages apne aap ek request mein jaate hain."""
    global _worker
    with _worker_lock:
        if _worker is None:
            _worker = threading.Thread(target=_batch_worker, daemon=True)
            _worker.start()
    job = {"img": img, "groups": groups, "lang": lang, "url": page_url, "fast": bool(fast),
           "done": Future()}
    _jobs.put(job)
    # Leave the default executor free for OCR, disk cache and rendering.
    try:
        return await asyncio.wait_for(asyncio.wrap_future(job["done"]), timeout=240)
    except asyncio.TimeoutError:
        return None
