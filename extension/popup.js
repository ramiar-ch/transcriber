const helperLine = document.getElementById("helper");
const panel = document.getElementById("panel");

document.getElementById("settings").addEventListener("click", () => {
  chrome.runtime.openOptionsPage();
});

async function helperStatus() {
  const stored = await chrome.storage.local.get({ helperBase: DEFAULT_HELPER, helperToken: "" });
  let base;
  try {
    base = normaliseHelperUrl(stored.helperBase || DEFAULT_HELPER);
  } catch (error) {
    return { ok: false, message: error.message };
  }
  try {
    const response = await fetch(`${base}/health`, {
      headers: stored.helperToken ? { "X-Helper-Token": stored.helperToken } : {},
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) return { ok: false, message: body.error || "The helper refused the connection." };
    if (!body.readyToTranscribe) {
      return { ok: true, message: "Helper is running. Transcription is not ready yet — open its page." };
    }
    return { ok: true, message: body.notionConfigured ? "Helper is running" : "Helper is running. Notion is not set up yet." };
  } catch (error) {
    return { ok: false, message: "Helper is not running on this Mac." };
  }
}

function button(label, className, onClick) {
  const element = document.createElement("button");
  element.type = "button";
  element.className = className || "";
  element.textContent = label;
  element.addEventListener("click", onClick);
  return element;
}

function render(state, health) {
  panel.replaceChildren();
  panel.classList.toggle("recording", state.phase === "recording" || state.phase === "starting");
  const dot = document.createElement("span");
  dot.className = "dot";
  if (!health.ok) dot.classList.add("bad");
  else if (state.phase === "recording") dot.classList.add("rec");
  else if (state.phase === "error" || state.phase === "finishing" || state.phase === "transcribing") dot.classList.add("wait");
  helperLine.replaceChildren(dot, document.createTextNode(health.message));

  const title = document.createElement("p");
  const detail = document.createElement("p");
  detail.className = "muted";

  if (state.phase === "recording" || state.phase === "starting") {
    title.textContent = state.phase === "starting" ? "Starting…" : "Recording";
    const clock = document.createElement("p");
    clock.className = "clock";
    clock.id = "clock";
    clock.textContent = state.startedAt ? formatElapsed(Date.now() - new Date(state.startedAt).getTime()) : "00:00:00";
    detail.textContent = state.meetCode ? `Meet ${state.meetCode}` : "Google Meet";
    panel.append(title, clock, detail, button("Stop", "", () => send("stop")));
    return;
  }
  if (state.phase === "finishing" || state.phase === "transcribing" || state.phase === "saving") {
    const messages = {
      finishing: "Sending the recording to this Mac.",
      transcribing: "Writing the transcript on this Mac. You can leave the Meet call.",
      saving: "Saving the transcript to Notion.",
    };
    title.textContent = "Please wait";
    detail.textContent = messages[state.phase];
    panel.append(title, detail);
    if (state.warning) {
      const warning = document.createElement("p");
      warning.className = "muted";
      warning.textContent = state.warning;
      panel.append(warning);
    }
    return;
  }
  if (state.phase === "done") {
    title.textContent = state.studentName ? `Saved for ${state.studentName}` : "Transcript saved";
    detail.textContent =
      state.notionStatus === "skipped"
        ? "It is in the lessons folder on this Mac. Notion is not set up yet."
        : "The transcript is in Notion and in the lessons folder on this Mac.";
    panel.append(title, detail);
    if (state.notionUrl) {
      const link = document.createElement("a");
      link.href = state.notionUrl;
      link.target = "_blank";
      link.rel = "noreferrer";
      link.textContent = "Open in Notion";
      panel.append(link);
    }
    panel.append(button("Hide", "secondary", () => send("dismiss")));
    return;
  }
  if (state.phase === "error") {
    title.textContent = "Needs attention";
    detail.textContent = state.error || "The lesson could not be finished. The audio that reached the helper is still on this Mac.";
    panel.append(title, detail, button("Hide", "secondary", () => send("dismiss")));
    return;
  }

  title.textContent = "Ready when the call is open";
  detail.textContent = "Start from the Meet tab, or from here while that tab is open.";
  const start = button("Start recording", "", async () => {
    const tab = await meetTab();
    if (!tab) {
      detail.textContent = "Open the Google Meet call first.";
      return;
    }
    send("start", { tabId: tab.id });
  });
  if (!health.ok) start.disabled = true;
  panel.append(title, detail, start);
  if (state.warning) {
    const warning = document.createElement("p");
    warning.className = "muted";
    warning.textContent = state.warning;
    panel.append(warning);
  }
}

async function meetTab() {
  const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (active && active.url && active.url.startsWith("https://meet.google.com/")) return active;
  const tabs = await chrome.tabs.query({ url: "https://meet.google.com/*" });
  const focused = tabs.find((tab) => tab.active);
  return focused || tabs[0] || null;
}

function send(type, extra) {
  chrome.runtime.sendMessage({ type, ...(extra || {}) }, (response) => {
    if (chrome.runtime.lastError) {
      render({ phase: "error", error: chrome.runtime.lastError.message }, { ok: false, message: "Extension error" });
      return;
    }
    if (response) refresh(response.state || { phase: "idle" });
  });
}

async function refresh(knownState) {
  const health = await helperStatus();
  let state = knownState;
  if (!state) {
    const stored = await chrome.storage.session.get("state");
    state = stored.state || { phase: "idle" };
  }
  render(state, health);
}

refresh();
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.state) refresh(changes.state.newValue || { phase: "idle" });
});
setInterval(() => {
  const clock = document.getElementById("clock");
  if (!clock) return;
  chrome.storage.session.get("state").then((stored) => {
    const started = stored.state && stored.state.startedAt;
    if (started) clock.textContent = formatElapsed(Date.now() - new Date(started).getTime());
  });
}, 1000);
