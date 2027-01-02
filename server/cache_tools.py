"""Local, preview-only until the reader confirms a specific snapshot."""
import asyncio
from datetime import date
import gzip
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

router = APIRouter(prefix="/library/cache")
write_lock = threading.Lock()
_pending = {}
_name = re.compile(r"(?:p_[a-f0-9]{64}|u?[a-f0-9]{32})_[A-Za-z_0-9-]+_v\d+(?:_n[a-f0-9]{12})?\.json(?:\.gz)?")


class Days(BaseModel):
    youngest: int = Field(strict=True, ge=0, le=36500)
    oldest: int | None = Field(default=None, strict=True, ge=0, le=36500)

    @model_validator(mode="after")
    def ordered(self):
        if self.oldest is not None and self.oldest < self.youngest:
            raise ValueError("Invalid age range")
        return self


# ---------- size limit: oldest translated pages go first, corrected pages stay ----------
LIMIT_PATH = Path(__file__).with_name("cache_limit.json")
DEFAULT_GB = 25
_trimming = threading.Lock()


class Limit(BaseModel):
    gb: int = Field(strict=True, ge=0, le=2000)  # 0 = no limit
    apply: bool = False


def limit_gb():
    try:
        return max(0, int(json.loads(LIMIT_PATH.read_text(encoding="utf-8"))["gb"]))
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_GB


def _plan(root, limit):
    """Page files, oldest first, and the bytes to free so the cache drops to 90% of the limit."""
    pages, total = [], 0
    if not limit or not root.exists():
        return [], 0
    _check_root(root)
    with os.scandir(root) as files:
        for entry in files:
            if not _name.fullmatch(entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                continue
            total += info.st_size
            if not entry.name.startswith("u"):
                pages.append((info.st_mtime_ns, entry.name, info.st_size))
    return (sorted(pages), total - int(limit * .9)) if total > limit else ([], 0)


def _edited(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as f:
        return b'"edited":true' in f.read()


def trim(root, limit):
    with _trimming:
        count = freed = kept = 0
        gone = set()
        pages, need = _plan(root, limit)
        for modified, name, size in pages:
            if freed >= need:
                break
            path = root / name
            gone.add(name)
            try:
                if _edited(path):
                    kept += 1
                    continue
                with write_lock:
                    if path.lstat().st_mtime_ns != modified:
                        continue
                    path.unlink()
                count += 1
                freed += size
            except (OSError, EOFError):
                continue
        if count:
            # Lookups that only point to a removed page are useless now.
            keys = {n.split(".")[0] for n in gone if not (root / n).exists()}
            for path in root.glob("u*.json"):
                try:
                    if path.stat().st_size < 400 and json.loads(path.read_text(encoding="utf-8")).get("page_key") in keys:
                        with write_lock:
                            path.unlink()
                except (OSError, ValueError, AttributeError):
                    continue
            print(f"[cache] limit {limit / 1e9:.0f} GB: {count} purane page hataye ({freed / 1e9:.1f} GB)")
        return dict(count=count, bytes=freed, kept=kept)


async def keep_trimmed(root):
    """Startup ke baad aur har aadhe ghante: reading ke beech kaam halka rahe."""
    await asyncio.sleep(60)
    while True:
        try:
            await asyncio.to_thread(trim, Path(root), limit_gb() * 10**9)
        except Exception as exc:
            print("[cache] limit check failed:", exc)
        await asyncio.sleep(1800)


class Confirmation(BaseModel):
    token: str = Field(pattern="^[a-f0-9]{48}$")


def _check_root(root):
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
        raise HTTPException(409, "Cache directory is not a regular folder")


def scan(root, days):
    selected = {}
    ages = {label: [0, 0] for label in ("Today", "1–6 days", "7–29 days", "30–89 days", "90+ days")}
    types = {label: [0, 0] for label in ("Page files", "URL lookups", "Legacy files")}
    stats = dict(total=0, files=0, largest=0, oldest=None, newest=None, ages=ages, types=types)
    today = date.today()
    exists = root.exists()
    if exists:
        _check_root(root)
    disk = shutil.disk_usage(root if exists else root.parent)
    stats.update(free=disk.free, capacity=disk.total)
    if not exists:
        return stats, selected
    with os.scandir(root) as files:
        for entry in files:
            if not _name.fullmatch(entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
                continue
            size = info.st_size
            stats["total"] += size
            stats["files"] += 1
            stats["largest"] = max(stats["largest"], size)
            modified = int(info.st_mtime)
            for key, pick in (("oldest", min), ("newest", max)):
                stats[key] = modified if stats[key] is None else pick(stats[key], modified)
            age = (today - date.fromtimestamp(modified)).days
            bucket = ("Future timestamp" if age < 0 else "Today" if age == 0 else
                      "1–6 days" if age < 7 else "7–29 days" if age < 30 else
                      "30–89 days" if age < 90 else "90+ days")
            kind = ("Page files" if entry.name.startswith("p_") else
                    "URL lookups" if entry.name.startswith("u") else "Legacy files")
            for row in (ages.setdefault(bucket, [0, 0]), types[kind]):
                row[0] += 1
                row[1] += size
            if days.youngest <= age and (days.oldest is None or age <= days.oldest):
                selected[entry.name] = (info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return stats, selected


def remove(root, selected):
    _check_root(root)
    count = freed = 0
    for name, expected in selected.items():
        path = root / name
        try:
            with write_lock:
                info = path.lstat()
                if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024
                        or (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != expected):
                    continue
                path.unlink()
            count += 1
            freed += info.st_size
        except OSError:
            continue
    return dict(count=count, bytes=freed, skipped=len(selected)-count)


def local(request):
    if request.headers.get("origin") not in ("http://127.0.0.1:47391", "http://localhost:47391"):
        raise HTTPException(403, "Open the local cache manager")


@router.get("")
def manager():
    return FileResponse(Path(__file__).with_name("cache_manager.html"), media_type="text/html")


@router.post("/limit")
async def set_limit(req: Limit, request: Request):
    """apply=false only reports what would go."""
    local(request)
    import translator
    root = Path(translator.CACHE_DIR)
    if not req.apply:
        pages, need = await asyncio.to_thread(_plan, root, req.gb * 10**9)
        count = size = 0
        for page in pages:
            if size >= need:
                break
            count, size = count + 1, size + page[2]
        return dict(gb=limit_gb(), count=count, bytes=size)
    LIMIT_PATH.write_text(json.dumps({"gb": req.gb}), encoding="utf-8")
    return dict(gb=req.gb, **await asyncio.to_thread(trim, root, req.gb * 10**9))


@router.post("/preview")
async def preview(days: Days, request: Request):
    local(request)
    import translator
    root = Path(translator.CACHE_DIR)
    stats, selected = await asyncio.to_thread(scan, root, days)
    token = secrets.token_hex(24)
    _pending.clear()
    if selected:
        _pending[token] = (time.monotonic()+300, root, selected)
        asyncio.get_running_loop().call_later(301, _pending.pop, token, None)
    return dict(**stats, limit=limit_gb(), token=token, count=len(selected), bytes=sum(s[0] for s in selected.values()))


@router.post("/delete")
async def delete(confirm: Confirmation, request: Request):
    local(request)
    import translator
    plan = _pending.pop(confirm.token, None)
    if not plan or time.monotonic() > plan[0] or plan[1] != Path(translator.CACHE_DIR):
        raise HTTPException(409, "Preview again")
    try:
        return await asyncio.to_thread(remove, plan[1], plan[2])
    finally:
        translator._cache.clear()
