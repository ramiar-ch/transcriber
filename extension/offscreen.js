/* Mixes Meet tab audio with the microphone and uploads short pieces to the helper.
   Tab capture mutes the Meet tab, so the tab audio is also played back here. */

const SEGMENT_MS = 10000;

let active = null;
let stopping = false;
let chunkIndex = 0;
let uploadChain = Promise.resolve();
let rotation = Promise.resolve();

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || message.target !== "offscreen") return;
  handle(message).then(
    (result) => sendResponse({ from: "offscreen", ok: true, ...(result || {}) }),
    (error) => sendResponse({ from: "offscreen", ok: false, error: error.message || "The recorder failed." })
  );
  return true;
});

async function handle(message) {
  if (message.type === "mic-status") {
    try {
      const status = await navigator.permissions.query({ name: "microphone" });
      return { granted: status.state === "granted" };
    } catch (error) {
      return { granted: false };
    }
  }
  if (message.type === "start") return startCapture(message);
  if (message.type === "stop") return stopCapture();
  if (message.type === "flush") {
    await flushPending();
    return { flushed: true };
  }
  throw new Error("Unknown recorder request.");
}

async function startCapture(message) {
  if (active) throw new Error("A lesson is already being recorded.");
  stopping = false;
  chunkIndex = 0;
  const tabStream = await captureTab(message.streamId);
  const BUILT_IN_MIC_ERROR =
    "Could not find this Mac's built-in microphone. The recorder only uses the built-in microphone and will not use an iPhone or any other microphone.";
  const MIC_PERMISSION_ERROR =
    "Microphone permission was blocked. Allow the microphone for Chrome, then press Start again.";
  let devices;
  try {
    devices = await navigator.mediaDevices.enumerateDevices();
  } catch (error) {
    stopTracks(tabStream);
    throw new Error(BUILT_IN_MIC_ERROR);
  }
  if (micLabelsHidden(devices)) {
    stopTracks(tabStream);
    throw new Error(MIC_PERMISSION_ERROR);
  }
  const mic = pickBuiltInMicrophone(devices);
  if (!mic) {
    stopTracks(tabStream);
    throw new Error(BUILT_IN_MIC_ERROR);
  }
  let micStream;
  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        deviceId: { exact: mic.deviceId },
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });
  } catch (error) {
    stopTracks(tabStream);
    if (error && (error.name === "OverconstrainedError" || error.name === "NotFoundError")) {
      throw new Error(BUILT_IN_MIC_ERROR);
    }
    throw new Error(MIC_PERMISSION_ERROR);
  }
  const [micTrack] = micStream.getAudioTracks();
  const micSettings = micTrack && micTrack.getSettings ? micTrack.getSettings() : {};
  if (
    !micTrack ||
    (micSettings.deviceId && micSettings.deviceId !== mic.deviceId) ||
    /iphone|ipad|continuity/i.test(micTrack.label || "")
  ) {
    stopTracks(tabStream);
    stopTracks(micStream);
    throw new Error(BUILT_IN_MIC_ERROR);
  }
  const micLabel = micTrack.label || mic.label || "Built-in microphone";

  const context = new AudioContext();
  await context.resume();
  const tabSource = context.createMediaStreamSource(tabStream);
  const micSource = context.createMediaStreamSource(micStream);
  const destination = context.createMediaStreamDestination();
  // Play the Meet tab back. Capture mutes it, and the microphone is not sent to the speakers.
  tabSource.connect(context.destination);
  tabSource.connect(destination);
  micSource.connect(destination);
  if (context.state !== "running") {
    stopTracks(tabStream);
    stopTracks(micStream);
    context.close();
    throw new Error("Chrome could not keep the meeting audible. Press Start again.");
  }

  const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
    ? "audio/webm;codecs=opus"
    : "audio/webm";
  active = {
    tabStream,
    micStream,
    context,
    tabSource,
    micSource,
    destination,
    mimeType,
    sessionId: message.sessionId,
    helperBase: message.helperBase,
    helperToken: message.helperToken || "",
    meetUrl: message.meetUrl || "",
    title: message.title || "",
    finishSegment: null,
  };
  await idbPutSession(sessionRecord());
  const [track] = tabStream.getAudioTracks();
  if (track) {
    track.addEventListener("ended", () => {
      if (active && !stopping) stopCapture().catch(() => {});
    });
  }
  rotation = rotateLoop();
  return { started: true, micLabel };
}

async function rotateLoop() {
  while (active && !stopping) {
    let blob = null;
    try {
      blob = await recordSegment();
    } catch (error) {
      notify({ warning: error.message });
      break;
    }
    if (!active) break;
    if (blob && blob.size > 0) {
      const index = chunkIndex;
      chunkIndex += 1;
      const session = sessionRecord();
      try {
        await idbPutChunk({
          id: `${session.id}:${index}`,
          sessionId: session.id,
          index,
          blob,
        });
      } catch (error) {
        notify({ warning: "Could not store an audio piece in Chrome. It will still be sent if the helper is running." });
      }
      uploadChain = uploadChain.then(() => sendChunk(session, index, blob));
    }
  }
}

function recordSegment() {
  const session = active;
  return new Promise((resolve, reject) => {
    let settled = false;
    let recorder;
    try {
      recorder = new MediaRecorder(session.destination.stream, {
        mimeType: session.mimeType,
        audioBitsPerSecond: 64000,
      });
    } catch (error) {
      reject(error);
      return;
    }
    const finish = () => {
      if (settled) return;
      if (recorder.state === "inactive") {
        settled = true;
        resolve(null);
        return;
      }
      recorder.addEventListener(
        "dataavailable",
        (event) => {
          if (settled) return;
          settled = true;
          resolve(event.data && event.data.size ? event.data : null);
        },
        { once: true }
      );
      try {
        recorder.stop();
      } catch (error) {
        settled = true;
        resolve(null);
      }
    };
    const timer = setTimeout(finish, SEGMENT_MS);
    session.finishSegment = () => {
      clearTimeout(timer);
      finish();
    };
    recorder.addEventListener("error", () => {
      clearTimeout(timer);
      if (settled) return;
      settled = true;
      reject(new Error("Chrome stopped the recording."));
    });
    recorder.start();
  });
}

async function stopCapture() {
  if (!active && uploadChain) {
    await uploadChain.catch(() => {});
    return { stopped: true };
  }
  stopping = true;
  const session = active ? sessionRecord() : null;
  const expected = () => chunkIndex;
  if (active && active.finishSegment) active.finishSegment();
  try {
    await rotation;
  } catch (error) {
    notify({ warning: error.message });
  }
  releaseAudio();
  const count = expected();
  uploadChain = uploadChain
    .then(() => finishSession(session, count))
    .then(async () => {
      if (session) await idbDeleteSession(session.id);
      notify({ phase: "transcribing", warning: "", sessionId: session && session.id });
    })
    .catch((error) => {
      notify({
        phase: "finishing",
        warning: `${error.message} Audio already captured stays in Chrome and will be sent when the helper is back.`,
      });
    });
  return { stopped: true, pending: true };
}

function releaseAudio() {
  if (!active) return;
  try {
    active.tabSource.disconnect();
    active.micSource.disconnect();
  } catch (error) {
    // Already disconnected.
  }
  stopTracks(active.tabStream);
  stopTracks(active.micStream);
  active.context.close().catch(() => {});
  active = null;
}

async function flushPending() {
  if (active) return;
  const sessions = await idbAllSessions();
  const chunks = await idbAllChunks();
  for (const session of sessions) {
    if (!session.helperBase || !session.id) {
      if (session.id) await idbDeleteSession(session.id);
      continue;
    }
    const mine = chunks.filter((chunk) => chunk.sessionId === session.id).sort((a, b) => a.index - b.index);
    let highest = -1;
    for (const chunk of mine) {
      await sendChunk(session, chunk.index, chunk.blob);
      highest = Math.max(highest, chunk.index);
    }
    const expected = highest >= 0 ? highest + 1 : session.expectedChunks || 0;
    await finishSession(session, expected);
    await idbDeleteSession(session.id);
  }
}

async function sendChunk(session, index, blob) {
  try {
    await uploadChunk(session, index, blob);
  } finally {
    await idbDeleteChunk(`${session.id}:${index}`).catch(() => {});
  }
}

async function uploadChunk(session, index, blob) {
  let delayMs = 400;
  for (;;) {
    try {
      const response = await fetch(`${session.helperBase}/api/sessions/${session.id}/chunks`, {
        method: "POST",
        headers: {
          "Content-Type": blob.type || "application/octet-stream",
          "X-Chunk-Index": String(index),
          ...tokenHeader(session.helperToken),
        },
        body: blob,
      });
      if (response.ok || response.status === 409) {
        notify({ warning: "" });
        return;
      }
      const body = await response.json().catch(() => ({}));
      const message = body.error || `The helper returned ${response.status}.`;
      if (response.status >= 400 && response.status < 500 && response.status !== 429) {
        notify({ warning: message });
        return;
      }
      throw new Error(message);
    } catch (error) {
      notify({
        warning:
          "The helper is not accepting audio right now. Recording continues, and each piece is kept until it can be sent.",
      });
      await sleep(delayMs);
      delayMs = Math.min(delayMs * 2, 5000);
    }
  }
}

async function finishSession(session, expectedChunks) {
  if (!session) return;
  let delayMs = 400;
  for (;;) {
    try {
      const response = await fetch(`${session.helperBase}/api/sessions/${session.id}/finish`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...tokenHeader(session.helperToken),
        },
        body: JSON.stringify({
          endedAt: new Date().toISOString(),
          expectedChunks,
        }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || "The helper could not finish the lesson.");
      }
      return response.json();
    } catch (error) {
      notify({ warning: error.message });
      await sleep(delayMs);
      delayMs = Math.min(delayMs * 2, 5000);
    }
  }
}

function sessionRecord() {
  return {
    id: active.sessionId,
    helperBase: active.helperBase,
    helperToken: active.helperToken,
    meetUrl: active.meetUrl,
    title: active.title,
  };
}

function tokenHeader(token) {
  return token ? { "X-Helper-Token": token } : {};
}

async function captureTab(streamId) {
  const attempts = [
    {
      audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } },
      video: false,
    },
    {
      audio: { chromeMediaSource: "tab", chromeMediaSourceId: streamId },
      video: false,
    },
  ];
  let lastError = null;
  for (const constraints of attempts) {
    try {
      return await navigator.mediaDevices.getUserMedia(constraints);
    } catch (error) {
      lastError = error;
    }
  }
  throw new Error(
    lastError && lastError.message
      ? `Could not capture the Meet tab. ${lastError.message}`
      : "Could not capture the Meet tab."
  );
}

function stopTracks(stream) {
  if (!stream) return;
  stream.getTracks().forEach((track) => track.stop());
}

function notify(patch) {
  chrome.runtime.sendMessage({ type: "offscreen-update", ...patch }).catch(() => {});
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

flushPending().catch(() => {});
