# Meet Lesson Transcriber

This records both sides of a Google Meet lesson on your Mac, writes a timestamped transcript with Whisper, and saves that transcript into your Notion workspace.

The audio never goes to an online transcription service. Whisper runs on this Mac. After a lesson, the only network call is to Notion, to store the finished text.

Tell every student that the lesson is being recorded **before** you press Start. This tool does not ask them for you.

## What you need

- An Apple Silicon Mac (M1 or newer), so Whisper can use the GPU
- Google Chrome
- [Homebrew](https://brew.sh)
- A Notion account, and a Students database that already has:
  - a title column named **Student**
  - a URL column named **Lesson Link**, containing that student’s Google Meet link

An hour-long lesson needs a few minutes to transcribe after you press Stop, and about 1.5 GB of disk space for the speech model.

## 1. Install the helper

Open Terminal. Go into this project folder (the folder that contains this README). Paste:

```bash
./scripts/install-mac.sh
```

That installs `ffmpeg`, Python, and `whisper.cpp` (Homebrew’s build uses Metal on Apple Silicon), downloads the English `medium.en` model, and starts the helper whenever you log in.

When it finishes, open this page in Chrome:

[http://127.0.0.1:17321](http://127.0.0.1:17321)

You should see “Lesson Transcriber” and a list of checks. ffmpeg, whisper.cpp, and the model should say Ready. Notion will say Not ready until the next step.

The first transcription on a new Mac can pause for a few seconds while Metal prepares itself. Later lessons skip that.

## 2. Connect Notion

### Create an integration

1. Open [https://www.notion.so/my-integrations](https://www.notion.so/my-integrations).
2. Choose **New integration**. Name it `Meet Lesson Transcriber`. Type: **Internal**. Pick your workspace.
3. On the integration page, copy the secret token. It starts with `ntn_` or `secret_`. Notion shows it only once; if you lose it, use **Show** or create a new secret.

### Let the integration see your pages

The integration cannot see a page until you invite it.

1. Open your **Students** database as a full page.
2. Choose **⋯** (or the lock / Share menu) → **Connections** (sometimes called **Add connections**).
3. Add **Meet Lesson Transcriber**.
4. Open the Notion page where the new Transcripts database should live (a page called Teaching is a good place). Create that page first if you need to. Add the same connection there.

### Paste the token

In Terminal:

```bash
open -e ~/.meet-transcriber/config.json
```

TextEdit opens the config file. Find `"notion_token"` and paste the secret between the quotes:

```json
"notion_token": "paste-the-secret-here",
```

Save and close TextEdit. Do not put this file in an email or in the project folder. It stays in your home folder, and the project is set up not to commit it.

### Create the Transcripts database

Copy the link to the parent page (Share → Copy link) and the link to the Students database. Then:

```bash
./scripts/setup-notion.sh --parent "PASTE_THE_PAGE_LINK" --students "PASTE_THE_STUDENTS_DATABASE_LINK"
```

The script creates a database called **Transcripts** on that page and remembers its id. Your Students database gains a column named **Lesson transcripts**.

Transcripts columns:

| Column | What it holds |
| --- | --- |
| Lesson | Title, such as `Ada Lovelace - 28 Nov 2026` |
| Student | Link to the matching row in Students |
| Lesson Date | Start and end, in London time |
| Meet Link | The Google Meet link |
| Status | `New`, `Report drafted`, `Report sent`, or `Needs matching` |

If the Meet link does not match a student, the page is still created. Student is left empty and Status is **Needs matching**.

The Students columns must be named exactly `Student` and `Lesson Link`. If yours differ, change `students_title_property` and `students_link_property` in the config file to the real names, then run the doctor:

```bash
./scripts/doctor.sh
```

## 3. Load the Chrome extension

1. Open Chrome and go to `chrome://extensions`.
2. Turn on **Developer mode** (top right).
3. Choose **Load unpacked**.
4. Select the `extension` folder inside this project. Select the folder itself, not a file inside it.
5. Pin **Meet Lesson Transcriber** so the icon stays visible.

Chrome needs to be version 116 or newer. On a Mac that is current, it already is.

The first time you press **Start recording**, the extension opens a small “Allow the microphone” tab. Press **Allow microphone** once; Chrome asks for the microphone. macOS may ask as well: **System Settings → Privacy & Security → Microphone**, and turn Chrome on.

The recorder only ever uses the Mac’s built-in microphone. It will not use an iPhone (Continuity Camera), AirPods, or any other microphone, even if macOS or Chrome prefers one of them. Headphones are still fine for listening; they only affect what you hear, not what is recorded.

You do not need to change anything unless you edited `port` or `helper_token` in the config file. The extension already looks for `http://127.0.0.1:17321`. The ⚙ gear in the extension window opens settings: the lessons folder, how long audio is kept, the Whisper model, and the helper address.

## 4. Record a lesson

1. Check [http://127.0.0.1:17321](http://127.0.0.1:17321) loads.
2. Join the Google Meet call.
3. **Tell the student the lesson is being recorded.**
4. Click the extension icon and press **Start recording**. The window shows a green **Ready** when it sees the call.
5. While recording, the window shows a red timer and the extension icon shows **REC**. You should still hear the other person. Your microphone is recorded too, but it is not played back to you.
6. Teach the lesson. The audio is sent to the helper in short pieces, so closing the lid or a dropped connection does not throw away the whole lesson. Pieces that already arrived are on this Mac.
7. Press **Stop**. Wait until the window says it is writing the transcript. After that, the audio is saved and you can leave the call. An hour of English often takes a few minutes, not the full hour.
8. The window then says **Saved**. **Open in Notion** opens the page. **Open lessons folder** shows the copy in Finder.

The **Send to Notion** switch in the window controls whether finished transcripts are sent to Notion. Turned off, lessons stay only in the lessons folder on this Mac.

Use headphones if you can. Otherwise the student’s voice can leak from your speakers into the microphone and appear twice.

Try one short test before a real lesson: join a Meet, say a sentence, press Stop, and confirm a folder appears in `MeetTranscripts`.

## Where the files are

Lessons are stored in **MeetTranscripts** in your home folder. Each lesson has its own folder, for example:

```text
~/MeetTranscripts/2026-11-28_1505_abc-defg-hij_a1b2c3d4/
```

Inside it:

- `recording.webm` — the recording, playable in Chrome
- `transcript.txt` — the timestamped transcript, times from the start of the recording (`[00:12:04]`)
- `notion.json` — the Notion link, once saving worked
- `session.log` — what the helper did, useful when something fails

Times on the Notion page are Europe/London, including GMT and British Summer Time.

## How long recordings are kept

Audio is deleted after **90 days**. The transcript text is kept. Change that in `~/.meet-transcriber/config.json`:

- `"retention_days": 90` — delete audio older than this
- `"retention_days": 0` — keep audio forever
- `"delete_transcripts": true` — also delete the transcript files when the audio is deleted

Notion pages are not deleted by this.

## The speech model

The default model is **medium.en**. It is a good fit for an hour of conversational English: accurate enough for a lesson, and practical on an Apple Silicon Mac. It is English-only, so it will not wander into another language.

To use a different model, pick it in the extension’s ⚙ settings — it offers a Download button if the file is not on this Mac yet — or edit `whisper_model` in the config file and download it yourself:

| `whisper_model` | What to expect |
| --- | --- |
| `small.en` | Faster, a bit less accurate. About 0.5 GB. |
| `medium.en` | Default. About 1.5 GB. |
| `large-v3-turbo` | Higher accuracy, larger download. |

```bash
./scripts/download-model.sh small.en
```

Then restart the helper (see below). GPU acceleration stays on. Do not set `whisper_use_gpu` to `false` unless transcription crashes as soon as it starts; that switch forces the CPU and is only a fallback.

`initial_prompt` is a short hint Whisper reads before the lesson. Keep it to one sentence.

## Stop, start, and check

The helper listens only on this Mac, at `127.0.0.1` port `17321`. Other computers cannot connect to it.

- Status page: [http://127.0.0.1:17321](http://127.0.0.1:17321)
- Log file: `~/.meet-transcriber/helper.log`
- Check the setup: `./scripts/doctor.sh`
- Stop the login item: `./scripts/stop-helper.sh`
- Start it in a window instead: `./scripts/start-helper.sh` (leave that window open)
- Install again, including the login item: `./scripts/install-mac.sh`

If a lesson was recorded but Notion did not update, open the status page and press **Send to Notion**, or in Terminal:

```bash
PYTHONPATH=helper MEET_TRANSCRIBER_CONFIG=~/.meet-transcriber/config.json python3 -m meet_transcriber retry THE_LESSON_ID
```

The lesson id is in the lesson folder name (the last block of letters and numbers) and on the status page.

## If something goes wrong

**The status page does not load.** The helper is not running. Run `./scripts/start-helper.sh`, or log out and back in so the login item can start. Use `127.0.0.1`, not another address.

**The extension says the helper is not running.** Same as above. Also check the extension settings if you changed the port.

**Chrome never asks for the microphone.** Pressing **Allow microphone** in the extension opens a tab where Chrome asks once. If macOS blocked Chrome, turn it on under System Settings → Privacy & Security → Microphone, then press Start again.

**It says it could not find the built-in microphone.** Check that Chrome is turned on under System Settings → Privacy & Security → Microphone. The recorder only uses the Mac’s built-in microphone, so this Mac needs one — a MacBook has it; a Mac without a built-in microphone cannot record.

**I cannot hear the student after pressing Start.** Press Stop, reload the Meet tab, and Start again. Capturing the tab mutes Meet’s own audio and this extension plays it back; a failed playback is why it would go silent.

**Settings will not save.** If a lesson is recording or still being transcribed, the helper refuses changes until it finishes — press Save again once the window says **Saved**. The Notion token itself is never in the extension; it only lives in the config file.

**The student cannot hear me.** That is Meet’s own microphone, not this recorder. Check the microphone Meet is using.

**I hear the student twice in the transcript.** Wear headphones so the speakers are not picked up by the microphone.

**There is no meeting link / no student matched.** Join the actual call so the address looks like `https://meet.google.com/abc-defg-hij`. The Lesson Link in Students can include extra bits after `?`; the room code is what has to match. If nobody matches, the Notion page is still created with status **Needs matching**.

**Transcription never finishes.** Open the status page and read the last lines of the lesson log. On an hour-long lesson, several minutes is normal. If it failed immediately, run `./scripts/doctor.sh`. A missing model or a Metal crash is the usual cause. For a Metal crash, set `"whisper_use_gpu": false` in the config, restart the helper, and press **Try again** on the status page.

**Notion says the token was rejected.** The secret in `notion_token` is wrong or was reset. Paste it again.

**Notion says it cannot find the database.** The integration was not invited to the Students database or the parent page, or the links passed to `setup-notion.sh` were not those pages. Invite the integration, then run the setup script again.

**Notion says a property is missing.** The Students title column is not called `Student`, or the link column is not called `Lesson Link`. Either rename them in Notion or set the two `students_*_property` values in the config file.

**A chunk of the lesson is missing.** The transcript says so near the top. The rest of the lesson is still transcribed. Anything that had already reached the helper is in the lesson folder.

**I moved this project folder.** Chrome will disable the extension, and the login item will point at the old place. Move it back, or run `./scripts/install-mac.sh` again and load the extension again.

## What leaves this Mac

- **While you teach:** audio stays on the Mac. The helper does not call any transcription website.
- **After the transcript is ready:** the text is saved in `MeetTranscripts` and sent to Notion’s official API (`api.notion.com`).
- **Once, during install:** the Whisper model file is downloaded from Hugging Face. That is the model, not a transcription service. Later lessons do not download it again.

The helper refuses to listen on anything except `127.0.0.1`. There is an optional `helper_token` in the config file if other people use the same Mac log-in. If you set it, paste the same value into the extension’s settings.

## Config file

The live file is `~/.meet-transcriber/config.json`. A copy with empty secrets is `config.example.json` in this project. Most of these fields can also be changed from the ⚙ settings in the extension window — the Notion token and helper token are the exception: secrets only ever live in the config file. The fields that matter day to day:

| Field | Meaning |
| --- | --- |
| `port` | Default `17321`. If you change it, change the extension settings too. |
| `storage_dir` | Where lessons are saved. Default `~/MeetTranscripts`. |
| `retention_days` | How long to keep audio. `0` keeps it. |
| `delete_transcripts` | Also delete transcript files when audio expires. |
| `whisper_model` | Default `medium.en`. |
| `whisper_use_gpu` | Leave `true`. Metal is used automatically. |
| `notion_token` | The integration secret. Never share this. |
| `students_title_property` | Name of the student column. Default `Student`. |
| `students_link_property` | Name of the Meet link column. Default `Lesson Link`. |
| `helper_token` | Optional password between the extension and the helper. |

## For a technical check

From this folder:

```bash
./scripts/run-tests.sh
```

That runs the Python tests (student matching, Notion page shape, transcript chunking, the local server) and the small extension tests. No Notion account and no Whisper model are required for the tests.

The helper is a Python package in `helper/meet_transcriber`. The Chrome extension is plain JavaScript in `extension` (Manifest V3, no build step).
