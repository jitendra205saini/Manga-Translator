"""Exercise the Hindi renderer without network calls or model downloads."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import render as r
import numpy as np
from PIL import Image, ImageDraw


class Rendering(unittest.TestCase):
    def test_seam_cleanup_handles_touching_letters_and_preserves_frame(self):
        for bg, ink in ((255,0), (0,255)):
            for bottom in (False,True):
                src = np.full((90,220,3),bg,np.uint8)
                src[:,8:11] = ink
                src[40:43,:] = ink
                for x,w in ((30,18),(60,18),(90,50)):
                    r.cv2.rectangle(src,(x,1),(x+w-1,23),(ink,)*3,2)
                if bottom:
                    src = src[::-1].copy()
                y = 40 if bottom else 0
                group = dict(box=(6,y,206,y+50),text="THROUGH",thickness=22)
                arr = src.copy()
                r._clean_seam_letters(arr,src,group,(0,y,212,y+50),(bg,)*3)
                check = arr[::-1] if bottom else arr
                self.assertTrue((check[:26,24:145] == bg).all())
                np.testing.assert_array_equal(arr[:,:20],src[:,:20])
                self.assertTrue((check[40:43] == ink).all())

    def test_seam_cleanup_leaves_isolated_marks_and_coloured_art(self):
        group = dict(box=(0,0,160,70),text="HELLO",thickness=20)
        for count,colour in ((2,(0,0,0)),(4,(200,0,0))):
            src = np.full((70,160,3),255,np.uint8)
            for i in range(count):
                r.cv2.rectangle(src,(15+30*i,1),(30+30*i,21),colour,2)
            arr = src.copy()
            r._clean_seam_letters(arr,src,group,group["box"],(255,)*3)
            np.testing.assert_array_equal(arr,src)

    def test_shared_ocr_intersection_has_one_owner(self):
        boxes = [(30,20,150,90),(90,20,210,90)]
        plans = [("mask", box, np.ones((110,220),np.uint8), x,0,None,20)
                 for box,x in zip(boxes,(0,20))]
        r._split_shared(plans, [dict(kind="bubble",box=b) for b in boxes])
        left, right = plans[0][2][:,20:], plans[1][2][:,:200]
        self.assertTrue((left+right == 1).all())
        self.assertTrue(left[50,85] and right[50,115])

    def test_small_reply_keeps_its_partition(self):
        boxes = [(4,10,24,50),(40,10,370,50)]
        plans = [("mask", b, np.ones((70,400),np.uint8),0,0,None,20) for b in boxes]
        r._split_shared(plans, [dict(kind="bubble",box=b) for b in boxes])
        self.assertFalse(plans[0][2][:,40:].any())
        self.assertTrue(plans[0][2][10:50,4:24].all())

    def test_adjacent_lobe_does_not_steal_dialogue(self):
        mask = np.zeros((150,360), np.uint8)
        r.cv2.ellipse(mask,(75,75),(71,65),0,0,360,1,-1)
        r.cv2.ellipse(mask,(251,75),(103,72),0,0,360,1,-1)
        mask[73:77,140:155] = 1
        image = Image.new("RGB", (360,150), "white")
        self.assertTrue(r.draw_in_mask(ImageDraw.Draw(image), "तुम यहाँ कैसे आए?",
                                      mask,0,0,"black","white",24,(20,40,127,110)))
        ink = np.asarray(image)[:,:,0] < 255
        self.assertGreater(ink.sum(),100)
        self.assertFalse(ink[:,146:].any())

    def test_broken_outline_with_ink_at_center_keeps_hindi_inside(self):
        for bg, ink in ((255, 0), (0, 255)):
            arr = np.full((200,300,3), bg, np.uint8)
            r.cv2.ellipse(arr, (120,95), (94,72), 0, 3, 357, (ink,)*3, 2)
            arr[90:100,115:125] = ink
            box = (42,43,198,147)
            mask = r._bubble_shape(arr, (0,0,300,200), (bg,)*3, box)
            self.assertIsNotNone(mask)
            self.assertTrue(mask[95,120])
            canvas = Image.new("RGB", (300,200), (bg,)*3)
            self.assertTrue(r.draw_in_mask(ImageDraw.Draw(canvas),
                "हमने इससे भी ज़्यादा दूर का सफ़र किया है।", mask, 0, 0,
                (ink,)*3, (bg,)*3, 30, box))
            y,x = np.nonzero(np.asarray(canvas)[:,:,0] != bg)
            self.assertGreater(len(x), 100)
            self.assertTrue((((x-120)/91)**2 + ((y-95)/69)**2 < 1).all())

    def test_dialogue_glow_tracks_each_hue_and_skips_plain_white(self):
        for rgb in ((84,72,31), (34,22,88), (17,95,60)):
            patch = np.zeros((90,160,3), np.uint8)
            for x in (22,58,94,130):
                patch[15:75,x-5:x+10] = rgb
                patch[20:70,x:x+5] = 250
            core, color, radius, _ = r._dialogue_glow(patch, (0,0,0))
            np.testing.assert_array_equal(color, rgb)
            self.assertEqual(core, (250,250,250))
            patch[patch.max(axis=2)<200] = 0
            self.assertIsNone(r._dialogue_glow(patch, (0,0,0)))
            self.assertIsNone(r._dialogue_glow(255-patch, (255,255,255)))

    def test_loose_bubble_ignores_white_gutter_and_reserves_aside(self):
        arr = np.full((400,500,3), 255, np.uint8)
        r.cv2.ellipse(arr, (150,125), (108,80), 0, 0, 360, (0,0,0), 3)
        bbox = (0,0,500,400)
        box = (72,70,228,180)
        mask = r._bubble_shape(arr, bbox, (255,255,255), box)
        self.assertTrue(mask[125,150])
        self.assertFalse(mask[125,330])
        plans = [("mask",box,mask,0,0,None,25)]
        r._split_shared(plans, [dict(kind="bubble",box=box),
                                dict(kind="free",box=(160,160,300,220))])
        self.assertFalse(plans[0][2][160:220,160:300].any())

    def test_erase_preserves_outline_crossing_corner(self):
        arr = np.full((320,320,3), 255, np.uint8)
        r.cv2.line(arr,(40,110),(110,40),(0,0,0),2)
        arr[100:120,100:120] = 0
        r._erase(arr,(60,60,160,160),(arr[60:160,60:160,0]==0).astype(np.uint8),
                 (255,255,255),around=(0,0,320,320))
        self.assertEqual(arr[75,75,0], 0)
        self.assertEqual(arr[110,110,0], 255)

    def test_ready_sound_is_reused_only_for_matching_text(self):
        image = Image.new("RGB", (220, 150), "white")
        group = dict(kind="free", box=(20,20,200,130), thickness=24)
        target = "\x01टक!"
        tile = Image.new("RGB", (192,122), "red")
        with patch.object(r, "_outlined_gradient", return_value=tile) as make:
            pre = r.erase_ml(image, [group], {0: target})
            self.assertEqual(pre[2][0][0], "ready")
            out = r.render_ml(image, [group], [target], pre)
            self.assertEqual(out.getpixel((60,60)), (255,0,0))
            make.assert_called_once()
        with patch.object(r, "erase_ml", wraps=r.erase_ml) as redo:
            edited = r.render_ml(image, [group], ["रुको"], pre)
            redo.assert_called_once()
            self.assertNotEqual(edited.getpixel((60,60)), (255,0,0))

    def test_curved_monochrome_sound_and_transparency(self):
        clean = np.full((120,240,3), 255, np.uint8)
        source = clean.copy()
        for x,y in zip((10,60,110,160,210),(40,10,0,10,40)):
            source[y:y+75,x:x+20] = 0
        box = (0,0,240,120)
        curves = r._erased_envelope(source,clean,box)
        self.assertIsNotNone(curves)
        self.assertGreater(curves[0,0]-curves[120,0],30)
        tile = Image.new("RGBA",(200,90),(10,20,30,255))
        out = Image.fromarray(clean)
        self.assertTrue(r._angled_sound(out,"!",box,None,12,0,tile,curves))
        self.assertEqual(out.getpixel((10,5)),(255,255,255))
        self.assertEqual(out.getpixel((120,5)),(10,20,30))

    def test_sound_envelope_fallback_and_taper(self):
        x = [12,65,130,184]
        self.assertIsNone(r._sound_envelope(x,[0,5,10,15],[70]*4,200,90))
        self.assertIsNone(r._sound_envelope(x,[0,60,0,60],[70]*4,200,130))
        self.assertIsNone(r._sound_envelope(x[:3],[0]*3,[70]*3,200,90))
        curves = r._sound_envelope(x,[0]*4,[55,65,75,85],200,90)
        self.assertGreater(curves[-1,1]-curves[0,1],20)

    def test_fit_whole_sound_and_limit_distortion(self):
        tile = Image.new("RGBA", (120, 80))
        ImageDraw.Draw(tile).rectangle((10, 15, 109, 64), fill="red")
        self.assertEqual(r._fit_sound(tile, 100, 90).size, (100, 90))
        self.assertEqual(r._fit_sound(tile, 400, 50).size, (195, 50))
        self.assertEqual(r._fit_sound(tile, 800, 520).size, (195, 98))
        self.assertIsNone(r._fit_sound(Image.new("RGBA", (30, 30)), 80, 80))

    def test_sound_without_tilt_stays_in_lettering_box(self):
        for sigma in (0, 1):
            im = Image.new("RGB", (240, 180), "white")
            self.assertTrue(r._angled_sound(im, "धड़ाम!", (20, 20, 220, 160),
                                            (0,0,0), 0, sigma))
            y, x = np.nonzero(np.asarray(im)[:,:,0] < 200)
            self.assertGreater(np.ptp(y), 80)
            self.assertTrue(x.min() >= 20 and x.max() < 220)
            self.assertTrue(y.min() >= 20 and y.max() < 160)

    def test_rim_style_tracks_width(self):
        def sample(width, rim):
            ink = np.zeros((130, 80), np.uint8)
            ink[15:115,25:25+width] = 1
            white = (r.cv2.dilate(ink, None, iterations=rim) - ink)*255
            return r._rim_style(ink, white, 100)
        thin, narrow = sample(6, 2)
        thick, wide = sample(22, 5)
        self.assertEqual((thin, thick), (b"Regular", b"ExtraBold"))
        self.assertLess(narrow, wide)

    def test_vertical_sound_gradient_ignores_background_and_rejects_mixed_columns(self):
        patch = np.full((120,200,3), 55, np.uint8)
        mask = np.zeros((120,200),np.uint8)
        for x in (10,80,150):
            mask[10:110,x:x+30] = 1
            patch[10:110,x:x+30] = np.linspace([245,20,75],[250,160,120],100)[:,None,:]
        palette = r._vertical_sound_palette(patch,mask)
        self.assertLess(int(palette[15,0,1]),40)
        self.assertGreater(int(palette[105,0,1]),140)
        patch[10:110,10:40] = (40,40,230)
        self.assertIsNone(r._vertical_sound_palette(patch,mask))

    def test_one_pixel_rim_and_weight_retry(self):
        ink = np.zeros((130,80),np.uint8)
        ink[15:115,25:39] = 1
        white = (r.cv2.dilate(ink,None)-ink)*255
        self.assertEqual(r._rim_style(ink,white,100)[1],1)
        self.assertIsNone(r._weight_retry(b"Bold",18,17))
        self.assertEqual(r._weight_retry(b"Bold",12,22),b"Regular")
        self.assertEqual(r._weight_retry(b"Medium",15,10),b"Bold")

    def test_three_outlined_letters_allow_curve(self):
        xs = np.array([30, 100, 170])
        curves = r._sound_envelope(xs, [12,0,12], [65]*3, 200, 77, outlined=True)
        self.assertLess(curves[100,0], curves[0,0])
        self.assertIsNone(r._sound_envelope(xs, [12,0,12], [65]*3, 200, 77))

    def test_light_sound_preserves_coloured_rim_and_distant_art(self):
        patch = np.full((140,250,3), (44,44,54), np.uint8)
        patch[:7,::2] = (100,170,110)
        for x in (23,94,165):
            r.cv2.ellipse(patch,(x+25,70),(21,43),0,0,360,(96,26,48),16)
            r.cv2.ellipse(patch,(x+25,70),(21,43),0,0,360,(250,250,250),10)
        group = dict(kind="free",text="BZZT",box=(0,0,250,140),thickness=24)
        image = Image.fromarray(patch)
        result = r.render_ml(image,[group],["\x01भन्न!"],
            pre=(patch,patch.copy(),[("box",group["box"],None,0,0,(44,44,54),24)]))
        pixels = np.asarray(result)
        self.assertGreater(np.all(pixels == (96,26,48),axis=2).sum(),200)
        self.assertGreater(np.all(pixels == (250,250,250),axis=2).sum(),300)
        np.testing.assert_array_equal(pixels[:7],patch[:7])
        self.assertFalse(np.array_equal(pixels,patch))

    def test_contrast_sound_accepts_cut_top_and_rejects_inconsistent_edges(self):
        patch = np.full((140,250,3), 145, np.uint8)
        for x,y in ((32,0),(115,14),(198,26)):
            r.cv2.line(patch,(x,y),(x+8,y+82),(255,)*3,19)
            r.cv2.line(patch,(x,y),(x+8,y+82),(15,)*3,11)
        self.assertIsNotNone(r._outlined_gradient(patch,"धड़ाम!"))
        patch[:,160:][patch[:,160:,0] == 255] = 145
        self.assertIsNone(r._contrast_sound(patch))
        noise = np.random.default_rng(3).integers(0,256,patch.shape,dtype=np.uint8)
        self.assertIsNone(r._contrast_sound(noise))

    def test_outline_repair_preserves_outer_texture(self):
        patch = np.full((140, 240, 3), 85, np.uint8)
        patch[:, ::2] = 110
        for x in (16, 94, 172):
            patch[18:122,x:x+50] = 255
            patch[21:119,x+3:x+47] = 20
        tile = r._outlined_gradient(patch, "टक!")
        self.assertIsNotNone(tile)
        result = np.asarray(tile)
        np.testing.assert_array_equal(result[:10], patch[:10])
        np.testing.assert_array_equal(result[-10:], patch[-10:])
        self.assertFalse(np.array_equal(result, patch))

    def test_gradient_sound_follows_original_slope(self):
        patch = np.full((300,400,3), 45, np.uint8)
        for i in range(4):
            x,y = 32+i*90,24+i*26
            patch[y:y+166,x:x+62] = 255
            patch[y+5:y+161,x+5:x+57] = (50+45*i,50,210-45*i)
        tile = r._outlined_gradient(patch, "टिंग!")
        self.assertIsNotNone(tile)
        ys,xs = np.nonzero(np.asarray(tile).max(axis=2)>125)
        self.assertGreater(np.ptp(ys), 160)
        self.assertGreater(ys[xs>280].mean(),ys[xs<120].mean()+25)
        self.assertIsNone(r._outlined_gradient(np.zeros_like(patch), "टिंग!"))

    def test_stroke_angle_tracks_rising_letters(self):
        clean = np.full((120, 240, 3), 170, np.uint8)
        patch = clean.copy()
        for x in range(10,230,30):
            y = 90 - x//3
            patch[y:y+18,x:x+12] = 0
        self.assertAlmostEqual(r._stroke_angle(patch, clean, 0), -18, delta=2)
        self.assertEqual(r._stroke_angle(clean, clean, 12), 12)

    def test_sound_rim_touching_gutter(self):
        patch = np.full((100, 180, 3), 120, np.uint8)
        patch[:, :60] = 255
        patch[25:75, 57:121] = 255
        patch[30:70, 62:116] = 0
        cleaned = patch.copy()
        cleaned[30:70, 62:116] = 120
        fixed = r._outlined_sound(patch, cleaned)
        self.assertIsNotNone(fixed)
        self.assertLess(fixed[26:29, 80:100].mean(), 180)
        np.testing.assert_array_equal(fixed[:, :40], patch[:, :40])
        self.assertIsNone(r._outlined_sound(patch, patch))

    def test_blurred_dialogue_uses_local_layer_and_page_coordinates(self):
        im = Image.new("RGB", (500, 3000), "white")
        box = (120, 2500, 380, 2660)
        arr = np.asarray(im)
        pre = arr, arr, [("box", box, None, 0, 0, (255,)*3, 32)]
        rows = {}
        with patch.object(r, "text_blur", return_value=1.5), \
                patch.object(r, "text_layout", return_value=(0, None)), \
                patch.object(Image, "alpha_composite", wraps=Image.alpha_composite) as blend:
            result = r.render_ml(im, [dict(kind="bubble", box=box)], ["क्या हुआ?"], pre, review=rows)
        self.assertEqual(blend.call_args.args[0].size, (260, 160))
        self.assertTrue(rows[0])
        self.assertGreaterEqual(rows[0][0][1], 2500)
        self.assertTrue(np.any(np.asarray(result.crop(box)) != 255))
        self.assertTrue(np.all(np.asarray(result)[:2500] == 255))

    def test_lama_inputs_are_contiguous_without_changing_values(self):
        import inpaint
        src = np.arange(19*21*3, dtype=np.uint8).reshape(19, 21, 3)
        mask = np.zeros((19, 21), np.uint8)
        mask[2:5] = 1
        def model(feed):
            for tensor in feed.values():
                self.assertTrue(tensor.flags.c_contiguous)
            expected = np.pad(src, ((0, 5), (0, 3), (0, 0)), mode="reflect")
            np.testing.assert_array_equal(feed["image"][0], expected.transpose(2, 0, 1).astype(np.float32)/255.)
            return [feed["image"].copy()]
        with patch.object(inpaint, "_run", model):
            np.testing.assert_array_equal(inpaint._run_manga(src, mask), src)

    def test_divider_and_deep_notch_do_not_hide_hindi(self):
        for end in (165, 240):
            mask = r._ellipse_mask(240, 170)
            mask[65:100, :end] = 0
            im = Image.new("RGBA", (260, 190))
            text = "मुझे तुम्हारी बहुत फ़िक्र हो रही थी…"
            self.assertTrue(r.draw_in_mask(ImageDraw.Draw(im), text, mask, 10, 10,
                                           (0, 0, 0), (255, 255, 255), 32))
            allowed = np.zeros((190, 260), bool)
            allowed[10:180, 10:250] = mask
            self.assertFalse(np.asarray(im)[:, :, 3][~allowed].any())
            l, t, right, bottom = im.getbbox()
            self.assertGreaterEqual(bottom-t, 20)
            self.assertGreaterEqual(right-l, 50)

    def test_shaped_fallback_stays_inside_small_box(self):
        im = Image.new("RGBA", (120, 80))
        self.assertTrue(r.draw_in_box(ImageDraw.Draw(im),
                                       "तुम्हें ज़िम्मेदारियाँ सँभालनी होंगी, समझे?",
                                       (20, 15, 100, 45), (0, 0, 0), (255, 255, 255), 20))
        l, t, right, bottom = im.getbbox()
        self.assertTrue(20 <= l < right <= 100 and 15 <= t < bottom <= 45)

    def test_angled_sound_preserves_both_ends(self):
        def edges(draw, text, box, fg):
            x, y, right, bottom = box
            draw.rectangle((x, y, x+7, y+7), fill="red")
            draw.rectangle((right-8, bottom-8, right-1, bottom-1), fill="blue")
            return True
        self.assertTrue(r.is_sfx("\x01धड़ाम धड़ाम धड़ाम!"))
        for angle in (-35, 35):
            im = Image.new("RGB", (200, 90), "white")
            with patch.object(r, "draw_sfx", edges):
                self.assertTrue(r._angled_sound(im, "धड़ाम!", (5, 10, 185, 60), None, angle, 0))
            pixels = np.array(im)
            self.assertTrue((pixels[:, :, 0] < 100).any())
            self.assertTrue((pixels[:, :, 2] < 100).any())
            pixels[10:60, 5:185] = 255
            self.assertTrue((pixels == 255).all())

    def test_saved_hug_panel_keeps_collar_out_of_erase_mask(self):
        import inpaint
        with Image.open(Path(__file__).resolve().parents[1] / "docs" / "sfx-hug-in.png") as im:
            pixels = np.array(im.convert("RGB"))
        crop = (674, 442, 867, 521)
        allowed = inpaint.artwork_limits(pixels, crop, (690, 448, 851, 515))
        mask = inpaint.content_mask(pixels, crop) & allowed
        self.assertFalse(mask[:, :10].any())
        letters = pixels[455:506, 710:848].max(axis=2) < 60
        self.assertGreater(letters.sum(), 500)
        self.assertTrue(mask[13:64, 36:174][letters].all())

    def test_artwork_limits_preserve_crossing_lines_on_gradient(self):
        import inpaint
        arr = np.empty((90, 150, 3), dtype=np.uint8)
        arr[:] = np.linspace(80, 170, 150, dtype=np.uint8)[None, :, None]
        arr[20:23] = 0
        arr[:, 110:112] = 255
        arr[35:53, 45:50] = 0
        arr[35:53, 65:70] = 255
        allowed = inpaint.artwork_limits(arr, (0, 0, 150, 90), (20, 12, 130, 78))
        self.assertFalse(allowed[20:23].any())
        self.assertFalse(allowed[:, 110:112].any())
        self.assertFalse(allowed[:, :15].any())
        self.assertTrue(allowed[35:53, 45:70].all())

    def test_second_pass_cannot_repaint_artwork(self):
        import inpaint
        pixels = np.full((100, 180, 3), 140, dtype=np.uint8)
        pixels[45:48] = 0
        pixels[49:63, 65:70] = 0
        group = {"box": (30, 20, 150, 80), "kind": "free", "thickness": 12}
        calls = []

        def broad_mask(arr, box, **kwargs):
            x, y, right, bottom = box
            return np.ones((bottom-y, right-x), dtype=np.uint8)

        def paint(arr, mask, box):
            calls.append(mask.copy())
            arr[mask != 0] = 200

        with patch.object(r, "_is_flat", return_value=False), \
                patch.object(inpaint, "content_mask", broad_mask), \
                patch.object(inpaint, "letter_mask", broad_mask), \
                patch.object(inpaint, "inpaint_region", paint):
            _, erased, _ = r.erase_ml(Image.fromarray(pixels), [group])
        self.assertEqual(len(calls), 2)
        for mask in calls:
            self.assertFalse(mask[45:48].any())
            self.assertFalse(mask[:, :27].any())
            self.assertTrue(mask[49:63, 65:70].all())
        np.testing.assert_array_equal(erased[45:48], pixels[45:48])

    def test_unequal_rows_and_phrase_breaks(self):
        draw = ImageDraw.Draw(Image.new("RGB", (300, 160)))
        font = r.get_font(20)
        words = ["क्षेत्र"] * 6
        cap = lambda n: draw.textlength(" ".join(words[:n]), font=font) + 2
        lines = r._oval_lines(draw, words, font, 3, {}, [cap(1), cap(2), cap(3)])
        self.assertEqual([len(line.split()) for line in lines], [1, 2, 3])
        self.assertIsNone(r._oval_lines(draw, words, font, 3, {}, [1, 2, 3]))
        words = "तुम आज घर में रहो".split()
        lines = r._oval_lines(draw, words, font, 2, {}, [180, 180])
        self.assertEqual(" ".join(lines), " ".join(words))
        self.assertFalse(lines[-1].startswith("में "))

    def test_asymmetric_rows_stay_inside_ink_area(self):
        mask = np.zeros((180, 260), dtype=bool)
        mask[4:60, 84:176] = True
        mask[60:120, 40:220] = True
        mask[120:176, 10:250] = True
        im = Image.new("RGBA", (260, 180))
        draw = ImageDraw.Draw(im)
        text = "मुझे अभी तुम्हारे साथ घर जाना है।"
        with patch.object(draw, "text", wraps=draw.text) as paint:
            self.assertTrue(r._typeset(draw, text, mask, 0, 0, 260, 180,
                                       (0, 0, 0), (255, 255, 255), 32))
        self.assertEqual(" ".join(call.args[1] for call in paint.call_args_list), text)
        self.assertFalse(np.asarray(im)[:, :, 3][~mask].any())

    def test_letter_mask_preserves_art_and_finds_both_ink_colours(self):
        import inpaint
        pixels = np.full((100, 120, 3), 128, dtype=np.uint8)
        pixels[5:9, 5:9] = 0
        pixels[15:20, 40:44] = 255
        pixels[30:33, 12:17] = 0  # exactly 15 pixels: below the ink threshold
        pixels[50:95, 50:110] = 255  # artwork
        expected = np.zeros((100, 120), dtype=np.uint8)
        expected[5:9, 5:9] = 1
        expected[15:20, 40:44] = 1
        np.testing.assert_array_equal(
            inpaint.letter_mask(pixels, (0, 0, 120, 100), grow=0), expected)

    def test_oval_wrap_uses_middle_and_preserves_words(self):
        draw = ImageDraw.Draw(Image.new("RGB", (200, 160)))
        words = ["क्षेत्र"] * 7
        lines = r._oval_lines(draw, words, r.get_font(20), 3, {})
        self.assertEqual([len(line.split()) for line in lines], [2, 3, 2])
        self.assertEqual(" ".join(lines), " ".join(words))

    def test_irregular_mask_preserves_marks_and_blank_regions(self):
        mask = r._ellipse_mask(230, 165, .02).astype(np.uint8)
        mask[15:55, :75] = 0
        mask[95:130, 165:] = 0
        text = "तुम्हें यहाँ देखकर मुझे बहुत खुशी हुई!"
        images = []
        for level in (1, 255):
            im = Image.new("RGBA", (230, 165))
            draw = ImageDraw.Draw(im)
            with patch.object(draw, "text", wraps=draw.text) as paint:
                self.assertTrue(r.draw_in_mask(draw, text, mask * level, 0, 0,
                                               (0, 0, 0), (255, 255, 255), 32, (90, 65, 140, 100)))
                self.assertEqual(" ".join(call.args[1] for call in paint.call_args_list), text)
            self.assertFalse(np.asarray(im)[:, :, 3][mask == 0].any())
            images.append(im.tobytes())
        self.assertEqual(*images)

    def test_mask_hole_and_edges(self):
        for w, h, text in [(220, 135, "तुम यहाँ क्या कर रहे हो?!"),
                           (85, 110, "ज़िम्मेदारियाँ"),
                           (115, 75, "मुझे तुम्हारी बहुत फ़िक्र हो रही थी…")]:
            mask = r._ellipse_mask(w, h)
            mask[10:25, w//2:w//2+10] = 0
            im = Image.new("RGB", (w, h), "white")
            self.assertTrue(r.draw_in_mask(ImageDraw.Draw(im), text, mask, 0, 0,
                                           (0, 0, 0), (255, 255, 255), 30))
            ink = np.any(np.asarray(im) != 255, axis=2)
            self.assertTrue(ink.any())
            self.assertFalse(ink[mask == 0].any())

    def test_small_box_and_sfx(self):
        for sfx, text in [(True, "धड़ाम!"), (False, "अविश्वसनीय! इतनी जल्दी कैसे?")]:
            im = Image.new("RGBA", (140, 80))
            draw = ImageDraw.Draw(im)
            box = (10, 10, 95, 40)
            red = (200, 20, 20)
            if sfx:
                self.assertTrue(r.draw_sfx(draw, text, box, red))
                self.assertTrue(np.any(np.all(np.asarray(im)[:, :, :3] == red, axis=2)))
            else:
                self.assertTrue(r.draw_in_box(draw, text, box, red, (255, 255, 255), 30))
            x, y, x1, y1 = im.getbbox()
            self.assertTrue(x >= 10 and y >= 10 and x1 <= 95 and y1 <= 40)

    def test_parallel_styles(self):
        barrier = threading.Barrier(2)
        def check(style):
            token = r._style.set(style)
            try:
                barrier.wait(timeout=5)
                return Path(r.get_font(20).path).name
            finally:
                r._style.reset(token)
        with ThreadPoolExecutor(max_workers=2) as pool:
            fonts = list(pool.map(check, ["thought", "narration"]))
        self.assertEqual(fonts, ["Kalam-Regular.ttf", "Hind-Medium.ttf"])

    def test_blank_translation_preserves_page(self):
        im = Image.new("RGB", (100, 100), "red")
        self.assertEqual(r.render_ml(im, [{}], [""]).tobytes(), im.tobytes())

    def test_tilted_sfx_preserves_outside_pixels(self):
        im = Image.new("RGB", (210, 130), "white")
        box = (30, 25, 180, 105)
        plans = [("box", box, None, 0, 0, (255, 255, 255), 28)]
        pre = np.array(im), np.array(im), plans
        with patch.object(r, "text_layout", return_value=(15, None)), \
                patch.object(r, "text_blur", return_value=1.0):
            result = r.render_ml(im, [{"box": box}], ["\x01धड़ाम!"], pre)
        ink = np.any(np.array(result) != 255, axis=2)
        self.assertTrue(ink.any())
        ink[25:105, 30:180] = False
        self.assertFalse(ink.any())

    def test_unrelated_mark_survives_cleanup(self):
        im = Image.new("RGB", (250, 180), "white")
        d = ImageDraw.Draw(im)
        d.ellipse((10, 10, 240, 170), outline="black", width=3)
        d.ellipse((65, 86, 69, 90), fill="black")
        d.text((90, 70), "HELLO", fill="black", font=r.get_font(20))
        group = {"box": (90, 70, 160, 110), "bbox": (10, 10, 241, 171),
                 "kind": "bubble", "thickness": 25}
        _, arr, _ = r.erase_ml(im, [group])
        self.assertEqual(tuple(arr[88, 67]), (0, 0, 0))

    def test_punctuation(self):
        im = Image.new("RGB", (120, 80))
        lines = r.balanced_wrap(ImageDraw.Draw(im), "रुको ! अभी नहीं ।", r.get_font(18), 58)
        self.assertEqual(" ".join(lines), "रुको! अभी नहीं।")
