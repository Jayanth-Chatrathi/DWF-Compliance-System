#!/usr/bin/env bash
# One-time compression pass for the welcome-page b-roll before uploading to
# R2. CRF-based H.264 (visually near-lossless at this range), audio stripped
# (all clips are played muted anyway), faststart for progressive playback.
# Resolution is left untouched on purpose — this is a "how much do we save
# without touching quality/resolution at all" pass.
set -euo pipefail

SRC_DIR="videos"
OUT_DIR="videos_compressed"
CRF=22

find "$SRC_DIR" -name "*.mp4" | sort | while read -r src; do
  out="${OUT_DIR}${src#"$SRC_DIR"}"
  mkdir -p "$(dirname "$out")"
  echo "==> $src"
  ffmpeg -nostdin -y -i "$src" \
    -c:v libx264 -crf "$CRF" -preset slow \
    -an \
    -movflags +faststart \
    -loglevel error -stats \
    "$out" < /dev/null
done

echo
echo "Done. Size comparison:"
du -sh "$SRC_DIR" "$OUT_DIR"
