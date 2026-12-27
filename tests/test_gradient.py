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
    def test_grain_is_repeatable_and_confined_to_repair(self):
        rng = np.random.default_rng(5)
        for shape in [(101, 193), (96, 192)]:
            src = rng.integers(120, 155, (*shape, 1), dtype=np.uint8).repeat(3, axis=2)
            mask = np.zeros(shape, np.uint8)
            mask[30:65, 40:85] = 255
            src[mask > 0] = (127, 137, 147)
            a, b = src.copy(), src.copy()
            render._restore_grain(a, mask)
            render._restore_grain(b, mask)
            np.testing.assert_array_equal(a, b)
            np.testing.assert_array_equal(a[mask == 0], src[mask == 0])
            self.assertGreater(a[mask > 0, 0].std(), 3)
            self.assertTrue(np.all(a[:, :, 1] - a[:, :, 0] == src[:, :, 1] - src[:, :, 0]))
            flat = np.full_like(src, 140)
            render._restore_grain(flat, mask)
            self.assertTrue(np.all(flat == 140))

    def test_outline_cleanup_protects_unrelated_highlight(self):
        src = np.full((120, 220, 3), 140, np.uint8)
        clean = src.copy()
        for x in (35, 90, 145):
            clean[20:100, x:x+32] = 250
            src[20:100, x:x+32] = 250
            src[24:96, x+4:x+28] = (18, 100, 210)
        clean[10:16, 10:16] = 240
        before = clean.copy()
        ink, _ = render._art_sound_ink(src, clean)
        self.assertTrue(ink[40, 45])
        self.assertFalse(ink[12, 12])
        repaired = render._sound_residue(src, clean)
        self.assertLess(repaired[40, 45, 0], 170)
        np.testing.assert_array_equal(repaired[10:16, 10:16], before[10:16, 10:16])
        np.testing.assert_array_equal(clean, before)
        self.assertIsNone(render._sound_residue(src, src))

    def test_rotated_sound_on_texture_stays_inside_box(self):
        yy, xx = np.indices((180, 260))
        clean = np.stack((xx % 60, yy % 65, xx % 80), axis=2).astype(np.uint8)
        for angle in (-18, 18):
            letters = Image.new("RGBA", (260, 180))
            draw = ImageDraw.Draw(letters)
            for x in range(35, 225, 32):
                for y in range(55, 125):
                    draw.line((x, y, x+14, y), (245-3*(y-55), 220, 25+3*(y-55)))
            layer = letters.rotate(-angle)
            src = Image.fromarray(clean)
            src.paste(layer, mask=layer)
            tile = render._colored_sound(np.asarray(src), "धड़ाम!", angle, clean)
            self.assertIsNotNone(tile)
            out = Image.new("RGB", (280, 200))
            self.assertTrue(render._angled_sound(out, "धड़ाम!", (10, 10, 270, 190),
                                                 None, angle, 0, tile))
            pixels = np.asarray(out).astype(int)
            self.assertFalse(pixels[:10].any() or pixels[190:].any())
            self.assertFalse(pixels[:, :10].any() or pixels[:, 270:].any())
            y, x = np.where(pixels[:, :, 1] > 170)
            self.assertGreater(np.corrcoef(x, y)[0, 1] * np.sign(angle), .25)
            self.assertGreater((pixels[..., 0] - pixels[..., 2]).max(), 90)
            self.assertGreater((pixels[..., 2] - pixels[..., 0]).max(), 90)
            mixed = clean.copy()
            mixed[0, 0] = 255
            self.assertIsNone(render._colored_sound(np.asarray(src), "धड़ाम!", angle, mixed))
            self.assertIsNone(render._art_sound_ink(clean, clean))

    def test_sound_uses_source_gradient_and_stroke_weight(self):
        for width, weight in [(8, b"Bold"), (19, b"ExtraBold")]:
            src = np.full((120, 240, 3), 10, np.uint8)
            for x in range(20, 220, 32):
                src[20:100, x:x+width] = np.linspace(
                    (250, 210, 30), (30, 225, 250), 80)[:, None, :]
            with patch.object(render, "_typeset", wraps=render._typeset) as typeset:
                tile = render._colored_sound(src, "धड़ाम!")
                self.assertEqual(typeset.call_args.kwargs["weight"], weight)
            pixels = np.asarray(tile).astype(int)
            self.assertGreater((pixels[:, :, 0] - pixels[:, :, 2]).max(), 100)
            self.assertGreater((pixels[:, :, 2] - pixels[:, :, 0]).max(), 100)
            self.assertEqual(tile.getpixel((0, 0))[3], 0)
            src[0, 10] = 245
            self.assertIsNone(render._colored_sound(src, "धड़ाम!"))
        self.assertIsNone(render._colored_sound(src[:30], "धड़ाम!"))

    def test_dark_texture_reuses_cleanup_only_under_ink(self):
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        yy, xx = np.indices((180, 260))
        src = np.stack((xx % 60, yy % 70, xx % 90), axis=-1).astype(np.uint8)
        clean = np.full_like(src, 24)
        for x in range(60, 200, 30):
            src[50:130, x:x+19] = (40, 230, 255)
        before = src.copy()
        with patch("inpaint.inpaint_region") as run:
            def attempt():
                return render._gradient_title(src, [title], 0, "रुको!", clean)
            output, pos = attempt()
            self.assertEqual(pos, (20, 10))
            self.assertTrue(np.all(np.asarray(output) == (40, 230, 255), axis=2).any())
            np.testing.assert_array_equal(np.asarray(output)[:20], src[10:30, 20:240])
            np.testing.assert_array_equal(src, before)
            clean[60, 65] = 220
            self.assertIsNone(attempt())
            clean[60, 65] = 24
            src[35, 45] = 130
            self.assertIsNone(attempt())
            src[35, 45] = 20
            src[50:130, 60:200] = 255
            self.assertIsNone(attempt())
            run.assert_not_called()

    def test_saturated_background_does_not_set_ink_threshold(self):
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        for bg, fg in [((0, 0, 240), (140, 240, 180)),
                       ((255, 240, 0), (40, 20, 130))]:
            src = np.full((180, 260, 3), bg, np.uint8)
            edge = (150, 130, 140)
            for x in range(60, 200, 30):
                src[47:133, x-3:x+22] = edge
                src[50:130, x:x+19] = fg
            with patch("inpaint.inpaint_region") as run:
                output, _ = render._gradient_title(src, [title], 0, "रुको!")
                run.assert_not_called()
            for color in (bg, edge, fg):
                self.assertTrue(np.all(np.asarray(output) == color, axis=2).any())
            src[10, 50:80] = (120, 90, 90)
            self.assertIsNone(render._flat_title_ink(src[10:170, 20:240], []))

    def test_title_edges_sample_blended_colors_without_inpainting(self):
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        for dx, dy, rings in [
            (0, 0, [(215, 175, 190)] * 3),
            (0, 0, [(20, 120, 145), (16, 90, 100), (13, 60, 80), (10, 35, 50)]),
            (4, 3, [(100, 70, 90)]),
            (-3, -2, [(95, 65, 80)]),
        ]:
            src = np.full((180, 260, 3), 10, np.uint8)
            for x in range(60, 200, 30):
                for radius, color in reversed(list(enumerate(rings, 1))):
                    d = 0 if dx or dy else radius
                    src[50+dy-d:130+dy+d, x+dx-d:x+dx+19+d] = color
                src[50:130, x:x+19] = (40, 230, 255)
            effects = []
            render._flat_title_ink(src[10:170, 20:240], effects)
            self.assertEqual(effects[0][0], (dx, dy))
            np.testing.assert_array_equal(effects[0][1], rings)
            with patch("inpaint.inpaint_region") as run:
                output, _ = render._gradient_title(src, [title], 0, "रुको!")
                run.assert_not_called()
            for color in rings:
                self.assertTrue(np.all(np.asarray(output) == color, axis=2).any())

    def test_broad_or_inconsistent_edges_are_ignored(self):
        src = np.full((100, 100, 3), 10, np.uint8)
        core = np.zeros(src.shape[:2], bool)
        core[25:75, 25:75] = True
        src[17:83, 17:83] = 180
        self.assertIsNone(render._edge_effect(src, core, (10,)*3))
        src[:] = 10
        src[22:78, 22:78] = 180
        src[22:25] = 90
        self.assertIsNone(render._edge_effect(src, core, (10,)*3))

    def test_flat_title_samples_many_hues_without_model_calls(self):
        import colorsys
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        with patch("inpaint.inpaint_region") as run:
            for hue in range(0, 360, 15):
                color = tuple(round(c*255) for c in colorsys.hsv_to_rgb(hue/360, .87, 1))
                bg = 0 if render.luminance(color) > 125 else 255
                src = np.full((180, 260, 3), bg, np.uint8)
                for x in range(60, 200, 30):
                    src[50:130, x:x+19] = color
                with self.subTest(hue=hue):
                    panel, _ = render._gradient_title(src, [title], 0, "रुको!")
                    self.assertTrue(np.all(np.asarray(panel) == color, axis=2).any())
            run.assert_not_called()

    def test_dark_multicolor_panel_keeps_both_ends(self):
        src = np.full((180, 260, 3), (8, 12, 24), np.uint8)
        for x in range(60, 200, 30):
            src[50:130, x:x+19] = (x, 235, 255-x)
        ink, bg = render._flat_title_ink(src)
        self.assertEqual(bg, (8, 12, 24))
        colors = title_palette(src, ink)
        self.assertGreater(int(colors[0, -1, 0]) - int(colors[0, 0, 0]), 100)
        self.assertGreater(int(colors[0, 0, 2]) - int(colors[0, -1, 2]), 100)
        src[0, 0] = 200
        self.assertIsNone(render._flat_title_ink(src))

    def test_low_contrast_and_plain_ink_use_existing_renderer(self):
        box = (40, 30, 220, 150)
        title = dict(kind="bubble", box=box, bbox=box)
        with patch("inpaint.inpaint_region") as run:
            for fg in [(255, 235, 60), (0, 0, 0)]:
                src = np.full((180, 260, 3), 255, np.uint8)
                for x in range(60, 200, 30):
                    src[50:130, x:x+19] = fg
                self.assertIsNone(render._gradient_title(src, [title], 0, "रुको!"))
            run.assert_not_called()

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
            run.assert_not_called()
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
