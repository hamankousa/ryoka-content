# 歌詞 HTML 構造設計 v2

## 背景

現行（v1）は `body` 内を実質的に「`<br>` 区切りの行データ」として扱っている。

- メタ情報（年度・タイトル・作歌/作曲）と歌詞本文が同じレイヤーに混在
- `rebuild-manifest.js` は「`1.` のような行が出るまで credits を読む」ため、節番号を持たない曲（例: `h23`）で歌詞本文が credits に混入
- UI 上で「作歌・作曲」表示が崩れる

## 設計目標

1. メタ情報と歌詞本文を HTML 構造で明確に分離する  
2. `rebuild-manifest.js` が行推測ではなく構造で抽出できる  
3. WebView / Web のどちらでも同じ見え方を維持する  
4. 既存ルビ（`ruby`）表現をそのまま使える

## 仕様（必須要素）

### ルート

- ルート要素は `<article class="song-lyrics" data-format-version="2">`

### ヘッダ（メタ情報）

- `<header class="song-header">` に以下を置く
  - `<p class="song-year" data-role="yearLabel">...</p>`
  - `<h1 class="song-title" data-role="title">...</h1>`
  - `<dl class="song-credits" data-role="credits">...</dl>`
  - 任意: `<p class="song-note" data-role="note">...</p>`

### クレジット

- 各クレジットは以下の単位で表現
  - `<div class="credit-item" data-credit-role="lyrics|music|other">`
  - `<dt>作歌</dt>` / `<dt>作曲</dt>` / `<dt>備考</dt>`
  - `<dd>氏名...</dd>`
- `manifest.credits` は `dd` の表示文字列を順に採用する（`dt` は表示補助）

### 本文

- 本文領域は `<section class="song-body" data-role="lyricsBody">`
- 節ごとに `<section class="verse" data-verse="1">` のように分離
- 行は必ず `<p class="lyric-line">...</p>`
- 節番号なしの曲でも `data-verse` は付ける（`intro`, `main`, `chorus` など可）

## テンプレート（例）

```html
<!doctype html>
<html lang="ja">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>北海道大学恵迪寮寮歌</title>
    <style>
      body { margin: 0; padding: 16px; color: #0f172a; background: #ffffff; line-height: 1.75; }
      .song-header { margin-bottom: 20px; }
      .song-year { margin: 0 0 4px; font-size: 14px; color: #475569; }
      .song-title { margin: 0 0 10px; font-size: 24px; line-height: 1.35; }
      .song-credits { margin: 0; display: grid; grid-template-columns: auto 1fr; gap: 4px 8px; }
      .song-credits dt { margin: 0; font-weight: 700; }
      .song-credits dd { margin: 0; overflow-wrap: anywhere; }
      .song-note { margin: 8px 0 0; color: #64748b; font-size: 13px; }
      .verse { margin-top: 16px; }
      .verse-label { margin: 0 0 6px; font-size: 15px; color: #334155; }
      .lyric-line { margin: 0; }
    </style>
  </head>
  <body>
    <article class="song-lyrics" data-format-version="2">
      <header class="song-header">
        <p class="song-year" data-role="yearLabel">平成二十三年度寮歌</p>
        <h1 class="song-title" data-role="title">広がるはただ青き旅路ぞ</h1>
        <dl class="song-credits" data-role="credits">
          <div class="credit-item" data-credit-role="lyrics"><dt>作歌</dt><dd>安田龍平君</dd></div>
          <div class="credit-item" data-credit-role="music"><dt>作曲</dt><dd>我如古弥司君</dd></div>
        </dl>
        <p class="song-note" data-role="note">了なし繰り返しあり</p>
      </header>
      <section class="song-body" data-role="lyricsBody">
        <section class="verse" data-verse="1">
          <h2 class="verse-label">1</h2>
          <p class="lyric-line"><ruby><rb>春風</rb><rp>(</rp><rt>しゅんぷう</rt><rp>)</rp></ruby>...</p>
        </section>
      </section>
    </article>
  </body>
</html>
```

## `rebuild-manifest.js` 抽出ルール（v2）

1. `yearLabel`: `[data-role="yearLabel"]` のテキスト  
2. `title`: `[data-role="title"]` のテキスト  
3. `credits`: `[data-role="credits"] .credit-item dd` を順番に抽出  
4. `note` や本文は `credits` に含めない  

v2 要素が無い場合のみ、現行の v1 行ベース抽出へフォールバックする。

## 移行方針

1. 新規追加/修正する歌詞HTMLは v2 で作成  
2. `rebuild-manifest.js` を v2 優先 + v1 フォールバック対応に変更  
3. 崩れが起きている曲（`h23` など）から順次 v2 へ移行
