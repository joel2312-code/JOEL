# JOEL's setup wizard

`JOEL Setup.exe` installs JOEL on Windows 10 and 11 (64-bit) with no downloads: Python and all his parts are inside.

Build it on Windows, or on Linux with Wine:

    pip install uv
    python installer/build.py

It lands in `installer/output/`. Use `--source` to pack a different JOEL folder, `--version` to set the version, and
`--fast` for a quick, bigger file while trying changes.

| File | What it does |
| --- | --- |
| `joel.iss` | The wizard: pages, wording, updating and uninstalling. The colours are at the top. |
| `build.py` | Gathers JOEL, Python and his parts, then builds the wizard. `WANTED` lists the only files that go in. |
| `art/` | JOEL's galaxy, his logo and the heading font (Geist, with its licence), as in the app. |
| `finish_setup.py` | Runs on the user's PC at the end: saves the names, keeps their AI choice, checks every part loads. |

- **Updating:** running a newer wizard over JOEL replaces his code and leaves `data/` and `.env` alone.
- **Private files:** the build stops if a file that would go in looks like it holds a key or a personal email address.
- **Not signed:** Windows shows "Windows protected your PC" until the file is signed with a paid certificate.
  *More info*, then *Run anyway*, opens it.
