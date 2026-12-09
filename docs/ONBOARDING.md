# Onboarding Guide: Meet Lesson Transcriber

## Overview
Records both sides of a Google Meet lesson on a Mac, transcribes it locally with whisper.cpp, and saves the transcript to a Notion "Transcripts" database linked to the matching student. Built for a single tutor; audio never leaves the machine — only the finished text goes to `api.notion.com`.

## Tech Stack
| Layer | Technology | Version / notes |
|-------|-----------|---------|
| Browser | Chrome extension, Manifest V3, plain JS | No build step; Chrome 116+ |
| Helper | Python, standard library only | 3.12 (Homebrew); needs 3.10+ (`X \| None` annotations) |
| Speech-to-text | whisper.cpp `whisper-cli`, Metal GPU | Default model `medium.en` |
| Audio | ffmpeg | WebM pieces → 16 kHz mono WAV |
| Storage | Local files in `~/MeetTranscripts` | One folder per lesson, `session.json` state |
| Output | Notion REST API via `urllib` | |
| Tests | `unittest` + `node --test` | |

## Architecture
```mermaid
flowchart TD
  P[popup.js / popup.html<br/>window UI + settings] -->|runtime messages| B[background.js<br/>service worker, state, tabCapture id]
  M[mic.js<br/>one-time mic permission tab] --> B
  B --> O[offscreen.js<br/>mix tab + mic, MediaRecorder, 10 s WebM pieces]
  O -->|IndexedDB queue idb.js| O
  O -->|HTTP 127.0.0.1:17321| S[server.py<br/>ThreadingHTTPServer]
  S --> ST[storage.Store<br/>session folders]
  S -->|finish| PL[pipeline.Pipeline<br/>single Worker thread]
  PL --> F[ffmpeg] --> W[whisper-cli] --> T[transcript.txt / .json]
  PL --> N[notion_api.NotionSaver<br/>match student by Meet code]
```

## Key Entry Points
- **Helper CLI**: `helper/meet_transcriber/__main__.py` — server (default), `doctor`, `setup-notion`, `retry <id>`
- **HTTP routes**: `helper/meet_transcriber/server.py` — `make_handler()`
- **Post-recording processing**: `helper/meet_transcriber/pipeline.py` — `Pipeline.process()`
- **Extension**: `extension/manifest.json`, `background.js` (state machine), `offscreen.js` (recorder + uploads), `popup.js`/`popup.html`/`popup.css` (window UI + settings)
- **Shared extension helpers**: `extension/shared.js` (tested by `shared.test.js`)

## Directory Map
| Path | Purpose |
|------|---------|
| `extension/` | Chrome extension; load unpacked from this folder |
| `helper/meet_transcriber/` | Python helper package |
| `helper/tests/` | unittest suites (matching, Notion payload, transcript parsing, server/storage) |
| `scripts/` | Install, start/stop, doctor, model download, Notion setup, tests, icon generation |
| `config.example.json` | Config template; live config is `~/.meet-transcriber/config.json` |

## Request Lifecycle
1. **Start** — `POST /api/sessions` `{meetUrl, startedAt, title}`. Validated by `matching.meet_key`; 409 if another session is `recording`; `Store.create` makes the folder. Other endpoints: `GET`/`POST /api/settings` (live config, moves lesson folders on `storage_dir` change, 409 while busy), `POST /api/open-folder` (opens the lessons folder in Finder), `POST`/`GET /api/models/download` (`models.py` downloads Whisper models in a background thread).
2. **Record** — `offscreen.js` mixes tab and mic audio, cuts a WebM piece every 10 s, queues it in IndexedDB (`idb.js`) and uploads `POST /api/sessions/{id}/chunks` with `X-Chunk-Index` (max 32 MB). `flushPending()` replays unsent pieces after a crash.
3. **Stop** — `POST /api/sessions/{id}/finish` `{endedAt, expectedChunks}` → `Pipeline.request_finish` sets `finalizing` and queues the worker.
4. **Worker** — waits ≤8 s for missing pieces → `prepare_wav` (ffmpeg) → whisper-cli (`-oj -osrt -otxt`) → writes `transcript.txt`/`transcript.json` → joins pieces into `recording.webm`.
5. **Notion** — `NotionSaver.save` matches the student by Meet room code, creates the page (or **Needs matching**), writes `notion.json`, then applies audio retention.
6. **Poll** — extension reads `GET /api/sessions/{id}` until `done`/`error`.

Statuses: `recording → finalizing → transcribing → saving → done | error`; `notion_status`: `saved | skipped | error`. `Pipeline.recover()` resumes interrupted sessions on startup.

## Conventions
- **Naming**: Python snake_case modules, type hints, `from __future__ import annotations`, dataclasses. JS: flat lowercase files, no modules/bundler.
- **Errors**: domain exceptions (`StorageError` with `.status`, `TranscribeError`, `NotionError`) mapped to JSON `{"error": ...}` in the handler; `ValueError` → 400, other → 500. Messages are plain English for a non-technical tutor.
- **Security**: helper binds `127.0.0.1` only; Host header check, Origin allowlist (`chrome-extension://`, local status page), optional `X-Helper-Token`. Never commit `config.json`.
- **Dependencies**: helper is stdlib-only; dependencies are injected into `App`/`Pipeline` so tests pass fakes (`FakeTranscriber`, `FakeNotion`, `fake_prepare`).
- **Time**: stored as UTC ISO strings, displayed in Europe/London.
- **Git**: two commits on `main` so far, sentence-style messages ("Add a local Google Meet lesson transcriber."); no branch/PR convention established yet.

## Common Tasks
| Task | Command | Status |
|------|---------|--------|
| Install (macOS arm64) | `./scripts/install-mac.sh` (`--no-login` skips LaunchAgent) | unverified — Homebrew installs, 1.5 GB model download, LaunchAgent |
| Run helper | `./scripts/start-helper.sh` | unverified — long-running server not started |
| Stop login item | `./scripts/stop-helper.sh` | unverified |
| Check setup | `./scripts/doctor.sh` | unverified — needs live config |
| Python tests | `PYTHONPATH=helper /opt/homebrew/bin/python3.12 -m unittest discover -s helper/tests` | verified — 44 tests OK |
| Extension tests | `node --test extension/shared.test.js` | verified — 4/4 pass |
| All tests | `./scripts/run-tests.sh` (prefers Homebrew `python3.12`, falls back to `python3`) | verified — 44 Python + 4 extension tests pass |
| CLI help | `PYTHONPATH=helper python3 -m meet_transcriber --help` | verified |
| Lint / build | — | none configured |

## Where to Look
| I want to... | Look at... |
|--------------|-----------|
| Add/change an HTTP endpoint | `helper/meet_transcriber/server.py` |
| Change session fields on disk | `helper/meet_transcriber/storage.py` |
| Change Whisper flags or models | `helper/meet_transcriber/transcribe.py`, `constants.py` |
| Change transcript format | `helper/meet_transcriber/transcript.py` |
| Change Notion page/database shape | `helper/meet_transcriber/notion_api.py`, `notion_blocks.py` |
| Change student matching | `helper/meet_transcriber/matching.py` |
| Change recording / chunking | `extension/offscreen.js`, `extension/background.js` |
| Change the status page | `helper/meet_transcriber/status_page.py` |
| Add a config option | `helper/meet_transcriber/config.py`, `config.example.json`, README |

## Unknowns
- No CI, linter, or formatter is configured.
- `doctor`, install, and end-to-end recording were not exercised (need live config, Notion token, Chrome).
