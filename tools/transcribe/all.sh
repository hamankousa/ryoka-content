#!/bin/bash
# 全曲について、測定 → 採譜 → 楽譜との突き合わせ → MIDI 書き出し → 通し検証 → 曲データへ配置 → 曲一覧の作り直し。
# 測定（f0.py・feat.py）は、済んでいる録音を飛ばす。全部で1〜2時間かかる。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
content="$(cd "$here/../.." && pwd)"
export RYOKA_TRANSCRIBE_WORK="${RYOKA_TRANSCRIBE_WORK:-$HOME/.cache/ryoka-transcribe}"
cd "$here"
bash run.sh f0.py
bash run.sh feat.py
bash run.sh align.py          # 楽譜の MIDI がある曲だけ。出来を測る物差しに使う（採譜そのものには使わない）
bash run.sh transcribe.py
bash run.sh evaluate.py -q
python3 -I write_midi.py
bash run.sh verify.py
python3 -I publish.py "$content"
(cd "$content" && node rebuild-manifest.js | tail -3)
