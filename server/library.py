"""Offline bookshelf. Publish a chapter only when every page is on disk."""
import base64
import binascii
import hashlib
import io
import json
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import struct
import time

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
DB = ROOT / "library" / "books.sqlite3"
router = APIRouter(prefix="/library")


@contextmanager
def database():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY, title TEXT, site TEXT, pages TEXT, count INTEGER,
                saved REAL, opened REAL DEFAULT 0, position INTEGER DEFAULT 1,
                favorite INTEGER DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY, data BLOB NOT NULL, touched REAL)""")
            db.execute("CREATE TABLE IF NOT EXISTS offsets (id TEXT PRIMARY KEY, fraction REAL)")
            yield db
    finally:
        db.close()


class Page(BaseModel):
    image: str = Field(max_length=48000000)


class Book(BaseModel):
    id: str = Field(pattern="^[a-f0-9]{64}$")
    title: str = Field(min_length=1, max_length=300)
    site: str = Field(max_length=255)
    pages: list[str] = Field(min_length=1, max_length=3000)


class Change(BaseModel):
    fraction: float = Field(default=0, ge=0, le=1)
    position: int | None = Field(default=None, ge=1)
    favorite: bool | None = None


@router.get("")
def home():
    return FileResponse(ROOT / "library.html", media_type="text/html")


@router.post("/page")
def save_page(page: Page):
    try:
        data = base64.b64decode(page.image, validate=True)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            im.verify()
    except (ValueError, OSError, SyntaxError, binascii.Error, Image.DecompressionBombError):
        raise HTTPException(400, "Invalid PNG")
    key = hashlib.sha256(data).hexdigest()
    with database() as db:
        db.execute("""INSERT INTO images VALUES(?,?,?) ON CONFLICT(id) DO UPDATE
                      SET touched=excluded.touched""", (key, data, time.time()))
    return {"key": key}


@router.post("/books")
def publish(book: Book):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT count FROM books WHERE id=?", (book.id,)).fetchone()
        if old and old["count"] > len(book.pages):
            raise HTTPException(409, "Load all pages before replacing a longer saved chapter.")
        if any(not db.execute("SELECT 1 FROM images WHERE id=?", (key,)).fetchone()
               for key in set(book.pages)):
            raise HTTPException(409, "A page is missing. Save the chapter again.")
        db.execute("""INSERT INTO books(id,title,site,pages,count,saved) VALUES(?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET title=excluded.title, site=excluded.site,
            pages=excluded.pages, count=excluded.count, saved=excluded.saved,
            position=min(books.position,excluded.count)""",
                   (book.id, book.title, book.site, json.dumps(book.pages), len(book.pages), time.time()))
        # Allow concurrent and interrupted uploads a day to finish.
        db.execute("""DELETE FROM images WHERE touched < ? AND id NOT IN
                      (SELECT value FROM books, json_each(books.pages))""", (time.time()-86400,))
    return {"count": len(book.pages)}


@router.get("/books")
def books():
    with database() as db:
        return [dict(row) for row in db.execute(
            """SELECT id,title,site,count,saved,opened,position,favorite,coalesce(fraction,0) AS fraction
               FROM books LEFT JOIN offsets USING(id) ORDER BY saved DESC""")]


@router.get("/layout/{key}")
def layout(key: str):
    # Verified PNGs store width and height in the first eight bytes of IHDR.
    with database() as db:
        rows = db.execute("""SELECT substr(i.data,17,8) FROM books b, json_each(b.pages) p
                             JOIN images i ON i.id=p.value WHERE b.id=? ORDER BY p.key""", (key,))
        sizes = [struct.unpack(">II", row[0]) for row in rows]
    if not sizes:
        raise HTTPException(404, "Chapter missing")
    return sizes


@router.post("/books/{key}")
def change(key: str, change: Change):
    with database() as db:
        if change.position is not None:
            cur = db.execute("UPDATE books SET position=min(count,?), opened=? WHERE id=?",
                             (change.position, time.time(), key))
            if cur.rowcount:
                db.execute("INSERT OR REPLACE INTO offsets VALUES(?,?)", (key, change.fraction))
        elif change.favorite is not None:
            cur = db.execute("UPDATE books SET favorite=? WHERE id=?", (change.favorite, key))
        else:
            raise HTTPException(400, "Missing change")
        if not cur.rowcount:
            raise HTTPException(404, "Chapter missing")
    return {"ok": True}


@router.post("/remove/{key}")
def remove(key: str):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT pages FROM books WHERE id=?", (key,)).fetchone()
        if not old:
            raise HTTPException(404, "Chapter missing")
        db.execute("DELETE FROM books WHERE id=?", (key,))
        db.execute("DELETE FROM offsets WHERE id=?", (key,))
        db.execute("""DELETE FROM images WHERE id IN (SELECT value FROM json_each(?))
                      AND id NOT IN (SELECT value FROM books, json_each(books.pages))""", (old["pages"],))
    return {"ok": True}


@router.get("/books/{key}/{page}")
def image(key: str, page: int):
    with database() as db:
        row = db.execute("""SELECT data FROM images WHERE id=(
            SELECT json_extract(pages, ?) FROM books WHERE id=? AND ? BETWEEN 1 AND count)""",
                         (f"$[{max(0, page-1)}]", key, page)).fetchone()
    if not row:
        raise HTTPException(404, "Page missing")
    return Response(row[0], media_type="image/png")
