"""Offline gradient lettering tests using the production renderer."""
import sys
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import render
from render import title_palette


def panel(color, bg=(10, 10, 10)):
    im = Image.new("RGB", (360, 100), bg)
    ImageDraw.Draw(im).text((36, 16), "WAIT!", font=render.get_font(46), fill=color)
    return np.array(im)


class GradientTests(unittest.TestCase):
    def test_title_palette_tracks_direction_without_sampling_paper(self):
        ink = np.zeros((120, 240), bool)
        ink[5:53, 85:155] = True
        ink[68:115, 8:232] = True
        patch = np.full((120, 240, 3), 255, np.uint8)
        y, x = np.nonzero(ink)
        patch[y, x] = np.column_stack((150-y, y*0, 150-y))
        palette = title_palette(patch, ink)
        self.assertGreater(int(palette[0, 0, 0]) - int(palette[-1, 0, 0]), 85)
        self.assertEqual(palette[..., 1].max(), 0)
        ink[:] = True
        patch[:, :, 0] = np.arange(240)
        palette = title_palette(patch, ink)
        self.assertGreater(int(palette[15, -1, 0]) - int(palette[15, 0, 0]), 200)
        self.assertIsNone(title_palette(patch, np.zeros_like(ink)))

    def test_title_skips_other_dialogue_and_preserves_edges(self):
        src = np.full((180, 260, 3), 240, np.uint8)
        src[50:130, 60:200] = (100, 5, 80)
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        def fill(arr, mask, _):
            arr[mask > 0] = 240
        with patch("inpaint.inpaint_region", side_effect=fill) as run:
            self.assertIsNone(render._gradient_title(src, [title], 0, "रुको!"))
            for start in range(80, 200, 30):
                src[50:130, start:start+6] = 240
            for group in (dict(title, kind="free"), dict(title, bbox=(0, 0, 260, 180))):
                self.assertIsNone(render._gradient_title(src, [group], 0, "रुको!"))
            self.assertIsNone(render._gradient_title(src, [title, dict(kind="free", box=(30, 30, 80, 80))], 0, "रुको!"))
            run.assert_not_called()
            result, pos = render._gradient_title(src, [title], 0, "रुको!")
            run.assert_called_once()
            self.assertEqual(pos, (20, 10))
            self.assertTrue(np.any(np.array(result)[:,:,0] == 100))
            self.assertEqual(tuple(src[50, 60]), (100, 5, 80))

    def test_red_is_readable_on_dark_panel(self):
        crop = panel((255, 20, 20))
        self.assertEqual(render._pick_fg(crop, (0, 0, 360, 100), (10,)*3), (255,)*3)
        self.assertEqual(render._panel_color(crop, (10,)*3, (255,)*3), (255, 20, 20))

    def test_mixed_colors_art_edges_and_dim_text_keep_current_output(self):
        mixed = panel((255, 20, 20))
        mixed[:, 95:, :] = mixed[:, 95:, ::-1].copy()
        edge = panel((255, 20, 20))
        edge[:, 0] = 180
        for crop in [mixed, edge, panel((155, 20, 20)), panel((255,)*3), panel((10,)*3)]:
            with self.subTest():
                expected = render._pick_fg(crop, (0, 0, 360, 100), (10,)*3)
                self.assertEqual(render._panel_color(crop, (10,)*3, expected), expected)
