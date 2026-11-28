importScripts("shared.js");

const EMPTY_STATE = {
  phase: "idle",
  sessionId: null,
  meetCode: "",
  meetUrl: "",
  title: "",
  startedAt: null,
  endedAt: null,
  error: "",
  warning: "",
  notionUrl: "",
  notionStatus: "",
  studentName: "",
  tabId: null,
};

let state = { ...EMPTY_STATE };
let pollTimer = null;

chrome.runtime.onInstalled.addListener(() => {
  flushPending().catch(() => {});
});

chrome.runtime.onStartup.addListener(() => {
  flushPending().catch(() => {});
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (state.tabId === tabId && (state.phase === "recording" || state.phase === "starting")) {
    stopRecording().catch((error) => setState({ phase: "error", error: error.message }));
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.target === "offscreen") return;
  if (message.type === "offscreen-update") {
    setState({
      warning: message.warning || "",
      phase: message.phase || state.phase,
      error: message.error || state.error,
    }).then(() => {
      if (message.phase === "transcribing") schedulePoll();
    });
    sendResponse({ ok: true });
    return;
  }
  if (message.type === "get-state") {
    sendResponse({ ok: true, state });
    return;
  }
  if (message.type === "dismiss") {
    if (state.phase === "recording" || state.phase === "starting" || state.phase === "finishing") {
      sendResponse({ ok: true, state });
      return;
    }
    setState({ ...EMPTY_STATE }).then(() => sendResponse({ ok: true, state }));
    return true;
  }

  const respond = (promise) => {
    promise.then(
      (result) => sendResponse({ ok: true, state, ...(result || {}) }),
      (error) => sendResponse({ ok: false, error: error.message, state })
    );
    return true;
  };

  if (message.type === "start" || message.type === "mic-granted") {
    const tabId = message.tabId || (sender.tab && sender.tab.id);
    if (!tabId) {
      sendResponse({ ok: false, error: "Open a Google Meet tab first.", state });
      return;
    }
    // Ask for the capture id in this turn so Chrome still treats it as the click.
    const streamPromise = chrome.tabCapture.getMediaStreamId({ targetTabId: tabId });
    return respond(startRecording(tabId, streamPromise, message.type === "mic-granted"));
  }
  if (message.type === "stop") return respond(stopRecording());
  if (message.type === "poll") return respond(poll());
  if (message.type === "allow-mic") {
    const tabId = message.tabId || state.tabId;
    return respond(openMicWindow(tabId));
  }
});

async function startRecording(tabId, streamPromise, micAlreadyGranted) {
  if (state.phase === "recording" || state.phase === "starting" || state.phase === "finishing") {
    throw new Error("A lesson is already being recorded.");
  }
  const tab = await chrome.tabs.get(tabId);
  if (!tab.url || !tab.url.startsWith("https://meet.google.com/")) {
    throw new Error("Open the Google Meet call, then press Start.");
  }
  const meetUrl = canonicalMeetUrl(tab.url);
  if (!meetUrl) {
    throw new Error("Join the Meet call first. This page does not have a meeting link yet.");
  }
  const settings = await helperSettings();
  let health;
  try {
    health = await fetchHealth(settings);
  } catch (error) {
    throw new Error(
      "The helper on this Mac is not running. Open http://127.0.0.1:17321 in Chrome. If the page does not load, run the installer again."
    );
  }
  await setState({
    phase: "starting",
    error: "",
    warning: health.readyToTranscribe
      ? ""
      : "The recording will be kept on this Mac, but transcription is not ready yet. Open the helper page for what to fix.",
    meetUrl,
    meetCode: extractMeetCode(tab.url),
    title: (tab.title || "").replace(/^●\s*/, "").replace(/ - Google Meet$/, ""),
    tabId,
    notionUrl: "",
    notionStatus: "",
    studentName: "",
    sessionId: null,
  });

  await ensureOffscreen();
  if (!micAlreadyGranted) {
    const mic = await sendOffscreen({ type: "mic-status" });
    if (!mic.granted) {
      await openMicWindow(tabId);
      await setState({
        phase: "idle",
        warning: "Chrome needs microphone permission so your voice is in the recording. Allow it, then press Start again.",
      });
      return { needsMic: true };
    }
  }

  let streamId;
  try {
    streamId = await streamPromise;
  } catch (error) {
    await setState({ phase: "error", error: "Chrome did not allow the Meet tab to be recorded. Press Start again from the Meet tab." });
    throw new Error("Chrome did not allow the Meet tab to be recorded. Press Start again from the Meet tab.");
  }

  const startedAt = new Date().toISOString();
  const created = await postJson(settings, "/api/sessions", {
    meetUrl,
    title: state.title,
    startedAt,
    timezone: "Europe/London",
  });
  await setState({ phase: "recording", sessionId: created.sessionId, startedAt });
  try {
    const started = await sendOffscreen({
      type: "start",
      streamId,
      sessionId: created.sessionId,
      helperBase: settings.base,
      helperToken: settings.token,
      meetUrl,
      title: state.title,
    });
    if (!started.ok) throw new Error(started.error || "The recording did not start.");
  } catch (error) {
    await postJson(settings, `/api/sessions/${created.sessionId}/finish`, {
      endedAt: new Date().toISOString(),
      expectedChunks: 0,
    }).catch(() => {});
    await setState({ phase: "error", error: error.message, sessionId: created.sessionId });
    throw error;
  }
  return { ok: true };
}

async function stopRecording() {
  if (!state.sessionId || (state.phase !== "recording" && state.phase !== "starting")) {
    return { state };
  }
  await setState({ phase: "finishing", error: "" });
  const response = await sendOffscreen({ type: "stop" });
  if (!response.ok) {
    await setState({ phase: "error", error: response.error || "The recording could not be stopped." });
    throw new Error(response.error || "The recording could not be stopped.");
  }
  await setState({ phase: "finishing", endedAt: new Date().toISOString() });
  schedulePoll();
  return { state };
}

async function poll() {
  if (!state.sessionId) return { state };
  if (!["finishing", "transcribing", "saving"].includes(state.phase)) return { state };
  try {
    const settings = await helperSettings();
    const response = await fetch(`${settings.base}/api/sessions/${state.sessionId}`, {
      headers: authHeaders(settings.token),
    });
    if (!response.ok) return { state };
    const body = await response.json();
    const phase = mapPhase(body);
    await setState({
      phase,
      notionUrl: body.notionUrl || "",
      notionStatus: body.notionStatus || "",
      studentName: body.studentName || "",
      error: phase === "error" ? body.error || body.notionError || "The lesson could not be finished." : "",
      warning: body.notionStatus === "skipped" ? body.notionError || "" : state.warning,
    });
    if (phase === "finishing" || phase === "transcribing" || phase === "saving") schedulePoll();
  } catch (error) {
    await setState({
      warning: "Still waiting for the helper on this Mac. The audio already sent is safe.",
    });
    schedulePoll();
  }
  return { state };
}

function mapPhase(body) {
  if (body.status === "done") return body.notionStatus === "error" ? "error" : "done";
  if (body.status === "error") return "error";
  if (body.status === "saving") return "saving";
  if (body.status === "transcribing" || body.status === "finalizing") return "transcribing";
  return "finishing";
}

function schedulePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(() => {
    poll().catch(() => {});
  }, 2000);
}

async function flushPending() {
  try {
    await ensureOffscreen();
    await sendOffscreen({ type: "flush" });
  } catch (error) {
    // The offscreen document will try again the next time Chrome starts.
  }
}

async function ensureOffscreen() {
  const contexts = await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
  if (contexts.length > 0) return;
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
    justification: "Record the Meet tab and the microphone, mix them, and keep the meeting audible.",
  });
}

async function sendOffscreen(message) {
  let lastError = "The recorder did not respond.";
  for (let attempt = 0; attempt < 25; attempt += 1) {
    try {
      const response = await chrome.runtime.sendMessage({ target: "offscreen", ...message });
      if (response && response.from === "offscreen") return response;
    } catch (error) {
      lastError = error.message || lastError;
    }
    await delay(80);
  }
  throw new Error(lastError);
}

async function openMicWindow(tabId) {
  await chrome.windows.create({
    url: chrome.runtime.getURL(`mic.html?tabId=${encodeURIComponent(tabId || "")}`),
    type: "popup",
    width: 460,
    height: 420,
    focused: true,
  });
  return { opened: true };
}

async function helperSettings() {
  const stored = await chrome.storage.local.get({
    helperBase: DEFAULT_HELPER,
    helperToken: "",
  });
  return {
    base: normaliseHelperUrl(stored.helperBase || DEFAULT_HELPER),
    token: (stored.helperToken || "").trim(),
  };
}

function authHeaders(token, extra) {
  return {
    ...(token ? { "X-Helper-Token": token } : {}),
    ...(extra || {}),
  };
}

async function fetchHealth(settings) {
  const response = await fetch(`${settings.base}/health`, { headers: authHeaders(settings.token) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || "The helper refused the connection.");
  return body;
}

async function postJson(settings, path, payload) {
  const response = await fetch(`${settings.base}${path}`, {
    method: "POST",
    headers: authHeaders(settings.token, { "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || "The helper could not save that request.");
  return body;
}

async function setState(patch) {
  state = { ...state, ...patch };
  await chrome.storage.session.set({ state });
  await updateBadge();
  return state;
}

async function updateBadge() {
  let text = "";
  let color = "#1f6b4a";
  if (state.phase === "recording" || state.phase === "starting") {
    text = "REC";
    color = "#b42318";
  } else if (state.phase === "finishing" || state.phase === "transcribing" || state.phase === "saving") {
    text = "...";
    color = "#8a5a12";
  } else if (state.phase === "error") {
    text = "!";
    color = "#b42318";
  }
  await chrome.action.setBadgeText({ text });
  await chrome.action.setBadgeBackgroundColor({ color });
  const titles = {
    recording: "Recording this lesson",
    starting: "Starting the recording",
    finishing: "Sending the recording to this Mac",
    transcribing: "Transcribing on this Mac",
    saving: "Saving the transcript to Notion",
    done: "Transcript saved",
    error: "Lesson transcriber needs attention",
    idle: "Meet Lesson Transcriber",
  };
  await chrome.action.setTitle({ title: titles[state.phase] || titles.idle });
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

console.info("Meet Lesson Transcriber ready");
loadState().catch(() => {});

async function loadState() {
  const stored = await chrome.storage.session.get("state");
  if (stored.state) state = { ...EMPTY_STATE, ...stored.state };
  await updateBadge();
  if (["finishing", "transcribing", "saving"].includes(state.phase)) schedulePoll();
}
