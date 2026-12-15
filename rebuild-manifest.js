const fs = require('fs');
const path = require('path');
const { scoreImageUrls } = require('./score-images');

const root = __dirname;
const manifestPath = path.join(root, 'manifest.json');
const lyricsDir = path.join(root, 'lyrics');
const vocalDir = path.join(root, 'audio', 'vocal');

const existing = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
const existingMap = new Map((existing.songs || []).map((song) => [song.id, song]));

const eraOrder = ['m', 't', 's', 'h', 'r', 'a'];
const eraRank = (id) => {
  const key = (id || '').charAt(0).toLowerCase();
  const idx = eraOrder.indexOf(key);
  return idx === -1 ? eraOrder.length : idx;
};

const splitId = (id) => {
  const match = String(id).match(/^([a-zA-Z]+)(\d+)([a-zA-Z]*)$/);
  if (!match) {
    return { num: Number.MAX_SAFE_INTEGER, suffix: id };
  }
  return { num: Number(match[2]), suffix: match[3] || '' };
};

const decodeHtmlEntities = (value) =>
  String(value)
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&amp;/gi, '&')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'");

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
  return match ? match[2] : null;
};

const parseV2Metadata = (html) => {
  const yearBlock = extractRoleBlock(html, 'yearLabel');
  const titleBlock = extractRoleBlock(html, 'title');
  if (!yearBlock && !titleBlock) {
    return null;
  }

  const yearLabel = stripTagsToText(yearBlock || '');
  const title = stripTagsToText(titleBlock || '') || yearLabel;

  const creditsBlock = extractRoleBlock(html, 'credits');
  const credits = [];
  if (creditsBlock) {
    const ddMatches = [...creditsBlock.matchAll(/<dd\b[^>]*>([\s\S]*?)<\/dd>/gi)];
    if (ddMatches.length > 0) {
      for (const match of ddMatches) {
        const text = stripTagsToText(match[1]);
        if (text) {
          credits.push(text);
        }
      }
    } else {
      const itemMatches = [
        ...creditsBlock.matchAll(
          /<div\b[^>]*class\s*=\s*["'][^"']*\bcredit-item\b[^"']*["'][^>]*>([\s\S]*?)<\/div>/gi
        ),
      ];
      for (const match of itemMatches) {
        const text = stripTagsToText(match[1]);
        if (text) {
          credits.push(text);
        }
      }
    }
  }

  return {
    yearLabel,
    title,
    credits,
  };
};

const normalizeBodyLines = (html) => {
  const bodyMatch = html.match(/<body[^>]*>([\s\S]*?)<\/body>/i);
  const body = bodyMatch ? bodyMatch[1] : html;
  const lineified = body
    .replace(/<\s*br\s*\/?\s*>/gi, '\n')
    .replace(/<\s*\/p\s*>/gi, '\n')
    .replace(/<\s*p[^>]*>/gi, '\n');

  const stripped = lineified
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&amp;/g, '&');

  return stripped
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
};

const isLyricStart = (line) => /^[\(（]?[0-9０-９]+[\)）]?[\.．]/.test(line);
const isParenthesized = (line) => /^\(.*\)$/.test(line) || /^（.*）$/.test(line);
const parseV1Metadata = (html, id) => {
  const lines = normalizeBodyLines(html);
  const yearLabel = lines[0] || id;
  const title = lines[1] || yearLabel;

  const credits = [];
  for (const line of lines.slice(2)) {
    if (isLyricStart(line)) break;
    if (!line || isParenthesized(line)) continue;
    credits.push(line);
  }

  return {
    yearLabel,
    title,
    credits,
  };
};

const normalizeAltLabel = (value) => {
  const map = {
    'taiko-nashi': '太鼓なし',
    guitar: 'ギター',
    old: '旧録音',
  };
  if (map[value]) return map[value];
  return value.replace(/[-_]/g, ' ');
};
const collectVocalAlternates = (songId) => {
  if (!fs.existsSync(vocalDir)) return [];
  const prefix = `${songId}__alt_`;
  const files = fs
    .readdirSync(vocalDir)
    .filter((name) => name.startsWith(prefix) && name.endsWith('.mp3'))
    .sort((a, b) => a.localeCompare(b, 'ja'));

  return files.map((name) => {
    const suffix = name.slice(prefix.length, -'.mp3'.length);
    return {
      id: suffix,
      label: normalizeAltLabel(suffix),
      mp3Url: `audio/vocal/${name}`,
    };
  });
};

const files = fs
  .readdirSync(lyricsDir)
  .filter((name) => name.endsWith('.html') && !name.startsWith('_'));
files.sort((leftName, rightName) => {
  const left = path.basename(leftName, '.html');
  const right = path.basename(rightName, '.html');

  const rankDiff = eraRank(left) - eraRank(right);
  if (rankDiff !== 0) return rankDiff;

  const l = splitId(left);
  const r = splitId(right);
  if (l.num !== r.num) return l.num - r.num;

  const suffixDiff = l.suffix.localeCompare(r.suffix, 'ja');
  if (suffixDiff !== 0) return suffixDiff;

  return left.localeCompare(right, 'ja');
});

const songs = files.map((name, index) => {
  const id = path.basename(name, '.html');
  const current = existingMap.get(id) || {};
  const html = fs.readFileSync(path.join(lyricsDir, name), 'utf8');
  const v2 = parseV2Metadata(html);
  const v1 = parseV1Metadata(html, id);
  const yearLabel = v2 ? v2.yearLabel || v1.yearLabel : v1.yearLabel;
  const title = v2 ? v2.title || v1.title : v1.title;
  const credits = v2 ? v2.credits : v1.credits;

  const stat = fs.statSync(path.join(lyricsDir, name));
  const vocalAlternates = collectVocalAlternates(id);

  return {
    id,
    title,
    yearLabel,
    credits,
    updatedAt: new Date(stat.mtimeMs).toISOString().replace('.000Z', 'Z'),
    audio: {
      vocalMp3Url: (current.audio && current.audio.vocalMp3Url) || `audio/vocal/${id}.mp3`,
      pianoMp3Url: (current.audio && current.audio.pianoMp3Url) || `audio/piano/${id}.midi`,
      ...(vocalAlternates.length > 0 ? { vocalAlternates } : {}),
      defaultSource: (current.audio && current.audio.defaultSource) || 'vocal',
    },
    lyrics: { htmlUrl: `lyrics/${id}.html` },
    score: {
      pdfUrl: `score/${id}.pdf`,
      ...(scoreImageUrls(id).length > 0 ? { imageUrls: scoreImageUrls(id) } : {}),
    },
    order: index + 1,
  };
});

const nextManifest = {
  version: new Date().toISOString().slice(0, 10),
  songs,
};

fs.writeFileSync(manifestPath, JSON.stringify(nextManifest, null, 2) + '\n', 'utf8');
console.log(`Updated manifest.json with ${songs.length} songs.`);
