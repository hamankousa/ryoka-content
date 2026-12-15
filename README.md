# ryoka-content

曲一覧データと配信リソースをまとめて管理するフォルダ。

## 目的

- `ryoka-app` 本体とは別に、コンテンツを一括管理する
- 将来、ここだけ GitHub Pages / CDN へ移行しやすくする

## ファイル

- `manifest.json`
- `rebuild-manifest.js`
- `docs/lyrics-html-structure-v2.md`
- `audio/vocal/<songId>.mp3`
- `audio/vocal/<songId>__alt_<variant>.mp3`（任意、代替ボーカル）
- `audio/piano/<songId>.midi`
- `lyrics/<songId>.html`
- `lyrics/_template.v2.html`
- `score/<songId>.pdf`
- `score/img/<songId>-<ページ>.png`（楽譜PDFを画像にしたもの。アプリの再生画面で使う）

## 楽譜の画像

楽譜PDFを追加・差し替えたら、画像を作り直して manifest に載せる:

```bash
bash render-score-images.sh        # 新しくなったPDFだけ（--all で全部）
```

必要なもの: pdftoppm（poppler-utils と、日本語用の poppler-data）と pngquant。

## manifest 再生成

```bash
node rebuild-manifest.js
```

再生成時のルール:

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
