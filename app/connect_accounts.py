"""Connect JOEL to Gmail and Outlook Calendar. Saves the details in the .env file next to this script."""
import getpass
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / ".env"

try:  # python.org Python on a Mac has no root certificates until this is set
    import os as _os
    import certifi as _certifi
    _os.environ.setdefault("SSL_CERT_FILE", _certifi.where())
except ImportError:
    pass


def load():
    values = {}
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def save(values):
    ENV.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")


values = load()
print("\n ==========  CONNECT JOEL TO YOUR ACCOUNTS  ==========")
print(" Press Enter to skip anything (or keep what's already set).\n")

print(" ---- GMAIL ----")
print(" You need a Google 'app password' (not your normal password):")
print("   1. Go to https://myaccount.google.com/apppasswords")
print("      (2-Step Verification must be turned on in your Google account)")
print("   2. Type the name JOEL and click Create")
print("   3. Copy the 16-letter password it shows\n")
current = values.get("GMAIL_ADDRESS", "")
address = input(f" Your Gmail address{f' [{current}]' if current else ''}: ").strip() or current
if address:
    values["GMAIL_ADDRESS"] = address
    password = getpass.getpass(" Gmail app password (hidden as you type/paste): ").replace(" ", "").strip()
    if password:
        values["GMAIL_APP_PASSWORD"] = password

print("\n ---- OUTLOOK CALENDAR ----")
print(" JOEL reads your calendar through its private ICS link:")
print("   1. Go to https://outlook.live.com/calendar  >  Settings (gear)  >  Calendar  >  Shared calendars")
print("   2. Under 'Publish a calendar', pick your calendar and 'Can view all details', then Publish")
print("   3. Copy the ICS link (it ends in .ics)\n")
link = input(" Outlook calendar ICS link: ").strip()
if link:
    values["OUTLOOK_CALENDAR_ICS"] = link

save(values)
print("\n Saved! Restart JOEL to use them.")
print(" Try: 'Joel, check my email' and 'Joel, what's on my calendar today?'\n")
input(" Press Enter to close...")
