# Contributing to JOEL

Thanks for wanting to help! JOEL is a personal voice assistant, and improvements of every size are welcome —
bug reports, docs fixes, new voice commands, support for more platforms.

## Ways to contribute
- **Report a bug** — use the [bug report form](../../issues/new/choose). Include your OS, Python version, which `BRAIN`
  you use, and the relevant lines from `joel.log` (**remove any keys, email addresses or personal details first**).
- **Suggest a feature** — open a feature request and describe what you'd say to JOEL and what you'd expect to happen.
- **Improve the docs** — typos, unclear steps, and missing screenshots are all fair game.
- **Send code** — see below.

## Development setup

```bash
git clone https://github.com/joel2312-code/JOEL.git
cd JOEL
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

You don't need a microphone or an API key to work on the HUD: open `hud_web/index.html?demo` in a browser.

## Before you open a pull request

```bash
python -m unittest discover -s tests -v
```

These tests are fast and fully offline. They check that every file compiles, that no credentials are committed,
that `.env.example` is blank, and that Markdown links resolve. CI runs the same checks on Linux and Windows.

## Guidelines
- **Keep PRs focused.** One fix or feature per PR is easier to review than a bundle.
- **Match the existing style.** Plain Python, clear names, short comments that explain *why*.
- **Never commit secrets or personal data.** `.env`, `data/` and `joel.log` are git-ignored on purpose.
- **Respect the safety rules.** JOEL must keep asking before sending email or doing anything destructive.
- **Mind the platforms.** If a change is Windows-only, guard it (`platform.system() == "Windows"`) so macOS and
  Linux keep working.
- **New settings go in `config.py`** with a comment explaining what they do, and any new key in `.env.example`
  (left blank).
- **Update the docs.** If you add something people can say to JOEL, add it to `docs/USER_GUIDE.md`.

## Commit messages
Short, imperative summary line (e.g. `Fix timer not firing after sleep`), with details in the body if needed.

## Code of conduct
Be kind. By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
