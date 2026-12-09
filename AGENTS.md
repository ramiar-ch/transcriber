# Project Instructions

## Tech Stack
- Chrome extension (Manifest V3, plain JS, no build step) in `extension/`
- Python helper, standard library only, in `helper/meet_transcriber/` — requires Python 3.10+ (use Homebrew `python3.12`; system `python3` is 3.9 and fails)
- whisper.cpp (`whisper-cli`, Metal) + ffmpeg for local transcription; Notion REST API for output

## Build & Run
- Install (macOS arm64): `./scripts/install-mac.sh` (`--no-login` skips the LaunchAgent)
- Run helper: `./scripts/start-helper.sh` (listens on 127.0.0.1:17321 only)
- Check setup: `./scripts/doctor.sh`
- Build / lint: none configured

## Testing
- Run all: `./scripts/run-tests.sh` (picks Homebrew `python3.12` like `start-helper.sh`)
- Python only: `PYTHONPATH=helper /opt/homebrew/bin/python3.12 -m unittest discover -s helper/tests`
- Extension only: `node --test extension/shared.test.js`
- Test pattern: `helper/tests/test_*.py` (unittest classes), `extension/*.test.js`
- Tests use fakes (`FakeTranscriber`, `FakeNotion`, `fake_prepare`); no Notion account or Whisper model needed.

## Code Style
- Python: type hints, `from __future__ import annotations`, dataclasses, stdlib only — don't add pip dependencies.
- Inject dependencies into `App` / `Pipeline` rather than importing globals.
- Domain exceptions (`StorageError` with `.status`, `TranscribeError`, `NotionError`) are mapped to JSON `{"error": ...}` in `server.py`.
- User-facing strings are plain English aimed at a non-technical tutor.

## Project Structure
- `extension/` — `background.js` (state), `offscreen.js` (recording + uploads, IndexedDB queue via `idb.js`), `popup.js`/`popup.html`/`popup.css` (window UI + settings)
- `helper/meet_transcriber/` — `server.py` (HTTP: sessions, `/api/settings`, `/api/open-folder`, `/api/models/download`), `pipeline.py` (worker), `storage.py` (session folders), `models.py` (model downloads), `transcribe.py` (ffmpeg/whisper), `notion_api.py`
- `helper/tests/` — unittest suites
- `scripts/` — install, start/stop, doctor, model download, Notion setup, tests
- Details: `docs/ONBOARDING.md`

## Conventions
- Never bind the helper to anything but 127.0.0.1; keep Host / Origin / `X-Helper-Token` checks.
- Never commit `config.json` or put the Notion token in the repo (live config: `~/.meet-transcriber/config.json`).
- Session status flow: recording → finalizing → transcribing → saving → done | error.
- Times stored as UTC ISO strings; displayed in Europe/London.
- Commit messages: short sentence-style ("Add a local Google Meet lesson transcriber.").
