"""Tests for the API keys page (keys.py, set_api_key.py and the brain's live reload). No real keys and no internet:
a small server on this computer plays the AI company."""

import http.server
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]

import brain         # noqa: E402
import config        # noqa: E402
import keys          # noqa: E402
import set_api_key   # noqa: E402

GOOD = "sk-good-key-1234"


class Company(http.server.BaseHTTPRequestHandler):
    asked = []

    def log_message(self, *args):
        pass

    def answer(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/open") or GOOD in (self.headers.get("Authorization", "")[7:], self.headers.get("x-api-key")):
            return self.answer(200, {"data": [{"id": "model-a"}]})
        self.answer(401, {"error": "bad key"})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Company.asked.append(payload)
        key = self.headers.get("Authorization", "")
        if key == "Bearer broke":
            return self.answer(402, {"error": "no credit"})
        if key != "Bearer " + GOOD:
            return self.answer(401, {"error": "bad key"})
        if "temperature" in payload:
            return self.answer(400, {"error": "invalid temperature: only 1 is allowed for this model"})
        self.answer(200, {"choices": [{"message": {"content": "OK"}}]})


class KeysTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Company)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.folder = Path(tempfile.mkdtemp())
        shutil.copy(ROOT / "config.py", self.folder / "config.py")
        fake = {n: (v[0], self.url + ("/open" if n in set_api_key.ASK_TO_CHECK else ""), *v[2:]) if v[2] and n != "custom" else v
                for n, v in brain.PROVIDERS.items()}
        for patch in (mock.patch.object(set_api_key, "ENV_FILE", self.folder / ".env"),
                      mock.patch.object(set_api_key, "CONFIG_FILE", self.folder / "config.py"),
                      mock.patch.object(brain, "KEY_STATUS_FILE", self.folder / "status.json"),
                      mock.patch.object(brain, "local_running", lambda name: name not in brain.LOCAL_PROVIDERS),
                      mock.patch.dict(brain.PROVIDERS, fake), mock.patch.dict(os.environ, {"PATH": os.environ.get("PATH", "")}, clear=True),
                      mock.patch.multiple(config, BRAIN="gemini", BRAIN_MODEL="auto", CUSTOM_BASE_URL="", CUSTOM_MODEL="", create=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        brain._model_cache.clear()
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def env(self):
        path = self.folder / ".env"
        return path.read_text() if path.exists() else ""

    def test_every_provider_can_be_added_and_bad_keys_are_refused(self):
        for name, info in brain.PROVIDERS.items():
            if name == "custom" or name in brain.LOCAL_PROVIDERS:
                continue
            with self.subTest(name):
                with self.assertRaisesRegex(keys.KeyProblem, "didn't accept"):
                    keys.save(name, "wrong-key")
                self.assertNotIn(info[2] + "=", self.env())
                keys.save(name, GOOD)
                self.assertIn(f"{info[2]}={GOOD}", self.env())
                self.assertEqual(brain.provider_keys(name), [GOOD])

    def test_the_page_never_gets_a_whole_key(self):
        keys.save("groq", GOOD)
        shown = json.dumps(keys.overview())
        self.assertNotIn(GOOD, shown)
        self.assertIn('"end": "1234"', shown)

    def test_a_key_without_credit_is_saved_with_a_note(self):
        self.assertIn("no credit", keys.save("openrouter", "broke"))

    def test_remove_one_of_two(self):
        keys.save("groq", GOOD)
        with mock.patch.object(set_api_key, "check_key", lambda *a: ([], "", "")):
            keys.save("groq", "second-key-99887766")
        keys.remove("groq", keys.key_id("groq", GOOD))
        self.assertEqual(brain.provider_keys("groq"), ["second-key-99887766"])
        self.assertNotIn(GOOD, self.env())

    def test_own_server_needs_no_key_and_keeps_its_model(self):
        for bad in ("localhost", "file:///etc", 'http://x" + evil'):
            with self.assertRaises(keys.KeyProblem):
                keys.save("custom", "", bad)
        keys.save("custom", "", self.url + "/open/", "my-model")
        self.assertIn({"provider": "custom", "key": "none", "number": 1, "count": 1}, brain.key_pool())
        self.assertEqual(brain.pick_chat_model((), "custom"), "my-model")
        self.assertIn(f'CUSTOM_BASE_URL = "{self.url}/open"', (self.folder / "config.py").read_text())
        keys.remove("custom", "server")
        self.assertFalse(brain.can_think())

    def test_main_brain_changes_and_forgets_the_old_model(self):
        config.BRAIN_MODEL = "gemini-pro"
        with self.assertRaises(keys.KeyProblem):
            keys.make_main("openai")
        keys.save("openai", GOOD)
        keys.make_main("openai")
        text = (self.folder / "config.py").read_text()
        self.assertRegex(text, r'(?m)^BRAIN = "openai"')
        self.assertRegex(text, r'(?m)^BRAIN_MODEL = "auto"')

    def test_first_run_without_keys_shows_the_guide(self):
        self.assertFalse(brain.can_think())
        keys.save("gemini", GOOD)
        self.assertTrue(brain.can_think())

    def test_new_keys_work_without_a_restart(self):
        keys.save("gemini", GOOD)
        thinking = brain.make_brain()
        self.assertEqual(thinking.provider, "gemini")
        keys.save("openai", GOOD)
        keys.make_main("openai")
        thinking.reload_keys("openai")
        self.assertEqual(thinking.provider, "openai")
        keys.remove("openai", keys.key_id("openai", GOOD))
        thinking.reload_keys("openai")
        self.assertEqual(thinking.provider, "gemini")

    def test_a_model_with_its_own_temperature(self):
        keys.save("gemini", GOOD)
        thinking = brain.make_brain()
        self.assertEqual(thinking._post({"temperature": 0.6, "messages": []})["choices"][0]["message"]["content"], "OK")
        self.assertNotIn("temperature", Company.asked[-1])

    def test_the_script_finds_the_same_list(self):
        self.assertEqual(list(set_api_key.load_providers()), list(brain.PROVIDERS))


joel = None
try:
    with redirect_stdout(io.StringIO()):
        joel = importlib.import_module("joel")
except ImportError:
    pass


@unittest.skipIf(joel is None, "needs SpeechRecognition and numpy")
class WindowTest(KeysTest):
    test_every_provider_can_be_added_and_bad_keys_are_refused = None  # once is enough

    def test_buttons_report_back(self):
        app, sent = joel.Joel.__new__(joel.Joel), []
        app.brain, app.ears = None, None
        app.emit = lambda kind, value: sent.append((kind, value))
        app.hud_action("key_save", {"text": {"id": "groq", "key": "nope"}})
        self.assertIn("didn't accept", sent[-1][1]["error"])
        app.hud_action("key_save", {"text": {"id": "groq", "key": GOOD}})
        kinds = dict(sent)
        self.assertEqual(kinds["key_result"]["said"], "Groq is ready.")
        self.assertTrue(next(p for p in kinds["keys"] if p["id"] == "groq")["ready"])
        self.assertNotIn(GOOD, json.dumps(sent, default=str))


if __name__ == "__main__":
    unittest.main()
