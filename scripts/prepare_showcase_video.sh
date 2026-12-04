#!/bin/sh
# Convert a source film into the home page's scroll-scrubbed video.
#
#   ./scripts/prepare_showcase_video.sh <source video> [crf] [width]
#
# Every frame is stored as a keyframe (-g 1) so the browser can jump to any point while the
# visitor scrolls, forwards or backwards, without stutter. Lower CRF = better quality, larger file
# (18 is visually near-lossless; 22-24 is lighter). Audio is dropped.
set -eu

if [ $# -lt 1 ]; then
  echo "usage: $0 <source video> [crf=18] [width=1920]" >&2
  exit 1
fi

source_video=$1
crf=${2:-18}
width=${3:-1920}
project_root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
output_dir="$project_root/frontend/public/showcase"
output="$output_dir/story.mp4"

command -v ffmpeg >/dev/null 2>&1 || { echo "ffmpeg is required: brew install ffmpeg" >&2; exit 1; }
[ -f "$source_video" ] || { echo "not found: $source_video" >&2; exit 1; }
mkdir -p "$output_dir"

ffmpeg -hide_banner -loglevel warning -y -i "$source_video" \
  -an \
  -vf "scale='min($width,iw)':-2:flags=lanczos,format=yuv420p" \
  -c:v libx264 -preset slow -tune film -crf "$crf" -g 1 -keyint_min 1 -sc_threshold 0 \
  -movflags +faststart \
  "$output"

size=$(du -h "$output" | cut -f1)
echo "wrote $output ($size)"
