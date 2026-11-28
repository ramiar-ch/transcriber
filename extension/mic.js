const status = document.getElementById("status");
const params = new URLSearchParams(location.search);
const tabId = Number(params.get("tabId"));

document.getElementById("allow").addEventListener("click", async () => {
  status.textContent = "Waiting for Chrome…";
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    stream.getTracks().forEach((track) => track.stop());
  } catch (error) {
    status.textContent =
      "Chrome blocked the microphone. In Chrome settings, allow the microphone for this extension, then press the button again.";
    return;
  }
  if (!tabId) {
    status.textContent = "Microphone allowed. Go back to the Meet tab and press Start.";
    return;
  }
  chrome.runtime.sendMessage({ type: "mic-granted", tabId }, (response) => {
    if (chrome.runtime.lastError || !response || !response.ok) {
      status.textContent =
        (response && response.error) ||
        (chrome.runtime.lastError && chrome.runtime.lastError.message) ||
        "The recording did not start. Go back to Meet and press Start.";
      return;
    }
    window.close();
  });
});
