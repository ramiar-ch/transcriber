const HOST_ID = "mlt-host";

const css = `
  :host { all: initial; }
  * { box-sizing: border-box; font-family: "Avenir Next", "Segoe UI", sans-serif; }
  .wrap { pointer-events: none; }
  button, a { pointer-events: auto; font: inherit; cursor: pointer; }
  .pill, .bar {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .pill {
    position: absolute;
    top: 10px;
    left: 50%;
    transform: translateX(-50%);
    background: #f3efe6;
    color: #1e1a16;
    border: 1px solid #ddd4c6;
    border-radius: 999px;
    padding: 6px 8px 6px 12px;
    box-shadow: 0 8px 24px rgba(30, 26, 22, 0.16);
  }
  .bar {
    min-height: 48px;
    padding: 8px 16px;
    color: white;
    justify-content: center;
    flex-wrap: wrap;
  }
  .bar.recording { background: #8c1d14; }
  .bar.working { background: #5c4a32; }
  .bar.done { background: #1f6b4a; }
  .bar.error { background: #5c241c; }
  .dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: #b42318;
    box-shadow: 0 0 0 0 rgba(180, 35, 24, 0.7);
    animation: pulse 1.2s ease-out infinite;
    flex: none;
  }
  .bar .dot { background: white; box-shadow: none; animation: blink 1s steps(2) infinite; }
  @keyframes pulse {
    70% { box-shadow: 0 0 0 8px rgba(180, 35, 24, 0); }
  }
  @keyframes blink { 50% { opacity: 0.35; } }
  .label { font-weight: 650; letter-spacing: -0.01em; }
  .meta { opacity: 0.9; font-variant-numeric: tabular-nums; }
  button.action, a.action {
    border: 0;
    border-radius: 999px;
    padding: 6px 12px;
    background: white;
    color: #1e1a16;
    text-decoration: none;
  }
  button.quiet {
    background: transparent;
    color: inherit;
    border: 1px solid rgba(255, 255, 255, 0.55);
  }
  .hint { font-size: 12px; opacity: 0.9; }
`;

let host;
let shadow;
let timer;
let titleTimer;
let originalTitle = "";

function mount() {
  host = document.getElementById(HOST_ID);
  if (!host) {
    host = document.createElement("div");
    host.id = HOST_ID;
    (document.documentElement || document.body).appendChild(host);
  }
  if (!host.shadowRoot) {
    shadow = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = css;
    const wrap = document.createElement("div");
    wrap.className = "wrap";
    wrap.setAttribute("role", "region");
    wrap.setAttribute("aria-label", "Lesson recorder");
    shadow.append(style, wrap);
  } else {
    shadow = host.shadowRoot;
  }
}

function render(next) {
  const state = next || { phase: "idle" };
  mount();
  const wrap = shadow.querySelector(".wrap");
  wrap.replaceChildren();
  if (state.phase === "recording" || state.phase === "starting") {
    wrap.append(bar("recording", state));
    markTitle(true);
  } else if (state.phase === "finishing" || state.phase === "transcribing" || state.phase === "saving") {
    wrap.append(workingBar(state));
    markTitle(false);
  } else if (state.phase === "done") {
    wrap.append(doneBar(state));
    markTitle(false);
  } else if (state.phase === "error") {
    wrap.append(errorBar(state));
    markTitle(false);
  } else {
    wrap.append(idlePill(state));
    markTitle(false);
  }
}

function idlePill(state) {
  const pill = document.createElement("div");
  pill.className = "pill";
  const dot = document.createElement("span");
  dot.className = "dot";
  dot.style.animation = "none";
  dot.style.background = "#1f6b4a";
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = "Record lesson";
  const button = document.createElement("button");
  button.className = "action";
  button.type = "button";
  button.textContent = "Start";
  button.addEventListener("click", () => send("start"));
  pill.append(dot, label, button);
  if (state.warning) {
    const hint = document.createElement("span");
    hint.className = "hint";
    hint.textContent = state.warning;
    pill.append(hint);
  }
  return pill;
}

function bar(kind, state) {
  const row = document.createElement("div");
  row.className = `bar ${kind}`;
  row.setAttribute("role", "status");
  row.setAttribute("aria-live", "polite");
  const dot = document.createElement("span");
  dot.className = "dot";
  dot.setAttribute("aria-hidden", "true");
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = "Recording this lesson";
  const clock = document.createElement("span");
  clock.className = "meta";
  clock.dataset.clock = "yes";
  clock.textContent = elapsed(state);
  const code = document.createElement("span");
  code.className = "meta";
  code.textContent = state.meetCode || "";
  const hint = document.createElement("span");
  hint.className = "hint";
  hint.textContent = "Your student should know this is being recorded.";
  const stop = document.createElement("button");
  stop.className = "action";
  stop.type = "button";
  stop.textContent = "Stop";
  stop.addEventListener("click", () => send("stop"));
  row.append(dot, label, clock, code, hint, stop);
  return row;
}

function workingBar(state) {
  const row = document.createElement("div");
  row.className = "bar working";
  row.setAttribute("role", "status");
  const label = document.createElement("span");
  label.className = "label";
  const messages = {
    finishing: "Sending the recording to this Mac…",
    transcribing: "Writing the transcript on this Mac…",
    saving: "Saving the transcript to Notion…",
  };
  label.textContent = messages[state.phase] || "Working…";
  row.append(label);
  if (state.warning) {
    const hint = document.createElement("span");
    hint.className = "hint";
    hint.textContent = state.warning;
    row.append(hint);
  }
  return row;
}

function doneBar(state) {
  const row = document.createElement("div");
  row.className = "bar done";
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = state.studentName
    ? `Transcript saved for ${state.studentName}`
    : state.notionStatus === "skipped"
      ? "Transcript saved on this Mac"
      : "Transcript saved";
  row.append(label);
  if (state.notionUrl) {
    const link = document.createElement("a");
    link.className = "action";
    link.href = state.notionUrl;
    link.target = "_blank";
    link.rel = "noreferrer";
    link.textContent = "Open in Notion";
    row.append(link);
  }
  row.append(dismissButton());
  return row;
}

function errorBar(state) {
  const row = document.createElement("div");
  row.className = "bar error";
  const label = document.createElement("span");
  label.className = "label";
  label.textContent = state.error || state.warning || "The lesson could not be finished.";
  row.append(label, dismissButton());
  return row;
}

function dismissButton() {
  const button = document.createElement("button");
  button.className = "action quiet";
  button.type = "button";
  button.textContent = "Hide";
  button.addEventListener("click", () => send("dismiss"));
  return button;
}

function elapsed(state) {
  if (!state.startedAt) return "00:00:00";
  return formatElapsed(Date.now() - new Date(state.startedAt).getTime());
}

function tick() {
  if (!shadow) return;
  const clock = shadow.querySelector("[data-clock]");
  if (!clock) return;
  chrome.storage.session.get("state").then((stored) => {
    if (stored.state) clock.textContent = elapsed(stored.state);
  });
}

function markTitle(recording) {
  if (!originalTitle) originalTitle = document.title.replace(/^●\s*/, "");
  if (recording) {
    if (!document.title.startsWith("● ")) document.title = `● ${document.title.replace(/^●\s*/, "")}`;
  } else if (document.title.startsWith("● ")) {
    document.title = document.title.replace(/^●\s*/, "");
  }
}

function send(type) {
  chrome.runtime.sendMessage({ type }, (response) => {
    if (chrome.runtime.lastError) {
      render({ phase: "error", error: chrome.runtime.lastError.message });
      return;
    }
    if (response && response.state) render(response.state);
    else if (response && response.error) render({ phase: "error", error: response.error });
  });
}

function watchRemoval() {
  const observer = new MutationObserver(() => {
    if (!document.documentElement.contains(host)) {
      document.documentElement.appendChild(host);
    }
  });
  observer.observe(document.documentElement, { childList: true });
}

mount();
render({ phase: "idle" });
watchRemoval();
chrome.storage.session.get("state").then((stored) => {
  if (stored.state) render(stored.state);
});
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.state) render(changes.state.newValue || { phase: "idle" });
});
timer = setInterval(tick, 1000);
titleTimer = setInterval(() => {
  chrome.storage.session.get("state").then((stored) => {
    const phase = stored.state && stored.state.phase;
    markTitle(phase === "recording" || phase === "starting");
  });
}, 2000);
setInterval(() => {
  chrome.storage.session.get("state").then((stored) => {
    const phase = stored.state && stored.state.phase;
    if (phase === "finishing" || phase === "transcribing" || phase === "saving") {
      chrome.runtime.sendMessage({ type: "poll" });
    }
  });
}, 2000);
