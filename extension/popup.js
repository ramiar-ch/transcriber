const $ = (id) => document.getElementById(id);

const MODEL_CHOICES = ["small.en", "medium.en", "large-v3-turbo"];

let helperBase = DEFAULT_HELPER;
let helperToken = "";
let helperOk = false;
let meetCode = "";
let meetTabId = null;
let currentState = { phase: "idle" };
let needsMic = false;
let settingsCache = null;
let downloadTimer = null;
let clockTimer = null;

function tokenHeaders(extra) {
  return { ...(helperToken ? { "X-Helper-Token": helperToken } : {}), ...(extra || {}) };
}

async function helperGet(path) {
  const response = await fetch(`${helperBase}${path}`, { headers: tokenHeaders() });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `The helper returned ${response.status}.`);
  return body;
}

async function helperPost(path, payload) {
  const response = await fetch(`${helperBase}${path}`, {
    method: "POST",
    headers: tokenHeaders(payload === undefined ? {} : { "Content-Type": "application/json" }),
    ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `The helper returned ${response.status}.`);
  return body;
}

function send(type, extra) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type, ...(extra || {}) }, (response) => {
      if (chrome.runtime.lastError) {
        resolve({ ok: false, error: chrome.runtime.lastError.message });
        return;
      }
      resolve(response || { ok: false });
    });
  });
}

/* ---------- theme ---------- */

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === "light" ? "light" : "";
  const icon = theme === "light" ? "☀" : "☾";
  $("theme").textContent = icon;
  $("theme2").textContent = icon;
}

async function toggleTheme() {
  const stored = await chrome.storage.local.get({ theme: "dark" });
  const next = stored.theme === "light" ? "dark" : "light";
  await chrome.storage.local.set({ theme: next });
  applyTheme(next);
}

/* ---------- main view ---------- */

async function meetTab() {
  const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (active && active.url && active.url.startsWith("https://meet.google.com/")) return active;
  const tabs = await chrome.tabs.query({ url: "https://meet.google.com/*" });
  const focused = tabs.find((tab) => tab.active);
  return focused || tabs[0] || null;
}

function showBanner(text) {
  const banner = $("banner");
  if (text) {
    banner.textContent = text;
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

function render() {
  const view = statusView({ state: currentState, helperOk, meetCode });
  const phase = currentState.phase || "idle";

  const label = $("statusLabel");
  label.replaceChildren();
  if (phase === "recording" || phase === "starting") {
    const dot = document.createElement("span");
    dot.className = "rec-dot";
    label.append(dot, document.createTextNode("Recording"));
  } else {
    label.textContent = "Status";
  }
  $("statusCard").classList.toggle("recording", phase === "recording" || phase === "starting");
  $("statusSub").textContent = view.sub || "";

  const big = $("statusBig");
  big.className = `big ${view.tone}`;
  if (phase === "finishing" || phase === "transcribing" || phase === "saving") {
    big.classList.add("small");
  }
  big.textContent = view.big;

  const startBtn = $("startBtn");
  startBtn.hidden = !view.startVisible;
  startBtn.disabled = !view.startEnabled;
  $("stopBtn").hidden = !view.stopVisible;
  $("doneBtn").hidden = phase !== "done";
  $("readyNote").hidden = !(view.startVisible && view.startEnabled);

  const notionLink = $("notionLink");
  if (phase === "done" && currentState.notionUrl) {
    notionLink.href = currentState.notionUrl;
    notionLink.hidden = false;
  } else {
    notionLink.hidden = true;
  }

  const micLine = $("micLine");
  if ((phase === "recording" || phase === "starting") && currentState.micLabel) {
    micLine.textContent = `${currentState.micLabel} + Meet tab audio`;
    micLine.hidden = false;
  } else {
    micLine.hidden = true;
  }

  const retryRow = $("retryRow");
  const micPermRow = $("micPermRow");
  micPermRow.hidden = !needsMic;
  retryRow.hidden = !(phase === "error" || (!helperOk && phase === "idle")) || needsMic;
  if (needsMic) {
    showBanner("Chrome needs microphone permission once.");
  } else {
    showBanner(view.banner);
  }

  if (clockTimer) {
    clearInterval(clockTimer);
    clockTimer = null;
  }
  if (phase === "recording" || phase === "starting") {
    const tick = () => {
      const started = currentState.startedAt;
      big.textContent = started ? formatElapsed(Date.now() - new Date(started).getTime()) : "00:00:00";
    };
    tick();
    clockTimer = setInterval(tick, 1000);
  }
}

async function refresh() {
  const response = await send("get-state");
  if (response && response.state) currentState = response.state;
  const tab = await meetTab().catch(() => null);
  meetTabId = tab ? tab.id : null;
  meetCode = tab ? extractMeetCode(tab.url) : "";
  try {
    const health = await helperGet("/health");
    helperOk = true;
  } catch (error) {
    helperOk = false;
  }
  render();
  loadNotionSwitch().catch(() => {});
}

/* ---------- actions ---------- */

$("startBtn").addEventListener("click", async () => {
  $("startBtn").disabled = true;
  const response = await send("start", { tabId: meetTabId });
  if (response && response.needsMic) {
    needsMic = true;
  } else if (response && !response.ok && response.error) {
    showBanner(response.error);
  }
  if (response && response.state) currentState = response.state;
  render();
});

$("stopBtn").addEventListener("click", async () => {
  const response = await send("stop");
  if (response && response.state) currentState = response.state;
  render();
});

$("doneBtn").addEventListener("click", async () => {
  const response = await send("dismiss");
  needsMic = false;
  if (response && response.state) currentState = response.state;
  render();
});

$("retryBtn").addEventListener("click", async () => {
  if (currentState.sessionId) {
    const response = await send("retry");
    if (response && response.state) currentState = response.state;
    if (response && !response.ok && response.error) showBanner(response.error);
    render();
  } else {
    await send("dismiss");
    await refresh();
  }
});

$("micPermBtn").addEventListener("click", () => {
  chrome.tabs.create({ url: chrome.runtime.getURL("mic.html") });
});

$("openFolder").addEventListener("click", async () => {
  try {
    await helperPost("/api/open-folder");
  } catch (error) {
    showBanner(error.message);
  }
});

/* ---------- send to Notion switch ---------- */

const notionSwitch = $("notionSwitch");
function paintNotionSwitch(on) {
  notionSwitch.classList.toggle("off", !on);
  notionSwitch.setAttribute("aria-checked", String(on));
  notionSwitch.dataset.on = on ? "1" : "0";
}

async function loadNotionSwitch() {
  const body = await helperGet("/api/settings");
  settingsCache = body;
  paintNotionSwitch(!!body.settings.send_to_notion);
  notionSwitch.disabled = false;
}

notionSwitch.addEventListener("click", async () => {
  const next = notionSwitch.dataset.on !== "1";
  paintNotionSwitch(next);
  try {
    await helperPost("/api/settings", { send_to_notion: next });
  } catch (error) {
    paintNotionSwitch(!next);
    showBanner(error.message);
  }
});

/* ---------- settings view ---------- */

const fields = {};
for (const key of [
  "storage_dir",
  "retention_days",
  "initial_prompt",
  "whisper_threads",
  "students_title_property",
  "students_link_property",
]) {
  fields[key] = $(`s_${key}`);
}

function paintSwitch(element, on) {
  element.classList.toggle("off", !on);
  element.setAttribute("aria-checked", String(on));
  element.dataset.on = on ? "1" : "0";
}
function switchOn(element) {
  return element.dataset.on === "1";
}
for (const key of ["keep_forever", "delete_transcripts", "keep_wav", "whisper_use_gpu"]) {
  const element = $(`s_${key}`);
  element.addEventListener("click", () => {
    paintSwitch(element, !switchOn(element));
    if (key === "keep_forever") paintRetentionRows();
  });
}

function paintRetentionRows() {
  const forever = switchOn($("s_keep_forever"));
  $("row_retention").hidden = forever;
  $("row_delete_transcripts").hidden = forever;
}

function paintModel(model) {
  for (const button of $("s_model").children) {
    button.classList.toggle("on", button.dataset.model === model);
  }
  $("s_model").dataset.value = model;
  const missing = settingsCache && settingsCache.readOnly && settingsCache.readOnly.models[model] === false;
  $("row_download").hidden = !missing;
}

for (const model of MODEL_CHOICES) {
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.model = model;
  button.textContent = model.replace(".en", "").replace("large-v3-turbo", "large-v3-turbo");
  button.addEventListener("click", () => paintModel(model));
  $("s_model").append(button);
}

$("downloadBtn").addEventListener("click", async () => {
  const model = $("s_model").dataset.value;
  try {
    await helperPost("/api/models/download", { model });
    $("row_progress").hidden = false;
    pollDownload();
  } catch (error) {
    $("settingsBanner").textContent = error.message;
    $("settingsBanner").hidden = false;
  }
});

function pollDownload() {
  if (downloadTimer) clearInterval(downloadTimer);
  downloadTimer = setInterval(async () => {
    try {
      const progress = await helperGet("/api/models/download");
      const bar = $("downloadBar");
      const pct = progress.total ? Math.min(100, Math.round((progress.bytes / progress.total) * 100)) : 0;
      bar.style.width = `${pct}%`;
      if (progress.state === "done") {
        clearInterval(downloadTimer);
        downloadTimer = null;
        $("row_progress").hidden = true;
        if (settingsCache && settingsCache.readOnly) settingsCache.readOnly.models[progress.model] = true;
        paintModel(progress.model || $("s_model").dataset.value);
      } else if (progress.state === "error") {
        clearInterval(downloadTimer);
        downloadTimer = null;
        $("row_progress").hidden = true;
        $("settingsBanner").textContent = progress.error || "The model could not be downloaded.";
        $("settingsBanner").hidden = false;
      }
    } catch (error) {
      clearInterval(downloadTimer);
      downloadTimer = null;
    }
  }, 800);
}

async function openSettings() {
  $("view-main").hidden = true;
  $("view-settings").hidden = false;
  $("settingsBanner").hidden = true;
  const stored = await chrome.storage.local.get({ helperBase: DEFAULT_HELPER, helperToken: "" });
  $("s_helperBase").value = stored.helperBase || DEFAULT_HELPER;
  $("s_helperToken").value = stored.helperToken || "";
  try {
    const body = await helperGet("/api/settings");
    settingsCache = body;
    const s = body.settings;
    fields.storage_dir.value = s.storage_dir || "";
    fields.initial_prompt.value = s.initial_prompt || "";
    fields.whisper_threads.value = s.whisper_threads;
    fields.students_title_property.value = s.students_title_property || "";
    fields.students_link_property.value = s.students_link_property || "";
    paintSwitch($("s_keep_forever"), s.retention_days === 0);
    fields.retention_days.value = s.retention_days === 0 ? 90 : s.retention_days;
    paintRetentionRows();
    paintSwitch($("s_delete_transcripts"), !!s.delete_transcripts);
    paintSwitch($("s_keep_wav"), !!s.keep_wav);
    paintSwitch($("s_whisper_use_gpu"), !!s.whisper_use_gpu);
    paintModel(s.whisper_model);
    const notion = $("s_notion_status");
    if (body.readOnly.notionConfigured) {
      notion.textContent = "● Connected";
      notion.className = "ok";
    } else {
      notion.textContent = "Not connected — set the token in ~/.meet-transcriber/config.json";
      notion.className = "sub";
    }
    $("s_port").textContent = body.readOnly.port;
  } catch (error) {
    $("settingsBanner").textContent = error.message;
    $("settingsBanner").hidden = false;
  }
}

$("gear").addEventListener("click", openSettings);
$("back").addEventListener("click", () => {
  $("view-settings").hidden = true;
  $("view-main").hidden = false;
  refresh();
});

$("saveBtn").addEventListener("click", async () => {
  const banner = $("settingsBanner");
  banner.hidden = true;
  let base;
  try {
    base = normaliseHelperUrl($("s_helperBase").value.trim());
  } catch (error) {
    banner.textContent = error.message;
    banner.hidden = false;
    return;
  }
  const updates = {};
  if (settingsCache && settingsCache.settings) {
    const s = settingsCache.settings;
    const candidate = {
      storage_dir: fields.storage_dir.value.trim(),
      retention_days: switchOn($("s_keep_forever")) ? 0 : Number(fields.retention_days.value) || 90,
      delete_transcripts: switchOn($("s_keep_forever")) ? s.delete_transcripts : switchOn($("s_delete_transcripts")),
      keep_wav: switchOn($("s_keep_wav")),
      whisper_model: $("s_model").dataset.value,
      initial_prompt: fields.initial_prompt.value,
      whisper_use_gpu: switchOn($("s_whisper_use_gpu")),
      whisper_threads: Number(fields.whisper_threads.value) || 0,
      students_title_property: fields.students_title_property.value.trim(),
      students_link_property: fields.students_link_property.value.trim(),
    };
    for (const [key, value] of Object.entries(candidate)) {
      if (value !== s[key]) updates[key] = value;
    }
  }
  try {
    if (Object.keys(updates).length) {
      const body = await helperPost("/api/settings", updates);
      settingsCache = body;
    }
    await chrome.storage.local.set({ helperBase: base, helperToken: $("s_helperToken").value.trim() });
    helperBase = base;
    helperToken = $("s_helperToken").value.trim();
    banner.hidden = true;
    $("saveBtn").textContent = "Saved ✓";
    setTimeout(() => {
      $("saveBtn").textContent = "Save";
    }, 1500);
  } catch (error) {
    banner.textContent = error.message;
    banner.hidden = false;
  }
});

$("theme").addEventListener("click", toggleTheme);
$("theme2").addEventListener("click", toggleTheme);

/* ---------- boot ---------- */

(async () => {
  const stored = await chrome.storage.local.get({ helperBase: DEFAULT_HELPER, helperToken: "", theme: "dark" });
  try {
    helperBase = normaliseHelperUrl(stored.helperBase || DEFAULT_HELPER);
  } catch (error) {
    helperBase = DEFAULT_HELPER;
  }
  helperToken = (stored.helperToken || "").trim();
  applyTheme(stored.theme);
  notionSwitch.disabled = true;
  await refresh();
})();

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.state) {
    currentState = changes.state.newValue || { phase: "idle" };
    render();
  }
});
