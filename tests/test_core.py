"""
Unit tests for JOEL's own logic: the brain helpers (brain.py), the speech clean-up (audio.py), the
"switch to Groq" commands (joel.py), the phone companion's keys (companion.py) and the error log (errlog.py).

They need no microphone, no API keys and no internet. brain.py needs only the standard library; audio.py and
joel.py also need SpeechRecognition and numpy (CI installs those), and their tests are skipped if those are missing.

Run them with:  python -m unittest discover -s tests -v
"""

import importlib
import io
import os
import sys
import time
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]  # code in app/, config.py in the JOEL folder

import brain    # noqa: E402
import config   # noqa: E402
import errlog   # noqa: E402


def optional(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


audio = optional("audio")
namecheck = optional("namecheck")
with redirect_stdout(io.StringIO()):
    joel = optional("joel") if audio else None


def http_error(headers=None):
    return urllib.error.HTTPError("https://example.com", 429, "Too Many Requests", headers or {}, None)


# ============================================================================ KEYS & PROVIDERS
class ProviderKeyTests(unittest.TestCase):
    def test_numbered_and_comma_separated_keys_in_order(self):
        env = {"GROQ_API_KEY": "k1", "GROQ_API_KEY_3": "k3", "GROQ_API_KEY_2": " 'k2a', k2b ", "OTHER": "x"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(brain.provider_keys("groq"), ["k1", "k2a", "k2b", "k3"])

    def test_duplicate_and_blank_keys_are_dropped(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "k1,,k1", "GROQ_API_KEY_2": "k1"}, clear=True):
            self.assertEqual(brain.provider_keys("groq"), ["k1"])

    def test_local_provider_has_no_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(brain.provider_keys("ollama"), [])

    def test_claude_means_anthropic(self):
        with mock.patch.object(config, "BRAIN", "Claude", create=True):
            self.assertEqual(brain.brain_provider(), "anthropic")

    def test_rotation_starts_with_main_brain_and_skips_unknown_names(self):
        with mock.patch.object(config, "BRAIN", "gemini", create=True), \
             mock.patch.object(config, "ROTATE_KEYS", True, create=True), \
             mock.patch.object(config, "BRAIN_ROTATION", ["groq", "claude", "nonsense", "gemini"], create=True):
            self.assertEqual(brain.rotation_providers(), ["gemini", "groq", "anthropic"])

    def test_rotation_off_means_main_brain_only(self):
        with mock.patch.object(config, "BRAIN", "groq", create=True), \
             mock.patch.object(config, "ROTATE_KEYS", False, create=True):
            self.assertEqual(brain.rotation_providers(), ["groq"])

    def test_key_pool_tries_every_key_then_offline_backups(self):
        env = {"GROQ_API_KEY": "g1,g2", "GEMINI_API_KEY": "m1"}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(config, "BRAIN", "groq", create=True), \
             mock.patch.object(config, "ROTATE_KEYS", True, create=True), \
             mock.patch.object(config, "BRAIN_ROTATION", "auto", create=True):
            pool = brain.key_pool()
        self.assertEqual([(s["provider"], s["key"]) for s in pool],
                         [("groq", "g1"), ("groq", "g2"), ("gemini", "m1"), ("ollama", "none"), ("lmstudio", "none")])
        self.assertEqual((pool[1]["number"], pool[1]["count"]), (2, 2))

    def test_local_main_brain_needs_no_key(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(config, "BRAIN", "ollama", create=True), \
             mock.patch.object(config, "ROTATE_KEYS", False, create=True):
            self.assertEqual([(s["provider"], s["key"]) for s in brain.key_pool()], [("ollama", "none")])


# ===================================================================================== MODELS
class ModelChoiceTests(unittest.TestCase):
    def test_chat_model_filter(self):
        self.assertTrue(brain.is_chat_model("llama-3.3-70b-versatile"))
        for model in ("whisper-large-v3", "meta-llama/llama-guard-4-12b", "text-embedding-3-small", "playai-tts"):
            self.assertFalse(brain.is_chat_model(model), model)

    def test_configured_model_is_used_when_available(self):
        with mock.patch.object(brain, "groq_models", return_value=["a", "b"]):
            self.assertEqual(brain.pick_groq_model("b", ["a"], lambda m: True), "b")

    def test_preference_order_when_auto(self):
        with mock.patch.object(brain, "groq_models", return_value=["x", "pref2", "pref1"]):
            self.assertEqual(brain.pick_groq_model("auto", ["pref1", "pref2"], lambda m: True), "pref1")

    def test_avoided_models_are_skipped(self):
        with mock.patch.object(brain, "groq_models", return_value=["pref1", "pref2"]):
            self.assertEqual(brain.pick_groq_model("pref1", ["pref1", "pref2"], lambda m: True, avoid={"pref1"}),
                             "pref2")

    def test_falls_back_to_any_candidate(self):
        with mock.patch.object(brain, "groq_models", return_value=["whisper-x", "new-chat-model"]):
            self.assertEqual(brain.pick_groq_model("auto", ["gone"], brain.is_chat_model), "new-chat-model")

    def test_offline_model_list_uses_first_preference(self):
        with mock.patch.object(brain, "groq_models", return_value=[]):
            self.assertEqual(brain.pick_groq_model("auto", ["pref1", "pref2"], lambda m: True), "pref1")

    def test_backup_providers_use_their_own_model(self):
        with mock.patch.object(config, "BRAIN", "groq", create=True), \
             mock.patch.object(config, "BRAIN_MODEL", "main-model", create=True), \
             mock.patch.object(config, "BACKUP_MODELS", {"gemini": "gemini-x"}, create=True):
            self.assertEqual(brain.configured_model("groq"), "main-model")
            self.assertEqual(brain.configured_model("gemini"), "gemini-x")
            self.assertEqual(brain.configured_model("openai"), "auto")


# ============================================================================ REPLY CLEAN-UP
class ReplyTests(unittest.TestCase):
    def test_thoughts_are_never_spoken(self):
        self.assertEqual(brain.strip_thoughts("<think>secret</think>Hello there."), "Hello there.")
        self.assertEqual(brain.strip_thoughts("Hi. <thought>unfinished"), "Hi. ")
        self.assertEqual(brain.clean_spoken("<thinking>half a note"), "")
        self.assertEqual(brain.clean_spoken("Fine </think>"), "Fine")

    def test_repeated_sentences_are_dropped(self):
        reply = "The library closes early on Saturday evenings. On Saturday evenings the library closes early. Bye."
        self.assertEqual(brain.remove_repeats(reply), "The library closes early on Saturday evenings. Bye.")
        numbers = "Your flight leaves at 7:45 from gate 12. Remember: gate 12, 7:45. Safe travels."
        self.assertEqual(brain.remove_repeats(numbers), "Your flight leaves at 7:45 from gate 12. Safe travels.")
        self.assertEqual(brain.remove_repeats("Done. Done."), "Done.")

    def test_is_repeat(self):
        self.assertFalse(brain.is_repeat("Hello there friend.", []))
        self.assertTrue(brain.is_repeat("Done.", ["Done."]))
        self.assertFalse(brain.is_repeat("Something else entirely here.", ["Done."]))

    def test_history_starts_with_a_user_message(self):
        history = [{"role": "assistant", "content": "x"}, {"role": "tool", "content": "y"},
                   {"role": "user", "content": [{"type": "image"}]}, {"role": "user", "content": "hi"},
                   {"role": "assistant", "content": "hello"}]
        self.assertEqual(brain.trim_history(history), history[3:])
        self.assertEqual(brain.trim_history(history, limit=1), [])

    def test_tool_history_signatures(self):
        call = {"id": "1", "function": {}, "extra_content": {"google": {"thought_signature": "real"}}}
        msgs = [{"role": "assistant", "tool_calls": [call, {"id": "2", "function": {}}]}]
        other = brain.fit_tool_history(msgs, "groq")
        self.assertNotIn("extra_content", other[0]["tool_calls"][0])
        self.assertIn("extra_content", call, "the original history must not be changed")
        self.assertEqual(brain.fit_tool_history(msgs, "gemini")[0]["tool_calls"][0], call)
        unsigned = [{"role": "assistant", "tool_calls": [{"id": "3", "function": {}}]}]
        fixed = brain.fit_tool_history(unsigned, "gemini")[0]["tool_calls"][0]
        self.assertEqual(fixed["extra_content"]["google"]["thought_signature"], brain.SKIP_SIGNATURE)

    def test_tools_for_picks_relevant_groups(self):
        names = {t["name"] for t in brain.tools_for("turn the volume up")}
        self.assertTrue(set(brain.TOOL_GROUPS["always"]) & names)
        self.assertGreater(len(names), len({t["name"] for t in brain.tools_for("xyzzy")}))


class SentenceSplitterTests(unittest.TestCase):
    def split(self, *chunks):
        out = []
        splitter = brain.SentenceSplitter(out.append)
        for chunk in chunks:
            splitter.feed(chunk)
        splitter.flush()
        return out

    def test_streamed_text_becomes_sentences(self):
        self.assertEqual(self.split("The weather is sunny tod", "ay. It will rain tomorrow. Bye"),
                         ["The weather is sunny today.", "It will rain tomorrow.", "Bye"])

    def test_abbreviations_do_not_split(self):
        self.assertEqual(self.split("I spoke to Dr. Smith about it today. Then I left."),
                         ["I spoke to Dr. Smith about it today.", "Then I left."])

    def test_thoughts_inside_a_stream_are_hidden(self):
        self.assertEqual(self.split("<think>plan the ", "answer</think>Here is your answer today. Done."),
                         ["Here is your answer today.", "Done."])


class ColourTests(unittest.TestCase):
    def test_colours(self):
        self.assertEqual(brain.parse_colour("the lagoon theme"), "lagoon")
        self.assertEqual(brain.parse_colour("the iron theme"), "ember")  # old names pick the closest new colour
        self.assertEqual(brain.parse_colour("#ABC"), "#aabbcc")
        self.assertEqual(brain.parse_colour("rgb(255, 0, 16)"), "#ff0010")
        self.assertEqual(brain.parse_colour("aqua colour"), "#00ffff")
        self.assertIsNone(brain.parse_colour("rgb(300, 0, 0)"))
        self.assertIsNone(brain.parse_colour("banana bread"))


class RateLimitTests(unittest.TestCase):
    def test_retry_after_header(self):
        self.assertEqual(brain._retry_after(http_error({"Retry-After": "7"}), ""), 7.0)

    def test_retry_after_in_body(self):
        self.assertEqual(brain._retry_after(http_error(), '{"retryDelay": "12.5s"}'), 12.5)
        self.assertEqual(brain._retry_after(http_error(), "Please try again in 1h2m3.5s."), 3723.5)
        self.assertIsNone(brain._retry_after(http_error(), "no idea"))

    def test_how_long(self):
        self.assertEqual(brain._how_long(30), "30 seconds")
        self.assertEqual(brain._how_long(600), "10 minutes")
        self.assertEqual(brain._how_long(7200), "2 hours")

    def test_token_limit_off_by_default(self):
        with mock.patch.object(config, "DAILY_TOKEN_BUDGET", 0, create=True):
            self.assertIsNone(brain.check_token_limit())

    def test_token_limit_stops_when_set_to_stop(self):
        with mock.patch.object(config, "DAILY_TOKEN_BUDGET", 100, create=True), \
             mock.patch.object(config, "TOKEN_LIMIT_ACTION", "stop", create=True), \
             mock.patch.object(brain.features, "tokens_today", return_value=150), \
             mock.patch.object(brain.features, "load_setting", return_value=None), \
             mock.patch.dict(brain._token_state, {"allowed": None}):
            with self.assertRaises(brain.BrainError):
                brain.check_token_limit()


# ====================================================================================== AUDIO
@unittest.skipUnless(audio, "audio.py needs SpeechRecognition and numpy")
class SpeechCleanupTests(unittest.TestCase):
    def test_whisper_phantoms_are_dropped(self):
        self.assertEqual(audio.clean_transcript("Thank you."), "")
        self.assertEqual(audio.clean_transcript("  Open Spotify "), "open spotify")

    def test_bare_wake_word_needs_confidence(self):
        self.assertEqual(audio.clean_transcript("Joel.", confident=False), "")
        self.assertEqual(audio.clean_transcript("Joel.", confident=True), "joel.")

    def test_confidence_thresholds(self):
        self.assertTrue(audio.is_real_speech(0.1, -0.3))
        self.assertFalse(audio.is_real_speech(0.7, -0.3))
        self.assertFalse(audio.is_real_speech(0.1, -1.5))
        self.assertTrue(audio.very_confident(0.1, -0.3))
        self.assertFalse(audio.very_confident(0.3, -0.3))

    def test_echoed_hint_is_thrown_away(self):
        hint = "Joel, Gemini, Spotify, Obsidian, Harald."
        self.assertEqual(audio.drop_echoed_hint("Gemini Spotify Obsidian Harald", hint, confident=False), "")
        self.assertEqual(audio.drop_echoed_hint("open spotify please now", hint, confident=False),
                         "open spotify please now")
        self.assertEqual(audio.drop_echoed_hint("Gemini Spotify Obsidian Harald", hint, confident=True),
                         "Gemini Spotify Obsidian Harald")

    def test_custom_wake_word(self):
        with mock.patch.object(config, "WAKE_WORD", "Mister Joel", create=True):
            self.assertEqual(audio.wake_words(), ["mister joel", "misterjoel"])
            self.assertEqual(audio.clean_transcript("Mister Joel.", confident=False), "")
        with mock.patch.object(config, "WAKE_WORD", "", create=True):
            self.assertEqual(audio.wake_name(), "Joel")
            self.assertEqual(audio.wake_words(), list(config.WAKE_WORDS))

    def test_wake_word_setting_is_checked(self):
        import prefs
        field = next(f for f in prefs.FIELDS if f["key"] == "WAKE_WORD")
        self.assertEqual(prefs._valid(field, "  Hey   Friday "), "Friday")
        for bad in ("x", "R2D2", "a" * 40):
            with self.assertRaises(ValueError):
                prefs._valid(field, bad)

    def test_rms(self):
        import array
        self.assertEqual(audio.rms(b""), 0.0)
        self.assertAlmostEqual(audio.rms(array.array("h", [1000, -1000] * 50).tobytes()), 1000.0)


# ======================================================================= SWITCHING BRAINS
class FakeBrain:
    pool = [{"provider": "groq"}, {"provider": "gemini"}]

    def provider_status(self):
        return "status"

    def unpin_provider(self):
        return "unpinned"

    def switch_provider(self, name):
        return f"switched to {name}"


@unittest.skipUnless(joel, "joel.py needs SpeechRecognition and numpy")
class BrainCommandTests(unittest.TestCase):
    def test_switching(self):
        fake = FakeBrain()
        self.assertEqual(joel.brain_command(fake, "Joel, switch to Groq please"), "switched to groq")
        self.assertEqual(joel.brain_command(fake, "use Claude"), "switched to anthropic")
        self.assertEqual(joel.brain_command(fake, "which AI are you using?"), "status")
        self.assertEqual(joel.brain_command(fake, "go back to normal"), "unpinned")

    def test_grok_means_groq_unless_you_have_xai(self):
        self.assertEqual(joel.provider_from_words("grok", {"groq"}), "groq")
        self.assertEqual(joel.provider_from_words("grok", {"xai"}), "xai")

    def test_other_commands_are_left_alone(self):
        self.assertIsNone(joel.brain_command(FakeBrain(), "use the calculator"))
        self.assertIsNone(joel.brain_command(object(), "switch to groq"))

    def test_unfinished_commands(self):
        self.assertTrue(joel.looks_unfinished("open the"))
        self.assertTrue(joel.looks_unfinished("remind me to,"))
        self.assertFalse(joel.looks_unfinished("open spotify"))
        self.assertFalse(joel.looks_unfinished("stop"))


# ===================================================================================== ERRLOG
class ErrlogTests(unittest.TestCase):
    def setUp(self):
        errlog.reset()

    def test_same_error_is_written_at_most_three_times(self):
        out = io.StringIO()
        with redirect_stdout(out):
            for _ in range(10):
                try:
                    raise ValueError("boom")
                except ValueError as error:
                    errlog.note("tests.loop", error)
        lines = out.getvalue().strip().splitlines()
        self.assertEqual(len(lines), errlog.MAX_REPEATS)
        self.assertIn("tests.loop", lines[0])
        self.assertIn("ValueError: boom", lines[0])
        self.assertIn("further repeats hidden", lines[-1])

    def test_never_raises(self):
        with mock.patch("builtins.print", side_effect=OSError("disk full")):
            errlog.note("tests.broken", RuntimeError("x"))


# ================================================================================== COMPANION
class CompanionTests(unittest.TestCase):
    def setUp(self):
        import companion
        self.companion = companion
        self.settings = {}
        patches = [mock.patch.object(companion.features, "load_setting",
                                     side_effect=lambda name, default=None: self.settings.get(name, default)),
                   mock.patch.object(companion.features, "save_setting",
                                     side_effect=lambda name, value: self.settings.__setitem__(name, value)),
                   mock.patch.object(config, "COMPANION_PORT", 0, create=True),
                   mock.patch.object(config, "COMPANION_KEY_DAYS", 30, create=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: self.companion.stop())

    def test_same_network_keeps_the_key(self):
        code, note = self.companion.pairing_code("192.168.1.0/24", now=1000)
        again, note2 = self.companion.pairing_code("192.168.1.0/24", now=2000)
        self.assertEqual((code, note, note2), (again, "", ""))

    def test_new_network_makes_a_new_key_and_warns(self):
        code, _ = self.companion.pairing_code("192.168.1.0/24", now=1000)
        other, note = self.companion.pairing_code("10.20.0.0/24", now=2000)
        self.assertNotEqual(code, other)
        self.assertIn("different network", note)
        self.assertEqual(self.settings["companion_network"], "10.20.0.0/24")

    def test_old_key_expires(self):
        code, _ = self.companion.pairing_code("192.168.1.0/24", now=1000)
        newer, note = self.companion.pairing_code("192.168.1.0/24", now=1000 + 31 * 86400)
        self.assertNotEqual(code, newer)
        self.assertIn("30 days", note)

    def test_autostart_only_on_the_paired_network(self):
        with redirect_stdout(io.StringIO()):
            self.assertIsNone(self.companion.autostart(object()), "never paired: stays off")
            self.settings.update(companion_code="abc", companion_network="192.168.1.0/24",
                                 companion_code_made=time.time())
            with mock.patch.object(self.companion, "this_network", return_value="10.0.0.0/24"):
                self.assertIsNone(self.companion.autostart(object()), "another network: stays off")
            with mock.patch.object(config, "COMPANION_AUTOSTART", False, create=True), \
                    mock.patch.object(self.companion, "this_network", return_value="192.168.1.0/24"):
                self.assertIsNone(self.companion.autostart(object()), "switched off in config")
            with mock.patch.object(self.companion, "this_network", return_value="192.168.1.0/24"), \
                    mock.patch.object(self.companion, "local_ip", return_value="192.168.1.5"):
                url = self.companion.autostart(object())
        self.assertTrue(url.endswith("?code=abc"), "home: starts with the key the phone already has")
        self.assertTrue(self.companion._running["stay_on"])

    def test_stays_on_at_home_but_stops_when_the_network_changes(self):
        with redirect_stdout(io.StringIO()):
            with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"):
                self.companion.start(object(), stay_on=True)
            server = self.companion._running["server"]
            self.companion._running.update(stay_on=True, network="192.168.1.0/24", last_used=0)
            with mock.patch.object(self.companion, "this_network", return_value="10.0.0.0/24"), \
                    mock.patch.object(config, "COMPANION_IDLE_MINUTES", 1, create=True):
                self.companion._watch_idle(server)
        self.assertFalse(self.companion.running())

    def test_phone_app_gets_joels_voice(self):
        import urllib.request
        with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"), \
                mock.patch.object(self.companion, "voice_audio", return_value=b"ID3-mp3") as voice, \
                redirect_stdout(io.StringIO()):
            base, code = self.companion.start(object()).split("/?code=")
            request = urllib.request.Request(f"{base}/api/voice?code={code}", data=b'{"text": "Hello,  sir."}',
                                             method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:
                self.assertEqual(response.headers["Content-Type"], "audio/mpeg")
                self.assertEqual(response.read(), b"ID3-mp3")
            voice.assert_called_once_with("Hello, sir.")
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(urllib.request.Request(f"{base}/api/voice?code=wrong", data=b"{}",
                                                              method="POST"), timeout=5)
            self.assertEqual(denied.exception.code, 403)

    def test_a_refused_phone_still_gets_its_answer(self):
        """The refusal has to wait for the whole request, or Windows drops the connection before the phone reads it."""
        import socket
        with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"), redirect_stdout(io.StringIO()):
            port = int(self.companion.start(object()).split("/?code=")[0].rsplit(":", 1)[1])
            with socket.create_connection(("127.0.0.1", port), timeout=5) as phone:
                phone.sendall(b"POST /api/voice?code=wrong HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n")
                phone.settimeout(0.3)
                with self.assertRaises(socket.timeout):  # no answer while the rest is still on its way
                    phone.recv(200)
                phone.settimeout(5)
                phone.sendall(b"{}")
                self.assertIn(b" 403 ", phone.recv(200))

    def test_phone_app_hears_changes_at_once(self):
        import json
        import threading
        import urllib.request
        joel = mock.Mock(state="listening", recent=[], last_info={}, phone_version=5,
                         phone_changed=threading.Condition(), mic_off=False, voice=None, phone_notes=[],
                         phone_tools=[])
        joel.brain_info.return_value = {"brain": "Gemini", "brains": [], "brain_id": "gemini"}
        with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"), \
                mock.patch("features.upcoming", return_value=[]), mock.patch("lifestyle.habits_overview", return_value=[]), \
                mock.patch("lifestyle.focus_status", return_value={}), redirect_stdout(io.StringIO()):
            base, code = self.companion.start(joel).split("/?code=")

            def change_soon():
                time.sleep(0.3)
                with joel.phone_changed:
                    joel.state, joel.phone_version = "thinking", 6
                    joel.phone_changed.notify_all()
            threading.Thread(target=change_soon).start()
            started = time.time()
            with urllib.request.urlopen(f"{base}/api/state?code={code}&wait=5", timeout=10) as response:
                data = json.loads(response.read())
        self.assertEqual((data["state"], data["version"]), ("thinking", 6))
        self.assertLess(time.time() - started, 5, "answered when JOEL changed, not after the full wait")

    def test_phone_can_switch_brain_only_to_saved_ones(self):
        joel = mock.Mock()
        joel.brain_info.return_value = {"brains": [{"id": "gemini"}, {"id": "groq"}]}
        with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"), redirect_stdout(io.StringIO()):
            self.companion.start(joel)
        handler_action = self.companion._last_action
        handler_action("brain", "groq")
        joel.switch_after_test.assert_called_once_with("groq")
        handler_action("brain", "openai")   # no key saved for it: ignored
        handler_action("brain", "auto")
        self.assertEqual([c.args[0] for c in joel.switch_after_test.call_args_list], ["groq", "auto"])

    def test_this_network(self):
        self.assertEqual(self.companion.this_network("192.168.1.37"), "192.168.1.0/24")
        self.assertIsNone(self.companion.this_network("127.0.0.1"))

    def test_qr_code_opens_the_app(self):
        self.assertEqual(self.companion.app_link("http://192.168.1.5:8765/?code=abc"),
                         "joel://192.168.1.5:8765/?code=abc")
        self.assertIsNone(self.companion.app_link(None))

    def test_start_answers_only_with_the_key_then_switches_off_when_idle(self):
        import json
        import urllib.request
        with mock.patch.object(self.companion, "local_ip", return_value="127.0.0.1"), redirect_stdout(io.StringIO()):
            url = self.companion.start(object())
            self.assertEqual(self.companion.start(object()), url, "a second Show QR reuses the running server")
            base, code = url.split("/?code=")
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(f"{base}/manifest.json?code=wrong", timeout=5)
            self.assertEqual(denied.exception.code, 403)
            with urllib.request.urlopen(f"{base}/manifest.json?code={code}", timeout=5) as response:
                self.assertEqual(json.loads(response.read())["name"], "JOEL")
            server = self.companion._running["server"]
            self.companion._running["last_used"] = 0
            with mock.patch.object(config, "COMPANION_IDLE_MINUTES", 1, create=True):
                self.companion._watch_idle(server)
        self.assertFalse(self.companion.running())


class NameCheckTests(unittest.TestCase):
    """Nothing may reach a speech service while JOEL is only waiting for his name."""

    def test_spelling(self):
        tokens = {"\u2581JO", "EL", "\u2581HE", "Y", "\u2581J"}
        self.assertEqual(namecheck.spell("Joel", tokens), "\u2581JO EL")
        self.assertEqual(namecheck.spell("hey", tokens), "\u2581HE Y")
        self.assertEqual(namecheck.spell("Zo\u00eb", tokens), "")

    def test_says_no_when_the_model_cannot_run(self):
        check = namecheck.NameCheck()
        with mock.patch.dict(sys.modules, {"sherpa_onnx": None}), redirect_stdout(io.StringIO()):
            self.assertFalse(check.ready("Joel"))
            self.assertFalse(check.heard(b"\x01\x00" * 16000, "Joel"))

    @unittest.skipUnless(audio, "needs SpeechRecognition and numpy")
    def test_phrase_without_his_name_is_never_transcribed(self):
        for waiting, named, sent in ((True, False, False), (True, True, True), (False, False, True)):
            with self.subTest(waiting=waiting, named=named):
                ears = audio.Ears.__new__(audio.Ears)
                ears.needs_flush, ears.on_audio, ears.microphone = False, None, mock.MagicMock()
                clip = mock.Mock(get_raw_data=lambda **_: b"\x01\x00" * 16000)
                ears._apply_timing, ears.contains_speech = mock.Mock(), lambda a: True
                ears._capture = mock.Mock(return_value=clip)
                ears.name_check = mock.Mock(heard=mock.Mock(return_value=named))
                ears._transcribe = mock.Mock(return_value="open youtube")
                ears.listen(needs_name=lambda w=waiting: w)
                self.assertEqual(ears._transcribe.called, sent)


if __name__ == "__main__":
    unittest.main()
