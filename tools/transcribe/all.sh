#!/bin/bash
# 全曲について、測定 → 採譜 → 楽譜との突き合わせ → MIDI 書き出し → 通し検証 → 曲データへ配置 → 曲一覧の作り直し。
# 測定（f0.py・feat.py）は、済んでいる録音を飛ばす。初回は測定に1〜2時間、当てはめの検査（chance）に8時間ほどかかる（README の「手分け」を参照）。
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
content="$(cd "$here/../.." && pwd)"
export RYOKA_TRANSCRIBE_WORK="${RYOKA_TRANSCRIBE_WORK:-$HOME/.cache/ryoka-transcribe}"
cd "$here"
bash run.sh f0.py
bash run.sh feat.py
bash run.sh align.py          # 楽譜の MIDI がある曲だけ。何番まで・どの調で歌っているかの見当をつける
bash run.sh transcribe.py     # 録音だけから起こす（楽譜が当てはまらない所で使う）
bash run.sh evaluate.py -q    # その出来
bash run.sh guide.py          # 楽譜を下敷きにして起こす
bash run.sh check_guide.py sung
bash run.sh check_guide.py chance   # 当てはめを信じてよいか（別の曲の楽譜より良く合うか）を確かめる。1曲に数分かかる
python3 -I write_midi.py
bash run.sh verify.py
python3 -I publish.py "$content"
(cd "$content" && node rebuild-manifest.js | tail -3)
