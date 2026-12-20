from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import base64

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import library as lib


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = patch.object(lib, "DB", Path(folder.name) / "test.sqlite3")
        db.start()
        self.addCleanup(db.stop)
        self.data = [(lib.ROOT.parent / "docs" / name).read_bytes()
                     for name in ("demo_after.png", "webtoon_after.png")]
        self.pages = [self.save(d) for d in self.data]
        self.book = lib.Book(id="a"*64, title="Example", site="example.org", pages=self.pages)

    def save(self, data):
        return lib.save_page(lib.Page(image=base64.b64encode(data).decode()))["key"]

    def test_continuous_layout_and_resume(self):
        lib.publish(self.book)
        with lib.Image.open(lib.io.BytesIO(self.data[0])) as first, lib.Image.open(lib.io.BytesIO(self.data[1])) as second:
            self.assertEqual(lib.layout(self.book.id), [first.size, second.size])
        lib.change(self.book.id, lib.Change(position=2, fraction=.42))
        lib.change(self.book.id, lib.Change(favorite=True))
        self.assertEqual(lib.books()[0]["fraction"], .42)
        with self.assertRaises(ValueError):
            lib.Change(position=1, fraction=1.1)
        lib.remove(self.book.id)
        for data in self.data:
            self.save(data)
        lib.publish(self.book)
        self.assertEqual(lib.books()[0]["fraction"], 0)

    def test_history_favorites_and_order(self):
        lib.publish(self.book)
        self.assertEqual(lib.image(self.book.id, 2).body, self.data[1])
        lib.change(self.book.id, lib.Change(position=2))
        lib.change(self.book.id, lib.Change(favorite=True))
        lib.publish(self.book)
        item, = lib.books()
        self.assertEqual(item["position"], 2)
        self.assertTrue(item["favorite"] and item["opened"])
        with self.assertRaises(lib.HTTPException):
            lib.image(self.book.id, 3)

    def test_duplicate_pages(self):
        self.save(self.data[0])
        with lib.database() as db:
            self.assertEqual(db.execute("select count(*) from images").fetchone()[0], 2)

    def test_rejected_save_preserves_book(self):
        lib.publish(self.book)
        self.book.pages.append("missing")
        with self.assertRaises(lib.HTTPException):
            lib.publish(self.book)
        self.assertEqual(lib.books()[0]["count"], 2)
        self.assertEqual(lib.image(self.book.id, 1).body, self.data[0])

    def test_invalid_image(self):
        with self.assertRaises(lib.HTTPException):
            self.save(b"wrong")
        self.assertEqual(lib.books(), [])

    def test_shorter_save_and_shared_pages(self):
        lib.publish(self.book)
        self.book.pages = self.pages[:1]
        with self.assertRaises(lib.HTTPException):
            lib.publish(self.book)
        self.book.id = "b" * 64
        lib.publish(self.book)
        lib.remove("a" * 64)
        self.assertEqual(lib.image(self.book.id, 1).body, self.data[0])
        self.assertEqual(len(lib.books()), 1)
