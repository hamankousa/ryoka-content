#!/usr/bin/env bash
# Turn each score PDF into page images (score/img/<songId>-<page>.png) for the app,
# then list them in the manifests (score.imageUrls) by rebuilding them.
#
# Needs: pdftoppm (poppler-utils + poppler-data for the Japanese text) and pngquant.
#   Ubuntu: sudo apt install poppler-utils poppler-data pngquant
#   Mac:    brew install poppler pngquant
#
# Usage: bash render-score-images.sh          # only PDFs newer than their images
#        bash render-score-images.sh --all    # redo everything
set -euo pipefail
cd "$(dirname "$0")"

DPI=200
mkdir -p score/img
all=false
[ "${1:-}" = "--all" ] && all=true

for pdf in score/*.pdf; do
  id=$(basename "$pdf" .pdf)
  first="score/img/${id}-1.png"
  if ! $all && [ -f "$first" ] && [ "$first" -nt "$pdf" ]; then
    continue
  fi
  rm -f score/img/"${id}"-*.png
  pages=$(pdfinfo "$pdf" | awk '/^Pages:/ {print $2}')
  for ((n = 1; n <= pages; n++)); do
    out="score/img/${id}-${n}"
    pdftoppm -r "$DPI" -gray -png -f "$n" -l "$n" -singlefile "$pdf" "$out"
    # fewer grey levels: about a third of the size, looks the same
    pngquant --quality 60-90 --speed 1 --force --output "${out}.png" "${out}.png"
  done
  echo "$id: $pages page(s)"
done

node rebuild-manifest.js
