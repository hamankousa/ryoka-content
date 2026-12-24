#!/bin/bash
# 解析用の入れ物（コンテナ）の中で、このフォルダのプログラムを1つ動かす。
#   bash run.sh transcribe.py m45 s56
# 曲データは読み取り専用、外との通信なし、メモリと CPU に上限あり。
# 途中の結果は作業フォルダ（既定 ~/.cache/ryoka-transcribe、RYOKA_TRANSCRIBE_WORK で変更）に置く。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
content="$(cd "$here/../.." && pwd)"
work="${RYOKA_TRANSCRIBE_WORK:-$HOME/.cache/ryoka-transcribe}"
mkdir -p "$work"
image="${RYOKA_TRANSCRIBE_IMAGE:-ryoka-transcribe:local}"
script="$1"; shift
docker run --rm --network none --memory 6g --cpus "${CPUS:-3}" --user "$(id -u):$(id -g)" \
  -v "$content":/data:ro -v "$here":/tool:ro -v "$work":/work/out \
  -e GUIDE_P="${GUIDE_P:-{\}}" -e GUIDE_OUT="${GUIDE_OUT:-/work/out/guided}" \
  -e NUMBA_CACHE_DIR=/tmp -e NUMBA_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 \
  "$image" python "/tool/$script" "$@"
