# Security Policy

## Reporting a vulnerability
Please **don't open a public issue** for security problems. Instead, use GitHub's private reporting:
**Security → Report a vulnerability** on this repository. Include what you found, how to reproduce it, and the
version or commit you tested. You'll get a reply as soon as the maintainer can manage.

## How JOEL handles sensitive things
- **Secrets stay local.** API keys, the Gmail app password and the calendar link live in a local `.env` file
  that is git-ignored. Memory, history, contacts and voiceprints live in `data/`, also git-ignored.
- **The HUD is local-only.** The web HUD's server listens on `127.0.0.1` only, on a random port, and requires a
  secret per-session token for every request — so other websites can't send commands to JOEL.
- **Email is never sent silently.** JOEL drafts, reads it back, and sends only after you say yes.
- **Your voice and words go to your chosen providers.** Speech and chat content are sent to the AI and speech
  services you configure. Choose `ollama` as the brain if you want the AI side to stay entirely on your machine.

## Experimental: phone companion (`companion.py`)
The companion server is **not started by default**. If you wire it up, note that it listens on **all network
interfaces** (so a phone on your Wi-Fi can reach it) and is protected only by a secret code in the URL.
Use it on trusted networks only.

## If you leak a key
Rotate it at the provider immediately, then remove it from your Git history. Deleting a file in a new commit does
not remove it from history.
