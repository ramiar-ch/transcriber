const form = document.getElementById("form");
const helperBase = document.getElementById("helperBase");
const helperToken = document.getElementById("helperToken");
const status = document.getElementById("status");

chrome.storage.local.get({ helperBase: DEFAULT_HELPER, helperToken: "" }).then((stored) => {
  helperBase.value = stored.helperBase || DEFAULT_HELPER;
  helperToken.value = stored.helperToken || "";
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  let base;
  try {
    base = normaliseHelperUrl(helperBase.value.trim());
  } catch (error) {
    status.textContent = error.message;
    return;
  }
  chrome.storage.local.set({ helperBase: base, helperToken: helperToken.value.trim() }).then(() => {
    helperBase.value = base;
    status.textContent = "Saved.";
  });
});
