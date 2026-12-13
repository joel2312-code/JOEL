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
sys.path.insert(0, str(ROOT))

TEXT_SUFFIXES = {".py", ".md", ".txt", ".bat", ".sh", ".html", ".yml", ".yaml", ".toml", ".example"}
SKIP_DIRS = {"venv", ".venv", "__pycache__", ".git", "data"}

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
                     "deepseek", "xai", "together", "cerebras", "ollama", "custom"}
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
