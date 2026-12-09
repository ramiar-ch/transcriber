/* Shared by the extension pages and by node tests. No Chrome APIs. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    Object.assign(root, api);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const DEFAULT_HELPER = "http://127.0.0.1:17321";
  const CODE = /[a-zA-Z]{3}-[a-zA-Z]{4}-[a-zA-Z]{3}/;

  function extractMeetCode(value) {
    if (!value) return "";
    const match = String(value).match(CODE);
    return match ? match[0].toLowerCase() : "";
  }

  function meetKey(value) {
    if (!value) return "";
    const code = extractMeetCode(value);
    if (code) return `code:${code}`;
    let url;
    try {
      url = new URL(String(value).trim());
    } catch (error) {
      return "";
    }
    const host = url.hostname.toLowerCase().replace(/^www\./, "");
    if (host !== "meet.google.com") return "";
    const path = url.pathname.replace(/^\/+|\/+$/g, "").toLowerCase();
    return path ? `path:${path}` : "";
  }

  function canonicalMeetUrl(value) {
    const key = meetKey(value);
    if (key.startsWith("code:")) return `https://meet.google.com/${key.slice(5)}`;
    if (key.startsWith("path:")) return `https://meet.google.com/${key.slice(5)}`;
    return "";
  }

  function normaliseHelperUrl(value) {
    let url;
    try {
      url = new URL(value);
    } catch (error) {
      throw new Error("The helper address is not a valid URL.");
    }
    if (url.protocol !== "http:") {
      throw new Error("The helper address must start with http://");
    }
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      throw new Error("The helper must stay on this Mac (127.0.0.1).");
    }
    url.hostname = "127.0.0.1";
    url.username = "";
    url.password = "";
    url.pathname = "";
    url.search = "";
    url.hash = "";
    return url.origin;
  }

  const PHONE_MIC = /iphone|ipad|continuity/i;
  const BUILT_IN_MIC = /\(built-in\)|built-in microphone|macbook.*microphone/i;

  function pickBuiltInMicrophone(devices) {
    if (!Array.isArray(devices)) return null;
    for (const device of devices) {
      if (!device || device.kind !== "audioinput") continue;
      const label = device.label || "";
      if (device.deviceId === "default" || device.deviceId === "communications") continue;
      if (/^Default - |^Communications - /.test(label)) continue;
      if (PHONE_MIC.test(label)) continue;
      if (BUILT_IN_MIC.test(label)) return device;
    }
    return null;
  }

  function micLabelsHidden(devices) {
    if (!Array.isArray(devices)) return false;
    const inputs = devices.filter((device) => device && device.kind === "audioinput");
    return inputs.length > 0 && inputs.every((device) => !(device.label || "").trim());
  }

  function statusView({ state, helperOk, meetCode }) {
    const current = state || {};
    const phase = current.phase || "idle";
    const hidden = { startVisible: false, startEnabled: false, stopVisible: false };
    if (phase === "recording" || phase === "starting") {
      return {
        big: "00:00:00",
        tone: "red",
        sub: meetCode ? `Meet · ${meetCode}` : "Google Meet",
        ...hidden,
        stopVisible: true,
        banner: "",
      };
    }
    if (phase === "finishing" || phase === "transcribing" || phase === "saving") {
      const big = {
        finishing: "Sending…",
        transcribing: "Transcribing…",
        saving: "Saving to Notion…",
      }[phase];
      return { big, tone: "amber", sub: current.warning || "", ...hidden, banner: "" };
    }
    if (phase === "done") {
      return {
        big: "Saved",
        tone: "green",
        sub: current.studentName || "Unmatched lesson",
        ...hidden,
        banner: "",
      };
    }
    if (phase === "error") {
      return {
        big: "Error",
        tone: "grey",
        sub: "",
        ...hidden,
        banner: current.error || "The lesson could not be finished.",
      };
    }
    if (!helperOk) {
      return {
        big: "N/A",
        tone: "grey",
        sub: "The helper is not running",
        startVisible: true,
        startEnabled: false,
        stopVisible: false,
        banner: "The helper isn't running on this Mac. Run scripts/start-helper.sh.",
      };
    }
    if (meetCode) {
      return {
        big: "Ready",
        tone: "green",
        sub: `Meet · ${meetCode}`,
        startVisible: true,
        startEnabled: true,
        stopVisible: false,
        banner: "",
      };
    }
    return {
      big: "N/A",
      tone: "grey",
      sub: "No Meet tab open",
      startVisible: true,
      startEnabled: false,
      stopVisible: false,
      banner: "Open the Google Meet call, then press Start.",
    };
  }

  function formatElapsed(ms) {
    const total = Math.max(0, Math.floor(Number(ms) / 1000) || 0);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    return [hours, minutes, seconds].map((part) => String(part).padStart(2, "0")).join(":");
  }

  return {
    DEFAULT_HELPER,
    extractMeetCode,
    meetKey,
    canonicalMeetUrl,
    normaliseHelperUrl,
    pickBuiltInMicrophone,
    micLabelsHidden,
    statusView,
    formatElapsed,
  };
});
