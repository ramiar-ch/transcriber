const test = require("node:test");
const assert = require("node:assert/strict");
const {
  canonicalMeetUrl,
  extractMeetCode,
  formatElapsed,
  meetKey,
  micLabelsHidden,
  normaliseHelperUrl,
  statusView,
  pickBuiltInMicrophone,
} = require("./shared.js");

test("meet codes ignore query strings and case", () => {
  assert.equal(extractMeetCode("https://meet.google.com/AbC-DeFg-HiJ?authuser=0"), "abc-defg-hij");
  assert.equal(meetKey("ABC-DEFG-HIJ"), meetKey("https://meet.google.com/abc-defg-hij?hs=1"));
  assert.equal(canonicalMeetUrl("https://meet.google.com/abc-defg-hij?authuser=0"), "https://meet.google.com/abc-defg-hij");
});

test("nickname links keep their path", () => {
  assert.equal(canonicalMeetUrl("https://meet.google.com/lookup/My-Class"), "https://meet.google.com/lookup/my-class");
});

test("helper addresses stay on this machine", () => {
  assert.equal(normaliseHelperUrl("http://localhost:17321/ignored"), "http://127.0.0.1:17321");
  assert.throws(() => normaliseHelperUrl("https://127.0.0.1:17321"), /http:\/\//);
  assert.throws(() => normaliseHelperUrl("http://192.168.1.20:17321"), /127\.0\.0\.1/);
});

test("elapsed time is a clock", () => {
  assert.equal(formatElapsed(0), "00:00:00");
  assert.equal(formatElapsed(1000), "00:00:01");
  assert.equal(formatElapsed(3661000), "01:01:01");
});

const BUILT_IN = { deviceId: "mba", kind: "audioinput", label: "MacBook Air Microphone (Built-in)" };
const IPHONE = { deviceId: "iph", kind: "audioinput", label: "Ramiar’s iPhone Microphone" };

test("the built-in microphone wins over the iPhone and default pseudo-device", () => {
  const devices = [
    { deviceId: "default", kind: "audioinput", label: "Default - Ramiar’s iPhone Microphone" },
    IPHONE,
    BUILT_IN,
  ];
  assert.equal(pickBuiltInMicrophone(devices), BUILT_IN);
});

test("an iPhone alone is never picked", () => {
  assert.equal(pickBuiltInMicrophone([IPHONE]), null);
});

test("a renamed phone without iPhone in the label is never picked", () => {
  const devices = [
    { deviceId: "ph", kind: "audioinput", label: "Ramiar Phone Microphone" },
    { deviceId: "spk", kind: "audiooutput", label: "MacBook Air Speakers" },
  ];
  assert.equal(pickBuiltInMicrophone(devices), null);
});

test("AirPods and USB mics lose to the built-in microphone", () => {
  const others = [
    { deviceId: "pods", kind: "audioinput", label: "AirPods Pro (Bluetooth)" },
    { deviceId: "yeti", kind: "audioinput", label: "Blue Yeti (USB)" },
  ];
  assert.equal(pickBuiltInMicrophone([...others, BUILT_IN]), BUILT_IN);
  assert.equal(pickBuiltInMicrophone(others), null);
});

test("non-audioinput devices are ignored", () => {
  const devices = [
    { deviceId: "cam", kind: "videoinput", label: "MacBook Camera (Built-in)" },
    { deviceId: "out", kind: "audiooutput", label: "MacBook Air Speakers (Built-in)" },
  ];
  assert.equal(pickBuiltInMicrophone(devices), null);
  assert.equal(pickBuiltInMicrophone([{ deviceId: "cam", kind: "videoinput", label: "MacBook Air Microphone (Built-in)" }]), null);
});

test("empty labels mean the microphone permission is not granted yet", () => {
  const hidden = [
    { deviceId: "a", kind: "audioinput", label: "" },
    { deviceId: "b", kind: "audioinput", label: "" },
  ];
  assert.equal(micLabelsHidden(hidden), true);
  assert.equal(micLabelsHidden([BUILT_IN, IPHONE]), false);
  assert.equal(micLabelsHidden([{ deviceId: "cam", kind: "videoinput", label: "" }]), false);
});

test("statusView: ready on a Meet tab", () => {
  const view = statusView({ state: { phase: "idle" }, helperOk: true, meetCode: "rdh-vbmu-aez" });
  assert.equal(view.big, "Ready");
  assert.equal(view.tone, "green");
  assert.equal(view.sub, "Meet · rdh-vbmu-aez");
  assert.equal(view.startVisible, true);
  assert.equal(view.startEnabled, true);
  assert.equal(view.banner, "");
});

test("statusView: no Meet tab", () => {
  const view = statusView({ state: { phase: "idle" }, helperOk: true, meetCode: "" });
  assert.equal(view.big, "N/A");
  assert.equal(view.tone, "grey");
  assert.equal(view.startEnabled, false);
  assert.match(view.banner, /Open the Google Meet call/);
});

test("statusView: helper unreachable", () => {
  const view = statusView({ state: { phase: "idle" }, helperOk: false, meetCode: "abc-defg-hij" });
  assert.equal(view.big, "N/A");
  assert.equal(view.tone, "grey");
  assert.equal(view.startEnabled, false);
  assert.match(view.banner, /helper isn't running/);
});

test("statusView: recording shows a timer and Stop", () => {
  const view = statusView({ state: { phase: "recording" }, helperOk: true, meetCode: "abc-defg-hij" });
  assert.equal(view.big, "00:00:00");
  assert.equal(view.tone, "red");
  assert.equal(view.stopVisible, true);
  assert.equal(view.startVisible, false);
  const starting = statusView({ state: { phase: "starting" }, helperOk: true, meetCode: "" });
  assert.equal(starting.stopVisible, true);
});

test("statusView: working phases show progress wording", () => {
  const finishing = statusView({ state: { phase: "finishing" }, helperOk: true, meetCode: "" });
  assert.equal(finishing.big, "Sending…");
  assert.equal(finishing.tone, "amber");
  assert.equal(finishing.startVisible, false);
  const saving = statusView({ state: { phase: "saving", warning: "Slow helper" }, helperOk: true, meetCode: "" });
  assert.equal(saving.big, "Saving to Notion…");
  assert.equal(saving.sub, "Slow helper");
  const transcribing = statusView({ state: { phase: "transcribing" }, helperOk: true, meetCode: "" });
  assert.equal(transcribing.big, "Transcribing…");
});

test("statusView: done and error", () => {
  const done = statusView({ state: { phase: "done", studentName: "Ada Lovelace" }, helperOk: true, meetCode: "" });
  assert.equal(done.big, "Saved");
  assert.equal(done.tone, "green");
  assert.equal(done.sub, "Ada Lovelace");
  const unmatched = statusView({ state: { phase: "done" }, helperOk: true, meetCode: "" });
  assert.equal(unmatched.sub, "Unmatched lesson");
  const error = statusView({ state: { phase: "error", error: "It broke." }, helperOk: true, meetCode: "" });
  assert.equal(error.banner, "It broke.");
  assert.equal(error.startVisible, false);
});
