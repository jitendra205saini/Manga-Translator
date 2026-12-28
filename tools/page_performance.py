"""Offline timings from an installed server. No provider requests or cache writes."""
import argparse
import gzip
import json
import math
from pathlib import Path
import re
import statistics
import sys
import time
from unittest.mock import patch


def stats(values):
    if not values:
        return {"n": 0}
    return {"n": len(values), "median": round(statistics.median(values), 3),
            "p95": round(sorted(values)[math.ceil(.95 * len(values)) - 1], 3)}


def history(path, limit):
    # Bound reads even on installations with years of logs.
    with path.open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - 16 * 1024**2))
        log = f.read()
    matches = list(re.finditer(
        rb"\[translate\] \((\d+), (\d+)\) lang=\S+ via=\S+ bubbles=(\d+) (\d+\.\d+)s \(ocr (\d+\.\d+)s\)", log))[-limit:]
    if not matches:
        return {"page_s": stats([])}
    window = log[matches[0].start():matches[-1].end()]
    calls = re.findall(rb"\[(?:gemini|groq|local)\] \d+ page\(s\), \d+ bubbles, gender=\w*, (\d+\.\d+)s", window)
    return {"page_s": stats([float(m[4]) for m in matches]),
            "ocr_s": stats([float(m[5]) for m in matches]),
            "bubbles": stats([int(m[3]) for m in matches]),
            "megapixels": stats([int(m[1])*int(m[2])/1e6 for m in matches]),
            "under_5mp_s": stats([float(m[4]) for m in matches if int(m[1])*int(m[2]) < 5000000]),
            "at_least_5mp_s": stats([float(m[4]) for m in matches if int(m[1])*int(m[2]) >= 5000000]),
            "provider_call_s": stats(list(map(float, calls))),
            "retry_events": window.count(b"[reask] "),
            "url_hits": window.count(b"[cache] URL se mila")}


def replay(folder, count):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    import translator as tr
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as temp, patch.object(tr, "CACHE_DIR", temp):
        for path in folder.glob("p_*.json.gz"):
            start = time.perf_counter()
            with gzip.open(path) as f:
                data = json.load(f)
            read = time.perf_counter() - start
            e = data.get("_editor")
            if not e or not any(e["lines"]):
                continue
            src = tr._restore_editor_image(data)
            groups, lines = e["groups"], e["lines"]
            timings = {"pixels": src.width*src.height, "groups": len(groups),
                       "cache_read_ms": round(read*1000, 1)}
            def measure(name, fn, *args):
                t = time.perf_counter()
                value = fn(*args)
                timings[name] = round((time.perf_counter()-t)*1000, 1)
                return value
            import inpaint
            with patch.object(inpaint, "inpaint_region", wraps=inpaint.inpaint_region) as paint:
                pre = measure("cleanup_ms", tr.erase_ml, src, groups)
                timings["inpaint_regions"] = paint.call_count
            if timings["inpaint_regions"]:
                pre = measure("repeat_cleanup_ms", tr.erase_ml, src, groups)
            render = tr.render_ml
            with patch.object(tr, "render_ml", side_effect=lambda *a, **kw: measure(
                    "render_ms", lambda: render(*a, **kw))):
                result = measure("output_ms", tr._render_page, src, groups, lines, pre,
                                 data["lang"], data["provider"], *e["geometry"], True)
            timings["encode_and_review_ms"] = round(timings.pop("output_ms") - timings["render_ms"], 1)
            measure("cache_write_ms", tr._atomic_write, "p_benchmark", result)
            yield timings
            count -= 1
            if not count:
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    parser.add_argument("--pages", type=int, default=124)
    parser.add_argument("--replay", type=int, default=0)
    args = parser.parse_args()
    if args.pages < 1 or args.replay < 0:
        parser.error("Use positive page counts or zero to disable replay.")
    print(json.dumps(history(args.server / "server.log", args.pages)), flush=True)
    if args.replay:
        for sample in replay(args.server / "cache", args.replay):
            print(json.dumps(sample), flush=True)
