const status = document.getElementById("status");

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
  status.textContent = "Microphone allowed. Click the extension icon and press Start.";
  setTimeout(() => window.close(), 1500);
});
