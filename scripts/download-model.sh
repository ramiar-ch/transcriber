#!/usr/bin/env bash
# Download one ggml Whisper model into ~/.meet-transcriber/models.
# Usage: scripts/download-model.sh [medium.en]

set -euo pipefail

model="${1:-medium.en}"
dest_dir="${MEET_TRANSCRIBER_MODELS:-$HOME/.meet-transcriber/models}"
file="ggml-${model}.bin"
target="${dest_dir}/${file}"
partial="${target}.partial"

case "$model" in
  medium|medium.en|large-v3|large-v3-turbo) min_bytes=900000000 ;;
  *) min_bytes=10000000 ;;
esac

mkdir -p "$dest_dir"

if [[ -f "$target" ]]; then
  size="$(wc -c < "$target" | tr -d ' ')"
  if [[ "$size" -ge "$min_bytes" ]]; then
    echo "Model already downloaded: $target"
    exit 0
  fi
  echo "The model file looks incomplete. Downloading it again."
  rm -f "$target"
fi

urls="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/${file} https://huggingface.co/ggml-org/whisper.cpp/resolve/main/${file}"
downloaded=0
for url in $urls; do
  echo "Downloading ${model} from ${url}"
  if curl -L --fail --retry 5 --retry-delay 5 -o "$partial" "$url"; then
    size="$(wc -c < "$partial" | tr -d ' ')"
    if [[ "$size" -lt "$min_bytes" ]]; then
      echo "That download was too small (${size} bytes). Trying the next link."
      rm -f "$partial"
      continue
    fi
    mv "$partial" "$target"
    downloaded=1
    break
  fi
  rm -f "$partial"
done

if [[ "$downloaded" -ne 1 ]]; then
  echo "Could not download the Whisper model. Check your internet connection and run this script again."
  exit 1
fi

echo "Saved $target"
