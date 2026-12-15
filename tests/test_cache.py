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

from PIL import Image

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


class CacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        tr.CACHE_DIR = folder.name
        tr._cache.clear()
        self.result = {"provider": "backup", "image": "test" * 1000, "spill": [{"dir": "prev"}]}
        tr._translate_page = AsyncMock(return_value=self.result)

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
