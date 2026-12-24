# ryoka-content

曲一覧データと配信リソースをまとめて管理するフォルダ。

## 目的

- `ryoka-app` 本体とは別に、コンテンツを一括管理する
- 将来、ここだけ GitHub Pages / CDN へ移行しやすくする

## ファイル

- `manifest.v2.json`（アプリが読む曲一覧。実在するファイルだけを、大きさとハッシュ付きで載せる）
- `manifest.json`（古い形式の曲一覧。すでに入っている古いアプリのために残す）
- `rebuild-manifest.js`
- `search-readings.json`（検索用の読みがな。曲名と、作者の名字。アプリの画面には出ない。名字はふつうの読み方からの推定で、本人に確かめたものではない）
- `search-readings.js`（読みがなを `manifest.v2.json` に入れる処理）
- `docs/lyrics-html-structure-v2.md`
- `audio/vocal/<songId>.mp3`
- `audio/vocal/<songId>__alt_<variant>.mp3`（任意、代替ボーカル）
- `audio/piano/<songId>.midi`
- `audio/transcribed/<songId>.midi`（耳コピ。歌の録音から機械が起こした旋律。まちがいを含む。→ `docs/transcribed-melody.md`）
- `audio/transcribed/index.json`（耳コピの確かさと、作らなかった曲の一覧）
- `tools/transcribe/`（耳コピを作る・確かめるプログラム）
- `lyrics/<songId>.html`
- `lyrics/_template.v2.html`
- `score/<songId>.pdf`
- `score/img/<songId>-<ページ>.png`（楽譜PDFを画像にしたもの。アプリの再生画面で使う）

## 楽譜の画像

楽譜PDFを追加・差し替えたら、画像を作り直して manifest に載せる（最後に `rebuild-manifest.js` を呼ぶ）:

```bash
bash render-score-images.sh        # 新しくなったPDFだけ（--all で全部）
```

必要なもの: pdftoppm（poppler-utils と、日本語用の poppler-data）と pngquant。

## manifest 再生成

```bash
node rebuild-manifest.js
```

`manifest.v2.json` と `manifest.json` の両方を作り直す。音源・歌詞・楽譜を足したり差し替えたりしたら、必ず実行する。

再生成時のルール:

- `manifest.v2.json` には実在するファイルだけを載せ、各ファイルの `sizeBytes` と `sha256` を付ける。
  - 歌（`vocalMp3Url`）・ピアノ（`pianoMp3Url`）・楽譜（`pdfUrl` / `imageUrls`）がない曲は、その項目を省く。アプリは「ありません」と表示する。
  - 載せなかったファイルは、実行したときに一覧で表示される。
- 耳コピ（`audio/transcribed/<songId>.midi`）がある曲は、`manifest.v2.json` の `audio` に `transcribedMidiUrl`・`transcribedSizeBytes`・`transcribedSha256`・`transcribedConfidence`（`high` / `medium` / `low`。`audio/transcribed/index.json` から）を足す。歌の録音がない曲には足さない。
  - 耳コピの追加・差し替えでは `updatedAt` は進まない（アプリは耳コピを端末に保存しないので、「更新あり」を出す必要がない）。
  - `manifest.json`（古いアプリ用）には足さない。
- `manifest.json` は古いアプリ用。古いアプリは4つの URL（歌・ピアノ・歌詞・楽譜PDF）がそろっていないと曲一覧ごと読めなくなるため、ファイルがなくても URL を載せたままにする。
- 曲を足したら `search-readings.json` に曲名の読み（`都[みやこ]ぞ弥生[やよい]`。別の読みは `|` で区切る）と、新しい作者の名字の読みを足す。足りないものは実行したときに一覧で表示される。`manifest.v2.json` の `titleRuby` と `searchKana` になり、ひらがなで検索できるようになる。
- `updatedAt` は、その曲のファイル（追加・削除・中身の変化）が変わったときだけ、実行した時刻に進む。変わっていなければ前の値を保つ（取り直したばかりのフォルダで実行しても、全曲が「更新あり」にならない）。
- `version` は、どちらかの一覧が変わったときだけ、実行した日付になる。
- `title`: `body` の2行目
- `yearLabel`: `body` の1行目
- `credits`: 3行目以降の作歌/作曲者行（歌詞開始前まで）
- 並び順: `id` を `m -> t -> s -> h -> r -> a` でソート

## 歌詞 HTML 構造（v2 設計）

- 仕様: `docs/lyrics-html-structure-v2.md`
- ひな形: `lyrics/_template.v2.html`
- `rebuild-manifest.js` は v2（`data-role` 構造）を優先して読み取り、v2 未対応ファイルは v1（行ベース抽出）へフォールバックする。

## ローカル開発時の想定

この親フォルダ (`260206寮歌アプリ`) を配信ルートにして使う。

```bash
npx serve . -l 8787
```

アプリ側の `BASE_URL` は以下を使う。

```txt
http://<PCのIP>:8787/ryoka-content/
```

## 耳コピ（歌の録音から起こした旋律）

歌の録音だけを材料に、機械が旋律を MIDI にしたもの。楽譜は見ていない。まちがいを含むので、アプリでは必ずその旨と確かさを表示する。

- 何であるか・限界・出来を確かめた数字: `docs/transcribed-melody.md`
- 作り直し方: `tools/transcribe/README.md`

歌の録音を足したり差し替えたりしたら、`tools/transcribe/all.sh` で作り直す（最後に `rebuild-manifest.js` まで行う）。

## 令和3〜8年度のピアノ（2026-12-24 追加）

`audio/piano/r03.midi`〜`r08.midi` は、作者の楽譜（`score/r03.pdf`〜`r08.pdf`）を読み取って作った。譜面からそのまま決まらず、推測で決めた所は次のとおり。

- r03（北嵐）: 旋律は3番まで入れてあるが、かなは詩と1番だけ。2番・3番のかなは、譜面に2番の頭（なべ）と3番の終わり（くまぞすむ えぞがしま）しか無いので、正しい当て方が分かるまで入れていない。詩の2行目のかなは、譜面に頭（おど）と終わり（よ）しか無いので、1行目に合わせて割り当てた。
- r07（朝）: 譜面のかなは「いざたれぞ」だが、「いざたれそ」が正しいので歌詞と MIDI はそちらにした（譜面はそのまま）。
- r06（浪の旅路の）: 譜面に速さ・調号・歌詞が無い。速さは四分音符=120、調号は音の並びから変ロ長調とし、1番の歌詞を1音1字で割り当てた（71音・71字でちょうど合う）。
- 番で旋律が変わる r03・r04・r05 は最後の番まで、ほかは譜面1回分（r07 は最後の2小節をくり返す）。
- かなの「、」は歌詞の句の切れ目。アプリはこれで行を分ける（譜面には無い）。
