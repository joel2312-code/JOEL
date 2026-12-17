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

## Phone companion (`companion.py`)
The companion page is **off until you click "Show QR" in the HUD**. While it is on, it listens on all network
interfaces but only answers devices on a private network (home Wi-Fi). Every request needs the secret key from
the QR code; five wrong keys lock a device out for 15 minutes, and 30 wrong keys switch the companion off until
JOEL restarts. Anything risky a phone asks for still needs your approval on the computer. The page is plain
HTTP, so to limit what someone on the same Wi-Fi could do with a key they see: the companion switches itself
off after an hour with no phone using it, the key changes every 30 days, and showing the QR code on a different
network from the one you paired on makes a new key (with a warning in the HUD). Use it only on networks you trust.

Once a phone is paired, phone access also turns on by itself when JOEL starts on that same network
(`COMPANION_AUTOSTART`) and stays on there; it switches off as soon as the computer leaves that network, and never
starts by itself anywhere else. Set `COMPANION_AUTOSTART = False` in config.py to only ever turn it on with Show QR.

Away from home, the phone can reach JOEL through Tailscale (`COMPANION_REMOTE`): besides your own network, the
companion then also answers Tailscale addresses (100.64.0.0/10 and fd7a:115c:a1e0::/48), which only devices signed in
to your own Tailscale network can use. Tailscale encrypts that connection, and the same key is still needed. Set
`COMPANION_REMOTE = False` to keep the companion to your home network only.

## Approvals and safety rules
Risky actions (sending email or texts, deleting, power actions, risky buttons, new memories) show a native
Allow / Don't Allow dialog that defaults to **Don't Allow**, and every answer is logged. JOEL never types or
stores passwords, card numbers or API keys, and won't control password managers or System Settings. See
`safety.py` for the full rules.

## If you leak a key
Rotate it at the provider immediately, then remove it from your Git history. Deleting a file in a new commit does
not remove it from history.
