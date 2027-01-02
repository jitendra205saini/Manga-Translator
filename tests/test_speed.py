"""Offline scheduling and image preparation tests."""
import asyncio
import base64
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import llm


class SpeedTests(unittest.IsolatedAsyncioTestCase):
    def test_arc_ocr_only_flattens_curved_ink(self):
        import numpy as np
        import paddle_ocr as p
        for sign in (-1,1):
            image = np.full((100,240,3),255,np.uint8)
            for x in range(240):
                y = round(50 + sign*32*((x-120)/120)**2)
                image[y-14:y+14,x] = 0
            straight = p._flatten_arc(image)
            self.assertIsNotNone(straight)
            centers = [np.flatnonzero(straight[:,x,0]<128).mean() for x in range(10,230)]
            self.assertLess(np.ptp(centers),4)
            self.assertIsNone(p._flatten_arc(straight))
        self.assertIsNone(p._flatten_arc(np.zeros_like(image)))

    async def test_startup_continues_after_a_model_fails(self):
        import server
        import inpaint
        with patch.object(server.detector, "available", return_value=True), \
                patch.object(server.detector, "detect", side_effect=RuntimeError("offline")), \
                patch.object(server.mangaocr, "available", return_value=False), \
                patch.object(inpaint, "available", return_value=True), \
                patch.object(inpaint, "inpaint_region") as cleanup, \
                patch("indictrans.available", return_value=False), \
                patch("paddle_ocr.available", return_value=True), \
                patch("paddle_ocr.recognize") as english:
            async with server.lifespan(server.app):
                cleanup.assert_called_once()
                english.assert_called_once()

    def test_cleanup_cache_matches_context_mask_and_bounds_memory(self):
        import inpaint
        import numpy as np
        from collections import OrderedDict
        src = np.full((80, 80, 3), 200, np.uint8)
        mask = np.zeros((80, 80), np.uint8)
        mask[30:40, 30:40] = 1
        def clean():
            arr = src.copy()
            inpaint.inpaint_region(arr, mask, (20, 20, 60, 60))
            np.testing.assert_array_equal(arr[mask == 0], src[mask == 0])
            self.assertTrue(np.all(arr[mask > 0] == 120))
            return arr
        with patch.multiple(inpaint, MANGA=True, _repairs=OrderedDict()), \
                patch.object(inpaint, "available", return_value=True), \
                patch.object(inpaint, "_run_manga", side_effect=lambda crop, m: np.full_like(crop, 120)) as model:
            np.testing.assert_array_equal(clean(), clean())
            self.assertEqual(model.call_count, 1)
            mask[30, 30] = 0
            clean()
            self.assertEqual(model.call_count, 2)
            for i in range(35):
                src[15, 15] = i
                clean()
            self.assertEqual(model.call_count, 37)
            self.assertEqual(len(inpaint._repairs), 32)

    def test_tilt_retry_budget_and_original_coordinates(self):
        import paddle_ocr as p
        box = (5, 6, 93, 70)
        detections = [(box, ((48, 40), (70, 16), angle), 4)
                      for angle in (30, 0, 85, -25, 25, -20, 20, 15)]
        first = [("GOOD", .98), ("FLAT", .65), ("UP", .72), ("", 0),
                 ("LONG TEXT", .75), ("OK", .79), ("WAIT", .6), ("LAST", .6)]
        retry = [("STOP", .96), ("NO", .99), ("GO", .81), ("WAIT!", .97)]
        with patch.object(p, "_load", return_value=(None, [])), \
                patch.object(p, "_detect", return_value=detections), \
                patch.object(p, "_rec_batch", side_effect=[first, retry]) as read:
            lines = p.recognize(Image.new("RGB", (100, 80)), "en")
        self.assertEqual(len(read.call_args.args[2]), 4)
        self.assertTrue(all(line["box"] == box for line in lines))
        self.assertEqual([line["text"] for line in lines],
                         ["GOOD", "FLAT", "UP", "STOP", "LONG TEXT", "OK", "WAIT!", "LAST"])

    def test_tilt_retry_keeps_first_pass_on_failure(self):
        import paddle_ocr as p
        det = [((1, 1, 90, 50), ((45, 25), (70, 12), 20), 3)]
        with patch.object(p, "_load", return_value=(None, [])), \
                patch.object(p, "_detect", return_value=det), \
                patch.object(p, "_rec_batch", side_effect=[[("READ", .7)], RuntimeError("offline")]):
            self.assertEqual(p.recognize(Image.new("RGB", (100, 80)), "en")[0]["text"], "READ")

    def test_local_comic_font_at_seven_angles(self):
        import paddle_ocr as p
        from PIL import ImageDraw, ImageFont
        font = Path(p.HERE) / "fonts" / "Baloo2.ttf"
        if not p.available("en") or not font.exists():
            self.skipTest("Local English OCR models and Baloo 2 required")
        page = Image.new("RGB", (440, 90), "white")
        ImageDraw.Draw(page).text((14, 10), "WAIT FOR ME!", fill="black",
                                  font=ImageFont.truetype(str(font), 54))
        for angle in (-35, -20, -10, 0, 10, 20, 35):
            with self.subTest(angle=angle):
                sample = page.rotate(angle, expand=True, fillcolor="white",
                                     resample=Image.Resampling.BICUBIC)
                # The model sometimes drops the final exclamation mark at -10°.
                text = " ".join(l["text"] for l in p.recognize(sample, "en"))
                self.assertIn(text, ("WAIT FOR ME!", "WAIT FOR ME"))

    def test_paddle_input_exact_for_every_byte(self):
        import numpy as np
        import paddle_ocr
        pixels = np.arange(256, dtype=np.uint8).reshape(16, 16)
        arr = np.stack([pixels, pixels.T, 255 - pixels], axis=2)
        old = arr.astype(np.float32) / 255.0
        old = (old - (.485, .456, .406)) / (.229, .224, .225)
        actual = paddle_ocr._normalize(arr)
        self.assertTrue(actual.flags.c_contiguous)
        np.testing.assert_array_equal(actual, old.transpose(2, 0, 1)[None].astype(np.float32))

    def test_cpu_recognizer_releases_gpu_lock(self):
        import threading
        import paddle_ocr as p
        lock = threading.Lock()
        def detect(arr):
            self.assertTrue(lock.locked())
            return [((1, 2, 20, 21), ((10, 11), (18, 18), 0), 1)]
        def recognize(*args):
            self.assertFalse(lock.locked())
            return [("Hello", .9)]
        with patch.object(p, "_lock", lock), patch.object(p, "_load", return_value=(None, [])), \
                patch.object(p, "_detect", detect), patch.object(p, "_rec_batch", recognize):
            self.assertEqual(p.recognize(Image.new("RGB", (32, 32)), "en")[0]["text"], "Hello")

    def test_loop_retry_and_failed_recovery(self):
        groups = [{"text": "Come here"}, {"text": "Stop"}, {"text": "Ha ha!"}]
        bad = ["यहाँ आ जाओ " * 4, "रु�को", "हा हा!"]
        with patch.object(llm, "translate_pages", return_value=([["यहाँ आओ", bad[1]]], "gemini")) as retry:
            out = llm._reask_missing([(None, groups)], groups, bad, "en", "", False)
        self.assertEqual(out, ["यहाँ आओ", "", "हा हा!"])
        self.assertEqual(retry.call_args.args[0][0][1], groups[:2])
        with patch.object(llm, "translate_pages", return_value=None):
            self.assertEqual(llm._reask_missing([(None, groups)], groups, bad, "en", "", False),
                             ["", "", "हा हा!"])
        self.assertFalse(llm._corrupt_output(groups[0], llm.SFX_MARK + "धम " * 15))

    def test_only_missing_dialogue_is_retried(self):
        groups = [{"text": text} for text in ("Wait", "Come here", "", "...")]
        with patch.object(llm, "translate_pages", return_value=([["यहाँ आओ", "हाँ"]], "gemini")) as retry:
            result = llm._reask_missing([(None, groups)], groups, ["रुको", "...", "", "..."],
                                        "en", "", False, {2})
        self.assertEqual(result, ["रुको", "यहाँ आओ", "हाँ", "..."])
        self.assertEqual(retry.call_args.args[0][0][1], groups[1:3])

    def test_local_wait(self):
        config = {"providers": ["gemini"], "gemini": {"api_key": "test"}}
        with patch.dict(llm.PREFS, local=True, gemini=False):
            self.assertEqual(llm._batch_wait(config), 0.025)
            self.assertEqual(llm._batch_wait(dict(config, batch_wait=0)), 0)
        with patch.dict(llm.PREFS, local=True, gemini=True):
            self.assertEqual(llm._batch_wait(config), 0.6)

    def test_image_quality(self):
        source = Image.new("RGB", (640, 800), "white")
        marked = llm.mark_bubbles(source, [{"box": (20, 30, 200, 300)}])
        self.assertEqual(source.getpixel((20, 30)), (255, 255, 255))
        ref = marked.copy()
        ref.thumbnail((512, 512))
        old = io.BytesIO()
        ref.save(old, format="JPEG", quality=80)
        new = base64.b64decode(llm._jpeg_b64(marked, 512))
        self.assertEqual(Image.open(old).tobytes(), Image.open(io.BytesIO(new)).tobytes())

    async def test_batch_order_and_fallback(self):
        def fake(pages, *args):
            return [[groups[0]["text"]] for _, groups in pages], "local"
        with patch.object(llm, "load_config", return_value={"providers": [], "batch_wait": .02}), \
                patch.object(llm, "translate_pages", side_effect=fake):
            results = await asyncio.gather(*(llm.translate_with_llm(None, [{"text": str(i)}], "en")
                                             for i in range(8)))
            self.assertEqual(results, [([str(i)], "local") for i in range(8)])
        with patch.object(llm, "load_config", return_value={"providers": [], "batch_wait": 0}), \
                patch.object(llm, "translate_pages", return_value=None):
            self.assertIsNone(await llm.translate_with_llm(None, [], "en"))
