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
