import tempfile
import unittest
from pathlib import Path
import importlib.util

path = Path(__file__).resolve().parents[1] / "tools/page_performance.py"
spec = importlib.util.spec_from_file_location("page_performance", path)
perf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(perf)


class PerformanceTests(unittest.TestCase):
    def test_log_window_and_batch_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "server.log"
            log.write_bytes(b"unrelated\n")
            self.assertEqual(perf.history(log, 2)["page_s"], {"n": 0})
            log.write_bytes(
                b"[translate] (200, 800) lang=en via=local bubbles=1 55.0s (ocr 1.0s)\n"
                b"[translate] (500, 800) lang=en via=local bubbles=2 2.0s (ocr 0.5s)\n"
                b"[gemini] 2 page(s), 4 bubbles, gender=uuuu, 3.5s\n"
                b"[cache] URL se mila\n[reask] 1 bubble(s)\n"
                b"[translate] (1000, 5000) lang=en via=gemini bubbles=2 8.0s (ocr 1.5s)\n")
            report = perf.history(log, 2)
            self.assertEqual(report["page_s"], {"n": 2, "median": 5, "p95": 8})
            self.assertEqual(report["provider_call_s"]["n"], 1)
            self.assertEqual(report["url_hits"], 1)
            self.assertEqual(report["retry_events"], 1)
            self.assertEqual(report["at_least_5mp_s"]["median"], 8)
