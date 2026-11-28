"""A small local page so a tutor can see whether the helper is working."""

from __future__ import annotations

from html import escape

from meet_transcriber import __version__
from meet_transcriber.timeutil import format_london_range, parse_iso


def render_status(health: dict, sessions: list[dict]) -> str:
    rows = "\n".join(_session_row(session) for session in sessions) or (
        "<tr><td colspan='5' class='empty'>No lessons yet. Record one from Google Meet.</td></tr>"
    )
    checks = "\n".join(_check(item) for item in health.get("checks", []))
    warnings = health.get("warnings") or []
    warning_html = ""
    if warnings:
        items = "".join(f"<li>{escape(item)}</li>" for item in warnings)
        warning_html = f"<ul class='warnings'>{items}</ul>"
    return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="refresh" content="5" />
  <title>Lesson Transcriber</title>
  <style>
    :root {{
      color-scheme: light;
      --paper: #f3efe6;
      --ink: #1e1a16;
      --muted: #6d645b;
      --line: #ddd4c6;
      --green: #1f6b4a;
      --red: #8c1d14;
      --amber: #8a5a12;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font: 16px/1.5 "Avenir Next", "Segoe UI", sans-serif;
    }}
    main {{ max-width: 880px; margin: 0 auto; padding: 32px 20px 64px; }}
    h1 {{ font-size: 28px; letter-spacing: -0.03em; margin: 0 0 4px; }}
    h2 {{ font-size: 18px; margin: 28px 0 10px; }}
    p {{ margin: 0 0 12px; }}
    .muted {{ color: var(--muted); }}
    .banner {{
      border: 1px solid var(--line);
      background: white;
      border-radius: 12px;
      padding: 14px 16px;
      margin: 16px 0;
    }}
    .warnings {{ margin: 8px 0 0; padding-left: 18px; color: var(--amber); }}
    ul.checks {{ list-style: none; padding: 0; margin: 0; }}
    ul.checks li {{ padding: 6px 0; border-bottom: 1px solid var(--line); }}
    .ok {{ color: var(--green); font-weight: 600; }}
    .bad {{ color: var(--red); font-weight: 600; }}
    table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 12px; overflow: hidden; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: top; font-size: 14px; }}
    th {{ font-size: 12px; letter-spacing: 0.04em; text-transform: uppercase; color: var(--muted); }}
    .empty {{ color: var(--muted); }}
    button {{
      font: inherit;
      background: var(--ink);
      color: white;
      border: 0;
      border-radius: 999px;
      padding: 6px 12px;
      cursor: pointer;
    }}
    button.secondary {{ background: transparent; color: var(--ink); border: 1px solid var(--line); }}
    code {{ font-size: 13px; }}
    a {{ color: var(--green); }}
  </style>
</head>
<body>
  <main>
    <h1>Lesson Transcriber</h1>
    <p class="muted">Version {escape(__version__)}. Listening only on this Mac, at 127.0.0.1:{health.get("port")}.</p>
    <div class="banner">
      <strong>Tell your student the lesson is being recorded before you press Start.</strong>
      <p class="muted">Audio stays on this Mac. After transcription, the text is copied into your Notion workspace.</p>
      {warning_html}
    </div>
    <h2>Checks</h2>
    <ul class="checks">{checks}</ul>
    <h2>Lessons</h2>
    <table>
      <thead>
        <tr><th>When</th><th>Student / Meet</th><th>State</th><th>Notion</th><th></th></tr>
      </thead>
      <tbody>
        {rows}
      </tbody>
    </table>
    <p class="muted">Recordings and transcripts are in <code>{escape(str(health.get("storageDir") or ""))}</code>.</p>
  </main>
</body>
</html>
"""


def _check(item: dict) -> str:
    mark = "ok" if item.get("ok") else "bad"
    label = "Ready" if item.get("ok") else "Not ready"
    return (
        f"<li><span class='{mark}'>{label}</span> — {escape(item.get('label', ''))}</li>"
    )


def _session_row(session: dict) -> str:
    started = parse_iso(session.get("startedAt"))
    ended = parse_iso(session.get("endedAt")) if session.get("endedAt") else None
    when = escape(format_london_range(started, ended) if started else "Unknown time")
    student = session.get("studentName") or ""
    code = session.get("meetCode") or "Meet"
    who = escape(student or code)
    link = session.get("meetUrl") or ""
    link_html = f"<div class='muted'><a href='{escape(link)}'>{escape(link)}</a></div>" if link else ""
    state = escape(session.get("status") or "")
    error = session.get("error") or session.get("notionError") or ""
    error_html = f"<div class='muted'>{escape(error)}</div>" if error else ""
    notion = session.get("notionStatus") or ""
    notion_url = session.get("notionUrl")
    if notion_url:
        notion_html = f"<a href='{escape(notion_url)}'>Open</a>"
    else:
        notion_html = escape(notion)
    action = _action(session)
    return (
        "<tr>"
        f"<td>{when}</td>"
        f"<td>{who}{link_html}</td>"
        f"<td>{state}{error_html}</td>"
        f"<td>{notion_html}</td>"
        f"<td>{action}</td>"
        "</tr>"
    )


def _action(session: dict) -> str:
    session_id = escape(session.get("sessionId") or "")
    status = session.get("status")
    notion_status = session.get("notionStatus")
    if status == "recording":
        return (
            f"<form method='post' action='/api/sessions/{session_id}/finish'>"
            "<button type='submit'>Transcribe now</button></form>"
        )
    if status == "error":
        return (
            f"<form method='post' action='/api/sessions/{session_id}/retry'>"
            "<button type='submit'>Try again</button></form>"
        )
    if status == "done" and notion_status != "saved":
        return (
            f"<form method='post' action='/api/sessions/{session_id}/retry'>"
            "<button class='secondary' type='submit'>Send to Notion</button></form>"
        )
    return ""
