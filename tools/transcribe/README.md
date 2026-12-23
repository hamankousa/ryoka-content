# 耳コピを作る道具

歌の録音（`audio/vocal/*.mp3`）から旋律を起こして `audio/transcribed/*.midi` を作り、出来を確かめるプログラム一式。
何を作っているのか・限界・確かめた数字は `docs/transcribed-melody.md` にある。

## 必要なもの

- Docker（解析は入れ物の中で動かす。外との通信なし、曲データは読み取り専用）
- Python 3（ホスト側。標準の部品だけを使う）
- Node.js（最後に `rebuild-manifest.js` を動かすため）

```bash
docker build -t ryoka-transcribe:local tools/transcribe
```

部品の版は `requirements.txt` で固定してある。

## 全部まとめて

```bash
bash tools/transcribe/all.sh
```

測定 → 採譜 → 楽譜との突き合わせ → MIDI 書き出し → 通し検証 → `audio/transcribed/` へ配置 → `rebuild-manifest.js` まで行う。
初回は全曲の測定に1〜2時間かかる。測定は録音ごとに保存され、2回目からは済んだ録音を飛ばす。

途中の結果は作業フォルダに置く（既定は `~/.cache/ryoka-transcribe`。`RYOKA_TRANSCRIBE_WORK` で変えられる）。
作業フォルダはこのリポジトリの外に置くこと（200MB ほどになる）。

## 1つずつ動かす

入れ物の中で動かすもの（`bash tools/transcribe/run.sh <プログラム> [録音ID ...]`。ID を省くと全部）:

| プログラム | すること | 出力（作業フォルダの中） |
| --- | --- | --- |
| `f0.py` | 声の高さを 16ミリ秒ごとに測る（pYIN） | `f0/<ID>.npz` |
| `feat.py` | 音の立ち上がりの強さと、別方式（Praat）の高さを測る | `feat/<ID>.npz` |
| `align.py` | 楽譜の MIDI を歌に重ね合わせる（出来を測る物差し。採譜には使わない） | `align/<ID>.json` |
| `transcribe.py` | 採譜する | `notes/<ID>.json` |
| `evaluate.py` | 採譜を楽譜と比べて数字にする（`-q` で合計だけ） | `eval.json` |
| `verify.py` | できた MIDI を音にして測り直し、歌と比べる（`-l` で聴き比べ用の音も作る） | `verify.json`、`listen/<ID>.mp3` |

ホストで動かすもの:

| プログラム | すること |
| --- | --- |
| `python3 -I write_midi.py` | 採譜を MIDI にする（作業フォルダの `midi/`）。確かさの区分もここで付ける |
| `python3 -I publish.py <このリポジトリの場所>` | `audio/transcribed/` へ写し、`index.json` を書く |

同時に何本も動かしたいときは、入れ物を分ける（1つの入れ物の中で並列にすると、測定の部品が落ちることがある）。
使う CPU の数は `CPUS=6 bash run.sh ...` のように指定する。

## 設定を変えるとき

採譜の設定は `transcribe.py` の先頭の `P` にまとめてある。1つずつ説明が付いている。

変えたら、次を必ず確かめる。

1. `bash run.sh transcribe.py` → `bash run.sh evaluate.py -q` で、全曲の合計（適合・再現・始まり・個数比）が悪くなっていないか。
2. 合計が同じでも、曲ごとには良し悪しが出る。大きく悪くなった曲がないか、`eval.json` を前の結果と比べる。
3. `python3 -I write_midi.py` → `bash run.sh verify.py` で、「ファイルの音が意図どおり」がほぼ 100% のままか。
4. アプリ側のテスト（`RYOKA_CONTENT_DIR=../ryoka-content npx jest midiRender.songs`）が通るか。

これまでに試して採用しなかったもの（同じことを繰り返さないための覚え書き）:

- 高さの測定器（pYIN）の設定を変えて「取れた」時間を増やす → 正しい音はほとんど増えなかった。
- 測れなかったところを、倍音を足し合わせる別方式で埋める → 拾える音は少し増えるが、まちがった音がそれ以上に増えた。`transcribe.py` の `fill` はその名残で、0（使わない）にしてある。
- 番ごとに採譜して多数決を取る → 効果がほとんどなかった（まちがいが番をまたいで同じところに出るため）。
- 「半音の目盛りからのずれ」の推定をもっと正確にする → 正解のずれを与えても適合は変わらなかった。ここは原因ではない。

## 分かっている注意

- `align.py` と `evaluate.py` は楽譜の MIDI がある曲だけが対象。歌だけの曲が増えても採譜はできるが、その曲の出来は楽譜では測れない（`verify.py` の数字と、`coverage` で見る）。
- 代替の録音（`<ID>__alt_<名前>.mp3`）も測定・採譜はするが、MIDI にはしない（`write_midi.py` に ID を渡せば作れる）。
