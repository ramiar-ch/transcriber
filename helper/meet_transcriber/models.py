"""Download Whisper model files in the background, one at a time."""

from __future__ import annotations

import logging
import threading
import urllib.request
from pathlib import Path

from meet_transcriber.constants import MODEL_FILES
from meet_transcriber.storage import StorageError

log = logging.getLogger("meet_transcriber")

MODEL_URLS = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{file}",
    "https://huggingface.co/ggml-org/whisper.cpp/resolve/main/{file}",
)

# A real model file is hundreds of megabytes. Anything smaller is an error page.
DEFAULT_MIN_BYTES = {
    "medium": 900_000_000,
    "medium.en": 900_000_000,
    "large-v3": 900_000_000,
    "large-v3-turbo": 900_000_000,
}
DEFAULT_MIN_BYTES_FALLBACK = 10_000_000


class ModelDownloader:
    def __init__(self, models_dir: Path, opener=None, min_bytes=None):
        self.models_dir = Path(models_dir)
        self._opener = opener or urllib.request.urlopen
        if isinstance(min_bytes, int):
            self._min_bytes = {name: min_bytes for name in MODEL_FILES}
        else:
            self._min_bytes = dict(min_bytes or {})
        self._guard = threading.Lock()
        self._progress = {
            "model": "",
            "state": "idle",
            "bytes": 0,
            "total": 0,
            "error": "",
        }
        self._thread: threading.Thread | None = None

    def _min_for(self, model: str) -> int:
        return self._min_bytes.get(model, DEFAULT_MIN_BYTES.get(model, DEFAULT_MIN_BYTES_FALLBACK))

    def target(self, model: str) -> Path:
        return self.models_dir / MODEL_FILES[model]

    def is_downloaded(self, model: str) -> bool:
        target = self.target(model)
        return target.is_file() and target.stat().st_size >= self._min_for(model)

    def progress(self) -> dict:
        with self._guard:
            return dict(self._progress)

    def start(self, model: str) -> str:
        """Returns "exists" or "started". Raises ValueError for a bad name,
        StorageError(409) while another download is running."""
        if model not in MODEL_FILES:
            raise ValueError(f"Unknown model: {model}. Pick small.en, medium.en, or large-v3-turbo.")
        if self.is_downloaded(model):
            return "exists"
        with self._guard:
            if self._progress["state"] == "downloading":
                raise StorageError(
                    f"{self._progress['model']} is still downloading. Wait for it to finish.",
                    status=409,
                )
            self._progress = {"model": model, "state": "downloading", "bytes": 0, "total": 0, "error": ""}
        target = self.target(model)
        if target.exists():
            # A partial file left behind counts as nothing.
            target.unlink()
        self._thread = threading.Thread(target=self._download, args=(model,), daemon=True, name="model-download")
        self._thread.start()
        return "started"

    def _set(self, **changes) -> None:
        with self._guard:
            self._progress.update(changes)

    def _download(self, model: str) -> None:
        target = self.target(model)
        partial = Path(f"{target}.partial")
        self.models_dir.mkdir(parents=True, exist_ok=True)
        last_error = "The model could not be downloaded. Check the internet connection."
        for url in (template.format(file=MODEL_FILES[model]) for template in MODEL_URLS):
            log.info("Downloading %s from %s", model, url)
            received = 0
            try:
                with self._opener(url) as response:
                    headers = getattr(response, "headers", None)
                    total = int(headers.get("Content-Length") or 0) if headers else 0
                    self._set(total=total)
                    with partial.open("wb") as handle:
                        while True:
                            chunk = response.read(1 << 20)
                            if not chunk:
                                break
                            handle.write(chunk)
                            received += len(chunk)
                            self._set(bytes=received)
            except Exception as exc:
                log.warning("Download from %s failed: %s", url, exc)
                last_error = str(exc)
                partial.unlink(missing_ok=True)
                continue
            if received < self._min_for(model):
                last_error = f"That download was too small ({received} bytes)."
                partial.unlink(missing_ok=True)
                continue
            try:
                partial.replace(target)
            except OSError as exc:
                self._set(state="error", error=str(exc))
                return
            log.info("Saved %s", target)
            self._set(state="done", bytes=received, error="")
            return
        self._set(state="error", error=last_error)
