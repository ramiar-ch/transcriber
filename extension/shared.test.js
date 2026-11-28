const test = require("node:test");
const assert = require("node:assert/strict");
const {
  canonicalMeetUrl,
  extractMeetCode,
  formatElapsed,
  meetKey,
  normaliseHelperUrl,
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
