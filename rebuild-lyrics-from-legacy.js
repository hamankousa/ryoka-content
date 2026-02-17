const fs = require('fs');
const path = require('path');

const root = __dirname;
const targetLyricsDir = path.join(root, 'lyrics');
const legacyLyricsDir = path.join(root, '旧歌詞データ');

const decodeHtmlEntities = (value) =>
  String(value)
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&amp;/gi, '&')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'");

const escapeHtml = (value) =>
  String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

const stripTagsToText = (htmlLike) =>
  decodeHtmlEntities(String(htmlLike).replace(/<[^>]+>/g, ' '))
    .replace(/\s+/g, ' ')
    .trim();

const normalizeDigits = (value) =>
  String(value).replace(/[０-９]/g, (char) => String.fromCharCode(char.charCodeAt(0) - 0xfee0));

const isParenthesized = (line) => /^\(.*\)$/.test(line) || /^（.*）$/.test(line);
const trimOuterParens = (value) => {
  const text = String(value).trim();
  if ((text.startsWith('(') && text.endsWith(')')) || (text.startsWith('（') && text.endsWith('）'))) {
    return text.slice(1, -1).trim();
  }
  return text;
};

const isVerseLabelText = (text) => {
  const t = normalizeDigits(text).trim();
  if (!t) {
    return false;
  }
  const patterns = [
    /^[\(\[（【]?\s*\d{1,3}\s*[\)\]）】]?[.．]?\s*$/,
    /^第\s*[0-9一二三四五六七八九十百千壱弐参肆伍陸漆捌玖拾]+\s*(番|節|章|連|部)\s*$/,
    /^(其の?|その)\s*[0-9一二三四五六七八九十百千]+\s*(番|節)?\s*$/,
    /^[一二三四五六七八九十百千壱弐参肆伍陸漆捌玖拾]+[.．、]?\s*$/,
    /^[IVX]+[.．]?\s*$/i,
    /^[A-Z][.．:：)\]]\s*$/i,
    /^[甲乙丙丁戊己庚辛壬癸][.．]?\s*$/,
    /^(序|破|急|結|転句|詩|抒|把|究|未明|払暁|昼|落葉|初更|深更|春|夏|秋|冬)\s*(?:[.．:：]|\(.*\)|（.*）)?\s*$/,
  ];
  return patterns.some((pattern) => pattern.test(t));
};

const isCreditLine = (text) =>
  /(作歌|作詞|作詩|作曲|編曲|校閲|選曲|補作|採譜)/.test(text);

const isLyricStartLine = (raw, text, creditsLength) => {
  if (/<\s*ruby\b/i.test(raw)) {
    return true;
  }
  if (isVerseLabelText(text)) {
    return true;
  }
  if (creditsLength > 0 && !isCreditLine(text) && !isParenthesized(text)) {
    return true;
  }
  return false;
};

const classifyCredit = (creditText) => {
  if (/作(?:歌|詞|詩)\s*(?:[・･·\/／]\s*)?作曲/.test(creditText)) {
    return { role: 'lyrics-music', label: '作歌・作曲' };
  }
  if (/作歌|作詞|作詩/.test(creditText)) {
    return { role: 'lyrics', label: '作歌' };
  }
  if (/作曲|編曲|選曲/.test(creditText)) {
    return { role: 'music', label: '作曲' };
  }
  return { role: 'other', label: '備考' };
};

const parseLegacyHtml = (html) => {
  const bodyMatch = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  const body = bodyMatch ? bodyMatch[1] : html;
  const lines = body
    .replace(/\r/g, '')
    .replace(/<\s*\/p\s*>/gi, '__SEP__')
    .replace(/<\s*p[^>]*>/gi, '__SEP__')
    .replace(/<\s*br\s*\/?\s*>/gi, '__SEP__')
    .replace(/\n/g, '')
    .split('__SEP__')
    .map((line) => line.trim());

  const nonEmptyIndexes = [];
  lines.forEach((line, index) => {
    if (stripTagsToText(line)) {
      nonEmptyIndexes.push(index);
    }
  });

  if (nonEmptyIndexes.length < 2) {
    return null;
  }

  const yearLabel = stripTagsToText(lines[nonEmptyIndexes[0]]);
  const title = stripTagsToText(lines[nonEmptyIndexes[1]]);
  const credits = [];
  const notes = [];
  const lyricRawLines = [];
  let lyricStarted = false;

  for (let i = nonEmptyIndexes[1] + 1; i < lines.length; i += 1) {
    const raw = lines[i];
    const text = stripTagsToText(raw);
    if (!text) {
      if (lyricStarted) {
        lyricRawLines.push('__VERSE_BREAK__');
      }
      continue;
    }

    if (!lyricStarted) {
      if (isLyricStartLine(raw, text, credits.length)) {
        lyricStarted = true;
        lyricRawLines.push(raw);
        continue;
      }

      if (isParenthesized(text)) {
        notes.push(trimOuterParens(text));
        continue;
      }

      credits.push(text);
      continue;
    }

    lyricRawLines.push(raw);
  }

  if (lyricRawLines.length === 0) {
    return null;
  }

  return {
    yearLabel,
    title,
    credits,
    note: notes.filter(Boolean).join(' / '),
    lyricRawLines,
  };
};

const splitVerses = (lyricRawLines) => {
  const verses = [];
  let current = { label: null, lines: [] };

  const pushCurrent = () => {
    if (current.lines.length > 0) {
      verses.push(current);
    }
    current = { label: null, lines: [] };
  };

  for (const raw of lyricRawLines) {
    if (raw === '__VERSE_BREAK__') {
      pushCurrent();
      continue;
    }

    const text = stripTagsToText(raw);
    if (!text) {
      continue;
    }

    if (isVerseLabelText(text)) {
      pushCurrent();
      current.label = text;
      continue;
    }
    current.lines.push(raw);
  }
  pushCurrent();

  if (verses.length === 0) {
    return [
      {
        label: null,
        lines: lyricRawLines.filter((line) => line !== '__VERSE_BREAK__' && stripTagsToText(line).length > 0),
      },
    ];
  }
  return verses;
};

const renderV2Html = ({ yearLabel, title, credits, note, verses }) => {
  const creditHtml = credits
    .map((credit) => {
      const meta = classifyCredit(credit);
      return [
        `                <div class="credit-item" data-credit-role="${meta.role}">`,
        `                    <dt>${escapeHtml(meta.label)}</dt>`,
        `                    <dd>${escapeHtml(credit)}</dd>`,
        '                </div>',
      ].join('\n');
    })
    .join('\n');

  const verseHtml = verses
    .map((verse, index) => {
      const lines = verse.lines.map((line) => `                <p class="lyric-line">${line}</p>`).join('\n');
      const sectionLines = [`            <section class="verse" data-verse="${index + 1}">`];
      if (verse.label) {
        sectionLines.push(`                <h2 class="verse-label">${escapeHtml(verse.label)}</h2>`);
      }
      sectionLines.push(lines);
      sectionLines.push('            </section>');
      return sectionLines.join('\n');
    })
    .join('\n\n');

  const noteHtml = note
    ? `            <p class="song-note" data-role="note">${escapeHtml(note)}</p>`
    : '            <p class="song-note" data-role="note"></p>';

  return `<!doctype html>
<html lang="ja">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>北海道大学恵迪寮寮歌</title>
    <style type="text/css">
        body {
            margin: 0;
            padding: 16px;
            background-color: #ffffff;
            color: #000000;
            line-height: 1.75;
            font-family: "Hiragino Sans", "Yu Gothic UI", "Meiryo", sans-serif;
        }

        .song-header {
            margin-bottom: 20px;
        }

        .song-year {
            margin: 0 0 4px;
            font-size: 14px;
            color: #475569;
        }

        .song-title {
            margin: 0 0 10px;
            font-size: 24px;
            line-height: 1.35;
        }

        .song-credits {
            margin: 0;
            display: grid;
            grid-template-columns: auto 1fr;
            gap: 4px 8px;
            align-items: start;
        }

        .song-credits dt {
            margin: 0;
            font-weight: 700;
            color: #1e293b;
        }

        .song-credits dd {
            margin: 0;
            overflow-wrap: anywhere;
            color: #1e293b;
        }

        .song-note {
            margin: 8px 0 0;
            color: #64748b;
            font-size: 13px;
        }

        .verse {
            margin-top: 14px;
            padding-top: 10px;
            border-top: 1px solid #e2e8f0;
        }

        .verse:first-child {
            margin-top: 0;
            padding-top: 0;
            border-top: none;
        }

        .verse-label {
            margin: 0 0 6px;
            color: #0f172a;
            font-size: 13px;
            font-weight: 700;
            letter-spacing: 0.03em;
        }

        .lyric-line {
            margin: 0;
        }
    </style>
</head>
<body>
    <article class="song-lyrics" data-format-version="2">
        <header class="song-header">
            <p class="song-year" data-role="yearLabel">${escapeHtml(yearLabel)}</p>
            <h1 class="song-title" data-role="title">${escapeHtml(title)}</h1>
            <dl class="song-credits" data-role="credits">
${creditHtml}
            </dl>
${noteHtml}
        </header>

        <section class="song-body" data-role="lyricsBody">
${verseHtml}
        </section>
    </article>
</body>
</html>
`;
};

if (!fs.existsSync(legacyLyricsDir)) {
  throw new Error(`Legacy directory not found: ${legacyLyricsDir}`);
}

const files = fs
  .readdirSync(legacyLyricsDir)
  .filter((name) => name.endsWith('.html'))
  .sort((a, b) => a.localeCompare(b, 'ja'));

let rebuilt = 0;
const skipped = [];
for (const name of files) {
  const srcPath = path.join(legacyLyricsDir, name);
  const html = fs.readFileSync(srcPath, 'utf8');
  const parsed = parseLegacyHtml(html);
  if (!parsed) {
    skipped.push(name);
    continue;
  }
  const verses = splitVerses(parsed.lyricRawLines);
  const nextHtml = renderV2Html({
    yearLabel: parsed.yearLabel,
    title: parsed.title,
    credits: parsed.credits,
    note: parsed.note,
    verses,
  });
  const destPath = path.join(targetLyricsDir, name);
  fs.writeFileSync(destPath, nextHtml, 'utf8');
  rebuilt += 1;
}

console.log(`Rebuilt from legacy: ${rebuilt}`);
console.log(`Skipped: ${skipped.length}`);
if (skipped.length > 0) {
  console.log(skipped.join('\n'));
}
