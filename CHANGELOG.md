# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- README with screenshot, provider table, platform matrix and architecture diagram.
- `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, issue and pull-request templates.
- Offline repository-health tests (`tests/`) and a GitHub Actions workflow that runs them on Linux and Windows.
- `.editorconfig` and `pyproject.toml` (lint configuration).

### Fixed
- macOS/Linux installer asked for "Python 3.14"; it now checks for Python 3.10+, matching the README.
- macOS/Linux installer still installed offline Whisper, which the Windows installer and `config.py` had dropped.
- `companion.py` read a `COMPANION_PORT` setting that didn't exist; it now defaults to port 8765.
- Removed unused imports in `skills.py` and `joel.py`.
