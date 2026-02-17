const fs = require('fs');
const path = require('path');

const root = __dirname;
const lyricsDir = path.join(root, 'lyrics');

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

const trimOuterParens = (value) => {
  const text = String(value).trim();
  if ((text.startsWith('(') && text.endsWith(')')) || (text.startsWith('（') && text.endsWith('）'))) {
    return text.slice(1, -1).trim();
  }
  return text;
};

const isParenthesized = (line) => /^\(.*\)$/.test(line) || /^（.*）$/.test(line);
const isVerseLabel = (line) => /^[\(（]?[0-9０-９]+[\)）]?[\.．]?$/.test(line);
const isPoemLabel = (line) => /^詩[\.．]?$/.test(line);
const isLyricLikeLine = (raw, text) =>
  /<\s*ruby\b/i.test(raw) || isVerseLabel(text) || isPoemLabel(text);

const classifyCredit = (creditText) => {
  if (/作歌・作曲|作詞・作曲|作詩・作曲/.test(creditText)) {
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

const extractBody = (html) => {
  const match = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  return match ? match[1] : html;
};

const toBodyLines = (html) => {
  const body = extractBody(html);
  return body
    .replace(/\r/g, '')
    .replace(/<\s*\/p\s*>/gi, '\n')
    .replace(/<\s*p[^>]*>/gi, '\n')
    .replace(/<\s*br\s*\/?\s*>/gi, '\n')
    .split('\n')
    .map((line) => line.trim());
};

const parseSongParts = (html) => {
  const lines = toBodyLines(html);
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
  const lyricLines = [];
  let lyricStarted = false;

  for (let i = nonEmptyIndexes[1] + 1; i < lines.length; i += 1) {
    const raw = lines[i];
    const text = stripTagsToText(raw);

    if (!text) {
      if (lyricStarted) {
        lyricLines.push('');
      }
      continue;
    }

    if (!lyricStarted) {
      if (isLyricLikeLine(raw, text)) {
        lyricStarted = true;
        lyricLines.push(raw);
        continue;
      }
      if (isParenthesized(text)) {
        notes.push(trimOuterParens(text));
        continue;
      }
      credits.push(text);
      continue;
    }

    lyricLines.push(raw);
  }

  const hasLyric = lyricLines.some((line) => stripTagsToText(line).length > 0);
  if (!hasLyric) {
    return null;
  }

  return {
    yearLabel,
    title,
    credits,
    note: notes.filter(Boolean).join(' / '),
    lyricLines,
  };
};

const splitVerses = (lyricLines) => {
  const verses = [];
  let current = { label: null, lines: [] };

  const pushCurrent = () => {
    if (current.lines.length > 0) {
      verses.push(current);
    }
    current = { label: null, lines: [] };
  };

  lyricLines.forEach((raw) => {
    const text = stripTagsToText(raw);
    if (!text) {
      pushCurrent();
      return;
    }

    if (isVerseLabel(text) || isPoemLabel(text)) {
      pushCurrent();
      current.label = text.replace(/[\.．]$/, '');
      return;
    }

    current.lines.push(raw);
  });

  pushCurrent();

  if (verses.length === 0) {
    const fallbackLines = lyricLines.filter((line) => stripTagsToText(line));
    if (fallbackLines.length > 0) {
      verses.push({ label: null, lines: fallbackLines });
    }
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
      const labelPart = verse.label
        ? `\n                <h2 class="verse-label">${escapeHtml(verse.label)}</h2>`
        : '';
      return [
        `            <section class="verse" data-verse="${index + 1}">`,
        `${labelPart}${labelPart ? '\n' : ''}${lines}`,
        '            </section>',
      ].join('\n');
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
            margin-top: 16px;
        }

        .verse:first-child {
            margin-top: 0;
        }

        .verse-label {
            margin: 0 0 6px;
            font-size: 15px;
            color: #334155;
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

const files = fs
  .readdirSync(lyricsDir)
  .filter((name) => name.endsWith('.html') && !name.startsWith('_'))
  .sort((a, b) => a.localeCompare(b, 'ja'));

let converted = 0;
let skippedV2 = 0;
const skippedNoLyrics = [];

for (const name of files) {
  const filePath = path.join(lyricsDir, name);
  const html = fs.readFileSync(filePath, 'utf8');

  if (/data-format-version\s*=\s*["']2["']/i.test(html)) {
    skippedV2 += 1;
    continue;
  }

  const parsed = parseSongParts(html);
  if (!parsed) {
    skippedNoLyrics.push(name);
    continue;
  }

  const verses = splitVerses(parsed.lyricLines);
  if (verses.length === 0) {
    skippedNoLyrics.push(name);
    continue;
  }

  const nextHtml = renderV2Html({
    yearLabel: parsed.yearLabel,
    title: parsed.title,
    credits: parsed.credits,
    note: parsed.note,
    verses,
  });

  fs.writeFileSync(filePath, nextHtml, 'utf8');
  converted += 1;
}

console.log(`Converted: ${converted}`);
console.log(`Skipped (already v2): ${skippedV2}`);
console.log(`Skipped (no lyric body): ${skippedNoLyrics.length}`);
if (skippedNoLyrics.length > 0) {
  console.log(skippedNoLyrics.join('\n'));
}
