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
