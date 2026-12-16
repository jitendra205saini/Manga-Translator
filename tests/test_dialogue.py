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

    def test_honorific_and_gender(self):
        llm.update_memory("a", {"Mira": {"g": "f", "hi": "मीरा"}}, [])
        llm.update_memory("a", {"Mira-san": {"g": "m", "hi": "मिरा"}}, [])
        self.assertEqual(llm.get_memory("a")["characters"], {"Mira": "f"})
        self.assertEqual(llm.fix_names("मिराजी! मिराज और मिरा।", "a"), "मीराजी! मिराज और मीरा।")
        self.assertEqual(llm.fix_names("मिरा", "b"), "मिरा")

    def test_names_survive_casual_replacements(self):
        llm.update_memory("a", {"Adesh": {"hi": "आदेश"}}, [])
        self.assertEqual(llm.fix_names("यदि आदेश आए तो बताना।", "a"), "अगर आदेश आए तो बताना।")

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
