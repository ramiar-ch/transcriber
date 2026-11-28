"""Command line entry for the local helper."""

from __future__ import annotations

import sys

USAGE = """
Meet Lesson Transcriber

  python3 -m meet_transcriber
      Run the helper. It listens only on 127.0.0.1.

  python3 -m meet_transcriber doctor
      Check Whisper, ffmpeg, the model, and Notion.

  python3 -m meet_transcriber setup-notion --parent PAGE_LINK --students DATABASE_LINK
      Create the Transcripts database.

  python3 -m meet_transcriber retry SESSION_ID
      Transcribe a saved lesson again, or send it to Notion again.
""".strip()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        from meet_transcriber.server import main as serve_main

        serve_main()
        return 0
    command = args[0]
    if command in {"-h", "--help", "help"}:
        print(USAGE)
        return 0
    if command == "doctor":
        from meet_transcriber.doctor import main as doctor_main

        return doctor_main()
    if command == "setup-notion":
        from meet_transcriber.setup_notion import main as setup_main

        return setup_main(args[1:])
    if command == "retry":
        if len(args) < 2:
            print("Give the lesson id. You can copy it from the status page.", file=sys.stderr)
            return 1
        import time

        from meet_transcriber.config import load_config
        from meet_transcriber.server import App

        config = load_config()
        app = App(config)
        try:
            session = app.store.get(args[1])
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 1
        app.pipeline.request_finish(session.id, session.ended_at, session.expected_chunks)
        print(f"Working on {session.id}.")
        while True:
            current = app.store.get(session.id)
            if current.status in {"done", "error"}:
                if current.error:
                    print(current.error, file=sys.stderr)
                    return 1
                if current.notion_url:
                    print(current.notion_url)
                elif current.notion_error:
                    print(current.notion_error)
                else:
                    print(f"Transcript saved in {app.store.folder(session.id)}")
                return 0
            time.sleep(0.5)
    print(USAGE, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
