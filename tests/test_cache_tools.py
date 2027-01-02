from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import cache_tools as tool
from fastapi import HTTPException
from starlette.requests import Request


class Cleanup(unittest.IsolatedAsyncioTestCase):
    async def test_range_snapshot_and_one_time_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def entry(age, name):
                path = root / name
                path.write_bytes(b'abc')
                t = (datetime.now().replace(hour=12)-timedelta(days=age)).timestamp()
                os.utime(path, (t,t))
                return path
            files = [entry(i, f"p_{i:064x}_Auto_v9_n123456789abc.json.gz") for i in (0,6,7,9,10,11)]
            other = entry(8, "config.json")
            alias = entry(7, "u"+"c"*32+"_en_v9.json")
            stub = types.SimpleNamespace(CACHE_DIR=folder, _cache={"old":1})
            request = Request({"type":"http","headers":[(b"origin",b"http://127.0.0.1:47391")]})
            with patch.dict(sys.modules, translator=stub):
                plan = await tool.preview(tool.Days(youngest=7,oldest=10), request)
                self.assertEqual((plan["count"],plan["bytes"],plan["total"]), (4,12,21))
                self.assertEqual((plan["files"],plan["largest"]), (7,3))
                self.assertEqual(plan["ages"]["7–29 days"], [5,15])
                self.assertEqual(plan["types"]["Page files"], [6,18])
                self.assertEqual(plan["types"]["URL lookups"], [1,3])
                self.assertLess(plan["oldest"],plan["newest"])
                self.assertGreaterEqual(plan["capacity"],plan["free"])
                files[3].write_bytes(b"changed")
                confirm = tool.Confirmation(token=plan["token"])
                result = await tool.delete(confirm, request)
                self.assertEqual(result, dict(count=3, bytes=9, skipped=1))
                self.assertEqual([f.exists() for f in files], [True,True,False,True,False,True])
                self.assertTrue(other.exists())
                self.assertFalse(alias.exists())
                self.assertFalse(stub._cache)
                with self.assertRaises(HTTPException):
                    await tool.delete(confirm, request)
                self.assertEqual(len(tool.scan(root,tool.Days(youngest=0))[1]),4)

    def test_limit_removes_oldest_pages_but_keeps_corrections(self):
        import gzip, json
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            names = []
            for i in range(10):
                key = f"p_{i:064x}_Auto_v9"
                path = root / (key + ".json.gz")
                page = {"image": os.urandom(4000).hex()}
                if i == 0:
                    page["edited"] = True
                path.write_bytes(gzip.compress(json.dumps(page, separators=(",", ":")).encode()))
                os.utime(path, (1000 + i, 1000 + i))
                pointer = root / ("u" + f"{i:032x}_Auto_v9.json")
                pointer.write_text(json.dumps({"page_key": key}))
                names.append((path, pointer))
            other = root / "config.json"
            other.write_text("{}")
            total = sum(p.stat().st_size for pair in names for p in pair)
            self.assertEqual(tool.trim(root, 0)["count"], 0)
            self.assertEqual(tool.trim(root, total)["count"], 0)
            result = tool.trim(root, int(total * .7))
            self.assertEqual(result["kept"], 1)
            self.assertEqual(result["count"], 4)
            self.assertEqual([p.exists() for p, _ in names], [True] + [False] * 4 + [True] * 5)
            self.assertEqual([u.exists() for _, u in names], [True] + [False] * 4 + [True] * 5)
            self.assertTrue(other.exists())

    def test_limit_setting_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tool, "LIMIT_PATH", Path(folder, "x.json")):
            self.assertEqual(tool.limit_gb(), tool.DEFAULT_GB)
            tool.LIMIT_PATH.write_text('{"gb": 10}')
            self.assertEqual(tool.limit_gb(), 10)
            tool.LIMIT_PATH.write_text('broken')
            self.assertEqual(tool.limit_gb(), tool.DEFAULT_GB)

    def test_invalid_input(self):
        for a,b in [(-1,2),(9,3),(True,2)]:
            with self.assertRaises(ValueError):
                tool.Days(youngest=a,oldest=b)
        with self.assertRaises(HTTPException):
            tool.local(Request({"type":"http","headers":[(b"origin",b"https://example.com")]}))
