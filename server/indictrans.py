# Local AI: AI4Bharat IndicTrans2 200M (CTranslate2), English -> Hindi, PC par, bina internet, bina limit.
# Model: server/models/indictrans2 (download_assets.py lata hai). CPU int8 par ek page < 1 s.
import json
import os
import re
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models", "indictrans2")
NAME = "IndicTrans2 200M"  # popup mein dikhta hai

_lock = threading.Lock()
_tr = _src = _vocab = None
_err = None


def available():
    return os.path.exists(os.path.join(MODEL_DIR, "model.bin"))


def _load():
    global _tr, _src, _vocab, _err
    if _tr is not None:
        return
    with _lock:
        if _tr is not None:
            return
        try:
            import ctranslate2
            import sentencepiece as spm
            _src = spm.SentencePieceProcessor(model_file=os.path.join(MODEL_DIR, "vocab", "model.SRC"))
            with open(os.path.join(MODEL_DIR, "source_vocabulary.json"), encoding="utf-8") as f:
                _vocab = set(json.load(f))
            # CPU: GPU detector / OCR / LaMa ke liye khaali rahe; 200M int8 CPU par bhi tez
            _tr = ctranslate2.Translator(MODEL_DIR, device="cpu", compute_type="int8",
                                         inter_threads=1, intra_threads=max(2, (os.cpu_count() or 4) // 2))
            _err = None
            print("[local] IndicTrans2 loaded (cpu int8)")
        except Exception as e:
            _err = str(e)
            raise


def status():
    if not available():
        return "model not downloaded"
    if _err:
        return "error: " + _err[:80]
    return "ready"


def _prep(s):
    # model ke training data jaisa: punctuation alag token, warna wo apni taraf se shabd jodta hai
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("…", "...").replace("—", " - ")
    s = re.sub(r"\s+", " ", s).strip()
    if s.isupper() and len(s) > 3:  # manhwa ka ALL CAPS: model normal case par seekha hai
        s = s.capitalize()
    s = re.sub(r"\.{2,}", " ... ", s)
    s = re.sub(r"([,!?;:\"]|(?<!\.)\.(?!\.))", r" \1 ", s)
    s = re.sub(r"\s+", " ", s).strip()
    out = []
    for p in _src.encode(s, out_type=str):
        out.append(p if p in _vocab else ("▁" + p if "▁" + p in _vocab else p))
    return out


def _post(h):
    t = "".join(h).replace("▁", " ").strip()
    t = re.sub(r"\s+([,!?।.:;])", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"(?<=[ऀ-ॿ]) - (?=[ऀ-ॿ])", "-", t)  # "बहुत - बहुत" -> "बहुत-बहुत"
    return t[:-1] if t.endswith("।") and t.count("।") == 1 and len(t) < 40 else t  # chhoti bolchaal line par purna viram nahi


_LATIN = re.compile(r"[A-Za-z]")
_OTHER = re.compile(r"[^\x00-\x7F‘-”…—]")


def is_english(text):
    t = text or ""
    return bool(_LATIN.search(t)) and len(_OTHER.findall(t)) <= len(t) * 0.1


def _good(h):
    """OCR kachra model ne English jaisa hi utaar diya ("Sugvwe", "egfen on/0n")? Aisi line mat dikhao."""
    h = re.sub(r"[€£$#@*^_|<>{}\[\]=+]", "", h)
    h = re.sub(r"\s+", " ", h).strip()
    latin = re.findall(r"[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*", h)
    if "/" in h or len(latin) > 1 or not re.search(r"[ऀ-ॿ]", h):
        return ""
    for w in latin:  # akela atka English shabd: hata do
        h = h.replace(w, "")
    return re.sub(r"\s+", " ", h).strip(" ,")


def translate(lines):
    """English lines -> Hindi. OCR kachra / galat line "" (wo bubble English hi rehta hai, Gemini baad mein)."""
    _load()
    from backup_api import clean  # OCR galtiyan theek, bina matlab wali line ""
    src = [clean(s) if s and _LATIN.search(s) else "" for s in lines]
    # bina space ki lambi Latin patti ("BUTTHEPEOPLEWANTTOMEET...") ya beech mein Japanese/Chinese akshar:
    # model isse Devanagari mein ulta-seedha utaar deta. Aise bubble chhodo (Gemini baad mein karega)
    src = [s if s and not re.search(r"[A-Za-z]{16,}", s) and not re.search(r"[぀-ヿ一-鿿]", s)
           else "" for s in src]
    idx = [i for i, s in enumerate(src) if s]
    out = [""] * len(lines)
    if not idx:
        return out
    toks = [["eng_Latn", "hin_Deva"] + _prep(src[i]) for i in idx]
    res = _tr.translate_batch(toks, beam_size=4, max_decoding_length=160, max_batch_size=16)
    for i, r in zip(idx, res):
        out[i] = masculine(src[i], informal(_good(_post(r.hypotheses[0]))))
    return out


# --- gender: model image nahi dekhta, "I / you" ki kriya kabhi ladki wali bana deta hai ("मदद कर सकती हूँ").
# English mein ladki ka koi ishaara nahi to ladke wali (manhwa mein zyaadatar, aur Gemini ka bhi default).
_FEM_EN = re.compile(r"\b(she|her|hers|herself|girl|girls|woman|women|lady|ladies|miss|ma'?am|sister|sis|"
                     r"mother|mom|mommy|mum|daughter|wife|queen|princess|madam|aunt|grandma|granny|gal|bride|"
                     r"heroine|goddess|witch|saintess|empress)\b", re.I)
_PERSON = re.compile(r"(?<![ऀ-ॿ])(मैं|मैंने|मुझे|मेरा|मेरी|तुम|तुमने|तुम्हें|तू|तूने|तुझे|आप|आपने|हम|हमने)(?![ऀ-ॿ])")
_D = r"[ऀ-ॣ०-ॿ]"  # Devanagari akshar (। ॥ nahi)
_AUX = r"(?=\s+(?:हूँ|हूं|हो|हैं|है|था|थी|थे|थीं)(?!" + _D + r"))"
_MASC = [
    (r"(" + _D + r"+)(ूँगी|ूंगी)(?!" + _D + r")", r"\1ूँगा"),   # करूँगी -> करूँगा
    (r"(" + _D + r"+)(ो|ओ)गी(?!" + _D + r")", r"\1\2गे"),       # पहुँचाओगी -> पहुँचाओगे
    (r"(" + _D + r"+)ती(?=\s+हो(?!" + _D + r"))", r"\1ते"),     # करती हो -> करते हो (tum)
    (r"(" + _D + r"+)ती" + _AUX, r"\1ता"),                     # सकती हूँ -> सकता हूँ
    (r"(?<!" + _D + r")रही(?=\s+हो(?!" + _D + r"))", "रहे"),     # रही हो -> रहे हो (tum)
    (r"(?<!" + _D + r")रही" + _AUX, "रहा"),                    # रही हूँ -> रहा हूँ
    (r"(?<!" + _D + r")(गई|गयी)" + _AUX, "गया"),
    (r"(?<!" + _D + r")थी(?!" + _D + r")", "था"),
    (r"(" + _D + r"+)ी(?=\s+लग\s+रह)", r"\1े"),  # फीकी लग रही -> फीके लग रहा
    (r"(?<!" + _D + r")(सकती|चाहती|करती|जानती|सोचती)(?!" + _D + r")", lambda m: m.group(1)[:-1] + "ा"),
]


# --- "आप" (kitabi, izzat wala) -> "तुम" (manhwa ki bolchaal). Gemini rishte dekh ke khud chunta hai; local
# model har jagah "आप" deta hai, isliye sirf local par. Kriya bhi saath badlo: "आप जानते हैं" -> "तुम जानते हो".
_N = r"(?![ऀ-ॣ०-ॿ])"
_TUM = [
    (r"(?<![ऀ-ॿ])आपको" + _N, "तुम्हें"), (r"(?<![ऀ-ॿ])आपने" + _N, "तुमने"),
    (r"(?<![ऀ-ॿ])आपका" + _N, "तुम्हारा"), (r"(?<![ऀ-ॿ])आपकी" + _N, "तुम्हारी"),
    (r"(?<![ऀ-ॿ])आपके" + _N, "तुम्हारे"), (r"(?<![ऀ-ॿ])आपसे" + _N, "तुमसे"),
    (r"(?<![ऀ-ॿ])आपमें" + _N, "तुममें"), (r"(?<![ऀ-ॿ])आपपर" + _N, "तुमपर"),
    (r"(?<![ऀ-ॿ])आप" + _N, "तुम"),
    (r"(?<![ऀ-ॿ])कीजिए" + _N, "करो"), (r"(?<![ऀ-ॿ])कीजिये" + _N, "करो"),
    (r"(?<![ऀ-ॿ])दीजिए" + _N, "दो"), (r"(?<![ऀ-ॿ])लीजिए" + _N, "लो"),
    (r"(?<![ऀ-ॿ])आइए" + _N, "आओ"), (r"(?<![ऀ-ॿ])जाइए" + _N, "जाओ"), (r"(?<![ऀ-ॿ])बैठिए" + _N, "बैठो"),
]


_IMP = [(r"(?<![ऀ-ॿ])कीजिए" + _N, "करो"), (r"(?<![ऀ-ॿ])कीजिये" + _N, "करो"),
        (r"(?<![ऀ-ॿ])दीजिए" + _N, "दो"), (r"(?<![ऀ-ॿ])लीजिए" + _N, "लो"), (r"(?<![ऀ-ॿ])आइए" + _N, "आओ"),
        (r"(?<![ऀ-ॿ])जाइए" + _N, "जाओ"), (r"(?<![ऀ-ॿ])बैठिए" + _N, "बैठो"),
        (r"(?<![ऀ-ॿ])करें(?=\s*(?:[,।!?.]|$))", "करो")]  # "मदद करें।" (hukm) -> "मदद करो।"


def informal(hi):
    if not hi:
        return hi
    for a, b in _IMP:
        hi = re.sub(a, b, hi)
    if not re.search(r"(?<![ऀ-ॿ])आप", hi):
        return hi
    # "आप ... हैं/थे/करेंगे" usi vaakya mein: तुम ke saath kriya
    def clause(m):
        s = m.group(0)
        s = re.sub(r"(?<![ऀ-ॿ])हैं" + _N, "हो", s)
        s = re.sub(r"(ें)गे" + _N, "ोगे", s)          # करेंगे -> करोगे
        s = re.sub(r"(?<![ऀ-ॿ])सकें" + _N, "सको", s)
        return s
    hi = re.sub(r"(?<![ऀ-ॿ])आप(?![ऀ-ॿ])[^।?!,.]*", clause, hi)
    for a, b in _TUM:
        hi = re.sub(a, b, hi)
    return hi


def masculine(en, hi):
    if not hi or _FEM_EN.search(en or "") or not _PERSON.search(hi):
        return hi
    for a, b in _MASC:
        hi = re.sub(a, b, hi)
    return hi
