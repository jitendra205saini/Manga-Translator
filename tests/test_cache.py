"""Cache regression tests. No OCR models, network or API keys required."""
import asyncio
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("translator", ROOT / "server/translator.py")
tr = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {name: MagicMock() for name in
        "detector mangaocr paddle_ocr llm nllb backup_api ocr_windows render".split()}):
    spec.loader.exec_module(tr)


def png(level, color="white"):
    buf = io.BytesIO()
    Image.new("RGB", (400, 500), color).save(buf, "PNG", compress_level=level)
    return buf.getvalue()


class CropTests(unittest.TestCase):
    def test_korean_steps_across_strip_boundary(self):
        img = Image.new("RGB", (200, 300))
        g = dict(kind="free", text="", box=(25, 105, 145, 195))
        self.assertEqual(tr._owned_groups([g], 0, 150), [])
        owned = tr._owned_groups([g], 150, 150)
        with patch.object(tr.paddle_ocr, "korean_sound_reads", return_value=[("저벅", .8)] * 7) as read:
            tr._korean_effects(img, owned)
        self.assertEqual(read.call_args.args[0].size, (120, 90))
        self.assertEqual(g["_ko_sound"], "ठक")

    def test_korean_sounds_require_agreement_and_skip_dialogue(self):
        img = Image.new("RGB", (200, 300))
        groups = [dict(kind="free", text="", box=(20, 40, 150, 145)) for _ in range(4)]
        groups.extend([dict(kind="bubble", text="저벅"), dict(kind="free", text="STOP",
                       box=(20, 40, 150, 145)), dict(kind="free", text="", box=(20, 0, 150, 75))])
        scans = [[("저벅", .9)] * 5 + [("두근", .8)], [("쿵", .5)] * 7, [("사람", .99)] * 7]
        with patch.object(tr.paddle_ocr, "korean_sound_reads", side_effect=scans) as read:
            tr._korean_effects(img, groups)
        self.assertEqual(read.call_count, 3)
        self.assertFalse(any("_ko_sound" in g for g in groups))

    def test_split_u_in_english_dialogue(self):
        self.assertEqual(tr._fix_english("SELF REGENERATION THROLIGH DIVINE POWER..."),
                         "Self regeneration through divine power...")
        self.assertEqual(tr._fix_english("Throlighout the night"), "Throughout the night")
        self.assertEqual(tr._fix_english("Light, flight, Throlighan"), "Light, flight, Throlighan")

    def test_outline_only_dialogue_reaches_group_once(self):
        img = Image.new("RGB", (300, 300), "white")
        img.paste("black", (80, 110, 140, 130))
        bubble = dict(label="bubble", box=(30, 40, 230, 240))
        reads = [dict(text="WAIT!", confidence=.96, box=(50, 70, 110, 90)),
                 dict(text="oops", confidence=.4, box=(50, 90, 110, 110)),
                 dict(text="example.com", confidence=.99, box=(50, 110, 110, 130))]
        with patch.object(tr.paddle_ocr, "recognize", return_value=reads) as read:
            groups, _ = tr.ml_groups(img, [], "en", [bubble], False, (0, 300))
            tr._reocr_paddle(img, groups)
        self.assertEqual(read.call_count, 1)
        self.assertEqual([(g["text"], g["box"]) for g in groups], [("Wait!", (80, 110, 140, 130))])

    def test_rescue_skips_blank_neighbor_and_covered_bubbles(self):
        img = Image.new("RGB", (100, 900), "white")
        boxes = [(0, y, 100, y + 100) for y in range(0, 900, 100)]
        for y in range(100, 900, 100):
            img.paste("black", (30, y + 40, 60, y + 60))
        lines = [dict(text="Hello", box=(30, 140, 60, 160))]
        with patch.object(tr.paddle_ocr, "recognize", return_value=[]) as read:
            tr._rescue_missing_dialogue(img, boxes, [dict(box=boxes[2])], lines, 0, 300)
            read.assert_not_called()
            tr._rescue_missing_dialogue(img, boxes, [], [], 300, 600)
            self.assertEqual(read.call_count, 3)

    def test_weak_longer_read_does_not_overwrite_dialogue(self):
        group = dict(kind="bubble", text="WAIT", box=(20, 20, 90, 70))
        weak = [{"text": "WA1TTT", "confidence": .55, "box": (0, 0, 10, 10)}]
        with patch.object(tr.paddle_ocr, "recognize", return_value=weak) as read:
            tr._reocr_paddle(Image.new("RGB", (120, 100)), [group])
        self.assertEqual(group["text"], "WAIT")
        self.assertEqual(read.call_count, 1)

    def test_upscale_maps_coordinates_back_and_caps_attempts(self):
        groups = [dict(kind="bubble", text="", box=(20, 20, 90, 70)) for _ in range(4)]
        def scan(img, lang):
            if img.width == 86:
                return []
            return [{"text": "WAIT", "confidence": .96, "box": (20, 10, 80, 50)}]
        with patch.object(tr.paddle_ocr, "recognize", side_effect=scan) as read:
            tr._reocr_paddle(Image.new("RGB", (120, 100)), groups)
        self.assertEqual(read.call_count, 7)
        self.assertEqual(groups[0]["lines"][0]["box"], (22, 17, 52, 37))
        self.assertEqual(groups[-1]["text"], "")


class ArtworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_compact_sound_crop_and_beats(self):
        import llm
        group = dict(kind="free", text="", box=(10, 10, 88, 90))
        scan = AsyncMock(return_value=[{"text": "KNOCK–KNOCK!"}])
        with patch.object(tr, "_ocr", scan):
            await tr._screen_artwork(Image.new("RGB", (100, 100)), [group], "en")
        self.assertEqual(scan.await_count, 1)
        with patch.object(tr, "llm", llm):
            self.assertEqual(tr._sound_fallback(group, ""), llm.SFX_MARK + "खट खट!")
            self.assertEqual(tr._sound_fallback(group, "ठक ठक!"), "ठक ठक!")
            for cry, expected in [("UGH AH!", "उफ़, आह!"), ("UGH AH..", "उफ़, आह…")]:
                effect = dict(group, text=cry)
                self.assertEqual(tr._sound_fallback(effect, cry), llm.SFX_MARK + expected)
                self.assertEqual(tr._sound_fallback(effect, "आह!"), "आह!")
                self.assertEqual(tr._sound_fallback(dict(effect, speech=True), ""), "")
            self.assertEqual(tr._sound_fallback(dict(group, text="B O O O M!"), ""),
                             llm.SFX_MARK + "धड़ाम!")
            for word in ("Knock it off", "BOOM BANG", "HUG", "BEEP " * 5, "N O D"):
                self.assertFalse(tr._sound_key(word))

    async def test_saved_strip_logo_with_unreadable_ocr(self):
        # Two real detector boxes on the saved strip. The second was mistaken
        # for a sound when its OCR was empty. Use the same pixels for a known
        # sound control to ensure visual similarity alone cannot override it.
        with Image.open(ROOT / "docs/webtoon-en.jpg") as source:
            image = source.crop((600, 18400, 1260, 21200))
        logo = dict(kind="free", text="MAMHvus.com", box=(77, 2677, 458, 2762))
        unreadable = dict(kind="free", text="", box=(231, 67, 599, 163))
        sound = dict(unreadable, text="BOOM!")
        speech = dict(logo, speech=True)
        with patch.object(tr, "_ocr", new=AsyncMock(return_value=[])):
            kept = await tr._screen_artwork(image, [logo, unreadable, sound, speech], "en")
        self.assertEqual(kept, [sound, speech])

    async def test_targeted_ocr_budget_and_conservative_recovery(self):
        groups = [dict(kind="free", text="", box=(0, i*40, 190, i*40+32)) for i in range(4)]
        scan = AsyncMock(side_effect=[[{"text": "Support the translation team"}],
                                     [{"text": "SFX: BEEEEP!"}], RuntimeError("offline")])
        with patch.object(tr, "_ocr", scan):
            kept = await tr._screen_artwork(Image.new("RGB", (200, 170)), groups, "en")
        self.assertEqual(scan.await_count, 3)
        self.assertEqual([g["text"] for g in kept], ["SFX: BEEEEP!", "", ""])

    def test_sound_variants_and_dialogue(self):
        import llm
        with patch.object(tr, "llm", llm):
            for word, hi in [("SFX: rumbling", "गड़गड़!"), ("BOOOOM!!", "धड़ाम!"),
                             ("BEEEEP...", "बीप!"), ("SPLAAASH", "छपाक!"),
                             ("TAK", "टक!"), ("HALT", "रुक!"), ("CRASH", "धड़ाम!"),
                             ("SWISH", "स्विश!"), ("SWOOSH", "सर्र!"),
                             ("TATTATTAT", "टप टप टप!"), ("AAHRUUUUHAAAA", "आऽऽहूँऽऽ!")]:
                g = dict(kind="free", text=word)
                self.assertEqual(tr._sound_fallback(g, word), llm.SFX_MARK + hi)
                self.assertEqual(tr._sound_fallback(dict(g, speech=True), ""), "")
            for word in ["HUG", "NOD", "TURN HEAD", "Knock on the door", "Listen, to"]:
                self.assertFalse(tr._credit(word))
                self.assertEqual(tr._sound_fallback(dict(kind="free", text=word), ""), "")


class SeamTests(unittest.TestCase):
    def test_cache_rechecks_only_unseen_edges(self):
        hit = {"image": "partial", "missing_edges": ["prev"]}
        self.assertTrue(tr.needs_edges(hit, ["strip"], []))
        self.assertFalse(tr.needs_edges(hit, [], ["strip"]))
        self.assertFalse(tr.needs_edges({"image": "legacy"}, [1], [1]))
        self.assertTrue(tr.needs_edges({"no_text": True}, [], [1]))

    def test_crop_ocr_uses_bubble_center_and_half_open_edges(self):
        groups = [{"box": (0, 10, 30, 40), "bbox": (0, 0, 40, 100)},
                  {"box": (0, 80, 40, 120)},
                  {"box": (0, 20, 40, 40)},
                  {"box": (0, 80, 40, 90), "bbox": (0, 60, 40, 160)}]
        self.assertEqual(tr._owned_groups(groups, 50, 50), groups[:1])
        self.assertEqual(tr._owned_groups(groups, 100, 50), [groups[1], groups[3]])

    def test_sound_fallback_only_for_standalone_english_effects(self):
        import llm
        with patch.object(tr, "llm", llm):
            g = {"text": "BOOM!!", "kind": "free"}
            self.assertEqual(tr._sound_fallback(g, "Boom!"), llm.SFX_MARK + "धड़ाम!")
            self.assertEqual(tr._sound_fallback(g, "धमाका!"), "धमाका!")
            self.assertEqual(tr._sound_fallback(dict(g, kind="bubble"), ""), "")
            self.assertEqual(tr._sound_fallback(dict(g, text="A big boom"), ""), "")

    def test_expand_both_edges_and_shift_other_boxes(self):
        page = Image.new("RGB", (400, 800))
        strips = [png(1), png(1)]
        st = tr._stitch(page, strips, strips)
        dets = [{"label": "bubble", "box": (10, 0, 200, 700)},
                {"label": "text_free", "box": (30, 1100, 180, 1800)},
                {"label": "text_bubble", "box": (10, 710, 200, 800)}]
        found = [{"label": "bubble", "box": (12, 100, 200, 1200), "score": .9},
                 {"label": "text_free", "box": (30, 1600, 180, 2500), "score": .8}]
        with patch.object(tr.detector, "detect", return_value=found) as detect:
            wider, result = tr._expand_seam(page, st, dets, strips, strips)
        detect.assert_called_once()
        self.assertEqual(wider[1:], (1000, 1000, 2, 2))
        self.assertEqual(result[:2], found)
        self.assertEqual(result[2]["box"], (10, 1210, 200, 1300))

    def test_ordinary_page_and_unrelated_edge_avoid_bad_matches(self):
        page = Image.new("RGB", (400, 800))
        strips = [png(1), png(1)]
        st = tr._stitch(page, strips, [])
        with patch.object(tr.detector, "detect") as detect:
            tr._expand_seam(page, st, [{"box": (0, 0, 100, 300)}], strips, [])
            detect.assert_not_called()
            detect.return_value = [{"label": "text_free", "box": (10, 100, 100, 520)}]
            original = [{"label": "text_free", "box": (10, 0, 100, 650)}]
            self.assertEqual(tr._expand_seam(page, st, original, strips, []), (st, original))

    def render(self, edits):
        img = Image.new("RGB", (100, 140), "white")
        out = img.copy()
        for xy, color in edits:
            out.putpixel(xy, color)
        with patch.object(tr, "render_ml", return_value=out), patch.object(tr, "save_debug"):
            return tr._render_page(img, [{"box": [30, 20, 60, 120]}], ["test"],
                                   None, "en", "test", 100, 100, 20, 20, 1, 1)

    def test_ink_crosses_both_edges_outside_original_box(self):
        import base64
        result = self.render([((4, 19), (255, 255, 254)), ((90, 120), (0, 0, 0)),
                              ((99, 139), (10, 20, 30))])
        up, down = result["spill"]
        self.assertEqual((up["dir"], down["dir"]), ("prev", "next"))
        self.assertEqual(up["rects"], [[4, 19, 5, 20]])
        self.assertEqual(down["rects"], [[90, 0, 100, 20]])
        layer = Image.open(io.BytesIO(base64.b64decode(down["patch"])))
        self.assertEqual(layer.size, (100, 20))
        self.assertEqual(layer.getpixel((99, 19)), (10, 20, 30, 255))
        self.assertEqual(layer.getpixel((94, 9))[3], 0)

    def test_no_spill_for_changes_inside_page(self):
        self.assertNotIn("spill", self.render([((50, 119), (0, 0, 0))]))


class CacheTests(unittest.IsolatedAsyncioTestCase):
    def test_seam_sound_needs_alignment_consensus_and_single_owner(self):
        image = Image.new("RGB", (320,400))
        upper = dict(kind="free", box=(60,130,150,199), text="SW")
        lower = dict(kind="free", box=(70,201,160,270), text="OOSH")
        with patch.object(tr.paddle_ocr, "available", return_value=True), patch.object(
                tr, "_retry_sound", return_value="SWOOSH") as retry:
            for bad in (dict(lower,speech=True), dict(lower,box=(180,201,280,270)),
                        dict(lower,text="ORD"),dict(lower,box=(70,230,160,270))):
                self.assertEqual(len(tr._join_seam_sounds(image,[upper,bad],[200])),2)
            retry.assert_not_called()
            result = tr._join_seam_sounds(image,[upper,lower],[200])
            self.assertEqual(result[0]["box"],(60,130,160,270))
            self.assertEqual(result[0]["text"],"SWOOSH")
            self.assertEqual(tr._owned_groups(result,0,200),[])
            self.assertEqual(tr._owned_groups(result,200,200),result)
            retry.return_value = "WHOOSH"
            self.assertEqual(len(tr._join_seam_sounds(image,[upper,lower],[200])),2)

    def test_new_free_sounds_keep_dialogue_and_existing_hindi(self):
        import llm
        with patch.object(tr,"llm",llm):
            for word in ("HOP","BURP","FLINCH","BZZT","MUMBLE"):
                group = dict(kind="free",text=word)
                self.assertEqual(tr._sound_fallback(group,""), llm.SFX_MARK+tr._SOUNDS[word])
                self.assertEqual(tr._sound_fallback(group,"पहले से"),"पहले से")
                self.assertFalse(tr._sound_fallback(dict(group,speech=True),""))

    def test_split_sound_needs_direct_confirmation(self):
        with patch.object(tr.paddle_ocr, "english_sound_reads", create=True) as reads:
            self.assertTrue(tr._noisy_sound("SW OOSH"))
            reads.return_value = [("SW OOSH", .96), ("ＳＷＯＯＳＨ", .92)]
            self.assertEqual(tr._retry_sound(None), "SWOOSH")
            reads.return_value = [("SW OOSH", .96), ("SWO-OSH", .99)]
            self.assertFalse(tr._retry_sound(None))
            reads.return_value = [("SW OOSH", .96), ("TAK", .99)]
            self.assertFalse(tr._retry_sound(None))

    def test_sound_retry_requires_consensus(self):
        with patch.object(tr.paddle_ocr, "english_sound_reads", create=True) as reads:
            reads.return_value = [("TAT", .98), ("Tat!", .92)]
            self.assertEqual(tr._retry_sound(None), "TAT")
            reads.return_value.append(("TAK", .99))
            self.assertEqual(tr._retry_sound(None), "")
            reads.return_value = [("CRASH", .99), ("CRASH", .55)]
            self.assertEqual(tr._retry_sound(None), "")

    async def test_vertical_noisy_sound(self):
        page = Image.new("RGB", (500, 500))
        group = dict(kind="free", text="SW0OSH", box=(10,10,90,370))
        speech = dict(group, speech=True)
        with patch.object(tr.paddle_ocr, "available", return_value=True), patch.object(
                tr, "_retry_sound", return_value="SWOOSH") as retry:
            await tr._screen_artwork(page, [speech, group], "en")
            retry.assert_called_once()
            self.assertEqual(group["text"], "SWOOSH")
            self.assertEqual(speech["text"], "SW0OSH")
            self.assertEqual(tr._sound_beats("TAKTAK"), ("TAK", "TAK"))
            self.assertFalse(tr._sound_beats("TALK TALK"))

    def test_repeated_sound_needs_matching_reads_and_clear_artwork(self):
        page = Image.new("RGB", (600, 600))
        def art(x,y):
            return dict(label="text_free", box=(x,y,x+150,y+90), score=.04)
        keep = [dict(art(10,10), confirmed_sound="Tak"),
                dict(label="bubble", box=(0,130,190,260))]
        with patch.object(tr.paddle_ocr, "available", return_value=True), patch.object(
                tr, "_retry_sound", side_effect=["TAT", "TAK"]) as read:
            tr._recover_repeats(page, keep, [art(10,140), art(200,10), art(200,150), art(201,151)])
            self.assertEqual(read.call_count, 2)
            self.assertEqual(len(keep), 3)
            self.assertEqual(keep[-1]["box"], (200,150,350,240))
            self.assertTrue(keep[0]["repeat"])

    async def test_weak_art_requires_confirmed_sound(self):
        page = Image.new("RGB", (500, 500))
        candidates = [dict(label="text_free", box=(10,y,170,y+70), score=.19)
                      for y in [10,120,230]]
        with patch.object(tr.detector, "detect", return_value=candidates), \
             patch.object(tr.paddle_ocr, "available", return_value=True), \
             patch.object(tr, "_read_crop", side_effect=[([], "Ding", .99), ([], "DRIP", .6)]) as read:
            hits = tr._detect_with_sounds(page)
            self.assertEqual([d["confirmed_sound"] for d in hits], ["Ding"])
            self.assertEqual(read.call_count, 2)

    async def test_retry_garbled_art_dialogue(self):
        g = dict(kind="free", box=(5,5,300,100), text="Ehat iS | here")
        with patch.object(tr.paddle_ocr, "available", return_value=True), \
             patch.object(tr, "_read_crop", return_value=([], "And that is how I got here", .90)):
            await tr._screen_artwork(Image.new("RGB", (320,120)), [g], "en")
        self.assertIn("that is how", g["text"])

    async def test_aliases_share_one_disk_read_and_one_image_budget(self):
        page = {"image": "123456", "spill": [{"patch": "abc"}], "_editor": {"lines": []}}
        self.assertTrue(tr._disk_put("p_common", page))
        for key in ("ua", "ub"):
            self.assertTrue(tr._disk_put(key, {"page_key": "p_common"}))
        with patch.object(tr, "MAX_CACHE_BYTES", 10), patch.object(tr, "_disk_get", wraps=tr._disk_get) as read:
            pages = await asyncio.gather(*(tr._cached(key) for key in ["ua", "ub"]*8))
            self.assertEqual(read.call_count, 3)
            self.assertTrue(all(p is pages[0] for p in pages))
            self.assertNotIn("_editor", pages[0])
            self.assertEqual(len(tr._cache), 3)
            tr._remember_page("p_other", {"image": "12"})
            self.assertEqual(list(tr._cache), ["p_other"])
            tr._remember_page("p_large", {"image": "x"*11})
            self.assertEqual(list(tr._cache), ["p_other"])
            self.assertEqual(tr._disk_get("p_common", editing=True), page)

    async def test_reader_box_adds_or_replaces_only_that_text(self):
        import llm, render
        img = Image.new("RGB", (360, 300), "white")
        ImageDraw.Draw(img).text((100, 50), "WAIT", font=render.get_font(24), fill="black")
        ImageDraw.Draw(img).text((100, 220), "STOP", font=render.get_font(24), fill="black")
        first = dict(box=(70, 30, 260, 95), bbox=None, kind="free", text="WAIT", thickness=28)
        new = dict(box=(80, 205, 250, 265), bbox=None, kind="free", text="STOP", thickness=28, lines=[])
        url, key = "https://example.org/box", "p_test_box"
        ask = AsyncMock(return_value=(["बस करो!"], "gemini"))
        with patch.multiple(tr, llm=llm, render_ml=render.render_ml, erase_ml=render.erase_ml), \
                patch.object(tr, "save_debug"), patch.object(llm, "usage_bump"), \
                patch.object(tr, "_box_group", new=AsyncMock(return_value=new)) as read, \
                patch.object(llm, "translate_with_llm", new=ask):
            page = tr._render_page(img, [first], ["रुको!"], render.erase_ml(img, [first]),
                                   "en", "gemini", 360, 250, 25, 25, 1, 1)
            await tr._store_page(key, page)
            await tr._save_url(tr._url_key(url, "Auto"), key, page)
            async def box(revision, area=(75, 175, 260, 245), **kw):
                return await tr.translate_box(url, "Auto", True, revision, area, **kw)
            self.assertIn("error", await box("0" * 24))
            self.assertIn("too small", (await box(page["revision"], (5, 5, 9, 9)))["error"])
            ask.assert_not_awaited()
            ask.return_value = ([""], "local")
            self.assertIn("error", await box(page["revision"]))
            self.assertEqual(await tr.url_cached(url), page)
            ask.return_value = (["बस करो!"], "gemini")
            added = await box(page["revision"])
            self.assertEqual((added["bubbles"], added["hi"]), (2, "बस करो!"))
            self.assertEqual(read.await_args.args[1], (75, 200, 260, 270))  # seam margin added
            saved = tr._disk_get(key, editing=True)
            self.assertEqual(saved["_editor"]["lines"], ["रुको!", "बस करो!"])
            self.assertTrue(saved["edited"])
            self.assertEqual(tr._restore_editor_image(saved).tobytes(), img.tobytes())
            self.assertEqual((await tr.url_cached(url))["revision"], added["revision"])
            again = await box(added["revision"])
            self.assertEqual(again["bubbles"], 2)
            changed = await tr.edit_page(url, "Auto", again["revision"], {1: "ठहरो!"})
            self.assertTrue(changed["edited"])
            # A page where nothing was detected needs the original pixels.
            url = "https://example.org/blank"
            self.assertIn("original image", (await box(""))["error"])
            raw = io.BytesIO()
            img.save(raw, "PNG")
            self.assertEqual((await box("", raw=raw.getvalue()))["bubbles"], 1)
            self.assertTrue((await tr.url_cached(url))["image"])

    async def test_sfx_switch_keeps_separate_saved_pages(self):
        raw = png(4)
        await tr.translate_page(raw, url="page")
        self.assertIsNone(await tr.url_cached("page", sfx=False))
        await tr.translate_page(raw, url="page", sfx=False)
        self.assertEqual(tr._translate_page.await_count, 2)
        self.assertEqual([c.args[-1] for c in tr._translate_page.await_args_list], [True, False])
        self.assertIsNotNone(await tr.url_cached("page", sfx=False))

    async def test_forget_removes_every_version_of_only_the_given_pages(self):
        for lang, sfx in (("Auto", True), ("Auto", False), ("en", True)):
            await tr.translate_page(png(5), lang, url="bad", sfx=sfx)
        await tr.translate_page(png(5), next_raws=[png(6)])
        await tr.translate_page(png(7, "black"), url="keep")
        extra = Path(tr.CACHE_DIR, "notes.json")
        extra.write_text("{}")
        for warm in (True, False):
            result = await tr.forget_pages(["bad", "never seen"])
            self.assertEqual((result["pages"], result["failed"]), (int(warm), 0))
            tr._cache.clear()
        self.assertIsNone(await tr.url_cached("bad"))
        self.assertIsNone(await tr.url_cached("bad", sfx=False))
        self.assertIsNotNone(await tr.url_cached("keep"))
        self.assertTrue(extra.exists())
        self.assertEqual(len(list(Path(tr.CACHE_DIR).iterdir())), 3)
        count = tr._translate_page.await_count
        await tr.translate_page(png(5), url="bad")
        self.assertEqual(tr._translate_page.await_count, count + 1)

    def test_only_drawn_sounds_are_skipped_when_sfx_is_off(self):
        def drawn(text, lang="en", **extra):
            return tr._drawn_sound(dict(dict(kind="free", bbox=None, text=text), **extra), lang)
        with patch.object(tr.backup_api, "unknown_word", side_effect=lambda w: w == "KWAJIK"):
            for text in ("TAK", "KNOCK-KNOCK", "쿠웅", "KWAJIK!"):
                self.assertTrue(drawn(text), text)
            for text in ("MEANWHILE", "Three days later", "", "Seoul, 쿠웅 station"):
                self.assertFalse(drawn(text), text)
            self.assertTrue(drawn("쾅", "ko", _ko_sound="धड़ाम"))
            self.assertFalse(drawn("안녕", "ko"))
            self.assertFalse(drawn("TAK", kind="bubble", bbox=(0, 0, 9, 9)))

    async def test_simultaneous_redos_share_only_the_current_request(self):
        raw = png(3)
        started, release = asyncio.Event(), asyncio.Event()
        async def slow(*args):
            started.set()
            await release.wait()
            return self.result
        tr._translate_page.side_effect = slow
        jobs = [asyncio.create_task(tr.translate_page(raw, fresh=True, url=str(i)))
                for i in range(4)]
        await asyncio.wait_for(started.wait(), 3)
        await asyncio.sleep(.05)
        release.set()
        await asyncio.gather(*jobs)
        self.assertEqual(tr._translate_page.await_count, 1)
        await tr.translate_page(raw, fresh=True)
        self.assertEqual(tr._translate_page.await_count, 2)

    def test_dialogue_warnings_are_local_and_use_rendered_rows(self):
        import llm
        import numpy as np
        src = np.full((90, 160, 3), 255, np.uint8)
        for x in (20, 35, 50, 65):
            src[20:35, x:x+5] = 0
        group = dict(kind="bubble", text="WAIT HERE", box=(10, 10, 140, 70))
        groups = [group]*5 + [dict(group, kind="free"), group]
        lines = ["रुको", "ठहरो", "", "WAIT HERE", "हाँ", "", llm.SFX_MARK+"धम"]
        rows = {0: [(20, 10, 80, 30)], 1: [(30, 15, 90, 35)], 4: None}
        with patch.object(tr, "llm", llm):
            flags = tr._review_dialogue(groups, lines, rows, (src, src), Image.fromarray(src))
            self.assertIn("Possible original lettering", flags["0"])
            dark = 255-src
            self.assertIn("Possible original lettering", tr._review_dialogue(
                groups[:1], lines[:1], rows, (dark, dark), Image.fromarray(dark))["0"])
            aside = dict(group, bbox=(0,0,160,90), box=(10,40,140,80))
            self.assertFalse(tr._review_dialogue([aside], lines[:1], rows, (src,src), Image.fromarray(src)))
            seam = np.full_like(src,255)
            seam[-12:,30:35] = seam[-12:,50:55] = 0
            clipped = dict(group, box=(10,40,140,90))
            self.assertIn("Possible original lettering", tr._review_dialogue(
                [clipped], lines[:1], rows, (seam,seam), Image.fromarray(seam))["0"])
            self.assertIn("Possible overlap", flags["1"])
            self.assertEqual(flags["2"], ["Missing translation"])
            self.assertEqual(flags["3"], ["Check English text"])
            self.assertEqual(flags["4"], ["Text did not fit"])
            self.assertNotIn("5", flags)
            self.assertNotIn("6", flags)
            rows[1] = [(20, 30, 80, 50)]
            clean = np.full_like(src, 255)
            self.assertFalse(tr._review_dialogue(groups[:2], lines[:2], rows,
                                                 (src, clean), Image.fromarray(clean)))

    def test_missing_page_can_be_corrected_and_cleared(self):
        import render
        import llm
        import numpy as np
        img = Image.new("RGB", (200, 100), "white")
        box = (10, 10, 180, 90)
        groups = [dict(kind="bubble", text="Wait here", box=box, thickness=24)]
        pre = np.asarray(img), np.asarray(img), [("box", box, None, 0, 0, (255,)*3, 24)]
        with patch.multiple(tr, llm=llm, render_ml=render.render_ml), patch.object(tr, "save_debug"), \
                patch.object(tr, "erase_ml", return_value=pre):
            page = tr._render_page(img, groups, [""], pre, "en", "test", 200, 100, 0, 0, 0, 0)
            self.assertTrue(tr._disk_put("p_review", page))
            item = tr._edit_sync("p_review", page["revision"], {})["lines"][0]
            self.assertEqual(item["warnings"], ["Missing translation"])
            self.assertEqual(item["original"], "Wait here")
            for value in ("यहीं रुको।", ""):
                page = tr._edit_sync("p_review", page["revision"], {0: value})
                item = tr._edit_sync("p_review", page["revision"], {})["lines"][0]
                self.assertEqual(item, {"source": "Wait here", "hi": value})

    async def test_old_glow_page_uses_saved_original_and_hindi_once(self):
        import render
        import llm
        from PIL import ImageDraw
        groups = [dict(box=(40,30,200,120), bbox=(0,0,240,150), kind="bubble",
                       text="WAIT", thickness=24)]
        with patch.multiple(tr, llm=llm, render_ml=render.render_ml, erase_ml=render.erase_ml):
            for color in ("black", (17,95,60)):
                img = Image.new("RGB", (240,150), "black")
                draw = ImageDraw.Draw(img)
                for x in (62,98,134,170):
                    draw.rectangle((x-5,45,x+9,104), fill=color)
                    draw.rectangle((x,50,x+4,99), fill="white")
                with patch.object(render, "_bubble_glow", return_value=None):
                    old = tr._render_page(img, groups, ["रुको!"], render.erase_ml(img, groups),
                                          "en", "gemini", 240,150,0,0,0,0, editing=True)
                old["_editor"].pop("glow_version")
                key = "p_glow"
                self.assertTrue(tr._disk_put(key, old))
                page = tr._read_pixel_page(key)
                self.assertEqual(page["image"] != old["image"], color != "black")
                saved = tr._disk_get(key, editing=True)
                self.assertEqual(saved["_editor"]["lines"], ["रुको!"])
                self.assertEqual(tr._restore_editor_image(saved).tobytes(), img.tobytes())
                self.assertEqual(tr._read_pixel_page(key)["revision"], page["revision"])

    async def test_edit_roundtrip_preserves_art_style_and_cache_aliases(self):
        import render
        import llm
        from PIL import ImageDraw
        img = Image.new("RGB", (360, 250), "white")
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, 350, 14), fill="red")
        draw.rectangle((0, 235, 350, 249), fill="blue")
        draw.text((100, 100), "WAIT", font=render.get_font(24), fill="black")
        groups = [dict(box=(70, 78, 260, 145), kind="free", text="WAIT", thickness=28)]
        mark = llm.style_mark("shout")
        url, alias = "https://example.org/a", "https://example.org/b"
        key = "p_test_editor"
        with patch.multiple(tr, llm=llm, render_ml=render.render_ml, erase_ml=render.erase_ml), \
                patch.object(tr, "save_debug"), patch.object(llm, "usage_bump"):
            initial = tr._render_page(img, groups, [mark+"रुको!"], render.erase_ml(img, groups),
                                      "en", "gemini", 360, 200, 25, 25, 1, 1)
            revision = initial["revision"]
            await tr._store_page(key, initial)
            self.assertNotIn("_editor", initial)
            for u in (url, alias):
                await tr._save_url(tr._url_key(u, "en"), key, initial)
            async def edit(changes):
                return await tr.edit_page(url, "en", revision, changes)
            self.assertEqual((await edit({}))["lines"], [{"source":"WAIT", "hi":"रुको!"}])
            for changes in ({-1:"गलत"}, {0:"x"*501}, {0:"\x01fake"}):
                self.assertIn("error", await edit(changes))
            with patch.object(tr, "_disk_put", return_value=False):
                self.assertIn("error", await edit({0:"रुकिए!"}))
            self.assertEqual(await tr.url_cached(url, "en"), initial)
            changed = await edit({0:"रुकिए!"})
            self.assertNotEqual(initial["image"], changed["image"])
            self.assertNotIn("_editor", changed)
            self.assertEqual(await tr.url_cached(alias, "en"), changed)
            self.assertIn("error", await edit({0:"पुरानी एडिट"}))
            tr._cache.clear()
            self.assertEqual(await tr.url_cached(url, "en"), changed)
            saved = tr._disk_get(key, editing=True)
            self.assertEqual(saved["_editor"]["lines"], [mark+"रुकिए!"])
            self.assertEqual(tr._restore_editor_image(saved).tobytes(), img.tobytes())
            revision = changed["revision"]
            restored = await edit({0:""})
            self.assertTrue(restored["edited"])
            revision = restored["revision"]
            await edit({0:"ठहरो!"})
            self.assertEqual(tr._disk_get(key, editing=True)["_editor"]["lines"], [mark+"ठहरो!"])
            tr._translate_page.assert_not_awaited()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tr.CACHE_DIR = folder.name
        tr._cache.clear()
        tr._pixel_keys.clear()
        self.result = {"provider": "backup", "image": "test" * 1000, "spill": [{"dir": "prev"}]}
        original = tr._translate_page
        self.addCleanup(setattr, tr, "_translate_page", original)
        self.pipeline = original
        tr._translate_page = AsyncMock(return_value=self.result)

    async def test_empty_page_skips_ocr_and_survives_restart(self):
        tr._translate_page = self.pipeline
        with patch.object(tr.detector, "detect", return_value=[]) as detect, \
                patch.object(tr, "_detect_lang", side_effect=AssertionError("unexpected OCR")), \
                patch.object(tr.llm, "translate_with_llm", new=AsyncMock(side_effect=AssertionError("unexpected AI"))):
            result = await tr.translate_page(png(1), url="blank")
            self.assertTrue(result["no_text"])
            tr._cache.clear()
            self.assertEqual(await tr.url_cached("blank"), result)
            tr._cache.clear()
            self.assertEqual(await tr.translate_page(png(9), url="new"), result)
            detect.assert_called_once()
            # A neighbour can own a split bubble. Keep a base for its patch.
            strip = await tr.translate_page(png(1), prev_raws=[png(1)], url="blank")
            self.assertTrue(strip["image"])
            self.assertNotIn("no_text", strip)
            self.assertEqual(detect.call_count, 2)

    async def test_revisit_and_reencode(self):
        await tr.translate_page(png(1), url="one")
        tr._cache.clear()
        self.assertEqual(await tr.url_cached("one"), self.result)
        tr._cache.clear()
        self.assertEqual(await tr.translate_page(png(9), url="two"), self.result)
        tr._cache.clear()
        self.assertEqual(await tr.url_cached("two"), self.result)
        self.assertEqual(tr._translate_page.await_count, 1)
        await tr.translate_page(png(1), fresh=True)
        await tr.translate_page(png(1), lang_choice="ja")
        await tr.translate_page(png(1), next_raws=[png(1)])
        await tr.translate_page(png(1, "black"))
        self.assertEqual(tr._translate_page.await_count, 5)

    def test_recover_ocr_inside_unmatched_bubble(self):
        boxes = [(0, 0, 150, 150), (160, 0, 300, 150)]
        dets = [{"box": b, "label": "bubble", "score": .9} for b in boxes]
        lines = [{"box": (20, 20, 80, 40), "text": "Please"},
                 {"box": (20, 45, 90, 65), "text": "wait!"},
                 {"box": (190, 30, 240, 55), "text": "Stop"},
                 {"box": (320, 35, 380, 65), "text": "Logo"}]
        dets.append({"label": "text_bubble", "box": lines[2]["box"], "score": .95})
        with patch.object(tr, "_panels", return_value=[]), patch.object(tr, "CJK_LANGS", {"ja"}):
            groups, _ = tr.ml_groups(Image.new("RGB", (400, 500)), lines, "en", dets, False)
        self.assertEqual([g["text"] for g in groups], ["Please wait!", "Stop"])
        self.assertEqual(groups[0]["bbox"], boxes[0])
        self.assertFalse(tr._recover_bubbles(boxes, [], [{"box": lines[0]["box"], "text": "..."}]))
        self.assertTrue(tr._recover_bubbles(boxes, [], [{"box": lines[0]["box"], "text": "何"}]))

    async def test_bubble_without_text_box_reaches_ocr(self):
        tr._translate_page = self.pipeline
        bubble = {"box": (0, 0, 150, 150), "label": "bubble", "score": .95}
        with patch.object(tr.detector, "detect", return_value=[bubble]), \
                patch.object(tr, "_ocr", return_value=[]) as ocr, \
                patch.object(tr, "CJK_LANGS", {"ja"}), patch.object(tr, "_panels", return_value=[]), \
                patch.object(tr.llm, "translate_with_llm", new=AsyncMock(side_effect=AssertionError("unexpected AI"))):
            result = await tr.translate_page(png(1), lang_choice="en")
        ocr.assert_awaited_once()
        self.assertEqual(result["bubbles"], 0)

    async def test_same_bytes_share_decode_and_disk_reads(self):
        raw = png(3)
        with patch.object(tr, "_decode_page", wraps=tr._decode_page) as decode, \
                patch.object(tr, "_disk_get", wraps=tr._disk_get) as read:
            await asyncio.gather(*(tr.translate_page(raw, url=str(i)) for i in range(8)))
            self.assertEqual(decode.call_count, 1)
            self.assertEqual(read.call_count, 2)
            tr._cache.clear()
            self.assertEqual(await tr.translate_page(raw), self.result)
            self.assertEqual(read.call_count, 3)
            self.assertEqual(decode.call_count, 1)
            await tr.translate_page(raw, fresh=True)
            self.assertEqual(decode.call_count, 2)
        tr._cache.clear()
        for i in range(8):
            self.assertEqual(await tr.url_cached(str(i)), self.result)

    async def test_digest_is_not_a_page_cache(self):
        raw = png(1)
        await tr.translate_page(raw)
        await tr.translate_page(raw, lang_choice="en")
        await tr.translate_page(raw, next_raws=[raw])
        await tr.translate_page(raw, prev_raws=[raw])
        self.assertEqual(tr._translate_page.await_count, 4)
        tr._cache.clear()
        with patch.object(tr, "_disk_get", return_value=None):
            await tr.translate_page(raw)
        self.assertEqual(tr._translate_page.await_count, 5)

    async def test_cancelled_waiter_and_failed_job_cleanup(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def slow(*args):
            started.set()
            await release.wait()
            return self.result
        raw = png(2)
        tr._translate_page.side_effect = slow
        first = asyncio.create_task(tr.translate_page(raw))
        await asyncio.wait_for(started.wait(), 3)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        self.assertTrue(tr._raw_jobs)
        release.set()
        self.assertEqual(await tr.translate_page(raw), self.result)
        self.assertEqual(tr._translate_page.await_count, 1)
        self.assertFalse(tr._raw_jobs)
        with self.assertRaises(OSError):
            await tr.translate_page(b"bad image")
        self.assertFalse(tr._raw_jobs)

    async def test_parallel(self):
        await asyncio.gather(*(tr.translate_page(png(i), url=str(i)) for i in range(6)))
        self.assertEqual(tr._translate_page.await_count, 1)
        tr._cache.clear()
        for i in range(6):
            self.assertEqual(await tr.url_cached(str(i)), self.result)

    async def test_old_cache(self):
        raw = png(1)
        key = hashlib.md5(raw).hexdigest() + "_Auto_v9"
        Path(tr.CACHE_DIR, key + ".json").write_text(json.dumps(self.result))
        self.assertEqual(await tr.translate_page(raw, url="old"), self.result)
        tr._cache.clear()
        self.assertEqual(await tr.url_cached("old"), self.result)
        tr._translate_page.assert_not_awaited()

    async def test_locked_file(self):
        replace = os.replace
        attempts = []
        def locked(src, dest):
            attempts.append(dest)
            if len(attempts) < 3:
                raise PermissionError()
            replace(src, dest)
        with patch.object(os, "replace", locked):
            await tr.translate_page(png(1), url="locked")
        tr._cache.clear()
        self.assertEqual(await tr.url_cached("locked"), self.result)
        self.assertEqual(len(list(Path(tr.CACHE_DIR).iterdir())), 2)

    async def test_write_failure_preserves_previous_page(self):
        await tr.translate_page(png(1), url="stable")
        tr._translate_page.return_value = {"image": "new"}
        with patch.object(tr, "_atomic_write", side_effect=OSError("disk full")):
            failed = await tr.translate_page(png(1, "black"), url="stable", fresh=True)
        self.assertTrue(failed["save_failed"])
        tr._cache.clear()
        self.assertEqual(await tr.url_cached("stable"), self.result)

    async def test_skip(self):
        tr._translate_page.return_value = {"image": "original", "provider": "skip"}
        await tr.translate_page(png(1), url="failed")
        self.assertIsNone(await tr.url_cached("failed"))
        self.assertFalse(list(Path(tr.CACHE_DIR).iterdir()))
