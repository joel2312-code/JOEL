"""Repository health checks.

These tests need no microphone, no API keys and no network, so they run anywhere
(including CI). They guard against the mistakes that hurt an open-source project
most: broken syntax, leaked secrets and dead links.

Run them with:  python -m unittest discover -s tests -v
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "app"), str(ROOT)]  # code in app/, config.py in the JOEL folder

TEXT_SUFFIXES = {".py", ".md", ".txt", ".bat", ".sh", ".command", ".html", ".yml", ".yaml", ".toml", ".example"}
SKIP_DIRS = {"venv", ".venv", "__pycache__", ".git", "data", "work"}  # work: installer/build.py's scratch folder

# Patterns that look like real credentials (not the empty placeholders in .env.example).
SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{20,}"),         # Groq
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),        # OpenAI / Anthropic style
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),       # Google
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),   # GitHub tokens
    re.compile(r"xox[abp]-[A-Za-z0-9-]{10,}"),   # Slack
]


def project_files(suffixes=None):
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        if suffixes is None or path.suffix in suffixes:
            yield path


class SourceTests(unittest.TestCase):
    def test_every_python_file_compiles(self):
        for path in project_files({".py"}):
            with self.subTest(file=path.name):
                compile(path.read_text(encoding="utf-8"), str(path), "exec")

    def test_config_is_importable_and_sane(self):
        import config

        providers = {"groq", "openai", "anthropic", "gemini", "openrouter", "mistral",
                     "deepseek", "xai", "together", "cerebras", "ollama", "custom", "nvidia", "lmstudio",
                     "moonshot", "zai", "qwen", "minimax", "cohere", "fireworks", "deepinfra", "sambanova", "huggingface"}
        self.assertIn(config.BRAIN, providers)
        self.assertIsInstance(config.WAKE_WORDS, list)
        self.assertTrue(config.WAKE_WORDS, "WAKE_WORDS must not be empty")
        self.assertIsInstance(config.PERSONALITY, str)


class PrivacyTests(unittest.TestCase):
    def test_no_credentials_in_repository(self):
        for path in project_files(TEXT_SUFFIXES):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in SECRET_PATTERNS:
                with self.subTest(file=str(path.relative_to(ROOT)), pattern=pattern.pattern):
                    self.assertIsNone(pattern.search(text), "possible credential found")

    def test_env_example_has_no_values(self):
        for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                with self.subTest(key=key):
                    self.assertEqual(value.strip(), "", f"{key} must be blank in .env.example")

    def test_gitignore_protects_private_data(self):
        rules = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for needed in (".env", "data/*", "joel.log"):
            with self.subTest(rule=needed):
                self.assertIn(needed, rules)


class SetupWizardTests(unittest.TestCase):
    """installer/build.py packs JOEL for other people, so nothing personal may get in."""

    def pack(self, extra):
        import importlib.util
        import shutil
        import tempfile
        spec = importlib.util.spec_from_file_location("installer_build", ROOT / "installer" / "build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        source = folder / "joel"
        for name in ("app/joel.py", "supervisor.py", "config.py", "assets/joel.ico"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text("")
        for name, text in extra.items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text(text)
        build.copy_app(source, folder / "packed")
        return {p.relative_to(folder / "packed").as_posix() for p in (folder / "packed").rglob("*") if p.is_file()}

    def test_personal_files_stay_out(self):
        packed = self.pack({".env": "x", "joel.log": "x", "data/settings.json": "{}", "data/plugins/mine.py": "",
                            "app/debug.log": "x", "plugins/dice.py": "", "data/models/a.onnx": "x"})
        self.assertEqual(packed, {"app/joel.py", "supervisor.py", "config.py", "assets/joel.ico", "plugins/dice.py",
                                  "data/models/a.onnx"})

    def test_keys_and_addresses_stop_the_build(self):
        for text in ("gsk_" + "a" * 30, "someone.real" + "@" + "gmail.com"):
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.pack({"app/notes.py": text})


class DocsTests(unittest.TestCase):
    def test_local_markdown_links_resolve(self):
        link = re.compile(r"\]\((?!https?://|#|mailto:)([^)\s#]+)")
        for md in project_files({".md"}):
            for target in link.findall(md.read_text(encoding="utf-8")):
                if target.startswith("../../"):
                    continue  # GitHub web-relative link such as ../../issues/new/choose
                with self.subTest(file=str(md.relative_to(ROOT)), target=target):
                    self.assertTrue((md.parent / target).exists(), f"broken link: {target}")

    def test_requirements_are_well_formed(self):
        lines = [l.strip() for l in (ROOT / "requirements.txt").read_text().splitlines()]
        packages = [l for l in lines if l and not l.startswith("#")]
        self.assertTrue(packages)
        for line in packages:
            self.assertRegex(line, r"^[A-Za-z0-9_.\-]+", f"odd requirement: {line}")


if __name__ == "__main__":
    unittest.main()


class MacTests(unittest.TestCase):
    """The macOS layer builds AppleScript as text, so its key handling can be checked on any system."""

    def test_key_combinations(self):
        import macos
        self.assertEqual(macos.key_action(["cmd", "t"]), 'keystroke "t" using {command down}')
        self.assertEqual(macos.key_action(["ctrl", "shift", "tab"]), "key code 48 using {control down, shift down}")
        self.assertEqual(macos.key_action(["f5"]), "key code 96")
        self.assertEqual(macos.key_action(["cmd", "plus"]), 'keystroke "=" using {command down}')
        with self.assertRaises(ValueError):
            macos.key_action(["cmd"])

    def test_applescript_quoting(self):
        import macos
        self.assertEqual(macos.quote('say "hi" \\ bye'), '"say \\"hi\\" \\\\ bye"')

    def test_mac_scripts_are_unix_shell_scripts(self):
        for path in [*ROOT.glob("*.command"), *ROOT.glob("*.sh"), *ROOT.glob("scripts/*.command"),
                     *ROOT.glob("scripts/*.sh")]:
            with self.subTest(file=path.name):
                data = path.read_bytes()
                self.assertTrue(data.startswith(b"#!"), "needs a #! line")
                self.assertNotIn(b"\r\n", data, "Windows line endings break bash")

    def test_helper_scripts_run_from_the_joel_folder(self):
        """Scripts in scripts/ must step up to the JOEL folder, where venv/ and the .py files are."""
        for path in [*ROOT.glob("scripts/*.bat"), *ROOT.glob("scripts/*.command"), *ROOT.glob("scripts/*.sh")]:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertNotIn('cd /d "%~dp0"\n', text.replace("\r\n", "\n"))
                self.assertNotIn('cd "$(dirname "$0")" ||', text)
                for line in text.splitlines():
                    if line.strip().startswith("cd ") and "dirname" in line or line.strip().startswith("cd /d"):
                        self.assertIn("..", line, line)

    def test_installer_ships_the_speech_detector_model(self):
        """Install JOEL.bat skips data/ (it holds your settings), but data/models is part of JOEL."""
        self.assertTrue((ROOT / "data" / "models" / "silero_vad_v6.onnx").exists())
        self.assertIn('data\\models', (ROOT / "Install JOEL.bat").read_text(encoding="utf-8"))


class SafetyTests(unittest.TestCase):
    """Secrets are never stored or typed; risky actions need approval; injected links are stopped."""

    def test_secret_detection(self):
        import safety
        for text in ["4111 1111 1111 1111", "my password is hunter22", "sk-" + "x" * 26,
                     "IBAN AE07 0331 2345 6789 0123 456", "passport number N1234567", "784-1990-1234567-1"]:
            with self.subTest(text=text):
                self.assertIsNotNone(safety.find_secret(text))
        for text in ["meeting at 10:30 on 2026-12-15", "call me on 0501234567", "order 12 doors"]:
            with self.subTest(text=text):
                self.assertIsNone(safety.find_secret(text))

    def test_injection_guard(self):
        import safety
        asked = []
        original = safety.ask
        safety.ask = lambda *a, **k: asked.append(a) or False
        try:
            safety.new_turn("summarise my latest email")
            self.assertIsNone(safety.check_tool("read_email", {}))
            self.assertIsNotNone(safety.check_tool("open_website", {"url": "evil.example.com"}))
            safety.new_turn("open youtube")
            self.assertIsNone(safety.check_tool("open_website", {"url": "youtube.com"}))
            self.assertIsNotNone(safety.check_tool("type_text", {"text": "4111 1111 1111 1111"}))
            self.assertIsNotNone(safety.check_tool("send_email", {"to": "a@b.co", "subject": "x", "body": "y",
                                                                  "confirmed": True}))
        finally:
            safety.ask = original

    def test_dialog_text_is_cleaned(self):
        import safety
        self.assertNotIn("‮", safety.clean("pay ‮evil"))
        self.assertLessEqual(len(safety.clean("x" * 5000)), 300)

    def test_blocked_apps(self):
        import safety
        for title in ["Terminal", "System Settings", "1Password 8", "main.py - Visual Studio Code"]:
            self.assertTrue(safety.blocked_app(title), title)
        self.assertFalse(safety.blocked_app("Report.docx - Word"))


class FormulaTests(unittest.TestCase):
    def test_network_formulas_refused(self):
        import office
        with self.assertRaises(ValueError):
            office.safe_value('=WEBSERVICE("https://example.com")')
        self.assertEqual(office.safe_value("=SUM(A1:A3)"), "=SUM(A1:A3)")
        self.assertEqual(office.safe_value("42"), 42)
