"""Offline dialogue and memory checks using synthetic series."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import llm


class DialogueTests(unittest.TestCase):
    def test_page_quality_only_retries_unrelated_duplicates_and_copied_clauses(self):
        groups = [dict(kind="bubble", text=s) for s in (
            "Leave the house before the moon rises", "My father taught me to fight",
            "Please come back home right now", "Are you okay?")]
        same = "आज मुझे घर जाना होगा।"
        lines = [same, same, "प्लीज़ come back home right now", "तुम ठीक हो?"]
        self.assertEqual(set(llm._page_issues(groups, lines)), {0,1,2})
        self.assertFalse(llm._page_issues([groups[0]]*2, [same]*2))
        self.assertFalse(llm._page_issues(groups[:2], ["हाँ!", "हाँ!"]))
        self.assertFalse(llm._page_issues(groups[:1], ["आज का प्लान OK है।"]))
        corrected = ["चाँद निकलने से पहले घर छोड़ दो।", "पापा ने मुझे लड़ना सिखाया।", "अभी घर वापस आओ।"]
        with patch.object(llm, "translate_pages", return_value=([corrected], "test")) as retry:
            result = llm._reask_missing([(None, groups)], groups, lines, "en", "", False)
            self.assertEqual(result, corrected + lines[3:])
            retry.assert_called_once()
            self.assertEqual(len(retry.call_args.args[0][0][1]), 3)
        with patch.object(llm, "translate_pages", return_value=([corrected[1:]], "test")):
            self.assertEqual(llm._reask_missing([(None, groups)], groups, lines, "en", "", False), lines)

    def test_blank_ocr_requires_visual_evidence_and_vision(self):
        from PIL import ImageDraw
        im = Image.new("RGB", (120, 54), "white")
        group = dict(kind="bubble", text="", box=(0,0,120,54))
        self.assertFalse(llm._visible_letters(im, group))
        draw = ImageDraw.Draw(im)
        for x in (15, 45, 75):
            draw.line([(x,12),(x,40),(x+15,40)], fill="black", width=4)
        self.assertTrue(llm._visible_letters(im, group))
        with patch.object(llm, "translate_pages", return_value=([["रुको!"]], "test")) as retry:
            args = ([(im,[group])], [group], [""], "en", "", False)
            self.assertEqual(llm._reask_missing(*args), [""])
            retry.assert_not_called()
            self.assertEqual(llm._reask_missing(*args, vision=True), ["रुको!"])
        self.assertTrue(llm._corrupt_output(dict(group, text="Please help!"), "[OCR failed]"))

    def test_spoken_turns_preserve_intent_and_pauses(self):
        def spoken(source, line="", previous="", kind="bubble"):
            return llm._spoken_english(dict(text=source, kind=kind), line, {}, previous)
        self.assertEqual(spoken("Ah."), "आह।")
        self.assertEqual(spoken("Uh.….", ""), "अं…")
        self.assertEqual(spoken("Ah.", "ओह।"), "ओह।")
        self.assertEqual(spoken("Ah.", kind="free"), "")
        self.assertEqual(spoken("Very well.", "बहुत अच्छी तरह से", "Wait here."), "ठीक है")
        for previous in ("How well can you swim?", ""):
            self.assertEqual(spoken("Very well.", "बहुत अच्छी तरह से", previous), "बहुत अच्छी तरह से")
        groups = [dict(kind="bubble", text=t) for t in ("Want coffee?", "I'm good.")]
        self.assertEqual(llm._reply_context(groups, 1, [], 2), {"question_id": 1})

    def test_vowel_variants_require_source_and_known_spelling(self):
        names = {"Juheon Suh": "जूहेओन सुह"}
        def fix(source, line):
            return llm._spoken_english(dict(kind="bubble", text=source), line, names)
        self.assertEqual(fix("Jooheon Suh!", "जूहोन सुह!"), "जूहेओन सुह!")
        self.assertEqual(fix("Jooheon?", "जूहियन?"), "जूहेओन?")
        self.assertEqual(fix("Jooheon!", "जूहिओन!"), "जूहेओन!")
        self.assertEqual(fix("Someone!", "जूहिओन!"), "जूहिओन!")
        names["Other"] = "जूहिओन"
        self.assertEqual(fix("Jooheon!", "जूहिओन!"), "जूहिओन!")

    def test_voice_samples_follow_the_pair_and_current_address(self):
        info = {"speaker": "Mira", "listener": "Raj"}
        line = "आपके पास थोड़ा टाइम है?"
        groups = [{"text": "Do you have a minute?", "kind": "bubble"}]
        samples = llm._voice_samples(groups, [line], {1: info})
        pair = "mira -> raj"
        self.assertEqual(samples, {pair: ["आप", line]})
        llm.update_memory("a", None, [["Source", line]], chapter="1",
                          addresses={pair: "आप"}, voices=samples)
        self.assertFalse(llm._voice_examples(llm.get_memory("a", "1")))
        memory = llm.get_memory("a", "2", "1")
        self.assertEqual(llm._voice_examples(memory), {pair: line})
        self.assertFalse(llm._voice_examples(llm.get_memory("other", "2", "1")))
        pages = [((100, 100), [dict(text="I'm fine...", box=(1, 2, 50, 40))])]
        prompt = llm.build_prompt(pages, "en", memory, False)
        self.assertIn("hiding pain", prompt)
        self.assertIn('"mira -> raj": "' + line + '"', prompt)
        llm.update_memory("a", None, [], chapter="2", previous="1",
                          addresses={pair: "तुम"})
        self.assertFalse(llm._voice_examples(llm.get_memory("a", "3", "2")))

    def test_voice_excludes_emotional_lines_and_caps_context(self):
        pair = {"speaker": "Mira", "listener": "Raj"}
        for style in ("shout", "whisper", "thought", "scary", "narration", "elegant"):
            self.assertFalse(llm._voice_samples([{}], ["तुम कहाँ जा रहे हो?"], {1: dict(pair, style=style)}))
        for line in ("तुम कहाँ जा रहे हो!", "तुम कहाँ जा रहे हो...", "आप और तुम दोनों"):
            self.assertFalse(llm._voice_samples([{}], [line], {1: pair}))
        forms = {f"friend{i} -> raj": "तुम" for i in range(15)}
        samples = {key: ["तुम", f"तुम {i} दिन बाद आओगे?"] for i, key in enumerate(forms)}
        llm.update_memory("a", None, [], chapter="1", addresses=forms, voices=samples)
        memory = llm.get_memory("a", "2", "1")
        self.assertEqual(len(memory["voices"]), 12)
        self.assertEqual(len(llm._voice_examples(memory)), 3)

    def test_saved_participants_link_scripts_without_guessing(self):
        llm.update_memory("a", {"Mira": {"g": "f", "hi": "मीरा"},
                                "Raj": {"hi": "राज"}}, [])
        llm.update_memory("a", {"Mira-san": {"hi": "मिरा"}}, [])
        memory = llm.get_memory("a")
        memory["addresses"] = {"मीरा -> राज": "आप"}
        line = {1: {"speaker": "मिरा", "listener": "राज"}}
        info = llm._resolve_participants(line, memory)[1]
        self.assertEqual(info, {"speaker": "Mira", "listener": "Raj"})
        self.assertEqual(memory["addresses"], {"mira -> raj": "आप"})
        self.assertIn("female", llm._review_reason({"text": "I can go"}, "मैं जा सकता हूँ।",
                                                 info, {"mira": "f"}))
        self.assertFalse(llm._review_reason({"text": "I can go"}, "मैं जा सकती हूँ।",
                                            info, {"mira": "f"}))
        memory["names"]["Meera"] = "मीरा"
        self.assertEqual(llm._resolve_participants(line, memory)[1]["speaker"], "मिरा")
        self.assertEqual(llm._resolve_participants(line, llm.get_memory("b")), line)

    def test_active_characters_survive_memory_rotation(self):
        llm.update_memory("a", {f"hero{i}": {"g": "f", "hi": f"नाम{i}"} for i in range(40)}, [])
        llm.update_memory("a", {"hero0": {"g": "m", "hi": "नाम0"},
                                "new": {"g": "m", "hi": "नया"}}, [])
        memory = llm.get_memory("a")
        self.assertEqual(memory["characters"]["hero0"], "f")
        self.assertIn("hero0", memory["names"])
        self.assertNotIn("hero1", memory["characters"])

    def test_spoken_phrases_keep_punctuation_and_style(self):
        line = "मेरे पास पर्याप्त समय नहीं है...!"
        self.assertEqual(llm.fix_names(line, "a"), "मेरे पास इतना टाइम नहीं है...!")
        self.assertEqual(llm.fix_names(line, "a", "narration"), line)
        self.assertEqual(llm.fix_names("मुझे यहाँ से निकलने हेतु कोई उपाय करना होगा।", "a"),
                         "मुझे यहाँ से निकलने का कोई रास्ता ढूँढना होगा।")

    def test_imported_history_survives_next_save_with_bounded_prompt(self):
        llm._memory["a"] = dict(extended_history=True, recent=[],
                                chapters={str(i): {} for i in range(20)},
                                characters={f"Hero{i}": "f" for i in range(70)})
        llm.update_memory("a", None, [], chapter="21", terms={str(i): "नाम" for i in range(150)})
        memory = llm.get_memory("a", "21")
        self.assertEqual(len(memory["characters"]), 70)
        self.assertEqual(len(memory["terms"]), 150)
        self.assertIn("0", llm._memory["a"]["chapters"])
        prompt = llm.build_prompt([((100, 100), [dict(text="Hero0!", box=(1, 1, 60, 60))])],
                                  "en", memory, False)
        self.assertIn("Hero0 (female)", prompt)
        self.assertNotIn("Hero2 (female)", prompt)

    def test_meaning_hints_are_selective(self):
        import json
        lines = ["Break a leg!", "Break a leg off the chair.", "Yeah, right...", "Great!",
                 "It's not that I don't trust you.", "I couldn’t help but laugh.",
                 "I would have stayed if you had asked.", "I can help you."]
        groups = [dict(text=t, kind="bubble", box=(0, 0, 50, 50)) for t in lines]
        groups.extend(dict(groups[0], kind=k) for k in ("free", "sfx"))
        def targets(lang):
            prompt = llm.build_prompt([((100, 100), groups)], lang,
                                      {"characters": {}, "recent": []}, False)
            return json.loads(next(s for s in prompt.splitlines() if s.startswith('[{"id"')))
        items = targets("en")
        self.assertEqual([t["id"] for t in items if "possible_meaning" in t], [1, 3, 4, 5, 6, 7])
        self.assertIn("performance", items[0]["possible_meaning"])
        self.assertIn("fight", items[0]["possible_meaning"])
        self.assertEqual(items[4]["text"], lines[4])
        self.assertFalse(any("possible_meaning" in t for t in targets("ko")))

    def test_idiom_review_preserves_literal_scenes_and_style(self):
        groups = [{"text": "I’ve got your back!"}, {"text": "It's a piece of cake."}]
        first = ["मेरे पास तुम्हारी पीठ है।", "ये केक का टुकड़ा है।"]
        with patch.object(llm, "translate_pages", return_value=([["मैं तुम्हारे साथ हूँ!"]], "mock")) as retry:
            out = llm._reask_missing([(None, groups)], groups, first, "en", "", False,
                                     by_id={1: {"style": "shout"}})
        retry.assert_called_once()
        targets = retry.call_args.args[0][0][1]
        self.assertEqual([t["text"] for t in targets], [groups[0]["text"]])
        self.assertEqual(out, [llm.style_mark("shout") + "मैं तुम्हारे साथ हूँ!", first[1]])
        self.assertFalse(llm._review_reason(groups[0], first[0], {"sfx": True}, {}))

    def test_question_links_use_batch_ids_and_never_link_retry_targets(self):
        import json
        def page(*lines):
            return (100, 100), [dict(text=t, kind="bubble", box=(1, 1, 90, 90)) for t in lines]
        pages = [page("Do you remember?"), page("I do.", "Do you trust me?", "I do!")]
        memory = {"characters": {}, "recent": []}
        def targets():
            prompt = llm.build_prompt(pages, "en", memory, False)
            return json.loads(next(s for s in prompt.splitlines() if s.startswith('[{"id"')))
        items = targets()
        self.assertNotIn("conversation", items[1])
        self.assertEqual(items[3]["conversation"], {"question_id": 3})
        memory["retry_context"] = {}
        self.assertTrue(all("conversation" not in t for t in targets()))

    def test_first_reply_uses_only_last_spoken_question(self):
        groups = [dict(text="I don’t.", kind="bubble")]
        recent = [["[Raj -> Mira] Do you remember?", "याद है?"]]
        ctx = llm._reply_context(groups, 0, recent, 1)
        self.assertEqual(ctx["previous_question"]["hi"], "याद है?")
        for source in ("[Raj, thought] Do you remember?", "[narration] Why?", "Okay.", "€?"):
            self.assertFalse(llm._reply_context(groups, 0, recent + [[source, "क्या?"]], 1))
        self.assertFalse(llm._reply_context([dict(text="Right", kind="free")], 0, recent, 1))
        with patch.object(llm, "translate_pages", return_value=None) as retry:
            llm._reask_missing([(None, groups)], groups, [""], "en", "", False, recent=recent)
        self.assertEqual(retry.call_args.kwargs["_retry_context"][1], ctx)

    def test_address_retry_keeps_direction_and_whisper(self):
        groups = [{"text": "Are you okay?"}, {"text": "Can you hear me?"}]
        turns = {1: dict(speaker="Mira", listener="Raj", style="whisper"),
                 2: dict(speaker="Raj", listener="Mira")}
        known = {"mira -> raj": "आप", "raj -> mira": "तुम"}
        lines = ["तुम ठीक हो?", "तुम मुझे सुन सकते हो?"]
        with patch.object(llm, "translate_pages", return_value=([["आप ठीक हैं ना?"]], "mock")) as retry:
            result = llm._reask_missing([(None, groups)], groups, lines, "en", "", False,
                                        by_id=turns, addresses=known)
        retry.assert_called_once()
        targets = retry.call_args.args[0][0][1]
        self.assertEqual(len(targets), 1)
        self.assertIn("आप", targets[0]["_review"])
        self.assertEqual(result, [llm.style_mark("whisper") + "आप ठीक हैं ना?", lines[1]])

    def test_address_change_needs_two_neutral_turns(self):
        pair = dict(speaker="Mira", listener="Raj")
        known = {"mira -> raj": "आप"}
        self.assertFalse(llm._addresses({1: pair}, ["तुम, तुम्हें पता है?"], known))
        self.assertFalse(llm._addresses({1: pair, 2: dict(pair, style="shout")},
                                        ["तुम ठीक हो?", "तुम रुको!"], known))
        self.assertEqual(llm._addresses({1: pair, 2: pair}, ["तुम ठीक हो?", "तुम रुको।"], known),
                         {"mira -> raj": "तुम"})
        for source, style in [("Are you both okay?", "normal"), ("Are you okay?", "shout"),
                              ("Are you okay?", "thought"), ("Are you okay?", "narration")]:
            self.assertFalse(llm._review_reason({"text": source}, "तुम ठीक हो?",
                                                dict(pair, style=style), {}, known))

    def test_short_reply_retry_gets_context_and_keeps_whisper(self):
        import json
        cfg = {"providers": ["groq"], "groq": {"api_key": "offline"}}
        url = "https://example.org/manga/echo/chapter-2"
        groups = [{"text": text, "box": (1, 2, 50, 80)}
                  for text in ("Can you help?", "Sure.", "Thanks!")]
        first = [{"id": 1, "speaker": "Raj", "listener": "Mira", "hi": "मदद करोगी?"},
                 {"id": 2, "speaker": "Mira", "listener": "Raj", "style": "whisper", "hi": ""},
                 {"id": 3, "speaker": "Raj", "hi": "थैंक्स!"}]
        prompts = []

        def provider(cfg, prompt, *args):
            prompts.append(prompt)
            lines = first if len(prompts) == 1 else [{"id": 1, "hi": "हाँ, ज़रूर।"}]
            return json.dumps({"lines": lines})

        with patch.object(llm, "load_config", return_value=cfg), patch.object(llm, "usage_bump"), \
                patch.dict(llm.PREFS, local=False, groq=True), patch.dict(llm.PROVIDERS, groq=provider):
            pages, _ = llm.translate_pages([(Image.new("RGB", (400, 500)), groups)], "en", url)
        self.assertEqual(len(prompts), 2)
        targets = json.loads(next(line for line in prompts[1].splitlines() if line.startswith('[{"id"')))
        self.assertEqual([t["text"] for t in targets], ["Sure."])
        context = targets[0]["conversation"]
        self.assertEqual(context["before"]["hi"], "मदद करोगी?")
        self.assertEqual(context["before"]["source"], "Can you help?")
        self.assertEqual(context["after"]["source"], "Thanks!")
        self.assertEqual(context["after"]["hi"], "थैंक्स!")
        self.assertEqual(context["listener"], "Raj")
        self.assertEqual(pages[0][1], llm.style_mark("whisper") + "हाँ, ज़रूर।")
        memory = llm.get_memory(llm.series_key(url))
        self.assertEqual(memory["recent"][1], ["[Mira -> Raj, whisper] Sure.", "हाँ, ज़रूर।"])
        self.assertNotIn("retry_context", memory)

    def test_retry_skips_sounds_rejected_lines_and_page_boundaries(self):
        groups = [{"text": "Line"} for _ in range(6)]
        hindi = ["दूसरा पेज", "रुको", llm.SFX_MARK + "धम!", "", "गलत", "अगला पेज"]
        info = {4: {"speaker": "Mira", "listener": "unknown"}}
        context = llm._retry_turn(3, 1, 5, groups, hindi, info, {3, 4})
        self.assertEqual(context, {"speaker": "Mira", "before": {"hi": "रुको"}})
        info[3] = {"style": "narration"}
        self.assertEqual(llm._retry_turn(3, 1, 5, groups, hindi, info, {3, 4}), {"speaker": "Mira"})
        self.assertEqual(llm._turn({"speaker": "Raj", "listener": "Mira", "style": "thought"}),
                         {"speaker": "Raj", "style": "thought"})

    def test_glossary_hints_are_separate_bounded_and_unambiguous(self):
        terms = {"shadow blade": "शैडो ब्लेड", "moon": "चाँद"}
        context = llm._glossary_context
        self.assertEqual(context(terms, ["shadow‑blade in moonlight"], "en"),
                         ({}, {"shadow blade": "शैडो ब्लेड"}))
        self.assertEqual(context(terms, ["shadow blade"], "en"), ({"shadow blade": "शैडो ब्लेड"}, {}))
        self.assertEqual(context(terms, ["shadow", "blade"], "en"), ({},{}))
        self.assertEqual(context({"ドラゴン":"ड्रैगन"}, ["どらごん!"], "ja"), ({},{"ドラゴン":"ड्रैगन"}))
        self.assertEqual(context(dict(terms, **{"shadow-blade":"दूसरा"}), ["shadow‑blade"], "en"), ({},{}))
        many = {f"term{i}": "शब्द" for i in range(16)}
        self.assertEqual(context({**many,**terms}, [" ".join(many)+" shadow-blade"], "en"), (many,{}))

    def test_glossary_round_trip_and_series_isolation(self):
        import json
        cfg = {"providers": ["groq"], "groq": {"api_key": "offline"}}
        url = "https://example.org/manga/sun/chapter-1"
        pages = [(Image.new("RGB", (400, 500)),
                  [{"text": "Use Time Gate!", "box": (2, 2, 20, 20)}])]
        replies = [{"id": 1, "hi": "समय द्वार खोलो!", "terms": {"Time Gate": "समय द्वार"}},
                   {"id": 1, "hi": "समय द्वार खोलो!"}]
        prompts = []

        def provider(cfg, prompt, *args):
            prompts.append(prompt)
            return json.dumps({"lines": [replies.pop(0)]})

        with patch.object(llm, "load_config", return_value=cfg), patch.object(llm, "usage_bump"), \
                patch.dict(llm.PREFS, local=False, groq=True), patch.dict(llm.PROVIDERS, groq=provider):
            expected = ([["समय द्वार खोलो!"]], "groq")
            self.assertEqual(llm.translate_pages(pages, "en", url), expected)
            llm._memory = json.loads(Path(llm.MEMORY_PATH).read_text(encoding="utf8"))
            self.assertEqual(llm.translate_pages(pages, "en", url[:-1]+"2"), expected)
        self.assertIn('"time gate": "समय द्वार"', prompts[1])
        key = llm.series_key(url)
        llm.update_memory(key, None, [], terms={"time gate": "टाइम गेट"})
        self.assertEqual(llm.get_memory(key)["terms"], {"time gate": "समय द्वार"})
        self.assertEqual(llm.get_memory("another")["terms"], {})
        self.assertEqual(llm.fix_names("समय दो।", key), "टाइम दो।")

    def test_terms_require_matching_source_and_output(self):
        info = {"terms": {"Moon": "चंद्र", "Blade": "तलवार", "Ghost": "भूत", "bad": 3}}
        group = {"text": "Moonlight Blade bad"}
        self.assertEqual(llm._line_terms(group, "चंद्र तलवार भूत", info, {}), {"blade": "तलवार"})
        self.assertFalse(llm._line_terms(group, "तलवारें", info, {}))
        self.assertFalse(llm._line_terms(group, llm.SFX_MARK + "तलवार", info, {}))
        llm.update_memory("a", None, [], terms={str(i): "नाम" for i in range(150)})
        self.assertEqual(len(llm.get_memory("a")["terms"]), 128)

    def test_address_survives_silent_chapter(self):
        llm.update_memory("a", None, [], chapter="1", addresses={"mira -> raj": "आप"})
        llm.update_memory("a", None, [], chapter="2", previous="1")
        self.assertEqual(llm.get_memory("a", "3", "2")["addresses"], {"mira -> raj": "आप"})
        llm.update_memory("a", None, [], chapter="3", previous="2", addresses={"mira -> raj": "तुम"})
        self.assertEqual(llm.get_memory("a", "4", "3")["addresses"], {"mira -> raj": "तुम"})
        self.assertEqual(llm.get_memory("a", "2", "1")["addresses"], {"mira -> raj": "आप"})

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        memory = patch.multiple(llm, _memory={}, MEMORY_PATH=str(Path(temp.name) / "memory.json"))
        memory.start()
        self.addCleanup(memory.stop)

    def test_series_identity(self):
        key = lambda path: llm.series_key("https://reader.example/" + path)
        self.assertNotEqual(key("manga/86/chapter-1"), key("manga/87/chapter-1"))
        self.assertEqual(key("manga/86/chapter-1"), key("manga/86/chapter-2"))
        self.assertEqual(key("hero-2-chapter-1"), key("hero-2-chapter-99"))
        self.assertNotEqual(key("view?title_no=21"), key("view?title_no=22"))
        self.assertEqual(key("manga/sun/chapter-2"), "reader.example/manga/sun")

    def test_chapter_resume_and_forward_only_summary(self):
        import json
        urls = [f"https://reader.example/manga/sun/chapter-{i}?utm=1" for i in (9, 10, 11)]
        key = llm.series_key(urls[0])
        a, b, c = map(llm.chapter_key, urls)
        self.assertEqual(a, llm.previous_chapter(urls[1]))
        self.assertNotEqual(llm.chapter_key("/read?chapter=1"), llm.chapter_key("/read?chapter=2"))
        self.assertIsNone(llm.previous_chapter("/read/chapter-2.5"))
        llm.update_memory(key, {"Mira": "f"}, [["Wait", "रुको"]], chapter=a, summary="Arrival")
        llm.update_memory(key, None, [["Go", "जाओ"]], chapter=c, summary="Future")
        llm._memory = json.loads(Path(llm.MEMORY_PATH).read_text(encoding="utf8"))
        current = llm.get_memory(key, b, a)
        self.assertEqual(current["summary"], "Arrival")
        self.assertEqual(current["characters"], {"Mira": "f"})
        self.assertEqual(current["recent"], [])
        self.assertEqual(llm.get_memory(key, a)["recent"], [["Wait", "रुको"]])
        self.assertNotIn("chapters", current)

    def test_directional_address_and_sfx(self):
        speakers = {1: {"speaker":"Mira-san", "listener":"Raj"},
                    2: {"speaker":"Raj", "listener":"Mira"},
                    3: {"speaker":"Mira", "listener":"Raj", "sfx":True}}
        forms = llm._addresses(speakers, ["आप कैसे हैं?", "तुम ठीक हो?", "तू"])
        self.assertEqual(forms, {"mira -> raj":"आप", "raj -> mira":"तुम"})
        llm.update_memory("sun", None, [], chapter="1", addresses=forms)
        self.assertEqual(llm.get_memory("sun", "2", "1")["addresses"], forms)
        self.assertFalse(llm.get_memory("moon", "2", "1")["addresses"])

    def test_busy_chapter_combines_waiting_pages_in_order(self):
        tasks = []
        def submit(fn, *args):
            tasks.append((fn, args))
        with patch.object(llm._pool, "submit", side_effect=submit), patch.object(llm, "_run_batch") as run:
            for n, (language, fast, count) in enumerate([
                    ("en", False, 1), ("en", False, 2), ("en", False, 3), ("en", False, 1),
                    ("ko", False, 1), ("ko", True, 40), ("ko", True, 6)]):
                llm._schedule_batch([dict(url="https://example.org/chapter/1", lang=language,
                                          fast=fast, groups=[{}] * count, index=n)], 2)
            self.assertEqual(len(tasks), 1)
            while tasks:
                fn, args = tasks.pop(0)
                fn(*args)
        self.assertEqual([[j["index"] for j in call.args[0]] for call in run.call_args_list],
                         [[0], [1, 2], [3], [4], [5], [6]])

    def test_same_chapter_jobs_wait_for_prior_completion(self):
        tasks = []
        def submit(fn, *args):
            tasks.append((fn, args))
        with patch.object(llm._pool, "submit", side_effect=submit), patch.object(llm, "_run_batch") as run:
            jobs = [[{"url": f"https://reader.example/manga/sun/chapter-{n}"}] for n in (1, 1, 2)]
            for batch in jobs:
                llm._schedule_batch(batch)
            self.assertEqual(len(tasks), 2)
            while tasks:
                fn, args = tasks.pop(0)
                fn(*args)
            self.assertIs(run.call_args_list[2].args[0], jobs[1])

    def test_honorific_and_gender(self):
        llm.update_memory("a", {"Mira": {"g": "f", "hi": "मीरा"}}, [])
        llm.update_memory("a", {"Mira-san": {"g": "m", "hi": "मिरा"}}, [])
        self.assertEqual(llm.get_memory("a")["characters"], {"Mira": "f"})
        self.assertEqual(llm.fix_names("मिराजी! मिराज और मिरा।", "a"), "मीराजी! मिराज और मीरा।")
        self.assertEqual(llm.fix_names("मिरा", "b"), "मिरा")

    def test_common_words_do_not_count_as_respectful_requests(self):
        from casual import casual
        for formal, spoken in (("यदि तुम्हारे लिए है", "अगर तुम्हारे लिए है"),
                               ("इसलिए प्रतीक्षा करो", "इसलिए इंतज़ार करो"),
                               ("मुझे सहायता चाहिए", "मुझे मदद चाहिए"),
                               ("उसने कई कार्य किए", "उसने कई काम किए")):
            self.assertEqual(casual(formal), spoken)
        for respectful in ("प्रतीक्षा कीजिए", "यदि हो सके तो बैठिए", "यदि हो सके तो जाइए", "आप प्रतीक्षा करें"):
            self.assertEqual(casual(respectful), respectful)

    def test_names_survive_casual_replacements(self):
        llm.update_memory("a", {"Adesh": {"hi": "आदेश"}}, [])
        self.assertEqual(llm.fix_names("यदि आदेश आए तो बताना।", "a"), "अगर आदेश आए तो बताना।")

    def test_everyday_hinglish(self):
        self.assertEqual(llm.fix_names("थोड़ा समय दो।", "a"), "थोड़ा टाइम दो।")
        self.assertEqual(llm.fix_names("चिंता न करें।", "a"), "टेंशन मत लीजिए।")
        for line in ("आपके पास थोड़ा टाइम है?", "प्लीज़, बस एक बार कॉल कर दो..."):
            self.assertEqual(llm.fix_names(line, "a", "whisper"), line)

    def test_register_and_meaning(self):
        for line in ("महाराज से आदेश लेना।", "आप चिंता न करें।", "उत्तर दिशा में जाओ।",
                     "क्षमा कीजिए।", "आपकी सहायता के लिए धन्यवाद।"):
            self.assertEqual(llm.fix_names(line, "a"), line)
        for style in ("whisper", "thought", "narration", "elegant", "scary"):
            self.assertEqual(llm.fix_names("यदि तुम...","a", style), "यदि तुम...")

    def test_inflected_address_and_conflicts(self):
        pair = {"speaker": "मीरा", "listener": "राज"}
        for word, expected in [("आपसे", "आप"), ("आपको", "आप"), ("तुम्हें", "तुम"),
                               ("तुम्हारा", "तुम"), ("तुझसे", "तू"), ("तेरी", "तू")]:
            self.assertEqual(llm._addresses({1: pair}, ["“" + word + "!”"]),
                             {"मीरा -> राज": expected})
        self.assertFalse(llm._addresses({1: pair, 2: pair}, ["तुमसे", "आपको"]))
        for style in ("thought", "narration"):
            self.assertFalse(llm._addresses({1: dict(pair, style=style)}, ["आपको"]))
        self.assertFalse(llm._addresses({1: pair}, ["आपस में तूफान"]))

    def test_voice_context_excludes_sfx(self):
        history = llm._dialogue_history(
            [{"text": "Stay here"}, {"text": "Boom"}],
            [llm.style_mark("whisper") + "यहीं रहो।", llm.SFX_MARK + "धम"],
            {1: {"speaker": "Mira", "style": "whisper"}, 2: {"sfx": True}})
        self.assertEqual(history, [["[Mira, whisper] Stay here", "यहीं रहो।"]])
        llm.update_memory("a", None, history)
        prompt = llm.build_prompt([((400, 500), [{"text": "Wait", "box": (0, 0, 80, 50)}])],
                                  "en", llm.get_memory("a"), True)
        self.assertIn("[Mira, whisper] Stay here => यहीं रहो।", prompt)

    def test_quality_retry_only_suspect_lines(self):
        import json
        cfg = {"providers": ["groq"], "groq": {"api_key": "offline"}}
        url = "https://example.org/manga/86/chapter-1"
        llm.update_memory(llm.series_key(url), {"Mira": {"g": "f", "hi": "मीरा"}}, [])
        groups = [{"text": t, "box": (1, 2, 40, 50)} for t in
                  ("Don't go!", "I am coming", "Call me", "Sorry", "Stop", "Boom")]
        initial = [{"hi": "जाओ!", "style": "shout"},
                   {"hi": "मैं आ रहा हूँ।", "speaker": "मीरा", "gender": "m"},
                   {"hi": "मुझे कॉल करो।"}, {"hi": "मैं क्षमाप्रार्थी हूँ।"},
                   {"hi": "रु�को!"}, {"hi": "धम", "sfx": True}]
        prompts = []

        def provider(cfg, prompt, *args):
            prompts.append(prompt)
            lines = initial if len(prompts) == 1 else [
                {"hi": t} for t in ("मत जाओ!", "मैं आ रही हूँ।", "सॉरी!", "रुको!")]
            return json.dumps({"lines": [dict(line, id=i) for i, line in enumerate(lines, 1)]})

        with patch.object(llm, "load_config", return_value=cfg), patch.object(llm, "usage_bump"), \
                patch.dict(llm.PREFS, local=False, groq=True), patch.dict(llm.PROVIDERS, groq=provider):
            pages, _ = llm.translate_pages([(Image.new("RGB", (400, 500)), groups)], "en", url)
        self.assertEqual(len(prompts), 2)
        self.assertIn("female speaker", prompts[1])
        self.assertIn("negative command", prompts[1])
        self.assertNotIn("Call me", prompts[1])
        self.assertNotIn("Boom", prompts[1])
        self.assertEqual(pages[0], [llm.style_mark("shout") + "मत जाओ!", "मैं आ रही हूँ।",
                                    "मुझे कॉल करो।", "सॉरी!", "रुको!", llm.SFX_MARK + "धम"])
        self.assertTrue(all("_review" not in g for g in groups))

    def test_review_exceptions_and_failed_correction(self):
        for source, line, info in [
                ("Don't stop!", "चलते रहो!", {}),
                ("Sorry", "मैं क्षमाप्रार्थी हूँ।", {"style": "elegant"}),
                ("I'm leaving", "मैं जा रही हूँ।", {"gender": "u"}),
                ("Come", "मैं आ रहा हूँ।", {"gender": "f", "sfx": True}),
                ("I was thinking", "मैं सोच रही थी।", {"gender": "f"})]:
            self.assertFalse(llm._review_reason({"text": source}, line, info, {}))
        groups = [{"text": "Don't go!"}]
        with patch.object(llm, "translate_pages", return_value=([["जाइए!"]], "groq")):
            self.assertEqual(llm._reask_missing([(None, groups)], groups, ["जाओ!"], "en", "", False),
                             [""])

    def test_only_final_dialogue_and_full_scene_reach_memory(self):
        cfg = {"providers": ["groq"], "groq": {"api_key": "offline"}}
        replies = [
            '{"lines":[{"id":1,"speaker":"Mira","hi":"..."}],"summary":"Two friends meet."}',
            '{"lines":[{"id":1,"hi":"रुको!"}],"summary":"Partial retry."}',
        ]
        url = "https://example.org/manga/86/chapter-1"
        pages = [(Image.new("RGB", (400, 500)), [{"text": "Wait", "box": (2, 2, 20, 20)}])]
        with patch.object(llm, "load_config", return_value=cfg), patch.object(llm, "usage_bump"), \
                patch.dict(llm.PREFS, local=False, groq=True), \
                patch.dict(llm.PROVIDERS, groq=lambda *args: replies.pop(0)):
            result = llm.translate_pages(pages, "en", url)
        self.assertEqual(result, ([["रुको!"]], "groq"))
        memory = llm.get_memory(llm.series_key(url))
        self.assertEqual(memory["recent"], [["[Mira] Wait", "रुको!"]])
        self.assertEqual(memory["summary"], "Two friends meet.")
