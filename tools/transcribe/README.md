# 耳コピを作る道具

楽譜の旋律（`audio/piano/*.midi`）を歌の録音（`audio/vocal/*.mp3`）に合わせて `audio/transcribed/*.midi` を作り、出来を確かめるプログラム一式。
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

測定 → 楽譜との突き合わせ → 録音だけの採譜 → 楽譜を下敷きにした採譜 → 当てはめの検査 → MIDI 書き出し → 通し検証 → `audio/transcribed/` へ配置 → `rebuild-manifest.js` まで行う。
初回は全曲の測定に1〜2時間、当てはめの検査（`check_guide.py chance`）は1つずつ流すと全曲で8時間ほどかかる（11本に手分けして45分ほど）（下の「手分け」を参照）。測定は録音ごとに保存され、2回目からは済んだ録音を飛ばす。

途中の結果は作業フォルダに置く（既定は `~/.cache/ryoka-transcribe`。`RYOKA_TRANSCRIBE_WORK` で変えられる）。
作業フォルダはこのリポジトリの外に置くこと（200MB ほどになる）。

## 1つずつ動かす

入れ物の中で動かすもの（`bash tools/transcribe/run.sh <プログラム> [録音ID ...]`。ID を省くと全部）:

| プログラム | すること | 出力（作業フォルダの中） |
| --- | --- | --- |
| `f0.py` | 声の高さを 16ミリ秒ごとに測る（pYIN） | `f0/<ID>.npz` |
| `feat.py` | 音の立ち上がりの強さと、別方式（Praat）の高さを測る | `feat/<ID>.npz` |
| `align.py` | 楽譜の MIDI を歌に重ね合わせる（何番まで・どの調で歌っているかの見当をつける） | `align/<ID>.json` |
| `transcribe.py` | 録音だけから採譜する（楽譜が当てはまらない所と曲で使う） | `notes/<ID>.json` |
| `evaluate.py` | その採譜を楽譜と比べて数字にする（`-q` で合計だけ） | `eval.json` |
| `guide.py` | 楽譜を下敷きにして採譜する | `guided/<ID>.json` |
| `check_guide.py sung` | 歌声との一致を、録音だけの採譜と比べる | `check/sung/<ID>.json` |
| `check_guide.py chance` | 別の曲の楽譜を渡し、偶然でもどのくらい合うかを調べる | `check/chance/<ID>.json` |
| `check_guide.py trap` | 楽譜の音の1割をわざと変えて渡し、歌を聞いて元に戻せるかを調べる | `check/trap/<ID>.json` |
| `verify.py` | できた MIDI を音にして測り直し、歌と比べる（`-l` で聴き比べ用の音も作る） | `verify/<ID>.json`、`listen/<ID>.mp3` |

ホストで動かすもの:

| プログラム | すること |
| --- | --- |
| `python3 -I write_midi.py` | 採譜を MIDI にする（作業フォルダの `midi/`）。確かさの区分もここで付ける |
| `python3 -I publish.py <このリポジトリの場所>` | `audio/transcribed/` へ写し、`index.json` を書く |

### 手分け

同時に何本も動かしたいときは、入れ物を分ける（1つの入れ物の中で並列にすると、測定の部品が落ちることがある）。
使う CPU の数は `CPUS=6 bash run.sh ...` のように指定する。

## 設定を変えるとき

設定は `guide.py`（楽譜を下敷きにする側）と `transcribe.py`（録音だけの側）の先頭の `P` にまとめてある。1つずつ説明が付いている。
`GUIDE_P='{"cap": 1.5}' GUIDE_OUT=/work/out/try_a bash run.sh guide.py <ID...>` のように、元の結果を残したまま別の設定を試せる（`check_guide.py` にも同じ変数を付ける）。

楽譜を材料に使うので、**楽譜との一致率は出来の物差しにならない**（楽譜を丸写しすれば満点になる）。変えたら、次を必ず確かめる。

1. `check_guide.py trap`: 元に戻せた割合が上がり、関係ない音の変わった割合が増えていないか。
2. `check_guide.py sung`: 歌声との一致が下がっていないか。大きく悪くなった曲がないか。
3. `python3 -I write_midi.py` → `bash run.sh verify.py` で、「ファイルの音が意図どおり」がほぼ 100% のままか。
4. アプリ側のテスト（`RYOKA_CONTENT_DIR=../ryoka-content npx jest songs`）が通るか。

これまでに試して採用しなかったもの（同じことを繰り返さないための覚え書き）:

- `guide.py` の減点の上限（`cap`）を下げて、楽譜と違う音でも居場所を保たせる → 元に戻せる割合は変わらず、関係ない音の巻き添えが 5.9% から 9.9%（1.4）・23.1%（1.15）に増えた（20曲で比べた）。
- 高さの測定器（pYIN）の設定を変えて「取れた」時間を増やす → 正しい音はほとんど増えなかった。
- 測れなかったところを、倍音を足し合わせる別方式で埋める → 拾える音は少し増えるが、まちがった音がそれ以上に増えた。`transcribe.py` の `fill` はその名残で、0（使わない）にしてある。
- 番ごとに採譜して多数決を取る → 効果がほとんどなかった（まちがいが番をまたいで同じところに出るため）。
- 「半音の目盛りからのずれ」の推定をもっと正確にする → 正解のずれを与えても適合は変わらなかった。ここは原因ではない。

## 分かっている注意

- 楽譜の MIDI が無い曲は、録音だけの採譜（`transcribe.py`）を使う。いまは歌の録音がある曲すべてに楽譜の MIDI がある。
- 代替の録音（`<ID>__alt_<名前>.mp3`）も測定・採譜はするが、MIDI にはしない（`write_midi.py` に ID を渡せば作れる）。
