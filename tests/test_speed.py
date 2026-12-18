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
            return [(1, 2, 20, 21)]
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
