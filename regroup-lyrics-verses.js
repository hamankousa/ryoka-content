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

const extractRoleBlock = (html, role) => {
  const escapedRole = role.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = new RegExp(
    `<([a-zA-Z0-9:-]+)[^>]*\\bdata-role\\s*=\\s*["']${escapedRole}["'][^>]*>([\\s\\S]*?)<\\/\\1>`,
    'i'
  );
  const match = html.match(pattern);
  return match ? match[2] : '';
};

const normalizeDigits = (value) =>
  String(value).replace(/[０-９]/g, (char) => String.fromCharCode(char.charCodeAt(0) - 0xfee0));

const parseNoteVerseNumbers = (noteText) => {
  const normalized = normalizeDigits(noteText);
  const values = [...normalized.matchAll(/\d+/g)].map((item) => Number(item[0]));
  const valid = values.filter((value) => Number.isFinite(value) && value > 0);
  if (valid.length === 0) {
    return null;
  }
  return Math.max(...valid);
};

const inferVerseCount = (noteText, totalLines) => {
  if (totalLines <= 0) {
    return 0;
  }

  const fromNote = parseNoteVerseNumbers(noteText);
  if (fromNote && fromNote >= 2 && fromNote <= totalLines) {
    return fromNote;
  }

  for (const linesPerVerse of [8, 7, 6, 5, 4, 3]) {
    if (totalLines % linesPerVerse !== 0) {
      continue;
    }
    const count = totalLines / linesPerVerse;
    if (count >= 2 && count <= 12) {
      return count;
    }
  }

  return 1;
};

const splitEvenly = (lines, verseCount) => {
  if (verseCount <= 1) {
    return [{ label: null, lines: [...lines] }];
  }

  const verses = [];
  const base = Math.floor(lines.length / verseCount);
  const remainder = lines.length % verseCount;

  let cursor = 0;
  for (let i = 0; i < verseCount; i += 1) {
    const take = base + (i < remainder ? 1 : 0);
    const chunk = lines.slice(cursor, cursor + take);
    cursor += take;
    if (chunk.length === 0) {
      continue;
    }
    verses.push({
      label: String(i + 1),
      lines: chunk,
    });
  }

  return verses.length > 0 ? verses : [{ label: null, lines: [...lines] }];
};

const normalizeVerseLabel = (text) => {
  const normalized = text
    .replace(/[.．:：]$/, '')
    .replace(/^\((.*)\)$/, '$1')
    .replace(/^（(.*)）$/, '$1')
    .trim();
  return normalized;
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
    /^(序|破|急|結|転句|詩|抒|把|究|未明|払暁|昼|落葉|初更|深更|春|夏|秋|冬)\s*(?:[.．:：]|\(.*\)|（.*）)?\s*$/,
  ];
  return patterns.some((pattern) => pattern.test(t));
};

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

const regroupVerses = (lineHtmlList, noteText) => {
  const lines = lineHtmlList
    .map((line) => ({ html: line, text: stripTagsToText(line) }))
    .filter((line) => line.text.length > 0);

  const withLabels = [];
  let current = { label: null, lines: [] };

  const pushCurrent = () => {
    if (current.lines.length > 0) {
      withLabels.push(current);
    }
    current = { label: null, lines: [] };
  };

  for (const line of lines) {
    if (isVerseLabelText(line.text)) {
      pushCurrent();
      current.label = normalizeVerseLabel(line.text);
      continue;
    }
    current.lines.push(line.html);
  }
  pushCurrent();

  const hasAnyLabel = withLabels.some((verse) => verse.label);
  if (hasAnyLabel && withLabels.length > 0) {
    return withLabels;
  }

  const verseCount = inferVerseCount(noteText, lines.length);
  return splitEvenly(
    lines.map((line) => line.html),
    verseCount
  );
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
        : `\n                <h2 class="verse-label">${index + 1}</h2>`;
      return [
        `            <section class="verse" data-verse="${index + 1}">`,
        `${labelPart}\n${lines}`,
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

const files = fs
  .readdirSync(lyricsDir)
  .filter((name) => name.endsWith('.html') && !name.startsWith('_'))
  .sort((a, b) => a.localeCompare(b, 'ja'));

let updated = 0;
for (const name of files) {
  const filePath = path.join(lyricsDir, name);
  const html = fs.readFileSync(filePath, 'utf8');

  const yearLabel = stripTagsToText(extractRoleBlock(html, 'yearLabel'));
  const title = stripTagsToText(extractRoleBlock(html, 'title'));
  const note = stripTagsToText(extractRoleBlock(html, 'note'));

  const creditsBlock = extractRoleBlock(html, 'credits');
  const credits = [...creditsBlock.matchAll(/<dd\b[^>]*>([\s\S]*?)<\/dd>/gi)]
    .map((match) => stripTagsToText(match[1]))
    .filter(Boolean);

  const lyricLines = [...html.matchAll(/<p class="lyric-line">([\s\S]*?)<\/p>/g)]
    .map((match) => match[1])
    .filter((line) => stripTagsToText(line).length > 0);

  if (!yearLabel || !title || lyricLines.length === 0) {
    continue;
  }

  const verses = regroupVerses(lyricLines, note);
  const nextHtml = renderV2Html({
    yearLabel,
    title,
    credits,
    note,
    verses,
  });

  fs.writeFileSync(filePath, nextHtml, 'utf8');
  updated += 1;
}

console.log(`Regrouped: ${updated}`);
